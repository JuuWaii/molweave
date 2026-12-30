import test from 'node:test'
import assert from 'node:assert/strict'
import {historyPanel,providers} from '../assets/discovery.js'
import {dateReport} from '../assets/domestic-dates.js'
import {journalEntry,retryRequest,retryTopics,checkedRetry,checkedPanel} from '../assets/journal-retry.js'

const source='cn_crossref',upstream='crossref'
const journal={name:'合成刊',english_name:'Synthetic',issn:'1234-5679'}
const check=(...args)=>test('MW_WEB_JOURNAL_RETRY · '+args[0],args[1])
function fixture(){
  const plan_id='test',updated_at='2026-01-01T00:00:00Z'
  const original={terms:['自旋',journal.issn,'CO'],page:3,limit:8,date_from:'2022-01-01',
    date_to:'2025-02-28',include_partial_dates:true,sources:[source]}
  const options={...original,terms:['spin',journal.issn,'CO'],page:1}
  const outcome={count:0,imprecise_dates:0,incomplete_records:0,status:'empty',summary:'未保留，原记录无法区分原因',
    date_stats:{checked:0,partial:0,excluded:0}}
  const history=(id,o)=>({...o,kind:'online',plan_id,return_id:id.repeat(32),return_count:0,return_occurrences:0,
    queries:[{source,upstream,topics:[o.terms[0],o.terms[2]],issns:[journal.issn]}],
    providers:[{source,...outcome}]})
  const p={id:'LOCAL',updated_at,selected_plan_id:plan_id,search_history:[history('a',original),history('b',options)]}
  const q=retryRequest(p,0,providers)
  const v={project_id:p.id,...q,source,upstream,journal,topics:['自旋','CO'],warnings:[],original,options:null,outcome,
    rows:[{index:0,reason:'',suggestions:[{text:'spin',kind:'equivalent',ids:['spin']}]},
      {index:1,reason:'请核对大小写',suggestions:[]}],omitted:0,previous:[]}
  const changed={...q,topics:['spin','CO']}
  const other={...v,options,previous:[{...options,source,upstream,index:1,return_id:'b'.repeat(32),
    outcome,topics:changed.topics,same:true,differences:[]}]}
  const verify=(data,request=q)=>checkedRetry(p,request,data,providers,[journal])
  return {p,q,v,changed,other,verify}
}
check('entry requires a domestic single journal and topics, preserving other forms of recovery',()=>{
  const {p}=fixture(),row=p.search_history[0]
  const action=/data-act="journalRetry"/
  assert.match(historyPanel(p),action)
  assert.match(journalEntry(row,0,'a'),/returnsRetitle/)
  assert.match(journalEntry({...row,sources:[source,'openalex']},0),/单一国内索引/)
  assert.equal(journalEntry({...row,kind:'import'},0),'')
  assert.equal(journalEntry({...row,sources:['crossref']},0),'')
  for(const patch of [{return_id:null},{include_partial_dates:undefined},{queries:[]},{queries:[{...row.queries[0],topics:[]}]},
    {queries:[{...row.queries[0],issns:[journal.issn,'1234-5678']}]}]){
    assert.doesNotMatch(journalEntry({...row,...patch},0),action)
    assert.throws(()=>retryRequest({...p,search_history:[{...row,...patch}]},0,providers))
  }
  p.search_history[1].return_id=row.return_id
  assert.doesNotMatch(historyPanel(p),action)
  assert.throws(()=>retryRequest(p,0,providers))
  assert.throws(()=>retryRequest({...p,selected_plan_id:'other'},1,providers))
})
check('explicit topic slots retain chemical case and reject extra terms, secrets and unchanged text',()=>{
  assert.deepEqual(retryTopics([' CO ','Co'],['Co','CO']),['CO','Co'])
  assert.deepEqual(retryTopics(['spin   state','F'],['自旋态','F']),['spin state','F'])
  for(const a of [['spin','spin'],['spin',''],['spin'],['A','B','C'],['spin\nCO','Co'],['https://example.invalid','a'],
    ['sk-123456789012','A'],['a'.repeat(97),'B'],['<img>','F'],[' 自旋 ','CO']])
    assert.throws(()=>retryTopics(a,['自旋','CO']))
})
check('bind to the same source, exact case, journal position, page, options, project and unique attempt',()=>{
  const {q,v,changed,other,verify}=fixture()
  assert.equal(verify(v),v)
  assert.equal(verify(other,changed),other)
  assert.equal(verify(other,{...changed,apply:true}),other)
  assert.throws(()=>verify(other,q))
  for(const patch of [{updated_at:'other'},{project_id:'other'},{plan_id:'other'},{return_id:'xx'},
    {index:1},{source:'cnjournals'},{upstream:'openalex'},{topics:['自旋','Co']},
    {outcome:{...v.outcome,count:1}},{rows:v.rows.slice(1)},{journal:{...journal,name:'同名刊'}},
    {original:{...v.original,page:1}},{original:{...v.original,include_partial_dates:false}}])
    assert.throws(()=>verify({...v,...patch}))
  for(const patch of [{terms:['spin','CO',journal.issn]},{terms:['spin',journal.issn,'Co']},{page:3},
    {limit:9},{include_partial_dates:false},{preview_id:'old'},{openalex_api_key:'unexpected'},{consent:true}]){
    assert.throws(()=>verify({...other,options:{...other.options,...patch}},changed))
  }
  for(const patch of [{same:false},{return_id:q.return_id},{index:0},{topics:['spin','Co']},{page:2},
    {differences:['页码']},{source:'other'},{upstream:'other'}])
    assert.throws(()=>verify({...other,previous:[{...other.previous[0],...patch}]},changed))
  assert.throws(()=>verify({...other,previous:[...other.previous,...other.previous]},changed))
})
check('repeated, failed and omitted rounds retain status, escape text and never expose a send action',()=>{
  const {other,changed}=fixture()
  const h=other.previous[0]
  const outage={...h,index:2,outcome:{...h.outcome,status:'skipped',summary:'未请求 <script>'}}
  const html=checkedPanel({...other,omitted:3,previous:[h,outage]},changed)
  assert.match(html,/所列记录中，同条件已查 1 轮/)
  assert.match(html,/未请求 &lt;script&gt;/)
  assert.match(html,/另有 3 轮/)
  assert.equal(html.match(/data-act="jrCompare"/g).length,1)
  assert.doesNotMatch(html,/searchOnce|<script>|preview_id|return_id/)
  assert.doesNotMatch(checkedPanel({...other,previous:[outage]},changed),/同条件已查|jrCompare/)
})
check('do not infer an empty upstream page from legacy or filtered zero counts',()=>{
  const row=fixture().p.search_history[0]
  const report=stats=>dateReport({...row,providers:[{...row.providers[0],page_stats:stats}]},String)
  assert.match(report(),/无法区分/)
  const legacy={...row,include_partial_dates:undefined}
  assert.match(journalEntry(legacy,0),/缺日期待核选项/)
  assert.match(dateReport(legacy,String),/原记录未注明/)
  assert.doesNotMatch(dateReport(legacy,String),/只保留日期完全/)
  assert.match(report({received:0,title_misses:0}),/上游本页为空/)
  assert.match(report({received:2,title_misses:2}),/2 条题名未含/)
  assert.doesNotMatch(report({received:1,title_misses:2}),/2 条题名未含/)
})
