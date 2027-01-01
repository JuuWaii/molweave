// Only MW_WEB_XTB_PYTHON opts into real tblite. The synthetic results below
// test interaction and rejection paths and never enter the application.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const reveal=require('./file-tools.cjs')
const neb=require('./path-neb.cjs')
const route='/api/path-curvature/',parent='/api/path-neb/',geometry='/api/path-seed/'
const demo='合成交互夹具 · 非真实计算'
const key=n=>String(n).padStart(32,'0')
function fixture(r) {
  const f=r.frames[r.peak_index-1],atoms=f.atoms,n=atoms.length
  const config={...r.config,peak_index:r.peak_index,neb_input_sha256:r.input_sha256,
    neb_log_sha256:r.log_sha256,steps_angstrom:[.005,.01],displacement_angstrom:.05,
    max_evaluations:12*n+3,timeout_s:300,significant_cm1:100,min_separation_cm1:5,min_overlap:.95,
    min_tangent_overlap:.5,force_limit_ev_angstrom:.002,center_energy_tolerance_eh:1e-9,energy_margin_eh:1e-8}
  const modes=Array.from({length:3*n-6},(_,j)=>{
    const vector=atoms.map((a,i)=>[0,0,i===j%n?1:0])
    const x=j===0?-200:105*j+10
    return {index:j+1,frequency_cm1:x,coarse_cm1:x+1,overlap:.999,tangent_overlap:j===0 ? .9 : .1,
      tangent_angle_deg:Math.acos(j===0 ? .9 : .1)*180/Math.PI,stable:true,vector,coarse_vector:vector}
  })
  const gradient=atoms.map(()=>[0,0,0])
  const sides=[-1,1].map(sign=>{
    const change=-(2+sign)*.0001
    return {sign,energy_eh:f.energy_eh+change,delta_kj_mol:change*(4.3597447222060e-18*6.02214076e23/1000),
      true_max_ev_angstrom:.01,gradient_eh_bohr:gradient,outward_slope_eh_angstrom:-.01,
      atoms:atoms.map((a,i)=>({...a,z:a.z+sign*.05*modes[0].vector[i][2]}))}
  })
  return {atoms,modes,config,sides,mode_index:1,evaluations:config.max_evaluations,candidate:true,
    reasons:[],limits:[demo],verdict:'一阶鞍点候选',energy_eh:f.energy_eh,true_max_ev_angstrom:.001,
    gradient_eh_bohr:gradient,negative_counts:[1,1],significant_counts:[1,1],asymmetry:[.001,.002],
    masses_amu:atoms.map(()=>1),dihedral_deg:f.dihedral_deg,neb_energy_eh:f.energy_eh,
    neb_true_max_ev_angstrom:f.true_max_ev_angstrom,neb_band_max_ev_angstrom:r.max_force_ev_angstrom,
    input_sha256:'3'.repeat(64),log_sha256:'4'.repeat(64),probe_input_sha256:'5'.repeat(64),probe_log_sha256:'6'.repeat(64)}
}
function weak(r) {
  return {...r,candidate:false,reasons:['小虚频，未执行两侧位移。'],verdict:'证据不足',
    mode_index:null,sides:[],evaluations:r.evaluations-2,significant_counts:[0,0],
    probe_input_sha256:null,probe_log_sha256:null,
    modes:r.modes.map((m,i)=>i?m:{...m,stable:false,frequency_cm1:-8,coarse_cm1:-7})}
}

