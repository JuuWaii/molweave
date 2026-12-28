// Real local POSCAR / CIF projects. Intercept only deliberately stale or
// malformed browser responses. No service credentials or computation engine.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const preview='/periodic-neighbors/preview',download='/periodic-neighbors/download'
const cell=`PRIVATE_TITLE_DO_NOT_EXPORT
1.0
2 0 0
0 2 0
0 0 2
Si
1
Direct
0 0 0`
const p1=`data_PRIVATE_TITLE_DO_NOT_EXPORT
_cell_length_a 3
_cell_length_b 4
_cell_length_c 8
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 60
_space_group_name_H-M_alt 'P 1'
loop_
_atom_site_type_symbol
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Si 5 0 0
O 0.25 0 0`

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,boot,type,python,env,reopen})=>{
  page.setDefaultTimeout(12000)
  const a=k=>act('periodic'+k),open=a('Open'),b=a('Preview'),save=a('Download'),edit=a('Edit')
  const row=n=>'[data-pn-id="'+n+'"] button',shell=n=>a('Shell')+'[data-i="'+n+'"]'
  const press=(selector,key='Enter')=>el(selector).press(key)
  const text=s=>page.innerText(s)
  const count=s=>page.locator(s).count()
  const waitUI=()=>page.waitForSelector('#pn-work[aria-busy=false]',{state:'attached'})
  const read=async id=>(await fetch(base+'/api/projects/'+id)).json()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog[open]',{state:'detached'})
  }
  const snap=async(s,name)=>{
    await el(s).evaluate(x=>x.scrollIntoView({block:'center'}))
    await shot('periodic-'+name)
  }
  const show=async()=>{
    const v=await post(b,preview)
    await waitUI()
    assert.equal(await count('#pn-map'),1,await text('#pn-status'))
    return v
  }
  const zip=async v=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(save)])
    await waitUI()
    assert.equal(d.suggestedFilename(),'MolWeave-periodic-neighbors.zip')
    assert.deepEqual(latest(download),{...latest(preview),preview_id:v.preview_id})
    const file=await d.path()
    checkZip(file,v,python,env)
  }
  const start=async()=>{
    const before=writes.length
    await press(open)
    assert.equal(await count('#pn-radii:focus'),1)
    assert.ok(await el(b).isDisabled())
    await press(a('Example'))
    assert.equal(await page.inputValue('#pn-radii'),'2.3 2.5 4')
    assert.equal(writes.length,before)
  }
  const create=async(format='poscar',source)=>{
    await click(act('examples'))
    await click(act('example')+'[data-i="'+boot.examples.findIndex(x=>x.name==='晶体硅')+'"]')
    if(source) {
      await page.selectOption('[data-system=format]',format)
      await page.fill('[data-system=text]',source)
    }
    return post('#generate','/projects')
  }
  if(reopen) {
    await click(act('history'))
    await click(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(2)
    await start()
    const v=await show()
    assert.deepEqual(v.images,reopen.images)
    assert.deepEqual(v.source,reopen.source)
    await zip(v)
    assert.deepEqual(writes.map(w=>w.path.split(reopen.id).at(-1)),[preview,download])
    assert.deepEqual(await read(reopen.id),reopen.snapshot)
    console.log('PASS',type,'reopened without CP2K, input records unchanged, same images and verified ZIP')
    return
  }
  const p=await create()
  const before=await read(p.id)
  assert.equal(p.selected_plan_id,null)
  await start()
  await page.fill('#pn-radii','2.5 2.3')
  assert.ok(await el(b).isDisabled())
  await page.fill('#pn-radii','51')
  assert.ok(await el(b).isDisabled())
  await press(a('Example'))
  await shot('periodic-form')
  const si=await show()
  assert.deepEqual(latest(preview),{plan_id:null,system_id:'s1',updated_at:p.updated_at,center:1,element:null,cutoffs:[2.3,2.5,4]})
  assert.deepEqual(si.shells.map(x=>x.count),[0,4,16])
  assert.deepEqual(si.images.slice(0,4).map(x=>[x.atom,...x.shift]),[[5,0,0,0],[6,0,-1,-1],[7,-1,0,-1],[8,-1,-1,0]])
  assert.ok(si.images.slice(0,4).every(x=>Math.abs(x.distance-Math.sqrt(3)*5.43/4)<1e-12))
  assert.match(await text('#pn-summary'),/4 个镜像.*4 个不同原子编号/)
  assert.equal(await count('#pn-map .pn-edge'),12)
  await shot('periodic-si')
  const n=writes.length
  const coords=()=>el('[data-pn-point="2"]').getAttribute('transform')
  const initial=await coords()
  await press('#pn-map','ArrowRight')
  await page.waitForFunction(t=>document.querySelector('[data-pn-point="2"]').getAttribute('transform')!==t,initial)
  await press('#pn-map','0')
  await page.waitForFunction(t=>document.querySelector('[data-pn-point="2"]').getAttribute('transform')===t,initial)
  const dot=await el('[data-pn-point="2"]').boundingBox()
  await page.mouse.click(dot.x+dot.width/2,dot.y+dot.height/2)
  assert.equal(await el(row(2)).getAttribute('aria-pressed'),'true')
  await press(row(3))
  assert.match(await text('#pn-detail'),/#3.*Si7.*\[-1 0 -1\]/)
  await press(row(3),'ArrowDown')
  assert.match(await text('#pn-detail'),/#4.*Si8/)
  await press(a('Fit'))
  await shot('periodic-cell')
  await press(shell(0))
  assert.equal(await count('[data-pn-id]'),0)
  assert.match(await text('#pn-table'),/没有符合条件/)
  await press(shell(2))
  await press(row(1),'End')
  assert.match(await text('#pn-detail'),/#16/)
  assert.equal(await page.inputValue('#pn-page'),'1')
  await press(a('Prev'))
  await page.selectOption('#pn-filter','shift')
  assert.ok((await page.locator('[data-pn-id]').evaluateAll(rs=>rs.map(x=>+x.dataset.pnId))).every(id=>si.images[id-1].shift.some(Boolean)))
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await snap('#pn-map','narrow')
  await snap('#pn-list','narrow-list')
  await press(row(6),'ArrowDown')
  assert.match(await text(a('Locate')),/#7/)
  await press(a('Locate'))
  assert.equal(await count('#pn-map:focus'),1)
  assert.equal(writes.length,n)
  await press(edit)
  assert.equal(await count(save),0)
  assert.equal(await page.inputValue('#pn-radii'),'2.3 2.5 4')
  await close()
  assert.equal(await count(open+':focus'),1)
  assert.deepEqual(await read(p.id),before)
  console.log('PASS',type,'real silicon 0/4/16 and all nearest shifts, no plan or calculation, keyboard, dark 320px, cell and table')

  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  const index=p.plans.findIndex(x=>x.id==='cp2k-pbe')
  await click(act('focus')+'[data-i="'+index+'"]')
  const selected=await post(act('selectPlan'),'/select')
  const snapshot=await read(selected.id)
  await start()
  const checked=await show()
  assert.equal(latest(preview).plan_id,'cp2k-pbe')
  assert.deepEqual(checked.images,si.images)
  await zip(checked)
  await close()
  await go(3)
  assert.ok(await el(open).isVisible())
  await start()
  await close()
  await go(0)
  console.log('PASS',type,'CP2K plan and results entry, verified per-radius SVG/XYZ, CSV, clean structure and manifest')
  const small=await create('poscar',cell)
  await press(open)
  assert.equal(await count(a('Example')),0)
  await page.selectOption('#pn-element','Si')
  await page.fill('#pn-radii','50')
  await post(b,preview,422)
  await waitUI()
  assert.equal(await count(save),0)
  assert.match(await text('#pn-status'),/缩小最大半径/)
  assert.equal(await page.inputValue('#pn-radii'),'50')
  await page.fill('#pn-radii','2 4 6')
  const repeat=await show()
  assert.deepEqual(repeat.shells.map(x=>x.count),[6,32,122])
  assert.ok(repeat.shells.every(x=>x.self_count===x.count&&x.atom_count===1))
  await press(shell(2))
  await press(row(1),'End')
  await page.waitForSelector('[data-pn-point="122"]')
  assert.equal(await count('[data-pn-point]'),97)
  assert.match(await text('#pn-visibility'),/26 个/)
  assert.match(await text('#pn-detail'),/#122.*Si1.*\[3 0 0\]/)
  await shot('periodic-self')
  await zip(repeat)
  await close()
  await go(0)
  console.log('PASS',type,'one site with 6/32/122 self images, exact boundary and dense selection, 422 and retry')
  const cif=await create('cif',p1)
  assert.notEqual(small.id,cif.id)
  const cifBefore=await read(cif.id)
  await press(open)
  await page.selectOption('#pn-element','O')
  await page.fill('#pn-radii','0.6 0.75 2')
  const tilted=await show()
  assert.deepEqual(tilted.shells.map(x=>x.count),[0,1,1])
  assert.deepEqual(tilted.images[0].shift,[5,0,0])
  assert.deepEqual(tilted.images[0].delta,[.75,0,0])
  assert.match(await text('#pn-view>.warning'),/输入含胞外/)
  await press(a('Fit'))
  await shot('periodic-cif')
  await zip(tilted)
  await press(edit)
  await page.selectOption('#pn-center','2')
  await page.selectOption('#pn-element','Si')
  const reversed=await show()
  assert.deepEqual(reversed.images[0].shift,[-5,0,0])
  assert.deepEqual(reversed.images[0].delta,[-.75,0,0])
  await press(edit)
  console.log('PASS',type,'skew P1, input outside cell, O-only filter and reverse center, shifts ±5, no private title')

  const url=base+'/api/projects/'+cif.id+preview
  const noResult=async pattern=>{
    await waitUI()
    assert.equal(await count(save+ ',#pn-map'),0)
    assert.match(await text('#pn-status'),pattern)
  }
  const bad=structuredClone(reversed)
  bad.images[0].shift[0]=0
  await page.route(url,r=>r.fulfill({json:bad}),{times:1})
  await post(b,preview)
  await noResult(/无法核对/)
  const hold=async callback=>{
    let release,finished
    const gate=new Promise(r=>{release=r}),done=new Promise(r=>{finished=r})
    await page.route(url,async r=>{
      await gate
      try {await r.fulfill({json:reversed})} catch {} finally {finished()}
    },{times:1})
    const start=writes.length
    try {
      await Promise.all([page.waitForRequest(url),el(b).evaluate(x=>{x.click();x.click()})])
      await page.waitForSelector(a('Stop'))
      await callback()
    } finally {release()}
    await done
    assert.equal(writes.length,start+1)
  }
  await hold(()=>press(a('Stop')))
  await noResult(/已取消/)
  await hold(()=>el('#pn-radii').evaluate(x=>{
    x.value='0.8'
    x.dispatchEvent(new Event('input',{bubbles:true}))
  }))
  await noResult(/条件已改变/)
  assert.equal(await page.inputValue('#pn-radii'),'0.8')
  await show()
  const beforeExpire=writes.length
  await el(save).evaluate(x=>{
    const now=Date.now
    try {Date.now=()=>now()+601000;x.click()} finally {Date.now=now}
  })
  await noResult(/已过期/)
  assert.equal(writes.length,beforeExpire)
  await show()
  // Exercise the real server refusal with an invalid one-project preview ID.
  await page.route(base+'/api/projects/'+cif.id+download,r=>r.continue({
    postData:JSON.stringify({...r.request().postDataJSON(),preview_id:si.preview_id})
  }),{times:1})
  await post(save,download,409)
  await noResult(/重新核对/)
  await show()
  await press(edit)
  await hold(async()=>{await close();await go(0)})
  assert.equal(await count('#pn-root'),0)
  console.log('PASS',type,'synthetic mismatched shift, time shift, double click, late reply, cancel, edit, close and real cross-project 409')
  // Both structures are in the same saved project. No project or analysis
  // record is written when switching between them in the inspector.
  await click(act('examples'))
  await click(act('example')+'[data-i="'+boot.examples.findIndex(x=>x.name==='晶体硅')+'"]')
  await click(act('add'))
  await page.fill('[data-system=name]','第二个测试晶胞')
  await page.selectOption('[data-system=format]','poscar')
  await page.fill('[data-system=text]',cell)
  const multi=await post('#generate','/projects')
  const prior=await read(multi.id)
  await start()
  await page.selectOption('#pn-system','s2')
  assert.equal(await page.inputValue('#pn-radii'),'')
  assert.equal(await count('#pn-center option'),1)
  assert.equal(await count(a('Example')),0)
  await page.fill('#pn-radii','1')
  const empty=await show()
  assert.equal(empty.images.length,0)
  assert.equal(empty.source.system_id,'s2')
  assert.equal(await count('[data-pn-point]'),1)
  await zip(empty)
  await press(edit)
  await page.selectOption('#pn-system','s1')
  await press(a('Example'))
  const first=await show()
  assert.deepEqual(first.images,si.images)
  await close()
  assert.deepEqual(await read(multi.id),prior)
  await go(0)
  await create('xyz','2\nLattice="3 0 0 0 3 0 0 0 18" pbc="T T T" PRIVATE_TITLE_DO_NOT_EXPORT\nSi 0 0 0\nO 0 0 16.5')
  await press(open)
  assert.match(await text('#pn-form'),/跨真空/)
  await page.fill('#pn-radii','1.4999999999999998 1.5 1.5000000000000002')
  const boundary=await show()
  assert.deepEqual(boundary.shells.map(x=>x.count),[0,1,1])
  assert.deepEqual(boundary.images[0].shift,[0,0,-1])
  assert.deepEqual(boundary.images[0].delta,[0,0,-1.5])
  await resize(320)
  await shot('periodic-boundary')
  await zip(boundary)
  await close()
  await resize(1380)
  console.log('PASS',type,'extended XYZ along z through the cell face, one-ULP radius difference at equality')
  await go(0)
  await click(act('examples'))
  await click(act('example')+'[data-i="'+boot.examples.findIndex(x=>x.name.includes('水二聚体'))+'"]')
  await post('#generate','/projects')
  assert.equal(await count(open),0)
  console.log('PASS',type,'system switch reset, empty range ZIP and nonperiodic example hidden')

  assert.deepEqual(await read(cif.id),cifBefore)
  assert.deepEqual(await read(selected.id),snapshot)
  return {id:selected.id,images:checked.images,source:checked.source,snapshot}
}

function checkZip(file,v,python,env) {
  execFileSync(python,['-B','-c',String.raw`
import csv, hashlib, io, json, sys, zipfile
import xml.etree.ElementTree as ET
v=json.load(sys.stdin)
token=v.pop('preview_id')
v.pop('expires_in')
digest=lambda data:hashlib.sha256(data).hexdigest()
with zipfile.ZipFile(sys.argv[1]) as z:
    manifest=json.loads(z.read('manifest.json'))
    assert manifest['kind']=='periodic-neighbors'
    assert manifest['source']==v['source']
    assert sorted(z.namelist())==manifest['files']
    assert 'README.txt' in manifest['files']
    assert digest(z.read('cell.xyz'))==v['source']['structure_sha256']
    assert json.loads(z.read('neighbors.json'))==v
    checks=[]
    for name in manifest['files']:
        raw=z.read(name)
        assert b'PRIVATE_TITLE_DO_NOT_EXPORT' not in raw and token.encode() not in raw
        assert '..' not in name and not name.startswith('/')
        if name!='SHA256SUMS':
            checks.append(f'{digest(raw)}  {name}')
    assert z.read('SHA256SUMS').decode().splitlines()==checks
    rows=lambda name:list(csv.DictReader(io.StringIO(z.read(name+'.csv').decode('utf-8-sig'))))
    images=rows('images')
    assert len(images)==len(v['images'])
    for r,m in zip(images,v['images']):
        assert (int(r['id']),int(r['atom']),r['element'])==(m['id'],m['atom'],m['element'])
        assert [int(r[k]) for k in 'hkl']==m['shift']
        assert [float(r['d'+k]) for k in 'xyz']==m['delta'] and float(r['distance'])==m['distance']
    shells=rows('shells')
    assert len(shells)==len(v['shells'])
    for i,(r,s) in enumerate(zip(shells,v['shells']),1):
        assert all(float(val)==s[k] for k,val in r.items())
        xyz=z.read(f'shell-{i}.xyz').decode().splitlines()
        assert int(xyz[0])==len(xyz)-2==s['count']+1
        assert xyz[2].split()[1:]==['0']*3
        for line,m in zip(xyz[3:],v['images']):
            e,*coords=line.split()
            assert e==m['element'] and list(map(float,coords))==m['delta']
        svg=z.read(f'shell-{i}.svg')
        assert ET.fromstring(svg).tag.endswith('svg')
        assert b'<script' not in svg and b'href=' not in svg
`,file],{env,input:JSON.stringify(v)})
}
