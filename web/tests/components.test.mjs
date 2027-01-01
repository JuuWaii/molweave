import test from 'node:test'
import assert from 'node:assert/strict'
import { draftXYZ } from '../assets/scene.js'
import { draftFrom, payload, inputView } from '../assets/model.js'
import { canRun, formatValue } from '../assets/pages.js'
import { resetSearch, changed, searchPayload, matches, evidenceView, canReview, reviewForm, doiURL, pmcURL } from '../assets/evidence.js'
import { esc, localURL } from '../assets/ui.js'

const text='3\ngeometry only\nO 0 0 0\nH 0.9572 0 0\nH -0.239 0.927 0'
const system={name:'水',role:'primary',format:'xyz',text,charge:0,multiplicity:1,fragments:[[1,2,3]]}
const project={name:'水',direction:'几何',solvent:'',systems:[system]}
const plan={id:'demo',ready:true,engines:['cp2k']}
const paper={id:'a',eligible:{jcr:true,cas:false},verified:true,rankings:{
  jcr:[{rank:'Q2',year:2025,source:'test-only',category:'test-only'}],
  cas:[{rank:'3',year:2025,source:'test-only',category:'test-only'}]}}
const p={...project,results:[],structures:[{}],plans:[plan],selected_plan_id:'demo',selected_literature_ids:[],literature:[paper]}

