// Local server, real silicon POSCAR and a synthetic P1 crystal. The optional
// IT92 test runs only with MW_WEB_GEMMI_PYTHON. No synthetic successful jobs.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const fs=require('node:fs')
const route='/xrd/'
const salt=`Rock salt teaching model
1.0
5.64 0 0
0 5.64 0
0 0 5.64
Na Cl
4 4
Direct
0 0 0
0 0.5 0.5
0.5 0 0.5
0.5 0.5 0
0.5 0.5 0.5
0.5 0 0
0 0.5 0
0 0 0.5`
const fixture=`data_synthetic
_cell_length_a 3
_cell_length_b 4
_cell_length_c 5
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 60
_space_group_name_H-M_alt 'P 1'
loop_
_atom_site_type_symbol
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Si 0 0 0
O 0.25 0 0`

function archive(file,v,env,python) {
  const check=String.raw`import csv, hashlib, io, json, sys, zipfile
with open(sys.argv[2],encoding='utf-8') as source:
    view=json.load(source)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    files={n:z.read(n) for n in z.namelist() if not n.endswith('/')}
    assert len(z.namelist())==len(set(z.namelist()))
    assert set('input.json pattern.json cell.xyz peaks.csv reflections.csv phases.csv powder.svg README.txt manifest.json SHA256SUMS'.split())<=set(files)
    hashes={name:hashlib.sha256(raw).hexdigest() for name,raw in files.items()}
    for line in files['SHA256SUMS'].decode().splitlines():
        expected,name=line.split('  ',1)
        assert hashes[name]==expected
    assert all(view['preview_id'].encode() not in b and b'Silicon diamond structure - illustrative' not in b for b in files.values())
    assert ('factors.json' in files)==('it92-request.json' in files)==(view['mode']=='it92')
    for k in ('peaks','reflections'):
        assert len(list(csv.reader(io.StringIO(files[k+'.csv'].decode('utf-8-sig')))))==1+len(view[k])
        assert json.loads(files['pattern.json'])[k]==view[k]
    manifest=json.loads(files['manifest.json'])
    assert manifest['kind']=='xrd'
    for key in ('source_sha256','structure_sha256','input_sha256','mode','run_id','producer_version','gemmi_version'):
        assert manifest[key]==view[key]
    assert hashes['input.json']==view['input_sha256'] and hashes['cell.xyz']==view['structure_sha256']
    def rows(name):
        return list(csv.DictReader(io.StringIO(files[name].decode('utf-8-sig'))))
    def number(x):
        return float(x) if x else None
    for record,actual in zip(rows('peaks.csv'),view['peaks'],strict=True):
        assert int(record['peak_index'])==actual['index'] and int(record['multiplicity'])==actual['multiplicity']
        assert number(record['relative_100'])==actual['relative'] and number(record['sum_F2_e2'])==actual['sum_f2']
    for record,actual in zip(rows('reflections.csv'),view['reflections'],strict=True):
        assert [int(record[k]) for k in 'hkl']==actual['hkl'] and int(record['peak_index'])==actual['peak_index']
        assert number(record['two_theta_deg'])==actual['two_theta'] and number(record['d_A'])==actual['d']
        assert number(record['F2_e2'])==actual['f2']
    assert len(rows('phases.csv'))==len(view['elements'])*view['reflection_count']
    assert b'<svg' in files['powder.svg'] and b'<script' not in files['powder.svg']`
  // A two-species pattern can exceed a synchronous stdin pipe on macOS.
  // Compare from a temporary fixture in the isolated test artifact directory.
  const expected=file+'.expected.json'
  fs.writeFileSync(expected,JSON.stringify(v),{flag:'wx',mode:0o600})
  try {execFileSync(python,['-B','-c',check,file,expected],{env,timeout:30000})}
  finally {fs.unlinkSync(expected)}
}

