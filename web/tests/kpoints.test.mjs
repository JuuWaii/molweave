import assert from 'node:assert/strict'
import test from 'node:test'
import {
  gridEntry, gridController, gridRuns, validGridPreview, validImportPreview, validGridResult,
  gridPreviewHTML, gridResultHTML, importReviewHTML
} from '../assets/grid.js'
import { validOrigin } from '../assets/grid-import.js'
import { consistentEnergy, validSampling, samplingTable } from '../assets/kpoints.js'
import { switchPrompt } from '../assets/switch.js'

// Independent fixtures. The second cell has oblique b and c vectors.
const cubic=a=>[[a,0,0],[0,a,0],[0,0,a]]
const si={cell:cubic(5.43),volume:160.103007,
  norms:[1,1,1].map(()=>2*Math.PI/5.43),
  meshes:[[3,3,3],[4,4,4],[5,5,5]]}
const skew={cell:[[4,0,0],[1,6,0],[1.5,0,8]],volume:192,
  norms:[2*Math.PI*Math.hypot(1/4,1/24,1.5/32),2*Math.PI/6,2*Math.PI/8],
  meshes:[[5,3,2],[6,4,3],[7,5,4]]}
const repeated={cell:cubic(9),volume:729,norms:[1,1,1].map(()=>2*Math.PI/9),meshes:[[2,2,2],[3,3,3],[3,3,3]]}
const tooDense={cell:cubic(3.2),volume:32.768,norms:[1,1,1].map(()=>2*Math.PI/3.2),meshes:[[5,5,5],[7,7,7],[9,9,9]]}

function sample(cell=si) {
  const cp={id:'cp2k-pbe',ready:true,engines:['cp2k'],method:'PBE',basis:'Synthetic'}
  const system={name:'SYNTHETIC ONLY',id:'s1',role:'bulk',format:'poscar',charge:0,multiplicity:1}
  const run={id:'a'.repeat(32),status:'success',plan_id:cp.id,created_at:'2026-01-12T00:00:00Z'}
  const project={id:'synthetic',selected_plan_id:cp.id,plans:[cp],systems:[system],kpoint_runs:[run],
    files:[{scope:'plan',system_id:'s1',path:'inputs/cp2k/s1-cp2k-pbe.inp',sha256:'e'.repeat(64)}],
    structures:[{periodic:true,atoms:[{element:'Si'},{element:'O'}],cell:cell.cell}]}
  const points=cell.meshes.map((k_mesh,i)=>({id:'abc'[i],cutoff_ry:500,rel_cutoff_ry:60,k_mesh,
    target_spacing_inv_a:[.4,.32,.24][i],nominal_points:k_mesh.reduce((a,b)=>a*b,1),
    spacing_inv_a:cell.norms.map((b,j)=>Number((b/k_mesh[j]).toFixed(12)))}))
  const base={experiment:'kpoints',plan_id:cp.id,atom_count:2,source_sha256:'c'.repeat(64),
    method:cp.method,basis:cp.basis,volume_a3:cell.volume,k_mesh:cell.meshes[1],warnings:[],
    max_scf:120,eps_scf:1e-7,base_input_sha256:'e'.repeat(64),system_id:'s1',cell:cell.cell,d3:false,
    charge:0,multiplicity:1,elements:['Si','O'],timeout:900,point_timeout:300,
    inputs_sha256:Object.fromEntries(points.map(t=>[t.id,t.id.repeat(64)]))}
  const decks=Object.fromEntries(points.map(t=>[t.id,[
    'PROJECT mw_s1_pbe_k_'+t.id,'RUN_TYPE ENERGY_FORCE','CUTOFF 500','REL_CUTOFF 60','MAX_SCF 120',
    'EPS_SCF 1.0E-7','SCHEME MONKHORST-PACK '+t.k_mesh.join(' ')].join('\n')]))
  const preview={...base,system_name:system.name,preview_id:'b'.repeat(32),points,decks,
    ready:false,detail:'TEST ONLY <script>'}
  const energy=['-8.000001','-8.000003','-8.000000']
  const result={...base,status:'success',run_id:run.id,created_at:run.created_at,snapshot_id:'d'.repeat(32),
    points:points.map((t,i)=>({...t,status:'success',energy_eh:Number(energy[i]),message:'synthetic',
      energy_eh_printed:energy[i],scf_steps:12})),
    comparisons:['ab','bc','ac'].map(([from,to],i)=>({from,to,parameter:'KPOINTS',
      delta_mev_per_atom:[-2,3,1][i]*1e-6*27211.386245981/2,
      max_force_delta_ev_a:i?0:1.234567890123e-14,atom:2,element:'O'}))}
  return {project,preview,result}
}

