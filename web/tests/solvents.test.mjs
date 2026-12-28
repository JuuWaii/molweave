// Synthetic UI data. Actual tblite integration is opt-in in solvents.cjs.
import assert from 'node:assert/strict'
import test from 'node:test'
import { draftXYZ } from '../assets/scene.js'
import { digest, kjMolPerEh } from '../assets/precision.js'
import { switchPrompt } from '../assets/switch.js'
import { mediaJob, mediaQuery, verifyMedia } from '../assets/solvents.js'
import { validOrder, changeOrder, energyView, picker, previewHTML, resultsHTML,
  solventEntry, solventHistory, pointHTML, chart, valuesHTML } from '../assets/solvent-view.js'

const labels={water:'水',acetonitrile:'乙腈',dmso:'二甲基亚砜',acetone:'丙酮',thf:'四氢呋喃',
  methanol:'甲醇',ethanol:'乙醇',toluene:'甲苯'}
const boot={alpb_solvents:labels,version:'0.52.0'}
const order=['acetone','water']
const plan={id:'xtb-alpb',ready:true,method:'GFN2-xTB',basis:'内置参数化原子轨道',
  convention:'gsolv',engines:['xtb-alpb'],solvent:'acetonitrile',solvent_zh:'乙腈'}
const xyz='3\nTEST water\nO 0 0 0\nH 1 0 0\nH 0 1 0\n'
const run_id='a'.repeat(32),plan_id=plan.id,updated_at='2025-01-01T09:00:00Z'
const system={id:'s1',name:'<input> 测试水',text:xyz,charge:0,multiplicity:1}
const hash=await digest(xyz)
function fixture() {
  const p={id:'demo',systems:[system],structures:[{...draftXYZ(xyz),xyz,id:'s1'}],plans:[plan],selected_plan_id:plan_id,updated_at}
  const q=mediaQuery(p,boot,order)
  const s={...q,project_id:p.id,run_id,engine:'xtb-media',system_id:system.id,system_name:system.name,
    project_solvent:plan.solvent,media:['gas',...order],point_count:3,atom_count:3,charge:0,multiplicity:1,
    method:plan.method,basis:plan.basis,convention:plan.convention,accuracy:.1,max_iter:250,electronic_temperature_k:300,
    threads:1,timeout:600,xyz,sha256:hash,source_sha256:hash,version:boot.version,tblite_version:'0.8.0',
    input_sha256:{gas:'1'.repeat(64),acetone:'2'.repeat(64),water:'3'.repeat(64)},warnings:['模拟数据']}
  const pre={...s,ready:true,preview_id:'v'.repeat(32),expires_in:600}
  const h={run_id,engine:s.engine,plan_id,solvents:order,media:s.media,point_count:3,system_id:'s1',
    status:'success',complete:true,completed:3,started_at:updated_at,sha256:hash,message:'模拟'}
  const v={...s,...h,versions:{python:'3.11',numpy:'2',tblite:'0.8.0'},kj_per_mol:kjMolPerEh,
    points:[-10,-10.125,-9.875].map((energy_eh,i)=>({medium:s.media[i],status:'success',message:'模拟数据',
      energy_eh,delta_eh:energy_eh+10,delta_kj_mol:(energy_eh+10)*kjMolPerEh,max_force_eh_bohr:.1,
      max_force_atom:1,atomic_charges_e:[-.6,.3,.3],force_vectors_au:[[.1,0,0],[0,0,0],[0,0,0]]}))}
  const saved={...p,media_runs:[h]}
  return {p,q,pre,h,v,saved,r:{plan_id,run_id,updated_at}}
}

