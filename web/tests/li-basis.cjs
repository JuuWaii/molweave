// Local workbench only. A real ten-SCF calculation on the four-atom
// teaching example requires MW_WEB_PYSCF_PYTHON. Never run the large example here.
const assert=require('node:assert/strict')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const sha=s=>require('node:crypto').createHash('sha256').update(s).digest('hex')
const id='li-cp-pbe0-svp',route='/li_basis/',bases=['def2-SVP','def2-TZVP']
const near=(x,y)=>assert.ok(Number.isFinite(x)&&Math.abs(x-y)<1e-8,`${x} != ${y}`)

// Check actual saved bytes independently of the app's archive writer.
function checkZip(python,env,file,v,report=false) {
  const {input_sha256,geometry_sha256,source_sha256,parent_input_sha256,levels,delta,run_id}=v
  const meta={input_sha256,geometry_sha256,source_sha256,parent_input_sha256,levels,delta,run_id,report}
  execFileSync(python,['-B','-c',`import csv,io,json,sys,zipfile
from hashlib import sha256
v=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    paths=z.namelist()
    assert len(set(paths))==len(paths)
    prefix=''
    if v['report']:
        prefix="li_basis/"+v['run_id']+"/"
        for name in ['report.md','report.html']:
            report=z.read(name).decode()
            if name.endswith('.md'):
                report=report.replace(chr(92)+'-','-')
            assert '换基组复算' in report and 'def2-TZVP' in report and v['run_id'] in report
    else:
        hashes=z.read("SHA256SUMS").decode().splitlines()
        for line in hashes:
            digest,name=line.split('  ',1)
            assert sha256(z.read(name)).hexdigest()==digest
        assert len(hashes)==len(paths)-1
    def take(name):
        return z.read(prefix+name)
    def rows(name):
        return list(csv.DictReader(io.StringIO(take(name).decode("utf-8-sig"))))
    assert sha256(take("job.json")).hexdigest()==v['input_sha256']
    assert sha256(take("geometry.xyz")).hexdigest()==v['geometry_sha256']
    job=json.loads(take('job.json'))
    assert job['task']=='pyscf-li-basis' and job['scf_count']==10 and job['bases']==['def2-SVP','def2-TZVP']
    for key in ['parent_input_sha256','source_sha256','geometry_sha256']:
        assert job[key]==v[key]
    if 'levels' not in v:
        assert not any(n.endswith(('points.csv','summary.json','done.json')) for n in paths)
    else:
        data=json.loads(take('summary.json'))
        for key in ['run_id','levels','delta']:
            assert data[key]==v[key]
        assert not {'name','xyz','preview_id','project_id'} & set(data)
        cp=rows('comparison.csv')
        points=rows('points.csv')
        assert len(cp)==3 and len(points)==10
        for row,level in zip(cp,[*v['levels'],v['delta']]):
            for key in ['raw_eh','bsse_eh','cp_eh','raw_kj_mol','bsse_kj_mol','cp_kj_mol']:
                assert float(row[key])==level[key]
        for row,point in zip(points,[p for level in v['levels'] for p in level['points']]):
            for key in ['key','basis','basis_functions','electrons','cycles','converged']:
                assert row[key]==str(point[key])
            assert float(row['energy_eh'])==point['energy_eh']
        assert take('receipt.json') and take('output.log') and take('done.json')
`,file],{env,input:JSON.stringify(meta),stdio:['pipe','inherit','inherit']})
}

