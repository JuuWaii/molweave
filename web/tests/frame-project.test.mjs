import assert from 'node:assert/strict'
import test from 'node:test'
import { createHash } from 'node:crypto'
import { checkFrame, frameFields, frameOrigin, frameOriginPanel, frameQuery, frameSource,
  validFrameProject } from '../assets/frame-project.js'

const sha=value=>createHash('sha256').update(value).digest('hex')
const pid='a'.repeat(32),cid='b'.repeat(32),rid='13'.repeat(6)
const xyz='3\nMolWeave XYZ (Angstrom)\nO 0 -0.00 0\nH +9.5720D-1 0.0000 0\nH -0.239 0 0.9271\n'
const atoms=['O','H','H'].map(element=>({element}))
const raw=sha('test trajectory')
function file(path,hash,id=pid,scope='structure') {
  return {path,kind:path.split('.').at(-1),sha256:hash,size:438,id:hash.slice(0,32),scope,
    system_id:'s1',url:`/api/projects/${id}/files/${hash.slice(0,32)}`}
}
const artifact={...file(`results/${rid}/trajectory/trajectory.xyz`,raw,pid,'result'),run_id:rid}
const system={id:'s1',name:'水',format:'xyz',charge:null,multiplicity:1,role:'primary',fragments:[]}
const result={system_id:'s1',engine:'trajectory',source:'trajectory',status:'success',run_id:rid,
  plan_id:'xtb-gfn2',values:[{label:'帧数',value:3},{label:'每帧原子数',value:3}]}
const p={id:pid,updated_at:'2026-12-01',version:'0.10.0',selected_plan_id:result.plan_id,
  plans:[{id:result.plan_id}],systems:[system],structures:[{...system,atoms}],files:[artifact],results:[result]}
const request={source:'trajectory',source_run_id:rid,frame:2,system_id:'s1',plan_id:result.plan_id,updated_at:p.updated_at}
const origin={schema:'molweave.original-frame.v1',source:'trajectory',source_run_id:rid,source_project_id:pid,
  source_version:p.version,plan_id:result.plan_id,system_id:'s1',system_count:1,role:'primary',frame:2,
  frame_count:3,atom_count:3,source_sha256:raw,xyz_sha256:sha(xyz),units:'angstrom',
  charge:null,multiplicity:1,fragments:[],sdf:null,warnings:[]}
const preview={preview_id:'_'.repeat(32),expires_in:600,origin,xyz}
const src=frameSource(p,0)
const std=xyz.replace('D-','E-')
const graph={atoms,bonds:[{a:1,b:2,order:1},{a:1,b:3,order:1}]}
const group={kind:'sdf',method:'molweave-sdf-group-v1',software:'MolWeave',version:'0.43.0',
  source:'https://github.com/JuuWaii/molweave',units:'angstrom',file_bytes:824,rdkit_version:'2026.03.3',
  atom_count:3,bond_count:2,formula:'H2O',fragment_count:1,formal_charge:0,graph,graph_sha256:sha('graph'),
  file_sha256:sha('file'),xyz_sha256:raw,group_sha256:sha('group'),record_count:4,frame_count:3,warnings:[],
  frames:[4,1,2].map((position,i)=>({frame:i+1,position,version:'V3000',record_sha256:sha('rec'+i),xyz_sha256:sha(std)}))}
const sdf={position:1,version:'V3000',group_frame:2,record_count:4,graph,formal_charge:0,
  graph_sha256:group.graph_sha256,file_sha256:group.file_sha256,record_sha256:group.frames[1].record_sha256,
  group_sha256:group.group_sha256}
const grouped={...p,version:'0.43.0',systems:[{...system,charge:0}],structures:[{...system,charge:0,atoms}],sdf_group:group,
  results:[{...result,sdf_group_sha256:sdf.group_sha256,sdf_positions:[4,1,2]}],
  files:[artifact,file('structures/sdf/frames.xyz',raw)]}

test('legacy raw trajectory without measurements selects by one-based original frame, never by batch',async()=>{
  assert.deepEqual(frameQuery(src,2),request)
  for(const id of [undefined,null,'2',true,0,-1,1.1,NaN,4]) assert.equal(frameQuery(src,id),undefined)
  for(const bad of [{results:[result,result]},{files:[]},{files:[artifact,artifact]},
    {results:[{...result,status:'failed'}]},{selected_plan_id:'different'}]) {
    assert.equal(frameSource({...p,...bad},0),undefined)
  }
  const v=await checkFrame(src,request,preview)
  assert.equal(v.geometry.atoms[1].x,0.9572)
  assert.equal(v.data.xyz,xyz)
  assert.equal(v.geometry.atoms.length,3)
})

