// Only MW_WEB_XTB_PYTHON opts in to real jobs. The isotope endpoints always
// use the saved evidence. No mocked energies, modes or substituted masses.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const route='/xtb/isotopes/'

function inspect(python,env,archive,args) {
  execFileSync(python,['-B','-c',`import csv, json, sys, zipfile
from hashlib import sha256
from xml.etree import ElementTree as ET
v=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    for row in z.read("SHA256SUMS").decode().splitlines():
        h,key=row.split("  ",1)
        assert sha256(z.read(key)).hexdigest()==h
    for name in ("mode.vmd","mode.csv","hessian.json","README.txt"):
        assert z.read(name)
    d=json.loads(z.read("summary.json"))
    assert not {"project_id","updated_at","preview_id"}.intersection(d)
    assert d["source_sha256"]==v["source_sha256"]
    assert sha256(z.read("geometry.xyz")).hexdigest()==d["geometry_sha256"]
    assert d["mass_unit"]=="u" and d["frequency_unit"]=="cm⁻¹"
    assert d["selection"]["side"]==v["side"] and d["selection"]["mode_index"]==v["mode_index"]
    for k in ("baseline","a","b"):
        assert d[k]["substitutions"]==v[k]["substitutions"]
        assert d[k]["masses_amu"]==v[k]["masses_amu"]
    def table(name):
        return list(csv.DictReader(z.read(name+".csv").decode("utf-8-sig").splitlines()))
    for i,row in enumerate(table("masses")):
        assert row["element"]==d["elements"][i] and int(row["atom"])==i+1
        for k in ("baseline","a","b"):
            assert float(row[k+"_u"])==v[k]["masses_amu"][i]
    assert len(table("masses"))==d["atom_count"]
    assert len(table("modes"))==3*d["mode_count"]
    for row in table("modes"):
        m=v[row["group"]]["modes"][int(row["index"])-1]
        assert float(row["frequency_cm1"])==m["frequency_cm1"]
        assert float(row["check_frequency_cm1"])==m["check_frequency_cm1"]
        assert int(row["uncertain"])==m["uncertain"]
    assert len(table("vectors"))==3*d["atom_count"]*d["mode_count"]
    assert z.read("mode.xyz").decode()==v["trajectory_xyz"]
    assert z.read("mode.png").startswith(bytes.fromhex("89504e47"))
    ET.fromstring(z.read("spectrum.svg"))
`,archive],{env,input:JSON.stringify(args)})
}

