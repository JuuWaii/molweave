// Synthetic grid landmarks test CUBE indexing and UX invariants only.
// Real SCF and CUBE comparisons use the opt-in frontier browser suite.
import test from 'node:test'
import assert from 'node:assert/strict'
import { digest } from '../assets/precision.js'
import { draftXYZ } from '../assets/scene.js'
import { frontierEntry, frontierHistory, viewer, preview } from '../assets/frontier-view.js'
import { createView, energy, nearestGrid, position, valueAt, range, nudge, choose, strongest,
  layer, bounds, pointAt, planeName, sliceCSV } from '../assets/frontier-plot.js'
import { verifyFrontier, verifyJob } from '../assets/frontier.js'
import { switchPrompt } from '../assets/switch.js'

const n=49,plan_id='hf-sto3g'
const grid={size:n,origin_angstrom:[-2,-3,-4],step_angstrom:[.1,.2,.3],margin_bohr:4}
const mark=[8,26,11]
function field(sign) {
  const bytes=Buffer.alloc(n**3*8)
  for(const [x,y,z,v] of [[8,26,11,1],[7,26,11,-.5],[7,27,11,.25],[48,48,48,-1e-7]]) {
    bytes.writeDoubleLE(sign*v,8*((x*n+y)*n+z))
  }
  return {values_b64:bytes.toString('base64'),max:sign>0?sign:-sign/2,min:sign>0?-sign/2:sign}
}
const positive=field(1),negative=field(-2)
const levels=[-1,-.5,.25,.25].map((e,i)=>({index:i+1,occupation:i<2?2:0,energy_eh:e,energy_ev:e*27.211386245981}))
const sample={grid,method:'HF',basis:'STO-3G',homo:2,lumo:3,electrons:4,gap_eh:.75,gap_ev:.75*27.211386245981,
  warnings:['近简并 <unsafe>'],run_id:'123abcdef123',levels,orbitals:levels.map((level,i)=>({
    ...level,label:['HOMO-1','HOMO','LUMO','LUMO+1'][i],cube_sha256:String(i).repeat(64),...i%2?positive:negative
  }))}
test('signed frontier samples preserve grid order, anisotropic aspect, labels and shared scale',()=>{
  const s=createView(sample)
  assert.equal(layer(s),11)
  assert.equal(energy(1.4e-9),'1.400e-9')
  assert.equal(energy(0),'0.0000')
  assert.deepEqual([s.a.index,s.b.index],[2,3])
  assert.deepEqual([valueAt(s.a,mark),valueAt(s.b,mark)],[1,-2])
  assert.equal(valueAt(s.a,[7,26,11]),-.5)
  assert.equal(valueAt(s.b,[7,27,11]),-.5)
  assert.equal(range(s),2)
  s.point=[48,48,48]
  assert.equal(range(s),.04)
  assert.equal(valueAt(s.a,s.point),-1e-7)
  s.local=false
  assert.equal(range(s),2)
  s.point[2]=0
  strongest(s)
  assert.equal(layer(s),11)
  assert.deepEqual(nearestGrid(s,position(s,mark)),mark)
  for(const [axis,name,x,y] of [['x','YZ',1,2],['y','XZ',0,2],['z','XY',0,1]]) {
    s.axis=axis
    const g=bounds(s,480)
    assert.equal(planeName(axis),name)
    assert.ok(Math.abs(g.w/g.h-grid.step_angstrom[x]/grid.step_angstrom[y])<1e-10)
    let p=pointAt(s,g,g.left,g.top)
    assert.equal(p[x],0)
    assert.equal(p[y],48)
    p=pointAt(s,g,g.left+g.w,g.top+g.h)
    assert.equal(p[x],48)
    assert.equal(p[y],0)
    s.point=[20,20,20]
    assert.equal(nudge(s,'ArrowUp'),true)
    assert.equal(s.point[y],21)
    nudge(s,'ArrowLeft',5)
    assert.equal(s.point[x],15)
    nudge(s,'PageDown')
    assert.equal(layer(s),19)
    nudge(s,'PageUp',200)
    assert.equal(layer(s),48)
    assert.equal(nudge(s,'End'),false)
  }
})
test('A/B swap keeps a common Cartesian point; plane CSV records the displayed pair at all 2401 points',()=>{
  const s=createView(sample)
  choose(s,'a',3)
  assert.deepEqual([s.a.index,s.b.index],[3,2])
  choose(s,'b',1)
  assert.throws(()=>choose(s,'b',12))
  assert.deepEqual([s.a.index,s.b.index],[3,1])
  for(const [k,axis] of Array.from('xyz').entries()) {
    s.point=[...mark]
    s.axis=axis
    const rows=sliceCSV(s).trim().split('\r\n')
    assert.equal(rows.length,2402)
    assert.match(rows.shift(),/A_bohr\^-3\/2/)
    let matches=0
    for(const row of rows) {
      const parts=row.split(',')
      const p=parts.slice(5,8).map(x=>Number(x)-1)
      assert.equal(p[k],mark[k])
      assert.deepEqual(parts.slice(8,11).map(Number),position(s,p))
      assert.equal(Number(parts[13]),valueAt(s.a,p))
      assert.equal(Number(parts[16]),valueAt(s.b,p))
      if(String(p)===String(mark)) {
        matches++
        assert.deepEqual(parts.slice(11,17),['3','LUMO','-2','1','HOMO-1','-2'])
      }
    }
    assert.equal(matches,1)
  }
})
test('reject non-finite, mismatched fields, false occupancy, wrong units, missing virtual and swapped levels',()=>{
  const f=sample.orbitals[0],bad=Buffer.from(f.values_b64,'base64')
  bad.writeDoubleLE(NaN,0)
  for(const delta of [{label:'LUMO'},{cube_sha256:'123'},{energy_eh:.5},{values_b64:bad.toString('base64')},
    {values_b64:'abc'},{min:-3},{index:0},{occupation:0}]) {
    assert.throws(()=>createView({...sample,orbitals:[{...f,...delta},...sample.orbitals.slice(1)]}))
  }
  for(const delta of [{electrons:5},{gap_eh:0},{gap_ev:0},{orbitals:sample.orbitals.slice(0,2)},
    {orbitals:[f,f]},{levels:levels.slice().reverse()},{levels:[{...levels[0],energy_ev:1},...levels.slice(1)]}])
    assert.throws(()=>createView({...sample,...delta}))
  const two=createView({...sample,orbitals:sample.orbitals.slice(1,3)})
  assert.equal(two.map.size,2)
})

