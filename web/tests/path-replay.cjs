// The second service always has a fresh home and no xTB runner. Real mode
// obtains the original ZIP through the three normal, separately authorised jobs.
// Without the opt-in, only the positive UI response is a labelled fixture.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const fs=require('node:fs')
const path=require('node:path')
const reveal=require('./file-tools.cjs')
const band=require('./path-neb.cjs')
const peak=require('./path-curvature.cjs')
const landing=require('./path-descent.cjs')
const route='/api/path-replay/check'
const digest=b=>createHash('sha256').update(b).digest('hex')
const fake='合成交互夹具 · 非真实计算'

function fixture(buffer,compared=true,assignment='BA') {
  const atoms=Array.from('HOOH',(element,i)=>({index:i+1,element,x:i,y:i%2,z:i*.15}))
  const seed={kind:'xyz',formula:'H2O2',method:'arc',direction:'positive',source_digest:'c'.repeat(64),
    bonds:[[1,2],[2,3],[3,4]],ready:true,atoms:[1,2,3,4],images:5,atoms_count:4,
    frames:Array.from({length:5},(_,i)=>({atoms:atoms.map(a=>a.index===4?{...a,z:a.z+i*.2}:a),dihedral_deg:i*20}))}
  const n=band.fixture(seed),p=peak.fixture(n),result=landing.fixture(n,p,assignment)
  return {version:'0.127.0',package_version:'0.127.0',kind:'path-descent',file_count:25,
    bytes:buffer.length,sha256:digest(buffer),compared,limits:[fake],seed,neb:n,peak:p,result,
    figure_svg:'<svg xmlns="http://www.w3.org/2000/svg"><text>'+fake+' '+digest(buffer)+'</text></svg>'}
}

const repack=String.raw`
import hashlib,io,json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    files={k:z.read(k) for k in z.namelist()}
if sys.argv[2]=='xyz':
    k='negative/trajectory.xyz'
    lines=files[k].splitlines(keepends=True)
    a,x,y,z=lines[2].split()
    lines[2]=b' '.join([a,str(float(x)+0.1).encode(),y,z])+b'\n'
    files[k]=b''.join(lines)
else:
    for k in ['review.json','manifest.json']:
        v=json.loads(files[k])
        t=v['result'] if k=='review.json' else v
        t['matched']=not t['matched']
        files[k]=json.dumps(v,ensure_ascii=False,indent=2).encode()
files['SHA256SUMS']=''.join(hashlib.sha256(files[k]).hexdigest()+'  '+k+'\n' for k in sorted(files) if k!='SHA256SUMS').encode()
out=io.BytesIO()
with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as z:
    for k,b in files.items():
        z.writestr(k,b)
sys.stdout.buffer.write(out.getvalue())
`

