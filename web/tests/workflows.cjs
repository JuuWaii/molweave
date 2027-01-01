// Real workbench requests. A local fake model and synthetic literature providers block internet access.
// MW_WEB_TORSION uses RDKit, plus a real butane scan only with explicit MW_WEB_XTB_PYTHON.
// MW_WEB_G09 uses real RDKit and synthetic, non-executable Gaussian-like logs only.
// MW_WEB_CONFORMER uses real RDKit; set MW_WEB_PYSCF_PYTHON to opt in to butane RKS single points.
// MW_WEB_GEOMETRY and MW_WEB_STUDY_ROUTES use bundled RDKit and internal drawing, without PyMOL or VMD.
// MW_WEB_XTB_PYTHON explicitly opts in to actual tblite and RDKit jobs with built-in examples only.
// MW_WEB_PYSCF_PYTHON opts into water-cluster HF/PBE0 or the lithium suites' 4-atom RKS jobs.
// MW_WEB_PATH_PBE0 uses the explicit PySCF opt-in with either a test-only
// path-minima ZIP or a freshly authorized xTB teaching path.
// MW_WEB_PATH_G09 only reads synthetic log formats, including when a real xTB sender is requested.
// MW_WEB_LI_CP_FULL additionally opts into a longer 24-atom test with MW_WEB_LI_CP.
const assert=require('node:assert/strict')
const {spawn,execFileSync}=require('node:child_process')
const {once}=require('node:events')
const fs=require('node:fs')
const path=require('node:path')
const root=path.resolve(__dirname,'../..')
const local=path.join(root,'.local','web')
const playwright=require(require.resolve('playwright',{paths:[local,__dirname]}))
const python=process.env.MW_WEB_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python')
const output=process.env.MW_WEB_OUTPUT||local
fs.mkdirSync(output,{recursive:true})
const work=fs.mkdtempSync(path.join(output,'flows-'))
console.log('Artifacts',work)
const env={...process.env,PYTHONDONTWRITEBYTECODE:'1',TMPDIR:work,TEMP:work,TMP:work}
for(const k of Object.keys(env)) if(k.startsWith('MOLWEAVE_')) delete env[k]
const pathPbe0Source=env.MW_WEB_PATH_PBE0_SOURCE
delete env.MW_WEB_PATH_PBE0_SOURCE
// Only this test process sees the optional, explicitly chosen original ZIP.
const pathG09Source=env.MW_WEB_PATH_G09_SOURCE
delete env.MW_WEB_PATH_G09_SOURCE
const matchFiles={source:env.MW_WEB_PATH_MATCH_SOURCE,pyscf:env.MW_WEB_PATH_MATCH_PBE0,foreign:env.MW_WEB_PATH_MATCH_OTHER}
for(const key of ['SOURCE','PBE0','OTHER']) delete env['MW_WEB_PATH_MATCH_'+key]
const calculate=Boolean(env.MW_WEB_XTB_PYTHON)
if(calculate) env.MOLWEAVE_XTB_PYTHON=env.MW_WEB_XTB_PYTHON
if(env.MW_WEB_XRD==='1'&&env.MW_WEB_GEMMI_PYTHON) env.MOLWEAVE_GEMMI_PYTHON=env.MW_WEB_GEMMI_PYTHON
if(env.MW_WEB_PYSCF_PYTHON) env.MOLWEAVE_PYSCF_PYTHON=env.MW_WEB_PYSCF_PYTHON
const start=(runtime=env)=>spawn(python,['-c',"import runpy; runpy.run_path('web/tests/offline_service.py',run_name='__main__')",
  '--port','0','--no-browser'],{cwd:root,env:runtime,stdio:['ignore','pipe','inherit']})
const act=name=>`[data-act="${name}"]`

