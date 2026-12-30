import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {assemblyDraft,assemblyInput,draftIssue,readAssemblyFile,verifyAssembly,verifyMonomer,waterExample} from '../assets/assembly.js'
import {blankSystem,payload,importedXYZ,duplicateSystem} from '../assets/model.js'

const hash=s=>createHash('sha256').update(s).digest('hex')
const text={...waterExample}
const settings={a:true,b:true,anchor_a:1,anchor_b:1,distance:2.9,direction:'+x',from_a:null,align_b:null,twist:0}
const request=assemblyInput(text,settings)
function inspect(xyz) {
  const atoms=xyz.trim().split('\n').slice(2).map((row,i)=>{
    const [element,x,y,z]=row.split(' ')
    return {element,x:+x,y:+y,z:+z,index:i+1}
  })
  return {sha256:hash(xyz),formula:'H2O',atom_count:3,electrons:10,atoms}
}
const inspected={a:inspect(text.a),b:inspect(text.b)}
function sample() {
  const xyz='6\nmodel\nO 0 0 0\nH 0.9572 0 0\nH -0.239 0.927 0\nO 2.9 0 0\nH 3.486 0.757 0\nH 3.486 -0.757 0\n'
  const {a,b,...parameters}=request
  return {...structuredClone(inspected),parameters,xyz,xyz_sha256:hash(xyz),fragments:[[1,2,3],[4,5,6]],
    preview_id:'a'.repeat(32),expires_in:600,water_pair:true,warnings:[],axis:[1,0,0],
    anchor:{a:1,b:1,global_a:1,global_b:4,distance:2.9},nearest:{a:2,b:1,global_a:2,global_b:4,distance:1.9428},
    transform:{rotation:[[1,0,0],[0,1,0],[0,0,1]],pivot:[0,0,0],target:[2.9,0,0],determinant:1,max_internal_error:0}}
}

test('MW_WEB_ASSEMBLY: draft choices keep explicit conflicts out, raw file bytes retain BOM and CRLF',async()=>{
  const s={...blankSystem(),format:'xyz',text:text.a}
  assert.equal(draftIssue(s),'')
  assert.equal(draftIssue({...s,charge:'0',multiplicity:'1'}),'')
  for(const part of [{charge:'1'},{charge:'-1'},{multiplicity:'2'},{format:'mol'},{text:'   '},{role:'bulk'},
    {fragments:'1,2 | 3'},{text:'水'.repeat(12000)}]) assert.ok(draftIssue({...s,...part}))
  for(const record of [{fragment_count:1,formal_charge:-1},{fragment_count:2,formal_charge:0}]) {
    const source=importedXYZ('test',text.a,record)
    assert.equal(source.charge,'')
    assert.equal(source.multiplicity,'')
    assert.ok(draftIssue(source))
    assert.ok(draftIssue(duplicateSystem(source)))
    assert.doesNotMatch(JSON.stringify(source),/fragment_count|formal_charge/)
  }
  assert.equal(draftIssue(importedXYZ('test',text.a,{fragment_count:1,formal_charge:0})),'')
  const file=(bytes,name='private.xyz')=>({size:bytes.length,name,arrayBuffer:async()=>bytes})
  const raw='\uFEFF'+text.a.replaceAll('\n','\r\n')
  assert.equal(await readAssemblyFile(file(Buffer.from(raw),'x.XYZ')),raw)
  await verifyMonomer(inspect(text.a),text.a)
  await assert.rejects(verifyMonomer(inspect(text.a),raw))
  for(const bad of [file([0xff]),file(Buffer.alloc(32769)),file(Buffer.from(text.a),'x.txt'),
    {...file(Buffer.from(raw)),size:10}]) await assert.rejects(readAssemblyFile(bad),/32 KiB|UTF-8|变化/)
})

test('MW_WEB_ASSEMBLY: confirmations are independent; numerical axes and local modifiers are specific',()=>{
  for(const key of ['a','b']) assert.deepEqual(request[key],{confirmed:true,charge:0,multiplicity:1,xyz:text[key]})
  for(const extra of [{a:false},{b:1},{distance:'1'},{distance:NaN},{distance:0},{distance:20.1},{twist:-181},
    {twist:Infinity},{anchor_a:0},{anchor_b:1.1},{anchor_a:65},{align_b:1},{align_b:-1},{from_a:2},
    {direction:'X'},{direction:'atom'},{direction:'atom',from_a:1}])
    assert.throws(()=>assemblyInput(text,{...settings,...extra}))
  for(const direction of ['+x','-x','+y','-y','+z','-z','atom']) {
    const p=assemblyInput(text,{...settings,direction,from_a:direction==='atom'?3:null,align_b:2,twist:-180,distance:20})
    assert.equal(p.direction,direction)
    assert.equal(p.twist,-180)
    assert.equal(p.align_b,2)
  }
})

test('MW_WEB_ASSEMBLY: rendered XYZ is bound to raw sources, rigid placement, contacts and numbering',async()=>{
  const geometry=await verifyAssembly(sample(),request,inspected)
  assert.equal(geometry.atoms.length,6)
  assert.ok(geometry.bonds.every(([i,j])=>i>3||j<=3))
  assert.equal(geometry.atoms[3].x,2.9)
  for(const alter of [v=>v.a.atoms.reverse(),v=>v.b.atoms[1].x+=0.1,v=>v.a.sha256=v.b.sha256,
    v=>v.parameters.twist=2,v=>v.preview_id='old',v=>v.fragments[1].reverse(),v=>v.nearest.a=3,
    v=>v.nearest.global_b=1,v=>v.nearest.distance='1.9428',v=>v.nearest=v.anchor,v=>v.anchor.global_b=5,
    v=>v.axis[1]=NaN,v=>v.transform.target[1]=1,v=>v.transform.rotation[2][2]=-1,v=>v.xyz_sha256='0'.repeat(64),
    v=>{v.xyz=v.xyz.replace('-0.757','-0.75701');v.xyz_sha256=hash(v.xyz)}]) {
    const v=sample()
    alter(v)
    await assert.rejects(verifyAssembly(v,request,inspected),/不符/,alter.toString())
  }
})

test('MW_WEB_ASSEMBLY: applying an exact receipt yields one new gas phase draft; planning remains separate',()=>{
  const v=sample()
  const receipt={xyz:v.xyz,xyz_sha256:v.xyz_sha256,fragments:v.fragments,role:'complex',format:'xyz',charge:0,
    multiplicity:1,water_pair:true}
  for(const goal of ['water','scan']) {
    const data=payload(assemblyDraft(v,goal,receipt))
    assert.equal(data.solvent,'')
    assert.match(data.direction,goal==='water'?/氢键/:/GFN2-xTB/)
    assert.deepEqual(data.systems,[{name:'水二聚体',format:'xyz',text:v.xyz,role:'complex',
      fragments:v.fragments,charge:0,multiplicity:1}])
    assert.doesNotMatch(JSON.stringify(data),/Water A|preview_id|sha256|confirmed/)
  }
  for(const wrong of [{xyz:v.xyz+' '},{xyz_sha256:'a'.repeat(64)},{water_pair:false},{charge:1},
    {multiplicity:2},{role:'primary'},{fragments:[[1,2],[3,4,5,6]]}])
    assert.throws(()=>assemblyDraft(v,'scan',{...receipt,...wrong}))
  assert.equal(assemblyDraft(v,'manual').direction,'')
  assert.throws(()=>assemblyDraft({...v,water_pair:false},'water'))
  assert.throws(()=>assemblyDraft(v,'toString'))
})
