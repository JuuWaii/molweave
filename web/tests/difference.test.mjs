// Artificial values with deliberately different X, Y and Z strides. These
// exercise matrix orientation and the read-only display, not chemistry.
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  amplitude,correctSlice,densityRGB,differenceCSV,locationAt,movePoint,pointAt,sample,samplePlane
} from '../assets/difference-plot.js'
import { differenceEntry,differenceFigure,differenceNotice,differencePlan } from '../assets/difference.js'

const boot={version:'0.23.0'}
const software={version:boot.version,name:'MolWeave 机理谱',authors:'MolWeave contributors',
  url:'https://github.com/JuuWaii/molweave',license:'LicenseRef-MolWeave-NC-Attribution-1.0'}
function setup(count=2,hf=true) {
  const fragments=Array.from({length:count},(_,k)=>[3*k+1,3*k+2,3*k+3])
  const system={id:'s1',charge:0,multiplicity:1,fragments}
  const atoms=fragments.flatMap((g,i)=>g.map((_,j)=>({
    element:j===0?'O':'H',x:2.9*i,y:j===1?.95:0,z:j===2?.92:0
  })))
  const plan={id:hf?'hf-sto3g':'pbe0-svp',engines:['pyscf'],ready:true,method:hf?'HF':'PBE0',basis:hf?'STO-3G':'def2-SVP'}
  const p={id:'test',systems:[system],structures:[{...system,atoms}],plans:[plan],selected_plan_id:plan.id}
  const q={run_id:'123456789abc',plan_id:plan.id,system_id:system.id}
  const d={trace_delta:1.2e-14,fragment_count:count,grid:65,unit:'e/bohr^3',
    cube_sha256:'a'.repeat(64),evidence_sha256:'e'.repeat(64),bohr_angstrom:0.52917721092,
    margin_bohr:3,origin_bohr:[-3,-3,-3]}
  d.step_bohr=[2.9*(count-1),.95,.92].map(extent=>(extent/d.bohr_angstrom+6)/64)
  const r={...q,method:plan.method,basis:plan.basis,source:'pyscf',engine:'pyscf',status:'success',
    input_sha256:'b'.repeat(64),density_difference:d}
  const file=(id,sha256)=>({...q,id,path:`results/${q.run_id}/output/s1-pyscf-${id}`,
    scope:'result',sha256,url:'/api/projects/test/files/'+id})
  p.files=[file('job.json',r.input_sha256),file('difference.json',d.evidence_sha256),
    {...file('difference.cube',d.cube_sha256),quantity:'difference'}]
  p.results=[r]
  p.figures=[{...q,path:`results/${q.run_id}/fields/s1-difference/difference.png`}]
  return {p,q,d,r,plan}
}
const field=([x,y,z])=>1e-6*((x-33)*10000+(y-33)*100+z-33)
const indices=(axis,i,u,v)=>({x:[i,u,v],y:[u,i,v],z:[u,v,i]})[axis]
function make(axis='z',i=33) {
  const {p,q,d,r}=setup()
  const k='xyz'.indexOf(axis)
  const values=Array.from({length:65},(_,y)=>Array.from({length:65},(_,x)=>field(indices(axis,i,x+1,y+1))))
  const s={...q,method:r.method,basis:r.basis,grid:65,unit:d.unit,fragment_count:2,trace_delta:d.trace_delta,
    input_sha256:r.input_sha256,cube_sha256:d.cube_sha256,software,axis,index:i,
    axes:'xyz'.replace(axis,'').split(''),origin_angstrom:d.origin_bohr.map(x=>x*d.bohr_angstrom),
    step_angstrom:d.step_bohr.map(x=>x*d.bohr_angstrom),values,slice_min:values[0][0],slice_max:values[64][64],
    atoms:p.structures[0].atoms.map(({x,y,z,element},index)=>({index:index+1,fragment:1+Math.floor(index/3),element,
      xyz_angstrom:[x,y,z]}))}
  s.coordinate_angstrom=s.origin_angstrom[k]+s.step_angstrom[k]*(i-1)
  const peak=indices=>({indices,xyz_angstrom:locationAt(s,indices),value:field(indices)})
  s.minimum=peak([1,1,1])
  s.maximum=peak([65,65,65])
  return {s,q:{...q,axis,index:i},p,r}
}

test('Difference prompt respects the restricted methods, neutral singlet water fragments and single gas system',()=>{
  for(const hf of [false,true]) for(const n of [1,2,3,4,7,8,9]) {
    const {p}=setup(n,hf)
    assert.equal(differencePlan(p),n>=2&&n<=(hf?2:8))
  }
  const {p,r,plan}=setup()
  assert.match(differenceNotice(p,true),/5 次 SCF/)
  assert.match(differenceNotice(p,true),/全簇基组/)
  assert.match(differenceEntry(p,r,0),/查看差分电子密度/)
  assert.equal(differenceFigure(p,r),0)
  assert.match(differenceEntry(p,{...r,density_difference:undefined},0),/重新确认/)
  for(const patch of [{engine:'gaussian'},{run_id:'other'},{source:'import'},{status:'failed'},{system_id:'s2'}])
    assert.equal(differenceEntry(p,{...r,...patch},0),'')
  for(const patch of [{id:'li-pbe0-svp'},{engines:['gaussian']},{ready:false},{solvent_model:'pcm'}])
    assert.equal(differencePlan(p,{...plan,...patch}),false)
  for(const patch of [{solvent:'water'},{systems:[...p.systems,...p.systems]},{selected_plan_id:'xtb-gfn2'}])
    assert.equal(differencePlan({...p,...patch}),false)
  assert.equal(differencePlan({...p,structures:[{...p.structures[0],pbc:[true,false,true]}]}),false)
  p.systems[0].fragments[1][1]=2
  assert.equal(differencePlan(p),false)
})