test('silicon and oblique sampling grids validate reciprocal rows, actual spacings, source and budgets',()=>{
  for(const c of [si,skew]) {
    const {project:p,preview:v}=sample(c)
    const valid=x=>validGridPreview(p,x,true)
    assert.ok(valid(v))
    assert.equal(validGridPreview(p,v),false)
    assert.equal(validGridPreview({...p,files:[]},v,true),false)
    assert.equal(valid({...v,base_input_sha256:'a'.repeat(64)}),false)
    const html=gridPreviewHTML(v,true)
    assert.match(html,/kpointsInputs/)
    assert.match(html,/三档名义合计/)
    assert.match(html,/不可约点/)
    assert.match(html,/Γ/)
    assert.doesNotMatch(html,/kpointsRun|kpoints-consent|<script>|四点/)
    assert.match(gridPreviewHTML({...v,ready:true},true),/data-act="kpointsRun" disabled/)
    for(const patch of [{experiment:undefined},{system_id:'s2'},{d3:true},{k_mesh:[2,2,2]},{atom_count:1},
      {elements:['O','Si']},{timeout:1200},{point_timeout:299},{eps_scf:1e-6},{max_scf:100},
      {volume_a3:c.volume*.5},{decks:{}},{cell:c.cell.toReversed()},{inputs_sha256:{}}]) assert.ok(!valid({...v,...patch}))
    for(const patch of [{k_mesh:[4,4,4]},{cutoff_ry:650},{rel_cutoff_ry:80},{target_spacing_inv_a:.41},
      {spacing_inv_a:[.1,.2,.3]},{nominal_points:0},{id:'d'},{energy_eh:2},{status:'success'}])
      assert.ok(!valid({...v,points:[{...v.points[0],...patch},...v.points.slice(1)]}))
    for(const a of [v.decks.b,v.decks.a+'<b>',v.decks.a+'\nCUTOFF 500',v.decks.a.replace('120','100')])
      assert.ok(!valid({...v,decks:{...v.decks,a}}))
  }
  for(const c of [repeated,tooDense]) assert.ok(!validSampling(sample(c).preview,c.cell))
  const info=samplingTable(sample(skew).preview)
  assert.match(info,/0.32389/)
  assert.match(info,/0.34907/)
  assert.match(info,/0.39270/)
})

test('only a matching three-level result gives adjacent and end-to-end changes, preserving tiny and printed values',()=>{
  const {project:p,result:r}=sample()
  const valid=x=>validGridResult(p,x,r.run_id,true)
  assert.ok(valid(r))
  assert.ok(!validGridResult(p,r,r.run_id))
  const html=gridResultHTML(r,p.structures[0],true)
  assert.match(html,/不单调/)
  assert.match(html,/1\.234567890123e-14/)
  assert.match(html,/-8\.000000/)
  assert.match(html,/O2/)
  assert.match(html,/A → C/)
  assert.match(html,/kpointsDownload/)
  assert.doesNotMatch(html,/四点|NaN|Infinity|gridDownload|待复核/)
  for(const patch of [{to:'c'},{parameter:'CUTOFF'},{element:'Si'},{atom:3},{max_force_delta_ev_a:-1},{delta_mev_per_atom:1}])
    assert.ok(!valid({...r,comparisons:[{...r.comparisons[0],...patch},...r.comparisons.slice(1)]}))
  for(const patch of [{scf_steps:null},{energy_eh:Infinity},{energy_eh_printed:'-8.0'},{status:'failed'}])
    assert.ok(!valid({...r,points:[{...r.points[0],...patch},...r.points.slice(1)]}))
  assert.ok(consistentEnergy('-80.000000000000001','-80',1,27211.386245981e-15))
  assert.ok(consistentEnergy('-1.2E-8','-0.000000012',1,0))
  assert.ok(!consistentEnergy('-80.000000000000001','-80',1,0))
  assert.ok(!consistentEnergy('0','0E999999',1,0))
})