test('published 0.43.0 SDF group works before plan selection, and mapped trajectory retains separate indices',async()=>{
  for(const direct of [true,false]) {
    const parent=direct?{...grouped,selected_plan_id:null,results:[]}:grouped
    const source=frameSource(parent,direct?null:0),q=frameQuery(source,2)
    assert.deepEqual(q,direct?{source:'sdf',system_id:'s1',plan_id:null,frame:2,
      group_sha256:sdf.group_sha256,updated_at:p.updated_at}:request)
    const reply={...preview,xyz:std,origin:{...origin,source:q.source,source_run_id:q.source_run_id??null,
      source_version:grouped.version,charge:0,plan_id:q.plan_id,sdf,xyz_sha256:sha(std)}}
    assert.deepEqual((await checkFrame(source,q,reply)).geometry.bonds,[[1,2,1],[1,3,1]])
    for(const patch of [{position:2},{group_frame:1},{record_sha256:sha('changed')},{graph:{atoms,bonds:[]}},
      {group_sha256:sha('other')},{version:'V2000'}]) {
      assert.ok(!await checkFrame(source,q,{...reply,origin:{...reply.origin,sdf:{...sdf,...patch}}}))
    }
    assert.ok(!await checkFrame(source,q,{...reply,origin:{...reply.origin,sdf:null}}))
  }
  const unmarked=frameSource({...grouped,results:[result]},0)
  assert.equal(unmarked.group,null)
})

test('wrong project, source, charge, tickets, mismatched element order and leaked comments are rejected',async()=>{
  for(const patch of [{frame_count:4},{atom_count:4},{frame:1},{source_run_id:'2'.repeat(12)},
    {source_project_id:cid},{source_version:'0.43.0'},{plan_id:'different'},{system_id:'s2'},{system_count:2},
    {source_sha256:sha('another')},{units:'bohr'},{role:'bulk'},{charge:0},{multiplicity:2},{sdf},
    {warnings:['<script>']},{fragments:[[1],[2,3]]},{fragments:[[1],[1]]}]) {
    assert.ok(!await checkFrame(src,request,{...preview,origin:{...origin,...patch}}))
  }
  for(const patch of [{preview_id:'wrong'},{expires_in:42},{xyz:xyz.trimEnd()}]) {
    assert.ok(!await checkFrame(src,request,{...preview,...patch}))
  }
  for(const text of [xyz.replace('Angstrom','private'),xyz.replace('H +','N +'),xyz.replace('0.0000','NaN')]) {
    assert.ok(!await checkFrame(src,request,{...preview,xyz:text,origin:{...origin,xyz_sha256:sha(text)}}))
  }
  assert.ok(!await checkFrame(src,{...request,updated_at:'changed'},preview))
})

test('unknown charge requires deliberate entry, known spin cannot be changed, snapshot survives independently',async()=>{
  const v=await checkFrame(src,request,preview)
  const form={name:'水',direction:'气相单点能',charge:'0',multiplicity:'1'}
  for(const patch of [{name:' '},{direction:''},{charge:''},{charge:'0.1'},{multiplicity:'3'}])
    assert.ok(!frameFields(v,{...form,...patch}))
  const fields=frameFields(v,form)
  assert.equal(fields.charge,0)
  const child={id:cid,name:fields.name,direction:fields.direction,selected_plan_id:null,plans:p.plans,
    results:[],search_history:[],literature:[],curated:[],selected_bibliography_ids:[],selected_literature_ids:[],
    systems:[{...system,text:xyz,charge:0}],structures:[{...system,atoms,charge:0,original:xyz}],
    files:[file('structures/frame/selected.xyz',sha(xyz),cid),file('structures/frame/origin.json',sha('origin'),cid)],
    frame_origin:{...origin,origin_sha256:sha('binding'),selected_charge:0,selected_multiplicity:1}}
  assert.ok(validFrameProject(child,v,fields))
  assert.equal(frameOriginPanel(p),'')
  const reopened={...child,selected_plan_id:'test',results:[result]}
  assert.ok(frameOrigin(reopened))
  assert.match(frameOriginPanel(reopened,f=>f.path),/轨迹帧 2 \/ 3.*建项时保存.*建项时填写.*selected\.xyz/s)
  for(const patch of [{id:pid},{files:[]},{results:[result]},{literature:[{}]},{selected_plan_id:'xtb-gfn2'},
    {sdf_group:group},{frame_origin:{...child.frame_origin,selected_charge:1}}])
    assert.ok(!validFrameProject({...child,...patch},v,fields))
})

test('large XYZ remains complete without drawing, frame and atom caps are independent',async()=>{
  const n=20000,count=12
  const positions=Array.from({length:n},(_,i)=>'H '+(2*i)+' 0 0\n').join('')
  const body=n+'\nMolWeave XYZ (Angstrom)\n'+positions
  const big={...p,structures:[{...p.structures[0],atoms:Array.from({length:n},()=>({element:'H'}))}],
    results:[{...result,values:[{label:'帧数',value:count},{label:'每帧原子数',value:n}]}]}
  const source=frameSource(big,0),q=frameQuery(source,count)
  const data={...preview,xyz:body,origin:{...origin,atom_count:n,frame_count:count,frame:count,xyz_sha256:sha(body)}}
  const read=await checkFrame(source,q,data)
  assert.equal(read.geometry,null)
  assert.equal(read.data.xyz.length,body.length)
  big.results[0].values[0].value++
  assert.equal(frameSource(big,0),undefined)
  const last={...p,results:[{...result,values:[{label:'帧数',value:2000},{label:'每帧原子数',value:3}]}]}
  assert.equal(frameQuery(frameSource(last,0),2000).frame,2000)
  assert.equal(frameQuery(frameSource(last,0),2001),undefined)
})

