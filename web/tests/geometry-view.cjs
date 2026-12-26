// Actual built-in RDKit worker, local renderer and optional tblite. No remote
// models or external renderers. Restart in the same temporary project store.
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const sha=bytes=>createHash('sha256').update(bytes).digest('hex')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,job,calculate,writes,act,base,boot,type,python,env,work,reopen})=>{
  const g=name=>act('geometry'+name)
  const preview='/geometry/preview',run='/geometry/run',rank='#geometry-rank',renderer='#geometry-renderer'
  const view=g('Preview'),save=g('Run'),consent='#geometry-consent',panel='.geometry-saved'
  const read=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const open=i=>g('Open')+'[data-i="'+i+'"]'
  const screen=async(selector,name)=>{
    await el(selector).evaluate(x=>x.scrollIntoView({block:'center'}))
    await shot('geometry-'+name)
  }
  async function sample(p) {
    await click('[data-engine=rdkit]')
    assert.equal(await el('#consent').isChecked(),false)
    await page.check('#consent')
    const complete=await job(p,'confirm')
    assert.ok(complete.results.at(-1).representative_count>=2)
    return complete
  }
  const inspect=async(p,i,n,rendererId='local')=>{
    const r=p.results[i]
    if(n!==null) await page.selectOption(rank,String(n))
    else assert.equal(await page.locator(rank).count(),0)
    await page.selectOption(renderer,rendererId)
    const v=await post(view,preview)
    assert.deepEqual(latest(preview),{plan_id:p.selected_plan_id,source_run_id:r.run_id,source:r.engine,rank:n,renderer:rendererId})
    assert.equal(v.geometry.rank,n)
    assert.equal(v.geometry.source_run_id,r.run_id)
    assert.equal(sha(v.xyz),v.geometry.xyz_sha256)
    assert.ok(await el('#geometry-body canvas').isVisible(),await page.innerText('#geometry-error'))
    assert.equal(await page.inputValue('#geometry-body textarea'),v.xyz)
    assert.equal(await el(save).isVisible(),v.ready)
    assert.equal(await el(consent).isVisible(),rendererId!=='local'&&v.ready)
    return v
  }
  async function saveLocal(p,v,twice=false) {
    assert.equal(v.renderer,'local')
    assert.equal(await page.locator(consent).count(),0)
    const payload={...latest(preview),preview_id:v.preview_id,consent:true}
    const count=writes.filter(w=>w.path.endsWith(run)).length
    const [jobResponse]=await Promise.all([
      page.waitForResponse(r=>r.url().endsWith(run)&&r.request().method()==='POST'),
      twice?el(save).evaluate(b=>{b.click();b.click()}):el(save).press('Enter')
    ])
    const task=await jobResponse.json()
    assert.equal(jobResponse.status(),200,task.error)
    assert.ok(task.geometry_id&&task.project_id===p.id)
    await wait()
    assert.equal(writes.filter(w=>w.path.endsWith(run)).length,count+1)
    assert.deepEqual(latest(run),payload)
    const next=await read(p)
    const row=next.geometry_views?.find(r=>r.run_id===task.geometry_id)
    assert.ok(row,await page.innerText('body').then(t=>t.slice(-500)))
    assert.deepEqual(row.geometry,v.geometry)
    assert.equal(next.geometry_views.length,(p.geometry_views||[]).length+1)
    assert.deepEqual(next.results,p.results)
    assert.equal(await el(panel).getAttribute('data-geometry'),task.geometry_id)
    const target=next.figures.find(f=>f.run_id===task.geometry_id)
    assert.ok(target&&target.source_run_id===v.geometry.source_run_id)
    assert.equal(await el('.figure img').getAttribute('src'),base+target.url)
    assert.match(await page.innerText(panel),new RegExp(v.geometry.source_run_id))
    assert.equal(await page.locator(panel+' a[download$=".cube"]').count(),0)
    return next
  }
  async function file(name) {
    const [d]=await Promise.all([page.waitForEvent('download'),click(panel+' a[download="'+name+'"]')])
    assert.equal(d.suggestedFilename(),name)
    return fs.readFileSync(await d.path())
  }
  const checkFiles=async(p,v)=>{
    assert.equal((await file('geometry.xyz')).toString(),v.xyz)
    assert.match((await file('view.tcl')).toString(),/geometry\.xyz/)
    assert.ok((await file('measurements.csv')).length>16)
    assert.match((await file('evidence.json')).toString(),new RegExp(v.geometry.source_run_id))
    await click(panel+' summary')
    for(const name of ['geometry-a.png','geometry-b.png']) {
      const png=await file(name)
      assert.equal(png.subarray(1,4).toString(),'PNG')
      assert.equal(sha(png),p.files.find(f=>f.run_id===p.geometry_views.at(-1).run_id&&f.path.endsWith('/'+name)).sha256)
    }
  }
  const chooseSaved=async(i,k)=>{
    const history=page.locator('.geometry-entry').filter({has:page.locator(open(i))})
    const details=history.locator('details')
    if(!await details.evaluate(e=>e.open)) await details.locator('summary').click()
    await history.locator(act('viewRunFigure')).nth(k).click()
    await wait()
  }
  if(reopen) {
    assert.ok(!boot.capabilities.xtb.available)
    const {p,index,xyz,sid}=reopen
    await click(act('history'))
    await wait()
    await click(act('open')+'[data-i="'+boot.projects.findIndex(r=>r.id===p.id)+'"]')
    await wait()
    const loaded=await read(p)
    assert.equal(loaded.error,undefined)
    assert.deepEqual(loaded,p)
    await chooseSaved(index,0)
    assert.equal(await el(panel).getAttribute('data-geometry'),sid)
    assert.equal((await file('geometry.xyz')).toString(),xyz)
    await screen(panel,'reopen')
    await click(open(index))
    const previewed=await inspect(p,index,p.geometry_views.at(-1).geometry.rank)
    assert.equal(previewed.xyz,xyz)
    await close()
    assert.ok(!writes.some(w=>w.path.endsWith(run)))
    console.log('PASS restart without xTB, source and saved coordinates retained, no repeated rendering')
    return
  }
  const parent=await plan('丁烷','rdkit-conformers')
  const p=await sample(parent),source=p.results[0]
  console.log('PASS actual RDKit butane',source.representative_count,'representatives')
  const written=writes.length
  await screen(open(0),'entry')
  await el(open(0)).press('Enter')
  assert.equal(await page.inputValue(rank),'')
  assert.ok(await el(view).isDisabled())
  assert.equal(await page.inputValue(renderer),'local')
  assert.equal(writes.length,written)
  const one=await inspect(p,0,1)
  await page.focus('#geometry-body canvas')
  await page.keyboard.press('ArrowLeft')
  await page.keyboard.press('+')
  await click('#geometry-body '+act('labels'))
  await shot('geometry-first')
  await page.selectOption(rank,'2')
  assert.equal(await page.locator('#geometry-body canvas').count(),0)
  assert.equal(await page.locator(save).count(),0)
  assert.equal(writes.length,written+1)
  const two=await inspect(p,0,2)
  assert.notEqual(two.xyz,one.xyz)
  const original=p.files.find(f=>f.run_id===source.run_id&&f.path.endsWith('/s1-conformers.xyz'))
  const text=await (await fetch(base+original.url)).text()
  assert.ok(text.startsWith(one.xyz+two.xyz))
  assert.notEqual(p.structures[0].xyz,two.xyz)
  assert.deepEqual(await read(p),p)
  const saved=await saveLocal(p,two,true)
  await screen(panel,'rank2')
  await checkFiles(saved,two)
  await click(open(0))
  assert.equal(await page.inputValue(rank),'')
  const first=await inspect(saved,0,1)
  const both=await saveLocal(saved,first)
  assert.deepEqual(both.geometry_views[0],saved.geometry_views[0])
  await chooseSaved(0,1)
  assert.equal((await file('geometry.xyz')).toString(),two.xyz)
  assert.match(await el('.results h2').innerText(),/#2/)
  console.log('PASS explicit selection, keyboard view, local output, exact XYZ, PNGs, CSV, Tcl, JSON and earlier rendering by id')

  async function verifyZip(p) {
    await go(4)
    assert.match(await page.innerText('body'),new RegExp(p.geometry_views.length+' 次构型出图'))
    const pending=page.waitForEvent('download',{timeout:30000})
    await click(act('export'))
    const d=await pending
    const f=path.join(work,type+'-geometry-report.zip')
    await d.saveAs(f)
    const expected=p.geometry_views.map(v=>({
      id:v.run_id,source:v.geometry.source_run_id,xyz:v.geometry.xyz_sha256,
      sha:v.evidence_sha256,renderer:v.renderer
    }))
    execFileSync(python,['-B','-c',`
import sys,json,hashlib,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    manifest=json.loads(z.read("manifest.json"))
    data=json.loads(sys.argv[2])
    assert manifest["geometry_view_count"]==len(data)
    report=z.read("report.html").decode()
    for view in data:
        root="results/"+view["id"]+"/geometry/"
        assert view["source"] in report and view["id"] in report
        for file in ("geometry-a.png","geometry-b.png","geometry.xyz","measurements.csv","view.tcl","evidence.json"):
            assert root+file in z.namelist() and root+file in report
        assert hashlib.sha256(z.read(root+"geometry.xyz")).hexdigest()==view["xyz"]
        assert hashlib.sha256(z.read(root+"evidence.json")).hexdigest()==view["sha"]
        assert not any(name.startswith(root) and name.endswith(".cube") for name in z.namelist())
`,f,JSON.stringify(expected)],{env})
    await wait()
    await go(3)
    console.log('PASS ZIP with',expected.length,'independent views, exact XYZ and evidence hashes')
  }
  await verifyZip(both)
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await screen(open(0),'narrow-entry')
  await el(open(0)).press('Enter')
  await el(rank).press('ArrowDown')
  await page.selectOption(rank,'2')
  await inspect(both,0,2)
  await shot('geometry-narrow-preview')
  const before=writes.filter(w=>w.path.endsWith(run)).length
  for(const external of ['pymol','vmd']) {
    const off=await inspect(both,0,1,external)
    assert.equal(off.ready,false)
    assert.ok(await el(g('Local')+':focus').isVisible())
    assert.ok(!await el(save).count())
    assert.ok(!await el(consent).count())
    assert.match(await page.innerText('#geometry-body'),/未配置/)
    await screen('#geometry-body .warning','unavailable-'+external)
    const fallback=await post(g('Local'),preview)
    assert.equal(fallback.renderer,'local')
    assert.equal(await page.inputValue(renderer),'local')
    assert.equal(fallback.xyz,off.xyz)
    assert.notEqual(fallback.preview_id,off.preview_id)
    assert.equal(await el(g('Local')).count(),0)
    assert.equal(await el(consent).count(),0)
    assert.ok(await el(save).isEnabled())
  }
  assert.equal(writes.filter(w=>w.path.endsWith(run)).length,before)
  // Simulated availability and failure only. Never call an external renderer.
  const mockReady=rendererId=>page.route(base+'/api/projects/'+p.id+preview,route=>route.fulfill({
    json:{...one,renderer:rendererId,ready:true,detail:'模拟配置 · 只测试确认与拒绝'}
  }),{times:1})
  for(const external of ['vmd','pymol']) {
    await mockReady(external)
    await inspect(both,0,1,external)
    assert.ok(await el(save).isDisabled())
    assert.ok(!await el(consent).isChecked())
    await page.check(consent)
    assert.ok(await el(save).isEnabled())
    if(external==='vmd') {
      await page.selectOption(rank,'2')
      assert.equal(await el(save).count(),0)
      assert.equal(await el(consent).count(),0)
      await mockReady(external)
      await inspect(both,0,1,external)
      assert.ok(!await el(consent).isChecked())
      await page.check(consent)
      await page.selectOption(renderer,'local')
      assert.equal(await el(consent).count(),0)
      assert.equal(await el(save).count(),0)
    } else {
      await screen(consent,'authorization')
      await page.route(base+'/api/projects/'+p.id+run,route=>route.fulfill({json:{
        id:'a'.repeat(32),project_id:p.id,geometry_id:'b'.repeat(12),status:'failed',message:'仅测试 · 模拟渲染中止'
      }}),{times:1})
      await post(save,run)
      assert.match(await page.innerText('#geometry-error'),/模拟渲染中止/)
      assert.equal(await el(save).count(),0)
      assert.equal(await el(consent).count(),0)
    }
  }
  assert.equal(writes.filter(w=>w.path.endsWith(run)).length,before+1)
  assert.deepEqual(await read(p),both)
  await page.selectOption(renderer,'local')
  await page.route(base+'/api/projects/'+p.id+preview,route=>route.fulfill({
    json:{...one,atoms:one.atoms.slice().reverse()}
  }),{times:1})
  await post(view,preview)
  assert.match(await page.innerText('#geometry-error'),/不符/)
  assert.equal(await el(save).count(),0)
  const expired=await inspect(both,0,1)
  await page.evaluate(()=>{window.testNow=Date.now;Date.now=()=>window.testNow()+601000})
  await click(save)
  await page.evaluate(()=>{Date.now=window.testNow;delete window.testNow})
  assert.match(await page.innerText('#geometry-error'),/过期/)
  assert.equal(writes.filter(w=>w.path.endsWith(run)).length,before+1)
  await inspect(both,0,2)
  await page.route(base+'/api/projects/'+p.id+run,r=>r.continue({
    postData:JSON.stringify({...r.request().postDataJSON(),preview_id:expired.preview_id})
  }),{times:1})
  await post(save,run,409)
  assert.equal(await el(save).count(),0)
  assert.ok((await page.innerText('#geometry-error')).length>0)
  await close()
  assert.deepEqual(await read(p),both)
  await resize(390)
  await screen(panel,'saved-mobile')
  await page.emulateMedia({colorScheme:'light'})
  await resize(1280)
  console.log('PASS dark mobile, both renderers absent, simulated consent, expiry, mismatched frame and failure without fallback')

  async function relaxAndDraw(project,from) {
    const tight=from==='refine'
    await click(act(tight?'refineRelax':'relaxOpen'))
    if(from==='batch') await page.selectOption('#relax-frame','1')
    const ready=await post(act('relaxPreview'),'/xtb/relax/preview')
    assert.ok(ready.ready)
    await page.check('#relax-consent')
    const next=await job(project,'relaxRun')
    const result=next.results.at(-1),index=next.results.length-1
    assert.equal(result.plan_id,project.selected_plan_id)
    assert.equal(result.engine,'xtb-relax')
    assert.equal(result.geometry_converged,true)
    if(from==='batch') {
      assert.equal(result.source_index,2)
      assert.equal(result.frame_index,1)
    }
    assert.ok(await el(open(index)).isVisible(),result.run_id)
    await click(open(index))
    if(from!=='initial') {
      const sourceBatch=next.results.find(x=>x.engine==='xtb-batch')
      const provenance=await page.innerText('#geometry-work')
      for(const id of [source.run_id,sourceBatch.run_id,result.run_id]) assert.ok(provenance.includes(id))
      assert.ok(!provenance.includes(older.results[1].run_id))
      if(tight) assert.ok(provenance.includes(result.source_run_id))
    }
    const v=await inspect(next,index,null)
    assert.equal(v.geometry.energy,result.final_energy_eh)
    assert.equal(v.geometry.max_force_eh_bohr,result.max_force_eh_bohr)
    assert.equal(v.geometry.energy_unit,'Eh')
    assert.equal(v.geometry.precision,tight?'tight':'standard')
    assert.equal(v.geometry.step,result.steps)
    assert.equal(v.geometry.xyz_sha256,result.relaxed_sha256)
    assert.equal(v.geometry.plan_id,project.selected_plan_id)
    await shot('geometry-'+from)
    const done=await saveLocal(next,v)
    assert.equal((await file('geometry.xyz')).toString(),v.xyz)
    console.log('PASS real tblite drawing',project.selected_plan_id,from,v.geometry.precision,result.steps,'steps')
    return {p:done,index,xyz:v.xyz,sid:done.geometry_views.at(-1).run_id}
  }
  // A second run can produce the same coordinates. Revisit the older result deliberately.
  await go(2)
  await click('.renderer summary')
  assert.match(await page.innerText('.renderer summary'),/输入几何/)
  const again=await sample(both)
  assert.notEqual(again.results[1].run_id,again.results[0].run_id)
  await el(open(1)).press('Enter')
  const later=await inspect(again,1,1)
  assert.equal(later.geometry.source_run_id,again.results[1].run_id)
  await close()
  assert.ok(await el(open(1)+':focus').count())
  await click(open(0))
  assert.equal(await page.inputValue(rank),'')
  const picked=await inspect(again,0,2)
  assert.equal(picked.geometry.source_run_id,again.results[0].run_id)
  const older=await saveLocal(again,picked)
  assert.equal(older.geometry_views.at(-1).geometry.source_run_id,source.run_id)
  await go(1)
  const other=older.plans.findIndex(x=>x.id!==older.selected_plan_id)
  assert.ok(other>=0)
  await click(act('focus')+'[data-i="'+other+'"]')
  await post(act('selectPlan'),'/select/preview')
  await click('.replace-plan summary')
  assert.match(await page.innerText('.replace-plan'),/计算构型出图 3 次/)
  await close()
  await go(3)
  assert.deepEqual(await read(p),older)
  console.log('PASS repeated solver runs, older source selected by run id and explicit plan-switch warning')
  let last={p:older,index:0,xyz:picked.xyz,sid:older.geometry_views.at(-1).run_id}
  if(calculate) {
    await click(act('batchOpen')+'[data-i="0"]')
    await page.waitForSelector('.batch-view .scene:not(.empty)')
    await page.fill('#batch-value','2，1')
    const ready=await post(act('batchPreview'),'/xtb/preview')
    assert.deepEqual(ready.indices,[2,1])
    await page.check('#batch-consent')
    const batch=await job(older,'batchRun')
    assert.equal(batch.results.at(-1).source_run_id,source.run_id)
    const follow=await relaxAndDraw(batch,'batch')
    last=await relaxAndDraw(follow.p,'refine')
    await verifyZip(last.p)
    await click(act('new'))
    const linear=await plan('线性二氧化碳','xtb-gfn2')
    await relaxAndDraw(linear,'initial')
  }
  return last
}
