import test from 'node:test'
import assert from 'node:assert/strict'
import {gridExample,hash} from './site-report-fixture.mjs'
import {gridPlan,gridResult} from '../assets/site-grid.js'
import {validLocalPlan,validGridJob,validLocalResult,localResult,localPlan} from '../assets/site-grid-run.js'

const check=(name,f)=>test('MW_WEB_SITE_GRID_RUN · '+name,f)
const pid='a'.repeat(32),id='c'.repeat(12)
const job={id:'f'.repeat(32),project_id:pid,site_grid_run_id:'d'.repeat(12),status:'running',
  point:'7bs1',completed:2,message:'正在计算'}
function example() {
  const {original,preview,result}=gridExample()
  const record={id,created_at:'2026-03-03T12:20:34.100+00:00',status:'success',completed:8,
    failed_point:null,message:'已保存',batch_sha256:preview.batch_sha256}
  const failed={...record,id:'b'.repeat(12),status:'failed',completed:2,failed_point:'7bs1',message:'<img src=x>'}
  preview.local={ready:true,detail:'可用 <script>',point_seconds:600,total_seconds:4800,threads:1,points:8,
    max_batches:8,reserve_mib:16,history:[record,failed],active:null}
  result.local={...record,installation_sha256:hash('f'),evidence_sha256:hash('a'),
    command:'cp2k -i input.inp',threads:1,point_seconds:600,total_seconds:4800}
  result.archive_sha256=null
  return {original,preview,result}
}

check('可见本机入口，计算、外部回传和无引擎历史互不代替',()=>{
  const {original,preview:v}=example()
  assert.match(gridPlan(v),/id="sgr-open"/)
  assert.ok(validLocalPlan(v,original,pid))
  const portable=gridExample().preview
  assert.ok(!validLocalPlan(v,original,pid,portable))
  portable.preview_id='e'.repeat(32)
  assert.ok(validLocalPlan(v,original,pid,portable))
  assert.ok(!validLocalPlan(v,original,pid,{...portable,batch_sha256:hash('f')}))
  portable.points[0].input_sha256=hash('a')
  assert.ok(!validLocalPlan(v,original,pid,portable))
  const html=localPlan(v)
  assert.match(html,/sgr-start" disabled/)
  assert.match(html,/单线程.*600 秒.*80 分钟/)
  assert.match(html,/16 MiB.*8 批/)
  assert.match(html,/7bs1/)
  assert.equal(html.match(/data-grid-run=/g).length,1)
  assert.doesNotMatch(html,/checked|<script|<img|cp2k -i|sg-file|data-grid-row/)
  v.local.ready=false
  assert.ok(validLocalPlan(v,original,pid))
  assert.doesNotMatch(localPlan(v),/sgr-start|sgr-consent/)
  assert.match(localPlan(v),/data-grid-run=/)
  for(const change of [{history:[...v.local.history,...v.local.history]},{total_seconds:4801},{point_seconds:300},
    {points:4},{threads:2},{ready:1},{active:job.id},{max_batches:9},{reserve_mib:32}])
    assert.ok(!validLocalPlan({...v,local:{...v.local,...change}},original,pid))
  for(const bad of [{status:'running'},{completed:7},{failed_point:'7as1'},{id:'x'},{created_at:'?'},
    {batch_sha256:hash('0')}]){
    const x=structuredClone(v)
    Object.assign(x.local.history[0],bad)
    assert.ok(!validLocalPlan(x,original,pid))
  }
})

check('任务身份、进度、回到同一次运行后继续查询，不放行串批或伪造成功',()=>{
  const {original,preview:v}=example()
  v.local.active=job
  assert.ok(!validLocalPlan(v,original,pid))
  v.local.ready=false
  assert.ok(validLocalPlan(v,original,pid))
  assert.doesNotMatch(localPlan(v),/sgr-start/)
  assert.ok(validGridJob(job,pid,v))
  assert.ok(validGridJob({...job,status:'failed'},pid,v,job))
  assert.ok(validGridJob({...job,status:'success',point:null,completed:8},pid,v,job))
  for(const bad of [{project_id:'other'},{id:'2'.repeat(32)},{site_grid_run_id:id},{point:'7bs4'},{point:'7bs2'},
    {point:'../input.inp'},{completed:0},{status:'queued'},{status:'success'},{status:'done'},{completed:9}])
    assert.ok(!validGridJob({...job,...bad},pid,v,job))
})

check('八点读回与授权范围逐项核对，方向、缺点、旧许可和外部来源不符即拒绝',()=>{
  const {original:o,preview:p,result:r}=example()
  assert.ok(validLocalResult(r,o,p,id))
  assert.ok(!validLocalResult(r,o,p,'e'.repeat(12)))
  const html=localResult(r)
  assert.match(html,/本机受控.*8 点/)
  assert.match(html,/安装摘要 f{64}/)
  assert.match(html,/sgr-download/)
  assert.doesNotMatch(html,/回传|sg-download|<img|href=|undefined|NaN/)
  assert.match(gridResult(r),/相对回传 a 的变化/)
  for(const change of [v=>v.local.status='cancelled',v=>v.local.completed=7,v=>v.local.id='e'.repeat(12),
    v=>v.local.batch_sha256=hash('f'),v=>v.local.created_at='2025-01-01T10:00:00.000+00:00',
    v=>delete v.local.evidence_sha256,v=>v.local.threads=2,v=>v.local.command='cp2k -i deck.inp',
    v=>delete v.local.installation_sha256,v=>v.preview_id=p.preview_id,v=>v.archive_sha256=hash('4'),
    v=>v.source.records.reverse(),v=>v.points[2].output_sha256='bad',v=>v.points.pop(),
    v=>v.rows[3].delta.exact_eh='0',v=>v.baseline_repeat.A.eh=0,v=>v.changes.reverse()]){
    const x=structuredClone(r)
    change(x)
    assert.ok(!validLocalResult(x,o,p,id),String(change))
  }
})
