// Synthetic rows exercise the display contract. No simulation engine or network.
import test from 'node:test'
import assert from 'node:assert/strict'
import { checkEnergies, energyBulk, energyChoices, energyList, energyTable,
  historyMatches, projectHistory } from '../assets/frame-energy.js'

const id=(n,width=32)=>n.toString(16).padStart(width,'a')
const src={p:{id:id(0),version:'0.43.0'},query:{source:'sdf',group_sha256:id(1,64),plan_id:null,system_id:'s1'},
  st:{atoms:Array(9)},system:{charge:0,multiplicity:1},hash:id(2,64),count:3,
  group:{group_sha256:id(1,64),frames:[3,1,2].map((position,i)=>({position,xyz_sha256:id(i+4,64)}))}}
const source={source:'sdf',source_project_id:src.p.id,source_version:'0.43.0',source_run_id:null,system_id:'s1',
  plan_id:null,group_sha256:src.group.group_sha256,source_sha256:src.hash,frame_count:3,atom_count:9,charge:0,multiplicity:1}
const header=(m,count,zero_frames)=>({id:m,plan_id:m==='xtb'?'xtb-gfn2':'pbe0-svp',count,zero_frames,
  engine:m==='xtb'?'tblite':'pyscf',method:m==='xtb'?'GFN2-xTB':'PBE0',basis:m==='xtb'?null:'def2-SVP',label:m,version:'test-only'})
const records=[[1,'xtb'],[1,'pbe0'],[1,'pbe0'],[2,'pbe0'],[3,'xtb']].map(([frame,method],i)=>({
  project_id:id(i===2?2:i+1),run_id:id(i+1,12),name:'测试 <图>',frame,method,position:src.group.frames[frame-1].position,
  plan_id:header(method).plan_id,charge:0,multiplicity:1,sha256:id(i+10,64),updated_at:'2026-12-02T12:14:16Z'
}))
const list={source,candidates:records,warnings:[]}
const rows=energyList(src,list),picks=energyBulk(rows,new Set([records[1]]))
const point=(i,e,d)=>{
  const {project_id,run_id,frame}=records[i]
  return {project_id,run_id,energy_eh:e,relative_kj_mol:d,xyz_sha256:src.group.frames[frame-1].xyz_sha256}
}
const view={source,preview_id:'-'.repeat(32),expires_in:600,methods:[header('xtb',2,[1]),header('pbe0',2,[2])],warnings:[],
  rows:[
    {frame:1,position:3,xtb:point(0,-10,0),pbe0:point(1,-99.999,2.62549964)},
    {frame:2,position:1,xtb:null,pbe0:point(3,-100,0)},
    {frame:3,position:2,xtb:point(4,-9.998,5.25099928),pbe0:null}
  ]}

test('history uses escaped summaries, distinguishing same names by minimal unique id, source and method',()=>{
  const p={id:id(1),name:'同名<svg>',direction:'气相',selected_plan_id:'pbe0-svp',method:'PBE0',basis:'def2-SVP',
    frame_summary:{source:'trajectory',source_project_id:id(3),source_run_id:id(4,12),frame:1,position:3,system_id:'s1'}}
  const html=projectHistory([p,{...p,id:id(2),frame_summary:null}])
  assert.ok(html.includes('<code>#'+id(1)+'</code>')&&html.includes('<code>#'+id(2)+'</code>'))
  assert.doesNotMatch(html,/<svg>/)
  assert.match(html,/原帧 1 · SDF 原条 3/)
  assert.match(html,/PBE0 \/ def2-SVP/)
  assert.equal(historyMatches('PBE0/def2-SVP 原帧 11　项目 #abc','  pbe０    ABC  原帧11'),true)
  assert.equal(historyMatches('PBE0/def2-SVP 原帧 11','原帧2'),false)
  assert.equal(historyMatches('原帧 11 · 原条 12','原帧 1'),false)
  assert.equal(historyMatches('原帧 11 · 原条 12','原条 １'),false)
  assert.equal(historyMatches('原帧 11 · 原条 12','原条 12 原帧11'),true)
  assert.match(projectHistory([{id:p.id,name:'旧档'}]),/未选方案/)
  assert.doesNotMatch(projectHistory([{...p,frame_summary:{...p.frame_summary,frame:0}}]),/原帧/)
})

