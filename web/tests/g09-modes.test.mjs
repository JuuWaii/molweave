import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { fileRequest,validateModes } from '../assets/g09-vibrations.js'
import { ir,raman,extent,leader,initialMode,orderOf,motion,rangeOf,pickedMode,plot,
  upload,viewer,selected,modeTable,atomTable } from '../assets/g09-modes-view.js'

// Presentation fixtures only. Engine-free end-to-end parsing is exercised
// separately with complete synthetic input in g09-modes.cjs.
const version='test',hash='f'.repeat(64),input={query:{content_base64:'not-read-by-view'},hash}
function sample(){
  return {version,example:false,source_sha256:hash,preview_id:'a_B-'.repeat(8),expires_in:600,
    method:'HF',scf_method:'RHF',revision:'G09RevC.01',basis:'STO-3G',charge:0,multiplicity:1,linear:false,
    orientation_line:8,frequency_line:22,termination_line:90,
    atom_count:3,elements:['O','H','H'],xyz:'3\nTest\nO 0 0 0\nH -0.75 0 0.6\nH 0.75 0 0.6\n',
    has_raman:true,mode_count:3,negative_count:1,low_count:1,warnings:[],
    modes:[-42.5555,255.1234,260.1234].map((f,i)=>({
      index:i+1,symmetry:'A',frequency_cm1:f,ir_km_mol:[300,20,0][i],raman_a4_amu:[8,2,4][i],
      line:27,first_atom_line:34,last_atom_line:36,reduced_mass_u:1.03,force_constant_mdyne_a:i?1.03:-.001,
      near_indices:[[],[3],[2]][i],displacements:[[0,.1,-.1],[0,-.3,.4],[0,.2,0]]
    }))}
}

test('G09 bytes exclude file name and preserve non-ASCII, CRLF and base64 boundaries',async()=>{
  for(const size of [1,24575,24576,24577,4*1024*1024]){
    const bytes=Buffer.alloc(size,0xff)
    bytes.write('\r\n')
    const f=new File([bytes],'secret-ø.LOG')
    const read=await fileRequest(f,()=>true)
    assert.deepEqual(read.query,{content_base64:bytes.toString('base64')})
    assert.equal(read.hash,createHash('sha256').update(bytes).digest('hex'))
  }
  for(const file of [new File([],'a.out'),new File(['x'],'a.log.zip'),{name:'x.out',size:4194305}])
    await assert.rejects(fileRequest(file,()=>true),/4 MiB/)
  let i=0
  const f=new File(['x'],'a.Out')
  assert.equal(await fileRequest(f,()=>false),undefined)
  assert.equal(await fileRequest(f,()=>++i===1),undefined)
  await assert.rejects(fileRequest({name:'x.log',size:4,arrayBuffer:async()=>{throw Error('secret')}},()=>true),
    e=>e.message.includes('权限')&&!e.message.includes('secret'))
})

test('G09 checks version, hash, example, ticket, shape, mode numbers and printed 5 cm⁻¹ boundaries',()=>{
  assert.equal(validateModes(sample(),input,version).atoms.length,3)
  for(const edit of [
    v=>v.version='old',v=>v.preview_id='short',v=>v.expires_in=0,v=>v.example=true,
    v=>v.source_sha256='a'.repeat(64),v=>v.orientation_line=30,v=>v.xyz='3\ninvalid',
    v=>v.atom_count=2,v=>v.elements[0]='H',v=>v.linear=true,v=>v.modes.pop(),v=>v.modes.reverse(),
    v=>v.modes[1].frequency_cm1=255.1233,v=>v.modes[2].near_indices=[2,2],
    v=>v.modes[0].displacements[0][1]=NaN,v=>v.modes[0].displacements.pop(),
    v=>v.modes[0].displacements.forEach(d=>d.fill(0)),v=>v.has_raman=false,
    v=>v.modes[1][ir]=-1,v=>v.modes[1][raman]=null,v=>v.modes[0].last_atom_line++,
    v=>v.modes[0].reduced_mass_u=0,v=>v.low_count=0,v=>v.negative_count=0
  ]){
    const v=sample()
    edit(v)
    assert.throws(()=>validateModes(v,input,version),/核对/,String(edit))
  }
})

test('G09 animation is a rigid scale on printed vectors, identical XYZ axes and center, without mutating inputs',()=>{
  const v=sample(),g=validateModes(v,input,version),m=v.modes[0],prior=structuredClone({g,v})
  assert.equal(extent(m),.5)
  assert.equal(leader(m),2)
  assert.deepEqual(motion(g,m,0),g.atoms)
  for(let k=0;k<24;k++){
    const frame=motion(g,m,k)
    for(const [i,p] of frame.entries())for(const [j,key] of ['x','y','z'].entries())
      assert.ok(Math.abs(p[key]-g.atoms[i][key]-.7*m.displacements[i][j]*Math.sin(Math.PI*k/12))<1e-12)
  }
  assert.deepEqual({g,v},prior)
})

test('G09 chart keeps physical heights, excludes imaginary, cycles coincident modes and never fills missing Raman',()=>{
  const v=sample(),[a,b,c]=v.modes,full=rangeOf(v,b,1)
  assert.equal(initialMode(v),b)
  assert.deepEqual(orderOf(v),[a,b,c])
  assert.ok(full.left>c.frequency_cm1&&full.right<a.frequency_cm1)
  assert.match(plot(v,b,full,ir),/ir-stick ir-active[^>]+height:100%/)
  assert.match(plot(v,b,full,raman),/ir-stick ir-active[^>]+height:50%/)
  assert.match(plot(v,b,full,ir),/gm-diagnostic/)
  assert.match(plot(v,c,full,ir),/ir-muted ir-active/)
  const zoom=rangeOf(v,c,128)
  assert.doesNotMatch(plot(v,c,zoom,ir),/data-gm-index="2"/)
  b.frequency_cm1=c.frequency_cm1
  assert.equal(pickedMode(v,b,full,.01),c)
  assert.equal(pickedMode(v,c,full,.01),b)
  b[ir]=0
  v.has_raman=false
  v.modes.forEach(m=>m[raman]=null)
  assert.doesNotMatch(viewer(v),/data-key="raman_a4_amu"/)
  assert.doesNotMatch(plot(v,b,full,ir),/height:|ir-stick|NaN/)
  assert.match(modeTable(v),/—/)
  c.frequency_cm1=b.frequency_cm1=0
  assert.ok(rangeOf(v,b,128).right<0)
  a.frequency_cm1=0
  const r=rangeOf(v,b,128)
  assert.ok(r.span>0&&r.right===0)
  assert.match(plot(v,b,r,ir),/没有正波数/)
})

test('G09 UI separates synthetic/example, normal import, original lines, magnification and inert source metadata',()=>{
  const v=sample(),m=v.modes[0]
  v.method=v.basis=v.scf_method=v.revision=m.symmetry='<img src=x>'
  v.warnings=['<script>inert</script>']
  const g=validateModes(v,input,version)
  const html=viewer(v)+selected(v,m)+atomTable(g,v,m)
  assert.doesNotMatch(html,/<img|<script|not-read-by-view/)
  assert.match(html,/外部文件 · 只读/)
  assert.match(html,/虚频/)
  assert.match(html,/34–36/)
  assert.match(html,/0\.35 Å/)
  assert.match(html,/24 帧 XYZ/)
  assert.match(upload(),/不会写入项目/)
  v.example=true
  assert.match(viewer(v),/合成示例 · 非实算/)
})
