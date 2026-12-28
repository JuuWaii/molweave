import test from 'node:test'
import assert from 'node:assert/strict'
import { historyPanel, providers } from '../assets/discovery.js'
import { resultHistory } from '../assets/search-pages.js'
import { differences, returnFilter, returnRow, returnsQuery, reuseSettings, termRule, verifiedRows } from '../assets/search-returns.js'

const a='a'.repeat(32),b='b'.repeat(32)
const terms=['water dimer','PBE0','counterpoise correction']
const plan='pbe0-svp',doi='10.5555/fictional-test-only'
function history(return_id,words=terms) {
  return {kind:'online',plan_id:plan,time:'2026-01-01T12:00:00Z',return_id,return_count:2,return_occurrences:2,
    terms:words,page:2,limit:10,date_from:'2024-01-01',date_to:'2025-06-30',sources:['crossref'],
    providers:[{source:'crossref',count:2,status:'ok'}],queries:[{source:'crossref'}],wait_seconds:30}
}
const occurrence=(position,title='Water dimer (test)')=>({
  source:'crossref',position,title,journal:'Synthetic tests',date:'2025-03',year:2025,previous_sources:[],
  status:'matched',hits:['water dimer'],reason:'题名匹配',metadata_incomplete:false,metadata_conflict:false
})
function sample() {
  const ref={id:'ref',plan_id:plan,doi,title:'Current book title',bibliography_exportable:true}
  const copy={...ref,id:'copy',title:'校补题录',curation:{reference_id:'ref'}}
  const p={id:'demo',updated_at:'2026-01-01T12:00:01Z',selected_plan_id:plan,literature:[ref],curated:[copy],
    search_history:[history(a),history(b,[terms[1],terms[0],terms[2]])]}
  const req=returnsQuery(p,[a,b])
  const unknown={identity:'uncertain',doi:'',reference_id:null,bibliography_id:null,exportable:false,curated:false}
  const data={project_id:p.id,...req,counts:{a_only:1,both:1,b_only:1,uncertain:2},warnings:[],rows:[
    {side:'both',identity:'doi',doi,reference_id:'ref',bibliography_id:'copy',exportable:true,curated:true,
      a:[occurrence(1)],b:[{...occurrence(1,'Other spelling'),status:'missed',hits:[],previous_sources:['import','crossref']}]},
    {...unknown,side:'a_only',a:[occurrence(2)],b:[]},
    {...unknown,side:'b_only',a:[],b:[occurrence(2)]},
  ]}
  return {p,req,data}
}

test('same-second searches use stable IDs, excluding other plans, imports and legacy entries without receipts',()=>{
  const {p,req}=sample()
  assert.deepEqual(req,{plan_id:plan,updated_at:p.updated_at,return_ids:[a,b]})
  assert.deepEqual(resultHistory(p,providers).map(e=>e.index),[1,0])
  assert.match(historyPanel(p),/两次对照/)
  for(const ids of [[],[a,b,a],[a,a],['unknown'],[null],[a,3]]) assert.throws(()=>returnsQuery(p,ids))
  const r=history(a)
  for(const x of [{return_id:undefined},{plan_id:'other'},{kind:'import'},{kind:'doi'},{return_count:5},{return_occurrences:null}]) {
    const other={...p,search_history:[{...r,...x}]}
    assert.throws(()=>returnsQuery(other,[a]))
    assert.doesNotMatch(historyPanel(other),/data-act="returns(Open|Compare)"/)
  }
  const old=historyPanel({...p,search_history:[{...r,return_id:undefined}]})
  assert.match(old,/无可核对的逐次记录/)
  assert.match(old,/恢复条件/)
  assert.throws(()=>returnsQuery({...p,search_history:[r,r]},[a]))
})

test('title evidence stays with the recorded side, distinct from the current ordinary correction, even for identical titles',()=>{
  const {p,req,data}=sample()
  const rows=verifiedRows(p,req,data)
  assert.equal(returnFilter(rows,'both','matched','other spelling').length,1)
  assert.equal(returnFilter(rows,'both','missed','').length,0)
  assert.equal(returnFilter(rows,'all','','  SYNthetic tests  ').length,3)
  assert.equal(returnFilter(rows,'all','','2025').length,3)
  assert.equal(returnFilter(rows,'all','','校补题录').length,0)
  assert.equal(returnFilter(rows,'uncertain','','').length,2)
  assert.equal(returnFilter(rows,'a_only','','').length,0)
  assert.equal(returnFilter(rows,'b_only','','').length,0)
  const row=(i,checked=[])=>returnRow(rows[i],true,new Set(checked),new Map())
  assert.match(row(0),/来源题名不同/)
  assert.match(row(0),/此前同 DOI 来源 · 本机导入、Crossref/)
  assert.match(row(0),/普通书目将使用校补副本/)
  assert.match(row(0),/data-sr-pick/)
  assert.doesNotMatch(row(0,['copy']),/data-sr-pick/)
  assert.doesNotMatch(row(1),/只在 A|共同|data-sr-pick/)
  assert.match(row(2),/无 DOI，不能判断/)
})

