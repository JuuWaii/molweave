import assert from 'node:assert/strict'
import test from 'node:test'
import { matchesDoiQuery, validDoiPreview, traceDoi } from '../assets/discovery.js'
import { validComparisonPreview, validComparison, matchesComparison, comparisonSummary } from '../assets/doi-compare.js'
import { previewDeparture } from '../assets/preview-leave.js'

const source='europe_pmc',doi='10.5555/test(1)+a:b/c'
const url='https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI%3A%2210.5555%2Ftest%281%29%2Ba%3Ab%2Fc%22&format=json&pageSize=4&resultType=core'
const id='x_'.repeat(16)
const query=(source,endpoint)=>({source,upstream:source,endpoint,url:endpoint,query:'GET '+endpoint,doi,params:{}})
const pmc=query(source,url)
const first=query('crossref','https://api.crossref.org/works/'+doi)
const dual={preview_id:id,doi,sources:['crossref',source],queries:[first,pmc]}
const single={preview_id:id,dois:[doi],sources:[source],queries:[pmc]}

test('MW_WEB_EUROPE_DOI · only the exact quoted DOI and the displayed secondary source',()=>{
  assert.equal(traceDoi('https://doi.org/10.5555/test%281%29%2Ba%3Ab%2Fc'),doi)
  assert.ok(validComparisonPreview(dual,doi,source))
  assert.ok(!validComparisonPreview(dual,doi))
  assert.ok(!validComparisonPreview({...dual,queries:[pmc,first]},doi,source))
  assert.ok(!validComparisonPreview({...dual,sources:[source,'crossref']},doi,source))
  assert.ok(!validComparisonPreview({...dual,queries:[{...first,upstream:source},pmc]},doi,source))
  assert.ok(validDoiPreview(single,source))
  assert.ok(!validDoiPreview({...single,terms:['unexpected']},source))
  assert.ok(!validDoiPreview({...single,upstreams:['openalex']},source))
  assert.ok(!validDoiPreview(single,'openalex'))
  const bad=[url+'&extra=1',url+'#top',url.replace('www.','user@www.'),url.replace('uk/','uk.invalid/'),
    url.replace('https','http'),url.replace('DOI','TITLE'),url.replace('test','test2'),
    url.replace('4&','8&'),url.replace('core','lite'),url.replace('%22&','%22%20OR%20other&')]
  for(const q of [...bad.map(u=>query(source,u)),{...pmc,params:{page:2}}, {...pmc,doi:doi+'x'},
    {...pmc,source:'openalex'},{...pmc,upstream:'openalex'},{...pmc,url:''},{...pmc,query:'GET '+bad[0]}]) {
    assert.ok(!matchesDoiQuery(q,source,doi))
    assert.ok(!validDoiPreview({...single,queries:[q]},source))
    assert.ok(!validComparisonPreview({...dual,queries:[first,q]},doi,source))
  }
})

test('MW_WEB_EUROPE_DOI · match each source, position, identity and original-value precision before accepting a copy',()=>{
  const record={doi,authors:['Test 1','Test 2'],pages:'005432',date:'2008-03'}
  const o={source,identity:'MED:2468',record}
  const cross={source:'crossref',record:{...record,pages:'',article_number:'005432'}}
  const c={comparison_id:id,original:record,compared_at:'2025-04-02T11:00:00Z',warnings:[],differences:['pages','article_number'],
    options:[cross,o],source_status:{crossref:'ok',europe_pmc:'partial'}}
  assert.ok(validComparison(c,doi,source))
  assert.ok(validComparison({...c,options:[cross,{...o,identity:'PMC:PMC2468'}]},doi,source))
  assert.ok(!validComparison(c,doi,'openalex'))
  assert.ok(!validComparison(c,doi+'2',source))
  assert.ok(matchesComparison(c,c))
  assert.ok(!matchesComparison(c,null))
  assert.ok(!matchesComparison({...c,original:{...record,authors:[]}},c))
  assert.ok(!matchesComparison({...c,compared_at:'2022-12-01'},c))
  assert.ok(!matchesComparison({...c,options:[o,cross]},c))
  for(const b of [{...o,source:'openalex'},{...o,record:null},{...o,identity:'MED:0'},{...o,identity:'PMC:2468'},
    {...o,identity:'MED:1234567890123'},{...o,identity:''},{...o,record:{...record,doi:doi+'x'}}]){
    const r={...c,options:[cross,b]}
    assert.ok(!validComparison(r,doi,source))
    assert.ok(!matchesComparison(r,c))
  }
  for(const b of [{pages:'5432'},{date:'2008-03-01'},{authors:[...record.authors].reverse()}])
    assert.ok(!matchesComparison({...c,options:[cross,{...o,record:{...record,...b}}]},c))
  const empty={...c,source_status:{crossref:'ok',europe_pmc:'unavailable'},options:[cross,{source,record:null}]}
  assert.ok(validComparison(empty,doi,source))
  assert.match(comparisonSummary(empty),/Europe PMC · 未取得题录/)
  assert.doesNotMatch(comparisonSummary({...c,options:[cross,{...o,identity:'<script>'}]}),/<script>/)
})

test('MW_WEB_EUROPE_DOI · pagehide permits only the two narrow preview revocations, with plan and ticket',()=>{
  const d=previewDeparture(),base='/api/projects/'+'a'.repeat(32)
  const token={plan_id:'hf-sto3g',preview_id:id}
  const body=JSON.stringify(token)
  for(const path of ['/curation/compare','/literature/doi']) {
    const endpoint=base+path+'/revoke'
    assert.equal(d.keep(endpoint,body),false)
    d.hide(()=>{
      assert.equal(d.keep(endpoint,body),true)
      for(const extra of [{consent:true},{comparison_id:id},{plan_id:'invalid/'},{preview_id:''},{openalex_api_key:'x'}])
        assert.equal(d.keep(endpoint,JSON.stringify({...token,...extra})),false)
      assert.equal(d.keep(endpoint,body,true),false)
      assert.equal(d.keep(endpoint,body,false,{}),false)
      for(const other of [base+path,endpoint+'?x=1','https://example.invalid'+endpoint,base+'/curation/save',base+'/doi-finder/revoke'])
        assert.equal(d.keep(other,body),false)
    })
    assert.equal(d.restore(true),true)
  }
})
