import assert from 'node:assert/strict'
import test from 'node:test'
import {
  citingConditions, citingDownload, citingRows, citingTransfer, validCitingPreview, validCitingReport
} from '../assets/citing.js'

const query={doi:'10.5555/test-citing',date_from:'2024-02-29',date_to:'2025-12-31',work_type:'article',limit:20,page:1}
const version='0.30.0'
const alex='https://api.openalex.org/works'
const select='id,doi,ids,title,publication_year,publication_date,type,is_retracted,primary_location,referenced_works_count,referenced_works'
function request(endpoint,params={}) {
  const url=endpoint+(Object.keys(params).length?'?'+new URLSearchParams(params):'')
  return {source:'openalex',upstream:'openalex',endpoint,url,query:'GET '+url,params}
}
function view(use=false) {
  return {kind:'citing',sources:['openalex'],...query,queries:[
    request(alex+'/doi:'+query.doi),
    request(alex,{page:1,per_page:20,filter:'cites:W...,from_publication_date:2024-02-29,to_publication_date:2025-12-31,type:article',
      sort:'publication_date:desc',select})],warnings:[],use_openalex_key:use,openalex_sources:['openalex'],
    expires_in:600,preview_id:'x'.repeat(32)}
}
const item=(index,status='verified')=>({index,status,work_type:'article',title:'Synthetic material '+index,reason:'合成测试',
  work_id:'W99'+index,doi:'10.5555/test-citing-'+index,journal:'仅供测试刊名',date:'2025-03-12'})
function page() {
  return {...query,kind:'citing-works',demo:false,schema_version:1,source:'openalex',queried_at:'2026-12-26T12:02:00.123+00:00',
    software:{name:'MolWeave 机理谱',authors:'MolWeave contributors',url:'https://github.com/JuuWaii/molweave',version,
      license:'LicenseRef-MolWeave-NC-Attribution-1.0'},work_id:'W900',total:35,provided:4,
    items:[item(1),{...item(2,'pending'),doi:''},item(3),{...item(4,'skipped'),date:'1664-07-12'}],
    counts:{verified:2,pending:1,skipped:1},snapshot_sha256:'a'.repeat(64),selected_dois:[],warnings:[]}
}

test('one public DOI, exact calendar interval, work type and integer pagination',()=>{
  for(const doi of [query.doi,'DOI: 10.5555/test-citing',' https://doi.org/10.5555/TEST-CITING '])
    assert.deepEqual(citingConditions({...query,doi}),query)
  for(const change of [{doi:'DEMO-A'},{doi:'https://127.0.0.1/10.5555/test'},{doi:'10.5555/a?x'},
    {date_from:'1800-02-29'},{date_from:'2025-02-29'},{date_to:'2024-01-01'},{date_to:'2100-01-01'},
    {page:1.2},{page:'1'},{page:11},{page:0},{limit:NaN},{limit:21},{work_type:'constructor'}])
    assert.throws(()=>citingConditions({...query,...change}))
})

test('both requests bind the exact OpenAlex host, single DOI, filter, page, returned fields and access mode',()=>{
  for(const use of [true,false]) {
    const original=view(use)
    assert.ok(validCitingPreview(original,query,use))
    assert.ok(!validCitingPreview(original,query,!use))
    for(const edit of [
      v=>v.openalex_api_key='TEST-ONLY',v=>v.openalex_sources=[],v=>v.preview_id='',v=>v.page=2,v=>v.expires_in=599,
      v=>v.queries.reverse(),v=>v.queries[0]=request(alex+'/doi:10.5555/other'),v=>v.queries[0].upstream='other',
      v=>v.queries[1].url+='&page=2',v=>v.queries[1]=request('https://invalid.test/works',v.queries[1].params),
      v=>v.queries[1].query='GET '+alex,v=>v.queries[1].params.select='id,doi',
      ...[{page:2},{per_page:19},{sort:'cited_by_count:desc'},{filter:'cites:W100'},{select:select+',extra'},{q:'bad'}]
        .map(change=>v=>v.queries[1]=request(alex,{...v.queries[1].params,...change}))
    ]) {
      const invalid=structuredClone(original)
      edit(invalid)
      assert.ok(!validCitingPreview(invalid,query,use),edit.toString())
    }
  }
})

test('verified, pending and excluded rows keep their own index, calendar precision and selection rights',()=>{
  const report=page(),ids=new Set([report.items[2].doi,report.items[0].doi])
  assert.ok(validCitingReport(report,version,false,query))
  assert.ok(!validCitingReport(report,version,false,{...query,limit:1}))
  assert.deepEqual(citingRows(report,'verified','  MATERIAL  ',ids).map(r=>r.index),[1,3])
  assert.deepEqual(citingRows(report,'pending','仅供',ids).map(r=>r.index),[2])
  assert.deepEqual(citingRows(report,'skipped','1664',ids).map(r=>r.index),[4])
  assert.deepEqual(citingRows(report,'selected','TEST-CITING-3',ids).map(r=>r.index),[3])
  assert.equal(citingTransfer(report,ids,version),'10.5555/test-citing-3\n10.5555/test-citing-1')
  const file=JSON.parse(citingDownload(report,ids,version))
  assert.deepEqual(file,{...report,selected_dois:[...ids]})
  assert.deepEqual(report.selected_dois,[])
  for(const selected of [[],[''],[report.items[3].doi],['10.5555/other']])
    assert.throws(()=>citingTransfer(report,new Set(selected),version))
  const full={...report,provided:9,items:Array.from({length:9},(_,i)=>item(i+1)),counts:{verified:9,pending:0,skipped:0}}
  const nine=new Set(full.items.map(r=>r.doi))
  assert.throws(()=>citingTransfer(full,nine,version))
  assert.throws(()=>citingDownload(full,nine,version))
  nine.delete(item(9).doi)
  assert.equal(citingTransfer(full,nine,version).split('\n').length,8)
})

