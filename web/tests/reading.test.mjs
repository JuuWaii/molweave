import test from 'node:test'
import assert from 'node:assert/strict'
import {
  readingTerms, validScreen, localRows, readingRow, validReadingPreview, previewHTML, validOrder
} from '../assets/reading.js'

const cap={available:true,provider:'custom',endpoint:'http://127.0.0.1:12345/v1/chat/completions',
  model:'local-test-only',local:true,has_key:false}
const titles=['MoS₂ 吸附模型（合成甲）','CO on synthetic surfaces','Silicon (fixture)']
function ref(i) {
  const doi='10.5555/synthetic-'+i,title=titles[i%3],source='crossref'
  return {id:'test-'+i,verified:false,metadata_verified:false,method_verified:false,coverage:'candidate',doi,title,
    sources:[source],source_records:[{source,doi,title}]}
}
function screen(n=3) {
  const refs=Array.from({length:n},(_,i)=>ref(i))
  const rows=refs.map((r,i)=>({reference_id:r.id,status:['matched','review','missed'][i%3],
    hits:i%3===0?['MoS2']:[],reason:'本机测试',ai_eligible:true,ai_reason:'核对原题名',source:'crossref'}))
  return {refs,data:{snapshot_id:'1'.repeat(64),warnings:[],terms:['MoS2','CO'],suggestions:['氢键'],rows}}
}
function preview(n=2) {
  const {refs,data}=screen(n)
  const picks=data.rows.map((r,i)=>({...r,ref:refs[i]}))
  const items=picks.map((r,i)=>({label:'L'+(i+1),source:r.source,title:r.ref.title,reference_id:r.reference_id}))
  const target={topic:'材料物理化学',titles:items.map(({label,title})=>({label,title}))}
  const view={model:cap.model,endpoint:cap.endpoint,provider:cap.provider,local:true,items,warnings:[],
    preview_id:'x'.repeat(32),options:{stream:false,max_tokens:2048},
    messages:[{role:'system',content:'阅读顺序合成测试'},{role:'user',content:JSON.stringify(target)}]}
  return {view,picks,target}
}
test('one term per line, chemical notation, words, bounds and local-only terms',()=>{
  assert.deepEqual(readingTerms('   氢键 \r\n\n  CO \n Co \n MoS₂\n hydrogen bonding \n'),['氢键','CO','Co','MoS₂','hydrogen bonding'])
  assert.deepEqual(readingTerms(' \n \t\n'),[])
  assert.deepEqual(readingTerms('a'.repeat(64)),['a'.repeat(64)])
  for(const text of ['a\n'.repeat(9),'分'.repeat(65),'A\u0000B','CO\u202eX']) assert.throws(()=>readingTerms(text))
})
test('local view requires stable reference membership, real statuses and typed hits',()=>{
  for(const n of [0,1,3,500]) {
    const {data,refs}=screen(n)
    assert.ok(validScreen(data,refs))
  }
  for(const edit of [
    d=>d.rows.reverse(),d=>d.rows.pop(),d=>d.rows[2].status='score',d=>d.rows[0].reference_id=d.rows[1].reference_id,
    d=>d.rows[0].hits=['other'],d=>d.rows[0].hits=[],d=>d.rows[1].hits=['CO'],d=>d.rows[0].ai_eligible='true',
    d=>d.rows[0].source='import',d=>d.snapshot_id='x'.repeat(64),d=>d.snapshot_id='',d=>d.terms=Array(9).fill('x'),
    d=>d.rows[0].score=100,d=>d.rows[1].reason='',d=>d.rows[0].ai_reason=null
  ]) {
    const {data,refs}=screen()
    edit(data)
    assert.ok(!validScreen(data,refs),String(edit))
  }
})
test('manual, reviewed, mixed provenance or changed titles stay out of AI comparison',()=>{
  for(const edit of [
    r=>r.verified=true,r=>r.metadata_verified=true,r=>r.method_verified=true,r=>r.builtin=true,r=>r.user_review={},
    r=>r.curation={kind:'corrected'},r=>r.coverage='method',r=>r.import_format='ris',r=>r.doi='',
    r=>r.source_records[0].title+='x',r=>r.source_records[0].doi='10.5555/other',r=>r.source_records=[],
    r=>r.source_records.push({source:'import',doi:r.doi,title:r.title})
  ]) {
    const {data,refs}=screen()
    edit(refs[1])
    assert.ok(!validScreen(data,refs),String(edit))
    Object.assign(data.rows[1],{ai_eligible:false,source:'',ai_reason:'仅本机'})
    assert.ok(validScreen(data,refs))
  }
})
test('views keep order inside each status and do not affect the committed selection',()=>{
  const {data,refs}=screen(6),selected=new Set(['test-4','test-0'])
  const rows=data.rows.map((r,i)=>({...r,ref:refs[i],checked:i===1||i===4,recent:i===4}))
  const initial=structuredClone(rows)
  const ids=(scope,group='all')=>localRows(rows,scope,group,selected).list.map(r=>r.reference_id)
  assert.deepEqual(ids('all'),['test-0','test-3','test-1','test-4','test-2','test-5'])
  assert.deepEqual(ids('library'),['test-1','test-4'])
  assert.deepEqual(ids('recent'),['test-4'])
  assert.deepEqual(ids('shortlist'),['test-0','test-4'])
  assert.deepEqual(ids('all','missed'),['test-2','test-5'])
  assert.deepEqual(localRows(rows,'library','all',selected).sizes,{all:2,matched:0,review:2,missed:0})
  assert.deepEqual(Array.from(selected),['test-4','test-0'])
  assert.deepEqual(rows,initial)
})
test('safe local cards, disjoint local / AI controls and explicit outbound DOI navigation',()=>{
  const {picks}=preview(),r=picks[0]
  Object.assign(r.ref,{title:'<img src=x onerror=alert(1)>',authors:['<script>'],journal:'<svg onload=alert(1)>',url:'https://invalid.test/'})
  Object.assign(r,{reason:'<iframe>',hits:['<b>'],checked:true})
  const local=readingRow(r,false,new Set([r.reference_id]))
  assert.match(local,/文库已勾选/)
  assert.match(local,/rel="noopener noreferrer" referrerpolicy="no-referrer"/)
  assert.doesNotMatch(local,/<img|<script|<iframe|<svg onload|invalid.test|data-reading-id/)
  assert.match(readingRow(r,true,new Set()),/data-reading-id=/)
  r.ai_eligible=false
  assert.doesNotMatch(readingRow(r,true,new Set()),/data-reading-id=/)
})
test('preview exactly binds the endpoint, public titles, temporary labels and approved options',()=>{
  const {view,picks}=preview()
  assert.ok(validReadingPreview(view,cap,picks))
  assert.ok(!validReadingPreview(view,cap,[picks[1],picks[0]]))
  assert.ok(!validReadingPreview(view,cap,[picks[0],picks[0]]))
  const repeated=preview(4)
  assert.ok(!validReadingPreview(repeated.view,cap,repeated.picks))
  for(const mutate of [
    v=>v.preview_id='',v=>v.options.model='other',v=>v.options.stream=true,v=>v.local=false,v=>v.provider='deepseek',
    v=>v.model+='x',v=>v.endpoint+='/other',v=>v.items[0].source='openalex',v=>v.items[0].title+=' x',
    v=>v.items[0].label='L5',v=>v.items[1].reference_id+='x',v=>v.items.reverse(),v=>v.items.pop(),
    v=>v.messages.reverse(),v=>v.messages[0].role='developer',v=>v.messages.push({role:'tool'}),v=>v.messages[1].content='{}',
    v=>v.messages[1].content='{"topic":"LOCAL-ONLY",'+v.messages[1].content.slice(1),
    ...[t=>t.topic=' ',t=>t.terms=['LOCAL-ONLY'],t=>t.titles[0].doi='10.5555/other',t=>t.titles.reverse(),t=>t.titles[1].title='other',
      t=>t.titles[0].label='L3'].map(fn=>v=>{const t=JSON.parse(v.messages[1].content);fn(t);v.messages[1].content=JSON.stringify(t)})
  ]) {
    const v=structuredClone(view)
    mutate(v)
    assert.equal(validReadingPreview(v,cap,picks),false,String(mutate))
  }
  const html=previewHTML(view,cap)
  assert.match(html,/type="password".*autocomplete="off"/)
  assert.match(html,/回环服务/)
  assert.doesNotMatch(html,/reference_id|preview_id|snapshot_id|10\.5555|checked/)
})
test('DeepSeek official prompt is not reused for custom or mismatched settings',()=>{
  const {view,picks}=preview()
  const official={...cap,local:false,provider:'deepseek',endpoint:'https://api.deepseek.com/v1/chat/completions',model:'deepseek-flash'}
  Object.assign(view,{local:false,endpoint:official.endpoint,model:official.model,provider:official.provider})
  assert.ok(!validReadingPreview(view,official,picks))
  Object.assign(view.options,{thinking:{type:'disabled'},response_format:{type:'json_object'}})
  assert.ok(validReadingPreview(view,official,picks))
  assert.match(previewHTML(view,official),/题名将离开本机/)
  assert.match(previewHTML(view,official),/DeepSeek 官方密钥/)
  assert.doesNotMatch(previewHTML(view,cap),/DeepSeek 官方密钥/)
  assert.ok(!validReadingPreview(view,{...official,has_key:true},picks))
})
test('accept exactly a permutation and reject any arbitrary text or action',()=>{
  const {view}=preview()
  for(const order of [['L1','L2'],['L2','L1']]) assert.ok(validOrder({order},view.items))
  for(const reply of [null,'L1,L2',{},...[[1,2],[],['L1'],['L1','L1'],['L2','L3'],['L2','L1','L3']].map(order=>({order})),
    {order:['L2','L1'],reason:'Do not display'},{order:['L1','L2'],url:'https://invalid.test/'}])
    assert.ok(!validOrder(reply,view.items))
})
