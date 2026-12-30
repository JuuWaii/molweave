import test from 'node:test'
import assert from 'node:assert/strict'
import { historyPanel } from '../assets/discovery.js'
import { summaryFilter, summaryQuery, summaryRow, verifiedSummary } from '../assets/search-summary.js'

const time='2026-01-01T00:00:00.000+00:00',a='a'.repeat(32),b='b'.repeat(32)
const plan='pbe0-svp',doi='10.5555/fictional-water',other='10.5555/fictional-cluster'
function history(return_id) {
  return {kind:'online',return_id,plan_id:plan,time,terms:['PBE0','水二聚体'],sources:['crossref'],return_count:2,return_occurrences:2,
    date_from:'2024-01-01',date_to:'2025-12-31',page:1,limit:10,providers:[{source:'crossref',status:'ok',count:2}]}
}
function sample() {
  const first=history(a),last=history(b)
  first.providers.push({source:'cn_crossref',status:'partial',count:2})
  first.sources.push('cn_crossref')
  first.queries=[{source:'crossref'},{source:'cn_crossref',topics:['水二聚体']}]
  first.return_count=3
  first.return_occurrences=4
  const book={id:'ref',plan_id:plan,doi:doi.toUpperCase(),title:'本机另一题名',bibliography_exportable:true}
  const p={id:'local',selected_plan_id:plan,updated_at:time,literature:[book],search_history:[first,{kind:'import'},last]}
  const q=summaryQuery(p,[b,a])
  function round(h,n) {
    return {...h,history_number:n,openalex_journals_only:false,include_partial_dates:false,wait_seconds:10,journal_issn:'',
      occurrences:h.return_occurrences,doi_count:n===1?2:1,uncertain:1,new_dois:n===1?2:0,cumulative_dois:2,unique_dois:n===1?1:0,
      providers:h.providers.map((v,i)=>({...v,upstream:'crossref',topics:h.queries?.[i].topics??h.terms,doi_count:i||n===3?1:2,uncertain:i||n===3?1:0}))}
  }
  const hit=(history_number,position,title,source='crossref')=>({history_number,source,upstream:'crossref',position,title,
    journal:'测试期刊',date:'2024-03',year:2024,partial_date:false,metadata_incomplete:false,metadata_conflict:false})
  const missing={reference_id:null,bibliography_id:null,curated:false,exportable:false}
  const uncertain=n=>({...missing,doi:'',identity:'uncertain',round_count:1,history_numbers:[n],title_conflict:false,
    occurrences:[hit(n,2,'相同题名',n===1?'cn_crossref':'crossref')]})
  const d={...q,project_id:p.id,preview_id:'Z'.repeat(32),summary_sha256:'3'.repeat(64),expires_in:600,warnings:[],
    counts:{round_count:2,occurrences:6,doi_count:2,unique_dois:1,shared_dois:1,all_dois:1,uncertain:2,title_conflicts:1},
    rounds:[round(first,1),round(last,3)],sources:[
      {source:'crossref',upstream:'crossref',round_count:2,occurrences:4,doi_count:2,uncertain:1,statuses:{ok:2}},
      {source:'cn_crossref',upstream:'crossref',round_count:1,occurrences:2,doi_count:1,uncertain:1,statuses:{partial:1}}],
    upstreams:[{upstream:'crossref',sources:first.sources,round_count:2,occurrences:6,doi_count:2,uncertain:2,statuses:{ok:2,partial:1}}],
    rows:[
      {identity:'doi',doi,reference_id:'ref',bibliography_id:'ref',curated:false,exportable:true,round_count:2,history_numbers:[1,3],
        title_conflict:true,occurrences:[hit(1,1,'Water Dimer'),hit(1,1,'水二聚体','cn_crossref'),hit(3,1,'Water Dimer')]},
      {...missing,identity:'doi',doi:other,round_count:1,history_numbers:[1],title_conflict:false,occurrences:[hit(1,2,'Cluster')]},
      uncertain(1),uncertain(3)]}
  return {p,q,d}
}

