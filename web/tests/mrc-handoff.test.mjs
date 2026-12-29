// Deliberately synthetic preview envelopes. Real ZIP and data order are
// checked against the running loopback application in mrc-handoff.cjs.
import test from 'node:test'
import assert from 'node:assert/strict'
import {mrcFileButton,mrcProjectSources,mrcFileError,validateMrc,mrcSummary} from '../assets/mrc-handoff.js'
import {currentRelease} from '../assets/releases.js'

const hash='a1'.repeat(32)
const selection={source:'file',quantity:'difference',hash,size:1234}
const example=()=>({
  version:currentRelease,preview_id:'1'.repeat(32),expires_in:600,source:'file',
  source_sha256:hash,xyz_sha256:'c1'.repeat(32),source_bytes:1234,quantity:'difference',unit:'e/bohr³',label:'差分电子密度',
  atom_count:3,has_lithium:true,shape:[5,4,3],points:60,origin_angstrom:[-1,-2,-3],
  step_angstrom:[.1,.2,.3],last_angstrom:[-.6,-1.4,-2.4],cell_angstrom:[.5,.8,.9],
  max_position_error_angstrom:1e-7,max_value_error:1e-9,
  minimum:{index:[1,1,1],position_angstrom:[-1,-2,-3],value:-.003,stored:Math.fround(-.003)},
  maximum:{index:[5,4,3],position_angstrom:[-.6,-1.4,-2.4],value:.003,stored:Math.fround(.003)},
  levels:[.001,-.001],notes:['合成验证'],mrc_sha256:'b1'.repeat(32),
  files:['field.mrc','structure.xyz','field.cube','grid.json','README.txt','pymol.txt']
})
const validate=(v,s=selection)=>validateMrc(v,s,currentRelease)

test('single, bounded CUBE or CUB only, independent of MIME',()=>{
  const file={name:'test.CUB',size:16*1024**2}
  assert.equal(mrcFileError([file]),'')
  assert.equal(mrcFileError([{...file,name:'test.cube'}]),'')
  for(const files of [[],null,[file,file],[{...file,size:0}],[{...file,size:file.size+1}],
    [{...file,name:'test.cub.gz'}],[{...file,name:'test.cube.exe'}]]) assert.ok(mrcFileError(files))
})

test('registered files retain their run, source and quantity without forwarding labels or paths',()=>{
  const f={id:'c'.repeat(32),scope:'result',system_id:'s1',run_id:'9'.repeat(12),size:1234,
    kind:'cube',sha256:hash,quantity:'difference',label:'private',path:'private/path.cube'}
  const p={id:'d'.repeat(32),selected_plan_id:'li-cp-pbe0-svp',updated_at:'date1',
    files:[f,{...f,scope:'plan'},{...f,kind:'csv'},{...f,sha256:null},{...f,id:'bad" id'}]}
  const [s]=mrcProjectSources(p)
  assert.equal(mrcProjectSources(p).length,1)
  assert.deepEqual(s.query,{project_id:p.id,plan_id:p.selected_plan_id,updated_at:p.updated_at,
    file_id:f.id,file_sha256:hash,confirm_local:true})
  assert.equal(s.source,'pyscf')
  assert.match(s.label,/差分电子密度.*s1.*999/)
  assert.ok(mrcFileButton(f).includes('data-mrc-file="'+f.id+'"'))
  assert.doesNotMatch(mrcFileButton(f)+JSON.stringify(s),/private/)
  for(const row of p.files.slice(1)) assert.equal(mrcFileButton(row),'')
  delete f.quantity
  p.events=[{action:'import_cube',run_id:f.run_id,plan_id:p.selected_plan_id,system_id:'s1',quantity:'orbital'}]
  const [imported]=mrcProjectSources(p)
  assert.equal(imported.source,'imported')
  assert.equal(imported.quantity,'orbital')
  assert.equal(mrcProjectSources(null).length,0)
  assert.equal(mrcProjectSources({...p,selected_plan_id:null}).length,0)
})

test('non-cubic first/last points are distinct from the MRC cell lengths and exact extrema',()=>{
  const v=example()
  assert.equal(validate(v),v)
  const html=mrcSummary(v,selection)
  for(const text of ['5 × 4 × 3','0.5','-2.4','N−1','Z 最快','X 最快','+0.001','-0.001',
    'set normalize_ccp4_maps, 0','不绘制 Li–O','(5, 4, 3)',String(Math.fround(-.003)),hash])
    assert.ok(html.includes(text),text)
  assert.match(html,/id="mrc-save" disabled/)
  assert.doesNotMatch(html,/<a\s|src=|onclick=|<iframe|<object|<script/)
  assert.ok(!html.includes(v.preview_id))
})

test('inconsistent source, quantity, shape, shifted sample, extrema, threshold or file list blocks delivery',()=>{
  for(const mutate of [
    v=>v.version='0.1.0',v=>v.preview_id='',v=>v.expires_in=0,v=>v.source='imported',
    v=>v.xyz_sha256=null,v=>v.xyz_sha256='1234',v=>v.unit='e',v=>v.label='轨道振幅',v=>v.source_sha256='0'.repeat(64),v=>v.source_bytes++,v=>v.quantity='orbital',v=>v.has_lithium=1,
    v=>v.atom_count=0,v=>v.points++,v=>v.shape[1]=1,v=>v.step_angstrom[1]=-1,
    v=>v.last_angstrom[0]+=.05,v=>v.cell_angstrom[1]=.6,v=>v.origin_angstrom[2]=Infinity,
    v=>v.minimum.position_angstrom[0]+=.05,v=>v.minimum.index[1]=0,v=>v.maximum.index[0]=3,
    v=>v.minimum.stored=-.003,v=>v.max_value_error=NaN,v=>v.maximum.value=Infinity,
    v=>v.levels=[.1],v=>v.levels=[0],v=>v.notes=[null],v=>v.files.shift(),v=>v.files.push('../bad')
  ]) {
    const v=example()
    mutate(v)
    assert.throws(()=>validate(v),/网格和摘要/)
  }
  assert.throws(()=>validate({...example(),quantity:'density'},{...selection,quantity:'density'}))
})

test('no invented level for flat fields; orbital sign, inert text and fixed copy instruction',()=>{
  const v=example()
  const s={source:'example',quantity:'orbital'}
  Object.assign(v,s,{label:'轨道振幅',unit:'bohr^(-3/2)',levels:[],has_lithium:false,
    notes:['<img src=example>'],commands:'UNTRUSTED_PLACEHOLDER'})
  v.minimum=v.maximum
  const html=mrcSummary(validate(v,s),s)
  assert.match(html,/相对相位/)
  assert.match(html,/没有落在量程/)
  assert.match(html,/&lt;img/)
  assert.doesNotMatch(html,/mrc-interval|UNTRUSTED_PLACEHOLDER|<img|Li–O/)
})
