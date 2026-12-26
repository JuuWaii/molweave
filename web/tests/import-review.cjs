// Real loopback API. All references, names and DOI labels below are synthetic.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')

function pair(format) {
  const titles=['UNSELECTED-'+format,'模拟结构 '+format+'（虚构）']
  if(format==='csl-json') return JSON.stringify(titles.map((title,i)=>({title,id:String(i+1),type:'article-journal',
    'container-title':'示例刊',issued:{'date-parts':[[2000,2]]},author:[{literal:'示例甲'}]})))
  return titles.map((t,i)=>({
    endnote:`%0 Journal Article\n%T ${t}\n%A 示例甲\n%J 模拟刊\n%D 2000\n%P 11-18`,
    noteexpress:`{Reference Type}: Journal Article\n{Title}: ${t}\n{Author}: 示例甲\n{Journal}: 模拟刊\n{Year}: 2000`,
    refworks:`RT Journal Article\nT1 ${t}\nA1 示例甲\nJF 模拟刊\nYR 2000`,
    bibtex:`@article{item${i},title={${t}},author={示例甲},journal={模拟刊},year={2000}}`,
    'gb-journal':`[${2+5*i}] 示例甲. ${t}[J]. 模拟刊, 2000. DOI:10.5555/mw-synthetic-j${i}.`
  })[format]).join('\n\n')
}

