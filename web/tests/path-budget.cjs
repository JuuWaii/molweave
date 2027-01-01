// The default flow uses real loopback sizing, checks and downloads. Only
// MW_PATH_BUDGET_RUN=1 plus a configured interpreter authorizes test jobs.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const reveal=require('./file-tools.cjs')
const seed='/api/path-seed/',neb='/api/path-neb/',peak='/api/path-curvature/'

// Synthetic, unrelaxed endpoints. A small terminal displacement keeps the
// straight interpolation safe for geometry export, not for stationary ends.
function hydrocarbon(n) {
  const b=Math.sqrt(1/3),a=Math.sqrt(2/3)
  const carbons=Array.from({length:n},(_,i)=>[1.53*i*a,1.53*(i%2)*b,0])
  const rows=carbons.map(p=>['C',...p])
  carbons.forEach(([x,y],i)=>{
    const s=i%2?-1:1
    for(const z of [-a,a]) rows.push(['H',x,y-1.09*s*b,1.09*z])
    if(!i||i===n-1) rows.push(['H',x+1.09*(i?a:-a),y+1.09*s*b,0])
  })
  const xyz=()=>[rows.length,'PRIVATE test',...rows.map(r=>r.join(' ')),''].join('\n')
  const first=xyz()
  rows.at(-1)[3]+=.08
  return [first,xyz()]
}

