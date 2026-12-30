import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash,webcrypto} from 'node:crypto'
import {completionEntry,modelPlans,modelRequest,modelResult,validModelPreview,validModelProject} from '../assets/complete-model.js'

globalThis.crypto??=webcrypto
const check=(name,fn)=>test('MW_WEB_COMPLETE_MODEL · '+name,fn)
const target={id:'s1',name:'水 <b> &',format:'description',role:'primary',text:'old',charge:1,multiplicity:2,fragments:[[1,2]]}
const other={...target,id:'s2',format:'xyz',text:'kept',name:'参照'}
const oldPlan={id:'plan',title:'教学 <script>',ready:false,blockers:['缺坐标'],warnings:[]}
const p={id:'1'.repeat(32),direction:'基态 <img>',solvent:'水',systems:[target,other],structures:[other],plans:[oldPlan],
  updated_at:'revision',selected_plan_id:oldPlan.id}
const text='3\r\n<svg/onload=1>\r\nO 0 0 0\r\nH 1 0 0\r\nH 0 1 0\r\n'
const ask=(mode='text',data=text,c='0',m='1')=>modelRequest(p,'s1',mode,'xyz',data,c,m)
const atoms=['O','H','H'].map((element,i)=>({element,x:+(i===1),y:+(i===2),z:0}))
const newSystem={...target,format:'xyz',text,charge:0,multiplicity:1,fragments:[]}
const structure={...newSystem,original:text,formula:'H2O',atoms,bonds:[[1,2],[1,3]],pbc:[false,false,false],periodic:false,cell:[],warnings:[]}
const v={preview_id:'e'.repeat(32),expires_in:600,source:'text',project_name:'新项目',system_id:'s1',format:'xyz',
  previous_plan_id:'plan',structure_sha256:createHash('sha256').update(text).digest('hex'),structure,
  warnings:['<b>核对</b>'],plans:[{...oldPlan,ready:true,blockers:[]}]}
const child={...p,id:'2'.repeat(32),name:v.project_name,systems:[newSystem,other],structures:[structure,other],selected_plan_id:null,
  results:[],selected_bibliography_ids:[],selected_literature_ids:[],search_history:[],plans:v.plans,model_origin:{source_project_id:p.id,system_id:'s1',format:'xyz',source:'text',structure_sha256:v.structure_sha256}}

check('description only, scoped provenance and explicit next step',()=>{
  assert.match(completionEntry(p),/data-act="completeModel"/)
  assert.equal(completionEntry({...p,systems:[other]}),'')
  const info=completionEntry(child)
  assert.match(info,/#11111111/)
  assert.doesNotMatch(info,/data-act="completeModel"|<b>|111111111/)
  assert.equal(completionEntry({...child,model_origin:{...child.model_origin,source_project_id:child.id}}),'')
  assert.match(completionEntry({...child,model_origin:{...child.model_origin,source:'example'}}),/教学示例/)
})
check('only the selected source, state and revision leave the dialog',()=>{
  assert.deepEqual(ask('example',text,'',''),{system_id:'s1',format:'xyz',text:'',source:'example',
    plan_id:'plan',updated_at:'revision',charge:null,multiplicity:null})
  assert.equal(ask('file').text,text)
  assert.equal(ask('file').source,'text')
  assert.equal(modelRequest(p,'s1','text','cif','data_Si','','').charge,null)
  assert.equal(ask('text',text,' -1 ','+2').charge,-1)
  for(const id of ['s2','s3']) assert.throws(()=>modelRequest(p,id,'example','xyz','','',''))
  for(const mode of ['url','__proto__']) assert.throws(()=>ask(mode))
  for(const t of ['   ','\0','水'.repeat(350000)]) assert.throws(()=>ask('text',t))
  for(const m of ['1e2','0','1.1','1000','-2']) assert.throws(()=>ask('file',text,'',m))
  for(const c of ['+','-1000','NaN','0.0']) assert.throws(()=>ask('file',text,c))
})
check('receipt binds original UTF-8, saved selection, geometry and electronic state',async()=>{
  assert.ok(await validModelPreview(v,p,ask('file','\ufeff'+text)))
  assert.ok(await validModelPreview({...v,source:'example'},p,ask('example')))
  for(const patch of [{text:text.trim()},{updated_at:'new'},{source:'example'},{system_id:'s2'},{plan_id:null},
    {charge:null},{multiplicity:2},{format:'cif'}]) assert.equal(await validModelPreview(v,p,{...ask(),...patch}),false)
  for(const patch of [{structure_sha256:'a'.repeat(64)},{preview_id:'bad'},{plans:[v.plans[0],v.plans[0]]},
    {expires_in:601},{expires_in:0},{plans:[{...oldPlan,ready:1}]}]) assert.equal(await validModelPreview({...v,...patch},p,ask()),false)
  for(const patch of [{name:'renamed'},{role:'other'},{fragments:[[1,2]]},{atoms:[{...atoms[0],z:Infinity}]},
    {bonds:[[1,4]]},{pbc:['T',false,false]},{cell:[[1,2,3]]}])
    assert.equal(await validModelPreview({...v,structure:{...structure,...patch}},p,ask()),false)
})
check('escaped diagnostics, original plan lost, planning only and ready',()=>{
  const html=modelResult(v,p)
  assert.doesNotMatch(html,/<script>|<img>|<svg\/onload|<b>核对/)
  assert.match(html,/仅供规划 → 可准备输入/)
  assert.match(html,/不会复制/)
  assert.match(modelPlans({...v,plans:[oldPlan]},p),/缺坐标/)
  assert.match(modelPlans({...v,plans:[]},p),/不在新列表/)
  assert.match(modelPlans(v,{...p,selected_plan_id:null}),/尚未选/)
})
check('child maintains order, unchanged neighbours, empty selection and same receipt',()=>{
  assert.ok(validModelProject(child,p,v))
  for(const patch of [{id:p.id},{selected_plan_id:'plan'},{results:[{}]},{selected_bibliography_ids:['old']},{search_history:[{}]},
    {direction:'new'},{solvent:''},{plans:[]},
    {systems:[other,newSystem]},{systems:[newSystem,{...other,text:'different'}]},{structures:[structure,{...other,name:'new'}]},
    {model_origin:{...child.model_origin,source:'example'}}]) assert.ok(!validModelProject({...child,...patch},p,v))
})