function synthetic(page,seed,python,env) {
  let serial=0,handoff,release
  const band=neb.fixture(seed),peak=fixture(band)
  const test={mode:'ready',pause:()=>new Promise(resolve=>{handoff=resolve}),resume:()=>release()}
  const handle=async req=>{
    const body=req.request().postDataJSON(),url=req.request().url()
    const action=url.split('/').pop(),child=url.includes(route),mode=child?test.mode:'parent'
    const answer=(json,status=200)=>req.fulfill({json,status})
    const permit=()=>({preview_id:key(++serial),expires_in:mode==='expire'?1:600})
    const job=(status,message=demo)=>({task_id:body.task_id||key(++serial),status,message,
      progress:child?{phase:'fine',evaluations:4}:{phase:'audit',evaluations:17,step:2,max_force_ev_angstrom:.001}})
    if(action==='revoke') return answer({revoked:true})
    if(action==='prepare') {
      if(mode==='absent') return answer({runnable:false,reason:'原引擎已不可用。',config:peak.config,preview_id:null,expires_in:0})
      return answer({...permit(),runnable:true,config:child?peak.config:band.config,budget:child?undefined:neb.fixtureBudget(seed),reason:''})
    }
    if(action==='start') {
      if(mode==='busy') return answer({error:'本机已有任务。'},409)
      const current=job(child?'running':'succeeded')
      if(mode==='starting') await new Promise(resolve=>{release=resolve;handoff(current.task_id)})
      return answer(current)
    }
    if(action==='cancel') return answer(job('canceled','已取消本次合成任务。'))
    if(action==='status') {
      if(mode==='failed') return answer(job('failed','峰顶梯度与原路径不符。'))
      return answer(job(mode==='cancel'?'running':'succeeded'))
    }
    const result=child?(mode==='weak'?weak(peak):peak):band
    if(action==='review') {
      const data={...permit(),result}
      if(mode==='late') await new Promise(resolve=>{release=resolve;handoff(data.preview_id)})
      return answer(data)
    }
    if(action==='download') {
      if(mode==='stale') return answer({error:'原件已过期，请重新核对。'},409)
      const zip=execFileSync(python,['-B','-c',neb.makeFixture],{env,input:JSON.stringify(result)})
      return req.fulfill({contentType:'application/zip',headers:{
        'Content-Disposition':'attachment; filename="MolWeave-path-'+(child?'curvature':'neb')+'.zip"'},body:zip})
    }
    throw Error('Unexpected request '+action)
  }
  return Promise.all([page.route('**/api/path-curvature/*',handle),page.route('**/api/path-neb/*',handle)]).then(()=>test)
}

