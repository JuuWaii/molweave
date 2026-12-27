import test from 'node:test'
import assert from 'node:assert/strict'
import { currentRelease } from '../assets/releases.js'
import { createHash } from 'node:crypto'
import { draftFrom, inputView } from '../assets/model.js'
import { molfileError, molfileKind, readMolfile, molfileTarget,
  validMolfilePreview, checkMolfileSelection } from '../assets/molfile.js'

const sha=b=>createHash('sha256').update(b).digest('hex')
const file=(name,...parts)=>new File(parts,name)
const xyz='3\nMolWeave XYZ (Angstrom)\nH +9.5720e-1 0 0\nO -0.00 0 0\nH -0.239 0.0 0.92710000\n'
const good={position:2,valid:true,record_sha256:sha('a\n'),version:'V3000',atom_count:3,bond_count:2,
  fragment_count:1,hydrogen_count:2,formula:'H2O',formal_charge:0,xyz_sha256:sha(xyz),warnings:['核对单位。']}
const bad={position:1,valid:false,record_sha256:sha('bad\r\n'),error:'结构表截断。'}
const source=await readMolfile(file('example.sdf','bad\r\n$$$$\r\na\n$$$$\n'),'sdf')
const header={kind:'sdf',file_sha256:source.file_sha256,file_bytes:source.file_bytes,
  record_count:2,method:'molweave-ctab-xyz-v1',rdkit_version:'2026.03.3'}
const view={...header,records:[bad,good],preview_id:'_'.repeat(32),valid_count:1,expires_in:600}
const selection={xyz,receipt:{...header,record:good,software:'MolWeave',version:currentRelease,
  source:'https://github.com/JuuWaii/molweave',units:'angstrom'}}

test('MOL and SDF use an explicit monosystem picker and never become a stored project format',()=>{
  assert.equal(molfileKind({name:'sample.sDf'}),'sdf')
  assert.equal(molfileKind({name:'POSCAR.MOL'}),'mol')
  for(const name of ['sdf','a.mol2','b.sdf.txt','.mol.log','sample.mol ']) {
    assert.equal(molfileKind({name}),undefined)
    assert.match(molfileError({name,size:1},'mol'),/请选择/)
  }
  for(const size of [0,1.2,-1,4*1024*1024+1]) assert.match(molfileError({name:'a.mol',size},'mol'),/4 MiB/)
  assert.equal(molfileError({name:'a.mol',size:4*1024*1024},'mol'),'')
  assert.match(molfileError(file('a.sdf','x'),'mol'),/不一致/)
  const html=inputView({draft:draftFrom(),active:0})
  assert.match(html,/data-act="molfileOpen"/)
  assert.doesNotMatch(html,/<option value="(?:mol|sdf)"/)
})

test('source digest and SDF record boundaries preserve opaque bytes, CRLF, blanks, duplicates and truncation',async()=>{
  const record=Buffer.concat([Buffer.from('title\r\n'),Buffer.alloc(25001,250),Buffer.from('\r\nnot $$$$\n$$$$ \n')])
  const raw=Buffer.concat([record,Buffer.from('$$$$\r\n$$$$\n'),record,Buffer.from('$$$$')])
  const data=await readMolfile(file('local-only.sdf',raw),'sdf')
  assert.equal(data.file_sha256,sha(raw))
  assert.equal(data.data_base64,raw.toString('base64'))
  assert.deepEqual(data.records,[sha(record),sha(''),sha(record)])
  assert.ok(!JSON.stringify(data).includes('local-only'))
  for(const [suffix,extra] of [[' \r\n\t',[]],['truncated\n',[sha('truncated\n')]]]) {
    const s=await readMolfile(file('two.sdf','A\n$$$$\n'+suffix),'sdf')
    assert.deepEqual(s.records,[sha('A\n'),...extra])
  }
  const mol=await readMolfile(file('one.MOL',record),'mol')
  assert.deepEqual(mol.records,[sha(record)])
  await assert.rejects(readMolfile(file('x.sdf','x'),'mol'))
  await assert.rejects(readMolfile({size:5,name:'x.mol',arrayBuffer:()=>new Uint8Array(3)},'mol'))
})

