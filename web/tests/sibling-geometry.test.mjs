// The service computes all measurements. Here we test readback, order and plotting.
import test from 'node:test'
import assert from 'node:assert/strict'
import {axisMetric,axisPositions,checkAxis,checkAxisAtoms,defaultMetric,siblingAxis} from '../assets/sibling-geometry.js'
const check=(title,f)=>test('MW_WEB_SIBLING_AXIS · '+title,f)
const id=n=>String(n).padStart(64,'a')
const elements=['C','H','H','O']
const models=[0,1,2,3].map(i=>({index:i+1,project_id:id(i).slice(-32),run_id:id(i+2).slice(-12),
  xyz_sha256:id(i),original_sha256:id(i+1),coordinates:[[0,0,i],[0,0,0],[0,1,0],[1,0,0]]}))
const list={projects:models.map(m=>({project_id:m.project_id,xyz_sha256:m.xyz_sha256,
  runs:[{run_id:m.run_id}],atom_count:4}))}
const picks=models.map((_,i)=>({project:i,run:0}))
const atoms={elements,models},metric=defaultMetric(4)
function fixture(values=[0,-1,-2,-3],y=[0,1,-.4,-.1]) {
  return {reference:1,rows:y.map((v,i)=>({index:i+1,relative_kj_mol:String(v)})),
    geometry:{metric,elements,label:'有向距离',unit:'Å',values:values.map((value,i)=>({
      index:i+1,value,reason:value===null?'三点共线':'',original_sha256:id(i+1)}))}}
}

check('ordered 1-based choices do not guess a measurement or absolute value',()=>{
  assert.deepEqual(metric,{kind:'height',atoms:[1,2,3,4]})
  assert.deepEqual(defaultMetric(3),{kind:'distance',atoms:[1,2]})
  for(const kind of ['height','dihedral']) {
    const ids=[1,2,4,3]
    assert.deepEqual(axisMetric(kind,ids,4),{kind,atoms:ids})
    assert.throws(()=>axisMetric(kind,[1,2,3],4))
  }
  for(const ids of [[1,1],[1,5],[0,1],[1.1,2],['1',3]]) assert.throws(()=>axisMetric('distance',ids,4))
  assert.throws(()=>axisMetric('unknown',[1,2],4))
  assert.deepEqual(axisMetric('angle',[4,1,2],4).atoms,[4,1,2])
})
check('coordinates are bound to every project and run, including their order and hashes',()=>{
  assert.equal(checkAxisAtoms(list,picks,atoms),atoms)
  for(const fields of [{index:0},{project_id:'other'},{run_id:'old'},{xyz_sha256:id(5)},{original_sha256:null},
    {coordinates:[]},{coordinates:[[0,0,Infinity],...models[0].coordinates.slice(1)]},{private:'text'}]) {
    const changed={elements,models:[{...models[0],...fields},...models.slice(1)]}
    assert.throws(()=>checkAxisAtoms(list,picks,changed))
  }
  assert.throws(()=>checkAxisAtoms(list,picks,{...atoms,elements:['<b>','N','H','H']}))
  assert.throws(()=>checkAxisAtoms(list,picks.slice().reverse(),atoms))
})
check('reject mismatched axes, sequence, missing reasons, non-finite and out-of-range readings',()=>{
  const g=fixture().geometry
  checkAxis(atoms,metric,g)
  for(const change of [{metric:{kind:'height',atoms:[1,2,4,3]}},{elements:[...elements].reverse()},
    {metric:{...metric,values:[]}}, {unit:'°'},{values:g.values.slice(1)}]) assert.throws(()=>checkAxis(atoms,metric,{...g,...change}))
  for(const change of [{index:2},{original_sha256:id(12)},{reason:'有冲突'},{value:NaN},{value:null}])
    assert.throws(()=>checkAxis(atoms,metric,{...g,values:[{...g.values[0],...change},...g.values.slice(1)]}))
  for(const [kind,zero,wrong] of [['angle',0,181],['dihedral',180,-180],['distance',0,-1]]) {
    const next=defaultMetric(4,kind),trial={...fixture([zero,1,2,3]).geometry,metric:next,unit:kind==='distance'?'Å':'°'}
    checkAxis(atoms,next,trial)
    trial.values[0].value=wrong
    assert.throws(()=>checkAxis(atoms,next,trial))
  }
})
check('real axis, no sorting or interpolation, exact overlap, undefined reference, zero spans',()=>{
  for(const compact of [true,false]) {
    const v=fixture([null,4,-1,0])
    const {points,left,right}=axisPositions(v,compact)
    assert.deepEqual(points.map(p=>p.i),[1,2,3])
    assert.equal(points[0].cx,right)
    assert.equal(points[1].cx,left)
    assert.equal(points[2].cx,left+(right-left)/5)
    const same=axisPositions(fixture([2,2,2,2],[0,0,0,0]),compact)
    assert.ok(same.points.every(p=>p.cx===(same.left+same.right)/2&&p.cy===(same.top+same.bottom)/2))
    assert.deepEqual(same.points[0].near,[0,1,2,3])
    const tiny=axisPositions(fixture([1,1+Number.EPSILON,1,1]),compact)
    assert.equal(tiny.points[1].cx,right)
    assert.equal(tiny.points[0].cx,left)
  }
  const empty=fixture([null,null,null,null])
  checkAxis(atoms,metric,empty.geometry)
  assert.equal(axisPositions(empty,false),null)
  assert.match(siblingAxis(empty),/所有模型的横坐标都未定义/)
  assert.doesNotMatch(siblingAxis(empty),/data-sa-dot|<svg/)
  const v=fixture([null,2,2,3])
  v.geometry.label='<img src=x>'
  assert.doesNotMatch(siblingAxis(v),/NaN|Infinity|<img|polyline|data-sa-dot="0"/)
})
