import test from 'node:test'
import assert from 'node:assert/strict'
import { checkedDraft, checkedGuide, guideHTML, journalLines, termEdit, validGuide } from '../assets/search-guide.js'
import { detailHTML, validPreview } from '../assets/questions.js'

const method='PBE0',basis='def2-SVP',planId='pbe0-svp'
function sample(id=planId,m=method,b=basis) {
  return {plan_id:id,guide_id:(id===planId?'a':'d').repeat(64),groups:[
    {kind:'method',terms:[m],label:'方法',reason:'逐项核对原文计算方法。'},
    {kind:'basis',terms:[b],label:'基组',reason:'核对基组。'},
    {kind:'goal',terms:['interaction energy','相互作用能'],label:'目标',reason:'物理量'},
    {kind:'topic',terms:['water dimer','水二聚体'],label:'体系',reason:'核对组成'}
  ],focuses:[
    {id:'method',label:'同方法与基组',terms:[m,b],reason:'查相近的计算设置。'},
    {id:'zh',label:'中文主题词',terms:['水二聚体','相互作用能'],reason:'中文检索。'}
  ],notes:['检索词不代表论文证据。']}
}
const project={id:'x'.repeat(32),updated_at:'2026-12-27T12:00:03Z',selected_plan_id:planId}
const req={plan_id:planId,updated_at:project.updated_at}
const result=()=>({...req,project_id:project.id,guide:sample()})

test('editor suggestions depend on one current project, updated revision and plan',()=>{
  assert.deepEqual(checkedGuide(result(),project,req),sample())
  for(const data of [undefined,{}, {...result(),updated_at:'then'}, {...result(),plan_id:'another'},
    {...result(),project_id:'other'},{...result(),guide:sample('other')}])
    assert.throws(()=>checkedGuide(data,project,req))
  for(const change of [{updated_at:'then'},{selected_plan_id:'other'},{id:'other'}])
    assert.throws(()=>checkedGuide(result(),{...project,...change},req))
  for(const change of [{updated_at:'then'},{plan_id:'other'}])
    assert.throws(()=>checkedGuide(result(),project,{...req,...change}))
})

test('incomplete, ambiguous or unsafe guide vocabularies cannot be offered for transfer',()=>{
  assert.ok(validGuide(sample(),planId))
  for(const change of [g=>g.guide_id='x'.repeat(64),g=>g.plan_id='other',g=>g.groups.reverse().pop(),
    g=>g.groups[1].kind='method',g=>g.groups[0].kind='direction',g=>g.groups[0].reason='',
    g=>g.groups[0].terms=null,g=>g.groups[1].terms=[''],g=>g.notes=[null],
    g=>g.focuses.push(g.focuses[0]),g=>g.focuses[0].id='malformed!',g=>g.focuses[0].reason=null,
    g=>g.focuses[1].terms=[],g=>g.focuses[1].terms=['water dimer','water dimer'],
    g=>g.focuses[0].terms=['From another plan'],g=>g.focuses[0].terms=g.groups.flatMap(r=>r.terms)]) {
    const g=sample()
    change(g)
    assert.equal(validGuide(g,planId),false,change.toString())
  }
  for(const term of ['A\nB','X\u200e','a'.repeat(97),'unwanted.xyz','/tmp/demo','http://invalid','X 3 2 1','<img>','TEST api key'])
    assert.ok(!validGuide(sample(planId,term),planId),term)
  for(const term of ['6-31++G(d,p)','QM/MM','ωB97X-D','D3(BJ)','DZVP-MOLOPT-SR-GTH','GTH-PBE'])
    assert.ok(validGuide(sample(planId,term),planId),term)
})

test('guided project creation checks both question and focus, exact terms and order, and rejects stale or unsolicited drafts',()=>{
  const guide=sample(),row={id:'q2',search_guides:[sample('other'),guide]}
  const choice={guide_id:guide.guide_id,focus_id:'zh'}
  const data={...req,project_id:project.id,...choice,question_id:row.id,terms:guide.focuses[1].terms}
  const words=checkedDraft(data,project,row,choice)
  assert.deepEqual(words,['水二聚体','相互作用能'])
  assert.notEqual(words,data.terms)
  assert.equal(checkedDraft(undefined,project,row),null)
  assert.throws(()=>checkedDraft(data,project,row))
  assert.throws(()=>checkedDraft(undefined,project,row,choice))
  for(const name of ['project_id','plan_id','updated_at','question_id','guide_id','focus_id'])
    assert.throws(()=>checkedDraft({...data,[name]:'wrong'},project,row,choice),name)
  for(const terms of [null,{},['PBE0'],[...data.terms].reverse(),[...data.terms,'more']])
    assert.throws(()=>checkedDraft({...data,terms},project,row,choice))
  for(const edit of [{guide_id:'b'.repeat(64)},{focus_id:'method'}])
    assert.throws(()=>checkedDraft(data,project,row,{...choice,...edit}))
})

