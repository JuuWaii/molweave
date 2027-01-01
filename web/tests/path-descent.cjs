// Geometry always uses the local server. With MW_WEB_XTB_PYTHON, all three
// jobs and the downloaded reports are real. Otherwise only the UI is tested
// for those stages, with visibly synthetic results and a synthetic ZIP.
const assert=require('node:assert/strict')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const reveal=require('./file-tools.cjs')
const neb=require('./path-neb.cjs')
const peak=require('./path-curvature.cjs')
const geometry='/api/path-seed/',band='/api/path-neb/',parent='/api/path-curvature/'
const fake='合成交互夹具 · 非真实计算'
const token=n=>String(n).padStart(32,'x')

async function prepareSides({page,el,latest,writes,act,type,python,env,reopen,boot,base},cold=route) {
  const real=!!env.MW_WEB_XTB_PYTHON
  const press=(s,key='Enter')=>el(s).press(key)
  const check=s=>press(s,'Space')
  const seen=s=>page.waitForSelector(s)
  const absent=async s=>assert.equal(await page.locator(s).count(),0,s)
  const text=s=>el(s).textContent()
  const starts=()=>writes.filter(w=>w.path.endsWith('/start')).length
  const response=(url,id)=>page.waitForResponse(r=>r.url().endsWith(url)&&r.request().method()==='POST'&&
    (!id||r.request().postDataJSON().preview_id===id))
  const post=async(s,url,expected=200)=>{
    const [r]=await Promise.all([response(url),press(s)])
    const v=await r.json()
    assert.equal(r.status(),expected,url+' '+(v.error||''))
    return v
  }
  const direct=async (url,data,status)=>{
    const r=await page.request.post(base+url,{headers:{Origin:base,'X-MolWeave-Token':boot.token},data,maxRedirects:0})
    assert.equal(r.status(),status,url)
  }
  await reveal(page,act('pathSeed'))
  await press(act('pathSeed'))
  const endpoints=await post('#ps-example',geometry+'inspect')
  const reverse=type==='webkit'&&!reopen
  if(reverse) {
    const xyz=({atoms})=>[atoms.length,'',...atoms.map(a=>[a.element,a.x,a.y,a.z].join(' ')),''].join('\n')
    await press('#ps-back')
    await el('#ps-a textarea').fill(xyz(endpoints.b))
    await el('#ps-b textarea').fill(xyz(endpoints.a))
    const swapped=await post('#ps-inspect',geometry+'inspect')
    assert.deepEqual(swapped.a.atoms,endpoints.b.atoms)
    assert.deepEqual(swapped.b.atoms,endpoints.a.atoms)
    await page.selectOption('#ps-method','arc')
    await page.selectOption('#ps-direction','negative')
    await press('#ps-pick')
    for(const i of [4,1,3,5]) await press('#ps-ids [data-ps-atom="'+i+'"]')
  }
  await check('#ps-map')
  await check('#ps-state')
  const seed=await post('#ps-preview',geometry+'preview')
  const input=latest(geometry+'preview')
  assert.ok(seed.ready&&seed.images===7&&seed.direction===(reverse?'negative':'positive'))
  assert.deepEqual(seed.atoms,[4,1,3,5])
  await seen('#ps-neb-open')
  if(reopen) {
    if(real) {
      await direct(cold+'prepare',reopen.source,409)
      await direct(cold+'review',reopen.review,409)
      await direct(cold+'download',reopen.download,409)
    }
    const off=await post('#ps-neb-open',band+'prepare')
    assert.equal(off.runnable,false)
    await seen('#ps-neb .ps-band')
    await absent('#pn-start,#pcr-descent,#pd-start,#pd-save,#pd-minima,#pm-start,#pm-save')
    assert.equal(starts(),0)
    console.log('PASS',type,'restarted without engine',real?cold+' source, review and download rejected':'geometry only')
    return
  }
  const previous=real?null:await peak.synthetic(page,seed,python,env)
  const plan=await post('#ps-neb-open',band+'prepare')
  assert.ok(plan.runnable,plan.reason)
  await check('#pn-consent')
  const first=await post('#pn-start',band+'start')
  await page.waitForSelector('#pn-frame,#pn-error',{timeout:real?640000:12000})
  assert.equal(await page.locator('#pn-curvature').count(),1,await text('#ps-neb'))
  const c=await post('#pn-curvature',parent+'prepare')
  assert.ok(c.runnable,c.reason)
  await check('#pcr-consent')
  const second=await post('#pcr-start',parent+'start')
  await page.waitForSelector('#pcr-mode,#pcr-error',{timeout:real?330000:12000})
  await absent('#pcr-error')
  assert.equal(starts(),2)
  const source={input,neb_task_id:first.task_id,curvature_task_id:second.task_id}
  const test=real?null:await synthetic(page,seed,python,env)
  const ready=async(selector='#pcr-descent')=>{
    const count=starts()
    const plan=await post(selector,route+'prepare')
    assert.ok(plan.runnable,plan.reason)
    assert.deepEqual(latest(route+'prepare'),source)
    await seen('#pd-consent')
    await absent('#pcr-share,#pn-share')
    assert.ok(!await el('#pd-consent').isChecked()&&await el('#pd-start').isDisabled())
    assert.match(await text('#ps-neb'),/L-BFGS.*松弛/)
    assert.equal(starts(),count)
    return plan
  }
  const back=async()=>{
    await post('#pd-back',parent+'review')
    await seen('#pcr-descent')
    assert.ok(!await el('#pcr-share').isChecked()&&await el('#pcr-save').isDisabled())
  }
  const begin=async(offer,status=200)=>{
    await check('#pd-consent')
    const count=starts()
    const [res]=await Promise.all([response(route+'start',offer.preview_id),real?press('#pd-start'):
      el('#pd-start').evaluate(b=>{b.click();b.click()})])
    assert.equal(res.status(),status)
    assert.equal(starts(),count+1)
    assert.deepEqual(latest(route+'start'),{...source,confirmed:true,preview_id:offer.preview_id})
    return res.json()
  }
  return {real,press,check,seen,absent,text,starts,response,post,direct,seed,reverse,input,
    previous,first,source,test,ready,back,begin}
}

