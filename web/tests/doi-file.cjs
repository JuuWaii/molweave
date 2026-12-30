// All records were written for the offline exercise. Real loopback, parser,
// storage and exports. The only simulated service here is Crossref.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const fs=require('node:fs')
const path=require('node:path')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,type,work,python,env,reopen,boot,base})=>{
  const title='CO 在铂表面的红外变化',translated='Infrared change of CO on platinum'
  const doi='10.5555/mw-100-model',other='10.5555/mw-100-other',journal='材料教学刊',issn='0378-5955'
  const ris=(id='',name=title,where='SP  - 17',year=2022)=>[
    'TY  - JOUR','TI  - '+name,'AU  - 甲一','JF  - '+journal,'SN  - '+issn,'PY  - '+year,
    'VL  - 31','IS  - 2',where,id&&'DO  - '+id,'ER  -'].filter(Boolean).join('\n')+'\n'
  const original=ris('',title,'SP  - 17\nEP  - 25')
  const spare='晶体硅的练习题录'
  const initialText=original+ris('',spare,'SP  - 5\nEP  - 9')
  const article=`@article{demo, title={${title}}, author={甲一}, journal={${journal}}, year={2022},
    issn={${issn}}, volume={31}, number={2}, pages={17--25}, doi={${doi}}}`
  const enw=['%0 Journal Article','%T '+translated,'%A Jia, Yi','%J Model journal for teaching','%@ '+issn,
    '%D 2022','%V 31','%N 2','%P 17','%R '+doi.toUpperCase()].join('\n')
  const preview='/doi-finder/file-preview',apply='/doi-finder/file-apply',revoke='/doi-finder/revoke'
  const review=i=>'#finder-reviewed-'+i,hit=i=>'[data-doi-position="'+i+'"]',take=i=>hit(i)+' '+act('doiFileTake')
  const submit='#df-compare',status='#finder-status',results='#finder-results',mode='#finder-mode'
  const enter=s=>el(s).press('Enter'),space=s=>el(s).press('Space'),read=s=>el(s).innerText()
  const absent=async s=>assert.equal(await page.locator(s).count(),0,s)
  const values=()=>el('#book-editor').evaluate(form=>Object.fromEntries(new FormData(form)))
  const book=k=>'#book-editor [name='+k+']'
  const ref=page.locator('article.ref').filter({hasText:title}).first()
  const snapshot=async()=> (await fetch(base+'/api/projects/'+project.id)).json()
  const direct=(endpoint,data)=>page.request.post(base+'/api/projects/'+project.id+endpoint,{
    headers:{Origin:base,'X-MolWeave-Token':boot.token},data,maxRedirects:0
  })
  // Hold the real response until the user has switched source or cancelled.
  async function hold(endpoint) {
    let resume,deliver
    const paused=new Promise(resolve=>{resume=resolve})
    const delivered=new Promise(resolve=>{deliver=resolve})
    await page.route('**'+endpoint,async route=>{
      const response=await route.fetch()
      deliver(await response.json())
      await paused
      await route.fulfill({response})
    },{times:1})
    return {delivered,resume}
  }
  const choice=(v,i=0,source=latest(preview))=>{
    const {reference_id,updated_at,plan_id}=source
    return {reference_id,updated_at,plan_id,format:v.format,source_sha256:v.source_sha256,
      result_id:v.result_id,doi:v.items[i].doi,position:v.items[i].position,reviewed:true,translation_reviewed:v.items[i].requires_translation}
  }
  const gb=s=>execFileSync(python,['-IB','-c','import sys;sys.stdout.buffer.write(sys.stdin.buffer.read().decode().encode("gb18030"))'],{input:s,env})
  const pick=async buffer=>{
    const [chooser]=await Promise.all([page.waitForEvent('filechooser'),enter('#df-pick')])
    await chooser.setFiles({name:'LOCAL-PRIVATE-NAME.ris',mimeType:'text/plain',buffer})
  }
  const capture=async(s,name)=>{
    await el(s).evaluate(n=>n.scrollIntoView({block:'center'}))
    await shot('doi-file-'+name)
  }
  async function compare(text,format){
    const v=await post(submit,preview)
    await page.waitForSelector('#df-summary:focus, #finder-status:not(:empty):focus')
    assert.ok(await el('#df-summary').count(),await read(status))
    const request=latest(preview)
    assert.deepEqual(Object.keys(request).sort(),['format','plan_id','reference_id','text','updated_at'])
    assert.equal(request.text,text)
    assert.equal(v.format,format)
    assert.equal(v.provider,'local')
    assert.equal(v.source_sha256,createHash('sha256').update(text).digest('hex'))
    await absent('#finder-results input:checked')
    return v
  }
  async function exports(){
    for(const ext of ['enw','ris','csl.json']){
      const [d]=await Promise.all([page.waitForEvent('download'),enter(act('bibliography')+'[data-ext="'+ext+'"]')])
      const file=path.join(work,type+'-doi-file.'+ext)
      await d.saveAs(file+(reopen?'.again':''))
      await wait()
      const data=fs.readFileSync(file,'utf8')
      if(reopen) assert.equal(fs.readFileSync(file+'.again','utf8'),data)
      assert.doesNotMatch(data,/Infrared change|Model journal|LOCAL-PRIVATE|mw-100-other|草稿依据|Jia, Yi/)
      if(ext==='csl.json'){
        const records=JSON.parse(data)
        assert.equal(records.length,1)
        const [row]=records
        assert.equal(row.DOI,doi)
        assert.equal(row.title,title)
        assert.equal(row['container-title'],journal)
        assert.equal(row.page,'17-25')
        assert.deepEqual(row.issued['date-parts'],[[2022]])
        assert.deepEqual(row.author,[{literal:'甲一'}])
      }else{
        const enw=ext==='enw'
        for(const tag of enw?['%A 甲一','%T '+title,'%P 17-25','%R '+doi]:
          ['AU  - 甲一','TI  - '+title,'SP  - 17','EP  - 25','DO  - '+doi])
          assert.ok(data.split(/\r?\n/).includes(tag),tag)
      }
    }
  }
  const project=reopen||await plan('水二聚体','hf-sto3g')
  if(reopen){
    await enter(act('history'))
    await enter(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
  }
  await go(4)
  await click(act('library'))
  if(reopen){
    const saved=await snapshot()
    assert.deepEqual(saved.literature,reopen.literature)
    assert.deepEqual(saved.selected_bibliography_ids,[reopen.copy])
    assert.equal(saved.updated_at,reopen.token.updated_at)
    assert.equal((await direct(apply,reopen.token)).status(),409)
    await exports()
    await click(act('filterLibrary'))
    await page.fill('#library-filter [name=keyword]',title)
    await click('#library-filter [type=submit]')
    await ref.locator(act('bookRemove')).press('Enter')
    await page.check('#remove-confirmed')
    const restored=await post(act('removeSave'),'/curation/remove')
    assert.deepEqual(restored.literature,reopen.literature)
    assert.deepEqual(restored.selected_bibliography_ids,[])
    await ref.locator(act('doiFind')).press('Enter')
    await enter('#finder-to-file')
    assert.equal(await page.inputValue('#df-text'),'')
    await absent('[data-doi-position]')
    await page.clock.install()
    await page.fill('#df-text',article)
    const lease=await compare(article,'bibtex')
    await enter(hit(1)+' summary')
    await space(review(1))
    const expired=page.waitForResponse(r=>r.url().endsWith(revoke))
    await page.clock.fastForward(601000)
    assert.equal((await expired).status(),200)
    assert.match(await read(status),/过期/)
    await absent(take(1))
    assert.equal((await direct(apply,choice(lease))).status(),409)
    await enter('#finder-cancel')
    assert.equal(await page.inputValue(book('doi')),'')
    console.log('PASS',type,'cold restart, byte-identical ENW/RIS/CSL, removal, unchanged original, stale and expired tickets refused')
    return
  }

  await enter(act('importRefs'))
  await page.setInputFiles('#ref-file',{name:'exercise.ris',mimeType:'text/plain',buffer:gb(initialText)})
  await page.waitForFunction(s=>document.querySelector('#ref-text').value===s,initialText)
  assert.match(await read('#ref-decoded'),/GB18030/)
  await post(act('cslPreview'),'/literature/import/preview')
  await page.check('#ref-permission input')
  const initial=await post('#import-refs button[type=submit]','/literature/import')
  const r=initial.literature.find(row=>row.title===title)
  assert.ok(r&&!r.doi&&r.issns.includes(issn))
  assert.equal(r.pages,'17-25')
  const before=await snapshot()
  await ref.locator(act('bookCorrect')).press('Enter')
  await page.fill(book('basis'),'草稿依据，仅供本机练习')
  const draft=await values()
  await page.keyboard.press('Escape')
  await page.waitForSelector('dialog',{state:'hidden'})
  const start=writes.length
  await ref.locator(act('doiFind')).press('Enter')
  await enter('#finder-to-file')
  assert.equal(await el('#df-pick:focus').count(),1)
  await pick(Buffer.from([0,1,0]))
  await page.waitForSelector('#finder-status:focus')
  assert.ok(await el(submit).isDisabled())
  await enter('#df-clear')
  await page.fill('#df-text','Not a bibliography')
  await post(submit,preview,422)
  await page.waitForSelector('#finder-status:focus')
  assert.equal(await page.inputValue('#df-text'),'Not a bibliography')
  await absent('[data-doi-position]')
  await enter('#df-clear')
  // Position 1 has no DOI. Keep both duplicate occurrences and all incompatible candidates.
  const mixed=(original+ris(doi,title.replace('CO','Co'))+ris(other,title,'C7  - 17')+
    ris(other,title,'SP  - 17',2020)+ris(doi)+ris(doi)+ris(other,title,'SP  - 18')+
    ris(other,title,'SP  - 17').replace('VL  - 31','VL  - 30')+ris(other,title,'SP  - 17').replace('IS  - 2','IS  - 1')).replaceAll('\n','\r\n')
  await page.selectOption('#df-encoding','gb18030')
  await pick(gb(mixed))
  await page.waitForFunction(()=>document.querySelector('#df-info').textContent.includes('GB18030'))
  assert.ok(await el('#df-text').isHidden())
  assert.equal(writes.length,start+1)
  await capture('#df-source','source')
  const rejection=await compare(mixed,'ris')
  assert.equal(rejection.returned,9)
  assert.deepEqual(rejection.skipped.map(s=>s.position),[1])
  assert.deepEqual(rejection.items.map(s=>s.position),[2,3,4,5,6,7,8,9])
  assert.equal(rejection.items.some(s=>s.can_apply),false)
  assert.equal(rejection.items[0].start_line,12)
  for(const [index,reason] of [[0,/大小写|CO 与 Co/],[1,/文章号/],[2,/年份/],[3,/同一 DOI/],[5,/首页/],[6,/卷/],[7,/期/]])
    assert.match(rejection.items[index].blocked_reason,reason)
  await absent(act('doiFileTake'))
  await capture('#df-summary','conflicts')
  await enter('#df-next')
  assert.match(await read(results),/第 9 条/)
  await enter('#df-prev')
  await enter(hit(2)+' summary')
  assert.match(await read(hit(2)),/Co 在铂表面/)
  await absent(take(2))
  // Replacing an existing selection cannot retain even a blocked table.
  await pick(gb(ris(doi)))
  await page.waitForFunction(()=>document.querySelector('#df-info').textContent.includes('GB18030'))
  await absent('[data-doi-position]')
  await compare(ris(doi),'ris')
  await page.selectOption('#df-encoding','utf-8')
  await page.waitForSelector('#finder-status:focus')
  await absent('[data-doi-position]')
  assert.ok(await el(submit).isDisabled())
  await enter('#df-clear')
  await page.fill('#df-text',ris(doi)+ris(other))
  const ambiguous=await compare(ris(doi)+ris(other),'ris')
  assert.equal(ambiguous.items.length,2)
  assert.ok(ambiguous.items.every(x=>!x.can_apply&&/多个/.test(x.blocked_reason)))
  console.log('PASS',type,'GB18030 import and local chooser, bad input recovery, original positions, duplicates, CO/Co, year, volume, issue, article and page conflicts')

  // The second identical DOI remains separately addressable by its own position.
  const two=original+ris(doi)+ris(doi)
  await page.fill('#df-text',two)
  await absent('[data-doi-position]')
  const eligible=await compare(two,'ris')
  assert.deepEqual(eligible.items.map(x=>[x.position,x.can_apply]),[[2,true],[3,true]])
  await space('#df-only')
  await absent('.df-skipped')
  await enter(hit(2)+' summary')
  await space(review(2))
  await enter(hit(3)+' summary')
  await space(review(3))
  assert.ok(!await page.isChecked(review(2)))
  assert.ok(await el(take(2)).isDisabled())
  assert.ok(await el(take(3)).isEnabled())
  await absent('#df-translation-3')
  const chosen=choice(eligible,1)
  await post(take(3),apply)
  await page.waitForSelector(book('doi'))
  assert.deepEqual(latest(apply),chosen)
  assert.deepEqual(await values(),{...draft,doi})
  assert.equal((await direct(apply,chosen)).status(),409)
  await enter(act('bookUndo'))
  assert.deepEqual(await values(),draft)
  await enter('#finder-open')
  await page.selectOption(mode,'file')
  assert.equal(await page.inputValue('#df-text'),'')
  await page.fill('#df-text',article)
  const bib=await compare(article,'bibtex')
  assert.ok(bib.items[0].can_apply)
  const ticket=choice(bib)
  const revoked=page.waitForResponse(r=>r.url().endsWith(revoke))
  await page.selectOption('#df-format','ris')
  assert.equal((await revoked).status(),200)
  assert.equal(latest(revoke).preview_id,bib.result_id)
  assert.equal((await direct(apply,ticket)).status(),409)
  await absent(hit(1))
  await page.selectOption('#df-format','bibtex')

  // Do not restore a stale response or cross modes with the pasted material.
  const {delivered,resume}=await hold(preview)
  await enter(submit)
  const delayed=await delivered
  assert.ok(await el(submit).isDisabled())
  await page.selectOption(mode,'title')
  await absent('#df-text')
  const late=page.waitForResponse(r=>r.url().endsWith(revoke))
  resume()
  assert.equal((await late).status(),200)
  assert.equal(latest(revoke).preview_id,delayed.result_id)
  await absent(hit(1))
  assert.equal(await page.inputValue('#finder-title'),title)
  assert.ok(writes.slice(start).every(w=>[preview,apply,revoke].some(s=>w.path.endsWith(s))))
  assert.doesNotMatch(JSON.stringify(writes.slice(start)),/草稿依据|LOCAL-PRIVATE-NAME/)
  assert.deepEqual(await snapshot(),before)
  console.log('PASS',type,'explicit choices, no import or external request, undo, filter, forced replay, changed format and late BibTeX preview revoked')

  // A failed query must not masquerade as an empty page. Every retry needs new consent.
  const searches=()=>writes.filter(w=>w.path.endsWith('/doi-finder/search'))
  for(const [term,pattern,code] of [['晶体硅的光谱对照练习',/返回 0 条/,200],['超时演示',/超时/,502],
    ['无时间限流演示',/限流.*没有可靠/,502],['题名限流演示',/限流.*87 秒.*本机时间/,502]]){
    const count=searches().length
    await page.fill('#finder-title',term)
    const q=await post('#finder-preview','/doi-finder/preview')
    assert.deepEqual(latest('/doi-finder/preview').query,{mode:'title',title:term})
    assert.ok(await el('#finder-run').isDisabled())
    assert.equal(searches().length,count)
    await space('#finder-consent')
    const answer=await post('#finder-run','/doi-finder/search',code)
    await page.waitForSelector(code===200?'#finder-results strong':'#finder-status:focus')
    assert.match(await read(code===200?results:status),pattern)
    assert.equal(searches().length,count+1)
    assert.equal(searches().at(-1).body.preview_id,q.preview_id)
    assert.equal(await page.inputValue(mode),'title')
    await absent('#finder-consent')
    if(code===502){
      assert.match(await read(status),/未自动重试.*本机题录/)
      assert.doesNotMatch(JSON.stringify(answer),/HIDDEN-ERROR/)
      assert.equal(await read(results),'')
      if(term==='题名限流演示'){
        assert.equal(answer.retry_after_seconds,87)
        assert.ok(Number.isFinite(Date.parse(answer.retry_at)))
        await capture(status,'rate')
      }else{
        assert.equal(answer.retry_at,undefined)
        assert.doesNotMatch(await read(status),/\d+ 秒/)
      }
    }
  }
  assert.equal(searches().length,4)
  assert.doesNotMatch(JSON.stringify(searches()),/article\{|%T |ER  -|草稿依据|PRIVATE/)
  console.log('PASS',type,'zero response distinct from timeout and 429 with/without Retry-After, no silent retry or source switch')
  await enter('#finder-to-file')
  assert.equal(await page.inputValue('#df-text'),'')
  const insufficient=enw.replace('%@ '+issn+'\n','')
  await page.fill('#df-text',insufficient)
  const unbound=await compare(insufficient,'endnote')
  assert.equal(unbound.items[0].can_apply,false)
  await absent(take(1))
  // A valid reply can arrive after the user has returned to the untouched draft.
  await page.fill('#df-text',article)
  await compare(article,'bibtex')
  await enter(hit(1)+' summary')
  await space(review(1))
  const pendingApply=await hold(apply)
  await enter(take(1))
  assert.equal((await pendingApply.delivered).doi,doi)
  await enter('#finder-cancel')
  const applied=page.waitForResponse(r=>r.url().endsWith(apply))
  pendingApply.resume()
  await (await applied).finished()
  await page.waitForSelector('#finder-open:focus')
  assert.deepEqual(await values(),draft)
  await enter('#finder-open')
  await enter('#finder-to-file')
  assert.equal(await page.inputValue('#df-text'),'')
  await page.fill('#df-text',enw)
  await page.route('**'+preview,async route=>{
    const response=await route.fetch()
    const json=await response.json()
    await route.fulfill({response,json:{...json,source_sha256:'f'.repeat(64)}})
  },{times:1})
  await post(submit,preview)
  await page.waitForSelector('#finder-status:focus')
  assert.match(await read(status),/不符/)
  await absent(hit(1))
  assert.equal(await page.inputValue('#df-text'),enw)
  const bilingual=await compare(enw,'endnote')
  assert.equal(bilingual.items[0].requires_translation,true)
  assert.equal(bilingual.items[0].doi,doi)
  assert.equal(bilingual.items[0].checks[6].status,'partial')
  await enter(hit(1)+' summary')
  await space(review(1))
  assert.ok(await el(take(1)).isDisabled())
  await capture(hit(1)+' table','bilingual')
  const denied=await direct(apply,{...choice(bilingual),translation_reviewed:false})
  assert.equal(denied.status(),403)
  await space('#df-translation-1')
  await post(take(1),apply,409)
  await page.waitForSelector('#finder-status:focus')
  await absent(hit(1))
  assert.equal(await page.inputValue('#df-text'),enw)
  assert.deepEqual(await values(),draft)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await capture(status,'mobile-form')
  const final=await compare(enw,'endnote')
  await enter(hit(1)+' summary')
  assert.match(await read(hit(1)),/仅首页/)
  await capture(hit(1)+' table','mobile-table')
  await space('#df-translation-1')
  assert.ok(await el(take(1)).isDisabled())
  await space(review(1))
  assert.ok(await el(take(1)).isEnabled())
  await capture(take(1),'mobile-review')
  const ack=await post(take(1),apply)
  assert.equal(ack.doi,doi)
  assert.deepEqual(latest(apply),choice(final))
  await page.waitForSelector(book('doi')+':focus')
  assert.deepEqual(await values(),{...draft,doi})
  assert.deepEqual(await snapshot(),before)
  assert.equal(searches().length,4)
  console.log('PASS',type,'late apply ignored, wrong digest, independent translation permission, stale choice, ENW retry, 320px dark layout, keyboard and only DOI in draft')

  await page.fill(book('basis'),'核对练习原刊的署名、刊年卷页和 DOI')
  const copy=await post('#book-editor button[type=submit]','/curation/preview')
  assert.equal(copy.record.doi,doi)
  assert.equal(copy.record.pages,'17-25')
  assert.ok(await el(act('bookSave')).isDisabled())
  await space('#book-confirmed')
  const saved=await post(act('bookSave'),'/curation/save')
  const c=saved.curated.find(b=>b.doi===doi)
  assert.deepEqual(saved.literature,initial.literature)
  assert.deepEqual(saved.selected_bibliography_ids,[])
  assert.deepEqual(saved.selected_literature_ids,initial.selected_literature_ids)
  assert.equal(c.curation.reference_id,r.id)
  assert.equal(c.curation.original.doi,'')
  assert.deepEqual(c.authors,['甲一'])
  assert.ok(!c.scie&&!c.method_verified&&!c.verified&&c.bibliography_exportable)
  assert.deepEqual(c.eligible,{jcr:false,cas:false})
  assert.ok(!await ref.locator('[data-book]').isChecked())
  await ref.locator('[data-book]').check()
  const library=await post(act('saveLibrary'),'/bibliography')
  assert.deepEqual(library.selected_bibliography_ids,[c.id])
  assert.doesNotMatch(JSON.stringify(library),/Infrared change|Model journal|LOCAL-PRIVATE|mw-100-other|Jia, Yi/)
  await exports()
  // Leave one genuine, unspent local grant alive until the process stops.
  const second=library.literature.find(b=>b.title===spare)
  const ask={reference_id:second.id,updated_at:library.updated_at,plan_id:library.selected_plan_id,
    format:'ris',text:ris(other,spare,'SP  - 5')}
  const pending=await direct(preview,ask)
  assert.equal(pending.status(),200)
  const fresh=await pending.json()
  assert.equal(fresh.items[0].can_apply,true)
  const token=choice(fresh,0,ask)
  console.log('PASS',type,'separate save and selection, preserved source, whole page range, ENW/RIS/CSL, fresh unspent grant before restart')
  return {id:project.id,copy:c.id,literature:library.literature,token}
}
