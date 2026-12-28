import test from 'node:test'
import assert from 'node:assert/strict'
import { mergeRequest, verifyMerge, initialChoices, changeChoices, matchingGroups, exportChoices } from '../assets/merged-library.js'
import { controls, results, review } from '../assets/merged-view.js'

const project=(i,selected_plan_id='hf-sto3g')=>({id:i.toString(16).padStart(32,'0'),selected_plan_id,
  updated_at:'2026-12-21T17:20:00Z',name:'本机私有',direction:'不可发送'})
const q=mergeRequest([project(1),project(2)])
const doi='10.5555/synthetic-mw-merged-only'
const base={title:'氢键与水簇（合成示例）',authors:['示例甲','示例乙'],journal:'虚构物化测试刊',year:'2002',date:'2002-03',
  volume:'7',issue:'3',pages:'',article_number:'003201',issn:'',language:'zh',document_type:'journal-article',doi,author_details:''}
const occurrence=(project,position,kind='一般文库')=>({project,position,kind,sources:['测试导入']})
const origin=(id,fields,...origins)=>({id,record:{...base,...fields},origins})
const group=(id,doi,similar,variants,differences=[])=>({id,doi,similar,similar_count:similar.length,variants,differences})
const preview=()=>({preview_id:'x'.repeat(32),expires_in:600,
  projects:q.projects.map((p,i)=>({...p,index:i+1,count:i?3:2,name:'私有'+i,reason:''})),
  counts:{input:5,groups:3,folded:1,conflicts:1,similar:2},
  groups:[
    group(1,doi,[2],[origin(1,{},occurrence(1,1)),origin(3,{title:'Test ARCHIVE',authors:['Example, Alpha'],date:'2002'},occurrence(2,1,'人工校补'))],['title','authors','date']),
    group(2,'',[1],[origin(2,{doi:''},occurrence(1,2),occurrence(2,2))]),
    group(3,'',[],[origin(4,{doi:'',title:'单独条目'},occurrence(2,3))])
  ]})
const view=()=>{const v=preview();return {v,kept:initialChoices(v.groups),open:new Set(),page:0,filter:{q:''},outside:0}}
test('merge scope uses 2–8 explicit local summaries, excludes names, drafts and unsigned current plans',()=>{
  assert.deepEqual(q.projects[0],{id:project(1).id,plan_id:'hf-sto3g',updated_at:project(1).updated_at})
  assert.equal(mergeRequest([project(1),project(2,null)]).projects[1].plan_id,null)
  assert.equal(mergeRequest(Array.from({length:8},(_,i)=>project(i))).projects.length,8)
  for(const bad of [[project(1)],[project(1,null),project(2)],[project(1),project(1)],Array.from({length:9},(_,i)=>project(i))])
    assert.throws(()=>mergeRequest(bad))
  assert.deepEqual(verifyMerge(q,preview()),preview())
})
test('preview rejects wrong plan/ordering, corrupt totals and aliased or missing origins',()=>{
  for(const change of [
    v=>v.projects.reverse(),v=>v.projects[0].plan_id='other',v=>v.projects[0].updated_at+='0',
    v=>v.counts.input++,v=>v.counts.folded--,v=>v.counts.similar++,v=>v.counts.conflicts++,
    v=>v.groups[0].variants.reverse()[0].id=1,v=>v.groups[0].variants[0].record.doi='',
    v=>v.groups[1].variants[0].origins.pop(),v=>v.groups[1].variants[0].origins[1].position=1,
    v=>v.groups[1].similar=[2],v=>v.groups[1].similar_count=5,v=>v.groups[1].id=true,
    v=>v.groups[0].differences.pop(),v=>v.groups[0].differences.push('private'),v=>v.expires_in=601,v=>v.preview_id=''
  ]) {
    const v=preview();change(v)
    assert.throws(()=>verifyMerge(q,v))
  }
})
test('multi-term filter must hit one version and one origin; similar records remain independent',()=>{
  const {v,kept}=view()
  const find=(q,opts={})=>matchingGroups(v.groups,{q,...opts},kept).map(g=>g.id)
  assert.deepEqual(find(' 示 例甲 2002 氢键 '),[1,2])
  assert.deepEqual(find('archive 氢键'),[])
  assert.deepEqual(find('archive',{project:'1'}),[])
  assert.deepEqual(find('archive',{project:'2',source:'人工校补'}),[1])
  assert.deepEqual(find('10.5555/SYNTHETIC'),[1])
  for(const [status,expected] of Object.entries({all:[1,2,3],similar:[1,2],folded:[2],missing:[2,3],kept:[2,3],excluded:[1],pending:[1],conflicts:[1]}))
    assert.deepEqual(find('',{status}),expected)
})
test('bulk operations never pick or remove a conflict and preserve group order through manual changes',()=>{
  const {v,kept}=view()
  const ids=()=>exportChoices(q,v,kept).variant_ids
  assert.deepEqual(ids(),[2,4])
  changeChoices(kept,v.groups,'invert')
  assert.throws(ids)
  kept.set(1,3)
  changeChoices(kept,v.groups,'all')
  assert.deepEqual(ids(),[3,2,4])
  changeChoices(kept,v.groups.slice(0,2),'none')
  assert.deepEqual(ids(),[3,4])
  kept.set(1,0)
  assert.deepEqual(ids(),[4])
  for(const id of [true,2,5,-1,'1']) {kept.set(1,id);assert.throws(ids)}
})
test('inert local comparison preserves name order, precision, page/number and only the chosen review version',()=>{
  const c=view()
  c.v.projects[0].name='<img src=x>'
  c.v.groups[0].variants[0].record.title='<a onclick=bad>示例</a>'
  const html=controls(c)+results(c,c.v.groups)
  assert.doesNotMatch(html,/<img|<a |href=/)
  assert.match(html,/&lt;img src=x&gt;/)
  assert.match(html,/示例甲<br>示例乙/)
  assert.match(html,/仅年/)
  assert.match(html,/2002-03 · 到月/)
  assert.match(html,/文章号<\/dt><dd>003201/)
  c.kept.set(1,3)
  const result=review(c,c.v.groups)
  assert.match(result,/Test ARCHIVE/)
  assert.doesNotMatch(result,/onclick=bad/)
})
test('empty local libraries and the 2000-record bound keep the DOM paginated',()=>{
  const c=view(),v=c.v
  for(const n of [0,2000]) {
    v.projects.forEach((p,i)=>p.count=i?0:n)
    v.counts={input:n,groups:n,conflicts:0,folded:0,similar:0}
    v.groups=Array.from({length:n},(_,i)=>group(i+1,'',[],[origin(i+1,{doi:'',title:'教学 '+i},occurrence(1,i+1))]))
    verifyMerge(q,v)
    c.kept=initialChoices(v.groups)
    if(!n) {
      assert.match(controls(c),/没有可合并/)
      assert.throws(()=>exportChoices(q,v,c.kept))
    } else {
      assert.equal(results(c,v.groups).match(/data-ml-keep/g).length,10)
      changeChoices(c.kept,v.groups.slice(0,-1),'invert')
      assert.deepEqual(exportChoices(q,v,c.kept).variant_ids,[n])
      v.projects[0].count++
      assert.throws(()=>verifyMerge(q,v))
    }
  }
})
