import assert from 'node:assert/strict'
import test from 'node:test'
import { createHash } from 'node:crypto'
import { draftXYZ } from '../assets/scene.js'
import { switchPrompt } from '../assets/switch.js'
import {
  canDrawGeometry, geometryRequest, checkedFrame, checkGeometryJob, completedGeometry, savedGeometry, geometryEntry
} from '../assets/geometry-view.js'

const sha=t=>createHash('sha256').update(t).digest('hex')
const time='2026-01-01T10:10:10.000Z'
const original='1'.repeat(12),issued='2'.repeat(12)
function fixture(xtb=false) {
  const source=xtb?'xtb-relax':'rdkit',plan_id=xtb?'xtb-gfn2':'rdkit-conformers'
  const rank=xtb?null:2
  const xyz='2\n'+(xtb?'TEST relaxation':'Representative 2 MMFF94s relative 0.50000000 kcal/mol')+'\nC 0 0 0\nC 1.514 0 0\n'
  const {atoms,bonds}=draftXYZ(xyz)
  const sys={id:'s1',charge:0,multiplicity:1}
  const g={source,source_run_id:original,plan_id,recorded_at:time,rank,atom_count:2,system_id:'s1',charge:0,multiplicity:1,
    method:xtb?'GFN2-xTB':'ETKDGv3 + MMFF94s',basis:'test',energy:-1,xyz_sha256:sha(xyz),partial:false,label:'合成测试',
    relative_kcal_mol:xtb?null:.5,precision:xtb?'standard':null,step:xtb?1:null,representative_count:xtb?null:2,
    energy_unit:xtb?'Eh':'kcal/mol',max_force_eh_bohr:xtb?.0005:null,rdkit_id:xtb?null:6}
  const r={source,engine:source,system_id:'s1',status:'success',plan_id,run_id:original,recorded_at:time,method:g.method,basis:g.basis}
  if(!xtb) Object.assign(r,{representative_count:2,values:[{label:'代表构象数',value:2},{label:'最低 MMFF94s 势能',value:-1.5}]})
  else Object.assign(r,{calculation_plan_id:'xtb-relax',optimizer:'L-BFGS',timeout:600,charge:0,multiplicity:1,atom_count:2,
    termination:'converged',geometry_converged:true,electronic_converged:true,force_threshold_eh_bohr:.0005,
    steps:1,max_steps:80,evaluations:3,max_evaluations:161,initial_energy_eh:-.999,final_energy_eh:-1,delta_kj_mol:-2.62549963948,
    initial_max_force_eh_bohr:.1,max_force_eh_bohr:.0005,relaxed_sha256:g.xyz_sha256,
    history:[{step:0,energy_eh:-.999,max_force_eh_bohr:.1},{step:1,energy_eh:-1,max_force_eh_bohr:.0005}]})
  const files=(xtb?['xtb-relax/analysis/relaxed.xyz']:['.csv','.xyz','.sdf','-audit.csv','-lowest.xyz'].map(ext=>'output/s1-conformers'+ext)).map(k=>
    ({scope:'result',path:'results/'+original+'/'+k,system_id:'s1',run_id:original,sha256:xtb?sha(xyz):sha(k)}))
  const p={id:'3'.repeat(32),systems:[sys],structures:[{...sys,atoms}],selected_plan_id:plan_id,results:[r],files,figures:[]}
  const body={plan_id,source,source_run_id:original,renderer:'local',rank}
  const v={xyz,atoms,bonds,preview_id:'x'.repeat(32),geometry:g,renderer:'local',ready:true,warnings:[],detail:'test',expires_in:600}
  return {p,r,g,body,v}
}

test('only a specific RDKit run, rank and renderer can be selected, including partial and single legacy representatives',()=>{
  const {p,r,body}=fixture()
  assert.deepEqual(geometryRequest(p,r,2,'local'),body)
  assert.match(geometryEntry(p,r,0,0),/geometryOpen/)
  assert.throws(()=>geometryRequest(p,r,2,'other'))
  for(const n of [0,3,null,2.1,'2']) assert.throws(()=>geometryRequest(p,r,n,'local'))
  delete r.representative_count
  r.values[0].value=1
  r.status='partial'
  assert.equal(geometryRequest(p,r,1,'vmd').renderer,'vmd')
  assert.throws(()=>geometryRequest(p,r,2,'pymol'))
  for(const change of [{status:'failed'},{source:'import'},{comparison:true},{plan_id:'xtb-gfn2'},
    {system_id:'s2'},{engine:'pymol'},{representative_count:25},{representative_count:0}]) {
    const altered={...r,...change}
    assert.ok(!canDrawGeometry({...p,results:[altered]},altered))
  }
  assert.ok(!canDrawGeometry({...p,results:[r,r]},r))
  assert.ok(!canDrawGeometry({...p,files:[]},r))
  assert.ok(!canDrawGeometry({...p,systems:[...p.systems,...p.systems]},r))
  assert.ok(!canDrawGeometry(p,{...r}))
  assert.equal(savedGeometry(p,original),null)
})

