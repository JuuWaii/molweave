// Browser contracts only. All coordinates and energies here are synthetic.
import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { conformerEntry, conformerRequest } from '../assets/conformer-pbe0.js'
import { checkExchange, validReadback, gaussianHistory, checkHTML, checkLogFiles, readLogs } from '../assets/conformer-g09.js'
import { switchPrompt } from '../assets/switch.js'

const sha=s=>createHash('sha256').update(s).digest('hex')
const route='#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D'
function fixture(ranks=[2,1]) {
  const plan_id='rdkit-conformers',run_id='a'.repeat(12),source_digest=sha(run_id),rdkit_version='2026.09.3'
  const r={status:'success',system_id:'s1',engine:'rdkit',source:'rdkit',run_id,plan_id,
    recorded_at:'2026-01-01T10:10:10Z',parameters:{rdkit_version},representative_count:4}
  const files=['.xyz','.csv','.sdf','-audit.csv','-lowest.xyz'].map(ext=>({scope:'result',run_id,system_id:'s1',
    path:`results/${run_id}/output/s1-conformers${ext}`,sha256:sha(ext)}))
  const atoms=['C','H','H','H','H'].map(element=>({element}))
  const p={id:'f'.repeat(32),selected_plan_id:plan_id,results:[r],systems:[{id:'s1',text:'C',charge:0,multiplicity:1}],
    structures:[{id:'s1',atoms}],events:[{run_id,source_digest,action:'rdkit'}],files}
  const q=conformerRequest(p,r,ranks),batch_id='c'.repeat(24)
  const frames=ranks.map((rank,i)=>{
    const positions=atoms.map((a,j)=>[a.element,rank,j,0].join(' ')).join('\n')
    const xyz=`5\nRepresentative ${rank} MMFF94s relative ${rank-1}.00000000 kcal/mol\n${positions}\n`
    const xyz_sha256=sha(xyz),title=`MW034-${batch_id}-0${i+1}-${xyz_sha256.slice(0,20)}`
    const gjf=route+'\n\n'+title+'\n\n0 1\n'+positions+'\n\n'
    return {position:i+1,rank,rdkit_id:12-rank,source_run_id:run_id,xyz_sha256,xyz,title,gjf}
  })
  const v={...q,batch_id,source_digest,source_recorded_at:r.recorded_at,rdkit_version,frames,route,
    method:'PBE1PBE',basis:'6-31G(d,p)',protocol:'0.34.0',preview_id:'x'.repeat(32),expires_in:600,
    partial:false,atom_count:5,heavy_atom_count:1,electrons:10,charge:0,multiplicity:1,
    representative_count:4,warnings:[],rationale:'示例',references:[]}
  const hashes=ranks.map(rank=>sha(String(rank))).reverse()
  const meta={...q,batch_id,gaussian_version:'Gaussian 09 Rev. D.01',summary:'合成示例',origin:'external-gaussian09'}
  const h={...meta,run_id:'b'.repeat(12),status:'success',recorded_at:'2026-01-02T10:10:10Z'}
  p.gaussian_batches=[h]
  const c={...v,...meta,kj_mol_per_eh:2625.49964,check_id:'y'.repeat(32),frames:frames.map((f,i)=>({
    ...f,log_index:frames.length-i,log_sha256:hashes.at(-i-1),energy_eh:-40+i/4096,cycles:7,max_error_angstrom:4.99e-7,
    relative_kj_mol:frames.length===1?null:i/4096*2625.49964
  }))}
  const saved={...c,...h,preview_id:'z'.repeat(32)}
  delete saved.check_id
  return {p,r,q,h,v,c,hashes,saved}
}

test('exchange preserves explicit selection and requires the exact SP-first route, batch title and audited original XYZ',async()=>{
  const {p,r,q,v}=fixture([3,1,4,2])
  assert.deepEqual((await checkExchange(p,r,q,v)).map(s=>s.atoms[0].x),q.ranks)
  assert.match(conformerEntry(p,r,0),/g09Open/)
  assert.doesNotMatch(conformerEntry({...p,events:[]},r,0),/g09Open/)
  for(const patch of [w=>w.preview_id='bad',w=>w.protocol='0.33.0',w=>w.source_recorded_at='',
    w=>w.source_digest=sha('else'),w=>w.expires_in=601,w=>w.charge=1,w=>w.basis='def2-SVP',w=>w.frames.reverse(),
    w=>w.frames[0].rdkit_id=w.frames[2].rdkit_id,w=>w.frames[0].source_run_id='b'.repeat(12),
    w=>w.frames[1].title=w.frames[2].title,w=>w.batch_id='0'.repeat(24),w=>w.frames[1].xyz+=' ',
    w=>w.frames[0].gjf='%chk=some.chk\n'+w.frames[0].gjf,w=>w.frames[0].gjf=w.frames[0].gjf.replace('0 1\n','1 1\n'),
    w=>{w.route=route.replace('#P SP PBE1PBE/6-31G(d,p)','#P PBE1PBE/6-31G(d,p) SP')
      for(const f of w.frames) f.gjf=f.gjf.replace(route,w.route)}
  ]) {
    const bad=structuredClone(v)
    patch(bad)
    await assert.rejects(checkExchange(p,r,q,bad),/不一致/)
  }
})

