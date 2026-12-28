// Local-only. Force API and CP2K result are injected solely into this browser
// for projection edge cases. Setting MW_WEB_XTB_PYTHON also runs real xTB.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const fs=require('node:fs')
const paths=require('node:path')
const preview='/forces/preview',download='/forces/download'
const query=(p,r)=>({updated_at:p.updated_at,plan_id:r.plan_id,engine:r.engine,run_id:r.run_id,
  system_id:r.system_id,input_sha256:r.input_sha256,output_sha256:r.output_sha256})

function synthetic(project) {
  const p=structuredClone(project),st=p.structures[0]
  const forces=[[.006,0,0],[0,0,-.006],[0,0,0],[2e-11,0,0],[0,0,.003],[-.003,.004,0],[-.003,0,0],[0,0,0]]
  const r={status:'success',source:'cp2k',engine:'cp2k',plan_id:p.selected_plan_id,system_id:st.id,
    method:'PBE-D3 · 界面测试',basis:'合成示例',atom_count:8,run_id:'ab0123456789',energy_eh:-1,
    charge:0,multiplicity:1,scf_steps:7,recorded_at:p.updated_at,summary:'合成受力示例，仅用于界面测试，未运行 CP2K。',
    scf_converged:true,normal_termination:true,method_source:'generated_input',force_vectors_au:forces,
    input_sha256:'0'.repeat(64),output_sha256:'1'.repeat(64)}
  p.results.push({...r,source:'import',run_id:'ba0123456789'},r,{...r,run_id:'ac0123456789',status:'failed'})
  const result_sha256='4'.repeat(64)
  p.files.push({scope:'result',system_id:st.id,run_id:r.run_id,path:'results/'+r.run_id+'/output/s1-result.json',sha256:result_sha256})
  const source={...query(p,r),result_sha256,structure_sha256:p.files.find(f=>f.path==='structures/s1/s1.xyz').sha256,
    charge:0,multiplicity:1,scf_steps:7,project_version:p.version,atom_count:8,version:'TEST_ONLY',method:r.method,basis:r.basis}
  delete source.updated_at
  const net_force=[0,1,2].map(i=>forces.reduce((n,f)=>n+f[i],0))
  const v={source,preview_id:'R'.repeat(32),expires_in:600,energy_eh:r.energy_eh,periodic:true,cell:st.cell,
    units:{xyz:'Å',cell:'Å',force:'Eh/bohr',energy_eh:'Eh'},
    atoms:st.atoms.map(({x,y,z,element},i)=>({index:i+1,element,xyz:[x,y,z],force:forces[i],norm:Math.hypot(...forces[i])})),
    max_force:.006,max_atoms:[1,2],net_force,net_norm:Math.hypot(...net_force),warnings:['合成界面示例，未调用引擎。']}
  return {p,r,v}
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,python,env,work,reopen,calculate})=>{
  const a=k=>act('force'+k),open=a('Open'),save=a('Download'),retry=a('Retry')
  const row=n=>'[data-fv-id="'+n+'"] button',site=n=>'[data-fv-atom="'+n+'"]',plane=k=>a('Plane')+'[data-plane="'+k+'"]'
  const count=s=>page.locator(s).count()
  const text=s=>page.innerText(s)
  const press=(s,key='Enter')=>el(s).press(key)
  const ready=()=>page.waitForSelector('#fv-work[aria-busy=false]',{state:'attached'})
  const painted=()=>page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r()))))
  const snap=async(s,name)=>{
    await el(s).evaluate(x=>x.scrollIntoView({block:'center'}))
    await shot('force-'+name)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog[open]',{state:'detached'})
  }
  async function history(id) {
    await click(act('history'))
    await click(act('open')+'[data-project="'+id+'"]')
    await wait()
  }
  const path=id=>base+'/api/projects/'+id
  const read=async id=>(await fetch(path(id))).json()
  const opened=async trigger=>{
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url().endsWith(preview)),press(trigger)
    ])
    const v=await response.json()
    assert.equal(response.status(),200,v.error)
    await ready()
    assert.equal(await count('#fv-map'),1,await text('#fv-status'))
    return v
  }
  const failed=async pattern=>{
    await ready()
    assert.match(await text('#fv-status'),pattern)
    assert.equal(await count('#fv-map,'+save),0)
    await painted()
    assert.equal(await count(retry+':focus'),1,await page.evaluate(()=>document.activeElement?.tagName+' '+document.activeElement?.dataset.act))
  }
  if(!reopen) {
    const original=await plan('晶体硅','cp2k-pbe-d3')
    const {p,r,v}=synthetic(original),url=path(p.id)
    const prior=await read(p.id)
    await page.route(url,t=>t.fulfill({json:p}),{times:1})
    await page.route(url+preview,t=>t.fulfill({json:v}))
    await history(p.id)
    assert.equal(await count(open),1)
    assert.equal(await el(open).getAttribute('data-i'),'1')
    assert.ok(!latest(preview))
    await opened(open)
    assert.deepEqual(latest(preview),query(p,r))
    assert.equal(await count('#fv-map:focus'),1)
    const map=await el('#fv-map').boundingBox()
    const transform=()=>el(site(2)).getAttribute('transform')
    const orig=await transform()
    await page.mouse.move(map.x+34,map.y+48)
    await page.mouse.down()
    await page.mouse.move(map.x+68,map.y+69,{steps:4})
    await page.mouse.up()
    await painted()
    assert.notEqual(await transform(),orig)
    assert.match(await text('.fv-summary'),/Si1、Si2 并列/)
    assert.equal(await count('.fv-edge'),12)
    const n=writes.length
    await press(plane('XY'))
    await painted()
    assert.match(await text('#fv-key'),/朝向观察者 \+Z/)
    assert.match(await text('#fv-count'),/⊙.*1.*⊗.*1.*极小 1.*零力 2/)
    assert.equal(await count('[data-fv-vector="3"],[data-fv-vector="4"]'),0)
    await press(row(2))
    await painted()
    assert.match(await text('#fv-direction'),/远离观察者/)
    await press(row(5))
    await painted()
    assert.match(await text('#fv-direction'),/朝向观察者/)
    await press(row(3))
    await painted()
    assert.match(await text('#fv-direction'),/力为零/)
    await press(row(4))
    await painted()
    assert.match(await text('#fv-direction'),/不绘方向/)
    assert.match(await text('#fv-atom'),/2e-11/)
    await press(row(6))
    await painted()
    const length=async()=>{
      const pos=await el(site(6)).getAttribute('transform')
      const [x,y]=pos.slice(10,-1).split(' ').map(Number)
      const attr=await el('[data-fv-vector="6"] polygon').getAttribute('points')
      const [x2,y2]=attr.split(' ').map(Number)
      assert.ok(x2<x&&y2<y)
      return Math.hypot(x2-x,y2-y)
    }
    const before=await length()
    await press('#fv-scale','End')
    await painted()
    assert.ok(Math.abs((await length())/before-2)<.0001)
    await page.check('#fv-solo')
    await painted()
    assert.equal(await count('[data-fv-vector]'),1)
    await page.uncheck('#fv-solo')
    await press(a('Reset'))
    assert.equal(await page.inputValue('#fv-scale'),'1')
    await painted()
    const orientation=()=>el(site(6)).getAttribute('transform')
    const first=await orientation()
    await press('#fv-map','ArrowRight')
    await painted()
    assert.notEqual(await orientation(),first)
    await press('#fv-map','0')
    await painted()
    assert.equal(await orientation(),first)
    const dot=await el(site(5)).boundingBox()
    await page.mouse.click(dot.x+dot.width/2,dot.y+dot.height/2)
    assert.equal(await el(row(5)).getAttribute('aria-pressed'),'true')
    await page.selectOption('#fv-order','number')
    await press(row(1),'End')
    assert.match(await text('#fv-atom'),/Si8/)
    await press(row(8),'ArrowUp')
    assert.match(await text('#fv-atom'),/Si7/)
    await press(plane('XZ'))
    await painted()
    assert.match(await text('#fv-key'),/观察者 −Y/)
    await press(plane('YZ'))
    await painted()
    assert.match(await text('#fv-key'),/观察者 \+X/)
    await press(plane('XY'))
    await press(row(2))
    await shot('force-synthetic')
    await page.emulateMedia({colorScheme:'dark'})
    await resize(320)
    await snap('#fv-map','synthetic-narrow')
    await snap('#fv-list','synthetic-list')
    await press(a('Locate'))
    assert.equal(await count('#fv-map:focus'),1)
    await click('#fv-proof summary')
    await snap('#fv-proof','proof')
    assert.equal(writes.length,n)
    console.log('PASS',type,'synthetic periodic result with ties, tiny, zero, overlap, signed axial markers and 2x arrow length, dark 320 px')
    await resize(1380)
    await page.emulateMedia({colorScheme:'light'})
    await page.route(url+download,t=>t.fulfill({status:409,json:{error:'TEST_REQUIRED_409'}}))
    await post(save,download,409)
    await failed(/原件/)
    assert.ok(!(await text('#fv-status')).includes('TEST_REQUIRED_409'))
    await page.route(url+preview,t=>t.fulfill({json:{...v,source:{...v.source,run_id:'b'.repeat(12)}}}),{times:1})
    await post(retry,preview)
    await failed(/原件/)
    await opened(retry)
    const start=writes.length
    await el(save).evaluate(x=>{
      const now=Date.now
      try {Date.now=()=>now()+601000;x.click()} finally {Date.now=now}
    })
    await failed(/过期/)
    assert.equal(writes.length,start)
    await close()
    assert.equal(await count(open+':focus'),1)
    const hold=async done=>{
      let release,finished
      const gate=new Promise(r=>{release=r}),settled=new Promise(r=>{finished=r})
      await page.route(url+preview,async t=>{
        await gate
        try {await t.fulfill({json:v})} catch {} finally {finished()}
      },{times:1})
      const k=writes.length
      try {
        await Promise.all([page.waitForRequest(url+preview),el(open).evaluate(x=>{x.click();x.click()})])
        await page.waitForSelector(a('Stop'))
        await done()
      } finally {release()}
      await settled
      assert.equal(writes.length,k+1)
    }
    await hold(()=>press(a('Stop')))
    await failed(/取消/)
    await close()
    await hold(async()=>{await close();await go(2)})
    await page.unroute(url+preview)
    await page.unroute(url+download)
    assert.equal(await count('#fv-root'),0)
    assert.deepEqual(await read(p.id),prior)
    console.log('PASS',type,'synthetic 409, stale, expired, cancel, close while waiting, no project modification')
    if(!calculate) return
    await click(act('new'))
  }

  let p
  if(reopen) {
    assert.equal(boot.capabilities.xtb.available,false)
    await history(reopen.id)
    p=await read(reopen.id)
    assert.deepEqual(p,reopen.snapshot)
  } else {
    const initial=await plan('二甘醇二甲醚与锂离子','xtb-gfn2')
    await click('[data-engine=xtb]')
    await page.check('#consent')
    p=await job(initial,'confirm')
    assert.equal(p.results.length,1)
    assert.equal(p.results[0].engine,'xtb')
  }
  const prior=await read(p.id),r=p.results[0]
  assert.equal(await count(open),1)
  const attempted=writes.length
  const v=await opened(open)
  assert.deepEqual(latest(preview),query(p,r))
  assert.equal(v.source.run_id,r.run_id)
  assert.equal(v.atoms.length,24)
  assert.equal(v.periodic,false)
  assert.equal(v.units.force,'Eh/bohr')
  assert.ok(v.atoms.every((a,i)=>a.index===i+1&&a.element===p.structures[0].atoms[i].element&&
    a.force.every((x,j)=>x===-r.gradient_eh_bohr[i][j])&&
    a.xyz.every((x,j)=>x===p.structures[0].atoms[i]['xyz'[j]])))
  assert.equal(v.max_atoms[0],r.max_force_atom)
  assert.ok(await el(row(v.max_atoms[0])).getAttribute('aria-pressed')==='true')
  if(reopen) assert.deepEqual(v.atoms,reopen.atoms)
  await shot('force-gas')
  await press(plane('XY'))
  await painted()
  // Verify the *rendered* projection independently using the raw gradient.
  const drawing=await el('#fv-map').evaluate(el=>({
    bounds:[el.clientWidth,el.clientHeight],
    sites:[...el.querySelectorAll('[data-fv-atom]')].map(g=>({id:+g.dataset.fvAtom,
      pos:g.getAttribute('transform').slice(10,-1).split(' ').map(Number)})),
    arrows:[...el.querySelectorAll('[data-fv-vector] polygon')].map(poly=>({
      id:+poly.parentElement.dataset.fvVector,tip:poly.getAttribute('points').split(' ').slice(0,2).map(Number)}))
  }))
  const ratio=Math.min(52,.136*Math.min(...drawing.bounds))/Math.max(v.max_force,1e-5)
  const expected=r.gradient_eh_bohr.filter(g=>Math.hypot(...g)>=1e-8&&Math.hypot(g[0],g[1])*ratio>=3).length
  assert.ok(expected>0)
  assert.equal(drawing.arrows.length,expected)
  for(const {id,tip} of drawing.arrows) {
    const [x,y]=drawing.sites.find(site=>site.id===id).pos
    const [gx,gy]=r.gradient_eh_bohr[id-1]
    assert.ok(Math.abs(tip[0]-x+gx*ratio)<.00012&&Math.abs(tip[1]-y-gy*ratio)<.00012)
  }
  await page.selectOption('#fv-order','number')
  await press(row(v.max_atoms[0]),'End')
  assert.match(await text('#fv-atom'),/Li24/)
  assert.equal(await page.inputValue('#fv-page'),'2')
  await press(a('Prev'))
  assert.equal(await page.inputValue('#fv-page'),'1')
  await page.selectOption('#fv-element','O')
  const ids=await page.locator('[data-fv-id]').evaluateAll(nodes=>nodes.map(x=>+x.dataset.fvId))
  assert.deepEqual(ids,[2,5,8])
  await press(row(5))
  await painted()
  await click('#fv-atom summary')
  const details=await text('#fv-atom')
  assert.ok(v.atoms[4].force.every(x=>details.includes(String(x))))
  assert.equal(await count('[data-fv-atom]'),24)
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await snap('#fv-atom','gas-selected')
  assert.match(await text('.fv-save'),/VMD.*手动加载.*不会运行/)
  const [d]=await Promise.all([page.waitForEvent('download'),press(save)])
  await ready()
  assert.equal(d.suggestedFilename(),'MolWeave-forces.zip')
  assert.deepEqual(latest(download),{...query(p,r),preview_id:v.preview_id})
  assert.deepEqual(writes.slice(attempted).map(w=>w.path.slice(('/api/projects/'+p.id).length)),[preview,download])
  verify(await d.path(),v,python,env)
  await close()
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  if(reopen) {
    // Modify only this test's private temporary copy after a fresh preview.
    await opened(open)
    const store=paths.join(work,type+'-projects')
    assert.match(p.id,/^[0-9a-f]{32}$/)
    assert.match(r.run_id,/^[0-9a-f]{12}$/)
    const project=paths.join(store,p.id)
    const entry=JSON.parse(fs.readFileSync(paths.join(project,'project.json'))).files.find(
      f=>f.path==='results/'+r.run_id+'/output/s1-xtb.out')
    assert.match(entry.bundle,/^[0-9a-f]{32}$/)
    const log=paths.join(project,'files',entry.bundle,entry.path)
    const raw=fs.readFileSync(log)
    const downloads=[]
    page.on('download',d=>downloads.push(d))
    try {
      fs.appendFileSync(log,'TEST ONLY')
      await post(save,download,409)
      await failed(/原件/)
      await post(retry,preview,409)
      await failed(/原件/)
      assert.equal(downloads.length,0)
    } finally {fs.writeFileSync(log,raw)}
    const repaired=await opened(retry)
    assert.deepEqual(repaired.atoms,reopen.atoms)
    await close()
    console.log('PASS',type,'changed isolated xTB log rejected on download and recheck, restored original works')
  }
  assert.deepEqual(await read(p.id),prior)
  console.log('PASS',type,'actual xTB, every component versus negative gradient, projected tips, original numbering, element filter, full ZIP',
    reopen?'restarted without engine':'new calculation',drawing.arrows.length,'XY arrows')
  if(!reopen) return {id:p.id,snapshot:prior,atoms:v.atoms}
}