function ris(i) {
  const label=i===2||i===7?'共用短题':i===13?'保留项':'UNSELECTED'
  const id='10.5555/mw-test-'+(i===7?2:i)
  return ['TY  - JOUR','TI  - '+label+' 模拟结构 '+i+'（虚构）',i===3?'':i===7?'AU  - 宁 魏':'AU  - EXAMPLE '+i,
    i===6?'':'JF  - 模拟材料学刊','PY  - 1999','VL  - 6','IS  - 4',i===7?'SP  - 010301':'SP  - 12-14','DO  - '+id,
    'DB  - '+(i===7||i===13?'CNKI':'万方'),'N1  - DO-NOT-KEEP','UR  - https://example.invalid/LOCAL-ONLY','ER  -'].filter(Boolean).join('\n')
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,boot,type,work,python,env,base,reopen})=>{
  const open=act('importRefs'),scope='#import-refs ',preview=act('cslPreview'),check=act('reviewCheck')
  const field='#ref-text',format=scope+'[name=format]',source=scope+'[name=source]'
  const permission='#ref-permission input',submit=scope+'button[type=submit]',find='#ref-find',filter='#jr-mode'
  const done='/literature/import',look=done+'/preview',pick=i=>`[data-ref-index="${i}"]`
  const at=async(selector,name)=>{
    await el(selector).evaluate(x=>x.scrollIntoView({block:'start'}))
    await shot('review-'+name)
  }
  const close=async()=>{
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
  const clean=project=>assert.doesNotMatch(JSON.stringify(project),/UNSELECTED|DO-NOT-KEEP|LOCAL-ONLY|\.invalid/)
  const download=async(selector,file)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),click(selector)])
    const output=path.join(work,type+'-'+file)
    await d.saveAs(output)
    await wait()
    return fs.readFileSync(output)
  }
  const zip=async()=>{
    const name=type+'-review.zip'
    await download(act('export'),'review.zip')
    execFileSync(python,['-c',`import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    assert 'bibliography/bibliography.enw' in z.namelist()
    for path in z.namelist():
        raw=z.read(path)
        assert b'UNSELECTED' not in raw and b'DO-NOT-KEEP' not in raw and b'LOCAL-ONLY' not in raw, path`,path.join(work,name)],{env})
  }
  const downloadList=async()=>{
    for(const ext of ['ris','enw','csl.json']) {
      const buf=await download(act('bibliography')+'[data-ext="'+ext+'"]','saved.'+ext)
      assert.ok(buf.includes('模拟结构 7')&&buf.includes('模拟结构 13')&&!buf.includes('UNSELECTED'))
      if(ext==='csl.json') assert.equal(JSON.parse(buf.toString()).length,2)
      if(reopen) assert.ok(buf.equals(fs.readFileSync(path.join(work,type+'-initial.'+ext))))
      else fs.writeFileSync(path.join(work,type+'-initial.'+ext),buf)
    }
  }
  if(reopen) {
    await click(act('history'))
    await click(act('open')+`[data-i="${boot.projects.findIndex(p=>p.id===reopen.id)}"]`)
    await wait()
    await go(4)
    await click(act('library'))
    await downloadList()
    await click(open)
    assert.equal(await page.inputValue(field),'')
    assert.equal(await page.locator('[data-ref-index]').count(),0)
    await empty()
    await close()
    const p=await (await fetch(base+'/api/projects/'+reopen.id)).json()
    clean(p)
    assert.equal(p.search_history.filter(x=>x.review_items).length,7)
    console.log('PASS restart, no parked records or token, 7 import histories and same saved RIS/ENW/CSL bytes')
    return
  }
  const p=await plan('水二聚体','binding-wb97xd')
  const snapshot=async()=>await (await fetch(base+'/api/projects/'+p.id)).json()
  const before=await snapshot()
  await go(4)
  await click(act('library'))
  await el(open).press('Enter')
  await page.fill(field,Array.from({length:13},(_,i)=>ris(i+1)).join('\n'))
  const all=await view()
  assert.deepEqual([all.format,all.total,all.accepted,all.added,all.merged,all.skipped],['ris',13,12,11,1,1])
  assert.deepEqual(all.selected_indices,[1,2,3,4,5,7,8,9,10,11,12,13])
  assert.equal(all.items[6].duplicate_of,2)
  assert.deepEqual(all.items[6].authors,['宁 魏'])
  assert.match(all.items[6].warnings.join(' '),/中文姓名.*拆分/)
  assert.match(all.items[6].warnings.join(' '),/单页.*文章号/)
  assert.match(all.items[6].warnings.join(' '),/题名.*作者/)
  assert.doesNotMatch(JSON.stringify(all),/LOCAL-ONLY|DO-NOT-KEEP|\.invalid/)
  assert.equal(await page.locator(pick(6)).count(),0)
  assert.ok(await el('#csl-preview').evaluate(n=>n===document.activeElement))
  await shot('review-desktop')
  const writesAt=writes.length
  await page.check(permission)
  await page.fill(find,'   eXaMpLe 13  ')
  await el(find).press('Enter')
  assert.ok(await el(pick(13)).isChecked()&&await el(permission).isChecked())
  await click(act('reviewReset'))
  await page.selectOption(filter,'skipped')
  assert.ok(await el(act('reviewOnly')).isDisabled())
  await page.selectOption(filter,'missing')
  assert.ok(await el(pick(3)).isChecked())
  await page.selectOption(filter,'source:cnki')
  assert.equal(await page.locator('[data-ref-index]').count(),2)
  await page.selectOption(filter,'all')
  await page.fill(find,'mw-test-2')
  assert.equal(await page.locator('[data-ref-index]').count(),2)
  await el(act('reviewOnly')).press('Enter')
  await empty()
  await click(act('reviewReset'))
  assert.match(await page.innerText('#ref-count'),/已选 2 条/)
  await page.selectOption('#ref-page','2')
  await el(pick(13)).press('Space')
  await click(act('journalPrev'))
  assert.ok(await el(pick(7)).isChecked())
  await page.fill(find,'共用短题')
  assert.match(await page.innerText('#ref-count'),/已选 3 条.*筛选外 1 条/)
  assert.equal(writes.length,writesAt)
  const both=await view(check)
  assert.deepEqual([both.selected_indices,both.added,both.merged],[[2,7,13],2,1])
  assert.equal(await page.inputValue(find),'共用短题')
  assert.ok(await el(pick(2)).isChecked()&&await el(pick(7)).isChecked())
  await page.check(permission)
  await el(pick(2)).press('Space')
  await empty()
  assert.equal(await page.locator('#ref-impact dl').count(),0)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  const chosen=await view(check)
  assert.deepEqual([chosen.selected_indices,chosen.added,chosen.merged],[[7,13],2,0])
  assert.equal(chosen.items[6].status,'add')
  assert.match(await page.innerText('#ref-permission'),/所选 2 条.*新增 2 条/)
  await shot('review-320-dark')
  await at('#ref-title-7','han-name-dark')
  await click(act('reviewAll'))
  assert.match(await page.innerText('#ref-count'),/已选 12 条/)
  await click(act('reviewNone'))
  assert.ok(await el(check).isHidden()&&await el(preview).isHidden())
  await page.fill(find,'模拟结构')
  await click(act('reviewOnly'))
  assert.match(await page.innerText('#ref-count'),/已选 12 条/)
  await click(act('reviewNone'))
  await click(act('reviewReset'))
  for(const i of [13,7]) {
    await page.selectOption('#ref-page',i===13?'2':'1')
    await page.check(pick(i))
  }
  const receipt=await view(check)
  assert.deepEqual(receipt.selected_indices,[7,13])
  assert.deepEqual(await snapshot(),before)
  console.log('PASS local multi-source RIS, cross-page selection, no inferred names/locations, filter scope and recomputed duplicate counts')
  await el(act('reviewEnd')).press('Enter')
  assert.ok(await el(permission).evaluate(n=>n===document.activeElement))
  await el(permission).press('Space')
  await page.route('**/literature/import',r=>r.fulfill({status:409,json:{error:'合成过期测试，请重新核对'}}),{times:1})
  await post(submit,done,409)
  await empty()
  await page.route('**/literature/import/preview',async r=>{
    const response=await r.fetch({maxRedirects:0}),data=await response.json()
    data.selected_indices=[2,13]
    await r.fulfill({response,json:data})
  },{times:1})
  await post(check,look)
  await empty()
  assert.match(await page.innerText('.modal-notice'),/不符/)
  await page.route('**/literature/import/preview',async r=>{
    const response=await r.fetch({maxRedirects:0})
    await r.fulfill({response,json:{...await response.json(),blocked:'模拟已有勾选冲突'}})
  },{times:1})
  const blocked=await view(check)
  await empty()
  assert.ok((await page.innerText('#ref-impact')).includes(blocked.blocked))
  await page.uncheck(pick(7))
  await page.check(pick(7))
  const fresh=await view(check)
  assert.notEqual(receipt.preview_id,fresh.preview_id)
  await page.check(permission)
  await at('#ref-permission','confirm-dark')
  const start=writes.length
  const [res]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(done)),el(submit).evaluate(n=>{n.click();n.click()})])
  await wait()
  assert.equal(res.status(),200)
  assert.equal(writes.length,start+1)
  assert.deepEqual(latest(done),{...latest(look),preview_id:fresh.preview_id,selected_indices:[7,13],consent:true})
  const saved=await res.json(),history=saved.search_history.at(-1)
  assert.deepEqual([history.returned,history.added,history.merged,history.sources],[2,2,0,['cnki']])
  assert.deepEqual(saved.selected_bibliography_ids,[])
  assert.deepEqual(saved.selected_literature_ids,[])
  assert.deepEqual(saved.literature.find(r=>r.doi==='10.5555/mw-test-2').authors,['宁 魏'])
  clean(saved)
  await resize(1340)
  await page.emulateMedia({colorScheme:'light'})
  for(const title of ['模拟结构 7','模拟结构 13']) await page.locator('article.ref').filter({hasText:title}).first().locator('[data-book]').check()
  // No draft IDs are sent with the input. The local preview still protects
  // a just-ticked record whose year conflicts with another source.
  await click(open)
  await page.fill(field,ris(7).replace('PY  - 1999','PY  - 2000'))
  const risk=await view()
  assert.deepEqual(risk.unavailable_ids,[saved.literature.find(r=>r.doi==='10.5555/mw-test-2').id])
  assert.match(await page.innerText('#ref-impact'),/尚未保存的普通书目/)
  await empty()
  await close()
  assert.ok(await page.locator('article.ref').filter({hasText:'模拟结构 7'}).first().locator('[data-book]').isChecked())
  if(await el(act('package')).isVisible()) await click(act('package'))
  const selected=await post(act('saveLibrary'),'/bibliography')
  await downloadList()
  await zip()
  await click(open)
  await page.fill(field,ris(2))
  const again=await view()
  assert.deepEqual([again.items[0].existing,again.added,again.merged],[true,0,1])
  assert.match(again.items[0].warnings.join(' '),/项目记录.*题名.*作者/)
  await at('#csl-preview','existing-conflict')
  await page.selectOption(source,'vip')
  await empty()
  assert.equal(await page.locator('#ref-find').count(),0)
  // Invoke the actual 10-minute expiry callback without waiting ten minutes.
  await page.evaluate(()=>{
    const schedule=window.setTimeout
    window.setTimeout=(callback,delay,...args)=>{
      if(delay===600000) {
        window.setTimeout=schedule
        window.expireFixture=callback
      }
      return schedule(callback,delay,...args)
    }
  })
  await view()
  await page.check(permission)
  await page.evaluate(()=>window.expireFixture())
  await empty()
  assert.match(await page.innerText('#ref-impact'),/已过期/)
  assert.ok(await el(pick(1)).isChecked())
  assert.deepEqual((await view(check)).selected_indices,[1])
  await page.selectOption(format,'ris')
  await empty()
  await close()
  console.log('PASS 409 recovery, altered and blocked fixture receipts, once-only confirmation, project duplicates, protected saved choices and ZIP')

  await click(open)
  await page.fill(field,pair('refworks'))
  // A simulated stale input event must discard the response, even if the
  // original text is restored before that response reaches the browser.
  await page.route('**/literature/import/preview',async r=>{
    const response=await r.fetch({maxRedirects:0})
    await el(field).evaluate(n=>{
      for(const v of [n.value+' ',n.value]) {n.value=v;n.dispatchEvent(new Event('input',{bubbles:true}))}
    })
    await r.fulfill({response})
  },{times:1})
  await post(preview,look)
  await empty()
  assert.equal(await page.locator('#ref-find').count(),0)
  await close()
  for(const kind of ['endnote','noteexpress','refworks','bibtex','csl-json','gb-journal']) {
    await click(open)
    await page.fill(field,pair(kind))
    const review=await view()
    assert.deepEqual([review.format,review.selected_indices],[kind,[1,2]])
    await page.check(permission)
    await page.uncheck(pick(1))
    await empty()
    const subset=await view(check)
    assert.deepEqual(subset.selected_indices,[2])
    if(kind==='gb-journal') {
      assert.equal(subset.items[1].number,'7')
      await page.check('[data-journal-doi="0"]')
      assert.ok(!await el(pick(1)).isChecked())
      assert.equal(await page.locator('[data-ref-index]:checked').count(),1)
      await el(act('journalTransfer')).press('Enter')
      assert.equal(await page.inputValue('#doi-input'),'10.5555/mw-synthetic-j0')
      await click(act('journalBack'))
      await empty()
      await view()
      await empty()
      assert.ok(!await el(pick(1)).isChecked()&&await el(pick(2)).isChecked())
      assert.deepEqual((await view(check)).selected_indices,[2])
    }
    await page.check(permission)
    const merged=await post(submit,done)
    clean(merged)
    assert.deepEqual(merged.selected_bibliography_ids,selected.selected_bibliography_ids)
    assert.deepEqual(merged.selected_literature_ids,[])
    const record=merged.search_history.at(-1)
    assert.deepEqual([record.returned,record.added,record.merged,record.format],[1,1,0,kind])
  }
  await zip()
  await click(open)
  await resize(375)
  const big=Array.from({length:500},(_,i)=>ris(i+14)).join('\n')
  await page.setInputFiles('#ref-file',{name:'synthetic-500.ris',mimeType:'text/plain',buffer:Buffer.from(big)})
  await page.waitForFunction(n=>document.querySelector('#ref-text').value.length===n,big.length)
  await wait()
  const large=await view()
  assert.equal(large.total,500)
  await page.selectOption('#ref-page','83')
  assert.equal(await page.locator('[data-ref-index]').count(),2)
  assert.ok(await el(pick(500)).isChecked())
  await at('.ref-picked','page-84')
  await page.fill(field,'')
  // Use an in-memory paste fixture only. Never access the OS clipboard.
  const paste=await el(field).evaluate((node,data)=>{
    const event=new Event('paste',{cancelable:true,bubbles:true})
    Object.defineProperty(event,'clipboardData',{value:{getData:()=>data.replaceAll('\n','\r\n')}})
    const start=performance.now()
    node.dispatchEvent(event)
    return {prevented:event.defaultPrevented,elapsed:performance.now()-start}
  },big)
  assert.ok(paste.prevented)
  assert.equal(await page.inputValue(field),big)
  assert.equal((await view()).total,500)
  console.log('PASS 500-row synthetic paste, CRLF normalization and local preview, handler ms',Math.round(paste.elapsed))
  await close()
  assert.ok(!writes.some(x=>/\/(literature|assistant|doi|run|review)$/.test(x.path)))
  clean(await snapshot())
  console.log('PASS late input rejection, 7 formats with subsets, separate GB DOI, no URL/notes/unselected in project or ZIP, 500 rows')
  return {id:p.id}
}
