// Synthetic readbacks. The service, not the UI, authenticates archived files.
import test from 'node:test'
import assert from 'node:assert/strict'
import {siblingSource,siblingList,siblingRequest,siblingPreview,siblingPlot} from '../assets/sibling-energy.js'

const id=(n,size=32)=>n.toString(16).padStart(size,'0')
const updated_at='2026-09-01T02:30:59Z'
const p={id:id(0),updated_at,systems:[{id:'s1',format:'description'}]}
const model=i=>({project_id:id(i),created_at:updated_at,updated_at,source:'text',formula:'H2O',atom_count:3,
  charge:0,multiplicity:1,xyz_sha256:id(i,64),plan_id:'pbe0-svp',reason:'',
  runs:[1,2].map(j=>({run_id:id(2*i+j,12),recorded_at:updated_at,sha256:id(2*i+j,64),reason:''}))})
const list={parent_id:p.id,updated_at,warnings:[],projects:Array.from({length:13},(_,i)=>model(i+1))}
const picks=[{project:1,run:0},{project:0,run:1}]
const view={preview_id:'a'.repeat(32),expires_in:60,method:'PBE0',basis:'def2-SVP',grid_level:3,
  charge:0,multiplicity:1,formula:'H2O',atom_count:3,versions:{pyscf:'a',numpy:'a',scipy:'a',libxc:'a'},
  factor:2625.49964,warnings:[],reference:2,rows:picks.map(({project,run},i)=>{
    const m=list.projects[project]
    return {index:i+1,project_id:m.project_id,run_id:m.runs[run].run_id,recorded_at:updated_at,xyz_sha256:m.xyz_sha256,
      input_sha256:id(21,64),output_sha256:id(22,64),result_sha256:id(23,64),
      energy_eh:i?'-75.0000000000000001':'-75.0000000000000002',relative_kj_mol:i?'0':'-2.62549964e-13'}
  })}
const check=(label,fn)=>test('MW_WEB_SIBLING_ENERGY · '+label,fn)
check('single saved question and direct model only, current revision and no extra private fields',()=>{
  assert.equal(siblingSource(p),p.id)
  const child={id:id(1),systems:[{id:'s1',format:'xyz'}],model_origin:{
    source_project_id:p.id,system_id:'s1',format:'xyz',source:'text',structure_sha256:id(1,64)}}
  assert.equal(siblingSource(child),p.id)
  assert.equal(siblingSource({...child,model_origin:null}),null)
  assert.equal(siblingSource({...p,systems:[...p.systems,...p.systems]}),null)
  assert.equal(siblingList(p,list),list)
  for(const patch of [{parent_id:id(8)},{updated_at:'2026-10-01'}, {projects:[model(1),model(1)]},
    {projects:[{...model(1),path:'hidden'}]},{projects:[{...model(1),charge:1}]},
    {projects:[{...model(1),runs:[...model(1).runs,...model(1).runs]}]}])
    assert.throws(()=>siblingList(p,{...list,...patch}))
})
check('one run per model, distinct geometries, 2–12 choices, reference tracks moves',()=>{
  const req=siblingRequest(list,picks,0)
  assert.deepEqual(req,{updated_at,selections:picks.map(({project,run})=>{
    const m=list.projects[project],r=m.runs[run]
    return {project_id:m.project_id,run_id:r.run_id,sha256:r.sha256}
  }),reference:2})
  assert.equal(siblingRequest(list,picks.slice().reverse(),0).reference,1)
  const many=list.projects.map((_,project)=>({project,run:0}))
  assert.equal(siblingRequest(list,many.slice(0,12),0).selections.length,12)
  for(const rows of [many,[many[0]],[...picks,many[0]],[...picks,{project:63,run:0}]])
    assert.throws(()=>siblingRequest(list,rows,0))
  assert.throws(()=>siblingRequest(list,picks,11))
  for(const patch of [{reason:'未计算'},{xyz_sha256:id(2,64)},{runs:[{}, {reason:'失败'}]}])
    assert.throws(()=>siblingRequest({...list,projects:[{...model(1),...patch},model(2)]},picks,0))
})
check('decimal difference below float resolution, identities, sign, zero and scope',()=>{
  assert.equal(siblingPreview(list,picks,0,view),view)
  for(const patch of [{reference:1},{method:'HF'},{grid_level:2},{expires_in:0},{factor:2625},{rows:view.rows.slice().reverse()},
    ...[{relative_kj_mol:'0'},{relative_kj_mol:'+2.62549964e-13'},{run_id:id(1,12)},{xyz_sha256:id(0,64)},
      {energy_eh:'1e999'},{energy_eh:'<input>'},{output_sha256:null}].map(fields=>({rows:[{...view.rows[0],...fields},view.rows[1]]}))])
    assert.throws(()=>siblingPreview(list,picks,0,{...view,...patch}))
})
check('compact and wide plots include every point and keep the zero when all are equal',()=>{
  for(const compact of [true,false]) for(const delta of ['0','-1e-18','1.01']) {
    const rows=Array.from({length:12},(_,i)=>({index:i+1,relative_kj_mol:i?delta:'0'}))
    const plot=siblingPlot({rows,reference:1},compact)
    assert.equal(plot.match(/data-se-dot=/g).length,12)
    assert.match(plot,/第 1 项 · 0 kJ\/mol · 参照/)
    assert.doesNotMatch(plot,/NaN|Infinity|undefined|href|script/)
  }
})
