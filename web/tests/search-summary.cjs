// Only publication adapters are synthetic. Use actual search confirmations,
// receipts, storage, local summary and both types of file downloads.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')

const query='/literature/preview',search='/literature'
function searchRounds({page,post,act,calls,latest}) {
  return async function send(words,sources,number=1) {
    if(sources) {
      await post(act('lookup'),query)
      await page.fill('#terms',words.join('\n'))
      for(const box of await page.locator('[name=provider]').all())
        await box.setChecked(sources.includes(await box.getAttribute('value')))
      await page.selectOption('#query-period','custom')
      await page.fill('#date-from','2024-01-01')
      await page.fill('#date-to','2025-12-31')
      await page.fill('#limit','10')
      await page.selectOption('#query-page',String(number))
    }
    const n=calls(search)
    const planned=await post(act('previewQuery'),query)
    assert.deepEqual(planned.terms,words)
    assert.equal(calls(search),n)
    assert.ok(!await page.isChecked('#search-consent'))
    await page.check('#search-consent')
    const p=await post(act('searchOnce'),search)
    assert.equal(calls(search),n+1)
    assert.equal(latest(search).preview_id,planned.preview_id)
    return p
  }
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})=>{
  const preview='/literature/summary/preview',archive='/literature/summary/download'
  const open=act('summaryOpen'),run=act('ssPreview'),choice=i=>`[data-ss-round="${i}"]`,zip=act('ssDownload')
  const group=k=>act('ssGroup')+`[data-group="${k}"]`,pick='[data-ss-book]'
  const count=s=>page.locator(s).count()
  const press=(s,key='Enter')=>el(s).press(key)
  const calls=s=>writes.filter(w=>w.path.endsWith(s)).length
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const read=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const send=searchRounds({page,post,act,calls,latest})
  async function inspect(p,indexes=[0,1,2,3,4,5]) {
    const data=await post(run,preview)
    await page.waitForSelector('#ss-head,#ss-root [role=alert]')
    assert.equal(await count('#ss-root [role=alert]'),0,(await page.innerText('#ss-root')).slice(0,250))
    const return_ids=indexes.map(i=>p.search_history[i].return_id)
    assert.deepEqual(latest(preview),{return_ids,updated_at:p.updated_at,plan_id:p.selected_plan_id})
    assert.deepEqual(data.return_ids,return_ids)
    return data
  }
  async function download(button,name) {
    const [d]=await Promise.all([page.waitForEvent('download'),click(button)])
    const file=path.join(work,type+'-'+name)
    await d.saveAs(file)
    await wait()
    return file
  }
  const all=async p=>{await press(open);await press(act('ssLatest'));return inspect(p)}
  if(reopen) {
    await press(act('history'))
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    const restored=await all(reopen)
    assert.equal(restored.counts.doi_count,13)
    await press('#ss-export summary')
    await press('#ss-consent','Space')
    // A newer preview in a second tab supersedes this ticket even though
    // the current plan, the six receipts and all book selections are unchanged.
    const other=await page.context().browser().newPage({locale:'zh-CN'}),escaped=[]
    other.setDefaultTimeout(12000)
    await other.route('**/*',route=>{
      if(new URL(route.request().url()).origin===base) return route.continue()
      escaped.push('nonlocal')
      return route.abort()
    })
    try {
      await other.goto(base)
      await other.click(act('history'))
      await other.click(act('open')+'[data-project="'+reopen.id+'"]')
      await other.waitForSelector('#app:not([aria-busy])')
      await other.click('nav [data-i="4"]')
      await other.click(open)
      await other.check(choice(0))
      await other.check(choice(1))
      await other.click(run)
      await other.waitForSelector('#ss-head')
      await post(zip,archive,409)
      await page.waitForSelector('#ss-root [role=alert]')
      assert.equal(await count('#ss-head,#ss-consent,'+pick),0)
      assert.deepEqual(escaped,[])
    } finally {await other.close()}
    const fresh=await inspect(reopen)
    assert.notEqual(fresh.preview_id,restored.preview_id)
    assert.equal(fresh.summary_sha256,restored.summary_sha256)
    assert.ok(!await page.isChecked('#ss-consent'))
    await close()
    assert.deepEqual((await read(reopen)).selected_bibliography_ids,reopen.selected_bibliography_ids)
    assert.equal(calls(search),0)
    console.log('PASS',type,'reopened six receipts on new port without search, second window invalidated older confirmation, restored selection')
    return
  }
  const initial=await plan('水二聚体','pbe0-svp')
  await go(4)
  assert.equal(await count(open),0)
  const words=['PBE0','counterpoise correction','BSSE'],mixed=['crossref','doaj','cn_doaj']
  await send(words,mixed)
  await press(open)
  assert.ok(await el(run).isDisabled())
  assert.match(await page.innerText('#ss-root'),/当前只有 1 轮/)
  await close()
  assert.equal(await count(open+':focus'),1)
  await send([words[1],words[0],words[2]],mixed)
  const zh=['水二聚体','氢键']
  await send(zh,['crossref','cnjournals'])
  await post('.last-query '+act('sourceRestore')+'[data-source="crossref"]','/literature/restore')
  await send(zh)
  await send(['empty demo'],['crossref'],2)
  const p=await send(['timeout demo'],['crossref'])
  assert.equal(p.search_history.length,6)
  const before=await read(p)
  await post(act('lookup'),query)
  await page.fill('#terms','LOCAL-ONLY unsent draft')
  await close()
  const n=writes.length
  await press('#find-tools')
  await page.fill('#finder-search','多轮汇总')
  await press('#finder-results [data-tool="search-summary"]')
  await page.waitForSelector(open+':focus')
  await press(open)
  await page.fill('#ss-history','水二聚体')
  assert.equal(await count('[data-ss-round]'),2)
  await press(choice(3),'Space')
  await page.fill('#ss-history','')
  for(const i of [5,4,2,1,0]) await press(choice(i),'Space')
  assert.equal(writes.length,n)
  await shot('summary-choose')
  const d=await inspect(p)
  assert.deepEqual(d.counts,{round_count:6,occurrences:23,doi_count:13,unique_dois:11,shared_dois:2,
    all_dois:0,uncertain:3,title_conflicts:1})
  assert.deepEqual(d.rounds.map(r=>[r.new_dois,r.cumulative_dois,r.unique_dois]),[[3,3,2],[9,12,9],[1,13,0],[0,13,0],[0,13,0],[0,13,0]])
  assert.equal(d.upstreams.find(u=>u.upstream==='doaj').round_count,2)
  assert.equal(d.upstreams.find(u=>u.upstream==='doaj').statuses.timeout,2)
  await shot('summary-rounds')
  await press('#ss-sources>summary')
  assert.match(await page.innerText('#ss-sources'),/国内 · DOAJ/)
  await shot('summary-sources')
  await press(act('ssFirst')+'[data-n="3"]')
  assert.equal(await count('#ss-list article'),1)
  assert.match(await page.innerText('#ss-list'),/mw-returns-supplement/)
  await press(act('ssReset'))
  await press(group('variant'))
  assert.equal(await count('#ss-list article'),1)
  await press('#ss-list summary')
  assert.match(await page.innerText('#ss-list'),/alternative title/)
  assert.match(await page.innerText('#ss-list'),/Water dimer model/)
  await page.selectOption('#ss-source','crossref')
  await page.fill('#ss-find','alternative title')
  assert.equal(await count('#ss-list article'),0)
  await page.selectOption('#ss-source','doaj')
  assert.equal(await count('#ss-list article'),1)
  await press(act('ssReset'))
  await press(group('uncertain'))
  assert.equal(await count('#ss-list article'),3)
  assert.deepEqual(await read(p),before)
  console.log('PASS',type,'one-round guidance, six ordered pages, supplemental search, original titles and provider filters')
  await press(act('ssBack'))
  await press(act('ssClearRounds'))
  for(const i of [5,4]) await press(choice(i),'Space')
  const none=await inspect(p,[4,5])
  assert.equal(none.rows.length,0)
  for(const row of await page.locator('.ss-round summary').all()) await row.press('Enter')
  assert.match(await page.innerText('.ss-rounds'),/本页无可用记录/)
  assert.match(await page.innerText('.ss-rounds'),/超时/)
  assert.equal(await count('#ss-find,'+pick),0)
  await close()
  console.log('PASS',type,'empty page, timeout, keyboard and cancel')

  await click(act('filterLibrary'))
  await page.fill('#library-filter [name=keyword]','mw-returns-first')
  await click('#library-filter [type=submit]')
  await page.check('[data-book]')
  await all(p)
  assert.match(await page.innerText('#ss-list'),/一般文库已勾选/)
  await press(act('ssCorrect'))
  const title='#book-editor [name=title]'
  assert.match(await page.inputValue(title),/PBE0 partial authors/)
  await page.fill(title,'LOCAL-ONLY book draft')
  await close()
  const snapshot=await all(p)
  await press(group('shared'))
  await page.fill('#ss-find','水二聚体')
  assert.equal(await count('#ss-list article'),1)
  await press('#ss-export summary')
  assert.match(await page.innerText('#ss-export'),/全部 6 轮/)
  assert.ok(await el(zip).isDisabled())
  await press('#ss-consent','Space')
  await press('#ss-consent','Space')
  assert.ok(await el(zip).isDisabled())
  assert.equal(calls(archive),0)
  await press('#ss-consent','Space')
  const zipfile=await download(zip,'summary.zip')
  assert.equal(calls(archive),1)
  assert.equal(latest(archive).preview_id,snapshot.preview_id)
  assert.deepEqual(latest(archive),{...latest(preview),preview_id:snapshot.preview_id,confirm_public:true,summary_sha256:snapshot.summary_sha256})
  assert.equal(await count(zip),0)
  execFileSync(python,['-B','-c',`import csv,hashlib,io,json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    def table(name):
        return list(csv.reader(io.StringIO(z.read(name).decode('utf-8-sig'))))
    hashed = set()
    for line in z.read('SHA256SUMS').decode().splitlines():
        digest, name = line.split('  ', 1)
        assert hashlib.sha256(z.read(name)).hexdigest() == digest
        hashed.add(name)
    assert hashed | {'SHA256SUMS'} == set(z.namelist())
    raw = z.read('summary.json')
    assert hashlib.sha256(raw).hexdigest() == sys.argv[2]
    doc = json.loads(raw)
    assert doc['format']=='molweave.search-summary.v1' and doc['counts']['occurrences']==23
    assert len(doc['rows'])==16 and len(table('rounds.csv'))==7
    assert len(table('sources.csv'))==12 and len(table('occurrences.csv'))==24
    assert '水二聚体' in json.dumps(doc,ensure_ascii=False)
    assert 'Electrical grounding' in str(doc) and 'alternative title' in str(doc)
    assert [r['history_number'] for r in doc['rounds']]==list(range(1,7))
    all_data=b''.join(z.read(k) for k in hashed)
    for marker in [sys.argv[3], 'project_id', 'preview_id', 'reference_id', 'bibliography_id', 'return_id', 'LOCAL-ONLY', 'Omitted organization']:
        assert marker.encode() not in all_data
`,zipfile,snapshot.summary_sha256,p.id],{env})
  await press(act('ssLocate'))
  await page.waitForSelector('[data-reference]:focus')
  assert.match(await page.innerText('[data-reference]:focus'),/水二聚体/)
  assert.deepEqual(await read(p),before)
  console.log('PASS',type,'full ZIP after one-row filter, SHA-256 and UTF-8 CSV/JSON replay, explicit confirmation and current record focus')

  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await press(open)
  await shot('summary-narrow-select')
  await press(act('ssLatest'))
  await inspect(p)
  await shot('summary-narrow-rounds')
  await press(act('ssJump'))
  assert.equal(await count('#ss-find:focus'),1)
  await press(group('shared'))
  await page.fill('#ss-find','水二聚体')
  await press('#ss-list summary')
  await shot('summary-narrow-title')
  await press(act('ssReset'))
  await press(group('unique'))
  await press('#ss-range '+act('ssPage')+'[data-step="1"]')
  await page.locator('#ss-list article').filter({hasText:'Counterpoise correction example 8'}).locator(pick).press('Space')
  await press('#ss-range '+act('ssPage')+'[data-step="-1"]')
  assert.match(await page.innerText('#ss-dock'),/暂选 1 篇/)
  assert.ok(await el(act('ssBack')).isDisabled())
  assert.ok(await el(act('ssCorrect')).isDisabled())
  await press(act('ssDiscard'))
  assert.ok(!await el(act('ssBack')).isDisabled())
  await page.fill('#ss-find','mw-RETURNS-later-8')
  await press(pick,'Space')
  await press(group('every'))
  assert.match(await page.innerText('#ss-range'),/筛选 0 行/)
  await shot('summary-narrow-draft')
  await press(act('ssAdd'))
  assert.match(await page.innerText('.package'),/跨页已选 2 篇/)
  assert.deepEqual(await read(p),before)
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  await all(p)
  await press(act('ssCorrect'))
  assert.equal(await page.inputValue(title),'LOCAL-ONLY book draft')
  await close()
  await post(act('lookup'),query)
  assert.equal(await page.inputValue('#terms'),'LOCAL-ONLY unsent draft')
  await close()
  const saved=await post(act('saveLibrary'),'/bibliography')
  assert.deepEqual(saved.search_history,p.search_history)
  assert.deepEqual(saved.selected_literature_ids,initial.selected_literature_ids)
  assert.equal(saved.selected_bibliography_ids.length,2)
  for(const ext of ['ris','enw']) {
    const file=await download(act('bibliography')+'[data-ext="'+ext+'"]','summary.'+ext)
    const data=fs.readFileSync(file,'utf8')
    assert.match(data,/Counterpoise correction example 8/)
    assert.match(data,/BSSE of a water cluster/)
    assert.doesNotMatch(data,/Electrical grounding|partial authors|LOCAL-ONLY|mw-returns-supplement/)
  }
  assert.equal(calls(search),6)
  console.log('PASS',type,'320px dark keyboard, cross-page staging, retained drafts and original selections, saved RIS and ENW')
  const url=base+'/api/projects/'+p.id+preview
  await press(open)
  await press(act('ssLatest'))
  await page.route(url,async route=>{
    const raw=await route.fetch({maxRedirects:0})
    const bad=await raw.json()
    bad.return_ids.reverse()
    await route.fulfill({json:bad})
  },{times:1})
  await press(run)
  await page.waitForSelector('#ss-root [role=alert]')
  assert.equal(await count(zip+','+pick),0)
  assert.equal(await count('[data-ss-round]:checked'),6)
  // Cancel after the local service has replied, before the delayed body is rendered.
  let ready,release,finish
  const started=new Promise(resolve=>{ready=resolve}),block=new Promise(resolve=>{release=resolve})
  const done=new Promise(resolve=>{finish=resolve})
  await page.route(url,async route=>{
    const raw=await route.fetch({maxRedirects:0})
    ready()
    await block
    try {await route.fulfill({response:raw})} catch {} finally {finish()}
  },{times:1})
  await press(run)
  await started
  await press(act('ssCancel'))
  await press(act('ssClearRounds'))
  for(const i of [0,1]) await press(choice(i),'Space')
  const pair=await inspect(saved,[0,1])
  release()
  await done
  assert.equal(await count('.ss-round'),2)
  assert.equal(pair.counts.all_dois,1)
  await press('#ss-export summary')
  await press('#ss-consent','Space')
  const [revoked]=await Promise.all([
    page.waitForResponse(r=>r.url().endsWith('/summary/revoke')),
    press(act('ssBack'))
  ])
  assert.ok(revoked.ok())
  assert.equal(latest('/summary/revoke').preview_id,pair.preview_id)
  assert.equal(await count(zip+','+pick),0)
  await press(choice(2),'Space')
  await inspect(saved,[0,1,2])
  await press('#ss-export summary')
  assert.ok(!await page.isChecked('#ss-consent'))
  assert.ok(await el(zip).isDisabled())
  await press('#ss-consent','Space')
  await page.evaluate(()=>{
    const original=Date.now
    window.restoreTime=()=>{Date.now=original}
    Date.now=()=>original()+601000
  })
  try {
    await press(zip)
    await page.waitForSelector('#ss-root [role=alert]')
    assert.match(await page.innerText('#ss-root [role=alert]'),/过期/)
    assert.equal(await count(zip+','+pick),0)
  } finally {await page.evaluate(()=>{window.restoreTime();delete window.restoreTime})}
  await close()
  assert.equal(calls(archive),1)
  assert.equal(calls(search),6)
  assert.deepEqual((await read(p)).search_history,p.search_history)
  console.log('PASS',type,'wrong receipt order rejected, delayed preview cancelled, new selection, revocation and simulated expiry invalidate old consent')
  return saved
}

module.exports.searchRounds=searchRounds