async function check(type,base,boot,reopen) {
  const browser=await playwright[type].launch({env,...(type==='chromium'&&!env.MW_CHROMIUM_BUNDLED?{channel:'chrome'}:{})})
  const pageOptions={locale:'zh-CN',viewport:{width:1380,height:930}}
  // These cases open two tabs on the same service and storage partition.
  const context=env.MW_WEB_BIB_RETURN==='1'||env.MW_WEB_COMPLETE_MODEL==='1'||env.MW_WEB_PREVIEW_LEAVE==='1'||env.MW_WEB_G09_INPUT==='1'||env.MW_WEB_G09_COMBINED==='1'||env.MW_WEB_G09_THERMO==='1'||env.MW_WEB_G09_PAIR==='1'||env.MW_WEB_G09_OPT==='1'||env.MW_WEB_IR_COMPARE==='1'||env.MW_WEB_LAMMPS_MSD==='1'||env.MW_WEB_LAMMPS_DUMP==='1'?await browser.newContext(pageOptions):null
  const page=context?await context.newPage():await browser.newPage(pageOptions)
  page.setDefaultTimeout(12000)
  const failures=[],writes=[]
  page.on('pageerror',e=>failures.push(e.message))
  page.on('request',req=>{
    if(req.method()!=='POST') return
    const uri=new URL(req.url()).pathname,content=req.headers()['content-type']
    const binary=content==='application/zip'||content==='application/octet-stream'&&
      ['/api/li-basis/pair','/api/li-basis/pair-download','/api/report/site/check','/api/path-g09/preview','/api/path-g09/download',
       '/api/path-match/preview','/api/path-match/download'].includes(uri)
    writes.push({path:uri,body:binary?{binary:true}:req.postDataJSON()})
  })
  await page.route('**/*',route=>{
    if(new URL(route.request().url()).origin===base) return route.continue()
    failures.push('nonlocal request')
    return route.abort()
  })
  const el=s=>page.locator(s).first()
  const click=s=>el(s).click()
  const go=i=>click(`nav [data-i="${i}"]`)
  const wait=()=>page.waitForSelector('#app:not([aria-busy])')
  const resize=width=>page.setViewportSize({width,height:width<700?844:930})
  const shot=async name=>{
    await page.waitForTimeout(150)
    const layout=await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('dialog[open],dialog[open] .modal-body')]
      .map(x=>[x.tagName,x.clientWidth,x.scrollWidth]))
    await page.screenshot({path:path.join(work,type+'-'+name+'.png')})
    assert.ok(layout.every(([,w,scroll])=>scroll<=w+1),JSON.stringify(layout))
  }
  const post=async (selector,suffix,code=200)=>{
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST'),click(selector)
    ])
    const body=await response.json()
    assert.equal(response.status(),code,suffix+' '+(body.error||''))
    await wait()
    return body
  }
  const latest=suffix=>writes.filter(x=>x.path.endsWith(suffix)).at(-1)?.body
  async function keyboard(){
    await page.emulateMedia({colorScheme:'dark'})
    const background=()=>page.evaluate(()=>getComputedStyle(document.documentElement).backgroundColor)
    const dark=await background()
    await el('.scene canvas').focus()
    await page.keyboard.press('ArrowRight')
    await page.keyboard.press('+')
    await shot('dark-start')
    await el(act('examples')).press('Enter')
    await page.waitForSelector('dialog[open]')
    await page.keyboard.press(type==='webkit'?'Alt+Tab':'Tab')
    assert.ok(await page.locator('dialog button:focus').count())
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.ok(await page.locator(act('examples')+':focus').count())
    await page.emulateMedia({colorScheme:'light'})
    assert.notEqual(dark,await background())
    console.log('PASS dark and light OS palettes, model shortcuts, modal Tab / Escape and return focus')
  }
  async function plan(name,id) {
    const i=boot.examples.findIndex(e=>e.name.includes(name))
    assert.ok(i>=0)
    await click(act('examples'))
    await click(`${act('example')}[data-i="${i}"]`)
    const p=await post('#generate','/projects')
    const index=p.plans.findIndex(r=>r.id===id&&r.ready)
    assert.ok(index>=0)
    await click(`${act('focus')}[data-i="${index}"]`)
    return post(act('selectPlan'),'/select')
  }
  async function job(p,button,expected='success') {
    assert.ok(calculate||env.MW_WEB_PYSCF_PYTHON||((env.MW_WEB_STUDY_ROUTES==='1'||env.MW_WEB_GEOMETRY==='1'||env.MW_WEB_G09==='1'||env.MW_WEB_TORSION==='1'||env.MW_WEB_CONFORMER==='1')&&p.selected_plan_id==='rdkit-conformers'&&button==='confirm'))
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url()===base+'/api/projects/'+p.id&&r.request().method()==='GET',{timeout:p.selected_plan_id==='li-cp-pbe0-svp'?630000:120000}),
      click(act(button))
    ])
    const recorded=await response.json()
    await wait()
    assert.equal(recorded.selected_plan_id,p.selected_plan_id)
    assert.equal(recorded.results.length,p.results.length+1,JSON.stringify(recorded.warnings))
    assert.equal(recorded.results.at(-1).status,expected,recorded.results.at(-1).summary)
    return recorded
  }
  async function runBatch(p,preview,indices) {
    const request=latest('/xtb/preview')
    assert.deepEqual(preview.indices,indices)
    assert.equal(preview.ready,true)
    assert.ok(await el(act('batchRun')).isDisabled())
    await page.check('#batch-consent')
    const recorded=await job(p,'batchRun')
    assert.deepEqual(latest('/xtb/run'),{...request,consent:true,preview_id:preview.preview_id})
    const result=recorded.results.at(-1)
    assert.equal(result.engine,'xtb-batch')
    assert.equal(result.complete,true)
    assert.equal(result.batch_source,request.source)
    assert.deepEqual(result.frames.map(f=>f.source_index),indices)
    for(const f of result.frames) {
      const min=result.frames[result.lowest_frame-1]
      assert.ok(Math.abs((f.energy_eh-min.energy_eh)*2625.49964-f.relative_kj_mol)<0.0001)
      assert.ok(Number.isFinite(f.max_force_eh_bohr))
    }
    const card=page.locator('.result').first()
    assert.equal(await card.locator('section.comparison-table tbody tr').count(),indices.length)
    assert.equal(await card.locator('.comparison-table .minimum').count(),1)
    assert.match(await el('.results .pane h2').innerText(),/相对能/)
    const figures=card.locator('.batch-figures button')
    assert.ok(await figures.count()>=2)
    await shot('result-'+request.source)
    await figures.last().click()
    assert.doesNotMatch(await el('.results .pane h2').innerText(),/相对能/)
    await figures.first().click()
    console.log('PASS real GFN2-xTB',request.source,result.frames.map(f=>[f.source_index,f.relative_kj_mol]))
    return recorded
  }
  async function explain(p) {
    const result=p.results.at(-1)
    const view=await post(act('interpret'),'/assistant/preview')
    assert.equal(view.mode,'result')
    assert.equal(view.run_id,result.run_id)
    assert.equal(view.local,true)
    const content=JSON.stringify(view.messages)
    assert.ok(!content.includes(result.run_id)&&!content.includes(p.id))
    assert.ok(!content.includes('force_vectors_au')&&!content.includes('s1-conformers.xyz'))
    await page.waitForSelector('.ai-summary')
    assert.ok(await el(act('advise')).isDisabled())
    const visible=await page.innerText('.ai-summary')
    for(const row of (result.frames||[result])) assert.ok(visible.includes(String(row.energy_eh)))
    await el('.ai-summary').scrollIntoViewIfNeeded()
    await shot('summary-'+(result.batch_source||result.engine))
    await page.check('#ai-consent')
    await page.check('#include-system')
    assert.equal(await page.locator('#ai-consent').count(),0)
    await page.uncheck('#include-system')
    const updated=await post(act('previewAi'),'/assistant/preview')
    assert.ok(!await page.isChecked('#ai-consent'))
    await page.check('#ai-consent')
    await post(act('advise'),'/assistant')
    assert.deepEqual(latest('/assistant'),{plan_id:p.selected_plan_id,run_id:result.run_id,
      preview_id:updated.preview_id,include_system:false,consent:true})
    assert.match(await page.innerText('.ai-text'),/本机接口测试/)
    await click(act('forgetAi'))
    console.log('PASS real API result preview and one local simulated AI response',result.engine)
  }
  async function localFilters(){
    const count=writes.length
    const keyword='#library-filter [name=keyword]',han='#library-filter [name=titleHan]'
    const apply=()=>click('#library-filter [type=submit]')
    const open=()=>click(act('filterLibrary'))
    const row=page.locator('article.ref').filter({hasText:'DOI 补录测试样本'})
    await open()
    await page.fill(keyword,'  MW-tEsT  ')
    await page.check(han)
    await page.selectOption('#library-filter [name=language]','unknown')
    await page.selectOption('#library-filter [name=domestic]','unknown')
    await page.check('#library-filter [name=sources][value=crossref]')
    await el(keyword).scrollIntoViewIfNeeded()
    await shot('local-filter')
    await apply()
    assert.equal(await page.locator('article.ref').count(),1)
    const select=el('article.ref [data-book]')
    await select.press('Space')
    assert.ok(await select.isChecked())
    assert.ok(await page.locator('[data-book]:focus').count())
    await page.keyboard.press('Space')
    assert.ok(!await select.isChecked())
    assert.match(await row.innerText(),/全文语种未知 · 归属未知/)
    const title=()=>el('.book-tools small').innerText()
    assert.match(await title(),/关键词「MW-tEsT」 · 题名含汉字 · 全文语种未知/)
    await open()
    assert.equal(await page.inputValue(keyword),'MW-tEsT')
    assert.ok(await page.isChecked(han))
    await page.selectOption('#library-filter [name=language]','zh')
    await apply()
    assert.equal(await page.locator('article.ref').count(),0)
    await open()
    await page.selectOption('#library-filter [name=language]','')
    await page.fill(keyword,'eSt, onL')
    await apply()
    assert.equal(await row.count(),1)
    await open()
    await page.fill(keyword,'补录测')
    await apply()
    assert.equal(await row.count(),1)
    await el('.book-tools').scrollIntoViewIfNeeded()
    await shot('local-filtered')
    await open()
    await click(act('resetLibrary'))
    assert.match(await title(),/全部时间 · 分区不限$/)
    await open()
    assert.equal(await page.inputValue(keyword),'')
    assert.ok(!await page.isChecked(han))
    assert.equal(await page.inputValue('#library-filter [name=language]'),'')
    assert.equal(await page.locator('#library-filter [name=sources]:checked').count(),0)
    await click('dialog '+act('close'))
    assert.equal(writes.length,count)
    console.log('PASS local Han title, separate unknown language and origin, keyword matching, reset and no POST')
  }
  async function literature(){
    await go(4)
    await resize(390)
    await post(act('lookup'),'/literature/preview')
    await page.fill('#terms','氢键')
    await click('.catalog summary')
    await click(act('journal'))
    assert.equal(await page.isChecked('[name=provider][value=cnjournals]'),true)
    assert.ok((await page.inputValue('#terms')).includes(boot.cnjournals[0].name))
    await page.check('[name=provider][value=cn_crossref]')
    await page.check('[name=provider][value=openalex]')
    await shot('journal')
    const q=await post(act('previewQuery'),'/literature/preview')
    assert.equal(q.sources.length,5)
    const cn=q.queries.find(x=>x.source==='cn_crossref')
    assert.equal(new URL(cn.endpoint).hostname,'api.crossref.org')
    assert.ok(cn.issns.includes(boot.cnjournals[0].issn))
    assert.match(await page.innerText('.request-preview'),/api\.crossref\.org/)
    assert.match(await page.innerText('.request-preview'),/api\.openalex\.org/)
    await el('#search-consent').scrollIntoViewIfNeeded()
    await shot('query')
    await page.check('#search-consent')
    const before=await post(act('searchOnce'),'/literature')
    assert.equal(before.search_history.at(-1).providers.length,5)
    await click(act('doiOpen'))
    const bad='https://example.invalid/10.5555/mw-test'
    await page.fill('#doi-input',bad)
    await post(act('previewDoi'),'/literature/doi/preview',422)
    assert.equal(await page.inputValue('#doi-input'),bad)
    assert.equal(await page.locator('#doi-consent').count(),0)
    const raw='https://doi.org/10.5555/MW-Test\ndoi:10.5555/mw-test'
    await page.fill('#doi-input',raw)
    const dedup=await post(act('previewDoi'),'/literature/doi/preview')
    assert.deepEqual(dedup.dois,['10.5555/mw-test'])
    await page.check('#doi-consent')
    await page.fill('#doi-input',raw+'\n10.5555/timeout')
    assert.equal(await page.locator('#doi-consent').count(),0)
    const view=await post(act('previewDoi'),'/literature/doi/preview')
    assert.ok(!await page.isChecked('#doi-consent'))
    assert.match(await page.innerText('#doi-preview'),/GET https:\/\/api\.crossref\.org\/works\/10.5555\/mw-test/)
    await resize(320)
    await shot('doi')
    await page.check('#doi-consent')
    const p=await post(act('submitDoi'),'/literature/doi')
    assert.deepEqual(latest('/literature/doi'),{plan_id:p.selected_plan_id,source:'crossref',dois:view.dois,
      preview_id:view.preview_id,consent:true})
    const entry=p.search_history.at(-1)
    assert.equal(entry.kind,'doi')
    assert.deepEqual(entry.dois,view.dois)
    assert.ok(entry.providers.some(x=>x.status==='timeout'))
    const record=p.literature.find(x=>x.doi==='10.5555/mw-test')
    assert.ok(record&&!record.verified&&!record.eligible?.jcr&&!record.eligible?.cas)
    assert.deepEqual(p.selected_literature_ids,before.selected_literature_ids)
    await click('.search-history summary')
    await click('.search-history '+act('repeatQuery'))
    assert.equal(await page.inputValue('#doi-input'),view.dois.join('\n'))
    assert.equal(await page.locator('#doi-consent').count(),0)
    await click('dialog '+act('close'))
    await localFilters()
    await click('.book-tabs '+act('verified'))
    await page.waitForSelector('[name=scheme]')
    console.log('PASS five simulated literature sources, scoped journal, DOI deduplication, partial timeout, retry and strict isolation')
  }
  async function zip(source){
    await go(4)
    const download=page.waitForEvent('download',{timeout:30000}).catch(()=>null)
    const [r]=await Promise.all([
      page.waitForResponse(r=>r.url().endsWith('/export')&&r.request().method()==='POST'),click(act('export'))
    ])
    if(!r.ok()){
      failures.push('ZIP '+r.status()+' '+(await r.json()).error)
      console.error(failures.at(-1))
      await wait()
      return
    }
    const file=await download
    assert.ok(file,'Missing ZIP download')
    const archive=path.join(work,type+'-'+source+'.zip')
    await file.saveAs(archive)
    const check=source.startsWith('curation-')?`import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    selected=sys.argv[2]=="curation-selected"
    rows=json.loads(z.read("bibliography/records.json"))
    assert len(rows)==(2 if selected else 1)
    corrected=[r for r in rows if r["curation"]["kind"]=="corrected"]
    assert len(corrected)==int(selected)
    if selected:
        assert len(corrected[0]["curation"]["options"])==2
        assert corrected[0]["authors"]==["测试乙","测试甲"]
    for doc in ("report.html","report.md"):
        assert ("模拟逐字段核查记录".encode() in z.read(doc))==selected
    for doc in ("metadata/evidence.json","metadata/project.json","candidates/candidates.json"):
        assert "模拟逐字段核查记录".encode() not in z.read(doc)
`:`import sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    for name in ("input/frames.xyz","records/frames.json","input/snapshot.json","comparison/s1-xtb-batch.csv"):
        assert any(p.endswith("xtb-batch/"+name) for p in z.namelist()), name
    for doc in z.namelist():
        if doc.endswith((".html",".json",".md")):
            assert "本机接口测试".encode() not in z.read(doc)
`
    execFileSync(python,['-c',check,archive,source],{env})
    if(source.startsWith('curation-')) return console.log('PASS ZIP ordinary record selection',source)
    console.log('PASS ZIP contains batch inputs, records and CSV, without mock AI answer')
  }
  try {
    console.log(type,browser.version(),reopen?'restarted without test engines':env.MOLWEAVE_GEMMI_PYTHON?'real local Gemmi path configured':calculate||env.MW_WEB_PYSCF_PYTHON?'real local CPU jobs enabled':'no engine')
    await page.goto(base)
    await page.waitForSelector('#generate')
    await keyboard()
    if(env.MW_WEB_PREVIEW_LEAVE==='1') {
      const result=await require('./preview-leave.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,type,boot,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SITE_GRID_COMPARE==='1') {
      const result=await require('./site-grid-compare.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,type,boot,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SITE_GRID_RUN==='1') {
      const result=await require('./site-grid-run.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,type,boot,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SITE_GRID==='1') {
      const result=await require('./site-grid.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,type,boot,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SITE_METHODS==='1') {
      const result=await require('./site-methods.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,type,boot,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SITE_RECEIVE==='1') {
      const result=await require('./site-receive.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,type,boot,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SITE_ENERGY==='1') {
      const result=await require('./site-energy.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        writes,act,base,type,boot,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_CHEMICAL_HITS==='1') {
      const result=await require('./chemical-hits.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        writes,act,base,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_PATH_CURVATURE==='1') {
      const result=await require('./path-curvature.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_CURVATURE')
      return result
    }
    if(env.MW_WEB_PATH_BUDGET==='1') {
      const result=await require('./path-budget.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_BUDGET')
      return result
    }
    if(env.MW_WEB_PATH_DESCENT==='1') {
      const result=await require('./path-descent.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_DESCENT')
      return result
    }
    if(env.MW_WEB_PATH_REPLAY==='1') {
      const result=await require('./path-replay.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_REPLAY')
      return result
    }
    if(env.MW_WEB_PATH_MINIMA==='1') {
      const result=await require('./path-minima.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_MINIMA')
      return result
    }
    if(env.MW_WEB_END_REPLAY==='1') {
      const result=await require('./end-replay.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_END_REPLAY')
      return result
    }
    if(env.MW_WEB_PATH_EXCHANGE==='1') {
      const result=await require('./path-exchange.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_EXCHANGE')
      return result
    }
    if(env.MW_WEB_PATH_PBE0==='1') {
      const result=await require('./path-pbe0.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base,pathPbe0Source})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_PBE0')
      return result
    }
    if(env.MW_WEB_PATH_G09==='1') {
      const result=await require('./path-g09.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base,pathG09Source})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_G09')
      return result
    }
    if(env.MW_WEB_PATH_MATCH==='1') {
      const result=await require('./path-match.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base,matchFiles})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_MATCH')
      return result
    }
    if(env.MW_WEB_REFERENCE_UPDATES==='1') {
      const result=await require('./reference-updates.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        plan,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_REFERENCE_UPDATES')
      return result
    }
    if(env.MW_WEB_PATH_NEB==='1') {
      const result=await require('./path-neb.cjs')({page,el,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_PATH_NEB')
      return result
    }
    if(env.MW_WEB_PATH_SEED==='1') {
      const result=await require('./path-seed.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_BIB_FILES==='1') {
      const result=await require('./bib-files.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        plan,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_BIB_RETURN==='1') {
      const result=await require('./bib-return.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        plan,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_EUROPE_DOI==='1') {
      const result=await require('./europe-doi.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        plan,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_DOI_FILE==='1') {
      const result=await require('./doi-file.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        plan,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_DOI_FINDER==='1') {
      const result=await require('./doi-finder.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        plan,writes,act,type,work,python,env,reopen,boot,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_BYLINE_REVIEW==='1') {
      const result=await require('./byline-review.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        plan,writes,act,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SURFACE_PLAN==='1') {
      const result=await require('./surface-plan.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        writes,act,base,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_METAL_COMPARE==='1') {
      const result=await require('./metal-compare.cjs')({page,el,go,wait,shot,resize,post,latest,writes,act,
        base,boot,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_METAL_COMPARE')
      return result
    }
    if(env.MW_WEB_METAL_PAIR==='1') {
      const result=await require('./metal-pair.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,
        base,boot,type,env,reopen})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_METAL_PAIR')
      return result
    }
    if(env.MW_WEB_METAL_STATES==='1') {
      const result=await require('./metal-spin.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,
        base,boot,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_METAL_STATES')
      return result
    }
    if(env.MW_WEB_SIBLING_AXIS==='1') {
      const result=await require('./sibling-geometry.cjs')({page,el,click,wait,shot,resize,post,latest,writes,act,
        base,boot,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_SIBLING_AXIS')
      return result
    }
    if(env.MW_WEB_SIBLING_ENERGY==='1') {
      const result=await require('./sibling-energy.cjs')({page,el,click,wait,shot,resize,post,latest,writes,act,
        base,boot,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_SIBLING_ENERGY')
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_FOCUS_SCREEN==='1') {
      const result=await require('./focus-screen.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,
        base,boot,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_COMPLETE_MODEL==='1') {
      const result=await require('./complete-model.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,
        base,boot,type,work,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_FIRST_PROJECT==='1') {
      await require('./first-project.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,boot,type,work,python,env})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_LI_PAIR==='1') {
      await require('./li-pair.cjs')({page,el,click,wait,shot,resize,post,latest,writes,act,base,boot,type,env,work,python})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_LI_RECEIVE==='1') {
      await require('./li-receive.cjs')({page,el,click,wait,shot,resize,post,latest,writes,act,base,boot,type,env,work,python})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_LI_BASIS==='1') {
      const result=await require('./li-basis.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_LI_CP==='1') {
      const result=await require('./li-cp.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_DIFFERENCE==='1') {
      await require('./difference.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_METHOD_READER==='1') {
      const result=await require('./method-reader.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_RANK_PREVIEW==='1') {
      const result=await require('./rank-preview.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_RESEARCH_DOC==='1') {
      const result=await require('./research-doc.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_XRD==='1') {
      const result=await require('./xrd.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_ESP==='1') {
      const result=await require('./esp.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_FRONTIER==='1') {
      const result=await require('./frontier.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_TOOL_FINDER==='1') {
      await require('./finder.cjs')({page,el,click,go,wait,shot,resize,post,plan,job,
        writes,act,base,boot,type,python,env,work,calculate})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_PERIODIC_RDF==='1') {
      await require('./periodic-rdf.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_LAMMPS_MSD==='1') {
      const result=await require('./lammps-msd.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_LAMMPS_DUMP==='1') {
      const result=await require('./lammps-dump.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_RDF_NEIGHBORS==='1') {
      const result=await require('./rdf-neighbors.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_IR_COMPARE==='1') {
      await require('./ir-compare.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,
        writes,act,base,boot,type,python,env,work,calculate})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_MRC_VIEW==='1') {
      await require('./mrc-view.cjs')({page,el,click,go,wait,shot,resize,post,plan,writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_MRC_HANDOFF==='1') {
      await require('./mrc-handoff.cjs')({page,el,click,go,wait,shot,resize,post,plan,writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_REPORT_CHECK==='1') {
      await require('./report-check.cjs')({page,el,click,go,wait,shot,resize,post,writes,act,base,boot,type,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_STUDY_ROUTES==='1') {
      await require('./study-routes.cjs')({page,el,click,go,wait,shot,resize,post,job,
        writes,act,boot,type,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_NEUTRAL_CP==='1') {
      const result=await require('./neutral-cp.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_ASSEMBLY==='1') {
      await require('./assembly.cjs')({page,el,click,go,wait,shot,resize,post,latest,
        writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_PUBCHEM==='1') {
      const result=await require('./pubchem.cjs')({page,el,click,go,shot,resize,post,latest,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_G09_INPUT==='1') {
      const result=await require('./g09-input.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_G09_COMBINED==='1') {
      const result=await require('./g09-combined.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_G09_THERMO==='1') {
      const result=await require('./g09-thermo.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_G09_PAIR==='1') {
      const result=await require('./g09-pair.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_G09_OPT==='1') {
      const result=await require('./g09-opt.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_G09_MODES==='1'||env.MW_WEB_G09_VIBRATIONS==='1') {
      await require('./g09-modes.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_XTB_REFINEMENT==='1') {
      const replay=await require('./xtb-pbe0.cjs')({page,el,go,wait,shot,resize,latest,writes,act,
        base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_XTB_REFINEMENT')
      return replay
    }
    if(env.MW_WEB_XTB_PAIR==='1') {
      const result=await require('./xtb-pair.cjs')({page,el,go,wait,shot,resize,latest,writes,act,
        base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_XTB_PAIR')
      return result
    }
    if(env.MW_WEB_XTB_THERMO==='1') {
      const result=await require('./xtb-thermo.cjs')({page,el,go,wait,shot,resize,latest,writes,act,
        base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_XTB_THERMO')
      return result
    }
    if(env.MW_WEB_INFRARED==='1') {
      const result=await require('./infrared.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,
        writes,act,base,boot,type,python,env,work,reopen,calculate})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_ISOTOPES==='1') {
      const result=await require('./isotopes.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,
        writes,act,base,boot,type,python,env,work,reopen,calculate})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SOLVENTS==='1') {
      const result=await require('./solvents.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,
        writes,act,base,boot,type,python,env,work,reopen,calculate})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_FORCE_VIEW==='1') {
      const result=await require('./force-view.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,
        writes,act,base,boot,type,python,env,work,reopen,calculate})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_PERIODIC_NEIGHBORS==='1') {
      const result=await require('./periodic-neighbors.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,
        writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_FRAME_GEOMETRY==='1'||env.MW_WEB_FRAME_ENERGY==='1') {
      const result=await require('./frame-energy.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,
        calculate,job,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_FRAME_PROJECT==='1') {
      const result=await require('./frame-project.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,boot,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SDF_GROUP==='1') {
      const result=await require('./sdf-group.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,python,env,boot,reopen,calculate})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_MOLFILE==='1') {
      const result=await require('./molfile.cjs')({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,python,env,boot,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_EVIDENCE_MATRIX==='1') {
      await require('./evidence-matrix.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,python,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_MERGED_LIBRARY==='1') {
      const result=await require('./merged-library.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SEARCH_SUMMARY==='1') {
      const result=await require('./search-summary.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SCREENING_DECISIONS==='1') {
      const result=await require('./screening-decisions.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SCREENING_RECEIVE==='1') {
      const result=await require('./screening-receive.cjs')({page,el,click,go,shot,resize,post,latest,plan,writes,act,base,type,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SCREENING_LIBRARY==='1') {
      const result=await require('./screening-library.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_REFERENCE_DAY==='1') {
      const result=await require('./reference-day.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,
        act,base,type,boot,reopen,python,work,env})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_REFERENCE_DAY')
      return result
    }
    if(env.MW_WEB_JOURNAL_RETRY==='1') {
      const result=await require('./journal-retry.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,boot,reopen,python,work,env})
      assert.deepEqual(failures,[])
      if(reopen) console.log('PASS',type,'MW_WEB_JOURNAL_RETRY')
      return result
    }
    if(env.MW_WEB_SEARCH_RETURNS==='1') {
      const result=await require('./search-returns.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SOURCE_RECOVERY==='1') {
      const result=await require('./search-source.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_FAVORITES==='1') {
      const result=await require('./journal-favorites.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,boot,reopen})
      assert.deepEqual(failures,[])
      return result
    }
    if(env.MW_WEB_JOURNALS==='1') {
      const tools={page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,python,work,env,boot}
      const p=reopen||await require('./journals.cjs')(tools)
      const result=await require('./journal-crossref.cjs')(tools,p,Boolean(reopen))
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_G09==='1') {
      const result=await require('./conformer-g09.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_CONFORMER==='1') {
      const result=await require('./conformer-pbe0.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_TORSION==='1') {
      const result=await require('./torsion.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_READING==='1') {
      await require('./reading.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_STORED==='1') {
      const result=await require('./stored.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_CITING==='1') {
      await require('./citing.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_TRACE==='1'||env.MW_WEB_TRACE_REVIEW==='1') {
      const checkTrace=env.MW_WEB_TRACE_REVIEW==='1'?require('./trace-review.cjs'):require('./trace.cjs')
      await checkTrace({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_GEOMETRY==='1') {
      const result=await require('./geometry-view.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,calculate,writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_SEARCH_GUIDE==='1') {
      const result=await require('./search-guide.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,python,env,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_QUESTIONS==='1') {
      await require('./questions.cjs')({job,page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_KPOINTS==='1'||env.MW_WEB_VOLUME==='1') {
      const suite=env.MW_WEB_VOLUME==='1'?require('./volume.cjs'):require('./kpoints.cjs')
      const result=await suite({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_GRID==='1'||env.MW_WEB_GRID_IMPORT==='1') {
      const checkGrid=env.MW_WEB_GRID_IMPORT==='1'?require('./grid-import.cjs'):require('./grid.cjs')
      await checkGrid({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_CHECKLIST==='1') {
      await require('./checklist.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_NEIGHBOR_STRUCTURE==='1') {
      await require('./neighbor-structure.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_NEIGHBORS==='1') {
      await require('./neighbors.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_TERMS==='1') {
      await require('./terms.cjs')({page,el,click,go,shot,resize,post,latest,plan,writes,act,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_LI_COMPARISON==='1') {
      await require('./li-comparison.cjs').exercise({page,el,click,shot,resize,post,latest,plan,writes,act,env,boot,work,python,type,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_LITHIUM==='1') {
      await require('./lithium.cjs')({page,el,click,wait,shot,resize,post,latest,plan,writes,act,env,calculate,job})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_DATES==='1') {
      await require('./domestic-dates.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,type,work,python,env})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_WOS_IMPORT==='1'||env.MW_WEB_JOURNAL==='1'||env.MW_WEB_IMPORT_REVIEW==='1') {
      const suite=env.MW_WEB_WOS_IMPORT==='1'?require('./wos.cjs'):
        env.MW_WEB_IMPORT_REVIEW==='1'?require('./import-review.cjs'):require('./journal.cjs')
      const result=await suite({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,boot,type,work,python,env,base,reopen})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return result
    }
    if(env.MW_WEB_CSL==='1') {
      await require('./csl.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,boot,type,work,python,env})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_TRAJECTORY_BATCH==='1') {
      await require('./trajectory-batch.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,boot,
        type,work,python,env,calculate,job})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_TRAJECTORY==='1') {
      await require('./trajectory.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,boot,type,work,python,env})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_OPENALEX==='1') {
      await require('./openalex.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,work,type,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_ALPB==='1') {
      await require('./alpb.cjs')({page,el,click,go,shot,resize,post,latest,plan,job,calculate,writes,
        act,boot,type,python,work,env,wait})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_DISTANCE==='1') {
      await require('./distance.cjs')({page,el,click,go,shot,resize,post,latest,plan,job,calculate,writes,
        act,boot,type,python,work,env})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_REFINEMENT==='1') {
      await require('./refinement.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,runBatch,calculate,writes,
        act,boot,type,python,work,env,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_FREQUENCIES==='1') {
      await require('./frequencies.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,calculate,writes,
        act,boot,type,python,work,env,base})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    if(env.MW_WEB_ADVANCED==='1') {
      await require('./advanced.cjs')({page,el,click,go,wait,shot,resize,post,latest,plan,job,runBatch,calculate,writes,act,zip})
      assert.deepEqual(failures,[])
      console.log('PASS',type,'no external browser requests or page errors')
      return
    }
    let p=await plan('二甘醇二甲醚与锂离子','xtb-gfn2')
    await click(act('batchOpen'))
    await click(act('batchExample'))
    assert.equal(await page.locator('#frame-tabs button').count(),3)
    await click('#frame-tabs button[data-i="2"]')
    assert.match(await page.innerText('.batch-view .scene-title'),/帧 3/)
    await shot('frames')
    await click(act('undoBatch'))
    assert.equal(await page.inputValue('#batch-value'),'')
    const bad='2\nwrong\nH 0 0 0\nH 0 0 1'
    await page.fill('#batch-value',bad)
    await post(act('batchPreview'),'/xtb/preview',422)
    assert.equal(await page.inputValue('#batch-value'),bad)
    await click(act('batchExample'))
    const view=await post(act('batchPreview'),'/xtb/preview')
    assert.equal(view.frame_count,3)
    assert.equal(view.atom_count,24)
    assert.equal(view.charge,1)
    await page.waitForSelector('.batch-confirm')
    await shot('preview')
    await resize(390)
    await el('#batch-preview').scrollIntoViewIfNeeded()
    await shot('mobile')
    assert.equal(view.ready,calculate)
    assert.ok(!latest('/xtb/run'))
    if(!calculate){
      assert.equal(await page.locator('#batch-consent').count(),0)
      assert.equal(await page.locator(act('batchRun')).count(),0)
      await click('dialog '+act('close'))
      console.log('PASS standalone batch preview, no configured engine and no run control')
    } else {
      await page.check('#batch-consent')
      const raw=await page.inputValue('#batch-value')
      await page.fill('#batch-value',raw+'\n')
      assert.equal(await page.locator('#batch-consent').count(),0)
      await click('dialog '+act('close'))
      await click(act('batchOpen'))
      assert.equal(await page.inputValue('#batch-value'),raw+'\n')
      const [file]=await Promise.all([page.waitForEvent('filechooser'),click(act('batchFile'))])
      await file.setFiles({name:'glyme.xyz',mimeType:'text/plain',buffer:Buffer.from(raw)})
      await page.waitForSelector(act('undoBatch'))
      assert.equal(await page.inputValue('#batch-value'),raw)
      await resize(1380)
      p=await runBatch(p,await post(act('batchPreview'),'/xtb/preview'),[1,2,3])
      await explain(p)
      await zip('xyz')
      await go(2)
      await click('[data-engine=xtb]')
      await page.check('#consent')
      p=await job(p,'confirm')
      assert.equal(p.results.at(-1).engine,'xtb')
      await explain(p)
    }
    await literature()
    if(calculate) {
      await resize(1024)
      await click(act('new'))
      const butane=await plan('丁烷','rdkit-conformers')
      await click('[data-engine=rdkit]')
      await page.check('#consent')
      const conformers=await job(butane,'confirm')
      const previous=conformers.results.at(-1)
      assert.equal(previous.engine,'rdkit')
      assert.equal(await page.locator(act('interpret')).count(),0)
      await resize(390)
      await click(act('batchOpen'))
      await page.waitForSelector('.batch-view .scene:not(.empty)')
      assert.ok(await page.locator('#frame-tabs button').count()>=2)
      const automatic=await post(act('batchPreview'),'/xtb/preview')
      assert.ok(!Object.hasOwn(latest('/xtb/preview'),'indices'))
      assert.equal(automatic.indices[0],1)
      await page.fill('#batch-value','2, 2')
      const count=writes.length
      await click(act('batchPreview'))
      await page.waitForSelector('.modal-notice.error')
      assert.equal(writes.length,count)
      await page.fill('#batch-value','2，1')
      const preview=await post(act('batchPreview'),'/xtb/preview')
      assert.deepEqual(latest('/xtb/preview'),{plan_id:'rdkit-conformers',source:'rdkit',
        source_run_id:previous.run_id,indices:[2,1]})
      await shot('representatives')
      const second=await runBatch(conformers,preview,[2,1])
      assert.deepEqual(second.results[0],previous)
      assert.equal(second.results.at(-1).source_run_id,previous.run_id)
      await el('.comparison-table').scrollIntoViewIfNeeded()
      await shot('comparison')
      await explain(second)
      await zip('rdkit')
      await go(3)
      await click(act('relaxOpen'))
      await page.selectOption('#relax-frame','1')
      const rep=await post(act('relaxPreview'),'/xtb/relax/preview')
      assert.equal(rep.source_index,2)
      assert.equal(rep.frame_index,1)
      assert.equal(rep.sha256,second.results.at(-1).frames[0].frame_sha256)
      await page.check('#relax-consent')
      const follow=await job(second,'relaxRun')
      const relaxed=follow.results.at(-1)
      assert.equal(relaxed.source_index,2)
      assert.equal(relaxed.frame_index,1)
      assert.deepEqual(follow.results[0],previous)
      assert.equal(await page.locator(act('relaxUse')).count(),1)
      console.log('PASS real RDKit representative 2 in batch slot 1, GFN2-xTB relaxation',relaxed.steps,relaxed.max_force_eh_bohr)
    }
    if(env.MW_WEB_PYSCF_PYTHON) {
      await resize(1024)
      await click(act('new'))
      const water=await plan('水二聚体','hf-sto3g')
      await click('[data-engine=pyscf]')
      await page.check('#consent')
      const hf=await job(water,'confirm')
      assert.equal(hf.results.at(-1).engine,'pyscf')
      console.log('PASS real PySCF HF / STO-3G',hf.results.at(-1).energy_eh)
      await explain(hf)
    }
    assert.deepEqual(failures,[])
    console.log('PASS',type,'no external browser requests or page errors')
  } catch(e) {
    await page.screenshot({path:path.join(work,type+'-failure.png')}).catch(()=>{})
    console.error('Page errors',failures,'last writes',writes.slice(-3).map(w=>w.path))
    console.error(await page.locator('#notice,.modal-notice').allInnerTexts())
    throw e
  } finally {await browser.close()}
}
async function main(){
  const types=process.argv.slice(2)
  for(const type of types.length?types:['chromium']){
    // Give each suite a separate project store and server, including its ordinary request limits.
    assert.ok(['chromium','webkit','firefox'].includes(type))
    env.MOLWEAVE_HOME=path.join(work,type+'-projects')
    // Older offline pairs compare complete responses, even across a server restart.
    // Use one independently checked process-local day for those fixtures. Keep
    // the two engine workflows on the live clock and exercise changes separately.
    const live=['MW_WEB_REFINEMENT','MW_WEB_FREQUENCIES','MW_WEB_REFERENCE_DAY','MW_WEB_CSL']
    // Keep the bundled strict sample inside its documented window, including on restart.
    const scenarioDay=env.MW_WEB_BIB_RETURN==='1'?'2026-12-21':live.some(key=>env[key]==='1')?null:require('./project-comparison.cjs').localDay()
    if(env.MW_WEB_XTB_REFINEMENT==='1') require('./xtb-pbe0.cjs').seed(python,env)
    if(env.MW_WEB_XTB_PAIR==='1') require('./xtb-pair.cjs').seed(python,env,scenarioDay)
    if(env.MW_WEB_XTB_THERMO==='1') require('./xtb-thermo.cjs').seed(python,env,scenarioDay)
    if(env.MW_WEB_SIBLING_AXIS==='1') require('./sibling-geometry.cjs').seed(python,env)
    if(env.MW_WEB_SIBLING_ENERGY==='1') require('./sibling-energy.cjs').seed(python,env)
    if(env.MW_WEB_LI_COMPARISON==='1'&&env.MW_WEB_LI_QA) require('./li-comparison.cjs').seed(env)
    async function run(reopen) {
      const runtime={...env}
      delete runtime.MW_FIXTURE_REFERENCE_DAY
      if(scenarioDay) runtime.MW_FIXTURE_REFERENCE_DAY=scenarioDay
      if(reopen&&env.MW_WEB_PATH_SEED==='1') require('./path-seed.cjs').seed(python,env)
      if(env.MW_WEB_REFERENCE_DAY==='1') require('./reference-day.cjs').seed(env,reopen)
      delete runtime.MW_FIXTURE_XTB_PBE0
      if(env.MW_WEB_PATH_SEED==='1'||env.MW_WEB_XTB_REFINEMENT==='1'||env.MW_WEB_XTB_PAIR==='1'||env.MW_WEB_XTB_THERMO==='1') {
        delete runtime.MOLWEAVE_XTB_PYTHON
        delete runtime.MOLWEAVE_PYSCF_PYTHON
      }
      if(!reopen&&env.MW_WEB_XTB_REFINEMENT==='1') runtime.MW_FIXTURE_XTB_PBE0='1'
      delete runtime.MW_WEB_METAL_FAKE
      if(env.MW_WEB_METAL_COMPARE==='1') {
        delete runtime.MOLWEAVE_PYSCF_PYTHON
        if(!reopen) runtime.MW_WEB_METAL_FAKE='1'
      }
      if(env.MW_WEB_METAL_PAIR==='1'&&!reopen&&!env.MW_WEB_PYSCF_PYTHON) runtime.MW_WEB_METAL_FAKE='1'
      if(reopen) {
        if(env.MW_WEB_PATH_CURVATURE==='1'||env.MW_WEB_PATH_BUDGET==='1'||env.MW_WEB_PATH_DESCENT==='1'||env.MW_WEB_PATH_REPLAY==='1'||env.MW_WEB_PATH_MINIMA==='1'||env.MW_WEB_END_REPLAY==='1'||env.MW_WEB_PATH_EXCHANGE==='1'||env.MW_WEB_PATH_PBE0==='1'||env.MW_WEB_PATH_G09==='1'||env.MW_WEB_PATH_MATCH==='1'||env.MW_WEB_PATH_NEB==='1') delete runtime.MOLWEAVE_XTB_PYTHON
        if(env.MW_WEB_SCREENING_RECEIVE==='1'||env.MW_WEB_SITE_RECEIVE==='1'||env.MW_WEB_SITE_METHODS==='1'||env.MW_WEB_PATH_REPLAY==='1'||env.MW_WEB_END_REPLAY==='1'||env.MW_WEB_PATH_EXCHANGE==='1'||env.MW_WEB_PATH_PBE0==='1'||env.MW_WEB_PATH_G09==='1'||env.MW_WEB_PATH_MATCH==='1') runtime.MOLWEAVE_HOME=path.join(work,type+'-receiver')
        delete runtime.MOLWEAVE_GEMMI_PYTHON
        delete runtime.MOLWEAVE_PYSCF_PYTHON
        delete runtime.MW_WEB_SITE_GRID_COMPARE
        delete runtime.MW_WEB_SITE_GRID_RUN
        delete runtime.MW_WEB_SITE_GRID
        delete runtime.MW_WEB_SITE_METHODS
        delete runtime.MW_WEB_SITE_RECEIVE
        delete runtime.MW_WEB_SITE_ENERGY
        delete runtime.MW_WEB_KPOINTS
        delete runtime.MW_WEB_VOLUME
        if(env.MW_WEB_INFRARED==='1'||env.MW_WEB_ISOTOPES==='1'||env.MW_WEB_SOLVENTS==='1'||env.MW_WEB_FORCE_VIEW==='1'||env.MW_WEB_FRAME_GEOMETRY==='1'||env.MW_WEB_FRAME_ENERGY==='1'||env.MW_WEB_GEOMETRY==='1'||env.MW_WEB_TORSION==='1') delete runtime.MOLWEAVE_XTB_PYTHON
      }
      const server=start(runtime)
      try {
        const [chunk]=await Promise.race([once(server.stdout,'data'),once(server,'exit').then(()=>{throw Error('Server exited')})])
        const base=String(chunk).match(/http:\/\/127\.0\.0\.1:\d+/)?.[0]
        assert.ok(base)
        const boot=await (await fetch(base+'/api/bootstrap')).json()
        assert.ok(boot.xtb_batch_example)
        if(scenarioDay) {
          const result=await fetch(base+'/api/reference-day')
          assert.equal(result.status,200)
          assert.equal((await result.json()).as_of,scenarioDay)
        }
        return await check(type,base,boot,reopen)
      } finally {
        if(server.exitCode===null&&server.pid){server.kill('SIGTERM');await once(server,'exit')}
      }
    }
    const replay=await run()
    if((env.MW_WEB_PATH_CURVATURE==='1'||env.MW_WEB_PATH_BUDGET==='1'||env.MW_WEB_PATH_DESCENT==='1'||env.MW_WEB_PATH_REPLAY==='1'||env.MW_WEB_PATH_MINIMA==='1'||env.MW_WEB_END_REPLAY==='1'||env.MW_WEB_PATH_EXCHANGE==='1'||env.MW_WEB_PATH_PBE0==='1'||env.MW_WEB_PATH_G09==='1'||env.MW_WEB_PATH_MATCH==='1'||env.MW_WEB_REFERENCE_UPDATES==='1'||env.MW_WEB_PATH_NEB==='1'||env.MW_WEB_PATH_SEED==='1'||env.MW_WEB_XTB_REFINEMENT==='1'||env.MW_WEB_XTB_PAIR==='1'||env.MW_WEB_XTB_THERMO==='1'||env.MW_WEB_REFERENCE_DAY==='1'||env.MW_WEB_JOURNAL_RETRY==='1'||env.MW_WEB_METAL_COMPARE==='1'||env.MW_WEB_METAL_PAIR==='1'||env.MW_WEB_METAL_STATES==='1'||env.MW_WEB_SIBLING_AXIS==='1'||env.MW_WEB_SIBLING_ENERGY==='1'||env.MW_WEB_FOCUS_SCREEN==='1'||env.MW_WEB_COMPLETE_MODEL==='1'||env.MW_WEB_SITE_GRID_COMPARE==='1'||env.MW_WEB_SITE_GRID_RUN==='1'||env.MW_WEB_SITE_GRID==='1'||env.MW_WEB_SITE_METHODS==='1'||env.MW_WEB_SITE_RECEIVE==='1'||env.MW_WEB_SITE_ENERGY==='1'||env.MW_WEB_CHEMICAL_HITS==='1'||env.MW_WEB_BIB_FILES==='1'||env.MW_WEB_BIB_RETURN==='1'||env.MW_WEB_EUROPE_DOI==='1'||env.MW_WEB_DOI_FILE==='1'||env.MW_WEB_DOI_FINDER==='1'||env.MW_WEB_BYLINE_REVIEW==='1'||env.MW_WEB_SURFACE_PLAN==='1'||env.MW_WEB_NEUTRAL_CP==='1'||env.MW_WEB_PUBCHEM==='1'||env.MW_WEB_G09_INPUT==='1'||env.MW_WEB_G09_COMBINED==='1'||env.MW_WEB_G09_THERMO==='1'||env.MW_WEB_G09_PAIR==='1'||env.MW_WEB_G09_OPT==='1'||env.MW_WEB_RDF_NEIGHBORS==='1'||env.MW_WEB_LAMMPS_MSD==='1'||env.MW_WEB_LAMMPS_DUMP==='1'||env.MW_WEB_INFRARED==='1'||env.MW_WEB_METHOD_READER==='1'||env.MW_WEB_XRD==='1'||env.MW_WEB_ESP==='1'||env.MW_WEB_RANK_PREVIEW==='1'||env.MW_WEB_RESEARCH_DOC==='1'||env.MW_WEB_FRONTIER==='1'||env.MW_WEB_ISOTOPES==='1'||env.MW_WEB_SOLVENTS==='1'||env.MW_WEB_MERGED_LIBRARY==='1'||env.MW_WEB_SEARCH_SUMMARY==='1'||env.MW_WEB_SCREENING_DECISIONS==='1'||env.MW_WEB_SCREENING_LIBRARY==='1'||env.MW_WEB_SCREENING_RECEIVE==='1'||env.MW_WEB_SEARCH_RETURNS==='1'||env.MW_WEB_SEARCH_GUIDE==='1'||env.MW_WEB_FORCE_VIEW==='1'||env.MW_WEB_PERIODIC_NEIGHBORS==='1'||env.MW_WEB_SOURCE_RECOVERY==='1'||env.MW_WEB_FRAME_GEOMETRY==='1'||env.MW_WEB_FRAME_ENERGY==='1'||env.MW_WEB_FRAME_PROJECT==='1'||env.MW_WEB_SDF_GROUP==='1'||env.MW_WEB_MOLFILE==='1'||env.MW_WEB_JOURNALS==='1'||env.MW_WEB_FAVORITES==='1'||env.MW_WEB_G09==='1'||env.MW_WEB_TORSION==='1'||env.MW_WEB_CONFORMER==='1'||env.MW_WEB_LI_BASIS==='1'||env.MW_WEB_LI_CP==='1'||env.MW_WEB_WOS_IMPORT==='1'||env.MW_WEB_JOURNAL==='1'||env.MW_WEB_IMPORT_REVIEW==='1'||env.MW_WEB_KPOINTS==='1'||env.MW_WEB_VOLUME==='1'||env.MW_WEB_GEOMETRY==='1'||env.MW_WEB_STORED==='1')&&replay) {
      const received=await run(replay)
      if((env.MW_WEB_KPOINTS==='1'||env.MW_WEB_VOLUME==='1')&&received?.foreign) await run(received)
    }
  }
}
main().catch(e=>{console.error(e);process.exitCode=1})
