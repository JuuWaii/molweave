// Artificial point coordinates for projection / validation only, no SCF.
import test from 'node:test'
import assert from 'node:assert/strict'
import {digest} from '../assets/precision.js'
import {draftXYZ} from '../assets/scene.js'
import {switchPrompt} from '../assets/switch.js'
import {verifyESP,verifyPoints} from '../assets/esp.js'
import {verifyJob} from '../assets/pyscf-task.js'
import {espEntry,espHistory,preview,viewer,summary} from '../assets/esp-view.js'
import {color,potential,pick,locate,orient,project,rotate,createView,palette,closestAtom} from '../assets/esp-plot.js'

const xyz='2\nsynthetic\nH 0 0 0\nH 0 0 0.74\n'
const plan_id='hf-sto3g',run='a'.repeat(12)
const header={plan_id,system_id:'s1',status:'success',run_id:run,created_at:'2026-01-01T00:00:00Z',
  method:'HF',basis:'STO-3G',point_count:6,minimum_au:-.13,maximum_au:.22}
const p={id:'p',selected_plan_id:plan_id,plans:[{id:plan_id,ready:true}],systems:[{text:xyz,id:'s1',charge:0,multiplicity:1}],
  structures:[{xyz,id:'s1',...draftXYZ(xyz)}],esp_runs:[header]}
const bohr=.52917721092,pad=5.5*bohr
const grid={size:49,origin_angstrom:[-pad+.008*bohr,-pad,-pad],step_angstrom:[2*pad/48,2*pad/48,(2*pad+.74)/48],margin_bohr:5.5}
const edges=[[0,17,24,24,.45],[0,30,24,24,.5],[1,24,17,24,.1],[1,24,30,24,.2],[2,24,24,15,.2],[2,24,24,32,.8]]
const points=edges.map(([a,x,y,z,t],i)=>[
  ...[x,y,z].map((n,k)=>grid.origin_angstrom[k]+(n+(k===a?t:0))*grid.step_angstrom[k]),
  [-.13,.22,-.05,.05,0,1e-8][i]])
const v={...header,grid,edges,points,schema:'molweave.esp.v1',task:'esp',unit:'Angstrom',bohr_angstrom:bohr,
  size:49,margin_bohr:5.5,isovalue:.001,color_limit:.05,density_unit:'e/bohr^3',potential_unit:'Eh/e',
  reference:'RHF',charge:0,multiplicity:1,electrons:2,basis_functions:2,atom_count:2,fragment_count:0,
  grid_level:null,pyscf_version:'2.15.0',conv_tol:1e-10,max_cycle:80,threads:1,max_memory_mb:512,timeout_seconds:300,
  medium:'gas',source_sha256:await digest(xyz),xyz,atoms:[0,.74].map((z,i)=>({index:i+1,element:'H',xyz_angstrom:[0,0,z]})),
  input_sha256:'2'.repeat(64),geometry_sha256:await digest(xyz),expires_in:600,preview_id:'f'.repeat(32),
  available:false,limitations:[],detail:'<unsafe>',warnings:['<unsafe>'],producer_version:'0.58.0',
  cube_sha256:{'density.cube':'d'.repeat(64),'potential.cube':'f'.repeat(64)},
  iterations:2,trace_ds:2,energy_hartree:-1,versions:{pyscf:'2.15.0',numpy:'<unsafe>',python:'3.11.7'},
  minimum_index:0,maximum_index:1,below_scale:1,above_scale:1,boundary_max_density:1e-10}

