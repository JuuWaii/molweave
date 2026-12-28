import test from 'node:test'
import assert from 'node:assert/strict'
import {forceQuery,forceEntry,checkedForces,sortedForces} from '../assets/force-view.js'
import {forcePicture,orientation,projectForces,turn} from '../assets/force-map.js'

const id='ab1234567890',hash=n=>String(n).repeat(64)
const positions=[[0,0,0],[2,1,0],[1,1.5,-.2]]
const vectors=[[.003,.004,0],[-.003,-.004,0],[0,0,-.0002]]
const periodicCell=[[4,0,0],[1,5,0],[.3,.1,3]]
const geometry=(periodic=false)=>{
  const engine=periodic?'cp2k':'xtb',plan_id=periodic?'cp2k-pbe':'xtb-gfn2'
  const st={periodic,id:'s1',cell:periodic?periodicCell:[],
    atoms:positions.map(([x,y,z],i)=>({element:i?'O':'Si',x,y,z}))}
  const r={status:'success',source:engine,engine,plan_id,run_id:id,system_id:'s1',atom_count:3,
    charge:0,multiplicity:1,scf_steps:3,raw_sha256:hash(4),method:periodic?'PBE':'GFN2-xTB',basis:'test',input_sha256:hash(0),output_sha256:hash(1),
    force_vectors_au:vectors,energy_eh:-8,
    ...periodic?{method_source:'generated_input',normal_termination:true,scf_converged:true}:
      {medium:'gas',converged:true,gradient_eh_bohr:vectors.map(v=>v.map(x=>-x))}}
  const p={version:'test',updated_at:'2026-01-01',selected_plan_id:plan_id,results:[r],structures:[st],
    files:[{path:'structures/s1/s1.xyz',scope:'structure',system_id:'s1',sha256:hash(2)},
      {path:`results/${id}/output/test-result.json`,scope:'result',system_id:'s1',run_id:id,sha256:hash(3)}]}
  const v={preview_id:'S'.repeat(32),expires_in:600,energy_eh:-8,periodic,cell:st.cell,warnings:[],units:{xyz:'Å',cell:'Å',force:'Eh/bohr',energy_eh:'Eh'},
    source:{charge:0,multiplicity:1,scf_steps:3,raw_sha256:hash(4),project_version:'test',engine,plan_id,system_id:'s1',run_id:id,method:r.method,basis:r.basis,version:'0.0',
      input_sha256:hash(0),output_sha256:hash(1),structure_sha256:hash(2),result_sha256:hash(3),atom_count:3},
    atoms:st.atoms.map(({element},i)=>({element,index:i+1,xyz:positions[i],force:vectors[i],norm:Math.hypot(...vectors[i])})),
    max_force:.005,max_atoms:[1,2],net_force:[0,0,-.0002],net_norm:.0002}
  return {p,r,v:structuredClone(v)}
}
test('per-run force control only on a current local fixed geometry result',()=>{
  for(const periodic of [false,true]) {
    const {p,r,v}=geometry(periodic)
    assert.match(forceEntry(p,r,4),/forceOpen.*data-i="4"/)
    assert.ok(checkedForces(p,r,v))
    assert.deepEqual(forceQuery(p,r),{updated_at:p.updated_at,plan_id:r.plan_id,engine:r.engine,run_id:id,
      system_id:'s1',input_sha256:hash(0),output_sha256:hash(1)})
    const invalid=[{status:'partial'},{status:'failed'},{source:'import'},{comparison:true},{association:true},
      {input_sha256:'x'},{output_sha256:null},{atom_count:4},{force_vectors_au:[[0,0,0]]},{run_id:''},
      ...periodic?[{scf_converged:false},{normal_termination:false},{method_source:'log'}]:[{medium:'solvent'},{converged:false}]]
    for(const patch of invalid) {
      const bad={...r,...patch}
      assert.equal(forceEntry({...p,results:[bad]},bad,0),'')
    }
    assert.equal(forceQuery({...p,selected_plan_id:'different'},r),undefined)
    assert.equal(forceQuery({...p,results:[r,{...r}]},r),undefined)
    for(const engine of ['xtb-batch','xtb-relax','xtb-frequencies','xtb-alpb','pyscf','gaussian','rdkit']) {
      const other={...r,engine,source:engine}
      assert.equal(forceQuery({...p,results:[other]},other),undefined)
    }
  }
})
test('cross-binding or inconsistent values cannot become a plot or a download',()=>{
  for(const periodic of [false,true]) {
    const {p,r,v}=geometry(periodic)
    for(const mutate of [
      x=>x.preview_id='',x=>x.expires_in=900,x=>x.energy_eh+=1e-12,x=>x.source.run_id='a'.repeat(12),
      x=>x.units.force='eV/Å',x=>x.source.charge=1,x=>x.source.scf_steps=8,x=>x.source.system_id='s2',x=>x.source.method='wrong',x=>x.source.basis='wrong',x=>x.source.atom_count=1,
      x=>x.source.result_sha256=hash(0),x=>x.source.structure_sha256=hash(3),x=>x.source.input_sha256=hash(3),
      x=>x.source.output_sha256=hash(2),x=>x.net_force[0]=1e-9,x=>x.net_norm=0,x=>x.max_atoms.pop(),x=>x.max_force+=1e-6,
      x=>x.atoms.reverse(),x=>x.atoms[1].index=1,x=>x.atoms[1].xyz[0]+=1e-7,x=>x.atoms[0].element='Li',
      x=>x.atoms.pop(),x=>x.atoms[0].force[0]*=-1,x=>x.atoms[0].norm=Infinity,x=>x.atoms[1].force[1]=NaN,
      x=>x.periodic=!periodic,x=>x.cell=periodic?[]:periodicCell,x=>x.warnings=[{}]
    ]) {
      const bad=structuredClone(v)
      mutate(bad)
      assert.equal(checkedForces(p,r,bad),false,String(mutate))
    }
    if(periodic) {
      v.atoms[1].xyz[2]+=4.91e-13
      assert.ok(checkedForces(p,r,v))
      v.cell[1][0]=0
    } else r.gradient_eh_bohr[2][2]*=-1
    assert.equal(checkedForces(p,r,v),false)
  }
})

