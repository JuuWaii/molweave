import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { conformerEntry, conformerHistory, conformerRequest, checkConformerPreview, validConformerResult,
  conformerReport, sameJob } from '../assets/conformer-pbe0.js'
import { switchPrompt } from '../assets/switch.js'

const hash=s=>createHash('sha256').update(s).digest('hex')
// Browser contract fixtures only. These numbers intentionally put the two
// zeroes on different rows, and do not describe a chemistry calculation.
function fixture(ranks=[3,2],failure='') {
  const plan_id='rdkit-conformers',run_id='a'.repeat(12),source_digest=hash(run_id),rdkit_version='2026.09.3'
  const r={status:'partial',system_id:'s1',source:'rdkit',engine:'rdkit',run_id,plan_id,
    recorded_at:'2026-01-01T10:10:10Z',parameters:{rdkit_version},representative_count:6,
    values:[{label:'最低 MMFF94s 势能',value:-2}]}
  const files=['.xyz','.csv','.sdf','-audit.csv','-lowest.xyz'].map(ext=>({scope:'result',run_id,system_id:'s1',
    path:`results/${run_id}/output/s1-conformers${ext}`,sha256:hash(ext)}))
  const atoms=['C','H','H','H','H'].map(element=>({element}))
  const p={id:'f'.repeat(32),selected_plan_id:plan_id,results:[r],systems:[{id:'s1',text:'C',charge:0,multiplicity:1}],
    structures:[{id:'s1',atoms}],events:[{run_id,source_digest,action:'rdkit'}],files}
  const q=conformerRequest(p,r,ranks)
  const h={...q,run_id:'b'.repeat(12),summary:'合成示例',recorded_at:'2026-01-02T10:10:10Z',status:failure||'success'}
  p.conformer_batches=[h]
  const fields={rdkit_version,atom_count:5,heavy_atom_count:1,electrons:10,method:'PBE0',basis:'def2-SVP',charge:0,multiplicity:1,
    grid_level:3,conv_tol:1e-10,max_cycle:80}
  const preview={...q,...fields,preview_id:'z'.repeat(32),expires_in:600,seconds_per_frame:300,timeout_seconds:300*ranks.length,representative_count:6,
    available:false,detail:'未配置',partial:true,warnings:['原采样仅部分成功'],rationale:'合成示例',references:[],recorded_at:r.recorded_at}
  preview.frames=ranks.map((rank,i)=>{
    const xyz_title=`Representative ${rank} MMFF94s relative ${rank-1}.00000000 kcal/mol`
    const coords=atoms.map((a,j)=>[a.element,[rank,j,0]])
    const xyz=['5',xyz_title,...coords.map(([s,v])=>[s,...v].join(' '))].join('\n')+'\n'
    const base={position:i+1,rank,rdkit_id:22-rank,source_run_id:run_id,xyz_sha256:hash(xyz)}
    const input={...base,...fields,xyz_title,atoms:coords,source_status:r.status,source_smiles_sha256:hash('C'),
      schema:'molweave.conformer-pbe0.v1',plan_id,system_id:'s1',task:'conformer-pbe0',pyscf_version:'2.15.0',
      reference:'RKS',medium:'gas',unit:'Angstrom',threads:1,max_seconds:300,max_memory_mb:512,density_fitting:false,dispersion:false}
    return {...base,xyz,input_json:JSON.stringify(input),mmff_kcal_mol:rank-3}
  })
  const result={...preview,...h,source_digest,source_recorded_at:r.recorded_at,kj_mol_per_eh:2625.49964,kj_mol_per_kcal:4.184}
  const compare=!failure&&ranks.length>1
  result.frames=preview.frames.map((f,i)=>{
    const ok=!failure||i===0
    return {...f,energy_eh:ok?-40+i/4096:null,cycles:ok?9:null,pyscf_version:ok?'2.15.0':'',message:'TEST',
      status:ok?'success':i===1?failure:'skipped',
      pbe0_relative_kj_mol:compare?i/4096*2625.49964:null,mmff_relative_kj_mol:compare?(f.rank-Math.min(...ranks))*4.184:null}
  })
  result.minima=compare?{energy_eh:-40,mmff_kcal_mol:Math.min(...ranks)-3}:null
  return {p,r,q,h,preview,result}
}
test('explicit 1–4 representative ranks in selection order, with digest and the audited source',()=>{
  const {p,r}=fixture()
  assert.deepEqual(conformerRequest(p,r,[2,1]),{plan_id:p.selected_plan_id,source_run_id:r.run_id,ranks:[2,1]})
  assert.deepEqual(conformerRequest(p,r,[4,5,3,6]).ranks,[4,5,3,6])
  assert.match(conformerEntry(p,r,1),/conformerOpen/)
  for(const ranks of [[],[1,2,3,4,5],[1,1],[2,19],[0],['1'],[1.1]]) assert.throws(()=>conformerRequest(p,r,ranks))
  for(const patch of [{events:[]},{files:p.files.slice(1)},{results:[r,r]},{selected_plan_id:'other'},
    {structures:[{...p.structures[0],periodic:true}]}]) assert.throws(()=>conformerRequest({...p,...patch},r,[1]))
  assert.doesNotMatch(conformerEntry({...p,events:[]},r,0),/conformerOpen/)
  assert.equal(conformerHistory({...p,conformer_batches:undefined}),'')
})