function verify(file,v,python,env) {
  execFileSync(python,['-B','-c',String.raw`
import csv,hashlib,io,json,math,sys,zipfile
import xml.etree.ElementTree as ET
v=json.load(sys.stdin)
token=v.pop('preview_id')
v.pop('expires_in')
digest=lambda data:hashlib.sha256(data).hexdigest()
with zipfile.ZipFile(sys.argv[1]) as z:
    manifest=json.loads(z.read('manifest.json'))
    assert manifest['kind']=='atomic-forces'
    assert manifest['source']==v['source']
    assert sorted(z.namelist())==manifest['files']
    assert digest(z.read('structure.xyz'))==manifest['geometry_sha256']
    assert json.loads(z.read('forces.json'))==v
    checks=[]
    for name in manifest['files']:
        raw=z.read(name)
        assert token.encode() not in raw and b'preview_id' not in raw
        assert '..' not in name and not name.startswith('/')
        if name!='SHA256SUMS':
            checks.append(f'{digest(raw)}  {name}')
    assert z.read('SHA256SUMS').decode().splitlines()==checks
    table=list(csv.DictReader(io.StringIO(z.read('forces.csv').decode('utf-8-sig'))))
    xyz=z.read('structure.xyz').decode().splitlines()
    assert len(table)==len(v['atoms'])==len(xyz)-2==int(xyz[0])
    assert 'pbc="F F F"' in xyz[1]
    for r,a,line in zip(table,v['atoms'],xyz[2:]):
        symbol,*coords=line.split()
        assert int(r['index'])==a['index'] and symbol==r['element']==a['element']
        assert [float(r[k]) for k in 'xyz']==a['xyz']==list(map(float,coords))
        assert [float(r['f'+k]) for k in 'xyz']==a['force']
        assert float(r['norm'])==a['norm']==math.hypot(*a['force'])
    assert [math.fsum(a['force'][k] for a in v['atoms']) for k in range(3)]==v['net_force']
    assert math.hypot(*v['net_force'])==v['net_norm']
    svg=z.read('forces.svg')
    assert ET.fromstring(svg).tag.endswith('svg')
    assert v['source']['run_id'].encode() in svg and b'Eh/bohr' in svg
    assert b'<script' not in svg and b'href=' not in svg
    assert 'view-forces.tcl' in z.read('README.txt').decode()
    assert 'forces.csv' in z.read('view-forces.tcl').decode('ascii')
    # Validate every exported arrow tip against its own site and raw vector.
    root=ET.fromstring(svg)
    groups=[g for g in root if g.findall('*[@data-atom]')]
    assert len(groups)==4
    u=1/math.sqrt(2)
    w=1/math.sqrt(6)
    axes=[((1,0,0),(0,1,0)),((1,0,0),(0,0,1)),((0,1,0),(0,0,1)),((u,-u,0),(w,w,-2*w))]
    ratio=54/max(1e-5,v['max_force'])
    for g,(h,k) in zip(groups,axes):
        dots={int(d.get('data-atom')):d for d in g.findall('*[@data-atom]')}
        arrows={int(d.get('data-arrow')):d for d in g.findall('*[@data-arrow]')}
        assert len(dots)==len(v['atoms'])
        for a in v['atoms']:
            i=a['index']
            dx=sum(x*f for x,f in zip(h,a['force']))*ratio
            dy=-sum(x*f for x,f in zip(k,a['force']))*ratio
            visible=a['norm']>=1e-8 and math.hypot(dx,dy)>=3
            assert visible==(i in arrows)
            if visible:
                tx,ty=map(float,arrows[i].find('{*}polygon').get('points').split()[0].split(','))
                assert abs(tx-float(dots[i].get('cx'))-dx)<.000002
                assert abs(ty-float(dots[i].get('cy'))-dy)<.000002
`,file],{env,input:JSON.stringify(v)})
}
