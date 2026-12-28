// Synthetic boundary cases, plus optional real xTB using the EXISTING frame
// project flow. No imported fixture, third-party endpoint or new dependency.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const root='/frame/energies/',geo=root+'geometry',preview=root+'preview',list=root+'list'
const a=k=>'[data-act="energy'+k+'"]'
const atom=n=>a('Atom')+'[data-n="'+n+'"]'
const row=n=>'[data-eg-row="'+n+'"]'
const entries=(xyz)=>xyz.trim().split('\n').slice(2).map(s=>s.trim().split(/\s+/))
const distances=(xyz,center,element)=>entries(xyz).map(([e,...v],i)=>{
  if(i===center-1||element&&e!==element) return null
  const origin=entries(xyz)[center-1].slice(1)
  return {atom:i+1,distance:Math.hypot(...v.map((x,k)=>Number(x)-Number(origin[k])))}
}).filter(Boolean)
const near=(v,w)=>assert.ok(Math.abs(v-w)<1e-10,JSON.stringify({v,w}))

// Independent check from raw XYZ: plane normals of successive bonds.
function angles(xyz) {
  const sub=(a,b)=>a.map((x,i)=>x-b[i])
  const dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0)
  const cross=(a,b)=>a.map((_,i)=>a[(i+1)%3]*b[(i+2)%3]-a[(i+2)%3]*b[(i+1)%3])
  const norm=v=>Math.hypot(...v)
  const coords=entries(xyz).map(a=>a.slice(1).map(Number))
  const [a,b,c,d]=[1,2,3,9].map(n=>coords[n-1])
  const u=sub(b,a),v=sub(c,b),w=sub(d,c)
  const n=cross(u,v),m=cross(v,w)
  return {
    angle:Math.acos(-dot(u,v)/(norm(u)*norm(v)))*180/Math.PI,
    dihedral:Math.atan2(dot(u,m)*norm(v),dot(n,m))*180/Math.PI
  }
}

async function verifyFiles(h,g,axis) {
  const {page,latest,view,python,env,waitUI}=h
  const file=async(k,ext,tail)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),page.locator(a(k)).press('Enter')])
    await waitUI()
    assert.equal(d.suggestedFilename(),'MolWeave-frame-geometry.'+ext)
    assert.deepEqual(latest(geo+tail),{...latest(geo),geometry_id:g.geometry_id,...(ext==='svg'?{axis}:{})})
    return d.path()
  }
  const svg=await file('SVG','svg','/svg'),zip=await file('Data','zip','/download')
  execFileSync(python,['-B','-c',String.raw`
import json,sys,zipfile,csv,io,hashlib
from pathlib import Path
from xml.etree import ElementTree as tree
d=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
 names=set(z.namelist())
 mf=json.loads(z.read('manifest.json'))
 assert mf['kind']=='original-frame-geometry' and set(mf['files'])==names
 assert all(k in mf for k in ('commit','version','software'))
 assert {s[66:]:s[:64] for s in z.read('SHA256SUMS').decode().splitlines()}=={n:hashlib.sha256(z.read(n)).hexdigest() for n in names-{'SHA256SUMS'}}
 for name,field in [('energies.json','view'),('geometry.json','g')]:
  assert json.loads(z.read(name))=={k:v for k,v in d[field].items() if k not in ('preview_id','geometry_id','expires_in')}
 assert {'README.txt','LICENSE','NOTICE','geometry.csv'}<=names
 assert z.read(f"axis-{d['axis']}.svg")==Path(sys.argv[2]).read_bytes()
 axes=d['g']['axes']
 for i in range(len(axes)):
  text=z.read(f'axis-{i}.svg')
  assert tree.fromstring(text).tag.endswith('svg') and b'<script' not in text
  assert b'preview_id' not in text and b'geometry_id' not in text
 rows=list(csv.DictReader(io.StringIO(z.read('geometry.csv').decode('utf-8-sig'))))
 assert len(rows)==len(d['view']['rows'])*len(axes)
 for row in rows:
  i=next(i for i,x in enumerate(d['view']['rows']) if x['frame']==int(row['frame']))
  k=int(row['axis'])
  point=d['g']['rows'][i]
  assert int(row['sdf_position'])==point['position']
  assert float(row['value'])==point['values'][k] and row['unit']==axes[k]['unit']
  assert float(row['xtb_relative_kj_mol'])==d['view']['rows'][i]['xtb']['relative_kj_mol']
  assert row['pbe0_relative_kj_mol']==row['pbe0_energy_eh']==''
 if 'center' in d['g']['metric']:
  data=list(csv.DictReader(io.StringIO(z.read('candidates.csv').decode('utf-8-sig'))))
  assert [(int(r['frame']),int(r['atom']),float(r['distance_angstrom'])) for r in data]==[(x['frame'],item['atom'],item['distance']) for x in d['g']['rows'] for item in x['candidates']]
  data=list(csv.DictReader(io.StringIO(z.read('members.csv').decode('utf-8-sig'))))
  assert [(int(r['frame']),int(r['axis']),int(r['atom']),float(r['distance_angstrom'])) for r in data]==[(x['frame'],k,item['atom'],item['distance']) for x in d['g']['rows'] for k,shell in enumerate(x['shells']) for item in shell['members']]
`,zip,svg],{env,input:JSON.stringify({g,view,axis})})
}

