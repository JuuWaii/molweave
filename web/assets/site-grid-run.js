// An ordered pair has two independent workflows. This controller never reads
// browser files. A local job is authorized by the server's local preview only.
import {$,btn,esc} from './ui.js'
import {sha} from './precision.js'
import {gridComparison} from './site-grid-compare.js'
import {gridResult,gridScope,gridStops,siteTime,validGrid} from './site-grid.js'

const archive='MolWeave-site-grid-local.zip'
const mismatch='本机批次与这次选择或原件不一致。请重新核对运行与 A、B 顺序。'
const expired='本次许可已过期，请重新读取并核对。'
const unknown='暂时无法确认任务状态。计算可能仍在本机进行，请重新读取，勿重复启动。'
const ticket=id=>typeof id==='string'&&/^[\w-]{32}$/.test(id)
const runId=id=>typeof id==='string'&&/^[a-f0-9]{12}$/.test(id)
const text=t=>typeof t==='string'&&t.length<=1024&&!/[\p{Cc}\p{Cf}]/u.test(t)
const count=n=>Number.isInteger(n)&&n>=0&&n<=8
const pending=j=>j.status==='queued'||j.status==='running'

export function validGridJob(job,projectId,v,previous=null) {
  return typeof job?.id==='string'&&/^[0-9a-f]{32}$/.test(job.id)&&job.project_id===projectId&&
    runId(job.site_grid_run_id)&&text(job.message)&&count(job.completed)&&
    (job.point===null||typeof job.point==='string'&&job.point===v.points[job.completed]?.folder)&&
    (pending(job)||job.status==='failed'||job.status==='success'&&job.completed===8)&&
    (!previous||job.id===previous.id&&job.site_grid_run_id===previous.site_grid_run_id&&
      job.completed>=previous.completed&&!(previous.status==='running'&&job.status==='queued'))
}

function validRecord(r,v) {
  return runId(r?.id)&&r.batch_sha256===v.batch_sha256&&text(r.created_at)&&
    Number.isFinite(Date.parse(r.created_at))&&text(r.message)&&count(r.completed)&&
    r.failed_point===(v.points[r.completed]?.folder??null)&&(r.status==='failed'||r.status==='cancelled'||
      r.status==='success'&&r.completed===8&&r.failed_point===null)
}
export function validLocalPlan(v,original,projectId,portable=null) {
  const l=v?.local
  return validGrid(v,original)&&(!portable||v.preview_id!==portable.preview_id&&
    v.batch_sha256===portable.batch_sha256&&JSON.stringify(v.points)===JSON.stringify(portable.points)&&
    JSON.stringify(v.source)===JSON.stringify(portable.source))&&typeof l?.ready==='boolean'&&text(l.detail)&&l.threads===1&&
    l.point_seconds===600&&l.total_seconds===4800&&l.points===8&&l.max_batches===8&&l.reserve_mib===16&&
    Array.isArray(l.history)&&l.history.length<=l.max_batches&&l.history.every(r=>validRecord(r,v))&&
    new Set(l.history.map(r=>r.id)).size===l.history.length&&
    (l.active===null||!l.ready&&validGridJob(l.active,projectId,v)&&pending(l.active)&&
      !l.history.some(r=>r.id===l.active.site_grid_run_id))
}

export function validLocalResult(v,original,plan,id) {
  const r=v?.local
  const prior=plan.local.history.find(row=>row.id===id)
  return validGrid(v,original,plan)&&v.archive_sha256===null&&validRecord(r,v)&&r.id===id&&
    r.status==='success'&&sha(r.installation_sha256)&&sha(r.evidence_sha256)&&
    r.command==='cp2k -i input.inp'&&r.threads===plan.local.threads&&
    r.point_seconds===plan.local.point_seconds&&r.total_seconds===plan.local.total_seconds&&
    (!prior||prior.status==='success'&&prior.created_at===r.created_at)
}

