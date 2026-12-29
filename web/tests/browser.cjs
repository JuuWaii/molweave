// Local smoke test. Creates an isolated data directory and a temporary Chrome profile.
// External APIs are always intercepted. Only MW_WEB_XTB_PYTHON opts in to a local
// tblite test against the bundled example, after the explicit consent step.
const assert=require('node:assert/strict')
const {spawn}=require('node:child_process')
const fs=require('node:fs')
const path=require('node:path')
const {once}=require('node:events')
const root=path.resolve(__dirname,'../..')
const local=path.join(root,'.local','web')
const {chromium}=require(require.resolve('playwright',{paths:[local,__dirname]}))
const python=process.env.MW_WEB_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python')
const output=process.env.MW_WEB_OUTPUT||local
fs.mkdirSync(output,{recursive:true})
const out=fs.mkdtempSync(path.join(output,'browser-'))
const env={...process.env,MOLWEAVE_HOME:path.join(out,'home'),PYTHONDONTWRITEBYTECODE:'1'}
for(const key of Object.keys(env)) if(key.startsWith('MOLWEAVE_')&&key!=='MOLWEAVE_HOME') delete env[key]
if(process.env.MW_WEB_XTB_PYTHON) env.MOLWEAVE_XTB_PYTHON=process.env.MW_WEB_XTB_PYTHON
const server=spawn(python,['-m','molweave','--port','0','--no-browser'],{cwd:root,env,stdio:['ignore','pipe','pipe']})
let serverErrors=''
server.stderr.on('data',c=>serverErrors+=c)
function ready(){
  return new Promise((resolve,reject)=>{
    const limit=setTimeout(()=>reject(Error('Server timed out. '+serverErrors)),20000)
    server.on('error',reject)
    server.once('exit',()=>{clearTimeout(limit);reject(Error(serverErrors))})
    server.stdout.on('data',data=>{
      const url=String(data).match(/http:\/\/127\.0\.0\.1:\d+/)?.[0]
      if(url){clearTimeout(limit);resolve(url)}
    })
  })
}
let browser,page
const failures=[],posts=[],runs=[],queries=[]
let simulate=false,failBoot=true,failNextCreate=false
let reviewFixture,submittedReview,searchFixture,adviceCalls=0,realXtb=false
const act=name=>`[data-act="${name}"]`
const click=sel=>page.locator(sel).first().click()
const screen=async name=>{
  await page.waitForTimeout(180)
  const layout=await page.evaluate(()=>({width:innerWidth,actual:document.documentElement.scrollWidth,
      clippedNav:document.querySelector('nav').getBoundingClientRect().right>innerWidth}))
  assert.ok(layout.width>=layout.actual&&!layout.clippedNav,JSON.stringify(layout))
  await page.screenshot({path:path.join(out,name+'.png')})
}
const enabled=sel=>page.locator(sel).first().isEnabled()
const go=i=>click(`nav [data-i="${i}"]`)
const jsonOn=path=>page.waitForResponse(r=>r.url().endsWith(path)&&r.request().method()==='POST')
async function actionResponse(sel,part) {
  const [r]=await Promise.all([jsonOn(part),click(sel)])
  assert.equal(r.status(),200,`${part}: ${await r.text().then(t=>t.slice(0,200))}`)
  await page.waitForSelector('#app:not([aria-busy])')
  return r.json()
}
async function download(sel,extension) {
  const [file]=await Promise.all([page.waitForEvent('download'),click(sel)])
  assert.ok(file.suggestedFilename().toLowerCase().endsWith('.'+extension))
  const dest=path.join(out,'test.'+extension)
  await file.saveAs(dest)
  const bytes=fs.readFileSync(dest)
  assert.ok(bytes.length>30)
  return bytes
}
async function pick(sel,name,text) {
  const [fc]=await Promise.all([page.waitForEvent('filechooser'),click(sel)])
  await fc.setFiles({name,mimeType:'text/plain',buffer:Buffer.from(text)})
}
async function example(index) {
  await click(act('examples'))
  await click(`${act('example')}[data-i="${index}"]`)
}
// Optional local acceptance corpus. No third-party logs or audit records ship with web/.
async function checkGaussianComparisons(directory) {
  const audit=JSON.parse(fs.readFileSync(path.join(directory,'gaussian.audit.json'),'utf8'))
  const selected=async filename=>{
    const [fc]=await Promise.all([page.waitForEvent('filechooser'),click(act('importLog'))])
    await fc.setFiles(path.join(directory,'logs',filename))
    await page.waitForSelector('#comparison')
    assert.equal(await page.isChecked('#comparison'),false)
  }
  const reject=async filename=>{
    await selected(filename)
    await page.check('#comparison')
    const count=posts.filter(k=>k.endsWith('/import')).length
    const [r]=await Promise.all([jsonOn('/import'),click(act('confirm'))])
    assert.equal(r.status(),422)
    await page.waitForSelector('#notice.error')
    assert.ok((await page.innerText('#notice.error')).includes((await r.json()).error))
    assert.equal(posts.filter(k=>k.endsWith('/import')).length,count+1)
  }
  // The current butane system cannot match this log.
  await reject('dvb_raman_revA.02.out')
  const completed=Object.keys(audit).filter(k=>audit[k].native.status==='success')
  assert.ok(completed.includes('dvb_raman_revA.02.out')&&completed.includes('OPT_td_g09.out'))
  for (const filename of completed){
    const record=audit[filename].native
    const direction=record.frequencies?.length?'红外与拉曼光谱':record.excited_states?.length?'紫外可见光谱':'几何优化'
    await click(act('new'))
    await page.selectOption('[data-system=format]','xyz')
    await page.fill('[data-system=name]','外部对照回读测试')
    await page.fill('[data-system=text]',record.xyz)
    await page.fill('[data-system=charge]',String(record.charge))
    await page.fill('[data-system=multiplicity]',String(record.multiplicity))
    await page.fill('#direction',direction)
    await actionResponse('#generate','/projects')
    const original=await actionResponse(act('selectPlan'),'/select')
    if(filename==='dvb_raman_revA.02.out') await reject('dvb_gopt_unconverged.log')
    await selected(filename)
    const normal=await actionResponse(act('confirm'),'/import')
    assert.equal(normal.results.at(-1).association,'mismatch')
    assert.equal(normal.figures.length,original.figures.length)
    await go(2)
    await selected(filename)
    await page.check('#comparison')
    const compared=await actionResponse(act('confirm'),'/import')
    const r=compared.results.at(-1)
    assert.equal(r.comparison,true)
    assert.equal(r.status,'partial')
    assert.equal(r.parser_status,'success')
    assert.equal(r.method,record.method)
    assert.equal(r.basis,record.basis)
    assert.equal(original.selected_plan_id,compared.selected_plan_id)
    assert.deepEqual(original.literature.map(x=>x.id),compared.literature.map(x=>x.id))
    const extra=compared.figures.slice(normal.figures.length)
    assert.ok(extra.length>0)
    for(const figure of extra) {
      assert.equal(figure.comparison,true)
      assert.match(figure.title,/外部对照/)
      assert.match(figure.caption,/非所选方案/)
    }
    assert.match(await page.innerText('.comparison h3'),/外部对照·非所选方案/)
    if(filename==='dvb_raman_revA.02.out'||filename==='OPT_td_g09.out') {
      const j=compared.figures.findIndex(f=>f.comparison&&/拉曼|电子跃迁/.test(f.title))
      assert.ok(j>=0)
      await click(`[data-act=figure][data-i="${j}"]`)
      await screen('external-'+(filename.startsWith('dvb_')?'raman':'uv'))
    }
    console.log('PASS real Gaussian replay',filename,extra.map(f=>f.title).join(' / '))
    await go(2)
    await selected(filename)
    await click('dialog '+act('close'))
  }
}
async function main(){
  const base=await ready()
  console.log('Artifacts',out)
  browser=await chromium.launch(process.env.MW_CHROMIUM_BUNDLED?{}:{channel:'chrome'})
  page=await browser.newPage({viewport:{width:1440,height:900},locale:'zh-CN',acceptDownloads:true})
  page.setDefaultTimeout(12000)
  page.on('pageerror',err=>failures.push(err.message))
  page.on('console',m=>{if(m.text().includes('Content Security Policy')) failures.push(m.text())})
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url()),key=url.pathname
    if(url.origin!==base) {
      failures.push('External URL requested: '+url.origin)
      return route.abort()
    }
    if(key==='/api/bootstrap') {
      if(failBoot){failBoot=false;return route.fulfill({status:503,json:{error:'TEST 离线'}})}
      if(simulate){
        const response=await route.fetch(),data=await response.json()
        for(const id of ['gaussian','cp2k','vmd','rdkit','pyscf','pymol']) data.capabilities[id]={available:true,detail:'TEST ONLY'}
        return route.fulfill({response,json:data})
      }
    }
    if(req.method()==='POST'){
      posts.push(key)
      if(!req.headers()['x-molweave-token']) failures.push('Missing POST token')
    }
    if(key.endsWith('/assistant')){
      const data=req.postDataJSON()
      assert.deepEqual(Object.keys(data).sort(),['api_key','consent','include_system','plan_id','preview_id'])
      assert.equal(data.api_key,'temporary-test-placeholder')
      assert.equal(data.consent,true)
      assert.ok(data.preview_id)
      adviceCalls++
      if(adviceCalls===1) return route.fulfill({status:503,json:{error:'TEST 服务暂不可用'}})
      return route.fulfill({json:{explanation:'TEST ONLY <img src=x> 核对建议',terms:['water dimer','hydrogen bond'],warnings:[],evidence_ids:[]}})
    }
    if(key.endsWith('/run')) {
      if(realXtb&&env.MOLWEAVE_XTB_PYTHON&&req.postDataJSON().engine==='xtb') return route.continue()
      runs.push(req.postDataJSON())
      return route.fulfill({json:{id:'TEST',status:'queued',message:'TEST 正在排队'}})
    }
    if(key.startsWith('/api/jobs/')&&!realXtb) return route.fulfill({json:{status:'failed',message:'TEST 未实际执行'}})
    if(key.endsWith('/literature')){
      const q=req.postDataJSON()
      queries.push(q)
      if(searchFixture){
        const {terms,sources,date_from,date_to,limit}=q
        const record={terms,sources,date_from,date_to,limit,added:0,total:searchFixture.literature.length,warnings:['TEST 来源部分失败']}
        return route.fulfill({json:{...searchFixture,search_history:[record]}})
      }
      return route.fulfill({status:503,json:{error:'TEST 不联网'}})
    }
    // Never claim a real user attestation. Simulate local evidence in memory only.
    if(key.endsWith('/review')){
      submittedReview=req.postDataJSON()
      const data=structuredClone(reviewFixture)
      const entry=data.literature.find(x=>x.id===submittedReview.reference_id)
      Object.assign(entry,{user_review:submittedReview,method_verified:true,scie:false,
        verified:false,eligible:{jcr:false,cas:false}})
      return route.fulfill({json:data})
    }
    if(key.endsWith('/unreview')) return route.fulfill({json:reviewFixture})
    if(key==='/api/projects'&&failNextCreate) {
      failNextCreate=false
      return route.fulfill({status:422,json:{error:'TEST 保留输入'}})
    }
    return route.continue()
  })
  await page.goto(base)
  await page.waitForSelector('.splash h1')
  const [bootResp]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/bootstrap')),click(act('retry'))])
  const boot=await bootResp.json()
  await page.waitForSelector('.scene canvas')
  for(const [width,height] of [[1440,900],[1280,720],[1024,768],[901,800],[820,1024],[390,844],[320,650]]){
    await page.setViewportSize({width,height})
    await screen('home-'+width)
  }
  await click('.brand')
  assert.match(await page.innerText('dialog'),/MolWeave contributors/)
  assert.match(await page.innerText('dialog'),/书面许可/)
  assert.ok((await page.innerText('dialog')).includes(boot.version))
  assert.equal(await page.locator('dialog a[href^="https://github.com/"]').getAttribute('rel'),'noopener noreferrer')
  await click('dialog '+act('close'))
  await page.setViewportSize({width:1366,height:850})
  await page.waitForTimeout(180)
  const canvas=page.locator('canvas'),baseline=await canvas.screenshot()
  await canvas.press('ArrowRight')
  await page.waitForTimeout(100)
  assert.ok(!baseline.equals(await canvas.screenshot()))
  await click(act('reset'))
  await click(act('measure'))
  const box=await canvas.boundingBox()
  const red=await canvas.evaluate(el=>{
    const ctx=el.getContext('2d'),{width:w,height:h}=el,d=ctx.getImageData(0,0,w,h).data
    return [0,1].map(side=>{
      let sx=0,sy=0,c=0
      for(let y=0;y<h;y+=6) for(let x=side*w/2|0;x<(side+1)*w/2;x+=6){
        const k=(y*w+x)*4
        if(d[k]>100&&d[k]>d[k+1]*2){sx+=x;sy+=y;c++}
      }
      return [sx/c/w,sy/c/h]
    })
  })
  for(const [x,y] of red) await page.mouse.click(box.x+box.width*x,box.y+box.height*y)
  assert.match(await page.innerText('.scene-help'),/已测量/)
  await click(act('labels'))
  await click(act('expand'))
  await page.waitForSelector('.expanded')
  await page.keyboard.press('Escape')
  await page.waitForSelector('.expanded',{state:'detached'})
  await download(act('saveImage'),'png')
  await page.selectOption('.scene-view select','space')
  await page.selectOption('.scene-view select','stick')
  await click(act('zoomIn'))
  await click(act('zoomOut'))
  assert.deepEqual(posts,[])
  console.log('PASS bootstrap recovery, seven widths, rotation, distances, labels, zoom, PNG')
  failNextCreate=true
  await click('#generate')
  await page.waitForSelector('#notice.error')
  assert.equal(await page.inputValue('[data-system=name]'),'水二聚体')
  const project=await actionResponse('#generate','/projects')
  assert.ok(project.structures[0].atoms.length===6)
  assert.ok(project.plans.some(x=>x.id==='hf-sto3g'))
  await screen('plans')
  await click(act('structures'))
  await page.waitForSelector('dialog canvas')
  await click('dialog '+act('close'))
  await click(act('compare'))
  await page.waitForSelector('.compare')
  await click(act('compareFocus'))
  const p=await actionResponse(act('selectPlan'),'/select')
  await screen('run')
  assert.equal(await page.locator('[data-act=run]:enabled').count(),0)
  for(const ext of ['gjf','tcl']){
    const file=p.files.find(f=>f.path.endsWith('.'+ext))
    assert.ok(file,ext)
    const data=await download(`a[href="${base+file.url}"]`,ext)
    assert.ok(data.length>50)
  }
  await go(3)
  await click(act('lightbox'))
  await page.waitForSelector('dialog .lightbox')
  await click('dialog '+act('close'))
  await download('.image-links a[download$=".svg"]','svg')
  console.log('PASS Gaussian inputs, VMD Tcl and SVG downloads')
  await screen('figure')
  await go(4)
  await screen('literature')
  await click(act('verified'))
  const externalVisits=[]
  // Intercept even the first popup navigation. Neither external site is contacted.
  await page.context().route(/^https:\/\/(doi\.org|pmc\.ncbi\.nlm\.nih\.gov)\//,async route=>{
    externalVisits.push(route.request().headers())
    return route.fulfill({contentType:'text/html',body:'<title>Offline navigation check</title>'})
  })
  const firstRef=page.locator('.ref').first()
  if(await firstRef.count()) {
    await firstRef.scrollIntoViewIfNeeded()
    await screen('evidence-summary')
    assert.doesNotMatch(await firstRef.innerText(),/https?:\/\//)
    await firstRef.locator('.sources summary').click()
    assert.match(await firstRef.innerText(),/https:\/\//)
    await firstRef.locator('.sources summary').click()
    assert.equal(externalVisits.length,0)
    for(const link of await firstRef.locator('.citation-links a').all()){
      assert.equal(await link.getAttribute('target'),'_blank')
      assert.equal(await link.getAttribute('rel'),'noopener noreferrer')
      assert.match(await link.getAttribute('href'),/^https:\/\/(doi\.org\/10\.|pmc\.ncbi\.nlm\.nih\.gov\/articles\/PMC\d+\/)/)
      const [popup]=await Promise.all([page.waitForEvent('popup'),link.click()])
      await popup.waitForLoadState()
      assert.equal(await popup.evaluate(()=>window.opener===null),true)
      assert.equal(externalVisits.at(-1).referer,undefined)
      await popup.close()
    }
    assert.ok(externalVisits.length>=1)
    console.log('PASS compact evidence and isolated user-initiated DOI/PMC tabs (navigation intercepted)')
  }
  const initial=await actionResponse(act('lookup'),'/literature/preview')
  assert.deepEqual(initial.sources,['crossref','europe_pmc'])
  assert.ok(!await enabled(act('searchOnce')))
  await screen('search-preview')
  await page.selectOption('#query-period','all')
  assert.equal(await page.inputValue('#date-from'),'1000-01-01')
  await page.check('[name=provider][value=openalex]')
  await page.check('[name=provider][value=cnjournals]')
  const allSources=await actionResponse(act('previewQuery'),'/literature/preview')
  assert.equal(allSources.queries.length,4)
  assert.equal(allSources.date_from,'1000-01-01')
  assert.ok(!await page.isVisible('#date-from'))
  assert.match(await page.innerText('dialog'),/不限起始年份/)
  assert.doesNotMatch(await page.innerText('dialog'),/1000-01-01/)
  await screen('all-sources')
  await click('.full-query summary')
  assert.match(await page.innerText('dialog'),/1000-01-01/)
  await click('.full-query summary')
  await page.uncheck('[name=provider][value=openalex]')
  await page.uncheck('[name=provider][value=cnjournals]')
  await actionResponse(act('previewQuery'),'/literature/preview')
  await page.check('#search-consent')
  await page.fill('#terms','water dimer\nhydrogen bond')
  assert.equal(await page.locator('#search-consent').count(),0)
  await page.uncheck('[name=provider][value=europe_pmc]')
  await page.selectOption('#query-period','custom')
  await page.fill('#date-from','2023-01-01')
  await page.fill('#date-to','2024-01-31')
  await page.fill('#limit','5')
  const preview=await actionResponse(act('previewQuery'),'/literature/preview')
  assert.ok(!await enabled(act('searchOnce')))
  assert.equal(queries.length,0)
  await page.check('#search-consent')
  await click(act('searchOnce'))
  await page.waitForSelector('.modal-notice.error')
  assert.equal(await page.inputValue('#terms'),'water dimer\nhydrogen bond')
  assert.equal(await page.locator('#search-consent').count(),0)
  assert.deepEqual(queries,[{plan_id:p.selected_plan_id,online:true,consent:true,
    preview_id:preview.preview_id,terms:['water dimer','hydrogen bond'],sources:['crossref'],
    date_from:'2023-01-01',date_to:'2024-01-31',limit:5}])
  await click('dialog '+act('close'))
  const ai=await actionResponse(act('assistant'),'/assistant/preview')
  assert.equal(ai.provider,'deepseek')
  assert.equal(new URL(ai.endpoint).origin,'https://api.deepseek.com')
  assert.equal(await page.getAttribute('#single-key','type'),'password')
  assert.equal(await page.getAttribute('#single-key','autocomplete'),'off')
  assert.equal(adviceCalls,0)
  await page.fill('#single-key','temporary-test-placeholder')
  await page.check('#ai-consent')
  assert.ok(await enabled(act('advise')))
  await page.check('#include-system')
  assert.equal(await page.locator('#single-key').count(),0)
  const expanded=await actionResponse(act('previewAi'),'/assistant/preview')
  assert.notDeepEqual(expanded.messages,ai.messages)
  assert.ok(!JSON.stringify(expanded.messages).includes(p.systems[0].text))
  assert.equal(await page.inputValue('#single-key'),'')
  await screen('ai-preview')
  await page.fill('#single-key','temporary-test-placeholder')
  await page.check('#ai-consent')
  await click(act('advise'))
  await page.waitForSelector('.modal-notice.error')
  assert.equal(await page.locator('#single-key').count(),0)
  await page.uncheck('#include-system')
  await actionResponse(act('previewAi'),'/assistant/preview')
  await page.fill('#single-key','temporary-test-placeholder')
  await page.check('#ai-consent')
  await actionResponse(act('advise'),'/assistant')
  assert.ok(!await enabled(act('useTerms')))
  assert.equal(await page.locator('dialog img').count(),0)
  assert.ok(!await page.evaluate(()=>[document.documentElement.outerHTML,JSON.stringify(sessionStorage),JSON.stringify(localStorage)]
    .some(x=>x.includes('temporary-test-placeholder'))))
  await page.check('[name=suggestion][value="1"]')
  await click(act('useTerms'))
  assert.equal(await page.inputValue('#terms'),'hydrogen bond')
  assert.equal(queries.length,1)
  await click(act('undoQuery'))
  assert.equal(await page.inputValue('#terms'),'water dimer\nhydrogen bond')
  await click('dialog '+act('close'))
  const check=page.locator('[data-ref]').first()
  if(await check.count()) await check.check()
  searchFixture=p
  const next=await actionResponse(act('lookup'),'/literature/preview')
  assert.notEqual(next.preview_id,preview.preview_id)
  await page.check('#search-consent')
  await actionResponse(act('searchOnce'),'/literature')
  await page.waitForSelector('.search-history')
  await click(act('pending'))
  await screen('pending')
  if(await page.locator('[data-ext=csv]').count()) {
    await download('[data-ext=csv]','csv')
    if(await page.locator('[data-ext=ris]').count()){
      for(const ext of ['ris','enw']){
        const content=await download('[data-ext='+ext+']',ext)
        assert.match(content.toString(),/待核实候选/)
      }
      console.log('PASS separate local candidate CSV, RIS and ENW files')
    }
  }
  await click(act('verified'))
  if(await check.count()){
    assert.ok(await check.isChecked())
    await check.uncheck()
  }
  console.log('PASS real local previews, intercepted external requests, retry, privacy, draft undo, selection retained')
  await click('[name=scheme][value=cas]')
  assert.equal(await page.locator('[data-ref]').count(),p.literature.filter(r=>r.eligible.cas).length)
  await click('[name=rank][value="1"]')
  await click(act('pending'))
  assert.equal(await page.locator('[data-ref]').count(),0)
  if(await page.locator(act('review')).count()){
    reviewFixture=p
    await click('.review summary')
    await click(act('review'))
    assert.equal(await page.locator('#review-form [name=doi]').count(),0)
    const submit='#review-form button[type=submit]'
    assert.ok(!await enabled(submit))
    await page.check('[name=confirmed]')
    await page.fill('[name=source_url]','https://example.invalid/browser-test-only')
    assert.ok(!await enabled(submit))
    for(const key of ['method','basis','locator','relevance']) await page.fill('[name='+key+']','UI TEST ONLY '+key)
    await page.check('[name=confirmed]')
    await actionResponse(submit,'/review')
    assert.equal(submittedReview.plan_id,p.selected_plan_id)
    assert.equal(submittedReview.doi,p.literature.find(x=>x.id===submittedReview.reference_id).doi)
    assert.equal(submittedReview.confirmed,true)
    assert.equal(await page.locator('[data-ref]').count(),0)
    await click('.review:has([data-act=unreview]) summary')
    await click(act('unreview'))
    await actionResponse(act('confirm'),'/unreview')
    assert.equal(await page.locator(act('unreview')).count(),0)
    console.log('PASS simulated article review, immutable identifiers, SCIE gate and retraction')
  } else console.log('SKIP no reviewable candidate in current date window')
  await click('[name=scheme][value=jcr]')
  assert.equal(await page.locator('[data-ref]').count(),p.literature.filter(r=>r.eligible.jcr).length)
  await click(act('rankings'))
  await download(act('templateExtra'),'csv')
  for(let attempt=0;attempt<2;attempt++){
    await click(act('rankPreview'))
    await page.waitForSelector('#rp-status.rp-risk')
    assert.match(await page.innerText('#rp-status'),/非空文本文件/)
    assert.equal(await page.locator(act('trust')).count(),0)
  }
  const row=p.literature.flatMap(r=>r.rankings.jcr)[0]
  if(row) {
    const csv='journal,issn,year,category,rank,source\n'+[row.journal,row.issn,row.year,row.category,row.rank,row.source].map(x=>'"'+String(x).replaceAll('"','""')+'"').join(',')
    await page.setInputFiles('#csv',{name:'local.csv',mimeType:'text/csv',buffer:Buffer.from(csv)})
    const preview=await actionResponse(act('rankPreview'),'/rankings/preview')
    assert.equal(preview.after.count,1)
    await click(act('rankDecide'))
    assert.ok(!await enabled(act('trust')))
    await page.check('#rp-consent')
    const imported=await actionResponse(act('trust'),'/rankings/apply')
    assert.equal(imported.ranking_counts.jcr,1)
    assert.equal(imported.ranking_counts.cas,0)
  } else await click('dialog '+act('close'))
  if(await page.locator('[data-ref]').count()){
    await click('[data-ref]')
    assert.ok(!await enabled(act('export')))
    const saved=await actionResponse(act('saveRefs'),'/references')
    assert.equal(saved.selected_literature_ids.length,1)
    await actionResponse(act('endnote'),'/export')
    assert.match(String(await download('a[href$="/ris"]','ris')),/TY\s+-/)
    assert.match(String(await download('a[href$="/enw"]','enw')),/%0 /)
    const zip=await download(act('export'),'zip')
    assert.equal(zip.toString('utf8',0,2),'PK')
    assert.match(String(await download('a[href$="/ris"]','ris')),/TY\s+-/)
    assert.match(String(await download('a[href$="/enw"]','enw')),/%0 /)
    console.log('PASS rank import, separate filters, save, ZIP, RIS, ENW')
  } else console.log('SKIP verified-reference downloads outside catalog date window')
  await go(2)
  await click('[data-act=fileTab][data-i="1"]')
  await page.fill('#slice','2')
  const cube='synthetic grid\ntest only\n1 0 0 -1\n2 .25 0 0\n2 0 .25 0\n2 0 0 .5\n8 0 0 0 0\n1 -2 3 -4 5 -6 7 -8'
  await pick(act('importCube'),'synthetic.cube',cube)
  const field=await actionResponse(act('confirm'),'/cube')
  assert.equal(field.results.length,0)
  assert.match(field.figures.at(-1).analysis,/第 2 层/)
  await screen('cube')
  assert.ok(await page.locator('.results .file-list a').count()>=2)
  console.log('PASS Cube slice, CSV, original and independent calculation status')
  await go(2)
  // This deliberately incomplete synthetic record only exercises import status handling.
  await pick(act('importLog'),'synthetic.log',' #p HF/STO-3G\n SCF Done: E(RHF) = -1.0 A.U. after 1 cycles\n Error termination\n')
  assert.equal(await page.isChecked('#comparison'),false)
  await page.check('#comparison')
  await click('dialog '+act('close'))
  await pick(act('importLog'),'synthetic.log',' #p HF/STO-3G\n SCF Done: E(RHF) = -1.0 A.U. after 1 cycles\n Error termination\n')
  assert.equal(await page.isChecked('#comparison'),false)
  const logged=await actionResponse(act('confirm'),'/import')
  assert.notEqual(logged.results.at(-1).status,'success')
  await screen('incomplete')
  const priorPosts=posts.length
  await click(act('g09ModesOpen'))
  await page.waitForSelector('#gm-start')
  assert.equal(await page.locator('#gm-mode').count(),0)
  assert.equal(posts.length,priorPosts)
  await click('dialog '+act('close'))
  await go(1)
  await click('[data-act=focus][data-i="1"]')
  await click(act('selectPlan'))
  await page.waitForSelector('dialog[open]')
  await click('dialog '+act('close'))
  console.log('PASS incomplete Gaussian import and guarded plan replacement')
  if(boot.trajectory_example){
    await go(2)
    await click('[data-act=fileTab][data-i="2"]')
    const frames=await download(act('trajectoryFile'),'xyz')
    assert.equal(String(frames),boot.trajectory_example.text)
    await click(act('trajectoryDemo'))
    const stats=await actionResponse(act('confirm'),'/trajectory')
    assert.equal(stats.results.at(-1).engine,'trajectory')
    assert.equal(stats.results.at(-1).status,'success')
    await screen('trajectory')
    await go(2)
    await click('[data-act=fileTab][data-i="2"]')
    await pick(act('trajectory'),'test.xyz',String(frames))
    await actionResponse(act('confirm'),'/trajectory')
    console.log('PASS geometry demo and local multi-frame XYZ upload')
  }
  await page.setViewportSize({width:390,height:844})
  await click(act('new'))
  await page.fill('[data-system=name]','聚合物 <img src=x>')
  await page.fill('#direction','聚合物界面吸附')
  await click(act('add'))
  await page.fill('[data-system=name]','水')
  await click(act('system'))
  assert.equal(await page.locator('.scene img').count(),0)
  const plain=await actionResponse('#generate','/projects')
  assert.equal(plain.structures.length,0)
  assert.equal(plain.systems.length,2)
  assert.ok(plain.plans.every(x=>!x.ready))
  await screen('mobile-plans')
  await actionResponse(act('selectPlan'),'/select')
  await screen('mobile-run')
  await go(3)
  await screen('mobile-figure')
  await go(4)
  await screen('mobile-literature')
  await download(act('export'),'zip')
  await click(act('history'))
  await page.waitForSelector('dialog .choices')
  await click(act('open'))
  await page.waitForSelector('.route')
  console.log('PASS mobile text-only multiple systems, planning-only ZIP, history')
  await go(4)
  await click(act('importRefs'))
  assert.equal(await page.locator('.portal-links a[rel="noopener noreferrer"][referrerpolicy="no-referrer"]').count(),4)
  await screen('library-mobile-import')
  await page.selectOption('#import-refs [name=source]','cnki')
  await page.selectOption('#import-refs [name=format]','noteexpress')
  const synthetic=`{Reference Type}: Journal Article
{Title}: 前端离线测试样本（非论文）
{Author}: 测试甲
{Journal}: 测试刊名（非期刊）
{Year}: 2010
{Volume}: 1
{Pages}: 1-2
{Language}: 中文
{Country}: 中国
`
  await page.fill('#import-refs textarea','invalid testing text')
  await click(act('cslPreview'))
  await page.waitForSelector('.modal-notice.error')
  assert.equal(await page.inputValue('#import-refs textarea'),'invalid testing text')
  assert.ok(!await page.isChecked('[name=authorized]'))
  await page.setInputFiles('#ref-file',{name:'sample.net',buffer:Buffer.from(synthetic),mimeType:'text/plain'})
  await page.waitForFunction(()=>document.querySelector('#import-refs textarea').value.includes('非论文'))
  const samplePreview=await actionResponse(act('cslPreview'),'/literature/import/preview')
  assert.deepEqual(samplePreview.selected_indices,[1])
  await page.check('[name=authorized]')
  const importedCN=await actionResponse('#import-refs button[type=submit]','/literature/import')
  const sample=importedCN.literature.find(r=>r.title.includes('非论文'))
  assert.ok(sample&&sample.bibliography_exportable&&!sample.verified&&!sample.doi)
  assert.equal(importedCN.selected_bibliography_ids.length,0)
  await click(act('filterLibrary'))
  await page.selectOption('#library-filter [name=language]','zh')
  await page.selectOption('#library-filter [name=domestic]','true')
  await page.selectOption('#library-filter [name=type]','journal-article')
  await page.check('#library-filter [name=sources][value=cnki]')
  await page.fill('#library-filter [name=journal]','测试刊名')
  await page.check('#library-filter [name=zone][value=jcr]')
  await page.check('#library-filter [name=jcr][value=unknown]')
  await screen('library-filter-mobile')
  await click('#library-filter button[type=submit]')
  assert.equal(await page.locator('[data-book]').count(),1)
  await page.check('[data-book]')
  await screen('library-mobile')
  await click(act('verified'))
  assert.equal(await page.locator('article.ref').filter({hasText:'非论文'}).count(),0)
  await click(act('library'))
  const savedCN=await actionResponse(act('saveLibrary'),'/bibliography')
  assert.deepEqual(savedCN.selected_bibliography_ids,[sample.id])
  assert.equal(savedCN.selected_literature_ids.length,0)
  for(const ext of ['ris','enw']){
    const content=await download('[data-act=bibliography][data-ext='+ext+']',ext)
    assert.match(content.toString(),/前端离线测试样本/)
    assert.match(content.toString(),/普通书目/)
  }
  await download(act('export'),'zip')
  await click(act('emptyLibrary'))
  await click(act('restoreLibrary'))
  assert.ok(await page.isChecked('[data-book]'))
  await click(act('filterLibrary'))
  await click(act('resetLibrary'))
  console.log('PASS real local import of synthetic CN metadata, unrestricted date/unknown rank, separate ordinary RIS+ENW and ZIP')

  simulate=true
  await page.reload()
  await page.waitForSelector('.scene')
  const dimer=await actionResponse('#generate','/projects')
  const hf=dimer.plans.findIndex(x=>x.id==='hf-sto3g')
  await click(`[data-act=focus][data-i="${hf}"]`)
  const teaching=await actionResponse(act('selectPlan'),'/select')
  assert.ok(teaching.files.filter(f=>f.kind==='gjf').length>=3)
  await click('.renderer summary')
  for(const id of ['gaussian','pyscf','vmd','pymol']){
    await click(`[data-engine="${id}"]`)
    assert.ok(!await enabled(act('confirm')))
    if(id==='pymol') assert.match(await page.innerText('dialog'),/不会使用外部导入的 Cube/)
    await page.check('#consent')
    assert.ok(await enabled(act('confirm')))
    await click('dialog '+act('close'))
  }
  assert.equal(runs.length,0)
  console.log('PASS per-engine confirmation cancellation without submitting')
  await click(act('new'))
  await example(5)
  const crystal=await actionResponse('#generate','/projects')
  assert.equal(crystal.structures[0].periodic,true)
  const cp=crystal.plans.findIndex(x=>x.ready&&x.engines.includes('cp2k'))
  assert.ok(cp>=0)
  await click(`[data-act=focus][data-i="${cp}"]`)
  const solid=await actionResponse(act('selectPlan'),'/select')
  assert.equal(await page.inputValue('#log-engine'),'cp2k')
  const run='[data-engine=cp2k]'
  await click(run)
  assert.equal(runs.length,0)
  assert.ok(!await enabled(act('confirm')))
  await page.check('#consent')
  await click(act('confirm'))
  await page.waitForSelector('#notice.error')
  assert.deepEqual(runs,[{engine:'cp2k',consent:true,plan_id:solid.selected_plan_id}])
  await click(run)
  assert.ok(!await enabled(act('confirm')))
  await click('dialog '+act('close'))
  console.log('PASS periodic POSCAR + CP2K plan, mocked consent/queue/failure only')
  const log=path.join(root,'tests/solid/crystal-a-pbe.txt')
  if(fs.existsSync(log)){
    await pick(act('importLog'),'cp2k.out',fs.readFileSync(log,'utf8'))
    await page.waitForSelector('dialog[open]')
    assert.equal(await page.locator('#comparison').count(),0)
    const pbe=await actionResponse(act('confirm'),'/import')
    const r=pbe.results.at(-1)
    assert.equal(r.engine,'cp2k')
    assert.equal(r.status,'partial')
    assert.equal(r.scf_history_eh.length,12)
    const full=String(r.values[0].value)
    const dd=page.locator('.result>dl dd').first()
    assert.ok((await dd.getAttribute('title')).includes(full))
    assert.ok(!(await dd.innerText()).includes(full))
    await click('.raw-values summary')
    assert.ok((await page.locator('.raw-values').first().innerText()).includes(full))
    await screen('cp2k')
    console.log('PASS replayed existing partial Linux CP2K output')
  }
  await page.setViewportSize({width:1280,height:800})
  await click(act('new'))
  await pick(act('structureFile'),'water.xyz',boot.examples[0].systems[0].text)
  await page.waitForSelector('.scene:not(.empty) canvas')
  assert.equal(await page.inputValue('[data-system=format]'),'xyz')
  await click(act('editText'))
  assert.equal(await page.inputValue('#bigtext'),boot.examples[0].systems[0].text)
  await click(act('saveText'))
  await click(act('directions'))
  await click(act('direction'))
  await actionResponse('#generate','/projects')
  await click(act('new'))
  await example(3)
  const butane=await actionResponse('#generate','/projects')
  const rd=butane.plans.findIndex(x=>x.id==='rdkit-conformers')
  {
    assert.ok(rd>=0)
    await click(`[data-act=focus][data-i="${rd}"]`)
    await actionResponse(act('selectPlan'),'/select')
    await click('[data-engine=rdkit]')
    assert.ok(!await enabled(act('confirm')))
    await page.check('#consent')
    await click(act('confirm'))
    await page.waitForSelector('#notice.error')
    assert.deepEqual(runs.at(-1),{engine:'rdkit',consent:true,plan_id:'rdkit-conformers'})
    console.log('PASS butane and RDKit plan with intercepted job request')
  }
  console.log('PASS local XYZ file import, editor and SMILES')
  if(process.env.MW_WEB_G09_FIXTURES) await checkGaussianComparisons(process.env.MW_WEB_G09_FIXTURES)
  await click(act('new'))
  await click(act('manage'))
  const [picker]=await Promise.all([page.waitForEvent('filechooser'),click(act('batch'))])
  await picker.setFiles(['model A.xyz','model B.xyz'].map(name=>({
    name,mimeType:'text/plain',buffer:Buffer.from(boot.examples[0].systems[0].text)
  })))
  await page.waitForSelector('[data-act=editSystem][data-i="1"]')
  assert.equal(await page.locator('[data-act=editSystem]').count(),2)
  await screen('systems-batch')
  await click('[data-act=duplicate][data-i="1"]')
  assert.equal(await page.locator('.systems [data-act=system]').count(),3)
  await click(act('undoSystem'))
  assert.equal(await page.locator('.systems [data-act=system]').count(),2)
  await click(act('remove'))
  await click(act('confirm'))
  assert.equal(await page.inputValue('[data-system=name]'),'model B')
  await click(act('undoSystem'))
  await click(act('new'))
  await click(act('confirm'))
  console.log('PASS multiple structure import, duplicate, remove and undo')
  simulate=false
  await click(act('history'))
  await page.waitForSelector('dialog .choices')
  await click('dialog '+act('close'))
  await example(boot.examples.findIndex(x=>x.name.includes('锂离子')))
  assert.equal(await page.inputValue('[data-system=charge]'),'1')
  await screen('xtb-start')
  const glyme=await actionResponse('#generate','/projects')
  const xtb=glyme.plans.findIndex(x=>x.id==='xtb-gfn2'&&x.ready)
  assert.ok(xtb>=0)
  await click(`[data-act=focus][data-i="${xtb}"]`)
  await screen('xtb-plans')
  const prep=await actionResponse(act('selectPlan'),'/select')
  assert.ok(prep.files.some(x=>x.path.includes('xtb')&&x.path.endsWith('.json')))
  assert.equal(prep.results.length,0)
  assert.match(await page.innerText('.xtb-input'),/\+1 e/)
  await screen('xtb-inputs')
  if(env.MOLWEAVE_XTB_PYTHON){
    await click('[data-engine=xtb]')
    assert.ok(!await enabled(act('confirm')))
    await page.check('#consent')
    realXtb=true
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url().endsWith('/api/projects/'+prep.id)&&r.request().method()==='GET',{timeout:120000}),
      click(act('confirm'))
    ])
    realXtb=false
    const finished=await response.json(),result=finished.results.at(-1)
    assert.ok(result?.status==='success'&&result.engine==='xtb',JSON.stringify(finished.warnings))
    assert.ok(Number.isFinite(result.energy_eh))
    assert.ok(Math.abs(result.atomic_charges_e.reduce((a,b)=>a+b)-1)<1e-5)
    assert.ok(result.force_vectors_au.every((row,i)=>row.every((f,j)=>f===-result.gradient_eh_bohr[i][j])))
    await page.waitForSelector('.atom-table')
    assert.equal(await page.locator('.atom-table tbody tr').count(),result.atom_count)
    await page.selectOption('[data-atoms]','force')
    assert.equal(parseInt(await page.locator('.atom-table tbody th').first().innerText()),result.max_force_atom)
    await screen('xtb-results')
    await page.setViewportSize({width:390,height:844})
    await page.selectOption('[data-atoms]','charge')
    await page.locator('.atom-table').first().scrollIntoViewIfNeeded()
    await screen('xtb-charges-mobile')
    await go(4)
    await download(act('export'),'zip')
    console.log('PASS real local GFN2-xTB, force and charge chart, ZIP',result.atom_count,result.energy_eh,result.max_force_eh_bohr)
  } else {
    assert.ok(!await enabled('[data-engine=xtb]'))
    console.log('PASS xTB inputs without configured engine / SKIP actual local xTB')
  }
  assert.deepEqual(failures,[])
  console.log('PASS no uncaught page/CSP errors, remote requests or unguarded writes')
}
main().catch(async error=>{
  console.error(error,failures)
  if(page){console.log(await page.locator('#notice').innerText().catch(()=>''));await page.screenshot({path:path.join(out,'failure.png')}).catch(()=>{})}
  process.exitCode=1
}).finally(async()=>{
  await browser?.close()
  if(server.exitCode===null&&server.pid){server.kill('SIGTERM');await once(server,'exit')}
})
