import test from 'node:test'
import assert from 'node:assert/strict'
import {readMetric,checkGeometry,diagram,nearestPoint,drawDiagram} from '../assets/frame-geometry.js'

const elements=['Li','O','H','O','O']
const st={atoms:elements.map(element=>({element}))}
const sum=(relative_kj_mol)=>({relative_kj_mol})
const energy={preview_id:'a'.repeat(32),rows:[
  {frame:1,position:3,xtb:sum(0),pbe0:null},
  {frame:3,position:2,xtb:sum(1e-12),pbe0:sum(0)},
  {frame:21,position:1,xtb:sum(2e-12),pbe0:sum(0)}
]}
const axis=(kind,unit)=>({kind,unit,label:'合成教学量'})
const base={preview_id:energy.preview_id,geometry_id:'b'.repeat(32),expires_in:600,elements,warnings:[]}
const series=(kind,atoms,values)=>({...base,metric:{atoms},axes:[axis(kind,kind==='distance'?'Å':'°')],
  rows:energy.rows.map(({frame,position},i)=>({frame,position,values:[values[i]]}))})
const dihedral=series('dihedral',[2,1,4,3],[null,180,-179.9999])
const shell=(members,entered=null,left=null)=>({members:members.map(([atom,distance])=>({atom,distance})),entered,left})
const oxygens=(...ds)=>ds.map((distance,i)=>({atom:[2,4,5][i],distance}))
const neighbors={...base,metric:{center:1,element:'O',cutoffs:[2,3]},axes:[axis('count','个'),axis('count','个'),axis('nearest','Å')],
  rows:[
    {frame:1,position:3,reference_frame:null,nearest_atom:2,nearest_distance:2,values:[1,2,2],candidates:oxygens(2,3,4),
      shells:[shell([[2,2]]),shell([[2,2],[4,3]])]},
    {frame:3,position:2,reference_frame:1,nearest_atom:4,nearest_distance:1.9,values:[1,2,1.9],candidates:oxygens(3.5,1.9,2.1),
      shells:[shell([[4,1.9]],[4],[2]),shell([[4,1.9],[5,2.1]],[5],[2])]},
    {frame:21,position:1,reference_frame:3,nearest_atom:5,nearest_distance:3.001,values:[0,0,3.001],candidates:oxygens(4,5,3.001),
      shells:[shell([],[],[4]),shell([],[],[4,5])]}
  ]}