test('ESP uses the normalized geometry and gas phase budget for its own approved plan',async()=>{
  await verifyESP(p,v)
  for(const delta of [{task:'frontier'},{schema:'?'},{xyz:xyz+' '},{isovalue:.0001},{unit:'bohr'},{potential_unit:'eV'},
    {color_limit:.6},{grid:{...grid,origin_angstrom:[-pad,-pad,-pad]}},{grid:{...grid,origin_angstrom:[-99,-99,-99]}},{grid:{...grid,step_angstrom:[.1,.1,.1]}},
    {atoms:v.atoms.slice().reverse()},{medium:'water'},{charge:1},{electrons:1},{available:1},{preview_id:'bad'},
    {expires_in:0},{timeout_seconds:3600},{threads:3},{pyscf_version:'other'},{source_sha256:'2'.repeat(64)}])
    await assert.rejects(verifyESP(p,{...v,...delta}))
  assert.doesNotMatch(preview(v),/esp-consent|espRun|<unsafe>/)
  assert.match(preview({...v,available:true}),/data-act="espRun" disabled/)
})
test('bind the run to the saved header and reject nonconvergence or an open isosurface',async()=>{
  await verifyESP(p,v,run)
  for(const delta of [{run_id:'b'.repeat(12)},{minimum_au:-.14},{point_count:30},{iterations:0},{trace_ds:1},{cube_sha256:{}},
    {boundary_max_density:.001},{energy_hartree:Infinity},{producer_version:'0.57.0'},
    {versions:{pyscf:'0'}},{status:'cancelled'},{warnings:[null]}]) await assert.rejects(verifyESP(p,{...v,...delta},run))
  for(const esp_runs of [[header,header],undefined,[{...header,plan_id:'pbe0-svp'}]])
    await assert.rejects(verifyESP({...p,esp_runs},v,run))
})
test('invalid points, edge numbers, crossing positions, extrema and clipping counts fail closed',()=>{
  verifyPoints(v)
  const first=f=>[f,...points.slice(1)],edge=f=>[f,...edges.slice(1)]
  for(const delta of [{points:null},{point_count:1},{minimum_index:-1},{maximum_index:0},{above_scale:2},{below_scale:0},
    {points:first([0,0,0,0])},{points:first([...points[0].slice(0,3),Infinity])},{edges:edge([0,17,24,24,-.1])},
    {edges:edge([3,17,24,24,.45])},{edges:edge([0,17,24.1,24,.45])},{edges:edge([0,48,24,24,.1])},
    {edges:edge(edges[1]),points:first([...points[1].slice(0,3),-.13])}])
    assert.throws(()=>verifyPoints({...v,...delta}))
})
test('uniform zero-centered colors, saturated values and optional charged view leave data intact',()=>{
  assert.equal(color(0),'rgb(255,255,255)')
  assert.equal(color(-1),color(-.05))
  assert.equal(color(.9),color(.05))
  assert.notEqual(color(.01),color(-.01))
  assert.notEqual(potential(1e-10),potential(0))
  assert.match(potential(.123),/^\+/)
  const s=createView(v)
  assert.deepEqual([s.below,s.above],[1,1])
  palette(s,true)
  assert.equal(s.limit,.05)
  const t=createView({...v,charge:1})
  palette(t,true)
  assert.equal(t.limit,.6)
  assert.deepEqual([t.below,t.above],[0,0])
  assert.notEqual(t.colors[0],s.colors[0])
  assert.equal(t.data.points[0][3],-.13)
  assert.match(summary({...v,minimum_au:.09}),/均为正势/)
  assert.match(summary({...v,maximum_au:-.1}),/均为负势/)
  assert.doesNotMatch(viewer(t),/<unsafe>/)
})
test('depth picking follows the front draw order, every point can be selected independently',()=>{
  const s=createView(v)
  orient(s,'XY')
  const f=project(s,600,390),pt=f.nodes.find(n=>n.id===4)
  assert.equal(pick(f,pt.x,pt.y),5)
  assert.equal(pick(f,0,0),-1)
  const first=f.nodes.find(n=>n.id===0),last=f.nodes.find(n=>n.id===1)
  assert.ok(Math.abs((last.x-first.x)/f.scale-(points[1][0]-points[0][0]))<1e-10)
  for(let i=0;i<6;i++){
    locate(s,i)
    assert.equal(project(s,256,232).selected.id,i)
    const {atom,distance}=closestAtom(s)
    assert.ok(Number.isFinite(distance))
    assert.ok(atom.index===1||atom.index===2)
    rotate(s,12,-4)
    assert.equal(s.selected,i)
    for(const v of s.basis) assert.ok(Math.abs(Math.hypot(...v)-1)<1e-12)
  }
  assert.deepEqual(v.points,points)
})
test('independent history, authorization, old records and switch guard',()=>{
  const boot={capabilities:{}}
  assert.match(espEntry(p,boot),/espOpen/)
  assert.equal(espEntry({...p,selected_plan_id:'xtb-gfn2'},boot),'')
  assert.equal(espHistory({...p,esp_runs:undefined,frontier_runs:[header]}),'')
  assert.match(espHistory(p),/espView/)
  const job={id:'1'.repeat(32),project_id:p.id,esp_run_id:'2'.repeat(12),status:'running'}
  verifyJob(p,job,null,'esp')
  assert.throws(()=>verifyJob(p,{...job,esp_run_id:run},job,'esp'))
  assert.throws(()=>verifyJob(p,job))
  const target={id:'pbe0-svp'},change={current_plan_id:plan_id,plan_id:target.id,requires_confirmation:true,preview_id:'a',
    counts:{results:0,files:0,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,esp_runs:1}}
  assert.match(switchPrompt(p,target,change,false),/静电势 1 次/)
  assert.throws(()=>switchPrompt(p,target,{...change,requires_confirmation:false},false))
  assert.throws(()=>switchPrompt(p,target,{...change,counts:{...change.counts,esp_runs:0}},false))
})
