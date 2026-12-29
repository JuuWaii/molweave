// Real gas-phase jobs only with the opt-in managed tblite interpreter. The
// restart deliberately removes that interpreter. No synthetic peaks or jobs.
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {execFileSync}=require('node:child_process')
const route='/xtb/infrared/'

function inspect(python,env,file,view) {
  execFileSync(python,['-B','-c',`import csv, json, sys, zipfile
from xml.etree import ElementTree as ET
from hashlib import sha256
view=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    for row in z.read("SHA256SUMS").decode().splitlines():
        h,key=row.split("  ",1)
        assert sha256(z.read(key)).hexdigest()==h
    d=json.loads(z.read("infrared.json"))
    assert not {"preview_id","project_id","updated_at"}.intersection(d)
    assert sha256(z.read("geometry.xyz")).hexdigest()==d["geometry_sha256"]
    assert d["source_sha256"]==view["source_sha256"]
    assert d["stencils"]==view["stencils"]
    assert d["center_dipole_e_bohr"]==view["center_dipole_e_bohr"]
    ET.fromstring(z.read("infrared.svg"))
    def rows(name):
        return list(csv.DictReader(z.read(name+".csv").decode("utf-8-sig").splitlines()))
    ref={s["step_angstrom"]:s for s in view["stencils"]}
    assert len(rows("dipoles"))==view["evaluations"]
    assert len(rows("cartesian"))==6*view["atom_count"]
    assert len(rows("groups"))==sum(len(s["groups"]) for s in ref.values())
    for g in rows("groups"):
        actual=ref[float(g["step_angstrom"])]["groups"][int(g["group"])-1]
        assert actual["mode_indices"]==list(map(int,g["modes"].split()))
        assert actual["strength_e2_u"]==float(g["sum_e2_u"])
        assert actual["relative"]==(None if not g["relative_100"] else float(g["relative_100"]))
    assert len(rows("modes"))==2*view["mode_count"]
    for row in rows("modes"):
        actual=ref[float(row["step_angstrom"])]["modes"][int(row["mode"])-1]
        assert actual["derivative_e_sqrt_u"]==[float(row["dmu_"+k+"_e_sqrt_u"]) for k in "xyz"]
        assert actual["frequency_cm1"]==float(row["frequency_cm1"])
    for name in ("gradients.jsonl","job.json","hessian.json","README.txt"):
        assert z.read(name)
`,file],{env,input:JSON.stringify(view)})
}
module.exports=async({page,el,click,wait,shot,resize,post,latest,plan,job,
  writes,act,base,boot,type,python,env,work,reopen,calculate})=>{
  const a=name=>act('infrared'+name)
  const count=s=>page.locator(s).count()
  const press=(s,key='Enter')=>el(s).press(key)
  const read=id=>page.request.get(base+'/api/projects/'+id).then(r=>r.json())
  const snap=async(s,name)=>{
    await el(s).evaluate(n=>n.scrollIntoView({block:'center'}))
    await shot('ir-'+name)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const seen=async()=>{
    await page.waitForSelector('#ir-mode,#ir-status.ir-risk')
    assert.ok(await count('#ir-mode'),await page.innerText('#ir-status'))
  }
  async function custom(name) {
    const i=boot.examples.findIndex(e=>e.name==='水分子')
    await click(act('examples'))
    await click(act('example')+'[data-i="'+i+'"]')
    if(name==='N2') {
      await page.selectOption('[data-system=format]','xyz')
      await page.fill('[data-system=name]','N2')
      await page.fill('[data-system=text]','2\nN2 test\nN -0.55 0 0\nN 0.55 0 0\n')
    }
    await page.fill('#direction','GFN2-xTB 几何松弛与谐振模式核验')
    const draft=await post('#generate','/projects')
    const index=draft.plans.findIndex(r=>r.id==='xtb-gfn2'&&r.ready)
    assert.ok(index>=0)
    await click(act('focus')+'[data-i="'+index+'"]')
    return post(act('selectPlan'),'/select')
  }
  const setup=async name=>{
    const p=await (['水分子','N2'].includes(name)?custom(name):plan(name,'xtb-gfn2'))
    assert.equal(await count(a('Open')),0)
    await click(act('relaxOpen'))
    const v=await post(act('relaxPreview'),'/xtb/relax/preview')
    if(!calculate) {
      assert.ok(!v.ready)
      await close()
      assert.deepEqual(await read(p.id),p)
      assert.ok(!writes.some(w=>w.path.endsWith('/run')||w.path.includes(route)))
      console.log('PASS',type,'no engine, no job, no infrared claim')
      return
    }
    await page.check('#relax-consent')
    const relaxed=await job(p,'relaxRun')
    assert.equal(await count(a('Open')),0)
    const q=await post(act('frequencyPreview'),'/xtb/frequencies/preview')
    assert.equal(q.infrared,true)
    assert.equal(q.sha256,relaxed.results.at(-1).relaxed_sha256)
    assert.ok(await el(act('frequencyRun')).isDisabled())
    assert.match(await page.innerText('dialog'),/总偶极/)
    await page.check('#frequency-consent')
    const done=await job(relaxed,'frequencyRun')
    const r=done.results.at(-1)
    assert.equal(r.infrared,true)
    assert.equal(r.evaluations,12*r.atom_count+1)
    assert.equal(q.max_evaluations,r.evaluations)
    assert.equal(r.mode_count,3*r.atom_count-(r.linear?5:6))
    assert.equal(await count(a('Open')),1)
    assert.equal(await count(act('isotopeOpen')),1)
    console.log('PASS',type,name,r.evaluations,'real gradient + dipole evaluations,',r.mode_count,'modes')
    return done
  }
  const view=async(p,what='Open')=>{
    const v=await post(a(what),route+'view')
    await seen()
    const r=p.results.at(-1)
    assert.deepEqual(latest(route+'view'),{plan_id:p.selected_plan_id,run_id:r.run_id,updated_at:p.updated_at})
    assert.equal(v.hessian_sha256,r.hessian_sha256)
    assert.equal(v.geometry_sha256,r.geometry_sha256)
    assert.equal(v.project_id,p.id)
    assert.deepEqual(v.stencils.map(s=>s.step_angstrom),[.005,.01])
    return v
  }
  const download=async(v,label)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(a('Download'))])
    assert.equal(d.suggestedFilename(),'MolWeave-infrared.zip')
    const file=path.join(work,type+'-ir-'+label+'.zip')
    await d.saveAs(file)
    inspect(python,env,file,v)
    const ticket={...latest(route+'view'),preview_id:v.preview_id,source_sha256:v.source_sha256}
    assert.deepEqual(latest(route+'download'),ticket)
    return ticket
  }
  async function explore(p,label) {
    const v=await view(p)
    const [s,t]=v.stencils
    assert.equal(s.modes.length,v.mode_count)
    assert.equal(await count('#ir-track .ir-stick'),s.groups.filter(g=>g.relative!==null).length)
    assert.equal(await count('#ir-track .ir-muted'),s.groups.filter(g=>g.relative===null).length)
    assert.ok(s.groups.some(g=>g.relative===100))
    if(label==='co2') assert.ok(s.groups.some(g=>g.mode_indices.length===2))
    if(label==='water') assert.equal(v.linear,false)
    for(const g of s.groups) {
      const e=el('#ir-track [data-group="'+g.index+'"]')
      const h=await e.evaluate(n=>n.style.height)
      if(g.relative===null) assert.equal(h,'')
      else assert.ok(Math.abs(parseFloat(h)-g.relative)<1e-3)
    }
    // Keep the three-digit scale horizontal even at phone width.
    const checkTicks=async()=>{
      assert.ok(await el('#ir-track').evaluate(n=>[...n.querySelectorAll('.ir-gridline b')]
        .every(b=>b.offsetHeight<parseFloat(getComputedStyle(b).fontSize)*2)))
      assert.equal(await count('.ir-zoom button.square svg path[d^="M"]'),2)
    }
    await checkTicks()
    await snap('#ir-track',label+'-plot')
    if(label==='water') {
      await press(a('Pair'))
      assert.ok(Number.parseInt(await page.innerText('#ir-factor'))>1)
      assert.equal(await count('#ir-track .ir-stick'),2)
      assert.equal(await count('#ir-track:focus'),1)
      await snap('#ir-track','water-detail')
      await press(a('Reset'))
    }
    await press('#ir-track','End')
    assert.equal(await el('#ir-mode').inputValue(),String(s.groups[0].mode_indices[0]))
    if(label==='co2') {
      await press(a('Member')+'[data-mode="2"]')
      assert.equal(await el('#ir-mode').inputValue(),'2')
      assert.equal(await count('.ir-members button:focus'),1)
      await snap('#ir-reading','co2-pair')
    }
    await press('#ir-frame','ArrowRight')
    assert.equal(await el('#ir-frame').inputValue(),'11')
    await press(a('Play'))
    await page.waitForFunction(()=>document.querySelector('#ir-frame').value!=='11')
    await press(a('Center'))
    assert.equal(await el('#ir-frame').inputValue(),'10')
    assert.equal(await el(a('Play')).getAttribute('aria-pressed'),'false')
    await press('#ir-track','Home')
    assert.equal(await el('#ir-track').getAttribute('aria-valuenow'),String(s.groups.length))
    await press('#ir-track','ArrowRight')
    assert.equal(await el('#ir-track').getAttribute('aria-valuenow'),String(s.groups.length-1))
    await press(a('ZoomIn'))
    assert.equal(await page.innerText('#ir-factor'),'2×')
    await press(a('Reset'))
    const box=await el('#ir-track').boundingBox()
    const first=await el('#ir-track [data-group="1"]').boundingBox()
    await page.mouse.click(first.x+first.width/2,box.y+box.height/2)
    assert.equal(await el('#ir-track').getAttribute('aria-valuenow'),'1')
    const selected=await el('#ir-mode').inputValue()
    await press(a('Step')+'[data-step="1"]')
    assert.equal(await count('#ir-track [data-group]'),t.groups.length)
    await el('#ir-mode').selectOption(String(t.modes.length))
    const m=t.modes.at(-1)
    for(const [i,n] of m.derivative_e_sqrt_u.entries())
      assert.equal(Number(await page.locator('.ir-axes [title]').nth(i).getAttribute('title')),n)
    await press(a('Step')+'[data-step="0"]')
    assert.equal(await el('#ir-mode').inputValue(),selected)
    await press(a('Step')+'[data-step="1"]')
    assert.equal(await el('#ir-mode').inputValue(),String(m.index))
    await page.emulateMedia({colorScheme:'dark'})
    await resize(320)
    await checkTicks()
    await snap('#ir-track',label+'-narrow')
    await press('.ir-table summary')
    assert.equal(await count('#ir-rows tbody tr'),v.mode_count)
    await snap('.ir-current',label+'-table')
    await press(a('Row')+'[data-mode="1"]')
    assert.equal(await el('#ir-mode').inputValue(),'1')
    await snap('#ir-structure',label+'-motion')
    await press('.ir-proof summary')
    assert.match(await page.innerText('.ir-proof'),/总偶极/)
    await snap('.ir-proof summary',label+'-proof')
    await resize(1360)
    await page.emulateMedia({colorScheme:'light'})
    const ticket=await download(v,label)
    await close()
    assert.equal(await count(a('Open')+':focus'),1)
    assert.deepEqual(await read(p.id),p)
    console.log('PASS',type,label,'2 stencils, plot/mode/keyboard and ZIP, groups',s.groups.map(g=>[g.mode_indices,g.frequency_cm1,g.relative]))
    return {p,ticket}
  }
  async function charged(p) {
    const v=await view(p)
    assert.equal(v.charge,1)
    assert.equal(v.linear,false)
    assert.match(await page.innerText('.ir-header'),/固定原点/)
    await press('.ir-proof summary')
    assert.match(await page.innerText('.ir-proof'),/原点/)
    await el('#ir-mode').selectOption(String(v.mode_count))
    await resize(870)
    await snap('#ir-track','charged')
    await resize(1380)
    const ticket=await download(v,'charged')
    await close()
    console.log('PASS',type,'charged system: fixed origin and projection reminder,',v.mode_count,'modes')
    return {p,ticket}
  }
  async function faults(p) {
    const n=writes.length
    const v=await view(p)
    await close()
    const url=base+'/api/projects/'+p.id+route
    // Delay an old HTTP response until a new dialog has opened. Never substitute
    // a synthetic spectrum. Also reject a view carrying a different run id.
    let started,release
    const ready=new Promise(resolve=>{started=resolve}),gate=new Promise(resolve=>{release=resolve})
    await page.route(url+'view',async req=>{
      started()
      await gate
      await req.fulfill({json:v}).catch(()=>{})
    },{times:1})
    await press(a('Open'))
    await ready
    assert.equal(await el('#ir-body').getAttribute('aria-busy'),'true')
    await close()
    await page.route(url+'view',r=>r.fulfill({json:{...v,run_id:v.source_run_id}}),{times:1})
    await press(a('Open'))
    await page.waitForSelector(a('Retry'))
    assert.equal(await count('#ir-track'),0)
    const fresh=await view(p,'Retry')
    release()
    await press('#ir-track','End')
    assert.equal(await el('#ir-track').getAttribute('aria-valuenow'),'1')
    const now=Date.now()+(fresh.expires_in+2)*1000
    const before=writes.length
    await page.evaluate(ms=>{
      const clock=Date.now
      try {
        Date.now=()=>ms
        document.querySelector('[data-act="infraredDownload"]').click()
      } finally { Date.now=clock }
    },now)
    await page.waitForSelector(a('Retry'))
    assert.match(await page.innerText('#ir-status'),/过期/)
    assert.equal(writes.length,before)
    await view(p,'Retry')
    // Only mutate the generated, isolated test project, restoring exact bytes
    // before checking retry. This is a real service-side rejection.
    const home=env.MOLWEAVE_HOME
    assert.equal(path.dirname(home),work)
    assert.match(p.id,/^[a-f0-9]{32}$/)
    assert.match(v.run_id,/^[a-f0-9]{12}$/)
    const dir=path.join(home,p.id,'files')
    const targets=fs.readdirSync(dir).map(id=>path.join(dir,id,'results',v.run_id,
      'xtb-frequencies','output','s1-xtb-frequencies-hessian.json')).filter(f=>fs.existsSync(f))
    assert.equal(targets.length,1)
    const file=targets[0],bytes=fs.readFileSync(file)
    try {
      fs.writeFileSync(file,bytes.subarray(0,bytes.length-8))
      const [response]=await Promise.all([page.waitForResponse(r=>r.url()===url+'download'),press(a('Download'))])
      assert.equal(response.status(),409)
      await page.waitForSelector(a('Retry'))
      assert.equal(await count(a('Download')),0)
      assert.equal(await count('#ir-track'),0)
      await snap('#ir-status','changed')
    } finally { fs.writeFileSync(file,bytes) }
    const restored=await view(p,'Retry')
    assert.equal(restored.source_sha256,v.source_sha256)
    await close()
    assert.deepEqual(await read(p.id),p)
    assert.ok(writes.slice(n).every(w=>w.path.startsWith('/api/projects/'+p.id+route)))
    console.log('PASS',type,'simulated late and mismatched views and expired client, real damaged-file refusal and recovery')
  }
  if(reopen) {
    for(const [label,{p,ticket}] of Object.entries(reopen)) {
      await click(act('history'))
      await click(act('open')+'[data-project="'+p.id+'"]')
      await wait()
      const stale=await page.request.post(base+'/api/projects/'+p.id+route+'download',{
        data:ticket,headers:{Origin:base,'X-MolWeave-Token':boot.token}})
      assert.equal(stale.status(),409)
      const v=await view(p)
      await download(v,label+'-reopened')
      await close()
      assert.deepEqual(await read(p.id),p)
    }
    // Simulate just the missing capability flag on an old HTTP result.
    // This tests UI compatibility, not a historical project migration.
    const old=structuredClone(reopen.co2.p)
    delete old.results.at(-1).infrared
    await page.route(base+'/api/projects/'+old.id,r=>r.fulfill({json:old}),{times:1})
    await click(act('history'))
    await click(act('open')+'[data-project="'+old.id+'"]')
    await wait()
    await page.waitForSelector(act('isotopeOpen'))
    assert.equal(await count(a('Open')),0)
    assert.match(await page.innerText('.frequency-report'),/未提供可核对的总偶极/)
    await snap('.frequency-report','legacy-presentation')
    assert.ok(writes.every(q=>q.path.includes(route)))
    console.log('PASS',type,'old receipts refused, no-engine replay and export, source projects unchanged')
    return
  }
  await click(act('examples'))
  assert.equal(await page.getByText('可试红外棒谱',{exact:true}).count(),2)
  await close()
  async function silent(p) {
    const v=await view(p)
    await press('.ir-table summary')
    for(const [k,s] of v.stencils.entries()) {
      await press(a('Step')+'[data-step="'+k+'"]')
      assert.equal(s.max_strength_e2_u,null)
      assert.equal(s.groups.length,1)
      assert.equal(s.groups[0].relative,null)
      assert.ok(s.groups[0].strength_e2_u<=v.base_floor_e2_u)
      assert.equal(await count('#ir-track .ir-stick'),0)
      assert.equal(await count('#ir-track .ir-muted'),1)
      assert.match(await page.innerText('#ir-rows'),/未归一化/)
    }
    await snap('#ir-track','silent')
    const ticket=await download(v,'n2')
    await close()
    console.log('PASS',type,'N2: original e²/u, no artificial peak',v.stencils.map(s=>s.groups[0].strength_e2_u))
    return {p,ticket}
  }
  const linear=await setup('线性二氧化碳')
  if(!linear) {
    await click(act('new'))
    await setup('水分子')
    return
  }
  const co2=await explore(linear,'co2')
  await faults(linear)
  await click(act('new'))
  const water=await explore(await setup('水分子'),'water')
  await click(act('new'))
  const n2=await silent(await setup('N2'))
  await click(act('new'))
  const lithium=await charged(await setup('四水合锂离子'))
  return {co2,water,n2,lithium}
}
