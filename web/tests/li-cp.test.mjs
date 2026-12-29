// Synthetic values only. The real CPU route is exercised by li-cp.cjs.
import assert from 'node:assert/strict'
import test from 'node:test'
import { differenceEntry, differenceNotice, differencePlan } from '../assets/difference.js'
import { correctSlice, differenceCSV, liCpSites, locationAt } from '../assets/difference-plot.js'
import { canRun } from '../assets/pages.js'
import { canReview, reviewForm, matches } from '../assets/evidence.js'
import { canInterpret } from '../assets/result-ai.js'
import { liCpDraft,liCpId,liCpGroups,liCpPanel,liCpPreview,liCpReport,validLiCp } from '../assets/li-cp.js'

const boot={version:'0.24.0',capabilities:{pyscf:{available:true}}}
const stepNames=['system','fragment_1','ghost_1','fragment_2','ghost_2']
function model() {
  const s={id:'s1',format:'xyz',role:'complex',charge:1,multiplicity:1,fragments:[],
    name:'<x>',text:'4\n<a>\nO 0 0 0\nLi 0 -1.95 0\nH .757 .586 0\nH -.757 .586 0'}
  const atoms=[['O',0,0],['Li',0,-1.95],['H',.757,.586],['H',-.757,.586]].map(([element,x,y])=>({element,x,y,z:0}))
  const groups=[{label:'Li⁺',atoms:[2],charge:1,multiplicity:1,electrons:2},
    {label:'其余全部',atoms:[1,3,4],charge:0,multiplicity:1,electrons:10}]
  const plan={id:liCpId,task:'pyscf-li-cp',method:'PBE0',basis:'def2-SVP',engines:['pyscf'],ready:true,
    system_ids:['s1'],cp_fragments:groups}
  const p={id:'local',systems:[s],structures:[{...s,atoms}],plans:[plan],selected_plan_id:liCpId,solvent:'气相'}
  const v={project_id:p.id,plan_id:liCpId,system_id:'s1',name:s.name,xyz:s.text,source_sha256:'a'.repeat(64),
    geometry_sha256:'b'.repeat(64),input_sha256:'c'.repeat(64),atom_count:4,electrons:12,charge:1,multiplicity:1,
    method:'PBE0',basis:'def2-SVP',reference:'RKS',medium:'gas',grid_level:3,conv_tol:1e-10,max_cycle:80,threads:1,
    timeout:600,scf_count:5,density_fitting:false,ready:true,preview_id:'local-test',cp_fragments:structuredClone(groups)}
  p.files=[['structures/s1/s1-original.xyz',v.source_sha256],['structures/s1/s1.xyz',v.geometry_sha256],
    [`inputs/${liCpId}/s1-pyscf-job.json`,v.input_sha256]].map(([path,sha256],i)=>({path,sha256,scope:i===2?'plan':'structure',system_id:'s1'}))
  const k=4.3597447222060e-18*6.02214076e23/1000
  const energies=[-84,-7,-7.001,-76.97,-76.971]
  const r={plan_id:liCpId,run_id:'abcde1234567',system_id:'s1',engine:'pyscf',source:'pyscf',status:'success',
    method:'PBE0',basis:'def2-SVP',grid_level:3,cp_fragments:structuredClone(groups),energy_eh:energies[0],
    input_sha256:v.input_sha256,interaction_kj_mol:-.03*k,interaction_cp_kj_mol:-.028*k,bsse_kj_mol:.002*k,
    eh_to_kj_mol:k,steps:energies.map((energy_eh,i)=>({label:stepNames[i],energy_eh,converged:true,
      active:i===0?[1,2,3,4]:i<3?[2]:[1,3,4],charge:i<3?1:0,multiplicity:1,electrons:i===0?12:i<3?2:10,
      ghost_basis:i===2||i===4}))}
  const b=.52917721092
  const d=r.density_difference={unit:'e/bohr^3',fragment_count:2,trace_delta:2e-15,grid:65,margin_bohr:3,
    bohr_angstrom:b,origin_bohr:[-.757,-1.95,0].map(x=>x/b-3),step_bohr:[1.514,2.536,0].map(x=>(x/b+6)/64),
    cube_sha256:'d'.repeat(64),evidence_sha256:'e'.repeat(64)}
  p.results=[r]
  for(const [id,sha256] of [['job.json',v.input_sha256],['difference.cube',d.cube_sha256],['difference.json',d.evidence_sha256]])
    p.files.push({id,sha256,system_id:'s1',run_id:r.run_id,scope:'result',quantity:'difference',url:'/api/projects/local/files/'+id,
      path:`results/${r.run_id}/output/s1-pyscf-${id}`})
  return {p,r,v,d,plan}
}
test('Only the new Li CP route accepts a confirmed partition with lithium in the middle',()=>{
  const {p,r,plan}=model()
  assert.ok(differencePlan(p))
  assert.equal(differenceNotice(p),'')
  assert.ok(validLiCp(p,r))
  assert.deepEqual(liCpGroups(p),plan.cp_fragments)
  assert.equal(canRun(p,boot.capabilities,'pyscf'),false)
  assert.equal(canInterpret(p,r),false)
  assert.match(liCpPanel(p,boot),/liCpPreview/)
  assert.match(differenceEntry(p,r,0),/differenceOpen/)
  assert.match(liCpReport(p,r,()=>''),/CP − 未校正/)
  assert.ok(liCpDraft({...p,selected_plan_id:'li-pbe0-svp'}))
  for(const change of [
    x=>x.p.solvent='水',x=>x.p.systems[0].charge=null,x=>x.p.systems[0].fragments=[[2],[1,3,4]],
    x=>x.p.structures[0].pbc=[false,false,true],x=>x.p.structures[0].multiplicity=2,
    x=>x.p.structures[0].atoms[2].element='Li',x=>x.p.structures[0].atoms[3].element='F',
    x=>x.p.systems[0].role='reactant',x=>x.plan.task='pyscf-sp',x=>x.plan.cp_fragments[1].atoms.reverse(),
    x=>x.plan.cp_fragments[0].label='Li',x=>x.plan.cp_fragments[0].charge=0,x=>x.plan.cp_fragments[1].electrons=12
  ]) {
    const x=model()
    change(x)
    assert.equal(liCpGroups(x.p),undefined,change.toString())
    assert.equal(differenceEntry(x.p,x.r,0),'')
  }
})

