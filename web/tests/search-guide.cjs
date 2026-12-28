// Real service and local planning. The topic sources are isolated substitutes in
// offline_service.py. No external requests, scientific jobs, AI or saved credentials.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const fs=require('node:fs')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,python,env,reopen})=>{
  const q=s=>act('questions'+s),entry=q('Open'),qrow=i=>q('Row')+`[data-i="${i}"]`
  const url='/questions/preview',create='/questions/create',guide='/literature/guide',lookup='/literature/preview',send='/literature'
  const method='pbe0-svp',alternate='hf-sto3g',manual='  water dimer \n\n geometry optimization'
  const words='#terms',control='#search-consent',open=act('guideOpen'),review=act('previewQuery')
  const provider=id=>`[name=provider][value="${id}"]`
  const count=s=>page.locator(s).count()
  const value=(s=words)=>page.inputValue(s)
  const read=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const press=(s,key='Enter')=>el(s).press(key)
  const hide=async()=>{
    await press('dialog '+act('close'),'Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const snap=async(s,name)=>{
    await el(s).evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('guide-'+name)
  }
  const calls=s=>writes.filter(w=>w.path.endsWith(s)).length
  const noTicket=async()=>assert.equal(await count(control+','+act('searchOnce')+',#openalex-key'),0)
  const choose=async(g,id)=>{
    const index=g.focuses.findIndex(f=>f.id===id)
    assert.ok(index>=0,g.plan_id+' '+id)
    const button=`[data-sg-focus="${index}"]`
    assert.equal(await page.innerText(button),g.focuses[index].label)
    const n=writes.length
    await press(button)
    assert.equal(await count('.sg-focus [aria-pressed=true]'),1)
    const f=g.focuses[index]
    assert.deepEqual(await page.locator('#sg-choice .sg-terms span').allTextContents(),f.terms)
    assert.ok((await page.innerText('#sg-choice')).includes(f.reason))
    assert.equal(n,writes.length)
    return f
  }
  const fromRow=async(row,id)=>{
    const g=row.search_guides.find(x=>x.plan_id===id)
    assert.ok(g)
    if(await value('#questions-plan')!==id) await page.selectOption('#questions-plan',id)
    assert.ok(!await el('#q-guide').evaluate(e=>e.open))
    await press('#q-guide>summary')
    assert.equal(await count('.sg-focus [aria-pressed=true]'),0)
    assert.equal(await count(q('ToSearch')),0)
    await press('#q-guide .sg-basis summary')
    for(const group of g.groups) {
      const sel=`[data-sg-group="${group.kind}"]`
      assert.deepEqual(await page.locator(sel+' .sg-terms span').allTextContents(),group.terms)
      assert.ok((await page.innerText(sel)).includes(group.reason))
    }
    await press('#q-guide .sg-basis summary')
    return g
  }
  const current=async p=>{
    const data=await post(open,guide)
    await page.waitForSelector('#search-guide .sg')
    assert.deepEqual(latest(guide),{plan_id:p.selected_plan_id,updated_at:p.updated_at})
    assert.equal(data.project_id,p.id)
    assert.equal(data.guide.plan_id,p.selected_plan_id)
    assert.equal(await count('.sg-focus [aria-pressed=true]'),0)
    await noTicket()
    return data.guide
  }
  const download=async sel=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(sel)])
    await wait()
    return d.path()
  }
  const brief=async view=>{
    const file=await download(q('Download'))
    execFileSync(python,['-B','-c',`import sys,zipfile,json,html
rows=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    doc=json.loads(z.read('plan.json'))
    page=html.unescape(z.read('index.html').decode())
    assert [r['search_guides'] for r in doc['rows']]==rows
    for guides in rows:
        for g in guides:
            for k in ('groups','focuses'):
                for item in g[k]:
                    for t in [*item['terms'],item['reason']]:
                        assert t in page,t
    assert 'preview_id' not in str(doc)+page
`,file],{env,input:JSON.stringify(view.rows.map(row=>row.search_guides))})
  }

  if(reopen) {
    const saved=await read(reopen)
    assert.equal(saved.selected_plan_id,method)
    assert.ok(!Object.hasOwn(saved,'search_draft'))
    assert.deepEqual(saved.search_history,reopen.search_history)
    assert.deepEqual(saved.selected_bibliography_ids,reopen.selected_bibliography_ids)
    await click(act('history'))
    await click(act('open')+'[data-project="'+saved.id+'"]')
    await wait()
    await go(4)
    assert.equal(await count(q('Return')),0)
    assert.equal(calls(guide)+calls(lookup)+calls(send),0)
    await post(act('lookup'),lookup)
    assert.ok(!await page.isChecked(control))
    const verified=await current(saved)
    assert.equal(verified.plan_id,method)
    assert.ok(!JSON.stringify(verified).includes('LOCAL-ONLY'))
    assert.equal(calls(send),0)
    console.log('PASS',type,'restart, saved history and selected bibliography, no transient draft, ticket or parent link')
    return
  }

  const parent=await plan('水二聚体','binding-wb97xd')
  await go(4)
  const initial=await post(act('lookup'),lookup)
  assert.equal(latest(lookup).updated_at,parent.updated_at)
  assert.ok(initial.terms.length)
  await page.uncheck(provider('europe_pmc'))
  await page.check(provider('openalex'))
  await page.fill(words,manual)
  await click(act('issnOpen'))
  await page.check('#openalex-journals-only')
  await page.fill('#journal-issn','1234-5679')
  await page.selectOption('#query-period','custom')
  await page.fill('#date-from','2021-01-01')
  await page.fill('#date-to','2024-09-03')
  await page.fill('#limit','7')
  await page.selectOption('#query-page','3')
  await post(review,lookup)
  await post('#alex-mode',lookup)
  await page.fill('#openalex-key','TEST-OPENALEX-ONLY-0001')
  const oldKey=await el('#openalex-key').elementHandle()
  await page.check(control)
  const before=await value(),g=await current(parent)
  assert.equal(await oldKey.evaluate(el=>el.value),'')
  await oldKey.dispose()
  assert.ok(!JSON.stringify(latest(guide)).includes('TEST-OPENALEX'))
  const focus=await choose(g,'topic')
  await snap('#search-guide','compare')
  assert.equal(await value(),before)
  await press(act('guideAppend'))
  assert.deepEqual((await value()).split('\n'),[...before.split('\n'),...focus.terms.filter(t=>!before.split('\n').includes(t))])
  assert.equal(await value('#query-page'),'1')
  await noTicket()
  const compareScope=async()=>{
    for(const [s,v] of Object.entries({'#limit':'7','#date-from':'2021-01-01','#date-to':'2024-09-03','#journal-issn':'1234-5679'}))
      assert.equal(await value(s),v)
    assert.ok(await page.isChecked('#openalex-journals-only'))
    assert.deepEqual(await page.locator('[name=provider]:checked').evaluateAll(ns=>ns.map(n=>n.value)),['crossref','openalex'])
  }
  await compareScope()
  await press(act('undoQuery'))
  assert.equal(await value(),before)
  assert.equal(await value('#query-page'),'3')
  await compareScope()
  assert.equal(calls(send),0)
  console.log('PASS',type,'local guide, explicit topic, append and undo keep ISSN, sources, page, journal types and dates, no reused key')

  // Mismatched and late replies must never change the query or resurrect consent.
  const real=await current(parent)
  await click(act('guideClose'))
  await page.route('**/literature/guide',route=>route.fulfill({json:{...latest(guide),project_id:'wrong',guide:real}}),{times:1})
  await click(open)
  await page.waitForSelector('#search-guide [role=alert]')
  assert.equal(await count('[data-sg-focus]'),0)
  await click(act('guideClose'))
  let release
  const pause=new Promise(resolve=>release=resolve)
  let seen
  const request=new Promise(resolve=>seen=resolve)
  await page.route('**/literature/guide',async route=>{
    const data=await route.fetch()
    seen()
    await pause
    await route.fulfill({response:data}).catch(()=>{})
  },{times:1})
  await click(open)
  await request
  await press(act('guideClose'))
  assert.equal(await count(open+':focus'),1)
  release()
  await page.fill(words,'water dimer')
  await current(parent)
  await choose(g,'zh')
  await page.fill(words,manual)
  assert.equal(await count('[data-sg-focus]'),0)
  await noTicket()
  await hide()
  console.log('PASS',type,'wrong project, cancellation, delayed reply, edit invalidation and keyboard close')

  await go(1)
  await press(entry)
  await press(q('Sample'))
  await page.fill('#q-text-0','氢键相互作用能 · LOCAL-ONLY-A')
  await page.fill('#q-text-1','振动光谱与红外频率 · LOCAL-ONLY-B')
  let view=await post(q('Preview'),url)
  assert.equal(view.rows.length,2)
  const [energy,spectra]=view.rows
  for(const row of view.rows) {
    assert.deepEqual(row.plans.map(p=>p.id),row.search_guides.map(g=>g.plan_id))
    assert.ok(!JSON.stringify(row.search_guides).includes('LOCAL-ONLY'))
  }
  await brief(view)
  const a=await fromRow(energy,energy.plans[0].id)
  await choose(a,'goal')
  await press(qrow(1))
  const b=await fromRow(spectra,'vibration-wb97xd')
  assert.notEqual(a.guide_id,b.guide_id)
  const vb=await choose(b,'goal')
  assert.ok(vb.terms.includes('ωB97X-D')&&vb.terms.some(t=>/infrared|vibrat/i.test(t)))
  assert.ok(vb.terms.every(t=>!/hydrogen|counterpoise/i.test(t)))
  await press(q('ToSearch'))
  assert.ok(!await count(q('CreateOnly')))
  await press(q('Back'))
  assert.equal(await count(q('ToSearch')),0)
  await press(qrow(0))
  // Transplanting another question's guide digest must not create a child.
  await choose(await fromRow(energy,method),'method')
  await press(q('ToSearch'))
  await page.route('**/questions/create',route=>{
    const request=route.request().postDataJSON()
    request.search_choice.guide_id=b.guide_id
    return route.continue({postData:JSON.stringify(request)})
  },{times:1})
  await post(q('CreateSearch'),create,409)
  assert.equal(await value('#q-text-0'),energy.direction)
  assert.equal(await value('#q-text-1'),spectra.direction)
  assert.equal(await count(q('Return')),0)
  assert.equal(calls(send),0)
  assert.deepEqual(await read(parent),parent)
  const old=view
  view=await post(q('Preview'),url)
  assert.notEqual(view.preview_id,old.preview_id)
  assert.deepEqual(view.rows,old.rows)
  const hf=await fromRow(energy,alternate)
  await choose(hf,'method')
  const pg=await fromRow(energy,method),f=await choose(pg,'method')
  assert.deepEqual(f.terms,['PBE0','def2-SVP'])
  await snap('#q-guide','question')
  await press(q('ToSearch'))
  assert.equal(await count(q('Create')),0)
  assert.match(await page.innerText('#questions-confirm'),/原检索草稿/)
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await snap('.sg-confirm','confirm-dark')
  const n=writes.length
  const [created]=await Promise.all([
    page.waitForResponse(r=>r.url().endsWith(create)),
    el(q('CreateSearch')).evaluate(b=>{b.click();b.click()})
  ])
  assert.equal(created.status(),200)
  const child=await created.json()
  await wait()
  await page.waitForSelector(words)
  assert.equal(writes.length,n+1)
  assert.equal(await count('#terms:focus'),1)
  assert.equal(await value(),f.terms.join('\n'))
  assert.equal(child.selected_plan_id,method)
  assert.equal(child.search_draft.question_id,'q1')
  assert.deepEqual(latest(create),{questions:view.rows.map(r=>r.direction),preview_id:view.preview_id,
    plan_id:method,question_id:'q1',confirmed:true,search_choice:{guide_id:pg.guide_id,focus_id:f.id}})
  assert.ok(!Object.hasOwn(await read(child),'search_draft'))
  assert.deepEqual(await read(parent),parent)
  await noTicket()
  await shot('guide-draft-dark')
  await hide()
  await press(q('Return'))
  await page.waitForSelector(act('confirm'))
  await hide()
  await click(act('lookup'))
  await noTicket()
  assert.equal(writes.length,n+1)
  assert.equal(await value(),f.terms.join('\n'))
  const first=await post(review,lookup)
  assert.equal(latest(lookup).updated_at,child.updated_at)
  assert.deepEqual(first.terms,f.terms)
  assert.ok(!/guide_id|focus_id|LOCAL-ONLY|TEST-OPENALEX|preview_id|question|direction/.test(JSON.stringify(latest(lookup))))
  assert.ok(!await page.isChecked(control))
  assert.equal(calls(send),0)
  console.log('PASS',type,'per-route ZIP, same method across questions, HF to PBE0, child binding, no implicit request or saved draft')

  await page.uncheck(provider('crossref'))
  await page.uncheck(provider('europe_pmc'))
  await page.check(provider('cnjournals'))
  await page.check('#include-partial-dates')
  await click('.catalog summary')
  await page.locator(act('journal')).filter({hasText:'物理学报'}).first().click()
  const journal=(await value()).split('\n').at(-1)
  assert.match(journal,/物理学报/)
  await click('.catalog summary')
  const currentChild=await current(child)
  assert.deepEqual(currentChild,pg)
  const zh=await choose(currentChild,'zh')
  assert.ok(zh.terms.every(s=>/\p{Script=Han}/u.test(s)))
  assert.match(await page.innerText('#sg-choice'),/保留原有目录刊名或刊号/)
  await snap('#sg-choice','terms-dark')
  await press(act('guideReplace'))
  assert.equal(await value(),[journal,...zh.terms].join('\n'))
  assert.ok(await page.isChecked('#include-partial-dates'))
  await noTicket()
  const final=await post(review,lookup)
  assert.deepEqual(final.terms,[journal,...zh.terms])
  assert.deepEqual(final.sources,['cnjournals'])
  assert.equal(calls(send),0)
  assert.equal(final.include_partial_dates,true)
  assert.ok(await el(act('searchOnce')).isDisabled())
  await snap('.request-preview','preview-dark')
  await page.check(control)
  const updated=await post(act('searchOnce'),send)
  assert.equal(calls(send),1)
  assert.equal(latest(send).preview_id,final.preview_id)
  assert.deepEqual(latest(send).terms,[journal,...zh.terms])
  assert.ok(!/updated_at|guide_id|focus_id|LOCAL-ONLY|TEST-OPENALEX|question|direction/.test(JSON.stringify(latest(send))))
  assert.equal(updated.search_history.length,1)
  assert.deepEqual(updated.search_history[0].terms,[journal,...zh.terms])
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  const i=updated.literature.findIndex(r=>r.title.includes('测试样本（非真实论文）'))
  assert.ok(i>=0)
  assert.equal(updated.literature[i].verified,false)
  assert.equal(updated.selected_literature_ids.length,0)
  assert.equal(updated.selected_bibliography_ids.length,0)
  const citation=page.locator('.literature article').filter({hasText:'测试样本（非真实论文）'}).first()
  await citation.locator('[data-book]').check()
  const saved=await post(act('saveLibrary'),'/bibliography')
  assert.deepEqual(saved.selected_bibliography_ids,[updated.literature[i].id])
  for(const ext of ['ris','enw']) {
    const file=await download(act('bibliography')+'[data-ext="'+ext+'"]')
    assert.match(fs.readFileSync(file,'utf8'),/测试样本（非真实论文）/)
  }
  await press(q('Return'))
  await wait()
  await page.waitForSelector('#questions-editor')
  assert.equal(await value('#q-text-0'),energy.direction)
  await hide()
  await go(4)
  await click(act('lookup'))
  assert.equal(await value(),manual)
  await noTicket()
  const restored=await post(review,lookup)
  assert.deepEqual(restored.terms,['water dimer','geometry optimization'])
  await compareScope()
  assert.equal(await value('#query-page'),'3')
  assert.ok(!await page.isChecked(control))
  assert.equal(calls(send),1)
  assert.equal(calls('/run'),0)
  assert.equal(calls('/assistant'),0)
  assert.deepEqual(await read(parent),parent)
  console.log('PASS',type,'320px dark, Chinese focus, domestic partial dates, one approved offline-provider query, ordinary RIS/ENW and original project restored')

  // A second local tab changes the parent plan after preview. Neither the
  // stale guide nor the stale query may be reused in the first tab.
  const other=await page.context().browser().newPage({locale:'zh-CN'}),escaped=[]
  other.setDefaultTimeout(12000)
  await other.route('**/*',r=>{
    if(new URL(r.request().url()).origin===base) return r.continue()
    escaped.push('nonlocal')
    return r.abort()
  })
  try {
    await other.goto(base)
    await other.click(act('history'))
    await other.click(act('open')+'[data-project="'+parent.id+'"]')
    await other.waitForSelector('#app:not([aria-busy])')
    await other.click('nav [data-i="1"]')
    const index=parent.plans.findIndex(p=>p.id===alternate)
    await other.click(act('focus')+`[data-i="${index}"]`)
    await other.click(act('selectPlan'))
    await other.click('.replace-plan summary')
    await other.check('#consent')
    const [res]=await Promise.all([other.waitForResponse(r=>r.url().endsWith('/select')),other.click(act('confirm'))])
    assert.equal(res.status(),200)
    assert.equal((await res.json()).selected_plan_id,alternate)
    assert.deepEqual(escaped,[])
  } finally {await other.close()}
  const unchanged=await value()
  await post(open,guide,409)
  await page.waitForSelector('#search-guide [role=alert]')
  await noTicket()
  await click(act('guideClose'))
  await post(review,lookup,409)
  assert.equal(await value(),unchanged)
  await noTicket()
  assert.equal(calls(send),1)
  assert.equal((await read(parent)).search_history.length,0)
  console.log('PASS',type,'second tab changed plan, original guide and topic preview both refused, unsent text retained')
  return saved
}
