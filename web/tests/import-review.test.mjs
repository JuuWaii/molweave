import test from 'node:test'
import assert from 'node:assert/strict'
import { prepareReview, reviewRows, reviewHTML, indices, matches, sameIndices } from '../assets/import-review.js'

const plan='synthetic-only'
const input={plan_id:plan,format:'csl-json',source:'import',text:'[{}, {}, {}]',review_items:true}
const row={accepted:true,status:'add',existing:false,duplicate_of:null,metadata_incomplete:false,
  start_line:1,end_line:1,number:'',source:'import',title:'模拟材料样例',authors:['示例丙'],journal:'模拟刊',
  volume:'1',issue:'7',pages:'001',article_number:'',doi:'10.5555/mw-test-only',date:'2001-02',year:2001,
  document_type:'journal-article',language:'zh',warnings:['仅为测试']}
const duplicate={...row,title:'Synthetic Material',authors:[],metadata_incomplete:true,duplicate_of:1,status:'merge'}
const skip={...row,accepted:false,title:'',journal:'',year:null,date:'',doi:'',authors:[],status:'skip',warnings:['原因']}
const preview=(extra={})=>({plan_id:plan,format:input.format,source:'import',total:3,review_items:true,preview_id:'test',
  selected_indices:[1,2],accepted:2,exportable:1,skipped:1,added:1,merged:1,warnings:[],
  items:[row,duplicate,skip].map((x,i)=>({...x,index:i+1})),...extra})
const parse=(change={},body=input,count=3)=>prepareReview(preview(change),body,'csl-json',count)

test('CSL preview validates the full array, provenance, every item, counts and exact original indices',()=>{
  const review=parse()
  assert.equal(reviewRows(review).total,3)
  assert.deepEqual(indices(review),[1,2])
  for(const change of [{preview_id:''},{plan_id:'other'},{source:'cnki'},{format:'ris'},{accepted:1},{accepted:0},
    {review_items:false},{total:4},{skipped:-1},{added:7},{added:1.5},{exportable:2},{warnings:[{}]},
    {merged:2},{blocked:true},{items:[row]},{selected_indices:[1,1]},{selected_indices:[2,1]},
    {selected_indices:[1,true]},{selected_indices:[1,'2']},{selected_indices:[1,3]},{selected_indices:[0,2]}])
    assert.throws(()=>parse(change),/不符/)
  for(const diff of [{index:2},{status:'skip'},{source:'builtin'},{title:''},{journal:''},{year:'2000'},{doi:null},
    {authors:[]},{authors:'unknown'},{metadata_incomplete:0},{duplicate_of:1},{start_line:2},{end_line:12.5},
    {existing:'yes'},{warnings:[null]}]) {
    const data=preview()
    Object.assign(data.items[0],diff)
    assert.throws(()=>parse(data),/不符/)
  }
  assert.throws(()=>parse({},input,4),/不符/)
  assert.throws(()=>parse({},{...input,selected_indices:[1]}),/不符/)
  const subset=parse({selected_indices:[2],accepted:1,exportable:0,merged:0},{...input,selected_indices:[2]})
  assert.deepEqual(indices(subset),[2])
  assert.ok(sameIndices(indices(subset),[2])&&!sameIndices(indices(subset),[1,2]))
})

test('rendered receipts and field previews escape data, omit extra fields and keep incomplete authors distinct',()=>{
  const unsafe='<img src=x onerror=alert(1)>'
  const data=preview({warnings:[unsafe],blocked:unsafe})
  Object.assign(data.items[0],{title:unsafe,authors:[unsafe],journal:unsafe,doi:unsafe,note:'must-not-render'})
  Object.assign(data.items[1],{doi:'',article_number:'0301'})
  data.items[2].warnings=[unsafe]
  const v=parse(data),html=reviewHTML(v)+reviewRows(v).html
  for(const text of ['CSL-JSON','作者待补','无 DOI','2001-02','文章号 0301','&lt;img','已跳过']) assert.ok(html.includes(text),text)
  assert.doesNotMatch(html,/<img|<a |must-not-render|data-ref-index="3"/)
  assert.equal(html.match(/data-ref-index=/g).length,2)
  assert.equal(v.gb,null)
})

test('filter intersection, keywords and cross-page selection use original order, never display positions',()=>{
  const items=Array.from({length:500},(_,i)=>({...row,index:i+1,source:i%2?'wanfang':'cnki',
    doi:'10.5555/test-'+(i+1),title:'计算 '+(i+1),authors:i===7?['宁 魏']:['Example A'],warnings:[],
    existing:i===7,status:i===7?'merge':'add',document_type:i%2?'conference':'journal-article'}))
  const body={...input,format:'auto',source:'auto',selected_indices:[2,500]}
  const v=prepareReview(preview({format:'ris',skipped:0,total:500,items,selected_indices:[2,500],
    exportable:2,added:2,merged:0}),body,'',0)
  v.picks=new Set([500,8,2])
  assert.deepEqual(indices(v),[2,8,500])
  assert.equal(reviewRows(v).pages,84)
  v.page=83
  assert.match(reviewRows(v).html,/data-ref-index="500" checked/)
  for(const [mode,query,n] of [['all','',500],['included','',3],['excluded','',497],['source:cnki','',250],
    ['type:conference','',250],['merge','宁 魏',1],['existing',' 10.5555/TEST-8  ',1],['included','example a',2],
    ['flagged','',1],['add','模拟刊',499],['skipped','',0],['missing','',0]]) {
    Object.assign(v,{mode,query})
    assert.equal(matches(v).length,n)
    assert.deepEqual(indices(v),[2,8,500])
  }
})

test('skip-only batches can be inspected but no bibliographic or DOI choice is rendered',()=>{
  const v=parse({items:[{...skip,index:1}],selected_indices:[],skipped:1,total:1,accepted:0,added:0,merged:0,exportable:0},input,1)
  assert.deepEqual(indices(v),[])
  assert.match(reviewHTML(v),/没有可合并/)
  assert.doesNotMatch(reviewRows(v).html,/data-ref-index|data-journal-doi/)
})
