import test from 'node:test'
import assert from 'node:assert/strict'
import { journalName, journalPreview, journalResults, validJournals } from '../assets/journals.js'
import { saveIssue, validChange, validFavorites } from '../assets/journal-favorites.js'
import { currentRelease } from '../assets/releases.js'
import { catalogEntry, crossrefCode } from '../assets/journal-crossref.js'
import { issnError, journalScope, journalReport } from '../assets/issn.js'
import { queryDraft, searchOptions, matchesProvider, providers, historyPanel } from '../assets/discovery.js'
import { pageHint, savedSearch } from '../assets/search-pages.js'

const source='openalex',kind='journals',name='Synthetic A & B',id='S123',code='1000-324X'
const journal={id,display_name:'Synthetic A & B',aliases:['合成期刊（虚构）'],matched_alias:'合成期刊（虚构）',
  issns:['2041-1723',code],issn_l:'1234-5679',publisher:'Test Only',country_code:'CN',is_oa:false,warnings:[]}
const response={kind,source,name,total:null,received:2,skipped:1,rows:[journal],warnings:[]}
const articleFields='id,doi,title,language,publication_year,publication_date,type,primary_location,authorships,biblio,is_retracted'
function fixture(use=false) {
  const endpoint='https://api.openalex.org/sources'
  const params={filter:'type:journal',search:name,per_page:10,
    select:'id,display_name,alternate_titles,abbreviated_title,type,issn,issn_l,host_organization_name,country_code,is_oa'}
  return {kind,name,sources:[source],queries:[{source,upstream:source,endpoint,url:endpoint+'?'+new URLSearchParams(params),params}],
    warnings:[],preview_id:'x'.repeat(32),expires_in:600,openalex_sources:[source],use_openalex_key:use}
}

test('local catalog supports blank, ISSN or one name, external lookup requires a single short public name',()=>{
  assert.equal(journalName('   '),'')
  assert.equal(journalName('  '+code),code)
  assert.equal(journalName('  物理学报 '),'物理学报')
  assert.equal(journalName(' A  B  ',true),'A  B')
  assert.equal(journalName('A'.repeat(120),true).length,120)
  for(const invalid of ['',null,code,'pISSN 1000324X','1234-5678','A'.repeat(121),'A/B','a@b.cn','a\nb','https://example.invalid','A\u202eB'])
    assert.throws(()=>journalName(invalid,true))
})

test('same endpoint, parameter set, purpose, source, name, optional access mode and bounded ticket are all required',()=>{
  assert.equal(journalPreview(fixture(),name,false),'anonymous')
  assert.equal(journalPreview(fixture(true),name,true),'key')
  assert.throws(()=>journalPreview(fixture(true),name,false))
  for(const edit of [v=>v.kind='works',v=>v.name='other',v=>v.preview_id='x',v=>v.expires_in=601,
    v=>v.sources.push('crossref'),v=>v.openalex_sources=[],v=>v.openalex_api_key='TEST-ONLY',
    v=>v.queries.push(v.queries[0]),v=>v.queries[0].upstream='doaj',v=>v.queries[0].source='cnjournals',
    v=>v.queries[0].url+='#other',v=>v.queries[0].url+='&per_page=10',
    v=>v.queries[0].url=v.queries[0].url.replace('openalex.org','openalex.org.example'),
    v=>v.queries[0].endpoint='https://api.openalex.org/works',v=>v.queries[0].params.select+=',notes',
    v=>v.queries[0].params.filter='type:repository',v=>v.queries[0].params.search='new',
    v=>v.queries[0].params.extra='other',v=>v.queries[0].params.per_page=100
  ]) {
    const v=fixture()
    edit(v)
    assert.throws(()=>journalPreview(v,name,false),String(edit))
  }
})

