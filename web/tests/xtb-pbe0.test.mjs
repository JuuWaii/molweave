// Hand-constructed display contracts. The browser scenario uses full server replays.
import test from 'node:test'
import assert from 'node:assert/strict'
import {validHistory,validJob,validPlan,validResult} from '../assets/xtb-pbe0.js'
import {history,plan,result,setup} from '../assets/xtb-pbe0-view.js'

const pid='1'.repeat(32),basis='def2-SVP',batch_id='3'.repeat(12),recorded_at='2026-12-01T14:02:00Z'
const left={plan_id:'xtb-gfn2',run_id:'a'.repeat(12),updated_at:recorded_at}
const row={basis,batch_id,status:'success',message:'ok',recorded_at,other_run_id:'b'.repeat(12),
  temperature_k:298.15,pressure_kpa:101.325,sigma_a:2,sigma_b:1}
const job={id:'7'.repeat(32),project_id:pid,status:'running',message:'A',xtb_pbe0_run_id:batch_id}
const settings={basis,method:'PBE0',reference:'RKS',grid_level:3,pyscf_version:'2.15.0',threads:1,
  max_seconds:300,max_memory_mb:512,max_cycle:80,conv_tol:1e-10}
function sample() {
  const side=(run_id,symmetry_number)=>({
    ready:true,linear:false,atom_count:3,warnings:[],blockers:[],
    source:{run_id,source_run_id:'2'.repeat(12),plan_id:left.plan_id,charge:0,multiplicity:1,
      source_sha256:run_id[0].repeat(64),geometry_sha256:run_id[0].repeat(64),recorded_at,energy_eh:-5,
      source_precision:'tight',medium:'gas',method:'GFN2-xTB'},
    conditions:{temperature_k:row.temperature_k,pressure_kpa:row.pressure_kpa,symmetry_number},
    atoms:[16,1,1].map((mass_amu,i)=>({index:i+1,element:i?'H':'O',mass_amu,xyz_angstrom:[i/10,i,0]})),
    modes:[500,1000,2000].map((f,i)=>({index:i+1,frequency_cm1:f,check_frequency_cm1:f-.1,
      uncertain:false,issues:[],zpe_kj_mol:1,s_j_mol_k:1}))})
  const a=side(left.run_id,2),b=side(row.other_run_id,1)
  const record={...a.source,atom_count:3,linear:false}
  const points=['A','B'].map(side=>({side,converged:true,cycles:2,energy_eh:-75,trace_ds:10,grid_points:200,
    scf_history_eh:[-74,-75],versions:{numpy:'1',scipy:'2',pyscf:'2.15.0',libxc:'3'},
    input_sha256:'a'.repeat(64),output_sha256:'b'.repeat(64),result_sha256:'d'.repeat(64),scf_log_sha256:'e'.repeat(64)}))
  const rows='xtb_eh pbe0_eh xtb pbe0 shift zpe pbe0_zpe g pbe0_g'.split(' ').map((key,i)=>{
    const value=i===0?-5:i===1?-75:key==='shift'?null:0
    return {key,label:key,unit:i<2?'Eh':'kJ/mol',a:value,b:value,delta:0}
  })
  const view={a,b,formula:'H2O',preview_id:'q'.repeat(32)}
  const v={...structuredClone(view),batch_id,recorded_at,points,rows,ready:true,expires_in:600,preview_id:'z'.repeat(32),
    version:'0.114.0',record_sha256:'f'.repeat(64),eh_to_kj_mol:2625.49964,direction:'B-A',detail:'ok',electrons:10,basis_functions:24,settings:{...settings}}
  return {view,v,record}
}
test('MW_WEB_XTB_REFINEMENT | preview requires the exact ordered pair, basis, controls and separate grant',()=>{
  const {view,v}=sample()
  assert.ok(validPlan(v,basis,view))
  const offline={...v,preview_id:null,expires_in:0,ready:false,detail:'<private>'}
  assert.ok(validPlan(offline,basis,view))
  assert.doesNotMatch(plan(offline),/xbRun|xb-consent|<private>/)
  assert.match(plan(v),/data-act="xbRun" disabled/)
  const form=setup({v:view,nameA:'<b>one</b>',nameB:'<b>two</b>'})
  assert.doesNotMatch(form,/checked| selected|<b>one|<b>two/)
  assert.match(form,/def2-TZVP/)
  for(const edit of [x=>x.preview_id=view.preview_id,x=>x.ready=false,x=>x.expires_in=0,x=>x.settings.method='PBE',
    x=>x.settings.basis='def2-TZVP',x=>x.settings.grid_level=2,x=>x.settings.threads=2,x=>x.settings.max_seconds++,
    x=>x.settings.max_memory_mb++,x=>x.settings.max_cycle--,x=>x.electrons=61,x=>x.basis_functions=241,
    x=>x.b.conditions.symmetry_number++,x=>x.a.source.energy_eh++,x=>x.b.source.run_id=left.run_id,
    x=>x.b.atoms.reverse(),x=>x.b.atoms[1].xyz_angstrom[2]=1,x=>x.a.atoms[2].mass_amu++]) {
    const bad=structuredClone(v)
    edit(bad)
    assert.ok(!validPlan(bad,basis,view),String(edit))
  }
})

