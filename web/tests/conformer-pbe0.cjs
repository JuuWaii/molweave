// Workbench + real RDKit and optional explicitly configured PySCF, all on loopback.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const sha=s=>createHash('sha256').update(s).digest('hex')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen})=>{
  const a=name=>act('conformer'+name),r='/conformer-pbe0/',plan_id='rdkit-conformers'
  const run=r+'run',pv=r+'preview',consent='#conformer-consent'
  const rank=n=>a('Pick')+`[data-rank="${n}"]`
  const frame=i=>a('Frame')+`[data-frame="${i}"]`
  const open=i=>a('Open')+`[data-i="${i}"]`
  const result=rid=>a('Result')+`[data-run-id="${rid}"]`
  const count=s=>page.locator(s).count()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const snap=async(s,name)=>{
    await el(s).evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('conformer-'+name)
  }
  const inspect=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const nRuns=()=>writes.filter(w=>w.path.endsWith(run)).length
  const archive=async(button,name)=>{
    const [d]=await Promise.all([page.waitForEvent('download',{timeout:30000}),click(button)])
    const archive=path.join(work,type+'-conformer-'+name+'.zip')
    await d.saveAs(archive)
    await wait()
    return JSON.parse(execFileSync(python,['-c',`
import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    print(json.dumps({k:z.read(k).decode() for k in z.namelist() if k in {"SHA256SUMS","README.txt","manifest.json","LICENSE","comparison.csv","comparison.svg","result.json"} or
        (k.startswith("frames/") or "conformer-pbe0/" in k) and k.endswith((".xyz",".json",".csv",".log",".svg"))}))
`,archive],{env,encoding:'utf8',maxBuffer:8*1024**2}))
  }
  const readResult=async(p,h,name)=>{
    const v=await post(result(h.run_id),r+'result')
    assert.deepEqual(latest(r+'result'),{plan_id,run_id:h.run_id})
    assert.equal(v.source_run_id,h.source_run_id)
    assert.equal(v.run_id,h.run_id)
    assert.equal(v.status,h.status)
    assert.deepEqual(v.ranks,h.ranks)
    assert.ok(await el('.cf-report').isVisible(),await page.innerText('#notice'))
    const ok=h.status==='success',compare=ok&&h.ranks.length>1
    assert.equal(await count('.cf-chart'),Number(compare))
    assert.equal(await count('.cf-line[data-position]'),compare?h.ranks.length:0)
    for(const [i,f] of v.frames.entries()) {
      assert.equal(f.rank,h.ranks[i])
      assert.equal(f.position,i+1)
      if(compare) {
        const [ff,qm]=await page.locator(`.cf-line[data-position="${i+1}"] span[title]`).allTextContents()
        assert.equal(+ff,+f.mmff_relative_kj_mol.toPrecision(6))
        assert.equal(+qm,+f.pbe0_relative_kj_mol.toPrecision(6))
      } else assert.equal(f.pbe0_relative_kj_mol,null)
    }
    await snap('.cf-report',name)
    const files=await archive(a('Download'),name)
    assert.deepEqual(latest(r+'download'),{plan_id,run_id:h.run_id,preview_id:v.preview_id})
    assert.equal(!!files['comparison.svg'],compare)
    assert.ok(files['comparison.csv']&&files['SHA256SUMS'])
    assert.deepEqual(JSON.parse(files['result.json']).frames,v.frames)
    await close()
    assert.deepEqual(await inspect(p),p)
    return {files,v}
  }
  const request=(p,i,ranks)=>({plan_id,source_run_id:p.results[i].run_id,ranks})
  const preview=async(p,i,ranks,available)=>{
    const v=await post(a('Preview'),pv)
    await page.waitForFunction(()=>document.querySelector('#cf-preview canvas')||document.querySelector('#cf-error').textContent&&!document.querySelector('#cf-error').textContent.includes('正在核对'))
    assert.ok(await el('#cf-preview canvas').isVisible(),await page.innerText('#cf-error'))
    assert.deepEqual(latest(pv),request(p,i,ranks))
    assert.deepEqual(v.ranks,ranks)
    assert.equal(v.available,available)
    assert.equal(await count(consent),Number(available))
    assert.equal(await count(a('Run')),Number(available))
    if(available) {
      assert.equal(await el(a('Run')).isDisabled(),true)
      assert.equal(await page.isChecked(consent),false)
    }
    assert.equal(v.timeout_seconds,ranks.length*300)
    return v
  }
  const select=async(i,ranks)=>{
    await el(open(i)).press('Enter')
    assert.ok(await el(a('Preview')).isDisabled())
    assert.equal(await count(a('Pick')+'[aria-pressed=true]'),0)
    for(const n of ranks) await el(rank(n)).press('Space')
    assert.match(await page.innerText('#cf-order'),new RegExp(ranks.join(' → ')))
  }
  if(reopen) {
    const {p,record}=reopen
    await click(act('history'))
    await wait()
    await click(act('open')+'[data-i="'+boot.projects.findIndex(r=>r.id===p.id)+'"]')
    await wait()
    assert.deepEqual(await inspect(p),p)
    assert.equal(boot.capabilities.pyscf.available,false)
    const old=await readResult(p,record,'reopened')
    assert.deepEqual(old.v.frames,reopen.frames)
    await select(0,[2,1])
    await preview(p,0,[2,1],false)
    await close()
    assert.equal(nRuns(),0)
    console.log('PASS reloaded without PySCF, reviewed and downloaded the exact chosen batch, opened original frames without executing')
    return
  }
  const real=Boolean(env.MW_WEB_PYSCF_PYTHON)
  const sample=async p=>{
    await click('[data-engine=rdkit]')
    await page.check('#consent')
    const done=await job(p,'confirm')
    assert.ok(done.results.at(-1).representative_count>=2)
    return done
  }
  let p=await sample(await plan('丁烷',plan_id))
  await go(2)
  p=await sample(p)
  assert.equal(p.results.length,2)
  await snap(open(0),'entry')
  await select(0,[2,1])
  await snap('#cf-order','choose')
  const v=await preview(p,0,[2,1],real)
  assert.equal(v.frames[0].source_run_id,p.results[0].run_id)
  await snap('#cf-preview','preview')
  await el('#cf-preview canvas').press('ArrowRight')
  await el(frame(1)).press('Enter')
  assert.match(await page.innerText('.cf-current'),/批内 2 · 代表 1/)
  await click('.cf-files summary')
  assert.deepEqual(await page.locator('.cf-files textarea').evaluateAll(nodes=>nodes.map(n=>n.value)),[v.frames[1].xyz,v.frames[1].input_json])
  await click(frame(0))
  const inputs=await archive(a('Inputs'),'inputs')
  assert.deepEqual(latest(r+'inputs'),{...request(p,0,[2,1]),preview_id:v.preview_id})
  for(const f of v.frames) {
    const names='frames/0'+f.position+'/'
    assert.equal(inputs[names+'geometry.xyz'],f.xyz)
    assert.equal(sha(f.xyz),f.xyz_sha256)
    assert.equal(inputs[names+'input.json'],f.input_json)
    assert.equal(JSON.parse(f.input_json).rank,f.rank)
  }
  assert.ok(inputs['manifest.json']&&inputs['SHA256SUMS']&&inputs['LICENSE']&&!inputs['result.json'])
  if(real) await page.check(consent)
  await click(rank(2))
  assert.equal(await count(consent+','+a('Inputs')),0)
  assert.ok(await el('#cf-error').isVisible())
  const single=await preview(p,0,[1],real)
  assert.equal(single.frames.length,1)
  assert.notEqual(single.preview_id,v.preview_id)
  await close()
  assert.ok(await el(open(0)).evaluate(e=>e===document.activeElement))
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await select(1,[1,2])
  await snap('#cf-order','mobile-choose')
  const other=await preview(p,1,[1,2],real)
  assert.notEqual(other.source_run_id,v.source_run_id)
  await snap('#cf-preview','mobile-preview')
  await click(frame(1))
  await click('.cf-files summary')
  await snap('.cf-files','mobile-json')
  await click(a('Clear'))
  assert.equal(await count(consent+','+a('Run')),0)
  assert.ok(await el(a('Preview')).isDisabled())
  await close()
  assert.deepEqual(await inspect(p),p)
  assert.equal(nRuns(),0)
  console.log('PASS two genuine RDKit sources, explicit 2 → 1, keyboard, XYZ + JSON inputs ZIP, cleared selection, mobile dark, no implicit runs')

  // A held preview for a different source must never repopulate the editor.
  const url=base+'/api/projects/'+p.id
  let issue,release
  const sent=new Promise(done=>{issue=done}),pending=new Promise(done=>{release=done})
  await select(1,[1])
  await page.route(url+pv,async req=>{
    issue()
    await pending
    await req.fulfill({json:single}).catch(()=>{})
  },{times:1})
  await click(a('Preview'))
  await sent
  await click(rank(2))
  release()
  await page.waitForTimeout(80)
  assert.equal(await count(a('Inputs')+','+consent),0)
  await post(a('Preview'),pv)
  await page.waitForSelector('#cf-preview canvas')
  // The clock advances only for the button click. No server refresh or download.
  const filesSent=writes.filter(w=>w.path.endsWith(r+'inputs')).length
  await el(a('Inputs')).evaluate(b=>{
    const now=Date.now
    try { Date.now=()=>now()+601000;b.click() } finally { Date.now=now }
  })
  assert.match(await page.innerText('#cf-error'),/过期/)
  assert.equal(writes.filter(w=>w.path.endsWith(r+'inputs')).length,filesSent)
  assert.equal(await count(a('Run')+','+consent),0)
  const changed=structuredClone(other)
  changed.frames[0].input_json=other.frames[1].input_json
  await page.route(url+pv,req=>req.fulfill({json:changed}),{times:1})
  await post(a('Preview'),pv)
  await page.waitForFunction(()=>document.querySelector('#cf-error').textContent.includes('不符'))
  assert.equal(await count(a('Inputs')+','+consent),0)
  await close()
  console.log('PASS intercepted late preview, expired clock, inconsistent input blocked, no stale actions')
  if(!real) return

  // Replace only the preview ID in transit, proving that the real server
  // rejects a stale authorization and returns to a recoverable state.
  await select(1,[1])
  await preview(p,1,[1],true)
  await page.check(consent)
  await page.route(url+run,req=>req.continue({
    postData:JSON.stringify({...req.request().postDataJSON(),preview_id:single.preview_id})
  }),{times:1})
  await post(a('Run'),run,409)
  assert.match(await page.innerText('dialog'),/未启动/)
  assert.equal(await count(consent),0)
  await close()
  assert.deepEqual(await inspect(p),p)
  console.log('PASS old preview replay rejected by real endpoint, project unchanged')

  await resize(390)
  const execute=async(v,stop,resume=false)=>{
    if(resume) await page.route(base+'/api/jobs/*',req=>req.fulfill({
      status:503,json:{error:'测试模拟查询中断，不重新提交'}
    }),{times:1})
    const before=nRuns()
    const id=p.id
    await page.check(consent)
    const [start]=await Promise.all([
      page.waitForResponse(res=>res.url().endsWith(run)),
      el(a('Run')).evaluate(b=>{b.click();b.click()})
    ])
    const task=await start.json()
    assert.equal(start.status(),200,task.error)
    assert.ok(task.id&&task.conformer_batch_id&&task.project_id===id)
    assert.deepEqual(latest(run),{plan_id,source_run_id:v.source_run_id,ranks:v.ranks,preview_id:v.preview_id,consent:true})
    assert.equal(nRuns(),before+1)
    if(stop) {
      const [cancel]=await Promise.all([
        page.waitForResponse(res=>res.url().endsWith(r+'cancel')),click('#cf-cancel')
      ])
      assert.equal(cancel.status(),200)
      assert.deepEqual(latest(r+'cancel'),{plan_id,job_id:task.id})
    } else await snap('#cf-progress','running')
    if(resume) {
      await Promise.all([
        page.waitForResponse(res=>res.url().endsWith('/api/jobs/'+task.id)&&res.status()===200),
        el(a('Resume')).press('Enter')
      ])
      assert.equal(nRuns(),before+1)
    }
    await page.waitForSelector('#app:not([aria-busy])',{timeout:v.timeout_seconds*1000+20000})
    const fresh=await inspect(p)
    assert.deepEqual(fresh.results,p.results)
    assert.deepEqual(fresh.figures,p.figures)
    assert.deepEqual(fresh.selected_literature_ids,p.selected_literature_ids)
    assert.equal(fresh.conformer_batches?.length,(p.conformer_batches?.length||0)+1)
    const h=fresh.conformer_batches.at(-1)
    assert.equal(h.run_id,task.conformer_batch_id)
    assert.equal(h.source_run_id,v.source_run_id)
    assert.deepEqual(h.ranks,v.ranks)
    assert.equal(h.status,stop?'cancelled':env.MW_WEB_CONFORMER_FAIL==='1'?'failed':'success',JSON.stringify(h))
    p=fresh
    return h
  }
  if(env.MW_WEB_CONFORMER_FAIL==='1') {
    await select(0,[2,1])
    const record=await execute(await preview(p,0,[2,1],true),false)
    const {v}=await readResult(p,record,'failed')
    assert.deepEqual(v.frames.map(f=>f.status),['failed','skipped'])
    assert.ok(v.frames.every(f=>f.energy_eh===null&&f.mmff_relative_kj_mol===null&&f.pbe0_relative_kj_mol===null))
    console.log('PASS unavailable installation caught after consent, failed + skipped, ZIP lacks comparison plot')
    return {p,record,frames:v.frames}
  }
  await select(1,[1])
  const cancelled=await execute(await preview(p,1,[1],true),true)
  const diagnostic=await readResult(p,cancelled,'cancelled')
  assert.equal(diagnostic.v.frames[0].status,'cancelled')
  console.log('PASS explicit real job cancellation, controlled diagnostic ZIP without chart, no relative energies')

  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await select(0,[2,1])
  const chosen=await preview(p,0,[2,1],true)
  await snap(consent,'consent')
  const record=await execute(chosen,false,true)
  await snap('#conformer-log','history')
  assert.equal(await count('.cf-report'),0)
  const checked=await readResult(p,record,'results')
  const frames=checked.v.frames
  for(const [i,f] of frames.entries()) {
    const dir='frames/0'+(i+1)+'/'
    assert.equal(f.xyz_sha256,chosen.frames[i].xyz_sha256)
    assert.equal(f.rdkit_id,chosen.frames[i].rdkit_id)
    assert.equal(checked.files[dir+'geometry.xyz'],chosen.frames[i].xyz)
    assert.equal(checked.files[dir+'input.json'],chosen.frames[i].input_json)
    assert.ok(checked.files[dir+'output.log']&&f.cycles>0&&f.energy_eh<0)
    assert.equal(f.pyscf_version,'2.15.0')
    assert.equal(f.mmff_relative_kj_mol,(f.mmff_kcal_mol-Math.min(...frames.map(g=>g.mmff_kcal_mol)))*4.184)
    assert.equal(f.pbe0_relative_kj_mol,(f.energy_eh-Math.min(...frames.map(g=>g.energy_eh)))*2625.49964)
  }
  console.log('PASS real PySCF 2.15.0, retained two RDKit sources and separate ordered history',JSON.stringify(frames.map(f=>[f.rank,f.rdkit_id,f.energy_eh,f.mmff_relative_kj_mol,f.pbe0_relative_kj_mol])))
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await post(result(record.run_id),r+'result')
  await snap('.cf-chart','mobile-chart')
  await close()
  await go(4)
  const report=await archive(act('export'),'project')
  for(const k of ['result.json','comparison.csv','comparison.svg','frames/01/input.json','frames/02/output.log']) {
    const key=Object.keys(report).find(s=>s.endsWith('conformer-pbe0/'+record.run_id+'/'+k))
    assert.ok(key,k)
    assert.equal(report[key],checked.files[k])
  }
  assert.equal(nRuns(),3)
  assert.ok(!writes.some(w=>w.path.includes('/assistant')||w.path.includes('/reading')))
  console.log('PASS selected input, raw logs, results, CSV and SVG byte-for-byte match the project ZIP; no AI requests')
  return {p:await inspect(p),record,frames}
}