module.exports=async ({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})=>{
  const real=Boolean(env.MW_WEB_XTB_PYTHON)
  const press=(s,key='Enter')=>el(s).press(key)
  const check=s=>press(s,'Space')
  const seen=s=>page.waitForSelector(s)
  const text=s=>el(s).textContent()
  const missing=async s=>assert.equal(await page.locator(s).count(),0,s)
  const starts=()=>writes.filter(w=>w.path===route+'start').length
  const response=(p,id)=>page.waitForResponse(r=>r.url().endsWith(p)&&r.request().method()==='POST'&&
    (!id||r.request().postDataJSON().preview_id===id))
  const post=async(s,p,expected=200)=>{
    const [res]=await Promise.all([response(p),press(s)])
    const data=await res.json()
    assert.equal(res.status(),expected,p+' '+data.error)
    return data
  }
  const direct=async(action,data,status)=>{
    const reply=await page.request.post(base+route+action,{headers:{Origin:base,'X-MolWeave-Token':boot.token},data,maxRedirects:0})
    assert.equal(reply.status(),status,action)
  }
  await reveal(page,act('pathSeed'))
  await press(act('pathSeed'))
  await post('#ps-example',geometry+'inspect')
  await check('#ps-map')
  await check('#ps-state')
  const seed=await post('#ps-preview',geometry+'preview'),input=latest(geometry+'preview')
  assert.ok(seed.ready&&seed.images===7&&seed.direction==='positive')
  assert.deepEqual(seed.atoms,[4,1,3,5])
  await seen('#ps-neb-open')
  if(reopen) {
    if(real) {
      await direct('prepare',reopen.source,409)
      await direct('review',reopen.review,409)
      await direct('download',reopen.download,409)
    }
    const off=await post('#ps-neb-open',parent+'prepare')
    assert.equal(off.runnable,false)
    assert.equal(off.preview_id,null)
    await seen('#pn-back')
    await missing('#pn-start,#pn-curvature,#pcr-share')
    assert.equal(starts(),0)
    console.log('PASS',type,'restart without engine, no implicit calculation',real?'old task and ticket rejected':'geometry only')
    return
  }
  const test=real?null:await synthetic(page,seed,python,env)
  const initial=await post('#ps-neb-open',parent+'prepare')
  assert.ok(initial.runnable,initial.reason)
  await check('#pn-consent')
  const nebJob=await post('#pn-start',parent+'start')
  await page.waitForSelector('#pn-frame,#pn-error',{timeout:real?640000:12000})
  assert.equal(await page.locator('#pn-curvature').count(),1,await text('#ps-neb'))
  const source={input,neb_task_id:nebJob.task_id}
  assert.equal(starts(),0)
  await shot('peak-entry')
  const offer=async(s='#pn-curvature')=>{
    const before=starts(),v=await post(s,route+'prepare')
    assert.deepEqual(latest(route+'prepare'),source)
    assert.ok(v.runnable,v.reason)
    await seen('#pcr-consent')
    assert.equal(starts(),before)
    assert.ok(!await el('#pcr-consent').isChecked())
    assert.ok(await el('#pcr-start').isDisabled())
    assert.match(await text('#ps-neb'),/线程.*梯度.*秒/)
    await missing('#pcr-share,#pn-share')
    return v
  }
  const begin=async(v,code=200)=>{
    await check('#pcr-consent')
    const before=starts()
    const [res]=await Promise.all([response(route+'start',v.preview_id),real?press('#pcr-start'):
      el('#pcr-start').evaluate(b=>{b.click();b.click()})])
    assert.equal(res.status(),code)
    assert.equal(starts(),before+1)
    assert.deepEqual(latest(route+'start'),{...source,confirmed:true,preview_id:v.preview_id})
    return res.json()
  }
  const back=async()=>{
    await post('#pcr-back',parent+'review')
    await seen('#pn-curvature')
    assert.ok(!await el('#pn-share').isChecked())
    assert.ok(await el('#pn-save').isDisabled())
  }
  const v=await offer()
  await shot('peak-prepare')
  const [revoked]=await Promise.all([response(route+'revoke',v.preview_id),back()])
  assert.equal(revoked.status(),200)
  if(real) {
    await direct('start',{...source,preview_id:v.preview_id,confirmed:true},409)
    await direct('prepare',{...source,energy_eh:0},422)
    await direct('prepare',{...source,neb_task_id:key(0)},409)
    await direct('prepare',{...source,input:{...input,images:5}},409)
  } else {
    test.mode='absent'
    await post('#pn-curvature',route+'prepare')
    await seen('#pcr-back')
    await missing('#pcr-start')
    assert.match(await text('#ps-neb'),/原引擎/)
    await back()
    test.mode='expire'
    await offer()
    await seen('#pcr-error')
    assert.match(await text('#pcr-error'),/过期/)
    assert.equal(starts(),0)
    const again=()=>offer('#pcr-retry')
    test.mode='busy'
    await begin(await again(),409)
    await seen('#pcr-error')
    assert.match(await text('#pcr-error'),/已有任务/)
    test.mode='cancel'
    await begin(await again())
    await seen('#pcr-progress')
    await post('#pcr-cancel',route+'cancel')
    await seen('#pcr-error')
    assert.match(await text('#pcr-error'),/取消/)
    await missing('#pcr-share,#pcr-mode')
    test.mode='starting'
    await again()
    await check('#pcr-consent')
    const waitStart=test.pause()
    await press('#pcr-start')
    const task=await waitStart
    await press('#pcr-cancel')
    const stop=page.waitForResponse(r=>r.url().endsWith(route+'cancel')&&r.request().postDataJSON().task_id===task)
    test.resume()
    assert.equal((await stop).status(),200)
    await seen('#pcr-error')
    await missing('#pcr-mode,#pcr-save')
    test.mode='failed'
    await begin(await again())
    await seen('#pcr-error')
    assert.match(await text('#pcr-error'),/梯度/)
    await missing('#pcr-save')
    test.mode='weak'
    await begin(await again())
    await seen('#pcr-mode')
    assert.match(await text('#ps-neb'),/小虚频/)
    assert.doesNotMatch(await text('#ps-neb h3'),/一阶鞍点候选/)
    assert.match(await text('#pcr-read'),/未计算两侧能量/)
    await shot('peak-rejected')
    test.mode='late'
    const delayed=test.pause()
    await press('#pcr-review')
    const token=await delayed
    await back()
    const revokedLate=response(route+'revoke',token)
    test.resume()
    await revokedLate
    await missing('#pcr-read,#pcr-share')
    test.mode='ready'
    console.log('PASS',type,'synthetic only: absent engine, expired, busy, cancel during start and run, failed, weak mode, late review discarded')
  }
  const grant=await offer()
  const j=await begin(grant)
  const review={...source,task_id:j.task_id}
  await page.waitForSelector('#pcr-mode,#pcr-error',{timeout:real?330000:12000})
  assert.equal(await page.locator('#pcr-error').count(),0,await text('#ps-neb'))
  assert.deepEqual(latest(route+'review'),review)
  if(real) await direct('start',{...source,preview_id:grant.preview_id,confirmed:true},409)
  const first=await post('#pcr-review',route+'review'),r=first.result
  await seen('#pcr-mode')
  assert.ok(r.candidate,JSON.stringify(r.reasons))
  assert.deepEqual(r.negative_counts,[1,1])
  assert.deepEqual(r.significant_counts,[1,1])
  assert.equal(r.modes.length,3*seed.atoms_count-6)
  assert.equal(await page.locator('#pcr-mode option').count(),r.modes.length)
  assert.ok(r.sides.every(s=>s.delta_kj_mol<0&&s.outward_slope_eh_angstrom<0))
  assert.match(await text('#ps-neb h3'),/一阶鞍点候选/)
  assert.ok(await el('#pcr-save').isDisabled())
  await shot('peak-modes')
  await press('#pcr-coords-title')
  for(const s of r.sides) {
    await press('[data-pcr-sign="'+s.sign+'"]')
    assert.match(await text('#pcr-read'),/Δx、Δy、Δz/)
    assert.ok((await text('#pcr-coords')).includes(String(s.atoms[0].z)))
    assert.ok((await text('#pcr-read')).includes(s.delta_kj_mol.toFixed(5)))
  }
  await press('#ps-neb canvas','ArrowRight')
  await press('#pcr-all')
  await press('[data-pcr-mode="2"]')
  await seen('#pcr-mode:focus')
  assert.equal(await page.inputValue('#pcr-mode'),'2')
  assert.match(await text('#pcr-read'),/仅示意/)
  await press('[data-pcr-sign="-1"]')
  assert.match(await text('#pcr-coords-title'),/负向示意/)
  assert.doesNotMatch(await text('#pcr-read'),/kJ\/mol/)
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await resize(320)
  await page.selectOption('#pcr-mode','1')
  await press('[data-pcr-sign="1"]')
  await el('#pcr-mode').evaluate(h=>h.scrollIntoView({block:'start'}))
  await shot('peak-320')
  await press('#pcr-all')
  await press('#pcr-coords-title')
  await press('#ps-neb details:last-of-type summary')
  assert.ok((await text('#ps-neb')).includes(r.probe_log_sha256))
  await el('#pcr-share').scrollIntoViewIfNeeded()
  await shot('peak-320-download')
  let receipt=first
  if(!real) {
    test.mode='stale'
    await check('#pcr-share')
    await post('#pcr-save',route+'download',409)
    await seen('#pcr-error')
    await missing('#pcr-share,#pcr-mode')
    test.mode='ready'
    receipt=await post('#pcr-retry',route+'review')
    await seen('#pcr-share')
    assert.ok(!await el('#pcr-share').isChecked())
  }
  if(real) {
    // A failed attempt consumes its grant too. Recheck before each interaction.
    await direct('download',{...review,preview_id:first.preview_id,confirmed:false},403)
    const invalid=await post('#pcr-review',route+'review')
    await seen('#pcr-share')
    await direct('download',{...review,preview_id:invalid.preview_id,confirmed:true,task_id:source.neb_task_id},409)
    receipt=await post('#pcr-review',route+'review')
    await seen('#pcr-share')
  }
  const download={...review,preview_id:receipt.preview_id,confirmed:true}
  const save=async(prefix,p,name,result)=>{
    await check('#'+prefix+'-share')
    const [file,res]=await Promise.all([page.waitForEvent('download'),response(p+'download'),press('#'+prefix+'-save')])
    assert.equal(res.status(),200)
    assert.equal(file.suggestedFilename(),'MolWeave-path-'+name+'.zip')
    const out=path.join(work,type+'-'+name+'.zip')
    await file.saveAs(out)
    const script=real&&p===route?readPeak:neb.readZip
    execFileSync(python,['-B','-c',script,out,real?'tblite':'fixture'],{env,input:JSON.stringify(result),stdio:['pipe','inherit','inherit']})
    assert.ok(await el('#'+prefix+'-save').isDisabled())
  }
  await save('pcr',route,'curvature',r)
  assert.deepEqual(latest(route+'download'),download)
  if(real) await direct('download',download,409)
  await back()
  const checked=await post('#pn-review',parent+'review')
  await seen('#pn-share')
  assert.equal(checked.result.log_sha256,r.config.neb_log_sha256)
  await save('pn',parent,'neb',checked.result)
  const count=starts()
  const opened=await post('#pn-reopen',route+'review')
  await seen('#pcr-share')
  assert.deepEqual(opened.result,r)
  assert.equal(starts(),count)
  assert.ok(!await el('#pcr-share').isChecked())
  await Promise.all([response(route+'revoke',opened.preview_id),page.keyboard.press('Escape')])
  await seen(act('pathSeed')+':focus')
  await missing('#ps-neb')
  assert.ok(writes.every(w=>[parent,route,geometry].some(p=>w.path.startsWith(p))))
  console.log('PASS',type,real?'real tblite CI-NEB and curvature':'synthetic responses only', 'keyboard, dark 320px, two independent ZIP downloads and re-review')
  return {source,review,download:{...download,preview_id:opened.preview_id}}
}
module.exports.synthetic=synthetic
module.exports.fixture=fixture
module.exports.weak=weak

