import test from 'node:test'
import assert from 'node:assert/strict'
import { isCSL } from '../assets/csl.js'
import { importForm } from '../assets/library.js'
import {
  journal, journalText, prepareJournal, selectedDOIs, journalContext
} from '../assets/journal.js'

import { reviewRows, reviewHTML } from '../assets/import-review.js'

// GB line and DOI checks run independently of the surrounding import choices.
const review=(data,v)=>({data,mode:v.mode,page:v.page,query:'',gb:v,picks:new Set(),
  rows:v.rows.map((r,i)=>({...r,index:i+1,source:'import',status:r.accepted?'add':'skip'}))})
const journalRows=v=>reviewRows(review({format:journal},v))
const journalHTML=(data,v)=>reviewHTML(review(data,v))

const plan='test-plan'
const entry={
  number:'2',start_line:2,end_line:3,accepted:true,warnings:[],authors:['示例甲'],
  title:'假想 H₂O 构型？',journal:'示例学刊',year:1998,doi:'10.5555/mw-test',volume:'3',
  issue:'4',pages:'22-26',article_number:'',metadata_incomplete:false
}
const missing={...entry,number:'',start_line:5,end_line:5,metadata_incomplete:true,
  doi:'',authors:[],warnings:['原文作者省略','无 DOI']}
const skipped={number:'55',start_line:6,end_line:6,accepted:false,warnings:['未接收<img src="bad">'],
  authors:[],title:'',journal:'',year:null,doi:'',volume:'',issue:'',pages:'',article_number:'',metadata_incomplete:false}
const text='\n［２］ 示例甲．假想 H₂O 构型？［Ｊ／ＯＬ］．\n示例学刊，1998，3（4）：22-26． https://doi.org/10.5555/MW-TEST.\n\n作者待补[J]. 模拟刊, 1998.\n[55] <a href="x">[M]'
function payload(items=[entry,missing,skipped]) {
  const ok=items.filter(x=>x.accepted)
  return {format:journal,source:'import',plan_id:plan,preview_id:'test-only',items,total:items.length,
    accepted:ok.length,skipped:items.length-ok.length,exportable:ok.filter(x=>!x.metadata_incomplete).length,
    added:ok.length,warnings:[]}
}

test('journal preview recognizes numeric labels and full-width markers without reclassifying legacy exports or arrays',()=>{
  for(const sample of [text,'[3] 示例甲. 跨行\n条目[J].','【６】无题[M]','  [ 003 ] Example A. A.B.? [J].',
    '示例甲. 练习 [Fe] ［Ｊ／ＯＬ］．示例刊, 1997.', 'EXAMPLE A. H₂O?. [j]','示例乙. 书[M]']) {
    assert.ok(journalText(sample),sample)
    assert.ok(!isCSL('auto',sample))
    assert.ok(isCSL('csl-json',sample))
  }
  for(const bad of ['[3]','[3, "a[J]"]','[{"title":"a [J]"','["a[J]"]','{ "title":"a[J]" }','[3] \n{"x":1}',
    '[3] {"title":"ABC"}','[3] ["example"]','[broken [J]','[3], [J]']) {
    assert.ok(!journalText(bad),bad)
    assert.ok(isCSL('auto',bad)&&isCSL(journal,bad))
  }
  for(const sample of ['TY  - JOUR\nTI  - [J]','%0 Journal Article [J]', '{Reference Type}: [J]','RT Journal [J]',
    '@article{a, title={[J]}}','示例甲. 含 [Fe] 和 [Li]','题名：[J]','']) {
    assert.ok(!journalText(sample)&&!isCSL('auto',sample),sample)
  }
  const form=importForm(true,true)
  assert.match(form,/value="gb-journal".*常见 GB\/T 7714/)
  assert.match(form,/data-act="journalExample"/)
  assert.match(form,/data-act="cslExample"/)
  assert.doesNotMatch(importForm(),/data-act="journalExample"/)
})

test('line offsets include wrapped citations, missing fields are distinct, all raw text stays inert',()=>{
  const data=payload(),view=prepareJournal(data,plan,text),a=view.rows[0]
  assert.equal(a.key,entry.doi)
  assert.equal(text.slice(a.start,a.end),text.split('\n').slice(1,3).join('\n'))
  assert.equal(view.rows[2].raw,'[55] <a href="x">[M]')
  assert.equal(view.unique.size,1)
  assert.deepEqual(selectedDOIs(view),[])
  const html=journalRows(view).html
  assert.match(html,/\[2\] · 第 2–3 行/)
  assert.match(html,/第 5 行/)
  assert.match(html,/作者待补，暂不可导出/)
  assert.match(html,/H₂O/)
  assert.match(html,/&lt;a/)
  assert.doesNotMatch(html,/<a |<img| checked/)
  assert.match(journalHTML(data,view),/核对 DOI/)
  for(const key of ['missing','skipped','doi','chosen']) {
    view.mode=key
    assert.equal(journalRows(view).total,key==='chosen'?0:1)
  }
  const skip=payload([skipped])
  const panel=journalHTML(skip,prepareJournal(skip,plan,text))
  assert.match(panel,/没有可合并/)
  assert.doesNotMatch(panel,/journalTransfer/)
  assert.doesNotMatch(journalContext([{...a,raw:'</pre><img src="bad">'}]),/<img/)
})