module.exports=async function liBasis({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,work,python,reopen}) {
  const a=s=>act('li_basis'+s),save=f=>a('Save')+'[data-format='+f+']'
  const read=p=>fetch(base+'/api/projects/'+p.id).then(r=>r.json())
  const hits=s=>writes.filter(x=>x.path.endsWith(route+s)).length
  const count=s=>page.locator(s).count()
  const press=(s,k='Enter')=>el(s).press(k)
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const shown=async selector=>{
    await page.waitForSelector(selector+',#lb-error,#lb-failed,#lb-unknown')
    assert.ok(await count(selector),await page.innerText('dialog'))
  }
  const preview=async(p,engine,selector=a('Open'))=>{
    const v=await post(selector,route+'preview')
    await shown('#lb-preview')
    assert.deepEqual(latest(route+'preview'),{plan_id:id})
    assert.deepEqual(v.bases,bases)
    assert.equal(v.project_id,p.id)
    assert.match(await page.innerText('#lb-preview'),/def2-SVP（双 ζ）与 def2-TZVP（三 ζ）/)
    assert.equal(v.available,engine)
    assert.equal(v.scf_count,10)
    assert.equal(v.timeout_seconds,5400)
    assert.equal(v.xyz,p.systems[0].text)
    assert.equal(v.source_sha256,sha(v.xyz))
    assert.equal(v.geometry_sha256,sha(p.structures[0].xyz))
    assert.equal(await count(a('Run')),Number(engine))
    assert.equal(await count('#lb-preview input:checked'),0)
    if(engine) assert.ok(await el(a('Run')).isDisabled())
    return v
  }
  const download=async(v,kind,suffix='')=>{
    const report=kind==='report',selector=report?act('export'):save(kind)
    const [file]=await Promise.all([page.waitForEvent('download',{timeout:30000}),click(selector)])
    const dest=path.join(work,type+'-li-basis-'+kind+suffix+'.zip')
    await file.saveAs(dest)
    if(!report) {
      assert.equal(file.suggestedFilename(),'MolWeave-li_basis'+(kind==='inputs'?'-inputs':'')+'.zip')
      assert.deepEqual(latest(route+kind),{plan_id:id,preview_id:v.preview_id,...v.run_id?{run_id:v.run_id}:{}})
      await page.waitForSelector('#lb-body:not([aria-busy])')
    }
    checkZip(python,env,dest,v,report)
    return dest
  }
  const view=async(p,button=a('View')+'[data-i="0"]')=>{
    const v=await post(button,route+'result')
    await shown('#lb-view')
    const h=p.li_basis_runs[0]
    assert.deepEqual(latest(route+'result'),{plan_id:id,run_id:h.run_id})
    for(const key of Object.keys(h)) assert.equal(h[key],v[key],key)
    assert.equal(v.source_sha256,sha(p.systems[0].text))
    assert.equal(v.geometry_sha256,sha(p.structures[0].xyz))
    assert.deepEqual(v.levels.map(l=>l.basis),bases)
    const k=4.3597447222060e-18*6.02214076e23/1000
    for(const [i,l] of v.levels.entries()) {
      assert.deepEqual(l.points.map(x=>x.key),['AB','A','B','A_ghost_B','B_ghost_A'])
      assert.deepEqual(l.points.map(x=>x.electrons),[12,2,10,2,10])
      assert.deepEqual(l.points.map(x=>x.basis_functions),i?[57,14,43,57,57]:[33,9,24,33,33])
      assert.ok(l.points.every(x=>x.converged&&x.cycles>0))
      const [ab,li,water,liFull,waterFull]=l.points.map(x=>x.energy_eh)
      near(l.raw_kj_mol,(ab-li-water)*k)
      near(l.cp_kj_mol,(ab-liFull-waterFull)*k)
      near(l.bsse_kj_mol,(li-liFull+water-waterFull)*k)
      near(l.raw_kj_mol+l.bsse_kj_mol,l.cp_kj_mol)
    }
    assert.equal(v.delta.cp_kj_mol,v.delta_cp_kj_mol)
    assert.match(await page.innerText('#lb-view'),/基函数从 33 个增加到 57 个/)
    assert.equal(Number.parseFloat(await page.innerText('#lb-delta')),Number(v.delta_cp_kj_mol.toPrecision(6)))
    return v
  }
  if(reopen) {
    const {p}=reopen
    assert.equal(boot.capabilities.pyscf.available,false)
    await click(act('history'))
    await click(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    assert.deepEqual(await read(p),p)
    if(reopen.input) {
      await page.waitForSelector('#lb-history')
      const v=await view(p)
      assert.equal(v.input_sha256,reopen.input)
      await download(v,'download','-restart')
      await close()
      await go(4)
      const archive=await download(v,'report')
      await press(act('reportCheck'))
      await page.setInputFiles('#report-zip',archive)
      await press('#report-consent','Space')
      await press('#report-run')
      await page.waitForSelector('#report-verdict,#report-error:not(:empty)')
      assert.equal(await page.innerText('#report-error'),'')
      assert.match(await page.innerText('#report-result'),/单锂换基组复算批次/)
      await shot('lb-received')
      await close()
      console.log('PASS restart without PySCF, real ten-point archive, project ZIP, reports and CSV/JSON')
    }
    await go(2)
    await preview(p,false)
    await close()
    assert.equal(hits('run'),0)
    assert.deepEqual(await read(p),p)
    console.log('PASS restarted offline project, original inputs and results unchanged')
    return
  }

  const available=Boolean(env.MW_WEB_PYSCF_PYTHON)
  const source=await plan('二甘醇二甲醚与锂离子','li-pbe0-svp')
  assert.equal(await count(a('Open')),0)
  await post(act('liCpFork'),'/fork')
  await post('#generate','/projects')
  const large=await post(act('selectPlan'),'/select')
  assert.equal(large.selected_plan_id,id)
  const legacy=await post(act('liCpPreview'),'/pyscf/li-cp/preview')
  assert.equal(legacy.scf_count,5)
  assert.equal(legacy.timeout,600)
  await close()
  const big=await preview(large,available)
  assert.deepEqual(big.cp_fragments.map(g=>g.electrons),[2,74])
  assert.deepEqual(big.cp_fragments[0].atoms,[24])
  assert.equal(big.parent_input_sha256,legacy.input_sha256)
  assert.notEqual(big.input_sha256,legacy.input_sha256)
  assert.equal(big.source_sha256,legacy.source_sha256)
  await shot('lb-diglyme')
  await close()
  assert.deepEqual(await read(source),source)
  assert.deepEqual(await read(large),large)
  console.log('PASS diglyme Li24, 76 electrons; old 5 SCFs and new 2 × 5 share coordinates only; no run')
  await click(act('new'))
  let p=await plan('单水合锂',id)
  await press('#find-tools')
  await page.fill('#finder-search','换基组复算')
  await press('#finder-results [data-tool="li-basis"]')
  await page.waitForSelector(a('Open')+':focus')
  await shot('lb-entry')
  const first=await preview(p,available)
  assert.deepEqual(first.cp_fragments.map(g=>g.atoms),[[2],[1,3,4]])
  await shot('lb-preview')
  await press('#lb-preview .li-files summary','Space')
  assert.equal((await el('#lb-preview pre').textContent()),first.xyz)
  await download(first,'inputs')
  if(available) {
    await press('#lb-consent','Space')
    assert.ok(await el(a('Run')).isDisabled())
  }
  await close()
  await page.waitForSelector(a('Open')+':focus')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await press(a('Open'))
  await shown('#lb-preview')
  assert.equal(await count('#lb-preview input:checked'),0)
  await shot('lb-preview-320')
  // Only advance the browser clock to exercise local expiry.
  await page.evaluate(()=>{window.readClock=Date.now;Date.now=()=>window.readClock()+610000})
  await press(save('inputs'))
  await page.waitForSelector('#lb-error')
  await page.evaluate(()=>{Date.now=window.readClock;delete window.readClock})
  assert.equal(hits('inputs'),1)
  const fresh=await preview(p,available,a('Refresh'))
  assert.notEqual(fresh.preview_id,first.preview_id)
  // The service itself revokes this ticket on another preview of the same task.
  const url=base+'/api/projects/'+p.id+route
  const newer=await page.evaluate(async({url,token})=>{
    const r=await fetch(url+'preview',{method:'POST',headers:{'Content-Type':'application/json','X-MolWeave-Token':token},
      referrerPolicy:'same-origin',body:JSON.stringify({plan_id:'li-cp-pbe0-svp'})})
    return r.status
  },{url,token:boot.token})
  assert.equal(newer,200)
  await post(save('inputs'),route+'inputs',409)
  await page.waitForSelector('#lb-error')
  assert.equal(await count('#lb-preview'),0)
  await shot('lb-stale-320')
  await preview(p,available,a('Refresh'))
  await close()
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  // Deliberately delay and discard only this closed preview, never replay consent.
  let release
  const gate=new Promise(resolve=>{release=resolve})
  await page.route('**/li_basis/preview',async r=>{await gate;await r.abort().catch(()=>{})},{times:1})
  const requested=page.waitForRequest(r=>r.url().endsWith(route+'preview'))
  await press(a('Open'))
  await requested
  await close()
  await press(act('liCpPreview'))
  await page.waitForSelector('.li-cp-modal')
  release()
  await page.waitForTimeout(80)
  assert.equal(await count('#lb-preview'),0)
  assert.equal(await count('.li-cp-modal[open]'),1)
  await close()
  const wrong={...first,project_id:large.id}
  await page.route('**/li_basis/preview',r=>r.fulfill({json:wrong}),{times:1})
  await press(a('Open'))
  await page.waitForSelector('#lb-error')
  assert.equal(await count(save('inputs')),0)
  await close()
  assert.equal(hits('run'),0)
  assert.deepEqual(await read(p),p)
  console.log('PASS four atoms, real input ZIP, dark 320px, keyboard, local expiry, HTTP 409, stale/wrong project blocked')
  if(!available) return {p}

  const authorize=async()=>{
    const approved=await preview(p,true)
    await press('#lb-fragments','Space')
    assert.ok(await el(a('Run')).isDisabled())
    await press('#lb-consent','Space')
    assert.ok(await el(a('Run')).isEnabled())
    await press('#lb-fragments','Space')
    assert.ok(await el(a('Run')).isDisabled())
    await press('#lb-fragments','Space')
    return approved
  }
  if(env.MW_WEB_LI_BASIS_CANCEL==='1') {
    await authorize()
    await click(a('Run'))
    await page.waitForSelector('#lb-cancel:enabled')
    await page.keyboard.press('Escape')
    await press('#lb-cancel')
    await page.waitForSelector('#lb-failed',{timeout:90000})
    await wait()
    assert.equal(hits('cancel'),1)
    assert.equal(hits('run'),1)
    assert.deepEqual(await read(p),p)
    assert.equal(await count('#lb-view'),0)
    await shot('lb-cancelled')
    await close()
    console.log('PASS real request to cancel, no result written')
    return {p}
  }
  const approved=await authorize()
  await shot('lb-authorized')
  // Interrupt only the first job status read; resume polling the same real run.
  await page.route('**/api/jobs/*',r=>r.abort(),{times:1})
  const submission=await post(a('Run'),route+'run')
  assert.deepEqual(latest(route+'run'),{plan_id:id,preview_id:approved.preview_id,confirm_fragments:true,consent:true})
  await page.waitForSelector('#lb-unknown,#lb-history,#lb-failed')
  if(await count('#lb-unknown')) {
    await shot('lb-resume')
    await press(a('Resume'))
  }
  await page.waitForSelector('#lb-history,#lb-error,#lb-failed,#lb-unknown',{timeout:180000})
  await wait()
  assert.equal(await count('#lb-history'),1,await el('body').innerText().then(s=>s.slice(-280)))
  assert.equal(hits('run'),1)
  p=await read(p)
  assert.equal(p.li_basis_runs.length,1)
  assert.equal(p.li_basis_runs[0].run_id,submission.li_basis_run_id)
  assert.deepEqual(p.results,[])
  assert.doesNotMatch(await page.innerText('#app'),/暂无计算结果/)
  await shot('lb-history')
  const v=await view(p)
  assert.equal(v.input_sha256,approved.input_sha256)
  await shot('lb-results')
  const before=writes.length
  await press('#lb-full','Space')
  for(const key of ['raw','cp','bsse']) {
    const values=(await page.locator('#lb-table [data-metric='+key+'] td').allTextContents()).map(Number)
    assert.deepEqual(values,[...v.levels,v.delta].map(l=>l[key+'_kj_mol']))
    near(values[1]-values[0],values[2])
  }
  await press('#lb-scf summary','Space')
  const energies=(await page.locator('.lb-points tbody td:last-child').allTextContents()).map(Number)
  assert.deepEqual(energies,v.levels.flatMap(l=>l.points.map(x=>x.energy_eh)))
  assert.equal(writes.length,before)
  await press('#lb-scf summary','Space')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await shot('lb-results-320')
  await press('#lb-scf summary','Space')
  await el('.lb-points').evaluate(t=>t.scrollIntoView({block:'start'}))
  await shot('lb-points-320')
  await download(v,'download')
  await close()
  await page.waitForSelector(a('View')+':focus')
  console.log('PASS real 4-atom PySCF ten SCFs, CP kJ/mol SVP, TZVP, difference:',v.svp_cp_kj_mol,v.tzvp_cp_kj_mol,v.delta_cp_kj_mol)
  console.log('PASS single submission, two consents, full-precision table, ZIP CSV and JSON replay')
  // Simulate a missing point in the result response. Do not alter original files.
  const partial=structuredClone(v)
  partial.levels[1].points.pop()
  await page.route('**/li_basis/result',r=>r.fulfill({json:partial}),{times:1})
  await press(a('View'))
  await page.waitForSelector('#lb-error')
  assert.equal(await count('#lb-table'),0)
  assert.equal(await count(save('download')),0)
  const retry=await view(p,a('Refresh'))
  assert.notEqual(retry.preview_id,v.preview_id)
  assert.deepEqual(retry.levels,v.levels)
  await close()
  assert.equal(hits('run'),1)
  assert.deepEqual(await read(p),p)
  console.log('PASS missing fragment rejected, no export, recovered same batch without running again')
  return {p,input:v.input_sha256}
}
