import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { checkSdfGroup, createdFromSdf, groupControls, groupIssue, sdfProjectFields } from '../assets/sdf-group.js'
import { markedSdf, matchingSdfBatch, projectSdf, sdfBanner, sdfOrder, sdfPositions } from '../assets/sdf-origin.js'
import { frameRows } from '../assets/geometry-series.js'
import { readingTable } from '../assets/trajectory-batch.js'
import { currentRelease } from '../assets/releases.js'

const sha=value=>createHash('sha256').update(value).digest('hex')
const water='3\nMolWeave XYZ (Angstrom)\nH +9.5720e-1 0 0\nO -0.00 0 0\nH -0.239 0.0 0.92710000\n'
const xyz=[water,water.replace('0.92710000','-0.92710000')]
const ids=[3,2]
const graph={
  atoms:['H','O','H'].map(element=>({element,formal_charge:0,parity:0,valence:0})),
  bonds:[{a:1,b:2,order:1,wedge:0},{a:2,b:3,order:1,wedge:0}],chiral_flag:0,stereo_format:''
}
const hashes=xyz.map(sha)
const header={kind:'sdf',file_sha256:sha('test'),file_bytes:927,record_count:3,rdkit_version:'2026.03.3'}
const common={atom_count:3,bond_count:2,fragment_count:1,formula:'H2O',formal_charge:0}
const info=ids.map((position,i)=>({frame:i+1,position,version:i?'V3000':'V2000',
  record_sha256:sha('row '+position),xyz_sha256:hashes[i]}))
const view={...header,records:[{valid:false,position:1},...info.map(({frame,...item})=>({
  ...item,valid:true,hydrogen_count:2,...common})).reverse()]}
const receipt={...header,...common,method:'molweave-sdf-group-v1',software:'MolWeave',version:currentRelease,
  source:'https://github.com/JuuWaii/molweave',units:'angstrom',frame_count:2,frames:info,
  graph,graph_sha256:sha(JSON.stringify(graph)),xyz_sha256:sha(xyz.join('')),warnings:['请核对。']}
const data={group_id:'_'.repeat(32),expires_in:600,receipt,frames:ids.map((position,i)=>({position,frame:i+1,xyz:xyz[i]}))}
const fields={name:'测试',direction:'气相单点',charge:0,multiplicity:1}
const project={id:'test',name:fields.name,direction:fields.direction,plans:[],results:[],
  systems:[{id:'s1',role:'primary',format:'xyz',text:xyz[0],charge:0,multiplicity:1}],
  sdf_group:{...receipt,group_sha256:sha('bound')}}
const p={...project,selected_plan_id:'xtb-gfn2'}
const result={engine:'trajectory',source:'trajectory',system_id:'s1',status:'success',plan_id:p.selected_plan_id,
  frame_count:2,sdf_group_sha256:project.sdf_group.group_sha256,sdf_positions:ids,trajectory_sha256:receipt.xyz_sha256}

test('SDF controls are optional and keep original positions, including gaps and reversed order',()=>{
  for(const v of [{...view,kind:'mol'},{...view,records:view.records.slice(0,2)}]) {
    assert.equal(groupControls({view:v}),'')
  }
  assert.match(groupControls({view}),/选多构型/)
  const none=groupControls({view,order:[]})
  assert.match(none,/已选 0 帧/)
  assert.match(none,/data-act="sdfCheck"[^>]*disabled/)
  assert.match(groupControls({view,order:ids,orderIndex:1}),/原条号\s*3 → 2/)
  assert.match(sdfOrder(Array.from({length:100},(_,i)=>100-i)),/帧 100 · 原条 1</)
  assert.equal(sdfBanner({},2,true), '')
  assert.doesNotMatch(sdfBanner(p,1,true),/data-act="sdfTrajectory"/)
  assert.match(sdfBanner(p,2,true),/data-act="sdfTrajectory"/)
  assert.doesNotMatch(sdfBanner(p,2,false),/data-act="sdfTrajectory"/)
})

test('original byte order, indexed graph, numbered frames and coordinate precision all agree before download',async()=>{
  const check=await checkSdfGroup(data,view,ids)
  assert.equal(check.text,xyz.join(''))
  assert.deepEqual(check.geometries[0].bonds,[[1,2,1],[2,3,1]])
  assert.ok(createdFromSdf(project,check,fields))
  const mutated=structuredClone(project)
  mutated.sdf_group.graph.bonds[0].order=2
  assert.ok(!createdFromSdf(mutated,check,fields))
  assert.ok(!createdFromSdf(p,check,fields))
  assert.ok(!createdFromSdf(project,check,{...fields,charge:1}))
  assert.ok(!createdFromSdf({...project,systems:[{...project.systems[0],text:xyz[1]}]},check,fields))
  const equal=structuredClone(data),rows=structuredClone(view)
  equal.frames[1].xyz=xyz[0]
  equal.receipt.frames[1].xyz_sha256=rows.records[1].xyz_sha256=hashes[0]
  equal.receipt.xyz_sha256=sha(xyz[0].repeat(2))
  assert.ok(await checkSdfGroup(equal,rows,ids))
})

