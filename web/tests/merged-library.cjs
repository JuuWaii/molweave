// Browser + local service, ordinary library import/save/correction, real ZIP.
// All titles/identifiers here are synthetic test data. Never contact a provider.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')

const anchor='10.5555/synthetic-mw-cross54'
const common={id:'demo',type:'article-journal',title:'双水簇的振动（虚构共用条目）',
  author:[{literal:'示例甲'},{literal:'示例乙'}],'container-title':'虚构物化测试刊',language:'zh',
  issued:{'date-parts':[[2004,2,29]]},volume:'5',issue:'2',number:'003201',DOI:'10.5555/synthetic-mw-shared'}
const alternate={...common,id:'alt',title:'Water dimer field (synthetic alternate)',
  author:[{family:'Example',given:'Alpha'}],language:'en',issued:{'date-parts':[[2005]]},DOI:anchor}
const corrected='双水簇的相互作用（虚构校补版）'
const privateNote='测试原始校补说明不可入包'
const similar={...common,id:'unlinked',title:'同题水簇的构型（虚构）',DOI:undefined}
const synthetic=(side,n)=>Array.from({length:n},(_,i)=>({...common,id:side+i,title:`${side} 教学算例 ${i+1}（虚构）`,
  DOI:'10.5555/mw-merged-'+side+i}))
const left=[alternate,common,similar,...synthetic('Alpha',4)]
const right=[{...common,id:'correction',title:'双水簇（待校补测试）',DOI:anchor.toUpperCase()},
  common,{...similar,DOI:'10.5555/synthetic-mw-other'},...synthetic('Beta',4)]