test('offline inputs bind original representative, XYZ hash, coordinates and exact active settings',async()=>{
  const {p,r,q,preview}=fixture()
  assert.equal((await checkConformerPreview(p,r,q,preview))[0].atoms[0].x,3)
  for(const change of [v=>v.ranks.reverse(),v=>v.timeout_seconds=500,v=>v.preview_id='bad',v=>v.available=1,
    v=>v.frames[0].xyz+=' ',v=>v.frames[0].rdkit_id=v.frames[1].rdkit_id,v=>v.frames[0].source_run_id='123',
    v=>v.source_run_id='123',v=>v.partial=false,v=>v.representative_count=7,v=>v.electrons=12,
    ...[d=>d.atoms[1][1][0]+=0.00001,d=>d.xyz_sha256=hash('other'),d=>d.source_smiles_sha256=hash('other'),
      d=>d.basis='OTHER',d=>d.rank=2,d=>d.rdkit_id=1,d=>d.threads=2,d=>d.multiplicity=2,d=>d.medium='water',
      d=>d.dispersion=true,d=>d.max_seconds=301].map(fn=>v=>{
        const f=v.frames[0],obj=JSON.parse(f.input_json)
        fn(obj)
        f.input_json=JSON.stringify(obj)
      })
  ]) {
    const v=structuredClone(preview)
    change(v)
    await assert.rejects(checkConformerPreview(p,r,q,v),undefined,String(change))
  }
})
test('both columns zero independently in a selected subset without source representative one',()=>{
  const {p,h,result}=fixture()
  assert.ok(validConformerResult(p,h,result))
  const html=conformerReport(result)
  assert.match(html,/cf-chart/)
  assert.match(html,/4\.184/)
  assert.ok(html.indexOf('代表 3')<html.indexOf('代表 2'))
  for(const change of [v=>v.source_digest=hash('other'),v=>v.run_id='f'.repeat(12),v=>v.source_run_id='b'.repeat(12),
    v=>v.frames.reverse(),v=>v.frames[0].pbe0_relative_kj_mol=2,v=>v.frames[1].mmff_relative_kj_mol=4.184,
    v=>v.kj_mol_per_eh=2625,v=>v.minima.energy_eh+=1,v=>v.frames[1].cycles=81,v=>v.frames[0].energy_eh=NaN,
    v=>v.frames[1].status='failed',v=>v.frames[0].pyscf_version='2.14',v=>v.source_recorded_at=v.recorded_at]) {
    const v=structuredClone(result)
    change(v)
    assert.equal(validConformerResult(p,h,v),false,String(change))
  }
})
test('no chart for one frame, an interrupted batch or an incomplete SCF; escape local diagnostics',()=>{
  for(const {p,h,result} of [fixture([2]),fixture([2,1,3],'cancelled'),fixture([1,2],'failed')]) {
    result.frames.at(-1).message='<a href="file:/injected">'
    assert.ok(validConformerResult(p,h,result))
    assert.doesNotMatch(conformerReport(result),/cf-chart|<a href=/)
    result.frames[0].mmff_relative_kj_mol=0
    assert.equal(validConformerResult(p,h,result),false)
  }
})
test('foreign jobs, reused records and job ID mix-ups are refused',()=>{
  const {p,h}=fixture()
  const job={project_id:p.id,id:'e'.repeat(32),status:'running',conformer_batch_id:'d'.repeat(12)}
  assert.ok(sameJob(p,job))
  for(const patch of [{id:'a'.repeat(32)},{project_id:'wrong'},{status:'COMPLETED'},{conformer_batch_id:h.run_id},
    {conformer_batch_id:'c'.repeat(12)}]) assert.ok(!sameJob(p,{...job,...patch},job))
  assert.doesNotMatch(conformerHistory({...p,conformer_batches:[h,h]}),/conformerResult/)
  const v={preview_id:'test',current_plan_id:p.selected_plan_id,plan_id:'other',requires_confirmation:true,warnings:[],
    counts:{results:1,files:1,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,conformer_batches:1}}
  assert.match(switchPrompt(p,{id:'other'},v,false),/PBE0 构象复算 1 批/)
  v.counts.conformer_batches=2
  assert.throws(()=>switchPrompt(p,{id:'other'},v,false))
})

test('near-degenerate energies retain digits without filling the comparison bars',()=>{
  const {result}=fixture()
  result.frames[0].mmff_relative_kj_mol=1e-9
  result.frames[1].pbe0_relative_kj_mol=1.03e-5
  const html=conformerReport(result)
  assert.match(html,/刻度上限至少为 1 kJ\/mol/)
  assert.match(html,/1e-9/)
  const widths=[...html.matchAll(/<rect class="(?:mmff|pbe0)" width="([^"]+)%"/g)].map(m=>Number(m[1]))
  assert.equal(widths.length,4)
  assert.ok(Math.max(...widths)>0&&Math.max(...widths)<0.01)
})
