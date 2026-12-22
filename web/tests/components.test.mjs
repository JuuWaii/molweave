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
import { decodeBibliography, libraryMatches, libraryIds, libraryChanged, importForm } from '../assets/library.js'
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
