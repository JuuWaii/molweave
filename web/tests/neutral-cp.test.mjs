// Explicitly synthetic energies / outputs. No solver, no measured data.
import assert from 'node:assert/strict'
import test from 'node:test'
import {assemblyDraft,ethanol,waterExample} from '../assets/assembly.js'
import {payload} from '../assets/model.js'
import {canRun,initialFigure} from '../assets/pages.js'
import {differencePlan} from '../assets/difference.js'
import {neutralCpId,neutralDirection,neutralGroups,neutralCpPanel,neutralCpPreview,neutralCpReport,validNeutralCp} from '../assets/neutral-cp.js'

const inspect=xyz=>xyz.trim().split('\n').slice(2).map(row=>{
  const [element,x,y,z]=row.split(' ')
  return {element,x:+x,y:+y,z:+z}
})
const seq=(n,start=1)=>Array.from({length:n},(_,i)=>start+i)
const shift=inspect(ethanol).map(a=>[a.element,(a.x+2.9).toFixed(10),a.y,a.z].join(' ')).join('\n')
const sample=()=>({
  xyz:`12\ncombined\n${waterExample.a.split('\n').slice(2).join('\n')}${shift}\n`,
  xyz_sha256:'a'.repeat(64),fragments:[seq(3),seq(9,4)],water_pair:false,
  a:{formula:'H2O',atom_count:3},b:{formula:'C2H6O',atom_count:9},neutral_cp:{available:true}
})
function model(){
  const v=sample(),data=payload(assemblyDraft(v,'neutral'))
  const receipt={...data,xyz:v.xyz,xyz_sha256:v.xyz_sha256,fragments:v.fragments,water_pair:false,
    role:'complex',format:'xyz',charge:0,multiplicity:1}
  const systems=data.systems.map((s,i)=>({id:'s'+(i+1),...s}))
  const structures=systems.map(s=>({...s,original:s.text,atoms:inspect(s.text)}))
  const groups=v.fragments.map((atoms,i)=>({label:i?'B':'A',atoms,charge:0,multiplicity:1,electrons:i?26:10}))
  const method={method:'PBE0',basis:'def2-SVP',cp_fragments:groups}
  const plan={...method,id:neutralCpId,task:'pyscf-neutral-cp',engines:['pyscf'],ready:true,system_ids:['s1','s2','s3']}
  const p={id:'local',name:'synthetic',direction:neutralDirection,plans:[plan],systems,structures,selected_plan_id:plan.id,solvent:''}
  const preview={...structuredClone(method),plan_id:plan.id,project_id:p.id,name:systems[0].name,system_id:'s1',
    atom_count:12,charge:0,multiplicity:1,electrons:36,reference:'RKS',medium:'gas',grid_level:3,conv_tol:1e-10,
    max_cycle:80,threads:1,timeout:600,scf_count:5,xyz:v.xyz,ready:true,preview_id:'p'.repeat(32),
    source_sha256:v.xyz_sha256,geometry_sha256:'b'.repeat(64),input_sha256:'c'.repeat(64)}
  Object.assign(preview,{reference_sha256:['e'.repeat(64),'f'.repeat(64)],density_fitting:false,
    unit:'Angstrom',max_memory_mb:512,pyscf_version:'2.15.0',calculation_xyz_sha256:'b'.repeat(64)})
  p.files=[['structures/s1/s1-original.xyz',v.xyz_sha256],['structures/s1/s1.xyz',preview.geometry_sha256],
    [`inputs/${plan.id}/s1-pyscf-job.json`,preview.input_sha256]].map(([path,sha256],i)=>({path,sha256,scope:i===2?'plan':'structure',system_id:'s1'}))
  preview.reference_sha256.forEach((sha256,i)=>{
    const sid='s'+(i+2)
    p.files.push({path:`structures/${sid}/${sid}-original.xyz`,system_id:sid,scope:'structure',sha256})
  })
  const energies=[-199.01,-76,-76.001,-123,-123.002]
  const k=4.3597447222060e-18*6.02214076e23/1000
  const r={...structuredClone(method),plan_id:plan.id,engine:'pyscf',source:'pyscf',status:'success',system_id:'s1',
    run_id:'synthetic',program_version:'2.15.0',input_sha256:preview.input_sha256,output_sha256:'d'.repeat(64),
    energy_eh:energies[0],interaction_eh:-.01,interaction_cp_eh:-.007,bsse_eh:.003,
    interaction_kj_mol:-.01*k,interaction_cp_kj_mol:-.007*k,bsse_kj_mol:.003*k,
    steps:['system','fragment_1','ghost_1','fragment_2','ghost_2'].map((label,i)=>({
      label,charge:0,multiplicity:1,active:i===0?seq(12):i<=2?seq(3):seq(9,4),ghost_basis:i===2||i===4,
      reference:'RKS',electrons:i===0?36:i<=2?10:26,converged:true,cycles:8,grid_points:2000,
      basis_functions:i===1?24:i===3?72:96,energy_eh:energies[i]}))}
  r.steps.forEach((s,i)=>Object.assign(s,{ghost:i===2?seq(9,4):i===4?seq(3):[],basis:r.basis}))
  Object.assign(r,{medium:'gas',threads:1,grid_level:3,reference:'RKS',geometry_sha256:preview.geometry_sha256,
    source_sha256:preview.source_sha256,reference_sha256:preview.reference_sha256,eh_to_kj_mol:k,receipt_sha256:'9'.repeat(64)})
  for(const [name,sha256] of [['geometry.xyz',r.geometry_sha256],['s1-pyscf-job.json',r.input_sha256],['done.json',r.receipt_sha256]])
    p.files.push({path:'results/synthetic/output/'+name,system_id:'s1',run_id:r.run_id,sha256})
  p.results=[r]
  for(const name of ['s1-pyscf.out','neutral-cp.csv','neutral-cp.svg','s1-pyscf-result.json'])
    p.files.push({path:'results/synthetic/output/'+name,system_id:'s1',run_id:r.run_id,sha256:r.output_sha256})
  return {v,receipt,p,plan,preview,r}
}

