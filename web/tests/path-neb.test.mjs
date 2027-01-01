import test from 'node:test'
import assert from 'node:assert/strict'
import neb from './path-neb.cjs'
import { validPlan, validJob, validResult } from '../assets/path-neb.js'
import { curve, frameValues, plan, resultView, progressLine } from '../assets/path-neb-view.js'
import { review } from '../assets/path-seed-view.js'
import { previewDeparture } from '../assets/preview-leave.js'

const atoms=Array.from('HOOH',(element,i)=>({element,index:i+1,x:i,y:.1*i,z:0}))
const seed={ready:true,kind:'xyz',method:'arc',direction:'negative',images:7,atoms_count:4,
  formula:'H2O2',atoms:[1,2,3,4],source_digest:'3'.repeat(64),
  frames:Array.from({length:7},(_,i)=>({index:i+1,atoms,dihedral_deg:20*i}))}
const result=neb.fixture(seed),{config}=result
const grant={preview_id:'a'.repeat(32),expires_in:600}
const prep={...grant,runnable:true,reason:'',config}
const task={task_id:'b'.repeat(32),status:'running',message:'<img src="">',
  progress:{phase:'neb',step:1,evaluations:7,max_force_ev_angstrom:.08}}

test('MW_WEB_PATH_NEB · retain geometry downloads for larger paths without offering a run',()=>{
  const v={...seed,turn_deg:-60,a:{atoms},warnings:[],limits:[],frames:seed.frames.map(f=>({...f,risks:[],warnings:[]}))}
  assert.match(review(v),/ps-neb-open/)
  const large=review({...v,atoms_count:13})
  assert.match(large,/ps-download/)
  assert.doesNotMatch(large,/ps-neb-open/)
})

test('MW_WEB_PATH_NEB · no launch control for missing engine, unsafe input or stale permission',()=>{
  assert.ok(validPlan(prep,seed))
  assert.ok(!validPlan(prep,{...seed,ready:false}))
  for(const change of [{expires_in:0},{preview_id:''},{runnable:false},{config:{...config,images:5}},
    {config:{...config,charge:1}},{config:{...config,fixed_endpoints:false}},{config:{...config,timeout_s:Infinity}}])
    assert.ok(!validPlan({...prep,...change},seed))
  const off={config,runnable:false,reason:'<script>',preview_id:null,expires_in:0}
  assert.ok(validPlan(off,seed))
  assert.doesNotMatch(plan(off,seed),/pn-start|<script>/)
  assert.match(plan(prep,seed),/pn-start[^>]+disabled/)
  assert.doesNotMatch(progressLine(task),/<img/)
  assert.ok(validJob(task,task.task_id,config))
  assert.ok(!validJob(task,'z'.repeat(32),config))
  assert.ok(!validJob({...task,progress:{...task.progress,evaluations:config.max_evaluations+1}},task.task_id,config))
})
test('MW_WEB_PATH_NEB · bind the initial images, fixed ends, signs, force units, convergence and source checksums',()=>{
  const ok=patch=>validResult({...grant,result:{...result,...patch}},seed,config)
  const change=(rows,idx,patch)=>rows.map((f,i)=>idx===i?{...f,...patch}:f)
  const moved=atoms.map(a=>({...a,y:a.y+.1}))
  assert.ok(ok({}))
  for(const bad of [
    {input_sha256:''},{log_sha256:null},{config:{...config,ci_ev_angstrom:.1}},
    {peak_index:1},{peak_index:3},{climb_index:3},{initial:result.initial.slice(1)},
    {peaks:[0]},{max_force_ev_angstrom:.1},{initial:change(result.initial,2,{atoms:moved})},
    {frames:change(result.frames,0,{atoms:moved})},{frames:change(result.frames,1,{atoms:atoms.slice().reverse()})},
    {frames:change(result.frames,1,{relative_b_kj_mol:999})},{frames:change(result.frames,3,{energy_eh:NaN})},
    {frames:change(result.frames,0,{true_max_ev_angstrom:.01})},{frames:change(result.frames,0,{band_max_ev_angstrom:0})},
    {forward_kj_mol:result.reverse_kj_mol},{reverse_kj_mol:null},{converged:false,reason:'step_limit'}
  ]) assert.ok(!ok(bad))
  const limit={converged:false,reason:'step_limit',climb_index:null,forward_kj_mol:null,reverse_kj_mol:null}
  assert.ok(ok(limit))
  const shown=resultView({...result,...limit,peaks:[2,4],warnings:['<img src=x>']},seed,600)
  assert.match(shown,/多峰/)
  assert.match(shown,/未收敛/)
  assert.doesNotMatch(shown,/A → B · 势垒候选|<img/)
  assert.match(frameValues(result,1,'frames'),/最大带力<\/small><b>—/)
  assert.notEqual(frameValues(result,3,'frames'),frameValues(result,3,'initial'))
})
test('MW_WEB_PATH_NEB · signed chart slots stay finite at zero span, very small or negative changes',()=>{
  for(const n of [5,7,9]) for(const scale of [0,-1,1e-13]) {
    const rows=Array.from({length:n},(_,i)=>({index:i+1,relative_a_kj_mol:scale*i}))
    const html=curve({initial:rows,frames:rows})
    assert.doesNotMatch(html,/NaN|Infinity|undefined|<script|href=/)
    assert.equal(html.match(/<polyline/g).length,2)
    assert.equal(html.match(/data-pn-slot/g).length,n)
    const y=Array.from(html.matchAll(/cy="([^"]+)"/g),m=>Number(m[1]))
    assert.equal(y.length,n*2)
    assert.deepEqual(y.slice(n),y.slice(0,n))
    assert.equal(Math.sign(y[0]-y[n-1]),Math.sign(scale))
  }
})
test('MW_WEB_PATH_NEB · departure can only retain a local one-ticket revocation',()=>{
  const lifecycle=previewDeparture(),base='/api/path-neb/',body=JSON.stringify({preview_id:grant.preview_id})
  assert.equal(lifecycle.keep(base+'revoke',body),false)
  lifecycle.hide(()=>{
    assert.ok(lifecycle.keep(base+'revoke',body))
    for(const name of ['start','cancel','prepare','review','status','download','revoke?x'])
      assert.ok(!lifecycle.keep(base+name,body))
    assert.ok(!lifecycle.keep(base+'revoke',JSON.stringify(grant)))
  })
  assert.ok(lifecycle.restore(true))
})
