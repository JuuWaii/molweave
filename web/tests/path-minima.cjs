// Only explicit MW_WEB_XTB_PYTHON runs the four separate local jobs. No
// solver is used for the labelled UI fixtures or the cold restart checks.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const reveal=require('./file-tools.cjs')
const neb=require('./path-neb.cjs')
const descent=require('./path-descent.cjs')
const base='/api/path-minima/',parent='/api/path-descent/'
const fake='合成交互夹具 · 非真实计算'

function fixture(d,issue='') {
  const n=d.config.atoms_count,count=12*n+1
  const c={...d.config,assignment:d.assignment,steps_angstrom:[.005,.01],
    descent_input_sha256:d.sides.map(s=>s.input_sha256),descent_log_sha256:d.sides.map(s=>s.log_sha256),
    last_steps:d.sides.map(s=>s.steps),max_evaluations_per_side:count,max_evaluations:2*count,
    max_log_bytes_per_side:1200000,center_energy_tolerance_eh:1e-9,center_gradient_tolerance_eh_bohr:1e-8,
    soft_cm1:100,min_overlap:.95,min_separation_cm1:5,absolute_tolerance_cm1:5,relative_tolerance:.01}
  const sides=d.sides.map((s,i)=>{
    const end=s.trajectory.at(-1)
    const negative=i===1&&issue==='negative',soft=i===1&&issue==='soft'
    const status=negative?'negative':soft?'uncertain':'positive'
    const modes=Array.from({length:3*n-6},(_,j)=>{
      const v=k=>end.atoms.map((a,h)=>[0,(j+k)%n===h?1:0,0])
      const grouped=j===1||j===2
      const x=j?j===2?252:150+j*100:soft?45:negative?-310:150+i*10
      return {index:j+1,frequency_cm1:x,coarse_cm1:x+1,delta_cm1:1,
        vector:v(0),coarse_vector:v(grouped?j===1?1:n-1:0),overlap:.99,stable:j>0||!soft,
        group:grouped?[2,3]:[j+1,j+1],status:j?'positive':status,reasons:!j&&soft?['软模，暂不判定。']:[]}
    })
    return {sign:s.sign,step:s.steps,reference:d.assignment?.[i]??null,atoms:end.atoms,
      energy_eh:end.energy_eh,source_energy_eh:end.energy_eh,max_force_eh_bohr:end.max_force_eh_bohr,
      gradient_difference_eh_bohr:0,input_sha256:(i?'c':'d').repeat(64),log_sha256:(i?'e':'f').repeat(64),
      evaluations:count,rigid_modes:6,linear:false,negative_counts:negative?[1,1]:[0,0],
      soft_counts:soft?[1,1]:[0,0],lowest_cm1:[modes[0].frequency_cm1,modes[0].coarse_cm1],
      status,verdict:fake,reasons:soft?['软模']:negative?['显著负曲率']:[],modes}
  })
  return {config:c,versions:d.versions,assignment:d.assignment,matched:d.matched,evaluations:c.max_evaluations,
    masses_amu:Array(n).fill(1),both_positive:!issue,verdict:fake,limits:[fake],sides}
}

