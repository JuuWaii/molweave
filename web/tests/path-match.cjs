// Read-only matching. A supplied PySCF receipt comes from the test operator.
// All G09 outputs below are synthetic print fixtures, never Gaussian results.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const {pathToFileURL}=require('node:url')
const reveal=require('./file-tools.cjs')
const end=require('./end-replay.cjs')
const exchange=require('./path-exchange.cjs')
const gaussian=require('./path-g09.cjs')
const digest=b=>createHash('sha256').update(b).digest('hex')
const fake='合成格式测试，未执行 Gaussian。'
const warning='合成交互夹具，未计算电子能。'
const sentinel='PRIVATE_TEST_129'
const replay='/api/end-replay/check',handoff='/api/end-replay/exchange'
const g09='/api/path-g09/',api='/api/path-match/'

// An explicit UI fixture for race injection and machines with no original.
// Never save it, submit it to the real service or treat it as calculation data.
function fixture(v,files,n=0,methods=['pyscf','g09']) {
  const methodKeys=['xtb',...methods],kj=4.3597447222060e-18*6.02214076e23/1000
  const map=(keys,fn)=>Object.fromEntries(keys.map(k=>[k,fn(k)]))
  const pair=['A','peak','B'],atoms=v.descent.peak.atoms
  const g=gaussian.example(v,pair).result
  const reports=methods.map((method,i)=>({method,version:v.version,index:i+1,sha256:digest(files[i]),
    synthetic:method==='g09',engine:method==='g09'?'Gaussian 09 Rev. D.01':'PySCF 2.15.0'}))
  const frames=v.exchange.frames.map((f,i)=>{
    const eh={xtb:String(f.energy_eh)}
    if(methods.includes('pyscf')) eh.pyscf=String([-11,-10.99,-10.999][i])
    if(methods.includes('g09')) eh.g09=g.frames[i].energy_printed_eh
    return {...f,xyz_sha256:digest('xyz'+i),eh,cycles:map(methods,()=>2),
      evidence_sha256:map(methods,k=>digest(k+i))}
  })
  const values=(a,b)=>map(methodKeys,k=>(frames[a].eh[k]-frames[b].eh[k])*kj)
  frames.forEach((f,i)=>f.relative=values(i,0))
  const differences=[[2,0],[1,0],[1,2]].map(([a,b])=>{
    const d=values(a,b)
    return {left:pair[a],right:pair[b],values:d,shifts:map(methods,k=>d[k]-d.xtb),
      g09_minus_pyscf:methods.length===2?d.g09-d.pyscf:null}
  })
  const orders=map(methodKeys,k=>[...frames].sort((a,b)=>a.eh[k]-b.eh[k]).map(f=>f.role))
  return {preview_id:String(n).padStart(32,'M'),expires_in:600,result:{sha256:v.sha256,package_version:v.package_version,
    descent_zip_sha256:v.descent.sha256,assignment:v.result.assignment,atoms_count:atoms.length,electrons:g.electrons,
    synthetic:methods.includes('g09'),reports,frames,differences,orders,near_zero_kj_mol:1,
    order_changed:differences.some(d=>methods.some(k=>Math.sign(d.values[k])!==Math.sign(d.values.xtb))),
    warnings:[warning,'有差值小于 1 kJ/mol'],limits:[warning],interpretation:warning}}
}

const alter=String.raw`
import io,hashlib,sys,zipfile
source=io.BytesIO(sys.stdin.buffer.read())
with zipfile.ZipFile(source) as z:
    infos=z.infolist()
    members={i.filename:z.read(i) for i in infos}
old=members['report.html']
new=old.replace(b'<body>',b'<body>PRIVATE_TEST_129',1)
if new==old:
    new=old+b'PRIVATE_TEST_129'
members['report.html']=new
members['SHA256SUMS']=members['SHA256SUMS'].replace(hashlib.sha256(old).hexdigest().encode(),hashlib.sha256(new).hexdigest().encode())
assert hashlib.sha256(new).hexdigest().encode() in members['SHA256SUMS']
out=io.BytesIO()
with zipfile.ZipFile(out,'w') as z:
    for i in infos:
        z.writestr(i,members[i.filename])
sys.stdout.buffer.write(out.getvalue())
`

