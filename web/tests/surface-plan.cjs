// Use the real local planner, query builder and report. No model, network consent or engine.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,work,python,env,reopen})=>{
  const cases=[
    {key:'oxide',name:'二氧化钛锐钛矿表面和水',direction:'比较不同位点的吸附能与表面羟基化',
      en:['TiO2','anatase','water','adsorption'],zh:['二氧化钛','锐钛矿','水','吸附'],substrate:/氧化物/,next:/羟基|解离/},
    {key:'metal',name:'铂 (111) 表面的 CO',direction:'不同吸附位点的吸附能和红外频移',
      en:['Pt(111)','carbon monoxide','adsorption'],zh:['铂(111)','一氧化碳','吸附'],substrate:/金属/,next:/振动|频移/}
  ]
  const ids=['cp2k-pbe-d3','cp2k-pbe','pw-pbe']
  const check='.surface-check',main='.plan-info '+check,search='/literature/preview'
  const press=s=>el(s).press('Enter'),count=s=>page.locator(s).count()
  const seen=s=>page.waitForSelector(s),value=s=>page.inputValue(s)
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const snap=async(s,label)=>{
    await el(s).evaluate(n=>n.scrollIntoView({block:'center'}))
    await shot('surface-'+label)
  }
  const read=async id=>{
    const response=await page.request.get(base+'/api/projects/'+id)
    assert.equal(response.status(),200)
    return response.json()
  }
  const card=async(s,study)=>{
    await seen(s+'[open]')
    assert.deepEqual(await page.locator(s+' dt').allTextContents(),['吸附态','清洁表面','孤立吸附物'])
    assert.deepEqual(await page.locator(s+' dd').allTextContents(),study.references.map(r=>r.detail))
    const content=await page.textContent(s)
    for(const t of [study.substrate,study.comparison,study.limit,...study.follow_up])assert.ok(content.includes(t),t)
    assert.match(study.comparison,/负值/)
    assert.match(study.limit,/自由能/)
  }
  if(reopen){
    await press(act('history'))
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await seen('.route '+check)
    const p=await read(reopen.id)
    assert.equal(p.selected_plan_id,reopen.selected_plan_id)
    assert.deepEqual(p.plans,reopen.plans)
    assert.deepEqual(p.search_history,[])
    await press('.route '+check+' > summary')
    await card('.route '+check,p.plans[0].surface_study)
    await go(1)
    await card(main,p.plans[0].surface_study)
    assert.equal(writes.length,0)
    console.log('PASS',type,'real restart, selected plan and references read back without writes')
    return
  }
  const create=async(name,direction)=>{
    await press(act('textStart'))
    assert.equal(await value('[data-system=name]'),'')
    await page.fill('[data-system=name]',name)
    await page.fill('#direction',direction)
    const p=await post('#generate','/api/projects')
    assert.deepEqual(latest('/api/projects').systems,[{name,role:'primary',format:'description',text:'',charge:null,multiplicity:null,fragments:[]}])
    assert.ok(!p.selected_plan_id&&!p.structures.length&&!p.results.length)
    return p
  }
  const preview=async(data,expected)=>{
    assert.deepEqual(data.terms,expected)
    assert.equal(await value('#terms'),expected.join('\n'))
    assert.doesNotMatch(JSON.stringify(data.queries),/LOCAL-LABEL|wB97|wb97|二氧化钛锐钛矿表面和水|不同位点的吸附能|铂 \(111\) 表面的 CO/)
    await seen('#search-consent')
    assert.ok(!await page.isChecked('#search-consent'))
    assert.ok(await el(act('searchOnce')).isDisabled())
  }
  const report=async(p,key)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(act('export'))])
    const file=path.join(work,type+'-surface-'+key+'.zip')
    await d.saveAs(file)
    await wait()
    const view=JSON.parse(execFileSync(python,['-IB','-c',`import html,json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    assert not any(n.endswith(('.inp','.xyz','.gjf','.com')) for n in z.namelist())
    p=json.loads(z.read('metadata/project.json'))
    for name in ('report.md','report.html'):
        page=html.unescape(z.read(name).decode())
        if name.endswith('.md'): page=page.replace(chr(92)+'-', '-')
        for word in ('吸附态','清洁表面','孤立吸附物','自由能','负值','PBE-D3'):
            assert word in page, (name,word)
    print(json.dumps([p['id'],p['selected_plan_id'],p['plans'][0]['surface_study'],p['structures'],p['results'],p['search_history']]))`,file],{env,encoding:'utf8'}))
    assert.deepEqual(view,[p.id,p.selected_plan_id,p.plans[0].surface_study,[],[],[]])
  }
  let first
  for(const item of cases) {
    const {key,name,direction}=item
    if(first){
      await press(act('new'))
      await resize(320)
      await page.emulateMedia({colorScheme:'dark'})
    }
    const p=await create(name,direction)
    assert.deepEqual(p.plans.map(x=>x.id),ids)
    assert.ok(p.plans.every(x=>!x.ready&&x.blockers.length&&!x.engines.length))
    assert.doesNotMatch(await page.textContent('.plan-info'),/初筛可下载输入|仅生成起始输入/)
    const study=p.plans[0].surface_study
    assert.match(study.substrate,item.substrate)
    assert.match(study.follow_up.join(' '),item.next)
    assert.ok((await page.textContent('.surface-reason')).includes(study.reason))
    await card(main,study)
    for(const text of p.plans[0].blockers) assert.ok((await page.textContent('.plan-info .warning')).includes(text))
    await shot('surface-'+key+'-plans')
    await snap(main,key+'-study')
    await press(main+' summary')
    assert.equal(await count(main+'[open]'),0)
    await press(main+' summary')
    await press(act('compare'))
    await seen('.compare')
    assert.equal(await count('.compare article'),3)
    assert.equal(await count('dialog '+check),1)
    await press('dialog '+check+' summary')
    await card('dialog '+check,study)
    await press('dialog '+check+' summary')
    await shot('surface-'+key+'-compare')
    await press(act('compareFocus')+'[data-i="2"]')
    assert.equal(await page.innerText('.plan-info h2'),p.plans[2].title)
    assert.equal(await count('.plan-info h2:focus'),1)
    assert.ok(await el('.plan-info h2').evaluate(h=>h.getBoundingClientRect().top>=document.querySelector('.mast').getBoundingClientRect().bottom-1))
    assert.ok((await page.textContent('.plan-info')).includes(p.plans[2].rationale))
    await press(act('focus')+'[data-i="0"]')
    assert.equal(await el(act('focus')+'[data-i="0"]').getAttribute('aria-pressed'),'true')
    if(key==='metal'){
      await press(act('questionsOpen'))
      await page.fill('#q-text-0',direction)
      await page.fill('#q-text-1','如何比较清洁表面和吸附态的能量')
      const v=await post(act('questionsPreview'),'/questions/preview')
      await seen('#q-detail '+check)
      await press('#q-detail '+check+' summary')
      await card('#q-detail '+check,v.rows[0].plans[0].surface_study)
      await page.selectOption('#questions-plan','pw-pbe')
      assert.equal(await count('#q-detail '+check+'[open]'),0)
      await close()
    }
    assert.ok(!(await read(p.id)).selected_plan_id)
    const chosen=await post(act('selectPlan'),'/select')
    if(!first) first=chosen
    assert.equal(chosen.selected_plan_id,ids[0])
    assert.ok(!chosen.files.some(f=>f.scope==='plan'))
    assert.equal(await count(act('run')+':enabled,'+act('files')),0)
    assert.match(await page.innerText('.route'),/仅供规划/)
    await press('.route '+check+' summary')
    await card('.route '+check,study)
    await snap('.route '+check,key+'-selected')
    await go(4)
    const data=await post(act('lookup'),search)
    await preview(data,[...item.en,'PBE-D3'])
    if(key==='oxide')assert.doesNotMatch(JSON.stringify(data.queries),/\(101\)/)
    await snap('.request-preview',key+'-english')
    const {guide}=await post(act('guideOpen'),'/literature/guide')
    assert.equal(guide.plan_id,chosen.selected_plan_id)
    assert.deepEqual(guide.focuses.find(f=>f.id==='topic').terms,item.en)
    const zh=guide.focuses.findIndex(f=>f.id==='zh')
    assert.ok(zh>=0)
    assert.deepEqual(guide.focuses[zh].terms,item.zh)
    await press('[data-sg-focus="'+zh+'"]')
    assert.deepEqual(await page.locator('#sg-choice .sg-terms span').allTextContents(),item.zh)
    await press(act('guideReplace'))
    assert.equal(await count('#search-consent'),0)
    const zhData=await post(act('previewQuery'),search)
    await preview(zhData,item.zh)
    assert.notEqual(zhData.preview_id,data.preview_id)
    await snap('.request-preview',key+'-chinese')
    await press(act('undoQuery'))
    assert.equal(await count('#search-consent'),0)
    assert.equal(await value('#terms'),data.terms.join('\n'))
    await close()
    await report(chosen,key)
    console.log('PASS',type,key,'text, blocked input, shared three references, compare, explicit choice, English and Chinese previews, undo and ZIP')
  }
  await resize(1230)
  for(const [name,direction] of [['乙腈分子','分子表面静电势'],['MOF 孔道','孔内吸附'],['水与乙醇','比较不同氢键构型的相互作用能']]){
    await click(act('new'))
    const other=await create(name,direction)
    assert.ok(other.plans.length&&!other.plans.some(x=>x.surface_study))
    assert.equal(await count(check+',.surface-reason'),0)
  }
  await click(act('new'))
  const co=await create('Co on Pt(111) LOCAL-LABEL','Compare adsorption energies of cobalt')
  assert.ok(co.plans[0].surface_study)
  await post(act('selectPlan'),'/select')
  await go(4)
  const cobalt=await post(act('lookup'),search)
  assert.ok(cobalt.terms.includes('Co'))
  assert.doesNotMatch(JSON.stringify(cobalt.queries),/carbon monoxide|LOCAL-LABEL/i)
  await page.check('#search-consent')
  await page.fill('#terms','Pt(111): adsorption')
  assert.equal(await count('#search-consent,'+act('searchOnce')),0)
  const rejected=await post(act('previewQuery'),search,422)
  assert.match(rejected.error,/公开化学术语/)
  assert.equal(await value('#terms'),'Pt(111): adsorption')
  assert.equal(await count('#search-consent,'+act('searchOnce')),0)
  await page.fill('#terms',cobalt.terms.join('\n'))
  const retried=await post(act('previewQuery'),search)
  assert.notEqual(retried.preview_id,cobalt.preview_id)
  await preview(retried,cobalt.terms)
  await close()
  assert.deepEqual((await read(first.id)).plans,first.plans)
  for(const req of writes)assert.match(req.path,/\/(projects|questions\/preview|select|literature\/(preview|guide)|export)$/)
  console.log('PASS',type,'questions, molecular surface, pores and dimer separated, Co kept distinct from CO, HTTP 422 edit and fresh consent, no private term, search, AI or calculation')
  return first
}
