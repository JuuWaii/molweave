import assert from 'node:assert/strict'
import test from 'node:test'
import {metalEntry} from '../assets/metal-spin.js'
import {pairChoice,validatePairPreview,validatePairResult} from '../assets/metal-pair.js'
import {kjMolPerEh} from '../assets/precision.js'

const check=(name,fn)=>test('MW_WEB_METAL_PAIR · '+name,fn)
// Synthetic indices and energies, deliberately unlike the teaching example.
const atoms=[],waters=[]
for(let i=0;i<6;i++){
  const axis=i%3,xyz=[0,0,0]
  xyz[axis]=i<3?-2:2
  const [x,y,z]=xyz,o=atoms.length+1
  atoms.push({element:'O',x,y,z},{element:'H',x:x+1,y,z},{element:'H',x,y:y+1,z})
  waters.push({oxygen:o,hydrogens:[o+1,o+2],fe_o:2,oh:[1,1],angle:90})
}
atoms.push({element:'Fe',x:0,y:0,z:0})
const source_sha256='e'.repeat(64),xyz_sha256='a'.repeat(64),s={atoms,charge:2,source_sha256,xyz_sha256}
const selection={center:19,donors:[16,13,10,7,4,1],oxidation:2,closed_shell_ligands:true,multiplicities:[5,1]}
const q={...selection,method:'pbe',source_sha256,plan_id:'metal-dft',worksheet_id:'b'.repeat(32)}
const settings={xc:'pbe,pbe',basis:'def2-svp',auxbasis:'def2-universal-jkfit',pyscf:'2.15.0',
  threads:1,memory_mb:1152,timeout_seconds:1800,grid_level:2,max_cycle:90,conv_tol:1e-8,init_guess:'atom'}
const model={source_sha256,xyz_sha256,method:q.method,waters,settings,warnings:[]}
const preview={...model,preview_id:'c'.repeat(32),expires_in:600,ready:true,detail:'TEST'}
const row={method:q.method,run_id:'a'.repeat(12),created_at:'2026-01-01T13:06:01Z',status:'success',source_sha256}
const result={...model,run_id:row.run_id,created_at:row.created_at,selection,record_sha256:'b'.repeat(64),
  versions:{pyscf:'2.15.0',numpy:'2',scipy:'1',libxc:'7'},
  states:[1,5].map((m,i)=>({multiplicity:m,spin:m-1,formalism:i?'UKS':'RKS',n_alpha:42+2*i,n_beta:42-2*i,
    target_s2:i*6,s2:i*6.01,s2_deviation:i*.01,converged:true,grid_points:18,cycles:1,energy_eh:-100-i*.0625,
    trace:[{cycle:1,energy_eh:-100-i*.0625+1e-7}]})),delta_eh:-.0625,delta_kj_mol:-.0625*kjMolPerEh}

check('only selected DFT has records and an explicit choice. No automatic run or trial for other metals',()=>{
  const p={systems:[{format:'xyz'}],selected_plan_id:'metal-dft'}
  assert.match(metalEntry(p,{id:'metal-dft'}),/metalHistory/)
  for(const plan_id of ['metal-casscf',null]){
    assert.doesNotMatch(metalEntry({...p,selected_plan_id:plan_id},{id:'metal-dft'}),/metalHistory/)
    assert.doesNotMatch(pairChoice({plan_id},'Fe'),/mp-method/)
  }
  assert.doesNotMatch(pairChoice(q,'Fe','metal-casscf'),/mp-method/)
  assert.doesNotMatch(pairChoice(q,'Ni'),/mp-method|六水合铁/)
  assert.match(pairChoice(q,'Fe'),/metalRunPreview" disabled/)
  assert.doesNotMatch(pairChoice(q,'Fe'),/checked|metalRun"/)
})

check('worksheet is not a run permit. Source, water mapping, multiplicity and settings must match',()=>{
  const verify=(v,request=q)=>validatePairPreview(s,request,v)
  assert.equal(verify(preview),preview)
  assert.ok(!verify({...preview,ready:false,preview_id:null,expires_in:0}).ready)
  assert.ok(verify({...preview,method:'pbe0',settings:{...settings,xc:'pbe0'}},{...q,method:'pbe0'}).ready)
  for(const patch of [{center:1},{multiplicities:[3,5]},{donors:[1,1,2,3,4,5]},{closed_shell_ligands:false},
    {oxidation:1},{worksheet_id:preview.preview_id},{plan_id:'metal-casscf'},{source_sha256:xyz_sha256},{method:'pbe0'}])
    assert.throws(()=>verify(preview,{...q,...patch}))
  for(const change of [v=>v.ready=false,v=>v.expires_in=0,v=>v.preview_id=null,v=>v.source_sha256=xyz_sha256,
    v=>v.xyz_sha256=source_sha256,v=>v.waters[0].oxygen=5,v=>v.waters[2].hydrogens[1]=2,v=>v.waters[0].oh[0]=.8,
    v=>v.waters[1].fe_o=3,v=>v.waters[1].angle=NaN,v=>v.waters[1].angle=99,v=>v.settings.grid_level=3,v=>v.settings.threads=2,
    v=>v.settings.xc='pbe0',v=>v.settings.basis='def2-tzvp',v=>v.settings.init_guess='minao']){
    const copy=structuredClone(preview)
    change(copy)
    assert.throws(()=>verify(copy))
  }
})

check('use final energies in fixed 5 minus 1 direction even after reversed selection, never trust partial or unrelated records',()=>{
  const verify=v=>validatePairResult(s,row,v)
  assert.equal(verify(result),result)
  assert.notEqual(result.states[0].energy_eh,result.states[0].trace[0].energy_eh)
  for(const status of ['failed','cancelled','timeout']) assert.throws(()=>validatePairResult(s,{...row,status},result))
  for(const change of [v=>v.run_id='a'.repeat(11)+'b',v=>v.created_at='',v=>v.record_sha256='?',v=>v.versions.pyscf='2.12.0',
    v=>v.states.reverse(),v=>v.states.pop(),v=>v.states[0].converged=false,v=>v.states[1].energy_eh=Infinity,
    v=>v.states[1].n_beta++,v=>v.states[1].spin=2,v=>v.states[0].target_s2=1,v=>v.states[1].s2_deviation=0,
    v=>v.states[1].grid_points=0,v=>v.states[1].trace=[],v=>v.states[0].trace[0].cycle=2,v=>v.states[0].cycles++,
    v=>v.delta_eh*=-1,v=>v.delta_eh+=1e-10,v=>v.delta_kj_mol=0,v=>v.delta_kj_mol*=1000]){
    const copy=structuredClone(result)
    change(copy)
    assert.throws(()=>verify(copy))
  }
})