async function makeReport(ctx,press,seen,wait,file) {
  const {page,python,env,work,type}=ctx
  const hand=path.join(work,type+'-inputs.zip')
  await press('#px-open')
  await seen('#px-scene canvas')
  const [first,download]=await Promise.all([wait(handoff),page.waitForEvent('download'),press('#px-save')])
  assert.equal(first.status(),200)
  await download.saveAs(hand)
  await press('#px-open')
  const data=JSON.parse(execFileSync(python,['-B','-c',gaussian.generate,hand],{env,encoding:'utf8'}))
  await press('#pg-open')
  await page.setInputFiles('#pg-logs',[2,0,1].map(i=>({name:sentinel+i+'.log',mimeType:'text/plain',buffer:Buffer.from(data[i],'base64')})))
  await press('#pg-consent','Space')
  const [res]=await Promise.all([wait(g09+'preview'),press('#pg-check')])
  assert.equal(res.status(),200)
  assert.ok((await res.json()).result.synthetic)
  await seen('#pg-title:focus')
  await press('#pg-share','Space')
  const [reply,save]=await Promise.all([wait(g09+'download'),page.waitForEvent('download'),press('#pg-save')])
  assert.equal(reply.status(),200)
  await save.saveAs(file)
  await seen('#pg-saved:focus')
  await press('#pg-open')
  return fs.readFileSync(file)
}

