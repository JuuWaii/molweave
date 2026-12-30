import test from 'node:test'
import assert from 'node:assert/strict'
import { filePage, validFilePreview } from '../assets/doi-file.js'
import { decodeBibliography } from '../assets/library.js'

const check=(title,fn)=>test('MW_WEB_DOI_FILE · '+title,fn)
const binding={reference_id:'a',format:'auto',source_sha256:'a'.repeat(64),lines:42}
function batch() {
  const doi='10.5555/fixture-100',authors=['甲一','<img src=x>']
  const row={position:9,start_line:28,end_line:42,doi,url:'https://doi.org/'+doi,title:'CO 模型',
    journal:'教学刊',issns:['0378-5955'],date:'2022',volume:'31',issue:'2',pages:'17',
    article_number:'',authors,warnings:[],blocked_reason:'',requires_translation:false,can_apply:true}
  row.checks=[row.title,row.journal,...row.issns,row.date,row.volume,row.issue,row.pages,'',authors.join(' / '),doi]
    .map((candidate,i)=>({label:['题名','刊名','ISSN','出版日期','卷','期','页码','文章号','作者','DOI'][i],original:i===6?'17-25':i===9?'':candidate,candidate,
      status:i===6?'partial':i===9?'missing':'same',note:'请核对原刊'}))
  const skipped=Array.from({length:8},(_,i)=>({position:i+1,start_line:3*i+1,end_line:3*i+3,reason:'<script>缺项'}))
  return {provider:'local',reference_id:'a',source_sha256:binding.source_sha256,format:'ris',
    result_id:'b'.repeat(32),expires_in:600,returned:9,items:[row],skipped,notes:[]}
}

check('解码有界，拒绝空字节、错误 BOM、编码和不完整的字节序列',()=>{
  const gb=Uint8Array.from([214,208,206,196])
  assert.deepEqual(decodeBibliography(gb),{encoding:'gb18030',text:'中文'})
  assert.equal(decodeBibliography(gb,'gb18030').text,'中文')
  assert.throws(()=>decodeBibliography(gb,'utf-8'))
  const be=Uint8Array.from([254,255,78,45])
  assert.equal(decodeBibliography(be,'utf-16').text,'中')
  assert.throws(()=>decodeBibliography(be,'utf-8'))
  assert.throws(()=>decodeBibliography(gb,'utf-16'))
  assert.throws(()=>decodeBibliography(Uint8Array.from([239,187,191,97]),'gb18030'))
  for(const invalid of [[],[0,1],[255,254,65],[254,255,0,0]]) assert.throws(()=>decodeBibliography(Uint8Array.from(invalid)))
  assert.throws(()=>decodeBibliography(new Uint8Array(8_000_001)))
  assert.throws(()=>decodeBibliography(new Uint8Array(2_000_001).fill(65)))
})

check('绑定项目题录、文本、格式、有效期和原位置，十项候选字段须一致',()=>{
  assert.ok(validFilePreview(batch(),binding))
  assert.ok(!validFilePreview(batch(),{...binding,format:'bibtex'}))
  for(const mutate of [
    v=>v.provider='Crossref',v=>v.format=['ris'],v=>v.reference_id='b',v=>v.format='auto',v=>v.result_id='',
    v=>v.source_sha256='f'.repeat(64),v=>v.expires_in=601,v=>v.expires_in=0,
    v=>v.returned=501,v=>v.returned=8,v=>v.skipped.reverse(),v=>v.skipped[0].position=9,
    v=>v.skipped[0].doi='10.5555/x',v=>v.skipped[0].can_apply=true,v=>v.skipped[0].start_line=0,
    (v,r)=>r.checks[8].label='错误', (v,r)=>r.start_line=2,(v,r)=>r.end_line=43,(v,r)=>r.start_line=43,(v,r)=>r.position=1.5,(v,r)=>r.reason='跳过',
    (v,r)=>r.title='Co 模型',(v,r)=>r.authors.reverse(),(v,r)=>r.authors=Array(101).fill('甲'),(v,r)=>r.checks[9].original='非空',
    (v,r)=>r.checks[9].candidate='10.5555/x',(v,r)=>r.checks[8].status='__proto__',
    (v,r)=>r.url='file:///unsafe',(v,r)=>r.requires_translation='true',(v,r)=>r.can_apply=false]){
    const v=batch()
    mutate(v,v.items[0])
    assert.ok(!validFilePreview(v,binding),String(mutate))
  }
})

check('按全部原位置分页，筛选仍保留原序号，拒绝项无按钮，双语另行确认',()=>{
  const v=batch()
  const first=filePage(v,false,0)
  assert.match(first,/1 \/ 2 页/)
  assert.match(first,/第 8 条 · 第 22–24 行/)
  assert.doesNotMatch(first,/<script>|data-doi-position/)
  const filtered=filePage(v,true,0)
  assert.match(filtered,/data-doi-position="9"/)
  assert.match(filtered,/第 28–42 行/)
  assert.match(filtered,/&lt;img/)
  assert.doesNotMatch(filtered,/<img|df-translation| checked|df-next/)
  v.items[0].requires_translation=true
  const last=filePage(v,false,1)
  assert.match(last,/id="df-translation-9"/)
  assert.match(last,/id="finder-reviewed-9"/)
  assert.match(last,/data-act="doiFileTake"[^>]*disabled/)
  Object.assign(v.items[0],{can_apply:false,requires_translation:false,blocked_reason:'不一致'})
  assert.ok(validFilePreview(v,binding))
  assert.equal(filePage(v,true,0),'')
  assert.doesNotMatch(filePage(v,false,1),/doiFileTake|finder-reviewed/)
})
