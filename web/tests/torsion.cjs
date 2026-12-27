// Loopback only. Built-in butane is embedded by RDKit. Only an explicit test
// interpreter enables xTB; intercepted errors exercise the UI, never supply energies.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen})=>{
  const a=name=>act('torsion'+name),route='/torsion/',plan_id='rdkit-conformers',consent='#torsion-consent'
  const rank=n=>a('Pick')+`[data-rank="${n}"]`
  const open=i=>a('Open')+`[data-i="${i}"]`
  const hits=k=>writes.filter(w=>w.path.endsWith(route+k)).length
  const count=s=>page.locator(s).count()
  const real=Boolean(env.MW_WEB_XTB_PYTHON)&&!reopen
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const archive=async(button,name)=>{
    const [d]=await Promise.all([page.waitForEvent('download',{timeout:30000}),click(button)])
    const file=path.join(work,type+'-torsion-'+name+'.zip')
    await d.saveAs(file)
    await wait()
    return JSON.parse(execFileSync(python,['-c',`
import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    print(json.dumps({k:z.read(k).decode() for k in z.namelist()
        if k in {"SHA256SUMS","LICENSE","report.html","source.json","representative.xyz","scan.xyz","result.json","scan.svg","scan.csv"}
        or k in {"structures/scan/point.json","structures/s1/s1-original.xyz"}
        or k.endswith("/xtb-relax/torsion/change.json")
        or k.startswith(("frames/","torsion/")) and k.endswith((".xyz",".json",".csv",".log",".svg"))}))
`,file],{env,encoding:'utf8',maxBuffer:8*1024**2}))
  }
  const inspect=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const select=async(p,i,n)=>{
    await el(open(i)).press('Enter')
    assert.equal(await count(a('Pick')+'[aria-pressed=true]'),0)
    await el(rank(n)).press('Space')
    await page.waitForFunction(()=>document.querySelector('#torsion-axis')||!document.querySelector('#cf-error').textContent.includes('正在核验'))
    assert.equal(await count('#torsion-axis option'),1,await page.innerText('#cf-error'))
    assert.deepEqual(latest(route+'options'),{plan_id,source_run_id:p.results[i].run_id,rank:n})
    assert.equal(await count(consent+','+a('Inputs')),0)
    assert.match(await page.innerText('.ts-axis'),/C1–C2–C3–C4/)
  }
  const preview=async()=>{
    const v=await post(a('Preview'),route+'preview')
    await page.waitForFunction(()=>document.querySelector('#torsion-slider')||!document.querySelector('#cf-error').textContent.includes('正在逐点'))
    assert.equal(await count('#torsion-slider'),1,await page.innerText('#cf-error'))
    assert.deepEqual(latest(route+'preview'),{...latest(route+'options'),atoms:[1,2,3,4]})
    assert.equal(v.available,real)
    assert.equal(v.frames.length,12)
    assert.equal(await count(consent),Number(real))
    if(real) {
      assert.ok(await el(a('Run')).isDisabled())
      assert.ok(!await page.isChecked(consent))
    }
    return v
  }
  const handoff=env.MW_WEB_TORSION_POINT==='1'?require('./torsion-point.cjs'):null
  const tools={page,el,click,go,wait,shot,resize,post,latest,job,writes,act,base,boot,type,close,inspect,archive}
  const read=async(p,h,name)=>{
    const result=a('Result')+`[data-run-id="${h.run_id}"]`
    if(!await el(result).isVisible()) await click('#torsion-log summary')
    const v=await post(result,route+'result')
    assert.equal(await count('.ts-points tbody tr'),12,await page.innerText('#notice'))
    assert.deepEqual(latest(route+'result'),{plan_id,run_id:h.run_id})
    const ok=h.status==='success'
    assert.equal(await count(a('PointPreview')),Number(ok))
    assert.equal(await count('.ts-curve circle'),ok?12:0)
    assert.equal(await count(consent+','+a('Run')),0)
    assert.equal(v.status,h.status)
    assert.equal(v.source_run_id,h.source_run_id)
    assert.equal(v.rank,h.rank)
    assert.equal(v.rdkit_id,h.rdkit_id)
    assert.deepEqual(v.atoms,h.atoms)
    if(!ok) {
      const stop=v.frames.find(f=>f.status!=='success')
      assert.equal(+await page.inputValue('#torsion-slider'),stop.position)
      assert.deepEqual(await page.locator('.ts-points td small').allTextContents(),v.frames.map(f=>f.message))
    }
    await shot('torsion-'+name)
    await el(a('Frame')+'[data-point="8"]').press('Enter')
    assert.equal(await page.inputValue('#torsion-xyz'),v.frames[7].xyz)
    if(ok) {
      const m=Math.min(...v.frames.map(f=>f.energy_eh))
      assert.deepEqual(v.minimum_positions,v.frames.filter(f=>f.energy_eh===m).map(f=>f.position))
      for(const f of v.frames) assert.equal(f.relative_kj_mol,(f.energy_eh-m)*2625.49964)
      assert.equal(await count('.ts-curve .selected[data-point="8"]'),1)
    } else {
      assert.ok(v.frames.every(f=>f.relative_kj_mol===null))
      assert.deepEqual(v.minimum_positions,[])
      assert.match(await page.innerText('.cf-info.cf-diagnostic'),/第 \d+ 点/)
    }
    const files=await archive(a('Download'),name)
    assert.deepEqual(latest(route+'download'),{plan_id,run_id:h.run_id,preview_id:v.preview_id})
    assert.equal(!!files['scan.svg'],ok)
    assert.ok(files['scan.csv']&&files['SHA256SUMS'])
    assert.deepEqual(JSON.parse(files['result.json']).frames,v.frames)
    for(const f of v.frames) {
      const dir='frames/'+String(f.position).padStart(2,'0')+'/'
      assert.equal(files[dir+'geometry.xyz'],f.xyz)
      assert.equal(files[dir+'input.json'],f.input_json)
      assert.equal(!!files[dir+'output.log'],f.status==='success')
    }
    const downloads=hits('download')
    await el(a('Download')).evaluate(b=>{
      const now=Date.now
      try {Date.now=()=>now()+601000;b.click()} finally {Date.now=now}
    })
    assert.equal(hits('download'),downloads)
    assert.ok(await el(a('Download')).isDisabled())
    assert.equal(await count(a('PointPreview')),0)
    await el('#torsion-slider').press('Home')
    assert.equal(await page.inputValue('#torsion-xyz'),v.frames[0].xyz)
    await close()
    assert.deepEqual(await inspect(p),p)
    return v
  }
  if(reopen) {
    const {p,h,frames}=reopen
    await click(act('history'))
    await wait()
    await click(act('open')+'[data-i="'+boot.projects.findIndex(r=>r.id===p.id)+'"]')
    await wait()
    assert.equal(boot.capabilities.xtb.available,false)
    assert.deepEqual(await inspect(p),p)
    await resize(360)
    await page.emulateMedia({colorScheme:'dark'})
    assert.deepEqual((await read(p,h,'reopened')).frames,frames)
    await select(p,0,2)
    await preview()
    await close()
    assert.equal(hits('run'),0)
    console.log('PASS',type,'no-engine restart, identical history, input preview and download')
    if(handoff&&reopen.child) await handoff(tools,reopen)
    return
  }
  async function sample(p) {
    await click('[data-engine=rdkit]')
    await page.check('#consent')
    return job(p,'confirm')
  }
  let p=await sample(await plan('丁烷',plan_id))
  await go(2)
  p=await sample(p)
  assert.equal(await count(a('Open')),2)
  for(const name of ['conformerOpen','g09Open','batchOpen']) assert.ok(await count(act(name)))
  await el(open(0)).evaluate(b=>b.scrollIntoView({block:'center'}))
  await shot('torsion-entry')
  await select(p,0,2)
  await shot('torsion-axis')
  const v=await preview()
  assert.equal(v.source_run_id,p.results[0].run_id)
  assert.equal(v.rank,2)
  await shot('torsion-preview')
  await el('#cf-preview canvas').press('ArrowRight')
  await el('#torsion-slider').press('End')
  assert.equal(await page.inputValue('#torsion-xyz'),v.frames[11].xyz)
  await page.keyboard.press('ArrowLeft')
  assert.equal(await page.inputValue('#torsion-json'),v.frames[10].input_json)
  await el(a('Frame')+'[data-point="0"]').press('Enter')
  assert.equal(await page.inputValue('#torsion-xyz'),v.source_xyz)
  await el(a('Frame')+'[data-point="0"]').press('Enter')
  assert.equal(await page.inputValue('#torsion-xyz'),v.frames[10].xyz)
  const files=await archive(a('Inputs'),'inputs')
  assert.deepEqual(latest(route+'inputs'),{...latest(route+'preview'),preview_id:v.preview_id})
  assert.equal(files['representative.xyz'],v.source_xyz)
  assert.equal(files['scan.xyz'],v.frames.map(f=>f.xyz).join(''))
  assert.ok(files['scan.csv']&&files['SHA256SUMS']&&!files['scan.svg']&&!files['result.json'])
  for(const [i,f] of v.frames.entries()) {
    assert.equal(f.target_deg,-180+30*i)
    const dir='frames/'+String(i+1).padStart(2,'0')+'/'
    assert.equal(files[dir+'geometry.xyz'],f.xyz)
    assert.equal(files[dir+'input.json'],f.input_json)
  }
  if(real) await page.check(consent)
  await el(rank(1)).press('Enter')
  assert.equal(await count(consent+','+a('Inputs')),0)
  await page.waitForSelector('#torsion-axis')
  const v1=await preview()
  assert.notEqual(v.preview_id,v1.preview_id)
  assert.equal(v1.rank,1)
  await close()
  assert.ok(await count(open(0)+':focus'))
  assert.deepEqual(await inspect(p),p)
  console.log('PASS',type,'RDKit history rank 2, signed points + keyboard slider and source, 12 inputs, stale rank cleared')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await select(p,1,1)
  await preview()
  await shot('torsion-narrow')
  const sent=hits('inputs')
  await el(a('Inputs')).evaluate(b=>{
    const now=Date.now
    try {Date.now=()=>now()+601000;b.click()} finally {Date.now=now}
  })
  assert.equal(hits('inputs'),sent)
  assert.match(await page.innerText('#cf-error'),/过期/)
  assert.equal(await count(consent+','+a('Inputs')),0)
  const url=base+'/api/projects/'+p.id+route
  const corrupt=structuredClone(v1)
  corrupt.frames[2].input_json=corrupt.frames[1].input_json
  await page.route(url+'preview',req=>req.fulfill({json:corrupt}),{times:1})
  await post(a('Preview'),route+'preview')
  await page.waitForFunction(()=>document.querySelector('#cf-error').textContent.includes('不符'))
  assert.equal(await count(consent+','+a('Inputs')),0)
  let notify,release
  const issued=new Promise(done=>{notify=done}),pending=new Promise(done=>{release=done})
  await page.route(url+'preview',async req=>{
    notify()
    await pending
    await req.fulfill({json:v1}).catch(()=>{})
  },{times:1})
  await click(a('Preview'))
  await issued
  await click(rank(2))
  release()
  await page.waitForSelector('#torsion-axis')
  assert.equal(await count(consent+','+a('Inputs')),0)
  assert.equal(hits('run'),0)
  await close()
  console.log('PASS',type,'intercepted mismatched and delayed previews, expired client clock, zero submissions')
  if(!real) {
    const other=async(name,smiles)=>{
      await click(act('new'))
      await click(act('examples'))
      await click(act('example')+`[data-i="${boot.examples.findIndex(e=>e.name.includes('丁烷'))}"]`)
      await page.fill('[data-system=name]',name)
      await page.fill('[data-system=text]',smiles)
      const view=await post('#generate','/projects')
      const index=view.plans.findIndex(r=>r.id===plan_id&&r.ready)
      assert.ok(index>=0)
      await click(act('focus')+`[data-i="${index}"]`)
      const saved=await sample(await post(act('selectPlan'),'/select'))
      await click(open(0))
      assert.equal(await count(a('Pick')+'[aria-pressed=true]'),0)
      const options=await post(rank(1),route+'options')
      assert.equal(options.source_run_id,saved.results[0].run_id)
      await page.waitForFunction(()=>document.querySelector('#torsion-options').childElementCount||!document.querySelector('#cf-error').textContent.includes('正在核验'))
      assert.equal(await page.innerText('#cf-error'),'')
      return options.axes
    }
    const axes=await other('异戊烷','CC(C)CC')
    assert.equal(axes.length,2)
    assert.deepEqual(axes[0].atoms.slice(1,3),axes[1].atoms.slice(1,3))
    assert.equal(await page.inputValue('#torsion-axis'),'')
    assert.ok(await el(a('Preview')).isDisabled())
    await page.selectOption('#torsion-axis','1')
    const test=await post(a('Preview'),route+'preview')
    assert.deepEqual(test.atoms,axes[1].atoms)
    await page.waitForSelector(a('Inputs'))
    await page.selectOption('#torsion-axis','0')
    assert.equal(await count(a('Inputs')+','+consent),0)
    await shot('torsion-branch')
    await close()
    assert.deepEqual(await other('环己烷','C1CCCCC1'),[])
    assert.equal(await count(a('Preview')+','+consent),0)
    assert.match(await page.innerText('#torsion-options'),/没有可用的旋转轴/)
    await close()
    const longer=await other('正己烷','CCCCCC')
    assert.ok(longer.length>=3)
    await page.selectOption('#torsion-axis','1')
    assert.match(await page.innerText('.ts-axis'),/C3 → C4/)
    await close()
    assert.equal(hits('run'),0)
    console.log('PASS',type,'branched isopentane endpoints, ring without options, hexane axis, switched projects')
    return
  }

  await resize(390)
  await select(p,1,1)
  await preview()
  await page.check(consent)
  // Corrupt only the submitted ticket. The real server must reject it.
  await page.route(url+'run',req=>req.continue({
    postData:JSON.stringify({...req.request().postDataJSON(),preview_id:v.preview_id})
  }),{times:1})
  await post(a('Run'),route+'run',409)
  assert.match(await page.innerText('dialog'),/未启动/)
  assert.equal(await count(consent),0)
  await close()
  assert.deepEqual(await inspect(p),p)
  console.log('PASS',type,'stale ticket rejected by server, project unchanged')

  async function execute(i,n,expected,resume=false) {
    await select(p,i,n)
    const pv=await preview()
    if(resume) await page.route(base+'/api/jobs/*',req=>req.fulfill({
      status:503,json:{error:'模拟轮询中断'}
    }),{times:1})
    const before=hits('run')
    await page.check(consent)
    const [start]=await Promise.all([
      page.waitForResponse(res=>res.url().endsWith(route+'run')),
      el(a('Run')).evaluate(b=>{b.click();b.click()})
    ])
    const task=await start.json()
    assert.equal(start.status(),200,task.error)
    assert.ok(task.id&&task.torsion_batch_id&&task.project_id===p.id)
    assert.deepEqual(latest(route+'run'),{...latest(route+'preview'),preview_id:pv.preview_id,consent:true})
    if(expected==='cancelled') {
      const [reply]=await Promise.all([
        page.waitForResponse(res=>res.url().endsWith(route+'cancel')),el('#torsion-cancel').press('Enter')
      ])
      assert.equal(reply.status(),200)
      assert.deepEqual(latest(route+'cancel'),{plan_id,job_id:task.id})
    }
    if(resume) {
      await page.waitForSelector(a('Resume'))
      await el(a('Resume')).press('Enter')
    }
    await page.waitForSelector('#app:not([aria-busy])',{timeout:pv.timeout_seconds*1000+20000})
    assert.equal(hits('run'),before+1)
    const fresh=await inspect(p)
    for(const k of ['results','figures','selected_literature_ids','conformer_batches','gaussian_batches'])
      assert.deepEqual(fresh[k],p[k])
    assert.equal(fresh.torsion_batches?.length,(p.torsion_batches?.length||0)+1,await page.innerText('#notice'))
    const h=fresh.torsion_batches.at(-1)
    assert.equal(h.run_id,task.torsion_batch_id)
    assert.equal(h.status,expected,h.summary)
    assert.equal(h.rank,n)
    assert.equal(h.source_run_id,p.results[i].run_id)
    p=fresh
    const detail=await read(p,h,expected)
    assert.deepEqual(detail.frames.map(f=>f.xyz_sha256),pv.frames.map(f=>f.xyz_sha256))
    return {p,h,frames:detail.frames}
  }
  if(env.MW_WEB_TORSION_TIMEOUT==='1') {
    const record=await execute(0,2,'failed')
    assert.equal(record.frames[0].status,'success')
    assert.equal(record.frames[1].reason,'timeout')
    assert.ok(record.frames.slice(2).every(f=>f.status==='skipped'))
    console.log('PASS',type,'one verified point then simulated timeout, remaining ten skipped')
    return record
  }
  if(env.MW_WEB_TORSION_FAIL==='1') {
    const record=await execute(0,2,'failed')
    assert.ok(record.frames.slice(1).every(f=>f.status==='skipped'))
    console.log('PASS',type,'specified test interpreter lacks tblite, diagnostic only')
    return record
  }
  const stopped=await execute(1,1,'cancelled')
  assert.ok(stopped.frames.some(f=>f.status==='cancelled'))
  console.log('PASS',type,'requested actual cancellation, no curve or minimum in partial batch')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  const {h,frames}=await execute(0,2,'success',true)
  console.log('PASS',type,'real tblite, interrupted poll + resume, one submission, complete 12-point energies',
    JSON.stringify(frames.map(f=>[f.target_deg,f.energy_eh,f.relative_kj_mol])))
  await go(4)
  const report=await archive(act('export'),'project')
  const stem='torsion/'+h.run_id+'/'
  for(const k of ['scan.svg','scan.csv','source.json','frames/01/output.log']) assert.ok(report[stem+k],k)
  assert.deepEqual(JSON.parse(report[stem+'result.json']).frames,frames)
  assert.ok(!report['torsion/'+stopped.h.run_id+'/scan.svg'])
  assert.ok(!writes.some(w=>w.path.includes('/assistant')||w.path.includes('/reading')))
  console.log('PASS',type,'report contains exact 12 frames and curve, no curve in cancelled batch, no AI')
  const replay={p:await inspect(p),h,frames}
  if(handoff) {
    await go(3)
    replay.child=await handoff(tools,replay)
  }
  return replay
}
