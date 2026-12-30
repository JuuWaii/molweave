import assert from 'node:assert/strict'
import test from 'node:test'
import {createHash} from 'node:crypto'
import {metalEntry,metalRequest,validateMetalPreview,validateMetalSource} from '../assets/metal-spin.js'

const check=(name,fn)=>test('MW_WEB_METAL_STATES · '+name,fn)
const hash=t=>createHash('sha256').update(t).digest('hex')
const xyz='3\nlinear teaching model\nCl -2 0 0\nFe 0 0 0\nCl 2.1 0 0\n'
const source=xyz.replace('linear teaching model','PRIVATE_NOTE')
const atoms=[[-2,'Cl'],[0,'Fe'],[2.1,'Cl']].map(([x,element],i)=>({
  index:i+1,element,x,y:0,z:0,distance:Math.abs(x),eligible:i!==1
}))
const s={atoms,source_sha256:hash(source),xyz_sha256:hash(xyz),example:false,formula:'Cl2Fe',
  atom_count:3,charge:0,electrons:60,multiplicity:null,metal_index:2,warnings:[]}
const system={format:'xyz',charge:0,multiplicity:null,id:'s1',text:source}
const p={systems:[system],structures:[{...system,original:source,xyz,formula:s.formula,atoms}]}
const base={updated_at:'saved',plan_id:null}
const choice={center:2,donors:[3,1],oxidation:2,closed_shell_ligands:true,multiplicities:[1,5]}
const q=metalRequest(base,s,choice)
const v={structure:s,selection:choice,d_electrons:6,ligand_charge:-2,
  distances:choice.donors.map(i=>atoms[i-1]),angles:[{a:3,b:1,degrees:180}],
  states:[{multiplicity:1,spin:0,n_alpha:30,n_beta:30,s2:0},{multiplicity:5,spin:2,n_alpha:32,n_beta:28,s2:6}],
  warnings:[],preview_id:'a'.repeat(32),expires_in:600}

check('metal planning only, no hidden changes to ordinary plans',()=>{
  for(const id of ['metal-dft','metal-casscf']) {
    assert.match(metalEntry(p,{id}),/data-act="metalOpen"/)
    assert.doesNotMatch(metalEntry({systems:[{format:'description'}]},{id}),/metalOpen/)
    assert.doesNotMatch(metalEntry({systems:[system,system]},{id}),/metalOpen/)
  }
  for(const id of ['pbe0-svp','li-cp-pbe0-svp','xtb-gfn2','']) assert.equal(metalEntry(p,{id}),'')
})

check('source proof binds the saved text, normalized XYZ and every atom in order',async()=>{
  assert.equal(await validateMetalSource(p,s),s)
  for(const change of [t=>t.source_sha256=t.xyz_sha256,t=>t.xyz_sha256='a'.repeat(64),
    t=>t.atoms.reverse(),t=>t.atoms[0].index=0,t=>t.atoms[0].element='Co',t=>t.metal_index=1,
    t=>t.atoms[0].distance=Infinity,t=>t.atoms[2].x+=0.1,t=>t.atoms[0].eligible=false,t=>t.charge=2]) {
    const changed=structuredClone(s)
    change(changed)
    await assert.rejects(validateMetalSource(p,changed))
  }
})

check('only explicit selections travel with the source hash, including zero and false',()=>{
  assert.deepEqual(q,{...base,...choice,source_sha256:hash(source)})
  assert.doesNotMatch(JSON.stringify(q),/PRIVATE_NOTE|coordinates|xyz_sha256|atoms/)
  const selected=structuredClone(choice)
  selected.oxidation=0
  selected.closed_shell_ligands=false
  const issued=metalRequest(base,s,selected)
  selected.donors.reverse()
  selected.multiplicities[1]=7
  assert.deepEqual(issued,{...q,oxidation:0,closed_shell_ligands:false})
  for(const patch of [{center:0},{center:1},{donors:[1]},{donors:[1,1]},{donors:[1,2]},
    {donors:[0,3]},{donors:[1,4]},{donors:['1',3]},{oxidation:null},{oxidation:8},{oxidation:1.1},
    {closed_shell_ligands:null},{multiplicities:[1,1]},{multiplicities:[1,12]},{multiplicities:[1,null]}])
    assert.throws(()=>metalRequest(base,s,{...choice,...patch}))
})

check('collinear and reversed ligand order, no local d count without the explicit assumption',()=>{
  assert.equal(validateMetalPreview(s,q,v),v)
  const other={...q,closed_shell_ligands:false}
  const alternate={...v,selection:{...choice,closed_shell_ligands:false},d_electrons:null}
  assert.equal(validateMetalPreview(s,other,alternate),alternate)
  assert.throws(()=>validateMetalPreview(s,other,{...alternate,d_electrons:6}))
  for(const change of [t=>t.angles=[],t=>t.angles[0].degrees=90,t=>t.angles[0].degrees=NaN,
    t=>t.angles[0].a=2,t=>t.selection.donors.reverse(),t=>t.distances.reverse(),
    t=>t.structure.source_sha256='0'.repeat(64),t=>t.selection.oxidation=3,t=>t.d_electrons=4,
    t=>t.ligand_charge=0,t=>t.states.reverse(),t=>t.states[0].n_alpha++,t=>t.states[0].spin=1,
    t=>t.states[1].s2=5,t=>t.preview_id='not-a-ticket',t=>t.expires_in=0]) {
    const copy=structuredClone(v)
    change(copy)
    assert.throws(()=>validateMetalPreview(s,q,copy))
  }
})
