import test from 'node:test'
import assert from 'node:assert/strict'
import { readXYZ, validEnds, validFrames } from '../assets/path-seed.js'
import { frameView, setup, review } from '../assets/path-seed-view.js'
import { previewDeparture } from '../assets/preview-leave.js'

const atomRows=[...'HOOH'].map((element,i)=>({index:i+1,element,x:i,y:0,z:i%2}))
const source={kind:'xyz'}
const ends={...source,formula:'H2O2',electrons:18,atoms_count:4,source_digest:'c'.repeat(64),
  a:{geometry_sha256:'a'.repeat(64),atoms:atomRows},b:{geometry_sha256:'b'.repeat(64),atoms:atomRows},
  bonds:[[1,2],[2,3],[3,4]],axes:[{axis:[2,3],moving:[3,4],atoms:[1,2,3,4]}],
  warnings:['<script>alert()</script>'],blockers:[],alignment:{raw_rmsd:1,aligned_rmsd:.5,determinant:1}}
const input={source,source_digest:ends.source_digest,method:'arc',atoms:[1,2,3,4],images:5,direction:'negative'}
const frames=Array.from({length:5},(_,i)=>({index:i+1,t:i/4,atoms:atomRows,dihedral_deg:i?-15*i:null,
  closest:{i:1,j:2,distance:.95},closest_nonbonded:null,risks:[],warnings:[]}))
const view={...ends,...input,limits:[],moving:[3,4],turn_deg:-60,frames,ready:true,preview_id:'z'.repeat(32),expires_in:600}

test('MW_WEB_PATH_SEED · size limit uses UTF-8 bytes, file read never falls back to paste on error',async()=>{
  assert.equal(await readXYZ(null,'甲'.repeat(10922)+'xx','A'),'甲'.repeat(10922)+'xx')
  assert.equal(await readXYZ(new Blob(['XYZ']),'other','A'),'XYZ')
  await assert.rejects(readXYZ(new Blob([new Uint8Array([255])]),'other','B'),/B/)
  await assert.rejects(readXYZ({size:32769},'other','A'),/A/)
  for(const s of ['  ','x\0y','甲'.repeat(10923)]) await assert.rejects(readXYZ(null,s,'B'),/B/)
})
test('MW_WEB_PATH_SEED · only correctly identified endpoints, proper rotations and numbered frames',()=>{
  assert.ok(validEnds(ends,source))
  for(const x of [{kind:'xtb'},{source_digest:'0'},{alignment:{...ends.alignment,determinant:-1}},
    {atoms_count:3},{a:{...ends.a,atoms:atomRows.slice().reverse()}},{b:{...ends.b,atoms:atomRows.map(a=>({...a,element:'C'}))}},
    {axes:[{...ends.axes[0],moving:[1,2]}]},{bonds:[[1,1]]}]) assert.ok(!validEnds({...ends,...x},source))
  assert.ok(validFrames(view,input,ends))
  for(const x of [{source_digest:'d'.repeat(64)},{b:{...ends.b,geometry_sha256:'a'.repeat(64)}},
    {moving:[1,2]},{images:7},{direction:'positive'},{atoms:[4,3,2,1]},{expires_in:0},{preview_id:''},
    {frames:frames.slice().reverse()},{frames:[{...frames[0],dihedral_deg:NaN},...frames.slice(1)]}])
    assert.ok(!validFrames({...view,...x},input,ends))
})
test('MW_WEB_PATH_SEED · risky images stay inspectable without an export control or implicit zero angle',()=>{
  const risky={...view,frames:[{...frames[0],risks:['<img src=x>']},...frames.slice(1)]}
  assert.ok(!validFrames(risky,input,ends))
  Object.assign(risky,{ready:false,preview_id:null,expires_in:0})
  assert.ok(validFrames(risky,input,ends))
  assert.doesNotMatch(review(risky),/ps-download|<img|<script/)
  assert.match(review(risky),/已阻止下载/)
  assert.match(frameView(risky,frames[0]),/未定义/)
  assert.match(review(view),/ps-download/)
  assert.doesNotMatch(setup({...ends,blockers:['<img>']}),/ps-preview|<img|<script/)
})
test('MW_WEB_PATH_SEED · pagehide only keeps the tiny local ticket revocation',()=>{
  const lifecycle=previewDeparture(),url='/api/path-seed/revoke',payload=JSON.stringify({preview_id:view.preview_id})
  assert.equal(lifecycle.keep(url,payload),false)
  lifecycle.hide(()=>{
    assert.equal(lifecycle.keep(url,payload),true)
    for(const path of [url+'?','//other.invalid'+url,'/api/path-seed/preview','/api/path-seed/download','/api/path-seed/inspect'])
      assert.equal(lifecycle.keep(path,payload),false)
    assert.equal(lifecycle.keep(url,JSON.stringify({...input,preview_id:view.preview_id})),false)
  })
})

test('MW_WEB_PATH_SEED · both sets of xTB archive hashes must match the actual pair',()=>{
  const evidence=i=>({geometry_sha256:i.repeat(64),records_sha256:'1'.repeat(64),
    relaxation_records_sha256:'2'.repeat(64),relaxation_output_sha256:'3'.repeat(64)})
  const a=evidence('5'),b=evidence('6'),src={kind:'xtb'},archive_sha256={a,b}
  const actual={...ends,kind:'xtb',archive_sha256}
  assert.ok(validEnds(actual,src,archive_sha256))
  assert.ok(!validEnds(actual,src))
  assert.ok(!validEnds(actual,src,{a:b,b:a}))
  for(const key of Object.keys(a)) assert.ok(!validEnds(actual,src,{a,b:{...b,[key]:'f'.repeat(64)}}))
})
