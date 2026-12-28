// Real loopback service, isolated projects. The records, review and rankings
// below are synthetic UI fixtures, never bibliographic or scientific evidence.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')

const preview='/research-doc/preview',download='/research-doc/download'
const title='水二聚体 · A & B — Interaction'
const journal='虚构物化学刊（合成测试）'
const privateMark='SYNTHETIC-TEST-NOTES-ONLY'
const year=new Date().getFullYear()-1
const rows=['水簇参考（虚构条目）','合成书目甲 · 氢键','Interaction & clustering (synthetic)','未选书目乙（不应分享）']
  .map((name,i)=>({id:'fixture-'+i,type:'article-journal',title:name,'container-title':journal,
    author:[{literal:'示例甲'},{literal:'示例乙'}],volume:'4',issue:'2',language:i===2?'en':'zh',
    number:'00403'+i,DOI:'10.5555/synthetic-research-'+i,issued:{'date-parts':[i?[2004,2,29]:[year,1,2]]}}))
const inspect=String.raw`
import io,json,sys,zipfile,hashlib
import xml.etree.ElementTree as et
x=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert sorted(z.namelist())==sorted(x["files"])
    for line in z.read("SHA256SUMS").decode().splitlines():
        h,key=line.split(None,1)
        assert hashlib.sha256(z.read(key)).hexdigest()==h
    with zipfile.ZipFile(io.BytesIO(z.read("research-plan.docx"))) as d:
        assert d.testzip() is None
        assert not any(n.endswith(".bin") for n in d.namelist())
        for n in d.namelist():
            if n.endswith((".rels",".xml")):
                node=et.fromstring(d.read(n))
                assert not any(e.get("TargetMode")=="External" for e in node.iter())
        document=et.fromstring(d.read("word/document.xml"))
        text="".join(document.itertext())
        assert x['title'] in text
    index=json.loads(z.read("index.json"))
    full=text+json.dumps(index,ensure_ascii=False)
    for group,letter in [("references","R"),("bibliography","B")]:
        expected=x[group]
        assert len(index[group])==len(expected)
        for ext in ["ris","enw"]:
            file=group+"."+ext
            assert (file in z.namelist())==bool(expected)
            if not expected: continue
            items=z.read(file).decode("utf-8-sig")
            full+=items
            last=-1
            for i,row in enumerate(expected,1):
                marker=f"[{letter}{i}]"
                item=index[group][i-1]
                assert item["marker"]==marker and item["position"]==i and item["group"]==group
                assert item["record"]["doi"]==row["doi"]
                assert row["title"] in text and marker in text
                assert marker in items and items.index(marker)>last
                assert row["doi"] in items and row["title"] in items
                last=items.index(marker)
    for fragment in x["excluded"]:
        assert fragment not in full,fragment
`

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,work,python,reopen})=>{
  const open=act('researchOpen'),show='#rdoc-preview',save='#rdoc-download'
  const press=selector=>el(selector).press('Enter')
  const present=selector=>el(selector).isVisible()
  const status=()=>page.innerText('#rdoc-status')
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const before=async p=>await (await fetch(base+'/api/projects/'+p.id)).json()
  const same=async p=>assert.deepEqual(await before(p),p)
  const idle=async()=>page.waitForSelector('dialog.rdoc-modal[aria-busy="false"]')
  async function screenshot(name) {
    await shot('research-'+name)
    const long=await page.evaluate(()=>[...document.querySelectorAll('#rdoc-scroll,.rdoc-footer,.rdoc-paper,.rdoc-files,.rdoc-choice')]
      .filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.clientWidth,e.scrollWidth]))
    assert.deepEqual(long,[])
  }
  async function view(p,expected) {
    const v=await post(show,preview)
    await idle()
    assert.ok(await present(save),await status())
    assert.equal(v.plan_id,p.selected_plan_id)
    assert.deepEqual(latest(preview),{plan_id:p.selected_plan_id,title:'',include_results:true,
      include_references:true,include_bibliography:false,...expected})
    assert.equal(await page.innerText('#rdoc-preview-title'),v.title)
    assert.equal(await page.locator('#rdoc-summary:focus').count(),1)
    return v
  }
  async function deliver(p,v,label) {
    const [d]=await Promise.all([page.waitForEvent('download'),press(save)])
    await idle()
    assert.equal(d.suggestedFilename(),'MolWeave-research-doc.zip')
    assert.deepEqual(latest(download),{...latest(preview),preview_id:v.preview_id})
    const dest=path.join(work,type+'-research-'+label+'.zip')
    await d.saveAs(dest)
    const chosen=ids=>(ids||[]).map(id=>p.literature.find(x=>x.id===id))
    const references=chosen(latest(preview).include_references&&p.selected_literature_ids)
    const bibliography=chosen(latest(preview).include_bibliography&&p.selected_bibliography_ids)
    const excluded=[privateMark,...rows.filter(row=>![...references,...bibliography].some(x=>x.doi===row.DOI)).map(row=>row.title)]
    execFileSync(python,['-B','-c',inspect,dest],{env,input:JSON.stringify({files:v.files,title:v.title,
      references,bibliography,excluded})})
    assert.match(await status(),/下载已发起/)
  }
  if(reopen) {
    const {p}=reopen
    await click(act('history'))
    await click(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    await go(4)
    await press(open)
    assert.equal(await page.inputValue('#rdoc-title'),'')
    assert.ok(!await el('#rdoc-bibliography').isChecked())
    const v=await view(p)
    assert.deepEqual([v.counts.references,v.counts.bibliography],[1,0])
    await deliver(p,v,'reopened')
    await same(p)
    console.log('PASS restart keeps project selections, resets form, strict selection only and no excluded records')
    // Another client explicitly changes this disposable fixture after preview.
    const other=await page.request.post(base+'/api/projects/'+p.id+'/bibliography',{
      data:{plan_id:p.selected_plan_id,updated_at:p.updated_at,ids:p.selected_bibliography_ids.slice(1)},
      headers:{'X-MolWeave-Token':boot.token,Origin:base}})
    assert.equal(other.status(),200)
    const changed=await other.json()
    await post(save,download,409)
    await idle()
    assert.ok(!await present(save))
    await close()
    await same(changed)
    console.log('PASS real project update after preview blocks old download and preserves the other client’s change')
    return
  }

  await click(act('new'))
  await page.fill('[data-system=name]','水簇 A & B')
  await page.fill('#direction','水簇的氢键与振动')
  const blank=await post('#generate','/projects')
  assert.equal(blank.structures.length,0)
  const planned=await post(act('selectPlan'),'/select')
  await go(4)
  await press(open)
  assert.match(await page.innerText('#rdoc-settings'),/仅规划/)
  const first=await view(planned)
  assert.deepEqual(first.counts,{systems:1,results:0,references:0,bibliography:0})
  assert.equal(first.ready,false)
  assert.equal(first.title,'研究方案')
  await deliver(planned,first,'empty')
  await close()
  assert.equal(await page.locator(open+':focus').count(),1)
  await same(planned)
  console.log('PASS planning only, no coordinates or results, no empty EndNote files, keyboard focus and real DOCX XML')

  await go(0)
  const source=await plan('水二聚体','binding-wb97xd')
  await click(act('fileTab')+'[data-i="2"]')
  await click(act('trajectoryDemo'))
  const stats=await post(act('confirm'),'/trajectory')
  assert.equal(stats.results.at(-1).engine,'trajectory')
  await go(4)
  await click(act('library'))
  await click(act('importRefs'))
  await page.selectOption('#import-refs [name=format]','csl-json')
  await page.fill('#ref-text',JSON.stringify(rows))
  await post(act('cslPreview'),'/literature/import/preview')
  await page.check('[name=authorized]')
  await post('#import-refs [type=submit]','/literature/import')
  const paper=i=>page.locator('article.ref').filter({hasText:rows[i].title}).first()
  const book=i=>paper(i).locator('[data-book]')
  await paper(0).locator('.book-details>summary').click()
  await paper(0).locator('.review summary').click()
  await paper(0).locator(act('review')).click()
  const method=source.plans.find(x=>x.id===source.selected_plan_id)
  const fields={source_url:'https://example.invalid/'+privateMark,method:'仅合成演练 '+method.method,
    basis:'仅合成演练 '+method.basis,locator:'虚构章节 2.1',relevance:'虚构原文测试，仅供界面校验 '+privateMark}
  for(const [name,value] of Object.entries(fields)) await page.fill('#review-form [name='+name+']',value)
  await page.check('#review-form [name=confirmed]')
  await post('#review-form button[type=submit]','/review')
  for(const [scheme,rank] of [['cas','1'],['jcr','Q2']]) {
    await click(act('rankings'))
    await page.selectOption('#rank-type',scheme)
    const csv=['journal,issn,year,category,rank,source,index,index_source,jif',
      [journal,'',Math.min(2025,year),'合成测试类',rank,privateMark,'SCIE','合成演练 '+privateMark,''].join(',')].join('\n')
    await page.setInputFiles('#csv',{name:'synthetic.csv',mimeType:'text/csv',buffer:Buffer.from(csv)})
    await post(act('rankPreview'),'/rankings/preview')
    await click(act('rankDecide'))
    assert.ok(!await el(act('trust')).isEnabled())
    await page.check('#rp-consent')
    await post(act('trust'),'/rankings/apply')
  }
  await click(act('verified'))
  await paper(0).locator('[data-ref]').check()
  await post(act('saveRefs'),'/references')
  await click(act('library'))
  for(const i of [1,2]) await book(i).check()
  const p=await post(act('saveLibrary'),'/bibliography')
  assert.deepEqual([p.selected_literature_ids.length,p.selected_bibliography_ids.length],[1,2])
  await book(3).check()
  await book(1).uncheck()
  const start=writes.length
  await shot('research-entry')
  await press(open)
  assert.match(await page.innerText('#rdoc-settings'),/有尚未保存的修改/)
  assert.equal(writes.length,start)
  await page.fill('#rdoc-title','水'.repeat(81))
  assert.ok(await el(show).isDisabled())
  assert.match(await status(),/80/)
  await page.fill('#rdoc-title',title)
  await el('#rdoc-bibliography').press('Space')
  await screenshot('options')
  const both={title,include_bibliography:true}
  const v=await view(p,both)
  assert.deepEqual([v.counts.references,v.counts.bibliography,v.counts.results],[1,2,1])
  await screenshot('preview')
  const sent=writes.length
  await el(save).dispatchEvent('click',{detail:2})
  assert.equal(writes.length,sent)
  await press('.rdoc-jump summary')
  await page.locator(act('researchJump')).filter({hasText:'实施进度'}).press('Enter')
  assert.match(await page.innerText('.rdoc-paper h4:focus'),/实施进度/)
  assert.match(await page.innerText('.rdoc-paper'),/动力学/)
  await screenshot('review')
  await press('#rdoc-edit')
  assert.ok(!await present(save))
  assert.ok(await el('#rdoc-bibliography').isChecked())
  assert.equal(await page.inputValue('#rdoc-title'),title)
  await el('#rdoc-results').press('Space')
  const edited=await view(p,{...both,include_results:false})
  assert.notEqual(v.preview_id,edited.preview_id)
  assert.equal(edited.counts.results,0)
  assert.doesNotMatch(await page.innerText('.rdoc-paper'),/仅统计输入构型/)
  await deliver(p,edited,'both')
  await close()
  assert.ok(await book(3).isChecked()&&!await book(1).isChecked())
  await same(p)
  console.log('PASS real trajectory summary included and excluded, section jump, saved selections only, [R1] and [B1/B2] agree across DOCX, index, ENW, RIS, SHA256SUMS, no draft writes')

  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await press(act('package'))
  await press(open)
  const longTitle='中文方案 · Mixed '+('PBE0'.repeat(15))
  await page.fill('#rdoc-title',longTitle)
  await page.uncheck('#rdoc-references')
  await page.check('#rdoc-bibliography')
  await screenshot('mobile')
  const narrow=await view(p,{title:longTitle,include_references:false,include_bibliography:true})
  await press('.rdoc-files summary')
  await screenshot('mobile-files')
  await el('#rdoc-preview-title').evaluate(e=>e.scrollIntoView({block:'start'}))
  await screenshot('mobile-text')
  await deliver(p,narrow,'ordinary')
  await close()
  await resize(1240)
  await page.emulateMedia({colorScheme:'light'})
  console.log('PASS 320 px dark mode, long mixed title wraps, keyboard file disclosure, ordinary-only package')

  await press(open)
  await page.fill('#rdoc-title',title)
  await view(p,{title})
  // A second real preview supersedes the first one, even though its settings match.
  const other=await page.request.post(base+'/api/projects/'+p.id+preview,{
    data:latest(preview),headers:{'X-MolWeave-Token':boot.token,Origin:base}})
  assert.equal(other.status(),200)
  const invalid=await post(save,download,409)
  await idle()
  assert.ok(!await present(save))
  assert.ok((await status()).includes(invalid.error))
  assert.equal(await page.inputValue('#rdoc-title'),title)
  await screenshot('expired')
  await page.fill('#rdoc-title','https://example.invalid/document')
  await post(show,preview,422)
  await idle()
  assert.match(await status(),/链接/)
  assert.ok(!await present(save))
  await page.fill('#rdoc-title',title)
  await view(p,{title})
  await page.route('**'+download,r=>r.fulfill({body:'not a ZIP',contentType:'text/html'}),{times:1})
  await click(save)
  await idle()
  assert.match(await status(),/有效的 ZIP/)
  assert.ok(!await present(save))
  await page.route('**'+preview,r=>r.fulfill({json:{...v,plan_id:'other-project-plan'}}),{times:1})
  await click(show)
  await idle()
  assert.ok(!await present(save))
  assert.match(await status(),/不符/)
  console.log('PASS second real local preview invalidates download, simulated wrong attachment and preview refuse delivery')

  // Hold a real preview response until this panel closes and a fresh panel opens.
  const hold=async(suffix,selector,reset)=>{
    let release,ready,reject,finish
    const gate=new Promise(r=>{release=r}),waiting=new Promise((r,j)=>{ready=r;reject=j}),finished=new Promise(r=>{finish=r})
    await page.route('**'+suffix,async route=>{
      try {
        const response=await route.fetch()
        assert.ok(response.ok())
        ready()
        await gate
        await route.fulfill({response}).catch(()=>{})
      } catch(e) {reject(e)} finally {finish()}
    },{times:1})
    const n=writes.length
    await click(selector)
    await waiting
    assert.ok(await el(selector).isDisabled())
    await el(selector).evaluate(e=>e.click())
    assert.equal(writes.length,n+1)
    try {await reset()} finally {release()}
    await finished
    await page.waitForTimeout(80)
    assert.ok(!await present(save))
  }
  await hold(preview,show,async()=>{
    await close()
    await press(open)
  })
  await hold(preview,show,()=>page.fill('#rdoc-title','新标题'))
  assert.equal(await page.inputValue('#rdoc-title'),'新标题')
  await view(p,{title:'新标题'})
  const downloads=[]
  page.on('download',e=>downloads.push(e.suggestedFilename()))
  await hold(download,save,()=>press('#rdoc-edit'))
  assert.deepEqual(downloads,[])
  await close()
  assert.ok(writes.slice(start).every(w=>w.path.endsWith(preview)||w.path.endsWith(download)))
  await same(p)
  console.log('PASS delayed preview / ZIP, cancellation, option invalidation, no duplicate posts or late download, unchanged project')
  return {p}
}