test('matching a file digest alone cannot join a second source, associated trajectory, or run',()=>{
  for(const delta of [{source_project_id:id(1)},{source_version:'0.44.0'},{source:'trajectory'},
    {system_id:'s2'},{source_run_id:id(2,12)},{group_sha256:null},{source_sha256:id(0,64)},
    {plan_id:'xtb-gfn2'},{frame_count:2},{atom_count:2},{charge:1},{multiplicity:3}])
    assert.throws(()=>energyList(src,{...list,source:{...source,...delta}}))
  for(const delta of [{position:1},{frame:0},{frame:4},{method:'xtb-batch'},{plan_id:'pbe0-svp'},
    {sha256:null},{charge:1},{multiplicity:2},{project_id:id(0)},{run_id:''}])
    assert.throws(()=>energyList(src,{...list,candidates:[{...records[0],...delta}]}))
  assert.throws(()=>energyList(src,{...list,candidates:records.concat(records[0])}))
  assert.ok(energyList(src,{...list,candidates:[]}).every(r=>!r.xtb.length&&!r.pbe0.length))
})
test('batch selection skips duplicate runs, keeps manual decisions and original frame order',()=>{
  const set=energyBulk(rows,new Set())
  assert.deepEqual([...set],[records[0],records[3],records[4]])
  assert.equal(energyBulk(rows,set,true).size,0)
  assert.deepEqual([...energyBulk(rows,picks,true)],[records[0],records[1]])
  assert.deepEqual(energyChoices(rows,picks),[0,1,3,4].map(i=>{
    const {project_id,run_id,sha256}=records[i]
    return {project_id,run_id,sha256}
  }))
  for(const bad of [new Set(),new Set([...picks,records[2]]),new Set([{...records[2]}]),
    new Set(Array.from({length:65},()=>({})))]) assert.throws(()=>energyChoices(rows,bad))
})
test('separate zero references, exact ids and signed Eₕ retained, no fabricated values in gaps',()=>{
  assert.equal(checkEnergies(src,rows,picks,view),view)
  const html=energyTable(rows,view)
  assert.match(html,/零点 · 原帧 1/)
  assert.match(html,/零点 · 原帧 2/)
  assert.match(html,/未找到/)
  assert.match(html,/2\.6255/)
  const tied=structuredClone(view)
  tied.methods[0].zero_frames.push(3)
  Object.assign(tied.rows[2].xtb,{energy_eh:-10,relative_kj_mol:0})
  assert.equal(checkEnergies(src,rows,picks,tied),tied)
  for(const mutate of [
    v=>v.rows.reverse(),v=>v.rows.pop(),v=>v.rows[0].position=1,v=>v.rows[0].xtb.energy_eh=Infinity,
    v=>v.rows[0].pbe0.run_id=records[2].run_id,v=>v.rows[0].pbe0.xyz_sha256=id(7,64),
    v=>v.rows[0].pbe0.relative_kj_mol=0,v=>v.rows[1].xtb=v.rows[0].xtb,
    v=>v.methods[1].basis='def2-TZVP',v=>v.methods[1].zero_frames=[1],v=>v.methods[1].count=3,
    v=>v.source.source_project_id=id(2),v=>v.preview_id=null,v=>v.expires_in=0,
    v=>v.methods[1].medium='solvent',v=>v.methods[0].charge=1,v=>v.eh_to_kj_mol=1
  ]) {
    const wrong=structuredClone(view)
    mutate(wrong)
    assert.throws(()=>checkEnergies(src,rows,picks,wrong))
  }
})
test('one selected result has no relative value, overwritten null or zero reference is rejected',()=>{
  const x=new Set([records[0]])
  const v={...view,methods:[header('xtb',1,[])],rows:[{frame:1,position:3,xtb:point(0,-10,null),pbe0:null}]}
  const html=energyTable(rows,checkEnergies(src,rows,x,v))
  assert.match(html,/未选择/)
  assert.match(html,/仅此一帧/)
  assert.doesNotMatch(html,/<meter/)
  v.rows[0].xtb.relative_kj_mol=0
  assert.throws(()=>checkEnergies(src,rows,x,v))
  v.rows[0].xtb.relative_kj_mol=null
  v.methods[0].zero_frames=[1]
  assert.throws(()=>checkEnergies(src,rows,x,v))
})
