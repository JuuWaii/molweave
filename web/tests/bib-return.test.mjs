import test from 'node:test'
import assert from 'node:assert/strict'
import { filterReturn, returnBaseline, returnDetail, validReceipt, validateReturn } from '../assets/bib-return.js'
import { resetSearch } from '../assets/evidence.js'

const p={selected_plan_id:'water',updated_at:'rev',reference_window:{as_of:'2028-02-29',window_start:'2026-02-28'},
  reference_filter:{scheme:'cas',ranks:['1']},selected_literature_ids:['other'],selected_bibliography_ids:['book'],
  literature:[{id:'book',plan_id:'water',bibliography_exportable:true},{id:'other',in_window:false}]}
test('saved groups keep separate draft and eligibility checks, including expired strict selection',()=>{
  const s=resetSearch(p)
  const books=returnBaseline(p,s,'bibliography')
  assert.equal(books.problem,'')
  assert.equal(books.reference_filter,null)
  assert.deepEqual(books.selected_ids,['book'])
  const strict=returnBaseline(p,s,'references')
  assert.match(strict.problem,/失效/)
  assert.deepEqual(strict.reference_filter,{scheme:'cas',ranks:['1']})
  s.byScheme.cas.push('2')
  assert.deepEqual(strict.reference_filter.ranks,['1'])
  assert.match(returnBaseline(p,s,'references').problem,/未保存/)
  assert.deepEqual(returnBaseline(p,s,'bibliography'),books)
  s.library.ids.clear()
  assert.match(returnBaseline(p,s,'bibliography').problem,/未保存/)
  assert.match(returnBaseline({...p,selected_bibliography_ids:[]},s,'bibliography').problem,/尚未勾选/)
})
const record=(index,title)=>({index,fields:{title,doi:'10.5555/check'}})
const rows=[
  {status:'duplicate',changes:[],baseline:[record(1,'甲')],received:[record(1,'乙'),record(4,'另一个标题')]},
  {status:'skipped',changes:[],baseline:[],received:[{index:2,fields:null}]},
  {status:'unresolved',changes:[],baseline:[],received:[{index:3,fields:{title:'甲',doi:''}}]}
]
test('search reaches every duplicate member and skipped number without inventing a pairing',()=>{
  assert.deepEqual(filterReturn(rows,'','#4'),[rows[0]])
  assert.deepEqual(filterReturn(rows,'issues','一个标题'),[rows[0]])
  assert.deepEqual(filterReturn(rows,'duplicate','10.5555/CHECK'),[rows[0]])
  assert.deepEqual(filterReturn(rows,'','#2'),[rows[1]])
  assert.deepEqual(filterReturn(rows,'unresolved','甲'),[rows[2]])
  assert.deepEqual(filterReturn(rows,'matched','甲'),[])
})
test('position partition, revision, group, counts and format are bound to the reply',()=>{
  const request={...returnBaseline(p,resetSearch(p),'bibliography'),format:'csl-json'}
  const counts={baseline:1,received:4,matched:0,changed:0,missing:0,extra:0,duplicate:1,unresolved:1,skipped:1}
  const result={...request,rows,counts,fingerprint:'a'.repeat(64)}
  validateReturn(result,request)
  const misplaced=structuredClone(rows)
  misplaced[0].received[1].index=2
  for(const patch of [{kind:'references'},{plan_id:'other'},{updated_at:'new'},{as_of:'2028-03-01'},
    {reference_filter:p.reference_filter},{format:'ris'},{fingerprint:''},{rows:misplaced},
    {counts:{...counts,received:5}},{counts:{...counts,matched:1}}])
    assert.throws(()=>validateReturn({...result,...patch},request),/范围/)
})
test('field rendering preserves initial zeros, author order, missing values and line spans as escaped text',()=>{
  const fields={authors:['甲','虚构测试组','<script>'],title:'<img>',pages:'0012',article_number:'00004'}
  const html=returnDetail({status:'changed',changes:['authors','article_number'],notes:['<iframe>'],
    baseline:[{index:1,fields}],received:[{index:8,start_line:33,end_line:47,fields:{...fields,authors:['乙'],article_number:''}}]})
  assert.doesNotMatch(html,/<(img|script|iframe)>/)
  assert.match(html,/作者 · 原顺序 · 有变化[\s\S]*3 位[\s\S]*甲[\s\S]*虚构测试组[\s\S]*1 位/)
  assert.match(html,/副本 #8 · 第 33–47 行/)
  assert.match(html,/文章号 · 有变化[\s\S]*00004[\s\S]*未列出/)
  assert.match(html,/页码[\s\S]*0012/)
})

test('summary includes only the exact reviewed positions, statuses, fields and safe envelope',()=>{
  const review={rows,kind:'bibliography',format:'ris',as_of:'2028-02-29',counts:{baseline:1,received:4},warnings:[]}
  const clean={...review,version:'0.116.0',rows:rows.map(({status,changes,baseline,received})=>({
    status,changes,baseline:baseline.map(item=>item.index),received:received.map(item=>item.index)
  }))}
  assert.ok(validReceipt(clean,review))
  assert.ok(!validReceipt({...clean,fingerprint:'private'},review))
  assert.ok(!validReceipt({...clean,rows},review))
  assert.ok(!validReceipt({...clean,rows:[...clean.rows].reverse()},review))
  assert.ok(!validReceipt({...clean,rows:clean.rows.map(r=>({...r,doi:'private'}))},review))
  assert.ok(!validReceipt({...clean,rows:clean.rows.map(r=>({...r,received:[...r.received].reverse()}))},review))
})