test('MW_WEB_NEUTRAL_CP · exact placed XYZ rows and charges, distinct draft route, no unapproved references',()=>{
  const {v,receipt}=model(),draft=payload(assemblyDraft(v,'neutral',receipt))
  assert.equal(draft.direction,neutralDirection)
  assert.equal(draft.solvent,'')
  assert.deepEqual(draft.systems.map(s=>[s.role,s.charge,s.multiplicity]),[['complex',0,1],['fragment',0,1],['fragment',0,1]])
  assert.deepEqual(draft.systems[0].fragments,v.fragments)
  assert.equal(draft.systems[2].text,`9\nMolWeave fragment B (Angstrom) charge=0 multiplicity=1\n${shift}\n`)
  assert.equal(payload(assemblyDraft(v,'scan')).systems.length,1)
  assert.throws(()=>assemblyDraft({...v,neutral_cp:{available:false}},'neutral'))
  assert.throws(()=>assemblyDraft({...v,water_pair:true},'neutral'))
  for(const patch of [x=>x.systems.pop(),x=>x.systems[1].charge=1,x=>x.systems[2].multiplicity=3,
    x=>x.systems[2].text=ethanol,x=>x.systems[1].fragments=[[1]],x=>x.systems.reverse(),
    x=>x.systems[0].fragments[0].reverse(),x=>x.direction='氢键',x=>x.xyz_sha256='f'.repeat(64)]) {
    const wrong=structuredClone(receipt)
    patch(wrong)
    assert.throws(()=>assemblyDraft(v,'neutral',wrong))
  }
})

