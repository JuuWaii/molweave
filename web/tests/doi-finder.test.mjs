import test from 'node:test'
import assert from 'node:assert/strict'
import { finderDefaults, finderQuery, validFinderPreview, validFinderResults, validFinderChoice, finderResults } from '../assets/doi-finder.js'
import { canFindDoi } from '../assets/curation.js'
import { ordinaryRecords, libraryIds } from '../assets/library.js'
import { returnLinks } from '../assets/search-returns.js'

const check=(name,fn)=>test('MW_WEB_DOI_FINDER · '+name,fn)
const original={id:'a',plan_id:'p',title:'示范 CO 与 Co',date:'2023-05',volume:'12',issns:['0567-7351'],
  pages:'00109–00116',authors:['示例甲'],doi:'',bibliography_exportable:true}
const defaults=finderDefaults(original)
const body={reference_id:'a',query:finderQuery('index',defaults)}
const preview={reference_id:'a',provider:'Crossref',endpoint:'https://api.crossref.org/works',
  params:{rows:'5','query.bibliographic':'2023 12 00109',filter:'issn:0567-7351',
    select:'DOI,type,title,container-title,ISSN,issued,volume,issue,page,article-number,update-to,updated-by'},
  expires_in:600,preview_id:'a'.repeat(32)}
function results() {
  const v=structuredClone(preview)
  delete v.preview_id
  const doi='10.5555/fixture-97(a)+b'
  return {...v,result_id:'b'.repeat(32),returned:2,notes:[],skipped:[{position:1,reason:'缺刊号'}],
    items:[{position:2,doi,url:'https://doi.org/10.5555/fixture-97%28a%29%2Bb',title:'<img src=x>',journal:'测试',
      issns:['0567-7351'],date:'2023',volume:'12',issue:'',pages:'00109',article_number:'',can_apply:true,
      blocked_reason:'',warnings:['仅有首页'],checks:['<img src=x>','测试','0567-7351','2023','12','','00109',''].map((candidate,i)=>({
        label:['题名','刊名','ISSN','出版日期','卷','期','页码','文章号'][i],original:i===6?'00109–00116':'',candidate,
        status:i===6?'partial':'missing',note:i===6?'仅有首页':''
      }))}]}
}

check('每路只选择公开字段，保留大小写、前导零和原页码',()=>{
  for(const field of ['updated-by','update-to']) {
    const v=structuredClone(preview)
    v.params.select=v.params.select.replace(','+field,'')
    assert.equal(validFinderPreview(v,body),false)
  }
  assert.deepEqual(defaults,{title:'示范 CO 与 Co',year:'2023',volume:'12',issn:'0567-7351',locator:'00109'})
  assert.equal(original.pages,'00109–00116')
  assert.equal(finderDefaults({...original,pages:'S012-S034'}).locator,'S012')
  assert.equal(finderDefaults({...original,article_number:'e123'}).locator,'e123')
  assert.deepEqual(finderQuery('title',{...defaults,title:'  Co   on CO  ',basis:'本机标签'}),{mode:'title',title:'Co on CO'})
  assert.deepEqual(finderQuery('index',{...defaults,issn:'05677351',basis:'本机标签'}),
    {mode:'index',issn:'0567-7351',year:'2023',volume:'12',locator:'00109'})
  for(const m of [{issn:''},{issn:'0567-7350'},{year:'2025-01'},{volume:'2/3'},{locator:'12-31'},{locator:'4'.repeat(33)}])
    assert.throws(()=>finderQuery('index',{...defaults,...m}))
  assert.throws(()=>finderQuery('title',{title:' '}))
})

