// Real loopback workflow. Without MW_WEB_PYSCF_PYTHON, only the drawing
// primitive sees a synthetic fixture, never the project or the engine.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const sha=data=>require('node:crypto').createHash('sha256').update(data).digest('hex')
const route='/esp/'

// Independently reconstruct the displayed crossing coordinates and potentials
// from the two downloaded CUBEs and the lower-end grid indices.
function checkArchive(python,env,file,v) {
  execFileSync(python,['-B','-c',`import csv,hashlib,json,math,sys,zipfile
data=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as archive:
    names=archive.namelist()
    assert len(set(names))==len(names)
    blobs={name:archive.read(name) for name in names if not name.endswith('/')}
    hashes={k:hashlib.sha256(val).hexdigest() for k,val in blobs.items()}
    for row in blobs["SHA256SUMS"].decode().splitlines():
        expected,k=row.split('  ',1)
        assert hashes[k]==expected
    assert data["input_sha256"] in hashes.values()
    assert data["geometry_sha256"] in hashes.values()
    assert all(b'preview_id' not in raw for raw in blobs.values())
    if 'points' not in data:
        assert not any(k.endswith('.cube') for k in names)
        sys.exit(0)
    assert 'surface.svg' in blobs and 'view.tcl' in blobs
    assert ('surface-wide.svg' in blobs)==bool(data['charge'])
    summary=json.loads(blobs['summary.json'])
    assert summary['points']==data['points'] and summary['edges']==data['edges']
    assert b'density.cube' in blobs['view.tcl'] and b'potential.cube' in blobs['view.tcl']
    cubes=[]
    g=data['grid']
    for name in ['density.cube','potential.cube']:
        lines=blobs[name].decode('ascii').splitlines()
        n=int(lines[2].split()[0])
        assert n==data['atom_count']
        for a in range(3):
            assert int(lines[3+a].split()[0])==49
            assert abs(float(lines[2].split()[a+1])*data['bohr_angstrom']-g['origin_angstrom'][a])<1e-9
            assert abs(float(lines[3+a].split()[a+1])*data['bohr_angstrom']-g['step_angstrom'][a])<1e-9
        f=list(map(float,' '.join(lines[n+6:]).split()))
        assert len(f)==49**3 and all(map(math.isfinite,f))
        cubes.append(f)
    rho,esp=cubes
    assert min(rho)>=0 and min(rho)<.001<max(rho)
    table=list(csv.reader(blobs['surface.csv'].decode('utf-8-sig').splitlines()))
    assert len(table)==len(data['points'])+1
    for i,(p,edge) in enumerate(zip(data['points'],data['edges']),1):
        a,x,y,z,t=edge
        l=x*49*49+y*49+z
        h=l+[49*49,49,1][a]
        assert (rho[l]<.001)!=(rho[h]<.001)
        assert abs((.001-rho[l])/(rho[h]-rho[l])-t)<1e-10
        for k,index in enumerate([x,y,z]):
            assert abs(g['origin_angstrom'][k]+(index+(t if k==a else 0))*g['step_angstrom'][k]-p[k])<1e-10
        assert abs(esp[l]+(esp[h]-esp[l])*t-p[3])<1e-10
        assert int(table[i][0])==i
        assert list(map(float,table[i][1:5]))==p
        assert table[i][5]=="XYZ"[a]
        assert list(map(float,table[i][6:]))==edge[1:]
`,file],{input:JSON.stringify(v),env})
}