test('reversed files bind by digest and index and only within-batch energy differences are displayed',()=>{
  const {v,c,hashes}=fixture()
  assert.equal(validReadback(c,v,hashes),true)
  assert.equal(validReadback(c,v,[...hashes].reverse()),false)
  const html=checkHTML(c)
  assert.match(html,/待确认 · 尚未保存/)
  assert.match(html,/批内 1 · 代表 2 · RDKit ID 10.*文件 2/)
  assert.match(html,/kJ\/mol/)
  assert.match(html,/无法证明软件实际运行/)
  for(const patch of [w=>w.check_id=w.preview_id,w=>w.preview_id='q'.repeat(32),w=>w.origin='internal',
    w=>w.gaussian_version='Gaussian 16 Rev. A.01',w=>w.kj_mol_per_eh=2625,w=>w.source_digest=sha('else'),
    w=>w.frames[0].gjf+=' ',w=>w.frames[1].log_index=2,w=>w.frames[1].log_sha256=w.frames[0].log_sha256,
    w=>w.frames[0].max_error_angstrom=5.01e-7,w=>w.frames[0].energy_eh=NaN,w=>w.frames[1].energy_eh=Infinity,
    w=>w.frames[1].relative_kj_mol=0,w=>w.frames[0].cycles=0,w=>w.frames[0].rank=1
  ]) {
    const bad=structuredClone(c)
    patch(bad)
    assert.equal(validReadback(bad,v,hashes),false,String(patch))
  }
})

test('single frame has no ranking or chart and arbitrary log or summary text never appears',()=>{
  const {v,c,hashes}=fixture([1])
  assert.ok(validReadback(c,v,hashes))
  c.summary=c.frames[0].raw_log='PRIVATE TEXT'
  c.frames[0].title='<img src="unsafe">'
  assert.match(checkHTML(c),/不计算相对值和排名/)
  assert.doesNotMatch(checkHTML(c),/cf-energy|ΔE|PRIVATE TEXT|<img/)
  c.frames[0].relative_kj_mol=0
  assert.equal(validReadback(c,v,hashes),false)
})

test('history requires distinct audited source, external identity and plan-switch reset warning',async()=>{
  const {p,h,r,saved}=fixture()
  assert.equal(gaussianHistory({...p,gaussian_batches:undefined}),'')
  assert.match(gaussianHistory(p),/g09Result/)
  assert.doesNotMatch(gaussianHistory({...p,gaussian_batches:[h,h]}),/g09Result/)
  assert.doesNotMatch(gaussianHistory({...p,events:[]}),/g09Result/)
  assert.ok(await checkExchange(p,r,h,saved))
  assert.ok(validReadback(saved,null,null,h))
  for(const patch of [{check_id:'t'.repeat(32)},{summary:'changed'},{run_id:'f'.repeat(12)},{status:'failed'}])
    assert.equal(validReadback({...saved,...patch},null,null,h),false)
  const html=checkHTML(saved,true)
  assert.match(html,/g09Download/)
  assert.doesNotMatch(html,/g09Save|g09-consent/)
  const target={id:'xtb-gfn2'}
  const view={plan_id:target.id,current_plan_id:p.selected_plan_id,preview_id:'x',requires_confirmation:true,
    counts:{results:1,files:2,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,gaussian_batches:1}}
  assert.match(switchPrompt(p,target,view,false),/Gaussian 09 外部回读 1 批/)
  assert.throws(()=>switchPrompt(p,target,{...view,requires_confirmation:false},false),/回读/)
  view.counts.gaussian_batches=2
  assert.throws(()=>switchPrompt(p,target,view,false),/回读/)
})

test('binary files preserve octets without filenames, reject duplicates and stop on abandoned reads',async()=>{
  const make=(size,name='test.log',bytes=new Uint8Array(size).fill(255))=>({size,name,arrayBuffer:async()=>bytes.buffer})
  const files=[make(24577,'a.OUT'),make(2097152)]
  const {hashes,logs}=await readLogs(files,2,()=>true)
  for(const [i,f] of files.entries()) {
    const raw=Buffer.from(await f.arrayBuffer())
    assert.equal(hashes[i],sha(raw))
    assert.equal(logs[i],raw.toString('base64'))
  }
  assert.equal(await readLogs(files,2,()=>false),undefined)
  await assert.rejects(readLogs([make(1),make(1,'b.log')],2,()=>true),/相同/)
  await assert.rejects(readLogs([make(2,'x.out',new Uint8Array(1))],1,()=>true),/大小已改变/)
  for(const file of [make(0),make(2097153),make(1,'a.json'),make(1,'a.log.exe')]) assert.throws(()=>checkLogFiles([file],1))
  assert.throws(()=>checkLogFiles(files,1))
  assert.throws(()=>checkLogFiles(Array(5).fill(files[0]),5))
})
