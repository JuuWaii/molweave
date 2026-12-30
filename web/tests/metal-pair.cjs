// No third-party requests. The default first boot uses the synthetic worker only.
// Set MW_WEB_PYSCF_PYTHON to opt in to ONE actual pair per browser, no cancellation run.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')

module.exports=async({page,el,go,wait,shot,resize,post,latest,writes,act,base,boot,type,env,reopen})=>{
  const real=Boolean(env.MW_WEB_PYSCF_PYTHON)
  const method=env.MW_WEB_METAL_METHOD||'pbe'
  assert.ok(['pbe','pbe0'].includes(method))
  const a=x=>act('metal'+x),key=(s,k='Enter')=>el(s).press(k),text=s=>el(s).textContent()
  const root='/metal-spin/',launches=()=>writes.filter(r=>r.path.endsWith(root+'run')).length
  const ready=()=>page.waitForSelector('#ms-work[aria-busy=false]')
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const narrow=async()=>{
    await resize(320)
    await page.emulateMedia({colorScheme:'dark'})
  }
  const direct=(p,action,data)=>page.request.post(base+'/api/projects/'+p.id+root+action,{data,
    headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const response=(suffix,timeout=12000)=>page.waitForResponse(r=>r.url().endsWith(root+suffix),{timeout})
  const revocation=v=>page.waitForResponse(r=>r.url().endsWith(root+'run-revoke')&&
    r.request().method()==='POST'&&r.request().postDataJSON()?.preview_id===v.preview_id,{timeout:12000})
  const unchanged=async p=>assert.deepEqual(await (await page.request.get(base+'/api/projects/'+p.id)).json(),p)
  const inspect=async(second=1)=>{
    await post(a('Open'),root+'inspect')
    await ready()
    await key('#ms-center','Space')
    for(const n of [17,14,11,8,5,2]) await key('[data-ms-donor="'+n+'"]','Space')
    for(const [id,value] of Object.entries({ox:'2',shell:'yes',first:'5',second:String(second)}))
      await page.selectOption('#ms-'+id,value)
    return worksheet()
  }
  const worksheet=async()=>{
    const v=await post(a('Preview'),root+'preview')
    await ready()
    assert.ok(await el(a('Export')).isDisabled())
    return v
  }
  const preview=async(m=method)=>{
    await page.selectOption('#mp-method',m)
    const v=await post(a('RunPreview'),root+'run-preview')
    await ready()
    await page.waitForSelector('#mp-engine')
    assert.equal(v.method,m)
    assert.equal(v.settings.xc,m==='pbe'?'pbe,pbe':'pbe0')
    assert.equal(v.settings.threads,1)
    assert.equal(v.settings.auxbasis,'def2-universal-jkfit')
    assert.equal(v.waters.length,6)
    assert.ok((await text('#mp-panel')).includes(v.source_sha256))
    assert.match(await text('#mp-panel'),/RKS.*42α.*UKS.*44α/)
    assert.equal(await page.locator('#mp-proof li').count(),6)
    if(v.ready){
      assert.ok(await el(a('Run')).isDisabled())
      assert.ok(!await el('#mp-confirm').isChecked())
    }
    return v
  }
  const runBody=v=>({...latest(root+'run-preview'),confirmed:true,preview_id:v.preview_id})
  const run=async v=>{
    await key('#mp-confirm','Space')
    assert.ok(await el(a('Run')).isEnabled())
    const [reply]=await Promise.all([response('run'),key(a('Run'))])
    assert.equal(reply.status(),200)
    assert.deepEqual(latest(root+'run'),runBody(v))
    return reply.json()
  }
  const checkResult=async result=>{
    await page.waitForSelector('#mp-result')
    assert.deepEqual(result.states.map(t=>[t.multiplicity,t.formalism,t.spin,t.converged,t.n_alpha,t.n_beta]),
      [[1,'RKS',0,true,42,42],[5,'UKS',4,true,44,40]])
    assert.equal(result.method,method)
    assert.deepEqual(result.selection.multiplicities,[5,1])
    assert.equal(result.delta_eh,result.states[1].energy_eh-result.states[0].energy_eh)
    assert.ok(Math.abs(result.delta_kj_mol-result.delta_eh*2625.4996394799)<1e-6)
    const visible=await text('#mp-result')
    assert.match(visible,/E\(M=5\) − E\(M=1\)/)
    assert.ok(visible.includes(result.delta_kj_mol+' kJ/mol')&&visible.includes(result.record_sha256))
    assert.ok(visible.includes(result.xyz_sha256)&&visible.includes(result.source_sha256))
    for(const t of result.states) {
      assert.ok(t.cycles>0&&t.cycles===t.trace.length&&t.grid_points>0)
      assert.ok(visible.includes(t.energy_eh+' Eh')&&visible.includes(t.s2+' ℏ²'))
    }
    const headline=await text('#mp-delta')
    if(result.delta_eh!==0) assert.equal(headline.trim()[0],result.delta_eh<0?'-':'+')
    if(Math.abs(result.states[1].s2_deviation)>1e-8)
      assert.match(await text('#mp-result > .warning'),/自旋污染/)
    assert.doesNotMatch(visible,/\/Users\/|\.venv|preview_id/)
    assert.equal(await page.locator('.mp-states tbody tr').count(),result.states.reduce((n,t)=>n+t.cycles,0))
  }

  if(reopen) {
    const {p,runId,result,old}=reopen
    if(!real) assert.equal((await direct(p,'run',old)).status(),409)
    await key(act('history'))
    await page.fill('#choice-search','#'+p.id.slice(0,8))
    await key(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    await page.waitForSelector(a('History'))
    await go(2)
    await narrow()
    const h=await post(a('History'),root+'history')
    assert.equal(h.active,null)
    assert.equal(h.history.filter(r=>r.status==='success').length,1)
    assert.equal(h.history.find(r=>r.run_id===runId).status,'success')
    assert.equal(await page.locator(a('Read')).count(),1)
    await shot('metal-history-dark')
    // Fault injection in the reply only. Never display partial or unrelated SCFs.
    await page.route('**'+root+'result',async route=>{
      const reply=await route.fetch(),json=await reply.json()
      json.states[1].converged=false
      await route.fulfill({response:reply,json})
    },{times:1})
    await post(a('Read'),root+'result')
    await page.waitForSelector('#mp-history [role=alert]')
    assert.equal(await page.locator('#mp-delta').count(),0)
    await post(a('Refresh'),root+'history')
    if(!real) {
      // Damage only the scratch project's source. Restore even on an assertion failure.
      const item=p.files.find(f=>f.path==='structures/s1/s1-original.xyz')
      assert.match(p.id,/^[a-f0-9]{32}$/)
      assert.match(item.bundle,/^[a-f0-9]{32}$/)
      const original=path.join(env.MOLWEAVE_HOME,p.id,'files',item.bundle,item.path)
      const raw=fs.readFileSync(original)
      try {
        fs.appendFileSync(original,'\n')
        await post(a('Read'),root+'result',409)
        await page.waitForSelector('#mp-history [role=alert]')
        assert.equal(await page.locator('#mp-delta').count(),0)
        await shot('metal-invalid-dark')
      } finally {fs.writeFileSync(original,raw)}
      await post(a('Refresh'),root+'history')
      // The independent run receipt must also fail closed after a native log change.
      const dir=path.join(env.MOLWEAVE_HOME,p.id,'metal-spin-local')
      const folder=fs.readdirSync(dir).find(f=>f.startsWith(runId+'-'))
      assert.match(folder,/^[0-9a-f]{12}-[0-9a-f]{64}$/)
      const log=path.join(dir,folder,'output.log'),saved=fs.readFileSync(log)
      try {
        fs.appendFileSync(log,'\n')
        await post(a('Read'),root+'result',409)
        await page.waitForSelector('#mp-history [role=alert]')
        assert.equal(await page.locator('#mp-delta').count(),0)
      } finally {fs.writeFileSync(log,saved)}
      await post(a('Refresh'),root+'history')
    }
    const fresh=await post(a('Read'),root+'result')
    assert.deepEqual(fresh,result)
    await checkResult(fresh)
    await key('.mp-states summary')
    await shot('metal-result-dark')
    await key('#mp-proof summary')
    await shot('metal-rechecked-dark')
    await close()
    await page.waitForSelector(a('History')+':focus')
    await inspect()
    const missing=await preview()
    assert.equal(missing.ready,false)
    assert.equal(missing.preview_id,null)
    assert.equal(await page.locator('#mp-confirm,'+a('Run')).count(),0)
    assert.match(await text('#mp-engine'),/PySCF/)
    await shot('metal-engine-off')
    await key(a('RunBack'))
    assert.ok(await el(a('Export')).isVisible())
    await close()
    await unchanged(p)
    assert.equal(launches(),0)
    console.log('PASS',type,'restart without engine, unverified SCF refused, traces and identities replayed')
    if(!real) console.log('PASS',type,'scratch XYZ and output.log damage rejected and restored')
    return
  }

  console.log(type,real?'opt-in real PySCF':'synthetic SCFs in a test worker, no external engine')
  await key(act('examples'))
  const i=boot.examples.findIndex(e=>e.name==='六水合铁(II)')
  assert.ok(i>=0)
  await key(act('example')+'[data-i="'+i+'"]')
  const planning=await post('#generate','/api/projects')
  assert.equal(planning.selected_plan_id,null)
  await inspect()
  assert.equal(await page.locator('#mp-method,'+a('History')).count(),0)
  await close()
  const p=await post(act('selectPlan'),'/select')
  assert.equal(p.selected_plan_id,'metal-dft')
  await go(1)
  const casscf=p.plans.findIndex(x=>x.id==='metal-casscf')
  assert.ok(casscf>=0)
  await key(act('focus')+'[data-i="'+casscf+'"]')
  await inspect()
  assert.equal(await page.locator('#mp-method,'+a('History')).count(),0)
  assert.match(await text('#ms-summary'),/多参考方案仅供规划/)
  await close()
  await go(2)
  const empty=await post(a('History'),root+'history')
  assert.equal(empty.history.length,0)
  assert.equal(await page.locator('#mp-delta').count(),0)
  await close()
  await inspect(3)
  assert.equal(await page.inputValue('#mp-method'),'')
  assert.ok(await el(a('RunPreview')).isDisabled())
  await page.selectOption('#mp-method',method)
  await post(a('RunPreview'),root+'run-preview',422)
  await ready()
  assert.match(await text('#mp-feedback'),/准备包/)
  assert.ok(await el(a('Export')).isVisible())
  await key(a('Edit'))
  await page.selectOption('#ms-second','1')
  const sheet=await worksheet()
  await key('#ms-confirm','Space')
  const first=await preview(method==='pbe'?'pbe0':'pbe')
  assert.equal(first.ready,true)
  assert.notEqual(first.preview_id,sheet.preview_id)
  assert.equal(latest(root+'run-preview').worksheet_id,sheet.preview_id)
  assert.deepEqual(latest(root+'run-preview'),{...latest(root+'preview'),method:first.method,worksheet_id:sheet.preview_id})
  await key('#mp-proof summary')
  await shot('metal-conditions')
  await key('#mp-confirm','Space')
  const stale=runBody(first)
  const [back]=await Promise.all([revocation(first),key(a('RunBack'))])
  assert.equal(back.status(),200)
  assert.deepEqual(latest(root+'run-revoke'),{preview_id:first.preview_id})
  assert.ok(!await el('#ms-confirm').isChecked())
  assert.equal(await page.locator('#mp-confirm').count(),0)
  let releaseDenied,deniedPermit
  // The forged attempt below is deliberately limited to the synthetic worker.
  if(!real) {
    assert.equal((await direct(p,'run',stale)).status(),409)
    await close()
    await inspect()
    const no=await preview()
    deniedPermit=no
    assert.equal((await direct(p,'run',{...runBody(no),confirmed:false})).status(),403)
    // Delay the real 409 until the listener for the next permit is active.
    const captured=page.waitForRequest(r=>r.url().endsWith(root+'run-revoke')&&
      r.method()==='POST'&&r.postDataJSON().preview_id===no.preview_id)
    const delayed=new Promise(resolve=>{releaseDenied=resolve})
    await page.route('**'+root+'run-revoke',async route=>{
      const reply=await route.fetch()
      await delayed
      await route.fulfill({response:reply})
    },{times:1})
    await Promise.all([captured,key(a('RunBack'))])
    assert.deepEqual(latest(root+'run-revoke'),{preview_id:no.preview_id})
  }
  assert.equal(launches(),0)
  // Release a genuine late permit after the user has already abandoned the request.
  let resume,notify
  const gate=new Promise(resolve=>{resume=resolve}),issued=new Promise(resolve=>{notify=resolve})
  await page.route('**'+root+'run-preview',async route=>{
    const reply=await route.fetch()
    notify(await reply.json())
    await gate
    await route.fulfill({response:reply})
  },{times:1})
  await page.selectOption('#mp-method',method)
  await key(a('RunPreview'))
  const late=await issued
  await key(a('Stop'))
  const revoked=revocation(late)
  if(deniedPermit) {
    const denied=revocation(deniedPermit)
    releaseDenied()
    assert.equal((await denied).status(),409)
  }
  resume()
  assert.equal((await revoked).status(),200)
  assert.equal(latest(root+'run-revoke').preview_id,late.preview_id)
  assert.equal(await page.locator('#mp-confirm,#ms-confirm').count(),0)
  await worksheet()
  await page.route('**'+root+'run-preview',async route=>{
    const reply=await route.fetch()
    await route.fulfill({response:reply,json:{...await reply.json(),expires_in:2}})
  },{times:1})
  const short=await preview()
  const expired=revocation(short)
  await key('#mp-confirm','Space')
  assert.equal((await expired).status(),200)
  assert.equal(latest(root+'run-revoke').preview_id,short.preview_id)
  assert.equal(await page.locator('#mp-confirm').count(),0)
  assert.match(await text('#mp-feedback'),/过期/)
  const fresh=await preview()
  await shot('metal-authorize')
  assert.equal(launches(),0)
  if(!real) {
    const job=await run(fresh)
    const cancel=await post(a('Cancel'),root+'cancel')
    assert.equal(cancel.id,job.id)
    assert.equal(latest(root+'cancel').run_id,job.metal_run_id)
    await page.waitForSelector('.mp-record')
    assert.match(await text('#mp-history'),/已取消/)
    assert.equal(await page.locator(a('Read')+',#mp-delta').count(),0)
    await close()
    await inspect()
  }
  await narrow()
  const chosen=real?fresh:await preview()
  await shot('metal-authorize-dark')
  const job=await run(chosen)
  assert.equal(job.project_id,p.id)
  await page.waitForSelector('#mp-progress')
  // Leave the monitor. A confirmed job outlives its dialog. Even if the
  // worker has already finished, select this same run, never a cached one.
  await close()
  const history=await post(a('History'),root+'history')
  if(history.active) {
    assert.equal(history.active.id,job.id)
    assert.equal(history.active.metal_run_id,job.metal_run_id)
    await shot('metal-progress-dark')
  } else {
    assert.equal(history.history.find(r=>r.run_id===job.metal_run_id)?.status,'success')
    await el(a('Read')+'[data-run="'+job.metal_run_id+'"]').focus()
  }
  const timeout=real?1850000:25000
  const reply=history.active?await Promise.race([response('result',timeout),
    page.waitForSelector('#mp-history [role=alert],#mp-history .mp-record',{timeout}).then(async()=>{
      assert.fail('Pair was not accepted: '+await text('#mp-history'))
    })]):(await Promise.all([response('result'),page.keyboard.press('Enter')]))[0]
  assert.equal(reply.status(),200)
  const result=await reply.json()
  assert.equal(result.run_id,job.metal_run_id)
  await checkResult(result)
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  await shot('metal-complete')
  await key(a('Refresh'))
  await page.waitForSelector(a('Read'))
  assert.equal(await page.locator(a('Read')).count(),1)
  await close()
  await unchanged(p)
  assert.equal(launches(),real?1:2)
  assert.ok(writes.every(w=>w.path==='/api/projects'||w.path.endsWith('/select')||w.path.includes(root)))
  if(!real) assert.equal((await direct(p,'run',runBody(chosen))).status(),409)
  console.log('PASS',type,'single-use execution, fixed M5−M1 direction, explicit method, expiry and history;',real?'real PySCF':'synthetic run and cancellation')
  let old
  if(!real) {
    // A normal reload must release BOTH permits, even with the confirmation ticked.
    const sheetBefore=await inspect(),before=runBody(await preview())
    await key('#mp-confirm','Space')
    await page.reload()
    await page.waitForSelector('#generate')
    assert.equal((await direct(p,'run',before)).status(),409)
    const oldSheet={...latest(root+'preview'),preview_id:sheetBefore.preview_id,confirmed:true}
    assert.equal((await direct(p,'export',oldSheet)).status(),409)
    assert.equal(launches(),2)
    // Keep two unused permissions in this test client through a real service restart.
    const body=latest(root+'preview')
    const sheet=await direct(p,'preview',body)
    assert.equal(sheet.status(),200)
    const q={...body,method,worksheet_id:(await sheet.json()).preview_id}
    const v=await direct(p,'run-preview',q)
    assert.equal(v.status(),200)
    old={...q,preview_id:(await v.json()).preview_id,confirmed:true}
  }
  return {p,runId:job.metal_run_id,result,old}
}