const reflection=(v,s)=>v.reflections.find(r=>r.hkl.join(' ')===s)
function checkSi(v) {
  // Independent enumeration in a conventional cubic cell, diamond basis.
  const expected=new Set()
  for(let h=-5;h<=5;h++) for(let k=-5;k<=5;k++) for(let l=-5;l<=5;l++) {
    const norm=Math.hypot(h,k,l),angle=2*Math.asin(norm*1.540598/(2*5.43))*180/Math.PI
    if(angle>=10&&angle<=90) expected.add([h,k,l].join())
  }
  for(const r of v.reflections) {
    const [h,k,l]=r.hkl
    assert.ok(expected.delete(r.hkl.join()))
    assert.ok(Math.abs(r.d-5.43/Math.hypot(h,k,l))<1e-11)
    assert.ok(Math.abs(r.two_theta-2*Math.asin(1.540598/(2*r.d))*180/Math.PI)<1e-10)
    const allEven=[h,k,l].every(a=>a%2===0),allOdd=[h,k,l].every(a=>a%2!==0)
    assert.equal(r.cancelled,!(allOdd||allEven&&(h+k+l)%4===0))
    if(v.mode==='geometry') assert.deepEqual([r.f,r.f0,r.f2],[null,null,null])
    else {
      assert.ok(r.f0[0]>0)
      const f2=r.cancelled?0:r.f0[0]**2*(allOdd?32:64)
      assert.ok(Math.abs(r.f2-f2)<1e-8)
    }
  }
  assert.equal(expected.size,0)
  assert.equal(v.peaks[reflection(v,'1 1 1').peak_index-1].multiplicity,8)
  assert.equal(v.peaks[reflection(v,'2 2 0').peak_index-1].multiplicity,12)
  if(v.mode==='it92') {
    assert.equal(v.gemmi_version,'0.7.5')
    assert.equal(Math.max(...v.peaks.map(g=>g.relative)),100)
    for(const g of v.peaks) {
      const sum=v.reflections.filter(r=>r.peak_index===g.index).reduce((a,r)=>a+r.f2,0)
      assert.ok(Math.abs(sum-g.sum_f2)<1e-7)
    }
  }
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,boot,type,env,work,python,reopen})=>{
  page.setDefaultTimeout(30000)
  const a=name=>act('xrd'+name)
  const zipName='MolWeave-xrd.zip',hasEngine=Boolean(env.MW_WEB_GEMMI_PYTHON)&&!reopen
  const press=(s,key='Enter')=>el(s).press(key)
  const get=s=>el(s).innerText()
  const count=s=>page.locator(s).count()
  const hits=s=>writes.filter(w=>w.path.endsWith(route+s)).length
  const load=id=>fetch(base+'/api/projects/'+id).then(r=>r.json())
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog[open]',{state:'detached'})
  }
  const open=async()=>{
    const start=writes.length
    await press(a('Open'))
    assert.equal(await count('#xr-wave:focus'),1)
    assert.equal(writes.length,start)
  }
  const idle=async()=>{
    await wait()
    await page.waitForSelector('#xr-work:not([aria-busy=true])',{state:'attached'})
  }
  const check=async()=>{
    await idle()
    assert.equal(await count('#xr-title'),1,await get('#xr-status'))
  }
  const preview=async()=>{
    const v=await post(a('Preview'),route+'preview')
    await check()
    assert.equal(v.mode,'geometry')
    assert.equal(v.available,hasEngine&&v.reflection_count>0)
    return v
  }
  const locate=async(s,pattern)=>{
    await page.fill('#xr-hkl',s)
    await press('#xr-hkl')
    assert.match(await get('#xr-found'),pattern)
  }
  const snap=async name=>{
    await el('dialog').evaluate(x=>{x.scrollTop=0})
    await shot('xrd-'+name)
  }
  const download=async(view,name)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(a('Download'))])
    await idle()
    assert.equal(d.suggestedFilename(),zipName)
    assert.deepEqual(latest(route+'download'),Object.fromEntries(['updated_at','system_id','plan_id','wavelength',
      'two_theta_min','two_theta_max','run_id','mode','preview_id'].map(k=>[k,view[k]])))
    const file=path.join(work,type+'-xrd-'+name+'.zip')
    await d.saveAs(file)
    archive(file,view,env,python)
  }
  const read=async record=>{
    const result=await post(a('Result')+'[data-run="'+record.run_id+'"]',route+'result')
    await check()
    assert.deepEqual(result.peaks,record.peaks)
    assert.deepEqual(result.reflections,record.reflections)
    assert.equal(await count(a('Confirm')),0)
    return result
  }
  if(reopen) {
    await click(act('history'))
    await click(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await open()
    assert.equal(await count(a('Result')),reopen.records.length)
    for(const r of reopen.records) {
      const v=await read(r)
      assert.equal(v.available,false)
      await locate('2 2 2',/按元素相消/)
      await download(v,'restored-'+v.mode)
      const requests=writes.length
      await press(a('Use'))
      assert.equal(await page.inputValue('#xr-wave'),String(r.wavelength))
      assert.equal(await page.inputValue('#xr-low'),String(r.two_theta_min))
      assert.equal(writes.length,requests)
    }
    // Temporarily withhold a test-generated artifact from this isolated project.
    assert.equal(env.MOLWEAVE_HOME,path.join(work,type+'-projects'))
    assert.match(reopen.id,/^[0-9a-f]{32}$/)
    const dir=path.join(env.MOLWEAVE_HOME,reopen.id,'files')
    const selected=reopen.records.at(-1)
    await read(selected)
    const file=fs.readdirSync(dir).filter(id=>/^[0-9a-f]{32}$/.test(id))
      .map(id=>path.join(dir,id,'pattern.json')).find(file=>fs.existsSync(file)&&JSON.parse(fs.readFileSync(file)).run_id===selected.run_id)
    assert.ok(file)
    const moved=file+'.offline-test'
    fs.renameSync(file,moved)
    try {
      await post(a('Download'),route+'download',409)
      await idle()
      assert.equal(await count('#xr-plot,'+a('Download')),0)
      await post(a('Result')+'[data-run="'+selected.run_id+'"]',route+'result',409)
      await idle()
      assert.equal(await count('#xr-plot,'+a('Download')),0)
    } finally {fs.renameSync(moved,file)}
    await read(selected)
    await close()
    assert.deepEqual(await load(reopen.id),reopen.project)
    assert.ok(writes.every(w=>w.path.endsWith(route+'result')||w.path.endsWith(route+'download')))
    console.log('PASS',type,'restart with no Gemmi or CP2K, verified history and ZIP, missing data refused and restored, project unchanged')
    return
  }
  const create=async source=>{
    await click(act('examples'))
    await click(act('example')+'[data-i="'+boot.examples.findIndex(x=>x.name==='晶体硅')+'"]')
    if(source) {
      await page.selectOption('[data-system=format]','cif')
      await page.fill('[data-system=text]',source)
    }
    return post('#generate','/projects')
  }
  const p=await create()
  const before=await load(p.id)
  assert.equal(p.selected_plan_id,null)
  await open()
  await page.fill('#xr-low','')
  assert.ok(await el(a('Preview')).isDisabled())
  await page.fill('#xr-low','90')
  assert.ok(await el(a('Preview')).isDisabled())
  await page.fill('#xr-wave','3.01')
  assert.ok(await el(a('Preview')).isDisabled())
  await press(a('Reset'))
  await shot('xrd-setup')
  const v=await preview()
  assert.deepEqual(latest(route+'preview'),{plan_id:null,system_id:'s1',updated_at:p.updated_at,wavelength:1.540598,two_theta_min:10,two_theta_max:90})
  checkSi(v)
  assert.equal(await count('#xr-plot [stroke-dasharray="4 4"]'),0)
  await locate('111',/未相消/)
  await snap('silicon')
  await locate('0 0 0',/原点/)
  await locate('7 0 0',/没有这个指标/)
  await locate('1,,1',/三个整数/)
  await locate('(−1, 1, -1)',/未相消/)
  assert.match(await get('#xr-detail'),/\(-1 1 -1\)/)
  assert.equal(await count('#xr-member option'),8)
  await page.selectOption('#xr-member','0')
  assert.match(await get('#xr-detail'),/\(1 1 1\)/)
  await press('#xr-plot','ArrowRight')
  assert.match(await get('#xr-picked'),/整组相消/)
  await press('#xr-plot','End')
  assert.equal(await el('#xr-plot').getAttribute('aria-valuenow'),String(v.peak_count))
  await press('#xr-plot','Home')
  await press(a('Next'))
  assert.equal(await page.inputValue('#xr-page'),'1')
  await press(a('Row'))
  assert.equal(await count('#xr-plot:focus'),1)
  await press(a('Zoom'))
  assert.equal(await el(a('Zoom')).getAttribute('aria-pressed'),'true')
  await press(a('Zoom'))
  await el('#xr-plot').scrollIntoViewIfNeeded()
  const xy=await el('#xr-plot').evaluate(x=>x.querySelector('svg').getBoundingClientRect().toJSON())
  const angle=reflection(v,'2 2 0').two_theta
  await page.mouse.click(xy.left+18+(xy.width-36)*(angle-10)/80,xy.top+50)
  assert.match(await get('#xr-detail'),/\(2 2 0\)/)
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await press(a('HKL')+'[data-hkl="2 0 0"]')
  assert.match(await get('#xr-found'),/按元素相消/)
  await click('#xr-phase summary')
  await snap('narrow')
  await el('#xr-detail').evaluate(x=>x.scrollIntoView({block:'start'}))
  await shot('xrd-detail')
  await download(v,'geometry')
  await press(a('Confirm'))
  assert.ok(await el(a('Save')).isDisabled())
  assert.ok(await el(a('Compute')).isDisabled())
  assert.equal(await count('#xr-engine'),hasEngine?1:0)
  await page.check('#xr-accept')
  if(hasEngine) await page.check('#xr-engine')
  await press(a('Revoke'))
  assert.equal(await el('#xr-accept').isChecked(),false)
  await press(a('Confirm'))
  assert.ok(await el(a('Compute')).isDisabled())
  assert.ok(await el(a('Save')).isDisabled())
  await snap('save')
  await press(a('Edit'))
  await resize(1200)
  await page.emulateMedia({colorScheme:'light'})
  assert.deepEqual(before,await load(p.id))
  assert.equal(hits('save'),0)
  console.log('PASS',type,'silicon full signed enumeration, independent diamond rules, exact lookup and group navigation, dark 320px, preview ZIP and no write')

  // Deliberately malformed and delayed browser responses only. Successes
  // throughout the scenario come from this real project's local service.
  const url=base+'/api/projects/'+p.id+route
  const bad=structuredClone(v)
  bad.reflections[0].hkl=[0,0,0]
  await page.route(url+'preview',r=>r.fulfill({json:bad}),{times:1})
  await post(a('Preview'),route+'preview')
  await idle()
  assert.match(await get('#xr-status'),/无法核对/)
  assert.equal(await count('#xr-plot'),0)
  let release,done
  const delay=new Promise(r=>{release=r}),finished=new Promise(r=>{done=r})
  await page.route(url+'preview',async r=>{
    await delay
    try {await r.fulfill({json:v})} catch {} finally {done()}
  },{times:1})
  const n=hits('preview')
  try {
    await Promise.all([page.waitForRequest(url+'preview'),el(a('Preview')).evaluate(x=>{x.click();x.click()})])
    await press(a('Stop'))
    assert.match(await get('#xr-status'),/已取消/)
    await close()
    assert.equal(await count(a('Open')+':focus'),1)
    await open()
  } finally {release()}
  await finished
  assert.equal(hits('preview'),n+1)
  assert.equal(await count('#xr-plot'),0)
  await page.fill('#xr-low','0')
  await page.fill('#xr-high','2')
  const empty=await preview()
  assert.equal(empty.peak_count,0)
  assert.equal(await count('#xr-plot'),0)
  assert.match(await get('.xr-blank'),/没有非零/)
  await download(empty,'empty')
  await press(a('Edit'))
  await page.fill('#xr-low','32')
  await page.fill('#xr-high','34')
  const all=await preview()
  assert.equal(all.cancelled_count,all.reflection_count)
  assert.equal(all.peak_count,1)
  await press(a('Confirm'))
  await page.check('#xr-accept')
  await el(a('Save')).evaluate(x=>{
    const old=Date.now
    try {Date.now=()=>old()+601000;x.click()} finally {Date.now=old}
  })
  assert.match(await get('#xr-status'),/过期/)
  assert.equal(hits('save'),0)
  await press(a('Reset'))
  await preview()
  await press(a('Confirm'))
  await page.check('#xr-accept')
  await page.route(url+'save',r=>r.continue({postData:JSON.stringify({...r.request().postDataJSON(),preview_id:v.preview_id})}),{times:1})
  await post(a('Save'),route+'save',409)
  await idle()
  assert.equal(await count('#xr-accept,#xr-plot'),0)
  assert.deepEqual(before,await load(p.id))
  console.log('PASS',type,'synthetic malformed, delayed and expired views; real empty result, all-cancelled window and rejected obsolete token')
  const records=[]
  const save=async(weighted=false)=>{
    const current=await preview()
    await locate('220',/未相消/)
    await press(a('Confirm'))
    await page.check('#xr-accept')
    if(weighted) {
      await page.check('#xr-engine')
      assert.ok(await el(a('Save')).isDisabled())
      assert.ok(await el(a('Compute')).isEnabled())
      await snap('it92-confirm')
    }
    const now=hits('save'),button=a(weighted?'Compute':'Save')
    const [response]=await Promise.all([page.waitForResponse(r=>r.url()===url+'save'),
      el(button).evaluate(x=>{x.click();x.click()})])
    const {project,view,error}=await response.json()
    assert.equal(response.status(),200,error)
    await check()
    assert.equal(hits('save'),now+1)
    const mode=weighted?'it92':'geometry'
    assert.deepEqual(latest(route+'save'),{...latest(route+'preview'),consent:true,preview_id:current.preview_id,mode})
    assert.equal(view.mode,mode)
    assert.equal(project.xrd_runs.length,records.length+1)
    assert.match(await get('#xr-title'),/已存记录/)
    assert.match(await get('#xr-detail'),/\(2 2 0\)/)
    assert.equal(await count('#xr-accept,#xr-engine'),0)
    checkSi(view)
    if(weighted) {
      assert.equal(await count('#xr-plot [stroke-dasharray="4 4"]'),3)
      await locate('111',/未相消/)
      await click('#xr-phase summary')
      assert.match(await get('#xr-phase'),/f₀.*e/)
      await snap('it92')
      await resize(320)
      await page.emulateMedia({colorScheme:'dark'})
      await snap('it92-320')
      await resize(1230)
      await page.emulateMedia({colorScheme:'light'})
    }
    await download(view,'saved-'+mode)
    records.push(view)
    await close()
  }
  await save()
  if(hasEngine) {
    await open()
    await save(true)
    console.log('PASS',type,'real Gemmi 0.7.5 authorized once, diamond |F|² against returned f₀, all group sums, IT92 details and ZIP')
  } else console.log('PASS',type,'no external engine; saved geometric records only, IT92 disabled')
  const plan=p.plans.findIndex(m=>m.id==='cp2k-pbe')
  assert.ok(plan>=0)
  await click(act('focus')+'[data-i="'+plan+'"]')
  await post(act('selectPlan'),'/select')
  await open()
  const v2=await read(records[0])
  assert.equal(v2.plan_id,'cp2k-pbe')
  await close()
  await go(3)
  await open()
  await read(records.at(-1))
  await close()
  const project=await load(p.id)
  assert.equal(project.xrd_runs.length,records.length)
  await go(0)
  const p1=await create(fixture)
  assert.notEqual(p1.id,p.id)
  await open()
  assert.equal(await count(a('Result')),0)
  const skew=await preview()
  assert.deepEqual(skew.elements,['Si','O'])
  await locate('1 0 0',/未相消/)
  await click('#xr-phase summary')
  assert.equal(await count('.xr-phase>div'),2)
  await snap('skew')
  await press(a('Edit'))
  await page.fill('#xr-wave','0.5')
  await page.fill('#xr-high','165')
  await post(a('Preview'),route+'preview',422)
  await idle()
  assert.match(await get('#xr-status'),/8192|缩小|上限/)
  assert.equal(await count(a('Download')),0)
  await press(a('Reset'))
  await preview()
  await page.route(base+'/api/projects/'+p1.id+route+'download',r=>r.continue({
    postData:JSON.stringify({...r.request().postDataJSON(),preview_id:v2.preview_id})
  }),{times:1})
  await post(a('Download'),route+'download',409)
  await idle()
  assert.equal(await count('#xr-plot'),0)
  await close()
  assert.deepEqual(await load(p1.id),p1)
  await go(0)
  await click(act('examples'))
  await click(act('example')+'[data-i="'+boot.examples.findIndex(x=>x.name==='晶体硅')+'"]')
  await click(act('add'))
  await page.fill('[data-system=name]','半晶格平移测试')
  await page.selectOption('[data-system=format]','xyz')
  await page.fill('[data-system=text]','2\nLattice="4 0 0 0 4 0 0 0 4" pbc="T T T"\nSi 0 0 0\nSi 2 0 0')
  const multi=await post('#generate','/projects')
  await open()
  await page.selectOption('#xr-system','s2')
  const mixed=await preview()
  assert.equal(mixed.system_id,'s2')
  assert.equal(mixed.peaks[0].multiplicity,6)
  assert.equal(mixed.peaks[0].cancelled_count,2)
  await locate('100',/按元素相消/)
  await locate('010',/未相消/)
  assert.match(await get('#xr-picked'),/部分相消/)
  await snap('mixed')
  await press(a('Confirm'))
  await page.check('#xr-accept')
  const saved=hits('save')
  await el('#xr-system').evaluate(x=>{
    x.value='s1'
    x.dispatchEvent(new Event('input',{bubbles:true}))
  })
  assert.equal(await count('#xr-accept,#xr-plot'),0)
  const switched=await preview()
  assert.deepEqual(switched.peaks,v.peaks)
  assert.equal(hits('save'),saved)
  await close()
  assert.deepEqual(await load(multi.id),multi)
  console.log('PASS',type,'two systems, real extended XYZ equal-angle group with mixed cancellation, switch invalidates consent')
  console.log('PASS',type,'CP2K plan selection preserved independent history; real P1 skew, mixed phases, budget rejection and cross-project 409')
  if(hasEngine) {
    // The Na and Cl sublattices give a difference for odd reflections,
    // a sum for even ones. A diamond selection rule would suppress 200.
    await go(0)
    await click(act('examples'))
    await click(act('example')+'[data-i="'+boot.examples.findIndex(x=>x.name==='晶体硅')+'"]')
    await page.fill('[data-system=name]','岩盐型 NaCl 教学晶胞')
    await page.fill('[data-system=text]',salt)
    await post('#generate','/projects')
    await open()
    await page.fill('#xr-wave','1.2')
    const raw=await preview()
    assert.deepEqual(raw.elements,['Na','Cl'])
    await locate('200',/未相消/)
    await press(a('Confirm'))
    await page.check('#xr-accept')
    await page.check('#xr-engine')
    const {view}=await post(a('Compute'),route+'save')
    await check()
    assert.equal(view.mode,'it92')
    assert.equal(view.wavelength,1.2)
    for(const s of ['1 1 1','2 0 0','2 2 2']) {
      const r=reflection(view,s)
      assert.deepEqual(r.phase,[[4,0],[s==='1 1 1'?-4:4,0]])
      assert.ok(Math.abs(r.f2-16*(r.f0[0]+(s==='1 1 1'?-1:1)*r.f0[1])**2)<1e-8)
    }
    await locate('111',/未相消/)
    await click('#xr-phase summary')
    assert.equal(await count('.xr-phase>div'),2)
    await snap('nacl')
    await download(view,'nacl')
    await close()
    console.log('PASS',type,'rock salt teaching model, custom 1.2 Å, authorized Gemmi Na/Cl phase sums and |F|² for 111, 200 and 222')
  }
  return {id:p.id,project,records}
}
