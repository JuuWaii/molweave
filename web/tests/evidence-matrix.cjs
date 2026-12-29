// Actual loopback workbench and bundled evidence. Synthetic CSL articles exercise
// conflicting and absent identifiers only. They are deliberately not citations.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')

const zipTest=`import csv, hashlib, io, json, sys, zipfile
source=json.load(sys.stdin)
view=source['view']
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert {'README.txt','index.html','evidence.json','evidence.csv','LICENSE','NOTICE','manifest.json','SHA256SUMS'}<=set(z.namelist())
    assert json.loads(z.read('manifest.json'))['kind']=='evidence-compare'
    assert json.loads(z.read('evidence.json'))==view
    for row in z.read('SHA256SUMS').decode().splitlines():
        digest,name=row.split(None,1)
        assert hashlib.sha256(z.read(name.lstrip('*'))).hexdigest()==digest
    data=list(csv.reader(io.StringIO(z.read('evidence.csv').decode('utf-8-sig'))))
    assert len(data)==view['counts']['records']+1
    html=z.read('index.html').decode()
    assert '10.1038/s41467-025-65637-8' in html and '<script' not in html.lower()
    for name in z.namelist():
        assert all(x.encode() not in z.read(name) for x in source['omit'])
`
const sample=(title,year,doi)=>({id:'tutorial-'+year+title.length,type:'article-journal',
  title:'虚构题录 · '+title,'container-title':'教学期刊（合成）',author:[{literal:'示例作者'}],
  volume:'4',page:'1–8',issued:{'date-parts':[[year]]},...(doi?{DOI:doi}:{})})
