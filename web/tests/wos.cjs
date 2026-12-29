// Real loopback API. All references, names and DOI labels below are synthetic.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')

// Synthetic test-only identifiers and names. The ignored tags test boundaries,
// including a cited author and DOI that must never become fields of this item.
const doi='10.5555/mw-wos-demo01'
const title='教学虚构样例：氩原子'
const second='Fictional teaching example of silica'
const authors=['Liu, Xiao','Müller, Anna']
const first=`PT J
AU Liu, X
   Müller, A
AF Liu, Xiao
   Müller, Anna
TI ${title}
   与固体材料
SO 虚构材料教学刊
LA Chinese
DT Article
SN 1234-5679
EI 2049-3630
PY 2024
PD APR 3
VL 3
IS 2
AR 010301
DI ${doi}
CR EXCLUDED-AUTHOR, 2023, DOI 10.5555/excluded-cited
   EXCLUDED-SECOND, 2022
AB EXCLUDED-ABSTRACT
   <img src="https://example.invalid/EXCLUDED-IMG">
C1 EXCLUDED-ADDRESS
EM test@example.invalid
UT EXCLUDED-UT
WC EXCLUDED-DISCIPLINE
WE Science Citation Index Expanded
TC 375
ER`
const last=`PT J
AU Jones, L
TI Fictional teaching example
   of silica
SO Example Materials
DT Review; Early Access
LA English
PY 2023
EA FEB 2022
VL 5
BP 22
EP 27
ER`
const header='FN Clarivate Web of Science\nVR 1.0'
const fileText=rows=>[header,...rows,'EF',''].join('\n\n')
const entries=[first,'PT B\nDT Book\nTI EXCLUDED-BOOK\nER',first.replace('PD APR 3','PD APR').replace('TI '+title,'TI EXCLUDED-DUPLICATE'),
  last.replace('Review; Early Access','Article; Proceedings Paper'),
  last.replace('AU Jones, L','AU Li, X\n   Li, Y\nAF Li, Xiao').replace('Fictional teaching example','EXCLUDED-INCOMPLETE'),
  last.replace('AU Jones, L','CA EXCLUDED-COLLABORATION'),last]
