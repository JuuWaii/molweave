// Genuine loopback requests and archive replay. The worker events in the seed are synthetic.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const fs=require('node:fs')
const {checkpoint}=require('./project-comparison.cjs')
let samples,referenceDay

module.exports=async ctx=>{
  const {page,el,go,wait,shot,resize,latest,writes,act,base,boot,type,python,env,work,reopen}=ctx
  const root='/xtb/frequencies/thermo/',a=key=>act('xtbThermo'+key),url=id=>base+'/api/projects/'+id
  const api=(action,data)=>page.request.post(url(samples.water.id)+root+action,
    {data,headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const press=(selector,key='Enter')=>el(selector).press(key)
  const read=selector=>el(selector).textContent()
  const count=selector=>page.locator(selector).count()
  const response=(action,id)=>page.waitForResponse(r=>r.url().endsWith(root+action)&&r.request().method()==='POST'&&
    (!id||r.request().postDataJSON()?.preview_id===id))
  const ready=()=>page.waitForSelector('#xt-result[aria-busy=false]',{state:'attached'})
  const noReport=async()=>assert.equal(await count('#xt-result h3,.xt-values,#xt-confirm,'+a('Download')),0)
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.ok(await el(a('Open')).evaluate(b=>document.activeElement===b))
  }
  const open=async()=>{
    await press(a('Open'))
    assert.ok(await el('#xt-sigma').evaluate(b=>document.activeElement===b))
    assert.equal(await page.inputValue('#xt-sigma'),'')
    assert.equal(await page.inputValue('#xt-t'),'298.15')
    assert.equal(await page.inputValue('#xt-p'),'101.325')
    assert.ok(await el(a('Preview')).isDisabled())
  }
  const load=async({id})=>{
    await press(act('history'))
    await page.fill('#choice-search','#'+id.slice(0,8))
    await Promise.all([page.waitForResponse(r=>r.url()===url(id)),press(act('open')+'[data-project="'+id+'"]')])
    await wait()
    await page.waitForSelector('dialog',{state:'hidden'})
    await go(3)
    await page.waitForSelector(a('Open'))
    assert.equal(await count(act('isotopeOpen')),1)
    await open()
  }
  const preview=async(key=a('Preview'))=>{
    const [res]=await Promise.all([response('preview'),press(key)])
    const v=await res.json()
    assert.equal(res.status(),200,v.error)
    await ready()
    assert.equal(await count('#xt-result h3'),1,await read('#xt-status'))
    assert.equal(await count('#xt-modes tbody tr'),v.modes.length)
    assert.ok((await read('#xt-source')).includes(v.source.source_sha256))
    assert.equal(await count('#xt-source tbody tr'),v.atom_count)
    assert.equal(await count('#xt-confirm'),Number(v.ready))
    if(v.ready) {
      assert.ok(await el(a('Download')).isDisabled())
      assert.ok(!await el('#xt-confirm').isChecked())
      const t=v.totals
      assert.deepEqual(await page.locator('.xt-values strong').allTextContents(),
        [t.zpe_kj_mol,t.u_kj_mol,t.h_kj_mol,t.g_kj_mol,t.s_j_mol_k].map(n=>n.toFixed(6)))
      assert.ok(Math.abs(t.h_kj_mol-t.u_kj_mol-8.314462618*v.conditions.temperature_k/1000)<1e-8)
      assert.ok(Math.abs(t.h_kj_mol-t.s_j_mol_k*v.conditions.temperature_k/1000-t.g_kj_mol)<1e-8)
    }
    return v
  }
  const grant=v=>({...latest(root+'preview'),preview_id:v.preview_id,confirmed:true})
  const revoked=async(id,action)=>{
    const [res]=await Promise.all([response('revoke',id),action()])
    assert.equal(res.status(),200)
    assert.deepEqual(res.request().postDataJSON(),{preview_id:id})
    assert.deepEqual(await res.json(),{revoked:true})
  }
  const download=async v=>{
    await press('#xt-confirm','Space')
    const data=grant(v)
    const [res,pending]=await Promise.all([response('download',v.preview_id),page.waitForEvent('download'),press(a('Download'))])
    assert.equal(res.status(),200)
    assert.deepEqual(latest(root+'download'),data)
    assert.equal(pending.suggestedFilename(),'MolWeave-xtb-thermo.zip')
    const file=path.join(work,type+'-thermo'+(reopen?'-reopen':'')+'.zip')
    await pending.saveAs(file)
    execFileSync(python,['-B','-c',inspect,file],{input:JSON.stringify(v),env})
    assert.equal((await api('download',data)).status(),409)
    assert.equal(await count('#xt-confirm,'+a('Download')),0)
  }
  const start=writes.length
  const audit=await checkpoint(ctx,async()=>await (await page.request.get(url(samples.water.id))).json(),referenceDay)
  const ensure=async()=>{
    await audit.verify(referenceDay)
    for(const w of writes.slice(start))
      assert.ok(['preview','revoke','download'].some(k=>w.path.endsWith(root+k)),w.path)
  }
  if(reopen) {
    assert.deepEqual(audit.snapshot.files,reopen.files)
    assert.equal((await api('download',reopen.permit)).status(),409)
    await load(samples.water)
    await page.fill('#xt-sigma','2')
    const restored=await preview()
    assert.deepEqual(restored.totals,reopen.totals)
    await download(restored)
    await close()
    await ensure()
    console.log('PASS',type,'engine-free restart, fresh report and byte-identical project')
    return
  }
  await load(samples.water)
  for(const [id,bad,good] of [['sigma','1.5','2'],['p','0','101.325'],['t','5001','298.15']]) {
    await page.fill('#xt-'+id,bad)
    assert.ok(await el(a('Preview')).isDisabled())
    await page.fill('#xt-'+id,good)
  }
  assert.equal(writes.length,start)
  const first=await preview('#xt-sigma')
  const {plan_id,run_id}=samples.water
  assert.equal(first.ready,true)
  assert.deepEqual(latest(root+'preview'),{plan_id,run_id,updated_at:audit.project.updated_at,
    temperature_k:298.15,pressure_kpa:101.325,symmetry_number:2})
  await press('#xt-result details summary')
  await shot('thermo-components')
  await press('#xt-confirm','Space')
  const old=grant(first)
  await revoked(first.preview_id,()=>page.fill('#xt-p','100'))
  await noReport()
  assert.equal((await api('download',old)).status(),409)
  const bar=await preview()
  assert.equal(bar.conditions.pressure_pa,100000)
  assert.ok(bar.totals.s_j_mol_k>first.totals.s_j_mol_k)
  await revoked(bar.preview_id,close)
  await open()
  await page.fill('#xt-sigma','2')
  // Hold an authentic response while the user edits the form. Drop its ticket only.
  let release,resolveIssued,timeout
  const issued=new Promise((resolve,reject)=>{
    resolveIssued=resolve
    timeout=setTimeout(()=>reject(Error('等待被延迟的热化学预览超时')),12000)
  })
  const gate=new Promise(resolve=>{release=resolve})
  await page.route('**'+root+'preview',async route=>{
    const res=await route.fetch()
    resolveIssued(await res.json())
    await gate
    await route.fulfill({response:res})
  },{times:1})
  await press(a('Preview'))
  const late=await issued.finally(()=>clearTimeout(timeout))
  await page.fill('#xt-t','330')
  const newer=await preview()
  await revoked(late.preview_id,release)
  assert.match(await read('#xt-result h3'),/330 K/)
  assert.equal((await api('revoke',{preview_id:newer.preview_id})).status(),200)
  await press('#xt-confirm','Space')
  const [expired]=await Promise.all([response('download',newer.preview_id),press(a('Download'))])
  assert.equal(expired.status(),409)
  await ready()
  await noReport()
  assert.equal(await page.inputValue('#xt-t'),'330')
  assert.match(await read('#xt-status'),/重新核对/)
  await page.fill('#xt-t','298.15')
  // Break only the synthetic copy after preview. A stale ZIP must not leave the page.
  const clean=await preview()
  const hessian=audit.project.files.find(f=>f.run_id===run_id&&f.path.endsWith('-hessian.json'))
  const pathToEvidence=path.join(env.MOLWEAVE_HOME,samples.water.id,'files',hessian.bundle,hessian.path)
  const bytes=fs.readFileSync(pathToEvidence)
  try {
    fs.appendFileSync(pathToEvidence,' ')
    await press('#xt-confirm','Space')
    const [damaged]=await Promise.all([response('download',clean.preview_id),press(a('Download'))])
    assert.equal(damaged.status(),409)
    await ready()
    await noReport()
  } finally {fs.writeFileSync(pathToEvidence,bytes)}
  // Shorten only the UI's timer; the still-valid local permission must be revoked.
  await page.route('**'+root+'preview',async route=>{
    const res=await route.fetch()
    await route.fulfill({response:res,json:{...await res.json(),expires_in:2}})
  },{times:1})
  const short=await preview()
  await revoked(short.preview_id,()=>press('#xt-confirm','Space'))
  await noReport()
  assert.match(await read('#xt-status'),/重新核对/)
  const fresh=await preview()
  await download(fresh)
  await close()
  await ensure()
  console.log('PASS',type,'synthetic RRHO, pressure, delayed preview, revoked and damaged-source recovery, ZIP')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  for(const kind of ['low','negative']) {
    await load(samples[kind])
    await page.fill('#xt-sigma','2')
    const blocked=await preview()
    assert.equal(blocked.ready,false)
    assert.equal(blocked.totals,null)
    assert.ok(!blocked.preview_id)
    assert.equal(await count('.xt-values,'+a('Download')),0)
    assert.match(await read('#xt-modes tbody'),kind==='low'?/低正频/:/虚频/)
    await shot('thermo-'+kind)
    await close()
  }
  await load(samples.water)
  await page.fill('#xt-sigma','2')
  await shot('thermo-form-320')
  const narrow=await preview()
  assert.deepEqual(narrow.totals,first.totals)
  await shot('thermo-result-320')
  await press('#xt-source summary')
  await press('#xt-modes summary')
  await el('#xt-modes').evaluate(x=>x.scrollIntoView({block:'start'}))
  await shot('thermo-modes-320')
  assert.equal(await el('#xt-modes .comparison-table').evaluate(x=>x.scrollWidth<=x.clientWidth+1),true)
  const leave=grant(narrow)
  await page.reload()
  await page.waitForSelector('#generate')
  assert.equal((await api('download',leave)).status(),409)
  assert.equal(await count('#xt-result'),0)
  await ensure()
  const q=latest(root+'preview')
  assert.equal((await api('preview',{...q,symmetry_number:0})).status(),422)
  const no=await api('preview',q)
  assert.equal(no.status(),200)
  const refused=grant(await no.json())
  assert.equal((await api('download',{...refused,confirmed:false})).status(),403)
  assert.equal((await api('download',refused)).status(),409)
  const orphan=await api('preview',q)
  assert.equal(orphan.status(),200)
  const permit=grant(await orphan.json())
  assert.ok(permit.preview_id)
  return {files:audit.snapshot.files,permit,totals:first.totals}
}

module.exports.seed=(python,env,day)=>{
  referenceDay=day
  samples=JSON.parse(execFileSync(python,['-B','tests/compute/xtb_thermo_fixture.py'],{env,encoding:'utf8'}))
}

const inspect=String.raw`
import csv, hashlib, io, json, sys, zipfile
v=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    files={k:z.read(k) for k in z.namelist()}
    assert {line[66:]:line[:64] for line in files["SHA256SUMS"].decode().splitlines()}=={
        k:hashlib.sha256(b).hexdigest() for k,b in files.items() if k!="SHA256SUMS"}
    doc=json.loads(files["thermo.json"])
    for key in ("totals","components","conditions","source","modes","atoms","constants","version"):
        assert doc[key]==v[key],key
    for term in (b"PRIVATE-XYZ",b"preview_id",v["preview_id"].encode()):
        assert all(term not in b for b in files.values())
    assert b"<script" not in files["report.html"].lower()
    assert v["source"]["geometry_sha256"].encode() in files["report.html"]
    rows=lambda name:list(csv.DictReader(io.StringIO(files[name].decode("utf-8-sig"))))
    assert len(rows("modes.csv"))==len(v["modes"])
    parts=rows("components.csv")
    assert len(parts)==5 and all(float(parts[-1][k])==n for k,n in v["totals"].items())
`
