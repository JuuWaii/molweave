// Live sender only with explicit CPU opt-in. The restarted, empty receiver
// always runs without tblite. Labelled synthetic responses test the UI only.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const fs=require('node:fs')
const path=require('node:path')
const reveal=require('./file-tools.cjs')
const landing=require('./path-replay.cjs')
const minima=require('./path-minima.cjs')
const route='/api/end-replay/check',parent='/api/path-replay/check'
const digest=b=>createHash('sha256').update(b).digest('hex')
const fake='合成交互夹具 · 非真实计算'

function fixture(buffer,compared=true,issue='soft',assignment='BA') {
  const descent=landing.fixture(Buffer.from('nested test'),false,assignment)
  const hash=digest(buffer)
  return {kind:'path-minima',version:descent.version,package_version:descent.package_version,
    bytes:buffer.length,sha256:hash,compared,limits:[fake],file_count:22,descent,result:minima.fixture(descent.result,issue),
    figure_svg:'<svg xmlns="http://www.w3.org/2000/svg"><text>'+fake+' '+hash+'</text></svg>'}
}

const repack=String.raw`
import io, hashlib, json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    files={k:z.read(k) for k in z.namelist()}
if sys.argv[2]=='parent':
    sys.stdout.buffer.write(files['source/path-descent.zip'])
    raise SystemExit
if sys.argv[2]=='conclusion':
    for key in ['review.json','manifest.json']:
        doc=json.loads(files[key])
        v=doc['result'] if key=='review.json' else doc
        v['both_positive']=not v['both_positive']
        files[key]=json.dumps(doc,ensure_ascii=False,indent=2).encode()
elif sys.argv[2]=='coordinate':
    key='negative/end.xyz'
    lines=files[key].splitlines(keepends=True)
    el,x,y,z=lines[2].split()
    lines[2]=b' '.join([el,str(float(x)+0.1).encode(),y,z])+b'\n'
    files[key]=b''.join(lines)
elif sys.argv[2]=='matrix':
    key='positive/hessian.json'
    h=json.loads(files[key])
    h['stencils'][1]['raw_hessian_eh_bohr2'][0][0]+=0.01
    files[key]=json.dumps(h,ensure_ascii=False,indent=2).encode()
elif sys.argv[2]=='page':
    files['report.html']+=b'<script>throw Error("UNTRUSTED_MARKUP")</script>'
else:
    raise ValueError('unknown test change')
files['SHA256SUMS']=''.join(hashlib.sha256(files[k]).hexdigest()+'  '+k+'\n' for k in sorted(files) if k!='SHA256SUMS').encode()
out=io.BytesIO()
with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as z:
    for k,b in files.items(): z.writestr(k,b)
sys.stdout.buffer.write(out.getvalue())
`

