import test from 'node:test'
import assert from 'node:assert/strict'
import { splitQuestions, questionError, validPreview, validChild, matrixHTML, detailHTML } from '../assets/questions.js'

const typed=['1,2-二甲基，电荷分布','氢键相互作用']
function sample() {
  const p={id:'p1',title:'示例方法',method:'方法',basis:'基组',summary:'用法',rationale:'取舍',cost:'中',
    ready:true,engines:['pyscf'],keywords:['term'],steps:['步骤 1'],tradeoffs:['限制'],warnings:[],blockers:[]}
  const alt={...p,id:'p2',title:'替代',ready:false,engines:[],blockers:['缺少几何']}
  const rows=typed.map((direction,i)=>({
    id:'q'+(i+1),direction,related:['q'+(2-i)],notes:['说明'],public_terms:['term','词'],next_step:'先核对',
    plans:[{...p},{...alt}]
  }))
  return {preview_id:'w'.repeat(32),expires_in:600,warnings:[],systems:[{
    id:'s1',charge:0,multiplicity:1,atom_count:2,periodic:false,fragment_count:0,format:'xyz',role:'primary'
  }],rows}
}

test('question drafts split only on explicit delimiters, never truncate overflow or chemical names',()=>{
  assert.deepEqual(splitQuestions(' 1,2-二甲基，电荷分布；\r\n氢键相互作用？'),typed)
  assert.deepEqual(splitQuestions('a;b?c？d\ne'),['a','b','c','d','e'])
  assert.deepEqual(splitQuestions('H₂O、Li⁺/醚 + A-B：Si(1,1,1) & a.b。'),['H₂O、Li⁺/醚 + A-B：Si(1,1,1) & a.b。'])
  assert.ok(questionError(['a']))
  assert.ok(questionError(['a','b','c','d','e']))
  assert.match(questionError(['a','  ']),/第 2 问/)
  assert.match(questionError(['a b','ab']),/重复/)
  for(const marker of ['\r','\n','\u0000','\u202e','\u200d','\u2028','\ud800']) {
    assert.match(questionError(['a','x'+marker]),/隐藏/)
  }
  assert.ok(questionError(['a','梁'.repeat(1201)]))
  assert.equal(questionError(['a','  '+'𠮷'.repeat(1200)+'  ']),'')
})

test('the preview must match the questions, their order, repeated priorities and readiness',()=>{
  assert.ok(validPreview(sample(),typed))
  assert.ok(!validPreview(sample(),typed.slice().reverse()))
  for(const edit of [
    v=>v.rows.pop(),v=>v.rows[0].id='q4',v=>v.rows[0].plans=[],
    v=>v.rows[1].plans[0].ready=false,v=>v.rows[1].plans[1].ready=true,
    v=>v.rows[0].plans[1].id='p1',v=>v.rows[0].public_terms=[{}],
    v=>v.rows[1].related=['q2'],v=>v.rows[1].related=[],v=>v.rows[1].plans[0].id='p4',
    v=>v.systems=[],v=>v.expires_in=999999,v=>v.preview_id='../other'
  ]) {
    const v=sample()
    edit(v)
    assert.equal(validPreview(v,typed),false,edit.toString())
  }
})

test('readable plan markup escapes titles, blockers, directions, keywords and local status',()=>{
  const v=sample(),row=v.rows[0]
  const raw='</textarea><img src=x onerror=x>'
  row.direction=raw
  row.plans[0].method=raw
  row.plans[1].blockers.push(raw)
  row.public_terms.push(raw)
  const html=matrixHTML(v)+detailHTML(row,0,{pyscf:{available:true}})+detailHTML(row,1)
  assert.ok(!html.includes('<img'))
  assert.match(html,/&lt;img/)
  assert.match(html,/与第 2 问首选相同/)
  assert.match(html,/本机已配置/)
  assert.match(html,/仅规划/)
  assert.match(html,/缺少几何/)
  assert.match(html,/先核对/)
  assert.match(html,/取舍/)
  assert.doesNotMatch(detailHTML(row,0,{pyscf:{available:false}}),/本机已配置/)
})

test('only the selected child and original system inputs are accepted, with fresh structure figures',()=>{
  const row=sample().rows[1],parent={id:'a'.repeat(32),name:'示例',systems:[{
    name:'结构',text:'描述',role:'primary',charge:null,multiplicity:null,format:'description',fragments:[]
  }]}
  function child() {
    return {...structuredClone(parent),id:'b'.repeat(32),solvent:'',plans:structuredClone(row.plans),
      direction:row.direction,selected_plan_id:'p1',files:[{scope:'structure'}],figures:[{scope:'structure'}],results:[],curated:[],
      search_history:[],selected_literature_ids:[],selected_bibliography_ids:[]}
  }
  assert.ok(validChild(child(),parent,row,'p1'))
  const legacy={...parent,systems:[{name:'结构',text:'描述',format:'description'}]}
  assert.ok(validChild({...child(),files:[{scope:'plan'}]},legacy,row,'p1'))
  assert.ok(validChild({...child(),selected_plan_id:null},parent,row,null))
  for(const edit of [
    p=>p.id=parent.id,p=>p.direction=typed[0],p=>p.solvent='水',p=>p.systems[0].charge=1,
    p=>p.systems[0].fragments=[[1]],p=>p.systems[0].text='other',p=>p.plans.reverse(),p=>p.plans[0].basis='another',
    p=>p.selected_plan_id=null,p=>p.results.push({}),p=>p.files.push({scope:'result'}),p=>p.kpoint_runs=[{}],p=>p.grid_runs=[{}],p=>p.figures.push({scope:'result'}),
    p=>p.search_history.push({}),p=>p.selected_bibliography_ids.push('x'),p=>p.selected_literature_ids.push('y')
  ]) {
    const next=child()
    edit(next)
    assert.equal(validChild(next,parent,row,'p1'),false,edit.toString())
  }
})