module.exports=async ctx=>{
  const {page,el,shot,resize,latest,writes,type,work,python,env}=ctx
  const setup=await prepareSides(ctx)
  if(!setup) return
  const {real,press,check,seen,absent,text,starts,response,post,direct,seed,reverse,input,
    previous,first,source,test,ready,back,begin}=setup
  if(!real) {
    previous.mode='weak'
    await post('#pcr-review',parent+'review')
    await seen('#pcr-share')
    await absent('#pcr-descent')
    assert.match(await text('#ps-neb'),/暂不能松弛.*仍可下载/)
    previous.mode='ready'
    await post('#pcr-review',parent+'review')
  }
  await seen('#pcr-descent')
  const revoked=await ready()
  await shot('descent-plan')
  const [notice]=await Promise.all([response(route+'revoke',revoked.preview_id),back()])
  assert.equal(notice.status(),200)
  if(real) {
    await direct(route+'start',{...source,preview_id:revoked.preview_id,confirmed:true},409)
    await direct(route+'prepare',{...source,sign:-1},422)
    await direct(route+'prepare',{...source,curvature_task_id:first.task_id},409)
    await direct(route+'prepare',{...source,input:{...input,images:5}},409)
    const off=await ready()
    await direct(route+'start',{...source,preview_id:off.preview_id,confirmed:false},403)
    await back()
  } else {
    test.mode='absent'
    await post('#pcr-descent',route+'prepare')
    await seen('#pd-back')
    await absent('#pd-consent,#pd-start')
    assert.match(await text('#ps-neb'),/引擎不可用/)
    await back()
    test.mode='expire'
    await ready()
    await seen('#pd-error')
    assert.match(await text('#pd-error'),/过期/)
    await absent('#pd-start')
    assert.equal(starts(),2)
    const again=()=>ready('#pd-retry')
    for(const [mode,status,reason] of [['busy',409,/已有任务/],['cancel',200,/取消/],['failed',200,/梯度/]]) {
      test.mode=mode
      const t=await begin(await again(),status)
      if(mode==='cancel') {
        await seen('#pd-progress')
        await post('#pd-cancel',route+'cancel')
        assert.deepEqual(latest(route+'cancel'),{task_id:t.task_id})
      }
      await seen('#pd-error')
      assert.match(await text('#pd-error'),reason)
      await absent('#pd-save,#pd-frame')
    }
    test.mode='starting'
    const awaiting=await again()
    await check('#pd-consent')
    const pending=test.pause()
    await press('#pd-start')
    const delayedTask=await pending
    assert.equal(latest(route+'start').preview_id,awaiting.preview_id)
    await press('#pd-cancel')
    const stop=page.waitForResponse(r=>r.url().endsWith(route+'cancel')&&r.request().postDataJSON().task_id===delayedTask)
    test.resume()
    assert.equal((await stop).status(),200)
    await seen('#pd-error')
    await absent('#pd-frame,#pd-share')
    test.mode='ambiguous'
    const ambiguous=await begin(await again())
    await seen('#pd-frame')
    assert.match(await text('#ps-neb h3'),/未确定唯一对应/)
    assert.match(await text('#ps-neb .warning'),/两个落点过近/)
    assert.equal(latest(route+'review').task_id,ambiguous.task_id)
    await shot('descent-ambiguous')
    test.mode='late'
    const delayed=test.pause()
    await press('#pd-review')
    const old=await delayed
    await back()
    const dropped=response(route+'revoke',old)
    test.resume()
    assert.equal((await dropped).status(),200)
    await absent('#pd-frame,#pd-save')
    test.mode='ready'
  }
  const offer=await ready()
  const resultPromise=page.waitForResponse(r=>r.url().endsWith(route+'review'),{timeout:real?640000:12000})
  const t=await begin(offer)
  await page.waitForSelector('#pd-frame,#pd-error',{timeout:real?640000:12000})
  assert.equal(await page.locator('#pd-error').count(),0,await text('#ps-neb'))
  const review={...source,task_id:t.task_id}
  assert.deepEqual(latest(route+'review'),review)
  const receipt=await (await resultPromise).json(),r=receipt.result
  assert.deepEqual(r.config,offer.config)
  assert.deepEqual(r.references.map(ref=>ref.atoms),[seed.frames[0].atoms,seed.frames.at(-1).atoms])
  if(reverse) console.log('PASS',type,'A/B swapped XYZ · negative arc')
  assert.ok(r.matched&&['AB','BA'].includes(r.assignment),JSON.stringify(r.reasons))
  assert.ok(r.sides.every(s=>s.converged&&s.steps>1))
  assert.ok(await el('#pd-save').isDisabled())
  assert.match(await text('#ps-neb'),/未做 IRC.*极小值/)
  assert.ok((await text('#ps-neb')).includes('负侧 → '+r.assignment[0]+'，正侧 → '+r.assignment[1]+'　符合'))
  assert.equal(await page.locator('.pd-pairs>div').count(),4)
  if(real) {
    await direct(route+'start',{...source,preview_id:offer.preview_id,confirmed:true},409)
    await direct(route+'download',{...review,preview_id:receipt.preview_id,confirmed:false},403)
  } else assert.ok((await text('#ps-neb')).includes(fake))
  const frame=async f=>{
    assert.ok((await text('#pd-read')).includes(f.energy_eh+' Eh'))
    assert.ok((await text('#pd-coords')).includes(String(f.atoms[0].x)))
    if(f.step!=null) {
      assert.equal(await page.inputValue('#pd-frame'),String(f.step))
      assert.match(await text('#pd-read'),/相对峰顶.*kJ\/mol.*试算/)
    }
  }
  await frame(r.sides[0].trajectory.at(-1))
  await press('#pd-probe')
  await frame(r.sides[0].trajectory[0])
  await press('#pd-frame','ArrowRight')
  await frame(r.sides[0].trajectory[1])
  await el('#pd-plot svg').click({position:{x:1,y:20}})
  await frame(r.sides[0].trajectory[0])
  await press('#pd-first')
  await frame(r.sides[0].trajectory[1])
  await press('#ps-neb canvas','ArrowLeft')
  await el('#ps-neb h3').evaluate(h=>h.scrollIntoView({block:'start'}))
  await shot('descent-steps')
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await resize(320)
  await press('[data-pd-side="1"]')
  await frame(r.sides[1].trajectory.at(-1))
  await press('#pd-first')
  await frame(r.sides[1].trajectory[1])
  await press('#pd-peak')
  assert.ok((await text('#pd-read')).includes(r.peak_energy_eh+' Eh'))
  for(const [i,id] of ['a','b'].entries()) {
    await press('#pd-'+id)
    await frame(r.references[i])
  }
  await press('#pd-last')
  await frame(r.sides[1].trajectory.at(-1))
  await el('#pd-title').evaluate(h=>h.scrollIntoView({block:'start'}))
  await shot('descent-320')
  await press('#pd-coords-title')
  await press('#ps-neb details:last-of-type summary')
  assert.ok((await text('#ps-neb')).includes(r.config.probe_log_sha256))
  await el('#pd-share').scrollIntoViewIfNeeded()
  await shot('descent-download-320')
  const n=starts()
  if(!real) {
    test.mode='stale'
    await check('#pd-share')
    await post('#pd-save',route+'download',409)
    await seen('#pd-error')
    await absent('#pd-save,#pd-frame')
    test.mode='ready'
    await post('#pd-retry',route+'review')
    await seen('#pd-frame')
  }
  await back()
  await seen('#pcr-reopen')
  await post('#pcr-back',band+'review')
  await seen('#pn-reopen')
  await post('#pn-reopen',parent+'review')
  await seen('#pcr-reopen')
  const fresh=await post('#pcr-reopen',route+'review')
  await seen('#pd-share')
  assert.notEqual(fresh.preview_id,receipt.preview_id)
  assert.deepEqual(fresh.result,r)
  assert.equal(starts(),n)
  assert.ok(await el('#pd-save').isDisabled()&&!await el('#pd-share').isChecked())
  await check('#pd-share')
  const [file,saved]=await Promise.all([page.waitForEvent('download'),response(route+'download',fresh.preview_id),press('#pd-save')])
  assert.equal(saved.status(),200)
  assert.equal(file.suggestedFilename(),'MolWeave-path-descent.zip')
  const out=path.join(work,type+'-descent.zip')
  await file.saveAs(out)
  const download={...review,preview_id:fresh.preview_id,confirmed:true}
  assert.deepEqual(latest(route+'download'),download)
  execFileSync(python,['-B','-c',real?readZip:neb.readZip,out,real?'tblite':'fixture'],
    {env,input:JSON.stringify(r),stdio:['pipe','inherit','inherit']})
  assert.ok(await el('#pd-save').isDisabled())
  if(real) await direct(route+'download',download,409)
  await back()
  const close=await ready()
  const [closed]=await Promise.all([response(route+'revoke',close.preview_id),page.keyboard.press('Escape')])
  assert.equal(closed.status(),200)
  await absent('#pd-start,#pd-save')
  if(real) await direct(route+'start',{...source,preview_id:close.preview_id,confirmed:true},409)
  assert.equal(starts(),n)
  assert.ok(writes.every(w=>[geometry,band,parent,route].some(url=>w.path.startsWith(url))))
  console.log('PASS',type,real?'tblite descent · '+r.assignment+' · evaluations '+r.evaluations:'synthetic descent UI only',
    'keyboard, 320px dark, original sources, ZIP and close')
  return {source,review,download}
}

