import test from 'node:test'
import assert from 'node:assert/strict'
import { journalName, journalPreview, journalResults, validJournals } from '../assets/journals.js'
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
