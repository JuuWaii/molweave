import assert from 'node:assert/strict'
import test from 'node:test'
import {liFileError,bestPlane,liProjection} from '../assets/li-receive.js'

test('Empty, multiple, non-zip or oversized Li packets never reach confirmation',()=>{
  const f={name:'Mixed.ZiP',size:2097152}
  assert.equal(liFileError([f]),'')
  for(const files of [[],[f,f],[{...f,size:0}],[{...f,size:f.size+1}],[{...f,name:'x.zip.log'}]])
    assert.ok(liFileError(files))
})

test('Orthographic distance selectors preserve original atom indices, signs, equal scales and collapsed views',()=>{
  // Synthetic projection coordinates only. Neither solver outputs nor inferred connectivity.
  const v={atoms:[['C',3,0,0],['O',0,0,2],['O',-1,1,2],['Li',0,0,0],['H',-2,-2,0]]
    .map(([element,x,y,z],i)=>({element,x,y,z,index:i+1})),lithium:4,distances:[{oxygen:2},{oxygen:3}]}
  assert.equal(bestPlane(v,2),'xz')
  assert.match(liProjection(v,2,'xy'),/投影重叠/)
  for(const plane of ['xy','xz','yz']) {
    const svg=liProjection(v,3,plane)
    assert.match(svg,/Li4 与 O3/)
    assert.equal(svg.match(/data-lr-o=/g).length,2)
    assert.equal(svg.match(/stroke-dasharray=/g).length,1)
    assert.doesNotMatch(svg,/NaN|undefined|Infinity|href|script|onclick/)
    const [x,y,u,w]=svg.match(/M([0-9.]+) ([0-9.]+) L([0-9.]+) ([0-9.]+)/).slice(1).map(Number)
    const [a,b]=plane
    assert.ok(Math.abs((u-x)/v.atoms[2][a]-(y-w)/v.atoms[2][b])<1e-9)
    assert.ok([x,u].every(n=>n>=83&&n<=337))
    assert.ok([y,w].every(n=>n>=29&&n<=207))
  }
  assert.throws(()=>liProjection(v,1,'xy'))
  assert.throws(()=>liProjection(v,2,'zz'))
})