check('核对回显的唯一来源、参数、目标和两种不同许可',()=>{
  assert.ok(validFinderPreview(preview,body))
  const title={reference_id:'a',query:finderQuery('title',defaults)}
  const simple=structuredClone(preview)
  delete simple.params.filter
  simple.params['query.bibliographic']=original.title
  assert.ok(validFinderPreview(simple,title))
  assert.ok(!validFinderPreview(simple,body))
  assert.ok(!validFinderPreview(preview,title))
  for(const mutate of [v=>v.provider='OpenAlex',v=>v.endpoint+='?extra',v=>v.params.author='x',
    v=>v.params['query.bibliographic']='2023 12 109',v=>v.params.rows=8,v=>v.reference_id='b',
    v=>delete v.params.filter,v=>v.params.select+=',abstract',v=>v.preview_id='',v=>v.expires_in=0]) {
    const v=structuredClone(preview)
    mutate(v)
    assert.ok(!validFinderPreview(v,body))
  }
})

check('位置完整，刊号真实，拒收换链、错条与跨条带入',()=>{
  const v=results()
  assert.ok(validFinderResults(v,body))
  const html=finderResults(v)
  assert.doesNotMatch(html,/<img| checked|^<script/)
  assert.match(html,/&lt;img/)
  assert.match(html,/noopener noreferrer/)
  assert.match(html,/data-doi-position="2"/)
  assert.match(html,/00109–00116/)
  assert.match(html,/data-act="doiTake"[^>]*disabled/)
  for(const mutate of [v=>v.returned=3,v=>v.skipped[0].position=2,v=>v.result_id='',v=>v.items[0].issns=[],
    v=>v.items[0].issns=['1000-3290'],v=>v.items[0].url='https://example.invalid/',v=>v.items[0].url+='?foo',
    v=>v.items[0].checks[0].status='verified',v=>v.items[0].checks.pop(),
    v=>v.items[0].checks[6].candidate='88',v=>v.items[0].title='不同题名',v=>v.items[0].position=0,
    v=>v.items[0].blocked_reason='重复',
    v=>v.items[0].doi='10.5555/../x',v=>v.items[0].can_apply='yes']) {
    const bad=results()
    mutate(bad)
    assert.ok(!validFinderResults(bad,body))
  }
  const apply={...body,doi:v.items[0].doi,position:2,result_id:v.result_id,reviewed:true}
  const ack={position:2,doi:apply.doi,reference_id:'a'}
  assert.ok(validFinderChoice(ack,apply))
  for(const m of [{doi:'10.5555/other'},{reference_id:'b'},{position:1}]) assert.ok(!validFinderChoice({...ack,...m},apply))
  Object.assign(v.items[0],{can_apply:false,blocked_reason:'本项目已有该 DOI'})
  assert.doesNotMatch(finderResults(v),/doiTake/)
})

check('原候选、无 DOI 校补、补 DOI 副本逐级投影，旧命中不获得 DOI 身份',()=>{
  const prior={...original,id:'bib-b',curation:{kind:'corrected',reference_id:'a'}}
  const final={...original,id:'bib-c',curation:{kind:'corrected',reference_id:'bib-b'},doi:'10.5555/example'}
  const p={selected_plan_id:'p',literature:[original],curated:[prior,final]}
  assert.ok(canFindDoi(original)&&canFindDoi(prior))
  for(const kind of ['manual','reused']) assert.ok(canFindDoi({...prior,curation:{kind}}))
  for(const r of [final,{...original,verified:true},{...prior,builtin:true},{...original,document_type:'thesis'}])
    assert.ok(!canFindDoi(r))
  assert.deepEqual(ordinaryRecords(p),[final])
  assert.deepEqual(libraryIds(p,{ids:new Set(['a','bib-b','bib-c'])}),['bib-c'])
  const row={reference_id:'a',bibliography_id:'bib-c',curated:true,doi:'',exportable:true}
  assert.deepEqual(returnLinks(p)(row),{ref:original,book:final})
  assert.throws(()=>returnLinks(p)({...row,doi:final.doi}))
  assert.throws(()=>returnLinks({...p,curated:[final]})(row))
  assert.deepEqual(ordinaryRecords({...p,curated:[prior]}),[prior])
})
