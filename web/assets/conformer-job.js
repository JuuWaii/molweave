// A resume only polls an acknowledged job. Each method owns its submission and archive checks.
import { $, btn, icon, warnings } from './ui.js'
import { batchId, plan } from './conformer-source.js'

export function sameBatchJob(p,j,prior,key,history) {
  return j?.project_id===p.id&&typeof j.id==='string'&&/^[a-f0-9]{32}$/.test(j.id)&&
    batchId(j[key])&&!history(p).some(h=>h.run_id===j[key])&&
    !p.results.some(r=>r.run_id===j[key])&&(!prior||prior.id===j.id&&prior[key]===j[key])&&
    ['queued','running','success','failed','cancelled'].includes(j.status)
}
export function focus(el) {
  if(!el?.isConnected) return
  el.focus({preventScroll:true})
  el.scrollIntoView({block:'nearest'})
}

export function conformerJob({state,busy,api,endpoint,load,toast,show,live,route,key,history,
  prefix,cancelId,title,heading,budget,matches}) {
  const sameJob=(p,j,prior)=>sameBatchJob(p,j,prior,key,history)
  async function cancel(c,button) {
    if(!live(c)||!c.task||c.cancelled||button.disabled) return
    const note=$('#cf-cancel-note')
    button.disabled=true
    note.textContent='正在请求取消…'
    try {
      const reply=await api(endpoint(route+'cancel'),{plan_id:plan,job_id:c.task.id})
      if(!live(c)) return
      if(!sameJob(c.p,reply,c.task)) throw Error('任务标识不一致。')
      c.cancelled=true
      note.textContent='已收到回执，等待当前任务结束。最终状态以批次记录为准。'
    } catch(err) {
      if(!live(c)) return
      note.textContent='尚未确认取消。'+err.message
      button.disabled=false
    }
  }
  return function start(previous,q,request) {
    const resume=!request
    return busy('正在核对本机任务…',async()=>{
      const c=show(previous.trigger,title,`<div class="stack">
        <h3 class="row">${icon('spinner')} ${heading(q)}</h3>
        <small>RDKit 来源 ${q.source_run_id} · 串行 ${budget(q)}</small>
        <p id="cf-progress" tabindex="-1"><span role="status" id="cf-state">${resume?'正在查询原任务…':'正在提交已授权的任务…'}</span>
          <span id="cf-elapsed"></span></p>
        <small>请保留本机服务。中途取消或任何帧失败均不比较相对能。</small>
        <div id="cf-cancel-note" role="status"></div>
        <div class="row end"><button id="${cancelId}" class="outline danger" type="button" disabled>请求取消本批</button></div>
      </div>`,{running:true,q,task:previous.task,start:previous.start||Date.now(),cancelled:previous.cancelled})
      $('.cf-modal header [data-act=close]').disabled=true
      const stop=$('#'+cancelId)
      stop.onclick=()=>cancel(c,stop)
      focus($('#cf-progress'))
      const poll=()=>api('/api/jobs/'+c.task.id)
      try {
        let j=resume?await poll():await api(endpoint(route+'run'),request)
        while(live(c)) {
          if(!sameJob(c.p,j,c.task)) throw Error('无法核对任务归属。')
          c.task=j
          if(!['queued','running'].includes(j.status)) break
          if(!c.cancelled&&!$('#cf-cancel-note').textContent) stop.disabled=false
          $('#cf-state').textContent=j.message||'正在处理'
          $('#cf-elapsed').textContent=' · '+Math.floor((Date.now()-c.start)/1000)+' 秒'
          await new Promise(resolve=>setTimeout(resolve,1000))
          if(!live(c)) return
          j=await poll()
        }
        if(!live(c)) return
        stop.disabled=true
        const p=await api(endpoint())
        if(!live(c)) return
        if(p.id!==c.p.id||p.selected_plan_id!==plan) throw Error('项目或方案已改变。')
        const row=history(p).find(h=>h.run_id===j[key])
        const matched=row&&matches(p,row,q)&&(row.status==='success')===(j.status==='success')
        load(p,3,true,true,state.figure)
        if(!matched) return toast('未能核对本批归档。请检查本机项目记录。'+(j.status==='success'?'':j.message||''),true)
        $('#'+prefix+'-log').open=true
        const link=$(`[data-act=${prefix}Result][data-run-id="${row.run_id}"]`)
        link.scrollIntoView({block:'center'})
        setTimeout(()=>{if(link.isConnected&&state.project===p&&!$('dialog').open) link.focus({preventScroll:true})},0)
        toast(row.status==='success'?'计算已结束。点击「核对结果」复核本批数据。':'本批'+(row.status==='cancelled'?'已取消':'失败')+'，请查看诊断。',row.status!=='success')
      } catch(err) {
        if(!live(c)) return
        const rejected=!c.task&&[403,409,422].includes(err.httpStatus)
        show(c.trigger,rejected?'本次未启动':'任务状态待核对',`<div class="stack">${warnings([err.message])}
          <p>${rejected?'请核对项目和选集后重新预览。':c.task?'可继续查询原任务，不会重新提交计算。':'未收到有效任务回执。请重新打开历史项目核对记录，避免重复提交。'}</p>
          <div class="row wrap end">${btn('close','关闭','','outline')}${c.task?btn(prefix+'Resume','继续查询原任务','reset','primary'):''}</div>
        </div>`,{task:c.task,start:c.start,cancelled:c.cancelled,q})
      }
    })
  }
}
