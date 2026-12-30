// Synthetic arithmetic for rejection paths only. li-basis.cjs reads real projects and optional CPU jobs.
import assert from 'node:assert/strict'
import test from 'node:test'
import {liCpId} from '../assets/li-cp.js'
import {verifyLiBasis,liBasisEntry,liBasisHistory,basisPreview,basisViewer} from '../assets/li-basis.js'
import {digest,kjMolPerEh} from '../assets/precision.js'
import {verifyJob} from '../assets/pyscf-task.js'
import {validateLiReceipt,liReading} from '../assets/li-receive.js'
import {switchPrompt} from '../assets/switch.js'

const bases=['def2-SVP','def2-TZVP'],run='abc123456789'
function metrics(raw,cp) {
  const bsse=cp-raw
  return {raw_eh:raw,cp_eh:cp,bsse_eh:bsse,raw_kj_mol:raw*kjMolPerEh,cp_kj_mol:cp*kjMolPerEh,bsse_kj_mol:bsse*kjMolPerEh}
}
function level(i,[ab,a,b,ag,bg]) {
  const functions=i?[57,14,43,57,57]:[33,9,24,33,33]
  const aIds=[2],bIds=[1,3,4]
  const points=['AB','A','B','A_ghost_B','B_ghost_A'].map((key,j)=>({
    key,basis:bases[i],active:[[1,2,3,4],aIds,bIds,aIds,bIds][j],ghost:[[],[],[],bIds,aIds][j],charge:[1,1,0,1,0][j],multiplicity:1,electrons:[12,2,10,2,10][j],basis_functions:functions[j],
    converged:true,cycles:7,energy_eh:[ab,a,b,ag,bg][j]
  }))
  return {basis:bases[i],points,...metrics(ab-a-b,ab-ag-bg)}
}
async function fixture() {
  const s={id:'s1',format:'xyz',role:'complex',charge:1,multiplicity:1,fragments:[],
    name:'<x>',text:'4\n<a>\nO 0 0 0\nLi 0 -1.95 0\nH .757 .586 0\nH -.757 .586 0\n'}
  const atoms=[['O',0,0],['Li',0,-1.95],['H',.757,.586],['H',-.757,.586]].map(([element,x,y])=>({element,x,y,z:0}))
  const groups=[{label:'Li⁺',atoms:[2],charge:1,multiplicity:1,electrons:2},
    {label:'其余全部',atoms:[1,3,4],charge:0,multiplicity:1,electrons:10}]
  const plan={id:liCpId,task:'pyscf-li-cp',method:'PBE0',basis:'def2-SVP',engines:['pyscf'],ready:true,
    system_ids:['s1'],cp_fragments:groups}
  const xyz=s.text.replace('<a>','prepared')
  const p={id:'local',systems:[s],structures:[{...s,atoms,xyz}],plans:[plan],selected_plan_id:liCpId,solvent:'气相'}
  const v={project_id:p.id,plan_id:liCpId,system_id:'s1',name:s.name,xyz:s.text,source_sha256:await digest(s.text),
    geometry_sha256:await digest(xyz),parent_input_sha256:'c'.repeat(64),input_sha256:'d'.repeat(64),atom_count:4,
    electrons:12,charge:1,multiplicity:1,method:'PBE0',basis:bases.join(' / '),bases:[...bases],reference:'RKS',
    medium:'gas',grid_level:3,conv_tol:1e-10,max_cycle:80,threads:1,timeout_seconds:5400,max_memory_mb:1024,
    scf_count:10,density_fitting:false,preview_id:'a'.repeat(32),expires_in:600,cp_fragments:structuredClone(groups),
    unit:'Angstrom',pyscf_version:'2.15.0',limitations:['<script>'],eh_to_kj_mol:kjMolPerEh}
  p.files=[['structures/s1/s1-original.xyz',v.source_sha256],['structures/s1/s1.xyz',v.geometry_sha256],
    [`inputs/${liCpId}/s1-pyscf-job.json`,v.parent_input_sha256]].map(([path,sha256],i)=>({path,sha256,scope:i===2?'plan':'structure',system_id:'s1'}))
  const preview={...v,available:false,detail:'<img>'}
  const a=level(0,[-83.05,-7,-76,-7.002,-76.003]),b=level(1,[-83.26,-7.1,-76.1,-7.101,-76.101])
  const delta=metrics(b.raw_eh-a.raw_eh,b.cp_eh-a.cp_eh)
  const header={run_id:run,created_at:'2026-01-01T12:00:00Z',status:'success',system_id:'s1',plan_id:liCpId,
    method:'PBE0',basis:v.basis,svp_cp_kj_mol:a.cp_kj_mol,tzvp_cp_kj_mol:b.cp_kj_mol,delta_cp_kj_mol:delta.cp_kj_mol}
  p.li_basis_runs=[header]
  const result={...v,...header,producer_version:'0.84.0',versions:{pyscf:'2.15.0'},levels:[a,b],delta}
  return {p,preview,result}
}