test('alternate plans, repeated IDs across questions, empty and planning-only guides stay separate',()=>{
  const a=sample(),b=sample('hf','Hartree-Fock','STO-3G')
  const plan=g=>({id:g.plan_id,title:'名称',method:g.groups[0].terms[0],basis:g.groups[1].terms[0],ready:false,
    engines:[],cost:'低',blockers:['缺输入'],warnings:[],keywords:['WRONG-LEGACY'],tradeoffs:[],steps:[],summary:'摘要',rationale:'取舍'})
  const rows=['氢键','结合能'].map((direction,i)=>({id:'q'+(i+1),direction,plans:[plan(a),plan(b)],
    search_guides:[a,b],public_terms:['WRONG-LEGACY'],related:['q'+(2-i)],notes:[],next_step:'核对输入'}))
  const preview={preview_id:'p'.repeat(32),expires_in:600,systems:[{id:'s1',atom_count:2,fragment_count:0}],rows,warnings:[]}
  const texts=rows.map(r=>r.direction)
  assert.ok(validPreview(preview,texts))
  const html=detailHTML(rows[0],1)
  assert.match(html,/STO-3G/)
  assert.match(html,/仅规划/)
  assert.doesNotMatch(html,/WRONG-LEGACY|def2-SVP|aria-pressed="true"/)
  rows[0].search_guides=[b,a]
  assert.ok(!validPreview(preview,texts))
  rows[0].search_guides=[a]
  assert.ok(!validPreview(preview,texts))
  const empty={...a,groups:[],focuses:[],notes:['请先明确可测目标。']}
  assert.ok(validGuide(empty,planId))
  const none=guideHTML(empty,plan(a))
  assert.match(none,/可测目标/)
  assert.doesNotMatch(none,/data-sg-focus/)
  const untrusted=sample()
  untrusted.groups[0].reason='<img src=x>'
  untrusted.focuses[0].label='</button>'
  untrusted.notes=['<script>']
  const safe=guideHTML(untrusted,plan(a))
  assert.doesNotMatch(safe,/<img|<script>/)
  assert.match(safe,/&lt;img/)
  assert.match(safe,/&lt;\/button&gt;/)
})

test('append keeps custom lines, case and journal names and never truncates to fit 12',()=>{
  const f=sample().focuses[0]
  assert.equal(termEdit('',f).append,null)
  assert.equal(termEdit('  PBE0 \n\n 有机化学 \n',f).append,'  PBE0 \n\n 有机化学 \ndef2-SVP')
  assert.equal(termEdit('pbe0',f).append,'pbe0\nPBE0\ndef2-SVP')
  assert.equal(termEdit('PBE0\ndef2-SVP',f).append,null)
  const before='other\n'.repeat(11)
  const blocked=termEdit(before,f)
  assert.equal(blocked.full,true)
  assert.equal(blocked.append,null)
  assert.equal(blocked.replace,'PBE0\ndef2-SVP')
  assert.equal(termEdit(before+'PBE0',f).append,null)
})

test('replacement preserves only entire catalog journal lines and never hides retained names',()=>{
  const catalog=[{name:'示例化学',english_name:'Sample Chemistry',aliases:['Chem. Demo'],issns:['1234-5679']}]
  const kept=['《示例化学》','Sample CHEMISTRY','Chem. Demo','ISSN: 12345679']
  const text=[...kept,'化学','More Sample Chemistry','water dimer'].join('\n')
  assert.deepEqual(journalLines(text,catalog),kept)
  const f=sample().focuses[0]
  assert.equal(termEdit(text,f,kept).replace,[...kept,...f.terms].join('\n'))
  assert.equal(termEdit(text,f,Array(11).fill('示例化学')).replace,null)
})