const inspectZip=String.raw`
import sys,json,zipfile,hashlib
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    params=json.load(sys.stdin)
    for line in z.read("SHA256SUMS").decode().splitlines():
        checksum, name=line.split(None,1)
        assert hashlib.sha256(z.read(name)).hexdigest()==checksum
    m=json.loads(z.read("manifest.json"))
    csl=json.loads(z.read("bibliography.csl.json"))
    ris=z.read("bibliography.ris").decode().splitlines()
    enw=z.read("bibliography.enw").decode().splitlines()
    titles=params["titles"]
    assert [x["title"] for x in csl]==titles
    assert [s[6:] for s in ris if s.startswith("TI  - ")]==titles
    assert [s[3:] for s in enw if s.startswith("%T ")]==titles
    assert m["count"]==len(titles) and [x["number"] for x in m["items"]]==list(range(1,len(titles)+1))
    i,j=map(titles.index,params["examples"])
    assert m["items"][i]["origins"][0]["kind"]=="人工校补"
    assert {o["project"] for o in m["items"][j]["origins"]}=={1,2}
    assert csl[i]["language"]=="zh" and csl[i]["issued"]["date-parts"]==[[2004,2]]
    assert csl[j]["number"]=="003201" and [a["literal"] for a in csl[j]["author"]]==["示例甲","示例乙"]
    html=z.read("review.html").decode()
    assert all(t in html for t in titles)
    for name in z.namelist():
        text=z.read(name).decode("utf-8")
        assert all(s not in text for s in params["omit"] if s),name
`

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,env,python,work,reopen})=>{
  const a=name=>act('merge'+name)
  const press=(q,k='Enter')=>el(q).press(k)
  const count=q=>page.locator(q).count()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const route='/merged-library',inspect=route+'/preview',download=route+'/download'
  const read=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const ref=p=>({id:p.id,plan_id:p.selected_plan_id,updated_at:p.updated_at})
  const requests=s=>writes.filter(x=>x.path.endsWith(s)).length
  const open=async()=>{
    const n=requests(inspect)
    await press(a('Open'))
    await page.waitForSelector('#ml-project-count')
    assert.equal(requests(inspect),n)
    assert.equal(await count('[data-ml-project]:checked'),0)
    assert.ok(await el(a('Preview')).isDisabled())
  }
  const choose=async p=>{
    await page.fill('#ml-project-search',p.id.slice(0,16))
    assert.equal(await count('[data-ml-project]'),1)
    await press('[data-ml-project]','Space')
    assert.equal(await count('[data-ml-project]:checked'),1)
    assert.ok(await el(a('Preview')).isEnabled())
  }
  const preview=async(...projects)=>{
    const data=await post(a('Preview'),inspect)
    await page.waitForSelector('.ml-overview,#ml-body [role=alert]')
    assert.equal(await count('#ml-body [role=alert]'),0,await el('#ml-body').innerText())
    assert.deepEqual(latest(inspect),{projects:projects.map(ref)})
    assert.equal(data.projects.length,projects.length)
    return data
  }
  const select=async(q,x)=>page.selectOption('#ml-'+q,x)
  const load=async p=>{
    await press(act('history'))
    await press(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    await go(4)
    await click(act('library'))
  }
  const add=async(rows,correct)=>{
    await click(act('importRefs'))
    await page.selectOption('#import-refs [name=format]','csl-json')
    await page.fill('#ref-text',JSON.stringify(rows))
    await post(act('cslPreview'),'/literature/import/preview')
    await page.check('[name=authorized]')
    const imported=await post('#import-refs [type=submit]','/literature/import')
    assert.equal(imported.selected_bibliography_ids.length,0)
    const paper=title=>page.locator('article.ref').filter({hasText:title}).first()
    if(correct) {
      await paper(rows[0].title).locator(act('bookCorrect')).click()
      await page.fill('#book-editor [name=title]',corrected)
      await page.fill('#book-editor [name=date]','2004-02')
      await page.fill('#book-editor [name=basis]',privateNote)
      await post('#book-editor [type=submit]','/curation/preview')
      await page.check('#book-confirmed')
      const p=await post(act('bookSave'),'/curation/save')
      assert.equal(p.curated[0].curation.kind,'corrected')
    }
    await click(act('filterLibrary'))
    await page.fill('#library-filter [name=journal]',common['container-title'])
    await click('#library-filter [type=submit]')
    for(const [i,r] of rows.entries()) await paper(i||!correct?r.title:corrected).locator('[data-book]').check()
    const saved=await post(act('saveLibrary'),'/bibliography')
    assert.equal(saved.selected_bibliography_ids.length,rows.length)
    return saved
  }
  async function save(v,p,other,name) {
    const [d]=await Promise.all([page.waitForEvent('download'),press(a('Download'))])
    assert.equal(d.suggestedFilename(),'MolWeave-merged-library.zip')
    const file=path.join(work,type+'-merged-'+name+'.zip')
    await d.saveAs(file)
    const body=latest(download)
    const entries=v.groups.flatMap(g=>g.variants.filter(r=>body.variant_ids.includes(r.id)))
    assert.deepEqual(body,{projects:latest(inspect).projects,preview_id:v.preview_id,variant_ids:entries.map(x=>x.id)})
    const titles=entries.map(x=>x.record.title)
    assert.equal(titles.length,11)
    assert.ok(!titles.includes(alternate.title)&&!titles.includes(left.at(-1).title)&&titles.includes(corrected))
    const omit=[p.name,other.name,p.id,other.id,v.preview_id,privateNote,alternate.title,left.at(-1).title,right[0].title,
      'LOCAL-QUERY-ONLY','PRIVATE-DRAFT-ONLY','selected_bibliography_ids','project_id']
    execFileSync(python,['-B','-c',inspectZip,file],{env,input:JSON.stringify({titles,omit,examples:[corrected,common.title]})})
    console.log('PASS',type,name,'ZIP selected-only RIS ENW CSL order, origin/position, private omissions, HTML and SHA256')
  }
  const conflict=async v=>{
    const row=v.groups.find(g=>g.doi===anchor)
    assert.deepEqual(row.variants.map(x=>x.record.title),[corrected,alternate.title])
    await select('status','conflicts')
    assert.equal(await count('[data-ml-group]'),1)
    if(!await count('.ml-alternatives[open]')) await press('.ml-alternatives summary')
    assert.equal(await count('[data-ml-choose]:checked'),0)
    assert.ok(await el(a('All')).isDisabled())
    assert.match(await el('.ml-alternatives').innerText(),/2004-02 · 到月/)
    assert.match(await el('.ml-alternatives').innerText(),/2005 · 仅年/)
    await shot('merge-conflict')
    const pick=id=>`[data-ml-choose][value="${id}"]`
    await press(pick(0),'Space')
    assert.match(await el('.ml-conflict').innerText(),/已排除/)
    await press(pick(row.variants[1].id),'Space')
    await press(pick(row.variants[0].id),'Space')
    assert.equal(await count('[data-ml-choose]:checked'),1)
    assert.ok(await el(pick(row.variants[0].id)).isChecked())
    await click(a('Reset'))
  }
  if(reopen) {
    const {p,other,old}=reopen
    await load(p)
    const token=(await (await fetch(base+'/api/bootstrap')).json()).token
    const response=await fetch(base+'/api/projects/'+p.id+download,{method:'POST',
      headers:{'Content-Type':'application/json','X-MolWeave-Token':token,Origin:base},body:JSON.stringify(old)})
    assert.equal(response.status,409)
    await open()
    await choose(other)
    const v=await preview(p,other)
    assert.deepEqual(v.counts,{input:14,groups:12,conflicts:1,folded:1,similar:2})
    await conflict(v)
    await press(a('Next'))
    await page.uncheck('[data-ml-keep="12"]')
    await click(a('Review'))
    await save(v,p,other,'reopened')
    await close()
    assert.deepEqual(await read(p),p)
    assert.deepEqual(await read(other),other)
    console.log('PASS',type,'service restart rejects old ticket, persisted curation, read-only projects')
    // Explicitly modify the other *synthetic* library in a second browser tab.
    await open()
    await choose(other)
    await preview(p,other)
    await press(a('Review'))
    const tab=await page.context().browser().newPage({locale:'zh-CN'})
    tab.setDefaultTimeout(12000)
    const outgoing=[]
    let changed
    try {
      await tab.route('**/*',r=>{
        if(new URL(r.request().url()).origin===base) return r.continue()
        outgoing.push('external')
        return r.abort()
      })
      await tab.goto(base)
      await tab.click(act('history'))
      await tab.click(act('open')+'[data-project="'+other.id+'"]')
      await tab.waitForSelector('#app:not([aria-busy])')
      await tab.click('nav [data-i="4"]')
      await tab.click(act('library'))
      await tab.click(act('selectedBooks'))
      await tab.locator('[data-book]:checked').first().click()
      const [reply]=await Promise.all([tab.waitForResponse(r=>r.url().endsWith('/bibliography')),tab.click(act('saveLibrary'))])
      assert.equal(reply.status(),200)
      changed=await reply.json()
      assert.equal(changed.selected_bibliography_ids.length,6)
    } finally {await tab.close()}
    assert.deepEqual(outgoing,[])
    await post(a('Download'),download,409)
    await page.waitForSelector(a('Refresh'))
    assert.equal(await count(a('Download')),0)
    assert.match(await el('#ml-body').innerText(),new RegExp(other.id.slice(0,8)))
    await shot('merge-stale')
    await click(a('Refresh'))
    await choose(changed)
    assert.equal((await preview(p,changed)).counts.input,13)
    await close()
    assert.deepEqual(await read(p),p)
    assert.deepEqual(await read(other),changed)
    console.log('PASS',type,'second tab source edit, real stale download 409, refreshed version, no restoration over new selection')
    return
  }
  const empty=await plan('水二聚体','binding-wb97xd')
  await go(4)
  await open()
  assert.match(await el('#ml-body').innerText(),/还没有其他本机项目/)
  await close()
  assert.equal(await count(a('Open')+':focus'),1)
  await click(act('new'))
  const empty2=await plan('水二聚体','hf-sto3g')
  await go(4)
  await click(act('library'))
  await open()
  await choose(empty)
  assert.equal((await preview(empty2,empty)).groups.length,0)
  assert.ok(await el(a('Review')).isDisabled())
  await close()
  const other=await add(left,false)
  await click(act('new'))
  await plan('水二聚体','binding-wb97xd')
  await go(4)
  await click(act('library'))
  const p=await add(right,true)
  console.log('PASS',type,'empty project, two synthetic CSL imports, manual correction and saved ordinary selections')

  const title='#book-editor [name=title]'
  await click(act('bookManual'))
  await page.fill(title,'PRIVATE-DRAFT-ONLY')
  await close()
  const checkbox=page.locator('article.ref').filter({hasText:corrected}).first().locator('[data-book]')
  await checkbox.uncheck()
  const before=writes.length
  await open()
  assert.match(await el('#ml-body').innerText(),/未保存/)
  await choose(other)
  await choose(empty)
  await shot('merge-projects')
  await resize(320)
  await shot('merge-pick-mobile')
  await resize(1380)
  await press(a('Remove')+'[data-i="'+await el('[data-ml-project]:checked').getAttribute('data-ml-project')+'"]')
  const v=await preview(p,other)
  assert.deepEqual(v.counts,{input:14,groups:12,conflicts:1,folded:1,similar:2})
  await shot('merge-list')
  await press(a('Conflicts'))
  assert.equal(await count('.ml-alternatives[open]'),1)
  assert.equal(await count('[data-ml-choose]:checked'),0)
  await click(a('Reset'))
  await conflict(v)
  await select('status','folded')
  await press('.ml-reference summary')
  assert.equal(await count('.ml-origin'),2)
  await select('status','missing')
  assert.equal(await count('[data-ml-group]'),1)
  await press(a('Similar'))
  assert.equal(await count('[data-ml-group]'),1)
  assert.ok(!await el('[data-ml-group]').innerText().then(s=>s.includes('无 DOI')))
  await press(a('Back'))
  assert.equal(await page.inputValue('#ml-status'),'missing')
  await click(a('Reset'))
  await select('source','人工校补')
  await select('project','2')
  assert.equal(await count('[data-ml-group]'),0)
  await select('project','1')
  await page.fill('#ml-query','示例乙 2004-02')
  assert.equal(await count('[data-ml-group]'),1)
  assert.ok(await el('[data-ml-choose]:checked').isChecked())
  await click(a('Reset'))
  await page.fill('#ml-query','LOCAL-QUERY-ONLY')
  assert.equal(await count('[data-ml-group]'),0)
  await page.fill('#ml-query','sYnThEtIc')
  assert.ok(await count('[data-ml-group]')>=3)
  await click(a('Reset'))
  await press(a('None'))
  assert.match(await el('#ml-count').innerText(),/已选 1 条/)
  await press(a('Invert'))
  assert.match(await el('#ml-count').innerText(),/已选 12 条/)
  await page.fill('#ml-query','ALPHA 教学')
  await click(a('Invert'))
  assert.match(await el('#ml-count').innerText(),/已选 8 条/)
  await click(a('All'))
  await click(a('Reset'))
  await press(a('Next'))
  assert.equal(await count('[data-ml-keep]:checked'),2)
  await page.uncheck('[data-ml-keep="12"]')
  await press(a('Projects'))
  await press(a('Resume'))
  assert.ok(!await el('[data-ml-keep="12"]').isChecked())
  await select('source','人工校补')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await shot('merge-narrow')
  await el('[data-ml-choose]:checked').evaluate(x=>x.scrollIntoView({block:'center'}))
  await shot('merge-variant')
  await click(a('Review'))
  assert.match(await el('#ml-body').innerText(),/包含筛选外 10 条/)
  await press(a('Next'))
  assert.equal(await count('.ml-row'),1)
  await press(a('Edit'))
  assert.equal(await page.inputValue('#ml-source'),'人工校补')
  await press(a('Review'))
  await shot('merge-review-mobile')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await shot('merge-review')
  await save(v,p,other,'selected')
  assert.equal(writes.length,before+2)
  await close()
  assert.equal(await count(a('Open')+':focus'),1)
  assert.ok(!await checkbox.isChecked())
  await click(act('bookManual'))
  assert.equal(await page.inputValue(title),'PRIVATE-DRAFT-ONLY')
  await close()
  assert.deepEqual(await read(p),p)
  assert.deepEqual(await read(other),other)
  console.log('PASS',type,'320 px dark, source/filter intersection, keyboard conflict, cross-page/hidden count, retained draft and unsaved checks')

  // Simulated transport and clock faults. A later page must not accept the reply.
  const url=base+'/api/projects/'+p.id+inspect
  await open()
  await choose(other)
  await page.route(url,async route=>{
    const raw=await route.fetch({maxRedirects:0}),data=await raw.json()
    data.projects.reverse()
    await route.fulfill({json:data})
  },{times:1})
  await press(a('Preview'))
  await page.waitForSelector(a('Refresh'))
  assert.equal(await count(a('Review')),0)
  await press(a('Refresh'))
  await choose(other)
  let release,began,done
  const pending=new Promise(resolve=>{release=resolve})
  const started=new Promise(resolve=>{began=resolve})
  const finished=new Promise(resolve=>{done=resolve})
  await page.route(url,async route=>{
    const raw=await route.fetch({maxRedirects:0})
    began()
    await pending
    try {await route.fulfill({response:raw})} catch {} finally {done()}
  },{times:1})
  await press(a('Preview'))
  await started
  assert.equal(await count('#ml-body[aria-busy]'),1)
  await close()
  await open()
  await choose(empty)
  await preview(p,empty)
  release()
  await finished
  assert.match(await el('.ml-overview').innerText(),/7 条原书目/)
  assert.match(await el('.ml-overview').innerText(),/未保存普通书目/)
  await press(a('Review'))
  // Hold an actual archive in transit. Duplicate events and late completion
  // after closing the window must never save a file.
  const archive=base+'/api/projects/'+p.id+download
  let sent=requests(download),downloading,dispatch,returned,files=0
  const downloads=()=>files++
  page.on('download',downloads)
  const blocked=new Promise(resolve=>{downloading=resolve})
  const unblock=new Promise(resolve=>{dispatch=resolve})
  const settled=new Promise(resolve=>{returned=resolve})
  await page.route(archive,async route=>{
    const raw=await route.fetch({maxRedirects:0})
    downloading()
    await unblock
    try {await route.fulfill({response:raw})} catch {} finally {returned()}
  },{times:1})
  await el(a('Download')).evaluate(b=>{b.click();b.click()})
  await blocked
  assert.equal(requests(download),sent+1)
  await close()
  await open()
  await choose(empty)
  const last=await preview(p,empty)
  await press(a('Review'))
  dispatch()
  await settled
  assert.equal(files,0)
  assert.equal(await count(a('Download')),1)
  page.off('download',downloads)
  sent=requests(download)
  const old={...latest(inspect),preview_id:last.preview_id,variant_ids:[1]}
  await page.evaluate(()=>{const now=Date.now;Date.now=()=>now()+601000})
  await press(a('Download'))
  await page.waitForSelector(a('Refresh'))
  assert.equal(requests(download),sent)
  await close()
  assert.ok(writes.slice(before).every(x=>x.path.endsWith(inspect)||x.path.endsWith(download)))
  console.log('PASS',type,'simulated wrong binding / delayed preview and download / expired clock; no unexpected post')
  return {p,other,old}
}