const xyz='2\nMolWeave Angstrom\nH 0 0 0\nH 0 0 0.74\n'
const p={id:'1'.repeat(32),selected_plan_id:plan_id,plans:[{id:plan_id,ready:true}],systems:[{text:xyz,id:'s1',charge:0,multiplicity:1}],
  structures:[{xyz,id:'s1',...draftXYZ(xyz)}]}
async function config() {
  const pad=4*.52917721092
  return {plan_id,method:'HF',basis:'STO-3G',reference:'RHF',system_id:'s1',charge:0,multiplicity:1,electrons:2,atom_count:2,
    grid_level:null,pyscf_version:'2.15.0',conv_tol:1e-10,max_cycle:80,threads:1,max_memory_mb:512,timeout_seconds:300,
    grid:{size:49,margin_bohr:4,origin_angstrom:[-pad,-pad,-pad],step_angstrom:[2*pad/48,2*pad/48,(2*pad+.74)/48]},
    amplitude_unit:'bohr^(-3/2)',medium:'gas',source_sha256:await digest(xyz),
    xyz,atoms:[0,.74].map((z,i)=>({index:i+1,element:'H',xyz_angstrom:[0,0,z]})),
    input_sha256:'2'.repeat(64),geometry_sha256:await digest(xyz),expires_in:600,preview_id:'f'.repeat(32),
    fragment_count:0,available:false,limitations:[],detail:'<unsafe>'}
}
test('preflight binds normalized XYZ, structure, charge, method, grid and worker budget',async()=>{
  const v=await config()
  await verifyFrontier(p,v)
  for(const delta of [{charge:1},{multiplicity:3},{electrons:1},{plan_id:'pbe0-svp'},{xyz:xyz+' '},{geometry_sha256:'a'.repeat(64)},
    {atoms:v.atoms.slice().reverse()},{grid},{method:'PBE0'},{threads:2},{max_cycle:100},{grid_level:3},{preview_id:''},{expires_in:0}])
    await assert.rejects(verifyFrontier(p,{...v,...delta}))
  const moved=structuredClone(p)
  moved.structures[0].atoms[1].z=1
  await assert.rejects(verifyFrontier(moved,v))
  assert.doesNotMatch(preview(v),/fo-consent|frontierRun|<unsafe>/)
  assert.match(preview({...v,available:true}),/data-act="frontierRun" disabled/)
})
test('history and switch prompt are separate from regular jobs; missing and repeated runs cannot bind',async()=>{
  const boot={capabilities:{}},id=sample.run_id
  assert.equal(frontierHistory(p),'')
  assert.equal(frontierEntry({...p,selected_plan_id:'xtb-gfn2'},boot),'')
  assert.match(frontierEntry(p,boot),/frontierOpen/)
  const record={run_id:id,created_at:'2026-02-02T00:00:00Z',status:'success',system_id:'s1',plan_id,method:'HF',basis:'STO-3G',homo:1,lumo:2,gap_ev:1}
  const project={...p,frontier_runs:[record]}
  const result={...await config(),...record,levels:[{},{}],orbitals:[{},{}],basis_functions:2,cycles:5,total_energy_eh:-1,warnings:[]}
  await verifyFrontier(project,result,id)
  await assert.rejects(verifyFrontier({...p,frontier_runs:[record,record]},result,id))
  await assert.rejects(verifyFrontier(project,{...result,run_id:'a'.repeat(12)},id))
  const job={project_id:p.id,frontier_run_id:id,id:'3'.repeat(32),status:'running'}
  verifyJob(p,job)
  for(const delta of [{project_id:'other'},{id:'x'},{status:'completed'},{frontier_run_id:'abcdefabcdef'}])
    assert.throws(()=>verifyJob(p,{...job,...delta},job))
  assert.throws(()=>verifyJob(project,job))
  const target={id:'pbe0-svp'},view={current_plan_id:plan_id,plan_id:target.id,requires_confirmation:true,preview_id:'a',
    counts:{results:0,files:0,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,frontier_runs:1}}
  assert.match(switchPrompt(project,target,view,false),/前线轨道对照 1 次/)
  assert.throws(()=>switchPrompt(project,target,{...view,requires_confirmation:false},false))
  assert.match(frontierHistory(project),/frontierView/)
  const html=viewer(createView({...result,...sample}))
  assert.match(html,/近简并 &lt;unsafe&gt;/)
  assert.match(html,/相位/)
  assert.match(html,/轨道间隔|HOMO–LUMO 间隔/)
})
