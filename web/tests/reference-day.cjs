// Only the service's calendar clock and upstream metadata are synthetic.
// The page, state transitions, persisted records, projections and ZIP are real.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const {checkpoint,requestReport}=require('./project-comparison.cjs')
const leap='2028-02-29',next='2028-03-01'
const setDay=(env,day)=>fs.writeFileSync(env.MOLWEAVE_HOME+'-day.txt',day,'ascii')
const dayHeader='x-molweave-reference-day'

module.exports=async context=>{
  const {page,el,click,go,wait,shot,resize,post,plan,writes,act,base,type,reopen,python,work,env}=context
  const enter=s=>el(s).press('Enter')
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const snap=async name=>{
    await el('#reference-day').evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('reference-day-'+name)
  }
  const refresh=act('refreshReferences'),preview='/literature/preview'
  const calls=()=>writes.filter(w=>w.path.endsWith('/literature')).length
  const received=async day=>{
    const result=await page.request.get(base+'/api/reference-day')
    assert.equal(result.status(),200)
    assert.match(result.headers()['cache-control'],/no-store/)
    assert.deepEqual(await result.json(),{as_of:day,window_start:day===leap?'2026-02-28':'2026-03-01'})
  }
  const summary=async day=>{
    const range=day===leap?'2026-02-28 至 2028-02-29':'2026-03-01 至 2028-03-01'
    assert.equal(await page.innerText('#reference-day>summary'),'核对日 '+day+' · 近两年 '+range)
    if(!await el('#reference-day[open]').count()) await enter('#reference-day>summary')
    const text=await page.innerText('#reference-day')
    assert.match(text,/检索（记录 1）· 2025-01-01 至 2028-03-01/)
    assert.match(text,/2 月 29 日回推至 2 月 28 日/)
    assert.match(text,/SCIE.*JCR JIF.*中科院/)
  }
  const records=p=>p.literature.filter(r=>r.doi?.startsWith('10.5555/mw-test-date-'))
  const boundary=(p,day)=>{
    const rows=records(p)
    assert.equal(rows.length,5)
    assert.deepEqual(rows.filter(r=>r.in_window).map(r=>r.date).sort(),
      day===leap?['2026-02-28','2026-03-01']:['2026-03-01','2028-03-01'])
    assert.ok(rows.filter(r=>r.date.length<10).every(r=>r.in_window===false&&r.date_status.includes('日期不完整')))
  }
  if(reopen) {
    await received(leap)
    await enter(act('history'))
    await enter(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    await summary(leap)
    const after=await checkpoint(context,async()=>(await page.request.get(base+'/api/projects/'+reopen.id)).json(),leap)
    assert.deepEqual(after.snapshot.files,reopen.files)
    assert.deepEqual(after.project,reopen.leapProject)
    assert.equal(calls(),0)
    console.log('PASS cold restart on leap day, unchanged complete project files and saved report')

    // Start with an eligible ordinary bundled example on the same fixture date as CSL.
    const eligibleDay='2026-12-21'
    setDay(env,eligibleDay)
    await click(act('new'))
    await plan('水二聚体','binding-wb97xd')
    await go(4)
    await click(act('verified'))
    await click('input[data-ref]')
    const strict=await checkpoint(context,()=>post(act('saveRefs'),'/references'),eligibleDay)
    assert.equal(strict.project.selected_literature_ids.length,1)
    setDay(env,'2030-03-01')
    const [stale]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/references.csl.json')),click(act('references'))])
    assert.equal(stale.status(),409)
    assert.equal(stale.request().headers()[dayHeader],eligibleDay)
    await wait()
    await enter(refresh)
    await wait()
    assert.match(await page.innerText('.reference-day'),/有 1 条已选文献不符合/)
    assert.equal(await el(act('references')).count(),0)
    await click(act('pending'))
    assert.match(await page.innerText('.literature'),/原已选 · 当前不符合/)
    await click(act('verified'))
    assert.ok(await el(act('export')).isDisabled())
    const expired=await strict.verify('2030-03-01')
    assert.deepEqual(expired.selected_literature_ids,strict.project.selected_literature_ids)
    const selectedId=expired.selected_literature_ids[0]
    assert.equal(expired.literature.find(r=>r.id===selectedId).in_window,false)
    setDay(env,eligibleDay)
    await enter(refresh)
    await wait()
    assert.equal(await page.locator('input[data-ref]:checked').count(),1)
    await strict.verify(eligibleDay)
    setDay(env,'2030-03-01')
    await enter(refresh)
    await wait()
    await enter(act('new'))
    assert.equal(await el('dialog[open]').count(),0,'crossing the window is not a user edit')
    await strict.verify('2030-03-01')
    assert.equal(calls(),0)
    console.log('PASS stale strict CSL blocked, saved ID retained through expiry and return, no false edit on leaving')
    return
  }

  await received(next)
  const p=await plan('水二聚体','hf-sto3g')
  await go(4)
  await enter('#reference-day>summary')
  assert.match(await page.innerText('#reference-day'),/暂无主题检索/)
  const first=await post(act('lookup'),preview)
  assert.equal(first.date_to,next)
  await page.fill('#terms','calendar check\n有机化学')
  for(const id of ['crossref','europe_pmc']) await page.uncheck('[name=provider][value='+id+']')
  await page.check('[name=provider][value=cn_crossref]')
  await page.selectOption('#query-period','custom')
  await page.fill('#date-from','2025-01-01')
  await page.fill('#date-to',next)
  await post(act('previewQuery'),preview)
  await page.check('#search-consent')
  const saved=await checkpoint(context,()=>post(act('searchOnce'),'/literature'),next)
  boundary(saved.project,next)
  await summary(next)
  await snap('desktop')

  const uri=base+'/api/projects/'+p.id
  const update=async()=>{
    const [r]=await Promise.all([page.waitForResponse(r=>r.url()===uri&&r.request().method()==='GET'),enter(refresh)])
    await wait()
    assert.ok(await el(refresh+':focus').count())
    return r.json()
  }
  await post(act('lookup'),preview)
  await page.fill('#terms','保留原词\n有机化学')
  await close()
  setDay(env,leap)
  await received(leap)
  const [rejected,problem]=await Promise.all([
    page.waitForResponse(r=>r.url()===uri+'/export'),post(act('export'),'/export',409)
  ])
  assert.equal(rejected.request().headers()[dayHeader],next)
  assert.match(problem.error,/核对日.*变化/)
  await summary(next)
  const leapProject=await saved.verify(leap)
  boundary(leapProject,leap)
  assert.deepEqual(leapProject.search_history,saved.project.search_history)
  console.log('PASS stale report blocked with 409 and full leap-day projections, inclusive boundaries and partial dates')

  // Leave three simultaneous drafts in the same workspace.
  const box=page.locator('article.ref').filter({hasText:'Synthetic calendar example 2026-03-01'}).locator('[data-book]')
  await box.check()
  const title='#book-editor [name=title]'
  await enter(act('bookManual'))
  await page.fill(title,'本机手填未保存')
  await close()
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await page.route(uri,route=>route.fulfill({json:{...leapProject,updated_at:'other revision'}}),{times:1})
  await update()
  assert.match(await page.innerText('#notice'),/已保留本页草稿/)
  await summary(next)
  assert.deepEqual(await update(),leapProject)
  await summary(leap)
  assert.match(await page.innerText('#reference-note'),/已按 2028-02-29 核对。相比 2028-03-01，1 条进入日期范围，1 条移出/)
  assert.ok(await box.isChecked())
  await snap('dark-320')
  await enter(act('bookManual'))
  assert.equal(await page.inputValue(title),'本机手填未保存')
  await close()
  const problemDraft=await post(act('lookup'),preview,422)
  assert.match(problemDraft.error,/结束日期不得晚于今天/)
  assert.equal(await page.inputValue('#terms'),'保留原词\n有机化学')
  assert.equal(await page.inputValue('#date-from'),'2025-01-01')
  assert.equal(await page.inputValue('#date-to'),next)
  assert.equal(await el('#search-consent').count(),0)
  await page.selectOption('#query-period','2y')
  assert.match(await page.innerText('#query-fixed-dates'),/2026-02-28 至 2028-02-29/)
  await close()
  await box.uncheck()
  await saved.verify(leap)
  console.log('PASS conflicting revision rejected, keyboard refresh preserves book, selection and date drafts at 320 px')

  // A second change is caught even if the page remains open throughout.
  await click(act('verified'))
  const rank='[name=rank][value=Q1]'
  await page.uncheck(rank)
  setDay(env,next)
  await post(act('saveRefs'),'/references',409)
  assert.deepEqual(await update(),saved.project)
  assert.ok(!await page.isChecked(rank))
  await page.check(rank)
  await summary(next)
  await saved.verify(next)
  const same=await post(act('lookup'),preview)
  assert.equal(same.date_to,leap)
  assert.equal(same.date_from,'2026-02-28')
  assert.deepEqual(same.terms,['保留原词','有机化学'])
  assert.ok(!await page.isChecked('#search-consent'))
  assert.match(await page.innerText('#query-fixed-dates'),/2026-02-28 至 2028-02-29/)
  await close()
  // Exercise the same verified rollover path as the long refinement job.
  setDay(env,leap)
  assert.deepEqual(await update(),leapProject)
  setDay(env,next)
  const attempts=writes.filter(w=>w.path.endsWith('/export')).length
  const [download,response]=await Promise.all([page.waitForEvent('download'),requestReport(context,next)])
  assert.equal(writes.filter(w=>w.path.endsWith('/export')).length,attempts+2)
  assert.equal(response.status(),200)
  assert.equal(response.request().headers()[dayHeader],next)
  const zip=path.join(work,type+'-reference-day.zip')
  await download.saveAs(zip)
  await wait()
  execFileSync(python,['-B','-c',`import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    assert json.loads(z.read('metadata/project.json'))['reference_window']=={'as_of':'2028-03-01','window_start':'2026-03-01'}
    for name in ('report.md','report.html'):
        # Markdown escapes hyphens in text, HTML renders them directly.
        text=z.read(name).decode()
        if name=='report.md':
            text=text.replace(chr(92)+'-', '-')
        assert '文献核对日 2028-03-01' in text and '2026-03-01 至 2028-03-01' in text
    history=json.loads(z.read('metadata/searches.json'))
    assert len(history)==1 and history[0]['date_from']=='2025-01-01' and history[0]['date_to']=='2028-03-01'
    assert history[0]['terms']==['calendar check','有机化学']
    assert not any('本机手填未保存'.encode() in z.read(n) or '保留原词'.encode() in z.read(n) for n in z.namelist())`,zip],{env})
  await saved.expectReport(response,zip)
  assert.deepEqual(await saved.verify(next),saved.project)
  assert.equal(calls(),1)
  console.log('PASS stale strict save rejected, fresh export audited, one explicitly authorized fixture query')
  return {id:p.id,files:saved.snapshot.files,leapProject}
}
module.exports.seed=(env,reopen)=>setDay(env,reopen?leap:next)
