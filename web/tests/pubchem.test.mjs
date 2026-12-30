import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {blankSystem} from '../assets/model.js'
import {molfileTarget} from '../assets/molfile.js'
import {inputError,verifyPubchemPreview,verifyPubchemLookup,verifyStructurePreview,
  verifyPubchemStructure,pubchemSystem} from '../assets/pubchem.js'

const root='https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/'
const properties=cid=>root+'cid/'+cid+'/property/MolecularFormula,Charge,InChIKey,IUPACName,SMILES,ConnectivitySMILES/JSON'
const hash=s=>createHash('sha256').update(s).digest('hex')
const name={mode:'name',query:'水样'},number={mode:'cid',query:'962'}
const nameUrl=root+'name/%E6%B0%B4%E6%A0%B7/cids/JSON'
const ticket={preview_id:'p'.repeat(32),expires_in:600}
const row={cid:962,formula:'H2O',charge:0,iupac_name:'oxidane',inchikey:'XLYOFNOQVPJJNP-UHFFFAOYSA-N',
  smiles:'O',connectivity_smiles:'O',warnings:[],available:true}
const lookup={...number,lookup_id:'i'.repeat(32),expires_in:600,requests:[properties('962')],rows:[row],warnings:[]}
const source=root+'cid/962/SDF?record_type=3d'
const selected={...ticket,lookup_id:lookup.lookup_id,cid:962,requests:[source]}
const sdf=hash('synthetic 3D water')
const xyz='3\nPubChem CID 962 | 3D model | Angstrom | SDF SHA-256='+sdf+'\nO 0.00 0 0\nH 0.757 0.586 0\nH -0.757 0.586 0\n'
const record={valid:true,position:1,record_sha256:hash('record'),version:'V2000',atom_count:3,bond_count:2,
  hydrogen_count:2,fragment_count:1,formula:'H2O',formal_charge:0,xyz_sha256:hash(xyz),warnings:[]}
const view={cid:962,structure_id:'s'.repeat(32),expires_in:600,source_url:source,sdf_sha256:sdf,
  xyz_sha256:hash(xyz),xyz,record,warnings:[]}

test('public name and positive CID previews pin the exact destination, number and order of requests',()=>{
  for(const q of ['','1.2','01','-1','+2','0','1000000000','1e7','１','21 4',' 702']) assert.ok(inputError('cid',q))
  for(const q of ['','702','水'.repeat(81),'log/path','X:secret','a\\b','a\u202Eb','a@b','ethanol\nwater','<img>']) assert.ok(inputError('name',q))
  const ok={...ticket,...name,requests:[nameUrl,properties('{CIDS}')]}
  verifyPubchemPreview(ok,name)
  verifyPubchemPreview({...ticket,...number,requests:[properties('962')]},number)
  const q={mode:'name',query:"2,2' (test)"}
  verifyPubchemPreview({...ticket,...q,requests:[root+'name/2%2C2%27%20%28test%29/cids/JSON',properties('{CIDS}')]},q)
  for(const change of [{query:'other'},{mode:'cid'},{preview_id:'bad'},{expires_in:0},{requests:[nameUrl]},
    {requests:ok.requests.toReversed()},{requests:[nameUrl,properties('962')]},
    {requests:[nameUrl,properties('{CIDS}')+'?secret=1']},{requests:[nameUrl.replace('https','http'),ok.requests[1]]}])
    assert.throws(()=>verifyPubchemPreview({...ok,...change},name))
})

test('empty, partial and ambiguous identities remain distinct; only a selected eligible row can request its 3D SDF',()=>{
  verifyPubchemLookup(lookup,number)
  verifyPubchemLookup({...lookup,...name,requests:[nameUrl],rows:[]},name)
  const blocked={...row,cid:900002,charge:null,available:false,warnings:['缺电荷']}
  const multi={...lookup,...name,requests:[nameUrl,properties('962,900002')],rows:[row,blocked]}
  verifyPubchemLookup(multi,name)
  for(const rows of [[row,row],multi.rows.toReversed(),[row,{...blocked,available:true}]])
    assert.throws(()=>verifyPubchemLookup({...multi,rows},name))
  for(const change of [{smiles:''},{inchikey:''},{charge:'0'},{cid:702},{iupac_name:'<script>'},{warnings:['a\nb']}])
    assert.throws(()=>verifyPubchemLookup({...lookup,rows:[{...row,...change}]},number))
  verifyStructurePreview(selected,lookup,row)
  assert.throws(()=>verifyStructurePreview(selected,lookup,{...row}))
  assert.throws(()=>verifyStructurePreview(selected,multi,blocked))
  for(const change of [{lookup_id:'x'.repeat(32)},{cid:'962'},{requests:[source.replace('3d','2d')]},{expires_in:700}])
    assert.throws(()=>verifyStructurePreview({...selected,...change},lookup,row))
})

test('3D scene checks original CID, header, formula, charge, line order, record and XYZ digest together',async()=>{
  const g=await verifyPubchemStructure(view,row)
  assert.deepEqual(g.atoms.map(a=>[a.element,a.x]),[['O',0],['H',0.757],['H',-0.757]])
  await verifyPubchemStructure(view,{...row,formula:'OH2'})
  await assert.rejects(verifyPubchemStructure(view,{...row,formula:'H2O2'}))
  for(const change of [{cid:702},{sdf_sha256:hash('other')},{source_url:source+'#extra'},
    {xyz:xyz.replace('-0.757','-0.758')},{structure_id:''},{record:{...record,valid:false}},
    {record:{...record,formal_charge:1}},{record:{...record,hydrogen_count:1}},
    {record:{...record,formula:'NH2'}},{record:{...record,fragment_count:2}}])
    await assert.rejects(verifyPubchemStructure({...view,...change},row))
  const modified=xyz.replace('962','702'),sha=hash(modified)
  await assert.rejects(verifyPubchemStructure({...view,xyz:modified,xyz_sha256:sha,record:{...record,xyz_sha256:sha}},row))
})

test('only confirmed CID, origin and XYZ go to an unchanged target, charge and spin stay blank',()=>{
  const data={...view,target:2,lookup_id:'secret',name:'not a name',charge:0,multiplicity:1}
  assert.equal(molfileTarget({systems:[blankSystem()]}),0)
  for(const field of ['name','text','charge','multiplicity','fragments']) {
    assert.equal(molfileTarget({systems:[{...blankSystem(),[field]:'0'}]}),1)
  }
  assert.deepEqual(pubchemSystem(data,view,2),{...blankSystem(),name:'PubChem CID 962',format:'xyz',text:xyz})
  for(const target of [0,1,2.2,9,'2']) assert.throws(()=>pubchemSystem(data,view,target))
  for(const key of ['cid','xyz','sdf_sha256','xyz_sha256']) assert.throws(()=>pubchemSystem({...data,[key]:'changed'},view,2))
})