exports.measured=async h=>{
  const {el,page,view,type,points,post,latest,waitUI,shot,writes,reopen}=h
  const measure=async metric=>{
    const g=await post(a('Measure'),geo)
    await waitUI()
    assert.deepEqual(latest(geo),{...latest(preview),preview_id:view.preview_id,metric})
    assert.ok(await el('#eg-chart').isVisible(),await page.innerText('#energy-status'))
    assert.deepEqual(g.rows.map(r=>[r.frame,r.position]),points.map(p=>[p.frame,p.position]))
    return g
  }
  await el(a('Metric')).press('Enter')
  await el(atom(1)).press('Enter')
  await el(atom(3)).press('Space')
  const dist=await measure({atoms:[1,3]})
  for(const [i,p] of points.entries()) near(dist.rows[i].values[0],distances(p.xyz,1,'O')[0].distance)
  await shot('geom-measured')
  await verifyFiles(h,dist,0)
  for(const [kind,atoms] of [['angle',[1,2,3]],['dihedral',[1,2,3,9]]]) {
    await el(a('Metric')).press('Enter')
    await page.selectOption('#eg-kind',kind)
    await page.fill('#eg-atoms',atoms.join(' '))
    const g=await measure({atoms})
    assert.equal(g.axes[0].unit,'°')
    assert.equal(g.axes[0].kind,kind)
    for(const [i,p] of points.entries()) near(g.rows[i].values[0],angles(p.xyz)[kind])
    if(kind==='dihedral') {
      await shot('geom-measured-signed')
      await verifyFiles(h,g,0)
    }
  }
  await el(a('Metric')).press('Enter')
  await page.selectOption('#eg-kind','neighbors')
  await page.fill('#eg-atoms','3')
  await page.selectOption('#eg-element','H')
  await page.fill('#eg-radii','0.4 2.2 3.5')
  const shell=await measure({center:3,element:'H',cutoffs:[0.4,2.2,3.5]})
  for(const [i,p] of points.entries()) {
    const ds=distances(p.xyz,3,'H'),r=shell.rows[i]
    assert.equal(r.reference_frame,i?1:null)
    assert.deepEqual(r.candidates.map(x=>x.atom),ds.map(x=>x.atom))
    ds.forEach((x,j)=>near(x.distance,r.candidates[j].distance))
    near(r.nearest_distance,Math.min(...ds.map(x=>x.distance)))
    for(const [j,cut] of shell.metric.cutoffs.entries()) {
      const members=ds.filter(x=>x.distance<=cut)
      assert.deepEqual(r.shells[j].members.map(x=>x.atom),members.map(x=>x.atom))
      members.forEach((x,k)=>near(x.distance,r.shells[j].members[k].distance))
    }
  }
  assert.match(await page.innerText('#eg-detail'),/截断外/)
  const before=writes.length
  await page.selectOption('#eg-radius','1')
  await page.selectOption('#eg-axis','nearest')
  await el('#eg-chart').press('End')
  assert.match(await page.innerText('#eg-detail'),/原帧 3 · SDF 原条 2[^]*上一已选原帧 1/)
  assert.equal(writes.length,before)
  await shot('geom-measured-nearest')
  await verifyFiles(h,shell,3)
  await el(a('Totals')).press('Enter')
  assert.equal(await page.locator('[data-energy-row]').count(),2)
  console.log('PASS',type,'actual xTB, verified original XYZ distance and signed/unsigned angles, three thresholds, nearest, selected frame gap, SVG/ZIP/CSV/hash',reopen?'reopened without engine':'current')
}