module.exports=async ({page,el,shot,resize,writes,act,type,work,python,env,reopen,boot})=>{
  const file=path.join(work,type+'-source.zip')
  const press=(s,key='Enter')=>el(s).press(key)
  const check=s=>press(s,'Space')
  const seen=s=>page.waitForSelector(s)
  const absent=async s=>assert.equal(await page.locator(s).count(),0,s)
  const text=s=>el(s).textContent()
  const requests=()=>writes.filter(w=>w.path===route).length
  const enter=async tool=>{await reveal(page,act(tool));await press(act(tool))}
  if(!reopen) {
    const real=!!env.MW_WEB_XTB_PYTHON
    if(real) {
      await enter('pathSeed')
      await press('#ps-example')
      await check('#ps-map')
      await check('#ps-state')
      await press('#ps-preview')
      for(const [entry,prefix,ready] of [['ps-neb-open','pn','pn-curvature'],['pn-curvature','pcr','pcr-descent'],['pcr-descent','pd','pd-share']]) {
        await press('#'+entry)
        await check('#'+prefix+'-consent')
        await press('#'+prefix+'-start')
        await page.waitForSelector('#'+ready+',#'+prefix+'-error',{timeout:prefix==='pcr'?330000:640000})
        assert.ok(await el('#'+ready).isVisible(),await text('#ps-neb'))
      }
      await check('#pd-share')
      const [zip]=await Promise.all([page.waitForEvent('download'),press('#pd-save')])
      assert.equal(zip.suggestedFilename(),'MolWeave-path-descent.zip')
      await zip.saveAs(file)
      await press('#pd-replay')
    } else await enter('pathReplay')
    await seen('#pr-zip')
    assert.equal(requests(),0)
    await page.keyboard.press('Escape')
    return {real,version:boot.version}
  }

  const {real}=reopen
  const sample=label=>execFileSync(python,['-B','-c',band.makeFixture],{env,input:JSON.stringify({fake,label})})
  const buffer=real?fs.readFileSync(file):sample('paired')
  const ambiguous=real?null:sample('ambiguous')
  const hash=digest(buffer)
  const draft='未保存的构象比较问题'
  await page.fill('#direction',draft)
  await press('#find-tools')
  await page.fill('#finder-search','path-descent.zip')
  await press('#finder-results [data-tool="path-replay"]')
  await seen(act('pathReplay')+':focus')
  await absent('dialog[open]')
  await press(act('pathReplay'))
  await seen('#pr-zip:focus')
  const name='两侧 <test> 回放.zip'
  let picked
  const pick=async data=>{
    picked=data
    const n=requests()
    await page.setInputFiles('#pr-zip',{name,mimeType:'application/zip',buffer:data})
    assert.ok((await text('#pr-source')).includes(name))
    assert.ok((await text('#pr-source')).includes(data.length.toLocaleString('zh-CN')))
    assert.equal(await page.inputValue('#pr-expected'),'')
    await absent('#pr-save,#pr-source test,#pd-frame')
    assert.equal(requests(),n)
    assert.ok(await el('#pr-check').isDisabled()&&!await el('#pr-consent').isChecked())
  }
  const submit=async()=>{
    await check('#pr-consent')
    const [r]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(route)),press('#pr-check')])
    assert.equal(new URL(r.url()).pathname,route)
    const headers=r.request().headers()
    assert.equal(headers['x-molweave-check'],'confirm')
    assert.equal(headers['content-type'],'application/zip')
    assert.ok(!Object.values(headers).some(value=>value.includes(name)))
    assert.ok(!r.request().url().includes('?'))
    return r
  }
  if(!real) await page.route('**'+route,async req=>{
    // WebKit omits File-backed bodies from its request inspection API.
    const b=type==='webkit'?picked:req.request().postDataBuffer()
    if(!b||!b.equals(buffer)&&!b.equals(ambiguous)) return req.fallback()
    return req.fulfill({json:fixture(b,!!req.request().headers()['x-molweave-sha256'],b.equals(buffer)?'BA':null)})
  })
  const reject=async data=>{
    await pick(data)
    const r=await submit()
    assert.equal(r.status(),422)
    await seen('#pr-error:focus')
    assert.ok((await text('#pr-error')).length>3)
    await absent('#pr-save,#pd-frame,#pr-sha')
    assert.ok(await el('#pr-check').isDisabled())
  }
  await pick(buffer)
  await page.fill('#pr-expected','z')
  assert.equal(await el('#pr-expected').getAttribute('aria-invalid'),'true')
  await check('#pr-consent')
  await page.fill('#pr-expected','0'.repeat(64))
  assert.ok(!await el('#pr-consent').isChecked())
  await check('#pr-consent')
  await press('#pr-check')
  await seen('#pr-error:focus')
  assert.match(await text('#pr-error'),/SHA-256 不符/)
  assert.equal(requests(),0)
  await page.fill('#pr-expected',hash.toUpperCase())
  await shot('replay-picker')
  const response=await submit(),v=await response.json()
  assert.equal(response.status(),200,v.error)
  if(real) assert.equal(response.headers()['cache-control'],'no-store')
  assert.equal(response.request().headers()['x-molweave-sha256'],hash)
  assert.equal(v.package_version,reopen.version)
  assert.equal(v.sha256,hash)
  assert.equal(v.compared,true)
  await seen('#pr-title:focus')
  assert.equal(await text('#pr-sha'),hash)
  assert.match(await text('#pr-result'),/来源真伪.*VMD.*negative\/trajectory\.xyz.*positive\/trajectory\.xyz.*试算号/s)
  await absent('.pr-replay iframe,.pr-replay script,.pr-replay object,#pd-share,#pd-start,#pd-replay,#pd-minima,#pd-reopen,#pm-start,#pcr-save')
  assert.equal(requests(),1)
  const frame=async f=>{
    assert.ok((await text('#pd-read')).includes(f.energy_eh+' Eh'))
    assert.ok((await text('#pd-coords')).includes(String(f.atoms[0].x)))
    if(f.step!=null) assert.equal(await page.inputValue('#pd-frame'),String(f.step))
  }
  const r=v.result
  assert.equal(r.matched,true)
  assert.equal(r.pairings.length,2)
  await frame(r.sides[0].trajectory.at(-1))
  await press('#pd-probe')
  await frame(r.sides[0].trajectory[0])
  await press('#pd-frame','ArrowRight')
  await frame(r.sides[0].trajectory[1])
  await press('#ps-neb canvas','ArrowLeft')
  await el('#pr-title').evaluate(h=>h.scrollIntoView({block:'start'}))
  await shot('replay-desktop')
  const [svg]=await Promise.all([page.waitForEvent('download'),press('#pr-save')])
  assert.equal(svg.suggestedFilename(),'MolWeave-path-replay.svg')
  const output=path.join(work,type+'-replay.svg')
  await svg.saveAs(output)
  const fig=fs.readFileSync(output,'utf8')
  assert.equal(fig,v.figure_svg)
  assert.doesNotMatch(fig,/script|<image|href=|onload|<foreignObject|url\(/i)
  if(real) {
    assert.ok(fig.includes(hash))
    assert.match(fig,/kJ\/mol/)
    assert.match(fig,/零点.*电子能/)
  } else assert.ok(fig.includes(fake))
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await resize(320)
  await press('[data-pd-side="1"]')
  await frame(r.sides[1].trajectory.at(-1))
  await press('#pd-peak')
  assert.ok((await text('#pd-read')).includes(r.peak_energy_eh+' Eh'))
  for(const [i,id] of ['a','b'].entries()) {
    await press('#pd-'+id)
    await frame(r.references[i])
  }
  await press('#pd-last')
  await el('#pd-title').evaluate(h=>h.scrollIntoView({block:'start'}))
  await shot('replay-320')
  await press('#pr-neb')
  await absent('#pd-frame,#pn-start,#pn-save,#pn-curvature')
  await page.selectOption('#pn-source','initial')
  await press('#pn-frame','Home')
  assert.equal(await page.inputValue('#pn-frame'),'1')
  await press('#pn-frame','End')
  assert.equal(await page.inputValue('#pn-frame'),String(v.seed.images))
  await shot('replay-path-320')
  await press('#pr-peak')
  await absent('#pn-frame,#pcr-start,#pcr-save,#pcr-descent')
  assert.equal(await page.locator('#pcr-mode option').count(),v.peak.modes.length)
  await press('[data-pcr-sign="-1"]')
  await page.selectOption('#pcr-mode','2')
  await shot('replay-curvature-320')
  await press('#pr-sides')
  await frame(r.sides[0].trajectory.at(-1))
  assert.equal(requests(),1)

  // Deliver an earlier, otherwise valid response after user intent changed.
  const damaged=Buffer.from(buffer)
  damaged.fill(0,0,Math.min(48,buffer.length))
  for(const action of ['cancel','replace','close']) {
    let release,started,completed
    const held=new Promise(resolve=>release=resolve)
    const routed=new Promise(resolve=>started=resolve)
    const done=new Promise(resolve=>completed=resolve)
    await page.route('**'+route,async request=>{
      started()
      await held
      try {await request.fulfill({json:v})} catch {} finally {completed()}
    },{times:1})
    await press('#pr-edit')
    await page.fill('#pr-expected',hash)
    await check('#pr-consent')
    await Promise.all([press('#pr-check'),routed])
    assert.ok(await el('#pr-check').isDisabled())
    if(action==='cancel') {
      assert.ok(await el('#pr-cancel').isVisible())
      await press('#pr-cancel')
      assert.match(await text('#pr-status'),/已取消等待/)
    }
    if(action==='replace') await pick(damaged)
    if(action==='close') {
      await page.keyboard.press('Escape')
      await seen(act('pathReplay')+':focus')
      await enter('pathReplay')
      await seen('#pr-zip:focus')
    }
    release()
    await done
    await absent('#pr-save,#pr-sha,#pd-frame')
    if(action==='replace') {
      const status=(await submit()).status()
      assert.equal(status,422)
      await seen('#pr-error:focus')
      await absent('#pr-save,#pd-frame')
    }
    await pick(buffer)
    assert.equal((await submit()).status(),200)
    await seen('#pr-title:focus')
    assert.match(await text('#pr-result'),/未提供外部摘要/)
  }
  if(real) {
    for(const kind of ['xyz','conclusion']) {
      const changed=execFileSync(python,['-B','-c',repack,file,kind],{env,maxBuffer:32*1024**2})
      assert.notEqual(digest(changed),hash)
      await reject(changed)
      const message=await text('#pr-error')
      assert.match(message,kind==='xyz'?/negative\/trajectory\.xyz/:/配对/)
      console.log(type,'rejected repacked',kind,message)
    }
  } else {
    await pick(ambiguous)
    assert.equal((await submit()).status(),200)
    await seen('#pr-title:focus')
    assert.match(await text('#pr-title'),/落点未能配对/)
    assert.match(await text('#ps-neb'),/两个落点过近/)
    assert.equal(await text('#pr-sha'),digest(ambiguous))
  }
  await reject(buffer.subarray(0,25))
  await pick(buffer)
  assert.equal((await submit()).status(),200)
  await seen('#pr-title:focus')
  await press('#pr-clear')
  await absent('#pr-save,#pr-sha,#pd-frame')
  assert.equal(await page.inputValue('#pr-expected'),'')
  assert.ok(!(await text('#pr-source')).includes(name))
  await page.keyboard.press('Escape')
  await seen(act('pathReplay')+':focus')
  assert.equal(await page.inputValue('#direction'),draft)
  assert.ok(writes.every(w=>w.path===route&&w.body.binary))
  console.log(type,real?'real ZIP '+v.package_version:fake,'→ fresh receiver, no engine · SHA-256, replay, SVG, cancellation and recovery')
}
module.exports.fixture=fixture