test('Li CP shortcut opens the registered difference CUBE only for its own run, system and digest',()=>{
  const {p,r,d}=model()
  const f=p.files.find(f=>f.sha256===d.cube_sha256)
  Object.assign(f,{kind:'cube',id:'a'.repeat(32)})
  const render=record=>differenceEntry({...p,files:p.files.map(x=>x===f?record:x)},r,0)
  assert.match(render(f),/data-mrc-file="a{32}"/)
  for(const patch of [{scope:'plan'},{kind:'json'},{run_id:'previous'},{system_id:'s2'},
    {quantity:'density'},{sha256:'0'.repeat(64)}]) {
    assert.doesNotMatch(render({...f,...patch}),/data-mrc-file/)
    assert.match(render({...f,...patch}),/differenceOpen/)
  }
})

test('Two independent unchecked confirmations and matching plan coordinates are required',()=>{
  const {p,v}=model(),body=liCpPreview(p,v)
  assert.match(body,/Li2/)
  assert.match(body,/O1  H3  H4/)
  assert.match(body,/&lt;a&gt;/)
  assert.doesNotMatch(body,/checked|<x>|<a>/)
  assert.match(body,/li-cp-fragments/)
  assert.match(body,/id="consent"/)
  assert.match(body,/data-act="confirm" disabled/)
  assert.doesNotMatch(liCpPreview(p,{...v,ready:false}),/type="checkbox"|data-act="confirm"/)
  for(const patch of [{plan_id:'li-pbe0-svp'},{preview_id:''},{project_id:'other'},{grid_level:4},{method:'HF'},
    {scf_count:1},{electrons:10},{threads:8},{charge:null},{xyz:'other'},{medium:'pcm'},{density_fitting:true},
    {timeout:300},{source_sha256:v.geometry_sha256},{cp_fragments:[...v.cp_fragments].reverse()}])
    assert.throws(()=>liCpPreview(p,{...v,...patch}),/不一致/)
  p.files.push(p.files[2])
  assert.throws(()=>liCpPreview(p,v),/不一致/)
})

test('Interaction difference, signs and five step identity must match before display',()=>{
  for(const change of [
    r=>r.steps.reverse(),r=>r.steps[4].ghost_basis=false,r=>r.steps[3].converged=false,r=>r.steps[3].energy_eh=NaN,
    r=>r.steps[2].active=[1],r=>r.steps[1].charge=0,r=>r.steps[4].electrons=12,r=>r.energy_eh++,
    r=>r.interaction_kj_mol=r.interaction_cp_kj_mol,r=>r.eh_to_kj_mol=2625,r=>r.bsse_kj_mol*=-1,
    r=>r.cp_fragments[1].atoms=[2],r=>r.input_sha256='f'.repeat(64),r=>r.density_difference.trace_delta=.1,
    r=>delete r.density_difference,r=>r.source='import',r=>r.plan_id='li-pbe0-svp'
  ]) {
    const {p,r}=model()
    change(r)
    assert.equal(validLiCp(p,r),false,change.toString())
    assert.equal(differenceEntry(p,r,0),'')
    assert.doesNotMatch(liCpReport(p,r,()=>''),/class="cp-result"/)
  }
})

