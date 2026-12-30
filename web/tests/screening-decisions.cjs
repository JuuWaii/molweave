// Synthetic publications only. The actual project, local screening service,
// separate store, summary archive, private download and restart are exercised.
const assert=require('node:assert/strict')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const {searchRounds}=require('./search-summary.cjs')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,python,work,reopen})=>{
  const preview='/literature/summary/preview',pub='/literature/summary/download',screen='/literature/screening/'
  const open=act('summaryOpen'),run=act('ssPreview'),sd=act('sdOpen'),save=screen+'save'
  const group=k=>act('ssGroup')+`[data-group="${k}"]`,filter=k=>act('sdFilter')+`[data-status="${k}"]`
  const row=i=>`[data-sd-row="${i}"]`,mark=(i,status)=>row(i)+' '+act('sdSet')+`[data-status="${status}"]`
  const press=(s,key='Enter')=>el(s).press(key)
  const count=s=>page.locator(s).count()
  const calls=s=>writes.filter(w=>w.path.endsWith(s)).length
  const read=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const send=searchRounds({page,post,act,calls,latest})
  async function selectAll() {
    await press(open)
    await press(act('ssLatest'))
    const d=await post(run,preview)
    await page.waitForSelector('#ss-head')
    return d
  }
  async function begin() {
    const v=await post(sd,screen+'open')
    await page.waitForSelector('#sd-head')
    return v
  }
  async function set(i,status,reason='',next=false) {
    await press(mark(i,status))
    if(reason) await page.selectOption('#sd-reason',reason)
    const v=await post(act(next?'sdContinue':'sdSave'),save)
    await page.waitForSelector('#sd-reason',{state:'detached'})
    assert.deepEqual([v.entries[i].status,v.entries[i].reason],[status,reason])
    return v
  }
  async function close() {
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  async function download(button,filename) {
    const [item]=await Promise.all([page.waitForEvent('download'),press(button)])
    assert.equal(item.suggestedFilename(),filename)
    const file=path.join(work,type+'-'+filename)
    await item.saveAs(file)
    await wait()
    return file
  }
  async function concurrentChange(d) {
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
      await other.click(act('open')+'[data-project="'+reopen.id+'"]')
      await other.waitForSelector('#app:not([aria-busy])')
      await other.click('nav [data-i="4"]')
      await other.click(open)
      await other.click(act('ssLatest'))
      await other.click(run)
      await other.click(sd)
      await other.waitForSelector('#sd-head')
      const i=d.rows.findIndex(r=>r.title_conflict)
      await other.click(mark(i,'review'))
      await other.selectOption('#sd-reason','fulltext')
      await other.click(act('sdSave'))
      await other.waitForSelector(row(i)+' [data-saved=review]')
      assert.deepEqual(errors,[])
      await press(mark(i,'exclude'))
      await page.selectOption('#sd-reason','goal')
      await post(act('sdSave'),save,409)
      await page.waitForSelector('#sd-panel [role=alert]')
      assert.match(await page.innerText('#sd-panel'),/保存未确认/)
      assert.equal(await count('[data-sd-row],#sd-consent'),0)
      assert.equal(await count('#ss-head'),1)
      await shot('screening-conflict')
      const v=await begin()
      assert.equal(v.entries[i].reason,'fulltext')
      assert.equal(v.counts.review,2)
      assert.match(await page.innerText(row(i)),/需原文核对/)
    } finally {await other.close()}
  }
  async function delay(url) {
    let ready,release,finish
    const started=new Promise(resolve=>{ready=resolve}),block=new Promise(resolve=>{release=resolve})
    const done=new Promise(resolve=>{finish=resolve})
    await page.route(url,async route=>{
      const raw=await route.fetch({maxRedirects:0})
      ready()
      await block
      try {await route.fulfill({response:raw})} catch {} finally {finish()}
    },{times:1})
    return {started,release,done}
  }
  async function failAndRecover(p) {
    const url=base+'/api/projects/'+p.id+screen+'open'
    // Refuse a modified response, an unavailable store and size errors.
    await page.route(url,async route=>{
      const raw=await route.fetch({maxRedirects:0})
      const bad=await raw.json()
      bad.entries[0].row_key=bad.entries[1].row_key
      await route.fulfill({json:bad})
    },{times:1})
    await press(sd)
    await page.waitForSelector('#sd-panel [role=alert]')
    assert.match(await page.innerText('#sd-panel'),/未能核对/)
    for(const [code,tip] of [[503,/本机存储/],[413,/容量限制/],[422,/重新汇总/]]) {
      await page.route(url,route=>route.fulfill({status:code,json:{error:'PRIVATE-ERROR'}}),{times:1})
      await post(sd,screen+'open',code)
      await page.waitForSelector('#sd-panel [role=alert]')
      assert.match(await page.innerText('#sd-panel'),tip)
      assert.doesNotMatch(await page.innerText('#ss-root'),/PRIVATE-ERROR/)
      assert.equal(await count('[data-sd-row],#sd-consent'),0)
      assert.ok(await count('#ss-list article'))
    }
    // A cancelled open must not install its decisions on a different set of rounds.
    const {started,release,done}=await delay(url)
    await press(sd)
    await started
    await press(act('sdStop'))
    await press(act('ssBack'))
    await press('[data-ss-round="2"]','Space')
    const subset=await post(run,preview)
    const fresh=await begin()
    release()
    await done
    assert.equal(fresh.counts.unread,subset.rows.length)
    assert.equal(await count('[data-saved]:not([data-saved=unread])'),0)
    assert.equal(await count('#sd-consent'),0)
    const i=subset.rows.findIndex(r=>r.title_conflict)
    // Stop waiting *after* a successful write. Do not promise an undo,
    // auto-retry, or let the old response replace a newly opened view.
    const late=await delay(base+'/api/projects/'+p.id+save),n=calls(save)
    await press(mark(i,'keep'))
    await page.selectOption('#sd-reason','other')
    await press(act('sdSave'))
    await late.started
    assert.ok(await el(act('sdSave')).isDisabled())
    await press(act('sdStop'))
    assert.match(await page.innerText('#sd-panel'),/写入可能已生效/)
    const recovered=await begin()
    late.release()
    await late.done
    assert.equal(calls(save),n+1)
    assert.equal(recovered.entries[i].reason,'other')
    assert.match(await page.innerText(row(i)),/拟保留 · 其他/)
    await press(act('sdClear'))
    assert.equal(await count(act('sdCancel')+':focus'),1)
    await press(act('sdCancel'))
    assert.equal(calls(screen+'clear'),0)
    await press(filter('exclude'))
    assert.equal(await count('#ss-list article'),0)
    await press(act('sdClear'))
    assert.match(await page.innerText('#sd-progress'),/本批全部 1 条/)
    const clear=await post(act('sdConfirmClear'),screen+'clear')
    assert.ok(latest(screen+'clear').confirm_clear)
    assert.equal(clear.counts.unread,subset.rows.length)
    await page.waitForSelector('#sd-consent',{state:'detached'})
    await close()
  }
  if(reopen) {
    await press(act('history'))
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    const d=await selectAll(),v=await begin()
    assert.equal(v.counts.keep,1)
    assert.equal(v.counts.review,1)
    assert.equal(v.counts.exclude,1)
    assert.equal(v.counts.unread,d.rows.length-3)
    assert.equal(calls('/literature'),0)
    console.log('PASS',type,'reloaded all decisions on a different port without search')
    await concurrentChange(d)
    await press('#sd-export summary')
    await press('#sd-consent','Space')
    const downloads=calls(screen+'download')
    await page.evaluate(()=>{
      const original=Date.now
      window.restoreTime=()=>{Date.now=original}
      Date.now=()=>original()+601000
    })
    try {
      await press(act('sdDownload'))
      await page.waitForSelector('#ss-root [role=alert]')
      assert.match(await page.innerText('#ss-root [role=alert]'),/过期/)
      assert.equal(await count('#sd-consent,[data-sd-row]'),0)
      assert.equal(calls(screen+'download'),downloads)
    } finally {await page.evaluate(()=>{window.restoreTime();delete window.restoreTime})}
    await post(run,preview)
    const retry=await begin()
    assert.equal(retry.counts.review,2)
    assert.ok(!await el('#sd-consent').isChecked())
    const [revoked]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(screen+'revoke')),press(act('sdClose'))])
    assert.ok(revoked.ok())
    assert.equal(latest(screen+'revoke').preview_id,retry.preview_id)
    assert.equal(await count('[data-sd-row],#sd-consent'),0)
    assert.equal(await count('#ss-head'),1)
    await close()
    assert.deepEqual((await read(reopen)).selected_bibliography_ids,reopen.selected_bibliography_ids)
    assert.equal(calls('/literature'),0)
    console.log('PASS',type,'stale second-window edit rejected, expiry blocked private download, fresh view revoked without losing summary')
    return
  }
  await plan('水二聚体','pbe0-svp')
  await go(4)
  const mixed=['crossref','doaj','cn_doaj']
  await send(['PBE0','counterpoise correction','BSSE'],mixed)
  await send(['counterpoise correction','PBE0','BSSE'],mixed)
  const p=await send(['水二聚体','氢键'],['crossref','cnjournals'])
  const before=await read(p)
  await press('#find-tools')
  await page.fill('#finder-search','本机筛读')
  await press('#finder-results [data-tool="search-summary"]')
  await page.waitForSelector(open+':focus')
  const d=await selectAll()
  const shared=d.rows.findIndex(r=>r.title_conflict),anonymous=d.rows.flatMap((r,i)=>r.doi?[]:[i])
  assert.ok(shared>=0&&anonymous.length>=2)
  const [a,b]=anonymous
  assert.equal(d.rows[a].occurrences[0].title,d.rows[b].occurrences[0].title)
  assert.equal(calls(screen+'open'),0)
  const first=await begin()
  assert.deepEqual(first.counts,{unread:d.rows.length,keep:0,review:0,exclude:0})
  assert.deepEqual(latest(screen+'open'),{...latest(preview),summary_sha256:d.summary_sha256})
  assert.equal(await count('#sd-consent'),0)
  await shot('screening-start')
  await press(group('variant'))
  await press('#ss-list summary')
  assert.match(await page.innerText('#ss-list'),/alternative title/)
  await press(mark(shared,'exclude'))
  assert.ok(await el(act('sdSave')).isDisabled())
  assert.equal(await count('#sd-reason:focus'),1)
  await page.selectOption('#sd-reason','goal')
  assert.ok(!await el(act('sdSave')).isDisabled())
  assert.ok(await el(act('ssBack')).isDisabled())
  await press(sd)
  assert.equal(await count('#sd-reason:focus'),1)
  await shot('screening-edit')
  await page.keyboard.press('Escape')
  assert.equal(await count(mark(shared,'exclude')+':focus'),1)
  assert.equal(calls(save),0)
  const kept=await set(shared,'keep','method')
  assert.equal(latest(save).row_key,first.entries[shared].row_key)
  assert.notEqual(kept.revision,first.revision)
  assert.equal(await count('#ss-list details[open]'),1)
  await press(mark(shared,'keep'))
  assert.ok(await el(act('sdSave')).isDisabled())
  await page.selectOption('#sd-status','exclude')
  assert.equal(await page.inputValue('#sd-reason'),'')
  assert.ok(await el(act('sdSave')).isDisabled())
  await press(act('sdCancel'))
  assert.deepEqual(await read(p),before)
  console.log('PASS',type,'explicit editor, Escape, reason requirement, shared DOI and project isolation')
  await press(act('ssReset'))
  await press(group('uncertain'))
  await press(filter('unread'))
  await set(a,'review','metadata',true)
  assert.equal(await count(row(b)+' .sd-status:focus'),1)
  assert.equal(await count(row(a)),0)
  await set(b,'exclude','system')
  await press(filter('all'))
  assert.match(await page.innerText(row(a)),/缺题录资料/)
  assert.match(await page.innerText(row(b)),/体系不同/)
  await shot('screening-uncertain')
  await press(act('ssReset'))
  await press(act('sdNext'))
  assert.equal(await count('.sd-status[data-saved=unread]:focus'),1)
  // A page boundary, followed by a confirmed single undo.
  await press('#sd-export summary')
  await press('#sd-consent','Space')
  await set(7,'keep','',true)
  assert.ok(!await el('#sd-consent').isChecked())
  assert.equal(await count(row(8)+' .sd-status:focus'),1)
  await press('#ss-range '+act('ssPage')+'[data-step="-1"]')
  await press('#ss-range '+act('ssPage')+'[data-step="1"]')
  await press(act('sdNext'))
  assert.equal(await count(row(8)+' .sd-status:focus'),1)
  await press('#ss-range '+act('ssPage')+'[data-step="-1"]')
  const prior=calls(save)
  await press(row(7)+' '+act('sdReset'))
  await press(act('sdCancel'))
  assert.equal(calls(save),prior)
  await press(row(7)+' '+act('sdReset'))
  const after=await post(act('sdConfirmReset'),save)
  assert.ok(latest(save).confirm_reset)
  assert.equal(after.entries[7].status,'unread')
  await page.waitForSelector(row(7)+' [data-saved=unread]')
  assert.equal(after.counts.unread,d.rows.length-3)
  await close()
  await selectAll()
  await failAndRecover(p)
  assert.deepEqual(await read(p),before)
  console.log('PASS',type,'cross-page next and undo, invalid view, injected 413/422/503, cancelled late open, isolated subset and confirmed clear')

  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await selectAll()
  const restored=await begin()
  assert.deepEqual(restored.entries,after.entries)
  await shot('screening-narrow')
  await page.fill('#ss-find','水二聚体')
  await press(mark(d.rows.findIndex(r=>r.doi.endsWith('supplement')),'review'))
  await shot('screening-narrow-title')
  await page.keyboard.press('Escape')
  await press(act('ssReset'))
  await press(filter('keep'))
  assert.equal(await count('#ss-list article'),1)
  await press('[data-ss-book]','Space')
  assert.ok(await el(act('ssBack')).isDisabled())
  await press('#sd-export summary')
  const privateZip=act('sdDownload')
  assert.ok(await el(privateZip).isDisabled())
  await press('#ss-export summary')
  await press('#ss-consent','Space')
  assert.ok(!await el('#sd-consent').isChecked())
  const summary=await download(act('ssDownload'),'MolWeave-Search-Summary.zip')
  assert.equal(calls(screen+'download'),0)
  assert.ok(await el(privateZip).isDisabled())
  await press('#sd-consent','Space')
  await press('#sd-consent','Space')
  assert.ok(await el(privateZip).isDisabled())
  await press('#sd-consent','Space')
  await shot('screening-zip')
  const file=await download(privateZip,'MolWeave-Screening.zip')
  await page.waitForSelector('#sd-consent',{state:'detached'})
  assert.equal(calls(screen+'download'),1)
  const body=latest(screen+'download')
  assert.ok(body.confirm_private)
  assert.equal(body.preview_id,restored.preview_id)
  assert.notEqual(body.preview_id,latest(pub).preview_id)
  assert.equal(body.revision,restored.revision)
  assert.equal(body.summary_sha256,restored.summary_sha256)
  assert.equal(await count('[data-sd-row]'),0)
  assert.equal(await count('[data-ss-book]:checked'),1)
  assert.match(await page.innerText('#ss-dock'),/暂选 1 篇/)
  assert.deepEqual(await read(p),before)
  execFileSync(python,['-B','-c',`import csv,hashlib,io,json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as public, zipfile.ZipFile(sys.argv[2]) as private:
    raw = public.read('summary.json')
    assert raw == private.read('summary.json')
    assert hashlib.sha256(raw).hexdigest() == sys.argv[3]
    assert not any('screening' in name for name in public.namelist())
    for z in (public, private):
        hashed = set()
        for line in z.read('SHA256SUMS').decode().splitlines():
            digest, name = line.split('  ', 1)
            assert hashlib.sha256(z.read(name)).hexdigest() == digest
            hashed.add(name)
        assert hashed | {'SHA256SUMS'} == set(z.namelist())
        for key in ['row_key', 'preview_id', sys.argv[4], sys.argv[5], sys.argv[6]]:
            assert all(key.encode() not in z.read(name) for name in z.namelist())
    rows = json.loads(raw)['rows']
    assert all('status' not in row and 'reason' not in row for row in rows)
    doc = json.loads(private.read('screening.json'))
    assert doc['format'] == 'molweave.screening.v1'
    assert doc['counts'] == {'keep':1,'review':1,'exclude':1,'unread':len(rows)-3}
    table = list(csv.reader(io.StringIO(private.read('screening.csv').decode('utf-8-sig'))))
    assert len(table)-1 == len(rows) == len(doc['rows'])
    for i, (item, line) in enumerate(zip(doc['rows'], table[1:]), 1):
        assert item['row_number'] == i == int(line[0])
        assert item['occurrences'] == rows[i-1]['occurrences']
        assert line[1] == doc['status_labels'][item['status']]
        assert line[2] == doc['reason_labels'][item['reason']]
    anon = [r for r in doc['rows'] if not r['doi']]
    assert anon[0]['reason']=='metadata' and anon[1]['reason']=='system'
    assert next(row for row in doc['rows'] if row['title_conflict'])['reason']=='method'
`,summary,file,body.summary_sha256,p.id,body.preview_id,body.revision])
  await press(act('ssAdd'))
  assert.match(await page.innerText('.package'),/跨页已选 1 篇/)
  assert.deepEqual(await read(p),before)
  const saved=await post(act('saveLibrary'),'/bibliography')
  assert.equal(saved.selected_bibliography_ids.length,1)
  assert.deepEqual(saved.selected_literature_ids,p.selected_literature_ids)
  assert.equal(calls('/literature'),3)
  console.log('PASS',type,'320px dark, long Chinese title, full private/public ZIP comparison, book draft and manual library save')
  return saved
}