test('whole preview binds count, order including failed rows, byte hashes and field shape',()=>{
  assert.ok(validMolfilePreview(view,source))
  for(const mutate of [
    v=>v.valid_count=2,v=>v.kind='mol',v=>v.records.reverse(),v=>v.records[1].position=1,
    v=>v.records[0].record_sha256=good.record_sha256,v=>v.records[0].title='unsafe',v=>v.records[0].error='<img>',
    v=>v.records[1].fragment_count=4,v=>v.records[1].formula='H2O.txt',v=>v.records[1].atom_count=513,
    v=>v.records[1].formal_charge=NaN,v=>v.records[1].version='V4000',v=>v.records[1].warnings=['<input>'],
    v=>v.records[1].valid=1,v=>v.records[1].bond_count=1025,v=>v.record_count=101,
    v=>v.file_sha256=sha('x'),v=>v.file_bytes++,v=>v.expires_in++,v=>v.preview_id=null,
    v=>v.method+='v2',v=>v.rdkit_version='file://fake',v=>v.records.shift()
  ]) {
    const next=structuredClone(view)
    mutate(next)
    assert.ok(!validMolfilePreview(next,source),String(mutate))
  }
  assert.ok(validMolfilePreview({...view,valid_count:0,records:[bad,{...bad,position:2,record_sha256:good.record_sha256}]},source))
})

test('chosen XYZ and coordinate-free receipt both have to match the one inspected file and original position',async()=>{
  const geometry=await checkMolfileSelection(selection,view,2)
  assert.deepEqual(geometry.atoms.map(a=>a.element),['H','O','H'])
  for(const position of [0,1,3,true,'2',NaN]) assert.ok(!await checkMolfileSelection(selection,view,position))
  for(const mutate of [
    d=>d.xyz=d.xyz.trimEnd(),d=>d.xyz=d.xyz.replace('-0.00','0'),d=>d.receipt.record.position=1,
    d=>d.receipt.record.record_sha256=bad.record_sha256,d=>d.receipt.record.xyz_sha256=bad.record_sha256,
    d=>d.receipt.record.warnings=[],d=>d.receipt.record.formal_charge=1,d=>d.receipt.record.title='unsafe',
    d=>d.receipt.file_sha256=sha('a'),d=>d.receipt.version='0.40.0',d=>d.receipt.units='bohr',
    d=>d.receipt.source='https://example.invalid',d=>d.receipt.preview_id=view.preview_id,d=>d.receipt.xyz=xyz,
    d=>d.receipt.rdkit_version='x',d=>d.receipt.record.valid=false,d=>d.url='fake'
  ]) {
    const next=structuredClone(selection)
    mutate(next)
    assert.ok(!await checkMolfileSelection(next,view,2),String(mutate))
  }
  for(const text of [xyz.replace('Angstrom','local title'),xyz.replace('0.92710000','NaN'),xyz.replace('H +','O +')]) {
    const row={...good,xyz_sha256:sha(text)}
    assert.ok(!await checkMolfileSelection({xyz:text,receipt:{...selection.receipt,record:row}},{...view,records:[bad,row]},2))
  }
})

test('only the sole blank structure slot can be reused',()=>{
  const d=draftFrom()
  d.solvent='气相'
  d.direction='红外光谱'
  assert.equal(molfileTarget(d),0)
  for(const field of ['name','role','charge','multiplicity','text','fragments','format']) {
    const other=structuredClone(d)
    other.systems[0][field]='0'
    assert.equal(molfileTarget(other),1)
  }
  d.systems=Array(8).fill(d.systems[0])
  assert.equal(molfileTarget(d),8)
})