test('only the ready pair route offers a separate batch, gas is not a solvent and the existing medium need not be chosen',()=>{
  const {p,q}=fixture()
  assert.match(solventEntry(p,boot),/solventOpen/)
  assert.equal(solventEntry({...p,selected_plan_id:'xtb-gfn2'},boot),'')
  assert.equal(solventEntry({...p,plans:[{...plan,ready:false}]},boot),'')
  assert.equal(solventHistory(p,boot),'')
  assert.deepEqual(q,{plan_id,updated_at,solvents:order})
  assert.equal(plan.solvent,'acetonitrile')
  for(const bad of [[],['water'],['gas','water'],['water','water'],['water','THF'],['water',null],
    ['water','__proto__'],['acetone','methanol ',...Object.keys(labels)],'water',null]) assert.throws(()=>mediaQuery(p,boot,bad))
  const all=Object.keys(labels)
  assert.ok(validOrder(labels,all))
  assert.ok(!validOrder({...labels,dmso:''},all))
  assert.throws(()=>mediaQuery({...p,systems:[{...system,multiplicity:2}]},boot,order))
  assert.throws(()=>mediaQuery({...p,structures:[{...p.structures[0],periodic:true}]},boot,order))
  assert.throws(()=>mediaQuery({...p,updated_at:undefined},boot,order))
  assert.match(picker(labels,all),/共 9 次单点/)
  assert.equal(changeOrder(labels,order,'acetone',-1),undefined)
  assert.equal(changeOrder(labels,order,'water',1),undefined)
  assert.deepEqual(changeOrder(labels,order,'water',-1),['water','acetone'])
  assert.deepEqual(changeOrder(labels,order,'water'),['acetone'])
  assert.deepEqual(changeOrder(labels,order,'dmso'),[...order,'dmso'])
  assert.deepEqual(order,['acetone','water'])
})

test('preview binds the current revision, XYZ bytes, point fingerprints, budget, versions and exact order',async()=>{
  const {p,pre,q,saved}=fixture()
  const g=await verifyMedia(p,boot,q,pre)
  assert.equal(g.atoms.length,3)
  const html=previewHTML(labels,pre)
  assert.match(html,/sv-consent/)
  assert.match(html,/&lt;input&gt;/)
  assert.doesNotMatch(previewHTML(labels,{...pre,ready:false}),/sv-consent|solventRun/)
  for(const patch of [
    {timeout:601},{threads:2},{charge:1},{multiplicity:3},{atom_count:2},{project_id:'other'},{plan_id:'xtb-gfn2'},
    {system_id:'s2'},{updated_at:'changed'},{project_solvent:'water'},{accuracy:1},{max_iter:100},
    {electronic_temperature_k:301},{tblite_version:'0.9.0'},{version:'old'},{convention:'reference'},
    {solvents:order.slice().reverse()},{media:[...order,'gas']},{point_count:2},{engine:'xtb-alpb'},
    {xyz:xyz+' '},{source_sha256:'a'.repeat(64)},{sha256:'b'.repeat(64)},{input_sha256:{}},
    {input_sha256:{...pre.input_sha256,acetone:pre.input_sha256.water}},
    {expires_in:-1},{expires_in:601},{preview_id:''},{run_id:'x'},{ready:1}
  ]) await assert.rejects(verifyMedia(p,boot,q,{...pre,...patch}),undefined,JSON.stringify(patch))
  await assert.rejects(verifyMedia(saved,boot,q,pre))
})

test('change reference on original totals with a shared graph scale, preserve signs, tiny differences, original order and gas column',()=>{
  const {p,v}=fixture()
  const rows=energyView(v.points,0),r=energyView(v.points,1)
  assert.deepEqual(rows.map(x=>x.delta),[0,-.125*kjMolPerEh,.125*kjMolPerEh])
  assert.deepEqual(r.map(x=>x.delta),[.125*kjMolPerEh,0,.25*kjMolPerEh])
  assert.deepEqual(rows.map(x=>x.gas),r.map(x=>x.gas))
  assert.deepEqual(r.map(x=>x.width),[25,0,50])
  assert.ok(energyView([-10,-10,-10].map(energy_eh=>({energy_eh})),0).every(x=>x.width===0))
  assert.equal(energyView(v.points,4),null)
  assert.equal(energyView(v.points.slice(1),0),null)
  assert.equal(energyView([...v.points,{energy_eh:null}],0),null)
  assert.equal(energyView([...v.points,{energy_eh:Infinity}],0),null)
  const html=chart(labels,v.media,v.points,1,0)
  assert.match(html,/相对丙酮/)
  assert.match(html,/参照 · 0/)
  assert.match(valuesHTML(labels,v,1,0),/相对气相/)
  assert.match(pointHTML(labels,v,1,0,p.structures[0].atoms),/气相 − 丙酮/)
  v.points[1].energy_eh=v.points[0].energy_eh-1e-12
  assert.match(chart(labels,v.media,v.points,0,1),/-[0-9.]+e-/)
})

