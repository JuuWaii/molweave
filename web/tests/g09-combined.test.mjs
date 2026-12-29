import test from 'node:test'
import assert from 'node:assert/strict'
import { validateCombined } from '../assets/g09-combined.js'
import { combinedResult, combinedStart } from '../assets/g09-combined-view.js'
import { optAxis, optViewer, criteria } from '../assets/g09-opt-view.js'
import { viewer } from '../assets/g09-modes-view.js'

const version='test', parsed={query:{content_base64:'AA=='},hash:'a'.repeat(64)}
// Invented view fields only. The browser scenario checks whole-file parsing.
function fixture() {
  const common={version,source_sha256:parsed.hash,preview_id:'x'.repeat(32),expires_in:600,example:false,synthetic:false}
  const run={...common,atom_count:2,elements:['H','H'],charge:0,multiplicity:1,method:'HF',
    revision:'G09RevA.02',scf_method:'RHF',basis:'STO-3G',warnings:[]}
  const energy={energy_printed:'-1.00000000',energy_eh:-1,xyz:'2\nTest\nH 0 0 0\nH 0 0 0.74\n'}
  const opt={...run,start_line:1,route_line:3,charge_line:6,status:'converged',step_count:1,max_steps:15,
    status_line:23,trailing_orientation_line:null,termination_line:25,end_line:25,steps:[
      {...energy,index:1,delta_first_kj_mol:0,delta_previous_kj_mol:null,orientation_line:7,
        first_atom_line:12,last_atom_line:13,basis_line:14,scf_line:15,step_line:16,table_line:17,
        criteria:criteria.map((key,i)=>({key,line:18+i,value:0,threshold:.001,ratio:0,flag:'YES'}))}]}
  const freq={...run,...energy,start_line:26,route_line:27,charge_line:28,orientation_line:31,
    basis_line:40,scf_line:41,frequency_line:45,termination_line:88,end_line:88,mode_count:1,
    negative_count:0,low_count:0,linear:true,has_raman:false,modes:[{index:1,symmetry:'A',
      frequency_cm1:4400,ir_km_mol:0,raman_a4_amu:null,line:47,first_atom_line:52,last_atom_line:53,
      reduced_mass_u:1,force_constant_mdyne_a:1,near_indices:[],displacements:[[0,0,.7],[0,0,-.7]]}]}
  return {...common,opt,freq,link_line:26,checks:{rmsd_a:0,max_residual_a:0,max_distance_delta_a:0,
    energy_delta_eh:0,energy_tolerance_eh:1e-7},thermo:null,warnings:['未核验热化学 <unsafe>']}
}

test('combined Opt Freq binds both complete views to one ticket, whole-file digest, line order and final step',()=>{
  const v=fixture(), {geometry,bounds}=validateCombined(v,parsed,version)
  assert.equal(geometry.atoms.length,2)
  assert.deepEqual(bounds.center,[0,0,.37])
  for(const edit of [
    x=>x.preview_id='y'.repeat(32),x=>x.freq.source_sha256='f'.repeat(64),x=>x.version='earlier',
    x=>x.expires_in=0,x=>x.freq.synthetic=true,x=>x.opt.status='exhausted',x=>x.freq.basis='def2-SVP',
    x=>x.opt.method='PBE0',x=>x.freq.charge=1,x=>x.freq.scf_method='RB3LYP',x=>x.opt.revision='other',
    x=>x.opt.end_line=22,x=>x.link_line=24,x=>x.freq.start_line=1,x=>x.freq.scf_line=20,
    x=>x.freq.energy_printed='-0.90000000',x=>x.freq.modes[0].line=2,x=>x.opt.steps[0].criteria.pop(),
    x=>x.checks.energy_delta_eh=.05,x=>x.checks.rmsd_a=NaN,x=>x.checks.max_distance_delta_a=-1,
    x=>x.freq.xyz=x.freq.xyz.replace('0.74','0.83'),x=>x.checks.max_residual_a=.1,
    x=>x.freq.checkpoint_line=1,x=>x.freq.stationary_check={step_line:5},x=>x.thermo={},x=>x.warnings=null
  ]) {
    const sample=fixture()
    edit(sample)
    assert.throws(()=>validateCombined(sample,parsed,version),String(edit))
  }
  for(const part of [v,v.opt,v.freq]) {part.example=true;part.synthetic=true}
  assert.ok(validateCombined(v,{query:{example:'matched'}},version))
  assert.throws(()=>validateCombined(v,{query:{example:'conflict'}},version))
  assert.throws(()=>validateCombined(v,parsed,version))
})

test('one disclosure and no single-run actions in combined panels, escaped provenance and optional thermal values',()=>{
  const v=fixture()
  assert.match(combinedStart(),/4 MiB/)
  assert.match(combinedStart(),/虚构/)
  assert.match(combinedResult(v),/没有可供本工具核对/)
  assert.match(combinedResult(v),/&lt;unsafe&gt;/)
  v.thermo={temperature_k:298.15,pressure_atm:1,zpe_eh:.01,gibbs_eh:-1.01,temperature_line:58,zpe_line:65,gibbs_line:73}
  validateCombined(v,parsed,version)
  assert.match(combinedResult(v),/G 总量 -1.01 Eh（第 73 行）/)
  v.thermo.gibbs_line=93
  assert.throws(()=>validateCombined(v,parsed,version))
  const html=optViewer(v.opt,optAxis(v.opt.steps),true)+viewer(v.freq,true)
  assert.doesNotMatch(html,/g09(?:Modes|Opt)(?:Download|Clear|Pair|Thermo)/)
  assert.match(html,/g09CombinedFreq/)
  assert.match(combinedResult(v),/全部 1 步坐标/)
  assert.match(combinedResult(v),/data-gc="save" disabled/)
})