test('Li basis preview requires active gas CP groups; offline input has no run controls or filled consent',async()=>{
  const {p,preview:v}=await fixture()
  assert.match(liBasisEntry(p),/li_basisOpen/)
  await verifyLiBasis(p,v)
  const html=basisPreview(v,p)
  assert.doesNotMatch(html,/<(?:img|script|x|a)>|li_basisRun|lb-consent/)
  for(const re of [/10 次独立重算/,/90 分钟/,/def2-TZVP/,/双 ζ/,/三 ζ/,/下载输入 ZIP/,/当前不能运行/]) assert.match(html,re)
  const ready=basisPreview({...v,available:true},p)
  assert.match(ready,/lb-fragments/)
  assert.match(ready,/lb-consent/)
  assert.match(ready,/li_basisRun[^>]+disabled/)
  assert.doesNotMatch(ready,/ checked/)
  for(const edit of [q=>q.solvent='水',q=>q.plans[0].ready=false,q=>q.systems[0].charge=0,q=>q.structures[0].multiplicity=3,
    q=>q.structures[0].atoms[0].z=NaN,q=>q.selected_plan_id='li-pbe0-svp',q=>q.plans[0].cp_fragments[0].atoms=[1]]) {
    const q=structuredClone(p)
    edit(q)
    assert.equal(liBasisEntry(q),'')
    await assert.rejects(verifyLiBasis(q,v))
  }
})
test('Li basis preview rejects foreign input, re-used five-point job and changed geometry',async()=>{
  const {p,preview:v}=await fixture()
  for(const change of [{project_id:'another'},{plan_id:'li-pbe0-svp'},{basis:'def2-SVP'},{scf_count:5},
    {cp_fragments:v.cp_fragments.slice(0,1)},{pyscf_version:'2.14.0'},{threads:4},{expires_in:0},{timeout_seconds:600},
    {xyz:v.xyz+' '},{parent_input_sha256:v.input_sha256},{input_sha256:v.parent_input_sha256},{levels:[]}])
    await assert.rejects(verifyLiBasis(p,{...v,...change}),/核验/)
  for(const edit of [q=>q.files.pop(),q=>q.files.push(q.files[0]),q=>q.structures[0].xyz+=' ',q=>q.files[1].sha256='0'.repeat(64)]) {
    const q=structuredClone(p)
    edit(q)
    await assert.rejects(verifyLiBasis(q,v))
  }
})
test('Li basis view reconciles ten SCFs with same-run raw, CP, BSSE and signed TZVP minus SVP',async()=>{
  const {p,result:v}=await fixture()
  await verifyLiBasis(p,v,run)
  const html=basisViewer(v,p)
  assert.equal(html.match(/次 SCF 均收敛/g).length,2)
  assert.equal(html.match(/电子能（Eh）">/g).length,10)
  assert.match(html,/CP = 未校正 \+ BSSE/)
  assert.match(html,/TZVP 的 CP 值更低/)
  assert.match(html,/基函数从 33 个增加到 57 个/)
  assert.match(html,/不能证明基组已收敛/)
  assert.doesNotMatch(html,/<(?:script|x|a)>/)
  assert.match(liBasisHistory(p),/li_basisView/)
  assert.equal(liBasisHistory({...p,selected_plan_id:'li-pbe0-svp'}),'')
  for(const edit of [w=>w.producer_version='0.83.0',w=>w.run_id='123456789abc',w=>w.levels.reverse(),
    w=>w.levels[0].points.pop(),w=>w.levels[0].points.reverse(),w=>w.levels[0].points[2]=w.levels[1].points[2],
    w=>w.versions.pyscf='2.14.0',w=>w.levels[0].points[1].basis='def2-TZVP',
    w=>w.levels[1].points[3].ghost=[1,3],w=>w.levels[0].points[4].active=[4,3,1],
    w=>w.levels[1].points[0].cycles=0,w=>w.levels[1].points[4].converged=false,w=>w.levels[1].points[3].electrons++,
    w=>w.levels[0].points[4].basis_functions++,w=>w.levels[0].points[3].energy_eh+=1e-5,w=>w.levels[1].points[0].energy_eh=NaN,
    w=>w.levels[1].cp_eh+=1e-6,w=>w.levels[0].bsse_kj_mol*=-1,w=>w.delta.raw_eh*=-1,w=>w.delta.cp_kj_mol*=-1]) {
    const w=structuredClone(v)
    edit(w)
    await assert.rejects(verifyLiBasis(p,w,run),/核验/)
  }
  p.li_basis_runs.push(p.li_basis_runs[0])
  await assert.rejects(verifyLiBasis(p,v,run))
})
test('Li basis jobs and plan replacement protect existing batches independently of ordinary CP results',async()=>{
  const {p}=await fixture()
  const job={id:'b'.repeat(32),project_id:p.id,status:'running',li_basis_run_id:'a'.repeat(12)}
  verifyJob(p,job,null,'li_basis')
  assert.throws(()=>verifyJob(p,job,null,'frontier'))
  assert.throws(()=>verifyJob(p,{...job,li_basis_run_id:run},null,'li_basis'))
  assert.throws(()=>verifyJob(p,{...job,id:'c'.repeat(32)},job,'li_basis'))
  const target={id:'li-pbe0-svp'},counts={results:0,files:1,selected_literature:0,selected_bibliography:0,
    searches:0,reviews:0,curated:0,li_basis_runs:1}
  const view={plan_id:target.id,current_plan_id:p.selected_plan_id,preview_id:'ticket',requires_confirmation:true,counts}
  assert.match(switchPrompt(p,target,view,false),/换基组复算 1 批/)
  assert.throws(()=>switchPrompt(p,target,{...view,requires_confirmation:false},false),/换基组/)
  assert.throws(()=>switchPrompt(p,target,{...view,counts:{...counts,li_basis_runs:0}},false),/换基组/)
})

test('Li receiver binds the ten validated points to this digest, version, atom order and distance',async()=>{
  const {p,result}=await fixture()
  const atoms=p.structures[0].atoms.map((a,i)=>({...a,index:i+1}))
  const members=['job.json','geometry.xyz','done.json','run.txt','output.log','receipt.json','points.csv',
    'comparison.csv','summary.json','manifest.json','README.txt','NOTICE','LICENSE','software/ATTRIBUTION.txt',
    'software/CITATION.cff','software/MolWeave.ris','software/MolWeave.enw','software/MolWeave.bib']
  const hashes=Object.fromEntries(members.map(name=>[name,'e'.repeat(64)]))
  hashes['job.json']=result.input_sha256
  hashes['geometry.xyz']=result.geometry_sha256
  const request={hash:'a'.repeat(64),bytes:4567,expected:'a'.repeat(64),version:'0.85.0'}
  const data={sha256:request.hash,compared:true,bytes:request.bytes,version:request.version,commit:null,
    package_version:'0.84.0',preview_id:'b'.repeat(32),expires_in:600,kind:'li_basis',checked_count:18,file_count:19,
    result:{...result,task:'pyscf-li-basis',schema:'molweave.li-basis.v1'},warnings:['<script>'],
    atoms,hashes,lithium:2,distances:[{oxygen:1,distance_angstrom:1.95}]}
  const html=liReading(validateLiReceipt(data,request))
  assert.match(html,/不能据此证明作者/)
  assert.match(html,/CP 差值为/)
  assert.match(html,/&lt;script&gt;/)
  assert.doesNotMatch(html,/<script>|<x>|<a>| checked|http:|https:/)
  assert.match(html,/id="lr-download" disabled/)
  for(const edit of [x=>x.version='0.84.0',x=>x.package_version='0.85.1',x=>x.result.producer_version='0.85.0',
    x=>x.commit='not a commit',x=>x.compared=false,x=>x.sha256='9'.repeat(64),x=>x.bytes++,
    x=>x.expires_in=0,x=>x.preview_id='?',x=>x.file_count++,x=>delete x.hashes['NOTICE'],x=>x.hashes['job.json']=request.hash,
    x=>x.result.geometry_sha256=request.hash,x=>x.result.run_id='../../',x=>x.result.system_id='s2',
    x=>x.result.charge=0,x=>x.result.electrons++,x=>x.lithium=3,x=>x.atoms[0].index=2,x=>x.atoms[1].x+=1,
    x=>x.atoms[0].element='He',x=>x.atoms[2].y=NaN,x=>x.distances[0].oxygen=2,x=>x.distances[0].distance_angstrom=2,
    x=>x.distances=[],x=>x.result.cp_fragments.reverse(),x=>x.result.levels[0].points[3].ghost=[1,3],
    x=>x.result.levels[1].points[4].converged=false,x=>x.result.delta.cp_eh*=-1,x=>x.result.levels[1].points[0].energy_eh-=.01]) {
    const bad=structuredClone(data)
    edit(bad)
    assert.throws(()=>validateLiReceipt(bad,request),String(edit))
  }
  assert.throws(()=>validateLiReceipt(data,{...request,expected:'4'.repeat(64)}))
  assert.throws(()=>validateLiReceipt(data,{...request,expected:''}))
})