const route='/api/path-descent/'

function fixture(band,parent,order='BA',indices=[1,2,3,4]) {
  const config={...parent.config,bohr_angstrom:.529177,eh_kj_mol:2625.5,dihedral_atoms:indices,algorithm:'L-BFGS',accuracy:.0001,max_force_eh_bohr:1e-5,max_step_angstrom:.2,
    max_steps_per_side:240,max_evaluations_per_side:481,max_evaluations:962,timeout_s:600,
    rmsd_limit_angstrom:.1,angle_limit_deg:15,energy_limit_kj_mol:1,
    probe_log_sha256:parent.probe_log_sha256,probe_input_sha256:parent.probe_input_sha256,
    curvature_log_sha256:parent.log_sha256,curvature_input_sha256:parent.input_sha256}
  const references=[band.frames[0],band.frames.at(-1)].map(({atoms,energy_eh,dihedral_deg},i)=>
    ({endpoint:i?'B':'A',atoms,energy_eh,dihedral_deg}))
  const conversion=4.3597447222060e-18*6.02214076e23/1000
  const sides=parent.sides.map((side,i)=>{
    const ref=references.find(x=>x.endpoint===(order?order[i]:'A'))
    const trajectory=Array.from({length:4},(_,j)=>{
      const energy=j===3?ref.energy_eh:side.energy_eh+(ref.energy_eh-side.energy_eh)*j/3
      return {step:j,evaluation:j>1?j+2:j+1,energy_eh:energy,dihedral_deg:j===3?ref.dihedral_deg:parent.dihedral_deg,
        atoms:j===3?ref.atoms:side.atoms,delta_kj_mol:(energy-parent.energy_eh)*conversion,max_force_eh_bohr:j===3?1e-6:.002}
    })
    return {sign:side.sign,steps:3,evaluations:5,converged:true,trajectory,reason:fake,
      input_sha256:String(7+i).repeat(64),log_sha256:(i?'a':'b').repeat(64),
      comparisons:references.map(item=>({endpoint:item.endpoint,similar:ref===item,geometry_similar:ref===item,
        rmsd_angstrom:ref===item?0:.4,energy_difference_kj_mol:(ref.energy_eh-item.energy_eh)*conversion,
        dihedral_difference_deg:ref===item?0:-178}))}
  })
  return {config,versions:{python:'3.11.0',numpy:'2.0.0',tblite:'0.8.0'},peak_energy_eh:parent.energy_eh,evaluations:10,matched:!!order,assignment:order,
    verdict:fake,reasons:order?[]:['两个落点过近。'],limits:[fake],reference_rmsd_angstrom:.4,landing_rmsd_angstrom:order ? .4 : 0,
    references,sides,pairings:['AB','BA'].map(assignment=>({assignment,matched:assignment===order}))}
}
module.exports.fixture=fixture
module.exports.prepareSides=prepareSides

