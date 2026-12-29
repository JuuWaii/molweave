// Run entirely on the isolated loopback workbench. Produce both input ZIPs
// via the real export UI; only delay, stale-reply and clipboard tests use mocks.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {createHash}=require('node:crypto')

module.exports=async({page,el,click,go,wait,shot,resize,post,writes,act,base,boot,type,work})=>{
  const entry=act('reportCheck'),url=base+'/api/report/check'
  const zip='#report-zip',expected='#report-expected',consent='#report-consent',run='#report-run'
  const secret='PrivateCheckDemo732',endpoint='/report/check'
  const seen=s=>page.waitForSelector(s)
  const press=(s,key='Enter')=>el(s).press(key)
  const read=s=>el(s).innerText()
  const focused=s=>el(s).evaluate(n=>n===document.activeElement)
  const reports=[]
  page.on('request',r=>{if(r.url()===url) reports.push(r.headers())})
  const absent=async()=>{
    assert.equal(await page.locator('#report-sha,#report-save,#report-verdict,#report-files').count(),0)
    assert.equal(await read('#report-result'),'')
  }
  const open=async()=>{
    await press(entry)
    await seen(zip)
    assert.ok(await focused(zip))
    assert.equal(await page.inputValue(expected),'')
    assert.ok(await el(consent).isDisabled())
    assert.ok(await el(run).isDisabled())
    await absent()
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.equal(await page.locator('#report-check').count(),0)
    assert.ok(await focused(entry))
  }
  const choose=async buffer=>{
    const n=reports.length
    const [picker]=await Promise.all([page.waitForEvent('filechooser'),press(zip)])
    assert.ok(!picker.isMultiple())
    await picker.setFiles({name:secret+'.ZIP',mimeType:'application/zip',buffer})
    await absent()
    assert.ok(await el(run).isDisabled())
    assert.ok(!await el(consent).isChecked())
    assert.ok(!(await read('#report-check')).includes(secret))
    assert.equal(reports.length,n)
  }
  const agree=async()=>{
    await press(consent,'Space')
    assert.ok(await el(run).isEnabled())
  }
  const result=async()=>{
    await seen('#report-verdict,#report-error:not(:empty)')
    assert.equal(await read('#report-error'),'')
    assert.ok(await focused('#report-verdict'))
    assert.equal(await page.locator('#report-check a,#report-check iframe,#report-check img,#report-check script').count(),0)
  }
  const verify=async(file,provided=false)=>{
    await agree()
    const view=await post(run,endpoint)
    await result()
    const h=reports.at(-1)
    assert.equal(h['content-type'],'application/zip')
    assert.equal(h['x-molweave-check'],'confirm')
    assert.equal(h['x-molweave-sha256'],provided?file.hash:undefined)
    assert.ok(!JSON.stringify(h).includes(secret))
    assert.equal(view.report_version,boot.version)
    assert.equal(view.compared,provided)
    assert.equal(view.sha256,file.hash)
    assert.equal(await read('#report-sha'),file.hash)
    assert.equal(view.checked_count,view.file_count-1)
    assert.ok(!(await read('#report-check')).includes(secret))
    assert.match(await read('#report-result'),provided?/另行提供的 SHA-256 也一致/:/未提供独立摘要/)
    return view
  }
  const fail=async(status)=>{
    await agree()
    await post(run,endpoint,status)
    await seen('#report-error:not(:empty)')
    await absent()
    assert.ok(!await el(consent).isChecked())
    assert.ok(await el(run).isDisabled())
    assert.ok(!(await read('#report-error')).includes(secret))
  }
  const exportFile=async name=>{
    const [download]=await Promise.all([page.waitForEvent('download'),click(act('export'))])
    const f=path.join(work,type+'-'+name+'.zip')
    await download.saveAs(f)
    await wait()
    const buffer=fs.readFileSync(f)
    return {hash:createHash('sha256').update(buffer).digest('hex'),buffer}
  }

  // Empty workspace before any project or solver. A malformed archive must
  // not trigger recovery via any import or execution endpoint.
  await page.keyboard.press('Control+k')
  await page.fill('#finder-search','核对报告 ZIP')
  await click('#finder-results [data-tool="report-check"]')
  await seen('#finder-tip')
  assert.ok(await focused(entry))
  await open()
  const broken=Buffer.from('PK-invalid-report')
  await choose(broken)
  await page.fill(expected,'x'.repeat(64))
  assert.ok(await el(consent).isDisabled())
  assert.equal(await el(expected).getAttribute('aria-invalid'),'true')
  await page.fill(expected,'')
  await agree()
  await press(consent,'Space')
  assert.ok(await el(run).isDisabled())
  assert.equal(reports.length,0)
  await shot('report-picker')
  await fail(422)
  await close()
  assert.equal(writes.filter(x=>x.path!=='/api/report/check').length,0)
  console.log('PASS tool finder, empty workspace, keyboard, explicit consent, malformed archive without fallback')

  await click(act('new'))
  await page.fill('[data-system=name]','水分子 '+secret)
  await page.selectOption('[data-system=format]','description')
  await page.fill('[data-system=text]','常规气相水分子的结构分析')
  await page.fill('#direction','分子振动光谱')
  await post('#generate','/projects')
  const p=await post(act('selectPlan'),'/select')
  await go(4)
  const first=await exportFile('plan')
  const paper={id:'demo',type:'article-journal',title:'虚构的交付演练 · 水分子',author:[{literal:'测试作者'}],
    'container-title':'虚构期刊',volume:'1',page:'2-5',issued:{'date-parts':[[2025]]},DOI:'10.5555/mw-report-test'}
  await click(act('library'))
  await click(act('importRefs'))
  await page.selectOption('#import-refs [name=format]','csl-json')
  await page.fill('#ref-text',JSON.stringify([paper]))
  await post(act('cslPreview'),'/literature/import/preview')
  await page.check('[name=authorized]')
  await post('#import-refs [type=submit]','/literature/import')
  const box=page.locator('article.ref').filter({hasText:paper.title}).first().locator('[data-book]')
  await box.check()
  await post(act('saveLibrary'),'/bibliography')
  const second=await exportFile('with-book')
  assert.notEqual(first.hash,second.hash)
  const current=async()=>await (await fetch(base+'/api/projects/'+p.id)).json()
  const snapshot=await current(),before=writes.length
  await box.uncheck()
  assert.ok(await el(act('export')).isDisabled())
  await open()
  await choose(second.buffer)
  await page.fill(expected,' '+second.hash.toUpperCase()+' ')
  const view=await verify(second,true)
  assert.equal(view.counts.bibliography,1)
  assert.equal(view.counts.results,0)
  assert.equal(view.plan.ready,false)
  assert.match(await read('#report-result'),/仅规划/)
  assert.match(await read('#report-result'),/不能证明已执行计算/)
  assert.ok(!view.receipt.includes(secret)&&!view.receipt.includes(paper.DOI))
  await shot('report-summary')
  await click('#report-runs summary')
  assert.match(await read('#report-runs'),/未列原子数/)
  assert.ok(view.suggestions.length)
  await press('[data-report-find="0"]')
  assert.ok(await focused('#report-filter'))
  assert.ok((await read('#report-files')).includes(view.suggestions[0].path))
  await page.fill('#report-filter','no-match-synthetic')
  assert.match(await read('#report-matches'),/无匹配/)
  await page.fill('#report-filter',view.files[0].purpose)
  assert.ok((await read('#report-files')).includes(view.files[0].path))
  await click('#report-reset')
  assert.ok(view.file_count>15)
  await press('#report-next')
  assert.match(await read('#report-matches'),/第 2 /)
  assert.ok((await read('#report-files')).includes(view.files[15].path))
  await click('#report-prev')
  await click('#report-inventory summary')
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,
    value:{writeText:async()=>{throw Error('simulated permission refusal')}}}))
  await click('#report-copy')
  await seen('#report-copy-status:not(:empty)')
  assert.equal(await page.evaluate(()=>getSelection().toString()),second.hash)
  await page.evaluate(()=>{navigator.clipboard.writeText=async value=>{window.copiedForTest=value}})
  await click('#report-copy')
  assert.equal(await page.evaluate(()=>window.copiedForTest),second.hash)
  const [receipt]=await Promise.all([page.waitForEvent('download'),press('#report-save')])
  assert.equal(receipt.suggestedFilename(),'MolWeave-report-check.txt')
  const filename=path.join(work,type+'-report-receipt.txt')
  await receipt.saveAs(filename)
  assert.equal(fs.readFileSync(filename,'utf8'),view.receipt)
  await close()
  assert.ok(!await box.isChecked())
  assert.ok(await el(act('export')).isDisabled())
  console.log('PASS real project report and bibliography, inventory search, copy fallback, receipt and unsaved selection')

  // Receiver opens the tool on the first page without a selected project.
  await page.reload()
  await seen(entry)
  await page.fill('#direction',secret+' 保留的草稿')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await open()
  await choose(first.buffer)
  await page.fill(expected,second.hash)
  await fail(409)
  await shot('report-mismatch-mobile')
  await page.fill(expected,'')
  const fresh=await verify(first)
  assert.equal(fresh.counts.bibliography,0)
  await shot('report-summary-mobile')
  await press('[data-report-find="0"]')
  await shot('report-inventory-mobile')
  await click('#report-edit')
  assert.ok(await focused(expected))
  await absent()
  assert.ok(!await el(consent).isChecked())
  await verify(first)
  await choose(broken)
  await fail(422)
  await choose(first.buffer)
  assert.equal(await page.inputValue(expected),'')
  await verify(first)
  await click('#report-clear')
  await absent()
  assert.ok(await focused(zip))
  assert.ok(await el(consent).isDisabled())
  await choose(second.buffer)
  assert.equal((await verify(second)).counts.bibliography,1)
  await el(zip).dispatchEvent('cancel',{bubbles:true})
  await absent()
  assert.ok(await el(consent).isDisabled())
  await close()
  assert.equal(await page.inputValue('#direction'),secret+' 保留的草稿')
  console.log('PASS independent checksum mismatch, clear, reselect, archive replacement and recovery at 320px dark')

  await resize(1380)
  await open()
  // Reuse a name and byte length, but change the bytes. Neither the real
  // service nor an injected stale response can revive the previous verdict.
  const altered=Buffer.from(first.buffer)
  altered[0]^=1
  await choose(altered)
  await fail(422)
  await page.route(url,r=>r.fulfill({json:fresh}),{times:1})
  await agree()
  await post(run,endpoint)
  await seen('#report-error:not(:empty)')
  await absent()
  assert.ok(!await el(consent).isChecked())
  await choose(first.buffer)
  await page.route(url,r=>r.fulfill({status:503,body:secret}),{times:1})
  await agree()
  await click(run)
  await seen('#report-error:not(:empty)')
  assert.match(await read('#report-error'),/HTTP 503/)
  assert.ok(!(await read('#report-error')).includes(secret))
  await absent()
  // Simulate a request whose transport cannot be cancelled. Its reply still
  // arrives after a cancellation, edit, file replacement or modal destruction.
  await page.evaluate(url=>{
    const original=window.fetch
    window.fetch=(request,init)=>original(request,new URL(request,location.href).href===url?
      {...init,signal:undefined}:init)
  },url)
  for(const action of ['cancel','edit','replace','close']) {
    let release
    const gate=new Promise(resolve=>{release=resolve})
    await page.route(url,async r=>{
      await gate
      await r.fulfill({json:fresh})
    },{times:1})
    await choose(first.buffer)
    await agree()
    await Promise.all([page.waitForRequest(url),click(run)])
    await seen('#report-cancel')
    assert.ok(await el(consent).isDisabled())
    try {
      if(action==='edit') await page.fill(expected,second.hash)
      if(action==='replace') await choose(second.buffer)
      if(action==='cancel') await press('#report-cancel')
      if(action==='close') {
        await close()
        await open()
      }
    } finally {
      const late=page.waitForResponse(url)
      release()
      await (await late).finished()
    }
    await page.waitForLoadState('networkidle')
    await absent()
    assert.ok(!await el(consent).isChecked())
    assert.ok(await el(run).isDisabled())
  }
  await choose(first.buffer)
  await verify(first)
  await page.reload()
  await seen(entry)
  await open()
  await close()
  assert.ok(writes.slice(before).every(w=>w.path==='/api/report/check'&&w.body.binary))
  assert.deepEqual(await current(),snapshot)
  console.log('PASS simulated stale and delayed replies, cancel, switch, close, reload, read-only project checks')
}