test('Difference verification binds units, hashes, source coordinates, fragment order, extrema, cells and software',()=>{
  for(const change of [
    s=>s.run_id='other',s=>s.axis='x',s=>s.axes.reverse(),s=>s.minimum.indices[1]=0,s=>s.maximum.value=0,
    s=>s.slice_max+=1,s=>s.values[0].pop(),s=>s.values[7][8]=NaN,s=>s.values[64][64]=Infinity,
    s=>s.coordinate_angstrom+=1e-4,s=>s.step_angstrom[2]*=2,s=>s.origin_angstrom[1]-=1,
    s=>s.atoms[0].fragment=2,s=>s.atoms.reverse(),s=>s.atoms[1].xyz_angstrom[0]+=1e-5,s=>s.atoms[1].element='N',
    s=>s.input_sha256='c'.repeat(64),s=>s.cube_sha256='a'.repeat(63),s=>s.grid=49,s=>s.unit='a.u.',
    s=>s.software={...s.software,name:'other'},s=>s.minimum.xyz_angstrom[0]+=1,
    (_,p)=>p.results[0].density_difference.margin_bohr=4,
    (s,p)=>s.trace_delta=p.results[0].density_difference.trace_delta=1e-6,
    (s,p)=>{p.structures[0].atoms[3].x=2.8;s.atoms[3].xyz_angstrom[0]=2.8
      p.structures[0].atoms[4].x=2.8;s.atoms[4].xyz_angstrom[0]=2.8
      p.structures[0].atoms[5].x=2.8;s.atoms[5].xyz_angstrom[0]=2.8},
    (_,p)=>p.files[0].url='/api/projects/other/files/job.json',(_,p)=>p.files[1].sha256='d'.repeat(64),
    (_,p)=>p.files[2].quantity='orbital',(_,p)=>p.files.push(p.files[0]),(_,p)=>p.files.pop()
  ]) {
    const {p,r,q,s}=make()
    assert.ok(correctSlice(s,q,p,r,boot))
    change(s,p)
    assert.equal(correctSlice(s,q,p,r,boot),false,change.toString())
  }
})

test('Three physical aspect ratios and all CSV values round-trip to the 1-based source indices',()=>{
  const anchor=make().s
  for(const axis of 'xyz') for(const layer of [1,24,65]) {
    const {p,q,r,s}=make(axis,layer)
    assert.ok(correctSlice(s,q,p,r,boot,anchor))
    const csv=differenceCSV(s).trim().split('\r\n')
    assert.match(csv.shift(),/delta_rho_e_per_bohr3/)
    assert.equal(csv.length,4225)
    for(const [k,line] of csv.entries()) {
      const row=line.split(','),idx=indices(axis,layer,k%65+1,1+Math.floor(k/65))
      assert.equal(row[0],axis)
      assert.deepEqual(row.slice(2,5).map(Number),idx)
      assert.deepEqual(row.slice(5,8).map(Number),locationAt(s,idx))
      assert.equal(Number(row[8]),field(idx))
      assert.equal(sample(s,idx),field(idx))
    }
    for(const width of [356,640,744]) {
      const g=samplePlane(s,width)
      assert.ok(Math.abs(g.w/g.h-s.step_angstrom[g.u]/s.step_angstrom[g.v])<1e-10)
      assert.deepEqual(pointAt(s,g,g.x,g.y),indices(axis,layer,1,65))
      assert.deepEqual(pointAt(s,g,g.x+g.w,g.y+g.h),indices(axis,layer,65,1))
      assert.equal(pointAt(s,g,g.x-1,g.y),null)
      const middle=indices(axis,layer,33,33)
      assert.deepEqual(movePoint(s,middle,'ArrowUp',5),indices(axis,layer,33,38))
      assert.deepEqual(movePoint(s,middle,'ArrowRight',1),indices(axis,layer,34,33))
    }
  }
})
test('White zero and symmetric square-root colors have the same scale across layers by default',()=>{
  const s=make('x',33).s,limit=amplitude(s,false)
  assert.equal(limit,s.maximum.value)
  assert.equal(amplitude(s,true),s.slice_max)
  assert.deepEqual(densityRGB(0,limit),[255,255,255])
  assert.deepEqual(densityRGB(limit,limit),[174,48,12])
  assert.deepEqual(densityRGB(-limit,limit),[14,60,136])
  assert.deepEqual(densityRGB(-limit/4,limit),[100,174,230])
  assert.deepEqual(densityRGB(limit/4,limit),[253,171,83])
})