// Deliberately artificial numbers: ties at different frames/methods, readings
// very close to a cutoff, and an invisible zero reference. Never saved.
function simulated(parent,body) {
  const {metric,preview_id}=body,elements=parent.structures[0].atoms.map(x=>x.element)
  const g={metric,preview_id,geometry_id:'g'.repeat(32),expires_in:600,elements,warnings:['合成测试，非实测结果']}
  const frames=[...new Set(body.selections.map(x=>x.frame))].sort()
  const ids=metric.atoms
  if(ids) {
    const kind=['distance','angle','dihedral'][ids.length-2]
    g.axes=[{kind,unit:ids.length===2?'Å':'°',label:ids.map(n=>elements[n-1]+n).join('–')}]
    const values={distance:[2.1,2.1,2.1],angle:[41,82.5,164],dihedral:[null,179.999999,-179.999999]}
    g.rows=frames.map(frame=>({frame,position:parent.sdf_group.frames[frame-1].position,values:[values[kind][frame-1]]}))
  } else {
    const {cutoffs}=metric
    g.axes=[...cutoffs.map(x=>({kind:'count',unit:'个',label:'O3 周围的 H ≤ '+x+' Å'})),
      {kind:'nearest',unit:'Å',label:'O3 周围的 H · 最近距离'}]
    const lengths=[
      [2.099999998,2.100000002,2.099999997],
      [2.100000002,2.099999998,2.099999997],
      [2.1,2.1,2.3]
    ]
    let previous
    g.rows=frames.map(frame=>{
      const d=[...lengths[frame-1],3,4,5],nearest_distance=Math.min(...d)
      const candidates=d.map((distance,k)=>({atom:k+4,distance}))
      const shells=cutoffs.map((r,i)=>{
        const members=candidates.filter(x=>x.distance<=r)
        const ids=members.map(x=>x.atom),old=previous?.shells[i].members.map(x=>x.atom)
        return {members,entered:old?ids.filter(n=>!old.includes(n)):null,left:old?old.filter(n=>!ids.includes(n)):null}
      })
      const row={frame,position:parent.sdf_group.frames[frame-1].position,reference_frame:previous?.frame??null,
        values:[...shells.map(s=>s.members.length),nearest_distance],candidates,shells,nearest_atom:d.indexOf(nearest_distance)+4,nearest_distance}
      previous=row
      return row
    })
  }
  return g
}

