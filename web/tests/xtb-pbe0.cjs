// Real loopback, job control, archive review and ZIP. Synthetic water gradients
// and RKS logs only. The restarted service has neither engine nor fixture.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const fs=require('node:fs')
const path=require('node:path')
const {pathToFileURL}=require('node:url')
const rrho='/xtb/frequencies/thermo-pair/',ref=rrho+'pbe0/'
const svp='def2-SVP',tzvp='def2-TZVP'
const near=(x,y)=>assert.ok(Math.abs(x-y)<1e-8,x+' != '+y)
let samples

function snapshot(dir) {
  return fs.readdirSync(dir,{recursive:true}).sort().filter(k=>fs.statSync(path.join(dir,k)).isFile())
    .map(k=>[k,createHash('sha256').update(fs.readFileSync(path.join(dir,k))).digest('hex')])
}

module.exports=async ctx=>{
  const {page,el,go,wait,shot,resize,latest,writes,act,base,boot,type,python,env,work,reopen}=ctx
  const {a,b}=samples,home=env.MOLWEAVE_HOME
  const start=writes.length,project=r=>path.join(home,r.id)
  const originals=()=>[snapshot(project(a)).filter(([k])=>k.split(path.sep)[0]!=='xtb-pbe0-local'),snapshot(project(b))]
  const files=originals()
  const verify=()=>{
    assert.deepEqual(originals(),files)
    for(const w of writes.slice(start)) {
      assert.ok(w.path.startsWith('/api/projects/'+a.id+rrho),w.path)
      assert.doesNotMatch(JSON.stringify(w.body),/"(?:atoms|energy_eh|command|path|coords|python)":/i)
    }
  }
  const xb=k=>act('xb'+k),open=act('xtbThermoOpen'),history=act('xtbRefineHistory')
  const press=(s,k='Enter')=>el(s).press(k)
  const read=s=>el(s).textContent()
  const absent=async s=>assert.equal(await page.locator(s).count(),0,s)
  const idle=()=>page.waitForSelector('#xb-body[aria-busy=false]',{state:'attached'})
  const response=(key,id)=>page.waitForResponse(r=>r.url().endsWith(key)&&r.request().method()==='POST'&&
    (!id||r.request().postDataJSON().preview_id===id))
  const invoke=async(s,key,code=200)=>{
    const [res]=await Promise.all([response(key),press(s)])
    const v=await res.json()
    assert.equal(res.status(),code,key+' '+(v.error||''))
    return v
  }
  const url=base+'/api/projects/'+a.id
  const post=(action,data)=>page.request.post(url+ref+action,
    {data,headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const revoke=async(v,fn,prefix=ref)=>{
    const [res]=await Promise.all([response(prefix+'revoke',v.preview_id),fn()])
    assert.deepEqual(res.request().postDataJSON(),{preview_id:v.preview_id})
    assert.equal(res.status(),200)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector(open+':focus')
    await absent('#xb-delta,#xb-consent')
  }
  const pair=async(other=b)=>{
    await page.fill('#xt-sigma','2')
    await invoke(act('xtbPairOpen'),rrho+'list')
    await page.locator(act('xtbPairChoose')).filter({hasText:other.run_id}).press('Enter')
    await page.fill('#xp-sigma','2')
    const v=await invoke(act('xtbPairPreview'),rrho+'preview')
    assert.ok(v.ready)
    await page.waitForSelector('#xp-g')
    await press(act('xtbRefineOpen'))
    assert.equal(await page.inputValue('#xb-basis'),'')
    assert.ok(await el(xb('Preview')).isDisabled())
    assert.ok(!(await page.isChecked('#xb-comparable')))
    assert.ok((await read('#xb-body')).includes(other.run_id))
    for(const id of ['A','B']) {
      await press('#xb-'+id+' > summary')
      await page.waitForSelector('#xb-'+id+' canvas')
      await press('#xb-'+id+' > summary')
    }
    await page.selectOption('#xb-basis',svp)
    assert.ok(await el(xb('Preview')).isDisabled())
    await press('#xb-comparable','Space')
    return v
  }
  const plan=async(v,basis=svp)=>{
    const p=await invoke(xb('Preview'),ref+'preview')
    await idle()
    assert.deepEqual(latest(ref+'preview'),{...latest(rrho+'preview'),pair_id:v.preview_id,basis,comparable:true})
    assert.equal(p.settings.basis,basis)
    assert.equal(p.ready,!reopen,p.detail)
    assert.equal(p.a.source.source_sha256,v.a.source.source_sha256)
    assert.equal(p.b.source.source_sha256,v.b.source.source_sha256)
    assert.ok((await read('#xb-plan')).includes(basis),await read('#xb-status'))
    assert.match(await read('#xb-plan'),/512 MB/)
    if(!reopen) {
      assert.ok(await el(xb('Run')).isDisabled())
      assert.ok(!(await page.isChecked('#xb-consent')))
    }
    return p
  }
  const launch=async p=>{
    await press('#xb-consent','Space')
    const job=await invoke(xb('Run'),ref+'run')
    assert.deepEqual(latest(ref+'run'),{...latest(ref+'preview'),preview_id:p.preview_id,confirmed:true})
    assert.equal(job.project_id,a.id)
    return job
  }
  const check=async(v,id)=>{
    await idle()
    assert.equal(v.batch_id,id)
    assert.equal(v.direction,'B-A')
    assert.equal(v.a.source.run_id,a.run_id)
    assert.equal(v.b.source.run_id,b.run_id)
    assert.equal(v.points.length,2)
    assert.ok(v.points.every(p=>p.converged&&p.versions.numpy==='1.synthetic'))
    const d=k=>v.rows.find(r=>r.key===k).delta
    near(d('pbe0'),(v.points[1].energy_eh-v.points[0].energy_eh)*v.eh_to_kj_mol)
    near(d('shift'),d('pbe0')-d('xtb'))
    near(d('pbe0_zpe'),d('pbe0')+d('zpe'))
    near(d('pbe0_g'),d('pbe0')+d('g'))
    assert.ok(await el('#xb-delta').isVisible(),await read('#xb-status'))
    assert.equal(await read('#xb-delta'),(d('pbe0')>0?'+':'')+d('pbe0').toFixed(6)+' kJ/mol')
    assert.ok(await el(xb('Download')).isDisabled())
    assert.ok(!(await page.isChecked('#xb-share')))
    await press('#xb-values > summary')
    const values=await page.locator('[data-xb-value] td').evaluateAll(cells=>cells.map(td=>td.title))
    assert.deepEqual(values,v.rows.flatMap(r=>[r.a,r.b,r.delta].map(n=>String(n??''))))
    await press('#xb-values > summary')
    await press('#xb-values + details > summary')
    const evidence=await read('#xb-values + details')
    for(const point of v.points) {
      assert.ok(evidence.includes(point.input_sha256))
      assert.ok(evidence.includes(point.output_sha256))
      assert.ok(evidence.includes(point.result_sha256))
    }
    await press('#xb-values + details > summary')
    return v
  }
  const reread=async id=>{
    const v=await invoke(xb('Result')+'[data-batch="'+id+'"]',ref+'result')
    return check(v,id)
  }
  const share=async(v,name)=>{
    await press('#xb-share','Space')
    const [file]=await Promise.all([page.waitForEvent('download'),response(ref+'download',v.preview_id)
      .then(async r=>{if(!r.ok()) assert.fail((await r.json()).error)}),press(xb('Download'))])
    assert.equal(file.suggestedFilename(),'MolWeave-xtb-pbe0.zip')
    const dest=path.join(work,type+'-xtb-pbe0-'+name+'.zip')
    await file.saveAs(dest)
    const permit={...latest(ref+'result'),preview_id:v.preview_id,confirmed:true}
    assert.deepEqual(latest(ref+'download'),permit)
    assert.equal((await post('download',permit)).status(),409)
    await absent('#xb-share,'+xb('Download'))
    const report=execFileSync(python,['-B','-c',inspect,dest],{env,input:JSON.stringify({v,omit:[a.id,b.id,v.preview_id,home]})})
    if(reopen) await offline(page,dest,report,v)
  }
  const load=async r=>{
    await press(act('history'))
    await page.fill('#choice-search','#'+r.id.slice(0,8))
    await Promise.all([page.waitForResponse(res=>res.url()===base+'/api/projects/'+r.id),
      press(act('open')+'[data-project="'+r.id+'"]')])
    await wait()
    await page.waitForSelector('dialog',{state:'hidden'})
    await go(3)
    await press(open)
  }
  await load(a)
  if(reopen) {
    assert.deepEqual(files,reopen.files)
    assert.equal((await post('download',reopen.permit)).status(),409)
    await resize(320)
    await page.emulateMedia({colorScheme:'dark'})
    const v=await pair()
    const p=await plan(v)
    assert.equal(p.preview_id,null)
    assert.match(await read('#xb-plan'),/未配置可用的本机 PySCF/)
    await absent('#xb-consent,'+xb('Run'))
    await shot('pbe0-no-engine')
    await press(xb('Back'))
    const [list]=await Promise.all([invoke(history,ref+'history'),response(rrho+'revoke',v.preview_id)])
    assert.equal(list.history.filter(r=>r.status==='success').length,1)
    await shot('pbe0-history')
    const result=await reread(reopen.permit.batch_id)
    assert.deepEqual(result.rows,reopen.rows)
    await press('#xb-values > summary')
    await shot('pbe0-values')
    await press('#xb-values > summary')
    await el('#xb-body h3').scrollIntoViewIfNeeded()
    await shot('pbe0-reopened')
    await share(result,'reopened')
    await close()
    assert.equal(latest(ref+'run'),undefined)
    verify()
    // The old B must not display A's history, even for identically named projects.
    const since=writes.length
    await load(b)
    const other=await invoke(history,ref+'history')
    assert.deepEqual(other,{active:null,history:[],max_runs:16})
    await press(xb('Back'))
    const reverse=await pair(a)
    assert.deepEqual(reverse.a.source,v.b.source)
    assert.deepEqual(reverse.b.source,v.a.source)
    const reversed=await plan(reverse)
    assert.equal(reversed.preview_id,null)
    assert.equal(latest(ref+'preview').other.project_id,a.id)
    await absent('#xb-consent,#xb-delta,'+xb('Run'))
    await revoke(reverse,close,rrho)
    assert.deepEqual(originals(),files)
    for(const w of writes.slice(since)) {
      assert.ok(w.path.startsWith('/api/projects/'+b.id+rrho))
      assert.ok(['history','list','preview','revoke'].includes(w.path.split('/').pop()))
    }
    return
  }
  const initial=await invoke(history,ref+'history')
  assert.deepEqual(initial,{active:null,history:[],max_runs:16})
  await press(xb('Back'))
  // An older plan arriving after a basis change cannot replace the newer one.
  const v=await pair()
  let send,release,timeout
  const issued=new Promise((resolve,reject)=>{
    send=resolve
    timeout=setTimeout(()=>reject(Error('未取得延期的两点预览')),12000)
  })
  const gate=new Promise(resolve=>{release=resolve})
  await page.route('**'+ref+'preview',async route=>{
    const res=await route.fetch()
    send(await res.json())
    await gate
    await route.fulfill({response:res})
  },{times:1})
  await press(xb('Preview'))
  const late=await issued.finally(()=>clearTimeout(timeout))
  await page.selectOption('#xb-basis',tzvp)
  const current=await plan(v,tzvp)
  await revoke(late,release)
  assert.match(await read('#xb-plan'),/def2-TZVP/)
  await revoke(current,()=>press(xb('Back')))
  await page.waitForSelector(act('xtbRefineOpen')+':focus')
  await revoke(v,()=>page.fill('#xt-p','100'),rrho)
  await absent('#xp-g,#xb-consent,#xb-entry')
  const changed=await invoke(act('xtbPairPreview'),rrho+'preview')
  assert.equal(changed.a.conditions.pressure_kpa,100)
  await press(act('xtbRefineOpen'))
  await page.selectOption('#xb-basis',svp)
  await press('#xb-comparable','Space')
  await page.route('**'+ref+'preview',async route=>{
    const res=await route.fetch()
    await route.fulfill({response:res,json:{...await res.json(),expires_in:2}})
  },{times:1})
  const short=await plan(changed)
  await revoke(short,()=>press('#xb-consent','Space'))
  await absent('#xb-consent,'+xb('Run'))
  assert.match(await read('#xb-status'),/过期/)
  // An invalidated RRHO ticket forces a new pair review, not another run click.
  const revoked=await page.request.post(url+rrho+'revoke',{data:{preview_id:changed.preview_id},
    headers:{Origin:base,'X-MolWeave-Token':boot.token}})
  assert.equal(revoked.status(),200)
  await invoke(xb('Preview'),ref+'preview',409)
  await page.waitForSelector(act('xtbPairPreview')+':focus')
  await absent('#xb-consent,#xp-g,#xb-entry')
  assert.equal(await page.inputValue('#xt-p'),'100')
  const replaced=await invoke(act('xtbPairPreview'),rrho+'preview')
  await press(act('xtbRefineOpen'))
  await page.selectOption('#xb-basis',svp)
  await press('#xb-comparable','Space')
  const old=await plan(replaced)
  await press('#xb-consent','Space')
  await revoke(old,()=>page.selectOption('#xb-basis',tzvp))
  await absent('#xb-consent,'+xb('Run'))
  const fresh=await plan(replaced,tzvp)
  assert.equal(latest(ref+'run'),undefined)
  await shot('pbe0-consent')
  const hold=path.join(home,'hold-pbe0')
  fs.writeFileSync(hold,'Pause the synthetic worker only')
  try {
    const job=await launch(fresh)
    await page.waitForSelector('#xb-job')
    await close()
    await press(open)
    const list=await invoke(history,ref+'history')
    assert.equal(list.active.id,job.id)
    const [later,cancelled]=await Promise.all([response(ref+'history'),invoke(xb('Cancel'),ref+'cancel')])
    assert.equal(cancelled.cancelled,true)
    assert.equal(latest(ref+'cancel').job_id,job.id)
    const record=(await later.json()).history[0]
    assert.equal(record.status,'failed')
    assert.equal(record.batch_id,job.xtb_pbe0_run_id)
    await idle()
    assert.match(await read('#xb-status'),/不展示部分差值/)
    await absent('#xb-delta,'+xb('Result'))
  } finally {fs.unlinkSync(hold)}
  await press(xb('Back'))
  const second=await pair()
  const rejected=await plan(second)
  const denied={...latest(ref+'preview'),preview_id:rejected.preview_id,confirmed:false}
  assert.equal((await post('run',denied)).status(),403)
  // The server discarded both tickets on rejection. A stale click cannot run.
  await press('#xb-consent','Space')
  await invoke(xb('Run'),ref+'run',409)
  await idle()
  await absent('#xb-delta,#xb-consent,#xp-g')
  const unchanged=await invoke(xb('History'),ref+'history')
  assert.equal(unchanged.active,null)
  assert.equal(unchanged.history.length,1)
  await press(xb('Back'))
  await page.waitForSelector(act('xtbPairPreview')+':focus')
  const recheck=await invoke(act('xtbPairPreview'),rrho+'preview')
  await press(act('xtbRefineOpen'))
  await page.selectOption('#xb-basis',svp)
  await press('#xb-comparable','Space')
  const next=await plan(recheck)
  const [res,job]=await Promise.all([response(ref+'result'),launch(next)])
  assert.equal(res.status(),200)
  const completed=await check(await res.json(),job.xtb_pbe0_run_id)
  await shot('pbe0-result')
  await share(completed,'first')
  const id=completed.batch_id
  await invoke(xb('History'),ref+'history')
  const again=await reread(id)
  const folder=path.join(project(a),'xtb-pbe0-local')
  const transcript=path.join(folder,fs.readdirSync(folder).find(n=>n.startsWith(id+'-')),'B-output.log')
  const bytes=fs.readFileSync(transcript)
  try {
    fs.appendFileSync(transcript,'changed')
    await press('#xb-share','Space')
    await invoke(xb('Download'),ref+'download',409)
    await idle()
    await absent('#xb-delta,#xb-share')
    assert.ok(await read('#xb-status'))
    await shot('pbe0-rejected')
  } finally {fs.writeFileSync(transcript,bytes)}
  await invoke(xb('History'),ref+'history')
  const restored=await reread(id)
  assert.notEqual(restored.preview_id,again.preview_id)
  await revoke(restored,()=>press(xb('History')))
  // Damage B's frequency original independently of A's stored PBE0 transcript.
  const source=JSON.parse(fs.readFileSync(path.join(project(b),'project.json')))
  const h=source.files.find(f=>f.run_id===b.run_id&&f.path.endsWith('-hessian.json'))
  const file=path.join(project(b),'files',h.bundle,h.path)
  const saved=fs.readFileSync(file)
  try {
    fs.appendFileSync(file,' ')
    await invoke(xb('Result')+'[data-batch="'+id+'"]',ref+'result',409)
    await idle()
    await absent('#xb-delta,#xb-share')
    assert.ok(await read('#xb-status'))
  } finally {fs.writeFileSync(file,saved)}
  await invoke(xb('History'),ref+'history')
  await revoke(await reread(id),close)
  const q=latest(ref+'result')
  const unspent=await (await post('result',q)).json()
  assert.ok(unspent.preview_id)
  verify()
  return {permit:{...q,preview_id:unspent.preview_id,confirmed:true},rows:completed.rows,files}
}

async function offline(page,dest,report,v) {
  // Only the checked HTML is written to a fixed test location, with scripts disabled.
  const file=dest+'.html',url=pathToFileURL(file).href,external=[]
  const ctx=await page.context().browser().newContext({javaScriptEnabled:false,viewport:{width:320,height:844}})
  try {
    fs.writeFileSync(file,report,{flag:'wx'})
    await ctx.route('**/*',r=>r.request().url()===url?r.continue():r.abort())
    ctx.on('request',r=>{if(r.url()!==url) external.push(r.resourceType())})
    const reader=await ctx.newPage()
    await reader.goto(url)
    assert.equal(await reader.locator('script,iframe,object').count(),0)
    assert.ok(await reader.locator('svg').first().isVisible())
    const text=await reader.locator('body').textContent()
    assert.ok(text.includes(v.batch_id)&&text.includes(v.settings.basis)&&text.includes('B−A'))
    for(const p of v.points) assert.ok(text.includes(p.input_sha256)&&text.includes(p.output_sha256))
    assert.equal(await reader.locator('h1').count(),1)
    assert.equal(await reader.locator('svg rect').count(),4)
    await reader.screenshot({path:dest+'-offline.png'})
    assert.ok(await reader.evaluate(()=>document.documentElement.scrollWidth<=321))
    assert.deepEqual(external,[])
  } finally {await ctx.close()}
}

module.exports.seed=(python,env)=>{
  samples=JSON.parse(execFileSync(python,['-B','tests/compute/xtb_thermo_pair_fixture.py'],{env,encoding:'utf8'}))
}

const inspect=String.raw`
import csv, hashlib, io, json, sys, zipfile
data=json.load(sys.stdin)
v=data['v']
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    hashes={k:hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist() if k!='SHA256SUMS'}
    assert z.read('SHA256SUMS').decode()==''.join(f'{hashes[k]}  {k}\n' for k in sorted(hashes))
    doc=json.loads(z.read('comparison.json'))
    assert all(doc[k]==v[k] for k in ('settings','points','rows','a','b','record_sha256','batch_id','direction'))
    assert 'preview_id' not in doc and 'expires_in' not in doc
    for p in v['points']:
        prefix=p['side']+'/'
        assert hashes[prefix+'job.json']==p['input_sha256']
        assert hashes[prefix+'output.log']==p['output_sha256']
        assert hashes[prefix+'result.json']==p['result_sha256']
        job=json.loads(z.read(prefix+'job.json'))
        side=v[p['side'].lower()]
        assert job['atoms']==[[a['element'],a['xyz_angstrom']] for a in side['atoms']]
        assert job['source_run_id']==side['source']['run_id']
        assert json.loads(z.read(prefix+'result.json'))['energy_eh']==p['energy_eh']
    rows=list(csv.DictReader(io.StringIO(z.read('comparison.csv').decode('utf-8-sig'))))
    assert len(rows)==9
    for r,q in zip(rows,v['rows']):
        assert r['key']==q['key'] and r['unit']==q['unit'] and float(r['delta'])==q['delta']
    html=z.read('report.html').decode()
    assert 'PBE0' in html and 'kJ/mol' in html and '<script' not in html.lower()
    for f in z.namelist():
        assert all(key.encode() not in z.read(f) for key in data['omit'])
    sys.stdout.buffer.write(z.read('report.html'))
`