const heading=r=>`本机批次 ${esc(r.id)} · ${esc(siteTime(r.created_at))}`
function record(r) {
  const status=r.status==='success'?'待复核':r.status==='cancelled'?'已取消':'未完成'
  return `<div class="sgr-record row between wrap">
    <div><b>${status} · ${r.completed}/8${r.failed_point?' · '+esc(r.failed_point):''}</b>
      <small>${heading(r)}</small>${r.status==='success'?'':`<small>${esc(r.message)}</small>`}</div>
    ${r.status==='success'?btn('sgrResult','重核原件','eye','outline',
      `data-grid-run="${esc(r.id)}" aria-label="重核本机批次 ${esc(r.id)} 的原件"`):''}
  </div>`
}

export function localPlan(v) {
  const l=v.local,ready=l.ready&&!l.active
  return `<div class="sg-core" id="sgr-plan">
    ${gridScope(v.source)}
    <section id="sgr-history">
      <b>本机历史 · ${l.history.length} 批</b>
      <small>只列原运行 ${esc(v.source.run_id)} 下同一顺序的 A、B。交换后请切回原顺序查找。无引擎也能重核已存原件。</small>
      ${l.history.map(record).join('')}
    </section>
    <div class="sgr-about">
      <b>${ready?'本机计算 8 点':'当前不能新开本机任务'}</b>
      <small>${esc(l.detail)}${ready?'':' 可点「便携输入与外部回传」下载任务，在其他机器运行后交回原件。'}</small>
    </div>
    ${gridStops(v)}
    <small>按 CUTOFF / REL_CUTOFF（Ry）列出。用项目原件重建输入，固定几何与方法，含基准 a 在内逐点重算。串行单线程，每点最多 ${l.point_seconds} 秒，整批 ${l.total_seconds/60} 分钟。每点临时区上限 512 MiB。</small>
    <small>原项目目录另存输入、日志、标准错误与回执，可能含坐标和本机信息。每批最多 ${l.reserve_mib} MiB，最多 ${l.max_batches} 批，不加入常规报告。失败或取消只留诊断。</small>
    ${ready?`<div class="sgr-authorize">
      <label class="check"><input type="checkbox" id="sgr-consent">我同意本次在本机运行 8 个 CP2K 单点，保存原件供复核。</label>
      ${btn('sgrStart','启动本批计算','play','primary','id="sgr-start" disabled')}
    </div>`:''}
  </div>`
}

function progress(v) {
  return `<section id="sgr-progress" class="sg-core">
    ${gridScope(v.source)}
    <div role="status"><strong id="sgr-count">正在确认本机任务…</strong>
      <progress value="0" max="8" aria-label="已核对的单点数"></progress>
      <small id="sgr-detail"></small></div>
    <p>离开本页只会停止查看。服务运行期间，任务仍可继续。若要停止计算，请先请求取消并等候确认。</p>
    <small>再次打开同一项目、原运行和同序 A、B，即可在这里查看进度或重核历史。</small>
    <div class="row between wrap">
      <span id="sgr-stop-note" role="status"></span>
      ${btn('sgrCancel','请求取消本批','','outline danger','id="sgr-cancel" disabled')}
    </div>
  </section>`
}

export function localResult(v) {
  return `<div class="sg-core" id="sgr-result">
    <div class="sgr-about row between wrap">
      <div><b>本机受控 · 8 点原件已重核</b><small>${heading(v.local)}</small></div>
      ${btn('sgrCompare','比较两种方法的网格变化','layers','outline','id="sgr-compare"')}
    </div>
    <section id="sgr-comparison" class="sg-core" hidden></section>
    <div class="sg-core" id="sgr-single">
      ${gridResult(v,true)}
      <small>本机原件 SHA-256 ${esc(v.local.evidence_sha256)}</small>
      <small>关闭或刷新后，可从本机历史重新核对。下载会再次核对本机原件。复核表包含读数、来源和摘要，不含坐标或原始日志。</small>
      <div class="row between wrap">
        ${btn('sgrReload','返回本机历史','history','outline')}
        ${btn('sgrDownload','重核并下载复核 ZIP','download','primary','id="sgr-download"')}
      </div>
    </div>
  </div>`
}

