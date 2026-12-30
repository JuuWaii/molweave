// UI-only fixtures. The loopback browser scenario separately rebuilds an archive.
import test from 'node:test'
import assert from 'node:assert/strict'
import { relaxReport } from '../assets/relax.js'
import { frequencyEntry, frequencyReport, modeCounts } from '../assets/vibrations.js'
import { conditions, thermoQuery, matches } from '../assets/xtb-thermo.js'
import { form, report } from '../assets/xtb-thermo-view.js'

function fixture() {
  const common={plan_id:'xtb-gfn2',system_id:'s1',method:'GFN2-xTB',charge:0,multiplicity:1,atom_count:2,
    status:'success',electronic_converged:true,timeout:600,max_force_eh_bohr:0}
  const geometry_sha256='c'.repeat(64)
  const origin={...common,engine:'xtb-relax',source:'xtb-relax',calculation_plan_id:'xtb-relax',optimizer:'L-BFGS',
    termination:'converged',geometry_converged:true,run_id:'a'.repeat(12),relaxed_sha256:geometry_sha256,
    precision:'tight',force_threshold_eh_bohr:.00001,start_source:'structure',accuracy:.0001,
    steps:0,max_steps:200,evaluations:1,max_evaluations:401,initial_energy_eh:-1,final_energy_eh:-1,
    delta_kj_mol:0,initial_max_force_eh_bohr:0,history:[{step:0,energy_eh:-1,max_force_eh_bohr:0}]}
  const modes=[{index:1,frequency_cm1:300,check_frequency_cm1:301,delta_cm1:1,uncertain:false}]
  const source={plan_id:common.plan_id,system_id:common.system_id,run_id:'b'.repeat(12),source_run_id:origin.run_id,
    geometry_sha256,hessian_sha256:'7'.repeat(64),input_sha256:'6'.repeat(64),output_sha256:'5'.repeat(64),
    records_sha256:'4'.repeat(64),electronic_temperature_k:300,method:common.method,source_precision:'tight',medium:'gas',
    recorded_at:'2026-01-01T12:30:00Z',energy_eh:-1}
  const r={...common,...source,engine:'xtb-frequencies',source:'xtb-frequencies',calculation_plan_id:'xtb-frequencies',
    source_precision:'tight',source_force_threshold_eh_bohr:.00001,source_max_force_eh_bohr:0,force_threshold_eh_bohr:.0005,
    evaluations:25,max_evaluations:25,steps_angstrom:[.005,.01],termination:'completed',linear:true,rigid_modes:5,
    modes,...modeCounts(modes),masses_amu:[14,14]}
  const p={updated_at:'test-time',selected_plan_id:r.plan_id,systems:[common],
    structures:[{atoms:[{},{}]}],results:[origin,r],files:[],figures:[]}
  const q={...thermoQuery(p,r),...conditions(r,298.15,101.325,2)}
  const totals={zpe_kj_mol:7,u_kj_mol:12,h_kj_mol:14,g_kj_mol:-22,s_j_mol_k:122}
  const v={ready:true,source:{...source,source_sha256:'d'.repeat(64)},warnings:[],blockers:[],
    conditions:{temperature_k:298.15,pressure_kpa:101.325,pressure_pa:101325,symmetry_number:2},
    atoms:[1,2].map(index=>({index,element:'N',mass_amu:14})),
    linear:true,atom_count:2,mass_amu:28,moments_amu_angstrom2:[0,8,8],rotational_temperatures_k:[3],
    modes:[{...modes[0],issues:[],s_j_mol_k:2,zpe_kj_mol:7}],totals,
    components:['translation','rotation','vibration','electronic'].map(key=>({key,label:key,...totals})),
    preview_id:'x'.repeat(32)}
  return {origin,r,p,q,v}
}