test('reject stale or crossed response, forged identity, reference, counters, origin, position and title readings',()=>{
  for(const mutate of [
    x=>x.project_id='other',x=>x.plan_id='other',x=>x.updated_at='changed',x=>x.return_ids=[b,a],
    x=>x.counts.uncertain=0,x=>x.counts.both=0,x=>x.rows.pop(),x=>x.rows[0].side='a_only',
    x=>x.rows[0].a[0].source='openalex',x=>x.rows[0].a[0].position=11,x=>x.rows[0].a[0].hits=['other'],
    x=>x.rows[0].b[0].status='matched',x=>x.rows[0].reference_id='wrong',x=>x.rows[0].bibliography_id='ref',
    x=>x.rows[0].curated=false,x=>x.rows[0].doi='10.5555/wrong',x=>x.rows[2].doi=doi,
    x=>x.rows[2].exportable=true,x=>x.rows[1].a.push(occurrence(3)),x=>x.rows[0].a[0].previous_sources='wrong'
  ]) {
    const {p,req,data}=sample()
    mutate(data)
    assert.throws(()=>verifiedRows(p,req,data),undefined,String(mutate))
  }
  const {p,req,data}=sample()
  assert.throws(()=>verifiedRows({...p,updated_at:'changed'},req,data))
  assert.throws(()=>verifiedRows({...p,selected_plan_id:'other'},req,data))
})

test('a single empty, failed or missing page never borrows hits from the cumulative library',()=>{
  for(const status of ['empty','error','rate_limited','skipped','timeout']) {
    const {p}=sample()
    p.search_history=[{...history(a),return_count:0,return_occurrences:0,providers:[{source:'crossref',count:0,status}]}]
    const req=returnsQuery(p,[a])
    assert.deepEqual(verifiedRows(p,req,{...req,project_id:p.id,counts:{a_only:0,both:0,b_only:0,uncertain:0},warnings:[],rows:[]}),[])
    assert.doesNotMatch(historyPanel(p),/两次对照/)
  }
})

test('moving a term preserves exact page, date, scope and case but never reuses wait, request objects or authorization',()=>{
  const r={...history(a),sources:['openalex','crossref'],openalex_journals_only:true,journal_issn:'1234-5679',
    preview_id:'ignored',consent:true,queries:[{source:'openalex',url:'ignored'}]}
  const out=reuseSettings(r,plan,2)
  assert.deepEqual(out,{terms:[terms[2],...terms.slice(0,2)],sources:['openalex','crossref'],page:2,limit:10,
    openalex_journals_only:true,journal_issn:'1234-5679',date_from:r.date_from,date_to:r.date_to})
  assert.deepEqual(r.terms,terms)
  assert.match(differences(r,out),/词序不同，首行已变/)
  assert.match(differences(r,{...r,date_to:'2025-07-01',page:1,journal_issn:undefined}),/日期 · 页码 · 期刊范围/)
  for(const n of [-1,2.5,3,'2']) assert.throws(()=>reuseSettings(r,plan,n))
  assert.throws(()=>reuseSettings(r,'other',0))
  const cn={...history(b),terms:['有机化学','水二聚体'],sources:['cn_crossref'],include_partial_dates:true,
    queries:[{source:'cn_crossref',topics:['水二聚体'],title_phrase:'水二聚体'}]}
  assert.ok(reuseSettings(cn,plan,0).include_partial_dates)
  assert.doesNotMatch(termRule(cn),/有机化学/)
  assert.match(termRule(cn),/水二聚体.*本机检查中文题名/)
})

test('historic titles and origin labels are plain text, never links or HTML',()=>{
  const {p,req,data}=sample()
  const item=data.rows[0].a[0]
  Object.assign(item,{title:'<iframe>',journal:'<a href="x">',previous_sources:['<img>'],reason:'<script>'})
  const html=returnRow(verifiedRows(p,req,data)[0],true,new Set(),new Map())
  assert.doesNotMatch(html,/<iframe|<img|<a |<script| href="/)
  assert.match(html,/&lt;iframe&gt;/)
})
