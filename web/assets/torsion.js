import { $, $$ } from './ui.js'
import { pointTool } from './torsion-point.js'
import { Scene } from './scene.js'
import { plan, count, eligible, ordered, token } from './conformer-source.js'
import { conformerJob, focus } from './conformer-job.js'
import { history, recordSource, same, checkOptions, checkScan, picker, selectors, workspace, currentPoint, report } from './torsion-view.js'

const route='/torsion/'
const graph='扭转扫描 · GFN2-xTB'
const delay=600000

function display(c,pos) {
  const {v,model,frames}=c.ticket,f=v.frames[pos-1]
  if(!Number.isInteger(pos)||pos<0||pos>12) return
  const slider=$('#torsion-slider',c.root)
  c.scene.data.atoms=f?frames[pos-1].atoms:model.atoms
  c.scene.hint()
  c.scene.request()
  $('.scene-title',c.root).innerHTML=`<h2>${f?f.target_deg+'°':'原代表'}</h2>`
  $('#torsion-current',c.root).innerHTML=currentPoint(v,f)
  slider.disabled=!pos
  slider.value=String(pos||c.last||1)
  slider.setAttribute('aria-valuetext',f?`第 ${pos} 点，目标角 ${f.target_deg} 度`:'显示原代表')
  for(const el of $$('button[data-point]',c.root)) {
    const active=Number(el.dataset.point)===pos
    el.setAttribute('aria-pressed',String(active))
    if(!Number(el.dataset.point)) el.textContent=pos?'看原代表':'返回扫描点'
  }
  for(const el of $$('.ts-curve circle',c.root)) {
    const active=Number(el.dataset.point)===pos
    el.classList.toggle('selected',active)
    el.setAttribute('r',active?'6':'4')
  }
  $('#torsion-exact',c.root).textContent=f?
    `第 ${pos} 点 · 实测 ${f.actual_deg}°${f.xtb_version?' · tblite '+f.xtb_version+' · '+f.energy_eh+' Eₕ':''}${Number.isFinite(f.relative_kj_mol)?' · ΔE '+f.relative_kj_mol+' kJ/mol':''}`:
    `原代表 · ${v.initial_deg}°`
  $('#torsion-xyz',c.root).value=f?f.xyz:v.source_xyz
  const json=$('#torsion-json',c.root)
  json.value=f?f.input_json:''
  json.parentNode.hidden=!f
  c.pos=pos
  c.point?.select(pos)
  if(pos) c.last=pos
}
function draw(c,axis) {
  const {model,frames=[]}=c.ticket||c
  const v=c.ticket?.v||axis
  const container=$('#cf-preview',c.root)
  container.innerHTML=workspace(v,model)
  const scene=c.scene=new Scene($('.scene',container))
  scene.set({...model,anchors:v.atoms.map(i=>i-1),torsion:true,
    frameBounds:[...model.atoms,...frames.flatMap(x=>x.atoms)]},'<h2>原代表</h2>','','')
  scene.colors=model.atoms.map(({element},i)=>v.fixed_atoms.includes(i+1)?
    (element==='H'?[156,214,211]:[15,148,138]):(element==='H'?[248,213,171]:[224,127,45]))
  if(!frames.length) return
  const slider=$('#torsion-slider',container)
  slider.oninput=()=>display(c,Number(slider.value))
  const chart=$('.ts-curve',container)
  if(chart) chart.onclick=e=>{
    const x=chart.viewBox.baseVal.width*(e.clientX-chart.getBoundingClientRect().left)/chart.getBoundingClientRect().width
    display(c,Math.max(1,Math.min(12,Math.round((x-52)/26)+1)))
    if(!matchMedia('(min-width:921px)').matches) focus(slider)
  }
  const stop=v.frames.find(f=>f.status&&f.status!=='success')
  display(c,stop?.position||1)
}
export function torsionController({state,dialog,busy,api,endpoint,load,toast,downloadPath,hasChanges}) {
  let active=null
  // The service locks the source project while it verifies or discards a
  // proposal. Drop its UI immediately but let that short read finish before
  // the next review of the same project. Never queue a calculation or create.
  const settling=new Map()
  function pointAPI(p) {
    return async(url,body,file,signal)=>{
      if(url.endsWith('/create')) return api(url,body)
      if(settling.has(p.id)) await settling.get(p.id)
      if(signal?.aborted) return
      const request=api(url,body)
      const barrier=new Promise(resolve=>{
        const timer=setTimeout(resolve,2000)
        const done=()=>{clearTimeout(timer);resolve()}
        request.then(done,done)
      })
      settling.set(p.id,barrier)
      barrier.then(()=>{if(settling.get(p.id)===barrier) settling.delete(p.id)})
      return request
    }
  }
  const live=c=>c&&active===c&&c.root.isConnected&&state.project===c.p&&state.step===3&&c.p.selected_plan_id===plan
  function clear(c) {
    clearTimeout(c.timer)
    c.point?.clear()
    c.pending?.abort()
    c.pending=null
    c.ticket=null
    c.scene?.destroy()
    c.scene=null
    const consent=$('#torsion-consent',c.root)
    if(consent) consent.checked=false
    $('#cf-preview',c.root)?.replaceChildren()
  }
  function destroy() {
    if(active) clear(active)
    active=null
  }
  function show(trigger,title,html,extra={}) {
    dialog(title,html,'cf-modal structure-modal batch-modal torsion-modal'+(extra.h?' wide':''))
    return active={p:state.project,trigger,root:$('.cf-modal .modal-body'),...extra}
  }
  function message(c,note,jump=false) {
    const el=$('#cf-error',c.root)
    el.textContent=note
    if(jump) focus(el)
  }
  function open(trigger) {
    const p=state.project,r=p.results[Number(trigger.dataset.i)]
    if(state.step!==3||!eligible(p,r)) throw Error('原构象记录不完整，请重新打开项目或重新筛查。')
    const c=show(trigger,graph,picker(r),{r})
    focus($('[data-act=torsionPick]',c.root))
  }
  function axis(c) {
    const key=$('#torsion-axis',c.root)?.value
    return key?c.options?.axes[key]:null
  }
  function change(c) {
    if(!live(c)||!c.r) return
    clear(c)
    const a=axis(c)
    c.root.closest('dialog').classList.toggle('wide',Boolean(a))
    const preview=$('[data-act=torsionPreview]',c.root)
    preview.disabled=!a
    preview.lastChild.textContent='预览 12 点'
    if(a) draw(c,a)
    message(c,'')
  }
  async function pick(c,button) {
    const rank=Number(button.dataset.rank)
    if(!c.r||!Number.isInteger(rank)||rank<1||rank>count(c.r)||!eligible(c.p,c.r)) return
    if(rank===c.q?.rank&&(c.options||c.pending)) return
    clear(c)
    const box=$('#torsion-options',c.root)
    box.replaceChildren()
    c.options=null
    c.model=null
    c.root.closest('dialog').classList.remove('wide')
    for(const b of $$('.cf-ranks button',c.root)) b.setAttribute('aria-pressed',String(b===button))
    const q=c.q={plan_id:plan,source_run_id:c.r.run_id,rank}
    const pending=c.pending=new AbortController()
    message(c,'正在核验本机代表和可选旋转轴…')
    try {
      if(settling.has(c.p.id)) await settling.get(c.p.id)
      if(!live(c)||c.pending!==pending) return
      const v=await api(endpoint(route+'options'),q,false,pending.signal)
      if(!live(c)||c.pending!==pending) return
      const model=await checkOptions(c.p,c.r,q,v)
      if(!live(c)||c.pending!==pending) return
      c.model=model
      c.options=v
      c.pending=null
      message(c,'')
      $('#torsion-limits',c.root).open=false
      box.innerHTML=selectors(v,model)
      if(!v.axes.length) return
      const select=$('#torsion-axis',box)
      select.onchange=()=>change(c)
      change(c)
      if(document.activeElement===button) focus(v.axes.length===1?$('[data-act=torsionPreview]',box):select)
    } catch(err) {
      if(!live(c)||c.pending!==pending) return
      c.pending=null
      message(c,err.message,true)
    }
  }
  function valid(c,t) {
    if(!live(c)||!t||c.ticket!==t||!token(t.v.preview_id)||Date.now()>=t.expiry) return false
    if(c.h) return Boolean(recordSource(c.p,c.h)&&same(c.h,t.v)&&c.h.run_id===t.v.run_id&&c.h.status===t.v.status)
    const pressed=$$('.cf-ranks [aria-pressed=true]',c.root)
    return eligible(c.p,c.r)&&c.r.run_id===t.q.source_run_id&&c.q.rank===t.q.rank&&
      pressed.length===1&&Number(pressed[0].dataset.rank)===t.q.rank&&
      ordered(axis(c)?.atoms,t.q.atoms)&&same(t.q,t.v)&&c.options?.source_xyz_sha256===t.v.source_xyz_sha256
  }
  function expire(c,reason) {
    if(!live(c)||c.point?.submitting) return
    if(c.h) {
      // Keep already verified local coordinates browsable after the ZIP ticket expires.
      c.ticket.expiry=0
      c.point?.clear()
      clearTimeout(c.timer)
      $('[data-act=torsionDownload]',c.root).disabled=true
    } else change(c)
    message(c,reason||(c.h?'结果复核已过期。下载或另建项目之前，请关闭并重新核对本批。':'预览已过期，请重新预览 12 点再授权。'),true)
  }
  function arm(c) {
    const t=c.ticket
    c.timer=setTimeout(()=>{if(c.ticket===t) expire(c)},t.expiry-Date.now())
  }
  async function preview(c,button) {
    const a=axis(c)
    if(!a||c.pending||!eligible(c.p,c.r)) return
    clear(c)
    const q={...c.q,atoms:a.atoms.slice()},expiry=Date.now()+delay
    const pending=c.pending=new AbortController()
    button.disabled=true
    message(c,'正在逐点核对有符号角、片内几何与输入…')
    try {
      const v=await api(endpoint(route+'preview'),q,false,pending.signal)
      if(!live(c)||c.pending!==pending) return
      const scan=await checkScan(c.p,c.r,q,v,{options:c.options})
      if(!live(c)||c.pending!==pending) return
      c.pending=null
      c.ticket={q,v,expiry,...scan}
      if(!valid(c,c.ticket)) return expire(c)
      message(c,'')
      draw(c)
      const consent=$('#torsion-consent',c.root)
      if(consent) consent.onchange=()=>{
        if(!valid(c,c.ticket)) return expire(c)
        $('[data-act=torsionRun]',c.root).disabled=!consent.checked
      }
      arm(c)
      button.disabled=false
      button.lastChild.textContent='重新预览'
      focus($('#torsion-slider',c.root))
      $('#cf-preview',c.root).scrollIntoView({block:'start'})
    } catch(err) {
      if(live(c)&&(c.pending===pending||c.ticket?.q===q))
        expire(c,err instanceof SyntaxError?'逐点输入不是有效 JSON，请检查原件。':err.message)
    }
  }
  function review(trigger) {
    const p=state.project,h=history(p).find(x=>x.run_id===trigger.dataset.runId),r=recordSource(p,h)
    if(!r||state.step!==3) throw Error('扫描批次与原记录不符，请重新打开项目。')
    return busy('正在核对原代表和 12 个单点记录…',async()=>{
      const q={plan_id:plan,run_id:h.run_id},expiry=Date.now()+delay
      if(settling.has(p.id)) await settling.get(p.id)
      if(state.project!==p||state.step!==3) return
      const v=await api(endpoint(route+'result'),q)
      const scan=await checkScan(p,r,h,v,{h})
      if(state.project!==p||state.step!==3||Date.now()>=expiry) throw Error('项目或批次已变化，请重新核对。')
      const c=show(trigger,graph+' · 复核',report(v),{h,ticket:{q,v,expiry,...scan}})
      draw(c)
      if(v.status==='success') {
        c.point=pointTool(c,{api:pointAPI(p),endpoint,busy,load,toast,live,valid,hasChanges})
        c.point.select(c.pos)
      }
      arm(c)
    })
  }
  function download(c,button) {
    const t=c.ticket,result=Boolean(c.h)
    if(!t||result!==(button.dataset.act==='torsionDownload')) return
    if(!valid(c,t)) return expire(c)
    return busy('正在核对本批文件…',async()=>{
      try {
        if(settling.has(c.p.id)) await settling.get(c.p.id)
        if(!valid(c,t)) return expire(c)
        const attachment=`MolWeave-torsion-${result?c.h.run_id+'-results':c.r.run_id+'-inputs'}.zip`
        const blob=await api(endpoint(route+(result?'download':'inputs')),{...t.q,preview_id:t.v.preview_id},{attachment})
        if(!live(c)||c.ticket!==t) return
        if(!valid(c,t)) return expire(c)
        const url=URL.createObjectURL(blob)
        downloadPath(url,`MolWeave-torsion-${result?c.h.run_id:c.r.run_id+'-r'+t.q.rank+'-'+t.q.atoms.join('-')+'-inputs'}.zip`)
        setTimeout(()=>URL.revokeObjectURL(url),60000)
        toast('已生成扭转扫描 ZIP。')
      } catch(err) {
        if(live(c)&&c.ticket===t) expire(c,err.message)
      }
    })
  }
  const start=conformerJob({state,busy,api,endpoint,load,toast,show,live,route,history,key:'torsion_batch_id',
    prefix:'torsion',cancelId:'torsion-cancel',title:graph+' · 本机任务',
    heading:q=>`代表 ${q.rank} · ${q.atoms.join('–')} · 12 个刚性单点`,
    budget:()=> '12 点 · 最多 5 分钟',
    matches:(p,row,q)=>recordSource(p,row)&&same(row,q)})
  function run(c) {
    const t=c.ticket
    if(!c.r||!t?.v.available||!$('#torsion-consent',c.root)?.checked) return
    if(!valid(c,t)) return expire(c)
    return start(c,t.q,{...t.q,preview_id:t.v.preview_id,consent:true})
  }
  const action=fn=>b=>{if(live(active)&&!active.running&&active.root.contains(b)) return fn(active,b)}
  return {destroy,get trigger(){return active?.trigger},get running(){return Boolean(active?.running)},actions:{
    torsionOpen:open,torsionPick:action(pick),torsionPreview:action(preview),torsionInputs:action(download),
    torsionDownload:action(download),torsionRun:action(run),torsionResult:review,
    torsionResume:action(c=>{if(c.task) return start(c,c.q)}),
    torsionPointPreview:action(c=>c.point?.preview()),torsionPointCancel:action(c=>c.point?.cancel()),
    torsionPointCreate:action(c=>c.point?.create()),
    torsionFrame:action((c,b)=>{
      if(!c.ticket) return
      display(c,Number(b.dataset.point)||(c.pos?0:c.last))
      if(c.pos) focus($('#torsion-slider',c.root))
    })
  }}
}