test('only current unique receipts count, ordered by original position despite equal timestamps',()=>{
  const {p,q}=sample()
  assert.deepEqual(q,{plan_id:plan,updated_at:time,return_ids:[a,b]})
  const html=historyPanel({...p,search_history:[{...history(a),return_id:undefined}]})
  assert.match(html,/data-act="summaryOpen"/)
  assert.doesNotMatch(html,/data-act="returnsCompare"/)
  for(const ids of [[a],[b,b],[a,'z'.repeat(32)],['',b],[]]) assert.throws(()=>summaryQuery(p,ids))
  for(const change of [{kind:'import'},{kind:'doi'},{plan_id:'other'},{return_count:12},{return_id:a}])
    assert.throws(()=>summaryQuery({...p,search_history:[history(a),{...history(b),...change}]},[a,b]))
  const ids=Array.from({length:13},(_,i)=>i.toString(16).repeat(32))
  const many={...p,search_history:ids.map(history)}
  assert.deepEqual(summaryQuery(many,ids.slice(1).reverse()).return_ids,ids.slice(1))
  assert.throws(()=>summaryQuery(many,ids))
})

test('filter original occurrences jointly, distinguish positions from DOI counts and from upstream coverage',()=>{
  const {p,q,d}=sample()
  const rows=verifiedSummary(p,q,d)
  const selected=f=>summaryFilter(rows,2,f).map(r=>r.i)
  for(const group of ['shared','every','variant']) assert.deepEqual(selected({group}),[0])
  assert.deepEqual(selected({group:'unique'}),[1])
  assert.deepEqual(selected({group:'first',round:1}),[0,1])
  assert.deepEqual(selected({group:'first',round:3}),[])
  assert.deepEqual(selected({group:'uncertain',query:'相同'}),[2,3])
  assert.deepEqual(selected({source:'crossref',query:'水二聚体'}),[])
  assert.deepEqual(selected({source:'cn_crossref',query:'水二聚体'}),[0])
  assert.deepEqual(selected({round:3,source:'cn_crossref'}),[])
  assert.deepEqual(selected({query:'本机另一题名'}),[])
  assert.deepEqual(selected({query:'10.5555/FICTIONAL-WATER'}),[0])
  assert.deepEqual(selected({query:'ＤＩＭＥＲ'}),[0])
})

test('no preview if revision, ids, parameters, positions, links, grouped or cumulative counts disagree',()=>{
  for(const mutation of [
    d=>{d.project_id='other'},d=>{d.plan_id='other'},d=>{d.updated_at='later'},d=>{d.return_ids=[b,a]},
    d=>{d.preview_id='wrong'},d=>{d.summary_sha256='x'.repeat(64)},d=>{d.expires_in=0},
    d=>{d.rounds[0].history_number=2},d=>{d.rounds[1].page=2},d=>{d.rounds[0].terms=['Other']},
    d=>{d.rounds[1].providers[0].status='timeout'},d=>{d.rounds[1].providers[0].topics=['Other']},
    d=>{d.rounds[0].unique_dois++},d=>{d.rounds[1].new_dois++},d=>{d.rounds[0].cumulative_dois++},
    d=>{d.sources[0].statuses.ok++},d=>{d.upstreams[0].doi_count++},d=>{d.upstreams[0].round_count++},
    d=>{d.counts.shared_dois++},d=>{d.rows[0].title_conflict=false},d=>{d.rows[0].history_numbers=[1,2]},
    d=>{d.rows[0].occurrences[0].history_number=2},d=>{d.rows[0].occurrences[0].position=12},
    d=>{d.rows[1].doi=doi},d=>{d.rows[1].exportable=true},d=>{d.rows[0].bibliography_id='other'},
    d=>{d.rows[2].occurrences.push(d.rows.pop().occurrences[0])}
  ]) {
    const {p,q,d}=sample()
    mutation(d)
    assert.throws(()=>verifiedSummary(p,q,d),String(mutation))
  }
})

test('untrusted receipt and library labels stay plain text, book title separate from originals',()=>{
  const {p,q,d}=sample()
  d.rows[0].occurrences[1].title='<img src=x onerror=alert(1)>'
  p.literature[0].title='<input>'
  const row=verifiedSummary(p,q,d)[0]
  const html=summaryRow(row,new Set(),{source:'cn_crossref',query:''})
  assert.match(html,/&lt;img src=/)
  assert.match(html,/当前文库题名.*&lt;input&gt;/)
  assert.doesNotMatch(html,/<img|<input>|<script| href=/)
  assert.match(html,/data-ss-book/)
  assert.doesNotMatch(summaryRow(row,new Set(['ref']),{query:''}),/data-ss-book/)
})