test('MW_WEB_XTB_REFINEMENT | history and polling do not confuse batches, projects or stopped runs',()=>{
  assert.ok(validJob({...job,status:'success'},pid,job))
  for(const edit of [{id:'4'.repeat(32)},{xtb_pbe0_run_id:'5'.repeat(12)},{status:'queued'},{status:'done'},{project_id:'2'.repeat(32)}])
    assert.ok(!validJob({...job,...edit},pid,job))
  const v={max_runs:16,active:null,history:[row]}
  assert.ok(validHistory(v,pid,left.run_id))
  for(const edit of [{active:job},{max_runs:20},{history:[row,row]},{history:[{...row,other_run_id:left.run_id}]},
    {history:[{...row,sigma_a:0}]},{history:[{...row,pressure_kpa:NaN}]}])
    assert.ok(!validHistory({...v,...edit},pid,left.run_id))
  const failed=history({...v,history:[{...row,status:'failed',message:'<bad>'}]},left.run_id)
  assert.match(failed,/&lt;bad&gt;/)
  assert.doesNotMatch(failed,/xbResult|xbDownload|xb-delta/)
})

test('MW_WEB_XTB_REFINEMENT | archive review demands both SCFs and separates energy, ZPE and G',()=>{
  const {record,v}=sample()
  assert.ok(validResult(v,left,record,row))
  assert.doesNotMatch(result(v),/NaN|Infinity/)
  v.rows[3].delta=-1e-9
  assert.match(result(v),/-1\.000000e-9 kJ\/mol/)
  assert.match(result(v),/不能再加/)
  for(const edit of [x=>x.batch_id='1'.repeat(12),x=>x.direction='A-B',x=>x.b.source.run_id=left.run_id,
    x=>x.a.source.energy_eh++,x=>x.points.reverse(),x=>x.points.pop(),x=>x.points[0].converged=false,
    x=>x.points[0].cycles++,x=>x.points[1].energy_eh++,x=>x.points[0].trace_ds++,x=>x.points[1].versions.pyscf='1',
    x=>x.points[1].versions.libxc='2',x=>x.record_sha256='',x=>x.eh_to_kj_mol=Infinity,
    x=>x.points[1].input_sha256='',x=>x.b.conditions.symmetry_number++,x=>x.b.modes[0].uncertain=true,
    x=>x.rows[4].a=0,x=>x.rows[2].unit='Eh',x=>x.rows[8].delta=NaN,x=>x.preview_id='']) {
    const bad=structuredClone(v)
    edit(bad)
    assert.ok(!validResult(bad,left,record,row),String(edit))
  }
})