test('MW_WEB_NEUTRAL_CP · no general PySCF run or density, exact references, no engine and independent opt-ins',()=>{
  const {p,plan,preview:v}=model()
  assert.deepEqual(neutralGroups(p),plan.cp_fragments)
  assert.equal(canRun(p,{pyscf:{available:true}},'pyscf'),false)
  assert.equal(differencePlan(p),false)
  assert.match(neutralCpPanel(p,{capabilities:{}}),/neutralCpPreview/)
  const html=neutralCpPreview(p,v)
  assert.match(html,/neutral-confirm-a.*neutral-confirm-b/s)
  assert.match(html,/id="consent"/)
  assert.match(html,/data-act="confirm" disabled/)
  assert.doesNotMatch(html,/ checked|差分密度|Li⁺/)
  const offline=neutralCpPreview(p,{...v,ready:false})
  assert.match(offline,/MOLWEAVE_PYSCF_PYTHON/)
  assert.doesNotMatch(offline,/运行一次|checkbox/)
  for(const mutate of [x=>x.direction='',x=>x.selected_plan_id='pbe0-svp',x=>x.solvent='水',x=>x.structures[1].charge=1,
    x=>x.systems[2].multiplicity=3,x=>x.systems[1].text+=' ',x=>x.structures[2].atoms[3].x-=1,
    x=>x.structures[2].atoms.reverse(),x=>x.plans[0].cp_fragments[1].electrons=24,
    x=>x.structures[0].fragments.reverse(),x=>x.structures[0].periodic=true]) {
    const invalid=structuredClone(p)
    mutate(invalid)
    assert.equal(neutralGroups(invalid),undefined)
    assert.throws(()=>neutralCpPreview(invalid,v))
  }
  for(const patch of [{name:'other'},{max_memory_mb:1024},{preview_id:'old'},{unit:'Bohr'},{plan_id:'li-cp-pbe0-svp'},{scf_count:3},{threads:4},{timeout:1200},
    {atom_count:5},{charge:1},{basis:'def2-TZVP'},{cp_fragments:[]},{input_sha256:v.source_sha256},
    {project_id:'wrong'},{xyz:v.xyz+'\n'},{grid_level:2},{medium:'solution'},{ready:1}])
    assert.throws(()=>neutralCpPreview(p,{...v,...patch}))
})

test('MW_WEB_NEUTRAL_CP · synthetic five-point arithmetic, signed common scale, wrong or incomplete reports suppressed',()=>{
  const {p,r}=model(),download=f=>f.path
  p.figures=['s1','s2','s3'].map(system_id=>({system_id}))
  assert.equal(initialFigure(p),0)
  assert.equal(validNeutralCp(p,r),true)
  const html=neutralCpReport(p,r,download)
  assert.match(html,/低于/)
  assert.match(html,/neutral-cp\.csv/)
  assert.match(html,/CP − 未校正/)
  assert.match(html,/left:0%;width:50%/)
  assert.match(html,/left:50%;width:15%/)
  for(const s of r.steps) assert.ok(html.includes(String(s.energy_eh)))
  for(const change of [x=>x.status='failed',x=>x.steps.pop(),x=>x.steps.reverse(),x=>x.steps[2].converged=false,
    x=>x.steps[3].energy_eh+=.001,x=>x.steps[1].active.reverse(),x=>x.steps[4].ghost_basis=false,
    x=>x.steps[1].charge=1,x=>x.steps[2].ghost.reverse(),x=>x.reference_sha256.reverse(),x=>x.threads=2,x=>x.grid_level=4,x=>x.energy_eh=NaN,x=>x.steps[1].cycles=81,x=>x.steps[2].basis_functions=9,
    x=>x.bsse_kj_mol*=-1,x=>x.interaction_cp_eh=x.interaction_eh,x=>x.input_sha256='c',
    x=>x.output_sha256='a'.repeat(64),x=>x.run_id='other',x=>x.program_version='2.14.0']){
    const wrong=structuredClone(r)
    change(wrong)
    assert.equal(validNeutralCp(p,wrong),false)
    assert.doesNotMatch(neutralCpReport(p,wrong,download),/neutral-chart|kJ\/mol|neutral-cp\.csv/)
  }
})