test('metric only binds explicit atom ids, or a center, actual element and up to three ordered positive cutoffs',()=>{
  assert.deepEqual(readMetric(st,'angle','5、1,3'),{atoms:[5,1,3]})
  assert.deepEqual(readMetric(st,'dihedral','3 4 1 2'),{atoms:[3,4,1,2]})
  assert.deepEqual(readMetric(st,'neighbors','2','O','1.2 2，3'),{center:2,element:'O',cutoffs:[1.2,2,3]})
  for(const args of [['angle','1 2'],['distance','1 1'],['dihedral','1.0 2 3 4'],['distance','0 1'],
    ['distance','2 6'],['neighbors','2 3','O','1'],['neighbors','1','Li','2'],['neighbors','1','Na','2']])
    assert.throws(()=>readMetric(st,...args))
  for(const bad of ['','NaN','1;2','-0','1e-900','1e999','2,1','2 2','1 2 3 4','1e7','1..2'])
    assert.throws(()=>readMetric(st,'neighbors','1','O',bad))
})
test('same row frame and SDF order, receipt, metric, unit and signed range are mandatory',()=>{
  assert.equal(checkGeometry(st,energy,dihedral.metric,dihedral),dihedral)
  for(const change of [x=>x.rows.reverse(),x=>x.rows[0].frame=3,x=>x.rows[2].position=null,
    x=>x.preview_id='c'.repeat(32),x=>x.geometry_id=x.preview_id,x=>x.elements.reverse(),x=>x.expires_in=601,
    x=>x.metric.atoms.reverse(),x=>x.metric.center=1,x=>x.axes[0].unit='Å',x=>x.axes[0].kind='angle',
    x=>x.rows[2].values=[-180],x=>x.rows[0].values=[NaN],x=>x.rows[0].values=[0,0]]) {
    const data=structuredClone(dihedral)
    change(data)
    assert.throws(()=>checkGeometry(st,energy,dihedral.metric,data))
  }
  for(const [kind,atoms,v] of [['distance',[1,2],null],['distance',[1,2],-1],['angle',[1,2,3],181]]) {
    const g=series(kind,atoms,[v,0,1])
    assert.throws(()=>checkGeometry(st,energy,g.metric,g))
  }
})
test('counts include ties and exact boundary, previous selected frame and members must agree at every threshold',()=>{
  assert.equal(checkGeometry(st,energy,neighbors.metric,neighbors),neighbors)
  const tie=structuredClone(neighbors)
  tie.rows[0].nearest_distance=tie.rows[0].values[2]=2.5
  tie.rows[0].shells[0].members=[]
  tie.rows[0].values[0]=0
  tie.rows[1].shells[0].left=[]
  tie.rows[0].candidates=oxygens(2.5,2.5,4)
  tie.rows[0].shells[1]=shell([[2,2.5],[4,2.5]])
  assert.ok(checkGeometry(st,energy,tie.metric,tie))
  tie.rows[0].nearest_atom=4
  assert.throws(()=>checkGeometry(st,energy,tie.metric,tie))
  for(const change of [x=>x.rows[1].reference_frame=2,x=>x.rows[0].shells[0].entered=[],
    x=>x.rows[1].shells[0].entered=[],x=>x.rows[1].shells[1].left=[5],x=>x.rows[1].shells[1].members.reverse(),
    x=>x.rows[0].values[0]=0,x=>x.rows[0].shells[0].members[0].distance=2.00000001,
    x=>x.rows[0].shells[1].members[1].distance=2,x=>x.rows[2].nearest_atom=1,
    x=>x.rows[0].candidates.pop(),x=>x.rows[0].candidates.reverse(),x=>x.rows[0].candidates[2].distance=2.99,
    x=>x.rows[2].values[2]=NaN,x=>x.rows[0].shells[1].members[1].atom=3,x=>x.metric.cutoffs.reverse()]) {
    const data=structuredClone(neighbors)
    change(data)
    assert.throws(()=>checkGeometry(st,energy,neighbors.metric,data))
  }
})
test('hidden zero stays in the column reference, no connecting path, atom sets can swap at a fixed count',()=>{
  const d=diagram(dihedral,energy,0,216)
  assert.equal(d.missing,1)
  assert.equal(d.points[0].cx,d.right)
  assert.ok(d.points[2].cx<d.left+.01)
  assert.equal(d.points[0].cy,(d.bottom+d.top)/2)
  assert.equal(d.points[0].y,1e-12)
  assert.equal(d.points[2].cy,d.top)
  assert.equal(d.points[3].cy,d.bottom)
  assert.equal((drawDiagram(d,0,false).match(/data-point=/g)||[]).length,4)
  assert.doesNotMatch(drawDiagram(d,0,false),/polyline|NaN|Infinity/)
  const counts=diagram(neighbors,energy,0,560)
  assert.equal(counts.points[0].cx,counts.points[1].cx)
  assert.equal(counts.points[0].x,1)
  assert.equal(counts.points.at(-1).x,0)
})
test('coincident values remain at the same coordinates and cycle, a lone total produces no relative point',()=>{
  const g=series('distance',[2,4],[1,1,1])
  const tied={rows:energy.rows.map(r=>({...r,xtb:sum(0),pbe0:sum(0)}))}
  const d=diagram(g,tied,0,500)
  assert.equal(d.points.length,6)
  const {cx,cy}=d.points[0]
  assert.ok(d.points.every(p=>p.cx===cx&&p.cy===cy))
  for(const i of [0,1,2]) assert.equal(nearestPoint(d.points,i,cx,cy),(i+1)%3)
  assert.equal(nearestPoint(d.points,2,cx+100,cy),undefined)
  const one=diagram({...g,rows:g.rows.slice(0,1)},{rows:[{xtb:sum(null)}]},0,300)
  assert.deepEqual(one.points,[])
  assert.match(drawDiagram(one,0,true),/仅列总能/)
  const close=diagram(series('distance',[1,2],[2,2.00000000001,2.0000000001]),tied,0,222)
  assert.equal(close.offset,2)
  assert.ok(close.points[0].cx<close.points[2].cx&&close.points[2].cx<close.points[4].cx)
  assert.equal(close.xs.length,new Set(close.xs.map(t=>t.text)).size)
})

test('XYZ with no SDF position retains a raw cutoff straddling values that print the same',()=>{
  const [a,b,c]=[2.099999998204755,2.1000000018837026,2.0999999981853725]
  const metric={center:1,element:'O',cutoffs:[2.1]}
  const e={...energy,rows:[{frame:2,position:null,xtb:sum(null)}]}
  const g={...base,metric,axes:[axis('count','个'),axis('nearest','Å')],rows:[
    {frame:2,position:null,nearest_atom:5,nearest_distance:c,reference_frame:null,values:[2,c],
      candidates:oxygens(a,b,c),shells:[shell([[2,a],[5,c]])]}]}
  assert.equal(new Set([a,b,c].map(x=>x.toFixed(4))).size,1)
  assert.equal(checkGeometry(st,e,metric,g),g)
  g.rows[0].candidates[1].distance=2.1
  assert.throws(()=>checkGeometry(st,e,metric,g))
  g.rows[0].shells=[shell([[2,a],[4,2.1],[5,c]])]
  g.rows[0].values[0]=3
  assert.equal(checkGeometry(st,e,metric,g),g)
})
