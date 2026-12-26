import test from 'node:test'
import assert from 'node:assert/strict'
import { validSnapshot, sourcePanel, reviewPanel, storedOrigin, matchesSource } from '../assets/stored.js'
import { bookFields, editable, curatedCard } from '../assets/curation.js'

const ref={id:'synthetic-001',doi:'10.5555/test-stored'}
function fixture() {
  const original={doi:ref.doi,title:'合成题录甲（非论文）',authors:[],date:'2019-11',volume:'4',issue:'',
    journal:'测试刊名',article_number:'T123',pages:'',issn:'',language:'zh',document_type:'journal-article',
    keywords:['合成'],classifications:[]}
  const complete={...original,title:'Synthetic reference',date:'2019',issue:'3',authors:['示例乙','示例甲'],article_number:'',
    pages:'1–8',language:'unknown',keywords:[]}
  const first={index:1,source:'crossref',searched_at:'2026-01-01T15:00:00+00:00',mode:'doi',fields:structuredClone(original),
    date_precision:'month',differences:[],usable:false,warnings:['作者缺失']}
  const second={index:4,source:'openalex',searched_at:'2026-01-01T15:01:00+00:00',mode:'doi',fields:complete,date_precision:'year',
    differences:['title','authors','date','issue','article_number','pages','language','keywords'],usable:true,warnings:['可能为年占位']}
  return {reference_id:ref.id,doi:ref.doi,original,options:[first,second],warnings:[],snapshot_id:'1'.repeat(32),expires_in:600}
}
test('stored sources use actual source order, show precision, missing values and distinguish view-only',()=>{
  const v=fixture(),[first,second]=v.options
  assert.ok(validSnapshot(v,ref))
  assert.ok(validSnapshot({...v,options:[]},ref))
  const many=Array.from({length:32},(_,i)=>({...first,index:i+1}))
  assert.ok(validSnapshot({...v,options:many},ref))
  assert.equal(sourcePanel(v,null),'')
  assert.match(sourcePanel(v,first),/仅供查看/)
  assert.match(sourcePanel(v,first),/作者缺失/)
  assert.doesNotMatch(sourcePanel(v,first),/storedReview|storedApply/)
  const text=sourcePanel(v,second)
  assert.match(text,/#4 OpenAlex/)
  assert.match(text,/可能为年占位/)
  assert.match(text,/2019-11 <small>精确到月/)
  assert.match(text,/2019 <small>仅年/)
  assert.match(text,/来源缺项/)
  assert.match(text,/示例乙\n示例甲/)
  assert.match(text,/未提供/)
  assert.match(text,/storedReview/)
  assert.doesNotMatch(text,/storedApply|2019-01-01/)
})
test('malformed or stale snapshots, mismatched original, fields and source numbers are refused',()=>{
  for(const edit of [
    v=>v.snapshot_id='',v=>v.snapshot_id=[v.snapshot_id],v=>v.expires_in=601,v=>v.reference_id='other',
    v=>v.original.doi='10.5555/other',v=>v.original.basis='not expected',v=>v.doi='10.5555/other',
    v=>v.options=null,v=>v.options[0]=null,v=>v.warnings=[{}],v=>v.options[0].usable=true,
    ...[0,33,4,'2',1.1].map(i=>v=>v.options[0].index=i),
    ...[o=>o.source='',o=>o.source='import',o=>o.searched_at='',o=>o.mode='none',
      o=>{o.date_precision='day';o.fields.date='2019-02-29'},o=>o.fields.authors=[],o=>o.fields.date='2019-01-01',o=>o.date_precision='day',
      o=>o.fields.language='unset',o=>o.fields.document_type='unknown',o=>o.fields.verified=true,o=>o.fields.title='T\nZ',
      o=>o.fields.authors=['a\nb'],o=>o.fields.keywords='材料',o=>o.fields.doi='10.5555/other',
      o=>o.differences.push('title'),o=>o.differences.shift(),o=>o.differences.push('basis'),o=>o.warnings='notice',
      o=>o.usable='yes',o=>delete o.fields.issn].map(mutate=>v=>mutate(v.options[1]))
  ]) {
    const v=fixture()
    edit(v)
    assert.equal(validSnapshot(v,ref),false,edit.toString())
  }
  for(const flag of ['verified','builtin','method_verified','user_review']) assert.ok(!editable({...ref,[flag]:true}))
})
test('adopt compares against the live draft, keeps names together and never copies the basis into comparison',()=>{
  const v=fixture(),o=v.options[1]
  const draft={...bookFields(v.original),authors:'示例甲\n示例乙',issue:'21',basis:'仅在原编辑中'}
  const view=reviewPanel(draft,o)
  assert.match(view,/将清空/)
  assert.match(view,/已.*依据将清空/)
  assert.doesNotMatch(view,/仅在原编辑中/)
  assert.match(view,/示例甲\n示例乙[\s\S]+示例乙\n示例甲/)
  assert.match(view,/>21</)
  assert.match(view,/storedApply/)
  assert.equal(draft.issue,'21')
  o.fields.title='<img src="external" onerror="test">'
  o.warnings=['<script>']
  assert.doesNotMatch(sourcePanel(v,o)+reviewPanel(draft,o),/<img|<script|<a /)
})
test('confirmed copy checks source, original and the actual changed fields, retaining no ticket',()=>{
  const v=fixture(),item=v.options[1],draft={item,original:v.original,reference:ref.id}
  const {index,source,mode,searched_at,fields}=item
  const stored_source={index,source,mode,searched_at,fields,source_sha256:'e'.repeat(64),changed_fields:['issue']}
  const c={kind:'corrected',reference_id:ref.id,original:v.original,options:[],stored_source}
  const record={...fields,issue:'6',curation:c}
  assert.ok(matchesSource(record,draft))
  assert.ok(!matchesSource(record,null))
  assert.ok(matchesSource({curation:{kind:'manual'}},null))
  for(const alter of [r=>r.issue='3',r=>r.curation.original.title='wrong',r=>r.curation.options=[{}],r=>r.curation.comparison_id='x',
    r=>r.curation.reference_id='wrong',r=>r.curation.stored_source.index=3,r=>r.curation.stored_source.source='crossref',
    r=>r.curation.stored_source.fields.authors.reverse(),r=>r.curation.stored_source.searched_at='',
    r=>r.curation.stored_source.source_sha256='x',r=>r.curation.stored_source.changed_fields=['title']]) {
    const changed=structuredClone(record)
    alter(changed)
    assert.equal(matchesSource(changed,draft),false,alter.toString())
  }
  const markup=curatedCard(record,7)
  assert.match(markup,/#4 OpenAlex/)
  assert.match(markup,/手工调整的字段\s+期/)
  assert.match(markup,/SHA-256/)
  assert.doesNotMatch(markup,/snapshot_id|comparison_id|preview_id|<a /)
  assert.equal(storedOrigin({},()=>''),'')
})
