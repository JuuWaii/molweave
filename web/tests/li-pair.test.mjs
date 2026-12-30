import test from 'node:test'
import assert from 'node:assert/strict'
import {readNumber,incompatible,validateLiPair,energyGrid} from '../assets/li-pair.js'
import {liProjection} from '../assets/li-receive.js'

// Binary fractions exercise loss of a tiny nonzero value in an intermediate
// rounded sum. Synthetic arithmetic only, never presented as SCF output.
function fixture() {
  const tiny=2**-50
  const m=x=>({cp_eh:x,raw_eh:x,bsse_eh:0,cp_kj_mol:x*256,raw_kj_mol:x*256,bsse_kj_mol:0})
  const level=x=>({...m(x),points:[-84,-7-x,-77,-7-x,-77].map(energy_eh=>({energy_eh,basis_functions:1}))})
  const v=(key,x,d)=>({
    version:'0.86.0',preview_id:key.repeat(32),sha256:key.repeat(64),lithium:2,
    atoms:[{element:'O',index:1,x:0,y:0,z:0},{element:'Li',index:2,x:d,y:0,z:0}],
    distances:[{oxygen:1,distance_angstrom:d}],
    result:{versions:{pyscf:'test'},eh_to_kj_mol:256,levels:[level(0),level(x)]}
  })
  const a=v('a',0,2),b=v('b',tiny,3)
  const p={version:a.version,kind:'li_basis_pair',preview_id:'c'.repeat(32),expires_in:600,
    a_sha256:a.sha256,b_sha256:b.sha256,mapping_confirmed:true,geometry_status:'different',
    max_pair_distance_change_angstrom:1,lithium:2,distances:[{oxygen:1,a_angstrom:2,b_angstrom:3,delta_angstrom:1}],
    svp:m(0),tzvp:m(tiny),a_delta:m(0),b_delta:m(tiny),contrast:m(tiny),warnings:['测试']}
  return {p,a,b,tiny}
}

test('Direction and tiny nonzero contrasts survive cancellation and display',()=>{
  const {p,a,b,tiny}=fixture()
  assert.equal(validateLiPair(p,a,b),p)
  assert.equal(Number(readNumber(tiny,true)),tiny)
  assert.match(readNumber(tiny),/^\+.*e-16$/)
  assert.match(readNumber(-tiny),/^-.*e-16$/)
  assert.match(energyGrid(p,a,b,'cp','eh',false),/B−A.*\+8\.88178e-16/s)
  assert.equal(readNumber(-0),'0')
  assert.throws(()=>validateLiPair(p,b,a))
  for(const change of [
    r=>r.tzvp.cp_eh=0,r=>r.contrast.cp_kj_mol*=-1,r=>r.b_delta.raw_eh=0,
    r=>r.a_delta.bsse_eh=Infinity,r=>r.svp.raw_eh=NaN,r=>r.a_sha256=b.sha256,
    r=>r.mapping_confirmed=false,r=>r.preview_id=a.preview_id,r=>r.expires_in=601,
    r=>r.geometry_status='same_file',r=>r.max_pair_distance_change_angstrom=0,
    r=>r.distances=[],r=>r.distances[0].delta_angstrom=-1,r=>r.distances[0].oxygen=2,
  ]) {
    const copy=structuredClone(p)
    change(copy)
    assert.throws(()=>validateLiPair(copy,a,b))
  }
})

test('Same element labels cannot override settings or the order of two independently checked receipts',()=>{
  const {a,b}=fixture()
  assert.equal(incompatible(a,b),'')
  for(const change of [
    r=>r.atoms.reverse(),r=>r.atoms.pop(),r=>r.result.versions.pyscf='other',
    r=>r.result.levels[1].points[2].basis_functions++,r=>r.result.eh_to_kj_mol=1,
  ]) {
    const copy=structuredClone(b)
    change(copy)
    assert.ok(incompatible(a,copy))
  }
})

test('Same-scale separate projections, translation preserved in data and removed only for centering',()=>{
  const {a,b}=fixture()
  b.atoms.forEach(x=>{x.x+=7;x.z-=3})
  const distance=(v,w,label)=>{
    const svg=liProjection(v,1,'xz',w,label)
    assert.ok(svg.includes(label+' · Li2 与 O1'))
    const [x,y,u,t]=svg.match(/M([0-9.]+) ([0-9.]+) L([0-9.]+) ([0-9.]+)/).slice(1).map(Number)
    assert.equal((x+u)/2,210)
    return Math.hypot(x-u,y-t)
  }
  assert.ok(Math.abs(distance(a,b,'A')/distance(b,a,'B')-2/3)<1e-12)
  assert.equal(b.atoms[0].x,7)
})
