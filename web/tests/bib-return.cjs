// Real loopback service, original exports and cold restart. All imported citations are synthetic.
const assert=require('node:assert/strict')
const {checkpoint}=require('./project-comparison.cjs')
const fs=require('node:fs')
const {execFileSync}=require('node:child_process')

module.exports=async context=>{
  const {page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,type,reopen,boot,base}=context
  const check='/bibliography/return',day='2026-12-21',journal='双晶格教学例刊'
  const marker='10.5555/mw-return-',privateData='NEVER-SHARE-RETURN'
  const rows=['层间距与 CO','Volume of a teaching cell','水二聚体 · 双峰','CO 与 Co'].map((title,i)=>({
    id:'example'+i,type:'article-journal',title,DOI:marker+i,'container-title':journal,
    author:[{literal:'测试甲'},{literal:'Übung, B.'},{literal:'虚构光谱组'}],
    issued:{'date-parts':[[2008,2,29]]},volume:'16',issue:'3',ISSN:'2041-1723',
    ...(i?{page:'108-117'}:{number:'000725'})
  }))
  const enter=s=>el(s).press('Enter')
  const open=async()=>{await enter(act('bibReturn'));await el('#br-group').waitFor();assert.ok(await el('#br-group').evaluate(e=>e===document.activeElement))}
  const close=async()=>{await page.keyboard.press('Escape');await el('#bib-return').waitFor({state:'detached'})}
  const choose=async (text,name='json')=>{
    await page.setInputFiles('#br-file',{name:privateData+'.'+name,mimeType:'text/plain',buffer:Buffer.from(text)})
    await page.waitForFunction(()=>document.querySelector('#br-source').textContent.includes('已读取'))
    assert.ok(await el('#br-check').isDisabled())
  }
  const allow=async()=>{await el('#br-consent').press('Space');assert.ok(await el('#br-check').isEnabled())}
  const compare=async()=>{
    await allow()
    const result=await post('#br-check',check)
    await el('#br-summary').waitFor()
    return result
  }
  const download=async selector=>{
    const [d]=await Promise.all([page.waitForEvent('download'),enter(selector)])
    await wait()
    return {text:fs.readFileSync(await d.path(),'utf8'),name:d.suggestedFilename()}
  }
  const copy=async ext=>(await download(act('bibliography')+'[data-ext="'+ext+'"]')).text
  const noOutput=async()=>assert.equal(await page.locator('#br-summary,#br-download,.br-row').count(),0)
  const snapshot=id=>checkpoint(context,async()=>(await page.request.get(base+'/api/projects/'+id)).json(),day)
  const direct=(p,body)=>page.request.post(base+'/api/projects/'+p.id+check,{
    headers:{Origin:base,'X-MolWeave-Token':boot.token},data:body,maxRedirects:0
  })
  if(reopen) {
    await enter(act('history'))
    await enter(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    await click(act('library'))
    const before=await snapshot(reopen.id)
    assert.deepEqual(before.snapshot,reopen.before)
    assert.equal(await copy('enw'),reopen.text)
    await open()
    await choose(reopen.text,'enw')
    assert.equal((await compare()).counts.matched,rows.length)
    await before.verify(day)
    // A second actual page changes the persisted selection after the preview.
    const tab=await page.context().newPage(),outside=[],downloads=[]
    tab.setDefaultTimeout(12000)
    page.on('download',d=>downloads.push(d.suggestedFilename()))
    try {
      await tab.route('**/*',route=>{
        if(new URL(route.request().url()).origin===base) return route.continue()
        outside.push('external')
        return route.abort()
      })
      await tab.goto(base)
      await tab.click(act('history'))
      await tab.click(act('open')+'[data-project="'+reopen.id+'"]')
      await tab.waitForSelector('#app:not([aria-busy])')
      await tab.click('nav [data-i="4"]')
      await tab.click(act('library'))
      await tab.click(act('selectedBooks'))
      // Re-rendering removes the selected-only row, so click once and verify the saved list.
      await tab.locator('[data-book]:checked').first().click()
      assert.equal(await tab.locator('[data-book]:checked').count(),3)
      const [saved]=await Promise.all([tab.waitForResponse(r=>r.url().endsWith('/bibliography')),tab.click(act('saveLibrary'))])
      assert.equal(saved.status(),200)
      assert.equal((await saved.json()).selected_bibliography_ids.length,3)
    } finally {await tab.close()}
    assert.deepEqual(outside,[])
    await post('#br-download',check+'/summary',409)
    await el('#br-status').waitFor()
    await noOutput()
    assert.deepEqual(downloads,[])
    assert.match(await el('#br-status').innerText(),/重新打开项目/)
    await close()
    await enter(act('history'))
    await enter(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    await click(act('library'))
    await open()
    await choose(reopen.text,'enw')
    const revised=await compare()
    assert.equal(revised.counts.extra,1)
    assert.equal(revised.counts.matched,3)
    await close()
    console.log('PASS',type,'second tab selection invalidates both preview and summary, real 409 and recovery')
    console.log('PASS',type,'MW_WEB_BIB_RETURN cold restart, identical selection, project files and ENW')
    return
  }

  const p=await plan('水二聚体','binding-wb97xd')
  await go(4)
  await click(act('verified'))
  await open()
  assert.match(await el('#br-base').innerText(),/尚未勾选/)
  assert.ok(await el('#br-check').isHidden())
  await close()
  await click('input[data-ref]')
  const strict=await post(act('saveRefs'),'/references')
  const strictText=(await download(act('references'))).text
  await click(act('library'))
  await click(act('importRefs'))
  await page.selectOption('#import-refs [name=format]','csl-json')
  await page.fill('#ref-text',JSON.stringify(rows))
  await post(act('cslPreview'),'/literature/import/preview')
  await page.check('[name=authorized]')
  await post('#import-refs [type=submit]','/literature/import')
  await click(act('filterLibrary'))
  await page.fill('#library-filter [name=journal]',journal)
  await click('#library-filter [type=submit]')
  for(const row of rows)
    await page.locator('article.ref').filter({hasText:row.DOI}).first().locator('[data-book]').check()
  await open()
  assert.match(await el('#br-base').innerText(),/未保存/)
  await close()
  const saved=await post(act('saveLibrary'),'/bibliography')
  const before=await snapshot(p.id),start=writes.length
  assert.equal(saved.selected_bibliography_ids.length,4)
  const text=await copy('enw'),ris=await copy('ris'),csl=await copy('csl.json')
  assert.ok(text.includes('000725')&&ris.includes('108'))
  await open()
  for(const [ext,format,source] of [['enw','endnote',text],['ris','ris',ris],['json','csl-json',csl]]) {
    await choose(source,ext)
    assert.ok(!(await el('#bib-return').innerText()).includes(privateData))
    const result=await compare()
    assert.equal(result.format,format)
    assert.equal(result.counts.matched,rows.length)
    assert.deepEqual(result.rows.map(r=>r.received[0].index),[1,2,3,4])
    assert.deepEqual(latest(check).selected_ids,saved.selected_bibliography_ids)
    assert.equal(latest(check).reference_filter,null)
    assert.equal(latest(check).text,source)
    assert.equal(latest(check).confirmed,true)
    assert.ok(!JSON.stringify(latest(check)).includes(privateData))
    assert.equal((await direct(p,{...latest(check),confirmed:false})).status(),403)
    await enter('#br-reset')
    await noOutput()
  }
  // Preserve a stray line as its own ordinal, even when parsing non-UTF-8 input.
  const dirty=ris.replace(/^(ER  -.*)$/m,'$1\n'+privateData)
  assert.notEqual(dirty,ris)
  const bytes=execFileSync(context.python,['-B','-c',
    "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read().decode('utf-8').encode('gb18030'))"],
    {env:context.env,input:dirty})
  await page.setInputFiles('#br-file',{name:'synthetic.ris',mimeType:'text/plain',buffer:bytes})
  await page.waitForFunction(()=>document.querySelector('#br-source').textContent.includes('GB18030'))
  const reviewed=await compare()
  assert.equal(reviewed.counts.matched,4)
  assert.equal(reviewed.counts.skipped,1)
  const [skipped]=reviewed.rows.find(r=>r.status==='skipped').received
  assert.equal(skipped.index,2)
  assert.equal(skipped.start_line,dirty.split('\n').findIndex(line=>line.includes(privateData))+1)
  assert.equal(skipped.fields,null)
  assert.ok(!JSON.stringify(reviewed).includes(privateData))
  await page.selectOption('#br-group','references')
  await noOutput()
  await choose(strictText)
  assert.equal((await compare()).counts.matched,1)
  assert.deepEqual(latest(check).selected_ids,strict.selected_literature_ids)
  assert.deepEqual(latest(check).reference_filter,strict.reference_filter)
  await page.selectOption('#br-group','bibliography')
  await noOutput()
  await shot('bib-return-start')
  await enter('#br-mode')
  await page.fill('#br-text','not an EndNote file')
  await allow()
  await post('#br-check',check,422)
  await el('#br-status').waitFor()
  await noOutput()
  assert.equal(await page.inputValue('#br-text'),'not an EndNote file')
  assert.ok(await el('#br-check').isDisabled())

  const records=JSON.parse(csl)
  const original=i=>records.find(r=>r.DOI===marker+i)
  const author=original(0).author
  const edits=[
    {...original(0),number:undefined,page:'725',issued:{'date-parts':[[2008]]},author:[author[2],author[0]],note:privateData},
    {type:'webpage',title:privateData},
    {...original(1),page:'108-17',title:'Changed title'},
    {...original(2),DOI:original(2).DOI.toUpperCase()}, {...original(2),title:'Second copy'},
    {...original(3),DOI:undefined},
    ...Array.from({length:8},(_,i)=>({...original(1),DOI:marker+'extra-'+i}))
  ]
  const damaged=JSON.stringify(edits,null,2)
  await page.fill('#br-text',damaged)
  assert.equal(writes.length,start+6) // three checks, dirty RIS, strict check, rejected paste
  const result=await compare()
  assert.deepEqual(result.counts,{baseline:4,received:14,changed:2,skipped:1,matched:0,unresolved:1,extra:8,duplicate:1,missing:1})
  assert.ok(!JSON.stringify(result).includes(privateData))
  assert.ok(!(await el('#br-output').innerHTML()).includes(privateData))
  const editsRow=result.rows.find(r=>r.doi===marker+'0')
  assert.deepEqual(editsRow.changes.sort(),['article_number','authors','date','pages'])
  await enter('#br-next')
  assert.match(await el('#br-count').innerText(),/第 2/)
  await enter('#br-prev')
  await page.fill('#br-find',marker+'0')
  await enter('.br-row summary')
  await el('.br-fields').waitFor()
  assert.match(await el('.br-row').innerText(),/署名从第 1 项/)
  const detail=await el('.br-fields').innerText()
  for(const value of ['000725','725','作者','2008-02-29','3 位','2 位','虚构光谱组']) assert.ok(detail.includes(value),value)
  await el('.br-fields').evaluate(e=>e.scrollIntoView({block:'center'}))
  await shot('bib-return-fields')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await el('.br-fields').evaluate(e=>e.scrollIntoView({block:'start'}))
  await shot('bib-return-narrow')
  await page.fill('#br-find','#5')
  assert.equal(await page.locator('.br-row').count(),1)
  assert.match(await el('.br-row summary').innerText(),/副本 #5/)
  await enter('.br-row>summary')
  await el('[data-entry]').waitFor()
  assert.equal(await page.locator('[data-entry]').count(),3)
  await enter('[data-entry="2"] summary')
  await el('.br-fields').waitFor()
  assert.match(await el('.br-fields').innerText(),/副本 #5/)
  await el('[data-entry]').evaluate(e=>e.scrollIntoView({block:'center'}))
  await shot('bib-return-duplicate')
  await enter('#br-all')
  await page.selectOption('#br-category','skipped')
  assert.match(await el('.br-row').innerText(),/副本 #2 · 第/)
  const summary=await download('#br-download')
  assert.equal(summary.name,'MolWeave-bibliography-check.json')
  const receipt=JSON.parse(summary.text)
  assert.deepEqual(receipt.counts,result.counts)
  assert.deepEqual(receipt.rows.find(r=>r.status==='duplicate').received,[4,5])
  for(const secret of [marker,journal,privateData,'虚构光谱组',result.fingerprint,p.id])
    assert.ok(!summary.text.includes(secret))
  assert.equal(latest(check+'/summary').fingerprint,result.fingerprint)
  assert.equal(latest(check+'/summary').text,damaged)
  await page.selectOption('#br-format','ris')
  await noOutput()
  assert.equal(await page.inputValue('#br-text'),'')
  assert.ok(!await page.isChecked('#br-consent'))
  await page.fill('#br-text',ris)
  await allow()
  let release,arrive,done
  const pending=new Promise(resolve=>{arrive=resolve}),gate=new Promise(resolve=>{release=resolve})
  const settled=new Promise(resolve=>{done=resolve})
  await page.route('**'+check,async route=>{
    const response=await route.fetch()
    arrive(response.status())
    await gate
    await route.fulfill({response})
    done()
  },{times:1})
  await enter('#br-check')
  assert.equal(await pending,200)
  await enter('#br-stop')
  assert.match(await el('#br-status').innerText(),/取消/)
  await close()
  assert.ok(await el(act('bibReturn')).evaluate(e=>e===document.activeElement))
  await open()
  await choose(csl)
  assert.equal((await compare()).format,'csl-json')
  release()
  await settled
  assert.match(await el('#br-summary').innerText(),/CSL-JSON/)
  await close()
  await before.verify(day)
  assert.ok(writes.slice(start).every(w=>w.path.endsWith(check)||w.path.endsWith(check+'/summary')))
  console.log('PASS',type,'MW_WEB_BIB_RETURN ENW/RIS/CSL, strict, positions, fields, summary, cancellation and unchanged files')
  return {id:p.id,before:before.snapshot,text}
}