test('preview checks source, rank, energy, XYZ digest and exact displayed coordinates, with no initial fallback',async()=>{
  for(const xtb of [false,true]) {
    const {p,r,g,v,body}=fixture(xtb)
    const frame=await checkedFrame(p,r,body,v)
    assert.deepEqual(frame.atoms,v.atoms)
    assert.deepEqual(geometryRequest(p,r,g.rank,body.renderer),body)
    for(const change of [{renderer:'vmd'},{ready:'yes'},{expires_in:0},{preview_id:''},{xyz:v.xyz+' '},
      {atoms:[v.atoms[1],v.atoms[0]]},{atoms:[v.atoms[0],{...v.atoms[1],x:1.515}]}])
      await assert.rejects(checkedFrame(p,r,body,{...v,...change}))
    for(const change of [{source_run_id:issued},{recorded_at:''},{method:'other'},{rank:1},{energy:-3},{energy_unit:'eV'},
      {xyz_sha256:'x'.repeat(64)},{step:10},{precision:'tight'},{atom_count:3},{charge:1},{partial:true},{energy:NaN}])
      await assert.rejects(checkedFrame(p,r,body,{...v,geometry:{...g,...change}}))
    if(xtb) {
      assert.throws(()=>geometryRequest(p,r,1,'local'))
      for(const change of [{status:'failed'},{termination:'step_limit'},{max_force_eh_bohr:.1},{relaxed_sha256:sha('x')},
        {electronic_converged:false},{geometry_converged:false},{steps:3}]) {
        const altered={...r,...change}
        assert.ok(!canDrawGeometry({...p,results:[altered]},altered))
      }
    }
  }
})

function completed() {
  const {p,r,g,v}=fixture()
  const entry={run_id:issued,renderer:'local',recorded_at:time,geometry:g,analysis:'TEST',warnings:[],evidence_sha256:sha('evidence.json')}
  const files=['geometry.xyz','view.tcl','geometry-a.png','geometry-b.png','measurements.csv','evidence.json'].map((file,i)=>({
    id:String(i).repeat(32),path:'results/'+issued+'/geometry/'+file,run_id:issued,system_id:'s1',source_run_id:original,geometry_source:r.engine,
    scope:'result',url:'/api/projects/'+p.id+'/files/'+String(i).repeat(32),sha256:file==='geometry.xyz'?sha(v.xyz):sha(file)
  }))
  const next={...p,geometry_views:[entry],files:p.files.concat(files),figures:[{},...files.slice(2,4).map(x=>({...x})),{}]}
  return {next,p,v}
}
test('a finished drawing locates its exact files and figure by new id, never by latest figure',()=>{
  const {p,v,next}=completed()
  assert.equal(completedGeometry(next,p,v,issued).first,1)
  for(const edit of [
    q=>q.id='other',q=>q.files.pop(),q=>q.files.at(-1).id=q.files.at(-2).id,q=>q.figures[1].url='other',q=>q.figures[1].source_run_id='other',
    q=>q.files.at(-6).sha256=sha('wrong'),q=>q.geometry_views[0].renderer='pymol',q=>q.geometry_views[0].geometry.rank=1,
    q=>q.geometry_views.push(q.geometry_views[0]),q=>q.geometry_views[0].geometry.source_run_id=issued,
    q=>q.geometry_views[0].geometry.rdkit_id=22
  ]) {
    const q=structuredClone(next)
    edit(q)
    assert.throws(()=>completedGeometry(q,p,v,issued),edit.toString())
  }
  const job={id:'a'.repeat(32),project_id:p.id,geometry_id:issued,status:'queued'}
  checkGeometryJob(job,p)
  for(const change of [{id:'1'.repeat(32)},{geometry_id:original},{geometry_id:'c'.repeat(12)},{project_id:'other'},{status:'ok'}])
    assert.throws(()=>checkGeometryJob({...job,...change},p,job))
  assert.throws(()=>checkGeometryJob(job,next))
})

test('changing a plan discloses drawings that would be reset and rejects a stale count',()=>{
  const {next:p}=completed(),other={id:'other'}
  const counts={curated:0,results:1,files:6,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,geometry_views:1}
  const view={preview_id:'TEST',plan_id:'other',current_plan_id:p.selected_plan_id,requires_confirmation:true,counts,warnings:[]}
  assert.match(switchPrompt(p,other,view,false),/计算构型出图 1 次/)
  assert.throws(()=>switchPrompt(p,other,{...view,requires_confirmation:false},false))
  assert.throws(()=>switchPrompt(p,other,{...view,counts:{...counts,geometry_views:2}},false))
})

test('external drawings keep their own images, source and local files together',()=>{
  for(const [renderer,images] of [['vmd',['vmd.png']],['pymol',['pymol-a.png','pymol-b.png']]]) {
    const {next,p,v}=completed()
    next.geometry_views[0].renderer=v.renderer=renderer
    for(const [i,file] of images.entries()) {
      const id=(i+6).toString().repeat(32)
      const record={...next.files.at(-1),path:`results/${issued}/geometry/${file}`,id,
        url:`/api/projects/${p.id}/files/${id}`,sha256:sha(file)}
      next.files.push(record)
      next.figures.splice(i+1,0,{...record})
    }
    const drawing=completedGeometry(next,p,v,issued)
    assert.ok(drawing.pictures[0].path.endsWith(images[0]))
    assert.equal(drawing.pictures.length,2+images.length)
    next.figures[1].source_run_id=issued
    assert.equal(savedGeometry(next,issued),null)
  }
})
