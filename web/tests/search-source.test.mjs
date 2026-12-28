import test from 'node:test'
import assert from 'node:assert/strict'
import { providers, historyPanel, queryDraft, searchOptions } from '../assets/discovery.js'
import { savedSearch } from '../assets/search-pages.js'
import { articleWait, validWait, waitOption, checkedRecovery, sourceRequest,
  sourceResults, recoveryNotice, paused } from '../assets/search-source.js'

const all=Object.keys(providers),sources=all.filter(x=>x!=='europe_pmc')
const period={date_from:'2024-02-29',date_to:'2025-02-28',page:3,limit:9}
const base={terms:['水二聚体','hydrogen bonding'],...period}
const row={...base,plan_id:'demo',kind:'online',sources,queries:sources.map(source=>({source})),
  include_partial_dates:true,openalex_journals_only:true,added:2,returned:5}
const fake=r=>({updated_at:'2027-01-01',selected_plan_id:'demo',search_history:[r]})
const recover=(p,source,options,removed_options=[])=>{
  const request=sourceRequest(p,0,source,providers)
  const data={...request,options,removed_options,warnings:[]}
  assert.deepEqual(checkedRecovery(p,request,data,providers),options)
  const editor={...queryDraft(options),period:'custom'}
  const reissued=searchOptions(editor)
  assert.deepEqual({...reissued,page:reissued.page??1},options)
  return {request,data}
}

test('longer article wait is explicit, per attempt and only on one source',()=>{
  assert.match(articleWait(10),/value="10" selected/)
  assert.match(articleWait(30),/value="30" selected/)
  for(const source of all) {
    const single={...base,sources:[source],page:1}
    const draft=queryDraft(single)
    for(const value of [undefined,10]) assert.deepEqual(waitOption({...single,wait_seconds:value}),{})
    for(const value of [null,false,0,1,15,31,'10','30',NaN,[]]) {
      assert.equal(validWait({...single,wait_seconds:value}),false)
      assert.throws(()=>searchOptions({...draft,wait_seconds:value}))
    }
    const slow={...draft,wait_seconds:30}
    assert.deepEqual(searchOptions(slow),{...searchOptions(draft),wait_seconds:30})
    assert.ok(!Object.hasOwn(queryDraft({...single,wait_seconds:30}),'wait_seconds'))
    assert.ok(!Object.hasOwn(savedSearch({...single,kind:'online',wait_seconds:30},'demo',providers),'wait_seconds'))
  }
  for(const group of [[],['crossref','cn_crossref'],all])
    assert.throws(()=>waitOption({sources:group,wait_seconds:30}))
})

test('restore uses only project revision, index, plan and source, preserves exact page and applicable options',()=>{
  const p=fake({...row,preview_id:'discard',consent:true,use_openalex_key:true})
  for(const source of sources) {
    const domestic=source.startsWith('cn')
    const options={...base,sources:[source],...(domestic?{include_partial_dates:true}:{}),
      ...(source==='openalex'?{openalex_journals_only:true}:{})}
    const removed=[]
    if(!domestic) removed.push('include_partial_dates')
    if(source!=='openalex') removed.push('openalex_journals_only')
    const {request,data}=recover(p,source,options,removed.reverse())
    assert.deepEqual(request,{index:0,source,plan_id:'demo',updated_at:p.updated_at})
    assert.match(recoveryNotice(row,data,providers),/已移除/)
  }
  const first={...row,page:1,sources:all,queries:all.map(source=>({source}))}
  recover(fake(first),'europe_pmc',{...base,page:1,sources:['europe_pmc']},['openalex_journals_only','include_partial_dates'])
  const serial={...base,journal_issn:'1000-3290',sources:['crossref','openalex','doaj']}
  for(const source of serial.sources) {
    const r={...serial,plan_id:'demo',kind:'online',queries:serial.sources.map(source=>({source}))}
    recover(fake(r),source,{...serial,sources:[source]})
  }
})

test('different project revision, surprise option, missing original request or changed terms cannot be applied',()=>{
  const p=fake(row),source='cn_crossref'
  const options={...base,sources:[source],include_partial_dates:true}
  const {data,request}=recover(p,source,options,['openalex_journals_only'])
  for(const diff of [{plan_id:'other'},{updated_at:''},{index:1},{source:'crossref'},{removed_options:[]},
    {removed_options:['include_partial_dates']},{warnings:1},{warnings:[{}]}])
    assert.throws(()=>checkedRecovery(p,request,{...data,...diff},providers))
  for(const diff of [{page:2},{terms:['水二聚体']},{terms:options.terms.slice().reverse()},{sources:all},
    {date_from:'2023-01-01'},{limit:8},{consent:false},{wait_seconds:30},{include_partial_dates:false},
    {openalex_api_key:'TEST-ONLY'},{use_openalex_key:true},{url:'https://example.invalid'}])
    assert.throws(()=>checkedRecovery(p,request,{...data,options:{...options,...diff}},providers))
  for(const patch of [{kind:'doi'},{kind:'import'},{plan_id:undefined},{page:undefined},{queries:[]},{queries:row.queries.slice().reverse()},{queries:[{source},{source}]},{plan_id:'other'},
    {date_from:'2023-02-29'},{wait_seconds:30},{page:0},{terms:[]}])
    assert.throws(()=>sourceRequest(fake({...row,...patch}),0,source,providers))
  assert.throws(()=>sourceRequest(p,0,'europe_pmc',providers))
  assert.throws(()=>checkedRecovery({...p,updated_at:'other'},request,data,providers))
})

test('statuses reflect reported counts without equating failures, unknowns, or skipped siblings with empty pages',()=>{
  const statuses=['ok','partial','empty','timeout','rate_limited','skipped','auth_error']
  const r={...row,sources:all,page:1,queries:all.map(source=>({source})),wait_seconds:10,
    providers:all.map((source,i)=>({source,status:statuses[i],count:[3,2,0,0,0,0,0][i],
      ...(i===1?{imprecise_dates:1,incomplete_records:2}:{}),...(i===4?{retry_at:'2026-11-21T00:00:00Z'}:{})}))}
  const html=historyPanel(fake(r))
  for(const text of ['已返回 3 条','部分可用 2 条','日期不完整 1','题录不全 2','未请求','限流','本机 UTC','访问被拒','每路上限 10 秒','本页无可用记录','请先核实限流或访问权限'])
    assert.ok(html.includes(text),text)
  assert.doesNotMatch(html,/未请求 0 条|超时 0 条|限流 0 条|访问被拒 0 条/)
  assert.equal(paused(r),true)
  assert.doesNotMatch(html,/data-act="nextQuery"|按需选 30 秒/)
  const queued={...r,providers:[{source:'crossref',status:'skipped',reason:'local_timeout'}]}
  assert.match(historyPanel(fake(queued)),/本机排队超时，未发送[^]*按需选 30 秒/)
  assert.doesNotMatch(historyPanel(fake({...row,page:undefined})),/data-act="sourceRestore"/)
  const only={...base,sources:['crossref'],kind:'online',wait_seconds:30,providers:[{source:'crossref',status:'error',count:0}]}
  assert.match(sourceResults(only,7,providers,only),/请求失败[^]*本次上限 30 秒/)
  assert.doesNotMatch(sourceResults(only,7,providers,only),/sourceRestore/)
  assert.match(sourceResults({...only,providers:[]},7,providers,only),/状态未记录/)
  for(const kind of ['doi','import'])
    assert.doesNotMatch(historyPanel(fake({...r,kind})),/data-act="sourceRestore"/)
})