const view=(plane='XY',scale=1)=>({basis:orientation(plane),scale,element:'',solo:false,selected:1})
const at=(v,camera)=>projectForces(v,camera,400,280)
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-10,`${a} != ${b}`)
test('axis orientation, negative screen y, signed depth, shared scale and exact arrow tips',()=>{
  const {v}=geometry(true)
  const xy=at(v,view()),first=xy.atoms[0]
  close(first.dx,.003*xy.factor)
  close(first.dy,-.004*xy.factor)
  assert.equal(xy.atoms[2].kind,'away')
  const xz=at(v,view('XZ'))
  assert.ok(xz.atoms[0].dx>0&&xz.atoms[0].dy===0&&xz.atoms[0].vector[2]<0)
  const yz=at(v,view('YZ'))
  close(yz.atoms[0].dx,.004*yz.factor)
  close(yz.atoms[2].dy,.0002*yz.factor)
  assert.equal(yz.atoms[0].vector[2],.003)
  const svg=forcePicture(xy,view(),400,280)
  assert.match(svg,/data-fv-vector="1"/)
  assert.equal(svg.match(/class="fv-edge"/g).length,12)
  const [,tx,ty]=svg.match(/data-fv-vector="1".*?<polygon points="([^ ]+) ([^ ]+)/s)
  assert.ok(Math.abs(+tx-first.x-first.dx)<.0001&&Math.abs(+ty-first.y-first.dy)<.0001)
  const twice=at(v,{...view('XY',2),solo:true,selected:2})
  assert.equal(twice.atoms[0].active,false)
  close(twice.atoms[1].length,2*xy.atoms[1].length)
  close(twice.atoms[1].x,xy.atoms[1].x)
  const half=at(v,{...view('XY',.5),element:'O'})
  close(half.atoms[1].length,xy.atoms[1].length/2)
  assert.deepEqual(half.atoms.map(a=>a.included),[false,true,true])
})
test('exact zeros, negligible forces and foreshortening keep their numbers without synthetic arrows',()=>{
  const {v}=geometry()
  const forces=[[0,0,0],[0,0,3e-12],[0,0,.02],[0,0,-.02],[1e-6,0,.02],[.02,0,0],[.01,0,0]]
  v.atoms=forces.map((force,i)=>({index:i+1,element:'H',force,norm:Math.hypot(...force),xyz:[i,2,0]}))
  v.max_force=Math.max(...v.atoms.map(a=>a.norm))
  const scene=at(v,view())
  assert.deepEqual(scene.atoms.map(a=>a.kind),['zero','tiny','toward','away','short','arrow','arrow'])
  close(scene.atoms[5].length,2*scene.atoms[6].length)
  assert.deepEqual(sortedForces(v.atoms,'force','').map(a=>a.index),[5,3,4,6,7,2,1])
  assert.equal(sortedForces(v.atoms,'number','Si').length,0)
  v.atoms=v.atoms.slice(0,2)
  v.max_force=3e-12
  const tiny=at(v,view())
  assert.doesNotMatch(forcePicture(tiny,view(),400,280),/data-fv-vector|NaN|Infinity/)
  assert.equal(tiny.atoms[1].vector[2],3e-12)
})
test('a rotated skew cell and all 512 sites and tips stay in bounds at 2×',()=>{
  const {v}=geometry(true)
  const camera=view('iso',2)
  v.atoms=Array.from({length:512},(_,i)=>({...v.atoms[i%3],index:i+1,xyz:[(i%8)/4,(i%64)/8,Math.floor(i/64)]}))
  camera.selected=512
  for(let i=0;i<20;i++) {
    camera.basis=turn(camera.basis,31,-23)
    const scene=projectForces(v,camera,220,240)
    for(const a of scene.atoms) {
      close(Math.hypot(...a.vector),v.atoms[a.id-1].norm)
      assert.ok(a.x+a.dx>0&&a.x+a.dx<220&&a.y+a.dy>0&&a.y+a.dy<240)
    }
    if(!i) assert.equal(forcePicture(scene,camera,220,240).match(/data-fv-atom=/g).length,512)
  }
})