const demo='10.5555/mw-evidence-matrix',long='教学样例'.repeat(57)
const shared='10.1038/s41467-025-65637-8',absent='10.3390/molecules30234525',steps='10.3390/ijms26125806'
const compare='/references/compare',download=compare+'/download'
const key=p=>({id:p.id,plan_id:p.selected_plan_id,updated_at:p.updated_at})
const control=a=>'[data-em="'+a+'"]',metric=a=>'[data-metric="'+a+'"]'
const p=n=>'[data-em-p="'+n+'"]'
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,env,python,work})=>{
  const trigger=act('evidenceCompareOpen')
  const seen=s=>page.waitForSelector(s)
  const count=s=>page.locator(s).count()
  const press=(s,k='Enter')=>el(s).press(k)
  const zip=[],requests=()=>writes.filter(w=>w.path.endsWith(compare)).length
  page.on('download',d=>zip.push(d.suggestedFilename()))
  const closed=async()=>{
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.equal(await count('#em-main'),0)
    assert.equal(await count(trigger+':focus'),1)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await closed()
  }
  const layout=async name=>{
    await shot('evidence-'+name)
    const widths=await page.evaluate(()=>[...document.querySelectorAll('#em-main,#em-foot,.em-filters,.em-table,.em-record,.em-proof[open],#em-picked')]
      .filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.id,e.clientWidth,e.scrollWidth]))
    assert.deepEqual(widths,[])
  }
  const open=async()=>{
    const n=requests()
    await press(trigger)
    await seen('#em-total')
    assert.equal(requests(),n)
    assert.ok(await el(control('preview')).isDisabled())
  }
  const select=async item=>{
    await page.fill('#em-project-search',item.id.slice(0,16))
    assert.equal(await count('[data-em-project]'),1)
    await press('[data-em-project]','Space')
    assert.ok(await el('[data-em-project]').isChecked())
  }
  const preview=async projects=>{
    const v=await post(control('preview'),compare)
    await seen('#em-heading,#em-main [role=alert],#em-status:not(:empty)')
    assert.equal(await count('#em-heading'),1,await page.innerText('dialog'))
    assert.deepEqual(latest(compare),{projects:projects.map(key)})
    assert.deepEqual(v.projects.map(({id})=>id),projects.map(x=>x.id))
    return v
  }
  const add=async items=>{
    await click(act('library'))
    await click(act('importRefs'))
    await page.selectOption('#import-refs [name=format]','csl-json')
    await page.fill('#ref-text',JSON.stringify(items))
    const parsed=await post(act('cslPreview'),'/literature/import/preview')
    assert.equal(parsed.accepted,items.length)
    await page.check('[name=authorized]')
    return post('#import-refs [type=submit]','/literature/import')
  }
  const read=async project=>(await fetch(base+'/api/projects/'+project.id)).json()
  const api=async(item,suffix,data,code=200)=>{
    const res=await fetch(base+'/api/projects/'+item.id+suffix,{method:'POST',
      headers:{'Content-Type':'application/json','X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(data)})
    const body=await res.json()
    assert.equal(res.status,code,body.error)
    return body
  }
  const load=async project=>{
    await click(act('history'))
    await click(act('open')+'[data-project="'+project.id+'"]')
    await wait()
    await go(4)
  }
  const filter=async q=>{
    await page.fill('#em-query',q)
    assert.equal(await count('[data-em-row]'),1)
  }
  const save=async v=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(control('download'))])
    assert.equal(d.suggestedFilename(),'MolWeave-evidence-compare.zip')
    const file=path.join(work,type+'-matrix.zip')
    await d.saveAs(file)
    assert.deepEqual(latest(download),{...latest(compare),preview_id:v.preview_id,confirmed:true})
    const {projects,preview_id,expires_in,...data}=v
    data.projects=projects.map(({id,updated_at,...r})=>r)
    execFileSync(python,['-B','-c',zipTest,file],{env,input:JSON.stringify({
      view:data,omit:[preview_id,boot.token,...projects.map(p=>p.id),'LOCAL-MATRIX-MARK','selected_literature_ids']
    })})
    await seen('#em-grid')
  }
  await plan('水二聚体','binding-wb97xd')
  await go(4)
  await press('#find-tools')
  await page.fill('#finder-search','跨项目证据对照')
  await click('[data-tool=evidence-compare]')
  assert.equal(await count(trigger+':focus'),1)
  await open()
  assert.equal(await count('[data-em-project]'),0)
  assert.match(await page.innerText('#em-main'),/在新项目尝试/)
  await close()
  const a=await add([sample('对照甲',2022,demo),sample('同名无 DOI',2022)])
  await go(0)
  await click(act('new'))
  await plan('水二聚体','pbe0-svp')
  await go(4)
  const b=await add([sample('对照乙 '+long,2023,demo.toUpperCase()),sample('同名无 DOI',2022)])
  await go(0)
  await click(act('new'))
  await plan('二甘醇二甲醚与锂离子','li-pbe0-svp')
  await go(4)
  await click(act('verified'))
  await click('[name=scheme][value=cas]')
  const lithium=await post(act('saveRefs'),'/references')
  await load(a)
  await click(act('verified'))
  await page.uncheck('[data-scheme=jcr][name=rank][value="Q2"]')
  const projects=[a,b,lithium]
  const saved=await Promise.all(projects.map(read))
  await open()
  assert.match(await page.innerText('#em-main'),/未保存/)
  await select(lithium)
  await select(b)
  await press(control('remove')+'[data-index="1"]')
  await select(lithium)
  await page.fill('#em-project-search','')
  await layout('pick')
  const v=await preview(projects)
  assert.deepEqual(v.projects.map(x=>x.saved_filter.scheme),['jcr','jcr','cas'])
  assert.deepEqual(v.projects[0].saved_filter.ranks,['Q1','Q2'])
  await layout('grid')
  assert.ok(v.counts.shared>0&&v.counts.no_doi>=2&&v.counts.conflicts>0)
  for(const k of ['shared','partial','conflicts','no_doi','all','invalid','groups']) {
    await press(metric(k))
    assert.equal(await count('[data-em-row]'),Math.min(10,v.counts[k]))
  }
  await press(control('page')+'[data-index="1"]')
  assert.equal(await el('[data-em-row]').getAttribute('data-em-row'),'11')
  await page.fill('#em-query','LOCAL-MATRIX-MARK')
  assert.match(await page.innerText('#em-grid'),/没有匹配/)
  await click(control('reset'))
  await filter(shared)
  await press(control('detail'))
  await seen('.em-record')
  const actual=v.groups.find(g=>g.doi===shared).records
  assert.deepEqual(actual.map(r=>r.coverage),['candidate','method','candidate'])
  assert.deepEqual(actual.map(r=>r.locator),Array(3).fill('PMC12657935'))
  assert.equal(actual[0].eligible.saved,false)
  assert.equal(actual[2].eligible.saved,false)
  assert.match(await page.innerText(p(2)),/单点/)
  assert.match(await page.innerText(p(2)),/反平衡/)
  for(const r of actual) {
    const sel=p(r.project)
    assert.ok((await page.innerText(sel)).includes(r.locator))
    assert.ok((await page.innerText(sel)).includes(r.cited_method))
    const check=await api(projects[r.project-1],'/references/checklist',{plan_id:projects[r.project-1].selected_plan_id})
    const original=check.rows[r.position-1]
    for(const name of ['doi','locator','cited_method','cited_basis','coverage','eligible','selected','scie','issues'])
      assert.deepEqual(r[name],original[name],name+' P'+r.project)
    // Shared records omit blank optional fields. Require all populated public fields, including sources.
    for(const scheme of ['jcr','cas']) {
      const withBlanks=row=>({index:'',index_source:'',jif:'',jif_source:'',position:'',...row})
      assert.deepEqual(r.rankings[scheme].map(withBlanks),original.rankings[scheme].map(withBlanks),scheme+' P'+r.project)
    }
  }
  await layout('same-doi')
  await press(p(2)+' summary')
  assert.ok(await count(p(2)+' .cl-ranks section')===2)
  assert.ok(await count(p(2)+' .cl-ranking'))
  await press(control('return'))
  assert.equal(await count(control('detail')+':focus'),1)
  await filter(steps)
  await press(control('detail'))
  assert.match(await page.innerText(p(1)),/MP2/)
  assert.match(await page.innerText(p(2)),/B3LYP-D3/)
  await press(control('return'))
  await filter(absent)
  await press(control('detail'))
  assert.match(await page.innerText(p(3)),/未列/)
  assert.equal(await count(p(3)+' summary'),0)
  await press(control('return'))
  console.log('PASS real bundled catalog, 3 independent checklists, method, same DOI, MP2 vs B3LYP-D3, absent project and saved filters',v.as_of,v.counts)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await filter('对照乙')
  await page.selectOption('#em-project','P1')
  assert.equal(await count('[data-em-row]'),0,'no filtering by the wrong project title')
  await page.selectOption('#em-project','P2')
  await layout('mobile')
  await press(control('detail'))
  assert.match(await page.innerText('#em-main'),/年份/)
  await press(p(2)+' summary')
  await el(p(2)).evaluate(x=>x.scrollIntoView({block:'start'}))
  await layout('mobile-details')
  await press(control('return'))
  await click(control('reset'))
  await page.fill('#em-query','同名无 DOI')
  assert.equal(await count('[data-em-row]'),2)
  await filter(shared)
  await press(control('review'))
  await layout('mobile-scope')
  assert.equal(zip.length,0)
  await press(control('cancel'))
  assert.equal(await page.inputValue('#em-query'),shared)
  await press(control('review'))
  await save(v)
  assert.equal(await page.inputValue('#em-query'),shared)
  await close()
  assert.ok(!await el('[data-scheme=jcr][name=rank][value="Q2"]').isChecked())
  assert.deepEqual(await Promise.all(projects.map(read)),saved)
  assert.ok(!writes.some(w=>JSON.stringify(w).includes('LOCAL-MATRIX-MARK')))
  console.log('PASS keyboard, dark 320px layout, real ZIP compared in full, local query, unsaved strict filter and source projects unchanged')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await page.check('[data-scheme=jcr][name=rank][value="Q2"]')

  // A second read-only preview from another tab supersedes this one. A stale
  // download must not reuse the old ticket or produce a file.
  await open()
  await select(b)
  const old=await preview([a,b])
  await press(control('review'))
  const alternate=await api(a,compare,{projects:[a,lithium].map(key)})
  assert.notEqual(old.preview_id,alternate.preview_id)
  await post(control('download'),download,409)
  await seen(control('refresh'))
  assert.equal(await count(control('download')),0)
  await click(control('refresh'))
  await seen('#em-total')
  assert.ok(await el(control('preview')).isDisabled())
  await select(b)
  await preview([a,b])
  await press(control('edit'))
  assert.equal(await count(control('review')),0)
  assert.equal(await count('[data-em-project]:checked'),1)
  const search='#em-project-search'
  assert.equal(await count(search+':focus'),1)
  assert.equal(await page.inputValue(search),b.id.slice(0,16))
  const kept=await page.innerText('#em-picked')
  assert.equal(await count('[data-em-project]'),1)
  // Read the original input even if the browser dismissed the dialog.
  // Only a native clear may consume the first Esc and leave the dialog open.
  const field=await el(search).elementHandle()
  await page.keyboard.press('Escape')
  const cleared=await field.evaluate(node=>node.value==='')
  await field.dispose()
  if(cleared) {
    assert.equal(await count('dialog.em-modal[open]'),1)
    assert.equal(await page.inputValue(search),'')
    assert.equal(await count('[data-em-project]'),2)
    assert.equal(await count(search+':focus'),1)
    assert.equal(await count('[data-em-project]:checked'),1)
    assert.equal(await page.innerText('#em-picked'),kept)
    assert.ok(await el(control('preview')).isEnabled())
    await page.keyboard.press('Escape')
  }
  await closed()
  console.log('PASS',type,cleared?'first Esc cleared search, retained choices, second closed and returned focus':'native Esc closed and returned focus')
  console.log('PASS independent local preview invalidates old download, refresh and reselect recover')

  const more=[]
  for(const [name,method] of [['晶体硅','cp2k-pbe'],['水二聚体','hf-sto3g'],
    ['水二聚体','pbe0-svp'],['水二聚体','binding-wb97xd']]) {
    await go(0)
    await click(act('new'))
    more.push(await plan(name,method))
  }
  await load(lithium)
  await open()
  const six=[lithium,...more.slice(0,3),b,a]
  for(const i of six.slice(1)) await select(i)
  await page.fill('#em-project-search',more[3].id)
  assert.ok(await el('[data-em-project]').isDisabled())
  const large=await preview(six)
  assert.equal(await count('.em-table tr:first-child th[scope=col]'),7)
  await layout('six')
  await resize(768)
  await layout('tablet')
  await resize(320)
  await filter(shared)
  await press(control('detail'))
  await layout('six-narrow')
  await close()
  await resize(1380)
  assert.equal(large.projects[0].id,lithium.id)
  console.log('PASS project change, explicit click order, six real projects incl. Si, seventh disabled, tablet and narrow screen')

  // Error and scale injections below are local Playwright fixtures only.
  const url=base+'/api/projects/'+lithium.id+compare
  const stub=async body=>page.route(url,r=>r.fulfill({json:body}),{times:1})
  const compact=()=>({...large,projects:large.projects.map(pp=>({...pp,summary:{total:0,
    selected_valid:0,selected_invalid:0,selected:0,jcr:0,cas:0,saved:0,both:0,issues:[]}})),groups:[],
    counts:{records:0,groups:0,all:0,shared:0,no_doi:0,conflicts:0,invalid:0,partial:0}})
  const synthetic=async f=>{
    await open()
    for(const item of six.slice(1)) await select(item)
    await stub(f)
    await press(control('preview'))
  }
  await synthetic(compact())
  await seen('.em-empty')
  assert.equal(await count(control('review')),0)
  await close()
  const fixture=compact()
  const row={...large.groups[0].records[0],project:1,evidence_type:'unverified',coverage:'',sources:[],doi:'',
    cited_method:'',cited_basis:'',locator:'',relevance:'合成测试',scie:false,scie_source:'',scie_evidence:'',
    rankings:{jcr:[],cas:[]},eligible:{jcr:false,cas:false,saved:false},ordinary_only:false,method_verified:false,
    issues:[{code:'method',label:'缺方法',action:'测试',scope:'common'}]}
  fixture.counts.records=fixture.counts.groups=fixture.counts.no_doi=3000
  fixture.counts.invalid=1
  Object.assign(fixture.projects[0].summary,{total:3000,selected:1,selected_invalid:1})
  fixture.groups=Array.from({length:3000},(_,i)=>({id:i+1,doi:'',differences:[],records:[
    {...row,title:'合成条目 <img src=x> #'+(i+1),selected:i===2999,position:i+1}]}))
  await synthetic(fixture)
  await seen('#em-count')
  assert.equal(await count('[data-em-row]'),10)
  await click(control('page')+'[data-index="299"]')
  assert.equal(await count('[data-em-row="3000"]'),1)
  assert.equal(await count('#em-grid img'),0)
  await page.selectOption('#em-kind','missing')
  await page.selectOption('#em-issue','method')
  await press(metric('invalid'))
  assert.equal(await count('[data-em-row]'),1)
  assert.match(await page.innerText('#em-grid'),/已选失效/)
  assert.ok((await page.innerText('#em-grid')).includes('#3000'))
  await close()
  await synthetic({...large,projects:large.projects.slice().reverse()})
  await seen(control('refresh'))
  assert.equal(await count('[data-em-row]'),0)
  await close()
  await synthetic({...large,expires_in:1})
  await seen('#em-grid')
  await press(control('review'))
  await seen(control('refresh'))
  assert.equal(await count(control('download')),0)
  await close()

  let release
  const hold=new Promise(resolve=>{release=resolve})
  await open()
  await select(b)
  await page.route(url,async r=>{await hold;await r.fulfill({json:large}).catch(()=>{})},{times:1})
  const before=requests()
  await Promise.all([page.waitForRequest(url),el(control('preview')).evaluate(b=>{b.click();b.click()})])
  await seen('#em-main[aria-busy]')
  await close()
  await open()
  release()
  await page.waitForTimeout(100)
  assert.equal(requests(),before+1)
  assert.equal(await count('[data-em-row]'),0)
  assert.equal(await count('#em-total'),1)
  await close()
  assert.equal(zip.length,1)
  assert.deepEqual(await Promise.all(projects.map(read)),saved)
  console.log('PASS synthetic empty and 3,000 rows, filters, invalid selection, stale, timeout and cancelled late response')
}
