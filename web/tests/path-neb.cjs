// The default run simulates NEB lifecycle responses only. Geometry, restart
// and missing-engine checks still go through the actual loopback service.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const reveal=require('./file-tools.cjs')
const url='/api/path-neb/',seedUrl='/api/path-seed/'
const demo='合成交互夹具 · 非真实计算'
const key=n=>String(n).padStart(32,'0')
function fixture(seed) {
  const n=seed.images
  const config={method:'GFN2-xTB',engine:demo,images:n,atoms_count:seed.atoms_count,threads:1,
    max_steps:420,max_evaluations:2+421*(n-2),timeout_s:600,optimizer:'FIRE',tangent:'improved',
    charge:0,multiplicity:1,medium:'gas',fixed_endpoints:true,electronic_temperature_k:300,
    spring_ev_angstrom2:.28,max_step_angstrom:.048,endpoint_ev_angstrom:.002,neb_ev_angstrom:.06,ci_ev_angstrom:.002}
  const rows=initial=>seed.frames.map((f,i)=>{
    const interior=i>0&&i<n-1,t=i/(n-1),e=(initial?40:20)*t*(1-t)+t
    return {index:i+1,atoms:f.atoms.map(a=>({...a,z:a.z+(interior&&!initial ? .005 : 0)})),
      dihedral_deg:f.dihedral_deg,energy_eh:-1+e/(4.3597447222060e-18*6.02214076e23/1000),relative_a_kj_mol:e,relative_b_kj_mol:e-1,
      true_max_ev_angstrom:.001,band_max_ev_angstrom:interior?(initial ? .1 : .001):null}
  })
  const frames=rows(false),mid=(n+1)/2,f=frames[mid-1]
  return {frames,initial:rows(true),config,reason:'converged',warnings:[demo],limits:[demo],
    evaluations:2+3*(n-2),steps:2,converged:true,climb_index:mid,peak_index:mid,peaks:[mid],
    input_sha256:'1'.repeat(64),log_sha256:'2'.repeat(64),max_force_ev_angstrom:.001,
    forward_kj_mol:f.relative_a_kj_mol,reverse_kj_mol:f.relative_b_kj_mol}
}

const fixtureBudget=seed=>seed.budget?{...seed.budget,engine_available:true,reason:''}:undefined
const makeFixture=String.raw`
import io,sys,zipfile
z=io.BytesIO()
with zipfile.ZipFile(z,'w') as out:
    out.writestr('synthetic.json',sys.stdin.buffer.read())
sys.stdout.buffer.write(z.getvalue())
`
const readZip=String.raw`
import json,sys,zipfile
result=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    names=z.namelist()
    if sys.argv[2]=='fixture':
        assert names==['synthetic.json'] and json.loads(z.read(names[0]))==result
    else:
        for ext in ('.html','.json','.csv','.xyz'):
            assert any(k.endswith(ext) for k in names), names
        html=next(z.read(k).decode('utf-8').lower() for k in names if k.endswith('.html'))
        assert '<script' not in html and 'kj/mol' in html
        from hashlib import sha256
        import csv,io
        sums={name:h for h,name in (line.split('  ',1) for line in z.read('SHA256SUMS').decode().splitlines())}
        assert sums=={name:sha256(z.read(name)).hexdigest() for name in names if name!='SHA256SUMS'}
        doc=json.loads(z.read('review.json'))
        assert doc['result']==result and doc['schema']=='molweave.path-neb/1'
        assert sha256(z.read('job.json')).hexdigest()==result['input_sha256']
        assert sha256(z.read('events.jsonl')).hexdigest()==result['log_sha256']
        rows=list(csv.DictReader(io.StringIO(z.read('frames.csv').decode('utf-8-sig'))))
        assert len(rows)==14
        for row in rows:
            f=result[row['stage']][int(row['index'])-1]
            assert all(float(row[k])==f[k] for k in ['energy_eh','relative_a_kj_mol','relative_b_kj_mol','true_max_ev_angstrom'])
        print('Read back tblite ZIP',names)
`