module.exports=async ctx=>{
  const {page,el,act,type,work,env,boot,reopen,matchFiles,base,shot,python,writes,resize}=ctx
  const real=!!(matchFiles.source||env.MW_WEB_XTB_PYTHON)
  if(!real) assert.ok(!matchFiles.pyscf&&!matchFiles.foreign,'Choose the matching original before using archive test files')
  if(!reopen&&real&&!matchFiles.source) assert.ok((await end(ctx)).real)
  if(reopen) assert.ok(!boot.capabilities.xtb.available&&!boot.capabilities.pyscf.available)
  const name=x=>path.join(work,type+'-FORMAT-ONLY-'+x)
  const source=real?fs.readFileSync(matchFiles.source||path.join(work,type+'-sender.zip')):Buffer.from(warning)
  const press=(s,key='Enter')=>el(s).press(key),seen=s=>page.waitForSelector(s)
  const none=async s=>assert.equal(await page.locator(s).count(),0,s)
  const text=s=>el(s).textContent()
  const wait=(url,id)=>page.waitForResponse(r=>r.url()===base+url&&(!id||r.request().postDataJSON().preview_id===id))
  const shotAt=async(s,file)=>{
    await el(s).evaluate(x=>x.scrollIntoView({block:'start'}))
    await shot('match-'+file)
  }
  const before=writes.length
  const n=k=>writes.filter(x=>x.path===api+k).length
  const zip=buffer=>({name:sentinel+'.zip',mimeType:'application/zip',buffer})
  const pick=files=>page.setInputFiles('#pmt-files',files.map(zip))
  const select=async files=>{
    const count=n('preview')
    await pick(files)
    await seen('#pmt-consent:focus')
    await none('#pmt-result,#pmt-save')
    assert.ok(!await el('#pmt-consent').isChecked()&&await el('#pmt-check').isDisabled())
    assert.ok(!(await text('#pmt-panel')).includes(sentinel))
    await press('#pmt-consent','Space')
    assert.equal(n('preview'),count)
  }
  function verify(res,files,id) {
    const req=res.request(),h=req.headers(),all=[source,...files]
    assert.equal(h['content-type'],'application/octet-stream')
    assert.equal(h['x-molweave-sizes'],all.map(b=>b.length).join(','))
    assert.equal(h['x-molweave-sha256'],digest(source))
    assert.equal(h['x-molweave-check'],'confirm')
    assert.equal(h['x-molweave-export'],id?'confirm':undefined)
    assert.equal(h['x-molweave-preview'],id)
    assert.ok(!h['content-disposition']&&!JSON.stringify(h).includes(sentinel))
    if(type!=='webkit') assert.ok(req.postDataBuffer().equals(Buffer.concat(all)))
  }
  async function submit(files,status=200) {
    await select(files)
    const [res]=await Promise.all([wait(api+'preview'),press('#pmt-check')])
    assert.equal(res.status(),status,res.status()===status?'':(await res.text()).slice(0,160))
    verify(res,files)
    if(status!==200) {
      await seen('#pmt-error:focus')
      assert.ok((await text('#pmt-error')).length>2&&!(await text('#pmt-error')).includes(sentinel))
      await none('#pmt-result,#pmt-save')
      return
    }
    await seen('#pmt-title:focus,#pmt-error:focus')
    assert.ok(await el('#pmt-result').isVisible(),await text('#pmt-error'))
    const v=await res.json(),r=v.result
    assert.equal(r.sha256,digest(source))
    assert.equal(r.reports.length,files.length)
    for(const x of r.reports) assert.equal(x.sha256,digest(files[x.index-1]))
    assert.ok(await el('#pmt-save').isDisabled()&&!await el('#pmt-share').isChecked())
    return v
  }
  await reveal(page,act('pathReplay'))
  await press(act('pathReplay'))
  await press('#pr-kind-minima')
  await page.setInputFiles('#pr-zip',zip(source))
  if(!real) await page.route('**'+replay,r=>r.fulfill({json:exchange.fixture(source)}),{times:1})
  await press('#pr-consent','Space')
  const [start]=await Promise.all([wait(replay),press('#pr-check')])
  assert.equal(start.status(),200)
  await seen('#pr-title:focus')
  const original=await start.json()
  for(const id of ['px','pg','pp','pmt']) assert.ok(await el('#'+id+'-open').isVisible())
  const archive=name('G09.zip')
  const external=real?(reopen?fs.readFileSync(archive):await makeReport(ctx,press,seen,wait,archive)):Buffer.from(fake)
  const local=matchFiles.pyscf&&fs.readFileSync(matchFiles.pyscf)
  const files=local?(reopen?[local,external]:[external,local]):[external]
  assert.equal(n('preview'),0)
  if(!reopen) await shotAt('#pr-title','actions')
  await press('#pmt-open')
  if(!reopen) {
    for(const invalid of [[external,external,external],[Buffer.alloc(0)],[Buffer.alloc(2**21+1)]]) {
      await pick(invalid)
      await seen('#pmt-error:focus')
      assert.ok(await el('#pmt-consent').isDisabled())
    }
    assert.equal(n('preview'),0)
    if(real) {
      await submit([external,external],422)
      await submit([external.subarray(0,-30)],422)
      const altered=execFileSync(python,['-B','-c',alter],{input:external,env})
      await submit([altered],422)
      if(matchFiles.foreign) await submit([fs.readFileSync(matchFiles.foreign)],422)
      const single=await submit([local||external])
      assert.equal(single.result.reports[0].method,local?'pyscf':'g09')
      const [revoked]=await Promise.all([wait(api+'revoke',single.preview_id),press('#pmt-open')])
      assert.equal(revoked.status(),200)
      await none('#pmt-result,#pmt-save')
      await press('#pmt-open')
      assert.ok(await el('#pmt-consent').isDisabled())
      console.log('PASS duplicate, truncated, edited HTML with recomputed checksum, single archive, revoke. Foreign ZIP tested:',!!matchFiles.foreign)
    }
  }
  async function save(files,preview,target) {
    const before=n('download')
    await press('#pmt-share','Space')
    assert.equal(n('download'),before)
    const [reply,download]=await Promise.all([wait(api+'download'),page.waitForEvent('download'),press('#pmt-save')])
    assert.equal(reply.status(),200)
    verify(reply,files,preview.preview_id)
    assert.equal(download.suggestedFilename(),'MW-path-match.zip')
    await download.saveAs(target)
    const hash=digest(fs.readFileSync(target))
    assert.equal(hash,reply.headers()['x-molweave-zip-sha256'])
    await seen('#pmt-saved:focus')
    await none('#pmt-save,#pmt-share')
    return hash
  }
  let hash
  if(real) {
    const v=await submit(files),r=v.result
    assert.equal(r.synthetic,true)
    assert.match(await text('#pmt-title'),/合成格式测试/)
    assert.deepEqual(r.reports.map(x=>x.index),!local?[1]:reopen?[1,2]:[2,1])
    assert.deepEqual(r.reports.map(x=>x.method),local?['pyscf','g09']:['g09'])
    assert.equal(n('download'),0)
    if(!reopen) {
      await shotAt('#pmt-title','summary')
      await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
      await resize(320)
      await shotAt('#pmt-title','summary-320')
      await press('#pmt-gaps>summary')
      for(const d of r.differences) for(const x of [...Object.values(d.values),...Object.values(d.shifts),d.g09_minus_pyscf])
        if(x!==null) assert.ok((await text('#pmt-gaps')).includes(String(x)))
      await press('#pmt-evidence>summary')
      for(const f of r.frames) {
        const id='#pmt-point-'+f.frame
        await press(id+'>summary')
        for(const x of [...Object.values(f.eh),...Object.values(f.evidence_sha256),f.xyz_sha256])
          assert.ok((await text(id)).includes(String(x)))
      }
      await shotAt('#pmt-point-0','evidence-320')
    }
    const target=name(reopen?'second.zip':'first.zip')
    hash=await save(files,v,target)
    if(!reopen) {
      await inspect(ctx,target,r,name)
      const headers={Origin:base,'X-MolWeave-Token':boot.token,'Content-Type':'application/octet-stream',
        'X-MolWeave-Sizes':[source,...files].map(b=>b.length).join(','),'X-MolWeave-SHA256':r.sha256,
        'X-MolWeave-Check':'confirm','X-MolWeave-Export':'confirm','X-MolWeave-Preview':v.preview_id}
      const denied=await page.request.post(base+api+'download',{data:Buffer.concat([source,...files]),headers,maxRedirects:0})
      assert.equal(denied.status(),409)
      await denied.dispose()
      if(local) {
        // Replace the dual selection, including the synthetic G09 evidence.
        const single=await submit([local]),r=single.result
        const nativeName=ext=>path.join(work,type+'-pyscf-only-'+ext)
        assert.doesNotMatch(await text('#pmt-result'),/G09|Gaussian/)
        assert.equal((await text('#pmt-title')).includes('合成'),r.synthetic)
        assert.deepEqual(r.reports.map(x=>x.method),['pyscf'])
        await shotAt('#pmt-title','pyscf-only-320')
        await save([local],single,nativeName('review.zip'))
        await inspect(ctx,nativeName('review.zip'),r,nativeName)
      }
    } else {
      assert.equal(hash,reopen.hash)
      console.log('PASS',type,'no engines after restart, byte-identical download',r.package_version,r.assignment,r.reports.map(x=>x.method),hash,fake)
    }
  }
  if(!reopen) await races({page,press,wait,seen,none,text,pick,submit,select,shotAt,resize,original})
  await page.keyboard.press('Escape')
  await seen(act('pathReplay')+':focus')
  assert.ok(writes.slice(before).every(w=>[replay,handoff,...[g09,api].flatMap(u=>['preview','download','revoke'].map(k=>u+k))].includes(w.path)))
  return {hash,real}
}
module.exports.fixture=fixture