const readPeak=String.raw`
import csv, io, json, sys, zipfile
from hashlib import sha256
result=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    files=z.namelist()
    sums={name:h for h,name in (line.split('  ',1) for line in z.read('SHA256SUMS').decode().splitlines())}
    assert sums=={name:sha256(z.read(name)).hexdigest() for name in files if name!='SHA256SUMS'}
    doc=json.loads(z.read('review.json'))
    assert doc['result']==result and doc['schema']=='molweave.path-curvature/1'
    assert doc['neb']['frames'][result['config']['peak_index']-1]['atoms']==result['atoms']
    for name,k in [('job.json','input'),('events.jsonl','log'),('probes.json','probe_input'),('probes.jsonl','probe_log')]:
        assert sums[name]==result[k+'_sha256']
    assert sums['neb/events.jsonl']==result['config']['neb_log_sha256']
    assert sums['neb/job.json']==result['config']['neb_input_sha256']
    assert len(json.loads(z.read('hessian.json'))['stencils'])==2
    html=z.read('report.html').decode().lower()
    assert '<script' not in html and 'kj/mol' in html and '一阶鞍点候选' in html
    def rows(name):
        return list(csv.DictReader(io.StringIO(z.read(name).decode('utf-8-sig'))))
    modes=rows('modes.csv')
    assert len(modes)==len(result['modes'])
    for m,x in zip(modes,result['modes']):
        assert all(float(m[k])==x[k] for k in ['index','frequency_cm1','coarse_cm1','overlap','tangent_overlap'])
    energies=rows('energies.csv')
    assert [int(e['sign']) for e in energies]==[-1,0,1]
    xyz=z.read('sides.xyz').decode().splitlines()
    n=len(result['atoms'])
    assert len(xyz)==3*(n+2)
    for i,frame in enumerate([result['sides'][0], result,result['sides'][1]]):
        assert float(energies[i]['energy_eh'])==frame['energy_eh']
        assert float(energies[i]['delta_kj_mol'])==frame.get('delta_kj_mol',0)
        for j,a in enumerate(frame['atoms']):
            atom,*coords=xyz[i*(n+2)+j+2].split()
            assert atom==a['element'] and len(coords)==3
            assert max(abs(float(v)-a[k]) for v,k in zip(coords,'xyz'))<1.e-7
    print('Read back tblite curvature ZIP, all digests, raw Hessians, CSV, signed XYZ and HTML',len(files),'members')
`