async function synthetic(page,d,python,env) {
  let serial=0,paused,resume
  const test={mode:'ready',wait:()=>new Promise(resolve=>paused=resolve),release:()=>resume()}
  const id=()=>String(++serial).padStart(32,'m')
  await page.route('**'+base+'*',async req=>{
    const q=req.request().postDataJSON(),action=req.request().url().split('/').at(-1),mode=test.mode
    const send=(json,status=200)=>req.fulfill({json,status})
    const permit={preview_id:id(),expires_in:mode==='expire'?1:600}
    const job=(status,message=fake)=>({task_id:q.task_id||id(),status,message,
      progress:{phase:'negative',evaluations:1,side_evaluations:1}})
    const result=fixture(d,['soft','negative'].includes(mode)?mode:'')
    if(action==='revoke') return send({revoked:true})
    if(action==='prepare') return send(mode==='absent'?
      {runnable:false,config:result.config,reason:'本机引擎不可用。',preview_id:null,expires_in:0}:
      {runnable:true,reason:'',config:result.config,...permit})
    if(action==='start') return mode==='busy'?send({error:'另有任务运行中。'},409):send(job('running'))
    if(action==='cancel') return send(job('canceled','已取消本次合成任务。'))
    if(action==='status') return send(mode==='fail'?job('failed','正侧中心梯度与原始记录不符。'):job(mode==='cancel'?'running':'succeeded'))
    if(action==='review') {
      if(mode==='late') await new Promise(resolve=>{resume=resolve;paused(permit.preview_id)})
      if(mode==='bad') result.sides[1].source_energy_eh+=1
      return send({result,...permit})
    }
    if(action==='download') {
      if(mode==='stale') return send({error:'原松弛记录已过期。'},409)
      const body=execFileSync(python,['-B','-c',neb.makeFixture],{env,input:JSON.stringify(result)})
      return req.fulfill({contentType:'application/zip',headers:{
        'Content-Disposition':'attachment; filename="MolWeave-path-minima.zip"'},body})
    }
    throw Error('Unexpected action '+action)
  })
  return test
}

