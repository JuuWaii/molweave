import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import test from 'node:test'
import {addSaved,checkZip,updatesView,validUpdatePreview,validUpdateResults} from '../assets/reference-updates.js'

const check=(name,f)=>test('MW_WEB_REFERENCE_UPDATES · '+name,f)
const id='u'.repeat(32),original='10.5555/synthetic-a',notice='10.5555/synthetic-b'
const checked_at='2025-04-01T09:17:02+00:00'
const request=doi=>{
  const url='https://api.crossref.org/works/'+doi
  return {source:'crossref',doi,url,endpoint:url,query:'GET '+url,params:{}}
}

check('append to a draft without dropping saved, duplicate or unavailable positions',()=>{
  const dois=Array.from({length:10},(_,i)=>original+i)
  const selected={dois,total:13,duplicates:1,missing:[2,4]}
  const draft='  doi: '+original.toUpperCase()+'0\nmanual text\n'
  const {value,note}=addSaved(draft,selected)
  assert.equal(value,draft+dois.slice(1).join('\n'))
  assert.match(note,/13 条.*新增 9.*重复 1.*已有 1.*2、4/)
  assert.equal(addSaved(value,selected).value,value)
  assert.equal(addSaved(draft,{total:0,duplicates:0,dois:[],missing:[]}).value,draft)
  for(const wrong of [{duplicates:0},{missing:[4,4]},{missing:[0,1]}, {missing:[11,14]},
    {dois:[...dois.slice(1),dois[1]]},{dois:[...dois.slice(1),'https://invalid.invalid']}])
    assert.throws(()=>addSaved(draft,{...selected,...wrong}))
})

check('compare the precise normalized list to every previewed Crossref URL',()=>{
  const input=['https://doi.org/'+original.toUpperCase(),notice,original],dois=[original,notice]
  const good={preview_id:id,expires_in:600,dois,queries:dois.map(request),warnings:[]}
  assert.ok(validUpdatePreview(good,input))
  for(const change of [v=>v.expires_in=601,v=>v.queries[1].url+='?query=x',v=>v.preview_id='',
    v=>v.queries[0].source='other',v=>v.queries.reverse(),v=>v.dois.pop(),v=>v.queries[0].query+='#a',
    v=>v.queries[0].params={extra:true},v=>v.dois.reverse()&&v.queries.reverse()]) {
    const bad=structuredClone(good)
    change(bad)
    assert.equal(validUpdatePreview(bad,input),false)
  }
  assert.equal(validUpdatePreview(good,[...input,...input,...input]),false)
})

function result() {
  const evidence=[{source:'publisher',date:'2024-02-29'},{source:'retraction-watch',date:'2024-02'}]
  const event={doi:notice,kind:'retraction',label:'撤回',direction:'updated-by',evidence}
  const row={doi:original,checked_at,notes:[],label:'撤稿信号',advice:'暂停引用',status:'retraction',events:[event]}
  return {checked_at,rows:[row,{...row,doi:notice,label:'通知',status:'notice',advice:'查原文',
    events:[{...event,direction:'update-to',doi:original,evidence:[{source:'unknown',date:''}]}]}],warnings:[]}
}

check('one event with two evidence dates, inverse notice, no active content',()=>{
  const r=result()
  const valid=()=>validUpdateResults({result:r,expires_in:600,result_id:id},[original,notice])
  assert.ok(valid())
  const page=updatesView(r)
  assert.equal(page.match(/class="ru-event"/g).length,2)
  assert.match(page,/原文收到通知.*?\n.*通知 DOI.*synthetic-b/)
  assert.match(page,/本条是通知.*?\n.*被更新的原文 DOI.*synthetic-a/)
  assert.match(page,/出版方.*2024-02-29.*到日.*Retraction Watch.*到月/)
  assert.match(page,/来源未明.*日期未提供/)
  r.rows[0].notes=['<img src=x onerror="x">']
  assert.doesNotMatch(updatesView(r),/<img|href=|<a /)
  r.rows[0].notes=['https://invalid.invalid']
  assert.equal(valid(),false)
  r.rows[0]={...r.rows[0],notes:['限流'],checked_at:'',status:'unavailable',events:[]}
  assert.ok(valid())
  assert.match(updatesView(r),/本项未发送/)
})

check('reject mixed replies, wrong directions, external links and fabricated precision',()=>{
  for(const change of [r=>r.checked_at='bad',r=>r.rows.reverse(),r=>r.rows.pop(),(r,x)=>x.checked_at='',
    (r,x)=>x.status='safe',(r,x,e)=>e.direction='notice',(r,x,e)=>e.doi='https://example.invalid',
    (r,x,e)=>e.evidence=[],(r,x,e)=>e.evidence[0].date='2023-02-29',(r,x,e)=>e.evidence[0].source='constructor']) {
    const r=result()
    change(r,r.rows[0],r.rows[0].events[0])
    assert.equal(validUpdateResults({result:r,result_id:id,expires_in:60},[original,notice]),false)
  }
})

check('the saved ZIP must match this byte count, prefix and digest',async()=>{
  const bytes=Buffer.from('PK\x03\x04'+'z'.repeat(30))
  const sha=createHash('sha256').update(bytes).digest('hex')
  const reply=(data=bytes,size=bytes.length,hash=sha)=>new Response(data,{headers:{
    'X-MolWeave-Zip-SHA256':hash,'Content-Length':String(size)}})
  assert.equal((await checkZip(reply())).size,bytes.length)
  for(const bad of [reply(bytes,22),reply(bytes,bytes.length,'0'.repeat(64)),reply(Buffer.alloc(bytes.length)),reply(bytes,2**23)])
    await assert.rejects(checkZip(bad))
})
