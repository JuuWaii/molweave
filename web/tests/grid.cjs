// Real loopback jobs and archives. PBE has no engine. PBE-D3 uses synthetic_grid only.
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {execFileSync}=require('node:child_process')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,python,env,work})=>{
  const route='/cp2k/grid/',preview=act('gridPreview'),inputs=act('gridInputs'),run=act('gridRun')
  const result=act('gridResult'),download=act('gridDownload'),consent='#grid-consent'
  const count=s=>page.locator(s).count(),visible=s=>el(s).isVisible()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const screen=async(s,name)=>{
    await el(s).evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('grid-'+name)
  }
  let downloads=0
  page.on('download',()=>downloads++)
  async function zip(selector,tag,expected,view) {
    const [file]=await Promise.all([page.waitForEvent('download'),el(selector).press('Enter')])
    const kind=expected==='not_run'?'inputs':'results'
    assert.equal(file.suggestedFilename(),'MolWeave-grid-'+kind+'.zip')
    const target=path.join(work,type+'-grid-'+tag+'.zip')
    await file.saveAs(target)
    await wait()
    const raw=execFileSync(python,['-B','-c',`
from zipfile import ZipFile
import csv,hashlib,json,re,sys
with ZipFile(sys.argv[1]) as z:
  names=set(z.namelist())
  assert len(names)==len(z.namelist()) and z.testzip() is None
  meta=json.loads(z.read('manifest.json'))
  assert meta['status']==sys.argv[2] and set(meta['files'])==names
  assert {'README.md','LICENSE','NOTICE','SHA256SUMS'}<=names
  assert any(k.startswith('software/') for k in names)
  for row in z.read('SHA256SUMS').decode().splitlines():
    digest,item=row.split('  ',1)
    assert hashlib.sha256(z.read(item)).hexdigest()==digest
  for i,(cut,rel) in zip('abcd',[(500,60),(650,60),(500,80),(650,80)]):
    raw=z.read(i+'/input.inp').decode()
    assert 'ENERGY_FORCE' in raw and 'SCHEME MONKHORST-PACK 4 4 4' in raw
    assert 'CUTOFF '+str(cut) in raw and 'REL_CUTOFF '+str(rel) in raw
    assert ('TYPE DFTD3' in raw)==('d3' in sys.argv[3])
  if sys.argv[2]=='not_run':
    assert 'summary.json' not in names and 'points.csv' not in names
    print(json.dumps(meta['source']))
  else:
    summary=json.loads(z.read('summary.json'))
    assert summary['status']==sys.argv[2]
    assert len(list(csv.DictReader(z.read('points.csv').decode().splitlines())))==4
    if sys.argv[2]=='success':
      assert len(list(csv.DictReader(z.read('force-deltas.csv').decode().splitlines())))==32
      assert len(list(csv.DictReader(z.read('comparisons.csv').decode().splitlines())))==4
      assert 'comparison.svg' in names
      assert all(b'SYNTHETIC TEST ONLY' in z.read(i+'/output.out') for i in 'abcd')
    else:
      assert not summary['comparisons'] and not {'comparisons.csv','force-deltas.csv','comparison.svg'}&names
    print(json.dumps(summary))
`,target,expected,view.plan_id],{env,encoding:'utf8'})
    const info=JSON.parse(raw)
    assert.equal(info.source_sha256,view.source_sha256)
    assert.deepEqual(info.points,view.points)
    if(expected!=='not_run') assert.deepEqual(info.comparisons,view.comparisons)
  }
  const p=await plan('晶体硅','cp2k-pbe')
  assert.ok(await visible(preview))
  assert.ok(await visible('[data-engine=cp2k]'))
  assert.equal(await page.inputValue('#log-engine'),'cp2k')
  assert.ok(!latest(route+'preview'))
  await screen('.cg-entry','entry')
  const noEngine=await post(preview,route+'preview')
  assert.deepEqual(latest(route+'preview'),{plan_id:'cp2k-pbe'})
  assert.equal(noEngine.ready,false)
  assert.equal(noEngine.atom_count,8)
  assert.deepEqual(noEngine.k_mesh,[4,4,4])
  assert.ok(await visible(inputs))
  assert.equal(await count(consent+','+run),0)
  await el('.cg-setup summary').press('Enter')
  assert.ok((await page.innerText('.cg-setup')).includes(noEngine.source_sha256))
  await screen('.cg-matrix','no-engine')
  await zip(inputs,'pbe-inputs','not_run',noEngine)
  assert.deepEqual(latest(route+'inputs'),{plan_id:p.selected_plan_id,preview_id:noEngine.preview_id})
  await close()
  assert.ok(!latest(route+'run'))
  console.log('PASS PBE unavailable, silicon 4x4x4, input matrix, original hashes, four real input decks and archive')
  await click(act('new'))
  const q=await plan('晶体硅','cp2k-pbe-d3')
  const root=base+'/api/projects/'+q.id
  const plan_id=q.selected_plan_id
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await screen('.cg-entry','entry-mobile')
  await el(preview).press('Enter')
  await page.waitForSelector(consent)
  await wait()
  assert.ok(await el(run).isDisabled())
  await el(consent).press('Space')
  assert.ok(await el(run).isEnabled())
  await screen('.cg-matrix','preview-mobile')
  await close()
  assert.ok(!latest(route+'run'))
  const view=await post(preview,route+'preview')
  assert.equal(view.ready,true)
  assert.ok(!await page.isChecked(consent))
  assert.match(await page.innerText('.cg-consent'),/合成测试/)
  await page.check(consent)
  await zip(inputs,'d3-inputs','not_run',view)
  assert.ok(!await page.isChecked(consent)&&await el(run).isDisabled())
  await page.check(consent)
  await screen(run,'consent-mobile')
  async function launch(preview) {
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url()===root+route+'run'),el(run).press('Enter')
    ])
    const job=await response.json()
    assert.ok(response.ok(),JSON.stringify(job))
    assert.equal(job.project_id,q.id)
    assert.deepEqual(latest(route+'run'),{plan_id,preview_id:preview.preview_id,consent:true})
    return job
  }
  const refreshed=()=>page.waitForResponse(r=>r.url()===root&&r.request().method()==='GET').then(r=>r.json())
  const done=refreshed()
  await launch(view)
  const updated=await done
  await wait()
  assert.equal(updated.results.length,0)
  assert.equal(updated.grid_runs[0].status,'success')
  assert.equal(await count(result),1)
  assert.ok(!latest(route+'result'))
  assert.match(await page.innerText('.cg-run'),/待复核/)
  const ready=await post(result,route+'result')
  assert.deepEqual(latest(route+'result'),{plan_id,run_id:updated.grid_runs[0].id})
  assert.equal(await count('.cg-deltas .cg-scale'),8)
  assert.equal(ready.comparisons.length,4)
  const delta=ready.comparisons[0]
  // Equal force magnitudes at A and B, opposite directions. Their vector difference is nonzero.
  assert.equal(delta.atom,1)
  assert.ok(Math.abs(delta.max_force_delta_ev_a-1e-8*27.211386245981/0.529177210544)<1e-18)
  assert.ok(Math.abs(delta.delta_mev_per_atom-(-2e-6*27211.386245981/8))<1e-14)
  assert.match(await page.innerText('.cg-deltas'),/e-7/)
  await screen('.cg-deltas','synthetic-deltas-mobile')
  await el('.cg-raw summary').press('Enter')
  assert.ok((await page.innerText('.cg-raw')).includes(String(delta.max_force_delta_ev_a)))
  assert.match(await page.innerText('.cg-raw'),/SCF 2 步/)
  assert.ok((await page.innerText('.cg-raw')).includes('-8.000000 Eh'))
  await screen('.cg-raw','synthetic-precision-mobile')
  await resize(1360)
  await page.emulateMedia({colorScheme:'light'})
  await screen('.cg-deltas','synthetic-deltas')
  await zip(download,'d3-synthetic','success',ready)
  assert.deepEqual(latest(route+'download'),{plan_id,run_id:ready.run_id,snapshot_id:ready.snapshot_id})
  await close()
  console.log('PASS separate authorization, real queue + synthetic logs, force vector norm and signed energy, reverified CSV / JSON')
  assert.ok(await count(result+':focus'))
  await go(3)
  assert.ok(await visible('.cg-shortcut'))
  assert.equal(await count('article.result'),0)
  await click('.cg-shortcut button')
  const start=async()=>{
    const v=await post(preview,route+'preview')
    assert.ok(!await page.isChecked(consent))
    await page.check(consent)
    return launch(v)
  }
  // Drop one status response. Retrying should look up the same job, never resubmit.
  await page.route(base+'/api/jobs/*',r=>r.abort(),{times:1})
  await start()
  await page.waitForSelector(act('gridResume'))
  const failed=refreshed()
  await click(act('gridResume'))
  const failedProject=await failed
  await wait()
  assert.equal(failedProject.grid_runs[0].status,'failed')
  assert.equal(failedProject.grid_runs.length,2)
  assert.equal(writes.filter(w=>w.path.endsWith(route+'run')).length,2)
  const diagnosis=await post(result,route+'result')
  assert.deepEqual(diagnosis.points.map(x=>x.status),['success','failed','skipped','skipped'])
  assert.equal(await count('.cg-deltas'),0)
  assert.deepEqual(diagnosis.comparisons,[])
  await click('.cg-raw summary')
  await screen('.cg-raw','synthetic-failed')
  await zip(download,'d3-failed','failed',diagnosis)
  await close()
  console.log('PASS dropped poll resumed without new job, synthetic SCF failure at B, no differences, diagnostic archive')
  await resize(390)
  const stopped=refreshed()
  const running=await start()
  await page.waitForSelector('#grid-cancel:enabled')
  await page.keyboard.press('Escape')
  assert.ok(await visible('#grid-cancel'))
  await shot('grid-cancel')
  const [reply]=await Promise.all([
    page.waitForResponse(r=>r.url()===root+route+'cancel'),el('#grid-cancel').press('Enter')
  ])
  assert.ok(reply.ok())
  assert.deepEqual(latest(route+'cancel'),{plan_id,job_id:running.id})
  const cancelled=await stopped
  await wait()
  assert.equal(cancelled.grid_runs[0].status,'cancelled')
  assert.equal(cancelled.results.length,0)
  const stop=await post(result,route+'result')
  assert.equal(stop.status,'cancelled')
  assert.equal(await count('.cg-deltas'),0)
  await zip(download,'d3-cancelled','cancelled',stop)
  await close()
  const requests=writes.length
  await page.reload()
  await page.waitForSelector('#generate')
  const [bootstrap]=await Promise.all([page.waitForResponse(r=>r.url()===base+'/api/bootstrap'),click(act('history'))])
  const index=(await bootstrap.json()).projects.findIndex(r=>r.id===q.id)
  await click(act('open')+'[data-i="'+index+'"]')
  await wait()
  assert.equal(await count(result),3)
  assert.equal(writes.length,requests)
  await click('.cg-history summary')
  const earlier=result+'[data-grid-id="'+ready.run_id+'"]'
  await screen('.cg-history','history-mobile')
  const reopened=await post(earlier,route+'result')
  assert.notEqual(reopened.snapshot_id,ready.snapshot_id)
  assert.deepEqual(reopened.comparisons,ready.comparisons)
  await close()
  console.log('PASS project-bound cancellation, standalone records and revalidated previous result after page reload')
  const patch=(kind,fn)=>page.route(root+route+kind,async r=>{
    const response=await r.fetch({maxRedirects:0})
    const data=await response.json()
    fn(data)
    await r.fulfill({response,json:data})
  },{times:1})
  for(const [kind,mutate] of [
    ['preview',v=>v.points.reverse()],['preview',v=>v.source_sha256='b'.repeat(64)],
    ['result',v=>v.run_id=stop.run_id],['result',v=>v.comparisons[0].atom=999],
    ['result',v=>v.points[1].status='failed']
  ]) {
    await patch(kind,mutate)
    await post(kind==='preview'?preview:earlier,route+kind)
    assert.equal(await count('dialog[open]'),0)
    assert.match(await page.innerText('#notice'),/核对/)
  }
  // A consumed ticket cannot authorize a new job, even if replayed in an otherwise fresh preview.
  await patch('preview',v=>v.preview_id=view.preview_id)
  await post(preview,route+'preview')
  await page.check(consent)
  await post(run,route+'run',409)
  assert.match(await page.innerText('dialog'),/本次未启动/)
  assert.equal(await count(consent),0)
  await post('dialog '+preview,route+'preview')
  assert.ok(!await page.isChecked(consent))
  await close()
  console.log('PASS consumed preview rejected at service, authorization cleared before retry')
  // Re-open, then corrupt the synthetic source in this suite's isolated project only.
  await post(earlier,route+'result')
  assert.match(q.id,/^[0-9a-f]{32}$/)
  const project=path.join(work,type+'-projects',q.id)
  const record=JSON.parse(fs.readFileSync(path.join(project,'project.json'))).grid_runs.find(x=>x.id===ready.run_id)
  assert.match(record.bundle,/^[0-9a-f]{32}$/)
  const log=path.join(project,'files',record.bundle,'grid','a','output.out')
  const raw=fs.readFileSync(log)
  assert.ok(raw.includes('SYNTHETIC TEST ONLY'))
  const before=downloads
  fs.appendFileSync(log,'TEST ONLY')
  try {
    await post(download,route+'download',409)
    assert.equal(await count('.cg-deltas,'+download),0)
    assert.equal(downloads,before)
    await close()
    await post(earlier,route+'result',409)
    assert.equal(await count('.cg-deltas,'+download),0)
  } finally {fs.writeFileSync(log,raw)}
  console.log('PASS wrong-source / point / comparison response injection and actual archive rejection after changing a synthetic log')
  await resize(1360)
  await go(1)
  const other=q.plans.findIndex(x=>x.id==='cp2k-pbe')
  await click(act('focus')+'[data-i="'+other+'"]')
  const change=await post(act('selectPlan'),'/select/preview')
  assert.equal(change.counts.grid_runs,3)
  await click('.replace-plan summary')
  assert.match(await page.innerText('.replace-plan'),/网格实验 3 批/)
  assert.ok(await el(act('confirm')).isDisabled())
  await shot('grid-switch')
  await close()
  assert.equal(writes.filter(w=>w.path.endsWith(route+'run')).length,4) // includes the rejected replay
  assert.equal(writes.filter(w=>w.path.endsWith(route+'cancel')).length,1)
  assert.ok(writes.every(w=>!w.path.endsWith('/run')||w.path.endsWith(route+'run')))
  assert.equal(downloads,5)
  console.log('PASS switch warning with all 3 records, no implicit calculation or download')
}
