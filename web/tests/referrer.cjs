// Regression for WebKit POST Origin: null under a document-wide no-referrer policy.
// Run with node web/tests/referrer.cjs [webkit firefox chromium]. Defaults to WebKit.
// Real loopback requests only. No route interception or request header overrides in the UI.
const assert=require('node:assert/strict')
const {spawn}=require('node:child_process')
const {once}=require('node:events')
const fs=require('node:fs')
const path=require('node:path')
const root=path.resolve(__dirname,'../..')
const local=path.join(root,'.local','web')
const playwright=require(require.resolve('playwright',{paths:[local,__dirname]}))
const python=process.env.MW_WEB_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python')
fs.mkdirSync(local,{recursive:true})
const work=fs.mkdtempSync(path.join(local,'referrer-'))
const env={...process.env,MOLWEAVE_HOME:path.join(work,'projects'),PYTHONDONTWRITEBYTECODE:'1',TMPDIR:work,TEMP:work,TMP:work}
for(const k of Object.keys(env)) if(k.startsWith('MOLWEAVE_')&&k!=='MOLWEAVE_HOME') delete env[k]
const fixture=env.MW_WEB_FIXTURE==='1'
const mode=fixture?['-c',"import runpy; runpy.run_path('web/tests/offline_service.py',run_name='__main__')"]:['-m','molweave']
const server=spawn(python,[...mode,'--port','0','--no-browser'],{cwd:root,env,stdio:['ignore','pipe','inherit']})

async function check(browserType,base){
  const browser=await playwright[browserType].launch({
    env,timeout:15000,...(browserType==='chromium'&&!process.env.MW_CHROMIUM_BUNDLED?{channel:'chrome'}:{})
  })
  try {
    console.log(browserType,browser.version())
    const page=await browser.newPage({locale:'zh-CN'})
    page.setDefaultTimeout(15000)
    const otherOrigins=[]
    page.on('request',r=>{if(new URL(r.url()).origin!==base) otherOrigins.push(r.url())})
    const initial=await page.goto(base)
    assert.equal(await initial.headerValue('referrer-policy'),'no-referrer')
    await page.waitForSelector('#generate')
    assert.equal(await page.locator('meta[name=referrer]').getAttribute('content'),'no-referrer')
    // An intentionally incomplete payload exercises the original browser behavior without writing a project.
    const baseline=await page.evaluate(async()=>{
      const {token}=await (await fetch('/api/bootstrap')).json()
      const response=await fetch('/api/projects',{method:'POST',body:'{}',mode:'same-origin',redirect:'error',
        headers:{'Content-Type':'application/json','X-MolWeave-Token':token}})
      return response.status
    })
    console.log('Document policy alone, invalid POST status',baseline)
    async function post(selector,suffix){
      const [r]=await Promise.all([
        page.waitForResponse(x=>x.request().method()==='POST'&&x.url().endsWith(suffix)),
        page.locator(selector).first().click()
      ])
      const h=await r.request().allHeaders()
      console.log(suffix,r.status(),{origin:h.origin,site:h['sec-fetch-site'],referer:h.referer,token:Boolean(h['x-molweave-token'])})
      assert.equal(r.status(),200)
      assert.equal(h.origin,base)
      assert.ok(h['x-molweave-token'])
      if(h.referer) assert.equal(new URL(h.referer).origin,base)
      await page.waitForSelector('#app:not([aria-busy])')
      return r.json()
    }
    await post('#generate','/projects')
    await post('[data-act=selectPlan]','/select')
    await page.click('nav [data-i="4"]')
    await page.waitForSelector('.literature')
    for(const a of await page.locator('.citation-links a').all()){
      assert.equal(await a.getAttribute('referrerpolicy'),'no-referrer')
      assert.equal(await a.getAttribute('rel'),'noopener noreferrer')
    }
    await page.setViewportSize({width:390,height:844})
    const assistant=await post('[data-act=assistant]','/assistant/preview')
    await page.waitForSelector('#single-key')
    if(fixture){
      assert.equal(assistant.provider,'custom')
      assert.equal(assistant.local,true)
      assert.ok(!(await page.innerText('label:has(#single-key)')).includes('DeepSeek'))
      await page.check('#ai-consent')
      await post('[data-act=advise]','/assistant')
      assert.match(await page.innerText('.ai-text'),/本机接口测试/)
      await page.click('[data-act=forgetAi]')
    } else {
      assert.equal(assistant.provider,'deepseek')
      await page.click('dialog [data-act=close]')
    }
    await post('[data-act=lookup]','/literature/preview')
    await page.check('[name=provider][value=cnjournals]')
    await page.check('[name=provider][value=openalex]')
    const preview=await post('[data-act=previewQuery]','/literature/preview')
    assert.equal(preview.queries.length,4)
    await page.screenshot({path:path.join(work,browserType+'-preview.png')})
    if(fixture) {
      await page.check('#search-consent')
      const p=await post('[data-act=searchOnce]','/literature')
      assert.equal(p.search_history.at(-1).providers.length,4)
      assert.equal(p.search_history.at(-1).providers[0].status,'timeout')
      assert.ok(p.literature.some(r=>r.title.includes('非真实论文')&&!r.verified))
      await page.screenshot({path:path.join(work,browserType+'-results.png')})
      console.log('PASS local model roundtrip and four simulated data sources through the real API')
    } else await page.click('dialog [data-act=close]')
    await page.click('.book-tabs [data-act=verified]')
    await page.click('input[name=scheme][value=cas]')
    await post('[data-act=saveRefs]','/references')
    assert.deepEqual(otherOrigins,[])
    console.log('PASS',browserType,'project, plan, saved filter, no external requests')
  } finally {await browser.close()}
}

async function main(){
  const [chunk]=await Promise.race([once(server.stdout,'data'),once(server,'exit').then(()=>{throw Error('Server exited')})])
  const base=String(chunk).match(/http:\/\/127\.0\.0\.1:\d+/)?.[0]
  assert.ok(base)
  const {token}=await (await fetch(base+'/api/bootstrap')).json()
  for(const [origin,key] of [['null',token],['https://example.invalid',token],[base,'invalid']]){
    const r=await fetch(base+'/api/projects',{method:'POST',body:'{}',headers:{
      Origin:origin,'X-MolWeave-Token':key,'Content-Type':'application/json'
    }})
    assert.equal(r.status,403)
  }
  console.log('PASS null, foreign origin and invalid token still rejected')
  const browsers=process.argv.slice(2)
  for(const name of browsers.length?browsers:['webkit']) await check(name,base)
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{
  if(server.exitCode===null&&server.pid){server.kill('SIGTERM');await once(server,'exit')}
})
