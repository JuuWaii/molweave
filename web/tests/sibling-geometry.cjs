// Invented four-atom SCF fixtures. Real local HTTP and file replay, no solver.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
let fixture

module.exports=async({page,el,click,wait,shot,resize,post,latest,writes,act,base,boot,type,work,python,env,reopen})=>{
  const {parent,children}=fixture
  const root='/sibling-energy/',a=s=>act('sibling'+s),press=(s,k='Enter')=>el(s).press(k)
  const text=s=>el(s).textContent(),count=s=>page.locator(s).count()
  const row=i=>`[data-se-project="${i}"]`
  const url=id=>base+'/api/projects/'+id
  const direct=(action,data)=>page.request.post(url(parent)+root+action,{data,
    headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const ready=()=>page.waitForSelector('#se-work[aria-busy=false]')
  const snap=()=>Promise.all([parent,...children].map(async id=>(await page.request.get(url(id))).json()))
  const before=await snap()
  const revoke=v=>page.waitForResponse(r=>r.url().endsWith(root+'revoke')&&r.request().postDataJSON().preview_id===v.preview_id)
  const permit=v=>({...latest(root+'preview'),preview_id:v.preview_id,confirmed:true})
  const request=async(name,suffix='preview')=>{
    const v=await post(a(name),root+suffix)
    await ready()
    assert.equal(await text('#se-note'),'')
    return v
  }
  const hand=async name=>{
    const v=await request(name)
    assert.ok(!Object.hasOwn(latest(root+'preview'),'metric'))
    assert.ok(!Object.hasOwn(v,'geometry'))
    assert.equal(await count('#sa-figure'),0)
    return v
  }
  const axis=async v=>{
    const [r,data]=await Promise.all([revoke(v),request('Axis','atoms')])
    assert.equal(r.status(),200)
    const {metric,...baseQuery}=latest(root+'preview')
    assert.deepEqual(latest(root+'atoms'),baseQuery)
    assert.ok(await el('#sa-kind').evaluate(e=>e===document.activeElement))
    assert.equal(await count(a('Export')),0)
    assert.equal(await count('#se-result'),0)
    return data
  }
  const measure=async(kind,atoms)=>{
    const v=await request('Measure')
    assert.deepEqual(latest(root+'preview'),{...latest(root+'atoms'),metric:{kind,atoms}})
    assert.deepEqual(v.geometry.metric,{kind,atoms})
    assert.equal(await count('.sa-results .se-point'),v.rows.length)
    return v
  }
  const values=v=>v.geometry.values.map(r=>r.value)
  const open=async indices=>{
    await press(act('history'))
    await press(act('open')+'[data-project="'+parent+'"]')
    await wait()
    await page.waitForSelector('dialog',{state:'hidden'})
    const list=await request('Open','list')
    assert.deepEqual(list.projects.map(p=>p.project_id),children)
    for(const i of indices) await press(row(i),'Space')
    const view=await hand('Preview')
    assert.deepEqual(view.rows.map(r=>r.project_id),indices.map(i=>children[i]))
    assert.ok(!writes.some(w=>w.path.endsWith(root+'atoms')))
    return view
  }
  const download=async(v,name)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(a('Export')),
      page.waitForResponse(r=>r.url().endsWith(root+'export')).then(async r=>{
        if(!r.ok()) assert.fail(r.status()+' '+(await r.json()).error)
      })])
    await ready()
    const body=permit(v)
    assert.deepEqual(latest(root+'export'),body)
    assert.equal((await direct('export',body)).status(),409)
    assert.equal(await count('#se-result'),0)
    const zip=path.join(work,type+'-'+name+'.zip')
    assert.equal(d.suggestedFilename(),'MolWeave-sibling-energy.zip')
    await d.saveAs(zip)
    execFileSync(python,['-IB','-c',checkZip,zip,JSON.stringify(v),parent],{env})
  }
  if(reopen) {
    assert.deepEqual(before,reopen.before)
    assert.equal((await direct('export',reopen.grant)).status(),409)
    const v=await open([5,0,3])
    await axis(v)
    const partial=await measure('height',[1,2,3,4])
    assert.deepEqual(values(partial),[null,.3,.3])
    assert.equal(partial.rows[0].relative_kj_mol,'0')
    assert.match(await text('#sa-current'),/未定义/)
    await Promise.all([revoke(partial),page.keyboard.press('Escape')])
    await page.waitForSelector(a('Open')+':focus')
    assert.equal((await direct('export',permit(partial))).status(),409)
    assert.deepEqual(await snap(),before)
    return
  }

  const v=await open([0,1,2,3,4,5])
  const original=permit(v),data=await axis(v)
  assert.equal((await direct('export',original)).status(),409)
  assert.deepEqual(data.elements,['N','H','H','H'])
  assert.deepEqual(data.models.map(m=>m.project_id),children.slice(0,6))
  assert.equal(await el('#sa-kind').inputValue(),'height')
  assert.match(await text('#sa-table'),/X · N1/)
  const prior=writes.length
  await page.selectOption('#sa-model','1')
  assert.match(await text('#sa-table'),/-0\.2/)
  assert.ok((await text('#sa-table')).includes(data.models[1].original_sha256))
  await page.selectOption('#sa-atom-1','1')
  await press(a('Measure'))
  assert.match(await text('#se-note'),/重复/)
  assert.equal(writes.length,prior)
  await page.selectOption('#sa-atom-1','2')
  await shot('axis-input')
  // Tampered requests are sent directly to loopback, never through the UI.
  const q=latest(root+'atoms')
  for(const atoms of [[1,2,3,3],[1,2,3,5]]) {
    assert.equal((await direct('preview',{...q,metric:{kind:'height',atoms}})).status(),422)
  }
  assert.equal((await direct('preview',{...q,metric:{kind:'height',atoms:[1,2,3,4],value:0}})).status(),422)
  const h=await measure('height',[1,2,3,4])
  assert.deepEqual(values(h),[.3,-.2,0,.3,.3,null])
  assert.deepEqual(h.rows,v.rows)
  assert.match(await text('.se-point:last-child .sa-value'),/共线/)
  assert.equal(await count('.sa-chart:visible [data-sa-dot]'),5)
  const xs=await page.locator('.sa-chart:visible [data-sa-dot]').evaluateAll(dots=>dots.map(d=>d.transform.baseVal.getItem(0).matrix.e))
  assert.ok(Math.abs((xs[2]-xs[1])/(xs[0]-xs[1])-.4)<1e-5)
  assert.equal(xs[0],xs[3])
  assert.equal(xs[0],xs[4])
  await shot('axis-height')
  const dot='.sa-chart:visible [data-sa-dot="3"] circle[fill="transparent"]'
  await click(dot)
  assert.match(await text('#sa-current'),/第 4 项/)
  await click(dot)
  assert.match(await text('#sa-current'),/第 1 项/)
  await press(a('Step')+'[data-step="-1"]')
  assert.match(await text('#sa-current'),/未定义/)
  await press(a('Point'))
  assert.equal(await count('.se-point:last-child[open] summary:focus'),1)
  assert.ok((await text('.se-point:last-child')).includes(data.models[5].original_sha256))
  await press('.se-point:nth-of-type(2)>summary')
  await press(a('Locate')+'[data-slot="1"]')
  assert.equal(await count('.sa-chart:visible [data-sa-dot="1"].sa-on'),1)
  assert.match(await text('#sa-current'),/-0\.2 Å/)

  const granted=permit(h)
  await axis(h)
  assert.equal((await direct('export',granted)).status(),409)
  await page.selectOption('#sa-atom-2','4')
  await page.selectOption('#sa-atom-3','3')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await shot('axis-editor-dark')
  const inverted=await measure('height',[1,2,4,3])
  assert.deepEqual(values(inverted),[-.3,.2,0,-.3,-.3,null])
  assert.deepEqual(inverted.rows,v.rows)
  await shot('axis-dark')
  await press(a('Point'))
  await shot('axis-coordinate-dark')
  await axis(inverted)
  await page.selectOption('#sa-kind','angle')
  const angle=await measure('angle',[1,2,3])
  assert.equal(angle.geometry.unit,'°')
  assert.ok(values(angle).every(x=>x>=0&&x<=180))
  await axis(angle)
  await page.selectOption('#sa-kind','dihedral')
  const torsion=await measure('dihedral',[1,2,3,4])
  assert.ok(values(torsion).some(x=>x===null))
  assert.ok(values(torsion).some(x=>x!==null&&x> -180&&x<=180))
  await axis(torsion)
  await page.selectOption('#sa-kind','distance')
  const distance=await measure('distance',[1,2])
  assert.ok(Math.abs(values(distance)[0]-Math.hypot(.3,1))<1e-10)
  assert.equal(await count('.sa-chart:visible [data-sa-dot]'),6)
  const [released,restored]=await Promise.all([revoke(distance),hand('Hand')])
  assert.equal(released.status(),200)
  assert.deepEqual(restored.rows,v.rows)

  // Late and malformed responses are test injections into otherwise real HTTP.
  await axis(restored)
  let release,arrived
  const gate=new Promise(r=>{release=r}),sent=new Promise(r=>{arrived=r})
  await page.route('**'+root+'preview',async route=>{
    const reply=await route.fetch()
    arrived(await reply.json())
    await gate
    await route.fulfill({response:reply})
  },{times:1})
  await press(a('Measure'))
  const late=await sent
  await press(a('Stop'))
  const revoked=revoke(late)
  release()
  assert.equal((await revoked).status(),200)
  assert.equal(await count(a('Export')),0)
  const fresh=await hand('Preview')
  await axis(fresh)
  await page.route('**'+root+'preview',async route=>{
    const reply=await route.fetch(),bad=await reply.json()
    bad.geometry.values[0].original_sha256=bad.geometry.values[1].original_sha256
    await route.fulfill({response:reply,json:bad})
  },{times:1})
  await Promise.all([page.waitForResponse(r=>r.url().endsWith(root+'revoke')),press(a('Measure'))])
  await ready()
  assert.match(await text('#se-note'),/不一致/)
  assert.equal(await count(a('Export')),0)
  await resize(1280)
  const final=await hand('Preview')
  await axis(final)
  const checked=await measure('height',[1,2,3,4])
  assert.deepEqual(checked.geometry,h.geometry)
  await download(checked,'sibling-height')

  // Two distinct coordinate files at exactly the same x,y must both be reachable.
  for(const i of [1,2,4,5]) await press(row(i),'Space')
  const two=await hand('Preview')
  await axis(two)
  const flat=await measure('height',[1,2,3,4])
  assert.deepEqual(values(flat),[.3,.3])
  assert.match(await text('#sa-figure'),/横坐标相同/)
  assert.equal(await count('.sa-chart:visible [data-sa-dot]'),2)
  await shot('axis-same-point')
  await download(flat,'sibling-flat')
  // The last two planes are both collinear. Retain all energy evidence and the
  // chosen zero even when the plot cannot show a single meaningful point.
  for(const i of [0,3,5]) await press(row(i),'Space')
  await press(a('Page')+'[data-step="1"]')
  await press(row(6),'Space')
  await axis(await hand('Preview'))
  const undefinedAxis=await measure('height',[1,2,3,4])
  assert.deepEqual(values(undefinedAxis),[null,null])
  assert.equal(await count('.sa-chart'),0)
  assert.match(await text('#sa-figure'),/所有模型的横坐标都未定义/)
  assert.equal(await count('.sa-results .sa-value'),2)
  await shot('axis-undefined')
  await download(undefinedAxis,'sibling-undefined')
  const grantBody=latest(root+'preview')
  const unconsumed=await direct('preview',grantBody)
  assert.equal(unconsumed.status(),200)
  assert.deepEqual(await snap(),before)
  assert.ok(writes.every(w=>w.path.includes(root)&&!JSON.stringify(w.body).includes('coordinates')))
  return {before,grant:{...grantBody,preview_id:(await unconsumed.json()).preview_id,confirmed:true}}
}