test('Li difference plane binds both fragment IDs and preserves the 1-based Li index in CSV',()=>{
  const {p,r,d}=model()
  const q={system_id:'s1',run_id:r.run_id,plan_id:liCpId,axis:'z',index:33}
  const s={...q,method:r.method,basis:r.basis,unit:d.unit,grid:65,fragment_count:2,trace_delta:d.trace_delta,
    cube_sha256:d.cube_sha256,input_sha256:r.input_sha256,cp_fragments:structuredClone(r.cp_fragments),
    software:{version:boot.version,name:'MolWeave 机理谱',authors:'MolWeave contributors',
      url:'https://github.com/JuuWaii/molweave',license:'LicenseRef-MolWeave-NC-Attribution-1.0'},
    axes:['x','y'],coordinate_angstrom:0,origin_angstrom:d.origin_bohr.map(x=>x*d.bohr_angstrom),
    step_angstrom:d.step_bohr.map(x=>x*d.bohr_angstrom),atoms:p.structures[0].atoms.map(({element,x,y,z},i)=>({
      element,index:i+1,fragment:i===1?1:2,xyz_angstrom:[x,y,z]})),
    values:Array.from({length:65},()=>Array.from({length:65},(_,i)=>i-32)),slice_min:-32,slice_max:32}
  const peak=(indices,value)=>({indices,value,xyz_angstrom:locationAt(s,indices)})
  s.minimum=peak([1,1,33],-32)
  s.maximum=peak([65,65,33],32)
  assert.ok(correctSlice(s,q,p,r,boot))
  const sites=liCpSites(s)
  assert.deepEqual(sites.map(x=>x.title),['Li2–O1 中点 · 1.950 Å','Li2 原子位置','O1 原子位置'])
  assert.ok(sites[0].indices[1]>sites[1].indices[1]&&sites[0].indices[1]<sites[2].indices[1])
  assert.match(differenceCSV(s).split('\n')[1],/li-cp-pbe0-svp,2,Li_plus_singlet,all_remaining_neutral_singlet,/)
  assert.equal(correctSlice({...s,cp_fragments:undefined},q,p,r,boot),false)
  s.atoms[0].fragment=1
  assert.equal(correctSlice(s,q,p,r,boot),false)
})

test('CP method acknowledgement is independent of the whole-cluster declaration',()=>{
  const {plan}=model()
  const ref={id:'example',plan_id:liCpId,doi:'10.5555/synthetic',title:'合成测试',authors:['测试'],
    journal:'合成',date:'2026-01-01',year:2026,volume:'2',pages:'1',in_window:true,method_verified:false}
  assert.ok(canReview(ref))
  assert.equal(canReview({...ref,sources:['builtin']}),false)
  const form=reviewForm(ref,plan,0)
  assert.match(form,/name="li_counterpoise" required/)
  assert.doesNotMatch(form,/li_gas_single_point/)
  const old=reviewForm(ref,{...plan,id:'li-pbe0-svp'},1)
  assert.match(old,/li_gas_single_point/)
  assert.doesNotMatch(old,/li_counterpoise/)
  const filter={planId:liCpId,scheme:'jcr',byScheme:{jcr:['Q1']}}
  const review={plan_id:liCpId,doi:ref.doi,reference_id:ref.id,li_counterpoise:true,confirmed:true,method:'RKS PBE0',basis:'def2-SVP'}
  // Simulate the server's result, including stale legacy flags. Never assign ranks to a real journal.
  const good={...ref,verified:true,scie:true,metadata_verified:true,method_verified:true,eligible:{jcr:true},
    coverage:'user_review',cited_method:review.method,cited_basis:review.basis,user_review:review,
    rankings:{jcr:[{rank:'Q1',year:2025,source:'模拟',category:'测试'}]}}
  assert.equal(matches(good,filter),true)
  for(const change of [{sources:['builtin']},{cited_basis:'other'},{coverage:'partial'},
    {user_review:{...review,li_gas_single_point:true}},{user_review:null}]) assert.equal(matches({...good,...change},filter),false)
})