test('reject stale responses, wrong source, altered atoms/order, unknown fields and mismatched frame hashes',async()=>{
  for(const order of [[],[3],[2,3],[1,3],[3,3],[3,'2'],[3,0],[4,2],[false,2]]) {
    assert.equal(await checkSdfGroup(data,view,order),undefined)
  }
  for(const mutate of [
    d=>d.group_id='x',d=>d.expires_in++,d=>d.frames.reverse(),d=>d.frames[0].frame++,
    d=>d.frames[0].xyz=d.frames[0].xyz.replace('+9.5720e-1','0.9572'),d=>d.frames[1].position=3,
    d=>d.receipt.file_sha256=sha('other'),d=>d.receipt.record_count++,d=>d.receipt.rdkit_version+='a',
    d=>d.receipt.units='bohr',d=>d.receipt.version='0.42.0',d=>d.receipt.source='file:///fake',
    d=>d.receipt.graph_sha256=sha('changed'),d=>d.receipt.xyz_sha256=sha([...xyz].reverse().join('')),
    d=>d.receipt.frames[0].record_sha256=sha('other'),d=>d.receipt.frames[0].position=1,
    d=>d.receipt.frames[0].preview_id='fake',d=>d.receipt.title='private',
    d=>d.receipt.warnings=['<iframe>'],d=>d.receipt.formal_charge=-1,d=>d.receipt.frames[1].version='V2000',
    (d,v)=>v.records[1].hydrogen_count=1,(d,v)=>v.records[1].valid=false,(d,v)=>v.kind='mol'
  ]) {
    const copy=structuredClone(data),rows=structuredClone(view)
    mutate(copy,rows)
    assert.equal(await checkSdfGroup(copy,rows,ids),undefined,String(mutate))
  }
  for(const mutate of [
    g=>g.atoms.splice(0,2,g.atoms[1],g.atoms[0]),g=>g.atoms[1].parity=3,
    g=>g.atoms[1].valence=25,g=>g.bonds[0].a=0,g=>g.bonds[1]=g.bonds[0],
    g=>g.bonds[1].order=0,g=>g.bonds[0].wedge=3,g=>g.atoms[0].notes='unsafe'
  ]) {
    const copy=structuredClone(data)
    mutate(copy.receipt.graph)
    copy.receipt.graph_sha256=sha(JSON.stringify(copy.receipt.graph))
    assert.equal(await checkSdfGroup(copy,view,ids),undefined,String(mutate))
  }
})

test('user must specify name, direction and both electronic-state fields; no default from the record',()=>{
  const form={name:'  测试 ',direction:' 气相单点 ',charge:'0',multiplicity:'1'}
  assert.deepEqual(sdfProjectFields(form),fields)
  for(const override of [{name:' '},{direction:''},{charge:''},{charge:'1e2'},{charge:'0.0'},
    {charge:'-1000'},{multiplicity:''},{multiplicity:'0'},{multiplicity:'1000'}]) {
    assert.equal(sdfProjectFields({...form,...override}),undefined)
  }
  assert.equal(sdfProjectFields({...form,charge:'-1'}).charge,-1)
})

test('only a failed selected record is identified, without reflecting arbitrary service details',()=>{
  const error={httpStatus:422,message:'原第 2 条：原子 1–2 的键级或键型与首帧（原第 3 条）不同，未组帧。'}
  assert.equal(groupIssue(error,ids).n,2)
  assert.match(groupIssue(error,ids).text,/原第 2 条.*1–2.*原第 3 条/)
  assert.equal(groupIssue(error,[1,3]).n,undefined)
  assert.equal(groupIssue({...error,httpStatus:409},ids).n,undefined)
  assert.doesNotMatch(groupIssue({...error,message:'原第 2 条：<img>unsafe'},ids).text,/unsafe|<img>/)
})

test('only marked trajectory runs and the verified ordered xTB subset show SDF positions',()=>{
  assert.equal(projectSdf(p),p.sdf_group)
  assert.equal(projectSdf({...p,systems:[...p.systems,...p.systems]}),undefined)
  assert.deepEqual(sdfPositions(p,result),ids)
  const legacy={...result,sdf_positions:undefined,sdf_group_sha256:undefined}
  assert.ok(!markedSdf(legacy))
  const batch={sdf_group_sha256:result.sdf_group_sha256,sdf_positions:[2,3],indices:[2,1]}
  assert.ok(matchingSdfBatch(p,result,batch))
  assert.ok(!matchingSdfBatch(p,legacy,batch))
  assert.ok(matchingSdfBatch(p,legacy,{}))
  for(const patch of [{sdf_positions:[3,2]},{sdf_positions:[]},{sdf_group_sha256:sha('other')},
    {indices:[1,1],sdf_positions:[3,3]},{indices:[1,2]},{indices:[1,3]}]) {
    assert.ok(!matchingSdfBatch(p,result,{...batch,...patch}))
  }
  for(const patch of [{sdf_positions:[2,3]},{status:'failed'},{system_id:'s2'},{sdf_group_sha256:sha('other')},
    {frame_count:3},{plan_id:'other'},{trajectory_sha256:sha('other')}]) {
    assert.equal(sdfPositions(p,{...result,...patch}),undefined)
  }
  const measure={series:[1,2],unit:'Å',label:'H1–O2'}
  assert.match(frameRows(measure,1,String,[2],ids),/选择原帧 1，SDF 原条 3/)
  assert.match(readingTable({...batch,selected_measurements:[measure]},String),/批内 \/ 原帧 \/ SDF 条.*1 \/ 2 \/ 2/s)
})
