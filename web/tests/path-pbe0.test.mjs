import test from 'node:test'
import assert from 'node:assert/strict'
import {validJob,validPlan,validReview} from '../assets/path-pbe0-data.js'
import {intro,plan,result} from '../assets/path-pbe0-view.js'
import {replayView} from '../assets/path-replay-view.js'
import {previewDeparture} from '../assets/preview-leave.js'
import {exchangeZip} from '../assets/path-exchange.js'
import exchange from './path-exchange.cjs'
import example from './path-pbe0.cjs'

const raw=Buffer.from('synthetic UI only')
const replay=order=>exchange.fixture(raw,order)
const checked=replay('BA')
const p=example.plan(checked)
const other='0'.repeat(64)

test('no preview or grant on read, uncertain endpoints keep the original viewers',()=>{
  for(const [order,issue] of [[null,''],['AB','negative'],['BA','soft']]) {
    const v=exchange.fixture(raw,order,issue)
    assert.doesNotMatch(replayView(v),/pp-open|pp-start|pp-prepare|px-save/)
    assert.match(replayView(v),/pr-save.*pm-|pr-save.*pr-frequencies/s)
    assert.equal(validPlan(p,v),false)
  }
  const html=replayView(checked)
  assert.match(html,/px-open.*pp-open/s)
  assert.doesNotMatch(html,/pp-start|pp-consent|pp-share/)
  assert.match(intro(),/60 电子.*144.*300.*确认前不计算/s)
  const blocked=example.plan(checked,1,false)
  assert.ok(validPlan(blocked,checked))
  assert.doesNotMatch(plan(blocked),/pp-start|pp-consent/)
  assert.match(plan(blocked),/PySCF.*MOLWEAVE_PYSCF_PYTHON/s)
  assert.equal(validPlan({...blocked,task_id:p.task_id},checked),false)
})

test('pbe0 preview is locked to replay, actual ordered endpoints, version and settings',()=>{
  for(const order of ['AB','BA']) for(const version of ['0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0','0.130.0']) {
    const v=replay(order)
    v.package_version=version
    const plan=example.plan(v)
    assert.ok(validPlan(plan,v))
    assert.ok(validReview(example.fixture(plan),plan))
  }
  for(const mutate of [
    x=>x.sha256=other,x=>x.descent_zip_sha256=other,x=>x.assignment='AB',x=>x.task_id=x.preview_id,
    x=>x.package_version='0.125.0',x=>x.expires_in=601,x=>x.expires_in=0,x=>x.frames.pop(),
    x=>x.frames.reverse(),x=>x.frames[1].image++,x=>x.frames[2].sign=1,x=>x.frames[0].step++,
    x=>x.config.basis='def2-SVP',x=>x.config.medium='solvent',x=>x.config.charge=1,x=>x.config.grid_level=1,
    x=>x.config.max_seconds++,x=>x.config.total_seconds++,x=>x.config.conv_tol*=10,x=>x.config.threads++,
    x=>x.config.basis_functions=145,x=>x.config.electrons=62,x=>x.config.density_fitting=true,
    x=>x.config.symmetry=true,x=>x.config.cart=true,x=>x.config.dispersion=true,x=>x.config.pyscf_version='x'
  ]) {
    const value=structuredClone(p)
    mutate(value)
    assert.equal(validPlan(value,checked),false,String(mutate))
  }
})

test('only the current three converged jobs may be read, never a partial result or the start ticket',()=>{
  const j={sha256:p.sha256,task_id:p.task_id,status:'running',message:'test',progress:{phase:'peak',completed:1}}
  assert.ok(validJob(j,p))
  for(const fields of [{task_id:p.preview_id},{sha256:other},{status:'succeeded'},{progress:{phase:'bad',completed:1}}])
    assert.equal(validJob({...j,...fields},p),false)
  for(const mutate of [
    x=>x.preview_id=p.preview_id,x=>x.task_id=p.preview_id,x=>x.sha256=other,x=>x.expires_in=0,
    x=>x.result.package_version='0.125.0',x=>x.result.descent_zip_sha256=other,x=>x.result.frames.pop(),
    x=>x.result.frames[2].role='peak',x=>x.result.frames[1].converged=false,x=>x.result.frames[1].trace_ds++,
    x=>x.result.frames[1].scf_history_eh.pop(),x=>x.result.frames[2].cycles=81,x=>x.result.frames[1].xyz_sha256='bad',
    x=>x.result.frames[0].energy_eh++,x=>x.result.frames[2].pbe0_eh=Infinity,x=>x.result.frames[1].pbe0_kj_mol*=-1,
    x=>x.result.frames[0].xtb_kj_mol++,x=>x.result.frames[2].shift_kj_mol*=-1,x=>x.result.xtb_order.reverse(),
    x=>x.result.pbe0_order[0]=x.result.pbe0_order[1],x=>x.result.versions.pyscf='X',x=>x.result.config.grid_level=1
  ]) {
    const value=structuredClone(example.fixture(p))
    mutate(value)
    assert.equal(validReview(value,p),false,String(mutate))
  }
})

test('separate zero points, sign change, near-ties, zero span and raw energies',()=>{
  for(const [energies,caption] of [
    [[-2,-1.96,-1.97],'排序相同'],[[-2,-1.96,-2.01],'排序改变'],
    [[-2,-1.96,-2-1e-10],'小于 1 kJ/mol'],[[-2,-2,-2],'小于 1 kJ/mol']
  ]) {
    const x=example.fixture(p,energies)
    assert.ok(validReview(x,p))
    x.result.warnings=['<script>']
    const view=result(x)
    assert.ok(view.includes(caption))
    assert.match(view,/同方法的 A.*kJ\/mol.*PBE0 相对值.*Eh.*pp-share.*pp-save[^>]*disabled/s)
    assert.doesNotMatch(view,/NaN|Infinity|<script>/)
    for(const n of energies) assert.ok(view.includes(n+' Eh'))
  }
})

test('only task-bound forget may be sent during pagehide, ZIP endpoints cannot substitute for each other',async()=>{
  const path='/api/path-pbe0/',q=JSON.stringify({task_id:p.task_id,sha256:p.sha256})
  const d=previewDeparture()
  assert.ok(!d.keep(path+'forget',q))
  d.hide(()=>{
    assert.ok(d.keep(path+'forget',q))
    for(const action of ['prepare','review','status','start','cancel','download','forget?','forget/'])
      assert.ok(!d.keep(path+action,q))
    for(const body of [q.slice(0,-1),q+' ',q.replace('task_id','preview_id'),q.replace('sha256','name')])
      assert.ok(!d.keep(path+'forget',body))
  })
  const h=exchange.headers(raw,Buffer.alloc(200))
  let count=0
  const response={status:200,headers:new Headers(h),blob:()=>{count++}}
  await assert.rejects(exchangeZip(response,p.sha256,new AbortController().signal,true))
  response.headers.set('Content-Disposition','attachment; filename="MW-path-PBE0.zip"')
  await assert.rejects(exchangeZip(response,p.sha256,new AbortController().signal))
  response.headers.set('Content-Length',String(2**21+1))
  await assert.rejects(exchangeZip(response,p.sha256,new AbortController().signal,true))
  assert.equal(count,0)
})
