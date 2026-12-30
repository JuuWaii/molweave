// Publications are synthetic. Requests, user decisions, draft changes,
// curation, exports, report checks and the restart use the real local service.
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const {searchRounds}=require('./search-summary.cjs')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})=>{
  const summary='/literature/summary/preview',screen='/literature/screening/',scope=screen+'library/'
  const preview=scope+'preview',add=scope+'add',open=act('summaryOpen'),check=act('slOpen')
  const press=(s,key='Enter')=>el(s).press(key)
  const count=s=>page.locator(s).count()
  const calls=s=>writes.filter(w=>w.path.endsWith(s)).length
  const read=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const send=searchRounds({page,post,act,calls,latest})
  const row=n=>`[data-sl-row="${n}"]`,box=n=>`[data-sl-number="${n}"]`
  const pick=(i,status='keep')=>`[data-sd-row="${i}"] ${act('sdSet')}[data-status="${status}"]`
  const selector=name=>act('bibliography')+`[data-ext="${name}"]`
  const savedTitle='水二聚体 · 校补合成题名'
  async function start() {
    await press(open)
    await press(act('ssLatest'))
    const data=await post(act('ssPreview'),summary)
    const view=await post(act('sdOpen'),screen+'open')
    await page.waitForSelector('#sd-head')
    return {data,view}
  }
  async function inspect() {
    const v=await post(check,preview)
    await page.waitForSelector('#sl-head,#sd-panel [role=alert]')
    assert.equal(await count('#sl-head:focus'),1,(await page.innerText('#sd-panel')).slice(0,250))
    assert.equal(await count('[data-sl-number]:checked'),0)
    assert.ok(await el(act('slReview')).isDisabled())
    return v
  }
  async function decide(i,status='keep') {
    await press(pick(i,status))
    if(status==='keep') await page.selectOption('#sd-reason','method')
    const v=await post(act('sdSave'),screen+'save')
    await page.waitForSelector('#sd-reason',{state:'detached'})
    assert.equal(v.entries[i].status,status)
    return v
  }
  async function close() {
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  async function file(button,name) {
    const [download]=await Promise.all([page.waitForEvent('download'),click(button)])
    const f=path.join(work,type+'-'+name)
    await download.saveAs(f)
    await wait()
    return fs.readFileSync(f)
  }
  async function changeBook(term,value) {
    await click(act('filterLibrary'))
    await page.fill('#library-filter [name=keyword]',term)
    await click('#library-filter [type=submit]')
    assert.equal(await count('[data-book]'),1)
    await el('[data-book]').setChecked(value)
  }
  if(reopen) {
    await press(act('history'))
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    const before=await read(reopen)
    assert.deepEqual(before.selected_bibliography_ids,reopen.selected_bibliography_ids)
    assert.ok(await el(act('saveLibrary')).isDisabled())
    for(const ext of ['ris','enw','csl.json']) {
      const bytes=await file(selector(ext),'reopen.'+ext)
      assert.deepEqual(bytes,fs.readFileSync(path.join(work,type+'-ordinary.'+ext)))
    }
    await start()
    const view=await inspect()
    assert.equal(view.counts.checked,6) // two occurrences of a single no-DOI source
    assert.match(await page.innerText('#sl-root'),/已勾选的 6 行对应 5 篇普通书目/)
    await page.selectOption('#sl-filter','checked')
    assert.equal(await count('#sl-list [data-sl-row]'),6)
    assert.equal(await count('#sl-list input'),0)
    assert.match(await page.innerText('#sl-list'),/已勾选 · 已保存/)
    assert.equal(new Set(view.rows.filter(r=>r.code==='checked').map(r=>r.bibliography_id)).size,5)
    assert.equal(view.counts.removed,0)
    await press(act('slBack'))
    await close()
    await press(act('reportCheck'))
    await page.setInputFiles('#report-zip',path.join(work,type+'-full.zip'))
    assert.ok(!await el('#report-consent').isChecked())
    await press('#report-consent','Space')
    const [received]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/report/check')),press('#report-run')])
    assert.equal(received.status(),200)
    await page.waitForSelector('#report-verdict:focus')
    const archive=fs.readFileSync(path.join(work,type+'-full.zip'))
    assert.equal(await page.innerText('#report-sha'),createHash('sha256').update(archive).digest('hex'))
    assert.equal(await page.locator('.report-books>div').filter({hasText:'普通书目'}).locator('b').innerText(),'5')
    const receipt=await page.innerText('.report-verdict')
    const [,files,checked]=receipt.match(/(\d+) 项 · 已核 (\d+) 项/)
    assert.equal(Number(checked),Number(files)-1)
    await shot('sl-received')
    await close()
    assert.equal(calls('/literature'),0)
    assert.equal(calls('/bibliography'),0)
    assert.deepEqual(await read(reopen),before)
    console.log('PASS',type,'restarted service, screening restored, identical bibliography and read-only receiver ZIP check')
    return
  }
  await plan('水二聚体','pbe0-svp')
  await go(4)
  const mixed=['crossref','doaj','cn_doaj']
  await send(['PBE0','counterpoise correction','BSSE'],mixed)
  await send(['counterpoise correction','PBE0','BSSE'],mixed)
  const project=await send(['水二聚体','氢键'],['crossref','cnjournals'])
  const {data:d}=await start()
  assert.ok(await el(check).isDisabled())
  assert.equal(calls(preview),0)
  const index=k=>d.rows.findIndex(r=>r.doi.endsWith('-'+k))
  const incomplete=index('incomplete'),first=index('first'),shared=index('shared')
  assert.ok([incomplete,first,shared].every(n=>n>=0))
  await press(pick(incomplete))
  assert.ok(await el(check).isDisabled())
  await press(act('sdCancel'))
  await decide(incomplete)
  const none=await inspect()
  assert.equal(none.counts.incomplete,1)
  assert.equal(none.counts.available,0)
  assert.equal(await count('[data-sl-number]'),0)
  await shot('sl-incomplete')
  const title='#book-editor [name=title]'
  await press(act('slCorrect'))
  await page.fill(title,savedTitle)
  await close()
  await start()
  await inspect()
  await press(act('slCorrect'))
  assert.equal(await page.inputValue(title),savedTitle)
  await page.fill('#book-editor [name=authors]','测试作者')
  await page.fill('#book-editor [name=basis]','合成演练，核对题名和署名')
  await post('#book-editor [type=submit]','/curation/preview')
  await page.check('#book-confirmed')
  const corrected=await post(act('bookSave'),'/curation/save')
  assert.equal(corrected.curated.length,1)
  assert.equal(corrected.curated[0].title,savedTitle)
  assert.equal(corrected.literature.find(r=>r.doi?.endsWith('-incomplete')).metadata_incomplete,true)
  assert.deepEqual(corrected.selected_literature_ids,project.selected_literature_ids)
  console.log('PASS',type,'no eligible record, in-place handoff to correction, unsaved editor restored, original record unchanged')

  // A saved book now unchecked, and one checked but not saved.
  await changeBook('mw-returns-first',true)
  const saved=await post(act('saveLibrary'),'/bibliography')
  await changeBook('mw-returns-first',false)
  await changeBook('mw-returns-later-1',true)
  const before=await read(saved)
  const {data,view}=await start()
  assert.equal(view.counts.keep,1)
  assert.equal(data.rows[incomplete].bibliography_id,corrected.curated[0].id)
  assert.equal(data.rows[incomplete].curated,true)
  await press(`[data-ss-book="${first}"]`,'Space')
  assert.ok(await el(check).isDisabled())
  assert.match(await page.innerText('#sl-hint'),/暂选/)
  await press(act('ssDiscard'))
  const kept=[incomplete,shared,first,...data.rows.flatMap((r,i)=>!r.doi||/-(later-\d+|supplement)$/.test(r.doi)?[i]:[])]
  assert.ok(kept.length>8)
  for(let i=0;i<data.rows.length;i++) {
    if(i===8) await press('#ss-range '+act('ssPage')+'[data-step="1"]')
    if(kept.includes(i)&&i!==incomplete) await decide(i)
  }
  assert.equal(calls(add),0)
  await press(act('ssReset'))
  await page.fill('#ss-find','mw-returns-first')
  assert.equal(await count('#ss-list article'),1)
  const v=await inspect()
  assert.equal(v.counts.duplicate,1)
  assert.match(await page.innerText('#sl-root'),/PBE0/)
  assert.match(await page.innerText('#sl-list'),/已勾选 · 草稿/)
  assert.equal(v.counts.keep,kept.length)
  assert.equal(v.counts.checked,1)
  assert.equal(v.counts.removed,1)
  assert.ok(v.counts.available>8)
  assert.equal(v.rows.find(r=>r.row_number===first+1).code,'removed')
  assert.equal(v.rows.find(r=>r.row_number===shared+1).code,'conflict')
  assert.equal(v.rows.find(r=>r.row_number===incomplete+1).curated,true)
  assert.equal(v.rows.find(r=>r.row_number===incomplete+1).code,'available')
  assert.deepEqual(latest(preview).draft_ids,[data.rows[index('later-1')].bibliography_id])
  assert.match(await page.innerText(row(incomplete+1)),/人工校补副本/)
  await press(row(shared+1)+' summary')
  assert.match(await page.innerText(row(shared+1)),/alternative title/)
  await press(row(shared+1)+' summary')
  await shot('sl-preview')
  await press(act('slAll'))
  assert.match(await page.innerText('#sl-count'),new RegExp('本次勾取 '+v.counts.available+' 篇'))
  await press('#sl-range '+act('slPage')+'[data-step="1"]')
  assert.ok(await count('[data-sl-number]:checked')>0)
  await page.fill('#sl-find','水二聚体与氢键')
  await press(act('slClear'))
  assert.equal(await count('[data-sl-number]:checked'),0)
  await press(act('slPicked'))
  assert.match(await page.innerText('#sl-count'),new RegExp('本次勾取 '+(v.counts.available-1)+' 篇'))
  const inspectFirst='#sl-list '+act('slLocate')
  await press(inspectFirst)
  await press(act('slResume'))
  assert.equal(await count(inspectFirst+':focus'),1)
  const boxes=await page.locator('[data-sl-number]').evaluateAll(nodes=>nodes.map(n=>Number(n.dataset.slNumber)))
  await press(box(boxes[2]),'Space')
  assert.equal(await count(box(boxes[3])+':focus'),1)
  assert.match(await page.innerText('#sl-count'),new RegExp('本次勾取 '+(v.counts.available-2)+' 篇'))
  await page.keyboard.press('Escape')
  assert.match(await page.innerText('#sl-prompt'),/放弃本次勾取/)
  await page.keyboard.press('Escape')
  assert.equal(await count(act('slBack')+':focus'),1)
  await press(act('slBack'))
  const [revoked]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(screen+'revoke')),press(act('slDiscard'))])
  assert.ok(revoked.ok())
  assert.equal(latest(screen+'revoke').preview_id,v.library_preview_id)
  assert.equal(await count(check+':focus'),1)
  assert.equal(await page.inputValue('#ss-find'),'mw-returns-first')
  assert.deepEqual(await read(saved),before)
  console.log('PASS',type,'full keep set, existing, removed and corrected books, cross-page select and discard, focus and original filter')

  await press(act('ssReset'))
  await inspect()
  await press(box(incomplete+1),'Space')
  await press(act('slReview'))
  await page.evaluate(()=>{
    const now=Date.now
    window.restoreTime=()=>{Date.now=now}
    Date.now=()=>now()+601000
  })
  try {
    await press(act('slAdd'))
    await page.waitForSelector('#ss-root [role=alert]')
    assert.match(await page.innerText('#ss-root [role=alert]'),/过期/)
    assert.equal(await count('#sl-root'),0)
    assert.equal(calls(add),0)
  } finally {await page.evaluate(()=>{window.restoreTime();delete window.restoreTime})}
  await post(act('ssPreview'),summary)
  await post(act('sdOpen'),screen+'open')
  await inspect()
  console.log('PASS',type,'expired confirmation removed before sending, same rounds recovered')
  const revokedIndex=index('later-2')
  await page.fill('#sl-find','mw-returns-later-2')
  await press(box(revokedIndex+1),'Space')
  await press(act('slReview'))
  const other=await page.context().browser().newPage({locale:'zh-CN'}),errors=[]
  other.setDefaultTimeout(12000)
  other.on('pageerror',e=>errors.push(e.message))
  await other.route('**/*',route=>{
    if(new URL(route.request().url()).origin===base) return route.continue()
    errors.push('nonlocal')
    return route.abort()
  })
  try {
    await other.goto(base)
    await other.click(act('history'))
    await other.click(act('open')+'[data-project="'+saved.id+'"]')
    await other.waitForSelector('#app:not([aria-busy])')
    await other.click('nav [data-i="4"]')
    for(const button of [open,act('ssLatest'),act('ssPreview'),act('sdOpen')]) await other.click(button)
    await other.waitForSelector('#sd-head')
    await other.fill('#ss-find','mw-returns-later-2')
    const target=`[data-sd-row="${revokedIndex}"] `
    await other.click(target+act('sdReset'))
    await other.click(act('sdConfirmReset'))
    await other.waitForSelector(target+'[data-saved=unread]')
    assert.deepEqual(errors,[])
    await post(act('slAdd'),add,409)
    await page.waitForSelector('#sd-panel [role=alert]')
    assert.match(await page.innerText('#sd-panel'),/原书目草稿未变/)
    assert.equal(await count('#sl-root'),0)
    await shot('sl-stale')
  } finally {await other.close()}
  const refreshed=await post(act('sdOpen'),screen+'open')
  assert.equal(refreshed.entries[revokedIndex].status,'unread')
  const fresh=await inspect()
  assert.ok(!fresh.rows.some(r=>r.row_number===revokedIndex+1))
  assert.deepEqual(fresh.draft_ids,v.draft_ids)
  assert.equal(fresh.counts.keep,v.counts.keep-1)
  assert.deepEqual(await read(saved),before)
  console.log('PASS',type,'another window withdrew a keep, obsolete add refused, fresh preview preserves draft')

  // Delay a real reply until the user has explicitly abandoned the transfer.
  const endpoint=base+'/api/projects/'+saved.id
  let delayed,release
  const started=new Promise(resolve=>{delayed=resolve}),block=new Promise(resolve=>{release=resolve})
  await page.route(endpoint+add,async route=>{
    const raw=await route.fetch({maxRedirects:0})
    delayed(raw.status())
    await block
    try {await route.fulfill({response:raw})} catch {} // controller aborted
  },{times:1})
  await press(box(incomplete+1),'Space')
  await press(act('slReview'))
  await press(act('slAdd'))
  try {
    const status=await Promise.race([started,page.waitForTimeout(10000).then(()=>null)])
    assert.equal(status,200)
    await press(act('slStop'))
  } finally {release()}
  assert.equal(await count(check+':focus'),1)
  await page.route(endpoint+preview,async route=>{
    const raw=await route.fetch({maxRedirects:0})
    const changed=await raw.json()
    changed.draft_ids=[]
    await route.fulfill({json:changed})
  },{times:1})
  await press(check)
  await page.waitForSelector('#sd-panel [role=alert]')
  assert.equal(await count('#sl-root'),0)
  assert.match(await page.innerText('#sd-panel'),/未添加题录/)
  assert.equal(calls('/bibliography'),1)
  assert.deepEqual(await read(saved),before)
  console.log('PASS',type,'cancel while adding and stale draft reply both leave original book selection alone')

  await post(act('sdOpen'),screen+'open')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  const ready=await inspect()
  assert.deepEqual(ready.draft_ids,v.draft_ids)
  await page.selectOption('#sl-filter','conflict')
  assert.equal(await count('#sl-list article'),1)
  assert.equal(await count('[data-sl-number]'),0)
  await press(act('slReset'))
  const twin=ready.rows.find(r=>r.code==='duplicate')
  assert.equal(data.rows[twin.row_number-1].doi,'')
  assert.equal(data.rows[twin.duplicate_of-1].bibliography_id,twin.bibliography_id)
  await page.selectOption('#sl-filter','duplicate')
  assert.equal(await count('[data-sl-number]'),0)
  await press(act('slReset'))
  await page.fill('#sl-find',data.rows[twin.row_number-1].occurrences[0].title)
  assert.equal(await count('#sl-list article'),2)
  await press(box(twin.duplicate_of),'Space')
  const chosen=[index('supplement'),index('later-8'),incomplete].map(i=>i+1)
  for(const n of chosen) {
    await page.fill('#sl-find',n===incomplete+1?savedTitle:data.rows[n-1].doi)
    assert.equal(await count('#sl-list article'),1)
    await press(box(n),'Space')
    if(n===chosen[0]) await shot('sl-narrow')
  }
  chosen.push(twin.duplicate_of)
  assert.match(await page.innerText('#sl-count'),/本次勾取 4 篇（筛选外 3 篇）· 合计 5 篇/)
  const attempts=calls(add)
  await press(act('slReview'))
  await page.keyboard.press('Escape')
  assert.equal(await count(act('slReview')+':focus'),1)
  assert.equal(calls(add),attempts)
  await press(act('slReview'))
  assert.match(await page.innerText('#sl-prompt'),/筛选内 1 篇、筛选外 3 篇/)
  await shot('sl-confirm')
  const result=await post(act('slAdd'),add)
  await page.waitForSelector(act('saveLibrary')+':focus')
  const ordered=chosen.slice().sort((a,b)=>a-b)
  assert.equal(calls(add),attempts+1)
  assert.deepEqual(latest(add).row_numbers,ordered)
  assert.equal(latest(add).confirm_add,true)
  assert.equal(latest(add).library_preview_id,ready.library_preview_id)
  assert.deepEqual(latest(add).draft_ids,v.draft_ids)
  assert.deepEqual(result.added_ids,ordered.map(n=>data.rows[n-1].bibliography_id))
  assert.equal(calls('/bibliography'),1)
  assert.ok(await el(act('export')).isDisabled())
  assert.deepEqual(await read(saved),before)
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  const final=await post(act('saveLibrary'),'/bibliography')
  const expected=[...v.draft_ids,...result.added_ids]
  assert.deepEqual(final.selected_bibliography_ids.slice().sort(),expected.sort())
  assert.deepEqual(final.selected_literature_ids,project.selected_literature_ids)
  assert.doesNotMatch(JSON.stringify(latest('/bibliography')),/revision|summary_sha256|row_numbers|row_key|preview_id|reason/)
  console.log('PASS',type,'keyboard and 320 px dark, hidden checked items included, only available rows in stable order, separate save')

  for(const ext of ['ris','enw','csl.json']) {
    const output=(await file(selector(ext),'ordinary.'+ext)).toString()
    if(ext==='csl.json') assert.equal(JSON.parse(output).length,5)
    assert.ok(output.includes(savedTitle)&&output.includes('水二聚体与氢键'))
    assert.ok(output.includes('Counterpoise correction example 1')&&output.includes('Counterpoise correction example 8'))
    assert.doesNotMatch(output,/BSSE of a water cluster|Counterpoise correction example 2|方法或基组相关|row_key|library_preview_id/)
  }
  await file(act('export'),'full.zip')
  execFileSync(python,['-B','-c',`import json, pathlib, sys, zipfile
root=pathlib.Path(sys.argv[1])
tag=sys.argv[2]+'-'
fields=['"row_key"', 'library_preview_id', '方法或基组相关', *json.load(sys.stdin)]
with zipfile.ZipFile(root/(tag+'full.zip')) as z:
    assert z.testzip() is None
    for ext in ('ris','enw','csl.json'):
        assert z.read('bibliography/bibliography.'+ext)==(root/(tag+'ordinary.'+ext)).read_bytes()
    assert len(json.loads(z.read('bibliography/records.json')))==5
    for name in z.namelist():
        assert 'screening' not in name
        content=z.read(name)
        for private in fields:
            assert private.encode() not in content`,work,type],{env,input:JSON.stringify([ready.library_preview_id,ready.rows[0].row_key])})
  assert.deepEqual(await read(saved),final)
  console.log('PASS',type,'RIS, ENW and CSL-JSON match report, private decision fields absent')
  return final
}