export function localGridController({output,api,path,downloadPath,query,original,projectId,projects=[],portable,current,back,switchMode}) {
  output.innerHTML=`<section id="site-grid">
    <div class="row between wrap">
      ${btn('sgrPortable','便携输入与外部回传','back','text','id="sgr-portable"')}
      ${btn('sgBack','返回位点选择','','text')}
    </div>
    <div id="sgr-status" role="status" tabindex="-1" hidden></div>
    <div id="sgr-body" class="sg-core"></div>
  </section>`
  const root=$('#site-grid',output),status=$('#sgr-status',root),body=$('#sgr-body',root)
  const find=id=>$('#sgr-'+id,root)
  const revoke=id=>{if(ticket(id)) api(path+'local-revoke',{preview_id:id}).catch(()=>{})}
  let op,plan,lease,until,timer,comparison,verified
  const live=t=>op===t&&root.isConnected
  function clear() {
    clearTimeout(timer)
    comparison?.destroy()
    comparison=verified=null
    op?.abort()
    revoke(lease?.preview_id)
    op=lease=plan=null
    body.replaceChildren()
    body.removeAttribute('aria-busy')
  }
  function notice(message='',error=false) {
    status.hidden=!message
    status.textContent=message
    status.classList.toggle('site-error',error)
  }
  function show(html) {
    body.innerHTML=html
    body.removeAttribute('aria-busy')
    const target=$('h3',body)||status
    target.focus({preventScroll:true})
    root.scrollIntoView({block:'start'})
  }
  function fail(message) {
    clear()
    notice(message,true)
    show(btn('sgrReload','重新读取本机批次','history','outline','id="sgr-reload"'))
  }
  function begin(message) {
    const t=op=new AbortController()
    notice(message)
    body.setAttribute('aria-busy','true')
    return t
  }
  // Never let the 10-minute authorization timer interrupt an accepted job.
  function authorize(v,start) {
    lease=v
    until=start+v.expires_in*1000
    if(until<=Date.now()) {fail(expired);return false}
    timer=setTimeout(()=>fail(expired),until-Date.now())
    return true
  }
  function errorMessage(e) {
    return [403,404,409,413,422,429].includes(e.httpStatus)?e.message:
      '本机服务未完成核对。请检查连接与项目原件，重新读取本机批次。'
  }
  async function inspect(id=null,diagnosis='') {
    if(!current()) return fail(mismatch)
    const previous=plan
    clear()
    const start=Date.now(),t=begin(id?'正在重读八份输入、原日志与回执…':'正在检查本机条件与已存批次…')
    let v
    try {
      v=id?await api(path+'result',{...query,site_grid_run_id:id}):await api(path+'local',query)
      if(!live(t)) return revoke(v?.preview_id)
      if(!current()||!(id?validLocalResult(v,original,previous,id):validLocalPlan(v,original,projectId,portable))) {
        revoke(v?.preview_id)
        return fail(mismatch)
      }
      notice(diagnosis,Boolean(diagnosis))
      plan=id?previous:v
      if(!id&&v.local.active) {
        revoke(v.preview_id)
        op=null
        return monitor(v.local.active)
      }
      if(!authorize(v,start)) return
      if(id) verified=v
      show(id?localResult(v):localPlan(v))
      if(diagnosis) status.focus()
      op=null
    } catch(e) {
      if(!live(t)) return
      revoke(v?.preview_id)
      fail(errorMessage(e))
    }
  }
  async function cancel(button) {
    const t=op,job=t?.job
    if(!job||!pending(job)||button.disabled||!current()) return
    button.disabled=true
    const note=find('stop-note')
    note.textContent='正在请求取消…'
    try {
      const reply=await api(path+'cancel',{job_id:job.id,plan_id:query.plan_id,run_id:query.run_id})
      if(!live(t)||!current()||!note.isConnected) return
      if(!validGridJob(reply,projectId,plan,job)) throw Error()
      note.textContent='已请求取消，等待清理和最终状态。'
    } catch(e) {
      if(!live(t)||!current()||!note.isConnected) return
      note.textContent=(e.httpStatus===409?e.message:'未能确认取消。')+' 继续查询原任务。'
      button.disabled=false
    }
  }
  async function monitor(active=null) {
    if(op||!current()||!plan) return
    if(!active&&(!plan.local.ready||lease!==plan||!find('consent')?.checked||find('start').disabled)) return
    if(!active&&Date.now()>=until) return fail(expired)
    const t=begin()
    t.running=true
    clearTimeout(timer)
    show(progress(plan))
    try {
      let job=active||await api(path+'run',{...query,preview_id:plan.preview_id,consent:true})
      if(!live(t)) return
      if(!current()||!validGridJob(job,projectId,plan)) return fail(unknown)
      // Acknowledged jobs have already consumed the launch permission.
      lease=null
      const button=find('cancel')
      button.disabled=false
      while(pending(job)) {
        t.job=job
        const label=job.status==='queued'?'等待本机执行':'本机计算中'
        const point=plan.points.find(p=>p.folder===job.point)
        const message=`${label} · 已完成 ${job.completed}/8${point?` · ${point.folder}（${point.role}）`:''}`
        if(find('count').textContent!==message) {
          find('count').textContent=message
          $('progress',body).value=job.completed
        }
        if(find('detail').textContent!==job.message) find('detail').textContent=job.message
        await new Promise(resolve=>setTimeout(resolve,800))
        if(!live(t)) return
        if(!current()) return fail(mismatch)
        // An unresponsive service is not a completed or cancelled batch.
        const timeout=setTimeout(()=>t.abort(),15000)
        try {job=await api('/api/jobs/'+job.id,undefined,false,t.signal)}
        finally {clearTimeout(timeout)}
        if(!live(t)) return
        if(!current()||!validGridJob(job,projectId,plan,t.job)) return fail(unknown)
      }
      if(job.status==='success') return inspect(job.site_grid_run_id)
      return inspect(null,(job.message||'本批未完成。')+' 不展示部分差值，请查看本机历史。')
    } catch(e) {
      if(!live(t)) return
      fail(!t.job&&[403,409,422,429].includes(e.httpStatus)?e.message:unknown)
    }
  }
  async function download() {
    if(op||!current()||!lease?.receipt_sha256) return
    if(Date.now()>=until) return fail(expired)
    const t=begin('正在重核原件与导出范围…')
    const button=find('download')
    button.disabled=true
    try {
      const data={...query,site_grid_run_id:lease.local.id,preview_id:lease.preview_id,consent:true}
      const blob=await api(path+'review',data,{attachment:archive},t.signal)
      if(!live(t)) return
      const sig=new Uint8Array(await blob.slice(0,4).arrayBuffer())
      if(!live(t)) return
      if(!current()||sig.join(',')!=='80,75,3,4') return fail(mismatch)
      if(Date.now()>=until) return fail(expired)
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,archive)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      lease=op=null
      body.removeAttribute('aria-busy')
      button.remove()
      notice('已请求下载。再次下载请从本机历史重新核对。')
      status.focus()
    } catch(e) {
      if(live(t)) fail(errorMessage(e))
    }
  }
  function compare() {
    if(op||comparison||!verified||!current()) return
    const trigger=find('compare'),panel=find('comparison'),single=find('single')
    trigger.hidden=single.hidden=true
    panel.hidden=false
    notice()
    comparison=gridComparison({root:panel,local:verified,query,projectId,projects,api,path,downloadPath,current,
      back(){
        comparison.destroy()
        comparison=null
        panel.hidden=true
        trigger.hidden=single.hidden=false
        trigger.focus()
      }})
  }
  body.onchange=e=>{
    if(e.target===find('consent')&&lease===plan&&!op) find('start').disabled=!e.target.checked
  }
  root.onclick=e=>{
    const b=e.target.closest('button')
    if(!b||b.disabled) return
    e.stopPropagation()
    switch(b.dataset.act) {
      case 'sgBack':return back()
      case 'sgrPortable':return switchMode()
      case 'sgrCancel':return cancel(b)
      case 'sgrStart':return monitor()
      case 'sgrReload':return inspect()
      case 'sgrCompare':return compare()
      case 'sgrDownload':return download()
      case 'sgrResult':
        if(!op&&lease===plan&&plan?.local.history.some(r=>r.id===b.dataset.gridRun&&r.status==='success')) {
          if(Date.now()>=until) return fail(expired)
          return inspect(b.dataset.gridRun)
        }
    }
  }
  return {start:()=>inspect(),destroy:clear,get running(){return Boolean(op?.running)}}
}
