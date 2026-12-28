// Local catalog and persistence are real. The two external journal indexes
// use offline_service.py fixtures. No account or network access is needed.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,boot,reopen})=>{
  const j=n=>act('journals'+n),api='/journals/',fav=api+'favorites/',list=fav+'list',add=fav+'add',del=fav+'remove'
  const local=api+'local',oa=api+'preview',cr=api+'crossref/preview',lookup=api+'lookup',cross=api+'crossref/lookup'
  const name='#journal-name',budget='#journal-wait',consent='#journals-consent',key='#openalex-key'
  const panel='#journals-saved',notice=panel+'-status',status='#journals-status',results='.jf-results'
  const issn='#journal-issn',term='#terms',article='/literature',preview=article+'/preview'
  const store=path.join(env.MOLWEAVE_HOME,'journal-favorites.json')
  const count=s=>page.locator(s).count(),times=s=>writes.filter(w=>w.path.endsWith(s)).length
  const saved=code=>j('Save')+`[data-code="${code}"]`,pick=code=>j('Pick')+`[data-issn="${code}"]`
  const action=(code,op)=>j(op)+`[aria-label*="${code}"]`
  const press=(s,k='Enter')=>el(s).press(k)
  const inspect=async p=>await (await fetch(base+'/api/projects/'+p.id)).json()
  const capture=async(s,id)=>{
    await el(s).evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('favorites-'+id)
  }
  const open=async()=>{
    const book=await post(j('Open'),list)
    await page.waitForFunction(n=>document.querySelector('[data-act=journalsSaved]')?.textContent.includes(n+' / 24'),book.items.length)
    assert.equal(await page.inputValue(budget),'10')
    assert.equal(await count(key+','+consent+','+results),0)
    return book
  }
  const draft=async()=>{
    await go(4)
    await post(act('lookup'),preview)
    await page.fill(term,'LOCAL-TOPIC\nmaterials')
    await page.selectOption('#query-period','5y')
    await page.fill('#limit','11')
    await page.selectOption('#query-page','3')
  }
  const first='1000-3290',paper='0317-8471',online='1234-5679',oaCode='2041-1723'
  if(reopen){
    await click(act('history'))
    await wait()
    await click(act('open')+`[data-i="${boot.projects.findIndex(p=>p.id===reopen.p.id)}"]`)
    await wait()
    await draft()
    const book=await open()
    assert.deepEqual(book.items,reopen.items)
    assert.notEqual(book.revision,reopen.revision)
    await click(j('Saved'))
    assert.match(await page.innerText(panel),/保存于 \d{4}-\d\d-\d\d · MolWeave/)
    assert.equal(await count(action(online,'Use')),1)
    assert.equal(await page.inputValue(issn),'')
    assert.equal(await page.inputValue(name),'')
    assert.deepEqual(await inspect(reopen.p),reopen.p)
    assert.equal(times(add)+times(del)+times(cross)+times(lookup)+times(article),0)
    return console.log('PASS',type,'new port/server/browser, same snapshots, no previous query or approval')
  }

  const p=await plan('水二聚体','hf-sto3g'),plan_id=p.selected_plan_id
  const project=base+'/api/projects/'+p.id,example='Synthetic A & B'
  const fake='TEST-OPENALEX-ONLY-0001'
  const verifyDraft=async(code='',pageNum='3')=>{
    assert.equal(await page.inputValue(issn),code)
    assert.equal(await page.inputValue(term),'LOCAL-TOPIC\nmaterials')
    assert.equal(await page.inputValue('#limit'),'11')
    assert.equal(await page.inputValue('#query-period'),'5y')
    assert.equal(await page.inputValue('#query-page'),pageNum)
    assert.equal(times(article),0)
  }
  const double=async(s,suffix)=>{
    const before=times(suffix)
    const [res]=await Promise.all([page.waitForResponse(r=>r.url()===project+suffix),
      el(s).evaluate(b=>{b.click();b.click()})])
    const d=await res.json()
    assert.equal(res.status(),200,JSON.stringify(d))
    assert.equal(times(suffix),before+1)
    return d
  }
  const save=async(code,source,editions=[])=>{
    const result=await double(saved(code),add)
    await page.waitForFunction(code=>document.querySelector('#journals-saved-status').textContent.includes('已存常用 '+code),code)
    const req=latest(add),item=result.items[0]
    assert.deepEqual(Object.keys(req).sort(),['issn','plan_id','result_id','revision','row_id'])
    assert.equal(req.issn,code)
    assert.equal(req.plan_id,plan_id)
    assert.equal(item.issn,code)
    assert.equal(item.source,source)
    assert.deepEqual(item.editions,editions)
    assert.equal(await count(saved(code)),0)
    assert.match(await page.innerText(results),/已存常用/)
    await verifyDraft()
    return result
  }
  const prepare=async(input,seconds,endpoint=cr)=>{
    const n=times(cross)+times(lookup)
    await page.fill(name,input)
    await page.selectOption(budget,String(seconds))
    const view=await post(j(endpoint===cr?'Crossref':'Preview'),endpoint)
    assert.equal(times(cross)+times(lookup),n)
    assert.equal(view.wait_seconds,seconds)
    assert.ok(!await page.isChecked(consent))
    assert.ok(await el(j('Lookup')).isDisabled())
    assert.ok((await page.innerText('#journals-content')).includes('本次最多 '+seconds+' 秒'))
    assert.ok(!/wait_seconds|with_favorites|LOCAL-TOPIC/.test(view.queries[0].url))
    return view
  }
  const confirm=async(view,code=200)=>{
    const suffix=view.sources[0]==='openalex'?lookup:cross
    await press(consent,'Space')
    const data=await post(j('Lookup'),suffix,code)
    await page.waitForSelector('#journal-finder[aria-busy=false]')
    assert.equal(await count(key+','+consent),0)
    assert.equal(await page.inputValue(budget),'10')
    assert.deepEqual(latest(suffix),{plan_id,preview_id:view.preview_id,with_favorites:true,
      consent:true,name:view.name,wait_seconds:view.wait_seconds})
    return data
  }
  await draft()
  await resize(390)
  await page.emulateMedia({colorScheme:'dark'})
  const empty=await open()
  assert.deepEqual(empty.items,[])
  await press(j('Saved'))
  assert.match(await page.innerText(panel),/暂无常用期刊/)
  await capture('#journal-finder','empty')
  await page.fill(name,'物理学报')
  const localData=await post(j('Local'),local)
  assert.equal(await count(saved(first)),1)
  assert.equal(fs.existsSync(store),false)
  assert.equal(times(add),0)
  await el(saved(first)).evaluate(b=>{
    const now=Date.now
    try{Date.now=()=>now()+601000;b.click()}finally{Date.now=now}
  })
  assert.equal(times(add),0)
  assert.match(await page.innerText(results),/重新查刊/)
  const fresh=await post(j('Local'),local)
  assert.notEqual(localData.favorites.result_id,fresh.favorites.result_id)
  const one=await save(first,'local')
  assert.equal(latest(add).result_id,fresh.favorites.result_id)
  assert.equal(latest(add).revision,empty.revision)
  assert.ok(fs.existsSync(store))
  await press(j('Saved'))
  await press(action(first,'Remove'))
  assert.ok(await el(j('Keep')).evaluate(b=>b===document.activeElement))
  assert.match(await page.innerText(panel),/不改变项目/)
  await press(j('Keep'))
  assert.equal(times(del),0)
  const n=times(cross)
  const check=await post(action(first,'Verify'),cr)
  assert.equal(check.name,first)
  assert.equal(await page.inputValue(name),first)
  assert.equal(times(cross),n)
  assert.ok(!await page.isChecked(consent))
  await verifyDraft()
  await confirm(check)
  assert.equal(await count(saved(first)),0)
  assert.match(await page.innerText(results),/同号已存/)
  assert.equal(times(add),1)
  assert.deepEqual(await inspect(p),p)
  console.log('PASS',type,'local save by exact result and revision only, cancel removal, recheck requires separate approval')

  await resize(320)
  const initial=await prepare(example,10)
  await page.check(consent)
  await Promise.all([page.waitForResponse(r=>r.url()===project+api+'cancel'),page.selectOption(budget,'30')])
  assert.deepEqual(latest(api+'cancel'),{plan_id,preview_id:initial.preview_id})
  assert.equal(await count(consent+','+key),0)
  const slow=await prepare(example,30)
  assert.notEqual(initial.preview_id,slow.preview_id)
  assert.deepEqual(initial.queries,slow.queries)
  await capture('#journal-finder','wait')
  await confirm(slow)
  await save(online,'crossref',['electronic'])
  await save(paper,'crossref',['print'])
  assert.equal(await count(saved(oaCode)),0)
  await click(j('Next'))
  assert.equal(await count(saved('1000-324X')),0)
  assert.match(await page.innerText(results),/在本机目录中不一致/)
  await click(j('Prev'))
  await press(j('Saved'))
  assert.match(await page.innerText(panel),/网络版/)
  assert.match(await page.innerText(panel),/印刷版/)
  await capture(panel,'editions')
  const keyed=await prepare('Synthetic Weak',30,oa)
  await post('#alex-mode',oa)
  await page.fill(key,fake)
  await page.check(consent)
  const detached=await el(key).elementHandle()
  await page.selectOption(budget,'10')
  assert.equal(await detached.evaluate(e=>e.value),'')
  await detached.dispose()
  assert.equal(await count(consent+','+key),0)
  const switched=await prepare(keyed.name,30,oa)
  await page.check(consent)
  await Promise.all([page.waitForResponse(r=>r.url()===project+api+'cancel'&&
    r.request().postDataJSON().preview_id===switched.preview_id),post(j('Crossref'),cr)])
  assert.equal(latest(cr).wait_seconds,10)
  assert.ok(!await page.isChecked(consent))
  await press(j('Cancel'))
  const weak=await prepare(keyed.name,30,oa)
  await confirm(weak)
  assert.equal(await count(saved(paper)+','+saved(online)),0)
  assert.match(await page.innerText(results),/同号已存《Synthetic A & B》/)
  await save(oaCode,'openalex')
  await capture(results,'conflict')
  await confirm(await prepare('Synthetic Limited',30,oa),503)
  assert.match(await page.innerText(status),/429.*本机 UTC/)
  await verifyDraft()
  console.log('PASS',type,'10/30 bound to separate approvals, fixed URLs, saved editions, conflict, cleared test value, 429')
  if(env.MW_WEB_SLOW_JOURNALS==='1'){
    page.setDefaultTimeout(35000)
    const slowName='Synthetic Slow Journal',start=times(cross)
    const regular=await prepare(slowName,10)
    const t1=Date.now()
    await confirm(regular,503)
    const elapsed1=Date.now()-t1
    assert.match(await page.innerText(status),/超时/)
    const extended=await prepare(slowName,30)
    assert.deepEqual(extended.queries,regular.queries)
    const t2=Date.now()
    await confirm(extended)
    const elapsed2=Date.now()-t2
    assert.equal(times(cross),start+2)
    assert.ok(elapsed1>=9500&&elapsed1<20000&&elapsed2>=10950&&elapsed2<30000)
    assert.ok(await el(pick(online)).isVisible())
    console.log('PASS synthetic 11s delay, normal timeout and extended success (ms)',elapsed1,elapsed2)
    page.setDefaultTimeout(12000)
  }

  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await confirm(await prepare('物理学报',10))
  const combined='3078-9443'
  await save(combined,'crossref',['print','electronic'])
  await press(j('Saved'))
  assert.equal(await count(panel+' li'),4)
  assert.match(await page.innerText(panel),/印刷版 \/ 网络版/)
  await capture(panel,'saved')
  await press(j('Later'))
  assert.equal(await count(panel+' li'),1)
  await press(j('Earlier'))
  await press(action(combined,'Remove'))
  const deleted=await double(j('Delete'),del)
  assert.equal(deleted.items.length,4)
  assert.equal(latest(del).issn,combined)
  assert.deepEqual(Object.keys(latest(del)).sort(),['issn','plan_id','revision'])
  await page.waitForFunction(()=>document.querySelector('#journals-saved-status').textContent.includes('已移除'))
  assert.equal(await count(saved(combined)),0)
  assert.ok(!JSON.stringify(deleted).includes('LOCAL-TOPIC'))
  await verifyDraft()

  // A stale browser cannot overwrite a different revision. Deliver the
  // previous list once, after the other mutations have reached the server.
  await page.route(project+list,r=>r.fulfill({json:one}),{times:1})
  await post(j('Refresh'),list)
  await press(action(first,'Remove'))
  await post(j('Delete'),del,409)
  assert.match(await page.innerText(notice),/变化.*刷新/)
  assert.equal(await count(j('Use')),0)
  const current=await post(j('Refresh'),list)
  assert.deepEqual(current,deleted)
  assert.equal(times(del),2)
  const original=fs.readFileSync(store,'utf8')
  assert.doesNotMatch(original,/LOCAL-TOPIC|TEST-OPENALEX|Synthetic Weak|query|preview_id|plan_id|result_id|\/api\/projects/)
  assert.ok(!await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]).includes('Synthetic')))
  // Corrupt only this fixture's disposable store. Search must still work.
  try{
    fs.writeFileSync(store,'{"schema_version":999}')
    await post(j('Refresh'),list,503)
    assert.match(await page.innerText(notice),/仍可继续查刊/)
    await page.fill(name,first)
    await post(j('Local'),local)
    assert.ok(await el(pick(first)).isVisible())
    assert.equal(await count(j('Save')),0)
    assert.equal(fs.readFileSync(store,'utf8'),'{"schema_version":999}')
  }finally{fs.writeFileSync(store,original)}
  await post(j('Refresh'),list)
  console.log('PASS',type,'two editions, paging, explicit remove once, outdated revision 409, damaged file preserved and lookup available')

  // Queue a response that has already been committed by the local server.
  // Stop waiting, change conditions, and make sure the response is ignored.
  function delay(suffix) {
    let notify,finish,ended
    const issued=new Promise(ok=>{notify=ok}),gate=new Promise(ok=>{finish=ok}),done=new Promise(ok=>{ended=ok})
    const ready=page.route(project+suffix,async route=>{
      const response=await route.fetch()
      notify(response.status())
      await gate
      await route.fulfill({response}).catch(()=>{})
      ended()
    },{times:1})
    return {issued,ready,release:async()=>{finish();await done;await page.waitForTimeout(75)}}
  }
  const late=delay(cross)
  await late.ready
  await prepare(example,30)
  await page.check(consent)
  await click(j('Lookup'))
  assert.equal(await late.issued,200)
  await press(j('Stop'))
  await late.release()
  assert.equal(await count(consent+','+key+','+results),0)
  assert.equal(await page.inputValue(budget),'10')
  assert.match(await page.innerText(status),/取消等待/)
  const timed=delay(lookup)
  await timed.ready
  await prepare('Synthetic Weak',30,oa)
  await page.check(consent)
  await click(j('Lookup'))
  assert.equal(await timed.issued,200)
  await page.selectOption(budget,'10')
  await timed.release()
  assert.equal(await count(consent+','+key+','+results),0)
  assert.match(await page.innerText(status),/迟到结果/)
  const extra='0567-7351'
  await page.fill(name,extra)
  await post(j('Local'),local)
  const saving=delay(add)
  await saving.ready
  await click(saved(extra))
  assert.equal(await saving.issued,200)
  await page.fill(name,'changed')
  await saving.release()
  assert.match(await page.innerText(notice),/可能已生效/)
  assert.equal(await count(results+','+j('Use')),0)
  const recovered=await post(j('Refresh'),list)
  assert.equal(recovered.items[0].issn,extra)
  assert.equal(await page.inputValue(name),'changed')
  await verifyDraft()
  await press(j('Saved'))
  await press(action(online,'Use'))
  await verifyDraft(online,'1')
  assert.match(await page.innerText('#journal-selection'),/本机常用.*Crossref.*网络版/)
  assert.equal(await count(consent+','+key+',#search-consent'),0)
  assert.ok(await page.isChecked('[name=provider][value=europe_pmc]'))
  await page.uncheck('[name=provider][value=europe_pmc]')
  const articleView=await post(act('previewQuery'),preview)
  assert.equal(articleView.journal_issn,online)
  assert.ok(!await page.isChecked('#search-consent'))
  assert.ok(!/wait_seconds|with_favorites/.test(JSON.stringify(latest(preview))))
  assert.equal(times(article),0)
  const last=await open()
  assert.deepEqual(last,recovered)
  await press(j('Saved'))
  await press(action(extra,'Remove'))
  const removing=delay(del)
  await removing.ready
  await click(j('Delete'))
  assert.equal(await removing.issued,200)
  await page.keyboard.press('Escape')
  await click(act('new'))
  assert.match(await page.innerText('dialog'),/检索词/)
  await click(act('confirm'))
  const second=await plan('丁烷','rdkit-conformers')
  await draft()
  const shared=await open()
  assert.notEqual(shared.revision,deleted.revision)
  assert.deepEqual(shared.items,deleted.items)
  assert.deepEqual(latest(list),{plan_id:second.selected_plan_id})
  await press(j('Saved'))
  await removing.release()
  assert.equal(await page.innerText(notice),'')
  assert.equal(await count(j('Use')),4)
  assert.equal(await count(action(extra,'Use')),0)
  await verifyDraft()
  assert.deepEqual(await inspect(p),p)
  assert.deepEqual(await inspect(second),second)
  assert.ok(!writes.some(w=>JSON.stringify(w).includes(fake)))
  console.log('PASS',type,'cancel waiting, late save/reentry, explicit use preserves draft, project switched during removal, no metadata leakage')
  return {p,items:shared.items,revision:deleted.revision}
}