test('source version, complete fragments, roles and exponent range are rechecked',async()=>{
  for(const [version,valid] of [['0.8.1',true],['0.10.0',true],['0.43.0',true],['0.44.0',true],['0.45.0',true],['0.46.0',true],['0.47.0',true],['0.48.0',true],['0.49.0',true],['0.50.0',true],['0.51.0',true],['0.52.0',true],['0.53.0',true],['0.54.0',true],['0.55.0',true],['0.56.0',true],['0.57.0',true],['0.58.0',true],['0.59.0',true],['0.60.0',true],['0.61.0',true],['0.62.0',true],['0.63.0',true],['0.64.0',true],['0.65.0',true],['0.65.1',false],['0.66.0',true],['0.66.1',false],['0.67.0',true],['0.67.1',false],['0.68.0',true],['0.68.1',false],['0.69.0',true],['0.69.1',false],['0.70.0',true],['0.70.1',false],['0.71.0',true],['0.71.1',false],['0.72.0',true],['0.72.1',false],['0.73.0',true],['0.73.1',false],['0.74.0',true],['0.74.1',false],['0.75.0',true],['0.75.1',false],['0.76.0',true],['0.76.1',false],['0.77.0',true],['0.77.1',false],['0.78.0',true],['0.78.1',false],['0.79.0',true],['0.79.1',false],['0.80.0',true],['0.80.1',false],['0.81.0',true],['0.81.1',false],['0.82.0',true],['0.82.1',false],['0.83.0',true],['0.83.1',false],['0.84.0',true],['0.84.1',false],['0.85.0',true],['0.85.1',false],['0.86.0',true],['0.86.1',false],['0.87.0',true],['0.87.1',false],['0.88.0',true],['0.88.1',false],['0.89.0',true],['0.89.1',false],['0.90.0',true],['0.90.1',false],['0.91.0',true],['0.91.1',false],['0.92.0',true],['0.92.1',false],['0.93.0',true],['0.93.1',false],['0.94.0',true],['0.94.1',false],['0.95.0',true],['0.95.1',false],['0.96.0',true],['0.96.1',false],['0.97.0',true],['0.97.1',false],['0.98.0',true],['0.98.1',false],['0.99.0',true],['0.99.1',false],['0.100.0',true],['0.100.1',false],['0.101.0',true],['0.101.1',false],['0.102.0',true],['0.102.1',false],['0.103.0',true],['0.103.1',false],['0.104.0',true],['0.104.1',false],['0.105.0',true],['0.105.1',false],['0.106.0',true],['0.106.1',false],['0.107.0',true],['0.107.1',false],['0.108.0',true],['0.108.1',false],['0.109.0',true],['0.109.1',false],['0.110.0',true],['0.110.1',false],['0.111.0',true],['0.111.1',false],['0.112.0',true],['0.112.1',false],['0.113.0',true],['0.113.1',false],['0.114.0',true],['0.114.1',false],['0.115.0',true],['0.115.1',false],['0.116.0',true],['0.116.1',false],['0.117.0',true],['0.117.1',false],['0.118.0',true],['0.118.1',false],['0.119.0',true],['0.119.1',false],['0.120.0',true],['0.120.1',false],['0.121.0',true],['0.121.1',false],['0.122.0',true],['0.122.1',false],['0.123.0',true],['0.123.1',false],['0.124.0',true],['0.124.1',false],['0.125.0',true],['0.125.1',false],['0.126.0',true],['0.126.1',false],['0.127.0',true],['0.127.1',false],['0.128.0',true],['0.128.1',false],['0.129.0',true],['0.129.1',false],['0.130.0',true],['0.130.1',false],['0.131.0',false],['0.1.2',false]]) {
    const source=frameSource({...p,version},0)
    assert.equal(Boolean(await checkFrame(source,request,{...preview,origin:{...origin,source_version:version}})),valid)
  }
  for(const token of ['1D-500','1.01e+6','1'.repeat(49)]) {
    const body=xyz.replace('+9.5720D-1',token)
    assert.ok(!await checkFrame(src,request,{...preview,xyz:body,origin:{...origin,xyz_sha256:sha(body)}}))
  }
  for(const fields of [{role:'complex'},{fragments:[[1],[3]]}]) {
    const source=frameSource({...p,systems:[{...system,fragments:fields.fragments||[]}]},0)
    assert.ok(!await checkFrame(source,request,{...preview,origin:{...origin,...fields}}))
  }
})
