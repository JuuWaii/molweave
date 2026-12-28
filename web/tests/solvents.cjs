// Real offline workbench and local file checks. Only MW_WEB_XTB_PYTHON
// enables real jobs. Intercepts cover stale/damaged replies, ticket replay
// and a single interrupted status read. All computed data come from the server.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const plan_id='xtb-alpb',route='/xtb/media/',sample=['water','acetonitrile']
const factor=4.3597447222060e-18*6.02214076e23/1000
function verifyZip(python,env,file,params) {
  execFileSync(python,['-B','-c',`import csv, json, sys, zipfile
from hashlib import sha256
from xml.etree import ElementTree as ET
args=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    if args.get("report"):
        for h in args["report"]:
            root="media/"+h["run_id"]+"/"
            v=json.loads(z.read(root+"summary.json"))
            assert h["media"]==v["media"] and h["completed"]==v["completed"]
            assert (root+"comparison.svg" in z.namelist())==h["complete"]
            assert v["reference"]==("gas" if h["complete"] else None)
        assert "多介质对照" in z.read("report.html").decode()
        sys.exit(0)
    v=json.loads(z.read("summary.json"))
    m=json.loads(z.read("manifest.json"))
    assert v["run_id"]==m["run_id"]==args["run_id"]
    assert v["media"]==m["media"]==args["media"]
    assert not {"system_name","updated_at","project_id","preview_id","consent"}.intersection(v)
    for line in z.read("SHA256SUMS").decode().splitlines():
        digest,key=line.split("  ",1)
        assert sha256(z.read(key)).hexdigest()==digest
    assert sha256(z.read("geometry.xyz")).hexdigest()==v["sha256"]==args["sha256"]
    for i,code in enumerate(v["media"],1):
        raw=z.read(f"{i:02d}-{code}/job.json")
        assert sha256(raw).hexdigest()==v["input_sha256"][code]
        q=json.loads(raw)
        assert q["position"]==i and q["run_id"]==v["run_id"]
        assert q["medium"]==("gas" if i==1 else "alpb") and (i==1 or q["solvent"]==code)
        assert q["charge"]==v["charge"] and q["geometry_sha256"]==v["sha256"]
    if args["mode"]=="inputs":
        assert "points" not in v and "comparison.svg" not in z.namelist()
    else:
        assert v["reference"]==args["reference"] and v["complete"]==args["complete"]
        rows=list(csv.DictReader(z.read("energies.csv").decode("utf-8-sig").splitlines()))
        assert [x["medium"] for x in rows]==v["media"]
        if v["complete"]:
            ET.fromstring(z.read("comparison.svg"))
            zero=v["points"][v["media"].index(args["reference"])]["energy_eh"]
            gas=v["points"][0]["energy_eh"]
            for p,row in zip(v["points"],rows):
                de=(p["energy_eh"]-zero)*v["kj_per_mol"]
                assert float(row["delta_reference_kj_mol"])==de==p["reference_delta_kj_mol"]
                assert float(row["delta_gas_kj_mol"])==(p["energy_eh"]-gas)*v["kj_per_mol"]
            assert len(z.read("atoms.csv").splitlines())==len(rows)*v["atom_count"]+1
        else:
            assert "comparison.svg" not in z.namelist()
            assert all(not r["delta_reference_kj_mol"] and not r["delta_gas_kj_mol"] for r in rows)
`,file],{env,input:JSON.stringify(params)})
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen,calculate})=>{
  const a=x=>act('solvent'+x),hit=action=>writes.filter(r=>r.path.endsWith(route+action)).length
  const count=s=>page.locator(s).count()
  const press=(s,key='Enter')=>el(s).press(key)
  const close=async()=>{await page.keyboard.press('Escape');await page.waitForSelector('dialog',{state:'hidden'})}
  const snap=async(selector,name)=>{
    await el(selector).evaluate(n=>n.scrollIntoView({block:'center'}))
    await shot('media-'+name)
  }
  const read=p=>fetch(base+'/api/projects/'+p.id).then(r=>r.json())
  const check=async selector=>{
    await page.waitForSelector(selector+',#sv-status.sv-error,.sv-modal .warning:visible')
    assert.ok(await count(selector),await page.innerText('.sv-modal'))
  }
  const open=async()=>{
    await press(a('Open'))
    await page.waitForSelector('#sv-picker')
    assert.ok(await el(a('Preview')).isDisabled())
    await press(a('Example'))
  }
  const media=id=>'.sv-options [data-code="'+id+'"]'
  const preview=async(p,order,available=calculate)=>{
    const v=await post(a('Preview'),route+'preview')
    await check(a('Inputs'))
    assert.deepEqual(latest(route+'preview'),{plan_id,solvents:order,updated_at:p.updated_at})
    assert.equal(v.project_id,p.id)
    assert.deepEqual(v.media,['gas',...order])
    assert.equal(v.ready,available)
    assert.equal(await count(a('Run')),Number(available))
    assert.equal(await count('#sv-consent:checked'),0)
    assert.equal(await count('.sv-itinerary span'),v.point_count)
    assert.equal(await el('.sv-provenance pre').textContent(),p.structures[0].xyz)
    assert.equal(v.xyz,p.structures[0].xyz)
    return v
  }
  const download=async(mode,v,ref='gas',name=mode)=>{
    const [file]=await Promise.all([page.waitForEvent('download'),click(mode==='report'?act('export'):a(mode==='inputs'?'Inputs':'Download'))])
    const target=path.join(work,type+'-media-'+name+'.zip')
    await file.saveAs(target)
    await wait()
    if(mode==='report') return verifyZip(python,env,target,{report:v.media_runs})
    assert.equal(file.suggestedFilename(),'MolWeave-media-'+mode+'.zip')
    assert.deepEqual(latest(route+(mode==='inputs'?'inputs':'download')),{plan_id,updated_at:v.updated_at,run_id:v.run_id,
      ...mode==='inputs'?{preview_id:v.preview_id,solvents:v.solvents}:{reference:ref}})
    verifyZip(python,env,target,{mode,run_id:v.run_id,media:v.media,sha256:v.sha256,reference:v.complete?ref:null,complete:v.complete})
  }
  const view=async(p,i)=>{
    if(i!==p.media_runs.length-1&&!await count('.sv-history details[open]')) await press('.sv-history summary')
    const v=await post(a('View')+'[data-i="'+i+'"]',route+'view')
    await check(a('Download'))
    assert.deepEqual(latest(route+'view'),{plan_id,updated_at:p.updated_at,run_id:p.media_runs[i].run_id})
    assert.equal(await count('#sv-reference'),Number(v.complete))
    return v
  }
  if(reopen) {
    const {p}=reopen
    await click(act('history'))
    await click(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    assert.deepEqual(await read(p),p)
    if(p.media_runs?.length) {
      const v=await view(p,0)
      assert.deepEqual(v.points,reopen.first.points)
      await page.selectOption('#sv-reference','water')
      await download('results',v,'water','reopened')
      await close()
      assert.equal(await count('.pair-report'),1)
      await go(2)
    }
    await open()
    const fresh=await preview(p,sample,false)
    await download('inputs',fresh,'gas','offline')
    await close()
    assert.equal(hit('run'),0)
    assert.deepEqual(await read(p),p)
    console.log('PASS',type,'restart without an engine, restored',p.media_runs?.length||0,'independent batches, no reused authorization')
    return
  }

  let p=await plan('聚醚锂与乙腈溶剂对照',plan_id)
  assert.equal(p.solvent,'乙腈')
  assert.equal(await count(a('Open')),1)
  assert.equal(await count(act('pairPreview')),1)
  await snap('.sv-entry','entry')
  await open()
  await press(media('water'),'Space')
  assert.ok(await el(a('Preview')).isDisabled())
  await press(media('water'),'Space')
  const up=a('Move')+'[data-code="water"][data-move="-1"]'
  await press(up)
  assert.deepEqual(await page.locator('.sv-order [data-medium]').evaluateAll(items=>items.map(e=>e.dataset.medium)),sample)
  assert.equal(hit('preview'),0)
  await snap('.sv-pick','pick')
  const v=await preview(p,sample)
  await el('.sv-review canvas').press('ArrowRight')
  await snap('.sv-review','preview')
  if(calculate) {
    assert.ok(await el(a('Run')).isDisabled())
    await page.check('#sv-consent')
  }
  await download('inputs',v)
  assert.equal(await count('#sv-consent:checked'),0)
  await press(a('Edit'))
  assert.equal(await count('#sv-consent,'+a('Inputs')),0)
  await press(a('Clear'))
  const all=Object.keys(boot.alpb_solvents).reverse()
  assert.equal(all.length,8)
  for(const id of all) await press(media(id))
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await snap('.sv-options','choices-narrow')
  const full=await preview(p,all)
  await snap('.sv-review .sv-itinerary','narrow')
  assert.equal(full.point_count,9)
  await download('inputs',full,'gas','nine-inputs')
  const attempts=hit('inputs')
  await el(a('Inputs')).evaluate(b=>{
    const now=Date.now
    try{Date.now=()=>now()+601000;b.click()}finally{Date.now=now}
  })
  await page.waitForSelector('#sv-status.sv-error')
  assert.equal(hit('inputs'),attempts)
  assert.equal(await count('#sv-consent,'+a('Inputs')),0)
  await close()
  await resize(1350)
  await page.emulateMedia({colorScheme:'light'})
  await open()
  const url=base+'/api/projects/'+p.id+route
  await page.route(url+'preview',r=>r.fulfill({json:{...v,media:['gas',...sample.slice().reverse()]}}),{times:1})
  await post(a('Preview'),route+'preview')
  await page.waitForSelector('#sv-status.sv-error')
  assert.equal(await count('#sv-consent,'+a('Inputs')),0)
  let issued,release
  const request=new Promise(done=>{issued=done}),finish=new Promise(done=>{release=done})
  await page.route(url+'preview',async r=>{issued();await finish;await r.fulfill({json:v}).catch(()=>{})},{times:1})
  await click(a('Preview'))
  await request
  await press(media('dmso'))
  release()
  await close()
  assert.ok(await count(a('Open')+':focus'))
  assert.equal(hit('run'),0)
  assert.deepEqual(await read(p),p)
  console.log('PASS',type,'ordered 2 and 8 media, keyboard, 320px dark, real ZIP checks, expiry, mismatched and late preview, no run')
  if(!calculate) return {p}

  // Before any real submission, replay an expired preview against the real
  // service. Q includes a new, unrelated run ID. It must never run.
  await open()
  await preview(p,sample,true)
  await page.check('#sv-consent')
  await page.route(url+'run',r=>r.continue({postData:JSON.stringify({...r.request().postDataJSON(),preview_id:v.preview_id})}),{times:1})
  await post(a('Run'),route+'run',409)
  await page.waitForSelector('#sv-status.sv-error')
  assert.equal(await count('#sv-consent'),0)
  await close()
  assert.deepEqual(await read(p),p)

  async function execute(order,{cancel=false,interrupt=false}={}) {
    const prev=p
    await open()
    if(order!==sample) {
      await click(a('Clear'))
      for(const id of order) await click(media(id))
    }
    const current=await preview(p,order,true)
    assert.ok(await el(a('Run')).isDisabled())
    await press('#sv-consent','Space')
    const n=hit('run')
    const refresh=page.waitForResponse(r=>r.url()===base+'/api/projects/'+p.id&&r.request().method()==='GET',{timeout:60000})
    const [started]=await Promise.all([page.waitForResponse(r=>r.url()===url+'run'),el(a('Run')).evaluate(b=>{b.click();b.click()})])
    const task=await started.json()
    assert.equal(started.status(),200,task.error)
    assert.equal(task.media_run_id,current.run_id)
    assert.equal(hit('run'),n+1)
    assert.deepEqual(latest(route+'run'),{...latest(route+'preview'),consent:true,preview_id:current.preview_id,run_id:current.run_id})
    if(interrupt&&['queued','running'].includes(task.status)) {
      const poll=base+'/api/jobs/'+task.id
      await page.route(poll,r=>r.fulfill({status:503,json:{error:'测试模拟 · 一次状态读取失败'}}),{times:1})
      await page.waitForSelector(a('Resume'))
      await wait()
      assert.equal(await count(a('Run')+',#sv-consent'),0)
      const [retry]=await Promise.all([page.waitForResponse(r=>r.url()===poll),press(a('Resume'))])
      assert.equal((await retry.json()).media_run_id,current.run_id)
      assert.equal(hit('run'),n+1)
      console.log('PASS',type,'one simulated status interruption, recovered original job without another run')
    }
    if(cancel) {
      await page.waitForSelector('#sv-cancel:enabled')
      const [stopped]=await Promise.all([page.waitForResponse(r=>r.url()===url+'cancel'),press('#sv-cancel')])
      assert.equal(stopped.status(),200)
      assert.deepEqual(latest(route+'cancel'),{plan_id,job_id:task.id})
    }
    p=await (await refresh).json()
    await wait()
    const last=p.media_runs.at(-1)
    assert.equal(last.run_id,task.media_run_id)
    assert.equal(last.status,cancel?'cancelled':'success',last.message)
    assert.deepEqual(last.media,current.media)
    assert.ok(cancel?last.completed<last.point_count:last.completed===order.length+1)
    assert.equal(last.sha256,current.sha256)
    assert.deepEqual(p.media_runs.slice(0,-1),prev.media_runs||[])
    for(const k of ['solvent','systems','structures','results','figures','selected_literature_ids'])
      assert.deepEqual(p[k],prev[k])
    assert.equal(await count(a('View')),p.media_runs.length)
    assert.equal(await count(act('interpret')),0)
    const record=await view(p,p.media_runs.length-1)
    assert.equal(record.complete,!cancel)
    return record
  }

  const first=await execute(sample)
  assert.equal(first.versions.tblite,'0.8.0')
  assert.equal(first.points.length,3)
  assert.equal(first.charge,1)
  assert.equal(first.atom_count,24)
  assert.equal(await page.inputValue('#sv-reference'),'gas')
  assert.equal(await count('.sv-bars button'),3)
  await snap('#sv-chart','chart')
  const actions=writes.length
  await page.selectOption('#sv-reference','acetonitrile')
  await press('.sv-bars [data-i="1"]','Space')
  const text=await el('#sv-point').innerText()
  assert.match(text,/水 − 乙腈/)
  assert.ok(text.includes(String(first.points[1].energy_eh)))
  await press('#sv-energies summary')
  const rows=await page.locator('#sv-values tr:has(td)').evaluateAll(rr=>rr.map(r=>[...r.querySelectorAll('td')].map(t=>Number(t.textContent))))
  const points=first.points
  const same=(a,b)=>Math.abs(a-b)<1e-8
  for(const [i,[e,gas,delta]] of rows.entries()) {
    assert.equal(e,points[i].energy_eh)
    assert.ok(same(gas,(e-points[0].energy_eh)*factor))
    assert.ok(same(delta,(e-points[2].energy_eh)*factor))
  }
  assert.equal(rows.length,3)
  assert.equal(rows[2][2],0)
  await press('#sv-values [data-i="0"]')
  assert.equal(await count('.sv-bars [data-i="0"][aria-pressed=true]'),1)
  await snap('#sv-chart','reference')
  assert.equal(writes.length,actions)
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await snap('#sv-chart','bars-dark')
  await press('.sv-bars [data-i="2"]')
  await press('.sv-atoms summary')
  assert.equal(await count('.sv-atoms tbody tr'),first.atom_count)
  assert.ok(await el('.sv-atoms tbody').evaluate((table,charges)=>
    Array.from(table.rows).every((r,i)=>Number(r.cells[2].title)===charges[i]),points[2].atomic_charges_e))
  await snap('#sv-point','atoms-dark')
  await download('results',first,'acetonitrile')
  assert.deepEqual(latest(route+'download'),{plan_id,updated_at:p.updated_at,reference:'acetonitrile',run_id:first.run_id})
  await close()
  await resize(1360)
  await page.emulateMedia({colorScheme:'light'})
  assert.deepEqual(await read(p),p)
  console.log('PASS',type,'actual tblite 0.8.0, fixed polyether Li, gas/water/acetonitrile, E_h',points.map(x=>x.energy_eh),
    'delta gas kJ/mol',points.map(x=>x.delta_kj_mol),'change zero locally, table, 24 atoms, ZIP hashes and CSV, no AI')
  const second=await execute([...sample].reverse(),{interrupt:true})
  assert.notEqual(first.run_id,second.run_id)
  for(const row of second.points) {
    const ref=points.find(x=>x.medium===row.medium)
    assert.ok(same(ref.energy_eh,row.energy_eh))
  }
  await close()
  console.log('PASS',type,'actual reverse order',second.media,second.points.map(x=>x.energy_eh))
  const bad={...second,updated_at:p.updated_at,run_id:first.run_id}
  await page.route(url+'view',r=>r.fulfill({json:bad}),{times:1})
  await press('.sv-history summary')
  await click(a('View')+'[data-i="0"]')
  await page.waitForSelector(a('Retry'))
  assert.equal(await count('#sv-reference,'+a('Download')),0)
  await press(a('Retry'))
  await check(a('Download'))
  assert.equal(await page.inputValue('#sv-reference'),'gas')
  await close()
  const cancel=await execute(all,{cancel:true})
  assert.ok(cancel.completed<cancel.points.length)
  assert.ok(cancel.points.every(x=>x.delta_kj_mol===null))
  assert.equal(await count('#sv-chart,#sv-number,#sv-values'),0)
  await snap('.sv-diagnosis','cancel')
  await download('results',cancel,'gas','cancelled')
  await close()
  await snap('.sv-history','history')
  console.log('PASS',type,'rejected crossed run, actual cancellation and diagnostic ZIP, no invented differences')
  await go(2)
  await post(act('pairPreview'),'/xtb/alpb/preview')
  await page.check('#pair-consent')
  const old=await job(p,'pairRun')
  assert.deepEqual(old.media_runs,p.media_runs)
  assert.equal(old.results.at(-1).engine,'xtb-alpb')
  assert.equal(await count('.pair-report'),1)
  await go(4)
  await download('report',old)
  assert.ok(!writes.some(x=>x.path.includes('/assistant')||x.path.includes('/literature')))
  console.log('PASS',type,'existing ALPB pair and three distinct media runs coexist, ZIP report retains gas references and diagnostics')
  return {p:old,first}
}