test('incomplete results have no deltas, and never present a successful batch',()=>{
  for(const status of ['cancelled','failed']) {
    const {project:p,result:r}=sample()
    p.kpoint_runs[0].status=r.status=status
    r.points=r.points.map((t,i)=>!i?t:{...t,status:i===1?status:'skipped',energy_eh:null,energy_eh_printed:null,scf_steps:null})
    assert.ok(!validGridResult(p,r,r.run_id,true))
    r.comparisons=[]
    assert.ok(validGridResult(p,r,r.run_id,true))
    const html=gridResultHTML(r,p.structures[0],true)
    assert.match(html,/诊断 ZIP/)
    assert.doesNotMatch(html,/cg-deltas|cg-scale|复核通过|本批两次加密/)
  }
})

test('foreign k-point receipts are isolated from real-space runs, earlier versions and local provenance',()=>{
  const {project:p,preview:v,result:r}=sample()
  const origin={kind:'external',archive_sha256:'f'.repeat(64),source_sha256:'e'.repeat(64),
    archive_version:'0.27.0',run_version:'0.27.0',cp2k_version:'2025.1',
    run_id:'d'.repeat(32),created_at:'2026-01-10T10:04:00.000+00:00'}
  const view={...r,system_name:v.system_name,preview_id:v.preview_id,origin}
  for(const k of ['run_id','snapshot_id','created_at']) delete view[k]
  const valid=x=>validImportPreview(p,x,origin.archive_sha256,true)
  assert.ok(valid(view))
  assert.ok(valid({...view,origin:{...origin,archive_version:'0.28.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.28.0',archive_version:'0.28.0'}}))
  assert.ok(!valid({...view,origin:{...origin,run_version:'0.28.0'}}))
  for(const run_version of ['0.27.0','0.28.0','0.29.0','0.30.0','0.31.0','0.32.0','0.33.0','0.34.0','0.35.0','0.36.0','0.37.0','0.38.0','0.39.0','0.40.0','0.41.0','0.42.0','0.43.0','0.44.0','0.45.0','0.46.0','0.47.0','0.48.0','0.49.0','0.50.0','0.51.0','0.52.0','0.53.0','0.54.0','0.55.0','0.56.0','0.57.0','0.58.0','0.59.0','0.60.0','0.61.0','0.62.0','0.63.0','0.64.0','0.65.0','0.66.0','0.67.0','0.68.0','0.69.0','0.70.0','0.71.0','0.72.0','0.73.0','0.74.0','0.75.0','0.76.0','0.77.0','0.78.0','0.79.0','0.80.0','0.81.0','0.82.0','0.83.0','0.84.0','0.85.0','0.86.0','0.87.0','0.88.0','0.89.0','0.90.0','0.91.0','0.92.0','0.93.0','0.94.0','0.95.0','0.96.0','0.97.0','0.98.0','0.99.0','0.100.0']) {
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.100.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.101.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.102.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.103.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.104.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.105.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.106.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.107.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.108.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.109.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.110.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.111.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.112.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.113.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.114.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.115.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.116.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.117.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.118.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.119.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.120.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.121.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.122.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.123.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.124.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.125.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.126.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.127.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.128.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.129.0'}}))
    assert.ok(valid({...view,origin:{...origin,run_version,archive_version:'0.130.0'}}))
  }
  assert.ok(valid({...view,origin:{...origin,run_version:'0.101.0',archive_version:'0.101.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.101.0',archive_version:'0.102.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.101.0',archive_version:'0.103.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.101.0',archive_version:'0.104.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.102.0',archive_version:'0.102.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.102.0',archive_version:'0.103.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.102.0',archive_version:'0.104.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.103.0',archive_version:'0.103.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.103.0',archive_version:'0.104.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.104.0',archive_version:'0.104.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.104.0',archive_version:'0.105.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.105.0',archive_version:'0.105.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.105.0',archive_version:'0.106.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.106.0',archive_version:'0.106.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.106.0',archive_version:'0.107.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.107.0',archive_version:'0.107.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.107.0',archive_version:'0.108.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.108.0',archive_version:'0.108.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.108.0',archive_version:'0.109.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.109.0',archive_version:'0.109.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.109.0',archive_version:'0.110.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.110.0',archive_version:'0.110.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.110.0',archive_version:'0.111.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.111.0',archive_version:'0.111.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.111.0',archive_version:'0.112.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.112.0',archive_version:'0.112.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.112.0',archive_version:'0.113.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.113.0',archive_version:'0.113.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.113.0',archive_version:'0.114.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.114.0',archive_version:'0.114.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.114.0',archive_version:'0.115.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.115.0',archive_version:'0.115.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.115.0',archive_version:'0.116.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.116.0',archive_version:'0.116.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.116.0',archive_version:'0.117.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.117.0',archive_version:'0.117.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.117.0',archive_version:'0.118.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.118.0',archive_version:'0.118.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.118.0',archive_version:'0.119.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.119.0',archive_version:'0.119.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.119.0',archive_version:'0.120.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.120.0',archive_version:'0.120.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.120.0',archive_version:'0.121.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.121.0',archive_version:'0.121.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.121.0',archive_version:'0.122.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.122.0',archive_version:'0.122.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.122.0',archive_version:'0.123.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.123.0',archive_version:'0.123.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.123.0',archive_version:'0.124.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.124.0',archive_version:'0.124.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.124.0',archive_version:'0.125.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.125.0',archive_version:'0.125.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.125.0',archive_version:'0.126.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.126.0',archive_version:'0.126.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.126.0',archive_version:'0.127.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.127.0',archive_version:'0.127.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.127.0',archive_version:'0.128.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.128.0',archive_version:'0.128.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.128.0',archive_version:'0.129.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.129.0',archive_version:'0.129.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.129.0',archive_version:'0.130.0'}}))
  assert.ok(valid({...view,origin:{...origin,run_version:'0.130.0',archive_version:'0.130.0'}}))
  assert.ok(!valid({...view,origin:{...origin,run_version:'0.29.0',archive_version:'0.28.0'}}))
  assert.ok(!valid({...view,origin:{...origin,run_version:'0.30.0',archive_version:'0.29.0'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.101.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.102.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.103.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.104.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.105.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.106.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.107.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.108.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.109.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.110.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.111.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.112.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.113.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.114.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.115.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.116.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.117.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.118.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.119.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.120.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.121.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.122.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.123.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.124.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.125.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.126.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.127.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.128.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.129.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.130.1'}}))
  assert.ok(!valid({...view,origin:{...origin,archive_version:'0.131.0'}}))
  assert.ok(!validImportPreview(p,view,origin.archive_sha256))
  assert.match(importReviewHTML(view,p.structures[0],true),/三份计算输入完全相同/)
  const earlier={...origin,run_version:'0.26.0'}
  assert.ok(validOrigin(earlier))
  assert.ok(!valid({...view,origin:earlier}))
  assert.ok(!valid({...view,origin:{...origin,run_id:r.run_id}}))
  assert.ok(!validGridResult(p,{...r,origin},r.run_id,true))
  p.kpoint_runs[0].origin=origin
  assert.ok(validGridResult(p,{...r,origin},r.run_id,true))
  assert.ok(!valid(view))
  assert.match(gridResultHTML({...r,origin},p.structures[0],true),/派生复核包/)
})

test('k-point index and plan switch are independent, with no stale receipt after a project switch',async()=>{
  const {project,preview}=sample()
  assert.deepEqual(gridRuns(project),[])
  assert.match(gridEntry(project,true),/kpointsResult/)
  assert.doesNotMatch(gridEntry(project),/kpointsResult|gridResult/)
  const target={id:'cp2k-pbe-d3'}
  const change={preview_id:'test',plan_id:target.id,current_plan_id:project.selected_plan_id,requires_confirmation:true,
    counts:{results:0,files:0,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,kpoint_runs:1}}
  assert.match(switchPrompt(project,target,change,false),/k 点采样 1 批/)
  assert.throws(()=>switchPrompt(project,target,{...change,requires_confirmation:false},false))
  const state={project,step:2},requests=[]
  let resolve
  const ui=gridController({state,endpoint:p=>p,busy:(_,fn)=>fn(),api:(url,body)=>{
    requests.push([url,body])
    return new Promise(accept=>{resolve=accept})
  },dialog:()=>assert.fail('unexpected dialog')})
  const pending=ui.actions.kpointsPreview({dataset:{act:'kpointsPreview'}})
  state.project={...project,id:'other'}
  resolve(preview)
  await pending
  ui.destroy()
  ui.actions.kpointsRun({dataset:{act:'kpointsRun'}})
  assert.deepEqual(requests,[['/cp2k/kpoints/preview',{plan_id:project.selected_plan_id}]])
})