exports.synthetic=async h=>{
  const {page,el,resize,receipt,response,waitUI,present,open,close,url,parent,track,mapped,latest,writes,type,shot}=h
  const press=(s,k='Enter')=>el(s).press(k)
  const count=s=>page.locator(s).count()
  const text=s=>page.innerText(s)
  const info=()=>text('#eg-detail')
  const load=r=>{
    const body=r.request().postDataJSON()
    const selections=body.selections.map(x=>receipt.candidates.find(k=>k.project_id===x.project_id&&k.run_id===x.run_id))
    return simulated(parent,{...body,selections})
  }
  const edited=async(kind,atoms)=>{
    await press(a('Metric'))
    await page.selectOption('#eg-kind',kind)
    await page.fill('#eg-atoms',atoms)
  }
  const measure=async()=>{
    const g=await present(a('Measure'),geo)
    assert.ok(await el('#eg-chart').isVisible(),await text('#energy-status'))
    return g
  }
  const configure=async()=>{
    await present(open,list)
    await press(a('Bulk'))
    await press('.energy-multiple summary')
    await press('[data-energy-pick=pbe0][data-frame="1"][value="1"]','Space')
    await present(a('Preview'))
  }
  await page.route(url+geo,r=>r.fulfill({json:load(r)}))
  // All synthetic energies tied in each method, so both methods and all
  // frames must still be reachable at exactly the same screen coordinates.
  await page.route(url+preview,r=>{
    const data=response(r.request().postDataJSON().selections)
    for(const row of data.rows) for(const m of ['xtb','pbe0']) if(row[m]) {
      row[m].relative_kj_mol=0
      row[m].energy_eh=m==='xtb'?-10:-100
    }
    for(const m of data.methods) m.zero_frames=data.rows.filter(row=>row[m.id]).map(row=>row.frame)
    return r.fulfill({json:data})
  },{times:1})
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await configure()
  const base=writes.length
  await edited('distance','1 1')
  assert.ok(await el(a('Measure')).isDisabled())
  await press(a('AtomClear'))
  await press(atom(1))
  await press(atom(2))
  assert.equal(writes.length,base)
  const dist=await measure()
  assert.deepEqual(latest(geo),{...latest(preview),preview_id:dist.preview_id,metric:{atoms:[1,2]}})
  assert.equal(await count('.eg-point'),5)
  assert.match(await text('.eg-legend'),/原帧 1、2、3/)
  const dots=await page.locator('.eg-point').evaluateAll(all=>all.map(x=>x.getAttribute('transform')))
  assert.equal(new Set(dots).size,1)
  const marker=el('.eg-point')
  await marker.scrollIntoViewIfNeeded()
  const point=await marker.evaluate(e=>{
    const pos=new DOMPoint(0,0).matrixTransform(e.getScreenCTM())
    return [pos.x,pos.y]
  })
  for(const i of [1,2,0]) {
    await page.mouse.click(...point)
    assert.equal(await page.inputValue('#eg-frame'),String(i))
  }
  await el('#eg-chart').press('ArrowRight')
  assert.match(await info(),/原帧 2 · SDF 原条 1/)
  await press(row(3)+' button')
  assert.match(await info(),/原帧 3 · SDF 原条 2/)
  assert.equal(await count('#eg-chart:focus'),1)
  assert.equal(await el('#eg-chart').getAttribute('aria-valuetext').then(s=>s.includes('原帧 3')),true)
  await shot('geom-overlap')
  await press(a('Totals'))
  assert.equal(await count('.energy-table'),1)
  await press(a('Edit'))
  await present(a('Preview'))
  await edited('dihedral','1 2 3 9')
  await measure()
  assert.equal(await count('.eg-point'),3)
  assert.match(await text(row(1)),/未定义[^]*0/)
  assert.match(await info(),/未定义[^]*0 kJ/)
  assert.match(await text('#eg-explain'),/未定义[^]*归零/)
  await el('#eg-chart').press('End')
  assert.match(await info(),/−179|-179/)
  assert.match(await text(row(3)),/-179\.999999/)
  const xx=await page.locator('.eg-point.eg-xtb').evaluateAll(group=>group.map(x=>x.getScreenCTM().e))
  assert.ok(Math.abs(xx[0]-xx[1])>230)
  await shot('geom-signed')
  await edited('neighbors','3')
  await page.selectOption('#eg-element','O')
  await page.fill('#eg-radii','1.8 2.1 2.3')
  assert.ok(await el(a('Measure')).isDisabled())
  await page.selectOption('#eg-element','H')
  await page.fill('#eg-radii','2.1,2.1')
  assert.ok(await el(a('Measure')).isDisabled())
  await page.fill('#eg-radii','1.8，2.1 2.3')
  await shot('geom-conditions')
  await measure()
  const noMore=writes.length
  assert.match(await info(),/0 个近邻[^]*截断外/)
  await page.selectOption('#eg-radius','1')
  await press(a('Next'))
  assert.match(await info(),/近邻数相同，原子不同[^]*进入\s+H5[^]*离开\s+H4/)
  assert.match(await text('.eg-caution'),/未舍入[^]*截断两侧/)
  assert.match(await info(),/2\.099999998/)
  await shot('geom-swap')
  await press('#eg-candidates summary')
  assert.equal(await count('[data-eg-candidate]'),6)
  assert.match(await text('[data-eg-candidate="4"]'),/2\.100000002.*外/)
  assert.match(await text('[data-eg-candidate="5"]'),/2\.099999998.*内/)
  await el('#eg-candidate-values').scrollIntoViewIfNeeded()
  await shot('geom-cutoff')
  await page.selectOption('#eg-radius','2')
  assert.match(await info(),/2\.100000002/)
  assert.match(await text('[data-eg-candidate="4"]'),/2\.100000002.*内/)
  await press('#eg-candidates summary')
  await page.selectOption('#eg-axis','nearest')
  await page.selectOption('#eg-frame','2')
  assert.match(await info(),/最近 · H4/)
  assert.match(await text('#eg-label'),/最近距离/)
  assert.equal(writes.length,noMore)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await page.selectOption('#eg-radius','1')
  await page.selectOption('#eg-axis','count')
  await press(a('Prev'))
  await el('#eg-chart').scrollIntoViewIfNeeded()
  await shot('geom-mobile')
  await el('#eg-selected').evaluate(e=>e.scrollIntoView({block:'center'}))
  await shot('geom-mobile-detail')
  await el('.eg-table').evaluate(e=>e.scrollIntoView({block:'center'}))
  await shot('geom-mobile-table')
  assert.equal(writes.length,noMore)
  await press(a('Edit'))
  await press(a('Common'))
  const common=await present(a('Preview'))
  await edited('angle','2，1 3')
  await measure()
  assert.equal(await count('[data-eg-row]'),2)
  assert.deepEqual(common.methods.map(m=>m.count),[2,2])
  await shot('geom-shared')
  await press(a('Edit'))
  await press(a('Clear'))
  await page.check('[data-energy-pick=xtb][data-frame="1"]')
  await present(a('Preview'))
  await edited('distance','1 2')
  await measure()
  assert.equal(await count('.eg-point'),0)
  assert.match(await text('#eg-view'),/仅列总能/)
  assert.match(await text(row(1)),/未选择/)
  await shot('geom-total')
  await close()
  console.log('PASS',type,'synthetic fully coincident points, skipped geometry at a zero, ±180°, atom changes at a threshold, totals and common subset')

  // Invalid or stale data must not leave a downloadable picture behind.
  await configure()
  await edited('distance','1 2')
  await page.route(url+geo,r=>r.fulfill({status:422,json:{error:'TEST_ONLY'}}),{times:1})
  await present(a('Measure'),geo,422)
  assert.equal(await page.inputValue('#eg-atoms'),'1 2')
  assert.equal(await count(a('SVG')),0)
  await page.route(url+geo,r=>{
    const fake=load(r)
    fake.rows[1].position=3
    return r.fulfill({json:fake})
  },{times:1})
  await present(a('Measure'),geo)
  assert.equal(await count('#eg-view'),0)
  assert.match(await text('#energy-status'),/无法核对/)
  await present(a('Preview'))
  await edited('distance','1 2')
  await measure()
  await page.route(url+geo+'/download',r=>r.fulfill({status:409,json:{error:'TEST_ONLY'}}),{times:1})
  await present(a('Data'),geo+'/download',409)
  assert.equal(await count('#eg-view'),0)
  assert.doesNotMatch(await text('#energy-status'),/TEST_ONLY/)
  await present(a('Preview'))
  await edited('angle','1 2 3')
  await measure()
  const n=writes.length
  await el(a('SVG')).evaluate(b=>{
    const now=Date.now
    try {Date.now=()=>now()+601000;b.click()} finally {Date.now=now}
  })
  assert.equal(writes.length,n)
  assert.equal(await count(a('Data')),0)
  assert.match(await text('#energy-status'),/过期/)
  for(const exit of ['change','cancel','close']) {
    await present(a('Preview'))
    await edited('angle','1 2 3')
    let release,end
    const gate=new Promise(r=>{release=r}),ended=new Promise(r=>{end=r})
    const received=page.waitForRequest(r=>r.url()===url+geo)
    await page.route(url+geo,async r=>{
      const g=load(r)
      await gate
      try {await r.fulfill({json:g})} catch {/* browser abort */} finally {end()}
    },{times:1})
    const start=writes.length
    await Promise.all([received,el(a('Measure')).evaluate(b=>{b.click();b.click()})])
    try {
      if(exit==='close') await close()
      else if(exit==='change') await el('#eg-atoms').evaluate(field=>{field.value='3 2 1'})
      else {await press(a('Stop'));await waitUI()}
    } finally {release()}
    await ended
    if(exit==='change') {
      await waitUI()
      assert.match(await text('#energy-status'),/无法核对/)
    }
    assert.equal(writes.length,start+1)
    assert.equal(await count('#eg-view'),0)
  }
  // The same SDF record through the associated trajectory is a distinct source.
  await page.route(url+list,r=>r.fulfill({json:{...receipt,source:mapped.source}}),{times:1})
  await page.route(url+preview,r=>r.fulfill({json:{...response(r.request().postDataJSON().selections),source:mapped.source}}),{times:1})
  await present(track,list)
  await press(a('Bulk'))
  await present(a('Preview'))
  await edited('distance','1 3')
  await measure()
  assert.equal(latest(geo).source,'trajectory')
  assert.equal(latest(geo).source_run_id,mapped.source.source_run_id)
  assert.ok(!Object.hasOwn(latest(geo),'group_sha256'))
  await close()
  await page.unroute(url+geo)
  console.log('PASS',type,'geometry 422, mismatched SDF position, 409, expiration, double click, discarded late result, mapped trajectory source')
}
