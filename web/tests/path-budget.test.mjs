import test from 'node:test'
import assert from 'node:assert/strict'
import neb from './path-neb.cjs'
import peak from './path-curvature.cjs'
import { validBudget, sameBudget, pathBudget, canPrepare } from '../assets/path-budget.js'
import { validEnds } from '../assets/path-seed.js'
import { review } from '../assets/path-seed-view.js'
import { validPlan } from '../assets/path-neb.js'
import { curvatureStage } from '../assets/path-curvature.js'
import { curvatureView } from '../assets/path-curvature-view.js'

// Artificial budget: the server can deny 9 images even below the atom limit.
const budget={atoms_count:14,spatial_orbitals:26,threads:1,allowed_images:[5,7],
  engine_available:true,reason:'',log_limit_bytes:16*1048576,
  curvature:{max_evaluations:171,log_bytes:104857,timeout_s:300},
  options:[5,7,9].map((images,i)=>({images,allowed:i<2,reason:i<2?'':'超限 <script>',
    max_steps:420,max_evaluations:2+421*(images-2),timeout_s:600,log_bytes:1048576*images+1}))}
const atoms=Array.from('CCCCHHHHHHHHHH',(element,i)=>({index:i+1,element,x:i,y:i%2,z:0}))
const axes=[{atoms:[1,2,3,4],axis:[2,3],moving:[3,4]}]
const suggestion={atoms:[1,2,3,4],direction:'positive',images:7,method:'arc'}
const seed={...suggestion,kind:'butane',budget,atoms_count:14,ready:true,formula:'C4H10',electrons:34,
  a:{atoms,geometry_sha256:'a'.repeat(64)},b:{atoms,geometry_sha256:'b'.repeat(64)},source_digest:'f'.repeat(64),
  axes,suggestion,turn_deg:120,alignment:{raw_rmsd:2,aligned_rmsd:1,determinant:1},
  warnings:[],limits:[],bonds:[],blockers:[],
  frames:Array.from({length:7},(_,i)=>({atoms,index:i+1,dihedral_deg:i*20,risks:[],warnings:[]}))}
const parent=neb.fixture(seed)
const grant={runnable:true,reason:'',preview_id:'a'.repeat(32),expires_in:600}
const plan={...grant,config:parent.config,budget}
const changed=fn=>{const b=structuredClone(budget);fn(b);return b}

test('MW_WEB_PATH_BUDGET · an identified demo needs a valid suggestion and complete budget',()=>{
  const source={kind:'butane'}
  assert.ok(validEnds(seed,source))
  for(const patch of [{budget:undefined},{suggestion:null},{kind:'example'},
    {suggestion:{...suggestion,direction:'sideways'}},{suggestion:{...suggestion,atoms:[1,2,2,3]}},
    {suggestion:{...suggestion,images:8}}]) assert.ok(!validEnds({...seed,...patch},source))
  assert.ok(!validEnds({...seed,kind:'xyz'},{kind:'xyz'}))
  for(const bad of [
    b=>b.atoms_count++,b=>b.spatial_orbitals=0,b=>b.threads++,b=>b.engine_available='yes',
    b=>b.options.reverse(),b=>b.options.pop(),b=>b.allowed_images.push(9),b=>b.options[2].reason='',
    b=>b.options[1].log_bytes=1+b.log_limit_bytes,b=>b.curvature.max_evaluations=Infinity,
    b=>b.options[0].timeout_s=-1,b=>b.options[1].max_steps=.5
  ]) assert.ok(!validBudget(changed(bad),seed.atoms_count))
})

test('MW_WEB_PATH_BUDGET · the selected size, geometry and engine have distinct decisions',()=>{
  assert.match(review(seed),/ps-neb-open/)
  assert.match(pathBudget(seed),/7\.01 MiB/)
  const nine={...seed,images:9}
  const edit=pathBudget(nine,{images:9,method:'linear',confirmed:false})
  assert.match(edit,/直线 · 9 帧 · 超出本机预算/)
  assert.match(edit,/改用 7 帧/)
  assert.match(edit,/还需核对原子对应和电子态/)
  assert.doesNotMatch(edit,/<script>/)
  assert.match(review(nine),/ps-download/)
  assert.doesNotMatch(review(nine),/ps-neb-open|ps-fewer/)
  for(const row of [{ready:false},{budget:changed(b=>b.reason='路径退化')}])
    assert.ok(!canPrepare({...seed,...row}))
  const off=changed(b=>{b.engine_available=false;b.reason='缺引擎'})
  assert.ok(sameBudget(budget,off))
  assert.match(review({...seed,budget:off}),/查看本机条件/)
  assert.ok(!validPlan({...plan,budget:off},seed))
  assert.ok(validPlan({...plan,budget:off,runnable:false,preview_id:null,expires_in:0,reason:'缺引擎'},seed))
})

test('MW_WEB_PATH_BUDGET · recomputed limits must agree through both separate authorizations',()=>{
  assert.ok(validPlan(plan,seed))
  for(const change of [b=>b.options[1].max_evaluations++,b=>b.curvature.log_bytes++,b=>b.spatial_orbitals++,
    b=>b.log_limit_bytes++,b=>b.options[0].max_steps++,b=>b.curvature.timeout_s++])
    assert.ok(!validPlan({...plan,budget:changed(change)},seed))
  assert.ok(!validPlan({...plan,budget:undefined},seed))
  for(const k of ['timeout_s','max_steps','max_evaluations'])
    assert.ok(!validPlan({...plan,config:{...plan.config,[k]:plan.config[k]+1}},seed))
  const result=peak.fixture(parent)
  const stage=curvatureStage({images:7},'x'.repeat(32),parent,()=>{})
  const next={...grant,config:result.config}
  assert.ok(stage.validPlan(next,seed))
  assert.ok(!stage.validPlan({...next,config:{...next.config,timeout_s:301}},seed))
  assert.match(stage.plan(next,seed),/0\.1 MiB/)
  assert.ok(!('budget' in stage.request))
  const reasons=['负模方向待核','模式 6','模式 9','模式 11 <script>']
  const report=curvatureView({...result,candidate:false,reasons},seed)
  assert.match(report,/负模方向待核[\s\S]*另有 3 条限制[\s\S]*模式 11 &lt;script&gt;/)
  assert.doesNotMatch(report,/<script>/)
})