module.exports=async ({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})=>{
  const real=Boolean(env.MW_WEB_XTB_PYTHON)
  const press=(s,k='Enter')=>el(s).press(k)
  const seen=selector=>page.waitForSelector(selector)
  const text=selector=>el(selector).textContent()
  const absent=async selector=>assert.equal(await page.locator(selector).count(),0,selector)
  const response=(p,fields={})=>page.waitForResponse(r=>r.url().endsWith(p)&&r.request().method()==='POST'&&
    Object.entries(fields).every(([k,v])=>r.request().postDataJSON()[k]===v))
  const post=async(selector,p,code=200)=>{
    const [r]=await Promise.all([response(p),press(selector)])
    const v=await r.json()
    assert.equal(r.status(),code,p+' '+JSON.stringify(v.error))
    return v
  }
  const api=(action,data)=>page.request.post(base+url+action,{headers:{Origin:base,'X-MolWeave-Token':boot.token},data,maxRedirects:0})
  const open=async()=>{
    await reveal(page,act('pathSeed'))
    await press(act('pathSeed'))
    await post('#ps-example',seedUrl+'inspect')
    await press('#ps-map','Space')
    await press('#ps-state','Space')
  }
  const preview=async()=>{
    const seed=await post('#ps-preview',seedUrl+'preview')
    assert.ok(seed.ready)
    await seen('#ps-neb-open')
    return seed
  }
  const actions=()=>writes.filter(w=>w.path.startsWith(url)&&w.path!==url+'revoke')
  const starts=()=>actions().filter(w=>w.path===url+'start').length

  await open()
  await page.selectOption('#ps-method','linear')
  const risky=await post('#ps-preview',seedUrl+'preview')
  assert.ok(!risky.ready)
  await absent('#ps-neb-open')
  await press('#ps-adjust')
  await page.selectOption('#ps-method','arc')
  const seed=await preview(),input=latest(seedUrl+'preview')
  assert.equal(seed.images,7)
  assert.deepEqual(seed.atoms,[4,1,3,5])
  assert.equal(actions().length,0)

  if(reopen) {
    if(real) {
      assert.equal((await api('review',reopen.review)).status(),409)
      assert.equal((await api('download',reopen.download)).status(),409)
    }
    const v=await post('#ps-neb-open',url+'prepare')
    assert.equal(v.runnable,false)
    assert.equal(v.preview_id,null)
    await seen('#pn-back')
    assert.ok((await text('#ps-neb')).includes(v.reason)&&v.reason)
    await absent('#pn-start,#pn-save')
    await shot('neb-no-engine')
    await press('#pn-back')
    await preview()
    assert.ok(await el('#ps-download').isDisabled())
    assert.equal(starts(),0)
    console.log('PASS',type,'loopback restart without engine, no implicit run, geometry still available')
    return
  }

  // Deliberately reorder replies. No solver or application test mode is required.
  let mode='ready',resume,serial=0,task
  const synthetic=fixture(seed)
  let notify
  const paused=()=>new Promise(resolve=>{notify=resolve})
  const gate=()=>new Promise(resolve=>{resume=resolve;notify()})
  if(!real) await page.route('**/api/path-neb/*',async route=>{
    const req=route.request(),body=req.postDataJSON()
    const name=req.url().split('/').pop()
    const send=(json,status=200)=>route.fulfill({json,status})
    const state=(status,message=demo)=>({task_id:task,status,message,
      progress:{phase:'neb',step:1,evaluations:7,max_force_ev_angstrom:.063}})
    if(name==='prepare') {
      const p={runnable:true,reason:'',config:synthetic.config,budget:fixtureBudget(seed),preview_id:key(++serial),expires_in:mode==='expire'?1:600}
      if(mode==='late') await gate()
      return send(p)
    }
    if(name==='revoke') return send({revoked:true})
    if(name==='start') {
      if(mode==='busy') return send({error:'本机已有任务，请稍后重试。'},409)
      task=key(++serial)
      const row=state('running')
      if(mode==='late-start') await gate()
      return send(row)
    }
    if(name==='cancel') return send(state('canceled','已取消本次合成任务。'))
    if(name==='status') {
      if(mode==='failed') return send(state('failed','终点 B 梯度过大，请先松弛。'))
      if(mode==='cancel') return send(state('running'))
      return send(state('succeeded'))
    }
    if(name==='review') {
      if(mode==='late-review') await gate()
      const result=mode==='limit'?{...synthetic,reason:'step_limit',converged:false,
        forward_kj_mol:null,reverse_kj_mol:null}:synthetic
      return send({result,preview_id:key(++serial),expires_in:600})
    }
    if(name==='download') {
      if(mode==='stale') return send({error:'原件已改变，请重新核对。'},409)
      const zip=execFileSync(python,['-B','-c',makeFixture],{env,input:JSON.stringify(synthetic)})
      return route.fulfill({contentType:'application/zip',headers:{
        'Content-Disposition':'attachment; filename="MolWeave-path-neb.zip"'},body:zip})
    }
    throw Error('Unknown test route '+name+' '+Object.keys(body).join(','))
  })
  const plan=async(selector='#ps-neb-open')=>{
    const n=starts(),v=await post(selector,url+'prepare')
    assert.deepEqual(latest(url+'prepare'),{input})
    assert.ok(v.runnable,v.reason)
    await seen('#pn-consent')
    assert.ok(await el('#pn-start').isDisabled())
    assert.ok(!await el('#pn-consent').isChecked())
    assert.match(await text('#ps-neb'),/线程.*梯度.*秒/)
    assert.equal(starts(),n)
    return v
  }
  const run=async(v,status=200)=>{
    const n=starts()
    await press('#pn-consent','Space')
    const j=await post('#pn-start',url+'start',status)
    assert.equal(starts(),n+1)
    assert.deepEqual(latest(url+'start'),{input,preview_id:v.preview_id,confirmed:true})
    return j
  }
  const release=async()=>{assert.equal(typeof resume,'function');resume();resume=null}
  let current=await plan()
  await shot('neb-prepare')
  const [rev]=await Promise.all([response(url+'revoke',{preview_id:current.preview_id}),press('#pn-back')])
  assert.equal(rev.status(),200)
  if(real) assert.equal((await api('start',{input,preview_id:current.preview_id,confirmed:true})).status(),409)
  await preview()

  if(!real) {
    mode='late'
    const late=key(serial+1),sent=paused()
    await press('#ps-neb-open')
    await sent
    await press('#pn-back')
    await preview()
    mode='expire'
    current=await plan()
    const cancelled=response(url+'revoke',{preview_id:late})
    await release()
    await cancelled
    assert.ok(await el('#pn-consent').isVisible())
    await seen('#pn-error')
    assert.match(await text('#pn-error'),/过期/)
    assert.equal(starts(),0)

    mode='busy'
    await run(await plan('#pn-retry'),409)
    await seen('#pn-error')
    assert.match(await text('#pn-error'),/已有任务/)
    mode='failed'
    await run(await plan('#pn-retry'))
    await seen('#pn-error')
    assert.match(await text('#pn-error'),/终点 B/)
    await absent('#pn-save')
    mode='cancel'
    const j=await run(await plan('#pn-retry'))
    await response(url+'status',{task_id:j.task_id})
    await press('#pn-cancel')
    await seen('#pn-error')
    assert.deepEqual(latest(url+'cancel'),{task_id:j.task_id})
    assert.match(await text('#pn-error'),/取消/)
    await absent('#pn-share')

    mode='late-start'
    await plan('#pn-retry')
    await press('#pn-consent','Space')
    const sending=paused()
    await press('#pn-start')
    await sending
    await press('#pn-cancel')
    const lateTask=response(url+'cancel',{task_id:task})
    await release()
    await lateTask
    await seen('#pn-error')
    mode='limit'
    await run(await plan('#pn-retry'))
    await seen('#pn-frame')
    assert.match(await text('#ps-neb'),/未收敛/)
    assert.doesNotMatch(await text('#ps-neb'),/→ B · 势垒候选/)
    mode='late-review'
    const waiting=paused()
    await press('#pn-review')
    await waiting
    await press('#pn-back')
    const delayed=response(url+'revoke',{preview_id:key(serial+1)})
    await release()
    await delayed
    await absent('#pn-frame,#pn-share')
    await preview()
    console.log('PASS',type,'synthetic UI only: expiry, stale reply, busy, endpoint failure, cancel during start and iteration, unconverged result')
    mode='ready'
  }
  current=await plan()
  const job=await run(current)
  await page.waitForSelector('#pn-frame,#pn-error',{timeout:real?640000:12000})
  assert.equal(await page.locator('#pn-error').count(),0,await text('#ps-neb'))
  const q={task_id:job.task_id,input}
  assert.deepEqual(latest(url+'review'),q)
  const data=await post('#pn-review',url+'review'),r=data.result
  await seen('#pn-frame')
  assert.equal(r.converged,true)
  assert.equal(r.frames.length,7)
  assert.equal(await page.inputValue('#pn-frame'),String(r.peak_index))
  assert.equal(await page.locator('.pn-plot polyline').count(),2)
  assert.ok(await el('#pn-save').isDisabled())
  assert.match(await text('#ps-neb'),/A → B · 势垒候选/)
  assert.match(await text('#ps-neb'),/B → A · 势垒候选/)
  const aligned=await page.locator('.pn-plot').evaluate(svg=>Array.from(svg.querySelectorAll('[data-pn-slot]'),slot=>{
    const hit=slot.getBoundingClientRect()
    const b=document.querySelector('[data-pn-frame="'+slot.dataset.pnSlot+'"]').getBoundingClientRect()
    return Math.abs(hit.x+hit.width/2-b.x-b.width/2)
  }))
  assert.ok(aligned.every(x=>x<1),JSON.stringify(aligned))
  await shot('neb-result')
  await page.locator('[data-pn-slot="2"]').click()
  assert.equal(await page.inputValue('#pn-frame'),'2')
  await press('#pn-frame','ArrowRight')
  assert.equal(await page.inputValue('#pn-frame'),'3')
  await press('#pn-coords-title')
  await page.selectOption('#pn-source','initial')
  assert.match(await text('#pn-coords-title'),/第 3 帧.*初始/)
  assert.ok((await text('#pn-values')).includes(String(r.initial[2].energy_eh)))
  assert.ok((await text('#pn-coords')).includes(String(r.initial[2].atoms[0].z)))
  await press('#ps-neb canvas','ArrowLeft')
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await resize(320)
  await press('[data-pn-frame="7"]')
  assert.equal(await page.inputValue('#pn-frame'),'7')
  await page.selectOption('#pn-source','frames')
  assert.match(await text('#pn-coords-title'),/末轮/)
  assert.match(await text('#pn-values'),/最大带力\s*—/)
  await el('#ps-neb h3').evaluate(h=>h.scrollIntoView({block:'start'}))
  await shot('neb-320')
  await el('#pn-share').scrollIntoViewIfNeeded()
  await shot('neb-320-values')
  let receipt=data
  if(!real) {
    mode='stale'
    await press('#pn-share','Space')
    await post('#pn-save',url+'download',409)
    await seen('#pn-error')
    await absent('#pn-frame,#pn-share')
    mode='ready'
    receipt=await post('#pn-retry',url+'review')
    await seen('#pn-share')
    assert.ok(!await el('#pn-share').isChecked())
  }
  await press('#pn-share','Space')
  const [download,res]=await Promise.all([page.waitForEvent('download'),response(url+'download'),press('#pn-save')])
  assert.equal(res.status(),200)
  const permission={...q,preview_id:receipt.preview_id,confirmed:true}
  assert.deepEqual(latest(url+'download'),permission)
  assert.equal(download.suggestedFilename(),'MolWeave-path-neb.zip')
  const out=path.join(work,type+'-neb.zip')
  await download.saveAs(out)
  execFileSync(python,['-B','-c',readZip,out,real?'tblite':'fixture'],{env,input:JSON.stringify(r),stdio:['pipe','inherit','inherit']})
  assert.ok(await el('#pn-save').isDisabled())
  if(real) {
    assert.equal((await api('download',permission)).status(),409)
    console.log('PASS',type,'real tblite 7 images',JSON.stringify({steps:r.steps,evaluations:r.evaluations,peak:r.peak_index,
      forward:r.forward_kj_mol,reverse:r.reverse_kj_mol,max:r.max_force_ev_angstrom}))
  } else console.log('PASS',type,'synthetic chart, keyboard, dark 320px, ZIP UI readback only')
  const check=await post('#pn-review',url+'review')
  await seen('#pn-share')
  assert.ok(!await el('#pn-share').isChecked())
  await Promise.all([response(url+'revoke',{preview_id:check.preview_id}),page.keyboard.press('Escape')])
  await seen(act('pathSeed')+':focus')
  await absent('#ps-neb')
  if(real) {
    // Independently paste a slightly displaced B. Geometry checks may pass,
    // but the real endpoint gradient must stop before any band is published.
    await press(act('pathSeed'))
    for(const k of ['a','b']) {
      const xyz=seed[k].atoms.map((a,i)=>[a.element,a.x+(k==='b'&&i===4 ? .03 : 0),a.y,a.z].join(' '))
      await page.fill('#ps-'+k+' textarea',[seed.atoms_count,'PRIVATE-TEST',...xyz,''].join('\n'))
    }
    await post('#ps-inspect',seedUrl+'inspect')
    await page.selectOption('#ps-method','arc')
    await press('#ps-pick')
    for(const i of seed.atoms) await press(`#ps-ids [data-ps-atom="${i}"]`)
    await page.selectOption('#ps-images','5')
    await press('#ps-map','Space')
    await press('#ps-state','Space')
    const altered=await preview()
    assert.equal(altered.images,5)
    const next=await post('#ps-neb-open',url+'prepare')
    assert.ok(next.runnable)
    await press('#pn-consent','Space')
    await post('#pn-start',url+'start')
    await seen('#pn-error')
    assert.match(await text('#pn-error'),/终点 B.*松弛/)
    assert.doesNotMatch(await text('#ps-neb'),/PRIVATE-TEST/)
    await absent('#pn-frame,#pn-share')
    await shot('neb-endpoint-rejected')
    await press('#pn-back')
    assert.equal(await page.inputValue('#ps-images'),'5')
    console.log('PASS',type,'real 5-image pasted XYZ, displaced endpoint B refused, no result or download')
  }
  assert.ok(writes.every(w=>w.path.startsWith(url)||w.path.startsWith(seedUrl)))
  return {review:q,download:permission}
}
module.exports.fixtureBudget=fixtureBudget
module.exports.fixture=fixture
module.exports.makeFixture=makeFixture
module.exports.readZip=readZip