async function inspect({python,env,page},archive,result,name) {
  const script=String.raw`
import json,zipfile,sys,csv,hashlib
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree
v=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    names=z.namelist()
    assert len(set(names))==len(names)==14 and not z.testzip()
    assert not any(n.lower().endswith(('.zip','.log','.out','.gjf','.js','.py')) for n in names)
    sums={name:h for h,name in (s.split('  ',1) for s in z.read('SHA256SUMS').decode().splitlines())}
    assert sums=={n:hashlib.sha256(z.read(n)).hexdigest() for n in names if n!='SHA256SUMS'}
    for n in names:
        assert not any(k in z.read(n) for k in [b'PRIVATE_TEST_',b'/Users/',b'preview_id',b'task_id',b'Entering Gaussian System'])
    j=json.loads(z.read('comparison.json'))
    assert j['synthetic']==v['synthetic'] and j['schema']=='molweave.path-match/1' and j['relative_to']=='A'
    assert j['reports']==[{k:x for k,x in r.items() if k!='index'} for r in v['reports']]
    for k in v.keys()-{'reports'}:
        assert j[k]==v[k],k
    f={row['role']:row for row in j['frames']}
    table=list(csv.DictReader(z.read('frames.csv').decode('utf-8-sig').splitlines()))
    assert len(table)==3*(len(j['reports'])+1)
    for row in table:
        point=f[row['role']]
        key=row['method']
        assert Decimal(point['eh'][key])==Decimal(row['energy_eh'])
        assert point['relative'][key]==float(row['relative_to_A_kj_mol'])
        assert point['evidence_sha256'].get(key,'')==row['output_sha256']
    assert len(list(csv.DictReader(z.read('differences.csv').decode('utf-8-sig').splitlines())))==3
    for d in j['differences']:
        for k,x in d['values'].items():
            a,b=[Decimal(f[d[y]]['eh'][k]) for y in ('left','right')]
            assert abs(float((a-b)*Decimal(str(j['eh_to_kj_mol'])))-x)<1e-9
        if len(j['reports'])==2:
            assert abs(d['values']['g09']-d['values']['pyscf']-d['g09_minus_pyscf'])<1e-9
    svg=z.read('comparison.svg')
    assert ElementTree.fromstring(svg).tag.endswith('svg')
    for body,path in [(z.read('report.html'),sys.argv[2]),(svg,sys.argv[3])]:
        assert ('合成' in body.decode())==v['synthetic']
        assert not any(b in body.lower() for b in [b'<script',b'<object',b'<iframe',b'href=',b'onload='])
        Path(path).write_bytes(body)
    print('PASS ZIP 14 entries, original precision, signs, evidence hashes, no raw inputs. Synthetic:',v['synthetic'])
`
  const html=name('report.html'),figure=name('comparison.svg')
  execFileSync(python,['-B','-c',script,archive,html,figure],{env,input:JSON.stringify(result),stdio:['pipe','inherit','inherit']})
  const ctx=await page.context().browser().newContext({javaScriptEnabled:false})
  try {
    const tab=await ctx.newPage(),other=[]
    const urls=[html,figure].map(f=>pathToFileURL(f).href)
    await tab.route('**/*',r=>{
      if(urls.includes(r.request().url())) return r.continue()
      other.push(r.request().resourceType())
      return r.abort()
    })
    for(const url of urls) {
      await tab.goto(url)
      assert.equal((await tab.locator('html,svg').first().textContent()).includes('合成'),result.synthetic)
      assert.equal(await tab.locator('script,object,iframe,embed').count(),0)
      assert.ok(await tab.locator('svg').count()>=1)
      if(url===urls[0]) assert.ok(await tab.locator('table').count()>=1)
      await tab.screenshot({path:name(url===urls[0]?'offline.png':'figure.png')})
    }
    assert.deepEqual(other,[])
  } finally {await ctx.close()}
}

