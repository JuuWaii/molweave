// Real local project, preview, recovery, merge, and exports. Only the providers
// in offline_service.py are synthetic. The network is blocked on both sides.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const all=['crossref','europe_pmc','openalex','cnjournals','cn_crossref','doaj','cn_doaj']
const sample='water dimer\n有机化学'
const topic='/literature',preview=topic+'/preview',restore=topic+'/restore'
const key='#openalex-key',consent='#search-consent',budget='#article-wait'
const control=s=>'[name=provider][value="'+s+'"]'

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})=>{
  const slow=env.MW_WEB_SLOW_ARTICLES==='1'
  if(slow) page.setDefaultTimeout(30000)
  const count=s=>page.locator(s).count(),value=s=>page.inputValue(s)
  const nsend=()=>writes.filter(w=>w.path.endsWith(topic)).length
  const hit=(s,index)=>`${index===undefined?'.last-query':'.search-history'} ${act('sourceRestore')}[data-source="${s}"]${index===undefined?'':'[data-i="'+index+'"]'}`
  const press=(s,k='Enter')=>el(s).press(k)
  const snap=async(s,name)=>{
    await el(s).evaluate(t=>t.scrollIntoView({block:'center'}))
    await shot('article-'+name)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog[open]',{state:'detached'})
  }
  const history=async()=>{
    if(!await count('.search-history[open]')) await press('.search-history>summary')
  }
  const pick=async list=>{
    for(const k of all) await page.setChecked(control(k),list.includes(k))
  }
  const restored=async(p,s,index)=>{
    const i=index??p.search_history.length-1,r=p.search_history[i]
    if(index!==undefined) await history()
    const before=writes.length
    const [reply]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(restore)),press(hit(s,index))])
    const data=await reply.json()
    assert.equal(reply.status(),200,data.error)
    await page.waitForSelector('#article-restored')
    assert.equal(writes.length,before+1)
    assert.deepEqual(latest(restore),{plan_id:p.selected_plan_id,updated_at:p.updated_at,index:i,source:s})
    assert.deepEqual(await page.locator('[name=provider]:checked').evaluateAll(v=>v.map(x=>x.value)),[s])
    assert.equal(await value('#terms'),r.terms.join('\n'))
    assert.equal(await value('#query-period'),'custom')
    for(const k of ['date-from','date-to','limit']) assert.equal(await value('#'+k),String(r[k.replace('-','_')]))
    assert.equal(await value('#query-page'),String(r.page))
    assert.equal(await value('#journal-issn'),r.journal_issn||'')
    assert.equal(await value(budget),'10')
    assert.ok(await el(budget).isEnabled())
    assert.equal(await count(key+','+consent+','+act('searchOnce')),0)
    return data
  }
  const review=async(seconds=10)=>{
    const n=nsend(),v=await post(act('previewQuery'),preview)
    assert.equal(nsend(),n)
    assert.equal(latest(preview).wait_seconds,seconds===30?30:undefined)
    assert.equal(v.wait_seconds,seconds)
    assert.equal(await value(budget),String(seconds))
    assert.match(await page.innerText('.article-wait-preview'),new RegExp(seconds+' 秒'))
    assert.ok(!JSON.stringify(v.queries).includes('wait_seconds'))
    assert.ok(!await page.isChecked(consent))
    assert.ok(await el(act('searchOnce')).isDisabled())
    return v
  }
  const submit=async v=>{
    await page.check(consent)
    const before=nsend(),start=Date.now()
    const p=await post(act('searchOnce'),topic)
    if(slow&&before<2){
      const elapsed=Date.now()-start
      assert.ok(elapsed>=10500)
      console.log('PASS',type,v.wait_seconds,'s budget, simulated delayed EOF',elapsed,'ms')
    }
    assert.equal(nsend(),before+1)
    assert.equal(latest(topic).wait_seconds,v.wait_seconds===30?30:undefined)
    assert.equal(latest(topic).preview_id,v.preview_id)
    const r=p.search_history.at(-1)
    assert.equal(r.wait_seconds,v.wait_seconds)
    assert.deepEqual(r.queries,v.queries)
    assert.ok(!Object.hasOwn(r,'openalex_api_key'))
    return p
  }
  if(reopen) {
    await press(act('history'))
    await wait()
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    await restored(reopen,'crossref',1)
    const v=await review()
    assert.deepEqual(v.queries,reopen.search_history[1].queries)
    assert.equal(nsend(),0)
    await close()
    await restored(reopen,'openalex',2)
    assert.equal(await value('#journal-issn'),'1234-5679')
    await close()
    assert.equal(nsend(),0)
    console.log('PASS',type,'reopened extended and ISSN history at original page, default wait and no reused approval')
    await restored(reopen,'crossref',1)
    await page.fill('#terms','draft on original project')
    await page.selectOption(budget,'30')
    await review(30)
    await page.route(base+'/api/projects/'+reopen.id+topic,route=>route.fulfill({
      status:409,json:{error:'模拟项目已更新'}
    }),{times:1})
    await page.check(consent)
    await post(act('searchOnce'),topic,409)
    assert.equal(nsend(),1)
    assert.equal(await count(consent+','+act('searchOnce')),0)
    assert.equal(await value(budget),'10')
    assert.equal(await value('#terms'),'draft on original project')
    await close()
    await press(act('new'))
    const next=await plan('水二聚体','binding-wb97xd')
    assert.notEqual(next.id,reopen.id)
    await go(4)
    assert.equal(await count(act('sourceRestore')),0)
    await post(act('lookup'),preview)
    assert.notEqual(await value('#terms'),'draft on original project')
    assert.equal(await value(budget),'10')
    assert.ok(!await page.isChecked(consent))
    assert.equal(nsend(),1)
    await close()
    console.log('PASS',type,'stale submit retains editable text, discards consent and extended wait, new project isolated')
    return
  }
  const initial=await plan('水二聚体','hf-sto3g')
  await go(4)
  await post(act('lookup'),preview)
  assert.match(await page.innerText('#term-tip'),/分子式.*通用名/)
  await page.fill('#terms','H4O2\nC8H16LiO4')
  const formula=await review()
  assert.match(formula.warnings.join(' '),/分子式.*不能唯一/)
  await press(act('termOpen'))
  await press(act('termBrowse'))
  await page.fill('#term-find','12-crown-4')
  assert.match(await page.innerText('#term-matches'),/12-冠-4/)
  assert.equal(await value('#terms'),'H4O2\nC8H16LiO4')
  assert.equal(nsend(),0)
  await press(act('termOpen'))
  await page.fill('#terms',sample)
  await pick(all)
  await page.fill('#limit','8')
  await page.selectOption('#query-period','custom')
  await page.fill('#date-from','2025-01-01')
  await page.fill('#date-to','2026-12-24')
  await page.check('#include-partial-dates')
  await page.check('#openalex-journals-only')
  assert.ok(await el(budget).isDisabled())
  const many=await review()
  const first=await submit(many)
  const row=first.search_history.at(-1)
  assert.equal(row.providers.find(r=>r.source==='crossref').status,'timeout')
  assert.equal(row.providers.find(r=>r.source==='europe_pmc').status,'empty')
  assert.ok(row.providers.find(r=>r.source==='cn_crossref').date_stats.partial>0)
  assert.ok(row.added>0)
  assert.equal(await count('.last-query '+act('sourceRestore')),7)
  assert.match(await page.innerText('.last-query'),/超时/)
  await snap('.last-query','mixed')
  const selectedTitle=()=>el('article.ref:has([data-book]) label strong').innerText()
  const picked=await selectedTitle()
  await el('[data-book]').check()
  await post(act('lookup'),preview)
  await page.fill('#terms','LOCAL EDIT ONLY')
  await page.selectOption('#query-page','3')
  await close()
  for(const s of all) {
    const info=await restored(first,s)
    assert.equal(Boolean(info.options.include_partial_dates),s.startsWith('cn'))
    assert.equal(Boolean(info.options.openalex_journals_only),s==='openalex')
    assert.match(await page.innerText('#article-restored'),/已移除/)
    const v=await review()
    assert.deepEqual(v.queries,[row.queries.find(q=>q.source===s)])
    await page.check(consent)
    await page.selectOption(budget,'30')
    assert.equal(await count(consent),0)
    assert.deepEqual((await review(30)).queries,v.queries)
    if(s==='openalex') {
      await post('#alex-mode',preview)
      const field=await el(key).elementHandle()
      await page.fill(key,'TEST-ONLY-NOT-SENT')
      await page.check(consent)
      await page.check(control('doaj'))
      assert.equal(await count(key+','+consent),0)
      assert.equal(await field.evaluate(x=>x.value),'')
      await field.dispose()
      assert.equal(await value(budget),'10')
      assert.match(await page.innerText('#article-wait-note'),/已取消延长/)
      await press(act('sourceBack'))
      assert.equal(await value('#terms'),'LOCAL EDIT ONLY')
      assert.equal(await value('#query-page'),'3')
    }
    await close()
    assert.ok(await count(hit(s)+':focus'))
  }
  assert.equal(nsend(),1)
  assert.equal(await count('[data-book]:checked'),1)
  console.log('PASS',type,'seven exact single-source previews in both modes, filtered dates, temporary key cleared, unsent draft and book choice')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await snap('.last-query','mobile')
  await restored(first,'crossref')
  await snap('#article-restored','restore')
  await page.selectOption(budget,'30')
  await snap(budget,'wait')
  const extended=await review(30)
  await snap('.article-wait-preview','preview')
  const second=await submit(extended)
  const added=second.search_history[1]
  assert.equal(added.added,1)
  assert.equal(added.providers.length,1)
  assert.equal(added.providers[0].status,'ok')
  assert.equal(first.literature.length+1,second.literature.length)
  assert.ok(first.literature.every(r=>second.literature.some(x=>x.id===r.id)))
  await press(act('selectedBooks'))
  assert.equal(await count('[data-book]:checked'),1)
  assert.equal(await selectedTitle(),picked)
  await press(act('selectedBooks'))
  assert.match(await page.innerText('.last-query'),/上限 30 秒/)
  await snap('.last-query','merged')
  await history()
  await press('.search-history '+act('repeatQuery')+'[data-i="1"]')
  assert.equal(await value(budget),'10')
  await press(act('undoQuery'))
  assert.equal(await value('#terms'),'LOCAL EDIT ONLY')
  assert.equal(await value('#query-page'),'3')
  await close()
  console.log('PASS',type,'320px dark, crossref timeout then one synthetic 30s transport success, earlier candidates unchanged')

  // A filtered journal and exact page must survive both history entry points.
  await restored(second,'crossref',0)
  await pick(['crossref','openalex','doaj'])
  await press(act('issnOpen'))
  await page.fill('#journal-issn','1234-5679')
  await page.selectOption('#query-page','2')
  const batch=await review()
  const serial=await submit(batch)
  assert.equal(serial.search_history[2].journal_issn,'1234-5679')
  for(const s of ['crossref','openalex','doaj']) {
    await restored(serial,s,2)
    const v=await review()
    assert.deepEqual(v.queries,[batch.queries.find(q=>q.source===s)])
    await page.selectOption(budget,'30')
    await page.selectOption('#query-page','3')
    assert.equal(await value(budget),'10')
    await page.selectOption('#query-page','2')
    await page.selectOption(budget,'30')
    await review(30)
    await page.check(consent)
    await el(budget).evaluate(e=>e.value='10')
    await click(act('searchOnce'))
    await wait()
    assert.equal(nsend(),3)
    assert.equal(await count(consent),0)
    await close()
  }
  console.log('PASS',type,'ISSN with three providers, page two, wait change invalidates consent even without input event')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  const url=base+'/api/projects/'+initial.id+restore
  for(const stale of [true,false]) {
    await page.route(url,async route=>{
      if(stale) return route.fulfill({status:409,json:{error:'模拟失效'}})
      const raw=await route.fetch({maxRedirects:0}),data=await raw.json()
      data.options.page=4
      await route.fulfill({json:data})
    },{times:1})
    await history()
    await press(hit('crossref',0))
    await page.waitForSelector('#restore-progress [role=alert]')
    assert.equal(await count(consent),0)
    await press(act('sourceBack'))
    assert.equal(await value('#terms'),'LOCAL EDIT ONLY')
    assert.equal(await value('#query-page'),'3')
    await close()
  }
  let start,release,finish
  const seen=new Promise(done=>{start=done}),pending=new Promise(done=>{release=done}),end=new Promise(done=>{finish=done})
  await page.route(url,async route=>{
    const reply=await route.fetch({maxRedirects:0})
    start()
    await pending
    try {await route.fulfill({response:reply})} catch {/* The editor aborted this request. */}
    finally {finish()}
  },{times:1})
  const n=writes.length
  try {
    await history()
    await el(hit('crossref',0)).evaluate(button=>{button.click();button.click()})
    await page.waitForSelector('#restore-progress')
    await seen
    await close()
    await press(act('doiOpen'))
    await page.fill('#doi-input','10.5555/test-stored')
  } finally {release()}
  await end
  assert.equal(writes.length,n+1)
  assert.equal(await count(budget+','+key),0)
  assert.equal(await value('#doi-input'),'10.5555/test-stored')
  await close()
  console.log('PASS',type,'409 and changed response blocked, cancellation and stale double click cannot overwrite DOI editor')
  await restored(serial,'crossref',0)
  await page.fill('#terms','limit test')
  await page.check(control('cn_crossref'))
  const limited=await submit(await review())
  assert.deepEqual(limited.search_history.at(-1).providers.map(p=>p.status),['rate_limited','skipped'])
  assert.match(await page.innerText('.last-query'),/限流[^]*未请求/)
  assert.equal(await count('.last-query '+act('nextQuery')),0)
  await snap('.last-query','limited')
  assert.equal(nsend(),4)
  const saved=await post(act('saveLibrary'),'/bibliography')
  assert.equal(saved.selected_bibliography_ids.length,1)
  const download=async(sel,name)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),click(sel)])
    const file=path.join(work,type+'-'+name)
    await d.saveAs(file)
    await wait()
    assert.ok(fs.statSync(file).size>0)
  }
  for(const ext of ['ris','enw','csl.json'])
    await download(act('bibliography')+'[data-ext="'+ext+'"]','bibliography.'+ext)
  await download(act('export'),'article.zip')
  execFileSync(python,['-B','-c',`import json,sys,zipfile
from pathlib import Path
folder,tag=Path(sys.argv[1]),sys.argv[2]+'-'
with zipfile.ZipFile(folder/(tag+'article.zip')) as z:
    assert not z.testzip()
    for ext in ('ris','enw','csl.json'):
        name='bibliography.'+ext
        assert z.read('bibliography/'+name)==(folder/(tag+name)).read_bytes()
    history=json.loads(z.read('metadata/searches.json'))
    assert [r.get('wait_seconds') for r in history]==[10,30,10,10]
    assert history[2]['journal_issn']=='1234-5679' and history[2]['page']==2
    assert 'references/references.csl.json' not in z.namelist()
    for name in ('report.md','report.html'):
        report=z.read(name).decode()
        assert all(word in report for word in ('10 秒','30 秒','超时','限流','未发送'))
    for name in z.namelist():
        assert b'TEST-ONLY-NOT-SENT' not in z.read(name)
`,work,type],{env})
  console.log('PASS',type,'synthetic 429 and sibling not sent, budget history, ordinary RIS, ENW and CSL-JSON match archive')
  return saved
}