const verifyZip=String.raw`
import json,sys,zipfile,hashlib
v=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    sums={name:h for h,name in (line.split('  ',1) for line in z.read('SHA256SUMS').decode().splitlines())}
    assert sums=={k:hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist() if k!='SHA256SUMS'}
    assert all(b'PRIVATE' not in z.read(k) for k in sums)
    doc=json.loads(z.read('review.json'))
    if 'frames' in v:
        assert doc['frames']==v['frames']
        assert len(z.read('path.xyz').splitlines())==v['images']*(2+v['atoms_count'])
    else:
        assert doc['result']==v['result']
        assert sums['neb/events.jsonl']==v['path']['log_sha256']
        assert sums['events.jsonl']==v['result']['log_sha256']
        assert sums['probes.jsonl']==v['result']['probe_log_sha256']
        logs=[len(z.read(k)) for k in ['neb/events.jsonl','events.jsonl','probes.jsonl']]
        assert 0<logs[0]<=v['neb_bytes'] and 0<sum(logs[1:])<=v['peak_bytes']
        assert doc['neb']['frames']==v['path']['frames']
        print('Log bytes (NEB, Hessians, displaced points)',logs)
`
module.exports=async ({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})=>{
  const engine=!reopen&&!!env.MW_WEB_XTB_PYTHON
  const run=env.MW_PATH_BUDGET_RUN==='1'
  if(run) assert.ok(env.MW_WEB_XTB_PYTHON,'Live budget exercise requires a configured tblite Python')
  const press=(s,k='Enter')=>el(s).press(k)
  const check=s=>press(s,'Space')
  const seen=s=>page.waitForSelector(s)
  const text=s=>el(s).textContent()
  const absent=async s=>assert.equal(await page.locator(s).count(),0,s)
  const response=(url,id)=>page.waitForResponse(r=>r.url().endsWith(url)&&r.request().method()==='POST'&&
    (!id||r.request().postDataJSON().preview_id===id))
  const post=async (s,url)=>{
    const [r]=await Promise.all([response(url),press(s)])
    const v=await r.json()
    assert.equal(r.status(),200,url+' '+(v.error||''))
    return v
  }
  const direct=async (url,data,status)=>{
    const r=await page.request.post(base+url,{headers:{Origin:base,'X-MolWeave-Token':boot.token},data,maxRedirects:0})
    assert.equal(r.status(),status,url)
  }
  const launches=()=>writes.filter(w=>w.path.endsWith('/start')).length
  const confirm=async ()=>{
    await check('#ps-map')
    assert.ok(await el('#ps-preview').isDisabled())
    await check('#ps-state')
    assert.ok(await el('#ps-preview').isEnabled())
    assert.match(await text('#ps-budget'),/逐帧检查/)
  }
  const preview=async ()=>{
    const v=await post('#ps-preview',seed+'preview')
    await seen('#ps-checked-budget')
    assert.ok(v.ready)
    assert.ok(!('budget' in latest(seed+'preview')))
    assert.ok(await el('#ps-download').isDisabled())
    return v
  }
  const save=async (p,s,url,v,label)=>{
    await check(p)
    const [file,res]=await Promise.all([page.waitForEvent('download'),response(url),press(s)])
    assert.equal(res.status(),200)
    const out=path.join(work,type+'-budget-'+label+'.zip')
    await file.saveAs(out)
    const log=execFileSync(python,['-B','-c',verifyZip,out],{env,encoding:'utf8',input:JSON.stringify(v)})
    if(log) console.log(log.trim())
    await direct(url,latest(url),409)
  }
  const show=async (id,n,options)=>{
    const v=await post(id,seed+'inspect')
    const b=v.budget
    await seen('#ps-budget')
    assert.equal(v.atoms_count,n)
    assert.equal(b.atoms_count,n)
    assert.equal(b.engine_available,engine)
    assert.deepEqual(b.allowed_images,options)
    assert.equal(b.curvature.max_evaluations,12*n+3)
    assert.ok((await text('#ps-budget')).includes(n+' 个原子'))
    assert.ok((await text('#ps-budget')).includes(b.spatial_orbitals+' 个空间轨道'))
    assert.ok(!(await el('#ps-map').isChecked())&&!(await el('#ps-state').isChecked()))
    return v
  }
  const prepare=async (v)=>{
    const input=latest(seed+'preview')
    const [r,plan]=await Promise.all([response(seed+'revoke',v.preview_id),post('#ps-neb-open',neb+'prepare')])
    assert.equal(r.status(),200)
    assert.deepEqual(latest(neb+'prepare'),{input})
    assert.deepEqual(plan.budget,v.budget)
    assert.equal(plan.runnable,engine)
    // The back button also exists during the asynchronous file recheck.
    await seen('#ps-neb .ps-band')
    assert.match(await text('#ps-neb'),/原始记录预估上界/)
    if(engine) {
      assert.ok(await el('#pn-start').isDisabled())
      assert.equal(await el('#pn-consent').isChecked(),false)
    } else {
      assert.equal(plan.preview_id,null)
      await absent('#pn-start,#pn-consent')
      assert.ok(plan.reason&&(await text('#ps-neb')).includes(plan.reason))
    }
    return plan
  }
  await reveal(page,act('pathSeed'))
  await press(act('pathSeed'))
  await seen('#ps-example:focus')
  if(reopen) {
    await direct(seed+'download',reopen.ticket,409)
    if(reopen.oldReview) await direct(peak+'review',reopen.oldReview,409)
    const a=await show('#ps-butane',14,[5,7,9])
    assert.ok(a.budget.reason)
    await confirm()
    await prepare(await preview())
    await shot('budget-no-engine')
    assert.equal(launches(),0)
    console.log('PASS',type,'restarted without engine, stale proof rejected, geometry remains available')
    return
  }
  await shot('budget-entry')
  const sample=await show('#ps-butane',14,[5,7,9])
  assert.deepEqual(latest(seed+'inspect'),{source:{kind:'butane'}})
  assert.equal(sample.budget.spatial_orbitals,26)
  assert.deepEqual(await page.locator('[data-ps-slot]').evaluateAll(xs=>xs.map(x=>Number(x.value))),[1,2,3,4])
  assert.equal(await page.inputValue('#ps-direction'),sample.suggestion.direction)
  assert.equal(await page.inputValue('#ps-method'),'arc')
  assert.equal(await page.inputValue('#ps-images'),'7')
  await press('#ps-budget summary')
  await seen('#ps-budget details[open]')
  const requests=writes.length
  for(const row of sample.budget.options) {
    await page.selectOption('#ps-images',String(row.images))
    assert.ok((await text('#ps-budget .ps-budget-summary')).includes(row.max_evaluations+' 次梯度'))
    assert.ok((await text('#ps-budget [aria-current=true]')).includes(row.images+' 帧'))
    assert.equal(row.max_evaluations,2+(row.images-2)*(row.max_steps+1))
  }
  await page.selectOption('#ps-images','7')
  await page.selectOption('#ps-direction','negative')
  assert.match(await text('#ps-budget'),/负向弧线/)
  await page.selectOption('#ps-method','linear')
  assert.match(await text('#ps-budget'),/直线/)
  await page.selectOption('#ps-method','arc')
  await page.selectOption('#ps-direction',sample.suggestion.direction)
  await confirm()
  assert.equal(writes.length,requests)
  await el('#ps-budget').evaluate(h=>h.scrollIntoView({block:'center'}))
  await shot('budget-butane')
  const butane=await preview()
  assert.equal(butane.kind,'butane')
  assert.deepEqual(butane.budget,sample.budget)
  const plan=await prepare(butane)
  const original=latest(neb+'prepare')
  assert.equal(launches(),0)
  if(engine) {
    const [r]=await Promise.all([response(neb+'revoke',plan.preview_id),press('#pn-back')])
    assert.equal(r.status(),200)
    await direct(neb+'start',{...original,preview_id:plan.preview_id,confirmed:true},409)
  } else await press('#pn-back')
  await direct(neb+'prepare',{...original,budget:plan.budget},422)
  await press('#ps-back')
  await absent('#ps-budget,#ps-neb-open')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  for(const [n,options] of [[6,[5,7]],[10,[5]]]) {
    const [a,b]=hydrocarbon(n),atoms=3*n+2
    await page.setInputFiles('#ps-a input',{name:'PRIVATE.xyz',mimeType:'text/plain',buffer:Buffer.from(a)})
    await page.fill('#ps-b textarea',b)
    const v=await show('#ps-inspect',atoms,options)
    await page.selectOption('#ps-images','9')
    await confirm()
    await check('#ps-state')
    assert.ok(await el('#ps-preview').isDisabled())
    assert.match(await text('#ps-budget'),/电子态/)
    await check('#ps-state')
    const blocked=v.budget.options.at(-1)
    assert.ok(!blocked.allowed&&blocked.reason&&(await text('#ps-budget')).includes(blocked.reason))
    await press('#ps-budget summary')
    await el('#ps-budget').evaluate(h=>h.scrollIntoView({block:'start'}))
    await shot('budget-limit-'+atoms)
    const full=await preview()
    await absent('#ps-neb-open')
    assert.match(await text('#ps-checked-budget'),/超出本机预算/)
    await direct(neb+'prepare',{input:latest(seed+'preview')},422)
    if(n===6) {
      await save('#ps-confirm','#ps-download',seed+'download',full,'geometry')
      await press('#ps-adjust')
    } else {
      const grant={input:latest(seed+'preview'),preview_id:full.preview_id,confirmed:true}
      const [r]=await Promise.all([response(seed+'revoke',full.preview_id),press('#ps-adjust')])
      assert.equal(r.status(),200)
      await direct(seed+'download',grant,409)
    }
    await press('#ps-fewer')
    await seen('#ps-images:focus')
    assert.equal(await page.inputValue('#ps-images'),String(options.at(-1)))
    await absent('#ps-fewer')
    await seen('#ps-budget details[open]')
    const small=await preview()
    assert.equal(small.images,options.at(-1))
    const before=await prepare(small)
    await shot('budget-plan-'+atoms)
    if(n===6&&run) {
      // This intentionally unrelaxed structure cannot be used for a barrier.
      await check('#pn-consent')
      await post('#pn-start',neb+'start')
      await seen('#pn-error')
      assert.match(await text('#pn-error'),/端点|松弛/)
      await absent('#pn-share,#pn-frame')
    } else if(engine) assert.ok(before.preview_id)
    await press('#pn-back')
    await press('#ps-back')
  }
  assert.equal(launches(),run?1:0)
  console.log('PASS',type,'14/20/32 atoms, 9-frame geometry ZIP, reduced frame count, revoked grants, keyboard and 320px dark',engine?'configured':'no engine')

  let oldReview
  if(run) {
    await resize(1280)
    await show('#ps-butane',14,[5,7,9])
    await confirm()
    const v=await preview(),fresh=await prepare(v)
    assert.notEqual(fresh.preview_id,plan.preview_id)
    await check('#pn-consent')
    await post('#pn-start',neb+'start')
    assert.equal(latest(neb+'start').preview_id,fresh.preview_id)
    await page.waitForSelector('#pn-frame,#pn-error',{timeout:640000})
    assert.equal(await page.locator('#pn-error').count(),0,await text('#ps-neb'))
    const job=(await post('#pn-review',neb+'review')).result
    await seen('#pn-curvature')
    const row=v.budget.options.find(r=>r.images===v.images)
    assert.ok(job.converged&&job.evaluations<=row.max_evaluations)
    assert.equal(job.frames.length,v.images)
    assert.ok(job.frames.every(f=>f.atoms.length===14))
    await shot('budget-live-path')
    const next=await post('#pn-curvature',peak+'prepare')
    assert.equal(next.config.max_evaluations,v.budget.curvature.max_evaluations)
    assert.equal(next.config.timeout_s,v.budget.curvature.timeout_s)
    assert.equal(next.config.neb_log_sha256,job.log_sha256)
    assert.ok(await el('#pcr-start').isDisabled())
    assert.match(await text('#ps-neb'),/原始记录预估上界/)
    await check('#pcr-consent')
    await post('#pcr-start',peak+'start')
    await page.waitForSelector('#pcr-mode,#pcr-error',{timeout:330000})
    assert.equal(await page.locator('#pcr-error').count(),0,await text('#ps-neb'))
    const result=(await post('#pcr-review',peak+'review')).result
    oldReview=latest(peak+'review')
    await seen('#pcr-mode')
    assert.equal(result.modes.length,36)
    assert.equal(result.sides.length,2)
    assert.equal(result.evaluations,next.config.max_evaluations)
    assert.ok(result.candidate||result.reasons.length>0)
    assert.ok((await text('#ps-neb')).includes(result.candidate?'一阶鞍点候选':'证据不足'))
    if(result.reasons.length>3) {
      await press('.pcr-more summary')
      for(const message of result.reasons) assert.ok((await el('#ps-neb').innerText()).includes(message))
      await press('.pcr-more summary')
    }
    await shot('budget-live-peak')
    await resize(320)
    assert.equal(await page.locator('#pcr-mode option').count(),result.modes.length)
    await page.selectOption('#pcr-mode',String(result.modes.length))
    assert.doesNotMatch(await text('#pcr-read'),/kJ\/mol/)
    await page.selectOption('#pcr-mode',String(result.mode_index))
    for(const point of result.sides) {
      await press('[data-pcr-sign="'+point.sign+'"]')
      assert.ok((await text('#pcr-read')).includes(point.delta_kj_mol.toFixed(5)))
    }
    await el('#pcr-mode').evaluate(h=>h.scrollIntoView({block:'start'}))
    await shot('budget-live-mode-320')
    await save('#pcr-share','#pcr-save',peak+'download',{result,path:job,
      neb_bytes:row.log_bytes,peak_bytes:v.budget.curvature.log_bytes},'peak')
    await post('#pcr-back',neb+'review')
    await seen('#pn-frame')
    await press('#pn-back')
    await press('#ps-back')
    assert.equal(launches(),3)
    console.log('PASS',type,'real tblite, unrelaxed 20-atom refusal, butane NEB and curvature',
      job.steps,job.evaluations,result.evaluations,result.verdict)
  }
  const acid=await show('#ps-example',5,[5,7,9])
  assert.deepEqual(acid.suggestion.atoms,[4,1,3,5])
  await confirm()
  const last=await preview()
  assert.deepEqual(last.atoms,[4,1,3,5])
  assert.ok(writes.every(w=>[seed,neb,peak].some(p=>w.path.startsWith(p))))
  // Leave a live geometry grant for the next server instance to reject.
  const input=latest(seed+'preview')
  const fresh=await page.request.post(base+seed+'preview',{headers:{Origin:base,'X-MolWeave-Token':boot.token},data:input})
  assert.equal(fresh.status(),200)
  return {ticket:{input,preview_id:(await fresh.json()).preview_id,confirmed:true},oldReview}
}
