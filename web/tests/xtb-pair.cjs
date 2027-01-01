// Loopback only. Synthetic gradients are archived by the normal recording path.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const fs=require('node:fs')
const path=require('node:path')
const {checkpoint}=require('./project-comparison.cjs')
const root='/xtb/frequencies/thermo-pair/',single='/xtb/frequencies/thermo/'
const row=(v,key)=>v.rows.find(r=>r.key===key)
const near=(x,y)=>assert.ok(Math.abs(x-y)<1e-9,`${x} != ${y}`)
let samples,day

module.exports=async ctx=>{
  const {page,el,go,wait,shot,resize,latest,writes,act,base,boot,type,python,env,work,reopen}=ctx
  const pair=k=>act('xtbPair'+k),one=k=>act('xtbThermo'+k)
  const url=id=>base+'/api/projects/'+id
  const press=(s,k='Enter')=>el(s).press(k)
  const read=s=>el(s).textContent()
  const count=s=>page.locator(s).count()
  const response=(action,id,folder=root)=>page.waitForResponse(r=>r.url().endsWith(folder+action)&&
    r.request().method()==='POST'&&(!id||r.request().postDataJSON()?.preview_id===id))
  const post=(source,action,data)=>page.request.post(url(source.id)+root+action,
    {data,headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const ready=()=>page.waitForSelector('#xt-result[aria-busy=false]',{state:'attached'})
  const noReport=async()=>assert.equal(await count('#xp-g,#xp-values,#xt-confirm,'+pair('Download')),0)
  const revoke=async(v,action,folder=root)=>{
    const [res]=await Promise.all([response('revoke',v.preview_id,folder),action()])
    assert.equal(res.status(),200)
    assert.deepEqual(res.request().postDataJSON(),{preview_id:v.preview_id})
    assert.deepEqual(await res.json(),{revoked:true})
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    await page.waitForSelector(one('Open')+':focus')
  }
  const load=async r=>{
    await press(act('history'))
    await page.fill('#choice-search','#'+r.id.slice(0,8))
    await Promise.all([page.waitForResponse(res=>res.url()===url(r.id)),press(act('open')+'[data-project="'+r.id+'"]')])
    await wait()
    await page.waitForSelector('dialog',{state:'hidden'})
    await go(3)
    await press(one('Open'))
    assert.equal(await page.inputValue('#xt-sigma'),'')
    await page.fill('#xt-sigma','2')
  }
  const list=async(selector=pair('Open'))=>{
    const [res]=await Promise.all([response('list'),press(selector)])
    const v=await res.json()
    assert.equal(res.status(),200,v.error)
    await page.waitForSelector('#xp-pick[aria-busy=false]')
    assert.equal(await count(pair('Choose')),v.items.length,await read('#xp-count'))
    assert.equal(await page.inputValue('#xp-sigma'),'')
    assert.ok(await el(pair('Preview')).isDisabled())
    await noReport()
    return v
  }
  const option=r=>page.locator(pair('Choose')).filter({hasText:r.run_id})
  const choose=async r=>{
    await option(r).press('Enter')
    await page.waitForSelector('#xp-sigma:focus')
    assert.equal(await page.inputValue('#xp-sigma'),'')
    assert.ok((await read('#xp-chosen')).includes(r.run_id))
    assert.ok(await el(pair('Preview')).isDisabled())
    await page.fill('#xp-sigma','2')
  }
  const permit=v=>({...latest(root+'preview'),preview_id:v.preview_id,confirmed:true})
  const preview=async(a,b,blocked=false)=>{
    const [res]=await Promise.all([response('preview'),press(pair('Preview'))])
    const v=await res.json()
    assert.equal(res.status(),200,v.error)
    await ready()
    assert.equal(v.direction,'B-A')
    assert.equal(v.a.source.run_id,a.run_id)
    assert.equal(v.b.source.run_id,b.run_id)
    assert.equal(v.ready,!blocked)
    assert.equal(await count('#xp-basis'),1,await read('#xt-status'))
    const q=latest(root+'preview')
    assert.deepEqual(Object.keys(q).sort(),['other','plan_id','pressure_kpa','run_id','symmetry_number','temperature_k','updated_at'])
    assert.deepEqual(Object.keys(q.other).sort(),['geometry_sha256','plan_id','project_id','run_id','symmetry_number','updated_at'])
    assert.equal(q.other.project_id,b.id)
    assert.equal(q.other.geometry_sha256,v.b.source.geometry_sha256)
    if(blocked) {
      assert.equal(v.preview_id,undefined)
      assert.deepEqual(v.rows,[])
      assert.match(await read('#xt-result'),/仅显示诊断/)
      await noReport()
    } else {
      assert.equal(await count('#xp-values tbody tr'),12)
      assert.ok(await el(pair('Download')).isDisabled())
      assert.ok(!await el('#xt-confirm').isChecked())
      for(const entry of v.rows) {
        const cells=page.locator('[data-xp-value="'+entry.key+'"] td')
        assert.deepEqual(await cells.evaluateAll(items=>items.map(x=>Number(x.title))),[entry.a,entry.b,entry.delta])
      }
      const d=k=>row(v,k).delta
      near(d('model_eh'),v.b.source.energy_eh-v.a.source.energy_eh)
      near(d('model'),d('model_eh')*v.eh_to_kj_mol)
      near(d('model_g'),d('model_h')+d('minus_ts'))
      near(d('model_g'),d('model')+d('g'))
      near(d('minus_ts'),-q.temperature_k*d('s')/1000)
      assert.equal(await read('#xp-g'),(d('model_g')>0?'+':'')+(d('model_g')===0?'0':d('model_g').toFixed(6))+' kJ/mol')
    }
    return v
  }
  const measure=async(side,v)=>{
    const place='#xp-'+side,atoms=v[side.toLowerCase()].atoms
    await press(place+' > summary')
    await press(place+' canvas','ArrowUp')
    await page.locator(place+' .scene').scrollIntoViewIfNeeded()
    const check=await el(place+' .scene').evaluate(node=>{
      const rect=s=>node.querySelector(s).getBoundingClientRect()
      return rect('.scene-zoom').top>=node.getBoundingClientRect().top&&
        rect('.scene-tools').bottom<=rect('.scene-help').top
    })
    assert.ok(check,'scene controls and help must fit without overlap')
    await shot(side==='A'?'pair-geometry':'pair-narrow-geometry')
    assert.equal(await count(place+' > .comparison-table tbody tr'),atoms.length)
    for(const i of [1,2]) await press(place+' [data-xp-atom="'+i+'"]')
    const distance=Math.hypot(...atoms[0].xyz_angstrom.map((x,i)=>x-atoms[1].xyz_angstrom[i]))
    assert.ok((await read(place+' .scene-help')).includes(distance.toFixed(3)+' Å'))
  }
  const start=writes.length
  const {a,b,low,negative,other,same}=samples
  const capture=r=>checkpoint(ctx,async()=>await (await page.request.get(url(r.id))).json(),day)
  const left=await capture(a),right=await capture(b)
  const ensure=async()=>{
    await left.verify(day)
    await right.verify(day)
    for(const {path} of writes.slice(start))
      assert.ok([root+'list',root+'preview',root+'revoke',root+'download',single+'preview',single+'revoke']
        .some(s=>path.endsWith(s)),path)
  }
  const download=async(v,current,name)=>{
    await press('#xt-confirm','Space')
    const body=permit(v)
    const [file]=await Promise.all([page.waitForEvent('download'),
      response('download',v.preview_id).then(async res=>{if(!res.ok()) assert.fail('ZIP '+res.status()+' '+(await res.json()).error)}),
      press(pair('Download'))])
    assert.deepEqual(latest(root+'download'),body)
    assert.equal(file.suggestedFilename(),'MolWeave-xtb-thermo-pair.zip')
    const target=path.join(work,type+'-xtb-pair-'+name+'.zip')
    await file.saveAs(target)
    execFileSync(python,['-B','-c',inspect,target],{env,input:JSON.stringify({v,omit:[a.id,b.id,left.project.name,right.project.name]})})
    assert.equal((await post(current,'download',body)).status(),409)
    assert.equal(await count('#xt-confirm,'+pair('Download')),0)
  }
  if(reopen) {
    assert.deepEqual([left.snapshot.files,right.snapshot.files],reopen.files)
    assert.equal((await post(a,'download',reopen.permit)).status(),409)
    await load(a)
    await list()
    await choose(b)
    const v=await preview(a,b)
    assert.deepEqual(v.rows,reopen.rows)
    await download(v,a,'reopen')
    await close()
    await ensure()
    console.log('PASS',type,'engine-free cold restart, fresh grant, both original archives unchanged')
    return
  }

  await load(a)
  const [first]=await Promise.all([response('preview',null,single),press(one('Preview'))])
  const old=await first.json()
  await ready()
  assert.equal(old.ready,true)
  await press('#xt-confirm','Space')
  let items
  await revoke(old,async()=>{items=await list()},single)
  assert.equal(items.total,5)
  assert.ok(!items.items.some(x=>x.run_id===a.run_id))
  assert.equal(left.project.name,right.project.name)
  for(const [r,reason] of [[low,/低频|待复核/],[negative,/虚频/],[other,/组成/]]) {
    assert.ok(await option(r).isDisabled())
    assert.match(await option(r).textContent(),reason)
  }
  await shot('pair-list')
  await page.fill('#xp-keyword','not-a-result')
  assert.equal((await list('#xp-keyword')).total,0)
  assert.match(await read('#xp-count'),/没有/)
  await page.fill('#xp-keyword','#'+b.id.slice(0,8))
  assert.equal((await list('#xp-keyword')).items[0].project_id,b.id)
  await page.fill('#xp-keyword',b.run_id)
  assert.equal((await list('#xp-keyword')).total,1)
  await choose(b)
  await page.fill('#xp-sigma','1.5')
  assert.ok(await el(pair('Preview')).isDisabled())
  await page.fill('#xp-sigma','2')
  assert.equal(writes.filter(x=>x.path.endsWith(root+'preview')).length,0)
  const v=await preview(a,b)
  assert.ok(row(v,'model_eh').delta>0&&!v.identical_geometry)
  await shot('pair-breakdown')
  await press('#xp-values summary')
  await shot('pair-values')
  await press('#xp-values summary')
  await measure('A',v)
  const prior=permit(v)
  await press('#xt-confirm','Space')
  await revoke(v,()=>page.fill('#xt-p','100'))
  await noReport()
  assert.equal((await post(a,'download',prior)).status(),409)
  const bar=await preview(a,b)
  assert.notEqual(row(v,'s').a,row(bar,'s').a)
  near(row(v,'model_g').delta,row(bar,'model_g').delta)
  await revoke(bar,()=>page.fill('#xp-sigma','1'))
  const sigma=await preview(a,b)
  near(row(sigma,'s').delta-row(bar,'s').delta,8.31446261815324*Math.log(2))
  await revoke(sigma,()=>list(pair('Change')))
  await list(pair('All'))
  await choose(same)
  const repeated=await preview(a,same)
  assert.equal(repeated.identical_geometry,true)
  assert.match(await read('#xt-result'),/不能视为发现了新构型/)
  await revoke(repeated,()=>press(pair('Back')))
  await noReport()
  assert.equal(await page.inputValue('#xt-p'),'100')
  assert.equal(await page.inputValue('#xt-sigma'),'2')
  await page.fill('#xt-p','101.325')
  await list()
  await choose(b)
  // A valid index hint is not a lease on the project. Temporarily move this synthetic B.
  const dir=path.join(env.MOLWEAVE_HOME,b.id)
  fs.renameSync(dir,dir+'.offline')
  try {
    const [missing]=await Promise.all([response('preview'),press(pair('Preview'))])
    assert.equal(missing.status(),409)
    await ready()
    await noReport()
    assert.match(await read('#xt-status'),/重新核对/)
  } finally {fs.renameSync(dir+'.offline',dir)}
  await page.fill('#xt-t','1')
  await preview(a,b,true)
  await page.fill('#xt-t','298.15')
  await noReport()
  console.log('PASS',type,'single/pair isolation, no automatic choice, pressure, symmetry, blocked and identical geometry')

  // Release the older HTTP response only after a fresh review is on screen.
  let release,resolveIssued,timeout
  const issued=new Promise((resolve,reject)=>{
    resolveIssued=resolve
    timeout=setTimeout(()=>reject(Error('等待被延迟的对照预览超时')),12000)
  })
  const gate=new Promise(resolve=>{release=resolve})
  await page.route('**'+root+'preview',async route=>{
    const res=await route.fetch()
    resolveIssued(await res.json())
    await gate
    await route.fulfill({response:res})
  },{times:1})
  await press(pair('Preview'))
  const late=await issued.finally(()=>clearTimeout(timeout))
  await page.fill('#xt-t','320')
  const newer=await preview(a,b)
  await revoke(late,release)
  assert.match(await read('#xp-basis'),/320 K/)
  const refused=async v=>{
    await press('#xt-confirm','Space')
    const [res]=await Promise.all([response('download',v.preview_id),press(pair('Download'))])
    assert.equal(res.status(),409)
    await ready()
    await noReport()
    assert.match(await read('#xt-status'),/重新核对/)
    assert.equal(await page.inputValue('#xp-sigma'),'2')
  }
  assert.equal((await post(a,'revoke',{preview_id:newer.preview_id})).status(),200)
  await refused(newer)
  await page.fill('#xt-t','298.15')
  // Damage one synthetic original at a time after the preview.
  for(const [audit,r] of [[left,a],[right,b]]) {
    const clean=await preview(a,b)
    const hessian=audit.project.files.find(f=>f.run_id===r.run_id&&f.path.endsWith('-hessian.json'))
    const file=path.join(env.MOLWEAVE_HOME,r.id,'files',hessian.bundle,hessian.path)
    const bytes=fs.readFileSync(file)
    try {
      fs.appendFileSync(file,' ')
      await refused(clean)
    } finally {fs.writeFileSync(file,bytes)}
  }
  await page.route('**'+root+'preview',async route=>{
    const res=await route.fetch()
    await route.fulfill({response:res,json:{...await res.json(),expires_in:2}})
  },{times:1})
  const short=await preview(a,b)
  await revoke(short,()=>press('#xt-confirm','Space'))
  await noReport()
  assert.match(await read('#xt-status'),/过期/)
  const fresh=await preview(a,b)
  assert.deepEqual(fresh.rows,v.rows)
  const original=latest(root+'preview')
  await download(fresh,a,'forward')
  await close()
  console.log('PASS',type,'late response, revoked and expired review, separate A/B damage, fresh ZIP')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await load(b)
  await list()
  await shot('pair-narrow-list')
  await choose(a)
  const reversed=await preview(b,a)
  for(const entry of v.rows) {
    const other=row(reversed,entry.key)
    assert.equal(entry.a,other.b)
    assert.equal(entry.b,other.a)
    near(entry.delta,-other.delta)
  }
  await shot('pair-narrow-result')
  await press('#xp-values summary')
  await page.locator('#xp-values .comparison-table').scrollIntoViewIfNeeded()
  await shot('pair-narrow-values')
  await measure('B',reversed)
  await download(reversed,b,'reverse')
  const back=latest(root+'preview')
  const closing=await preview(b,a)
  await revoke(closing,close)
  await ensure()
  // Two clients may retain previews of opposite directions. Close only one.
  const [ab,ba]=await Promise.all([post(a,'preview',original),post(b,'preview',back)])
  assert.equal(ab.status(),200)
  assert.equal(ba.status(),200)
  const x=await ab.json(),y=await ba.json()
  assert.deepEqual(x.rows,v.rows)
  assert.deepEqual(y.rows,reversed.rows)
  assert.notEqual(x.preview_id,y.preview_id)
  assert.equal((await post(b,'revoke',{preview_id:y.preview_id})).status(),200)
  assert.equal((await post(a,'revoke',{preview_id:x.preview_id})).status(),200)
  const orphan=await post(a,'preview',original)
  assert.equal(orphan.status(),200)
  console.log('PASS',type,'B−A reversal, 320px, dark, keyboard, independent HTTP permissions')
  return {files:[left.snapshot.files,right.snapshot.files],rows:v.rows,
    permit:{...original,preview_id:(await orphan.json()).preview_id,confirmed:true}}
}

module.exports.seed=(python,env,referenceDay)=>{
  day=referenceDay
  samples=JSON.parse(execFileSync(python,['-B','tests/compute/xtb_thermo_pair_fixture.py'],{env,encoding:'utf8'}))
}

const inspect=String.raw`
import csv, hashlib, io, json, sys, zipfile
data=json.load(sys.stdin)
v=data['v']
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    files=z.namelist()
    manifest=json.loads(z.read('manifest.json'))
    assert manifest['kind']=='xtb-rrho-pair' and manifest['files']==sorted(files)
    assert manifest['sources']=={k:v[k]['source']['source_sha256'] for k in ('a','b')}
    sums=''.join(f'{hashlib.sha256(z.read(k)).hexdigest()}  {k}\n' for k in sorted(files) if k!='SHA256SUMS')
    assert sums==z.read('SHA256SUMS').decode()
    doc=json.loads(z.read('comparison.json'))
    assert all(doc[k]==v[k] for k in ('direction','rows','a','b','formula','identical_geometry'))
    assert not {'preview_id','expires_in'} & doc.keys()
    def table(name):
        return list(csv.DictReader(io.StringIO(z.read(name).decode('utf-8-sig'))))
    rows=table('comparison.csv')
    assert len(rows)==len(v['rows'])
    for r,q in zip(rows,v['rows']):
        assert all(r[k]==q[k] for k in ('key','label','unit'))
        assert all(float(r[k])==q[k] for k in ('a','b','delta'))
        assert all(r['source_sha256_'+k]==manifest['sources'][k] for k in ('a','b'))
    modes=table('modes.csv')
    assert len(modes)==sum(len(v[k]['modes']) for k in ('a','b'))
    for r in modes:
        m=v[r['side'].lower()]['modes'][int(r['index'])-1]
        assert all(float(r[k])==m[k] for k in ('frequency_cm1','check_frequency_cm1','zpe_kj_mol','s_j_mol_k'))
    html=z.read('report.html').decode()
    assert 'B−A' in html and 'kJ/mol' in html and '<svg' in html and '<script' not in html.lower()
    for file in files:
        raw=z.read(file)
        assert all(term.encode() not in raw for term in data['omit']+[v['preview_id']])
`