async function synthetic(page,seed,python,env) {
  let serial=0,handoff,release
  const band=neb.fixture(seed),parent=peak.fixture(band),result=fixture(band,parent,'BA',seed.atoms)
  const test={mode:'ready',pause:()=>new Promise(resolve=>{handoff=resolve}),resume:()=>release()}
  await page.route('**/api/path-descent/*',async req=>{
    const body=req.request().postDataJSON(),action=req.request().url().split('/').pop(),mode=test.mode
    const answer=(json,status=200)=>req.fulfill({json,status})
    const permit=()=>({preview_id:token(++serial),expires_in:mode==='expire'?1:600})
    const job=(status,message=fake)=>({task_id:body.task_id||token(++serial),status,message,
      progress:{phase:'negative',step:1,evaluations:2,max_force_eh_bohr:.002}})
    if(action==='revoke') return answer({revoked:true})
    if(action==='prepare') {
      if(mode==='absent') return answer({runnable:false,reason:'引擎不可用。',config:result.config,preview_id:null,expires_in:0})
      return answer({...permit(),runnable:true,config:result.config,reason:''})
    }
    if(action==='start') {
      if(mode==='busy') return answer({error:'本机已有任务。'},409)
      const current=job('running')
      if(mode==='starting') await new Promise(resolve=>{release=resolve;handoff(current.task_id)})
      return answer(current)
    }
    if(action==='cancel') return answer(job('canceled','已取消本次合成任务。'))
    if(action==='status') return answer(mode==='failed'?job('failed','首点梯度不同。'):job(mode==='cancel'?'running':'succeeded'))
    if(action==='review') {
      const reply={...permit(),result:mode==='ambiguous'?fixture(band,parent,null,seed.atoms):result}
      if(mode==='late') await new Promise(resolve=>{release=resolve;handoff(reply.preview_id)})
      return answer(reply)
    }
    if(action==='download') {
      if(mode==='stale') return answer({error:'原件已过期，请重新核对。'},409)
      const zip=execFileSync(python,['-B','-c',neb.makeFixture],{env,input:JSON.stringify(result)})
      return req.fulfill({contentType:'application/zip',headers:{
        'Content-Disposition':'attachment; filename="MolWeave-path-descent.zip"'},body:zip})
    }
    throw Error('Unexpected request '+action)
  })
  return test
}

