// Standalone workbench, both directions, real local API, only synthetic exercise files.
const assert=require('node:assert/strict')
const {pathToFileURL}=require('node:url')
const fs=require('node:fs')
const path=require('node:path')
const reveal=require('./file-tools.cjs')

const prefix='/api/bibliography/files/',check=prefix+'check'
const sides=['baseline','received'],types=['endnote','ris','csl-json']
const expected={baseline:5,received:7,matched:1,changed:2,missing:1,extra:1,duplicate:1,unresolved:1,skipped:0}
const selector=(side,key)=>'#bf-'+side+' [data-bf="'+key+'"]'
const fileName='DO-NOT-EXPORT'
const order={paired:3,changed:true}

async function offlineRead(page,file) {
  const url=pathToFileURL(file).href,other=[]
  const context=await page.context().browser().newContext({javaScriptEnabled:false,viewport:{width:320,height:844}})
  try {
    await context.route('**/*',r=>r.request().url()===url?r.continue():r.abort())
    context.on('request',r=>{if(r.url()!==url) other.push(r.resourceType())})
    const reader=await context.newPage()
    await reader.goto(url)
    assert.equal(await reader.locator('script,iframe,object,embed,link,a[href],img,form,meta[http-equiv=refresh i]').count(),0)
    const shown=await reader.innerText('body')
    assert.match(shown,/基准/)
    assert.match(shown,/副本/)
    assert.match(shown,/重复/)
    assert.match(shown,/作者|署名/)
    assert.deepEqual(other,[])
    await reader.screenshot({path:file+'.png'})
  } finally {await context.close()}
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,type,work,base,boot,plan,reopen})=>{
  const entry=act('bibFiles'),source=(side,key)=>el(selector(side,key))
  const press=s=>el(s).press('Enter'),focus=async s=>assert.ok(await el(s).evaluate(e=>e===document.activeElement),s)
  const open=async()=>{
    await reveal(page,entry)
    await press(entry)
    await el('#bf-baseline').waitFor()
    await focus(selector('baseline','pick'))
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await el('#bib-return').waitFor({state:'detached'})
  }
  const gone=async()=>{
    assert.equal(await page.locator('#br-summary,.br-row').count(),0)
    assert.ok(await el('#bf-export').isHidden())
    assert.ok(!await el('#bf-consent').isChecked())
  }
  const consent=async()=>{
    assert.ok(await el('#bf-check').isDisabled())
    await el('#bf-consent').press('Space')
    assert.ok(await el('#bf-check').isEnabled())
  }
  const compare=async()=>{
    await consent()
    const data=await post('#bf-check',check)
    await el('#br-summary').waitFor()
    assert.deepEqual(Object.keys(latest(check)).sort(),['baseline','confirmed','received'])
    for(const side of sides) assert.deepEqual(Object.keys(latest(check)[side]).sort(),['format','text'])
    assert.equal(latest(check).confirmed,true)
    return data
  }
  const choose=async(side,text,ext='ris')=>{
    await source(side,'file').setInputFiles({name:fileName+'.'+ext,mimeType:'text/plain',buffer:Buffer.from(text)})
    await page.waitForFunction(key=>document.querySelector(key).textContent.includes('字符'),selector(side,'note'))
    assert.ok(!(await el('#bib-return').innerText()).includes(fileName))
  }
  const save=async(selector,name)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(selector)])
    assert.equal(d.suggestedFilename(),name)
    const file=path.join(work,type+'-'+name)
    await d.saveAs(file)
    return {file,text:fs.readFileSync(file,'utf8')}
  }
  const stored=()=>page.evaluate(()=>[Object.entries(localStorage),Object.entries(sessionStorage),location.href])
  const direct=(action,data)=>page.request.post(base+prefix+action,{
    headers:{Origin:base,'X-MolWeave-Token':boot.token},data,maxRedirects:0
  })
  const original=type+'-MolWeave-example-original.enw',revised=type+'-MolWeave-example-revised.csl.json'
  if(reopen) {
    await open()
    await gone()
    assert.equal((await direct('summary',reopen.receipt)).status(),409)
    await choose('baseline',fs.readFileSync(path.join(work,original)),'enw')
    await choose('received',fs.readFileSync(path.join(work,revised)),'json')
    assert.deepEqual((await compare()).counts,expected)
    const repeat=await save('#bf-json','MolWeave-bibliography-diff.json')
    assert.deepEqual(JSON.parse(repeat.text),reopen.summary)
    await close()
    await press(act('history'))
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    await press(act('library'))
    await press(act('bibReturn'))
    await press('#br-files')
    await press('#bf-fill')
    await page.waitForSelector('#bf-consent:enabled')
    assert.deepEqual((await compare()).counts,expected)
    await press('#bf-project')
    await press('#bf-stay')
    assert.ok(await el('#br-summary').isVisible())
    await press('#bf-project')
    await press('#bf-leave')
    await el('#br-group').waitFor()
    assert.equal(await page.locator('#bf-input,#br-summary').count(),0)
    await close()
    console.log('PASS',type,'MW_WEB_BIB_FILES cold restart invalidates old receipt, actual files and project switch')
    return
  }

  const initial=await stored(),projects=async()=>(await (await page.request.get(base+'/api/bootstrap')).json()).projects
  assert.deepEqual(await projects(),[])
  await page.focus('#find-tools')
  await page.keyboard.press('Control+k')
  await page.fill('#finder-search','核对两份书目')
  await press('#finder-results [data-tool=bib-files]')
  await focus(entry)
  assert.equal(await page.locator('dialog[open]').count(),0)
  const start=writes.length
  await open()
  await shot('bib-files-start')
  const [example,download]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(prefix+'example')),
    save('#bf-original','MolWeave-example-original.enw')])
  const sample=await example.json()
  const second=await save('#bf-copy','MolWeave-example-revised.csl.json')
  assert.equal(download.text,sample.baseline.endnote)
  assert.equal(second.text,sample.received['csl-json'])
  await press('#bf-fill')
  await page.waitForSelector('#bf-consent:enabled')
  assert.equal(writes.length,start)
  const first=await compare()
  assert.deepEqual(first.counts,expected)
  assert.deepEqual(first.order,order)
  assert.deepEqual(latest(check),{confirmed:true,baseline:{format:'auto',text:download.text},received:{format:'auto',text:second.text}})
  assert.equal((await direct('check',{...latest(check),confirmed:false})).status(),403)
  assert.match(await el('#br-summary').innerText(),/相对顺序有变化/)
  assert.match(await el('#bf-intro').innerText(),/基准 · 练习原交付 ENW .*副本 · 练习修改版/)
  await shot('bib-files-overview')
  await press('.bf-limits>summary')
  assert.match(await el('.bf-limits').innerText(),/跨格式.*署名/)
  await press('.bf-limits>summary')
  await page.selectOption('#br-side','baseline')
  await page.fill('#br-find','#1')
  assert.equal(await page.locator('.br-row').count(),1)
  await press('.br-row>summary')
  await el('.br-fields').waitFor()
  const detail=await el('.br-row').innerText()
  for(const word of ['基准 #1','副本 #2','署名从第','虚构光谱组','3 位','2 位','000502','502','2012-02-29','文章号','页码'])
    assert.ok(detail.includes(word),word)
  await el('.br-fields').evaluate(e=>e.scrollIntoView({block:'start'}))
  await shot('bib-files-fields')
  await page.selectOption('#br-category','matched')
  await page.selectOption('#br-side','received')
  assert.match(await el('.br-row').innerText(),/基准 #3 .*副本 #1/)
  const json=await save('#bf-json','MolWeave-bibliography-diff.json')
  const receipt=latest(prefix+'summary'),summary=JSON.parse(json.text)
  assert.deepEqual(receipt,{...latest(check),fingerprint:first.fingerprint,expires_at:first.expires_at})
  assert.deepEqual(summary.counts,expected)
  assert.deepEqual(summary.order,order)
  assert.deepEqual(summary.rows.find(r=>r.status==='duplicate').received,[4,5])
  const html=await save('#bf-html','MolWeave-bibliography-diff.html')
  assert.deepEqual(latest(prefix+'html'),receipt)
  for(const text of [html.text,json.text]) {
    for(const name of [fileName,'虚构光谱组','000502',first.fingerprint,boot.token])
      assert.ok(!text.includes(name))
    for(const row of first.rows) for(const side of sides) for(const {fields} of row[side]) {
      for(const value of [fields.doi,fields.title,fields.journal,...fields.authors]) if(value) assert.ok(!text.includes(value))
    }
  }
  await offlineRead(page,html.file)
  await press('#bf-swap')
  await gone()
  const reversed=await compare()
  assert.deepEqual(reversed.counts,{...expected,baseline:7,received:5})
  assert.deepEqual(reversed.rows.find(r=>r.status==='duplicate').baseline.map(item=>item.index),[4,5])
  assert.equal(reversed.rows.find(r=>r.status==='missing').baseline[0].index,6)
  assert.equal(reversed.rows.find(r=>r.status==='extra').received[0].index,4)
  assert.equal(latest(check).baseline.text,second.text)
  assert.match(await el('#bf-intro').innerText(),/基准 · 练习修改版 .*副本 · 练习原交付/)
  assert.notEqual(reversed.fingerprint,first.fingerprint)
  assert.equal((await direct('summary',{...receipt,...latest(check)})).status(),409)
  await press('#bf-clear')
  await gone()
  console.log('PASS',type,'downloaded exercise, exact positions, order and fields, reverse, both anonymous receipts and offline HTML')

  // Independently exercise every pair of declared formats. Reuse the service's
  // exercise bytes without writing extra files into a project.
  for(const side of sides) await source(side,'mode').press('Enter')
  for(const left of types) for(const right of types) {
    for(const [version,materials] of [['equal',sample.baseline],['damaged',sample.received]]) {
      await source('baseline','format').selectOption(left)
      await source('baseline','paste').fill(sample.baseline[left])
      await source('received','format').selectOption(right)
      await source('received','paste').fill(materials[right])
      const result=await compare()
      assert.equal(result.baseline_format,left)
      assert.equal(result.format,right)
      if(version==='equal') {
        assert.deepEqual(result.counts,{baseline:5,received:5,matched:5,changed:0,missing:0,extra:0,duplicate:0,unresolved:0,skipped:0})
        assert.deepEqual(result.order,{paired:5,changed:false})
      } else {
        assert.deepEqual(result.counts,expected)
        assert.deepEqual(result.order,order)
        const activity=result.rows.find(r=>r.baseline[0]?.index===1)
        for(const key of ['authors','date','pages','article_number']) assert.ok(activity.changes.includes(key),left+' vs '+right+' '+key)
      }
      await press('#bf-adjust')
      await gone()
    }
  }
  console.log('PASS',type,'3×3 ENW/RIS/CSL intact and damaged, separate field/order classifications')
  await press('#bf-clear')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await source('baseline','mode').press('Enter')
  await source('baseline','paste').fill('HIDDEN-PASTE')
  await source('baseline','mode').press('Enter')
  await choose('baseline',Buffer.concat([Buffer.from([255,254]),Buffer.from(sample.baseline.ris,'utf16le')]))
  assert.match(await source('baseline','note').innerText(),/UTF-16LE/)
  await choose('received',second.text,'json')
  await shot('bib-files-narrow')
  await source('baseline','mode').press('Enter')
  assert.equal(await source('baseline','paste').inputValue(),'HIDDEN-PASTE')
  await consent()
  await post('#bf-check',check,422)
  await el('#bf-status').waitFor()
  assert.match(await el('#bf-status').innerText(),/基准/)
  await gone()
  assert.equal(await source('baseline','paste').inputValue(),'HIDDEN-PASTE')
  await source('baseline','mode').press('Enter')
  assert.ok(await el('#bf-fill').isDisabled())
  const fixed=await compare()
  assert.deepEqual(fixed.counts,expected)
  assert.ok(!JSON.stringify(latest(check)).includes('HIDDEN-PASTE'))
  assert.ok(!JSON.stringify(latest(check)).includes(fileName))
  await page.selectOption('#br-category','duplicate')
  await press('.br-row>summary')
  await el('[data-entry]').waitFor()
  await press('[data-entry="2"]>summary')
  await el('.br-fields').waitFor()
  await el('[data-entry="2"]').evaluate(e=>e.scrollIntoView({block:'start'}))
  await shot('bib-files-duplicate')
  await press('#bf-adjust')
  await source('baseline','mode').press('Enter')
  assert.equal(await source('baseline','paste').inputValue(),'HIDDEN-PASTE')
  await source('baseline','paste').fill(sample.baseline.ris.replace('ER  -','ER  -\n'+fileName))
  const dirty=await compare()
  const skipped=dirty.rows.find(r=>r.status==='skipped')
  assert.equal(skipped.baseline[0].index,2)
  assert.equal(skipped.baseline[0].fields,null)
  assert.ok(!JSON.stringify(dirty).includes(fileName))
  await page.selectOption('#br-category','skipped')
  assert.match(await el('.br-row').innerText(),/基准 #2 · 第/)
  await press('#bf-adjust')
  await source('baseline','mode').press('Enter')

  // Hold a real response until after cancellation, then verify the newer
  // reverse-direction review remains. Never substitute an upstream provider.
  let arrive,release,finish
  const pending=new Promise(resolve=>{arrive=resolve})
  const gate=new Promise(resolve=>{release=resolve})
  const settled=new Promise(resolve=>{finish=resolve})
  await page.route('**'+check,async r=>{
    const response=await r.fetch()
    arrive(response.status())
    await gate
    await r.fulfill({response})
    finish()
  },{times:1})
  await consent()
  await press('#bf-check')
  assert.equal(await pending,200)
  await press('#bf-stop')
  await gone()
  await press('#bf-swap')
  const after=await compare()
  release()
  await settled
  assert.equal(after.counts.baseline,7)
  assert.match(await el('#br-summary').innerText(),/基准 7 条/)
  // Deliberately exchange a stale proof on the wire. The real local
  // service must reject it, and the UI must withdraw the prior review.
  const downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  await page.route('**'+prefix+'summary',r=>r.continue({postData:JSON.stringify({
    ...r.request().postDataJSON(),fingerprint:first.fingerprint
  })}),{times:1})
  await post('#bf-json',prefix+'summary',409)
  await el('#bf-status').waitFor()
  await gone()
  assert.deepEqual(downloads,[])
  assert.deepEqual((await compare()).counts,reversed.counts)
  await close()
  await focus(entry)
  assert.deepEqual(await stored(),initial)
  assert.deepEqual(await projects(),[])
  assert.ok(writes.slice(start).every(r=>[check,prefix+'summary',prefix+'html'].includes(r.path)))
  console.log('PASS',type,'retained inactive draft, skip position, 422 recovery, cancellation, stale 409 and no project')

  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  const project=await plan('水二聚体','binding-wb97xd')
  await go(4)
  await click(act('library'))
  await page.locator('[data-book]:enabled').first().check()
  const saved=await post(act('saveLibrary'),'/bibliography')
  const afterSave=writes.length
  await press(act('bibReturn'))
  await press('#br-mode')
  await page.fill('#br-text','DRAFT-COPY')
  await press('#br-files')
  await press('#br-stay')
  assert.equal(await page.inputValue('#br-text'),'DRAFT-COPY')
  await press('#br-files')
  await press('#br-leave')
  await el('#bf-baseline').waitFor()
  await gone()
  await press('#bf-project')
  await el('#br-group').waitFor()
  assert.equal(await page.inputValue('#br-text'),'')
  await close()
  assert.equal(writes.length,afterSave)
  const latestProject=await (await page.request.get(base+'/api/projects/'+project.id)).json()
  assert.deepEqual(latestProject,saved)
  console.log('PASS',type,'MW_WEB_BIB_FILES independent comparison and saved-project bridge')
  return {receipt,summary,id:project.id}
}