test('MW_WEB_XTB_THERMO | explicit σ, pressure and temperature, original tight source only',()=>{
  const {origin,p,q,r}=fixture()
  assert.deepEqual(Object.keys(q),['plan_id','run_id','updated_at','temperature_k','pressure_kpa','symmetry_number'])
  for(const t of [1,5000]) for(const pressure of [.001,10000])
    assert.equal(conditions({linear:false},t,pressure,120).pressure_kpa,pressure)
  for(const sigma of [null,undefined,NaN,-1,0,.5,3,Infinity,'1']) assert.throws(()=>conditions(r,300,100,sigma),/σ/)
  for(const t of [0,5001,NaN]) assert.throws(()=>conditions(r,t,100,2),/温度/)
  for(const pressure of [0,10001,Infinity]) assert.throws(()=>conditions(r,300,pressure,2),/分压/)
  assert.match(form(r),/1 atm = 101\.325 kPa，1 bar = 100 kPa/)
  assert.doesNotMatch(form(r),/id="xt-sigma"[^>]*value=/)
  const view=()=>frequencyReport(p,r,1,()=>'',true)
  assert.match(view(),/xtbThermoOpen/)
  const failed={...origin,status:'failed',termination:'step_limit',geometry_converged:false}
  const incomplete={...p,results:[failed,r]}
  assert.match(relaxReport(incomplete,failed,0,String,()=>''),/未收敛.*已达步数上限[\s\S]*精细松弛[\s\S]*双步长频率/)
  assert.equal(frequencyEntry(incomplete,failed,0),'')
  assert.doesNotMatch(frequencyReport(incomplete,r,1,()=>'',true),/xtbThermoOpen/)
  origin.precision=r.source_precision='standard'
  origin.force_threshold_eh_bohr=r.source_force_threshold_eh_bohr=.0005
  origin.accuracy=.1
  origin.max_steps=80
  origin.max_evaluations=161
  assert.doesNotMatch(view(),/xtbThermoOpen/)
  assert.match(view(),/isotopeOpen/)
  assert.throws(()=>thermoQuery(p,r),/精细/)
})

test('MW_WEB_XTB_THERMO | mixed sources, steps, stale conditions and malformed reports rejected',()=>{
  const {v,q,r}=fixture()
  assert.ok(matches(v,q,r))
  for(const edit of [a=>a.source.run_id='a'.repeat(12),a=>a.source.plan_id='other',a=>a.atoms[0].mass_amu++,
    a=>a.source.hessian_sha256='1'.repeat(64),a=>a.source.energy_eh+=.1,
    a=>a.source.source_run_id='0',a=>a.source.geometry_sha256='0'.repeat(64),a=>a.conditions.pressure_pa=101,
    a=>a.conditions.temperature_k++,a=>a.conditions.symmetry_number--,a=>a.modes[0].check_frequency_cm1*=-1,
    a=>a.modes[0].index=0,a=>a.modes[0].issues.push('low'),a=>a.totals.g_kj_mol=NaN,
    a=>a.components.pop(),a=>a.preview_id='',a=>a.components[0].s_j_mol_k=null,a=>a.blockers.push('blocked')]) {
    const other=structuredClone(v)
    edit(other)
    assert.equal(matches(other,q,r),false,String(edit))
  }
  const html=report(v)
  assert.match(html,/-22\.000000/)
  assert.match(html,/J\/\(mol·K\)/)
  assert.match(html,/xtbThermoDownload/)
})

test('MW_WEB_XTB_THERMO | either step unsafe, escaped diagnosis only, no permission or total',()=>{
  for(const f of [99.9999,0,-130]) {
    const {v,r,q}=fixture()
    for(const m of [v.modes[0],r.modes[0]]) Object.assign(m,{check_frequency_cm1:f,uncertain:true})
    assert.ok(!matches(v,q,r))
    Object.assign(v,{ready:false,preview_id:null,components:[],totals:null,blockers:['<bad>']})
    Object.assign(v.modes[0],{issues:['<risk>'],s_j_mol_k:null,zpe_kj_mol:null})
    assert.ok(matches(v,q,r))
    const html=report(v)
    assert.match(html,/&lt;risk&gt;/)
    assert.match(html,/仅显示诊断/)
    if(f>0) assert.match(html,/>99\.9999<\/td>/)
    assert.doesNotMatch(html,/xtbThermoDownload|xt-confirm|xt-values|<bad>|<risk>/)
  }
})