const readZip=String.raw`
import csv, io, json, sys, zipfile
from hashlib import sha256
r=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    files=z.namelist()
    sums={name:h for h,name in (line.split('  ',1) for line in z.read('SHA256SUMS').decode().splitlines())}
    assert sums=={name:sha256(z.read(name)).hexdigest() for name in files if name!='SHA256SUMS'}
    doc=json.loads(z.read('review.json'))
    assert doc['result']==r and doc['schema']=='molweave.path-descent/1'
    assert doc['coordinate_unit']=='angstrom' and doc['peak']['energy_eh']==r['peak_energy_eh']
    html=z.read('report.html').decode().lower()
    assert '<script' not in html and 'kj/mol' in html and 'irc' in html
    for where,prefix in [('neb/events','neb'),('curvature/events','curvature'),('curvature/probes','probe')]:
        assert sums[where+'.jsonl']==r['config'][prefix+'_log_sha256']
        assert sums[where.replace('events','job')+'.json']==r['config'][prefix+'_input_sha256']
    def rows(name):
        return list(csv.DictReader(io.StringIO(z.read(name).decode('utf-8-sig'))))
    energies,checks=rows('energies.csv'),rows('comparisons.csv')
    assert len(energies)==r['evaluations'] and len(checks)==4
    for i,folder in enumerate(('negative','positive')):
        s=r['sides'][i]
        assert s['sign']==2*i-1
        assert sums[folder+'/events.jsonl']==s['log_sha256']
        assert sums[folder+'/job.json']==s['input_sha256']
        xyz=z.read(folder+'/trajectory.xyz').decode().splitlines()
        n=r['config']['atoms_count']
        assert len(xyz)==(s['steps']+1)*(n+2)
        points=[e for e in energies if e['side']==folder]
        assert len(points)==s['evaluations']
        for f in s['trajectory']:
            row=points[f['evaluation']-1]
            assert row['event']=='step' and int(row['step'])==f['step']
            assert float(row['energy_eh'])==f['energy_eh']
            assert float(row['delta_peak_kj_mol'])==f['delta_kj_mol']
            for j,a in enumerate(f['atoms']):
                element,*coords=xyz[f['step']*(n+2)+j+2].split()
                assert element==a['element'] and len(coords)==3
                assert max(abs(float(v)-a[k]) for v,k in zip(coords,'xyz'))<1.e-7
        for j,m in enumerate(s['comparisons']):
            row=checks[2*i+j]
            assert row['side']==folder and row['endpoint']==m['endpoint']
            assert all(float(row[k])==m[k] for k in ('rmsd_angstrom','dihedral_difference_deg','energy_difference_kj_mol'))
    print('PASS tblite descent ZIP, independent logs, checksums, HTML, CSV, accepted steps and XYZ',len(files),'members')
`
