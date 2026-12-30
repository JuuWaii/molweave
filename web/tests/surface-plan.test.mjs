import test from 'node:test'
import assert from 'node:assert/strict'
import { surfaceStudy, surfaceCard, methodDetails } from '../assets/surface-plan.js'
import { plansView, compareContent, runView } from '../assets/pages.js'
import { detailHTML } from '../assets/questions.js'

// Synthetic display contract only. No literature or computed values.
function fixture(){
  const study={
    reason:'周期板层 <img src=x>',substrate:'核对终止面',
    references:[{label:'吸附态',detail:'位点 A & B'},{label:'清洁表面',detail:'同一超胞'},{label:'孤立吸附物',detail:'气相参照'}],
    comparison:'负值表示电子能降低',limit:'单点没有热修正',follow_up:['另查振动 </p><script>']
  }
  const p={id:'teaching',name:'CO on Pt(111)',direction:'吸附能',systems:[{id:'s1',name:'表面',format:'description',text:''}],
    structures:[],files:[],results:[],literature:[],warnings:[],selected_plan_id:'cp2k-pbe-d3'}
  p.plans=['cp2k-pbe-d3','cp2k-pbe','pw-pbe'].map((id,i)=>({id,ready:false,engines:[],task:'periodic',
    title:'示例路线 '+i,method:'PBE',basis:'示例基组',direction:'表面吸附与界面能',summary:'比较不同位点',cost:'中',
    rationale:'方法说明',steps:['收敛网格','清洁表面　同一超胞',study.comparison,'负值表示电子能降低，条件需统一。'],
    tradeoffs:['未考虑热修正'],warnings:['缺少晶胞',study.reason,study.substrate,'核查采样'],
    blockers:['缺少晶胞'],system_ids:['s1'],surface_study:{...study}}))
  return p
}
const state=project=>({project,focus:0,boot:{capabilities:{},assistant:{available:false}}})
const row=plans=>({plans,id:'q1',direction:'吸附能',next_step:'检查模型',notes:[]})
const count=(html,re)=>html.match(re)?.length||0

test('MW_WEB_SURFACE_PLAN · opt-in only, no analysis inferred from a title or a plan ID',()=>{
  const p=fixture()
  for(const plan of p.plans)delete plan.surface_study
  for(const html of [plansView(state(p)),compareContent(p),runView(state(p)),detailHTML(row(p.plans),0)])
    assert.doesNotMatch(html,/surface-(check|reason)|三份参照与判断边界/)
  const plan=fixture().plans[0]
  const s=surfaceStudy(plan)
  assert.equal(surfaceStudy({...plan,id:'other',direction:'other'}),s)
  for(const invalid of [{references:s.references.slice(1)},{references:[...s.references,null]},
    {references:[null,...s.references.slice(1)]},{comparison:' '},{limit:null},{follow_up:[42]}])
    assert.equal(surfaceStudy({...plan,surface_study:{...s,...invalid}}),null)
  assert.doesNotMatch(surfaceCard({...s,follow_up:[]}),/另行核对/)
})

test('MW_WEB_SURFACE_PLAN · all three references, escaped text, visible blockers and no stale shared view',()=>{
  const p=fixture(),snapshot=JSON.stringify(p)
  const plan=p.plans[0],main=plansView(state(p)),comparison=compareContent(p)
  assert.match(main,/surface-check" open/)
  assert.equal(count(comparison,/class="surface-check"/g),1)
  assert.equal(count(comparison,/data-act="compareFocus"/g),3)
  const selected=runView(state(p))
  assert.doesNotMatch(selected,/data-act="run"|data-act="files"/)
  assert.match(selected,/仅供规划/)
  for(const view of [main,comparison,selected,detailHTML(row(p.plans),0)]){
    assert.match(view,/周期板层 &lt;img src=x&gt;/)
    assert.doesNotMatch(view,/<script>|<img src=x>/)
    assert.match(view,/另查振动 .*&lt;script&gt;/)
    assert.match(view,/位点 A &amp; B/)
    assert.match(view,/吸附态.*清洁表面.*孤立吸附物/s)
    assert.equal(count(view,/同一超胞/g),1)
    assert.match(view,/缺少晶胞/)
    assert.match(view,/核查采样/)
    assert.match(view,/条件需统一/)
  }
  assert.deepEqual(methodDetails(plan).warnings,['缺少晶胞','核查采样'])
  assert.deepEqual(methodDetails(plan).steps,['收敛网格','负值表示电子能降低，条件需统一。'])
  assert.equal(JSON.stringify(p),snapshot)
  p.plans[1].surface_study.substrate='不同边界'
  assert.equal(count(compareContent(p),/class="surface-check"/g),3)
  assert.match(plansView({...state(p),focus:1}),/不同边界/)
  assert.doesNotMatch(main,/不同边界/)
})