test('selected archive is rechecked against its own header, force norm, charges, gas reference and ordered totals',async()=>{
  for(const modify of [
    x=>x.v.points[1].energy_eh=null,x=>x.v.points[0].delta_kj_mol=.01,x=>x.v.points[1].delta_eh=-1,
    x=>x.v.points[2].max_force_atom=3,x=>x.v.points[1].atomic_charges_e=[0,0,1],
    x=>x.v.versions.tblite='old',x=>x.v.points.reverse(),x=>x.v.points.pop(),x=>x.v.kj_per_mol=1,
    x=>x.v.run_id='0'.repeat(32),x=>x.saved.media_runs.push(x.h),x=>x.h.started_at='changed',
    x=>x.h.sha256='b'.repeat(64),x=>x.v.completed=1,x=>x.v.complete=false,
    x=>x.v.points[1].force_vectors_au[0]=[0,0,0]
  ]){
    const f=fixture()
    await verifyMedia(f.saved,boot,f.r,f.v)
    modify(f)
    await assert.rejects(verifyMedia(f.saved,boot,f.r,f.v),undefined,String(modify))
  }
})

test('incomplete and cancelled batches remain diagnostics only even with successful point data',async()=>{
  for(const status of ['failed','cancelled']) {
    const {saved,v,h,r}=fixture()
    const stop={status,completed:1,complete:false}
    Object.assign(v,stop)
    Object.assign(h,stop)
    for(const [i,p] of v.points.entries()) {
      p.delta_eh=p.delta_kj_mol=null
      if(i) Object.assign(p,{status:i===1?status:'skipped',energy_eh:null,max_force_atom:null,max_force_eh_bohr:null,
        force_vectors_au:null,atomic_charges_e:null})
    }
    await verifyMedia(saved,boot,r,v)
    const html=resultsHTML(labels,v)
    assert.doesNotMatch(html,/sv-reference|sv-chart|sv-values|solventRun|sv-consent/)
    assert.match(html,/未执行/)
    assert.match(html,/诊断 ZIP/)
    v.points[1].energy_eh=0
    await assert.rejects(verifyMedia(saved,boot,r,v))
    v.points[1].energy_eh=null
    v.points[0].delta_kj_mol=0
    await assert.rejects(verifyMedia(saved,boot,r,v))
  }
})

test('check acknowledged job identity and warn before clearing multi-medium history; previous pair-only projects still open',()=>{
  const {p,h,saved}=fixture()
  const j={id:'b'.repeat(32),project_id:p.id,media_run_id:run_id,status:'queued'}
  assert.ok(mediaJob(j,p,run_id))
  for(const patch of [{status:'other'},{id:'c'.repeat(32)},{project_id:'other'},{media_run_id:'c'.repeat(32)}])
    assert.ok(!mediaJob({...j,...patch},p,run_id,j))
  const v={preview_id:'test',plan_id:'other',current_plan_id:plan.id,requires_confirmation:true,warnings:[],
    counts:{results:0,files:2,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,media_runs:1}}
  assert.match(switchPrompt(saved,{id:'other'},v,false),/多介质对照 1 批/)
  assert.throws(()=>switchPrompt(saved,{id:'other'},{...v,requires_confirmation:false},false))
  assert.match(solventHistory(saved,boot),/solventView/)
  assert.match(solventHistory({...saved,media_runs:[h,{...h,run_id:'f'.repeat(32)}]},boot),/较早批次/)
  assert.doesNotMatch(solventHistory({...saved,media_runs:[h,h]},boot),/solventView/)
  assert.equal(solventHistory({...saved,selected_plan_id:'other'},boot),'')
  assert.throws(()=>switchPrompt(p,{id:'other'},v,false))
  delete v.counts.media_runs
  assert.doesNotMatch(switchPrompt(p,{id:'other'},v,false),/多介质对照/)
})