async function races({page,press,wait,seen,none,text,pick,submit,select,shotAt,resize,original}) {
  const files=[Buffer.from(warning),Buffer.from(fake)]
  const check='#pmt-check',save='#pmt-save'
  let downloads=0,count=0,started,resume,mode='held'
  page.on('download',()=>downloads++)
  const pending=new Promise(resolve=>started=resolve),held=new Promise(resolve=>resume=resolve)
  const revoke=id=>wait(api+'revoke',id)
  await page.route('**'+api+'revoke',r=>r.fulfill({json:{revoked:true}}))
  await page.route('**'+api+'preview',async r=>{
    const x=fixture(original,files,++count)
    if(mode==='wrong') x.result.reports[1].sha256=digest('other')
    if(mode==='expired') x.expires_in=1
    if(mode==='held') {started();await held}
    await r.fulfill({json:x})
  })
  await page.route('**'+api+'preview',r=>r.fulfill({status:408,json:{error:'本机未能及时收齐文件。'}}),{times:1})
  await select(files)
  await press(check)
  await seen('#pmt-error:focus')
  assert.match(await text('#pmt-error'),/未能及时收齐文件/)
  await select(files)
  await Promise.all([pending,press(check)])
  await press('#pmt-cancel')
  await none('#pmt-result,#pmt-save')
  mode='normal'
  const current=await submit(files)
  const late=revoke(fixture(original,files,1).preview_id)
  resume()
  await late
  await seen('#pmt-result')
  await Promise.all([revoke(current.preview_id),press('#pmt-clear')])
  await none('#pmt-result,#pmt-save')
  for(mode of ['wrong','expired']) {
    await select(files)
    await Promise.all([revoke(fixture(original,files,count+1).preview_id),press(check)])
    await seen('#pmt-error:focus')
    assert.match(await text('#pmt-error'),mode==='wrong'?/不符/:/过期/)
    await none('#pmt-result,#pmt-save')
  }
  mode='normal'
  const first=await submit(files)
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await resize(320)
  await shotAt('#pmt-title','mock-320')
  await page.route('**'+api+'download',r=>r.fulfill({status:200,body:Buffer.from('invalid response headers')}),{times:1})
  await press('#pmt-share','Space')
  await Promise.all([revoke(first.preview_id),press(save)])
  await seen('#pmt-error:focus')
  await none('#pmt-result,#pmt-save')
  const next=await submit(files)
  let sent,release,done
  const ready=new Promise(resolve=>sent=resolve),gate=new Promise(resolve=>release=resolve),finished=new Promise(resolve=>done=resolve)
  await page.route('**'+api+'download',async r=>{
    sent()
    await gate
    try {await r.fulfill({status:409,json:{error:'旧响应'}})} catch {} finally {done()}
  },{times:1})
  await press('#pmt-share','Space')
  await Promise.all([ready,press(save)])
  try {
    await Promise.all([revoke(next.preview_id),pick([files[0],Buffer.from('changed')])])
  } finally {release()}
  await finished
  assert.equal(await text('#pmt-error'),'')
  await none('#pmt-result,#pmt-save')
  assert.equal(downloads,0)
  const last=await submit(files)
  await Promise.all([revoke(last.preview_id),press('#pr-edit')])
  await none('#pmt-panel,#pmt-result,#pmt-save')
  console.log('PASS',warning,'canceled late preview, exact revoke, expiry, 408, response headers, same name replacement, recovery')
}
