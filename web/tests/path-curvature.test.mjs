import test from 'node:test'
import assert from 'node:assert/strict'
import neb from './path-neb.cjs'
import peak from './path-curvature.cjs'
import { curvatureEntry, curvatureStage, validCurvaturePlan, validCurvature } from '../assets/path-curvature.js'
import { plan, curvatureView, displacement, progressLine } from '../assets/path-curvature-view.js'
import { previewDeparture } from '../assets/preview-leave.js'

const atoms=Array.from('HOOH',(element,i)=>({index:i+1,element,x:i,y:i%2,z:i*.15}))
const seed={ready:true,atoms:[1,2,3,4],images:5,atoms_count:atoms.length,frames:Array.from({length:5},()=>({atoms,dihedral_deg:50}))}
const parent=neb.fixture(seed),result=peak.fixture(parent),{config}=result
const grant={preview_id:'a'.repeat(32),expires_in:600}
const ready={...grant,runnable:true,reason:'',config}
const valid=r=>validCurvature({...grant,result:r},parent,config)

test('MW_WEB_PATH_CURVATURE · only the single resolved climbing peak of a local job may enter',()=>{
  for(const patch of [{converged:false},{peaks:[2,3]},{peaks:[]},{climb_index:2},{forward_kj_mol:null},{reverse_kj_mol:-1}]) {
    const r={...parent,...patch}
    assert.doesNotMatch(curvatureEntry(r,true),/pn-curvature|pn-reopen/)
    assert.match(curvatureEntry(r,true),/仍可下载/)
    assert.ok(!validCurvaturePlan(ready,r))
  }
  assert.match(curvatureEntry(parent,false),/pn-curvature/)
  assert.doesNotMatch(curvatureEntry(parent,false),/pn-reopen/)
  assert.match(curvatureEntry(parent,true),/pn-reopen/)
  assert.ok(validCurvaturePlan(ready,parent))
  const disabled={...ready,runnable:false,reason:'<script>',expires_in:0,preview_id:null}
  assert.ok(validCurvaturePlan(disabled,parent))
  assert.doesNotMatch(plan(disabled,parent),/pcr-start|<script>/)
  assert.match(plan(ready,parent),/pcr-start[^>]+disabled/)
  for(const change of [{preview_id:null},{expires_in:0},{expires_in:601},{runnable:false}])
    assert.ok(!validCurvaturePlan({...ready,...change},parent))
  for(const change of [{neb_input_sha256:result.input_sha256},{neb_log_sha256:result.log_sha256},
    {peak_index:2},{method:'other'},{threads:3},{engine:''},{charge:1},{force_limit_ev_angstrom:.1},
    {steps_angstrom:[.01,.005]},{displacement_angstrom:.1},{max_evaluations:1},{timeout_s:NaN}])
    assert.ok(!validCurvaturePlan({...ready,config:{...config,...change}},parent))
})

test('MW_WEB_PATH_CURVATURE · reject contradictory source, modes, sign, positions and energy evidence',()=>{
  assert.ok(valid(result))
  const change=patch=>{const r=structuredClone(result);patch(r);return r}
  for(const broken of [
    r=>r.config.peak_index++,r=>r.config.neb_log_sha256=r.log_sha256,r=>r.log_sha256=null,
    r=>r.masses_amu[0]=0,r=>r.atoms[1].z+=.01,r=>r.atoms.reverse(),r=>r.energy_eh+=.02,
    r=>r.neb_energy_eh+=.01,r=>r.true_max_ev_angstrom=.002,r=>r.gradient_eh_bohr[1][2]=Infinity,
    r=>r.modes.pop(),r=>r.modes[0].frequency_cm1=-100,r=>r.modes[0].coarse_cm1=1,
    r=>r.modes[0].vector[0][2]=.3,r=>r.modes[1].coarse_vector.pop(),r=>r.modes[0].overlap=.2,
    r=>r.modes[0].tangent_overlap=.1,r=>r.modes[1].stable=false,r=>r.negative_counts=[2,1],
    r=>r.significant_counts=[0,1],r=>r.sides.reverse(),r=>r.probe_log_sha256=null,r=>r.sides[1].atoms[1].y+=.1,
    r=>r.sides[0].delta_kj_mol*=-1,r=>r.sides[0].outward_slope_eh_angstrom=0,r=>r.sides.pop(),
    r=>r.mode_index=null,r=>r.evaluations--,r=>r.asymmetry=[.001,NaN],r=>r.reasons=['冲突']
  ]) assert.ok(!valid(change(broken)),String(broken))
  const refusal=change(r=>{r.candidate=false;r.verdict='待核';r.reasons=['斜率不符'];r.sides[0].outward_slope_eh_angstrom=.1})
  assert.ok(valid(refusal))
  const weak=peak.weak(result)
  assert.ok(valid(weak))
  assert.ok(!valid({...weak,candidate:true}))
  const html=curvatureView({...weak,reasons:['小虚频 <script>'],limits:['<img src=x>']},seed,200)
  assert.match(html,/小虚频/)
  assert.doesNotMatch(html,/<script>|<img|NaN|undefined|位移求值 SHA-256/)
  assert.match(html,/pcr-save[^>]+disabled/)
})

test('MW_WEB_PATH_CURVATURE · measured sides, peak and illustrative motions have distinct coordinates',()=>{
  const [negative,second]=result.modes
  const before=structuredClone(result)
  assert.equal(displacement(result,negative,0),result.atoms)
  for(const sign of [-1,1]) {
    assert.equal(displacement(result,negative,sign),result.sides.find(s=>s.sign===sign).atoms)
    const view=displacement(result,second,sign)
    assert.equal(view[1].z,result.atoms[1].z+sign*.05)
    assert.deepEqual(view[0],result.atoms[0])
  }
  assert.deepEqual(result,before)
})

test('MW_WEB_PATH_CURVATURE · only IDs and original path controls cross the stage boundary',()=>{
  const id='b'.repeat(32),input={images:5},stage=curvatureStage(input,id,parent,()=>{})
  assert.deepEqual(stage.request,{input,neb_task_id:id})
  const job={status:'running',task_id:'c'.repeat(32),message:'<script>',progress:{phase:'fine',evaluations:4}}
  assert.ok(stage.validJob(job,null,config))
  assert.ok(!stage.validJob(job,id,config))
  assert.doesNotMatch(progressLine(job),/<script>/)
  for(const phase of ['center','fine','coarse','sides','audit'])
    assert.ok(stage.validJob({...job,progress:{phase,evaluations:4}},job.task_id,config))
  for(const progress of [{phase:'neb',evaluations:4},{phase:'audit',evaluations:config.max_evaluations+1}])
    assert.ok(!stage.validJob({...job,progress},job.task_id,config))
  const life=previewDeparture(),body=JSON.stringify({preview_id:grant.preview_id})
  assert.ok(!life.keep(stage.base+'revoke',body))
  life.hide(()=>{
    assert.ok(life.keep(stage.base+'revoke',body))
    for(const name of ['start','cancel','prepare','review','status','download','revoke?x'])
      assert.ok(!life.keep(stage.base+name,body))
    assert.ok(!life.keep(stage.base+'revoke',JSON.stringify(grant)))
    assert.ok(!life.keep(stage.base+'revoke',body,true))
  })
  assert.ok(life.restore(true))
})