test('safe results bind requested source and allow only actual unique, canonical, checksum-valid ISSNs',()=>{
  assert.ok(validJournals(response,name,source))
  assert.equal(validJournals(response,'Other',source),false)
  assert.equal(validJournals(response,name,'local'),false)
  const local={...response,source:'local',total:2,rows:[{...journal,id:code,issn_l:''}]}
  assert.ok(validJournals(local,name,'local'))
  for(const edit of [v=>v.total=1,v=>v.received=11,v=>v.skipped=-1,v=>v.skipped=0,v=>v.extra=1,
    v=>{v.rows.push(journal);v.skipped=0},v=>v.rows[0].id='https://example.invalid/',v=>v.rows[0].id='S0',
    v=>v.rows[0].display_name='x'.repeat(201),v=>v.rows[0].publisher='x'.repeat(201),
    v=>v.rows[0].aliases.push(...Array.from({length:12},(_,n)=>String(n))),
    v=>v.rows[0].display_name='',v=>v.rows[0].matched_alias='not listed',
    v=>v.rows[0].issn_l='0000-0000',v=>v.rows[0].issns.push(code),v=>v.rows[0].issns=['1234-5678'],
    v=>v.rows[0].issns=['1000324x'],v=>v.rows[0].country_code='foo',v=>v.rows[0].is_oa=1
  ]) {
    const d=structuredClone(response)
    edit(d)
    assert.equal(validJournals(d,name,source),false,String(edit))
  }
  const noCode={...response,rows:[{...journal,issns:[]}]}
  assert.ok(validJournals(noCode,name,source))
  assert.match(journalResults(response,0,'',true),/日期待核选项不适用于单刊/)
  assert.doesNotMatch(journalResults(response,0,''),/日期待核选项/)
  assert.doesNotMatch(journalResults(noCode,0,''),/journalsPick/)
  const html=journalResults({...response,rows:[{...journal,display_name:'<b>Test</b>',warnings:['<script>alert(1)</script>']}]},0,'<img>')
  assert.match(html,/ISSN-L 1234-5679/)
  assert.match(html,/data-issn="1000-324X"/)
  assert.doesNotMatch(html,/data-issn="1234-5679"|<b>Test|<script|<img|href=|aria-pressed="true"/)
})

const conditions={terms:['题名','materials'],sources:['crossref','openalex','doaj'],limit:12,
  date_from:'2024-02-29',date_to:'2025-06-01',page:3}
test('only generic OpenAlex accepts the new option, old articles and other providers retain their default scope',()=>{
  const scoped={...conditions,journal_issn:code,openalex_journals_only:true}
  assert.deepEqual(searchOptions(queryDraft(scoped)),scoped)
  assert.deepEqual(searchOptions(queryDraft(conditions)),conditions)
  assert.deepEqual(searchOptions(queryDraft({...conditions,openalex_journals_only:false})),conditions)
  assert.equal(issnError(scoped),'')
  assert.match(journalScope(scoped),/主来源/)
  assert.equal(journalScope(conditions),'')
  assert.match(journalScope({...conditions,journal_issn:code}),/实际 ISSN/)
  for(const id of ['cnjournals','cn_crossref','cn_doaj','europe_pmc']){
    const d={...scoped,sources:['openalex',id]}
    assert.ok(issnError(d))
    assert.throws(()=>searchOptions(queryDraft(d)))
  }
  assert.throws(()=>searchOptions({...queryDraft(conditions),sources:['crossref'],openalex_journals_only:true}))
})

test('primary location and work type stay bound to exact article query, dates, page, terms, fields and parameters',()=>{
  const endpoint='https://api.openalex.org/works'
  const span='from_publication_date:2024-02-29,to_publication_date:2025-06-01,is_retracted:false'
  const types=',primary_location.source.type:journal,type:article|review'
  const filter=span+types+',primary_location.source.issn:'+code
  const params={filter,per_page:12,page:3,select:articleFields,search:'"题名" AND ("materials")'}
  const q={source,upstream:source,endpoint,params,url:endpoint+'?'+new URLSearchParams(params),page:3,
    journal_issn:code,openalex_journals_only:true}
  const ok=v=>matchesProvider(v,3,12,code,true,conditions)
  assert.ok(ok(q))
  assert.ok(matchesProvider({...q,openalex_journals_only:undefined},3,12,code,false,conditions))
  assert.ok(!matchesProvider(q,3,12,code,false,conditions))
  assert.ok(!matchesProvider(q,3,12,'2041-1723',true,conditions))
  assert.ok(!ok({...q,url:q.url+'&api_key=TEST'}))
  assert.ok(!ok({...q,upstream:'cnjournals'}))
  for(const bad of [
    {filter:span},{filter:filter.replace('primary_location','locations')},{filter:filter.replace('.issn:', '.issn_l:')},
    {filter:filter.replace('2024-02-29','2024-01-01')},{filter:filter.replace('article|review','article|dataset')},
    {filter:filter.replace('type:journal','type:repository')},{filter:filter+',primary_location.source.issn:'+code},
    {extra:'x'},{select:'id,doi'},{search:'"other"'}
  ]){
    const altered={...params,...bad}
    assert.ok(!ok({...q,params:altered,url:endpoint+'?'+new URLSearchParams(altered)}))
  }
})