module.exports=async ctx=>{
  const {page,el,shot,resize,latest,writes,type,work,python,env}=ctx
  const setup=await descent.prepareSides(ctx,base)
  if(!setup) {
    if(env.MW_WEB_XTB_PYTHON) await replayParent(ctx)
    return
  }
  const {real,press,check,seen,absent,text,starts,response,post,direct,seed,reverse,first}=setup
  const timeout=real?640000:12000
  const offer=await setup.ready()
  const t=await setup.begin(offer)
  const source={...setup.source,descent_task_id:t.task_id}
  await page.waitForSelector('#pd-minima,#pd-error,#pd-frame',{timeout})
  assert.equal(await page.locator('#pd-minima').count(),1,await text('#ps-neb'))
  const receipt=await post('#pd-review',parent+'review')
  await seen('#pd-minima')
  const d=receipt.result
  assert.ok(d.matched&&d.sides.every(s=>s.converged))
  assert.deepEqual(d.references.map(s=>s.atoms),[seed.frames[0].atoms,seed.frames.at(-1).atoms])
  if(reverse) console.log(type,'swapped A/B XYZ with negative arc')
  assert.equal(starts(),3)
  const test=real?null:await synthetic(page,d,python,env)
  const prepare=async (selector='#pd-minima')=>{
    await seen(selector+':enabled')
    const n=starts()
    const v=await post(selector,base+'prepare')
    assert.deepEqual(latest(base+'prepare'),source)
    assert.ok(v.runnable,v.reason)
    assert.deepEqual(v.config.last_steps,d.sides.map(s=>s.steps))
    assert.equal(v.config.max_evaluations,2*(12*seed.atoms_count+1))
    await seen('#pm-consent')
    assert.ok(!await el('#pm-consent').isChecked()&&await el('#pm-start').isDisabled())
    const html=await text('#ps-neb')
    assert.ok(html.includes('合计 '+v.config.max_evaluations+' 次'))
    for(const s of d.sides) assert.ok(html.includes(s.log_sha256)&&html.includes(s.trajectory.at(-1).energy_eh+' Eh'))
    await absent('#pd-save,#pm-mode')
    assert.equal(starts(),n)
    return v
  }
  const back=async()=>{
    const v=await post('#pm-back',parent+'review')
    assert.deepEqual(v.result,d)
    await seen('#pd-minima')
    await absent('#pm-save,#pm-mode')
    assert.ok(!await el('#pd-share').isChecked()&&await el('#pd-save').isDisabled())
  }
  const start=async (v,status=200)=>{
    const n=starts()
    await check('#pm-consent')
    const [r]=await Promise.all([response(base+'start',v.preview_id),real?press('#pm-start'):
      el('#pm-start').evaluate(b=>{b.click();b.click()})])
    assert.equal(r.status(),status)
    assert.equal(starts(),n+1)
    assert.deepEqual(latest(base+'start'),{...source,preview_id:v.preview_id,confirmed:true})
    return r.json()
  }
  const no=await prepare()
  await shot('minima-plan')
  const [revoked]=await Promise.all([response(base+'revoke',no.preview_id),back()])
  assert.equal(revoked.status(),200)
  if(real) {
    await direct(base+'start',{...source,preview_id:no.preview_id,confirmed:true},409)
    await direct(base+'prepare',{...source,sign:1},422)
    await direct(base+'prepare',{...source,descent_task_id:first.task_id},409)
    await direct(base+'prepare',{...source,input:{...source.input,images:5}},409)
    const permit=await prepare()
    await direct(base+'start',{...source,preview_id:permit.preview_id,confirmed:false},403)
    await back()

    // Suspend dispatch only. Queue cancellation before the task ID arrives.
    // Both start and cancel must then be answered by the actual service.
    const stopOffer=await prepare()
    let dispatch
    const resume=new Promise(resolve=>dispatch=resolve)
    await page.route('**'+base+'start',async route=>{await resume;await route.fallback()},{times:1})
    const started=start(stopOffer),stopped=response(base+'cancel')
    try {await press('#pm-cancel')} finally {dispatch()}
    const [pending,canceled]=await Promise.all([started,stopped])
    assert.equal(canceled.status(),200)
    assert.deepEqual(canceled.request().postDataJSON(),{task_id:pending.task_id})
    await seen('#pm-error')
    assert.match(await text('#pm-error'),/已停止/)
    await absent('#pm-save,#pm-mode')
    await direct(base+'review',{...source,task_id:pending.task_id},409)
    await back()
    console.log(type,'actual service canceled the pending job, rejected review and restored both sides')
  } else {
    test.mode='absent'
    await post('#pd-minima',base+'prepare')
    await seen('#pm-back')
    await absent('#pm-consent,#pm-start')
    assert.match(await text('#ps-neb'),/引擎不可用/)
    await back()
    test.mode='expire'
    await prepare()
    await seen('#pm-error')
    assert.match(await text('#pm-error'),/过期/)
    assert.equal(starts(),3)
    await absent('#pm-consent,#pm-start')
    for(const [kind,status,reason] of [['busy',409,/另有任务/],['cancel',200,/取消/],['fail',200,/梯度/],['bad',200,/不一致/]]) {
      test.mode=kind
      const task=await start(await prepare('#pm-retry'),status)
      if(kind==='cancel') {
        await seen('#pm-progress')
        await post('#pm-cancel',base+'cancel')
        assert.deepEqual(latest(base+'cancel'),{task_id:task.task_id})
      }
      await seen('#pm-error')
      assert.match(await text('#pm-error'),reason)
      await absent('#pm-share,#pm-mode,#pm-save')
    }
    await back()
    await check('#pd-share')
    await Promise.all([page.waitForEvent('download'),press('#pd-save')])
    assert.equal(latest(parent+'download').task_id,t.task_id)
    for(const issue of ['soft','negative']) {
      test.mode=issue
      await start(await prepare())
      await seen('#pm-mode')
      assert.equal(await el('[data-pm-side="1"]').getAttribute('aria-pressed'),'true')
      assert.match(await text('#pm-side-note'),issue==='soft'?/软模/:/显著负曲率/)
      await page.selectOption('#pm-filter',issue==='soft'?'uncertain':'negative')
      assert.equal(await page.locator('#pm-mode option').count(),1)
      await press('[data-pm-side="0"]')
      assert.equal(await page.inputValue('#pm-filter'),'')
      await press('[data-pm-side="1"]')
      if(issue==='soft') await shot('minima-soft')
      if(issue==='negative') {
        assert.match(await text('#pm-read'),/虚频/)
        await page.selectOption('#pm-mode','2')
        assert.match(await text('#pm-read'),/近简并组 2–3.*子空间/)
        test.mode='late'
        const delayed=test.wait()
        await press('#pm-review')
        const old=await delayed
        await back()
        const revoke=response(base+'revoke',old)
        test.release()
        assert.equal((await revoke).status(),200)
        await absent('#pm-mode,#pm-save')
      } else await back()
    }
    test.mode='ready'
  }
  const plan=await prepare()
  const task=await start(plan)
  const review={...source,task_id:task.task_id}
  await page.waitForSelector('#pm-mode,#pm-error',{timeout})
  assert.equal(await page.locator('#pm-error').count(),0,await text('#ps-neb'))
  assert.deepEqual(latest(base+'review'),review)
  const saved=await post('#pm-review',base+'review'),r=saved.result
  await seen('#pm-mode')
  assert.deepEqual(r.config,plan.config)
  assert.equal(r.assignment,d.assignment)
  assert.ok(r.both_positive&&r.sides.every(s=>s.status==='positive'),r.verdict)
  assert.equal(r.evaluations,plan.config.max_evaluations)
  assert.ok(await el('#pm-save').isDisabled()&&!await el('#pm-share').isChecked())
  if(real) {
    await direct(base+'start',{...source,preview_id:plan.preview_id,confirmed:true},409)
    await direct(base+'download',{...review,preview_id:saved.preview_id,confirmed:false},403)
  } else assert.ok((await text('#ps-neb')).includes(fake))
  const n=starts()
  for(const [i,s] of r.sides.entries()) {
    assert.deepEqual(s.atoms,d.sides[i].trajectory.at(-1).atoms)
    assert.equal(s.reference,r.assignment[i])
    assert.equal(s.evaluations,12*seed.atoms_count+1)
    assert.equal(s.modes.length,3*seed.atoms_count-s.rigid_modes)
    const tab='[data-pm-side="'+i+'"]'
    await press(tab)
    assert.match(await text(tab),/接近 [AB].*可靠正曲率.*最低.*cm⁻¹.*Eh\/Bohr/s)
    assert.equal(await page.locator('#pm-mode option').count(),s.modes.length)
    assert.equal(await page.inputValue('#pm-mode'),'1')
    assert.ok((await text('#pm-coords')).includes(String(s.atoms[0].x)))
    const m=s.modes[0]
    for(const sign of [-1,1]) {
      await press('[data-pm-sign="'+sign+'"]')
      assert.ok((await text('#pm-coords')).includes(String(s.atoms[0].x+sign*.15*m.vector[0][0])))
    }
    await page.selectOption('#pm-step','coarse')
    await press('[data-pm-sign="-1"]')
    assert.ok((await text('#pm-coords')).includes(String(s.atoms[0].y-.15*m.coarse_vector[0][1])))
    await page.selectOption('#pm-step','fine')
    await page.selectOption('#pm-mode',String(s.modes.length))
    assert.match(await text('#pm-coords-title'),/原位/)
    await page.selectOption('#pm-mode','1')
    await press('#ps-neb canvas','ArrowRight')
    if(!i) {
      await el('#ps-neb h3').evaluate(h=>h.scrollIntoView({block:'start'}))
      await shot('minima-desktop')
      await resize(320)
      await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
    }
  }
  await press('[data-pm-sign="1"]')
  await shot('minima-mode-320')
  await el('#ps-neb h3').evaluate(h=>h.scrollIntoView({block:'start'}))
  await shot('minima-320')
  if(!real) {
    test.mode='stale'
    await check('#pm-share')
    await post('#pm-save',base+'download',409)
    await seen('#pm-error')
    await absent('#pm-save,#pm-mode')
    test.mode='ready'
    await post('#pm-retry',base+'review')
    await seen('#pm-mode')
  }
  await back()
  await post('#pd-back','/api/path-curvature/review')
  await post('#pcr-back','/api/path-neb/review')
  for(const [id,api] of [['pn','curvature'],['pcr','descent']]) await post('#'+id+'-reopen','/api/path-'+api+'/review')
  const fresh=await post('#pd-reopen',base+'review')
  await seen('#pm-share')
  assert.notEqual(fresh.preview_id,saved.preview_id)
  assert.deepEqual(fresh.result,r)
  assert.ok(await el('#pm-save').isDisabled()&&!await el('#pm-share').isChecked())
  await check('#pm-share')
  const [file,res]=await Promise.all([page.waitForEvent('download'),response(base+'download',fresh.preview_id),press('#pm-save')])
  assert.equal(res.status(),200)
  const download={...review,confirmed:true,preview_id:fresh.preview_id}
  assert.deepEqual(latest(base+'download'),download)
  assert.equal(file.suggestedFilename(),'MolWeave-path-minima.zip')
  const out=path.join(work,type+'-minima.zip')
  await file.saveAs(out)
  execFileSync(python,['-B','-c',real?readZip:neb.readZip,out,real?'tblite':'fixture'],
    {env,input:JSON.stringify(r),stdio:['pipe','inherit','inherit']})
  assert.ok(await el('#pm-save').isDisabled())
  if(real) await direct(base+'download',download,409)
  await back()
  await check('#pd-share')
  const [old]=await Promise.all([page.waitForEvent('download'),press('#pd-save')])
  assert.equal(old.suggestedFilename(),'MolWeave-path-descent.zip')
  assert.equal(latest(parent+'download').task_id,t.task_id)
  const close=await prepare()
  const [closed]=await Promise.all([response(base+'revoke',close.preview_id),page.keyboard.press('Escape')])
  assert.equal(closed.status(),200)
  await absent('#pd-minima,#pm-start,#pm-save')
  if(real) await direct(base+'start',{...source,preview_id:close.preview_id,confirmed:true},409)
  assert.equal(starts(),n)
  assert.ok(writes.every(w=>/^\/api\/path-(seed|neb|curvature|descent|minima)\//.test(w.path)))
  console.log(type,real?'actual tblite · '+r.assignment+' · '+r.evaluations+' gradients · '+r.sides.map(s=>s.lowest_cm1.join('/')).join(', '):fake,
    'paired checks, cancellation boundary, restored grant, dark 320px, ZIP and parent export')
  return {source,review,download}
}
module.exports.fixture=fixture

// Reopen the nested original on a fresh service without the worker.
// No imported archive may grant another calculation or restore a ticket.
async function replayParent({page,el,act,type,python,work,env,writes}) {
  await page.keyboard.press('Escape')
  await reveal(page,act('pathReplay'))
  await el(act('pathReplay')).press('Enter')
  const bytes=execFileSync(python,['-B','-c',
    "import sys,zipfile;sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read('source/path-descent.zip'))",
    path.join(work,type+'-minima.zip')],{env,maxBuffer:32*1024*1024})
  const route='/api/path-replay/check',before=writes.length
  await page.setInputFiles('#pr-zip',{name:'path-descent.zip',mimeType:'application/zip',buffer:bytes})
  assert.ok(await el('#pr-check').isDisabled())
  assert.equal(writes.length,before)
  await el('#pr-consent').press('Space')
  const [res]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(route)),el('#pr-check').press('Enter')])
  assert.equal(res.status(),200)
  await page.waitForSelector('#pr-title:focus')
  assert.equal(await page.locator('#pd-minima,#pd-reopen,#pm-start,#pm-save').count(),0)
  assert.deepEqual(writes.slice(before).map(w=>w.path),[route])
  console.log('PASS',type,'nested path-descent.zip read-only replay with no engine')
}

