// Synthetic UI fixtures, isolated from the real workbench reader APIs.
import test from 'node:test'
import assert from 'node:assert/strict'
import { inspectCurve,parseCurve,exampleCurve,makeSource,compare } from '../../molweave/compute/ir_compare.mjs'
import { axisName,delta,reason,summary,graph,preview,readPoint,footer,marks,bounds,zoomed,
  nearest,visible,position,ordinate,tracePath,layers } from '../assets/ir-compare-view.js'

const bytes=text=>new TextEncoder().encode(text)
const sample=()=>parseCurve(bytes(exampleCurve()),{x_column:1,y_unit:'%T',header:true})
const info={source_sha256:'c'.repeat(64),version:'0.63.0',charge:0,multiplicity:1}
function printed() {
  const modes=[[-35,5],[0,0],[100,2],[1600,42],[1600,13],[3653,0],[4050,8]].map(([x,y],i)=>({
    index:i+1,line:10+i,frequency_cm1:x,ir_km_mol:y,raman_a4_amu:999
  }))
  return makeSource('g09',{...info,revision:'G09RevD.01',example:true,method:'HF',scf_method:'RHF',basis:'STO-3G',
    mode_count:modes.length,modes})
}

test('Curve overlay: controls are unselected, original cells are inert, header/synthetic status and units are explicit',async()=>{
  const ui=preview(inspectCurve(bytes('X,<img src=x onerror=alert(1)>\n400,+1.00000\n500,0.20')),false)
  assert.match(ui,/&lt;img/)
  assert.doesNotMatch(ui,/<img| selected| checked/)
  assert.match(ui,/id="ic-use"[^>]*disabled/)
  const c=await sample(),s=printed()
  assert.match(summary(c),/合成/)
  assert.match(summary(c),/%T/)
  assert.match(footer(c,s),/完整曲线/)
  assert.match(footer(c,s),/不自动拟合/)
  assert.match(graph(c,s,[]),/无可配对/)
  assert.match(graph(c,s,s.sticks),/试 1598/)
})

test('Manual overlay: original line identity, signed deltas, same x independent modes, diagnostic exclusions and missing choices',async()=>{
  const c=await sample(),s=printed()
  const r=compare(c,s,[{line:1203,index:4},{line:1201,index:5},{line:180,index:null}])
  assert.deepEqual(r.eligible.map(b=>b.index),[4,5])
  assert.deepEqual(r.rows.map(m=>m.delta),[-2,2,null])
  assert.equal(delta(2),'+2')
  assert.equal(delta(null),'未配对')
  const h=readPoint(c,s,r.rows[0].point,{index:4},s.sticks[3],r.rows[0])
  assert.match(h,/1203 · 1598/)
  assert.match(h,/日志第 13 行/)
  assert.match(h,/IR 42 km\/mol/)
  assert.match(h,/Δ -2/)
  assert.doesNotMatch(h,/999|Raman/)
  assert.match(marks(r.rows,s),/未配对/)
  for(const b of s.sticks.filter(b=>![4,5].includes(b.index))) {
    assert.ok(reason(c,b))
    assert.throws(()=>compare(c,s,[{line:1203,index:b.index}]))
  }
})

test('Overlay shows unnormalized xTB groups without bars, imaginary modes are not promoted to peaks',async()=>{
  const stencil=step=>({step_angstrom:step,max_strength_e2_u:null,modes:[
    {index:1,frequency_cm1:-32,strength_e2_u:0,group_index:null},
    {index:2,frequency_cm1:800,strength_e2_u:1e-12,group_index:1},
    {index:3,frequency_cm1:804,strength_e2_u:0,group_index:1}],
    groups:[{index:1,frequency_cm1:802,mode_indices:[2,3],min_cm1:800,max_cm1:804,strength_e2_u:1e-12,relative:null}]})
  const s=makeSource('xtb',{...info,method:'GFN2-xTB',tblite_version:'0.8.0',source_version:'0.61.0',mode_count:3,
    normalization_blocked:false,group_tolerance_cm1:5,signal_floor_e2_u:1e-8,stencils:[stencil(.005),stencil(.01)]},1)
  const c=await sample()
  const points=c.points.slice().reverse()
  assert.deepEqual(compare(c,s,[]).eligible,[])
  assert.match(axisName(s),/不归一/)
  const h=readPoint(c,s,points[0],{index:3},s.sticks[0])
  assert.match(h,/振型 2、3/)
  assert.match(h,/未归一/)
  assert.match(footer(c,s),/0.010 Å/)
  const v=layers(c,bounds(points,s.sticks),points,s.sticks)
  assert.doesNotMatch(v.bars,/ir-stick|height:/)
  assert.match(v.bars,/ir-muted/)
})

test('Two independent y scales share the same reversed wave axis at full and local scales; nearest never invents a new row',async()=>{
  const points=[{x:100,a:1},{x:350,a:-2},{x:357.875,a:0},{x:2500,a:.5}]
  const bars=[{index:1,x:350,y:2},{index:2,x:352,y:4}]
  const r=bounds(points,bars)
  assert.ok(position(r,points[0].x)>position(r,points.at(-1).x))
  assert.ok(ordinate(r,points[0])<ordinate(r,points[1]))
  assert.equal(nearest(points,225),0)
  assert.equal(nearest(points,226),1)
  assert.equal(nearest(points,1),0)
  assert.equal(nearest(points,9000),3)
  for(const zoom of [1,2,4,8,16,64,4096]) {
    const z=zoomed(r,350,zoom),v=layers({min:100,max:2500},z,points,bars)
    assert.ok(visible(z,350))
    assert.ok(v.line.includes((position(z,350)*10).toFixed(3)))
    assert.ok(v.bars.includes('left:'+position(z,350)+'%;height:50%'))
    assert.doesNotMatch(v.line+v.bars+v.ticks,/NaN|Infinity/)
  }
})

test('Large irregular traces retain extrema; flat traces, narrow windows and precision margins stay finite',()=>{
  const points=Array.from({length:50000},(_,i)=>({x:300+i*i/1e6,a:0}))
  points[100].a=-1
  points[101].a=1
  const full=bounds(points,[])
  const line=tracePath(full,points)
  assert.ok(line.length<180000)
  for(const i of [100,101]) assert.ok(line.includes(ordinate(full,points[i]).toFixed(4)))
  const close=[{x:49999.99999999999,a:1},{x:50000,a:1}]
  for(const p of close) {
    const z=zoomed(bounds(close,[]),p.x,4096)
    assert.ok(visible(z,p.x)&&z.hi>z.lo)
    assert.doesNotMatch(tracePath(z,close),/NaN|Infinity/)
  }
})
