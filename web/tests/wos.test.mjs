import test from 'node:test'
import assert from 'node:assert/strict'
import { wosHeader, wosSample, isCSL } from '../assets/csl.js'
import { importForm, decodeBibliography } from '../assets/library.js'
import { prepareReview, matches, reviewHTML, reviewRows, indices } from '../assets/import-review.js'

const body={text:wosSample,plan_id:'demo',source:'import',format:'auto',review_items:true}
const lines=wosSample.split('\n')
const row={accepted:true,status:'add',existing:false,duplicate_of:null,metadata_incomplete:false,
  number:'',source:'import',title:'虚构材料',authors:['Liu, Xiao','Müller, Anna'],journal:'虚构刊',
  volume:'3',issue:'2',pages:'',article_number:'010301',doi:'',year:2024,date:'2024',
  document_type:'journal-article',language:'zh',warnings:[],
  issns:['1234-5679','2049-3630'],print_issn:'1234-5679',electronic_issn:'2049-3630'}
const empty={...row,issns:[],print_issn:'',electronic_issn:''}
const skip={...empty,accepted:false,title:'',journal:'',year:null,date:'',authors:[],status:'skip',warnings:['图书']}
const review={...empty,title:'Fictional teaching example of silica',authors:['Jones, L'],document_type:'review',language:'en',
  pages:'22-27',article_number:'',year:2023,date:'2023'}
const items=[row,skip,review].map((entry,i)=>({...entry,index:i+1,
  start_line:lines.flatMap((x,n)=>x.startsWith('PT ')?[n+1]:[])[i],
  end_line:lines.flatMap((x,n)=>x==='ER'?[n+1]:[])[i]}))
const data={plan_id:'demo',format:'wos',source:'import',review_items:true,preview_id:'test',total:3,
  selected_indices:[1,3],skipped:1,accepted:2,added:2,merged:0,exportable:2,warnings:[],items}
const parse=(change={},input=body)=>prepareReview({...data,...change},input,'wos',0)
const variants=(diff,i=0)=>({items:items.map((r,n)=>n===i?{...r,...diff}:r)})

test('WoS guide and inert example use a tagged header, never an extension, DOI or a search expression',()=>{
  const form=importForm(true,true)
  for(const clue of ['value="wos"','savedrecs.txt','Plain Text','Full Record','data-act="wosExample"','Web of Science'])
    assert.ok(form.includes(clue),clue)
  assert.match(wosSample,/教学虚构/)
  assert.doesNotMatch(wosSample,/^DI |https?:/m)
  assert.equal(isCSL('auto',wosSample),false)
  for(const header of ['Clarivate Web of Science','Thomson Reuters Web of Science','ISI Export Format']) {
    const raw='\uFEFF'+wosSample.replace('Clarivate Web of Science',header).replaceAll('\n','\r\n')
    assert.ok(wosHeader(raw))
    assert.ok(wosHeader(decodeBibliography(new TextEncoder().encode(raw)).text))
  }
  for(const text of ['savedrecs.txt','TS=(crystal)','FN\tWeb of Science\nVR 1.0','FN Test\nVR 1.1',
    'TY  - JOUR\nAB  - FN Test\nVR 1.0','[{"title":"FN Test"}]','AU\tTI\tSO']) assert.ok(!wosHeader(text))
})

test('WoS shows publication year, original item and line positions, author order and each ISSN role',()=>{
  const view=parse()
  assert.deepEqual(indices(view),[1,3])
  assert.match(reviewHTML(view),/出版年 PY/)
  const html=reviewRows(view).html
  assert.match(html,/导入 #1 · 第 3–\d+ 行/)
  assert.match(html,/Liu, Xiao、Müller, Anna/)
  assert.match(html,/文章号 010301 · 印刷 ISSN 1234-5679 · 电子 ISSN 2049-3630/)
  assert.match(html,/#2 .*已跳过/)
  assert.match(html,/导入 #3 /)
  assert.doesNotMatch(html,/data-ref-index="2"|FN Clarivate|2024-01-01/)
  for(const query of ['12345679',' 2049-3630 ','MÜLLER','虚构材料'])
    assert.deepEqual(matches({...view,query}).map(x=>x.index),[1])
  assert.deepEqual(matches({...view,mode:'type:review'}).map(x=>x.index),[3])
  assert.deepEqual(matches({...view,mode:'skipped'}).map(x=>x.index),[2])
  assert.doesNotMatch(reviewRows(parse(variants({authors:['<svg onload=alert(1)>'],title:'<script>'}))).html,/<script|<svg onload/)
  assert.doesNotMatch(reviewRows(parse(variants({issns:['1234-5679'],electronic_issn:''}))).html,/电子 ISSN/)
})

test('WoS review rejects a mismatched source, item span, ISSN list or year precision before authorization',()=>{
  for(const change of [{source:'cnki'},{format:'ris'},{selected_indices:[1,2]},
    variants({start_line:4}),variants({end_line:items[0].end_line+1}),variants({number:'4'}),
    variants({source:'wanfang'}),variants({document_type:'conference'}),variants({date:'2024-01-01'}),
    variants({issns:undefined}),variants({print_issn:null}),variants({issns:[...row.issns].reverse()}),
    variants({electronic_issn:'2049-3631',issns:['1234-5679','2049-3631']}),
    variants({start_line:3},2),variants({print_issn:'1234-5679',issns:['1234-5679']},1)]) {
    assert.throws(()=>parse(change),/不符/)
  }
  assert.throws(()=>parse({},{...body,source:'vip'}),/不符/)
  assert.throws(()=>parse({},{...body,text:body.text.replace('PT J','PT B')}),/不符/)
  assert.throws(()=>parse({},{...body,text:body.text.replace('\nEF','\nPT J\nER\nEF')}),/不符/)
  const windows=body.text.replaceAll('\n','\r\n')
  const skipped=parse({},{...body,text:windows}).rows[1]
  assert.match(windows.slice(skipped.start,skipped.end),/^PT B\r\nDT Book[\s\S]+ER\r?$/)
  assert.ok(!('raw' in skipped))
  assert.deepEqual(indices(parse({},{...body,format:'wos',source:'auto'})),[1,3])
})
