// Synthetic UI contracts only. The browser scenario uses actual tblite evidence.
import test from 'node:test'
import assert from 'node:assert/strict'
import { digest } from '../assets/precision.js'
import { draftXYZ } from '../assets/scene.js'
import { frequencyReport, modeCounts } from '../assets/vibrations.js'
import { checkStencil, infraredQuery, verifyInfrared } from '../assets/infrared.js'
import { initialMode, groupAt, closePair, nearestGroup, number, plot, plotRange,
  reader, reading, table, summary, modeOptions } from '../assets/infrared-view.js'

const xyz='3\nsynthetic <x-test>\nO -1 0 0\nC 0 0 0\nO 1 0 0\n'
const geometry_sha256=await digest(xyz)
const boot={version:'0.61.0'}
function stencil(step=.005,offset=0) {
  const modes=[[-30,null,3],[60,1,.3],[65,1,.4],[69,2,1]].map(([f,g,d],i)=>({
    index:i+1,frequency_cm1:f+offset,group_index:g,derivative_e_sqrt_u:[d,0,0],
    strength_e2_u:d*d,displacements:[[1,0,0],[-.5,0,0],[0,0,0]]}))
  const groups=[{index:1,mode_indices:[2,3],min_cm1:60+offset,max_cm1:65+offset,frequency_cm1:62.5+offset,
    strength_e2_u:.25,relative:25,low:true},{index:2,mode_indices:[4],min_cm1:69+offset,max_cm1:69+offset,
    frequency_cm1:69+offset,strength_e2_u:1,relative:100,low:true}]
  return {modes,groups,step_angstrom:step,negative_count:1,low_count:4,max_strength_e2_u:1}
}
function fixture() {
  const common={system_id:'s1',plan_id:'xtb-gfn2',method:'GFN2-xTB',basis:'test',charge:0,multiplicity:1,atom_count:3,
    status:'success',electronic_converged:true,timeout:600,force_threshold_eh_bohr:.0005,max_force_eh_bohr:.0004}
  const origin={...common,engine:'xtb-relax',source:'xtb-relax',calculation_plan_id:'xtb-relax',optimizer:'L-BFGS',
    termination:'converged',geometry_converged:true,run_id:'a'.repeat(12),relaxed_sha256:geometry_sha256,
    steps:0,max_steps:80,evaluations:1,max_evaluations:161,initial_energy_eh:-1,final_energy_eh:-1,
    delta_kj_mol:0,initial_max_force_eh_bohr:.0004,history:[{step:0,energy_eh:-1,max_force_eh_bohr:.0004}]}
  const stencils=[stencil(),stencil(.01,1)]
  const modes=stencils[0].modes.map(({index,frequency_cm1})=>({index,frequency_cm1,
    check_frequency_cm1:frequency_cm1+1,delta_cm1:1,uncertain:true}))
  const r={...common,engine:'xtb-frequencies',source:'xtb-frequencies',calculation_plan_id:'xtb-frequencies',
    source_run_id:origin.run_id,geometry_sha256,source_max_force_eh_bohr:.0004,evaluations:37,max_evaluations:37,
    steps_angstrom:[.005,.01],energy_eh:-1,termination:'completed',run_id:'b'.repeat(12),linear:true,rigid_modes:5,
    modes,...modeCounts(modes),masses_amu:[15.999,12.011,15.999],hessian_sha256:'1'.repeat(64),
    input_sha256:'2'.repeat(64),output_sha256:'3'.repeat(64),infrared:true}
  const p={id:'example',updated_at:'example-time',selected_plan_id:r.plan_id,systems:[common],
    structures:[draftXYZ(xyz)],results:[origin,r],files:[],figures:[]}
  const v={...r,version:boot.version,project_id:p.id,updated_at:p.updated_at,source_version:boot.version,
    preview_id:'x'.repeat(32),expires_in:600,elements:['O','C','O'],xyz,source_sha256:'4'.repeat(64),
    tblite_version:'0.8.0',center_dipole_e_bohr:[1,2,3],signal_floor_e2_u:1e-8,base_floor_e2_u:1e-8,
    normalization_blocked:false,derivative_norms_e_sqrt_u:[1,1],step_difference_norm_e_sqrt_u:.1,
    group_tolerance_cm1:5,stencils,warnings:['<script>test</script>']}
  return {p,r,v}
}
test('legacy frequencies keep their viewer and isotope actions, not synthetic infrared',()=>{
  const {r,p}=fixture()
  const html=()=>frequencyReport(p,r,1,()=>'')
  assert.match(html(),/infraredOpen/)
  delete r.infrared
  assert.match(html(),/未提供可核对的总偶极/)
  assert.match(html(),/isotopeOpen/)
  assert.match(html(),/frequencyMode/)
  assert.doesNotMatch(html(),/infraredOpen/)
  assert.throws(()=>infraredQuery(p,r))
  r.infrared=true
  r.status='failed'
  assert.doesNotMatch(html(),/infraredOpen/)
  assert.throws(()=>infraredQuery(p,r))
})
test('project, plan, relaxation, frequency, XYZ and step order must remain bound',async()=>{
  const {r,p,v}=fixture()
  assert.deepEqual(infraredQuery(p,r),{run_id:r.run_id,updated_at:p.updated_at,plan_id:r.plan_id})
  assert.deepEqual((await verifyInfrared(p,r,boot,v)).atoms,p.structures[0].atoms)
  for(const change of [{project_id:'other'},{plan_id:'other'},{updated_at:'changed'},{run_id:r.source_run_id},
    {source_run_id:r.run_id},{tblite_version:'unknown'},{version:'0.60.0'},{source_version:'0.60.0'},
    {preview_id:''},{expires_in:0},{hessian_sha256:'3'.repeat(64)},{input_sha256:r.output_sha256},
    {masses_amu:r.masses_amu.slice(1)},{elements:['C','O','O']},{xyz:xyz.replace('-1','-2')},
    {center_dipole_e_bohr:[1,2,Infinity]},{stencils:v.stencils.slice().reverse()},{normalization_blocked:true}])
    await assert.rejects(verifyInfrared(p,r,boot,{...v,...change}))
  assert.throws(()=>infraredQuery({...p,results:[...p.results,r]},r))
  assert.throws(()=>infraredQuery({...p,selected_plan_id:'other'},r))
  const ui=reader({...v,charge:1})
  assert.doesNotMatch(ui,/<script>|<x-test>/)
  assert.match(ui,/带电体系/)
  assert.match(ui,/只供诊断/)
})
test('positive modes only, 5 cm⁻¹ span from first member, no chaining or drawing arrow magnitudes as S',()=>{
  const {r}=fixture()
  const check=s=>checkStencil(s,r,0,5,1e-8)
  const s=stencil()
  check(s)
  assert.equal(groupAt(s,s.modes[0]),null)
  assert.equal(initialMode(s),4)
  assert.match(reading(s,s.modes[0]),/非正波数/)
  assert.match(reading(s,s.modes[1]),/组和/)
  assert.match(modeOptions(s),/虚频/)
  assert.match(table(s),/勿重复相加/)
  for(const alter of [s=>s.modes[0].group_index=1,s=>s.modes[3].group_index=1,s=>s.groups[0].mode_indices.reverse(),
    s=>s.modes[3].strength_e2_u=-1,s=>s.negative_count=0,s=>s.groups[0].frequency_cm1=60,
    s=>s.modes[1].displacements[0][0]=.1,s=>s.groups[0].relative=100,s=>s.modes[1].derivative_e_sqrt_u[1]=NaN,
    s=>s.groups[0].relative=null,s=>s.groups.pop()]) {
    const bad=stencil()
    alter(bad)
    assert.throws(()=>check(bad))
  }
})
test('suppression includes exact floor, raw numbers and signs survive; no peak for all-imaginary data',()=>{
  const {r,v}=fixture()
  const s=stencil()
  s.max_strength_e2_u=null
  for(const g of s.groups) g.relative=null
  checkStencil(s,r,0,5,1)
  assert.equal(initialMode(s),2)
  const html=plot(s,s.groups[0],plotRange(s,null,1))
  assert.doesNotMatch(html,/ir-stick|height:/)
  assert.match(html,/ir-muted/)
  assert.match(summary(s),/无可归一信号/)
  assert.match(reader({...v,normalization_blocked:true}),/只读原值/)
  assert.match(number(-1e-20),/^-1.*e-20/)
  const empty={...s,groups:[],modes:s.modes.slice(0,1)}
  assert.equal(initialMode(empty),1)
  assert.match(plot(empty,null,plotRange(empty,null,1)),/没有正实波数/)
  assert.equal(nearestGroup(empty,plotRange(empty,null,1),.5),undefined)
})
test('plot uses actual descending positions, group heights and visible-only picking; zoom does not renormalize',()=>{
  const s=stencil(),g=s.groups[0]
  const full=plotRange(s,g,1),zoom=plotRange(s,g,16)
  assert.equal(full.left,100)
  assert.match(plot(s,g,full),/left:37.5%;height:25%/)
  assert.match(plot(s,g,zoom),/left:50%;height:25%/)
  assert.equal(nearestGroup(s,full,.31).index,2)
  assert.equal(nearestGroup(s,full,.375).index,1)
  assert.equal(nearestGroup(s,zoom,0).index,1)
  assert.equal(closePair(s,g,full),undefined)
  assert.equal(closePair(s,g,{left:400,right:0,span:400}).gap,6.5)
})
