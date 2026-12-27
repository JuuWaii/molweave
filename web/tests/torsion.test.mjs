import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { torsionEntry, torsionHistory, recordSource, history, checkOptions, checkScan,
  selectors, workspace, report } from '../assets/torsion-view.js'
import { sameBatchJob } from '../assets/conformer-job.js'
import { switchPrompt } from '../assets/switch.js'

const hash=s=>createHash('sha256').update(s).digest('hex')
// Synthetic rigid coordinates, status and tied numbers only for UI contracts.
// These fixtures do not represent actual bond lengths or computed energies.
function fixture(stop) {
  const plan_id='rdkit-conformers',run_id='a'.repeat(12),source_digest=hash(run_id),rdkit_version='2026.09.3'
  const r={status:'partial',system_id:'s1',source:'rdkit',engine:'rdkit',run_id,plan_id,
    recorded_at:'2026-01-01T10:10:10Z',parameters:{rdkit_version},representative_count:3}
  const files=['.xyz','.csv','.sdf','-audit.csv','-lowest.xyz'].map(ext=>({scope:'result',run_id,system_id:'s1',
    path:`results/${run_id}/output/s1-conformers${ext}`,sha256:hash(ext)}))
  const elements=[...'CCCCHHHHHHHHHH']
  const bonds=[[1,2,1],[2,3,1],[3,4,1],...[1,1,1,2,2,3,3,4,4,4].map((i,n)=>[i,5+n,1])]
  const p={id:'f'.repeat(32),selected_plan_id:plan_id,results:[r],systems:[{id:'s1',text:'CCCC',charge:0,multiplicity:1}],
    structures:[{id:'s1',atoms:elements.map(element=>({element})),bonds}],events:[{run_id,source_digest,action:'rdkit'}],files}
  const axis={atoms:[1,2,3,4],fixed_atoms:[1,2,5,6,7,8,9],rotating_atoms:[3,4,10,11,12,13,14],initial_deg:60}
  const xyzAt=(angle,title)=>{
    const t=angle*Math.PI/180
    const positions_angstrom=[[-.5,1,0],[0,0,0],[1.5,0,0],[2,1,0],[-1,1,.5],[-1,1,-.5],[0,2,0],
      [0,-1,.7],[0,-1,-.7],[1.5,-1,.7],[1.5,-1,-.7],[2.5,1,.5],[2.5,1,-.5],[2,2,0]].map(([x,y,z],i)=>
      axis.rotating_atoms.includes(i+1)?[x,y*Math.cos(t)-z*Math.sin(t),z*Math.cos(t)+y*Math.sin(t)]:[x,y,z])
    const xyz='14\n'+title+'\n'+positions_angstrom.map((pos,i)=>elements[i]+' '+pos.join(' ')+'\n').join('')
    return {xyz,positions_angstrom}
  }
  const source_xyz=xyzAt(60,'Representative 2 MMFF94s relative 1.0').xyz
  const q={plan_id,source_run_id:run_id,rank:2,atoms:axis.atoms}
  const fields={...q,rdkit_version,rdkit_id:17,atom_count:14,heavy_atom_count:4,electrons:34,source_xyz,
    source_xyz_sha256:hash(source_xyz),partial:true,representative_count:3,warnings:['示例'],recorded_at:r.recorded_at}
  const options={...fields,axes:[axis]}
  delete options.atoms
  const frames=Array.from({length:12},(_,i)=>{
    const target_deg=i*30-180,actual_deg=i?target_deg:180,position=i+1
    const {xyz,positions_angstrom}=xyzAt(target_deg,'Point '+position)
    const xyz_sha256=hash(xyz)
    const input_json=JSON.stringify({...q,...axis,rdkit_version,rdkit_id:17,source_xyz_sha256:fields.source_xyz_sha256,
      schema:'molweave.xtb-torsion.v1',method:'GFN2-xTB',task:'singlepoint',medium:'gas',tblite:'0.8.0',
      system_id:'s1',charge:0,multiplicity:1,uhf:0,threads:1,max_seconds:60,batch_max_seconds:300,
      accuracy:.1,max_iter:250,bonds,fragments:[],electronic_temperature_k:300,angle_unit:'degree',batch_source:'torsion',source_digest,
      source_status:'partial',torsion_position:position,elements,positions_angstrom,xyz_sha256,target_deg,actual_deg})
    return {position,target_deg,actual_deg,xyz,xyz_sha256,input_json}
  })
  const settings={...fields,...axis,method:'GFN2-xTB',charge:0,multiplicity:1,seconds_per_frame:60,timeout_seconds:300,
    preview_id:'A'.repeat(32),rationale:'<img src=bad>',references:['<script>'],frames}
  const preview=structuredClone({...settings,available:true,detail:'<svg onload=bad>'})
  const h={...q,run_id:'b'.repeat(12),rdkit_id:17,recorded_at:'2026-01-02T10:10:10Z',
    summary:stop?'第 4 点达到运行时限':'示例',status:stop||'success'}
  p.torsion_batches=[h]
  const result=structuredClone({...settings,...h,source_recorded_at:r.recorded_at,source_digest,
    kj_mol_per_eh:2625.49964,minimum_positions:stop?[]:[2,6],frames:frames.map((f,i)=>{
      const status=!stop||i<3?'success':i===3?stop:'skipped'
      const energy_eh=status==='success'?(i===1||i===5?-10:-9.99+i*.001):null
      return {...f,status,energy_eh,relative_kj_mol:stop?null:(energy_eh+10)*2625.49964,
        xtb_version:status==='success'?'0.8.0':'',message:'示例'}
    })})
  return {p,r,h,q,options,preview,result}
}
test('one explicit RDKit rank, orientation, original bond graph and ±180° endpoint',async()=>{
  const {p,r,q,preview,options}=fixture()
  const model=await checkOptions(p,r,q,options)
  assert.match(torsionEntry(p,r,0),/torsionOpen/)
  assert.match(selectors(options,model),/C1–C2–C3–C4/)
  assert.match(selectors({...options,axes:[]},model),/没有可用/)
  const {frames}=await checkScan(p,r,q,preview,{options})
  assert.equal(frames.length,12)
  assert.equal(frames[0].bonds,p.structures[0].bonds)
  const markup=workspace(preview,model)
  assert.match(markup,/torsion-consent/)
  assert.doesNotMatch(markup,/<img |<svg onload|<script>|ts-curve/)
  assert.doesNotMatch(workspace({...preview,available:false},model),/torsionRun|torsion-consent/)
  for(const edit of [s=>s.atoms.reverse(),s=>s.atoms[0]=5,s=>s.atoms[3]=s.atoms[0],s=>s.initial_deg=-60,
    s=>s.fixed_atoms.pop(),s=>s.rotating_atoms.push(5)]) {
    const v=structuredClone(options)
    edit(v.axes[0])
    await assert.rejects(checkOptions(p,r,q,v))
  }
  p.structures[0].bonds.push([1,4,1])
  await assert.rejects(checkOptions(p,r,q,options))
  p.events=[]
  assert.equal(torsionEntry(p,r,0),'')
})
test('reject stale rank, shifted point, wrong input and sign, bad fractions and wrong budgets',async()=>{
  const {p,r,q,preview,options}=fixture()
  for(const edit of [v=>v.rank=1,v=>v.atoms[1]=4,v=>v.rdkit_id=2,v=>v.source_run_id='a'.repeat(11)+'1',
    v=>v.method='xTB',v=>v.timeout_seconds=400,v=>v.seconds_per_frame=61,v=>v.frames.pop(),v=>v.frames.reverse(),
    v=>v.frames[1].actual_deg=150,v=>v.frames[3].actual_deg=NaN,v=>v.frames[11].target_deg=180,
    v=>v.frames[1].input_json=v.frames[0].input_json,v=>v.frames[1].xyz+=' ',v=>v.frames[0].energy_eh=0,
    v=>v.frames[0].input_json=v.frames[0].input_json.replace('"charge":0','"charge":1')]) {
    const v=structuredClone(preview)
    edit(v)
    await assert.rejects(checkScan(p,r,q,v,{options}))
  }
})
test('the same 12 points determine all unrounded ties and only full success has a curve',async()=>{
  const {p,h,r,result}=fixture()
  const {model}=await checkScan(p,r,h,result,{h})
  const html=workspace(result,model)
  assert.match(html,/并列最低采样点　-150°、-30°/)
  assert.equal(html.match(/<circle /g).length,12)
  assert.doesNotMatch(html,/torsionRun/)
  for(const edit of [v=>v.minimum_positions.pop(),v=>v.frames[5].relative_kj_mol=.1,v=>v.frames[2].energy_eh=NaN,
    v=>v.frames[1].status='failed',v=>v.run_id='d'.repeat(12),v=>v.kj_mol_per_eh=2600,v=>v.source_digest=hash('else')]) {
    const v=structuredClone(result)
    edit(v)
    await assert.rejects(checkScan(p,r,h,v,{h}))
  }
})
test('timeout or cancellation retains only completed electronic energies, rejects later successes',async()=>{
  for(const state of ['failed','cancelled']) {
    const {p,h,r,result}=fixture(state)
    const {model}=await checkScan(p,r,h,result,{h})
    assert.match(report(result),/下载诊断/)
    const html=workspace(result,model)
    assert.match(report(result),/第 4 点达到运行时限/)
    assert.doesNotMatch(html,/ts-curve|最低采样点|ΔE/)
    for(const edit of [v=>v.minimum_positions=[1],v=>v.frames[0].relative_kj_mol=0,
      v=>v.frames[6]={...v.frames[6],status:'success',energy_eh:-1},v=>v.frames[3].energy_eh=-1]) {
      const v=structuredClone(result)
      edit(v)
      await assert.rejects(checkScan(p,r,h,v,{h}))
    }
  }
})
test('job identity and plan switches protect independent scan history',()=>{
  const {p,h,r}=fixture()
  assert.equal(recordSource(p,h),r)
  assert.match(torsionHistory(p),/torsionResult/)
  assert.equal(torsionHistory({...p,selected_plan_id:'xtb-gfn2'}),'')
  assert.doesNotMatch(torsionHistory({...p,torsion_batches:[h,h]}),/torsionResult/)
  const job={project_id:p.id,id:'c'.repeat(32),status:'running',torsion_batch_id:'d'.repeat(12)}
  const valid=(x,prev)=>sameBatchJob(p,x,prev,'torsion_batch_id',history)
  assert.ok(valid(job))
  for(const patch of [{project_id:'other'},{id:'a'.repeat(32)},{torsion_batch_id:h.run_id},
    {torsion_batch_id:'e'.repeat(12)},{torsion_batch_id:null,conformer_batch_id:job.torsion_batch_id}])
    assert.ok(!valid({...job,...patch},job))
  const v={preview_id:'test',current_plan_id:p.selected_plan_id,plan_id:'other',requires_confirmation:true,warnings:[],
    counts:{results:1,files:1,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,torsion_batches:1}}
  assert.match(switchPrompt(p,{id:'other'},v,false),/扭转扫描 1 批/)
  v.counts.torsion_batches=0
  assert.throws(()=>switchPrompt(p,{id:'other'},v,false))
})
