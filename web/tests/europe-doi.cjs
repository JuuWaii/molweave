// MW_WEB_EUROPE_DOI. Real local service and files. External providers are synthetic.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,type,work,python,env,reopen,boot,base})=>{
  const europe='europe_pmc',doi='/literature/doi',dual='/curation/compare'
  const prefix='10.5555/compare-',target=prefix+'title',number='004208'
  const title='CrystalGrid teaching model.',basis='已按合成题录独立核对，仅采用题名'
  const ref=k=>page.locator('article.ref').filter({hasText:prefix+k}).first()
  const enter=s=>el(s).press('Enter')
  const field=k=>'#book-editor [name='+k+']'
  const form=()=>el('#book-editor').evaluate(f=>Object.fromEntries(new FormData(f)))
  async function filter(){
    await click(act('filterLibrary'))
    await page.fill('#library-filter [name=keyword]',prefix)
    await click('#library-filter [type=submit]')
  }
  const project=reopen||await plan('水二聚体','hf-sto3g')
  const direct=(suffix,data)=>page.request.post(base+'/api/projects/'+project.id+suffix,{
    headers:{Origin:base,'X-MolWeave-Token':boot.token},data,maxRedirects:0
  })
  const revoked=(suffix,id)=>page.waitForResponse(r=>r.url().endsWith(suffix+'/revoke')&&
    Object.values(r.request().postDataJSON()).includes(id))
  const file=ext=>path.join(work,type+'-europe.'+ext)
  async function download(selector,ext) {
    const [d]=await Promise.all([page.waitForEvent('download'),enter(selector)])
    await wait()
    const bytes=fs.readFileSync(await d.path())
    if(!reopen) fs.writeFileSync(file(ext),bytes)
    else assert.deepEqual(bytes,fs.readFileSync(file(ext)))
    return bytes.toString('utf8')
  }
  async function books() {
    for(const ext of ['enw','ris','csl.json']) {
      const text=await download(act('bibliography')+'[data-ext="'+ext+'"]',ext)
      assert.doesNotMatch(text,/Example49|DO-NOT-STORE|MED:23456|合成题录/)
      if(ext==='csl.json') {
        const [book]=JSON.parse(text)
        assert.equal(book.title,title)
        assert.equal(book.DOI,target)
        assert.equal(book.number,number)
        assert.deepEqual(book.issued['date-parts'],[[2007,9]])
        assert.equal(book.author.length,1)
        assert.ok(!book.page)
      } else {
        assert.ok(text.includes(title)&&text.includes(target)&&text.includes('Crossref / Europe PMC'))
        assert.ok(text.includes((ext==='enw'?'%] ':'C7  - ')+number))
        assert.doesNotMatch(text,/^(?:%P |SP  - )/m)
      }
    }
  }
  if(reopen) {
    await enter(act('history'))
    await enter(act('open')+'[data-project="'+project.id+'"]')
    await wait()
    await go(4)
    await click(act('library'))
    await filter()
    await ref('title').locator('.book-details>summary').first().press('Enter')
    const history=await ref('title').innerText()
    assert.ok(history.includes(basis)&&history.includes('MED:23456')&&history.includes('Europe PMC'))
    await books()
    await ref('title').locator(act('bookRemove')).press('Enter')
    await page.check('#remove-confirmed')
    const restored=await post(act('removeSave'),'/curation/remove')
    assert.deepEqual(restored.literature,reopen.original)
    assert.deepEqual(restored.selected_bibliography_ids,[])
    assert.deepEqual(restored.curated,[])
    assert.ok(!writes.some(w=>w.path.includes(dual)||w.path.includes(doi)))
    console.log('PASS',type,'MW_WEB_EUROPE_DOI cold reopen, byte-identical ENW/RIS/CSL, preserved original on withdrawal')
    return
  }
  await go(4)
  await click(act('doiOpen'))
  await page.fill('#doi-input',[target,prefix+'empty'].join('\n'))
  const first=await post(act('previewDoi'),doi+'/preview')
  assert.deepEqual(first.sources,['crossref'])
  await page.check('#doi-consent')
  const start=await post(act('submitDoi'),doi)
  const original=start.literature.find(r=>r.doi===target)
  assert.equal(original.article_number,number)
  await click(act('doiOpen'))
  const batch=['range','wrong','multiple','timeout','denied','skipped'].map(k=>prefix+k)
  await page.fill('#doi-input',['https://doi.org/'+batch[0].toUpperCase(),...batch].join('\n'))
  const token=await post(act('previewDoi'),doi+'/preview')
  await page.check('#doi-consent')
  const drop=revoked(doi,token.preview_id)
  await page.selectOption('#doi-source',europe)
  assert.equal((await drop).status(),200)
  assert.equal(await page.locator('#doi-consent').count(),0)
  const single=await post(act('previewDoi'),doi+'/preview')
  assert.deepEqual(single.dois,batch)
  assert.deepEqual(single.sources,[europe])
  assert.ok(await el(act('submitDoi')).isDisabled())
  assert.equal(await page.locator('#openalex-key,#alex-mode').count(),0)
  await el('#doi-consent').press('Space')
  const p=await post(act('submitDoi'),doi)
  assert.deepEqual(latest(doi),{plan_id:p.selected_plan_id,source:europe,preview_id:single.preview_id,dois:batch,consent:true})
  const statuses=p.search_history.at(-1).providers
  assert.deepEqual(statuses.map(o=>o.status),['ok','mismatch','ambiguous','timeout','auth_error','skipped'])
  assert.ok(statuses.every(o=>o.source===europe))
  assert.equal(p.literature.find(r=>r.doi===batch[0]).pages,'42-57')
  assert.ok(!p.literature.some(r=>batch.slice(1).includes(r.doi)))
  assert.doesNotMatch(JSON.stringify(p),/DO-NOT-STORE/)
  console.log('PASS',type,'single-provider DOI batch, original range, ambiguity, mismatch and timeout without fallback')

  const open=async key=>{
    await ref(key).locator(act('bookCorrect')).press('Enter')
    await enter('#dual-source summary')
    assert.equal(await page.inputValue('#compare-source'),'openalex')
  }
  const choose=()=>page.selectOption('#compare-source',europe)
  const preview=async()=>{
    const v=await post(act('comparePreview'),dual+'/preview')
    assert.deepEqual(v.sources,['crossref',europe])
    assert.deepEqual(latest(dual+'/preview'),{plan_id:p.selected_plan_id,reference_id:v.reference_id,secondary_source:europe})
    assert.equal(await page.locator('#openalex-key,#alex-mode').count(),0)
    assert.equal(v.queries[1].url,'https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI%3A%22'+
      encodeURIComponent(v.doi)+'%22&format=json&pageSize=4&resultType=core')
    assert.ok(await el(act('compareRun')).isDisabled())
    await el('#compare-consent').press('Space')
    return v
  }
  await filter()
  await open('empty')
  await choose()
  const cancelled=await preview()
  const cancelledResponse=revoked(dual,cancelled.preview_id)
  await enter(act('compareStop'))
  assert.equal((await cancelledResponse).status(),200)
  assert.equal(await page.locator('#compare-consent').count(),0)
  assert.equal(writes.filter(w=>w.path.endsWith(dual)).length,0)
  await preview()
  const empty=await post(act('compareRun'),dual)
  assert.equal(empty.options[1].record,null)
  assert.equal(empty.source_status.europe_pmc,'unavailable')
  assert.equal(empty.options[0].record.doi,prefix+'empty')
  assert.match(await page.innerText('#compare-panel'),/0 条/)
  assert.equal(await page.locator(act('bookTake')+'[data-i="2"]').count(),0)
  const detached=revoked(dual,empty.comparison_id)
  await page.selectOption('#compare-source','openalex')
  assert.equal((await detached).status(),200)
  assert.equal(await page.locator('#compare-list').count(),0)
  await page.keyboard.press('Escape')
  await page.waitForSelector('dialog',{state:'hidden'})

  await open('title')
  await page.fill(field('basis'),basis)
  const before=await form()
  await post(act('comparePreview'),dual+'/preview')
  const keyed=await post('#alex-mode',dual+'/preview')
  await page.fill('#openalex-key','TEST-ONLY-NEVER-SENT')
  await page.check('#compare-consent')
  const rev=revoked(dual,keyed.preview_id)
  await choose()
  assert.equal((await rev).status(),200)
  assert.equal(await page.locator('#openalex-key,#compare-consent').count(),0)
  assert.deepEqual(await form(),before)
  assert.equal(writes.filter(w=>w.path.endsWith(dual)).length,1)
  assert.equal((await direct(dual,{plan_id:p.selected_plan_id,reference_id:original.id,consent:true,
    preview_id:keyed.preview_id,use_openalex_key:true,openalex_api_key:'TEST-ONLY-EXPIRED'})).status(),409)
  // A stopped request still in transit cannot use its original permission.
  const stopped=await preview()
  let release,arrive
  const queued=new Promise(resolve=>{arrive=resolve})
  const turn=new Promise(resolve=>{release=resolve})
  await page.route('**'+dual,async route=>{
    arrive()
    await turn
    await route.continue()
  },{times:1})
  await enter(act('compareRun'))
  await queued
  const stoppedRevoke=revoked(dual,stopped.preview_id)
  await enter(act('compareStop'))
  assert.equal((await stoppedRevoke).status(),200)
  const refused=page.waitForResponse(r=>r.url().endsWith(dual)&&r.request().postDataJSON().preview_id===stopped.preview_id)
  release()
  assert.equal((await refused).status(),409)
  assert.equal(await page.locator('#compare-consent,#compare-list').count(),0)
  const expired=await preview()
  const expire={plan_id:p.selected_plan_id,preview_id:expired.preview_id}
  assert.equal((await direct(dual+'/revoke',expire)).status(),200)
  await post(act('compareRun'),dual,409)
  await el(act('comparePreview')).waitFor()
  assert.deepEqual(await form(),before)
  // Delay a real, already consumed confirmation. A replacement preview must survive its stale reply.
  await preview()
  let report,resume
  const gated=new Promise(resolve=>{report=resolve})
  const released=new Promise(resolve=>{resume=resolve})
  await page.route('**'+dual,async route=>{
    const response=await route.fetch()
    report(await response.json())
    await released
    await route.fulfill({response})
  },{times:1})
  await enter(act('compareRun'))
  const old=await gated
  const stale=revoked(dual,old.comparison_id)
  await page.selectOption('#compare-source','openalex')
  await choose()
  const v=await preview()
  resume()
  assert.equal((await stale).status(),200)
  assert.equal(await page.locator('#compare-list').count(),0)
  assert.ok(await page.isChecked('#compare-consent'))
  const c=await post(act('compareRun'),dual)
  await el('#compare-list').waitFor()
  assert.deepEqual(latest(dual),{plan_id:p.selected_plan_id,reference_id:original.id,secondary_source:europe,preview_id:v.preview_id,consent:true})
  const option=c.options[1]
  assert.equal(option.identity,'MED:23456')
  assert.equal(option.record.pages,number)
  assert.equal(option.record.authors.length,49)
  assert.equal(option.record.date,'2007-09-19')
  assert.equal(c.options[0].record.article_number,number)
  assert.deepEqual(await form(),before)
  assert.match(await page.innerText('#compare-panel'),/MED:23456/)
  assert.doesNotMatch(JSON.stringify(writes),/TEST-ONLY-NEVER-SENT/)
  await el('#compare-list').evaluate(n=>n.scrollIntoView())
  await shot('europe-fields')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  const authors=el('#compare-list .byline-list')
  await authors.locator('summary').press('Enter')
  assert.equal(await authors.locator('li').count(),49)
  assert.deepEqual(await authors.locator('li').allTextContents(),option.record.authors)
  await shot('europe-byline-mobile')
  const take=act('bookTake')+'[data-field="title"][data-i="2"]'
  const adopt=k=>enter(act('bookTake')+'[data-field="'+k+'"][data-i="2"]')
  await adopt('authors')
  assert.deepEqual(await form(),{...before,authors:option.record.authors.join('\n')})
  assert.match(await page.innerText('#author-index summary'),/49/)
  await enter(act('bookUndo'))
  await enter('#dual-source summary')
  await adopt('pages')
  assert.deepEqual(await form(),{...before,pages:number})
  await enter(act('bookUndo'))
  await enter('#dual-source summary')
  await enter(take)
  assert.deepEqual(await form(),{...before,title})
  await enter(act('bookUndo'))
  assert.deepEqual(await form(),before)
  await enter('#dual-source summary')
  await enter(take)
  const submit='#book-editor [type=submit]'
  const previous=await post(submit,'/curation/preview')
  await page.check('#book-confirmed')
  const receipt={...latest('/curation/preview'),preview_id:previous.preview_id,confirmed:true}
  await enter('#dual-source summary')
  const removed=revoked(dual,c.comparison_id)
  await page.selectOption('#compare-source','openalex')
  assert.equal((await removed).status(),200)
  assert.equal(await page.locator('#book-confirmed,#compare-list').count(),0)
  assert.deepEqual(await form(),{...before,title})
  assert.equal((await direct('/curation/save',receipt)).status(),409)
  await choose()
  await preview()
  const final=await post(act('compareRun'),dual)
  await enter(act('compareClose'))
  assert.notEqual(final.comparison_id,c.comparison_id)
  const view=await post(submit,'/curation/preview')
  assert.equal(latest('/curation/preview').comparison_id,final.comparison_id)
  assert.deepEqual(view.record.curation.options,final.options)
  assert.match(await page.innerText('#book-preview'),/MED:23456/)
  await shot('europe-copy-mobile')
  assert.ok(await el(act('bookSave')).isDisabled())
  await el('#book-confirmed').press('Space')
  const saved=await post(act('bookSave'),'/curation/save')
  const [copy]=saved.curated
  assert.equal(copy.title,title)
  assert.equal(copy.curation.compared_at,final.compared_at)
  assert.deepEqual(copy.curation.options,final.options)
  assert.deepEqual(copy.authors,original.authors)
  assert.equal(copy.article_number,number)
  assert.ok(!copy.pages&&!copy.scie&&!copy.verified&&!copy.method_verified)
  assert.deepEqual(copy.eligible,{jcr:false,cas:false})
  assert.deepEqual(saved.literature,p.literature)
  assert.deepEqual(saved.selected_literature_ids,p.selected_literature_ids)
  assert.deepEqual(saved.selected_bibliography_ids,[])
  await filter()
  await ref('title').locator('[data-book]').check()
  const selected=await post(act('saveLibrary'),'/bibliography')
  assert.deepEqual(selected.selected_bibliography_ids,[copy.id])
  await books()
  await download(act('export'),'zip')
  execFileSync(python,['-IB','-c',`import json,sys,zipfile
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    data=b''.join(z.read(name) for name in z.namelist())
    copy,=json.loads(z.read('bibliography/records.json'))
    cross,second=copy['curation']['options']
    assert cross['source']=='crossref' and second['source']=='europe_pmc'
    assert second['identity']=='MED:23456' and second['record']['doi']==copy['doi']
    assert len(second['record']['authors'])==49 and copy['authors']==['Example, X']
    assert copy['article_number']==second['record']['pages']=='004208' and not copy['pages']
    assert copy['date']=='2007-09' and second['record']['date']=='2007-09-19'
    assert b'DO-NOT-STORE' not in data and b'TEST-ONLY-' not in data
    for ext in ('enw','ris','csl.json'):
        assert z.read('bibliography/bibliography.'+ext)==Path(sys.argv[1]).with_suffix('.'+ext).read_bytes()
`,file('zip')],{env})
  console.log('PASS',type,'source change, late reply, expired permission, independent provenance, 49 authors, single field, report')
  return {id:p.id,original:p.literature}
}