test('restoration and duplicate hints bind journal-only scope and omit one-shot credentials',()=>{
  const plan='hf-sto3g',row={...conditions,kind:'online',plan_id:plan,openalex_journals_only:true,
    openalex_api_key:'TEST-ONLY',use_openalex_key:true,preview_id:'previous',consent:true}
  assert.deepEqual(savedSearch(row,plan,providers),{...conditions,openalex_journals_only:true})
  assert.match(pageHint(queryDraft(row),[row]),/已有检索记录/)
  assert.doesNotMatch(pageHint(queryDraft(conditions),[row]),/已有检索记录/)
  for(const patch of [{sources:['cnjournals']},{sources:['doaj']},{openalex_journals_only:1},{openalex_journals_only:null}])
    assert.equal(savedSearch({...row,...patch},plan,providers),null)
  const checked={...row,journal_issn:code,providers:[{source,status:'partial',rejected_issn:2,rejected_journal_type:3}]}
  assert.match(journalReport(checked),/类型不符 3 条.*ISSN 缺失或不符 2 条/)
  assert.equal(journalReport({...checked,providers:[{...checked.providers[0],status:'timeout'}]}),'')
  assert.doesNotMatch(historyPanel({selected_plan_id:plan,search_history:[checked]}),/TEST-ONLY/)
})

// Synthetic catalog / index. CR-2 means the second returned entry, not an external journal ID.
const cr='crossref',root='https://api.crossref.org/journals'
const suggestion={name:'合成实验刊',english_name:'Synthetic A & B',issns:[code]}
const catalog=[{...suggestion,aliases:['Synthetic Test Alias']}]
function crossPreview(title=name,issn) {
  const endpoint=issn?root+'/'+issn:root
  const params=issn?{}:{query:title,rows:8}
  const url=issn?endpoint:endpoint+'?'+new URLSearchParams(params)
  return {name:title,kind,local_suggestion:suggestion,sources:[cr],preview_id:'T'.repeat(32),expires_in:600,
    queries:[{source:cr,upstream:cr,endpoint,params,url}],warnings:[]}
}
function crossRow() {
  return {...journal,id:'CR-2',aliases:[],matched_alias:'',issn_l:'',country_code:'',is_oa:null,match:'title',
    issn_types:{[code]:['print','electronic'],'2041-1723':[]},
    catalog_matches:[{...suggestion,title_match:true,shared_issns:[code]}]}
}
const crossResult={name,kind,local_suggestion:suggestion,source:cr,total:9,received:2,skipped:1,rows:[crossRow()],warnings:[]}
const valid=d=>validJournals(d,d.name,cr,catalog)

