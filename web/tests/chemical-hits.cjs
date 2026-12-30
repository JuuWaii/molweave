// Two identical synthetic pages, different query labels. Only the upstream
// data are fixtures. Matching, local HTTP, storage and exports use the service.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const fs=require('node:fs')
const path=require('node:path')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,work,python,env,reopen})=>{
  const q='/literature/preview',search='/literature',returns=search+'/returns',read='/reading'
  const a=['Pt(111)','CO','adsorption','surface chemistry'],b=[a[0],'Co',...a.slice(2)]
  const single=act('returnsOpen'),pair=act('returnsCompare'),reset=act('returnsReset')
  const consent='#search-consent',df='#sr-find',term=i=>act('returnsHit')+`[data-i="${i}"]`
  const kind=k=>act('returnsHit')+`[data-kind="${k}"]`
  const press=(s,key='Enter')=>el(s).press(key)
  const count=s=>page.locator(s).count(),shown=s=>page.waitForSelector(s)
  const text=s=>el(s).innerText()
  const nsearch=()=>writes.filter(w=>w.path.endsWith(search)).length
  const get=async id=>(await page.request.get(base+'/api/projects/'+id)).json()
  const prefix='10.5555/mw-chemical-'
  const snap=async(s,key)=>{
    await el(s).evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('chemical-'+key)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  async function inspect(button,project,indices) {
    const v=await post(button,returns)
    await shown('#sr-rows .sr-item')
    const ids=indices.map(i=>project.search_history[i].return_id)
    assert.deepEqual(latest(returns),{plan_id:project.selected_plan_id,updated_at:project.updated_at,return_ids:ids})
    assert.deepEqual(v.return_ids,ids)
    assert.equal(v.rows.length,10)
    assert.doesNotMatch(JSON.stringify(v),/OMITTED-ABSTRACT-SENTINEL/)
    assert.equal(await count('#sr-words [aria-pressed=true]'),0)
    return v
  }
  const bySource=(data,side,source)=>{
    const all=data.rows.flatMap(r=>r[side]).filter(o=>o.source===source)
    return all.sort((i,j)=>i.position-j.position)
  }
  function verify(data,side,gas){
    const rows=bySource(data,side,'crossref'),pmc=bySource(data,side,'europe_pmc')
    const found=t=>rows.filter(o=>o.hits.includes(t)).map(o=>o.position)
    assert.deepEqual(rows.map(o=>o.position),[1,2,3,4,5,6,7,8])
    assert.deepEqual(found('CO'),gas?[1,7]:[])
    assert.deepEqual(found('Co'),gas?[]:[2])
    assert.deepEqual(found('Pt(111)'),[1,2,7])
    assert.ok(rows.every(o=>o.abstract_hits===null))
    assert.ok(rows[7].partial_title_hits.includes('surface'))
    assert.deepEqual(pmc.map(o=>o.position),[1,2,3])
    assert.deepEqual(pmc.map(o=>o.abstract_hits),gas?[[],['CO'],[]]:[[],[],['Co']])
    assert.deepEqual(pmc[0].hits,gas?['CO']:[])
    const variant=data.rows.find(r=>r.doi===prefix+'3')[side]
    assert.equal(variant.length,2)
    assert.notEqual(variant[0].title,variant[1].title)
  }
  async function send(terms) {
    const calls=nsearch()
    await page.fill('#terms',terms.join('\n'))
    const v=await post(act('previewQuery'),q)
    assert.deepEqual(v.terms,terms)
    assert.equal(await page.inputValue('#terms'),terms.join('\n'))
    assert.deepEqual([...v.sources].sort(),['crossref','europe_pmc'])
    assert.doesNotMatch(JSON.stringify(v.queries),/LOCAL-ONLY|OMITTED-ABSTRACT-SENTINEL|carbon monoxide|cobalt/i)
    assert.match(await text('dialog'),/carbon monoxide/i)
    assert.match(await text('dialog'),/cobalt/i)
    assert.equal(nsearch(),calls)
    assert.ok(!await page.isChecked(consent))
    assert.ok(await el(act('searchOnce')).isDisabled())
    await press(consent,'Space')
    const p=await post(act('searchOnce'),search)
    assert.equal(nsearch(),calls+1)
    assert.equal(latest(search).preview_id,v.preview_id)
    assert.equal(p.search_history.at(-1).return_occurrences,11)
    assert.deepEqual(p.search_history.at(-1).terms,terms)
    assert.doesNotMatch(JSON.stringify(p),/OMITTED-ABSTRACT-SENTINEL/)
    return p
  }
  async function download(button,ext){
    const [item]=await Promise.all([page.waitForEvent('download'),press(button)])
    const file=path.join(work,type+'-chemical'+(reopen?'-reopened':'')+'.'+ext)
    await item.saveAs(file)
    await wait()
    return file
  }
  if(reopen){
    await press(act('history'))
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await wait()
    await go(4)
    const before=await get(reopen.id)
    const data=await inspect(pair,before,[0,1])
    assert.deepEqual(data.rows,reopen.rows)
    verify(data,'a',true)
    verify(data,'b',false)
    await close()
    const file=await download(act('bibliography')+'[data-ext=enw]','enw')
    assert.ok(fs.readFileSync(file).equals(fs.readFileSync(path.join(work,type+'-chemical.enw'))))
    assert.equal(nsearch(),0)
    assert.deepEqual(before,await get(reopen.id))
    console.log('PASS',type,'restart preserves original locations, term attribution, selected references and ordinary ENW bytes')
    return
  }

  await press(act('textStart'))
  await page.fill('[data-system=name]','铂 (111) 表面的 CO LOCAL-ONLY')
  await page.fill('#direction','不同吸附位点的吸附能和红外频移')
  const plan=await post('#generate','/api/projects')
  assert.ok(plan.plans[0].surface_study)
  await post(act('selectPlan'),'/select')
  await go(4)
  const original=await post(act('lookup'),q)
  assert.ok(original.terms.includes('carbon monoxide'))
  assert.doesNotMatch(JSON.stringify(original.queries),/LOCAL-ONLY/)
  await page.selectOption('#query-period','custom')
  await page.fill('#date-from','2024-01-01')
  await page.fill('#date-to','2025-12-31')
  await page.fill('#terms','CO: invalid')
  await post(act('previewQuery'),q,422)
  assert.equal(await count(consent),0)
  assert.equal(nsearch(),0)
  const first=await send(a)
  const one=await inspect(single,first,[0])
  verify(one,'a',true)
  const n=writes.length
  await press(term(1))
  assert.equal(await count('.sr-item'),4)
  assert.equal(await count('.sr-position mark'),4)
  assert.match(await text(term(1)),/CO\s+4 行/)
  assert.match(await text('#sr-tally'),/6 \/ 10 行/)
  assert.match(await text('#sr-range'),/CO · 当前显示 4 行 \/ 全部 10 行/)
  const group=page.locator('.sr-item').filter({hasText:'Contrasting samples'})
  assert.match(await group.innerText(),/来源题名不同/)
  assert.equal(await group.locator('[data-source=crossref] mark').count(),0)
  assert.equal(await group.locator('[data-source=europe_pmc] mark').count(),1)
  await group.locator('summary').press('Enter')
  assert.match(await group.innerText(),/页内位置 3/)
  assert.match(await group.innerText(),/页内位置 1/)
  await snap('#sr-words','gas')
  await press(kind('abstract'))
  assert.equal(await count('.sr-item'),1)
  assert.match(await text('.sr-item'),/晶层上的小分子/)
  assert.match(await text('.sr-hits'),/摘要另命中 CO/)
  await press(kind('fragment'))
  assert.match(await text('#sr-rows'),/题名片段 surface/)
  await press(kind('none'))
  assert.match(await text('#sr-rows'),/Decomposition/)
  assert.match(await text('#sr-rows'),/CO₂/)
  await page.fill(df,'no-such-term')
  assert.equal(await count('.sr-item'),0)
  assert.match(await text(term(1)),/CO\s+0 行/)
  assert.match(await text('#sr-range'),/当前显示 0 行/)
  await press(reset)
  assert.equal(await page.inputValue(df),'')
  assert.match(await text(term(1)),/CO\s+4 行/)
  assert.equal(await count('#sr-words [aria-pressed=true]'),0)
  assert.equal(writes.length,n)
  await press(act('returnsReuse'))
  assert.equal(await page.inputValue('#terms'),a.join('\n'))
  assert.equal(await count(consent),0)
  const second=await send(b)
  assert.equal(second.search_history[1].added,0)
  const book=(p,i)=>p.literature.find(r=>r.doi===prefix+i)
  // Scoring must not borrow a same-DOI variant title or the other round's case.
  assert.ok(book(first,1).matched_terms.includes('CO'))
  assert.ok(!book(first,3).matched_terms.includes('CO'))
  assert.ok(book(first,9).matched_terms.includes('CO'))
  assert.ok(!book(second,9).matched_terms.includes('CO'))
  assert.ok(book(second,2).matched_terms.includes('Co'))
  assert.ok(!book(second,4).matched_terms.includes('Co'))
  assert.ok(book(second,10).matched_terms.includes('Co'))
  assert.ok(book(second,2).match_score>book(second,5).match_score)
  console.log('PASS',type,'manual CO and Co require separate approvals, exact facet, title variants, unavailable abstracts, no direct hits, fragments, clear filters')

  // A stale label from A cannot be presented as a direct match in B.
  await page.route('**/literature/returns',async route=>{
    const response=await route.fetch({maxRedirects:0})
    const json=await response.json()
    json.rows[0].b[0].abstract_hits=['CO']
    await route.fulfill({response,json})
  },{times:1})
  await post(pair,returns)
  await shown('#sr-results [role=alert]')
  assert.equal(await count('.sr-item,[data-sr-pick]'),0)
  const both=await inspect(act('returnsRetry'),second,[0,1])
  verify(both,'a',true)
  verify(both,'b',false)
  assert.equal(both.counts.both,10)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  const before=writes.length
  if(!await el(term(5)).isVisible())await press('#sr-words summary')
  await press(term(5))
  assert.equal(await count('.sr-item'),2)
  assert.equal(await count('.sr-position mark'),2)
  assert.equal(await count(term(5)+':focus'),1)
  assert.match(await text('#sr-range'),/B · Co · 当前显示 2/)
  await snap('.sr-controls','mobile')
  await snap('#sr-rows','metal')
  await page.selectOption('#sr-hit','missed')
  assert.match(await text('#sr-range'),/当前显示 1 行/)
  assert.match(await text(term(5)),/Co\s+1 行/)
  await press(reset)
  await press(term(1))
  assert.equal(await count('.sr-item'),4)
  assert.equal(writes.length,before)
  await close()
  assert.equal(await count(pair+':focus'),1)
  await click(act('library'))
  await press('.book-details:has(.ref-original) > summary')
  assert.match(await text('.book-details[open] .ref-original'),/入库时.*旧版记录/)
  await post(act('readingOpen'),read)
  await shown('#reading-board')
  if(!await el('#reading-terms').isVisible())await press('#reading-edit summary')
  await page.fill('#reading-terms','CO')
  const local=await post(act('readingScreen'),read)
  assert.deepEqual(local.terms,['CO'])
  assert.match(await text('#reading-query'),/carbon monoxide/i)
  await press(act('readingGroup')+'[data-group=review]')
  assert.match(await text('#reading-list'),/CO adsorption on Pt/)
  await snap('#reading-groups','reading')
  await close()
  console.log('PASS',type,'crossed response rejected, local retry, A/B status filters, keyboard return, 320 dark and separate cautious title screening')
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  await press(act('summaryOpen'))
  await press(act('ssLatest'))
  const summary=await post(act('ssPreview'),search+'/summary/preview')
  assert.equal(summary.counts.shared_dois,10)
  await shown('#ss-head')
  const s=await post(act('sdOpen'),search+'/screening/open')
  assert.equal(s.counts.unread,10)
  await close()
  assert.deepEqual(second,await get(second.id))
  assert.equal(nsearch(),2)
  await inspect(single,second,[1])
  await page.fill(df,prefix+'1 (')
  assert.equal(await count('.sr-item'),0)
  await page.fill(df,'CO adsorption on Pt')
  assert.equal(await count('.sr-item'),1)
  await press('[data-sr-pick]','Space')
  await press(reset)
  assert.match(await text('#sr-dock'),/待加入 1 篇/)
  await press('#sr-range '+act('returnsPage')+'[data-delta="1"]')
  assert.match(await text('#sr-dock'),/待加入 1 篇/)
  await press(act('returnsAdd'))
  const saved=await post(act('saveLibrary'),'/bibliography')
  assert.equal(saved.selected_bibliography_ids.length,1)
  assert.deepEqual(saved.selected_literature_ids,second.selected_literature_ids)
  const enw=fs.readFileSync(await download(act('bibliography')+'[data-ext=enw]','enw'),'utf8')
  assert.match(enw,/%T CO adsorption on Pt \(111\) \(合成\)/)
  assert.doesNotMatch(enw,/OMITTED-ABSTRACT-SENTINEL|partial_title_hits|abstract_hits/)
  const zip=await download(act('export'),'zip')
  execFileSync(python,['-IB','-c',`import sys,json,zipfile
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert z.read('bibliography/bibliography.enw')==Path(sys.argv[2]).read_bytes()
    searches=json.loads(z.read('literature/search-returns.json'))['searches']
    assert len(searches)==2
    for n,entry in enumerate(searches):
        hits=entry["occurrences"]
        assert len(hits)==11
        assert entry["terms"][1]==('CO','Co')[n]
        cross={x['position']:x for x in hits if x['source']=='crossref'}
        assert set(cross)==set(range(1,9))
        assert cross[8]['partial_title_hits']==['surface']
        assert all(x['abstract_hits'] is None for x in cross.values())
        extra=sorted((x['position'],x['abstract_hits']) for x in hits if x['source']=='europe_pmc')
        assert extra==[(1,[]),(2,['CO'] if n==0 else []),(3,['Co'] if n==1 else [])]
        assert cross[1]['title']=='CO adsorption on Pt (111) (合成)'
        assert 'Co' not in cross[4]['hits'] and 'CO' not in cross[6]['hits']
        assert [i for i in sorted(cross) if ('CO','Co')[n] in cross[i]['hits']]==([1,7],[2])[n]
    for f in z.namelist():
        assert b'OMITTED-ABSTRACT-SENTINEL' not in z.read(f)
projects=list(Path(sys.argv[3]).rglob('project.json'))
assert projects and all(b'OMITTED-ABSTRACT-SENTINEL' not in p.read_bytes() for p in projects)`,
    zip,path.join(work,type+'-chemical.enw'),env.MOLWEAVE_HOME],{env})
  assert.doesNotMatch(JSON.stringify(writes),/OMITTED-ABSTRACT-SENTINEL/)
  assert.equal(nsearch(),2)
  console.log('PASS',type,'read-only screening, preserved pending across filters and paging, ordinary ENW and ZIP original positions, no abstract text')
  // A supplied facet travels with its explicit substrate. No extra searches.
  for(const [name,direction,term] of [
    ['晶体硅 (100) 面','水的吸附能及解离后羟基稳定性','Si(100)'],
    ['CaCO3 方解石 (104) 表面','考察水的电荷转移和吸附能','calcite(104)']
  ]){
    await press(act('new'))
    await press(act('textStart'))
    await page.fill('[data-system=name]',name)
    await page.fill('#direction',direction)
    const project=await post('#generate','/api/projects')
    assert.ok(project.plans[0].surface_study)
    await post(act('selectPlan'),'/select')
    await go(4)
    const preview=await post(act('lookup'),q)
    assert.ok(preview.terms.includes(term),JSON.stringify(preview.terms))
    assert.ok(preview.terms.includes('water')&&preview.terms.includes('adsorption'))
    assert.equal(await page.inputValue('#terms'),preview.terms.join('\n'))
    assert.ok(!await page.isChecked(consent))
    await close()
  }
  assert.equal(nsearch(),2)
  console.log('PASS',type,'silicon and calcite facet suggestions in local previews only')
  return {id:second.id,rows:both.rows}
}
