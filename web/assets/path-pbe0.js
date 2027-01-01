import { $,esc } from './ui.js'
import { plain } from './end-replay.js'
import { fileHash } from './report-check.js'
import { exchangeZip } from './path-exchange.js'
import { token, validPlan, validJob, validReview } from './path-pbe0-data.js'
import { button, intro, plan, progress, result } from './path-pbe0-view.js'

const base='/api/path-pbe0/'
const stale='本次预览已过期，请重新预览。'
const invalid='记录、原件或计算条件与本次三点不一致，已清除本次任务。'
const failed=e=>plain(e.message)&&e.message||'本机服务未能完成核对。'

// One handle owns one source, from explicit preparation through review.
// Only the task identity and original digest survive into the JSON requests.
export function mountPathPbe0({root,reviewed,source,prepare,current,invalid:changed,api,downloadPath}) {
  const get=id=>$('#pp-'+id,root)
  const panel=get('panel')
  if(!panel) return
  const body=get('body')
  let active
  const live=t=>active===t&&panel.isConnected&&panel.open&&current()
  const query=p=>({task_id:p.task_id,sha256:reviewed.sha256})
  const forget=p=>{
    if(token(p?.task_id)&&p.sha256===reviewed.sha256) api(base+'forget',query(p)).catch(()=>{})
  }
  function drop() {
    const t=active
    active=null
    if(!t) return
    clearTimeout(t.timer)
    t.abort.abort()
    forget(t.plan)
  }
  function show(html,focus='title') {
    body.innerHTML=html
    const target=get(focus)
    if(target) {
      target.focus({preventScroll:true})
      target.scrollIntoView({block:'nearest'})
    }
  }
  function reset(message='') {
    drop()
    show((message?`<p id="pp-error" class="ps-risk" role="alert" tabindex="-1">${esc(message)}</p>`:'')+
      intro(),message?'error':'prepare')
  }
  function wait(title,html='') {
    show(`<h3 id="pp-title" tabindex="-1">${title}</h3>${html}`)
  }
  async function unchanged(t) {
    if(!live(t)) return false
    const hash=await fileHash(source,t.abort.signal).catch(()=>null)
    if(!live(t)) return false
    if(hash!==reviewed.sha256) {changed();return false}
    return true
  }
  function recover(t,message) {
    // A failed transfer cannot reuse a download ticket. Clear the old
    // display; a fresh review may still recover the same verified work.
    if(!live(t)) return
    clearTimeout(t.timer)
    t.seq++ // Ignore a late transfer even after a fresh review of this same task.
    show(`<p id="pp-error" class="ps-risk" role="alert" tabindex="-1">${esc(message)}</p>
      <small>可尝试重核仍在本机暂存的三点记录，无需重新计算。</small>
      <div class="row wrap">${button('review','重核结果')}${button('reset','清除本次计算','text')}</div>`,'error')
  }
  function lease(t,v,before,expire=()=>reset(stale)) {
    t.until=before+1000*v.expires_in
    if(Date.now()>=t.until) {expire();return false}
    t.timer=setTimeout(()=>{if(live(t)) expire()},t.until-Date.now())
    return true
  }
  async function preview() {
    if(active||!panel.open||!current()) return
    const t=active={abort:new AbortController(),seq:0}
    wait('正在本机重核原包和三帧…',`<div>${button('reset','取消预览')}</div>`)
    if(!await unchanged(t)) return
    const before=Date.now()
    try {
      // Let an already posted preview respond so its late task can be forgotten.
      const p=await prepare()
      if(!live(t)) return forget(p)
      t.plan=p
      if(!validPlan(p,reviewed)) return reset(invalid)
      if(p.runnable&&!lease(t,p,before)) return
      wait(p.runnable?'核对三帧与本机用量':'暂不能在本机计算',plan(p))
      if(!p.runnable) return
      get('consent').onchange=()=>{get('start').disabled=!get('consent').checked}
    } catch(e) {if(live(t)) reset(failed(e))}
  }
  async function start(t) {
    if(!live(t)||t.submitted||!get('consent')?.checked||!t.plan?.runnable) return
    t.submitted=true
    get('consent').disabled=get('start').disabled=true
    if(!await unchanged(t)) return
    if(Date.now()>=t.until||!get('consent').checked) return reset(stale)
    clearTimeout(t.timer)
    wait('本机单点计算',`<div class="ps-band" id="pp-progress" role="status">正在提交三帧…</div>
      <small>请在此等待。收起、换包或关闭将请求停止并清除临时记录。若需中止，请先取消并等候确认。</small>
      <div class="row wrap">${button('cancel','取消计算')}${button('poll','重新读取进度','outline',true)}</div>`)
    get('poll').hidden=true
    try {
      const j=await api(base+'start',{...query(t.plan),preview_id:t.plan.preview_id,confirmed:true})
      // The task is already known at preview. A cancel can finish before
      // this acknowledgement arrives and takes over status polling.
      if(live(t)&&!t.stopping) update(t,j)
    } catch(e) {
      if(live(t)&&!t.stopping) reset((e.httpStatus?'':'未确认启动状态。请勿重复提交。')+failed(e))
    }
  }
  function update(t,j) {
    if(!validJob(j,t.plan)) return reset(invalid)
    if(j.status==='succeeded'&&!t.stopping) return review(t)
    if(!['running','canceling'].includes(j.status))
      return reset(t.stopping?'已停止等待，未保留计算结果。':j.message||'本次计算未完成。')
    if(j.status==='canceling') t.stopping=true
    const line=t.stopping?'正在停止，请等待本机确认。':progress(j)
    if(get('progress').textContent!==line) get('progress').textContent=line
    get('cancel').disabled=!!t.stopping
    t.timer=setTimeout(()=>poll(t),900)
  }
  async function poll(t,stop=false) {
    if(!live(t)) return
    clearTimeout(t.timer)
    const n=++t.seq
    get('poll').hidden=get('poll').disabled=true
    try {
      const j=await api(base+(stop?'cancel':'status'),query(t.plan))
      if(live(t)&&n===t.seq) update(t,j)
    } catch(e) {
      if(!live(t)||n!==t.seq) return
      if([403,404,409,422].includes(e.httpStatus)) return reset(failed(e))
      get('progress').textContent='暂未确认任务状态，可重新读取或取消。'+failed(e)
      get('poll').hidden=get('poll').disabled=false
      get('cancel').disabled=false
    }
  }
  async function review(t) {
    if(!live(t)||t.stopping) return
    clearTimeout(t.timer)
    wait('正在重核三点与计算记录…',`<div>${button('reset','清除本次计算')}</div>`)
    if(!await unchanged(t)) return
    const before=Date.now()
    try {
      const v=await api(base+'review',query(t.plan))
      if(!live(t)) return
      if(!validReview(v,t.plan)||v.preview_id===t.download) return reset(invalid)
      if(!lease(t,v,before,()=>recover(t,'下载许可已过期。'))) return
      t.download=v.preview_id
      wait('三点电子能对照',result(v))
      get('share').onchange=()=>{get('save').disabled=!get('share').checked}
    } catch(e) {if(live(t)) reset(failed(e))}
  }
  async function save(t) {
    if(!live(t)||!t.download||!get('share')?.checked||get('review').disabled) return
    const n=++t.seq
    const saving=()=>live(t)&&t.seq===n
    get('save').disabled=get('share').disabled=get('review').disabled=true
    get('saved').textContent='正在核对文件与三点证据…'
    if(!await unchanged(t)||!saving()) return
    if(!get('share').checked||Date.now()>=t.until) return recover(t,'下载许可已过期。')
    try {
      const response=await api(base+'download',{...query(t.plan),preview_id:t.download,confirmed:true},'path-pbe0',t.abort.signal)
      if(!saving()) return
      const blob=await exchangeZip(response,reviewed.sha256,t.abort.signal,true)
      if(!await unchanged(t)||!saving()) return
      if(Date.now()>=t.until) return recover(t,'下载许可已过期。')
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,'MW-path-PBE0.zip')} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      get('share').checked=false
      get('saved').textContent='已请求保存 MW-path-PBE0.zip。再次下载前请点「重核结果」。'
      get('review').disabled=false
      get('review').focus()
    } catch(e) {if(saving()) recover(t,'未保存三点结果。'+failed(e))}
  }
  panel.ontoggle=()=>{
    if(panel.open) {
      if(!body.childElementCount) show(intro())
    } else {
      drop()
      body.replaceChildren()
    }
  }
  body.onclick=e=>{
    const b=e.target.closest('button')
    if(!b||b.disabled) return
    const t=active
    if(b.id==='pp-prepare') return preview()
    if(!t||!live(t)) return
    if(b.id==='pp-reset') return reset()
    if(b.id==='pp-start') return start(t)
    if(b.id==='pp-poll') return poll(t)
    if(b.id==='pp-cancel') {
      t.stopping=true
      b.disabled=true
      get('progress').textContent='正在请求停止，请等待本机确认。'
      return poll(t,true)
    }
    if(b.id==='pp-review') return review(t)
    if(b.id==='pp-save') return save(t)
  }
  return ()=>{panel.ontoggle=body.onclick=null;drop()}
}