test('unexpected fields, contradictory totals, unrelated identities and stale selections are refused',()=>{
  for(const edit of [
    v=>v.demo=true,v=>v.schema_version=2,v=>v.source='other',v=>v.queried_at='today',
    v=>v.software.version='0.21.0',v=>v.snapshot_sha256='bad',v=>v.total=2,v=>v.provided=3,v=>v.counts.verified=3,
    v=>v.items[0].index=0,v=>v.items[0].extra='private',v=>v.items[0].status='pending',
    v=>v.items[0].work_id=v.work_id,v=>v.items[0].doi=v.doi,v=>v.items[0].date='1799-05-04',
    v=>v.items[0].work_type='review',v=>v.items[0].title='',v=>v.items[1].title='\u202e',
    v=>v.items[2].work_id=v.items[0].work_id,v=>v.items[2].doi=v.items[0].doi,
    v=>v.selected_dois=[v.items[3].doi],v=>v.selected_dois=[v.items[2].doi,v.items[2].doi],
    v=>v.preview_id='TEST',v=>v.openalex_api_key='TEST'
  ]) {
    const v=page()
    edit(v)
    assert.ok(!validCitingReport(v,version),edit.toString())
  }
  assert.ok(validCitingReport({...page(),provided:0,total:null,items:[],counts:{verified:0,pending:0,skipped:0}},version))
})

test('the offline exercise can be selected and downloaded but never passed as DOI text',()=>{
  const demo={...page(),demo:true,doi:'DEMO-SOURCE',work_id:'SAMPLE-SOURCE',provided:1,
    items:[{...item(1),work_id:'SAMPLE-A',doi:'DEMO-A'}],counts:{verified:1,pending:0,skipped:0}}
  const ids=new Set(['DEMO-A'])
  const file=JSON.parse(citingDownload(demo,ids,version))
  assert.deepEqual(file.selected_dois,['DEMO-A'])
  assert.ok(validCitingReport(file,version,true))
  assert.ok(!validCitingReport(file,version,false))
  assert.throws(()=>citingTransfer(file,ids,version))
  assert.throws(()=>citingTransfer({...file,demo:false},ids,version))
})

test('0.30 non-demo citing files reopen in 0.31 without rewriting attribution or accepting stale searches',()=>{
  const old=page(),ids=new Set([old.items[0].doi])
  for(const prior of ['0.30.0','0.31.0','0.32.0','0.33.0','0.34.0','0.35.0','0.36.0','0.37.0','0.38.0','0.39.0','0.40.0','0.41.0','0.42.0','0.43.0','0.44.0','0.45.0','0.46.0','0.47.0','0.48.0','0.49.0','0.50.0','0.51.0','0.52.0','0.53.0','0.54.0','0.55.0','0.56.0','0.57.0','0.58.0','0.59.0','0.60.0','0.61.0','0.62.0','0.63.0','0.64.0','0.65.0','0.66.0','0.67.0','0.68.0','0.69.0','0.70.0','0.71.0','0.72.0','0.73.0','0.74.0','0.75.0','0.76.0','0.77.0','0.78.0','0.79.0','0.80.0','0.81.0','0.82.0','0.83.0','0.84.0','0.85.0','0.86.0','0.87.0','0.88.0','0.89.0','0.90.0','0.91.0','0.92.0','0.93.0','0.94.0','0.95.0','0.96.0','0.97.0','0.98.0','0.99.0','0.100.0','0.101.0','0.102.0','0.103.0','0.104.0','0.105.0','0.106.0','0.107.0','0.108.0','0.109.0','0.110.0','0.111.0','0.112.0','0.113.0','0.114.0','0.115.0','0.116.0','0.117.0','0.118.0','0.119.0','0.120.0','0.121.0','0.122.0','0.123.0','0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0']) {
    const saved={...old,software:{...old.software,version:prior}}
    assert.ok(validCitingReport(saved,'0.130.0'))
    assert.ok(!validCitingReport(saved,'0.130.0',false,query))
    assert.equal(JSON.parse(citingDownload(saved,ids,'0.130.0')).software.version,prior)
  }
  assert.ok(validCitingReport(old,'0.31.0'))
  assert.ok(!validCitingReport(old,'0.31.0',false,query))
  assert.ok(!validCitingReport({...old,software:{...old.software,version:'0.29.0'}},'0.31.0'))
  assert.equal(citingTransfer(old,ids,'0.31.0'),old.items[0].doi)
  assert.deepEqual(JSON.parse(citingDownload(old,ids,'0.31.0')),{...old,selected_dois:[...ids]})
})