test('Crossref name or exact ISSN only, no numeric fallback, local suggestion requires full catalog match',()=>{
  for(const title of [name,'《合成实验刊》','synthetic TEST alias','Synthetic A and B','pISSN 1000324x'])
    assert.equal(catalogEntry(title,catalog),catalog[0])
  for(const title of ['','实验','Synthetic','Overseas '+name,'1000-3241'])
    assert.equal(catalogEntry(title,catalog),undefined)
  for(const value of ['ISSN:1000-324X','1000324x','pISSN 1000-324X','eISSN: 1000324X']) {
    assert.equal(crossrefCode(value),code)
    assert.equal(journalPreview(crossPreview(value,code),value,false,cr,catalog),null)
  }
  for(const value of ['', '0000-0000','1234-5678','1000-324','ISSN 1000324','1000–324X','ISSN:Text',
    '1000-32AA','１０００３２４Ｘ','1000-324X 1234-5679','Abc12345'])
    assert.throws(()=>crossrefCode(value),/校验位/)
  assert.equal(crossrefCode(name),'')
  assert.equal(journalPreview(crossPreview(),name,false,cr,catalog),null)
  assert.ok(crossPreview().queries[0].url.endsWith('query=Synthetic+A+%26+B&rows=8'))
})
test('independent Crossref preview refuses extra sources, credentials, wrong targets, params, or catalog injection',()=>{
  const check=(v,use=false)=>journalPreview(v,v.name,use,cr,catalog)
  assert.throws(()=>check(crossPreview(),true))
  assert.throws(()=>check(fixture()))
  assert.throws(()=>journalPreview(crossPreview(),name,false))
  for(const make of [()=>crossPreview(),()=>crossPreview(code,code)]) {
    for(const edit of [(v,q)=>q.endpoint+='/works',(v,q)=>q.url+='&agent=extra',(v,q)=>q.params.rows=9,
      (v,q)=>q.source=source,(v,q)=>q.upstream='cn_crossref',v=>v.expires_in=601,v=>v.preview_id=null,
      v=>v.sources.push(source),v=>v.use_openalex_key=false,v=>v.openalex_api_key='TEST-ONLY',
      v=>v.local_suggestion=null,v=>v.local_suggestion.issns.push('1234-5679'),v=>v.local_suggestion.extra=true]) {
      const v=structuredClone(make())
      edit(v,v.queries[0])
      assert.throws(()=>check(v),String(edit))
    }
  }
  assert.throws(()=>check(crossPreview('ISSN: '+code,'1234-5679')))
  assert.throws(()=>check(crossPreview('ISSN: '+code)))
})
test('Crossref rows require correct version labels, ordered positions, consistent catalog evidence and explicit numbers',()=>{
  assert.ok(valid(crossResult))
  const html=journalResults(crossResult,0,'')
  assert.match(html,/印刷版 \/ 网络版/)
  assert.match(html,/版别未标注/)
  assert.equal(html.match(/data-issn="1000-324X"/g).length,1)
  assert.doesNotMatch(html,/ISSN-L|href=|aria-pressed="true"/)
  assert.equal(validJournals(crossResult,name,'openalex'),false)
  for(const edit of [r=>r.id='CR-3',r=>r.id='S1',r=>r.match='issn',r=>r.match='related',
    r=>r.issn_l=code,r=>r.issns.pop(),r=>r.issns.push('1234-5678'),r=>r.issn_types.extra=[],
    r=>r.issn_types[code]=['electronic','print'],r=>r.issn_types[code]=['print','print'],
    r=>r.issn_types[code]=['other'],r=>r.issn_types[code]=null,r=>r.issn_types={},
    r=>r.catalog_matches=[],r=>r.catalog_matches[0].title_match=false,r=>r.catalog_matches[0].shared_issns=[],
    r=>r.catalog_matches[0].english_name='Synthetic',r=>r.openalex_api_key='TEST-ONLY']) {
    const d=structuredClone(crossResult)
    edit(d.rows[0])
    assert.equal(valid(d),false,String(edit))
  }
  const another={...crossRow(),id:'CR-1'}
  assert.equal(valid({...crossResult,skipped:0,rows:[another,crossRow()]}),false)
  const direct={...crossResult,name:code,rows:[{...another,match:'issn'}],total:1,skipped:0,received:1}
  assert.ok(valid(direct))
  assert.equal(valid({...direct,name:'1234-5679',local_suggestion:null}),false)
  assert.equal(valid({...direct,rows:[],received:0}),false)
  assert.equal(valid({...crossResult,received:9,skipped:8}),false)
})
test('Crossref ambiguous records stay readable, empty codes and untrusted notes are never actions',()=>{
  const readOnly={...crossRow(),display_name:'<script>bad</script>',publisher:'<img>',match:'related',
    issns:[],issn_types:{},catalog_matches:[],warnings:['<a href="example">']}
  const data={...crossResult,rows:[readOnly]}
  assert.ok(valid(data))
  const html=journalResults(data,0,'')
  assert.match(html,/无法带入/)
  assert.match(html,/刊名有差异/)
  assert.doesNotMatch(html,/journalsPick|<script|<img|<a href/)
  assert.ok(valid({...crossResult,total:null,received:0,skipped:0,rows:[]}))
})

