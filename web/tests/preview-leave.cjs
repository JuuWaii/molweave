// Real same-origin HTTP, page navigation, history, one-shot grants and ZIP.
// Only the CP2K streams and Crossref metadata are synthetic (offline_service).
const assert=require('node:assert/strict')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const {proof}=require('./site-grid.cjs')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,boot,work,python,env})=>{
  const enter=s=>el(s).press('Enter'),space=s=>el(s).press('Space')
  const site='/site-energy/',grid='/site-grid/',finder='/doi-finder/'
  const failures=[]
  page.on('console',m=>{
    if(/access control checks|fetch api cannot load/i.test(m.text())) failures.push('access control')
  })
  const chosen=await plan('MgO(001) 与水的双面位点对照','cp2k-pbe-d3')
  const url=base+'/api/projects/'+chosen.id
  const direct=(suffix,data)=>page.request.post(url+suffix,{data,maxRedirects:0,
    headers:{Origin:base,'X-MolWeave-Token':boot.token}})
  const read=async()=> (await page.request.get(url)).json()
  const count=suffix=>writes.filter(w=>w.path.endsWith(suffix)).length
  const escape=()=>page.keyboard.press('Escape')
  async function revoked(suffix,id,action,code=200){
    const [res]=await Promise.all([page.waitForResponse(r=>r.url()===url+suffix&&
      r.request().postDataJSON().preview_id===id),action()])
    assert.deepEqual(res.request().postDataJSON(),{preview_id:id})
    assert.equal(res.status(),code)
    if(code===200)assert.deepEqual(await res.json(),{revoked:true})
  }
  async function reload(suffix,data){
    await page.reload()
    await page.waitForSelector('#generate')
    if(suffix){
      const replay=await direct(suffix,data)
      console.log(type,'reload',suffix,'old grant',replay.status())
      assert.equal(replay.status(),409,suffix)
    }
    await enter(act('history'))
    await enter(act('open')+'[data-project="'+chosen.id+'"]')
    await wait()
  }
  async function position(){
    await enter(act('siteOpen'))
    const v=await post(act('siteCheck'),site+'preview')
    await page.waitForSelector(act('siteGrid'))
    return v
  }
  async function portable(){
    await position()
    const v=await post(act('siteGrid'),grid+'preview')
    await page.waitForSelector('#sgr-open')
    return v
  }
  async function local(){
    await portable()
    const v=await post('#sgr-open',grid+'local')
    await page.waitForSelector('#sgr-plan')
    return v
  }
  await go(2)
  await enter('[data-engine=cp2k]')
  await space('#consent')
  const [response]=await Promise.all([page.waitForResponse(r=>r.url()===url&&r.request().method()==='GET'),enter(act('confirm'))])
  const project=await response.json()
  assert.equal(project.results.length,5)
  await wait()
  const a=await position()
  await reload(site+'download',{...latest(site+'preview'),preview_id:a.preview_id})
  const b=await portable()
  await reload(grid+'inputs',{...latest(grid+'preview'),preview_id:b.preview_id,consent:true})
  // Probe abandoned preflight IDs with revoke itself. Do not authorize
  // an abandoned job or a lookup just to test whether it was retired.
  const abandoned=await local()
  await space('#sgr-consent')
  await reload(grid+'local-revoke',{preview_id:abandoned.preview_id})
  const setup=await local()
  assert.equal(count(grid+'run'),0)
  assert.equal(await page.isChecked('#sgr-consent'),false)
  await space('#sgr-consent')
  const job=await post('#sgr-start',grid+'run')
  await page.waitForSelector('#sgr-cancel:enabled')
  // The user approved the calculation. Leaving only disconnects its monitor.
  const allow=d=>{
    if(d.type()==='beforeunload') return d.accept()
    failures.push('unexpected prompt')
    return d.dismiss()
  }
  page.on('dialog',allow)
  try {await reload()} finally {page.off('dialog',allow)}
  let progress
  for(let i=0;i<50;i++){
    progress=await (await page.request.get(base+'/api/jobs/'+job.id)).json()
    if(!['queued','running'].includes(progress.status)) break
    await page.waitForTimeout(150)
  }
  assert.equal(progress.status,'success')
  assert.ok(!writes.some(w=>w.path.endsWith(grid+'local-revoke')&&w.body.preview_id===setup.preview_id))
  assert.equal(count(grid+'cancel'),0)
  const entry='[data-grid-run="'+job.site_grid_run_id+'"]'
  async function history(){
    const v=await local()
    assert.deepEqual(v.local.history.map(row=>row.id),[job.site_grid_run_id])
    const r=await post(entry,grid+'result')
    await page.waitForSelector('#sgr-result')
    assert.equal(r.local.id,job.site_grid_run_id)
    assert.equal(r.local.completed,8)
    return r
  }
  const body=v=>({...latest(grid+'result'),preview_id:v.preview_id,consent:true})
  const first=await history()
  await shot('preview-desktop')
  await revoked(grid+'local-revoke',first.preview_id,escape)
  assert.equal((await direct(grid+'review',body(first))).status(),409)
  const r=await history()
  assert.notEqual(r.preview_id,first.preview_id)
  assert.equal(r.receipt_sha256,first.receipt_sha256)
  await reload(grid+'review',body(r))
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  const fresh=await history()
  assert.notEqual(fresh.preview_id,r.preview_id)
  assert.equal(fresh.receipt_sha256,r.receipt_sha256)
  await shot('preview-history-dark')
  const [zip]=await Promise.all([page.waitForEvent('download'),enter('#sgr-download')])
  assert.equal(zip.suggestedFilename(),'MolWeave-site-grid-local.zip')
  const dest=path.join(work,type+'-preview-leave.zip')
  await zip.saveAs(dest)
  const {preview_id,expires_in,...data}=fresh
  const saved=execFileSync(python,['-IB','-c',proof,dest,'review','local'],{env,encoding:'utf8'})
  assert.deepEqual(JSON.parse(saved),data)
  assert.deepEqual(latest(grid+'review'),body(fresh))
  assert.equal((await direct(grid+'review',body(fresh))).status(),409)
  await page.waitForSelector('#sgr-download',{state:'detached'})
  const n=count('revoke')
  await escape()
  await enter(act('siteOpen'))
  await escape()
  assert.equal(count('revoke'),n,'consumed and empty views have no ticket')
  assert.equal(count(grid+'run'),1)
  assert.equal(count(grid+'cancel'),0)
  assert.deepEqual(await read(),project)
  console.log('PASS',type,'accepted job survives reload, history Escape + reload invalidate old grants, fresh ZIP verified')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  const title='CO 在铂表面的红外变化',journal='材料教学刊',doi='10.5555/mw-leave'
  async function library(){
    await go(4)
    await click(act('library'))
  }
  const card=page.locator('article.ref').filter({hasText:title}).first()
  const open=()=>card.locator(act('doiFind')).press('Enter')
  await library()
  await enter(act('bookManual'))
  await enter('#other-fields summary')
  for(const [key,value] of Object.entries({title,authors:'甲一',journal,date:'2022',volume:'31',issue:'2',pages:'17-25',basis:'合成题录演示'}))
    await page.fill('#book-editor [name='+key+']',value)
  await post('#book-editor button[type=submit]','/curation/preview')
  await space('#book-confirmed')
  await post(act('bookSave'),'/curation/save')
  async function file(){
    await open()
    await enter('#finder-to-file')
    assert.equal(await page.inputValue('#df-text'),'')
    await page.fill('#df-text',['%0 Journal Article','%T '+title,'%A 甲一','%J '+journal,
      '%D 2022','%V 31','%N 2','%P 17','%R '+doi].join('\n'))
    const v=await post('#df-compare',finder+'file-preview')
    await page.waitForSelector('#df-summary')
    assert.equal(v.items[0].can_apply,true)
    await enter('[data-doi-position="1"] summary')
    await space('#finder-reviewed-1')
    const {updated_at,plan_id,reference_id}=latest(finder+'file-preview')
    return {updated_at,plan_id,reference_id,format:v.format,source_sha256:v.source_sha256,
      result_id:v.result_id,doi,position:1,reviewed:true,translation_reviewed:false}
  }
  const original=await read()
  await reload(finder+'file-apply',await file())
  async function findBook(){
    await library()
    await click(act('filterLibrary'))
    await page.fill('#library-filter [name=keyword]',title)
    await click('#library-filter [type=submit]')
  }
  await findBook()
  await open()
  const unused=await post('#finder-preview',finder+'preview')
  await space('#finder-consent')
  await reload(finder+'revoke',{preview_id:unused.preview_id})
  assert.equal(count(finder+'search'),0)
  await findBook()
  await open()
  // Delay only delivery of the real local preview. No external search
  // is allowed to follow the switch to file mode.
  let deliver,release,done
  const pending=new Promise((resolve,reject)=>{deliver={resolve,reject}})
  const hold=new Promise(resolve=>{release=resolve})
  const completed=new Promise(resolve=>{done=resolve})
  await page.route('**'+finder+'preview',async route=>{
    try {
      const response=await route.fetch({maxRedirects:0})
      deliver.resolve(await response.json())
      await hold
      await route.fulfill({response})
    } catch(e){
      deliver.reject(e)
      failures.push('local preview route failed')
    } finally {done()}
  },{times:1})
  await Promise.all([page.waitForRequest(r=>r.url()===url+finder+'preview'),enter('#finder-preview')])
  const late=await pending
  try {
    await enter('#finder-to-file')
    await revoked(finder+'revoke',late.preview_id,release)
  } finally {release()}
  await completed
  assert.equal((await direct(finder+'revoke',{preview_id:late.preview_id})).status(),409,'late local DOI ticket after switching mode')
  assert.equal(await page.locator('#finder-consent').count(),0)
  assert.equal(await page.inputValue('#df-text'),'')
  assert.equal(count(finder+'search'),0)
  console.log('PASS',type,'switched from delayed local DOI preview, exact revoke receipt, no search')
  await page.selectOption('#finder-mode','title')
  await post('#finder-preview',finder+'preview')
  assert.equal(await page.isChecked('#finder-consent'),false)
  await space('#finder-consent')
  const found=await post('#finder-run',finder+'search')
  assert.equal(found.items[1].can_apply,true)
  await reload(finder+'apply',{...latest(finder+'preview'),result_id:found.result_id,
    position:2,doi:found.items[1].doi,reviewed:true})
  assert.deepEqual(await read(),original)
  await findBook()
  // Deterministic persisted transition events exercise the BFCache restore
  // branch without claiming that the browser chose to cache a live page.
  const transition=name=>page.evaluate(t=>window.dispatchEvent(new PageTransitionEvent(t,{persisted:true})),name)
  const before=await file()
  const old=count('revoke')
  await revoked(finder+'revoke',before.result_id,()=>transition('pagehide'))
  await transition('pageshow')
  assert.match(await el('#notice').innerText(),/重新核对/)
  assert.equal(await page.locator('#doi-finder,#book-editor').count(),0)
  assert.equal((await direct(finder+'file-apply',before)).status(),409)
  await transition('pagehide')
  await transition('pageshow')
  assert.equal(count('revoke'),old+1)
  const prior=await file()
  const peer=await page.context().newPage()
  peer.setDefaultTimeout(12000)
  peer.on('pageerror',()=>failures.push('peer page error'))
  await peer.route('**/*',route=>{
    if(new URL(route.request().url()).origin===base)return route.continue()
    failures.push('nonlocal request')
    return route.abort()
  })
  try {
    const leases=count('revoke')
    await peer.goto(base)
    await peer.waitForSelector('#generate')
    await peer.bringToFront()
    await page.bringToFront()
    assert.equal(await page.isChecked('#finder-reviewed-1'),true)
    assert.ok((await page.inputValue('#df-text')).includes(title))
    assert.equal(count('revoke'),leases)
    // A new grant in the second tab supersedes the first. The late revoke
    // from the first must not discard the second tab's replacement.
    const peerKey=s=>peer.locator(s).first().press('Enter')
    await peerKey(act('history'))
    await peerKey(act('open')+'[data-project="'+chosen.id+'"]')
    await peer.waitForSelector(act('siteOpen'))
    await peerKey('nav [data-i="4"]')
    await peerKey(act('library'))
    await peerKey(act('filterLibrary'))
    await peer.fill('#library-filter [name=keyword]',title)
    await peerKey('#library-filter [type=submit]')
    await peer.locator('article.ref').filter({hasText:title}).first().locator(act('doiFind')).press('Enter')
    await peerKey('#finder-to-file')
    await peer.fill('#df-text',await page.inputValue('#df-text'))
    const [newer]=await Promise.all([peer.waitForResponse(r=>r.url()===url+finder+'file-preview'),peerKey('#df-compare')])
    assert.equal(newer.status(),200)
    const current=await newer.json()
    assert.notEqual(current.result_id,prior.result_id)
    await peer.waitForSelector('#df-summary')
    await revoked(finder+'revoke',prior.result_id,()=>enter('#finder-cancel'),409)
    assert.equal(await page.inputValue('#book-editor [name=doi]'),'')
    await peerKey('[data-doi-position="1"] summary')
    await peer.locator('#finder-reviewed-1').press('Space')
    const [taken]=await Promise.all([peer.waitForResponse(r=>r.url()===url+finder+'file-apply'),peerKey(act('doiFileTake'))])
    assert.equal(taken.status(),200)
    assert.equal(taken.request().postDataJSON().result_id,current.result_id)
    await peer.waitForSelector('#book-editor [name=doi]')
    assert.equal(await peer.inputValue('#book-editor [name=doi]'),doi)
    assert.equal(await peer.inputValue('#book-editor [name=pages]'),'17-25')
  }finally{await peer.close()}
  await escape()
  await page.emulateMedia({colorScheme:'dark'})
  await resize(360)
  const again=await file()
  await shot('preview-file-dark')
  assert.notEqual(again.result_id,before.result_id)
  await revoked(finder+'revoke',again.result_id,escape)
  assert.equal((await direct(finder+'file-apply',again)).status(),409)
  assert.equal(count(finder+'search'),1)
  assert.equal(count(finder+'apply'),0)
  assert.equal(count(finder+'file-apply'),0)
  assert.equal(count('/curation/save'),1)
  assert.deepEqual(await read(),original)
  console.log('PASS',type,'synthetic persisted transitions, focus, stale cancel, second tab applies DOI to draft only, no duplicate search')

  assert.deepEqual(failures,[])
}