const fixture=fileText(entries)
const clean=obj=>assert.doesNotMatch(typeof obj==='string'?obj:JSON.stringify(obj),/EXCLUDED-|excluded-cited|example\.invalid/)
const extensions=['ris','enw','csl.json']

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,boot,type,work,python,env,base,reopen})=>{
  const open=act('importRefs'),scope='#import-refs ',preview=act('cslPreview'),check=act('reviewCheck')
  const field='#ref-text',format=scope+'[name=format]',source=scope+'[name=source]'
  const permission='#ref-permission input',submit=scope+'button[type=submit]',find='#ref-find',filter='#jr-mode'
  const done='/literature/import',look=done+'/preview',pick=i=>`[data-ref-index="${i}"]`
  const at=async(selector,name)=>{
    await el(selector).evaluate(x=>x.scrollIntoView({block:'center'}))
    await shot('wos-'+name)
  }
  const close=async()=>{
    await el(field).focus()
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const empty=async()=>{
    assert.ok(await el(permission).isHidden()&&!await el(permission).isChecked()&&await el(submit).isHidden())
  }
  const view=async(selector=preview)=>{
    const data=await post(selector,look)
    assert.ok(data.review_items&&latest(look).review_items&&!latest(look).consent)
    assert.ok(await el('#ref-find').isVisible(),await page.innerText('.modal-notice'))
    assert.ok(!await el(permission).isChecked())
    return data
  }
  const download=async(selector,file)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),click(selector)])
    const output=path.join(work,type+'-'+file)
    await d.saveAs(output)
    await wait()
    return fs.readFileSync(output)
  }
  const filename=ext=>path.join(work,type+'-wos.'+ext)
  const selectFile=async(name,buffer)=>{
    await page.setInputFiles('#ref-file',{name,buffer,mimeType:'text/plain'})
    await page.waitForFunction(()=>document.querySelector('#ref-decoded').textContent||!document.querySelector('#ref-replace').hidden)
    await wait()
  }
  const checkDownloads=async()=>{
    for(const ext of extensions) {
      const buffer=await download(act('bibliography')+'[data-ext="'+ext+'"]',(reopen?'again.':'wos.')+ext)
      if(reopen) assert.ok(buffer.equals(fs.readFileSync(filename(ext))))
      const text=buffer.toString()
      clean(text)
      for(const s of [title,second,'Müller','010301',doi,'1234-5679','2049-3630']) assert.ok(text.includes(s),ext+' '+s)
      if(ext!=='csl.json') {
        const tag=ext==='ris'?'SN  - ':'%@ '
        assert.deepEqual(text.split(/\r?\n/).filter(line=>line.startsWith(tag)),[tag+'1234-5679',tag+'2049-3630'])
      } else {
        const docs=JSON.parse(text)
        assert.equal(docs.length,2)
        const article=docs.find(doc=>doc.DOI===doi)
        assert.deepEqual(article.issued,{'date-parts':[[2024]]})
        assert.equal(article.number,'010301')
        assert.equal(article.ISSN,'1234-5679; 2049-3630')
        assert.deepEqual(article.author.map(a=>a.literal),authors)
      }
    }
  }
  if(reopen) {
    await click(act('history'))
    await click(act('open')+`[data-i="${boot.projects.findIndex(r=>r.id===reopen.id)}"]`)
    await wait()
    await go(4)
    await click(act('library'))
    await checkDownloads()
    const before=await (await fetch(base+'/api/projects/'+reopen.id)).json()
    clean(before)
    for(const [ext,kind] of [['ris','ris'],['enw','endnote'],['csl.json','csl-json']]) {
      await click(open)
      assert.equal(await page.inputValue(field),'')
      await empty()
      await selectFile('bibliography.'+ext,fs.readFileSync(filename(ext)))
      const read=await view()
      assert.deepEqual([read.format,read.total,read.skipped],[kind,2,0])
      const a=read.items.find(r=>r.doi===doi),b=read.items.find(r=>r.title===second)
      assert.ok(a.title.startsWith(title)&&a.existing&&a.year===2024)
      assert.deepEqual(a.authors,authors)
      assert.equal(a.article_number,'010301')
      assert.equal(a.pages,'')
      assert.equal(a.date,'2024')
      assert.ok(b&&b.year===2023&&b.pages==='22-27'&&!b.doi)
      clean(read)
      await close()
    }
    assert.equal(writes.filter(x=>x.path.endsWith(done)).length,0)
    assert.deepEqual(await (await fetch(base+'/api/projects/'+reopen.id)).json(),before)
    console.log('PASS reopened ordinary library, identical bytes, three real format readbacks by local preview, no reimport')
    return
  }

  const p=await plan('水二聚体','binding-wb97xd')
  const snapshot=async()=>await (await fetch(base+'/api/projects/'+p.id)).json()
  const before=await snapshot()
  await go(4)
  await click(act('library'))
  await el(open).press('Enter')
  await el('#wos-guide summary').press('Enter')
  assert.match(await page.innerText('#wos-guide'),/Plain Text.*Full Record/)
  await shot('wos-guide')
  await page.selectOption(source,'cnki')
  await el(act('wosExample')).press('Enter')
  const sample=await page.inputValue(field)
  assert.match(sample,/教学虚构/)
  assert.equal(await page.inputValue(format),'wos')
  assert.ok(await el(source).isDisabled())
  assert.equal(await page.inputValue(source),'import')
  assert.ok(await el(act('wosExample')).isDisabled())
  const demo=await view()
  assert.deepEqual(demo.selected_indices,[1,3])
  assert.equal(latest(look).format,'wos')
  await page.check(permission)
  await page.fill(field,'')
  await page.selectOption(format,'auto')
  await empty()
  assert.equal(await page.inputValue(source),'cnki')
  await page.fill(field,'TS=(silica)') // A query is not a WoS record.
  await page.selectOption(format,'wos')
  for(const invalid of ['TS=(silica)','PT\tAU\tTI\tSO\nJ\tLi\tTitle\tJournal',fixture.slice(0,-4)]) {
    await page.fill(field,invalid)
    const error=await post(preview,look,422)
    assert.match(error.error,/Web of Science|纯文本|EF|制表符|文件头/)
    await empty()
    assert.equal(await page.inputValue(field),invalid)
  }
  await page.fill(field,fileText([entries[1],entries[5]]))
  const skips=await view()
  assert.deepEqual([skips.total,skips.skipped,skips.selected_indices],[2,2,[]])
  await empty()
  await page.fill(field,'[{"title":"broken"}')
  assert.ok(await el(preview).isDisabled())
  await page.fill(field,sample)
  await page.selectOption(format,'auto')
  const input=Buffer.from('\uFEFF'+fixture.replaceAll('\n','\r\n'))
  await selectFile('savedrecs.txt',input)
  await page.waitForSelector(act('keepRefs')+':focus')
  assert.ok(await el(preview).isDisabled())
  await el(act('keepRefs')).press('Enter')
  assert.equal(await page.inputValue(field),sample)
  const disk=path.join(work,'savedrecs.txt')
  fs.writeFileSync(disk,input)
  const [chooser]=await Promise.all([page.waitForEvent('filechooser'),click('#ref-file')])
  await chooser.setFiles(disk)
  await page.waitForSelector(act('keepRefs')+':focus')
  await el(act('replaceRefs')).press('Enter')
  assert.equal(await page.inputValue(field),fixture)
  assert.ok(await el(preview).isEnabled())
  assert.equal(await page.inputValue(source),'import')
  assert.equal(await page.inputValue(format),'auto')
  const all=await view()
  assert.deepEqual([all.format,all.total,all.skipped,all.selected_indices,all.merged],['wos',7,3,[1,3,5,7],1])
  assert.deepEqual([latest(look).format,latest(look).source],['auto','import'])
  const a=all.items[0],b=all.items[6]
  assert.deepEqual([a.authors,a.volume,a.issue,a.article_number,a.doi,a.date],[authors,'3','2','010301',doi,'2024'])
  assert.equal(a.title,title+'与固体材料')
  assert.deepEqual(a.issns,['1234-5679','2049-3630'])
  assert.equal(all.items[2].duplicate_of,1)
  assert.match(all.items[3].warnings.join(' '),/会议|DT/)
  assert.deepEqual(all.items[4].authors,['Li, X','Li, Y'])
  assert.match(all.items[4].warnings.join(' '),/AF/)
  assert.match(all.items[5].warnings.join(' '),/团体|机构/)
  assert.deepEqual([b.title,b.date,b.document_type,b.pages,b.doi],[second,'2023','review','22-27',''])
  assert.match(b.warnings.join(' '),/Early Access/)
  for(const r of all.items) {
    const lines=fixture.split('\n')
    assert.match(lines[r.start_line-1],/^PT /)
    assert.equal(lines[r.end_line-1],'ER')
  }
  for(const object of [all,await page.innerHTML('#csl-preview')])
    assert.doesNotMatch(JSON.stringify(object),/EXCLUDED-(?:AUTHOR|SECOND|ABSTRACT|IMG|ADDRESS|UT)|excluded-cited|example\.invalid/)
  assert.match(await page.innerText('#jr-rows'),/印刷 ISSN 1234-5679 · 电子 ISSN 2049-3630/)
  await at('#ref-title-1','detail')
  await page.selectOption(filter,'skipped')
  assert.equal(await page.locator('#jr-rows .jr-skip').count(),3)
  await el(act('journalLocate')+'[data-row="1"]').press('Enter')
  assert.equal(await el(field).evaluate(n=>n.value.slice(n.selectionStart,n.selectionEnd)),entries[1])
  assert.ok(await el(field).evaluate(n=>n===document.activeElement))
  assert.equal(await page.locator('[data-ref-index]').count(),0)
  await click(act('reviewReset'))
  await page.fill(find,'20493630')
  assert.equal(await page.locator('[data-ref-index]').count(),2)
  await el(act('reviewOnly')).press('Enter')
  await empty()
  await click(act('reviewReset'))
  assert.deepEqual((await view(check)).selected_indices,[1,3])
  await page.check(permission)
  await el(pick(3)).press('Space')
  await empty()
  await el(act('journalNext')).press('Enter')
  await el(pick(7)).press('Space')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  const chosen=await view(check)
  assert.deepEqual([chosen.selected_indices,chosen.added,chosen.merged],[[1,7],2,0])
  await at('#ref-title-7','320')
  await click(act('journalPrev'))
  await at('#ref-title-1','320-issn')
  assert.deepEqual(await snapshot(),before)
  console.log('PASS WoS explicit sample, malformed and truncated input, draft recovery, actual BOM file selection, skipped positions, AF/AU, ISSN, subset')

  // Simulate an expired receipt once. A fresh preview and consent are both required.
  await el(act('reviewEnd')).press('Enter')
  assert.ok(await el(permission).evaluate(n=>n===document.activeElement))
  await el(permission).press('Space')
  await page.route('**/literature/import',r=>r.fulfill({status:409,json:{error:'合成过期测试，请重新核对'}}),{times:1})
  await post(submit,done,409)
  await empty()
  assert.deepEqual(await snapshot(),before)
  // Keep the correct digest and counts but swap print/electronic roles in a fake response.
  await page.route('**/literature/import/preview',async route=>{
    const response=await route.fetch({maxRedirects:0}),data=await response.json()
    Object.assign(data.items[0],{print_issn:'2049-3630',electronic_issn:'1234-5679'})
    await route.fulfill({response,json:data})
  },{times:1})
  await post(check,look)
  await empty()
  assert.match(await page.innerText('.modal-notice'),/不符/)
  const fresh=await view(check)
  assert.notEqual(fresh.preview_id,chosen.preview_id)
  assert.deepEqual(fresh.selected_indices,[1,7])
  await page.check(permission)
  const count=writes.length
  const [res]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(done)),el(submit).evaluate(n=>{n.click();n.click()})])
  await wait()
  assert.equal(res.status(),200)
  assert.equal(writes.length,count+1)
  assert.deepEqual(latest(done),{...latest(look),preview_id:fresh.preview_id,selected_indices:[1,7],consent:true})
  const saved=await res.json(),record=saved.search_history.at(-1)
  clean(saved)
  assert.deepEqual([record.format,record.returned,record.added,record.sources],['wos',2,2,['import']])
  assert.deepEqual(saved.selected_bibliography_ids,[])
  assert.deepEqual(saved.selected_literature_ids,[])
  const rows=saved.literature.filter(r=>r.import_format==='wos')
  assert.equal(rows.length,2)
  assert.deepEqual(rows.find(r=>r.doi===doi).authors,authors)
  assert.ok(rows.every(r=>!r.user_review&&!r.method_verified&&!r.scie&&!r.verified&&!r.eligible.jcr&&!r.eligible.cas))
  assert.match(await el('.search-history').textContent(),/导入 · WoS 纯文本/)
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  for(const text of [title,second]) {
    const card=page.locator('article.ref').filter({hasText:text}).first()
    assert.match(await card.innerText(),/WoS 纯文本/)
    if(text===title) assert.match(await card.locator('.sources').textContent(),/WoS 纯文本 · 印刷 ISSN 1234-5679 · 电子 ISSN 2049-3630/)
    await card.locator('[data-book]').check()
  }
  if(await el(act('package')).isVisible()) await click(act('package'))
  const selected=await post(act('saveLibrary'),'/bibliography')
  assert.equal(selected.selected_bibliography_ids.length,2)
  assert.deepEqual(selected.selected_literature_ids,[])
  await checkDownloads()
  await download(act('export'),'wos.zip')
  execFileSync(python,['-c',`import pathlib,sys,zipfile
prefix=sys.argv[1]
with zipfile.ZipFile(prefix+'zip') as z:
    assert not z.testzip()
    for ext in ('ris','enw','csl.json'):
        assert z.read('bibliography/bibliography.'+ext)==pathlib.Path(prefix+ext).read_bytes()
    for name in z.namelist():
        raw=z.read(name)
        assert b'EXCLUDED-' not in raw and b'excluded-cited' not in raw and b'test@example.invalid' not in raw, name`,filename('')],{env})
  console.log('PASS synthetic expiry and swapped ISSNs, once-only consent, separate ordinary selections, RIS/ENW/CSL and report ZIP exact match')

  await click(open)
  const beforeBulk=await snapshot()
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await el('#wos-guide summary').press('Enter')
  await at('#wos-guide','guide-320')
  const big=fileText(Array.from({length:500},(_,i)=>last.replace('Fictional teaching example','Synthetic item '+(i+1))))
  await selectFile('batch.txt',Buffer.from(big.replace('\nEF','\n'+last+'\nEF')))
  const tooMany=await post(preview,look,422)
  assert.match(tooMany.error,/500/)
  await empty()
  await page.fill(field,'')
  // Exercise the large-paste branch without reading or overwriting the system clipboard.
  const pasted=await el(field).evaluate((node,text)=>{
    const event=new Event('paste',{cancelable:true,bubbles:true})
    Object.defineProperty(event,'clipboardData',{value:{getData:()=>text.replaceAll('\n','\r\n')}})
    node.dispatchEvent(event)
    return event.defaultPrevented
  },big)
  assert.ok(pasted)
  assert.equal(await page.inputValue(field),big)
  const bulk=await view()
  assert.equal(bulk.total,500)
  await page.selectOption('#ref-page','83')
  await el(act('reviewNone')).press('Enter')
  await el(pick(500)).press('Space')
  await at('#ref-title-500','bulk-320')
  assert.deepEqual((await view(check)).selected_indices,[500])
  await page.check(permission)
  await page.selectOption(format,'wos')
  await empty()
  await close()
  assert.deepEqual(await snapshot(),beforeBulk)
  assert.ok(!writes.some(x=>/\/(literature|assistant|doi|run|review)$/.test(x.path)))
  console.log('PASS rejected 501-file, pasted 500 synthetic WoS entries, original #500 on page 84, format invalidation and cancel')
  return {id:p.id}
}
