import test from 'node:test'
import assert from 'node:assert/strict'
import { filesRequest, validateFiles } from '../assets/bib-files.js'
import { validReceipt, filterReturn, returnDetail } from '../assets/bib-return.js'

const slots={
  baseline:{mode:'file',file:{text:'原始题录',name:'do-not-send'},paste:'private',format:'endnote'},
  received:{mode:'paste',paste:'回传题录',file:{text:'not-this'},format:'auto'}
}
const request=filesRequest(slots)
const index=i=>({index:i,start_line:3*i,end_line:3*i+1,fields:{doi:'10.5555/demo',title:'教学材料',authors:['虚构组']}})
const rows=[
  {status:'skipped',changes:[],baseline:[{...index(1),fields:null}],received:[],notes:['类型不支持']},
  {status:'duplicate',changes:[],baseline:[index(2),index(3)],received:[index(1)],notes:[]}
]
const result={rows,baseline_format:'endnote',format:'csl-json',fingerprint:'f'.repeat(64),
  expires_at:Math.floor(Date.now()/1000)+600,order:{paired:0,changed:false},warnings:[],
  counts:{baseline:3,received:1,matched:0,changed:0,missing:0,extra:0,skipped:1,duplicate:1,unresolved:0}}
test('only active text and format go to the local service, preserving direction and both hidden drafts',()=>{
  assert.deepEqual(request,{confirmed:true,baseline:{format:'endnote',text:'原始题录'},received:{format:'auto',text:'回传题录'}})
  assert.deepEqual(filesRequest({baseline:slots.received,received:slots.baseline}),{confirmed:true,baseline:request.received,received:request.baseline})
  assert.deepEqual(filesRequest(slots,result),{...request,fingerprint:result.fingerprint,expires_at:result.expires_at})
  assert.throws(()=>filesRequest(slots,{...result,expires_at:1}),/过期/)
  assert.throws(()=>filesRequest({...slots,received:{mode:'paste',paste:'   '}}),/副本/)
  assert.throws(()=>filesRequest({...slots,baseline:{mode:'paste',paste:'x'.repeat(2_000_001)}}),/基准/)
})
test('both inputs have a complete position partition including skipped and repeated baseline entries',()=>{
  validateFiles(result,request)
  for(const change of [{baseline_format:'ris'},{format:'bibtex'},{order:{paired:1,changed:true}},
    {rows:rows.slice(1)},{counts:{...result.counts,baseline:2}},{expires_at:1},{fingerprint:'x'}])
    assert.throws(()=>validateFiles({...result,...change},request))
  assert.deepEqual(filterReturn(rows,'','#1','baseline'),[rows[0]])
  assert.deepEqual(filterReturn(rows,'','#1','received'),[rows[1]])
  assert.deepEqual(filterReturn(rows,'','#1'),rows)
  assert.match(returnDetail(rows[0]),/类型不支持/)
  assert.match(returnDetail(rows[1]),/基准 #2 · 第 6–7 行.*基准 #3 · 第 9–10 行.*副本 #1/)
})
test('cross-format summaries match the reviewed side, order, positions and safe fields exactly',()=>{
  const {counts,baseline_format,format,order,warnings}=result
  const receipt={version:'0.117.0',baseline_format,format,counts,order,warnings,rows:[
    {status:'skipped',changes:[],baseline:[1],received:[]},
    {status:'duplicate',changes:[],baseline:[2,3],received:[1]}
  ]}
  assert.ok(validReceipt(receipt,result))
  for(const change of [{rows},{order:{paired:0,changed:true}},{format:baseline_format},{baseline_format:format},
    {doi:'not in receipt'},{rows:[receipt.rows[0],{...receipt.rows[1],received:[2]}]}])
    assert.ok(!validReceipt({...receipt,...change},result))
})
test('a late byline change remains visible with long and multilingual authorship',()=>{
  const a=index(2),b=index(1)
  a.fields.authors=Array.from({length:49},(_,i)=>'署名 '+(i+1))
  b.fields.authors=a.fields.authors.slice(0,-1)
  const html=returnDetail({status:'changed',changes:['authors'],notes:[],baseline:[a],received:[b]})
  assert.match(html,/从第 49 项.*基准 49 项，副本 48 项/)
  assert.match(html,/署名 49/)
})
