import test from 'node:test'
import assert from 'node:assert/strict'
import { verifyInspection,selection,verifyView } from '../assets/lammps-msd.js'
import { chart,layout,nearest,reading,results,setup,table,conditions } from '../assets/lammps-msd-view.js'

const q={editor:'0'.repeat(32),text:'synthetic'}
const s={version:'test',editor:q.editor,source_sha256:'e'.repeat(64),inspect_id:'w'.repeat(32),
  example:false,expires_in:600,frames:4,atoms:3,positions:12,box:[10,10,12],origin:[-5,0,1],steps:[0,10,20,30],
  types:[{type:4,count:1},{type:9,count:2}],stride:10,units:null,columns:['id','xu','type','zu','yu'],coordinates:'xu',
  max_pairs:20000000,notes:['<html>']}
const fields={units:'real',dt:'2',first:'2',last:'4',type:'4'}
const p=selection(s,fields)
const xyz=x=>({x,y:0,z:0,total:x})
const v={...s,...p,declared_units:s.units,preview_id:'p'.repeat(32),
  rows:[0,2.5,9].map((n,i)=>({lag:i,origins:3-i,pairs:3-i,time_ps:i*.02,frame:i+2,step:10*(i+1),delta_steps:i*10,
    window:xyz(n),single:xyz([0,1,9][i])}))}

test('inspection binds the raw digest, units, ordered steps, types and unwrapped columns',()=>{
  const check=x=>verifyInspection({...s,...x},q,s.source_sha256,s.version)
  check({})
  for(const x of [{source_sha256:'a'.repeat(64)},{editor:'stale'},{version:'wrong'},{units:'lj'},
    {positions:2},{steps:[0,10,30,50]},{types:[{type:4,count:1},{type:4,count:2}]},{box:[9,10,NaN]},
    {columns:['id','type','x','y','z']},{coordinates:'x+image'},{columns:['id','type','xu','yu','yu']},
    {expires_in:0},{inspect_id:'bad'}]) assert.throws(()=>check(x))
  check({coordinates:'xs+image',columns:['xs','id','ys','type','ix','iz','iy','zs']})
  assert.match(setup(s),/&lt;html&gt;/)
  assert.doesNotMatch(setup(s),/value="0\.002"/)
})

test('explicit time per step, inclusive frame indices, work for selected type only',()=>{
  assert.equal(p.timestep_ps,.002)
  assert.equal(p.frame_ps,.02)
  assert.equal(p.pairs,3)
  assert.deepEqual(selection(s,{...fields,units:'metal',dt:'2e-3'}),{...p,units:'metal',timestep:'2e-3'})
  assert.match(conditions(s,p),/原帧 2–4 · 步 10–30.*10 步 × 2 fs = 0.02 ps/)
  for(const f of [{units:''},{type:'H'},{type:'1'},{type:'04'},{first:'0'},{last:'2'},{first:'1e0'},...['','0','1e-10','1e7','1e-0004','NaN','1,0','-2','0x02','1'.repeat(33)].map(dt=>({dt}))])
    assert.throws(()=>selection(s,{...fields,...f}))
  assert.throws(()=>selection({...s,units:'metal'},fields))
  const many={...s,frames:2000,atoms:100,types:[{type:4,count:1},{type:9,count:99}]}
  const chosen={...fields,first:'1',last:'2000'}
  assert.throws(()=>selection(many,{...chosen,type:''}),/缩短/)
  assert.equal(selection(many,chosen).pairs,1999000)
})

test('view rejects stale binding, shifted origins, inferred, missing or inconsistent readings',()=>{
  verifyView(v,s,p)
  const edit=(i,next)=>({rows:v.rows.map((r,j)=>i===j?{...r,...next}:r)})
  for(const change of [{preview_id:undefined},{atom_type:9},{first:1},{timestep:'2.1'},{units:'metal'},
    {source_sha256:'wrong'},{editor:'wrong'},{declared_units:'real'},{frame_ps:2},{selected_atoms:3},{pairs:4},
    {steps:[100,110,120,130]}, {rows:v.rows.slice(1)},edit(1,{pairs:1}),edit(1,{origins:1}),edit(1,{frame:4}),
    edit(1,{step:30}),edit(1,{time_ps:2}),edit(0,{window:xyz(1e-25)}),edit(1,{single:xyz(NaN)}),
    edit(1,{window:{...xyz(1),y:2}}),edit(1,{window:xyz(-1)}),edit(2,{single:xyz(8)})])
    assert.throws(()=>verifyView({...v,...change},s,p))
})

test('both time origins share axes, zero and tiny values stay readable, table keeps original endpoint',()=>{
  for(const axis of ['total','x','z']) for(const width of [235,640]) {
    const L=layout(v,width,axis)
    assert.equal(nearest(L,-1),0)
    assert.equal(nearest(L,800),2)
    for(const i of [0,1,2]) assert.equal(nearest(L,L.x(i)),i)
    assert.equal(L.max,axis==='z'?0:9)
    const svg=chart(v,L,axis,1)
    assert.equal(svg.match(/polyline/g).length,2)
    assert.doesNotMatch(svg,/Infinity|NaN|undefined/)
    assert.match(svg,/Å²/)
    assert.match(svg,/时间 \/ ps/)
  }
  const html=reading(v,v.rows[1],'total')
  assert.match(html,/步 10 → 20/)
  assert.match(html,/2 个原点，2 个样本对/)
  assert.match(reading(v,{...v.rows[1],window:xyz(1e-21)},'total'),/1e-21/)
  assert.match(table(v,1,0,'total'),/data-label="原步号">20</)
  assert.match(results(v),/未拟合扩散系数/)
})
