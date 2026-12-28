// Loopback-only. A configured MW_WEB_PYSCF_PYTHON runs real SCFs on the
// built-in water example. No simulated orbital values or VMD execution here.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const fs=require('node:fs')
const path=require('node:path')
const digest=bytes=>require('node:crypto').createHash('sha256').update(bytes).digest('hex')
const route='/frontier/'

// Independently read the downloaded CUBEs. Compare the original headers and
// every point on the user-selected plane, not just a few screenshots.
function checkArchive(python,env,archive,view,csv) {
  const {input_sha256,geometry_sha256,orbitals,atom_count,grid}=view
  const metadata={input_sha256,geometry_sha256,atom_count,grid,
    cubes:orbitals?.map(o=>[o.index,o.label,o.cube_sha256])}
  execFileSync(python,['-B','-c',`import csv,json,sys,zipfile
from hashlib import sha256
meta=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert len(z.namelist())==len(set(z.namelist()))
    blobs={n:z.read(n) for n in z.namelist() if not n.endswith('/')}
    for line in blobs['SHA256SUMS'].decode().splitlines():
        expected,k=line.split('  ',1)
        assert sha256(blobs[k]).hexdigest()==expected
    ids={sha256(raw).hexdigest():k for k,raw in blobs.items()}
    assert meta['input_sha256'] in ids
    assert meta['geometry_sha256'] in ids
    assert not any(b'preview_id' in b for b in blobs.values())
    if 'cubes' not in meta:
        assert not any(k.endswith('.cube') for k in blobs)
        sys.exit(0)
    assert 'view.vmd' in blobs and 'frontier.svg' in blobs
    assert any(n.endswith('.csv') for n in blobs)
    cubes={}
    origin=meta['grid']['origin_angstrom']
    step=meta['grid']['step_angstrom']
    for index,name,digest in meta['cubes']:
        text=blobs[ids[digest]].decode('ascii').splitlines()
        assert text[0].startswith(f"MolWeave MO {index} {name} ")
        assert int(text[2].split()[0])==meta['atom_count']
        for k in range(3):
            assert int(text[3+k].split()[0])==49
            assert abs(float(text[2].split()[1+k])*.52917721092-origin[k])<1e-10
            assert abs(float(text[3+k].split()[1+k])*.52917721092-step[k])<1e-10
        values=list(map(float,' '.join(text[6+meta['atom_count']:]).split()))
        assert len(values)==49**3 and max(values)>min(values)
        cubes[index]=(name,values)
    if len(sys.argv)>2:
        with open(sys.argv[2],encoding='utf-8-sig',newline='') as f:
            rows=list(csv.DictReader(f))
        assert len(rows)==49**2 and len({(r['i'],r['j'],r['k']) for r in rows})==49**2
        for row in rows:
            i,j,k=p=[int(row[a])-1 for a in 'ijk']
            assert p['xyz'.index(row['axis'])]==int(row['layer'])-1
            for d in range(3):
                assert abs(float(row['xyz'[d]+'_angstrom'])-origin[d]-p[d]*step[d])<1e-10
            for side in 'AB':
                label,cube=cubes[int(row[side+'_number'])]
                assert row[side+'_label']==label
                assert float(row[side+'_bohr^-3/2'])==cube[(i*49+j)*49+k]
`,archive,...csv?[csv]:[]],{env,input:JSON.stringify(metadata)})
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,work,python,reopen})=>{
  const start=Date.now()
  const sample=env.MW_WEB_FRONTIER_SAMPLE||'water'
  assert.ok(['water','li','co2'].includes(sample))
  const homo=sample==='co2'?11:sample==='li'?6:5
  const a=k=>act('frontier'+k)
  const saveButton=k=>a('Save')+'[data-format="'+k+'"]'
  const count=s=>page.locator(s).count()
  const hit=k=>writes.filter(w=>w.path.endsWith(route+k)).length
  const press=(s,key='Enter')=>el(s).press(key)
  const read=p=>fetch(base+'/api/projects/'+p.id).then(r=>r.json())
  const close=async()=>{await page.keyboard.press('Escape');await page.waitForSelector('dialog',{state:'hidden'})}
  const check=async selector=>{
    await page.waitForSelector(selector+',#fo-error,#fo-unknown,#fo-failed',{timeout:90000})
    assert.ok(await count(selector),await page.innerText('dialog'))
  }
  const input=async(p,available)=>{
    const v=await post(a('Open'),route+'preview')
    await check(saveButton('inputs'))
    assert.deepEqual(latest(route+'preview'),{plan_id:p.selected_plan_id})
    assert.equal(v.available,available)
    assert.equal(v.system_id,'s1')
    assert.equal(v.geometry_sha256,digest(v.xyz))
    assert.equal(v.xyz,p.structures[0].xyz)
    assert.equal(v.source_sha256,digest(p.systems[0].text))
    assert.equal(v.grid.size,49)
    assert.equal(v.atom_count,sample==='li'?4:3)
    assert.equal(v.charge,sample==='li'?1:0)
    assert.equal(v.electrons,homo*2)
    assert.equal(await count(a('Run')),Number(available))
    assert.equal(await count('#fo-consent:checked'),0)
    if(available) assert.ok(await el(a('Run')).isDisabled())
    return v
  }
  const download=async(format,v,suffix='')=>{
    const name='MolWeave-frontier'+(format==='inputs'?'-inputs.zip':format==='download'?'.zip':'-slice.'+format)
    const [file]=await Promise.all([page.waitForEvent('download',{timeout:30000}),click(saveButton(format))])
    const target=path.join(work,type+'-'+v.method+suffix+'-'+name)
    await file.saveAs(target)
    await page.waitForSelector('#fo-body:not([aria-busy])')
    assert.equal(file.suggestedFilename(),name)
    assert.ok(fs.statSync(target).size>128)
    assert.deepEqual(latest(route+(['csv','png'].includes(format)?'check':format)),{
      plan_id:v.plan_id,preview_id:v.preview_id,...v.run_id?{run_id:v.run_id}:{}
    })
    return target
  }
  const result=async(p,i=0)=>{
    const h=p.frontier_runs[i]
    const response=await post(a('View')+'[data-i="'+i+'"]',route+'result')
    await check('#fo-plane-a')
    assert.deepEqual(latest(route+'result'),{plan_id:p.selected_plan_id,run_id:h.run_id})
    for(const k of Object.keys(h)) assert.equal(response[k],h[k],k)
    assert.equal(response.homo,homo)
    assert.equal(response.lumo,homo+1)
    if(sample==='co2') {
      assert.ok(response.warnings.some(w=>w.includes('简并')))
      assert.match(await page.innerText('#fo-view .warning'),/简并/)
    }
    assert.equal(response.orbitals.length,4)
    assert.ok(Math.abs(response.gap_eh*27.211386245981-response.gap_ev)<1e-8)
    assert.equal(await page.inputValue('#fo-a'),String(homo))
    assert.equal(await page.inputValue('#fo-b'),String(homo+1))
    assert.match(await page.innerText('#fo-view'),/相位/)
    return response
  }
  if(reopen) {
    const {p,cubes}=reopen
    await click(act('history'))
    await click(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    assert.deepEqual(await read(p),p)
    if(cubes) {
      await go(3)
      const v=await result(p)
      assert.deepEqual(v.orbitals.map(o=>o.cube_sha256),cubes)
      const zip=await download('download',v,'-restart')
      checkArchive(python,env,zip,v)
      await close()
    }
    await go(2)
    await input(p,false)
    await close()
    assert.equal(hit('run'),0)
    assert.deepEqual(await read(p),p)
    console.log('PASS restart without engine',cubes?'verified saved run, CUBEs and ZIP':'input review only')
    return
  }

  const available=Boolean(env.MW_WEB_PYSCF_PYTHON)
  page.setDefaultTimeout(30000)
  const picked=sample==='li'?'li-pbe0-svp':sample==='co2'||env.MW_WEB_FRONTIER_PBE0==='1'?'pbe0-svp':'hf-sto3g'
  let p
  if(sample==='water') p=await plan('水分子',picked)
  else {
    const i=boot.examples.findIndex(e=>e.name===(sample==='co2'?'线性二氧化碳':'水分子'))
    assert.ok(i>=0)
    await click(act('examples'))
    await click(act('example')+'[data-i="'+i+'"]')
    if(sample==='li') {
      await page.selectOption('[data-system=format]','xyz')
      await page.fill('[data-system=name]','单水合锂')
      await page.fill('[data-system=text]','4\nsynthetic\nO 0 0 0\nH 0.757 0.586 0\nH -0.757 0.586 0\nLi 0 -1.95 0\n')
      await page.fill('[data-system=charge]','1')
    }
    await page.fill('#direction',sample==='co2'?'几何优化与振动频率':'气相固定几何单点复算')
    const draft=await post('#generate','/projects')
    const index=draft.plans.findIndex(r=>r.id===picked&&r.ready)
    assert.ok(index>=0)
    await click(act('focus')+'[data-i="'+index+'"]')
    p=await post(act('selectPlan'),'/select')
  }
  const first=await input(p,available)
  assert.equal(first.method,picked==='hf-sto3g'?'HF':'PBE0')
  assert.equal(first.basis,picked==='hf-sto3g'?'STO-3G':'def2-SVP')
  await shot('frontier-preview')
  const inputs=await download('inputs',first)
  checkArchive(python,env,inputs,first)
  if(available) await press('#fo-consent','Space')
  await close()
  assert.equal(hit('run'),0)
  assert.deepEqual(await read(p),p)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await el(a('Open')).evaluate(n=>n.scrollIntoView({block:'center'}))
  await shot('frontier-entry-320')
  await press(a('Open'))
  await check(saveButton('inputs'))
  assert.equal(await count('#fo-consent:checked'),0)
  await shot('frontier-preview-320')
  // Only the browser clock is advanced here. Test real server invalidation below.
  await page.evaluate(()=>{window.restoreClock=Date.now;Date.now=()=>window.restoreClock()+610000})
  await click(saveButton('inputs'))
  await page.waitForSelector('#fo-error')
  await page.evaluate(()=>{Date.now=window.restoreClock;delete window.restoreClock})
  assert.equal(hit('inputs'),1)
  await press(a('Refresh'))
  await check(saveButton('inputs'))
  assert.equal(await count('#fo-consent:checked'),0)
  await close()
  assert.equal(await count(a('Open')+':focus'),1)
  await page.emulateMedia({colorScheme:'light'})
  await resize(1380)
  // A slow preview must not replace another modal or carry a consent.
  let release
  const gate=new Promise(r=>{release=r})
  await page.route('**/frontier/preview',async r=>{await gate;await r.abort().catch(()=>{})},{times:1})
  const pending=page.waitForRequest(r=>r.url().endsWith(route+'preview'))
  await press(a('Open'))
  await pending
  await close()
  release()
  await page.waitForTimeout(80)
  assert.equal(await count('dialog[open]'),0)
  assert.equal(hit('run'),0)
  console.log('PASS',sample,picked,'preview, input hashes, disabled/lapsed consent, keyboard, delayed preview cancellation, dark 320px')
  if(!available) {
    assert.equal(await count(a('View')),0)
    return {p}
  }

  if(env.MW_WEB_FRONTIER_CANCEL==='1') {
    await input(p,true)
    await press('#fo-consent','Space')
    await click(a('Run'))
    await page.waitForSelector('#fo-cancel:not(:disabled)')
    await page.keyboard.press('Escape')
    await press('#fo-cancel')
    await page.waitForSelector('#fo-failed',{timeout:90000})
    await wait()
    assert.equal(hit('cancel'),1)
    assert.equal(hit('run'),1)
    assert.deepEqual(await read(p),p)
    await close()
    console.log('PASS actual cancellation within local service; no new project record')
    return {p}
  }

  // Application submits exactly once. Deliberately break only the first status
  // response, then resume that already-running real job (no duplicate SCF).
  const approved=await input(p,true)
  await press('#fo-consent','Space')
  assert.ok(await el(a('Run')).isEnabled())
  await page.route('**/api/jobs/*',r=>r.abort(),{times:1})
  const submission=await post(a('Run'),route+'run')
  assert.deepEqual(latest(route+'run'),{plan_id:p.selected_plan_id,preview_id:approved.preview_id,consent:true})
  await page.waitForSelector('#fo-unknown, #fo-history')
  if(await count('#fo-unknown')) await click(a('Resume'))
  await check('#fo-history')
  await wait()
  p=await read(p)
  assert.equal(p.frontier_runs.length,1)
  assert.equal(p.frontier_runs[0].run_id,submission.frontier_run_id)
  assert.equal(hit('run'),1)
  assert.equal(p.results.length,0)
  await shot('frontier-history')
  const v=await result(p)
  const saved=writes.length
  await shot('frontier-pair')
  const plane='#fo-plane-a',picker='#fo-slice'
  const initialLayer=Number(await page.inputValue(picker))
  const before=await page.innerText('#fo-readout')
  await press(plane,'ArrowLeft')
  assert.notEqual(await page.innerText('#fo-readout'),before)
  await press(plane,'ArrowRight')
  assert.equal(await page.innerText('#fo-readout'),before)
  await press(plane,initialLayer===49?'PageDown':'PageUp')
  assert.equal(Number(await page.inputValue(picker)),initialLayer+(initialLayer===49?-1:1))
  await press(a('Axis')+'[data-axis=x]')
  await page.selectOption('#fo-atom','2')
  const spot=v.atoms[1].xyz_angstrom.map((x,i)=>Math.round((x-v.grid.origin_angstrom[i])/v.grid.step_angstrom[i]))
  const idx=(spot[0]*49+spot[1])*49+spot[2]
  assert.match(await page.innerText('#fo-readout'),new RegExp(spot.map(x=>x+1).join(' , ')))
  for(const [i,key] of ['a','b'].entries()) {
    const x=Buffer.from(v.orbitals[i+1].values_b64,'base64').readDoubleLE(idx*8)
    assert.ok((await page.innerText('#fo-val-'+key)).includes(x===0?'0':x.toExponential(4)))
  }
  await click('#fo-plane-b')
  assert.equal(await page.inputValue('#fo-atom'),'')
  await page.selectOption('#fo-a',String(homo+1))
  assert.equal(await page.inputValue('#fo-b'),String(homo))
  await press(a('Swap'))
  await page.selectOption('#fo-b',String(homo+2))
  await press(a('Strong'))
  await press('#fo-full','Space')
  assert.equal(await page.inputValue('#fo-a'),String(homo))
  assert.equal(await page.inputValue('#fo-b'),String(homo+2))
  await press('#fo-levels summary')
  assert.equal(await count('#fo-levels .fo-table>div'),v.levels.length)
  assert.equal(writes.length,saved)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await el('.fo-tools').evaluate(n=>n.scrollIntoView({block:'start'}))
  await shot('frontier-pair-320')
  await el('#fo-levels').evaluate(n=>n.scrollIntoView({block:'start'}))
  await shot('frontier-levels-320')
  await press(a('Files'))
  assert.equal(await count(saveButton('png')+':focus'),1)
  const csv=await download('csv',v)
  const png=fs.readFileSync(await download('png',v))
  assert.equal(png.readUInt32BE(16),2160)
  assert.equal(png.readUInt32BE(20),1450)
  const zip=await download('download',v)
  checkArchive(python,env,zip,v,csv)
  console.log('PASS real',v.method,v.basis,'gap/eV',v.gap_ev,'SCF cycles',v.cycles,'cursor, linked controls, 4 CUBE hashes, 2401 CSV A/B values, PNG, ZIP, VMD script present only')

  // Another local view invalidates this page's ticket on the real service.
  const old=await page.request.post(base+'/api/projects/'+p.id+route+'result',{
    data:{plan_id:v.plan_id,run_id:v.run_id},headers:{'X-MolWeave-Token':boot.token,Origin:base}
  })
  assert.ok(old.ok(),String(old.status()))
  await old.dispose()
  await click(saveButton('png'))
  await page.waitForSelector('#fo-error')
  assert.equal(await count(plane),0)
  assert.equal(await count(a('Save')),0)
  await close()
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await result(p)
  // Withhold this test's own LUMO file after opening it. Both a fresh
  // recheck and a download must fail closed until the original is restored.
  assert.equal(env.MOLWEAVE_HOME,path.join(work,type+'-projects'))
  assert.match(p.id,/^[0-9a-f]{32}$/)
  const folder=path.join(env.MOLWEAVE_HOME,p.id,'files')
  const paths=fs.readdirSync(folder).filter(id=>/^[0-9a-f]{32}$/.test(id))
    .map(id=>path.join(folder,id,'lumo.cube')).filter(x=>fs.existsSync(x))
  assert.equal(paths.length,1)
  const original=paths[0],missing=original+'.offline-test'
  assert.equal(digest(fs.readFileSync(original)),v.orbitals.find(o=>o.label==='LUMO').cube_sha256)
  fs.renameSync(original,missing)
  try {
    await click(saveButton('download'))
    await page.waitForSelector('#fo-error')
    assert.equal(await count('#fo-view'),0)
    await shot('frontier-missing')
    await press(a('Refresh'))
    await page.waitForSelector('#fo-error')
    assert.equal(await count(a('Save')),0)
  } finally {fs.renameSync(missing,original)}
  await press(a('Refresh'))
  await check('#fo-plane-a')
  await close()
  assert.equal(hit('run'),1)
  assert.deepEqual(await read(p),p)
  console.log('PASS stale viewer and missing LUMO rejected, restored original and clean reread, project unchanged, elapsed ms',Date.now()-start)
  return {p,cubes:v.orbitals.map(o=>o.cube_sha256)}
}