module.exports.seed=(python,env)=>{
  const seed=String.raw`
import json,runpy,sys
m=runpy.run_path('tests/core/sibling_fixture.py')
data=m['geometry_seed'](sys.argv[1])
store=m['Store'](sys.argv[1])
parent=store.load(data['parent'])
xyz="4\nSynthetic geometry only\nN 0 0 0.7\nH -1 0 0\nH 0 0 0\nH 1 0 0\n"
last=m['from_xyz'](store,parent,xyz)
m['point'](store,last,-55.007)
data['children'].append(last['id'])
print(json.dumps(data))
`
  fixture=JSON.parse(execFileSync(python,['-B','-c',seed,env.MOLWEAVE_HOME],{env,encoding:'utf8'}))
}

const checkZip=String.raw`
import csv,hashlib,io,json,sys,zipfile
from xml.etree import ElementTree as ET
with zipfile.ZipFile(sys.argv[1]) as z:
    assert len(z.namelist())==len(set(z.namelist()))==13
    files={k:z.read(k) for k in z.namelist()}
    assert {line[66:]:line[:64] for line in files['SHA256SUMS'].decode().splitlines()}=={k:hashlib.sha256(v).hexdigest() for k,v in files.items() if k!='SHA256SUMS'}
    v=json.loads(sys.argv[2])
    for word in [sys.argv[3],v['preview_id'],'coordinates','合成四原子模型']+[r['project_id'] for r in v['rows']]:
        assert all(word.encode() not in data for data in files.values())
    doc=json.loads(files['comparison.json'])
    g=v['geometry']
    assert doc['geometry']==g and doc['reference']==v['reference']
    table=list(csv.DictReader(io.StringIO(files['energies.csv'].decode('utf-8-sig'))))
    assert len(table)==len(v['rows'])
    for t,r,m in zip(table,v['rows'],g['values']):
        assert int(t['index'])==m['index']==r['index']
        assert t['atoms']==' '.join(map(str,g['metric']['atoms'])) and t['metric']==g['metric']['kind']
        assert t['energy_eh']==r['energy_eh'] and t['relative_kj_mol']==r['relative_kj_mol']
        assert t['unit']==g['unit'] and t['reason']==m['reason'] and t['original_sha256']==m['original_sha256']
        assert (float(t['value'])==m['value'] if m['value'] is not None else not t['value'])
    svg=ET.fromstring(files['energies.svg'])
    assert svg.tag.endswith('svg') and 'kJ' in ''.join(svg.itertext())
    assert b'<script' not in files['energies.svg'] and b'href' not in files['energies.svg']
    dots=[e for e in svg.iter() if 'data-index' in e.attrib]
    assert [int(e.get('data-index')) for e in dots]==[m['index'] for m in g['values'] if m['value'] is not None]
    if len(dots)==5:
        x=[float(e.get('cx')) for e in dots]
        y=[float(e.get('cy')) for e in dots]
        assert x[0]==x[3]==x[4] and x[1]<x[2]<x[0]
        assert abs((x[2]-x[1])/(x[0]-x[1])-.4)<1e-6
        assert y[0]==y[3] and y[4]>y[0]>y[2]
    elif len(dots)==2:
        assert len({(p.get('cx'),p.get('cy')) for p in dots})==1
    else:
        assert not dots and '未定义' in ''.join(svg.itertext())
`
