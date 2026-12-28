import test from 'node:test'
import assert from 'node:assert/strict'
import {periodicSystems,periodicEntry,periodicQuery,checkedImages} from '../assets/periodic-neighbors.js'
import {cellCorners,imageType,camera,projectImages,picture,pickImage} from '../assets/periodic-map.js'

const st={id:'s1',format:'poscar',role:'bulk',periodic:true,pbc:[true,true,true],
  atoms:[{element:'Si',x:10,y:0,z:0},{element:'O',x:.25,y:0,z:0}],
  cell:[[2,0,0],[1,3,0],[0,0,5]]}
const files=['-original.poscar','.xyz'].map((suffix,i)=>({scope:'structure',system_id:'s1',
  path:'structures/s1/s1'+suffix,sha256:String(i).repeat(64)}))
const project={structures:[st],systems:[{id:'s1',role:'bulk'}],updated_at:'test',files}
const q=periodicQuery(project,st,1,null,'0.2 0.25 2')
const shell=(cutoff,count,atom_count,self_count,shifted_count=count)=>({cutoff,count,atom_count,self_count,shifted_count})
const img=(id,atom,h,dx)=>({id,atom,element:st.atoms[atom-1].element,shift:[h,0,0],delta:[dx,0,0],distance:Math.abs(dx)})
const data={preview_id:'v'.repeat(32),expires_in:600,center:1,element:null,cutoffs:q.cutoffs,warnings:[],
  source:{system_id:'s1',format:'poscar',atom_count:2,source_sha256:files[0].sha256,structure_sha256:files[1].sha256},
  origin:[0,0,0],cell:st.cell,shells:[shell(.2,0,0,0),shell(.25,1,1,0),shell(2,4,2,2)],
  images:[img(1,2,5,.25),img(2,2,4,-1.75),img(3,1,-1,-2),img(4,1,1,2)]}
const ok=d=>checkedImages(st,q,d,files)

test('input only: periodic POSCAR, P1 CIF or full XYZ, including one atom and not requiring a plan',()=>{
  assert.match(periodicEntry(project),/periodicOpen/)
  assert.deepEqual(q,{system_id:'s1',plan_id:null,updated_at:'test',center:1,element:null,cutoffs:[.2,.25,2]})
  for(const format of ['poscar','cif','xyz']) {
    const single={...st,format,atoms:st.atoms.slice(0,1)}
    assert.equal(periodicQuery({...project,structures:[single]},single,1,'Si','50').element,'Si')
  }
  for(const bad of [{periodic:false},{format:'pdb'},{pbc:[true,true,false]},{pbc:[1,1,1]},
    {role:'macromolecule'},{asymmetric_unit:true},{cell:[]},{atoms:[]},{atoms:Array(2001).fill(st.atoms[0])}])
    assert.deepEqual(periodicSystems({...project,structures:[{...st,...bad}]}),[])
  for(const bad of ['','0','1 2 2','3 2','−3',' 5.0，.5 ','1,2,3,4','NaN','1e999','50.00001'])
    assert.throws(()=>periodicQuery(project,st,1,null,bad))
  for(const [i,e] of [[0,null],[1,'Xe'],[3,'Si'],['1','O'],[1.1,'Si']])
    assert.throws(()=>periodicQuery(project,st,i,e,'3'))
})

test('exact counts and ties, multiple images of an input site far outside cell, nonzero center images',()=>{
  assert.ok(ok(data))
  assert.deepEqual(data.images.map(x=>imageType(x,1)),['shifted','shifted','self','self'])
  assert.equal(imageType(img(1,2,0,1),1),'base')
  const filter={...q,element:'Si'}
  const selected={...data,element:'Si',images:[img(1,1,-1,-2),img(2,1,1,2)],
    shells:[shell(.2,0,0,0),shell(.25,0,0,0),shell(2,2,1,2)]}
  assert.ok(checkedImages(st,filter,selected,files))
  assert.equal(checkedImages(st,filter,{...data,element:'Si'},files),false)
  const empty={...data,images:[],shells:[data.shells[0]],cutoffs:[.2]}
  assert.ok(checkedImages(st,{...q,cutoffs:[.2]},empty,files))
  const cutoffs=[.2,.24999999999999997,2]
  assert.equal(checkedImages(st,{...q,cutoffs},{...data,cutoffs,shells:[data.shells[0],shell(cutoffs[1],1,1,0),data.shells[2]]},files),false)
})
test('reordered, duplicate, stale, malformed, non-finite and inconsistent data do not enable a picture',()=>{
  for(const change of [d=>d.center=2,d=>d.cutoffs.reverse(),d=>d.source.system_id='s2',d=>d.source.source_sha256='5'.repeat(64),
    d=>d.source.format='xyz',d=>d.expires_in=900,d=>d.preview_id='0',d=>d.origin[0]=Infinity,d=>d.cell[1][0]=0,
    d=>d.images.reverse(),d=>d.images[0].shift[0]=-5,d=>d.images[0].delta[0]=-.25,d=>d.images[0].distance+=1e-6,
    d=>d.images[2].element='C',d=>d.images[0].id=2,d=>d.images[3].shift=[0,0,0],d=>d.images.pop(),
    d=>d.images[3]=img(4,1,-1,-2),d=>d.images[1].delta[2]=NaN,d=>d.images[2].atom=0,
    d=>d.shells[2].count=2,d=>d.shells[1].shifted_count=0,d=>d.shells[2].self_count=1,
    d=>d.shells[2].atom_count=4,d=>d.shells[0].cutoff=.3,d=>d.images[0].shift[0]=4.5,
    d=>{d.images[2]=img(3,1,1,2);d.images[3]=img(4,1,-1,-2)}]) {
    const v=structuredClone(data)
    change(v)
    assert.equal(ok(v),false,String(change))
  }
})

test('row vectors, containing-cell corner, true displacements, projection collisions and a dense selected image',()=>{
  const origin=[-.2,-1,-3]
  const corners=cellCorners(st.cell,origin)
  assert.deepEqual(corners[0],origin)
  assert.deepEqual(corners[3],[2.8,2,-3])
  assert.deepEqual(corners[7],[2.8,2,2])
  const view={...camera(),pitch:0,yaw:0}
  const fit=projectImages(data,4,2,view,420,300)
  assert.equal(fit.points.length,4)
  assert.equal(fit.centerPoint.x,210)
  assert.equal(fit.points[2].x+fit.points[3].x,420)
  const front=[{id:3,x:120,y:150},{id:1,x:120,y:150}]
  assert.equal(pickImage(front,1,120,150),3)
  assert.equal(pickImage(front,3,120,150),1)
  assert.equal(pickImage(front,1,10,10),undefined)
  const many=Array.from({length:4096},(_,i)=>img(i+1,1,i+1,(i+1)/128))
  const scene=projectImages({...data,images:many},4096,4095,camera(),250,204)
  assert.equal(scene.omitted,4000)
  assert.equal(scene.points.at(-1).id,4095)
  const svg=picture(scene,camera(),4095,250,204,()=>'<script>')
  assert.equal((svg.match(/class="pn-edge"/g)||[]).length,12)
  assert.doesNotMatch(svg,/<script>|NaN|Infinity/)
  const empty=projectImages(data,0,0,camera(),220,200)
  assert.equal(empty.points.length,0)
  assert.ok(empty.corners.every(({x,y})=>x>0&&x<220&&y>0&&y<200))
})