module.exports=async ctx=>{
  const {page,el,shot,resize,writes,act,type,work,python,env,reopen,boot}=ctx
  const file=path.join(work,type+'-sender.zip')
  const press=(s,k='Enter')=>el(s).press(k)
  const check=s=>press(s,'Space')
  const seen=s=>page.waitForSelector(s)
  const text=s=>el(s).textContent()
  const absent=async s=>assert.equal(await page.locator(s).count(),0,s)
  const requests=()=>writes.filter(w=>[route,parent].includes(w.path)).length
  const enter=async key=>{await reveal(page,act(key));await press(act(key))}
  if(!reopen) {
    const real=!!env.MW_WEB_XTB_PYTHON
    if(real) {
      await enter('pathSeed')
      await press('#ps-example')
      await check('#ps-map')
      await check('#ps-state')
      await press('#ps-preview')
      for(const [entry,id,ready] of [['ps-neb-open','pn','pn-curvature'],['pn-curvature','pcr','pcr-descent'],
        ['pcr-descent','pd','pd-minima'],['pd-minima','pm','pm-share']]) {
        await press('#'+entry)
        assert.ok(await el('#'+id+'-start').isDisabled())
        await check('#'+id+'-consent')
        await press('#'+id+'-start')
        await page.waitForSelector('#'+ready+',#'+id+'-error',{timeout:id==='pcr'?330000:640000})
        assert.ok(await el('#'+ready).isVisible(),await text('#ps-neb'))
      }
      assert.equal(writes.filter(w=>w.path.endsWith('/start')).length,4)
      await check('#pm-share')
      const [zip]=await Promise.all([page.waitForEvent('download'),press('#pm-save')])
      assert.equal(zip.suggestedFilename(),'MolWeave-path-minima.zip')
      await zip.saveAs(file)
      await press('#pm-replay')
      await seen('#pr-kind-minima[aria-pressed="true"]')
      await absent('#pm-mode,#pm-save')
    } else {
      await enter('pathReplay')
      await press('#pr-kind-minima')
    }
    await seen('#pr-zip:focus')
    assert.ok(!await el('#pr-consent').isChecked())
    assert.equal(requests(),0)
    await page.keyboard.press('Escape')
    console.log(type,real?'four actual CPU jobs and original download':fake,'picker entered without posting file')
    return {real,version:boot.version}
  }
  assert.equal(boot.capabilities.xtb.available,false)
  const {real,version}=reopen
  const sample=k=>Buffer.from('PK synthetic UI fixture '+k)
  const buffer=real?fs.readFileSync(file):sample('soft')
  const hash=digest(buffer),alter=change=>execFileSync(python,['-B','-c',repack,file,change],{env,maxBuffer:4*1024**2})
  const original=real?alter('parent'):sample('wrong')
  const filename='同名替换 <private>.zip'
  const noJob='#pm-share,#pm-start,#pm-consent,#pm-save,#pm-review,#pm-replay,#pm-back,#pd-minima,#pd-reopen,#pd-save,#pd-start,#pcr-descent,#pcr-start,#pn-start,.pr-replay iframe,.pr-replay script,.pr-replay object'
  const empty=async()=>{
    await absent('#pr-sha,#pr-upstream,#pr-save,#pm-mode,#pd-frame')
    assert.ok(await el('#pr-check').isDisabled()&&!await el('#pr-consent').isChecked())
  }
  const choose=async kind=>{
    const n=requests()
    await press('#pr-kind-'+kind)
    await seen('#pr-kind-'+kind+'[aria-pressed="true"]')
    await empty()
    assert.equal(await page.inputValue('#pr-expected'),'')
    assert.ok(!(await text('#pr-source')).includes(filename))
    assert.equal(requests(),n)
  }
  let picked
  const pick=async data=>{
    const n=requests()
    picked=data
    await page.setInputFiles('#pr-zip',{name:filename,mimeType:'application/zip',buffer:data})
    assert.ok((await text('#pr-source')).includes(filename))
    await absent('#pr-source private')
    await empty()
    assert.equal(await page.inputValue('#pr-expected'),'')
    assert.equal(requests(),n)
  }
  const submit=async (status=200,url=route)=>{
    const n=requests()
    await check('#pr-consent')
    const [res]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(url)),press('#pr-check')])
    assert.equal(res.status(),status,status===200&&!res.ok()?await res.text():url)
    assert.equal(requests(),n+1)
    const req=res.request(),headers=req.headers()
    assert.equal(new URL(req.url()).pathname,url)
    assert.equal(req.method(),'POST')
    assert.equal(headers['content-type'],'application/zip')
    assert.equal(headers['x-molweave-check'],'confirm')
    assert.ok(!JSON.stringify(headers).includes('private'))
    if(status!==200) {
      await seen('#pr-error:focus')
      assert.ok((await text('#pr-error')).length>3)
      assert.doesNotMatch(await text('#pr-error'),/UNTRUSTED_MARKUP|private/)
      await empty()
      return
    }
    assert.equal(headers['x-molweave-sha256'],(await page.inputValue('#pr-expected')).toLowerCase()||undefined)
    if(real) assert.equal(res.headers()['cache-control'],'no-store')
    await seen('#pr-title:focus')
    await absent(noJob)
    return res.json()
  }
  const draft='核对两份松弛末态，保留未保存问题'
  await page.fill('#direction',draft)
  await press('#find-tools')
  await page.fill('#finder-search','path-minima.zip')
  await press('#finder-results [data-tool="path-replay"]')
  await seen(act('pathReplay')+':focus')
  await absent('dialog[open]')
  await press(act('pathReplay'))
  await seen('#pr-kind-descent[aria-pressed="true"]')
  assert.equal(requests(),0)
  if(!real) await page.route('**'+route,async req=>{
    const b=type==='webkit'?picked:req.request().postDataBuffer()
    if(!b||!b.equals(buffer)&&!b.equals(sample('negative'))) return req.fallback()
    return req.fulfill({json:fixture(b,!!req.request().headers()['x-molweave-sha256'],b.equals(buffer)?'soft':'negative')})
  })
  await pick(buffer)
  await submit(422,parent)
  if(real) assert.match(await text('#pr-error'),/末态频率|path-minima/)
  await choose('minima')
  await pick(original)
  await submit(422)
  if(real) assert.match(await text('#pr-error'),/两侧松弛|path-descent/)
  await pick(buffer)
  const before=requests()
  await page.fill('#pr-expected','wrong')
  assert.equal(await el('#pr-expected').getAttribute('aria-invalid'),'true')
  await page.fill('#pr-expected','0'.repeat(64))
  await check('#pr-consent')
  await press('#pr-check')
  await seen('#pr-error:focus')
  assert.match(await text('#pr-error'),/SHA-256 不符/)
  assert.equal(requests(),before)
  await page.fill('#pr-expected',hash.toUpperCase())
  await shot('end-picker')
  const v=await submit()
  assert.equal(v.package_version,version)
  assert.equal(v.kind,'path-minima')
  assert.equal(v.descent.package_version,version)
  assert.equal(v.sha256,hash)
  assert.equal(await text('#pr-sha'),hash)
  assert.equal(await text('#pr-upstream'),v.descent.sha256)
  assert.equal(v.compared,true)
  assert.ok(!v.descent.compared)
  assert.match(await text('#pr-result'),/来源真伪.*IRC.*强度.*Hessian/s)
  const after=requests()
  const r=v.result
  if(real) {
    assert.equal(v.descent.sha256,digest(original))
    assert.ok(r.both_positive&&r.sides.every(s=>s.status==='positive'))
    assert.equal(r.evaluations,2*(12*v.descent.seed.atoms_count+1))
  } else {
    assert.match(await text('#pm-side-note'),/软模/)
    assert.ok((await text('#pm-side-note')).includes(fake))
    await page.selectOption('#pm-filter','uncertain')
    assert.equal(await page.locator('#pm-mode option').count(),1)
  }
  const align=s=>el(s).evaluate(e=>e.scrollIntoView({block:'start'}))
  await align('#pr-title')
  await shot('end-desktop')
  for(const [i,s] of r.sides.entries()) {
    const tab='[data-pm-side="'+i+'"]'
    await press(tab)
    assert.equal(await el(tab).getAttribute('aria-pressed'),'true')
    assert.equal(await page.locator('#pm-mode option').count(),s.modes.length)
    assert.ok((await text(tab)).includes(s.reference))
    assert.match(await text(tab),/cm⁻¹.*Eh\/Bohr.*虚频.*软模.*待定/s)
    const mode=s.modes.at(-1)
    await page.selectOption('#pm-mode',String(mode.index))
    for(const [step,vector] of [['fine',mode.vector],['coarse',mode.coarse_vector]]) {
      await page.selectOption('#pm-step',step)
      for(const sign of [1,-1]) {
        await press('[data-pm-sign="'+sign+'"]')
        const [x]=vector[0]
        assert.ok((await text('#pm-coords')).includes(String(s.atoms[0].x+sign*.15*x)))
      }
    }
    await press('#ps-neb canvas','ArrowLeft')
  }

  async function save(end) {
    const selected=end?v:v.descent
    const [download]=await Promise.all([page.waitForEvent('download'),press('#pr-save')])
    const name=end?'end-replay':'path-replay'
    assert.equal(download.suggestedFilename(),'MolWeave-'+name+'.svg')
    const output=path.join(work,type+'-'+name+'.svg')
    await download.saveAs(output)
    const svg=fs.readFileSync(output,'utf8')
    assert.equal(svg,selected.figure_svg)
    assert.ok(svg.includes(selected.sha256))
    assert.doesNotMatch(svg,/script|<image|href=|onload|<foreignObject|url\(|private|UNTRUSTED_MARKUP|task_id/i)
    if(!real) assert.ok(svg.includes(fake))
    else if(end) {
      for(const word of ['GFN2-xTB','0.005','0.010','cm','负侧','正侧','强度','IRC']) assert.ok(svg.includes(word),word)
      // The whole two-sided spectrum must be present after filtering or
      // inspecting a single displaced mode. Compare the two columns in order.
      const labels=[...svg.matchAll(/>(-?\d+\.\d{3})<\/text>/g)].map(m=>Number(m[1]))
      const waves=r.sides.flatMap(s=>s.modes.flatMap(m=>[m.frequency_cm1,m.coarse_cm1]))
      assert.equal(labels.length,waves.length)
      labels.forEach((value,i)=>assert.ok(Math.abs(value-waves[i])<=.00050001))
      assert.ok((svg.match(/<circle\b/g)||[]).length>=waves.length)
    } else assert.match(svg,/kJ\/mol/)
  }
  await save(true)
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await resize(320)
  await align('#pr-title')
  await shot('end-320')
  await press('[data-pm-side="0"]')
  await press('[data-pm-side="1"]')
  await page.selectOption('#pm-mode',String(r.sides[1].modes.length))
  await press('[data-pm-sign="-1"]')
  await press('#ps-neb canvas','ArrowUp')
  await align('.pm-menus')
  await shot('end-mode-320')
  await press('#pr-sides')
  await absent('#pm-mode')
  await absent(noJob)
  assert.equal(await page.inputValue('#pd-frame'),String(v.descent.result.sides[0].steps))
  await save(false)
  await press('#pr-neb')
  await absent(noJob)
  await press('#pn-frame','Home')
  assert.equal(await page.inputValue('#pn-frame'),'1')
  await press('#pr-peak')
  await absent(noJob)
  await press('[data-pcr-sign="-1"]')
  await press('#pr-frequencies')
  await absent(noJob)
  await seen('#pm-mode')
  assert.equal(requests(),after)
  await choose('descent')
  await choose('minima')
  await pick(buffer)

  // Hold a previously valid response until the user changes the context.
  // No timers and no mutation of the server's test environment.
  for(const action of ['cancel','replace','digest','kind','close']) {
    let release,hold,finish
    const gate=new Promise(resolve=>release=resolve),routed=new Promise(resolve=>hold=resolve),done=new Promise(resolve=>finish=resolve)
    await page.route('**'+route,async req=>{
      hold()
      await gate
      try {await req.fulfill({json:v})} catch {} finally {finish()}
    },{times:1})
    await page.fill('#pr-expected',hash)
    await check('#pr-consent')
    await Promise.all([press('#pr-check'),routed])
    assert.ok(await el('#pr-check').isDisabled())
    try {
      if(action==='cancel') {
        assert.ok(await el('#pr-cancel').isVisible())
        await press('#pr-cancel')
        assert.match(await text('#pr-status'),/已取消等待/)
      }
      if(action==='replace') await pick(original)
      if(action==='digest') await page.fill('#pr-expected','')
      if(action==='kind') await choose('descent')
      if(action==='close') {
        await page.keyboard.press('Escape')
        await seen(act('pathReplay')+':focus')
        await enter('pathReplay')
        await seen('#pr-kind-descent[aria-pressed="true"]')
      }
    } finally {release()}
    await done
    await empty()
    if(action==='kind'||action==='close') await choose('minima')
    await pick(buffer)
  }
  if(real) {
    for(const change of ['coordinate','matrix','conclusion','page']) {
      await pick(alter(change))
      await submit(422)
      console.log(type,'rejected after repack',change,await text('#pr-error'))
    }
  } else {
    await pick(sample('negative'))
    await submit()
    assert.match(await text('#pm-read'),/虚频/)
    await page.selectOption('#pm-mode','2')
    assert.match(await text('#pm-read'),/近简并组.*子空间/)
    await press('#pr-edit')
    await empty()
  }
  await pick(buffer)
  const fresh=await submit()
  assert.equal(fresh.sha256,hash)
  assert.equal(fresh.compared,false)
  await press('#pr-edit')
  await empty()
  await page.fill('#pr-expected','bad')
  await press('#pr-clear')
  await empty()
  assert.equal(await page.inputValue('#pr-expected'),'')
  assert.ok(!(await text('#pr-source')).includes(filename))
  await page.keyboard.press('Escape')
  await seen(act('pathReplay')+':focus')
  assert.equal(await page.inputValue('#direction'),draft)
  assert.ok(writes.every(w=>[route,parent].includes(w.path)))
  console.log(type,real?'replayed '+version+' original':fake,
    'fresh receiver, no engine, no grant, two figures, wrong type, stale response, keyboard, 320px dark and recovery')
}
module.exports.fixture=fixture
