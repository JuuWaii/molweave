import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test from 'node:test'
import { gaussianInputKind, inputRequest, validateInput, checkSelection } from '../assets/g09-input.js'
import { distance, inputStart } from '../assets/g09-input-view.js'
import { currentRelease } from '../assets/releases.js'

const hash=bytes=>createHash('sha256').update(bytes).digest('hex')
const data='\ufeff#P HF/STO-3G SP\r\n\r\nTest\r\n\r\n0 2\r\n1 +.0123000 0 4D-3\r\n\r\n'
const source=await inputRequest(new File([data],'INPUT.COM'))
const xyz=`1\nMolWeave G09 input Angstrom sha256=${hash(data)} state-line=5 atom-lines=6-6\nH +.0123000 0 4E-3\n`
const atom={element:'H',index:1,line:6,atomic_number:1,x:'+.0123000',y:'0',z:'4E-3'}
const view={example:false,synthetic:false,version:currentRelease,expires_in:600,preview_id:'q'.repeat(32),
  xyz,xyz_sha256:hash(xyz),source_bytes:Buffer.byteLength(data),source_sha256:hash(data),units_explicit:false,unit:'angstrom',
  charge:0,multiplicity:2,electrons:1,route_line:1,charge_line:5,first_atom_line:6,last_atom_line:6,
  formula:'H',atom_count:1,atoms:[atom],warnings:[]}

test('Gaussian input bytes retain BOM and CRLF, exclude the file name and reject binary / oversized files',async()=>{
  for(const name of ['file.COM','a.gJf','two words.com']) assert.ok(gaussianInputKind({name}))
  for(const name of ['f.gjf.txt','job.log','a.sdf','a.com.exe']) assert.ok(!gaussianInputKind({name}))
  assert.deepEqual(source,{query:{content_base64:Buffer.from(data).toString('base64')},size:Buffer.byteLength(data),hash:hash(data)})
  for(const bad of ['',Buffer.alloc(262145),Buffer.from([77,90,0])]) await assert.rejects(inputRequest(new File([bad],'p.com')))
  const large=Buffer.alloc(262144,65)
  assert.equal((await inputRequest(new File([large],'max.gjf'))).hash,hash(large))
  await assert.rejects(inputRequest({name:'p.gjf',size:11,arrayBuffer:async()=>new ArrayBuffer(9)}),/改变/)
  await assert.rejects(inputRequest({name:'p.gjf',size:11,arrayBuffer:()=>{throw Error('private')}}),/重新选择/)
  assert.match(inputStart(),/accept="\.gjf,\.com"/)
})

test('Gaussian input preview binds original atom lines, coordinates, provenance and spin before rendering',async()=>{
  const valid=v=>validateInput(v,source,currentRelease)
  const geometry=await valid(view)
  assert.deepEqual(geometry.atoms,[{element:'H',x:.0123,y:0,z:.004}])
  assert.deepEqual(geometry.bonds,[])
  assert.equal(distance({x:'.76',y:'0',z:'.59'},{x:'-.76',y:'0',z:'.59'}),1.52)
  for(const patch of [{version:'invalid'},{synthetic:true},{source_bytes:data.length},{source_sha256:hash(xyz)},
    {expires_in:601},{preview_id:null},{xyz_sha256:hash(data)},{charge:1},{electrons:2},{multiplicity:1},
    {formula:'<svg>'},{formula:'He'},{atom_count:2},{charge_line:8},{last_atom_line:7},{unit:'bohr'},{example:true}])
    await assert.rejects(valid({...view,...patch}),/不一致/)
  for(const patch of [{element:'N'},{x:'0.0123'},{z:'NaN'},{index:2},{line:7},{atomic_number:3}])
    await assert.rejects(valid({...view,atoms:[{...atom,...patch}]}))
  for(const altered of [xyz.replace('MolWeave','MolWeave private title'),xyz.replace('4E-3','+0.004'),xyz+'H 1 1 1\n'])
    await assert.rejects(valid({...view,xyz:altered,xyz_sha256:hash(altered)}))
})

test('The second review never substitutes a different state or a different XYZ into the draft',()=>{
  const result={xyz,xyz_sha256:hash(xyz),source_sha256:hash(data),charge:0,multiplicity:2}
  checkSelection(result,view)
  for(const field of Object.keys(result))
    assert.throws(()=>checkSelection({...result,[field]:null},view),/不一致/)
})