test('draft XYZ is conservative, one-based, and the original is preserved on submit',()=>{
  const d=draftXYZ(text)
  assert.equal(d.formula,'H2O')
  assert.deepEqual(d.bonds,[[1,2,1],[1,3,1]])
  assert.equal(draftXYZ(text.replace('0.9572','NaN')),undefined)
  assert.equal(draftXYZ(text+'\n'+text),undefined)
  assert.deepEqual(payload(draftFrom(project)),project)
})
test('description needs no charge, multiplicity or structure',()=>{
  const d=draftFrom()
  d.systems[0].name='周期聚合物'
  d.direction='表面性质'
  assert.deepEqual(payload(d).systems[0],{name:'周期聚合物',text:'',role:'primary',format:'description',charge:null,multiplicity:null,fragments:[]})
  d.systems[0].fragments='1，2 ｜ 3'
  assert.deepEqual(payload(d).systems[0].fragments,[[1,2],[3]])
  d.systems[0].fragments='0'
  assert.throws(()=>payload(d),/片段/)
  d.systems[0].multiplicity='0'
  assert.throws(()=>payload(d),/自旋/)
})
test('only explicitly supported local engine can be started with ready geometry and capability',()=>{
  const caps={cp2k:{available:true},gaussian:{available:true},vmd:{available:true},pymol:{available:true}}
  assert.ok(canRun(p,caps,'cp2k'))
  assert.ok(canRun(p,caps,'vmd'))
  assert.ok(canRun(p,caps,'pymol'))
  assert.ok(!canRun({...p,structures:[]},caps,'pymol'))
  assert.ok(!canRun(p,caps,'gaussian'))
  assert.ok(!canRun({...p,structures:[]},caps,'cp2k'))
  assert.ok(!canRun({...p,plans:[{...plan,ready:false}]},caps,'vmd'))
  assert.ok(!canRun(p,{},'cp2k'))
})
test('no crossing JCR/CAS, rank, eligibility or evidence boundaries',()=>{
  const s=resetSearch(p)
  assert.equal(changed(p,s),false)
  s.ids.add('a')
  assert.deepEqual(searchPayload(p,s),{ids:['a'],scheme:'jcr',ranks:['Q1','Q2']})
  assert.equal(changed(p,s),true)
  assert.equal(matches({...paper,verified:false},s),false)
  assert.equal(matches({...paper,plan_id:'other'},s),false)
  for(const field of ['scie','method_verified','metadata_verified','in_window']) {
    assert.equal(matches({...paper,[field]:false},s),false)
  }
  s.byScheme.jcr=['Q1']
  assert.equal(matches(paper,s),false)
  s.scheme='cas'
  assert.deepEqual(searchPayload(p,s).ids,[])
  const row={rank:'1',year:2025,source:'test-only',category:'test-only'}
  const match=r=>matches({...paper,eligible:{cas:true},rankings:{cas:[r]}},s)
  assert.ok(match(row))
  assert.ok(!match({...row,year:2026}))
  assert.ok(!match({...row,source:''}))
})
test('preview of large input is bounded without modifying the submitted geometry',()=>{
  const coordinates=Array.from({length:10001},(_,i)=>'C '+i+' 0 0').join('\n')
  const d=draftFrom(project)
  d.systems[0].text='10001\nlarge test\n'+coordinates
  assert.equal(draftXYZ(d.systems[0].text),undefined)
  assert.equal(payload(d).systems[0].text,d.systems[0].text)
  d.systems[0].text='10000\nlarge test\n'+coordinates.slice(0,coordinates.lastIndexOf('\n'))
  const preview=draftXYZ(d.systems[0].text)
  assert.equal(preview.atoms.length,10000)
  assert.equal(preview.bonds.length,0)
})
test('article review needs full metadata, cannot override verified steps or edit identifiers',()=>{
  const ref={id:'a',title:'test',journal:'test-only',volume:'4',pages:'7-11',authors:['test'],year:2025,
    in_window:true,date:'2025-12-10',method_verified:false,plan_id:'demo',doi:'10.0000/test-only'}
  assert.ok(canReview(ref))
  for(const diff of [{volume:''},{metadata_incomplete:true},{authors:[]},{pages:''},{in_window:false},
    {date:'2025-12'},{plan_id:'clarify-test'},{doi:'unavailable'},{user_review:{}},{method_verified:true}]) {
    assert.ok(!canReview({...ref,...diff}),JSON.stringify(diff))
  }
  const form=reviewForm(ref,plan,0)
  assert.doesNotMatch(form,/name="(doi|reference_id|plan_id|scie|rank)"/)
  assert.match(form,/name="confirmed" type="checkbox" required/)
})
test('only canonical DOI and public PMC identifiers become links',()=>{
  const doi='10.1234/A+b(7).c'
  assert.equal(doiURL(doi),'https://doi.org/'+doi)
  for(const bad of ['10.1/test','https://doi.org/10.1234/example','10.1234//a','10.1234/../x',
    '10.1234/%2e%2e/b','10.1234/abc?x','10.1234/a#b','10.1234/a\nb','10.1234/not valid',null]) {
    assert.equal(doiURL(bad),'')
  }
  const fake={...paper,doi,metadata_verified:true,pmcid:'PMC1234567',url:'https://example.invalid/paper',
    full_text_url:'https://example.invalid/redirect',scie_source:'https://example.invalid/index'}
  assert.equal(pmcURL(fake),'https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/')
  for(const diff of [{pmcid:'PMC123/evil'},{pmcid:'PMC0'},{metadata_verified:false},{user_review:{}}]) {
    assert.equal(pmcURL({...fake,...diff}),'')
  }
  const markup=evidenceView({project:{...p,literature:[fake]},search:resetSearch(p)})
  assert.doesNotMatch(markup,/href="https:\/\/example.invalid/)
  assert.equal(markup.match(/target="_blank" rel="noopener noreferrer"/g)?.length,2)
})
test('eight significant digits without rounding tiny values to zero',()=>{
  assert.equal(formatValue(-152.56344312780482),'-152.56344')
  assert.equal(formatValue(1.23456789543e-15),'1.2345679e-15')
  assert.equal(formatValue(-0.000003),'-3e-6')
  assert.equal(formatValue(0.0001),'0.0001')
  assert.equal(formatValue(Number.MIN_VALUE),'5e-324')
  assert.equal(formatValue(0),'0')
  assert.equal(formatValue(12),'12')
})
test('user and candidate data are text, downloads are local',()=>{
  const attack='</textarea><img src=x onerror=alert(1)>'
  assert.ok(!esc(attack).includes('<'))
  const d=draftFrom(project);d.systems[0].text=attack
  assert.ok(!inputView({draft:d,active:0}).includes(attack))
  const bad={...p,literature:[{...paper,title:attack}]}
  assert.ok(!evidenceView({project:bad,search:resetSearch(bad)}).includes(attack))
  globalThis.location={origin:'http://127.0.0.1:8765'}
  assert.equal(localURL('/api/file'),location.origin+'/api/file')
  for(const u of ['javascript:alert(1)','blob:http://127.0.0.1:8765/f','//example.net/a','https://example.net']) assert.equal(localURL(u),'')
})

import { fragmentGroups, structureFormat } from '../assets/model.js'
import { atomRows, atomicTable, planStatus } from '../assets/pages.js'
import { dateRange, queryDraft, searchOptions, checkTarget, official } from '../assets/discovery.js'
import { decodeBibliography, filterTitle, libraryForm, readLibraryFilter, libraryMatches, libraryIds, libraryChanged, importForm } from '../assets/library.js'
import { candidatePanel } from '../assets/evidence.js'

test('compact fragment ranges preserve order and reject repetition and unbounded input',()=>{
  assert.deepEqual(fragmentGroups('1-3 | 5,7，4','sample'),[[1,2,3],[5,7,4]])
  for(const text of ['2 | 2','1-3 | 2-4','0-2','4-2','1-100001','1||3','1e6','1-4.2']) {
    assert.throws(()=>fragmentGroups(text,'sample'))
  }
  assert.equal(structureFormat('POSCAR'),'poscar')
  assert.equal(structureFormat('abc.SMI'),'smiles')
  assert.equal(structureFormat('bad.dat',null),null)
})
test('xTB charts require complete, finite same-system arrays and a successful calculation',()=>{
  const project={...p,structures:[{id:'s1',atoms:[{element:'Li'},{element:'O'}]}]}
  const result={engine:'xtb',system_id:'s1',status:'success',atom_count:2,force_vectors_au:[[0,0,0],[3,4,0]],atomic_charges_e:[1,-1]}
  const rows=atomRows(result,project)
  assert.equal(rows[1].force,5)
  assert.match(atomicTable(rows,'force'),/<tbody><tr><th scope="row">2 O/)
  for(const diff of [{system_id:'s2'},{atom_count:3},{status:'failed'},{engine:'cp2k'},
    {force_vectors_au:[[0,NaN,1],[0,1,2]]},{atomic_charges_e:[1]}]) {
    assert.deepEqual(atomRows({...result,...diff},project),[])
  }
  assert.equal(planStatus(project,plan,{vmd:{available:true}}),'需外部环境')
  assert.equal(planStatus(project,{...plan,ready:false},{cp2k:{available:true}}),'仅规划')
})
test('search date presets handle leap day, all years and invalid custom dates',()=>{
  assert.deepEqual(dateRange('all','2024-02-29'),{date_from:'1000-01-01',date_to:'2024-02-29'})
  assert.equal(dateRange('1y','2024-02-29').date_from,'2023-02-28')
  assert.equal(dateRange('10y','2026-12-31').date_from,'2016-12-31')
  const draft=queryDraft({terms:['test term','测试词']})
  assert.deepEqual(searchOptions(draft).terms,['test term','测试词'])
  for(const bad of [{text:''},{text:'term\n'.repeat(13)},{limit:51},{limit:1.1},{sources:[]},
    {period:'custom',date_to:''},{date_from:'2026-05-01',date_to:'2025-01-01'}]) {
    assert.throws(()=>searchOptions({...draft,...bad}))
  }
})
test('official credentials require matching capability, fixed provider, HTTPS host and model',()=>{
  const cap={provider:'deepseek',local:false,has_key:false,endpoint:'https://api.deepseek.com/v1/chat/completions',
    available:true,model:'deepseek-flash'}
  const preview={...cap,messages:[{role:'user',content:'test'}],preview_id:'test'}
  assert.ok(official(cap))
  checkTarget(cap,preview)
  for(const endpoint of ['http://api.deepseek.com/v1','https://api.deepseek.com.example.invalid/',
    'https://api.deepseek.com:8080/v1','https://a@api.deepseek.com/v1','']) {
    assert.ok(!official({...cap,endpoint}))
    assert.throws(()=>checkTarget(cap,{...preview,endpoint}))
  }
  assert.ok(!official({...cap,provider:'custom'}))
  assert.throws(()=>checkTarget(cap,{...preview,model:'changed'}))
  assert.throws(()=>checkTarget(cap,{...preview,provider:'custom'}))
})
test('ordinary bibliography allows historical and unranked records without qualifying a strict citation',()=>{
  const record={...paper,id:'old',eligible:{jcr:false,cas:false},verified:false,language:'zh',domestic:true,document_type:'review',
    sources:['cnki','vip'],date:'2010',journal:'示例',bibliography_exportable:true,plan_id:'demo',candidate_exportable:true,
    rankings:{jcr:[{rank:'Q4',year:2024,category:'test',source:'test'}],cas:[{rank:'3',year:2025,category:'test',source:'test'}]}}
  const project={...p,literature:[record,{...paper,id:'missing'}],selected_bibliography_ids:[]}
  const s=resetSearch(project)
  s.library.ids=new Set(['old','missing'])
  assert.deepEqual(libraryIds(project,s.library),['old'])
  assert.deepEqual(libraryIds({...project,selected_plan_id:'other'},s.library),[])
  assert.ok(libraryChanged(project,s.library))
  assert.ok(!changed(project,s))
  assert.ok(!matches(record,s))
  assert.ok(libraryMatches(record,{period:'all',language:'zh',domestic:'true',sources:['vip'],type:'review',journal:'示',
    scheme:'jcr',ranks:['Q4']}))
  assert.ok(libraryMatches(record,{period:'custom',date_from:'2010-05-10',date_to:'2010-12-01',scheme:'cas',ranks:['3']}))
  assert.ok(!libraryMatches(record,{period:'2y'},'2026-01-01'))
  assert.ok(!libraryMatches(record,{scheme:'cas',ranks:['Q4']}))
  assert.ok(!libraryMatches({...record,domestic:null},{domestic:'false'}))
  assert.ok(libraryMatches({...record,rankings:{}},{scheme:'cas',ranks:['unknown']}))
  assert.doesNotMatch(candidatePanel({...p,literature:[{...record,verified:true}]}),/data-ext=/)
  assert.match(candidatePanel(project),/data-ext="enw"/)
})
test('UTF-8, GB18030 and BOM UTF-16 import is local and portal links are fixed',()=>{
  assert.equal(decodeBibliography(Uint8Array.from([0xd6,0xd0,0xce,0xc4])).text,'中文')
  assert.equal(decodeBibliography(new TextEncoder().encode('中文')).text,'中文')
  assert.equal(decodeBibliography(Uint8Array.from([0xff,0xfe,0x2d,0x4e])).text,'中')
  assert.throws(()=>decodeBibliography(Uint8Array.from([0])))
  const form=importForm()
  assert.equal(form.match(/rel="noopener noreferrer" referrerpolicy="no-referrer"/g).length,4)
  assert.ok(form.includes('https://opaj.napstic.cn/periodicals'))
  assert.ok(!form.includes('?'))
})

import { batchRequest, representativeFile, displayFrames, validPreview, completeBatch, comparisonHTML } from '../assets/batch.js'
import { initialFigure } from '../assets/pages.js'
import { journalTerms, validDoiPreview, queryPreview } from '../assets/discovery.js'
import { canInterpret, verifyResultPreview, resultSummary } from '../assets/result-ai.js'

test('XYZ display is bounded and never replaces the original request',()=>{
  const raw=text+'\r\n\r\n'+text+'\n'
  assert.deepEqual(displayFrames(raw).map(g=>g.formula),['H2O','H2O'])
  assert.deepEqual(displayFrames((text+'\n').repeat(9)),[])
  assert.deepEqual(displayFrames(raw+'trailing'),[])
  const model={...p,selected_plan_id:'xtb-gfn2'}
  const req=batchRequest(model,null,raw)
  assert.deepEqual(req,{plan_id:'xtb-gfn2',source:'xyz',text:raw})
  assert.throws(()=>batchRequest(model,null,' '.repeat(5)))
  assert.throws(()=>batchRequest(model,null,'a'.repeat(1000001)))
  const view={preview_id:'test',source:'xyz',plan_id:'xtb-gfn2',system_id:'s1',method:'GFN2-xTB',multiplicity:1,
    atom_count:3,frame_count:2,available_count:2,indices:[1,2],charge:0,total_atoms:6,timeout:600,sha256:'a'.repeat(64)}
  assert.ok(validPreview(view,req))
  for(const bad of [{timeout:601},{total_atoms:5},{indices:[2,1]},{indices:[1,1]},{atom_count:1},{sha256:''},{multiplicity:2}]){
    assert.ok(!validPreview({...view,...bad},req))
  }
})
test('existing RDKit and partial sampling records only reuse their own retained representatives',()=>{
  const r={plan_id:'rdkit-conformers',engine:'rdkit',source:'rdkit',system_id:'s1',status:'success',
    run_id:'123456abcdef',values:[{label:'代表构象数',value:3}]}
  const f={run_id:r.run_id,scope:'result',system_id:'s1',path:'results/'+r.run_id+'/output/s1-conformers.xyz'}
  const project={...p,selected_plan_id:r.plan_id,files:[f],results:[r]}
  assert.equal(representativeFile(project,r),f)
  const base={plan_id:r.plan_id,source:'rdkit',source_run_id:r.run_id}
  assert.deepEqual(batchRequest(project,r,''),base)
  assert.deepEqual(batchRequest(project,r,'2，1'),{...base,indices:[2,1]})
  const partial={...r,status:'partial',representative_count:2}
  assert.equal(representativeFile({...project,results:[partial]},partial),f)
  for(const invalid of ['1','1,1','0,2','01,2','2,-1','4,1','2.0,1','2,<i>']) assert.throws(()=>batchRequest(project,r,invalid))
  for(const invalid of [{representative_count:1},{source:'import'},{status:'failed'},{run_id:'other'},{comparison:true}])
    assert.throws(()=>batchRequest(project,{...r,...invalid},'1,2'))
  for(const invalid of [{files:[f,f]},{results:[r,r]},{files:[{...f,path:'s1-conformers.xyz'}]},{systems:[system,system]}])
    assert.throws(()=>batchRequest({...project,...invalid},r,'1,2'))
})
// Synthetic scalars solely for UI admission and formatting tests.
const batchSummary={engine:'xtb-batch',status:'success',method:'GFN2-xTB',basis:'内置参数化原子轨道',
  medium:'gas',geometry:'fixed',charge:0,multiplicity:1,atom_count:3,frame_count:2,success_count:2,complete:true,
  batch_source:'xyz',lowest_frame:1,spread_kj_mol:2.62549964,
  units:{charge:'e',energy_eh:'Eh',relative_kj_mol:'kJ/mol',max_force_eh_bohr:'Eh/bohr',spread_kj_mol:'kJ/mol'},
  limitations:['<text>'],
  frames:[{frame_index:1,source_index:1,status:'success',energy_eh:-1,relative_kj_mol:0,max_force_eh_bohr:1e-10},
    {frame_index:2,source_index:2,status:'success',energy_eh:-.999,relative_kj_mol:2.62549964,max_force_eh_bohr:.01}]}
const batchRecord={...batchSummary,run_id:'123456789abc',plan_id:'xtb-gfn2',calculation_plan_id:'xtb-gfn2',
  source:'xtb-batch',system_id:'s1'}
const batchProject={...p,selected_plan_id:'xtb-gfn2',results:[batchRecord],figures:[{},batchRecord,batchRecord]}
test('only a complete batch can provide a minimum, relative energy plot and AI result',()=>{
  assert.ok(completeBatch(batchRecord))
  assert.equal(initialFigure(batchProject),1)
  assert.match(comparisonHTML(batchRecord,formatValue),/1e-10/)
  const failed={...batchRecord,complete:false,status:'failed',success_count:1,
    frames:[batchRecord.frames[0],{...batchRecord.frames[1],status:'failed',summary:'<test>未收敛'}]}
  assert.ok(!completeBatch(failed))
  assert.ok(!canInterpret(batchProject,failed))
  const output=comparisonHTML(failed,formatValue)
  assert.match(output,/&lt;test&gt;未收敛/)
  assert.doesNotMatch(output,/ΔE|class="minimum"|本批最低|-0.999/)
  for(const bad of [{lowest_frame:2},{frame_count:1},{frames:[...failed.frames]},{success_count:0}])
    assert.ok(!completeBatch({...batchRecord,...bad}))
})
test('result AI requires the selected internal run, matching numerical fields and displayed outbound payload',()=>{
  const view=s=>({mode:'result',run_id:batchRecord.run_id,result_summary:s,
    messages:[{role:'user',content:JSON.stringify({result_summary:s,evidence:[]})}]})
  const check=data=>verifyResultPreview(batchProject,batchRecord,data)
  check(view(batchSummary))
  assert.match(resultSummary(batchSummary),/&lt;text&gt;/)
  assert.match(resultSummary(batchSummary),/2\.62549964 kJ\/mol/)
  for(const bad of [{plan_id:'wrong'},{source:'import'},{status:'partial'},{comparison:true},{converged:false}])
    assert.ok(!canInterpret(batchProject,{...batchRecord,...bad}))
  assert.ok(!canInterpret({...batchProject,results:[batchRecord,batchRecord]},batchRecord))
  for(const bad of [{run_id:'another'},{mode:'plan'},{messages:[{role:'user',content:'{}'}]}])
    assert.throws(()=>check({...view(batchSummary),...bad}))
  for(const bad of [{units:{}},{charge:1},{geometry:'optimized'},{log:'private'},{frames:[]},
    {frames:[batchSummary.frames[0],{...batchSummary.frames[1],energy_eh:-.975}]}])
    assert.throws(()=>check(view({...batchSummary,...bad})))
  assert.throws(()=>verifyResultPreview(batchProject,null,view(batchSummary)))
  verifyResultPreview(batchProject,null,{mode:'plan'})
})
test('catalog toggles one term, previews actual shared sources and only accepts exact Crossref DOI paths',()=>{
  const item={name:'测试期刊',issn:'0000-0000'}
  assert.equal(journalTerms('氢键',item),'氢键\n测试期刊')
  assert.equal(journalTerms('氢键\n测试期刊',item),'氢键')
  assert.throws(()=>journalTerms('a\n'.repeat(12),item))
  const ui=queryPreview({terms:['氢键'],date_from:'1000-01-01',date_to:'2026-12-22',limit:1,
    sources:['cn_crossref'],queries:[{source:'cn_crossref',issns:[item.issn],
      endpoint:'https://api.crossref.org/works',params:{'query.title':'<tag>'}}]},[item,{name:'unused'}])
  assert.match(ui,/测试期刊/)
  assert.match(ui,/api\.crossref\.org/)
  assert.match(ui,/不限起始年份/)
  assert.doesNotMatch(ui,/<tag>/)
  const doi='10.5555/test(1)'
  const target='https://api.crossref.org/works/10.5555/test%281%29'
  const preview=endpoint=>({preview_id:'test',dois:[doi],queries:[{source:'crossref',doi,endpoint,query:'GET '+endpoint}]})
  assert.ok(validDoiPreview(preview(target)))
  for(const url of [target+'?query=bad',target+'#hash',target.replace('api.','evil@api.'),
    target.replace('api.','other.'),target.replace('test','another'),target.replace('/works/','/other/')])
    assert.ok(!validDoiPreview(preview(url)))
})

test('Han characters in a title say nothing about language or journal origin',()=>{
  const records=Array.from({length:6},(_,i)=>({title:'锂离子 · 示例 '+i,language:'unknown',domestic:true,
    sources:['cn_crossref'],year:2025,rankings:{jcr:[]}}))
  const before=structuredClone(records)
  const criteria={titleHan:true,keyword:'  锂离子 ',domestic:'true',sources:['cn_crossref'],
    period:'custom',date_from:'2025-01-01',date_to:'2025-12-31',scheme:'jcr',ranks:['unknown']}
  assert.equal(records.filter(r=>libraryMatches(r,criteria)).length,6)
  assert.equal(records.filter(r=>libraryMatches(r,{...criteria,language:'zh'})).length,0)
  for(const change of [{domestic:'unknown'},{ranks:['Q2']},{sources:['cnjournals']},{date_from:'2026-01-01'}])
    assert.equal(records.filter(r=>libraryMatches(r,{...criteria,...change})).length,0)
  assert.deepEqual(records,before)
  assert.ok(libraryMatches({title:'Li-ion 𠀀',language:'en',domestic:false},{titleHan:true,language:'en',domestic:'false'}))
  assert.ok(libraryMatches({title:'配位'},{titleHan:true,language:'unknown',domestic:'unknown'}))
  assert.ok(!libraryMatches({title:'Li-ion （α）',language:'zh',domestic:true,authors:['张三']},{titleHan:true}))
  assert.ok(!libraryMatches({},{titleHan:true}))
})
test('local keyword is one literal substring in title, individual author or DOI with safe filter summary and reset',()=>{
  const record={title:'Na+ Complex （结构）',authors:['Test, A','B. Baker'],doi:'10.5555/TEST-a',
    journal:'Other journal',relevance:'unrelated evidence'}
  for(const keyword of ['  nA+ cOM  ','BAke','  5555/test-A','结构','   ']) assert.ok(libraryMatches(record,{keyword}))
  for(const keyword of ['other journal','unrelated','a b.','.*','10.5555/TEST-b']) assert.ok(!libraryMatches(record,{keyword}))
  assert.ok(!libraryMatches({},{keyword:'missing'}))
  const input=new FormData()
  input.set('keyword','  <tag> a&B  ')
  input.set('titleHan','on')
  input.set('language','unknown')
  const filter=readLibraryFilter(input)
  assert.equal(filter.keyword,'<tag> a&B')
  assert.equal(filter.titleHan,true)
  assert.match(filterTitle(filter),/关键词「<tag> a&B」 · 题名含汉字 · 全文语种未知/)
  const form=libraryForm(p,filter)
  assert.match(form,/value="&lt;tag&gt; a&amp;B"/)
  assert.match(form,/name="titleHan" checked/)
  const empty=readLibraryFilter(new FormData())
  assert.ok(!empty.titleHan&&!empty.keyword)
  assert.equal(filterTitle(empty),filterTitle({}))
  assert.doesNotMatch(libraryForm(p,{}),/name="titleHan" checked/)
})

import { checkRelaxPreview, convergedRelax, relaxReport, relaxRequest } from '../assets/relax.js'
import { bookFields, curatedCard, editable, fieldRequest, validComparisonPreview } from '../assets/curation.js'
import { ordinaryRecords } from '../assets/library.js'

test('a relaxation preview binds the start, parent frame, electronic state and budget',()=>{
  const base={...batchProject,structures:[draftXYZ(text)]}
  const request=relaxRequest(base,null,80)
  assert.deepEqual(request,{plan_id:'xtb-gfn2',source:'structure',max_steps:80})
  const view={...request,preview_id:'test',system_id:'s1',charge:0,multiplicity:1,method:'GFN2-xTB',atom_count:3,
    xyz:text,sha256:'a'.repeat(64),source_sha256:'b'.repeat(64),max_evaluations:161,timeout:600,force_threshold_eh_bohr:.0005}
  assert.equal(checkRelaxPreview(base,null,request,view).atoms.length,3)
  for(const changes of [{charge:1},{multiplicity:3},{xyz:text.replace('H','C')},{atom_count:4},{frame_index:1},
    {max_steps:90},{max_evaluations:162},{timeout:601},{force_threshold_eh_bohr:.001},{sha256:'unknown'}])
    assert.throws(()=>checkRelaxPreview(base,null,request,{...view,...changes}))
  for(const steps of [0,1.5,121,NaN]) assert.throws(()=>relaxRequest(base,null,steps))
  for(const changes of [{structures:[{atoms:Array(97)}]},{structures:[{...base.structures[0],cell:[1,2,3]}]},
    {systems:[system,system]},{systems:[{...system,multiplicity:3}]}])
    assert.throws(()=>relaxRequest({...base,...changes},null,1))
  const plan_id='rdkit-conformers'
  const batch={...batchRecord,plan_id,batch_source:'rdkit',input_sha256:view.source_sha256,
    frames:batchRecord.frames.map((f,i)=>({...f,source_index:2-i,frame_sha256:i?'c'.repeat(64):view.sha256}))}
  const parent={...base,selected_plan_id:plan_id,results:[batch]}
  assert.throws(()=>relaxRequest(parent,null,80))
  for(const frame of [0,3]) assert.throws(()=>relaxRequest(parent,batch,80,frame))
  assert.throws(()=>relaxRequest(parent,{...batch,complete:false},80,1))
  const body=relaxRequest(parent,batch,80,1)
  assert.deepEqual(body,{plan_id,source:'batch',max_steps:80,source_run_id:batch.run_id,frame_index:1})
  const selected={...view,...body,source_index:2}
  assert.ok(checkRelaxPreview(parent,batch,body,selected))
  for(const changes of [{frame_index:2},{source_index:1},{source_run_id:'other'},{sha256:'c'.repeat(64)}])
    assert.throws(()=>checkRelaxPreview(parent,batch,body,{...selected,...changes}))
})

// Synthetic record to exercise admission, fail-closed labeling and payload checks.
const relaxed={engine:'xtb-relax',source:'xtb-relax',plan_id:'xtb-gfn2',calculation_plan_id:'xtb-relax',system_id:'s1',
  run_id:'relax-test-run',method:'GFN2-xTB',basis:'test',optimizer:'L-BFGS',timeout:600,charge:0,multiplicity:1,atom_count:3,
  status:'success',termination:'converged',geometry_converged:true,electronic_converged:true,force_threshold_eh_bohr:.0005,
  steps:1,max_steps:80,evaluations:3,max_evaluations:161,initial_energy_eh:-.999,final_energy_eh:-1,delta_kj_mol:-2.62549963948,
  initial_max_force_eh_bohr:.1,max_force_eh_bohr:.0005,relaxed_sha256:'d'.repeat(64),
  history:[{step:0,energy_eh:-.999,max_force_eh_bohr:.1},{step:1,energy_eh:-1,max_force_eh_bohr:.0005}]}
const withRelax={...batchProject,results:[relaxed],files:[{path:'results/relax-test-run/xtb-relax/analysis/relaxed.xyz',
  sha256:relaxed.relaxed_sha256,run_id:relaxed.run_id}]}
test('failed or inconsistent optimizations are never offered as converged geometry or AI inputs',()=>{
  const render=(r,p=withRelax)=>relaxReport(p,r,0,formatValue,()=>'',0)
  assert.ok(convergedRelax(relaxed)&&canInterpret(withRelax,relaxed))
  assert.match(render(relaxed),/relaxUse/)
  assert.doesNotMatch(render(relaxed,{...withRelax,files:[]}),/relaxUse/)
  for(const changes of [{status:'failed'},{termination:'step_limit'},{electronic_converged:false},{geometry_converged:false},
    {steps:2},{delta_kj_mol:0},{initial_max_force_eh_bohr:0},{history:[]},{history:[null,null]},
    {max_force_eh_bohr:.0006,history:[relaxed.history[0],{...relaxed.history[1],max_force_eh_bohr:.0006}]}]){
    const r={...relaxed,...changes}
    assert.ok(!convergedRelax(r)&&!canInterpret(withRelax,r))
    assert.match(render(r),/未收敛/)
    assert.doesNotMatch(render(r),/relaxUse/)
  }
})
test('relaxation summaries disclose no coordinates, metadata or method evidence and exclude minima claims',()=>{
  const pick=keys=>Object.fromEntries(keys.map(k=>[k,relaxed[k]]))
  const summary={...pick(['engine','method','basis','status','atom_count','charge','multiplicity','steps','evaluations',
    'initial_energy_eh','final_energy_eh','delta_kj_mol','initial_max_force_eh_bohr','max_force_eh_bohr',
    'force_threshold_eh_bohr','electronic_converged','geometry_converged']),minimum_verified:false,
    geometry:'relaxed',medium:'gas',limitations:['test'],units:{charge:'e',initial_energy_eh:'Eh',final_energy_eh:'Eh',
      delta_kj_mol:'kJ/mol',initial_max_force_eh_bohr:'Eh/bohr',max_force_eh_bohr:'Eh/bohr',force_threshold_eh_bohr:'Eh/bohr'}}
  const verify=(fields={},payload={})=>{
    const result_summary={...summary,...fields}
    const content=JSON.stringify({evidence:[],result_summary,...payload})
    verifyResultPreview(withRelax,relaxed,{mode:'result',run_id:relaxed.run_id,result_summary,evidence_ids:[],messages:[{role:'user',content}]})
  }
  verify()
  for(const fields of [{minimum_verified:true},{xyz:text},{delta_kj_mol:0},{units:{...summary.units,delta_kj_mol:'eV'}}])
    assert.throws(()=>verify(fields))
  for(const bad of [{system:{name:'test'}},{evidence:['bad']},{project_id:'test'}]) assert.throws(()=>verify({},bad))
})
test('a comparison requires both approved DOI authorities and the original DOI',()=>{
  const doi='10.5555/test'
  const sources=['crossref','openalex']
  const queries=sources.map(source=>{
    const endpoint=`https://api.${source}.org/works/${source==='openalex'?'doi:':''}${doi}`
    return {endpoint,source,doi,query:'GET '+endpoint}
  })
  const preview={preview_id:'test',doi,sources,queries}
  assert.ok(validComparisonPreview(preview,doi))
  assert.ok(validDoiPreview({...preview,dois:[doi],queries:[queries[1]],sources:['openalex']},'openalex'))
  assert.ok(!validComparisonPreview(preview,doi+'1'))
  for(const q of [queries[0],{...queries[1],url:'https://example.invalid'},{...queries[1],query:'POST'},
    {...queries[1],endpoint:queries[1].endpoint+'?x=1'},{...queries[1],doi:doi+'2'}])
    assert.ok(!validComparisonPreview({...preview,queries:[queries[0],q]},doi))
})
test('manual fields preserve name order, remove extraneous fields and escape all source data',()=>{
  const r={title:'<injected>',id:'id',authors:['模拟乙','模拟甲'],year:2002,issns:['0000-0000']}
  const clean=fieldRequest({...bookFields(r),verified:true,keywords:' 示例 \n \nexample'})
  assert.equal(clean.date,'2002')
  assert.equal(clean.issn,'0000-0000')
  assert.deepEqual(clean.authors,r.authors)
  assert.deepEqual(clean.keywords,['示例','example'])
  assert.ok(!('verified' in clean||'id' in clean))
  assert.ok(editable(r))
  for(const flags of [{verified:true},{method_verified:true},{builtin:true},{sources:['builtin']},
    {user_review:{}},{source_records:[{source:'builtin'}]},{curation:{kind:'manual'}}])
    assert.ok(!editable({...r,...flags}))
  const card=curatedCard({...r,curation:{kind:'corrected',original:r,basis:'<private>',options:[{source:'crossref',record:r}]}},1)
  assert.match(card,/&lt;private&gt;/)
  assert.doesNotMatch(card,/<private>|<injected>/)
})
test('a corrected copy hides its candidate only in the matching general library, with no implicit selection',()=>{
  const source={id:'candidate',plan_id:'demo',bibliography_exportable:true}
  const copy={...source,id:'bib-copy',curation:{kind:'corrected',reference_id:source.id}}
  const mixed={...p,literature:[paper,source],curated:[copy,{...copy,id:'bib-other',plan_id:'other'}]}
  const s=resetSearch(mixed)
  assert.deepEqual(ordinaryRecords(mixed),[paper,copy])
  assert.deepEqual(libraryIds(mixed,s.library),[])
  s.library.ids=s.ids=new Set([source.id,copy.id,'bib-other',paper.id])
  assert.deepEqual(libraryIds(mixed,s.library),[copy.id])
  assert.deepEqual(searchPayload(mixed,s).ids,[paper.id])
  assert.deepEqual(ordinaryRecords({...mixed,curated:[]}),[paper,source])
  assert.deepEqual(mixed.literature,[paper,source])
})

import { frequencyEngine, frequencySource, checkFrequencyPreview, modeCounts, completeFrequencies,
  checkTrajectory, checkDisplacement, waveNumber } from '../assets/vibrations.js'
import { journalMatch, journalLanguages, doajInfo } from '../assets/catalog.js'
import { matchesProvider } from '../assets/discovery.js'
import { switchPrompt } from '../assets/switch.js'

// Synthetic check cases exercise count overlap and UI guards. These are not experimental data.
const modes=[[-50,-49,true],[80,81,true],[1800,1800,false]].map(([f,g,uncertain],i)=>({
  index:i+1,frequency_cm1:f,check_frequency_cm1:g,delta_cm1:Math.abs(f-g),uncertain}))
const freqRow={engine:frequencyEngine,source:frequencyEngine,calculation_plan_id:frequencyEngine,
  run_id:'test-frequencies',source_run_id:relaxed.run_id,plan_id:relaxed.plan_id,method:'GFN2-xTB',basis:'test',
  system_id:'s1',atom_count:3,charge:0,multiplicity:1,status:'success',termination:'completed',electronic_converged:true,
  geometry_sha256:relaxed.relaxed_sha256,energy_eh:-1,max_force_eh_bohr:.0004,force_threshold_eh_bohr:.0005,
  source_max_force_eh_bohr:relaxed.max_force_eh_bohr,steps_angstrom:[.005,.01],evaluations:37,max_evaluations:37,
  timeout:600,linear:false,rigid_modes:6,modes,...modeCounts(modes)}
const freqProject={...withRelax,structures:[draftXYZ(text)],results:[relaxed,freqRow]}
test('frequency budget and eligibility are bound to one valid relaxation',()=>{
  const v={...freqRow,preview_id:'preview',xyz:text,sha256:relaxed.relaxed_sha256,max_force_eh_bohr:relaxed.max_force_eh_bohr}
  assert.ok(frequencySource(freqProject,relaxed))
  assert.equal(checkFrequencyPreview(freqProject,relaxed,v).atoms.length,3)
  for(const changes of [{max_evaluations:36},{steps_angstrom:[.01,.005]},{timeout:601},{source_run_id:'other'},
    {charge:1},{xyz:text.replace('O 0','N 0')},{sha256:'1'.repeat(64)},{force_threshold_eh_bohr:.1}])
    assert.throws(()=>checkFrequencyPreview(freqProject,relaxed,{...v,...changes}))
  for(const changes of [{results:[relaxed,relaxed]},{systems:[system,system]},{selected_plan_id:'other'},
    {structures:[{...draftXYZ(text),periodic:true}]},{systems:[{...system,multiplicity:3}]}])
    assert.equal(frequencySource({...freqProject,...changes},relaxed),false)
})
test('only consistent, complete spectra expose actions, with overlapping low and negative counts',()=>{
  assert.deepEqual(modeCounts(modes),{mode_count:3,negative_count:1,low_count:2,low_negative_count:1,uncertain_count:2})
  assert.equal(waveNumber(-.00012),'-1.20e-4')
  assert.ok(completeFrequencies(freqProject,freqRow)&&canInterpret(freqProject,freqRow))
  for(const changes of [{status:'failed'},{termination:'force_limit'},{electronic_converged:false},{evaluations:33},
    {energy_eh:null},{max_force_eh_bohr:.001},{source_max_force_eh_bohr:0},{source_run_id:'other'},{geometry_sha256:'other'},
    {linear:true},{mode_count:2},{modes:[null,...modes.slice(1)]},{low_count:0},{uncertain_count:1},
    {modes:[{...modes[0],uncertain:false},...modes.slice(1)]},{modes:[{...modes[0],delta_cm1:5},...modes.slice(1)]}]){
    const r={...freqRow,...changes},p={...freqProject,results:[relaxed,r]}
    assert.ok(!completeFrequencies(p,r)&&!canInterpret(p,r))
  }
})
test('mode preview checks atom order, endpoints, internal frames and signed draft provenance',()=>{
  const m=modes[0],row=x=>text.replace('O 0 0 0',`O ${x} 0 0`)
  const xyz=[-.1,-.05,0,.05,.1].map(row)
  const v={...m,mode_index:1,xyz:text,image_base64:'iVBORw0KGgoAAA==',trajectory_xyz:xyz.join('\n')}
  const {frames}=checkTrajectory(freqProject,m,v)
  for(const trajectory of [xyz.slice(1),[xyz[0],xyz[3],xyz[2],xyz[1],xyz[4]],[row(-.09),text,xyz[4]],
    [xyz[0],text.replace('O 0','N 0'),xyz[4]]])
    assert.throws(()=>checkTrajectory(freqProject,m,{...v,trajectory_xyz:trajectory.join('\n')}))
  for(const sign of [-1,1]){
    const draft={...freqRow,...v,sign,preview_id:'preview',sha256:'a'.repeat(64),max_displacement_angstrom:.1,xyz:row(.1*sign)}
    checkDisplacement(freqProject,freqRow,m,frames,sign,draft)
    for(const changes of [{xyz:row(-.1*sign)},{run_id:'other'},{sign:-sign},{mode_index:2},{charge:1},{geometry_sha256:'other'}])
      assert.throws(()=>checkDisplacement(freqProject,freqRow,m,frames,sign,{...draft,...changes}))
  }
})
test('frequency AI preview accepts only verified aggregate quantities and units',()=>{
  const summary={engine:frequencyEngine,method:'GFN2-xTB',basis:'test',status:'success',electronic_converged:true,
    max_force_eh_bohr:.0004,force_threshold_eh_bohr:.0005,primary_step_angstrom:.005,check_step_angstrom:.01,...modeCounts(modes),
    limitations:['示例'],units:{max_force_eh_bohr:'Eh/bohr',force_threshold_eh_bohr:'Eh/bohr',primary_step_angstrom:'Å',check_step_angstrom:'Å'}}
  function verify(changes={},extra={}) {
    const result_summary={...summary,...changes}
    verifyResultPreview(freqProject,freqRow,{result_summary,run_id:freqRow.run_id,mode:'result',evidence_ids:[],
      messages:[{role:'user',content:JSON.stringify({result_summary,evidence:[],...extra})}]})
  }
  verify()
  for(const change of [{modes},{charge:0},{units:{...summary.units,primary_step_angstrom:'nm'}},{low_negative_count:0}])
    assert.throws(()=>verify(change))
  for(const extra of [{system},{evidence:['paper']},{evidence:{length:0}},{name:'test'}]) assert.throws(()=>verify({},extra))
})
test('DOAJ request target, query path and result limit must match the preview',()=>{
  const endpoint='https://doaj.org/api/search/articles/',params={pageSize:12,expression:'氢键 AND issn:1234-5679'}
  const url=endpoint+encodeURIComponent(params.expression)+'?pageSize=12'
  for(const source of ['doaj','cn_doaj']){
    const q={endpoint,params,source,url}
    assert.ok(matchesProvider(q))
    for(const changed of [url+'#x',url+'&n=2',url.replace('pageSize=12','pageSize=13'),url.replace('doaj.org','doaj.org.example'),
      url.replace('https://','https://user@'),url.replace('1234','1235')])
      assert.equal(matchesProvider({...q,url:changed}),false)
  }
})
test('catalog and DOAJ journal metadata never infer article language, verification or domestic status',()=>{
  const journal={name:'示例学报',english_name:'Sample Journal',category:'物理化学',aliases:['示例刊'],issns:['1234-5679'],languages:['zh']}
  for(const q of ['示例刊','12345679','物理化学',' SAMPLE JOURNAL ']) assert.ok(journalMatch(journal,q,'zh'))
  assert.ok(!journalMatch(journal,'示例','en'))
  const record={source:'cn_doaj',upstream:'doaj',journal_languages:['zh'],journal:'<test>',issns:journal.issns}
  const ref={source_records:[record]}
  assert.deepEqual(journalLanguages(ref),['zh'])
  assert.ok(libraryMatches(ref,{journal:'12345679',journalLanguage:'zh',language:'unknown',domestic:'unknown'}))
  for(const f of [{language:'zh'},{domestic:'true'},{journalLanguage:'en'}]) assert.ok(!libraryMatches(ref,f))
  assert.equal(doajInfo({source_records:[{...record,upstream:'other'}]}),'')
  assert.doesNotMatch(doajInfo(ref),/<test>/)
})
test('switch dialog offers an independent project before the explicit reset and rejects invalid previews',()=>{
  const target={id:'target',title:'<test>'}
  const v={plan_id:target.id,current_plan_id:p.selected_plan_id,preview_id:'test',requires_confirmation:true,
    counts:{results:2,files:3,selected_literature:2,selected_bibliography:1,searches:1,reviews:0,curated:1}}
  const view=switchPrompt(p,target,v,true)
  assert.match(view,/在新项目尝试/)
  assert.match(view,/计算和导入记录 2 项/)
  assert.doesNotMatch(view,/<test>/)
  assert.ok(view.indexOf('forkPlan')<view.indexOf('replace-plan'))
  for(const changes of [{plan_id:'wrong'},{preview_id:null},{current_plan_id:'wrong'},{counts:{...v.counts,results:-1}}])
    assert.throws(()=>switchPrompt(p,target,{...v,...changes},false))
})

import { configuration, refinementSource, validRelaxation } from '../assets/precision.js'
import { savedSearch, pageHint } from '../assets/search-pages.js'
import { providers, historyPanel } from '../assets/discovery.js'

const parentRelax={...relaxed,start_source:'structure'}
const refinement={...relaxed,run_id:'tight-test',precision:'tight',accuracy:.0001,max_steps:200,max_evaluations:401,
  start_source:'relaxed',source_run_id:parentRelax.run_id,source_sha256:parentRelax.relaxed_sha256,
  start_sha256:parentRelax.relaxed_sha256,relaxed_sha256:'e'.repeat(64),max_force_eh_bohr:.00001,
  force_threshold_eh_bohr:.00001,history:[relaxed.history[0],{...relaxed.history[1],max_force_eh_bohr:.00001}]}
const linkedProject={...freqProject,results:[parentRelax,refinement]}
test('standard defaults remain stable and tight budgets and origins are explicit',()=>{
  assert.equal(configuration(parentRelax).id,'standard')
  assert.equal(configuration(refinement).id,'tight')
  assert.ok(refinementSource(linkedProject,parentRelax))
  assert.ok(!refinementSource(linkedProject,refinement))
  assert.ok(validRelaxation(linkedProject,refinement))
  for(const max_steps of [1,200,240]){
    const direct=relaxRequest(linkedProject,null,max_steps,undefined,'tight')
    assert.deepEqual(direct,{plan_id:relaxed.plan_id,source:'structure',precision:'tight',max_steps})
    const from=relaxRequest(linkedProject,parentRelax,max_steps,undefined,'tight')
    assert.deepEqual(from,{...direct,source:'relaxed',source_run_id:parentRelax.run_id})
    const view={...refinement,...from,sha256:parentRelax.relaxed_sha256,preview_id:'test',xyz:text,max_evaluations:2*max_steps+1}
    assert.ok(checkRelaxPreview(linkedProject,parentRelax,from,view))
    for(const diff of [{accuracy:.1},{precision:'standard'},{force_threshold_eh_bohr:.0005},{source_run_id:'wrong'},
      {source_sha256:'a'.repeat(64)},{frame_index:1},{source_index:1},{max_evaluations:999}])
      assert.throws(()=>checkRelaxPreview(linkedProject,parentRelax,from,{...view,...diff}))
  }
  for(const n of [0,.1,241]) assert.throws(()=>relaxRequest(linkedProject,null,n,undefined,'tight'))
  for(const row of [refinement,{...parentRelax,termination:'step_limit'}])
    assert.throws(()=>relaxRequest(linkedProject,row,100,undefined,'tight'))
  assert.throws(()=>relaxRequest(linkedProject,parentRelax,80))
  const large={...linkedProject,structures:[{atoms:Array(33)}]}
  assert.equal(relaxRequest(large,null,80).source,'structure')
  assert.throws(()=>relaxRequest(large,null,80,undefined,'tight'))
})
test('a refined endpoint requires its verified parent, matching settings and complete force history',()=>{
  assert.ok(canInterpret(linkedProject,refinement))
  assert.ok(frequencySource(linkedProject,refinement))
  for(const diff of [{precision:undefined},{accuracy:undefined},{precision:'standard'},{force_threshold_eh_bohr:.0005},
    {start_source:'structure'},{source_run_id:refinement.run_id},{source_run_id:'missing'},{atom_count:33},
    {max_force_eh_bohr:.00002,history:[refinement.history[0],{...refinement.history[1],max_force_eh_bohr:.00002}]}]){
    const r={...refinement,...diff},p={...linkedProject,results:[parentRelax,r]}
    assert.ok(!validRelaxation(p,r)&&!canInterpret(p,r)&&!frequencySource(p,r))
  }
  for(const diff of [{files:[]},{results:[refinement]},{results:[parentRelax,parentRelax,refinement]},
    {results:[{...parentRelax,precision:'tight'},refinement]}])
    assert.ok(!validRelaxation({...linkedProject,...diff},refinement))
})
test('the frequency center check is independent of the tighter source force threshold',()=>{
  const frequency={...freqRow,source_run_id:refinement.run_id,source_precision:'tight',source_force_threshold_eh_bohr:.00001,
    geometry_sha256:refinement.relaxed_sha256,source_max_force_eh_bohr:refinement.max_force_eh_bohr}
  const attach=r=>({...linkedProject,results:[...linkedProject.results,r]})
  const v={...frequency,preview_id:'p',sha256:frequency.geometry_sha256,max_force_eh_bohr:refinement.max_force_eh_bohr,xyz:text}
  assert.ok(completeFrequencies(attach(frequency),frequency))
  assert.ok(checkFrequencyPreview(linkedProject,refinement,v))
  for(const changes of [{source_precision:'standard'},{source_force_threshold_eh_bohr:.0005},{force_threshold_eh_bohr:.00001},
    {source_precision:undefined,source_force_threshold_eh_bohr:undefined}]) {
    const r={...frequency,...changes}
    assert.ok(!completeFrequencies(attach(r),r))
    assert.throws(()=>checkFrequencyPreview(linkedProject,refinement,{...v,...changes}))
  }
})
const lookup={kind:'online',terms:['water dimer'],sources:['crossref','openalex'],date_from:'2022-01-01',date_to:'2024-02-29',limit:17}
test('only complete, plan-scoped search conditions can be restored, without saved destinations or grants',()=>{
  const row={...lookup,queries:[{url:'https://invalid.example/'}],preview_id:'old',consent:true}
  const result=savedSearch(row,p.selected_plan_id,providers)
  const {kind,...settings}=lookup
  assert.deepEqual(result,{...settings,page:1})
  assert.deepEqual(searchOptions(queryDraft(result)),settings)
  assert.match(historyPanel({...p,search_history:[row]}),/恢复条件/)
  assert.doesNotMatch(historyPanel({...p,search_history:[row]}),/invalid\.example/)
  for(const changes of [{kind:'import'},{kind:'doi'},{plan_id:'other'},{terms:['']},{terms:'bad'},{date_to:'2023-02-29'},
    {page:null},{page:0},{page:11},{page:1.5},{limit:0},{sources:['foreign']},{sources:['europe_pmc'],page:2}]){
    const bad={...row,...changes}
    assert.equal(savedSearch(bad,p.selected_plan_id,providers),null)
    assert.doesNotMatch(historyPanel({...p,search_history:[bad]}),/data-act="(repeatQuery|nextQuery|previousQuery)"/)
  }
})
test('mixed Europe PMC stays selected until an explicit change, each page is only a draft',()=>{
  const d=queryDraft({...lookup,page:3})
  assert.equal(searchOptions(d).page,3)
  assert.match(pageHint(d,[{...lookup,page:3}]),/已有检索记录/)
  const conflict={...d,sources:[...d.sources,'europe_pmc']}
  assert.throws(()=>searchOptions(conflict),/Europe PMC/)
  assert.match(pageHint(conflict),/移除 Europe PMC/)
  assert.doesNotMatch(pageHint({...d,sources:['europe_pmc']}),/removePMC/)
  assert.deepEqual(searchOptions({...conflict,page:1}).sources,conflict.sources)
  for(const page of [11,0,1.5,'2']) assert.throws(()=>searchOptions({...d,page}))
})
test('paged previews bind actual provider URL, limit and page or offset',()=>{
  for(const [sources,endpoint,params,path] of [
    [['crossref','cn_crossref'],'https://api.crossref.org/works',{rows:7,offset:14},'?rows=7&offset=14'],
    [['openalex','cnjournals'],'https://api.openalex.org/works',{per_page:7,page:3},'?per_page=7&page=3'],
    [['doaj','cn_doaj'],'https://doaj.org/api/search/articles/',{pageSize:7,page:3,expression:'test'},'test?pageSize=7&page=3']]){
    for(const source of sources) {
      const q={page:3,limit:7,source,params,url:endpoint+path,endpoint}
      assert.ok(matchesProvider(q,3,7))
      assert.ok(!matchesProvider(q,1,7)&&!matchesProvider(q,3,8))
      for(const extra of [{page:2},{params:{...params,page:2}},{url:q.url+'&page=3'},{url:q.url.split('&')[0]}])
        assert.ok(!matchesProvider({...q,...extra},3,7))
    }
  }
})

import { normalizeISSN } from '../assets/issn.js'
import { distanceModel, scanRequest, checkDistanceFrames } from '../assets/distance.js'
import { startLabel } from '../assets/precision.js'

test('one ISSN is an explicit, validated scope and stays separate from ranks, words and paging',()=>{
  assert.equal(normalizeISSN('1000324x'),'1000-324X')
  assert.equal(normalizeISSN('2041-1723'),'2041-1723')
  for(const raw of [null,0,'','0','1234-5678','00000000','1000-３２４X','1000 324X','1234-5679,2041-1723'])
    assert.equal(normalizeISSN(raw),null)
  const row={...lookup,journal_issn:'1000-324X',sources:['crossref','doaj'],page:2}
  const {kind,...options}=row
  const saved=savedSearch(row,p.selected_plan_id,providers)
  assert.deepEqual(saved,options)
  const d=queryDraft({...options,journal_issn:'1000324x'})
  assert.deepEqual(searchOptions(d),options)
  assert.match(pageHint(d,[row]),/已有检索记录/)
  assert.doesNotMatch(pageHint({...d,journal_issn:''},[row]),/已有检索记录/)
  assert.ok(!('journal_issn' in searchOptions({...d,journal_issn:''})))
  for(const id of ['cnjournals','cn_crossref','cn_doaj','europe_pmc']){
    const sources=['crossref',id]
    assert.throws(()=>searchOptions({...d,sources,page:1}),/Crossref、OpenAlex 和 DOAJ/)
    assert.equal(savedSearch({...row,sources,page:1},p.selected_plan_id,providers),null)
  }
  assert.throws(()=>searchOptions({...d,journal_issn:'1234-5678'}),/校验位/)
  assert.equal(savedSearch({...row,journal_issn:'1234-5678'},p.selected_plan_id,providers),null)
})
test('both request forms must carry the exact confirmed journal number, page and limit',()=>{
  const journal_issn='1234-5679'
  const filter='type:journal-article,issn:'+journal_issn,expression=`bibjson.journal.issns:"${journal_issn}" AND 氢键`
  for(const [source,endpoint,params,suffix] of [
    ['doaj','https://doaj.org/api/search/articles/',{page:2,pageSize:5,expression},encodeURIComponent(expression)+'?pageSize=5&page=2'],
    ['crossref','https://api.crossref.org/works',{offset:5,rows:5,filter},'?rows=5&offset=5&filter='+encodeURIComponent(filter)]]){
    const q={source,endpoint,params,journal_issn,page:2,url:endpoint+suffix}
    assert.ok(matchesProvider(q,2,5,journal_issn))
    assert.ok(!matchesProvider(q,2,5,'1000-324X'))
    for(const diff of [{url:q.url.replace(journal_issn,'1000-324X')},{source:'cn_'+source},{journal_issn:undefined},
      {url:q.url+'&filter=issn%3A2041-1723'},{params:{...params,expression:'氢键',filter:'type:journal-article'}}])
      assert.ok(!matchesProvider({...q,...diff},2,5,journal_issn))
  }
})

const pose=d=>`4\nfixture\nO 0 0 0\nH 0 1 0\nO ${d} 0 0\nH ${d} 1 0`
const pair={...batchProject,systems:[{...system,text:pose(3),fragments:[[1,2],[3,4]]}],structures:[draftXYZ(pose(3))]}
const scan={anchor_a:1,anchor_b:3,start_angstrom:2.8,stop_angstrom:3.2,count:3}
const measured={atom_count:4,frame_count:3,scan,source_sha256:'c'.repeat(64),initial_distance_angstrom:3,
  distances_angstrom:[2.8,3,3.2]}
test('distance uses global one-based groups, original vector and all coordinates of both rigid fragments',()=>{
  const req=scanRequest(pair,scan)
  assert.deepEqual(req,{plan_id:'xtb-gfn2',source:'distance',scan})
  const frames=measured.distances_angstrom.map(pose)
  const view={...req,...measured,preview_frames:frames,available_count:3,fragments:pair.systems[0].fragments,timeout:600}
  const checked=checkDistanceFrames(pair,req,view)
  assert.deepEqual(checked[2].anchors,[0,2])
  assert.equal(checked[0].frameBounds,checked[2].frameBounds)
  assert.equal(checked[0].frameBounds.length,12)
  assert.equal(checked[0].atoms[3].x,2.8)
  for(const fragments of [[],[[1,2,3]],[[1,2],[2,4]],[[1,2],[3,5]]])
    assert.equal(distanceModel({...pair,systems:[{...pair.systems[0],fragments}]}),null)
  for(const change of [{anchor_a:3},{anchor_b:1},{anchor_a:0},{count:2},{count:9},{count:3.5},{start_angstrom:0},
    {stop_angstrom:21},{stop_angstrom:2.8},{stop_angstrom:2.81},{start_angstrom:NaN},{text:'extra'}])
    assert.throws(()=>scanRequest(pair,{...scan,...change}))
  for(const bad of [{source_run_id:'other'},{scan:{...scan,anchor_b:4}},{fragments:[[3,4],[1,2]]},{timeout:601},
    {distances_angstrom:[2.8,3.02,3.2]},{initial_distance_angstrom:3.1},{source_sha256:''},
    ...['H 0 1 0','H 3 1 0','O 3 0 0'].map(line=>({preview_frames:[frames[0],frames[1].replace(line,line.slice(0,-1)+'0.2'),frames[2]]}))])
    assert.throws(()=>checkDistanceFrames(pair,req,{...view,...bad}))
})
test('distance results, unconstrained origin and aggregate-only summaries reject incomplete or excess data',()=>{
  const r={...batchRecord,...measured,batch_source:'distance',success_count:3,frames:measured.distances_angstrom.map((v,i)=>({
    ...batchRecord.frames[+Boolean(i)],distance_angstrom:v,frame_index:i+1,source_index:i+1}))}
  const project={...pair,results:[r]}
  assert.ok(completeBatch(r))
  assert.match(comparisonHTML(r,formatValue,0),/区间端点/)
  assert.match(comparisonHTML(r,formatValue,0),/relaxDistance/)
  assert.match(startLabel(project,{start_source:'batch',source_run_id:r.run_id,frame_index:3}),/3\.2000 Å.*解除距离/)
  for(const bad of [{success_count:2},{distances_angstrom:[2.8,3,4]},{batch_source:'xyz'},
    {frames:[{...r.frames[0],distance_angstrom:2.9},...r.frames.slice(1)]}]){
    const failed={...r,...bad}
    assert.ok(!completeBatch(failed)&&!canInterpret(project,failed))
    assert.doesNotMatch(comparisonHTML(failed,formatValue,0),/relaxDistance|本批最低 · 帧|ΔE/)
  }
  const summary={engine:r.engine,batch_source:'distance',method:r.method,basis:r.basis,medium:'gas',geometry:'fixed',
    status:'success',complete:true,frame_count:3,spread_kj_mol:r.spread_kj_mol,max_force_eh_bohr:.01,
    lowest_at_boundary:true,units:{spread_kj_mol:'kJ/mol',max_force_eh_bohr:'Eh/bohr'},limitations:['仅供测试']}
  const check=(result_summary,extra={})=>verifyResultPreview(project,r,{mode:'result',run_id:r.run_id,evidence_ids:[],
    result_summary,messages:[{role:'user',content:JSON.stringify({result_summary,evidence:[],...extra})}]})
  check(summary)
  for(const bad of [{frames:r.frames},{scan},{atom_count:4},{lowest_at_boundary:false},{max_force_eh_bohr:1},{limitations:[]}])
    assert.throws(()=>check({...summary,...bad}))
  assert.throws(()=>check(summary,{system:'fixture'}))
  assert.throws(()=>check(summary,{evidence:['a']}))
})

import { createHash } from 'node:crypto'
import { checkPairPreview, completePair, pairEngine, pairReport, pairRequest } from '../assets/alpb.js'
import { citationEntry, citationHTML } from '../assets/citation.js'

test('software credits are available with no project, version checked and download paths fixed',()=>{
  const downloads={cff:'/api/software/cff',enw:'/api/software/enw',bib:'/api/software/bib',ris:'/api/software/ris'}
  const software_citation={version:'test-1',zh:'署名 test-1 </textarea><script>',en:'test-1 <sample>',downloads}
  const boot={version:'test-1',software_citation}
  assert.ok(citationEntry(boot))
  assert.equal(citationEntry({}),'')
  assert.match(citationHTML(boot),/&lt;\/textarea&gt;&lt;script&gt;/)
  assert.equal(citationHTML(boot).match(/ download="/g).length,4)
  assert.doesNotMatch(citationHTML({...boot,version:'other'}),/ download=|copyCredit/)
  const bad={...software_citation,downloads:{...downloads,enw:'https://invalid.example/software',bib:'/api/software/bib?query'}}
  assert.doesNotMatch(citationHTML({...boot,software_citation:bad}),/invalid.example|query|MolWeave.enw|MolWeave.bib/)
})

const alpbBoot={alpb_solvents:{acetonitrile:'乙腈'}}
const alpbPlan={...plan,id:pairEngine,engines:[pairEngine],method:'GFN2-xTB',basis:'内置参数化原子轨道',
  solvent:'acetonitrile',solvent_zh:'乙腈',convention:'gsolv'}
const jobHashes={gas:'c'.repeat(64),alpb:'b'.repeat(64)}
const alpbProject={...p,selected_plan_id:pairEngine,plans:[alpbPlan],systems:[{...system,id:'s1'}],solvent:'乙腈',
  structures:[{...draftXYZ(text),id:'s1',xyz:text}],figures:[],
  files:Object.entries(jobHashes).map(([id,sha256])=>({scope:'plan',path:`inputs/xtb-alpb/s1-xtb-${id}-job.json`,sha256}))}
test('solvent pair binds both inputs, exact solvent, medium order, electronic settings, state and budget',async()=>{
  const req=pairRequest(alpbProject,alpbBoot)
  assert.deepEqual(req,{plan_id:'xtb-alpb',solvent:'acetonitrile'})
  assert.ok(!canRun(alpbProject,{[pairEngine]:{available:true}},pairEngine))
  for(const changes of [{selected_plan_id:'xtb-gfn2'},{plans:[{...alpbPlan,solvent:'water'}]},
    {plans:[{...alpbPlan,solvent_zh:'甲醇'}]},{plans:[{...alpbPlan,ready:false}]},{systems:[system,system]},
    {systems:[{...system,id:'s1',multiplicity:3}]},{structures:[{...alpbProject.structures[0],periodic:true}]}])
    assert.throws(()=>pairRequest({...alpbProject,...changes},alpbBoot))
  const hash=createHash('sha256').update(text).digest('hex')
  const v={...alpbPlan,...req,input_sha256:jobHashes,system_id:'s1',system_name:system.name,atom_count:3,xyz:text,sha256:hash,source_sha256:hash,
    charge:0,multiplicity:1,point_count:2,media:['gas','alpb'],timeout:600,accuracy:.1,max_iter:250,
    electronic_temperature_k:300,preview_id:'local'}
  assert.deepEqual(await checkPairPreview(alpbProject,alpbBoot,v),draftXYZ(text))
  for(const changes of [{solvent:'water'},{solvent_zh:'水'},{convention:'other'},{sha256:'e'.repeat(64)},
    {source_sha256:'0'.repeat(64)},{xyz:text.replace('0.9572','0.99')},{medium:'gas',media:['gas','gas']},
    {media:['alpb','gas']},{point_count:1},{timeout:601},{charge:1},{accuracy:.3},{electronic_temperature_k:299},
    {max_iter:251},{preview_id:null},{input_sha256:{...jobHashes,gas:jobHashes.alpb}}])
    await assert.rejects(checkPairPreview(alpbProject,alpbBoot,{...v,...changes}))
})

test('only a matched complete pair has a signed difference, atom comparison, graph and bounded AI summary',()=>{
  const point={status:'success',energy_eh:-1,max_force_atom:2,max_force_eh_bohr:.01,atomic_charges_e:[-.9,.5,.4],
    force_vectors_au:[[.002,0,0],[.008,.006,0],[0,.003,0]]}
  const r={...alpbPlan,engine:pairEngine,source:pairEngine,plan_id:pairEngine,system_id:'s1',atom_count:3,charge:0,multiplicity:1,
    run_id:'pair-test-run',geometry_sha256:'f'.repeat(64),source_sha256:'a'.repeat(64),complete:true,status:'success',
    gas:point,alpb:{...point,energy_eh:-1.001},delta_eh:-.001,delta_kj_mol:-2.62549963948}
  const proj={...alpbProject,results:[r],figures:[{},r,r]}
  assert.ok(completePair(proj,r)&&canInterpret(proj,r))
  assert.equal(initialFigure(proj),1)
  assert.match(pairReport(proj,r,formatValue,()=>'',1),/pair-delta/)
  for(const changes of [{delta_kj_mol:2.6255},{delta_eh:.001},{solvent:'water'},{complete:false},{charge:1},{source:'xtb'},
    {gas:{...point,max_force_atom:3}},{alpb:{...point,status:'failed',summary:'<bad>'}},
    {gas:{...point,atomic_charges_e:[0,1,0]}},{gas:{...point,force_vectors_au:[]}},{gas:{...point,atomic_charges_e:[NaN,0,1]}}]) {
    const bad={...r,...changes}
    assert.ok(!completePair(proj,bad)&&!canInterpret(proj,bad))
    assert.equal(initialFigure({...proj,results:[bad]}),-1)
    assert.doesNotMatch(pairReport(proj,bad,formatValue,()=>'',1),/pair-delta|pair-atoms|viewRunFigure|<bad>/)
  }
  const summary={engine:r.engine,method:r.method,basis:r.basis,status:'success',complete:true,geometry:'fixed',solvent:r.solvent,
    convention:r.convention,delta_kj_mol:r.delta_kj_mol,units:{delta_kj_mol:'kJ/mol'},limitations:['测试限定']}
  const check=(result_summary,extra={})=>verifyResultPreview(proj,r,{mode:'result',run_id:r.run_id,result_summary,evidence_ids:[],
    messages:[{role:'user',content:JSON.stringify({result_summary,evidence:[],...extra})}]})
  check(summary)
  for(const changes of [{solvent:'water'},{energy_eh:-1},{delta_kj_mol:1},{atom_count:3},{units:{delta_kj_mol:'Eh'}}])
    assert.throws(()=>check({...summary,...changes}))
  assert.throws(()=>check(summary,{system:'fixture'}))
  assert.throws(()=>check(summary,{evidence:['item']}))
})

import { alexMode, alexOption, alexPanel, alexIssue, compareIssue, localRetry, validAlexKey, sendOnce } from '../assets/openalex.js'

test('OpenAlex opt-in is bound to an exact source set, old previews only support anonymous access',()=>{
  const sources=['crossref','openalex','cnjournals','doaj']
  const v={use_openalex_key:false,openalex_sources:['openalex','cnjournals']}
  const granted={...v,use_openalex_key:true}
  assert.equal(alexMode({},sources),null)
  assert.throws(()=>alexMode({},sources,true))
  assert.equal(alexMode(v,sources),'anonymous')
  assert.equal(alexMode(granted,sources,true),'key')
  for(const bad of [v,{},{...granted,openalex_api_key:null},{...granted,use_openalex_key:'true'},...[
    undefined,null,[],['cnjournals','openalex'],['openalex'],['openalex','crossref']
  ].map(openalex_sources=>({...granted,openalex_sources}))]) assert.throws(()=>alexMode(bad,sources,true))
  assert.throws(()=>alexMode(granted,sources))
  const none={use_openalex_key:false,openalex_sources:[]}
  assert.equal(alexMode(none,['cn_crossref','cn_doaj']),null)
  assert.throws(()=>alexMode({...none,use_openalex_key:true},[],true))
  assert.deepEqual(alexOption(false),{})
  assert.deepEqual(alexOption(true),{use_openalex_key:true})
  assert.doesNotMatch(alexPanel(null),/alex-mode|password/)
  assert.doesNotMatch(alexPanel('anonymous'),/password/)
  assert.match(alexPanel('key'),/type="password" autocomplete="off"/)
  assert.doesNotMatch(alexPanel('key',['确认时填写自己的 OpenAlex 密钥 <svg>']),/<svg>/)
})
test('OpenAlex dummy token is untrimmed, never reused and discarded on reflected responses',async()=>{
  const fake='TEST-OPENALEX-ONLY-0001'
  const body=()=>({use_openalex_key:true,openalex_api_key:fake})
  for(const value of [fake,'TEST.F-Q~+/_==','T'.repeat(256)]) assert.equal(validAlexKey(value),true)
  for(const value of [undefined,'',null,1,'1234567','T'.repeat(257),fake+' ',fake+'\n','Bearer '+fake,'TEST.a+b/c~_==-',fake+'===','中文-test-only'])
    assert.equal(validAlexKey(value),false)
  for(const fn of [async()=>({reply:fake.toLowerCase()}),async()=>{throw Error(fake)}]) {
    const data=body()
    await assert.rejects(sendOnce(data,fn),e=>!e.message.toLowerCase().includes(fake.toLowerCase()))
    assert.ok(!Object.hasOwn(data,'openalex_api_key'))
  }
  const data=body()
  assert.deepEqual(await sendOnce(data,async r=>({ok:r.openalex_api_key===fake})),{ok:true})
  assert.ok(!Object.hasOwn(data,'openalex_api_key'))
})
test('rate limit hints follow the local offset at the exact UTC instant and do not invent missing dates',()=>{
  const retry_at='2026-12-22T22:13:00+00:00'
  const local=localRetry(retry_at)
  for(const date of [retry_at,'2026-07-01T04:21:09.000Z']) {
    const instant=new Date(date),offset=-instant.getTimezoneOffset()
    const iso=new Date(instant.getTime()+offset*60000).toISOString().slice(0,19).replace('T',' ')
    const zone=new Date(Math.abs(offset)*60000).toISOString().slice(11,16)
    assert.equal(localRetry(date),iso+'（本机 UTC'+(offset<0?'-':'+')+zone+'）')
  }
  assert.equal(localRetry('2026-12-22T22:13:00Z'),local)
  for(const bad of ['2026-12-22T22:13:00','2026-02-29T22:13:00Z',null,'tomorrow','2026-12-22T22:13:00+08:00'])
    assert.equal(localRetry(bad),'')
  const row={status:'rate_limited',source:'cnjournals',retry_at}
  const p={search_history:[{kind:'online',providers:[row]}]}
  assert.ok(historyPanel(p).includes(local))
  assert.match(alexIssue(p.search_history[0]),/国内 · Crossref/)
  assert.match(alexIssue({providers:[{...row,retry_at:null}]}),/未提供可靠/)
  assert.match(alexIssue({kind:'doi',providers:[{...row,source:'openalex',status:'auth_error'}]}),/核对访问方式/)
  assert.equal(alexIssue({providers:[{...row,source:'crossref'}]}),'')
  assert.equal(compareIssue(['OpenAlex · 10.1234/401-test · 项目无记录']),'')
  assert.equal(compareIssue(['Crossref · 10.5555/openalex-test · 上游限流。']),'')
  assert.match(compareIssue(['OpenAlex · 10.5555/test-only · OpenAlex 拒绝访问（403）。']),/拒绝访问（403）/)
  assert.ok(compareIssue(['OpenAlex · 上游限流。请等待约 732 分钟，最早于 2026-12-22 22:13:00 UTC 重新预览并确认。']).includes(local))
})

import { parseSelection, measurementList, trajectorySystems, trajectoryEntry } from '../assets/trajectory.js'
import { checkedSeries, frameRows, plotSeries, trajectoryReport } from '../assets/geometry-series.js'

const demoGeometry={id:'s1',name:'离线测试',atoms:['O','H','H','O','H','H'].map(element=>({element}))}
const distanceMeasure={atoms:[1,4],elements:['O','O'],label:'O1–O4',kind:'distance',unit:'Å',series:[2.9,3.1,3,3],
  valid_count:4,undefined_count:0,minimum:2.9,maximum:3.1,mean:3}
const torsionMeasure={atoms:[3,1,4,5],elements:['H','O','O','H'],kind:'dihedral',label:'H3–O1–O4–H5',unit:'°',
  series:[179,-179,null,0],valid_count:3,undefined_count:1,minimum:null,maximum:null,mean:null}
const trajectoryResult={engine:'trajectory',source:'trajectory',plan_id:'demo',system_id:'s1',status:'success',run_id:'test-run',
  measurements:[distanceMeasure,torsionMeasure],frame_count:4}
const motion={...p,systems:[{...system,id:'s1'}],structures:[demoGeometry],results:[trajectoryResult],
  figures:[{run_id:'other',system_id:'s1',path:'s1-trajectory-measurements.png'},
    {run_id:'test-run',system_id:'s1',path:'s1-trajectory-measurements.png'},{run_id:'other'}],files:[]}

test('trajectory input normalizes only atom numbers and preserves the exact order',()=>{
  assert.deepEqual(parseSelection(' 3，1 4, 5 '),[3,1,4,5])
  assert.deepEqual(parseSelection(' '),[])
  for(const input of ['1-4','2.5 3','-1 2','O1 H2','1,,3','2e2 3']) assert.equal(parseSelection(input),null)
  const rows=[{atoms:[1,4]},{atoms:[3,1,4,5]},{atoms:[1,3,4,5]},{atoms:[3,1,2]}]
  assert.deepEqual(measurementList(rows.map(row=>({...row,unit:'x',path:'untrusted'})),demoGeometry),rows)
  assert.deepEqual(measurementList([],demoGeometry),[])
  for(const atoms of [[],[1],[2,2],[1,0],[1,7],[-1,2],[2.5,1],[1,'2'],[true,1],[1,2,3,4,5],
    [1,4],[4,1],[5,4,1,3],[2,1,3]]) assert.throws(()=>measurementList([...rows,{atoms}],demoGeometry))
  assert.throws(()=>measurementList([...rows,{atoms:[2,3]},{atoms:[4,5]},{atoms:[5,6]}],demoGeometry))
})
test('trajectory picker excludes unavailable, periodic, unrelated and macromolecular geometries',()=>{
  assert.equal(trajectorySystems(motion).length,1)
  assert.equal(trajectorySystems({...motion,plans:[{...plan,system_ids:['s2']}]}).length,0)
  for(const invalid of [{periodic:true},{role:'macromolecule'},{role:'bulk'},{role:'surface'},{cell:[[1,2,3]]},{pbc:[true,false,false]}]){
    assert.equal(trajectorySystems({...motion,structures:[{...demoGeometry,...invalid}]}).length,0)
    assert.equal(trajectorySystems({...motion,systems:[{...motion.systems[0],...invalid}]}).length,0)
  }
  assert.doesNotMatch(trajectoryEntry(p,{}),/trajectory-system/)
  assert.doesNotMatch(trajectoryEntry(motion,{examples:[]}),/trajectoryDemo/)
})
test('trajectory report binds atom identity, result and exact run, rejecting malformed series',()=>{
  assert.ok(checkedSeries(motion,trajectoryResult))
  assert.equal(initialFigure(motion),1)
  const render=r=>trajectoryReport(motion,r,0,formatValue,()=>'',1)
  assert.match(render(trajectoryResult),/未定义 1 帧/)
  assert.equal(render({...trajectoryResult,measurements:undefined}),'')
  for(const invalid of [{source:'import'},{system_id:'s2'},{plan_id:'other'},{frame_count:3},{status:'failed'}])
    assert.ok(!checkedSeries(motion,{...trajectoryResult,...invalid}))
  for(const invalid of [{atoms:[1,2]},{elements:['H','O']},{kind:'angle'},{unit:'°'},{label:'O2–O4'},{minimum:null},
    {series:[null,3,3,3]},{series:[0,1,2,NaN]},{valid_count:2},{undefined_count:1},{mean:1},{series:[2,3,4]}])
    assert.ok(!checkedSeries(motion,{...trajectoryResult,measurements:[{...distanceMeasure,...invalid}]}))
  assert.ok(!checkedSeries(motion,{...trajectoryResult,measurements:[{...torsionMeasure,mean:0}]}))
  assert.doesNotMatch(render({...trajectoryResult,measurements:[{...torsionMeasure,label:'<span>fake</span>'}]}),/fake|trajectoryDetail/)
})
test('signed geometry plots break at the seam and at gaps, retaining zero and all undefined frames',()=>{
  const first=plotSeries(torsionMeasure)
  assert.equal((first.line.match(/M/g)||[]).length,3)
  assert.doesNotMatch(first.line,/L/)
  assert.equal(first.points[2].y,null)
  assert.equal(first.points[3].y,80)
  assert.match(first.missing,/^M/)
  const empty={...torsionMeasure,series:Array(4).fill(null),valid_count:0,undefined_count:4}
  assert.ok(checkedSeries(motion,{...trajectoryResult,measurements:[empty]}))
  assert.equal(plotSeries(empty).line,'')
  assert.equal((frameRows(empty,4,formatValue).match(/未定义/g)||[]).length,4)
  const long={...torsionMeasure,series:Array(2000).fill(0)}
  const page=plotSeries(long,1991,10)
  assert.equal(page.start,1991)
  assert.equal(page.end,2000)
  assert.equal((page.line.match(/L/g)||[]).length,9)
  const one=plotSeries(long,2000,10)
  assert.equal(one.points[0].x,500)
  const visible=frameRows(long,2000,formatValue)
  assert.equal((visible.match(/<tr/g)||[]).length,10)
  assert.match(visible,/aria-current="true"[\s\S]*2000/)
})

import { trajectorySource, trajectoryRequest, checkTrajectoryFrames, readingTable } from '../assets/trajectory-batch.js'
import { trajectoryExample } from '../assets/trajectory.js'
import { canRelax } from '../assets/relax.js'

// Synthetic, in-memory provenance and values. Browser tests separately check real project files and optional tblite.
function storedTrajectory(count=4,measured=true) {
  const source={...trajectoryResult,run_id:'abcdef012345',plan_id:'xtb-gfn2',
    values:[{label:'帧数',value:count},{label:'每帧原子数',value:6}],trajectory_sha256:'a'.repeat(64)}
  if(!measured) {
    delete source.frame_count
    delete source.measurements
    delete source.trajectory_sha256
  }
  const raw={id:'raw',run_id:source.run_id,system_id:'s1',scope:'result',kind:'xyz',size:256,sha256:'a'.repeat(64),
    path:`results/${source.run_id}/trajectory/trajectory.xyz`,url:'/api/projects/local/files/raw'}
  const q={...motion,id:'local',results:[source],structures:[{...demoGeometry,charge:0,multiplicity:1}],
    selected_plan_id:source.plan_id,plans:[{id:source.plan_id,ready:true}],files:[raw]}
  return {q,source,raw}
}
function selectionView() {
  const {q,source,raw}=storedTrajectory()
  const request=trajectoryRequest(q,source,'3, 4'),indices=request.indices
  const xyz=x=>`6\nMolWeave GFN2-xTB Angstrom charge=0 multiplicity=1\nO 0 0 0\nH 1 0 0\nH 0 1 0\nO ${x} 0 0\nH ${x} 1 0\nH ${x} 0 1\n`
  const frames=[xyz(3),xyz(3)]
  const view={plan_id:q.selected_plan_id,system_id:'s1',source_run_id:source.run_id,indices,available_count:4,
    atom_count:6,frame_count:2,charge:0,multiplicity:1,source_sha256:raw.sha256,method:'GFN2-xTB',
    selected_measurements:source.measurements.map(({label,kind,unit,elements,atoms,series})=>
      ({label,kind,unit,elements,atoms,series:indices.map(id=>series[id-1])}))}
  const sha256=createHash('sha256').update(frames.join('')).digest('hex')
  const preview={...view,source:'trajectory',preview_frames:frames,sha256}
  const r={...batchRecord,...view,batch_source:'trajectory',input_sha256:sha256,
    frames:batchRecord.frames.map((f,i)=>({...f,source_index:indices[i],frame_sha256:'b'.repeat(64)}))}
  q.results.push(r)
  q.files.push({...raw,id:'batch',run_id:r.run_id,path:`results/${r.run_id}/xtb-batch/input/frames.xyz`,
    url:'/api/projects/local/files/batch',sha256})
  return {q,source,request,preview,r}
}
test('trajectory example requires the selected plan, system, electronic state and matching built-in geometry',()=>{
  const {q}=storedTrajectory()
  const boot={xtb_trajectory_example:{system_id:'s1',text:'demo'},xtb_batch_example:'demo',
    examples:[{name:'二甘醇二甲醚与锂离子',systems:q.systems}]}
  assert.equal(trajectoryExample(q,boot),boot.xtb_trajectory_example)
  for(const change of [{selected_plan_id:'other'},{systems:[...q.systems,...q.systems]},
    ...[{text:'other'},{charge:2},{id:'s2'},{multiplicity:3}].map(x=>({systems:[{...q.systems[0],...x}]}))])
    assert.equal(trajectoryExample({...q,...change},boot),undefined)
  assert.equal(trajectoryExample(q,{...boot,xtb_batch_example:'other'}),undefined)
})
test('unmeasured old trajectories support ordered unique indices through 2000 with the original budgets',()=>{
  const {q,source}=storedTrajectory(2000,false)
  assert.deepEqual(batchRequest(q,source,'2000, 1， 999、7  22 4 14 18'),{
    plan_id:'xtb-gfn2',source:'trajectory',source_run_id:source.run_id,indices:[2000,1,999,7,22,4,14,18]})
  for(const invalid of ['','1','0 2','1 01','2,2','2.1 3','1 2e2','1,2,','1. 2','1 +2','1 2001','1 2 3 4 5 6 7 8 9'])
    assert.throws(()=>batchRequest(q,source,invalid))
  const large=storedTrajectory(7,false)
  large.q.structures[0].atoms=Array(256).fill({element:'C'})
  large.source.values[1].value=256
  assert.equal(trajectorySource(large.q,large.source).limit,4)
  assert.throws(()=>trajectoryRequest(large.q,large.source,'1 2 3 4 5'))
  source.values.push({label:'帧数',value:2000})
  assert.ok(!trajectorySource(q,source))
})
test('only one intact original from the current project can supply trajectory frames',()=>{
  const {q,source,raw}=storedTrajectory()
  assert.ok(trajectorySource(q,source))
  for(const invalid of [{id:'other'},{plans:[{id:'xtb-gfn2',ready:false}]},{systems:[{...q.systems[0],charge:1}]},
    {results:[source,source]},{structures:[{...q.structures[0],periodic:true}]},{selected_plan_id:'other'},
    {files:[]},{files:[raw,raw]},...[{run_id:'other'},{system_id:'s2'},{size:0},{scope:'plan'},
      {sha256:'c'.repeat(64)},{path:raw.path.replace('trajectory.xyz','s1-trajectory-aligned.xyz')}].map(x=>({files:[{...raw,...x}]}))])
    assert.throws(()=>trajectoryRequest({...q,...invalid},source,'1 2'))
  for(const invalid of [{system_id:'s2'},{status:'failed'},{frame_count:2},{origin_sha256:'d'.repeat(64)},
    {measurements:[]},{trajectory_sha256:undefined},{source:'import'},{comparison:true}]){
    const changed={...source,...invalid}
    assert.ok(!trajectorySource({...q,results:[changed]},changed))
  }
})
test('trajectory preview binds the canonical XYZ, indices, elements, source readings, null vs zero and state',async()=>{
  const {q,source,request,preview}=selectionView()
  const check=v=>checkTrajectoryFrames(q,source,request,v)
  assert.deepEqual((await check(preview)).map(f=>f.source_index),[3,4])
  const html=readingTable(preview,formatValue)
  assert.match(html,/未定义/)
  assert.match(html,/title="0 °">0/)
  assert.doesNotMatch(html,/ΔE|null|NaN/)
  const wrong=preview.preview_frames.map(x=>x.replace('O 0','N 0'))
  const wrongHeader=preview.preview_frames.map(x=>x.replace('charge=0','charge=1'))
  for(const change of [{source:'xyz'},{charge:1},{multiplicity:2},{source_run_id:'other'},{indices:[4,3]},
    {source_sha256:'b'.repeat(64)},{available_count:5},{selected_measurements:[]},{sha256:'a'.repeat(64)},
    {preview_frames:wrongHeader,sha256:createHash('sha256').update(wrongHeader.join('')).digest('hex')},
    {preview_frames:wrong,sha256:createHash('sha256').update(wrong.join('')).digest('hex')},
    ...[{series:[0,0]},{series:[0,null]},{elements:['Cl']},{atoms:[2,1,4,5]},{unit:'Å'},{label:'H'}].map(x=>({
      selected_measurements:[preview.selected_measurements[0],{...preview.selected_measurements[1],...x}]}))])
    await assert.rejects(check({...preview,...change}))
})
test('trajectory mapping gates ranking, relaxation, AI and incomplete results without filling gaps',()=>{
  const {q,r}=selectionView()
  assert.ok(completeBatch(r,q)&&canRelax(q,r)&&canInterpret(q,r))
  assert.equal(relaxRequest(q,r,10,1).source_run_id,r.run_id)
  const html=comparisonHTML(r,formatValue,null,q,()=>'')
  assert.match(html,/帧 1 \/ 原帧 3/)
  assert.match(html,/未定义/)
  assert.match(html,/ΔE/)
  function invalid(change) {
    const item={...r,...change}
    const project={...q,results:[q.results[0],item]}
    assert.ok(!completeBatch(item,project)&&!canRelax(project,item)&&!canInterpret(project,item))
    const result=comparisonHTML(item,formatValue,null,project,()=>'')
    assert.doesNotMatch(result,/ΔE|本批最低/)
    return result
  }
  for(const change of [{indices:[4,3]},{selected_measurements:[]},{source_run_id:'000000000000'},{source_sha256:'c'.repeat(64)},
    {input_sha256:'f'.repeat(64)},{batch_source:'xyz'},{frames:r.frames.slice().reverse()}])
    assert.match(invalid(change),/无法核对/)
  const failed=invalid({complete:false,status:'failed',success_count:1,
    frames:[r.frames[0],{...r.frames[1],status:'failed',energy_eh:null,summary:'<模拟失败>'}]})
  assert.match(failed,/批次不完整/)
  assert.match(failed,/&lt;模拟失败&gt;/)
  const summary={engine:r.engine,batch_source:'trajectory',status:'success',method:r.method,basis:r.basis,
    geometry:'fixed',medium:'gas',complete:true,frame_count:r.frame_count,spread_kj_mol:r.spread_kj_mol,max_force_eh_bohr:.01,
    units:{spread_kj_mol:'kJ/mol',max_force_eh_bohr:'Eh/bohr'},limitations:['仅作测试']}
  const verify=(change={},extra={})=>{
    const result_summary={...summary,...change}
    verifyResultPreview(q,r,{mode:'result',run_id:r.run_id,result_summary,evidence_ids:[],
      messages:[{role:'user',content:JSON.stringify({result_summary,evidence:[],...extra})}]})
  }
  verify()
  for(const bad of [{indices:r.indices},{selected_measurements:r.selected_measurements},{frames:r.frames},
    {max_force_eh_bohr:0},{lowest_at_boundary:true},{source_run_id:r.source_run_id}]) assert.throws(()=>verify(bad))
  assert.throws(()=>verify({},{system:'test'}))
  assert.throws(()=>verify({},{evidence:['test']}))
})

import {isCSL,cslCount,cslArchive,cslFile} from '../assets/csl.js'
import {libraryPanel} from '../assets/library.js'

test('CSL-JSON detection preserves legacy tagged imports and keeps the sample optional',()=>{
  const markup=importForm(true)
  assert.match(markup,/accept="\.json,\.ris,\.enw/)
  assert.match(markup,/data-act="cslExample"/)
  assert.doesNotMatch(importForm(),/data-act="cslExample"/)
  for(const item of ['article-journal','container-title','date-parts','literal','number','publisher']) assert.ok(markup.includes(item))
  for(const legacy of ['{Reference Type}: Journal Article','{题名}: 示例','TY  - JOUR','%0 Journal Article','@article{example,']) {
    assert.equal(isCSL('auto',legacy),false)
    assert.equal(isCSL('csl-json',legacy),true)
  }
  for(const json of ['\uFEFF [ ]',' {}','{ \n "id":1}','[malformed']) assert.equal(isCSL('auto',json),true)
})

test('CSL-JSON paste rejects generic JSON, non-object items and more than 500 records',()=>{
  assert.equal(cslCount('\uFEFF [{}] '),1)
  assert.equal(cslCount(JSON.stringify(Array(500).fill({}))),500)
  assert.throws(()=>cslCount('{}'),/数组/)
  assert.throws(()=>cslCount('not JSON'),/无法解析/)
  assert.throws(()=>cslCount(' '.repeat(2_000_001)),/200 万/)
  for(const text of ['[]','[[{}]]','[0]','[null]','["test"]',JSON.stringify(Array(501).fill({}))]) assert.throws(()=>cslCount(text))
})

test('strict and ordinary CSL files require valid saved choices, candidate files require complete unverified records',()=>{
  const verified={...paper,plan_id:'demo',title:'Synthetic',bibliography_exportable:true}
  const sample={...p,literature:[verified],selected_literature_ids:['a'],selected_bibliography_ids:['a']}
  const search=resetSearch(sample)
  const strict=()=>evidenceView({project:sample,search})
  const general=()=>libraryPanel(sample,search.library)
  assert.match(strict(),/下载严格文献 · CSL-JSON/)
  assert.match(general(),/下载普通书目 · CSL-JSON/)
  assert.doesNotMatch(candidatePanel(sample),/data-ext=/)
  search.scheme='cas'
  assert.doesNotMatch(strict(),/下载严格文献/)
  assert.match(general(),/下载普通书目 · CSL-JSON/)
  search.library.ids.clear()
  assert.doesNotMatch(general(),/data-ext=/)
  const candidate={...verified,verified:false,eligible:{},candidate_exportable:true}
  const candidates=(patch)=>candidatePanel({...sample,literature:[{...candidate,...patch}]})
  assert.match(candidates({}),/下载待核实候选 · CSL-JSON/)
  for(const patch of [{candidate_exportable:false},{plan_id:'other'},{eligible:{jcr:true}}]) {
    assert.doesNotMatch(candidates(patch),/csl\.json/)
  }
})

test('CSL snapshot links only include known, unambiguous files under the current local export',()=>{
  const project={id:'a'.repeat(32)},url='/api/projects/'+project.id+'/exports/'+'b'.repeat(32)
  const item={kind:'bibliography',url:url+'/bibliography.csl.json',path:'bibliography/bibliography.csl.json',label:'<img>'}
  const html=(...csl_files)=>cslArchive({url,csl_files},project)
  assert.match(html(item),/download="bibliography.csl.json"/)
  assert.doesNotMatch(html(item),/<img>/)
  for(const change of [{kind:'references'},{path:'../bibliography.csl.json'},{url:'https://example.invalid/'},{url:item.url+'?x'}])
    assert.equal(html({...item,...change}),'')
  assert.equal(html(item,item),'')
  assert.equal(html(),'')
  assert.equal(cslArchive({url,csl_files:[item]},{id:'c'.repeat(32)}),'')
  assert.equal(cslArchive({url,files:[]},project),'')
})

test('direct CSL download preserves valid bytes and rejects empty, mismatched, malformed or duplicate items',async()=>{
  const item={type:'article-journal',id:'mw-test',title:'示例'}
  const response=(body,type='application/vnd.citationstyles.csl+json; charset=utf-8')=>new Response(body,{headers:{'content-type':type}})
  const body=JSON.stringify([item],null,2)
  assert.equal(await (await cslFile(response(body),1)).text(),body)
  await assert.rejects(cslFile(response(body,'text/html'),1),/不符/)
  await assert.rejects(cslFile(response(body),2),/不符/)
  await assert.rejects(cslFile(response('['),1),/不符/)
  for(const data of [[],{},[null],[item,item],[{...item,title:' '}],[{...item,id:{}}]])
    await assert.rejects(cslFile(response(JSON.stringify(data)),data.length),/不符/)
})

import { dateOption, validDateOption, datePolicy, dateReport, dateOverlap, dateEditor } from '../assets/domestic-dates.js'

const dateQuery={...lookup,sources:['cn_crossref'],terms:['测试主题'],date_from:'2025-01-01',date_to:'2026-12-24'}
const include={include_partial_dates:true}
test('partial dates require an explicit opt-in and at least one domestic provider',()=>{
  for(const source of ['cnjournals','cn_crossref','cn_doaj']){
    const row={...dateQuery,sources:[source]}
    assert.deepEqual(dateOption(row),{})
    assert.ok(!Object.hasOwn(searchOptions(queryDraft(row)),'include_partial_dates'))
    assert.doesNotMatch(dateEditor(row),/checked|disabled|hidden/)
    assert.match(datePolicy(row),/完全落在/)
    const draft=queryDraft({...row,...include})
    assert.ok(searchOptions(draft).include_partial_dates)
    assert.match(dateEditor(draft),/checked/)
    assert.match(datePolicy(draft,true),/本机筛选/)
    assert.doesNotMatch(datePolicy(draft,true),/通用来源/)
    assert.match(datePolicy({...draft,sources:[source,'crossref']},true),/通用来源规则不变/)
  }
  for(const source of ['doaj','crossref','openalex','europe_pmc']) {
    const row={...dateQuery,...include,sources:[source]}
    assert.equal(validDateOption(row),false)
    assert.deepEqual(dateOption(row),{})
    assert.match(dateEditor(row),/hidden/)
    assert.ok(!Object.hasOwn(searchOptions(queryDraft(row)),'include_partial_dates'))
    assert.equal(datePolicy(row),'')
  }
  assert.deepEqual(dateOption({...dateQuery,...include,journal_issn:'0253-2786'}),{})
})

test('restoring history and identifying repeated pages preserves only valid explicit date choices',()=>{
  const enabled={...dateQuery,...include}
  for(const row of [dateQuery,{...dateQuery,include_partial_dates:false},enabled]){
    const settings=savedSearch({...row,consent:true,preview_id:'old'},'demo',providers)
    const draft=queryDraft(settings)
    assert.equal(Boolean(searchOptions(draft).include_partial_dates),Boolean(row.include_partial_dates))
    assert.ok(!('consent' in settings)&&!('preview_id' in settings))
    assert.match(pageHint(draft,[row]),/已有检索记录/)
    assert.doesNotMatch(pageHint(draft,[row.include_partial_dates?dateQuery:enabled]),/已有检索记录/)
  }
  for(const flag of [null,1,'true',{},[]]){
    const row={...dateQuery,include_partial_dates:flag}
    assert.equal(validDateOption(row),false)
    assert.equal(savedSearch(row,'demo',providers),null)
    assert.ok(!searchOptions(queryDraft(row)).include_partial_dates)
  }
  assert.equal(savedSearch({...lookup,...include},'demo',providers),null)
})

test('domestic date history reports actual per-source counts, not guessed numbers or overall totals',()=>{
  const cross={source:'cn_crossref',status:'partial',date_stats:{checked:7,excluded:1,partial:3}}
  const row={...dateQuery,...include,sources:['crossref','cn_crossref','cn_doaj'],
    providers:[{...cross,source:'crossref',date_stats:{checked:99,excluded:0,partial:12}},cross,{source:'cn_doaj',status:'timeout'}]}
  const html=dateReport(row,k=>providers[k])
  assert.match(html,/核对 7 条 · 日期筛除 1 条 · 边界保留 3 条/)
  assert.match(html,/国内 · DOAJ.*来源超时/)
  assert.match(html,/去重前/)
  assert.doesNotMatch(html,/99|12 条|未命中/)
  assert.equal(dateReport({...row,kind:'doi'},String),'')
  assert.equal(dateReport(lookup,String),'')
  for(const date_stats of [null,{checked:3,excluded:-1,partial:1},{checked:3,excluded:2,partial:2},{checked:3,excluded:0,partial:'<img>'}]) {
    const unknown=dateReport({...row,providers:[{...cross,date_stats}]},String)
    assert.match(unknown,/未提供日期统计/)
    assert.doesNotMatch(unknown,/<img|核对 \d|边界保留 \d/)
  }
  const partial=historyPanel({...p,search_history:[row]})
  assert.match(partial,/date-report/)
  assert.match(partial,/部分重叠/)
})
test('Chinese title guidance only follows an empty domestic Crossref result, never an outage or date exclusion',()=>{
  const result=(query,excluded=0,status='empty')=>dateReport({...dateQuery,queries:[{source:'cn_crossref',topics:[query]}],
    providers:[{source:'cn_crossref',status,date_stats:{checked:excluded,excluded,partial:0}}]},String)
  assert.match(result('测试词'),/英文主题词.*DOI.*不会自动翻译/)
  assert.match(result('测试词',4),/日期筛除 4 条/)
  for(const html of [result('test'),result('测试词',4),result('测试词',0,'timeout')]) assert.doesNotMatch(html,/英文主题词/)
})

test('partial matches are scoped to the specific source, precision and true calendar overlap',()=>{
  const source={source:'cn_crossref',date:'2024-02',date_match:{start:'2024-02-01',end:'2024-02-29',
    date_from:'2024-02-29',date_to:'2024-03-15',precision:'month',partial:true}}
  const view=r=>dateOverlap({date:'2024-03-01',verified:true,source_records:[{source:'crossref',date:'2024-03-01'},r]},k=>providers[k])
  assert.match(view(source),/国内 · Crossref · 仅到月 2024-02/)
  assert.match(view(source),/2024-02-01 至 2024-02-29/)
  assert.doesNotMatch(view(source),/2024-03-01/)
  const annual={...source,date:'2024',date_match:{...source.date_match,precision:'year',start:'2024-01-01',end:'2024-12-31'}}
  assert.match(view(annual),/仅到年 2024/)
  for(const patch of [{partial:false},{partial:1},{end:'2024-02-28'},{end:'2024-02-30'},{date_from:'2024-03-01'},
    {date_from:'2024-02-01'},{start:'<img>'},{date_to:'2024-02-28'},{precision:'day'}])
    assert.equal(view({...source,date_match:{...source.date_match,...patch}}),'')
  for(const row of [{...source,source:'crossref'},{...source,date:'2024-01'},null,{}]) assert.equal(view(row),'')
  assert.equal(dateOverlap({},String),'')
})

test('the local date-pending filter is conditional, composable and checks source history only',()=>{
  const match={precision:'year',start:'2026-01-01',end:'2026-12-31',date_from:'2025-01-01',date_to:'2026-12-24',partial:true}
  const row={...paper,plan_id:'demo',date:'2026-01-01',title:'Example',source_records:[{source:'cn_doaj',date:'2026',date_match:match}]}
  const sample={...p,literature:[row],selected_bibliography_ids:[]}
  const data=new FormData()
  data.set('onlyOverlap','on')
  data.set('keyword','example')
  const criteria=readLibraryFilter(data)
  assert.match(filterTitle(criteria),/日期待核/)
  assert.ok(libraryMatches(row,criteria))
  assert.ok(!libraryMatches({...row,title:'Other'},criteria))
  assert.ok(!libraryMatches({...row,date:'2026',source_records:[]},criteria))
  assert.match(libraryForm(sample,criteria),/name="onlyOverlap"\s+checked/)
  assert.doesNotMatch(libraryForm(p,{}),/onlyOverlap/)
  assert.match(evidenceView({project:sample,search:resetSearch(sample)}),/data-act="overlapBooks"/)
  assert.ok(matches(row,resetSearch(sample)))
})

import { canCompareLi, liFrameDraft, liRuns, liPairs, liComparison, liTable } from '../assets/li-comparison.js'
import liTest from './li-comparison.cjs'

test('old trajectory with no lithium plan needs full provenance and a single gas-phase Li+ cluster',()=>{
  const {p,r}=liTest.sample()
  assert.ok(canCompareLi(p,r))
  assert.equal(p.plans.some(x=>x.id==='li-pbe0-svp'),false)
  const altered=change=>{
    const copy=structuredClone(p),batch=copy.results[1]
    change(copy,batch)
    assert.equal(canCompareLi(copy,batch),false)
  }
  for(const change of [{batch_source:'xyz'},{batch_source:'rdkit'},{complete:false},{success_count:2},
    {status:'failed'},{association:true},{comparison:true},{origin_sha256:'1'.repeat(64)},{source_run_id:r.run_id},
    {system_id:'s2'},{indices:[1,2,3]},{charge:0},{multiplicity:3}]) altered((_,b)=>Object.assign(b,change))
  for(const change of [{solvent:'水'},{cell:[1]},{pbc:[false,false,true]},{pbc:'false'},{periodic:true},
    {solvent_model:'alpb'},{selected_plan_id:'li-pbe0-svp'},{files:[]},{li_pbe0_reason:'test'}])
    altered(copy=>Object.assign(copy,change))
  for(const change of [{role:'surface'},{fragments:[[1,2]]},{charge:0},{multiplicity:3},{format:'pdb'}])
    altered(copy=>Object.assign(copy.systems[0],change))
  for(const element of ['F','Li','N','H']) altered(copy=>{copy.structures[0].atoms[0].element=element})
  altered((_,b)=>{b.frames[0].status='failed'})
  altered((_,b)=>{delete b.frames[0].raw_sha256})
  altered((_,b)=>{b.frames[0].frame_index=3})
  altered(copy=>{copy.results.push(copy.results[1])})
  altered(copy=>{copy.files.shift()})
})

test('single frame drafts bind the original number and the batch index, exact XYZ and state',async()=>{
  const {p,r,draft}=liTest.sample()
  for(const id of [3,1,2]) {
    const view=draft(id)
    assert.equal((await liFrameDraft(p,r,id,view)).systems[0].text,view.xyz)
    assert.equal(view.frame_index,[3,1,2].indexOf(id)+1)
  }
  for(const change of [{plan_id:'xtb-gfn2'},{source_index:3},{frame_index:2},{run_id:r.source_run_id},
    {source_run_id:r.run_id},{sha256:r.frames[0].frame_sha256},{warnings:null}])
    await assert.rejects(liFrameDraft(p,r,2,{...draft(2),...change}),/原帧/)
  for(const change of [{solvent:'water'},{selected_plan_id:'li-pbe0-svp'},{results:[]},{systems:[]}]){
    const view=draft(2)
    Object.assign(view.project,change)
    await assert.rejects(liFrameDraft(p,r,2,view),/原帧/)
  }
  const edited=draft(2)
  edited.project.systems[0].text=edited.xyz=edited.xyz.replace('2.2','2.4')
  await assert.rejects(liFrameDraft(p,r,2,edited),/原帧/)
  for(const change of [{charge:0},{multiplicity:2},{text:draft(1).xyz},{fragments:[[1,2]]}]){
    const view=draft(2)
    Object.assign(view.project.systems[0],change)
    await assert.rejects(liFrameDraft(p,r,2,view),/原帧/)
  }
})

test('manual record selection rejects wrong projects, wrong batches, reused points and incomplete rows',()=>{
  const {r,ids,records,chosen}=liTest.sample(),v=records[ids[1]],summary={id:ids[1],name:v.name}
  assert.equal(liRuns(summary,r,v),v)
  for(const change of [{project_id:ids[2]},{run_id:r.source_run_id},{name:'other'},{runs:[...v.runs,...v.runs]},
    {runs:[{...v.runs[0],energy_eh:Infinity}]},{runs:[{...v.runs[0],source_sha256:''}]}])
    assert.throws(()=>liRuns(summary,r,{...v,...change}),/记录不符/)
  const a=chosen.get(2),b=chosen.get(3)
  const pairs=liPairs(r,new Map([[2,a],[3,b]]))
  assert.deepEqual(pairs.map(x=>x.source_index),[3,2])
  assert.deepEqual(Object.keys(pairs[0]).sort(),['project_id','run_id','source_index'])
  for(const entries of [[],[[2,a]],[[2,a],[3,a]],[[2,a],[3,{...b,run_id:a.run_id}]],[[2,a],[3,{...b,project_id:a.project_id}]],
    [[2,a],[3,{}]],[[2,a],[3,b],[4,b]]]) assert.throws(()=>liPairs(r,new Map(entries)))
})

test('read-only same-geometry comparison checks the selected subset, two independent minima, safe markup and original data',()=>{
  const {p,r,chosen,preview}=liTest.sample()
  chosen.delete(1)
  const view=preview(liPairs(r,chosen))
  assert.equal(liComparison(p,r,chosen,view),view)
  assert.deepEqual(view.rows.map(x=>[x.source_index,x.frame_index]),[[3,1],[2,3]])
  assert.deepEqual([view.xtb_zero_source_index,view.pbe0_zero_source_index],[2,3])
  assert.ok(r.frames[2].relative_kj_mol>0)
  assert.equal(view.rows[1].xtb_relative_kj_mol,0)
  const html=liTable(view)
  assert.match(html,/覆盖 2 \/ 3 帧/)
  assert.match(html,/GFN2-xTB 零点为原帧 2，PBE0 零点为原帧 3/)
  assert.ok(html.includes(String(view.rows[0].xtb_relative_kj_mol)))
  assert.doesNotMatch(html,/<img|undefined|NaN/)
  assert.match(html,/&lt;img/)
  const bad=fn=>{
    const altered=structuredClone(view)
    fn(altered)
    assert.throws(()=>liComparison(p,r,chosen,altered),/不符/)
  }
  for(const change of [{preview_id:''},{project_id:chosen.get(2).project_id},{source_run_id:r.run_id},
    {geometry:'optimized'},{atom_count:24},{charge:0},{multiplicity:3},{coordinate_tolerance_angstrom:5.1e-9},
    {matched_count:3},{frame_count:2},{kj_mol_per_eh:2625.5},{xtb_zero_source_index:1},{pbe0_zero_source_index:2}])
    bad(x=>Object.assign(x,change))
  for(const change of [{max_delta_angstrom:5.02e-9},{max_delta_angstrom:-1},{xtb_relative_kj_mol:5.25},
    {pbe0_relative_kj_mol:NaN},{pbe0_energy_eh:-999},{frame_index:3},{source_index:2},{project_id:p.id},
    {version:'unknown'},{run_id:r.run_id},{xtb_frame_sha256:r.frames[2].frame_sha256},{pbe0_source_sha256:'1'.repeat(64)},
    {xtb_input_sha256:'1'.repeat(64)},{pbe0_geometry_sha256:''}]) bad(x=>Object.assign(x.rows[0],change))
  for(const change of [{basis:'def2-TZVP'},{medium:'water'},{grid_level:4},{threads:2},{density_fitting:true}])
    bad(x=>Object.assign(x.pbe0,change))
  bad(x=>x.rows.reverse())
  bad(x=>{x.xtb.accuracy=1})
  bad(x=>{x.xtb.tblite='other'})
  bad(x=>{x.projects[0].name='another record'})
})

import { publicLines, termCatalog, termAdvice, termEdit, findTerms } from '../assets/terms.js'

const termData={version:'1',warnings:[],entries:[
  {id:'carbonyl',zh:'羰基',en:'carbonyl',group:'反应',aliases:[]},
  {id:'addition',zh:'氧化加成',en:'oxidative addition',group:'反应',aliases:[]},
  {id:'diglyme',zh:'二甘醇二甲醚',en:'diglyme',group:'溶剂',aliases:['二乙二醇二甲醚']},
  {id:'cluster',zh:'水簇',en:'water cluster',group:'团簇',aliases:[]},
  {id:'water',zh:'水',en:'water',group:'团簇',aliases:['H2O']},
  {id:'solution',zh:'电解液',en:'electrolyte solution',group:'溶剂',aliases:[]},
  {id:'electrolyte',zh:'电解质',en:'electrolyte',group:'溶剂',aliases:[]}
]}
const pairedWord={kind:'equivalent',text:'carbonyl oxidative addition',ids:['carbonyl','addition']}
const oneTerm=(item=pairedWord)=>({version:'1',warnings:[],rows:[{index:0,reason:'',suggestions:[item]}]})

test('public line indexes preserve whitespace, protected terms and ordering through a single replacement',()=>{
  const raw='  有机化学  \r\n\r\n  羰基 氧化加成   \r\n0253-2786\n  \n'
  const lines=publicLines(raw)
  assert.deepEqual(lines.map(x=>x.line),[1,3,4])
  assert.deepEqual(lines.map(x=>x.term),['有机化学','羰基 氧化加成','0253-2786'])
  const skip=index=>({index,reason:'保留',suggestions:[]})
  const advice={version:'1',rows:[skip(0),{...oneTerm().rows[0],index:1},skip(2)],warnings:[]}
  const results=termAdvice(advice,termCatalog(termData),lines,[{name:'有机化学'}])
  const entry=results[1].suggestions[0]
  const edit=termEdit(raw,entry,true)
  assert.equal(edit.before,raw)
  assert.equal(edit.after,raw.replace('羰基 氧化加成',pairedWord.text))
  assert.equal(edit.count,3)
  assert.equal(edit.source.line,3)
  assert.equal(termEdit(raw,entry,false).after,raw+pairedWord.text)
  assert.throws(()=>termEdit('  '+raw,entry,true),/变化/)
  assert.throws(()=>termEdit(edit.after,entry,true),/变化/)
  const reverse=oneTerm({...pairedWord,text:'羰基 氧化加成'})
  assert.equal(termAdvice(reverse,termCatalog(termData),publicLines('Carbonyl OXIDATIVE ADDITION'))[0].suggestions[0].text,'羰基 氧化加成')
})

test('dictionary search respects groups, aliases, exact formula spelling and ambiguous short words',()=>{
  const terms=termCatalog(termData)
  assert.deepEqual(findTerms(terms,' 二乙二醇二甲醚 ','溶剂').map(x=>x.en),['diglyme'])
  assert.deepEqual(findTerms(terms,'DIGLYME','反应'),[])
  assert.equal(findTerms(terms,'DIGLYME','')[0].zh,'二甘醇二甲醚')
  const item={text:'水',kind:'equivalent',ids:['water']}
  assert.equal(termAdvice(oneTerm(item),terms,publicLines('H₂O'))[0].suggestions[0].text,'水')
  for(const word of ['CO','Co','No','NO','C','C++']) {
    assert.deepEqual(findTerms(terms,word,''),[])
    assert.throws(()=>termAdvice(oneTerm(item),terms,publicLines(word)))
  }
  for(const word of ['h2o','H²O','H2O other','氧化加成 羰基','《有机化学》','0253-2786','ISSN 0253-2786'])
    assert.throws(()=>termAdvice(oneTerm(item),terms,publicLines(word)))
  assert.throws(()=>termAdvice(oneTerm(item),terms,publicLines('H2O'),[{name:'H2O'}]))
})

test('a related term can only be appended, never substituted or silently duplicated',()=>{
  const data=oneTerm({kind:'equivalent',text:'electrolyte solution',ids:['solution']})
  data.rows[0].suggestions.push({kind:'related',text:'electrolyte',ids:['electrolyte']})
  const [equiv,expanded]=termAdvice(data,termCatalog(termData),publicLines('电解液'))[0].suggestions
  assert.equal(termEdit('电解液',equiv,true).after,'electrolyte solution')
  assert.throws(()=>termEdit('电解液',expanded,true))
  assert.equal(termEdit('电解液',expanded,false).after,'电解液\nelectrolyte')
  assert.throws(()=>termEdit('ELECTROLYTE\n电解液',expanded,false),/重复/)
  assert.throws(()=>termEdit('电解液\n electrolyte   solution  ',equiv,true),/重复/)
  assert.throws(()=>termEdit('氢键\n'.repeat(12),expanded,false),/12/)
  assert.equal(termEdit('',{text:'water',kind:'entry'},false).after,'water')
  data.rows[0].suggestions[1].kind='equivalent'
  assert.throws(()=>termAdvice(data,termCatalog(termData),publicLines('电解液')),/不一致/)
})

test('the assistant keeps the public 12 by 96 limit, no structure/file/credential-like test values',()=>{
  const text='铬'.repeat(96)
  assert.equal(publicLines((text+'\n').repeat(12)).length,12)
  for(const raw of [' ','\n\n',text+'氢','水\n'.repeat(13),'C 0.1 1 2','TEST-only.xyz','/demo/test',
    'TEST@invalid','水\u200b','SMILES TEST','TEST api_key','Bearer TEST-only','https://test.invalid',
    '0000-0000-0000-0000','TEST password']) {
    assert.throws(()=>publicLines(raw))
  }
})

test('bad catalog or response cannot introduce free text, shifted rows, unrecognized IDs or unverified term joins',()=>{
  const entries=termCatalog(termData),lines=publicLines('羰基 氧化加成')
  for(const change of [{version:1},{entries:[]},{entries:[termData.entries[0],termData.entries[0]]},{warnings:null},
    ...[{id:'../test'},{en:'<img src=x>'},{group:''},{aliases:[null]},{zh:'水\n氢键'}].map(x=>({entries:[{...termData.entries[0],...x}]}))])
    assert.throws(()=>termCatalog({...termData,...change}),/不一致/)
  for(const change of [{text:'extra words'},{kind:'other'},{ids:[]},{ids:['missing']},{text:'<img>'},
    {ids:['addition','carbonyl']},{text:'羰基 oxidative addition'}])
    assert.throws(()=>termAdvice(oneTerm({...pairedWord,...change}),entries,lines))
  for(const change of [{index:'0'},{index:1},{reason:'',suggestions:[]},{suggestions:Array(7).fill(pairedWord)}])
    assert.throws(()=>termAdvice({...oneTerm(),rows:[{...oneTerm().rows[0],...change}]},entries,lines))
  assert.throws(()=>termAdvice(oneTerm(),entries,[...lines,...lines]))
})

import { savedTrajectory, trajectoryBatchEntry } from '../assets/trajectory-batch.js'
import { parseCutoffs, checkedNeighbors, checkedNeighborPage, neighborExample } from '../assets/neighbors.js'
import { controls as neighborControls, results as neighborResults, memberChange } from '../assets/neighbor-view.js'

function nearFixture() {
  const {q,source,raw}=storedTrajectory(4,false)
  const origin=savedTrajectory(q,source)
  const request={plan_id:q.selected_plan_id,system_id:'s1',run_id:source.run_id,trajectory_sha256:raw.sha256,
    center:1,element:'H',cutoffs:[1,2]}
  const data={...request,preview_id:'0123456789abcdef'.repeat(2),center_element:'O',frame_count:4,
    candidate_count:4,atom_count:6,warnings:['<untrusted>'],frames:[
      {frame:1,nearest_atom:2,nearest_distance:1,counts:[1,2],changed:[false,false]},
      {frame:2,nearest_atom:3,nearest_distance:.99,counts:[1,2],changed:[true,false]},
      {frame:3,nearest_atom:3,nearest_distance:1.0000000001,counts:[0,2],changed:[true,false]},
      {frame:4,nearest_atom:3,nearest_distance:2,counts:[0,1],changed:[false,true]}],
    summaries:[
      {cutoff:1,mean_count:.5,min_count:0,max_count:1,empty_frames:2,changes:2,same_count_changes:1,
        histogram:[{count:0,frames:2,fraction:.5},{count:1,frames:2,fraction:.5}]},
      {cutoff:2,mean_count:1.75,min_count:1,max_count:2,empty_frames:0,changes:1,same_count_changes:0,
        histogram:[{count:1,frames:1,fraction:.25},{count:2,frames:3,fraction:.75}]}]}
  return {q,source,origin,request,data}
}
test('neighbor cutoffs support explicit Å lists only, without sorting or dropping invalid entries',()=>{
  assert.deepEqual(parseCutoffs(' 2.1， 2.3、2.5 '),[2.1,2.3,2.5])
  assert.deepEqual(parseCutoffs('1e-12 .2 1e6'),[1e-12,.2,1000000])
  assert.deepEqual(parseCutoffs('5e-324'),[Number.MIN_VALUE])
  for(const s of ['',' ','0','-0','-1','1e-400','1e500','Infinity','1.0,','1 1','1.0 1.00',
    '1.2 1.1','1 2 3 4','1,，2','1.5 Å','0xff','1_000','NaN','1000000.001']) assert.equal(parseCutoffs(s),undefined,s)
})
test('neighbor source supports saved unmeasured, non-xTB trajectories, never inherits a different run',()=>{
  const {q,source}=nearFixture()
  q.selected_plan_id=q.plans[0].id=source.plan_id='hf-sto3g'
  assert.equal(savedTrajectory(q,source).count,4)
  const entry=trajectoryBatchEntry(q,source,3)
  assert.match(entry,/neighborOpen/)
  assert.doesNotMatch(entry,/trajectoryBatch/)
  assert.ok(!savedTrajectory(q,{...source}))
  for(const v of [{results:[source,source]},{selected_plan_id:'other'},{files:[]},{files:[...q.files,...q.files]},
    {structures:[{...q.structures[0],periodic:true}]},{systems:[{...q.systems[0],role:'macromolecule'}]}])
    assert.ok(!savedTrajectory({...q,...v},source))
  for(const change of [{run_id:'000000000000'},{system_id:'s2'},{scope:'plan'},{kind:'json'},{sha256:''},{size:0}])
    assert.ok(!savedTrajectory({...q,files:[{...q.files[0],...change}]},source))
  for(const change of [{status:'failed'},{source:'import'},{engine:'rdkit'},{frame_count:3},{plan_id:'other'}]) {
    const r={...source,...change}
    assert.doesNotMatch(trajectoryBatchEntry({...q,results:[r]},r,0),/neighborOpen/)
  }
})
test('neighbor example requires the actual matching system and original XYZ digest; display escapes names and notes',()=>{
  const {q,source,origin,data}=nearFixture()
  const sample={center:1,element:'H',cutoffs:[1,2],trajectory_sha256:origin.raw.sha256}
  const boot={examples:[{name:'二甘醇二甲醚与锂离子',systems:[q.systems[0]]}],xtb_batch_example:'synthetic',
    xtb_trajectory_example:{system_id:'s1',text:'synthetic',neighbors:sample}}
  assert.equal(neighborExample(q,boot,source,origin.raw),sample)
  assert.equal(neighborExample(q,boot,source,{sha256:'c'.repeat(64)}),undefined)
  assert.equal(neighborExample({...q,systems:[{...q.systems[0],charge:1}]},boot,source,origin.raw),undefined)
  origin.st.name='<synthetic>'
  const controls=neighborControls({source:origin,r:source,example:sample})
  assert.match(controls,/&lt;synthetic&gt;/)
  assert.doesNotMatch(controls,/<synthetic>/)
  assert.match(controls,/neighborPreview" disabled/)
  assert.match(neighborResults({data}),/&lt;untrusted&gt;/)
  assert.doesNotMatch(neighborResults({data}),/neighborBatch|<untrusted>/)
})
test('neighbor summary keeps all zero frames, exact boundary classification and same-count swaps',()=>{
  const {origin,request,data}=nearFixture()
  assert.ok(checkedNeighbors(data,request,origin))
  for(const change of [{run_id:'000000000000'},{plan_id:'other'},{system_id:'s2'},{trajectory_sha256:'a'},
    {preview_id:'expired'},{center:4},{center_element:'X'},{candidate_count:5},{frame_count:2},{frames:[]},
    {cutoffs:[1,2.0001]},{summaries:null},{atom_count:0},{element:'O'},{warnings:[null]}])
    assert.ok(!checkedNeighbors({...data,...change},request,origin))
  for(const corrupt of [
    d=>d.frames[0].nearest_atom=1,d=>d.frames[0].nearest_distance=1+Number.EPSILON,d=>d.frames[0].changed[0]=true,
    d=>d.frames[1].changed[0]=false,d=>d.frames[2].nearest_distance=NaN,d=>d.frames[3].counts=[1,0],
    d=>d.frames[2].frame=2,d=>d.summaries[0].empty_frames=0,d=>d.summaries[0].histogram.reverse(),
    d=>d.summaries[0].histogram[0].fraction=1,d=>d.summaries[1].same_count_changes=2]) {
    const copy=structuredClone(data)
    corrupt(copy)
    assert.ok(!checkedNeighbors(copy,request,origin))
  }
})
test('neighbor page binds run, preview, section, frame, offset, atom numbering, fraction and inclusive distances',()=>{
  const {origin,request,data}=nearFixture()
  const params={section:'frame',offset:0,frame:1}
  const base={...params,preview_id:data.preview_id,run_id:request.run_id,total:4}
  const page={...base,rows:[2,3,5,6].map((atom,i)=>({atom,distance:[1,2,3,3][i],inside:[i===0,i<=1]}))}
  const valid=p=>checkedNeighborPage(p,data,origin.st,params)
  assert.ok(valid(page))
  for(const change of [{section:'atoms'},{total:5},{offset:1},{frame:null},{frame:2},{preview_id:'b'.repeat(32)},
    {run_id:'deadbeef0000'},{rows:[]},{rows:[...page.rows].reverse()}]) assert.ok(!valid({...page,...change}))
  for(const corrupt of [p=>p.rows[1].atom=2,p=>p.rows[1].inside[1]=false,p=>p.rows[2].distance=NaN,
    p=>p.rows[0].distance=.98,p=>p.rows[2].atom=6,p=>p.rows[2].atom=4,p=>p.rows[1].distance=1.0]) {
    const copy=structuredClone(page)
    corrupt(copy)
    assert.ok(!valid(copy))
  }
  const atoms={...base,section:'atoms',frame:null,rows:[2,3,5,6].map((atom,i)=>({
    atom,occurrences:i<2?[1,3+i]:[0,0],fractions:i<2?[.25,(3+i)/4]:[0,0]}))}
  const check=()=>checkedNeighborPage(atoms,data,origin.st,{section:'atoms',offset:0})
  assert.ok(check())
  atoms.rows[3].fractions[1]=.5
  assert.ok(!check())
  atoms.rows.pop()
  assert.ok(!check())
})

test('neighbor changes require adjacent complete, explicitly opened memberships of the same preview',()=>{
  const {data}=nearFixture()
  const view=(frame,atom)=>({preview_id:data.preview_id,offset:0,frame,rows:[{atom,inside:[true,true]}]})
  const a=view(1,2),b=view(2,3)
  assert.match(memberChange(data,0,[b,a]),/原帧 1 → 2.*进入 H3 · 离开 H2/)
  assert.equal(memberChange(data,0,[a,b]),memberChange(data,0,[b,a]))
  assert.equal(memberChange(data,0,[b]),'')
  for(const invalid of [{offset:50},{frame:4},{preview_id:'other'},{rows:[]}])
    assert.equal(memberChange(data,0,[a,{...b,...invalid}]),'')
  assert.equal(memberChange(data,1,[a,b]),'')
})

import { cameraStart, checkedStructure, diagram, projectedAtoms, structureSVG } from '../assets/neighbor-figure.js'

function viewFixture(frame=2,k=1) {
  const {origin:{st},request,data}=nearFixture()
  const q={...request,preview_id:data.preview_id,frame,cutoff_index:k,focus_atom:2}
  const row=data.frames[frame-1],prev=data.frames[frame-2]
  const inside=k===2,first=frame===1
  const s={...q,center_element:'O',center_xyz:[0,0,0],previous_frame:prev?.frame??null,
    previous_count:prev?.counts[k-1]??null,cutoff:k,count:row.counts[k-1],candidate_count:4,limit:48,omitted:0,
    entered:first?null:inside?0:1,left:first?null:inside?0:1,retained:first?null:inside?2:0,
    warnings:['<untrusted>'],atoms:[
      {atom:2,xyz:[first?1:1.1,0,0],distance:first?1:1.1,previous_distance:first?null:1,
        status:first?'initial':inside?'retained':'left'},
      {atom:3,xyz:[0,first?1.1:.99,0],distance:first?1.1:.99,previous_distance:first?null:1.1,
        status:first?inside?'initial':'outside':inside?'retained':'entered'},
      {atom:5,xyz:[0,0,3],distance:3,previous_distance:first?null:3,status:'outside'},
      {atom:6,xyz:[0,0,-3],distance:3,previous_distance:first?null:3,status:'outside'}
    ].sort((a,b)=>a.distance-b.distance)}
  const boot={version:'0.17.0',attribution:{source:'https://github.com/JuuWaii/molweave',
    copyright:'Copyright (c) 2026 MolWeave contributors'}}
  return {s,q,data,st,boot}
}
test('raw structure ties to current run, frame, focus, radius and verified preview',()=>{
  const {s,q,data,st}=viewFixture()
  const valid=x=>checkedStructure(x,q,data,st)
  assert.ok(valid(s))
  for(const diff of [
    {plan_id:'other'},{system_id:'s2'},{run_id:'abcdef012346'},{center:4},{element:'O'},{center_element:'N'},
    {trajectory_sha256:'b'.repeat(64)},{preview_id:'x'.repeat(32)},{cutoffs:[2,3]},{cutoff:2},{cutoff_index:2},
    {focus_atom:null},{frame:3},{previous_frame:null},{candidate_count:3},{count:2},{previous_count:0},
    {entered:0},{left:0},{retained:1},{limit:50},{omitted:1},{atoms:[]},{center_xyz:[1,0,0]},
    {center_xyz:[NaN,0,0]},{warnings:null}]) assert.ok(!valid({...s,...diff}),JSON.stringify(diff))
  assert.ok(!checkedStructure({...s,focus_atom:1},{...q,focus_atom:1},data,st))
})
test('raw structure verifies exact membership, previous nearest, element and coordinate agreement',()=>{
  for(const frame of [1,2]) for(const k of [1,2]) {
    const {s,q,data,st}=viewFixture(frame,k)
    assert.ok(checkedStructure(s,q,data,st))
    for(const corruption of [
      r=>r.atoms.reverse(),r=>r.atoms.pop(),r=>r.atoms[1].atom=4,r=>r.atoms[2].atom=6,
      r=>r.atoms[1].distance+=1e-7,r=>r.atoms[0].distance=Infinity,r=>r.atoms[0].status='outside',
      r=>r.atoms.at(-1).xyz.push(5),r=>r.atoms[2].xyz[1]=NaN,r=>r.atoms.find(a=>a.atom===2).previous_distance=1.00000001
    ]) {
      const copy=structuredClone(s)
      corruption(copy)
      assert.ok(!checkedStructure(copy,q,data,st))
    }
  }
})
test('original absolute XYZ translates without moving the centered projection; yaw and pitch move candidates',()=>{
  const {s}=viewFixture()
  const initial={yaw:0,pitch:0}
  const at=projectedAtoms(s,initial),moved=projectedAtoms(s,{yaw:90,pitch:0})
  assert.equal(at.find(p=>p.id===2).x,280+153*1.1/3)
  assert.ok(Math.abs(moved.find(p=>p.id===2).x-280)<1e-9)
  assert.equal(moved.find(p=>p.id===5).x,433)
  const copy=structuredClone(s)
  copy.center_xyz=[1,2,3]
  copy.atoms.forEach(a=>{a.xyz=a.xyz.map((v,i)=>v+copy.center_xyz[i])})
  assert.equal(diagram(copy,initial).markup,diagram(s,initial).markup)
  assert.notEqual(diagram(s,initial).markup,diagram(s,cameraStart()).markup)
  assert.doesNotMatch(diagram(s,cameraStart()).markup,/data-near-atom/)
})
test('exports include shown frame, distances, provenance and license only, never the DOM or query identifiers',()=>{
  const {s,q,data,st,boot}=viewFixture()
  assert.ok(checkedStructure(s,q,data,st))
  const source={...s,private_name:'do-not-copy',comment:'file:///tmp/private',unexpected:'<script>'}
  const svg=structureSVG(source,cameraStart(),boot)
  for(const v of [boot.version,'MolWeave contributors','非商业','原帧 2','进入 1','离开 1','1.1','0.99',s.trajectory_sha256])
    assert.ok(svg.includes(v))
  for(const v of ['do-not-copy','file:///','script','href=','untrusted','data-near-atom',s.run_id,s.preview_id])
    assert.ok(!svg.includes(v))
  assert.throws(()=>structureSVG(source,cameraStart(),{...boot,version:'0.17.0<unsafe>'}))
  assert.throws(()=>structureSVG(source,cameraStart(),{...boot,attribution:{source:'file:///test'}}))
})
test('a dense end-on view retains center and focus labels, with bounded label count and finite markup',()=>{
  const {s,boot}=viewFixture()
  s.atoms=Array.from({length:48},(_,i)=>({
    atom:i+2,xyz:[0,0,(i+1)*Number.MIN_VALUE],status:'retained',distance:(i+1)*Number.MIN_VALUE,previous_distance:.9
  }))
  s.focus_atom=49
  s.omitted=4
  s.candidate_count=52
  for(const compact of [true,false]) {
    const camera={yaw:0,pitch:0,compact}
    const chart=diagram(s,camera)
    assert.match(chart.markup,/>O1</)
    assert.match(chart.markup,/>H49</)
    assert.ok(chart.unlabeled>=37)
    assert.doesNotMatch(structureSVG(s,camera,boot),/NaN|Infinity|undefined/)
  }
})

import { checklistHTML, checklistItem, checklistMatch, checklistController } from '../assets/checklist.js'
import { referenceLocation } from '../assets/evidence.js'
const clRow={
  id:'reference-test',title:'示例 · 非真实论文',journal:'模拟中文期刊',doi:'10.5555/demo',date:'2025',date_precision:'year',
  method_verified:false,cited_method:'RMSD',cited_basis:'几何统计不适用轨道基组',locator:'合成定位',coverage:'candidate',evidence_type:'builtin',
  rankings:{jcr:[{rank:'Q3',origin:'user',category:'测试学科',year:2025,source:'TEST ONLY',index:'ESCI'}],cas:[]},
  eligible:{jcr:false,cas:false,saved:false},selected:false,
  issues:[{code:'date_incomplete',scope:'common',label:'日期待核',action:'核对发表日'},
    {code:'jcr_outside',scope:'jcr',label:'档位不足',action:'独立核实分区'}]
}
test('checklist accepts only a same-row conjunction and never promotes method, rank or ordinary status',()=>{
  const good={...clRow,method_verified:true,evidence_type:'user',eligible:{jcr:true,cas:true,saved:false}}
  const only={...clRow,ordinary_only:true,evidence_type:'unverified'}
  assert.ok(checklistMatch(good,{metric:'both',kind:'user',query:' DeMO '}))
  assert.ok(!checklistMatch(good,{metric:'saved'}))
  assert.ok(checklistMatch({...good,selected:true},{metric:'invalid'}))
  assert.ok(!checklistMatch({...good,selected:true},{metric:'available'}))
  assert.ok(!checklistMatch({...good,eligible:{jcr:true,cas:false,saved:true}},{metric:'both'}))
  assert.ok(checklistMatch({...good,eligible:{jcr:true,cas:false,saved:true}},{metric:'available'}))
  assert.ok(checklistMatch(only,{kind:'ordinary'})&&!checklistMatch(only,{kind:'unverified'}))
  assert.ok(checklistMatch(clRow,{kind:'missing-method',issue:'jcr_outside',query:' rmsd '}))
  assert.ok(!checklistMatch(clRow,{kind:'has-method'})&&!checklistMatch(clRow,{kind:'user'}))
  assert.ok(!checklistMatch(clRow,{kind:'builtin',query:'模拟中文',issue:'missing_doi'}))
  assert.ok(checklistMatch(clRow,{kind:'builtin',query:'模拟中文',issue:'date_incomplete'}))
  assert.ok(!checklistMatch(clRow,{metric:'jcr'}))
})
test('checklist escapes all article, source and review text and shows all blockers without activating links',()=>{
  const raw='<img src=x onerror=alert(1)> "demo" & <script>'
  const html=checklistItem({...clRow,title:raw,cited_basis:raw,locator:raw,doi:'https://example.invalid/test',
    scie_source:raw,relevance:raw,rankings:{...clRow.rankings,jcr:[...clRow.rankings.jcr,{category:raw,source:raw,rank:'Q4',year:2025}]}},0,{method:'演练方法',basis:'演练基组'})
  assert.doesNotMatch(html,/<img|<script|href=|<a /)
  assert.ok(html.includes(esc(raw)))
  for(const token of ['演练方法','演练基组','精度至年','ESCI','Q3','Q4','分区不在前两档','测试学科','2025','用户受信表','日期待核','核对发表日','档位不足','独立核实分区','暂无可核实分区'])
    assert.ok(html.includes(token),token)
})
test('checklist scope always shows saved selection and distinct draft, empty lists have no exports',()=>{
  const s=resetSearch(p)
  s.scheme='cas'
  const data={notes:[],plan,saved_filter:{scheme:'jcr',ranks:['Q1']},summary:{total:0,jcr:0,cas:0,both:0,saved:0,
    selected:0,selected_valid:0,selected_invalid:0,issues:[]}}
  const state={project:p,search:s}
  const empty=checklistHTML(data,state)
  assert.match(empty,/暂无题录/)
  assert.doesNotMatch(empty,/checklistDownload|cl-query/)
  const full=checklistHTML({...data,summary:{...data.summary,total:1,selected:1,selected_invalid:1}},state)
  for(const label of ['JCR JIF Q1','中科院大类','尚未保存','已失效 1 篇','下载整份清单','全部 1 条','用户核对自由文本'])
    assert.ok(full.includes(label),label)
  assert.equal(s.scheme,'cas')
  assert.equal(s.ids.size,0)
  const old={...p,literature:[{...paper,in_window:false}],selected_literature_ids:[paper.id]}
  const aged=checklistHTML({...data,summary:{...data.summary,total:1,selected:1,selected_invalid:1}},
    {project:old,search:resetSearch(old)})
  assert.match(aged,/已失效 1 篇/)
  assert.doesNotMatch(aged,/尚未保存/)
})
test('reference jump uses stable recent-first order without rewriting the active search',()=>{
  const first={id:'source',sources:['local']}
  const recent=Array.from({length:18},(_,idx)=>({id:'new'+idx,sources:['import']}))
  const book={id:'bib-extra',plan_id:'demo',curation:{kind:'manual'}}
  const project={...p,literature:[first,...recent],curated:[book]}
  const s=resetSearch(project)
  s.library.recent=new Set(recent.map(r=>r.id))
  s.library.restored=book.id
  assert.deepEqual(referenceLocation(project,s,first),{view:'pending',source:'',page:1})
  assert.deepEqual(referenceLocation(project,s,book),{view:'library',source:'',page:0})
  s.source='local'
  assert.deepEqual(referenceLocation(project,s,first),{view:'pending',source:'local',page:0})
  assert.deepEqual(referenceLocation(project,s,recent[16]),{view:'pending',source:'',page:1})
  assert.equal(s.source,'local')
  s.library.filter.selected=true
  assert.equal(referenceLocation(project,s,book),null)
  assert.equal(s.library.ids.size,0)
})
test('late checklist responses cannot reopen a dismissed modal or show a previous project',async()=>{
  let done
  const state={project:p,step:4}
  const ui=checklistController({state,busy:(_,fn)=>fn(),api:()=>new Promise(resolve=>{done=resolve}),
    endpoint:x=>x,dialog:()=>assert.fail('stale modal')})
  const opened=ui.actions.checklistOpen()
  ui.destroy()
  done({})
  await opened
  const other=ui.actions.checklistOpen()
  state.project={...p,id:'other'}
  done({})
  await other
})

import { gridController, gridEntry, gridPreviewHTML, gridResultHTML, gridRuns, validGridPreview, validGridResult } from '../assets/grid.js'

function gridCase() {
  const cp={id:'cp2k-pbe',ready:true,engines:['cp2k'],method:'PBE',basis:'Synthetic orbitals'}
  const cell=[[10,0,0],[0,10,0],[0,0,10]]
  const system={name:'Test only',id:'s1',role:'bulk',format:'poscar',charge:0,multiplicity:1}
  const run={id:'a'.repeat(32),status:'success',plan_id:cp.id,created_at:'2026-01-12T00:00:00Z'}
  const project={id:'synthetic',selected_plan_id:cp.id,plans:[cp],systems:[system],grid_runs:[run],
    structures:[{periodic:true,atoms:[{element:'Si'},{element:'O'}],cell}]}
  const base={plan_id:cp.id,atom_count:2,source_sha256:'c'.repeat(64),
    method:cp.method,basis:cp.basis,volume_a3:1000,k_mesh:[8,8,8],warnings:[]}
  const points=Array.from('abcd',(id,i)=>({id,cutoff_ry:i%2?650:500,rel_cutoff_ry:i<2?60:80}))
  const preview={...base,system_id:'s1',system_name:system.name,cell,preview_id:'b'.repeat(32),points,
    ready:false,point_timeout:300,timeout:1200,detail:'TEST ONLY <script>',elements:['Si','O']}
  const result={...base,status:'success',run_id:run.id,created_at:run.created_at,snapshot_id:'c'.repeat(32),
    points:points.map(t=>({...t,status:'success',energy_eh:-8.000001,message:'synthetic'})),
    comparisons:['ab','cd','ac','bd'].map(([from,to],i)=>({from,to,parameter:i<2?'CUTOFF':'REL_CUTOFF',
      delta_mev_per_atom:0,max_force_delta_ev_a:i?0:1.234567890123e-14,atom:1,element:'Si'}))}
  return {project,preview,result}
}

test('CP2K grid preview keeps the no-engine route offline and rejects conflicting settings',()=>{
  const {project:p,preview:v}=gridCase()
  assert.ok(validGridPreview(p,v))
  const html=gridPreviewHTML(v)
  assert.match(html,/gridInputs/)
  assert.doesNotMatch(html,/grid-consent|gridRun|<script>/)
  assert.match(gridPreviewHTML({...v,ready:true}),/data-act="gridRun" disabled/)
  for(const patch of [{method:'PBE-D3'},{d3:true},{basis:'mismatch'},{system_id:'s2'},{ready:1},{atom_count:3},
    {elements:['O','Si']},{volume_a3:1000.000001},{k_mesh:[8,9,8]},{k_mesh:[1,1,0]},
    {points:[...v.points].reverse()},{points:v.points.slice(1)},{preview_id:''},{source_sha256:'x'},
    {cell:v.cell.toReversed()},{point_timeout:301},{timeout:1199}])
    assert.equal(validGridPreview(p,{...v,...patch}),false)
  for(const patch of [{role:'surface'},{format:'xyz'},{charge:1},{multiplicity:2}])
    assert.equal(validGridPreview({...p,systems:[{...p.systems[0],...patch}]},v),false)
})
test('CP2K independent index supports older projects, never declares rows verified and counts switch losses',()=>{
  const {project:p}=gridCase()
  const old={...p,grid_runs:undefined}
  assert.deepEqual(gridRuns(old),[])
  assert.match(gridEntry(old),/gridPreview/)
  assert.doesNotMatch(gridEntry(old),/gridResult/)
  assert.match(gridEntry(p),/待复核/)
  assert.doesNotMatch(gridEntry(p),/四点复核通过/)
  assert.equal(gridEntry({...p,selected_plan_id:'hf-sto3g'}),'')
  assert.equal(gridEntry({...p,plans:[{...p.plans[0],ready:false}]}),'')
  const target={id:'cp2k-pbe-d3'}
  const change={preview_id:'test',plan_id:target.id,current_plan_id:p.selected_plan_id,requires_confirmation:true,
    counts:{results:0,files:0,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,grid_runs:1}}
  assert.match(switchPrompt(p,target,change,false),/网格实验 1 批/)
  assert.throws(()=>switchPrompt(p,target,{...change,requires_confirmation:false},false))
  assert.throws(()=>switchPrompt(old,target,change,false))
})
test('CP2K grid comparison requires the same experiment, all four directed edges and ordered atom identity',()=>{
  const {project:p,result:v}=gridCase()
  const valid=x=>validGridResult(p,x,v.run_id)
  assert.ok(valid(v))
  assert.ok(!validGridResult({...p,grid_runs:[...p.grid_runs,...p.grid_runs]},v,v.run_id))
  for(const patch of [{status:'failed'},{plan_id:'other'},{run_id:'a'},{created_at:'wrong'},{snapshot_id:''},
    {points:v.points.slice(0,-1)},{points:v.points.map(t=>({...t,energy_eh:Infinity}))},{comparisons:v.comparisons.slice(1)}])
    assert.ok(!valid({...v,...patch}))
  for(const patch of [{to:'d'},{parameter:'REL_CUTOFF'},{element:'O'},{atom:0},{atom:3},
    {max_force_delta_ev_a:-1},{delta_mev_per_atom:NaN},{max_force_delta_ev_a:Infinity}])
    assert.ok(!valid({...v,comparisons:[{...v.comparisons[0],...patch},...v.comparisons.slice(1)]}))
  const html=gridResultHTML(v)
  assert.match(html,/1\.234567890123e-14/)
  assert.match(html,/Si1/)
  assert.doesNotMatch(html,/NaN|Infinity/)
})
test('CP2K logs retain printed precision and reject inconsistent displayed values',()=>{
  const {project:p,result:v}=gridCase()
  const point=v.points[0]
  point.energy_eh=-80
  point.energy_eh_printed='-80.000000000000001'
  point.scf_steps=120
  assert.ok(validGridResult(p,v,v.run_id))
  assert.match(gridResultHTML(v),/-80\.000000000000001 Eh · SCF 120 步/)
  for(const patch of [{energy_eh_printed:'-81'}, {energy_eh_printed:'<i>0</i>'}, {scf_steps:0}, {scf_steps:true}])
    assert.ok(!validGridResult(p,{...v,points:[{...point,...patch},...v.points.slice(1)]},v.run_id))
})
test('CP2K failure and cancellation have diagnostic downloads but never show incomplete comparisons',()=>{
  for(const status of ['failed','cancelled']) {
    const {project:p,result:v}=gridCase()
    v.status=p.grid_runs[0].status=status
    v.points=v.points.map((t,i)=>i?{...t,status:i===1?status:'skipped',energy_eh:null}:t)
    assert.ok(!validGridResult(p,v,v.run_id))
    v.comparisons=[]
    assert.ok(validGridResult(p,v,v.run_id))
    assert.match(gridResultHTML(v),/下载诊断 ZIP/)
    assert.doesNotMatch(gridResultHTML(v),/cg-deltas|cg-scale|复核通过/)
    v.points[3]={...v.points[0],...{id:'d',rel_cutoff_ry:80,cutoff_ry:650}}
    assert.ok(!validGridResult(p,v,v.run_id))
  }
})
test('late grid preview cannot survive a project switch, navigate away or reuse consent',async()=>{
  const {project,preview}=gridCase(),state={project,step:2}
  let resolve
  const requests=[]
  const ui=gridController({state,endpoint:p=>p,busy:(_,fn)=>fn(),api:(url,body)=>{
    requests.push([url,body])
    return new Promise(accept=>{resolve=accept})
  },dialog:()=>assert.fail('unexpected dialog')})
  const pending=ui.actions.gridPreview({dataset:{act:'gridPreview'}})
  state.project={...project,id:'different'}
  resolve(preview)
  await pending
  ui.destroy()
  ui.actions.gridRun({dataset:{act:'gridRun'}})
  assert.deepEqual(requests,[['/cp2k/grid/preview',{plan_id:project.selected_plan_id}]])
})

import { gridFileError, sameGridOrigin, validOrigin } from '../assets/grid-import.js'
import { importReviewHTML, validImportPreview } from '../assets/grid.js'

function receivingGrid() {
  const {project,preview,result}=gridCase()
  const origin={kind:'external',archive_sha256:'f'.repeat(64),source_sha256:'e'.repeat(64),
    archive_version:'0.20.0',run_version:'0.19.0',cp2k_version:'2025.1',
    run_id:'d'.repeat(32),created_at:'2026-01-10T10:04:00.000+00:00'}
  const points=result.points.map(t=>({...t,energy_eh_printed:'-8.0000010000000',scf_steps:12}))
  const {cell,elements,system_name,preview_id}=preview
  const view={...result,points,origin,d3:false,system_name,cell,elements,preview_id}
  for(const k of ['snapshot_id','created_at','run_id']) delete view[k]
  return {project,origin,view,record:{...result,origin,points}}
}
test('CP2K import guards a single original ZIP of at most 48 MiB before reading bytes',()=>{
  const file={name:'test.X.ZIP',size:48*1024**2}
  assert.equal(gridFileError([file]),'')
  for(const files of [null,[],[file,file],[{...file,name:'x.zip.exe'}],[{...file,size:0}],[{...file,size:file.size+1}]])
    assert.ok(gridFileError(files))
})
test('CP2K origin pairs native archive and run versions with two distinct digests',()=>{
  const {origin:o}=receivingGrid()
  assert.ok(validOrigin(o))
  assert.ok(validOrigin({...o,archive_version:'0.19.0'}))
  assert.ok(validOrigin({...o,run_version:'0.20.0'}))
  assert.ok(validOrigin({...o,run_version:'0.21.0',archive_version:'0.21.0'}))
  assert.ok(validOrigin({...o,run_version:'0.19.0',archive_version:'0.21.0'}))
  assert.ok(!validOrigin({...o,run_version:'0.21.0',archive_version:'0.20.0'}))
  for(const run_version of ['0.19.0','0.20.0','0.21.0','0.22.0'])
    assert.ok(validOrigin({...o,run_version,archive_version:'0.22.0'}))
  assert.ok(!validOrigin({...o,run_version:'0.22.0',archive_version:'0.21.0'}))
  for(const run_version of ['0.19.0','0.20.0','0.21.0','0.22.0','0.23.0','0.24.0'])
    assert.ok(validOrigin({...o,run_version,archive_version:'0.24.0'}))
  for(const run_version of ['0.19.0','0.20.0','0.21.0','0.22.0','0.23.0','0.24.0','0.25.0'])
    assert.ok(validOrigin({...o,run_version,archive_version:'0.25.0'}))
  assert.ok(!validOrigin({...o,run_version:'0.23.0',archive_version:'0.22.0'}))
  assert.ok(!validOrigin({...o,run_version:'0.24.0',archive_version:'0.23.0'}))
  assert.ok(!validOrigin({...o,run_version:'0.25.0',archive_version:'0.24.0'}))
  for(const run_version of ['0.19.0','0.20.0','0.21.0','0.22.0','0.23.0','0.24.0','0.25.0','0.26.0','0.27.0','0.28.0','0.29.0','0.30.0','0.31.0','0.32.0','0.33.0','0.34.0','0.35.0','0.36.0','0.37.0','0.38.0','0.39.0','0.40.0','0.41.0','0.42.0','0.43.0','0.44.0','0.45.0','0.46.0','0.47.0','0.48.0','0.49.0','0.50.0','0.51.0','0.52.0','0.53.0','0.54.0','0.55.0','0.56.0','0.57.0','0.58.0','0.59.0','0.60.0','0.61.0','0.62.0','0.63.0','0.64.0','0.65.0','0.66.0','0.67.0','0.68.0','0.69.0','0.70.0','0.71.0','0.72.0','0.73.0','0.74.0','0.75.0','0.76.0','0.77.0','0.78.0','0.79.0','0.80.0','0.81.0','0.82.0','0.83.0','0.84.0','0.85.0','0.86.0','0.87.0','0.88.0','0.89.0','0.90.0','0.91.0','0.92.0','0.93.0','0.94.0','0.95.0','0.96.0','0.97.0','0.98.0','0.99.0','0.100.0']) {
    assert.ok(validOrigin({...o,run_version,archive_version:'0.100.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.101.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.102.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.103.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.104.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.105.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.106.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.107.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.108.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.109.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.110.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.111.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.112.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.113.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.114.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.115.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.116.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.117.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.118.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.119.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.120.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.121.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.122.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.123.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.124.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.125.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.126.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.127.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.128.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.129.0'}))
    assert.ok(validOrigin({...o,run_version,archive_version:'0.130.0'}))
  }
  assert.ok(validOrigin({...o,run_version:'0.101.0',archive_version:'0.101.0'}))
  assert.ok(validOrigin({...o,run_version:'0.101.0',archive_version:'0.102.0'}))
  assert.ok(validOrigin({...o,run_version:'0.101.0',archive_version:'0.103.0'}))
  assert.ok(validOrigin({...o,run_version:'0.101.0',archive_version:'0.104.0'}))
  assert.ok(validOrigin({...o,run_version:'0.102.0',archive_version:'0.102.0'}))
  assert.ok(validOrigin({...o,run_version:'0.102.0',archive_version:'0.103.0'}))
  assert.ok(validOrigin({...o,run_version:'0.102.0',archive_version:'0.104.0'}))
  assert.ok(validOrigin({...o,run_version:'0.103.0',archive_version:'0.103.0'}))
  assert.ok(validOrigin({...o,run_version:'0.103.0',archive_version:'0.104.0'}))
  assert.ok(validOrigin({...o,run_version:'0.104.0',archive_version:'0.104.0'}))
  assert.ok(validOrigin({...o,run_version:'0.104.0',archive_version:'0.105.0'}))
  assert.ok(validOrigin({...o,run_version:'0.105.0',archive_version:'0.105.0'}))
  assert.ok(validOrigin({...o,run_version:'0.105.0',archive_version:'0.106.0'}))
  assert.ok(validOrigin({...o,run_version:'0.106.0',archive_version:'0.106.0'}))
  assert.ok(validOrigin({...o,run_version:'0.106.0',archive_version:'0.107.0'}))
  assert.ok(validOrigin({...o,run_version:'0.107.0',archive_version:'0.107.0'}))
  assert.ok(validOrigin({...o,run_version:'0.107.0',archive_version:'0.108.0'}))
  assert.ok(validOrigin({...o,run_version:'0.108.0',archive_version:'0.108.0'}))
  assert.ok(validOrigin({...o,run_version:'0.108.0',archive_version:'0.109.0'}))
  assert.ok(validOrigin({...o,run_version:'0.109.0',archive_version:'0.109.0'}))
  assert.ok(validOrigin({...o,run_version:'0.109.0',archive_version:'0.110.0'}))
  assert.ok(validOrigin({...o,run_version:'0.110.0',archive_version:'0.110.0'}))
  assert.ok(validOrigin({...o,run_version:'0.110.0',archive_version:'0.111.0'}))
  assert.ok(validOrigin({...o,run_version:'0.111.0',archive_version:'0.111.0'}))
  assert.ok(validOrigin({...o,run_version:'0.111.0',archive_version:'0.112.0'}))
  assert.ok(validOrigin({...o,run_version:'0.112.0',archive_version:'0.112.0'}))
  assert.ok(validOrigin({...o,run_version:'0.112.0',archive_version:'0.113.0'}))
  assert.ok(validOrigin({...o,run_version:'0.113.0',archive_version:'0.113.0'}))
  assert.ok(validOrigin({...o,run_version:'0.113.0',archive_version:'0.114.0'}))
  assert.ok(validOrigin({...o,run_version:'0.114.0',archive_version:'0.114.0'}))
  assert.ok(validOrigin({...o,run_version:'0.114.0',archive_version:'0.115.0'}))
  assert.ok(validOrigin({...o,run_version:'0.115.0',archive_version:'0.115.0'}))
  assert.ok(validOrigin({...o,run_version:'0.115.0',archive_version:'0.116.0'}))
  assert.ok(validOrigin({...o,run_version:'0.116.0',archive_version:'0.116.0'}))
  assert.ok(validOrigin({...o,run_version:'0.116.0',archive_version:'0.117.0'}))
  assert.ok(validOrigin({...o,run_version:'0.117.0',archive_version:'0.117.0'}))
  assert.ok(validOrigin({...o,run_version:'0.117.0',archive_version:'0.118.0'}))
  assert.ok(validOrigin({...o,run_version:'0.118.0',archive_version:'0.118.0'}))
  assert.ok(validOrigin({...o,run_version:'0.118.0',archive_version:'0.119.0'}))
  assert.ok(validOrigin({...o,run_version:'0.119.0',archive_version:'0.119.0'}))
  assert.ok(validOrigin({...o,run_version:'0.119.0',archive_version:'0.120.0'}))
  assert.ok(validOrigin({...o,run_version:'0.120.0',archive_version:'0.120.0'}))
  assert.ok(validOrigin({...o,run_version:'0.120.0',archive_version:'0.121.0'}))
  assert.ok(validOrigin({...o,run_version:'0.121.0',archive_version:'0.121.0'}))
  assert.ok(validOrigin({...o,run_version:'0.121.0',archive_version:'0.122.0'}))
  assert.ok(validOrigin({...o,run_version:'0.122.0',archive_version:'0.122.0'}))
  assert.ok(validOrigin({...o,run_version:'0.122.0',archive_version:'0.123.0'}))
  assert.ok(validOrigin({...o,run_version:'0.123.0',archive_version:'0.123.0'}))
  assert.ok(validOrigin({...o,run_version:'0.123.0',archive_version:'0.124.0'}))
  assert.ok(validOrigin({...o,run_version:'0.124.0',archive_version:'0.124.0'}))
  assert.ok(validOrigin({...o,run_version:'0.124.0',archive_version:'0.125.0'}))
  assert.ok(validOrigin({...o,run_version:'0.125.0',archive_version:'0.125.0'}))
  assert.ok(validOrigin({...o,run_version:'0.125.0',archive_version:'0.126.0'}))
  assert.ok(validOrigin({...o,run_version:'0.126.0',archive_version:'0.126.0'}))
  assert.ok(validOrigin({...o,run_version:'0.126.0',archive_version:'0.127.0'}))
  assert.ok(validOrigin({...o,run_version:'0.127.0',archive_version:'0.127.0'}))
  assert.ok(validOrigin({...o,run_version:'0.127.0',archive_version:'0.128.0'}))
  assert.ok(validOrigin({...o,run_version:'0.128.0',archive_version:'0.128.0'}))
  assert.ok(validOrigin({...o,run_version:'0.128.0',archive_version:'0.129.0'}))
  assert.ok(validOrigin({...o,run_version:'0.129.0',archive_version:'0.129.0'}))
  assert.ok(validOrigin({...o,run_version:'0.129.0',archive_version:'0.130.0'}))
  assert.ok(validOrigin({...o,run_version:'0.130.0',archive_version:'0.130.0'}))
  assert.ok(!validOrigin({...o,run_version:'0.26.0',archive_version:'0.25.0'}))
  assert.ok(!validOrigin({...o,run_version:'0.27.0',archive_version:'0.26.0'}))
  assert.ok(!validOrigin({...o,archive_version:'0.101.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.102.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.103.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.104.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.105.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.106.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.107.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.108.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.109.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.110.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.111.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.112.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.113.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.114.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.115.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.116.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.117.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.118.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.119.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.120.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.121.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.122.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.123.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.124.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.125.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.126.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.127.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.128.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.129.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.130.1'}))
  assert.ok(!validOrigin({...o,archive_version:'0.131.0'}))
  assert.ok(sameGridOrigin({...o},o))
  for(const k of Object.keys(o)){
    const missing={...o}
    delete missing[k]
    assert.ok(!validOrigin(missing))
    assert.ok(!sameGridOrigin(o,missing))
  }
  for(const patch of [{archive_version:'0.19.0',run_version:'0.20.0'},{kind:'local'},
    {run_version:'0.18.0'},{run_id:'<a>'},{source_sha256:' '},{archive_sha256:'bad'},{created_at:'x'},
    {cp2k_version:'<a>'},{cp2k_version:2025.1},{cp2k_version:'1'.repeat(25)}])
    assert.equal(validOrigin({...o,...patch}),false)
})
test('CP2K import preview requires ordered crystal, plan, four reconstructed rows and the chosen raw archive',()=>{
  const {project:p,origin,view:v}=receivingGrid()
  const good=patch=>validImportPreview(p,{...v,...patch},origin.archive_sha256)
  assert.ok(good({}))
  assert.ok(!validImportPreview(p,v,'3'.repeat(64)))
  for(const patch of [{origin:null},{preview_id:'x'},{preview_id:'x'.repeat(33)},{created_at:origin.created_at},
    {run_id:origin.run_id},{snapshot_id:'a'.repeat(32)},{plan_id:'cp2k-pbe-d3'},{system_name:'other'},
    {cell:undefined},{cell:v.cell.toReversed()},{elements:v.elements.toReversed()},{d3:true},{d3:undefined},
    {system_id:'s2'},{status:'cancelled'},{max_scf:100},{eps_scf:1e-4},{points:v.points.slice(1)},{comparisons:v.comparisons.toReversed()}])
    assert.ok(!good(patch))
  for(const patch of [{status:'failed'},{scf_steps:undefined},{energy_eh_printed:undefined},{energy_eh:Infinity}])
    assert.ok(!good({points:[...v.points.slice(0,3),{...v.points[3],...patch}]}))
  for(const existing of [{id:origin.run_id},{origin},{origin:{...origin,run_id:'2'.repeat(32)}}]){
    const blocked={...p,grid_runs:[{...p.grid_runs[0],...existing}]}
    assert.ok(!validImportPreview(blocked,v,origin.archive_sha256))
  }
  const html=importReviewHTML({...v,system_name:'<script>test</script>'})
  assert.match(html,/尚未保存/)
  assert.match(html,/原结构文本摘要不同/)
  assert.match(html,/无法证明/)
  assert.ok(html.includes(origin.archive_sha256)&&html.includes(origin.source_sha256)&&html.includes(v.source_sha256))
  assert.doesNotMatch(html,/gridDownload|gridRun|<script>/)
  assert.doesNotMatch(importReviewHTML({...v,source_sha256:origin.source_sha256}),/原结构文本摘要不同/)
})
test('CP2K record cannot switch between native and reviewed downloads or lose origin after reopen',()=>{
  const {project:p,record:v,origin}=receivingGrid()
  assert.match(gridEntry(p),/核验结果 ZIP/)
  assert.match(gridEntry(p),/本机运行/)
  assert.ok(!validGridResult(p,v,v.run_id))
  p.grid_runs[0].origin=origin
  assert.ok(validGridResult(p,v,v.run_id))
  assert.match(gridEntry(p),/外部导入 · 待复核/)
  assert.ok(gridEntry(p).includes(origin.archive_sha256.slice(0,12)))
  assert.doesNotMatch(gridEntry(p),/本机运行/)
  for(const change of [undefined,null,{...origin,run_id:v.run_id},{...origin,archive_sha256:'2'.repeat(64)},
    {...origin,archive_version:'0.19.0'},{...origin,cp2k_version:'2025.2'},{...origin,source_sha256:v.source_sha256}])
    assert.ok(!validGridResult(p,{...v,origin:change},v.run_id))
  assert.match(gridResultHTML(v),/不可再次导入/)
  assert.match(gridResultHTML(v),/下载复核 ZIP/)
  assert.doesNotMatch(gridResultHTML(v),/下载结果 ZIP/)
})

import { traceDoi, validTracePreview, validTrace, traceRows, traceSummary, selectedTrace } from '../assets/trace.js'

function traceFixture() {
  const source='crossref',doi='10.5555/demo(1)',endpoint='https://api.crossref.org/works/10.5555/demo%281%29'
  const query={source,upstream:source,doi,endpoint,url:endpoint,query:'GET '+endpoint,params:{}}
  const preview={kind:'trace',doi,source,query,warnings:[],preview_id:'a'.repeat(32)}
  const software={version:'0.21.0',name:'MolWeave 机理谱',authors:'MolWeave contributors',
    license:'LicenseRef-MolWeave-NC-Attribution-1.0',url:'https://github.com/JuuWaii/molweave'}
  const v={kind:'reference-trace',schema_version:1,source,doi,software,queried_at:'2026-12-26T07:04:00.000+00:00',
    list_status:'provided',declared:11,provided:6,truncated:0,limit:1000,warnings:['TEST'],
    counts:{unique:2,duplicate:1,self:1,missing:1,invalid:1},
    references:['unique','duplicate','self','missing','invalid','unique'].map((status,i)=>({
      status,index:i+1,doi:[ '10.5555/one','10.5555/one',doi,'','','10.5555/two'][i],
      title:i===0?'Synthetic Carbonyl':'',journal:i===3?'合成期刊':'',year:i===5?'2020':'',duplicate_of:i===1?1:null}))}
  return {doi,v,preview}
}
test('Crossref reference preview binds a single canonical identifier to the exact public work endpoint',()=>{
  const {doi,preview:v}=traceFixture()
  for(const value of ['  DOI: 10.5555/DEMO(1)\n','https://dx.doi.org/10.5555/demo%281%29',doi])
    assert.equal(traceDoi(value),doi)
  for(const value of [null,12,'10.5555/','https://example.invalid/'+doi,doi+'?a=1',doi+'#abc',doi+'\n'+doi,
    doi+'/../other',doi+'/./other','10.5555/'+doi,'10.5555/none%ZZ',doi+' '.repeat(4)+'another'])
    assert.equal(traceDoi(value),'')
  assert.equal(traceDoi('https://doi.org/10.5555/AB%2BC'),'10.5555/ab+c')
  assert.ok(validTracePreview(v,doi))
  assert.ok(!validTracePreview(v,'10.5555/other'))
  for(const patch of [{doi:'10.5555/other'},{preview_id:'bad'},{source:'openalex'},{api_key:'TEST'},
    {warnings:['https://example.invalid/']},{queries:[]}])
    assert.ok(!validTracePreview({...v,...patch},doi))
  for(const patch of [{params:{query:'hi'}},{url:'https://example.invalid'},{source:'openalex'},
    {upstream:'openalex'},{query:'POST '+v.query.url},{endpoint:v.query.url+'?doi=x'}])
    assert.ok(!validTracePreview({...v,query:{...v.query,...patch}},doi))
})
test('Reference trace rejects unnumbered or mixed results, bad counts, unsafe fields and mismatched provenance',()=>{
  const {doi,v}=traceFixture()
  const good=x=>validTrace(x,doi,v.software.version)
  assert.ok(good(v))
  assert.ok(!validTrace(v,doi,'0.20.0'))
  for(const patch of [{project_id:'other'},{doi:'10.5555/other'},{source:'openalex'},{schema_version:2},{declared:-1},
    {provided:5},{truncated:1},{limit:1001},{list_status:'unavailable'},{queried_at:'yesterday'},
    {software:{...v.software,url:'https://example.invalid/'}},{counts:{...v.counts,unique:3}},
    {references:v.references.toReversed()}]) assert.ok(!good({...v,...patch}))
  for(const [i,patch] of [[0,{index:0}],[0,{unstructured:'raw'}],[0,{title:'<img>'}],[0,{title:'a'.repeat(181)}],
    [0,{journal:'TEST@example.invalid'}],[0,{year:'unknown'}],[0,{doi:'10.5555/ONE'}],[0,{doi}],
    [1,{duplicate_of:3}],[1,{status:'unique'}],[2,{doi:'10.5555/one'}],[3,{doi:'10.5555/other'}],[5,{status:'duplicate'}]]) {
    const copy=structuredClone(v)
    Object.assign(copy.references[i],patch)
    assert.ok(!good(copy))
  }
})
test('Viewing, selecting and exporting trace rows use source order, before filtering and without metadata inference',()=>{
  const {v}=traceFixture(),original=structuredClone(v),ids=new Set([6,1])
  const indices=(keyword,scope='',chosen=false)=>traceRows(v,{keyword,ids,scope,chosen}).map(r=>r.index)
  assert.deepEqual(indices('  carBONYl '),[1])
  assert.deepEqual(indices('合成'),[4])
  assert.deepEqual(indices('2020'),[6])
  assert.deepEqual(indices('10.5555/ONE','duplicate'),[2])
  assert.deepEqual(indices('','self'),[3])
  assert.deepEqual(indices('no matches','invalid',true),[1,6])
  assert.deepEqual(selectedTrace(v,ids),[{index:1,doi:'10.5555/one'},{index:6,doi:'10.5555/two'}])
  for(const i of [0,2,3,4,5,7]) assert.throws(()=>selectedTrace(v,new Set([i])))
  const nine=Array.from({length:9},(_,i)=>({index:i+1,doi:'10.5555/test-'+i,status:'unique'}))
  assert.throws(()=>selectedTrace({references:nine},new Set(nine.map(r=>r.index))))
  assert.deepEqual(v,original)
})
test('Missing, invalid and empty reference lists do not establish an absence of citations',()=>{
  const {doi,v}=traceFixture(),counts=Object.fromEntries(Object.keys(v.counts).map(k=>[k,0]))
  for(const list_status of ['unavailable','invalid','empty']){
    const x={...v,declared:null,provided:0,counts,references:[],list_status,warnings:[]}
    assert.ok(validTrace(x,doi,x.software.version))
    assert.match(traceSummary(x),/不能据此/)
    assert.match(traceSummary(x),/未知/)
    assert.doesNotMatch(traceSummary(x),/零引用|0 条引用|<a /)
    assert.deepEqual(selectedTrace(x,new Set()),[])
  }
})

import { readTraces, traceExample } from '../assets/trace-files.js'
import { prepareReview, reviewHTML, reviewRows, reviewRowHTML } from '../assets/trace-review.js'

test('A reopened single trace keeps original numbers, gaps and repeated positions distinct from selectable DOI',async()=>{
  const {v}=traceFixture()
  const record={...v,selected:[{index:6,doi:v.references[5].doi}]}
  const view=await readTraces([new File([JSON.stringify(record)],'test.json')])
  const review=prepareReview(view)
  const c={review,ids:new Set(view.original),keyword:'',scope:review.initial}
  assert.equal(c.scope,'paper-0')
  const positions=rows=>rows.flatMap(r=>r.hits.map(h=>h.index))
  assert.deepEqual(positions(reviewRows(c)),[1,2,3,4,5,6])
  assert.deepEqual(positions(reviewRows({...c,scope:'excluded'})),[4,5])
  assert.deepEqual(positions(reviewRows({...c,scope:'original'})),[6])
  assert.deepEqual(positions(reviewRows({...c,keyword:' 合成期刊 '})),[4])
  assert.deepEqual(positions(reviewRows({...c,scope:'all',keyword:'  Carbonyl  '})),[1,2])
  assert.match(reviewHTML(c),/声明与列表条数不同/)
  assert.doesNotMatch(reviewHTML(c),/TEST|test\.json|href=/)
  const rows=reviewRows(c).map(r=>reviewRowHTML(r,c))
  assert.deepEqual(rows.map(s=>s.includes('data-review-doi')),[true,false,false,false,false,true])
  assert.match(rows[5],/原选/)
  assert.match(rows[5],/checked/)
  assert.match(rows[1],/与 #1 重复/)
  assert.match(rows[2],/指回本篇/)
})

test('Local review filters by parent, matches every hint and keeps original selection independent from edits',()=>{
  const view=traceExample(),before=JSON.stringify(view)
  const review=prepareReview(view),c={review,ids:new Set(),keyword:'',scope:'common'}
  const rows=reviewRows(c)
  assert.equal(rows.length,1)
  assert.deepEqual(rows[0].hits.map(h=>[h.source,h.index]),[[0,1],[1,2],[1,3]])
  assert.equal(rows[0].parents.size,2)
  assert.equal(review.overlap,1)
  assert.equal(reviewRows({...c,scope:'single'}).length,2)
  assert.equal(reviewRows({...c,scope:'original'}).length,2)
  assert.equal(reviewRows({...c,scope:'only-1'}).length,1)
  assert.equal(reviewRows({...c,scope:'only-0',keyword:'2022'}).length,0)
  assert.equal(reviewRows({...c,scope:'paper-0'}).length,3)
  assert.equal(reviewRows({...c,scope:'all',keyword:' 轨道基组 '}).length,1)
  assert.equal(reviewRows({...c,chosen:true}).length,0)
  c.ids.add(rows[0].doi)
  assert.deepEqual(reviewRows({...c,chosen:true,scope:'single',keyword:'2022'}),rows)
  const html=reviewHTML({...c,keyword:'"><img src=x>'})
  assert.doesNotMatch(html,/<img|<a |<script/)
  assert.match(html,/不可引用或补录/)
  assert.equal(JSON.stringify(view),before)
})

test('Repeated hints stay discoverable when a single parent lists one DOI many times',async()=>{
  const {v}=traceFixture()
  const references=Array.from({length:1000},(_,i)=>({...v.references[i?1:0],index:i+1,journal:i===999?'Last test hint':''}))
  const record={...v,references,selected:[],declared:1000,provided:1000,
    counts:{unique:1,duplicate:999,missing:0,self:0,invalid:0}}
  const view=await readTraces([new File([JSON.stringify(record)],'repeat.json')])
  const review=prepareReview(view),c={review,ids:new Set(),keyword:'',scope:'all'}
  const [row]=reviewRows(c)
  assert.equal(row.parents.size,1)
  const folded=reviewRowHTML(row,c)
  assert.match(folded,/999 个重复编号/)
  assert.doesNotMatch(folded,/ open>/)
  c.keyword=' LAST TEST '
  assert.deepEqual(reviewRows(c),[row])
  const expanded=reviewRowHTML(row,c)
  assert.match(expanded,/review-repeat" open>/)
  assert.match(expanded,/A #1000/)
  assert.equal((expanded.match(/data-review-doi=/g)||[]).length,1)
})