async function offlinePlot(page) {
  const check=await page.evaluate(async()=>{
    const {createView,paintSurface,locate,pick,saveImage}=await import('/assets/esp-plot.js')
    const canvas=document.createElement('canvas')
    canvas.width=380;canvas.height=270
    document.body.append(canvas)
    try {
      const points=[[-1,0,0,-.09],[1,0,0,.1],[0,0,-1,-.01],[0,0,1,.01],[0,1,0,.05],[0,-1,0,-.05]]
      const s=createView({points,atoms:[{xyz_angstrom:[0,0,0],index:1,element:'C'}],grid:{step_angstrom:[.1,.1,.1]},
        method:'SYNTHETIC',basis:'TEST',minimum_index:0,maximum_index:1,point_count:6,charge:0,
        minimum_au:-.09,maximum_au:.1,pyscf_version:'TEST',run_id:'SYNTHETIC'})
      locate(s,3)
      const f=paintSurface(canvas,s)
      const blob=await saveImage(s,'TEST')
      return [f.nodes.length,pick(f,f.selected.x,f.selected.y),blob.type]
    } finally {canvas.remove()}
  })
  assert.deepEqual(check,[6,3,'image/png'])
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,work,python,reopen})=>{
  const sample=env.MW_WEB_ESP_SAMPLE||'water',available=!!env.MW_WEB_PYSCF_PYTHON
  assert.ok(['water','li','co2'].includes(sample))
  const chosen=sample==='li'?'li-pbe0-svp':sample==='co2'||env.MW_WEB_ESP_PBE0==='1'?'pbe0-svp':'hf-sto3g'
  const a=k=>act('esp'+k),save=k=>a('Save')+'[data-format="'+k+'"]'
  const count=s=>page.locator(s).count()
  const hits=k=>writes.filter(w=>w.path.endsWith(route+k)).length
  const press=(sel,key='Enter')=>el(sel).press(key)
  const read=p=>fetch(base+'/api/projects/'+p.id).then(r=>r.json())
  const close=async()=>{await page.keyboard.press('Escape');await page.waitForSelector('dialog',{state:'hidden'})}
  const check=async selector=>{
    await page.waitForSelector(selector+',#esp-error,#esp-unknown,#esp-failed',{timeout:90000})
    assert.ok(await count(selector),await page.innerText('dialog'))
  }
  const screen=async name=>{
    await shot('esp-'+name)
    const bad=await page.evaluate(()=>[...document.querySelectorAll('#esp-body,.esp-grid,.esp-tools,.esp-number,.esp-side,.esp-footer,.esp-peaks,.esp-legend')]
      .filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.scrollWidth,e.clientWidth]))
    assert.deepEqual(bad,[])
  }
  async function start(p,enabled) {
    const v=await post(a('Open'),route+'preview')
    await check(save('inputs'))
    assert.deepEqual(latest(route+'preview'),{plan_id:p.selected_plan_id})
    assert.equal(v.available,enabled)
    assert.equal(v.xyz,p.structures[0].xyz)
    assert.equal(v.source_sha256,sha(p.systems[0].text))
    assert.equal(v.geometry_sha256,sha(v.xyz))
    assert.equal(v.grid.size,49)
    assert.equal(v.isovalue,.001)
    assert.equal(v.charge,sample==='li'?1:0)
    assert.equal(v.electrons,sample==='li'?12:sample==='co2'?22:10)
    assert.equal(v.method,chosen==='hf-sto3g'?'HF':'PBE0')
    assert.equal(await count('#esp-consent:checked'),0)
    assert.equal(await count(a('Run')),Number(enabled))
    if(enabled) assert.ok(await el(a('Run')).isDisabled())
    return v
  }
  const download=async(k,v,tag='')=>{
    const pending=page.waitForEvent('download',{timeout:45000})
    await click(save(k))
    const d=await pending
    const name='MolWeave-esp'+(k==='inputs'?'-inputs.zip':k==='download'?'.zip':'.png')
    assert.equal(d.suggestedFilename(),name)
    const file=path.join(work,type+'-'+v.method+tag+'-'+name)
    await d.saveAs(file)
    await page.waitForSelector('#esp-body:not([aria-busy])')
    assert.deepEqual(latest(route+(k==='png'?'check':k)),{
      plan_id:v.plan_id,preview_id:v.preview_id,...v.run_id?{run_id:v.run_id}:{}
    })
    if(k==='png') {
      const bytes=fs.readFileSync(file)
      assert.deepEqual([bytes.readUInt32BE(16),bytes.readUInt32BE(20)],[2048,1680])
    } else checkArchive(python,env,file,v)
    return file
  }
  async function open(p) {
    const h=p.esp_runs[0]
    const v=await post(a('View'),route+'result')
    await check('#esp-map')
    assert.deepEqual(latest(route+'result'),{plan_id:p.selected_plan_id,run_id:h.run_id})
    for(const key of Object.keys(h)) assert.equal(v[key],h[key],key)
    const values=v.points.map(p=>p[3])
    assert.equal(Math.min(...values),v.minimum_au)
    assert.equal(Math.max(...values),v.maximum_au)
    assert.equal(values.filter(x=>x<-.05).length,v.below_scale)
    assert.equal(values.filter(x=>x>.05).length,v.above_scale)
    assert.equal(await page.inputValue('#esp-index'),String(v.minimum_index+1))
    assert.ok(Math.abs(v.electrons-v.trace_ds)<1e-5)
    return v
  }
  if(reopen) {
    const {p,verified}=reopen
    await click(act('history'))
    await click(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    assert.deepEqual(await read(p),p)
    if(verified) {
      await go(3)
      const v=await open(p)
      assert.deepEqual(sha(JSON.stringify(v.points)),verified)
      await download('download',v,'-reopened')
      await close()
    }
    await go(2)
    await start(p,false)
    await close()
    assert.equal(hits('run'),0)
    assert.deepEqual(await read(p),p)
    console.log('PASS restart without engine',verified?'same ESP points, CUBEs and rechecked ZIP':'preview only')
    return
  }
  page.setDefaultTimeout(30000)
  let p
  if(sample==='water') p=await plan('水分子',chosen)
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
    const index=draft.plans.findIndex(r=>r.id===chosen&&r.ready)
    assert.ok(index>=0)
    await click(act('focus')+'[data-i="'+index+'"]')
    p=await post(act('selectPlan'),'/select')
  }
  assert.equal(await count(a('Open')),1)
  assert.equal(await count(act('frontierOpen')),1)
  const first=await start(p,available)
  await screen('preview')
  await download('inputs',first)
  if(available) await press('#esp-consent','Space')
  await close()
  assert.equal(hits('run'),0)
  assert.deepEqual(await read(p),p)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await el(a('Open')).evaluate(b=>b.scrollIntoView({block:'center'}))
  await screen('entry-320')
  await press(a('Open'))
  await check(save('inputs'))
  await screen('preview-320')
  await page.evaluate(()=>{window.restoreClock=Date.now;Date.now=()=>window.restoreClock()+610000})
  await click(save('inputs'))
  await page.waitForSelector('#esp-error')
  await page.evaluate(()=>{Date.now=window.restoreClock;delete window.restoreClock})
  assert.equal(hits('inputs'),1)
  await press(a('Refresh'))
  await check(save('inputs'))
  assert.equal(await count('#esp-consent:checked'),0)
  await close()
  assert.equal(await count(a('Open')+':focus'),1)
  await page.emulateMedia({colorScheme:'light'})
  await resize(1380)
  await page.route('**/esp/preview',r=>r.fulfill({contentType:'application/json',json:{...first,task:'frontier'}}),{times:1})
  await click(a('Open'))
  await page.waitForSelector('#esp-error')
  assert.equal(await count(a('Run')),0)
  await close()
  let release
  const gate=new Promise(r=>{release=r})
  await page.route('**/esp/preview',async r=>{await gate;await r.abort().catch(()=>{})},{times:1})
  const pending=page.waitForRequest(r=>r.url().endsWith(route+'preview'))
  await press(a('Open'))
  await pending
  await close()
  await click(act('frontierOpen'))
  release()
  await page.waitForSelector('#fo-body')
  assert.equal(await count('#esp-body'),0)
  await close()
  assert.equal(hits('run'),0)
  console.log('PASS',sample,chosen,'real preview and inputs; simulated clock expiry, bad binding, delayed preview, focus, independent frontier, dark 320 px')
  if(!available) {
    await offlinePlot(page)
    assert.deepEqual(await read(p),p)
    console.log('PASS synthetic projection and PNG only; PySCF not enabled, no project result')
    return {p}
  }

  const approved=await start(p,true)
  await press('#esp-consent','Space')
  if(env.MW_WEB_ESP_CANCEL==='1') {
    await click(a('Run'))
    await page.waitForSelector('#esp-cancel:not(:disabled)')
    await page.keyboard.press('Escape')
    await press('#esp-cancel')
    await page.waitForSelector('#esp-failed',{timeout:90000})
    await wait()
    assert.equal(hits('cancel'),1)
    assert.equal(hits('run'),1)
    assert.deepEqual(await read(p),p)
    await close()
    console.log('PASS actual authorized job cancellation, original project unchanged')
    return {p}
  }
  // Interrupt only one status response and resume the same job.
  await page.route('**/api/jobs/*',r=>r.abort(),{times:1})
  const task=await post(a('Run'),route+'run')
  assert.deepEqual(latest(route+'run'),{plan_id:p.selected_plan_id,preview_id:approved.preview_id,consent:true})
  await page.waitForSelector('#esp-unknown,#esp-history')
  if(await count('#esp-unknown')) await click(a('Resume'))
  await check('#esp-history')
  await wait()
  p=await read(p)
  assert.equal(p.esp_runs.length,1)
  assert.equal(p.esp_runs[0].run_id,task.esp_run_id)
  assert.equal((p.frontier_runs||[]).length,0)
  assert.equal(p.results.length,0)
  assert.equal(hits('run'),1)
  await screen('history')
  // A valid payload with an altered position must not produce a chart.
  await page.route('**/esp/result',async r=>{
    const response=await r.fetch(),v=await response.json()
    v.points[0][1]+=1
    await r.fulfill({response,json:v})
  },{times:1})
  await click(a('View'))
  await page.waitForSelector('#esp-error')
  assert.equal(await count('#esp-map'),0)
  assert.equal(await count(a('Save')),0)
  await close()
  const v=await open(p)
  assert.equal(v.geometry_sha256,approved.geometry_sha256)
  assert.equal(v.input_sha256,approved.input_sha256)
  await screen('surface')
  const map='#esp-map'
  const position=()=>page.innerText('#esp-overlap')
  const point=async id=>{
    assert.equal(await page.inputValue('#esp-index'),String(id+1))
    const label=await el('#esp-exact').textContent()
    assert.ok(label.includes('V = '+v.points[id][3]+' Eh/e'))
    assert.ok(label.includes(v.points[id].slice(0,3).join(' , ')))
    assert.ok(label.includes('比例 '+v.edges[id][4]))
    assert.match(await el('.esp-mobile-value').textContent(),new RegExp('#'+(id+1)+'\\s'))
  }
  await point(v.minimum_index)
  await press(a('Peak')+'[data-point="'+v.maximum_index+'"]')
  await point(v.maximum_index)
  await press(a('Plane')+'[data-view=XY]')
  await press(map,'ArrowLeft')
  await page.waitForFunction(()=>!document.querySelector('.esp-tools [aria-pressed=true]'))
  await press(map,'Home')
  await page.waitForSelector('[data-view=iso][aria-pressed=true]')
  await page.fill('#esp-index','1')
  await press('#esp-index')
  await point(0)
  await press(map,'PageDown')
  await page.waitForFunction(()=>document.querySelector('#esp-index').value==='2')
  await point(1)
  await press(a('Prev'))
  assert.ok(await el(a('Prev')).isDisabled())
  await page.fill('#esp-index',String(v.point_count+1))
  await press('#esp-index')
  assert.match(await position(),/请输入/)
  await click(a('Next'))
  await point(1)
  await click(a('Face'))
  const r=await el(map).boundingBox()
  const x=r.x+r.width*.52,y=r.y+r.height*.47
  await page.mouse.move(x,y)
  await page.mouse.down()
  await page.mouse.move(x+55,y-24,{steps:8})
  await page.mouse.up()
  await page.waitForTimeout(150)
  await point(1)
  await page.mouse.click(x,y)
  const clicked=Number(await page.inputValue('#esp-index'))
  assert.ok(clicked>1&&clicked<=v.point_count&&clicked!==2)
  await point(clicked-1)
  await page.uncheck('#esp-labels')
  await page.check('#esp-fine')
  if(sample==='li') {
    assert.ok(v.above_scale>0)
    assert.equal(await count('#esp-wide-scale:checked'),0)
    await page.check('#esp-wide-scale')
    assert.match(await page.innerText('.esp-legend'),/0\.60/)
    await point(clicked-1)
    await page.check('#esp-labels')
    await page.uncheck('#esp-fine')
    await screen('wide-scale')
  } else assert.equal(await count('#esp-wide-scale'),0)
  await page.check('#esp-labels')
  await page.uncheck('#esp-fine')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await el(map).evaluate(node=>node.scrollIntoView({block:'center'}))
  await screen('mobile-map')
  await el('#esp-reading').evaluate(node=>node.scrollIntoView({block:'center'}))
  await screen('mobile-read')
  await point(clicked-1)
  await press(a('Files'))
  await download('png',v)
  await download('download',v)
  console.log('PASS real',sample,v.method,v.basis,'cycles',v.iterations,'Tr(DS)',v.trace_ds,
    'points',v.point_count,'range',v.minimum_au,v.maximum_au,'clipped',v.below_scale,v.above_scale,
    'rotation, picking, numeric selection, PNG, all CUBE edges and CSV rows checked, VMD script present only')
  const other=await page.request.post(base+'/api/projects/'+p.id+route+'result',{
    data:{plan_id:v.plan_id,run_id:v.run_id},headers:{'X-MolWeave-Token':boot.token,Origin:base}
  })
  assert.ok(other.ok(),String(other.status()))
  await other.dispose()
  await click(save('png'))
  await page.waitForSelector('#esp-error')
  assert.equal(await count(a('Save')),0)
  await close()
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await open(p)
  // Restrict this reversible file test to this browser's fresh isolated store.
  assert.equal(env.MOLWEAVE_HOME,path.join(work,type+'-projects'))
  assert.match(p.id,/^[0-9a-f]{32}$/)
  const folder=path.join(env.MOLWEAVE_HOME,p.id,'files')
  const paths=fs.readdirSync(folder).filter(id=>/^[0-9a-f]{32}$/.test(id))
    .map(id=>path.join(folder,id,'potential.cube')).filter(x=>fs.existsSync(x))
  assert.equal(paths.length,1)
  const original=paths[0],missing=original+'.offline-test'
  assert.equal(sha(fs.readFileSync(original)),v.cube_sha256['potential.cube'])
  fs.renameSync(original,missing)
  try {
    await click(save('download'))
    await page.waitForSelector('#esp-error')
    assert.equal(await count(map),0)
    await screen('missing')
    await press(a('Refresh'))
    await page.waitForSelector('#esp-error')
    assert.equal(await count(a('Save')),0)
  } finally {fs.renameSync(missing,original)}
  await press(a('Refresh'))
  await check(map)
  await close()
  assert.equal(hits('run'),1)
  assert.deepEqual(await read(p),p)
  console.log('PASS superseded local receipt, missing CUBE refused and restored, project unchanged')
  return {p,verified:sha(JSON.stringify(v.points))}
}