const readZip=String.raw`
import csv, io, json, sys, zipfile
from hashlib import sha256
r=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    def checks(f):
        assert f.testzip() is None and len(f.namelist())==len(set(f.namelist()))
        sums={name:h for h,name in (line.split('  ',1) for line in f.read('SHA256SUMS').decode().splitlines())}
        assert sums=={name:sha256(f.read(name)).hexdigest() for name in f.namelist() if name!='SHA256SUMS'}
        return sums
    sums=checks(z)
    doc=json.loads(z.read('review.json'))
    assert doc['schema']=='molweave.path-minima/1' and doc['result']==r
    assert doc['descent_zip_sha256']==sums['source/path-descent.zip']
    with zipfile.ZipFile(io.BytesIO(z.read('source/path-descent.zip'))) as f:
        checks(f)
        parent=json.loads(f.read('review.json'))['result']
    assert r['versions']==parent['versions'] and r['versions']['tblite']=='0.8.0'
    html=z.read('report.html').decode().lower()
    assert '<script' not in html and all(k in html for k in ('负侧','正侧','cm⁻¹','irc','eh/bohr'))
    def rows(name):
        return list(csv.DictReader(io.StringIO(z.read(name).decode('utf-8-sig'))))
    summary,modes=rows('summary.csv'),rows('modes.csv')
    n=r['config']['atoms_count']
    assert len(summary)==2 and len(modes)==sum(len(s['modes']) for s in r['sides'])
    for i,folder in enumerate(('negative','positive')):
        s,old=r['sides'][i],parent['sides'][i]
        assert s['sign']==old['sign']==2*i-1 and old['converged']
        assert s['step']==old['steps'] and s['atoms']==old['trajectory'][-1]['atoms']
        assert s['source_energy_eh']==old['trajectory'][-1]['energy_eh']
        assert r['config']['descent_log_sha256'][i]==old['log_sha256']
        assert sums[folder+'/events.jsonl']==s['log_sha256']
        assert sums[folder+'/job.json']==s['input_sha256']
        events=[json.loads(line) for line in z.read(folder+'/events.jsonl').splitlines()]
        assert sum(e['event']=='gradient' for e in events)==12*n+1==s['evaluations']
        xyz=z.read(folder+'/end.xyz').decode().splitlines()
        assert int(xyz[0])==n and len(xyz)==n+2
        for a,line in zip(s['atoms'],xyz[2:]):
            el,*coords=line.split()
            assert el==a['element'] and list(map(float,coords))==[a[k] for k in 'xyz']
        h=json.loads(z.read(folder+'/hessian.json'))
        assert h['masses_amu']==r['masses_amu'] and h['projection']['rigid_modes']==s['rigid_modes']
        assert [b['step_angstrom'] for b in h['stencils']]==[.005,.01]
        for b,k in zip(h['stencils'],('frequency_cm1','coarse_cm1')):
            for field in ('raw_hessian_eh_bohr2','symmetric_hessian_eh_bohr2'):
                matrix=b[field]
                assert len(matrix)==3*n and all(len(row)==3*n for row in matrix)
            assert b['frequencies_cm1']==[m[k] for m in s['modes']]
        assert summary[i]['side']==folder and summary[i]['status']==s['status']
        assert float(summary[i]['energy_eh'])==s['energy_eh']
        records=[row for row in modes if row['side']==folder]
        assert len(records)==len(s['modes'])
        for row,m in zip(records,s['modes']):
            assert int(row['index'])==m['index'] and row['status']==m['status']
            assert float(row['fine_cm1'])==m['frequency_cm1'] and float(row['coarse_cm1'])==m['coarse_cm1']
    print('PASS tblite minima ZIP, nested parent, SHA-256, XYZ, both Hessians, gradients, CSV, JSON and HTML')
`