module.exports=async({page,el,click,wait,shot,resize,post,latest,plan,job,
  writes,act,base,boot,type,python,env,work,reopen,calculate})=>{
  const a=name=>act('isotope'+name)
  const press=(s,key='Enter')=>el(s).press(key)
  const count=s=>page.locator(s).count()
  const read=id=>page.request.get(base+'/api/projects/'+id).then(r=>r.json())
  const snap=async(selector,name)=>{
    await el(selector).evaluate(n=>n.scrollIntoView({block:'center'}))
    await shot('isotope-'+name)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  async function seen(selector) {
    await page.waitForSelector(selector+', #iso-status.iso-error, .iso-modal .warning:visible')
    assert.ok(await count(selector),await page.innerText('.iso-modal'))
  }
  async function setup(name) {
    const p=await plan(name,'xtb-gfn2')
    assert.equal(await count(a('Open')),0)
    await click(act('relaxOpen'))
    const v=await post(act('relaxPreview'),'/xtb/relax/preview')
    if(!calculate) {
      assert.ok(!v.ready)
      await close()
      assert.deepEqual(await read(p.id),p)
      return
    }
    await page.check('#relax-consent')
    const relaxed=await job(p,'relaxRun')
    const r=relaxed.results.at(-1)
    assert.equal(r.engine,'xtb-relax')
    assert.equal(await count(a('Open')),0)
    const q=await post(act('frequencyPreview'),'/xtb/frequencies/preview')
    assert.equal(q.sha256,r.relaxed_sha256)
    await page.check('#frequency-consent')
    const done=await job(relaxed,'frequencyRun')
    const f=done.results.at(-1)
    assert.equal(f.engine,'xtb-frequencies')
    assert.equal(f.mode_count,3*f.atom_count-(f.linear?5:6))
    assert.equal(f.evaluations,12*f.atom_count+1)
    assert.equal(await count(a('Open')),1)
    console.log('PASS',type,'actual tblite relaxation and two-step curvature check',name,f.evaluations,'evaluations',f.mode_count,'modes')
    return done
  }
  const open=async p=>{
    const first=await post(a('Open'),route+'source')
    await seen('#iso-element')
    const r=p.results.at(-1)
    assert.deepEqual(latest(route+'source'),{plan_id:p.selected_plan_id,updated_at:p.updated_at,run_id:r.run_id})
    assert.equal(first.hessian_sha256,r.hessian_sha256)
    assert.equal(first.geometry_sha256,r.geometry_sha256)
    assert.deepEqual(first.baseline.masses_amu,r.masses_amu)
    assert.equal(first.baseline.modes.length,r.mode_count)
    assert.ok(await el(a('Compare')).isDisabled())
    assert.equal(await count('#iso-mode'),0)
    return first
  }
  async function compare(s,aa,bb) {
    const reply=await post(a('Compare'),route+'compare')
    await seen('#iso-mode')
    assert.deepEqual(latest(route+'compare'),{...latest(route+'source'),source_sha256:s.source_sha256,a:aa,b:bb})
    assert.deepEqual(reply.a.substitutions,aa)
    assert.deepEqual(reply.b.substitutions,bb)
    assert.equal(await page.inputValue('#iso-mode'),'b'+s.mode_count)
    assert.equal(await count('.iso-stick'),2*s.mode_count)
    const bands=await page.locator('.iso-track').evaluateAll(nodes=>nodes.map(n=>
      Array.from(n.querySelectorAll('.iso-stick')).map(x=>parseFloat(x.style.left))))
    const axis=await page.locator('.iso-axis span').allTextContents()
    for(const [i,k] of ['a','b'].entries()) for(const [j,m] of reply[k].modes.entries()) {
      const percent=(m.frequency_cm1-Number(axis[0]))*100/(Number(axis.at(-1))-Number(axis[0]))
      assert.ok(Math.abs(percent-bands[i][j])<.0001)
    }
    return reply
  }
  async function checkMode(v,side,index,name) {
    const expected=v[side].modes[index-1]
    const m=await post(a('Verify'),route+'mode')
    await seen('#iso-verify img')
    await page.waitForFunction(()=>document.querySelector('#iso-verify img')?.naturalWidth>0)
    assert.deepEqual(latest(route+'mode'),{...latest(route+'compare'),preview_id:v.preview_id,side,mode_index:index})
    assert.equal(m.side,side)
    assert.equal(m.frequency_cm1,expected.frequency_cm1)
    assert.equal(m.trajectory_xyz.trim().split('\n').length,(v.atom_count+2)*21)
    const [dl]=await Promise.all([page.waitForEvent('download'),press(a('Download'))])
    assert.deepEqual(latest(route+'download'),latest(route+'mode'))
    assert.equal(dl.suggestedFilename(),'MolWeave-isotopes.zip')
    const file=path.join(work,type+'-isotope-'+name+'.zip')
    await dl.saveAs(file)
    inspect(python,env,file,{...v,side,mode_index:index,trajectory_xyz:m.trajectory_xyz})
    console.log('PASS',type,name,v.source_version,v.elements.length,'atoms, signed modes + two step columns, ZIP and 21 frames',
      'max cm^-1',v.a.modes.at(-1).frequency_cm1,v.b.modes.at(-1).frequency_cm1,'uncertain',v.a.uncertain_count,v.b.uncertain_count)
    return m
  }
  const load=async p=>{
    await click(act('history'))
    await click(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    assert.deepEqual(await read(p.id),p)
  }
  async function interrupted(s,v,p) {
    const url=base+'/api/projects/'+p.id+route
    await press(a('Edit'))
    assert.equal(await count(a('Download')),0)
    assert.equal(await count('.iso-changed'),1)
    // Late comparison after an intervening edit must not publish an old ticket.
    let send,done
    const ready=new Promise(resolve=>{send=resolve}),late=new Promise(resolve=>{done=resolve})
    await page.route(url+'compare',async r=>{send();await late;await r.fulfill({json:v}).catch(()=>{})},{times:1})
    await click(a('Compare'))
    await ready
    await click(a('Clear'))
    done()
    await press(a('Undo'))
    assert.ok(await el(a('Compare')).isEnabled())
    assert.equal(await count('#iso-mode'),0)
    await page.route(url+'compare',r=>r.fulfill({json:{...v,run_id:'a'.repeat(12)}}),{times:1})
    await post(a('Compare'),route+'compare')
    await page.waitForSelector('#iso-status.iso-error')
    assert.equal(await count(a('Download')),0)
    await compare(s,[],v.b.substitutions)
    // A new comparison replaces the earlier preview for this same run. The
    // server, not a UI mock, must reject the old ticket.
    await page.route(url+'mode',r=>r.continue({postData:JSON.stringify({...r.request().postDataJSON(),preview_id:v.preview_id})}),{times:1})
    await post(a('Verify'),route+'mode',409)
    await page.waitForSelector('#iso-status.iso-error')
    assert.equal(await count(a('Download')),0)
    await compare(s,[],v.b.substitutions)
    const before=writes.length
    await el(a('Download')).evaluate(b=>{
      const now=Date.now
      try{Date.now=()=>now()+601000;b.click()}finally{Date.now=now}
    })
    await page.waitForSelector('#iso-status.iso-error')
    assert.equal(writes.length,before)
    assert.ok(await el(a('Compare')).isEnabled())
    await close()
    assert.equal(await count(a('Open')+':focus'),1)
    console.log('PASS',type,'actual stale ticket rejected with HTTP 409; late/mismatched/expired UI faults simulated; choices retained')
  }
  async function linear(p,old) {
    const n=writes.length
    const s=await open(p)
    assert.ok(s.linear&&s.mode_count===4)
    assert.equal(await page.inputValue('#iso-element'),'C')
    assert.equal(await page.inputValue('#iso-mass'),'C-13')
    assert.equal(await count('#iso-fragment'),0)
    const single=a('Atom')+'[data-atom="2"]'
    await press(single,'Space')
    await press(a('Undo'))
    assert.ok(await el(a('Compare')).isDisabled())
    await click(single)
    await snap('#iso-pick',old?'restart':'carbon')
    const v=await compare(s,[],[{atom:2,isotope:'C-13'}])
    assert.deepEqual(v.a,s.baseline)
    assert.equal(v.b.masses_amu[1],13.00335483507)
    assert.ok(v.b.modes.at(-1).frequency_cm1<v.a.modes.at(-1).frequency_cm1)
    await snap('#iso-plot',old?'readback':'linear')
    const before=writes.length
    const track=await el('.iso-track[data-side=a]').boundingBox()
    await page.mouse.click(track.x+track.width-3,track.y+track.height/2)
    assert.equal(await page.inputValue('#iso-mode'),'a4')
    await press('.iso-track[data-side=b]','Home')
    assert.equal(await page.inputValue('#iso-mode'),'b1')
    assert.match(await page.innerText('.iso-reading'),/近邻/)
    await press('.iso-track[data-side=b]','ArrowRight')
    assert.equal(await page.inputValue('#iso-mode'),'b2')
    await press(a('Next'))
    await press(a('Prev'))
    await press(a('Play'))
    await page.waitForFunction(()=>document.querySelector('#iso-frame').value!=='10')
    await press(a('Play'))
    await press(a('Center'))
    await press('#iso-frame','ArrowRight')
    assert.equal(await page.inputValue('#iso-frame'),'11')
    await press('#iso-structure canvas','ArrowRight')
    assert.equal(writes.length,before)
    await checkMode(v,'b',2,old?'carbon-replay':'carbon')
    assert.ok(writes.slice(n).every(q=>q.path.includes(route)))
    if(!old) await interrupted(s,v,p)
    else await close()
    assert.deepEqual(await read(p.id),p)
  }
  async function hydrate(p,old) {
    const n=writes.length
    const s=await open(p)
    assert.ok(!s.linear&&s.mode_count===33)
    const hydrogens=code=>s.elements.flatMap((el,i)=>el==='H'?[{atom:i+1,isotope:code}]:[])
    const D=hydrogens('H-2'),H=hydrogens('H-1')
    assert.equal(D.length,8)
    await page.selectOption('#iso-fragment','2')
    await click(a('All'))
    assert.equal(await count('.iso-changed'),2)
    await page.selectOption('#iso-fragment','0')
    await press(a('All'))
    assert.equal(await count('.iso-changed'),8)
    await press(a('Side')+'[data-side=a]')
    await press(a('All'))
    assert.ok(await el(a('Compare')).isDisabled())
    await page.selectOption('#iso-mass','H-1')
    await click(a('All'))
    await page.emulateMedia({colorScheme:'dark'})
    await resize(320)
    await snap('#iso-pick',old?'reopen-d':'narrow')
    await press('.iso-masses summary')
    await snap('.iso-masses',old?'reopen-table':'masses')
    const v=await compare(s,H,D)
    assert.ok(v.a.negative_count>=1)
    assert.ok(v.b.modes.at(-1).frequency_cm1<v.a.modes.at(-1).frequency_cm1)
    assert.equal(await count('.iso-vectors tbody tr'),13)
    await snap('#iso-plot',old?'narrow-result-reopened':'narrow-result')
    await page.selectOption('#iso-mode','b1')
    assert.match(await page.innerText('#iso-detail'),/虚频/)
    await press('.iso-vectors summary')
    await press(a('Mark')+'[aria-pressed="false"]')
    assert.equal(await count('.iso-vectors .iso-sel'),1)
    await snap('.iso-vectors',old?'reopen-vectors':'vectors')
    await resize(1360)
    await snap('#iso-structure',old?'motion-reopened':'motion')
    // The linked selection must remain marked on the canvas even with all
    // general labels hidden. Check the renderer's existing green outline.
    assert.equal(await el('#iso-structure '+act('labels')).getAttribute('aria-pressed'),'false')
    const marker=await el('#iso-structure canvas').evaluate(canvas=>{
      const pixels=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data
      for(let i=0;i<pixels.length;i+=4)
        if(pixels[i]===0&&pixels[i+1]===153&&pixels[i+2]===133&&pixels[i+3]===255) return true
      return false
    })
    assert.ok(marker,'marked atom outline')
    await press('.iso-track[data-side=a]','End')
    assert.equal(await page.inputValue('#iso-mode'),'a33')
    await checkMode(v,'a',33,old?'hydrogen-replay':'hydrogen')
    await page.selectOption('#iso-mode','b33')
    assert.equal(await count('#iso-verify img'),0)
    await checkMode(v,'b',33,old?'deuterium-replay':'deuterium')
    if(!old) await snap('#iso-verify','plot')
    assert.ok(writes.slice(n).every(q=>q.path.includes(route)))
    await close()
    assert.deepEqual(await read(p.id),p)
    await resize(1360)
    await page.emulateMedia({colorScheme:'light'})
  }
  if(reopen) {
    for(const [p,test] of [[reopen.linear,linear],[reopen.hydrate,hydrate]]) {
      await load(p)
      await test(p,true)
    }
    assert.ok(writes.every(q=>q.path.includes(route)))
    console.log('PASS',type,'read-only after restart, no xTB execution or AI/other writes')
    return
  }
  await click(act('examples'))
  assert.equal(await page.getByText('可试同位素',{exact:true}).count(),2)
  await close()
  const co2=await setup('线性二氧化碳')
  if(calculate) await linear(co2,false)
  await click(act('new'))
  const li=await setup('四水合锂离子')
  if(!calculate) {
    assert.ok(!writes.some(q=>q.path.endsWith('/run')))
    console.log('PASS',type,'without engines, both examples and no completed result or unsupported action offered')
    return
  }
  await hydrate(li,false)
  return {linear:co2,hydrate:li}
}