test('a title-only catalog match shows the local ISSN for comparison but never offers it as a Crossref selection',()=>{
  const row={...crossRow(),issns:['2041-1723'],issn_types:{'2041-1723':['print']},
    catalog_matches:[{...suggestion,title_match:true,shared_issns:[]}]}
  const data={...crossResult,rows:[row]}
  assert.ok(valid(data))
  const html=journalResults(data,0,'')
  assert.match(html,/无共同刊号/)
  assert.match(html,/查看本机目录记录/)
  assert.match(html,/1000-324X/)
  assert.doesNotMatch(html,/data-issn="1000-324X"/)
  assert.match(html,/data-issn="2041-1723"/)
})

test('journal lookup binds the local wait mode and save capability, neither changes the outbound URL',()=>{
  for(const n of [10,30]) {
    const view={...fixture(),wait_seconds:n,with_favorites:true}
    assert.equal(journalPreview(view,name,false,source,[],n),'anonymous')
    for(const wait_seconds of [n===10?30:10,11,false,String(n),undefined])
      assert.throws(()=>journalPreview({...view,wait_seconds},name,false,source,[],n))
    assert.throws(()=>journalPreview({...view,with_favorites:false},name,false,source,[],n))
    view.queries[0].url+='&wait_seconds='+n
    assert.throws(()=>journalPreview(view,name,false,source,[],n))
  }
  const result={...response,favorites:{result_id:'F'.repeat(32),expires_in:600,
    options:journal.issns.map(issn=>({row_id:journal.id,issn,reason:''}))}}
  const check=data=>validJournals(data,name,source,[],true)
  assert.ok(check(result))
  for(const edit of [v=>v.options.reverse(),v=>v.result_id='',v=>v.expires_in=601,
    v=>v.options[0].reason='<script>',v=>v.options[0].row_id='S3',v=>v.options[0].issn=journal.issn_l,
    v=>v.options[0].reason=false,v=>v.options[0].path='other',v=>v.options.push(v.options[1]),v=>v.options.pop()]){
    const d=structuredClone(result)
    edit(d.favorites)
    assert.equal(check(d),false,String(edit))
  }
})

test('saved journal snapshots are bounded, date/version checked and contain no local text or credentials',()=>{
  const item={issn:code,display_name:name,source:'crossref',saved_on:'2028-02-29',version:'0.42.0',editions:['print','electronic']}
  const book={revision:'A'.repeat(32),limit:24,items:[item]}
  assert.ok(validFavorites(book))
  for(const fields of [{version:'0.41.0'},{version:'0.42.1'},{saved_on:'2026-02-29'},{saved_on:'0000-01-01'},
    {display_name:'<script>'},{display_name:''},{source:'openalex'},{source:'__proto__'},{source:['crossref']},
    {issn:'1000324X'},{issn:'0000-0000'},{editions:['print','print']},{editions:['electronic','print']},
    {editions:['web']},{title:'other'},{api_key:'TEST'},{query:'LOCAL-TOPIC'}])
    assert.equal(validFavorites({...book,items:[{...item,...fields}]}),false,JSON.stringify(fields))
  assert.equal(validFavorites({...book,items:[item,item]}),false)
  assert.equal(validFavorites({...book,limit:25}),false)
  assert.equal(validFavorites({...book,revision:''}),false)
  const same={...journal,issn_types:{[code]:item.editions}}
  assert.equal(saveIssue(book,'crossref',same,code,''),'已存常用')
  assert.match(saveIssue(book,'openalex',same,code,''),/版别信息不同/)
  assert.match(saveIssue(book,'openalex',{...journal,display_name:'Different'},code,''),/同号已存/)
  assert.equal(saveIssue(book,'crossref',same,code,'本页冲突'),'本页冲突')
  const added={...item,issn:'2041-1723',editions:[],source:'openalex',version:currentRelease}
  const after={...book,revision:'B'.repeat(32),items:[added,item]}
  assert.ok(validChange(book,after,added.issn,added))
  assert.ok(validChange(after,book,added.issn))
  assert.ok(!validChange(book,after,added.issn,{...added,source:'local'}))
  assert.ok(!validChange(book,{...after,revision:book.revision},added.issn,added))
  assert.ok(!validChange(book,{...after,items:[added,{...item,saved_on:'2027-01-01'}]},added.issn,added))
  assert.ok(!validChange(after,{...book,items:[added]},added.issn))
})
