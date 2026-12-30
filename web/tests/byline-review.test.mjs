import test from 'node:test'
import assert from 'node:assert/strict'
import { bylineNote, bylineReview, canMovePage, authorLines } from '../assets/byline-review.js'
import { fieldRequest, bookFields } from '../assets/curation.js'

const issue=(position,reason='name_only')=>({position,reason})
const base={status:'partial',total:7,kept:6,issues:[issue(7)]}
const names=Array.from('甲乙丙丁戊己',k=>'测试'+k)
const fixture=(change={},ref={})=>({authors:names,source:'crossref',metadata_incomplete:true,
  byline_review:{...base,...change},...ref})
const absent=(status)=>fixture({status,total:0,kept:0,issues:[]},{authors:[]})

test('MW_WEB_BYLINE_REVIEW · structured names and source snapshots keep their own diagnostics',()=>{
  const cn=fixture({},{source:'cn_crossref'}),merged={...cn,sources:['openalex','cn_crossref'],source_records:[cn]}
  delete merged.source
  for(const row of [cn,merged,fixture()]){
    assert.deepEqual(bylineReview(row),base)
    assert.match(bylineNote(row),/Crossref 署名记录共 7 条，保留 6 条.*第 7 条仅有 name，可能是团体或单位/)
    assert.ok(!JSON.stringify(fieldRequest(bookFields(row))).includes('byline_review'))
  }
  assert.match(bylineNote(absent('missing')),/未提供署名列表/)
  assert.match(bylineNote(absent('invalid')),/格式无法识别/)
  assert.doesNotMatch(bylineNote(absent('missing')),/0 名|没有作者/)
  for(const row of [undefined,[],[{...cn,authors:[...names].reverse()}],
    [fixture({issues:[issue(4)]},{source:'cn_crossref'})],[fixture()],[{...cn,metadata_incomplete:false}]]){
    assert.equal(bylineNote({...merged,source_records:row}),'')
  }
  const complete={...merged,metadata_incomplete:false,source_records:[cn]}
  assert.equal(bylineNote(complete),'')
  assert.ok(bylineNote(complete.source_records[0]))
  assert.equal(bylineNote({...merged,byline_review:undefined}),'')
})

test('MW_WEB_BYLINE_REVIEW · reject inconsistent, oversized or non-enumerated descriptions',()=>{
  const bad=[
    {total:0},{total:10001},{total:NaN},{total:7.1},{total:'7'},{kept:'6'},{kept:7},
    {issues:[]},{issues:[null]},{issues:[issue('7')]},{issues:[issue(7.1)]},{issues:[issue(-1)]},
    {issues:[issue(8)]},{issues:[issue(0)]},{issues:[issue(7,'<script>')]},
    {issues:[issue(7,'toString')]},{issues:[issue(7,['unsafe'])]},{issues:[{...issue(7),name:'never render'}]},
    {total:8,issues:[issue(7),issue(7)]},{total:8,issues:[issue(8),issue(7)]},
    {status:'missing'},{status:'invalid'},{status:'unexpected'},{status:'partial',extra:'never render'}
  ]
  for(const change of bad) assert.equal(bylineNote(fixture(change)),'')
  for(const extra of [{authors:[]},{source:'openalex'},{source:'import',sources:['crossref']},
    {curation:{kind:'corrected'}},{metadata_incomplete:1}]) assert.equal(bylineNote(fixture({},extra)),'')
  const all=Array(100).fill('模拟')
  assert.equal(bylineNote(fixture({kept:100,total:100,issues:[]},{authors:all})),'')
  assert.match(bylineNote(fixture({kept:100,total:10000,issues:[]},{authors:all})),/仅检查前 100 条，余 9900 条未读取/)
  assert.equal(bylineNote(fixture({kept:99,total:101,issues:[issue(101)]},{authors:all.slice(1)})),'')
  const list=Array.from({length:100},(_,i)=>issue(i+1,['empty','missing_family','name_only','invalid','unsafe','too_long'][i%6]))
  const markup=bylineNote(fixture({total:101,kept:0,issues:list},{authors:[]}))
  assert.equal(markup.match(/第 \d+ 条/g).length,100)
  for(const reason of ['空条目','结构化姓氏','仅有 name','无法识别','不能保留','姓名过长','余 1 条未读取'])assert.ok(markup.includes(reason))
})

test('MW_WEB_BYLINE_REVIEW · ordered nonempty textarea rows, no page or byline guess',()=>{
  const text='  测试𠮷  \n  \n Test, Deux\n测试乙\n测试乙\n'
  const lines=authorLines(text)
  assert.deepEqual(lines.map(r=>text.slice(r.start,r.end).trim()),['测试𠮷','Test, Deux','测试乙','测试乙'])
  const fields=fieldRequest({authors:text,pages:'00012',article_number:'0024'})
  assert.deepEqual(fields.authors,lines.map(r=>r.name))
  assert.equal(fields.pages,'00012')
  assert.equal(fields.article_number,'0024')
  assert.ok(canMovePage('00012',''))
  for(const pages of [3,'','13–14','20-25',' 20','1 2','A18','9'.repeat(129),'1.1','3,4','<b>'])assert.ok(!canMovePage(pages,''))
  for(const number of [null,' ','0024','00012'])assert.ok(!canMovePage('00012',number))
})
