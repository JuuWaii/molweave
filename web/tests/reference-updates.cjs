// Real loopback, storage, browser and archive. Only the external work records
// are synthetic, supplied by sample_updates in offline_service.py.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const {pathToFileURL}=require('node:url')
const {checkpoint}=require('./project-comparison.cjs')
const doi=key=>'10.5555/ru-'+key
const batch=(...keys)=>keys.map(doi).join('\n')
const route='/reference-updates/'
const privateText=/DO-NOT-STORE|虚构晶格|合成材料测试刊|<script|invalid\.invalid|LOCAL-SECRET/i

module.exports=async context=>{
  const {page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,type,reopen,boot,base,work,python,env}=context
  const enter=s=>el(s).press('Enter')
  const open=async()=>{
    await enter('#ru-open')
    await el('#ru-dois:focus').waitFor()
    assert.equal(await page.inputValue('#ru-dois'),'')
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await el('#ru-open:focus').waitFor()
    assert.equal(await page.locator('#ru-dois,#ru-check,#ru-download').count(),0)
  }
  const fill=value=>page.fill('#ru-dois',value)
  const ask=(verb,body)=>page.request.post(base+'/api/projects/'+project.id+route+verb,{
    headers:{Origin:base,'X-MolWeave-Token':boot.token},data:body,maxRedirects:0
  })
  const revoked=id=>page.waitForResponse(r=>r.url().endsWith(route+'revoke')&&r.request().postDataJSON().preview_id===id)
  const calls=verb=>writes.filter(w=>w.path.endsWith(route+verb)).length
  const approve=async()=>{
    assert.ok(await el('#ru-check').isDisabled())
    await el('#ru-consent').press('Space')
    assert.ok(await el('#ru-check').isEnabled())
  }
  const preview=async()=>{
    const before=calls('check')
    const v=await post('#ru-preview',route+'preview')
    await el('#ru-consent').waitFor()
    assert.equal(calls('check'),before)
    assert.equal(await el('#ru-consent').isChecked(),false)
    assert.deepEqual(await page.locator('#ru-request code').allTextContents(),v.queries.map(q=>q.query))
    assert.ok(v.queries.every(q=>q.query==='GET https://api.crossref.org/works/'+q.doi))
    return v
  }
  const check=async()=>{
    await approve()
    const response=await post('#ru-check',route+'check')
    await el('#ru-result').waitFor()
    assert.equal(await page.locator('#ru-result a,#ru-result img,#ru-result iframe,#ru-result script').count(),0)
    assert.doesNotMatch(JSON.stringify(response),privateText)
    return response
  }
  let project=reopen||await plan('水二聚体','hf-sto3g')
  const day=(await (await page.request.get(base+'/api/reference-day')).json()).as_of
  const snapshot=()=>checkpoint(context,async()=>(await page.request.get(base+'/api/projects/'+project.id)).json(),day)
  if(reopen) {
    await enter(act('history'))
    await enter(act('open')+'[data-project="'+project.id+'"]')
    await wait()
    await go(4)
    const before=await snapshot()
    assert.deepEqual(before.snapshot,reopen.before)
    assert.equal(calls('check'),0)
    assert.equal((await ask('check',reopen.body)).status(),409)
    await open()
    await post('#ru-selected',route+'selected')
    await el('#ru-saved').waitFor()
    assert.equal(await page.inputValue('#ru-dois'),doi('original'))
    await page.clock.install()
    const stale=await preview()
    const release=revoked(stale.preview_id)
    await page.clock.fastForward((stale.expires_in+1)*1000)
    assert.equal((await release).status(),200)
    assert.match(await page.innerText('#ru-status'),/过期/)
    assert.equal(await page.inputValue('#ru-dois'),doi('original'))
    await preview()
    const prior=await check()
    const expireResult=revoked(prior.result_id)
    await page.clock.fastForward((prior.expires_in+1)*1000)
    assert.equal((await expireResult).status(),200)
    assert.equal(await el('#ru-download').count(),0)
    assert.equal(await el('#ru-result').count(),0)
    await preview()
    const again=await check()
    assert.equal(again.result.rows[0].status,'retraction')
    const drop=revoked(again.result_id)
    await close()
    assert.equal((await drop).status(),200)
    await before.verify(day)
    console.log('PASS',type,'cold restart, stale token rejected, saved selection preserved, explicit fresh check')
    return
  }
  await go(4)
  await open()
  await post('#ru-selected',route+'selected')
  await el('#ru-saved').waitFor()
  assert.match(await page.innerText('#ru-saved'),/还没有保存/)
  await close()

  // Direct DOI ingest must keep the correction visible and reject unsafe originals and notices.
  await click(act('doiOpen'))
  await page.fill('#doi-input',batch('original','notice','concern','corrected','plain','cn-title','en-title'))
  await post(act('previewDoi'),'/literature/doi/preview')
  await page.check('#doi-consent')
  const first=await post(act('submitDoi'),'/literature/doi')
  const state=first.search_history.at(-1).providers
  assert.deepEqual(state.map(x=>x.status),['unsupported','unsupported','unsupported','ok','ok','unsupported','unsupported'])
  assert.match(state[0].message,/撤稿/)
  assert.match(state[1].message,/通知/)
  assert.match(state[2].message,/关切/)
  for(const marked of state.slice(5)) assert.match(marked.message,/通知/)
  const books=first.literature.filter(x=>x.doi?.startsWith('10.5555/ru-'))
  assert.deepEqual(books.map(x=>x.doi).sort(),['corrected','plain'].map(doi))
  assert.match(books.find(x=>x.doi===doi('corrected')).update_note,/更正/)
  await click(act('filterLibrary'))
  await page.fill('#library-filter [name=keyword]','10.5555/ru-')
  await click('#library-filter [type=submit]')
  await el('article.ref .ru-note').waitFor()
  assert.match(await el('article.ref .ru-note').innerText(),/更正/)
  console.log('PASS',type,'exact DOI import blocked retraction, notice, concern and EN/ZH markers, surfaced correction')

  // Older/local records are not adjudicated on import or through this read-only check.
  const journal='合成材料测试刊'
  const rows=['一','二'].map((suffix,i)=>({
    id:'demo'+i,type:'article-journal',title:'虚构晶格甲乙'+suffix,'container-title':journal,
    ...(i?{}:{DOI:doi('original')}),author:[{literal:'虚构材料组'}],issued:{'date-parts':[[2006,3]]},
    volume:'9',issue:'2',page:i?'35-47':'11-29'
  }))
  await click(act('importRefs'))
  await page.selectOption('#import-refs [name=format]','csl-json')
  await page.fill('#ref-text',JSON.stringify(rows))
  await post(act('cslPreview'),'/literature/import/preview')
  await page.check('[name=authorized]')
  await post('#import-refs [type=submit]','/literature/import')
  await click(act('filterLibrary'))
  await page.fill('#library-filter [name=journal]',journal)
  await click('#library-filter [type=submit]')
  const book=title=>page.locator('article.ref').filter({hasText:title}).first().locator('[data-book]')
  for(const row of rows) await book(row.title).check()
  project=await post(act('saveLibrary'),'/bibliography')
  assert.equal(project.selected_bibliography_ids.length,2)
  const before=await snapshot(),start=writes.length
  const scope={plan_id:project.selected_plan_id,updated_at:project.updated_at}
  await book(rows[0].title).uncheck()
  await open()
  assert.match(await page.innerText('#reference-updates'),/未保存/)
  await fill('https://doi.org/'+doi('plain').toUpperCase())
  const saved=await post('#ru-selected',route+'selected')
  await el('#ru-saved').waitFor()
  assert.deepEqual(latest(route+'selected'),scope)
  assert.deepEqual(saved.dois,[doi('original')])
  assert.equal(saved.missing.length,1)
  assert.match(await page.innerText('#ru-saved'),/缺少可用 DOI 的书目序号/)
  assert.equal(await page.inputValue('#ru-dois'),'https://doi.org/'+doi('plain').toUpperCase()+'\n'+doi('original'))
  const nine=batch('original','notice','corrected','plain','timeout','missing','wrong','unknown','concern')
  await fill(nine)
  assert.ok(await el('#ru-preview').isDisabled())
  assert.equal(await page.inputValue('#ru-dois'),nine)
  assert.match(await page.innerText('#ru-count'),/9 行.*分批/)
  await fill('LOCAL-SECRET')
  await enter('#ru-preview')
  assert.match(await page.innerText('#ru-status'),/第 1 项/)
  assert.equal(calls('preview'),0)
  await fill(batch('original','notice')+'\nhttps://doi.org/'+doi('original').toUpperCase())
  const old=await preview()
  assert.deepEqual(old.dois,[doi('original'),doi('notice')])
  assert.match(await page.innerText('#ru-request'),/合并 1/)
  await approve()
  const drop=revoked(old.preview_id)
  await fill(doi('plain'))
  assert.equal((await drop).status(),200)
  assert.equal(await page.locator('#ru-consent').count(),0)
  assert.equal(calls('check'),0)
  const denied=await preview()
  assert.equal((await ask('check',{...scope,preview_id:denied.preview_id,dois:denied.dois,consent:false})).status(),403)
  await enter('#ru-back')
  assert.equal(calls('check'),0)
  const expired=await preview()
  assert.equal((await ask('revoke',{preview_id:expired.preview_id})).status(),200)
  await approve()
  await post('#ru-check',route+'check',409)
  await el('#ru-preview:enabled').waitFor()
  assert.equal(await page.inputValue('#ru-dois'),doi('plain'))
  assert.equal(await el('#ru-download').count(),0)
  await shot('updates-recover')
  console.log('PASS',type,'draft retained, saved import, missing DOI, no truncation, dedup, edit revocation, 409 recovery')

  // A paused request is released only after the exact token has been revoked.
  const queued=await preview()
  await approve()
  let arrived,release
  const paused=new Promise(resolve=>{arrived=resolve})
  const turn=new Promise(resolve=>{release=resolve})
  await page.route('**'+route+'check',async handler=>{
    arrived()
    await turn
    await handler.continue()
  },{times:1})
  await enter('#ru-check')
  await paused
  const cancelled=revoked(queued.preview_id)
  await enter('#ru-stop')
  assert.equal((await cancelled).status(),200)
  const refused=page.waitForResponse(r=>r.url().endsWith(route+'check')&&
    r.request().postDataJSON().preview_id===queued.preview_id)
  release()
  assert.equal((await refused).status(),409)
  assert.equal(await el('#ru-result').count(),0)
  // Hold an already issued reply across cancel and a new preview; revoke that exact late result.
  const active=await preview()
  await approve()
  let report,resume
  const gated=new Promise(resolve=>{report=resolve})
  const released=new Promise(resolve=>{resume=resolve})
  await page.route('**'+route+'check',async handler=>{
    const response=await handler.fetch()
    report(await response.json())
    await released
    await handler.fulfill({response})
  },{times:1})
  await enter('#ru-check')
  const late=await gated
  const retire=revoked(active.preview_id)
  await enter('#ru-stop')
  assert.equal((await retire).status(),200)
  const oldResult=revoked(late.result_id)
  await fill(batch('original','notice','corrected','plain','timeout','missing','wrong','unknown'))
  const v=await preview()
  await shot('updates-preview')
  resume()
  assert.equal((await oldResult).status(),409)
  assert.equal(await el('#ru-result').count(),0)
  assert.ok(await el('#ru-consent').isVisible())
  const {result,result_id}=await check()
  const body=latest(route+'check')
  assert.deepEqual(body,{...scope,dois:v.dois,preview_id:v.preview_id,consent:true})
  assert.deepEqual(result.rows.map(r=>r.status),['retraction','notice','correction','none','unavailable','missing','mismatch','unknown'])
  assert.match(await page.innerText('#ru-result>.ru-note'),/优先核对第 1 项/)
  const original=el('[data-status=retraction]')
  assert.equal(await original.locator('.ru-event').count(),1)
  assert.equal(await original.locator('li').count(),2)
  assert.match(await original.innerText(),/原文收到通知[\s\S]*出版方[\s\S]*Retraction Watch/)
  assert.match(await page.innerText('[data-status=notice]'),/本条是通知[\s\S]*被更新的原文 DOI.*ru-original/)
  assert.match(await page.innerText('[data-status=correction]'),/更正不等于撤稿[\s\S]*仅年/)
  assert.match(await page.innerText('[data-status=unavailable]'),/超时/)
  await shot('updates-results')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await el('#ru-result').evaluate(n=>n.scrollIntoView({block:'start'}))
  await shot('updates-dark-320')
  const [d]=await Promise.all([page.waitForEvent('download'),enter('#ru-download')])
  assert.equal(d.suggestedFilename(),'MW-reference-updates.zip')
  assert.ok(await el('#ru-download').isDisabled())
  const request=latest(route+'download')
  assert.deepEqual(request,{...scope,result_id,confirmed:true})
  assert.equal((await ask('download',request)).status(),409)
  const zip=path.join(work,type+'-updates.zip'),reportFile=zip+'.html'
  await d.saveAs(zip)
  execFileSync(python,['-IB','-c',`import sys,json,hashlib,zipfile
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    for line in z.read('SHA256SUMS').decode().splitlines():
        sha,name=line.split(None,1)
        assert hashlib.sha256(z.read(name)).hexdigest()==sha
    payload=json.loads(z.read('updates.json'))
    assert payload['provider']=='Crossref'
    assert payload['rows']==json.load(sys.stdin)
    Path(sys.argv[2]).write_bytes(z.read('report.html'))
    assert b'DO-NOT-STORE' not in b''.join(z.read(name) for name in z.namelist())
`,zip,reportFile],{env,input:JSON.stringify(result.rows)})
  const html=fs.readFileSync(reportFile,'utf8')
  assert.doesNotMatch(html,privateText)
  for(const key of [project.id,project.name,result_id,v.preview_id,boot.token].filter(Boolean)) assert.ok(!html.includes(key))
  assert.match(await page.innerText('#ru-export'),/下载许可已用完/)
  assert.equal(calls('download'),1)
  assert.ok(await el('#ru-download').isDisabled())
  await enter('#ru-clear')
  assert.equal(await el('#ru-result').count(),0)
  assert.equal(await page.inputValue('#ru-dois'),'')
  await fill(batch('concern','conflict','limit','plain'))
  await preview()
  await shot('updates-preview-320')
  const limited=await check()
  assert.deepEqual(limited.result.rows.map(x=>x.status),['concern','conflict','unavailable','unavailable'])
  assert.equal(limited.result.rows[3].checked_at,'')
  assert.match(await page.innerText('#ru-result'),/未发送/)
  assert.match(await page.innerText('#ru-result>.ru-note'),/优先核对第 1 项.*关切.*第 2 项.*冲突/)
  const removed=revoked(limited.result_id)
  await close()
  assert.equal((await removed).status(),200)
  assert.equal((await ask('download',{...scope,result_id:limited.result_id,confirmed:true})).status(),409)
  assert.equal(await book(rows[0].title).isChecked(),false)
  assert.equal(await book(rows[1].title).isChecked(),true)
  assert.ok(writes.slice(start).every(w=>w.path.startsWith('/api/projects/'+project.id+route)))
  assert.doesNotMatch(JSON.stringify(writes.slice(start)),privateText)
  await before.verify(day)
  console.log('PASS',type,'directional evidence, late result revoked, partial failure, limit, 320px, keyboard, immutable files, ZIP')

  const url=pathToFileURL(reportFile).href,external=[]
  const offline=await page.context().browser().newPage({javaScriptEnabled:false,viewport:{width:320,height:844}})
  try {
    await offline.route('**/*',r=>{
      if(r.request().url()===url) return r.continue()
      external.push(r.request().resourceType())
      return r.abort()
    })
    await offline.goto(url)
    assert.equal(await offline.locator('section').count(),8)
    assert.equal(await offline.locator('a,script,img,iframe').count(),0)
    assert.match(await offline.innerText('body'),/撤稿[\s\S]*retraction-watch[\s\S]*更正/)
    assert.ok(await offline.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    assert.deepEqual(external,[])
    await offline.screenshot({path:path.join(work,type+'-updates-report-320.png')})
  } finally {await offline.close()}
  return {id:project.id,before:before.snapshot,body}
}