test('server receipt must correspond to the exact plan, counts, numbering, line ranges and row type',()=>{
  for(const diff of [{plan_id:'other'},{source:'cnki'},{format:'csl-json'},{preview_id:''},{total:4},{added:3},
    {accepted:1},{exportable:0},{skipped:-1},{warnings:[null]},{items:[]},{items:[entry,entry,skipped]}]) {
    assert.throws(()=>prepareJournal({...payload(),...diff},plan,text))
  }
  for(const row of [{start_line:1.3},{start_line:4},{end_line:1},{end_line:9},{number:'3'},{number:''},{number:'<img>'},
    {year:'1998'},{authors:[{}]},{authors:[]},{title:''},{accepted:1},{doi:undefined},{warnings:[null]}]) {
    assert.throws(()=>prepareJournal(payload([{...entry,...row},missing,skipped]),plan,text))
  }
  for(const row of [{doi:'10.5555/untrusted'},{title:'leak'},{warnings:[]}]) {
    assert.throws(()=>prepareJournal(payload([{...skipped,...row}]),plan,text))
  }
})

test('500 entries remain paginated and duplicate DOI choices are linked, limited to 8, and never automatic',()=>{
  const rows=Array.from({length:500},(_,i)=>({...entry,start_line:i+1,end_line:i+1,
    number:String(2*i+1),doi:'10.5555/mw-'+Math.floor(i/2)}))
  const raw=rows.map(x=>'['+x.number+'] Example. Demo[J]. Synthetic, 1998. DOI:'+x.doi).join('\n')
  const view=prepareJournal(payload(rows),plan,raw)
  assert.equal(view.unique.size,250)
  assert.equal(view.rows[1].first,view.rows[0])
  assert.equal(view.ids.size,0)
  const page=journalRows(view)
  assert.equal(page.pages,84)
  assert.equal(page.html.split('<li>').length-1,6)
  view.page=100
  assert.equal(journalRows(view).page,83)
  assert.match(journalRows(view).html,/\[999\]/)
  view.mode='chosen'
  const chosen=Array.from(view.unique.keys()).slice(5,13).reverse()
  view.ids=new Set(chosen)
  assert.equal(journalRows(view).total,16)
  assert.deepEqual(selectedDOIs(view).map(x=>x.key),chosen)
  view.ids.add(rows[0].doi)
  assert.deepEqual(selectedDOIs(view),[])
  view.ids=new Set([rows[0].doi,'10.5555/not-in-input'])
  assert.deepEqual(selectedDOIs(view),[])
  assert.throws(()=>prepareJournal(payload([...rows,entry]),plan,raw))
})

test('an unsafe or unconfirmed DOI is never eligible for transfer and a long excerpt is explicit',()=>{
  for(const doi of ['10.5555/not-in-input','10.5555/unsafe?parameter=1','10.5555/mw','10.5555/mw-test.2']) {
    const v=prepareJournal(payload([{...entry,doi}]),plan,text)
    assert.equal(v.unique.size,0)
    assert.match(journalRows(v).html,/不能直接带入/)
  }
  const raw=text.replace('示例甲','甲'.repeat(2000))
  const v=prepareJournal(payload(),plan,raw)
  assert.match(v.rows[0].raw,/显示前 1,600/)
  assert.ok(raw.slice(v.rows[0].start,v.rows[0].end).endsWith('MW-TEST.'))
})

test('only literal identifiers and recognized resolver encodings can become DOI choices',()=>{
  const doi='10.5555/mw(test)',items=payload([{...entry,start_line:1,end_line:2,doi}])
  const preview=value=>prepareJournal(items,plan,'[2] 甲. 演示[J]. 示例刊, 1997.\n'+value).rows[0].key
  for(const value of ['DOI：10.5555/MW(TEST)。','https://doi.org/10.5555/mw%28test%29.',
    'DOI: https://dx.doi.org/10.5555%2Fmw%28test%29','10.5555/mw(test)']) assert.equal(preview(value),doi)
  for(const value of ['https://elsewhere.invalid/?file='+doi,'prefix'+doi,'10.5555/mw%28test%29',
    doi+'#comment',doi+'..',doi+'/extra']) assert.equal(preview(value),'')
})
