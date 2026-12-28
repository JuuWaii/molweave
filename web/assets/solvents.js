// A media run has its own ticket and archive. Never borrow points from a pair
// or from another run, even if both have identical input coordinates.
import { $, $$, btn, esc, icon, warnings } from './ui.js'
import { draftXYZ, Scene } from './scene.js'
import { digest, sha, kjMolPerEh } from './precision.js'
import { pairRequest, validPoint } from './alpb.js'
import { validOrder, changeOrder, picker, previewHTML, resultsHTML, chart, valuesHTML, pointHTML } from './solvent-view.js'

const path='/xtb/media/'
const plan='xtb-alpb'
const key=id=>typeof id==='string'&&/^[0-9a-f]{32}$/.test(id)
const same=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((s,i)=>s===b[i])
const equal=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=1e-12*Math.max(1,Math.abs(b))
const mismatch='本批记录与当前项目、结构、介质顺序或计算设置不一致，请重新打开项目核对。'
function check(ok) {if(!ok) throw Error(mismatch)}

export function mediaQuery(p,boot,order) {
  pairRequest(p,boot)
  check(p.id&&p.updated_at&&validOrder(boot.alpb_solvents,order))
  return {plan_id:plan,updated_at:p.updated_at,solvents:order.slice()}
}
function batch(p,id) {
  const records=(p.media_runs||[]).filter(h=>h.run_id===id)
  check(key(id)&&records.length===1)
  return records[0]
}
function readQuery(p,id) {
  return {plan_id:plan,updated_at:p.updated_at,run_id:id}
}

function historyMatches(h,v) {
  return h&&h.engine==='xtb-media'&&h.plan_id===plan&&h.system_id==='s1'&&
    typeof h.message==='string'&&typeof h.started_at==='string'&&Number.isFinite(Date.parse(h.started_at))&&
    ['success','failed','cancelled'].includes(h.status)&&h.complete===(h.status==='success')&&
    Number.isSafeInteger(h.completed)&&h.completed>=0&&h.completed<=h.point_count&&h.complete===(h.completed===h.point_count)&&
    ['run_id','engine','plan_id','system_id','started_at','message','status','complete','completed','point_count','sha256']
      .every(k=>v[k]===h[k])&&same(v.solvents,h.solvents)&&same(v.media,h.media)
}
function checkPoints(v) {
  check(Array.isArray(v.points)&&v.points.length===v.point_count&&v.kj_per_mol===kjMolPerEh&&
    (v.versions===null?!v.complete:v.versions?.tblite===v.tblite_version&&
      ['python','numpy'].every(k=>typeof v.versions[k]==='string'&&v.versions[k])))
  check(v.points.filter(x=>x?.status==='success').length===v.completed)
  for(const [i,r] of v.points.entries()) {
    check(r?.medium===v.media[i]&&typeof r.message==='string')
    if(i<v.completed) {
      check(validPoint(r,v.atom_count,v.charge))
    } else {
      check(!v.complete&&r.status===(i===v.completed?v.status:'skipped')&&
        ['energy_eh','max_force_eh_bohr','max_force_atom','atomic_charges_e','force_vectors_au'].every(k=>r[k]===null))
    }
    if(!v.complete) check(r.delta_eh===null&&r.delta_kj_mol===null)
    else {
      const delta=r.energy_eh-v.points[0].energy_eh
      check(equal(r.delta_eh,delta)&&equal(r.delta_kj_mol,delta*kjMolPerEh))
    }
  }
}
export async function verifyMedia(p,boot,q,v) {
  const history=Object.hasOwn(q,'run_id')
  const h=history?batch(p,q.run_id):null,order=h?h.solvents:q.solvents
  const request=mediaQuery(p,boot,order),s=p.systems[0],g=p.structures[0]
  const selected=p.plans.find(x=>x.id===plan)
  check(v&&v.engine==='xtb-media'&&v.project_id===p.id&&v.plan_id===q.plan_id&&q.plan_id===request.plan_id&&
    v.updated_at===q.updated_at&&q.updated_at===request.updated_at&&key(v.run_id)&&
    v.system_id===s.id&&v.system_name===s.name&&v.project_solvent===selected.solvent&&
    same(v.solvents,order)&&same(v.media,['gas',...order])&&v.point_count===order.length+1&&
    v.method===selected.method&&v.basis===selected.basis&&v.convention==='gsolv'&&v.charge===s.charge&&
    v.multiplicity===1&&v.atom_count===g.atoms.length&&v.accuracy===.1&&v.max_iter===250&&
    v.electronic_temperature_k===300&&v.threads===1&&v.timeout===600&&v.tblite_version==='0.8.0'&&
    v.version===boot.version&&Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string')&&
    v.input_sha256&&Object.keys(v.input_sha256).length===v.point_count&&
    v.media.every(id=>sha(v.input_sha256[id]))&&new Set(Object.values(v.input_sha256)).size===v.point_count&&
    typeof v.xyz==='string'&&v.xyz===g.xyz&&typeof s.text==='string')
  const geometry=draftXYZ(v.xyz)
  check(geometry?.atoms.length===v.atom_count&&geometry.atoms.every((a,i)=>a.element===g.atoms[i].element)&&
    v.sha256===await digest(g.xyz)&&v.source_sha256===await digest(s.text))
  if(h) {
    check(historyMatches(h,v))
    checkPoints(v)
  } else check(typeof v.ready==='boolean'&&Number.isInteger(v.expires_in)&&v.expires_in>=1&&v.expires_in<=600&&typeof v.preview_id==='string'&&/^[\w-]{32}$/.test(v.preview_id)&&
    !p.media_runs?.some(x=>x.run_id===v.run_id))
  return geometry
}

export function mediaJob(job,p,id,prior) {
  return key(job?.id)&&job.project_id===p.id&&key(id)&&job.media_run_id===id&&
    (!prior||prior.id===job.id)&&['running','queued','success','failed','cancelled'].includes(job.status)
}

function focus(el) {
  if(!el?.isConnected) return
  el.focus({preventScroll:true})
  el.scrollIntoView({block:'nearest'})
}
export function solventsController({state,api,endpoint,dialog,load,toast,downloadPath,busy}) {
  let current
  const labels=()=>state.boot.alpb_solvents
  const live=c=>c&&c===current&&c.root.isConnected&&c.p===state.project&&c.p.id===c.pid&&
    c.p.updated_at===c.revision&&c.p.selected_plan_id===plan&&state.step===c.step
  function reset(c) {
    c.pending?.abort()
    clearTimeout(c.timer)
    c.scene?.destroy()
    c.pending=c.ticket=c.scene=null
  }
  function destroy() {
    if(current) reset(current)
    current=null
  }
  function open(trigger,title) {
    const p=state.project
    pairRequest(p,state.boot)
    dialog(title,'<section id="sv-body"></section><div id="sv-status" role="status"></div>','sv-modal')
    const c=current={trigger,p,pid:p.id,step:state.step,revision:p.updated_at,root:$('#sv-body'),order:[]}
    return c
  }
  function message(s='',error=false) {
    const el=$('#sv-status')
    el.classList.toggle('sv-error',error)
    el.textContent=s
  }
  function pick(c,notice='') {
    reset(c)
    const solvent=pairRequest(c.p,state.boot).solvent
    $('#modal-title').textContent='多介质对照'
    c.root.innerHTML=`<p>保持输入几何不变，查看换介质后模型总能怎样变化。</p>
      <small>${esc(c.p.systems[0].name)} · 本次独立选择，不改变原配对的${esc(labels()[solvent])}。</small>
      <div id="sv-picker">${picker(labels(),c.order)}</div>`
    message(notice,!!notice)
    focus($('.sv-options button'))
  }
  function change(c,order,button) {
    if(!order||c.id||!$('#sv-picker')||!validOrder(labels(),order,0)) return
    reset(c)
    c.order=order
    message()
    const id=button.dataset.code,move=button.dataset.move
    $('#sv-picker').innerHTML=picker(labels(),order)
    // IDs come from a closed set, never from a project label.
    const code=order.includes(id)||validOrder(labels(),[id],1)?id:'water'
    focus((move&&$(`[data-code="${code}"][data-move="${Number(move)}"]:enabled`))||
      $(`.sv-options [data-code="${code}"]`))
  }
  function consistent(c) {
    const ids=$$('.sv-order [data-medium]',c.root).map(x=>x.dataset.medium)
    const buttons=$$('.sv-options [aria-pressed=true]',c.root).map(x=>x.dataset.code)
    return same(c.order,ids)&&same([...c.order].sort(),buttons.sort())
  }
  function valid(c) {
    const t=c.ticket
    if(!live(c)||!t) return false
    if(c.id) return t.v.run_id===c.id&&historyMatches(batch(c.p,c.id),t.v)
    return Date.now()<t.expires&&same(t.q.solvents,c.order)&&same(t.v.solvents,c.order)&&
      t.v.xyz===c.p.structures[0]?.xyz&&t.v.charge===c.p.systems[0]?.charge&&t.v.multiplicity===c.p.systems[0]?.multiplicity
  }
  function invalidate(c,reason='预览已过期，请重新预览再授权。') {
    if(!live(c)) return
    if(!c.id) {
      c.task=c.run=c.start=null
      c.cancelled=false
      return pick(c,reason)
    }
    reset(c)
    c.root.innerHTML=`<div class="stack">${warnings([reason])}${btn('solventRetry','重新核对本批','reset','outline')}</div>`
    message()
    focus($('[data-act=solventRetry]'))
  }
  async function prepare(c) {
    if(c.pending||c.ticket||(!c.id&&!consistent(c))) return
    const q=c.id?readQuery(c.p,c.id):mediaQuery(c.p,state.boot,c.order)
    const op=c.pending=new AbortController(),start=Date.now()
    const action=c.id?'view':'preview'
    if(c.id) c.root.replaceChildren()
    const button=$('[data-act=solventPreview]',c.root)
    if(button) button.disabled=true
    message(c.id?'正在核对本批原始记录…':'正在本机核对几何与各点输入…')
    try {
      const v=await api(endpoint(path+action),q,false,op.signal)
      if(!live(c)||c.pending!==op) return
      const g=await verifyMedia(c.p,state.boot,q,v)
      if(!live(c)||c.pending!==op) return
      if(!c.id) check(consistent(c))
      c.pending=null
      const expires=c.id?null:start+v.expires_in*1000
      c.ticket={v,g,q,expires}
      if(!valid(c)) return invalidate(c)
      message()
      if(c.id) return present(c)
      c.timer=setTimeout(()=>{if(c.ticket?.v===v) invalidate(c)},expires-Date.now())
      $('#modal-title').textContent='核对多介质输入'
      c.root.innerHTML=previewHTML(labels(),v)
      c.scene=new Scene($('.scene',c.root))
      c.scene.set(g,'<h2>共用几何</h2>','','')
      const consent=$('#sv-consent')
      if(consent) consent.onchange=()=>{
        if(!valid(c)) return invalidate(c)
        $('[data-act=solventRun]').disabled=!consent.checked
      }
      focus($('[data-act=solventEdit]'))
    } catch(err) {
      if(!live(c)||c.pending!==op&&c.ticket?.q!==q) return
      invalidate(c,err.message)
    }
  }


  function refresh(c,source) {
    const {v,g}=c.ticket
    const {ref,index}=c
    if(v.complete) {
      const row=`[data-act=solventPoint][data-i="${index}"]`
      if(!source) {
        $('#sv-chart').innerHTML=chart(labels(),v.media,v.points,ref,index)
        $('#sv-values').innerHTML=valuesHTML(labels(),v,ref,index)
      } else {
        for(const el of $$('[data-act=solventPoint]',c.root)) {
          const chosen=el.matches(row)
          el.setAttribute('aria-pressed',String(chosen))
          el.closest('tr')?.classList.toggle('sv-sel',chosen)
        }
      }
      $('#sv-point').innerHTML=pointHTML(labels(),v,ref,index,g.atoms)
      const name=i=>labels()[v.media[i]]||'气相'
      const note=`第 ${index+1} 点 · ${name(index)}，相对${name(ref)} ${$('#sv-number').textContent} kJ/mol。`
      $('#sv-live').textContent=note
      if(source&&!matchMedia('(min-width:791px)').matches) {
        $('#sv-point').scrollIntoView({block:'nearest'})
      }
    }
    $('#sv-scope').textContent=(v.complete?`本批 ZIP 参照为${labels()[v.media[c.ref]]||'气相'}。项目报告仍按气相。`:'仅下载本批诊断。')+
      '含结构坐标、电荷和计算数据，请核对分享范围。'
  }
  function present(c) {
    const {v}=c.ticket
    c.ref=0
    c.index=1
    c.root.innerHTML=resultsHTML(labels(),v)
    if(v.complete) {
      const select=$('#sv-reference')
      select.onchange=()=>{
        if(!live(c)||c.pending||!c.ticket) return
        const i=v.media.indexOf(select.value)
        if(i<0) return invalidate(c,mismatch)
        c.ref=i
        refresh(c)
      }
    }
    refresh(c)
    focus($('#sv-reference')||$('[data-act=solventDownload]'))
  }

  async function download(c,button) {
    if(c.pending||!c.ticket) return
    const {v,q}=c.ticket
    const ref=$('#sv-reference')
    if(!valid(c)) return invalidate(c)
    if(ref&&ref.value!==v.media[c.ref]) return invalidate(c,mismatch)
    const request=c.id?{...q,reference:v.media[c.ref]}:{...q,preview_id:v.preview_id,run_id:v.run_id}
    const suffix=c.id?'download':'inputs'
    const attachment=c.id?'MolWeave-media-results.zip':'MolWeave-media-inputs.zip'
    const op=c.pending=new AbortController()
    button.disabled=true
    if(ref) ref.disabled=true
    const consent=$('#sv-consent')
    if(consent) {
      consent.checked=false
      consent.disabled=true
      $('[data-act=solventRun]').disabled=true
    }
    message('正在核对本批输入与来源…')
    try {
      const blob=await api(endpoint(path+suffix),request,{attachment},op.signal)
      if(!live(c)||c.pending!==op) return
      check(valid(c)&&(!ref||ref.value===request.reference))
      const url=URL.createObjectURL(blob)
      downloadPath(url,attachment)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      c.pending=null
      button.disabled=false
      if(ref) ref.disabled=false
      if(consent) consent.disabled=false
      message(c.id?'已准备本批资料。':'已准备本批输入，尚未运行。')
      focus(button)
    } catch(err) {
      if(live(c)&&c.pending===op) invalidate(c,err.message)
    }
  }
  async function cancel(c,button) {
    if(!live(c)||!c.task||c.cancelled||button.disabled) return
    button.disabled=true
    message('正在请求停止本批…')
    try {
      const j=await api(endpoint(path+'cancel'),{plan_id:plan,job_id:c.task.id})
      if(!live(c)) return
      check(mediaJob(j,c.p,c.run,c.task))
      c.cancelled=true
      message('已收到取消回执，等待任务停止。最终状态以保存的记录为准。')
    } catch(err) {
      if(!live(c)) return
      message('未确认取消。'+err.message,true)
      button.disabled=false
    }
  }

  function run(previous,resume=false) {
    if(!live(previous)||previous.pending||previous.running) return
    const t=previous.ticket
    if(resume) {
      if(!previous.task||!previous.run) return
    } else {
      if(!t?.v.ready||previous.id||!$('#sv-consent')?.checked) return
      if(!valid(previous)) return invalidate(previous)
    }
    const run_id=resume?previous.run:t.v.run_id
    const body=resume?null:{...t.q,preview_id:t.v.preview_id,run_id,consent:true}
    const xyz=resume?previous.sha:t.v.sha256
    return busy('正在核对本机多介质任务…',async()=>{
      const c=open(previous.trigger,'本机计算 · 多介质对照')
      Object.assign(c,{order:previous.order,sha:xyz,run:run_id,running:true,task:previous.task,
        start:previous.start||Date.now(),cancelled:previous.cancelled})
      const close=$('.sv-modal header [data-act=close]')
      close.disabled=true
      c.root.innerHTML=`<div class="stack">
        <h3 class="row">${icon('spinner')} GFN2-xTB · 共 ${c.order.length+1} 点</h3>
        <strong>气相 → ${c.order.map(id=>esc(labels()[id])).join(' → ')}</strong>
        <small>批次 ${run_id.slice(0,8)} · 整批计算上限 600 秒</small>
        <p tabindex="-1" id="sv-progress"><span role="status" id="sv-state">${resume?'正在查询原任务…':'正在提交本次已授权的任务…'}</span><span id="sv-time"></span></p>
        <small>请保持本机服务运行。取消或任一点失败时仅查看诊断，不计算整批差值。</small>
        <div class="row end"><button type="button" class="outline danger" id="sv-cancel" disabled>请求取消本批</button></div>
      </div>`
      const stop=$('#sv-cancel')
      stop.onclick=()=>cancel(c,stop)
      focus($('#sv-progress'))
      const poll=()=>api('/api/jobs/'+c.task.id)
      try {
        let j=resume?await poll():await api(endpoint(path+'run'),body)
        while(live(c)) {
          check(mediaJob(j,c.p,run_id,c.task))
          c.task=j
          if(!['queued','running'].includes(j.status)) break
          if(!c.cancelled&&!$('#sv-status').textContent) stop.disabled=false
          $('#sv-state').textContent=j.message||'正在计算'
          $('#sv-time').textContent=' · '+Math.floor((Date.now()-c.start)/1000)+' 秒'
          await new Promise(resolve=>setTimeout(resolve,900))
          if(!live(c)) return
          j=await poll()
        }
        if(!live(c)) return
        stop.disabled=true
        const p=await api(endpoint())
        if(!live(c)) return
        check(p?.id===c.pid&&p.selected_plan_id===plan)
        const h=batch(p,run_id),i=p.media_runs.indexOf(h)
        check(historyMatches(h,h)&&same(h.solvents,c.order)&&same(h.media,['gas',...c.order])&&
          h.sha256===xyz&&h.complete===(j.status==='success'))
        load(p,3,false,true)
        const link=$(`[data-act=solventView][data-i="${i}"]`)
        if(link?.closest('details')) link.closest('details').open=true
        setTimeout(()=>{if(state.project===p&&!$('dialog').open) focus(link)},0)
        toast(h.complete?'本批已保存。点「核对结果」查看各介质差值。':
          (h.status==='cancelled'?'本批已取消':'本批未完成')+'，请查看诊断。',!h.complete)
      } catch(err) {
        if(!live(c)) return
        c.running=false
        close.disabled=false
        const rejected=!c.task&&[403,409,422].includes(err.httpStatus)
        if(rejected) return invalidate(c,err.message+' 请重新核对并预览。')
        $('#modal-title').textContent='任务状态待核对'
        c.root.innerHTML=`<div class="stack">${warnings([err.message])}
          <p>${c.task?'可继续查询已提交的任务，不会重新运行。':'未取得有效回执，请重新打开历史项目检查记录，避免重复计算。'}</p>
          <div class="row end wrap">${btn('close','关闭','','outline')}${c.task?btn('solventResume','继续查询原任务','reset','primary'):''}</div>
        </div>`
        message()
      }
    })
  }
  const action=fn=>button=>{
    const c=current
    if(!live(c)||!button.isConnected||!c.root.contains(button)) return
    return fn(c,button)
  }
  const entry=fn=>button=>{
    if(current||!button.isConnected||$('dialog').open||![2,3].includes(state.step)) return
    return fn(button)
  }
  const actions={
    solventOpen:entry(button=>pick(open(button,'多介质对照'))),
    solventView:entry(button=>{
      const i=Number(button.dataset.i),h=state.project.media_runs?.[i]
      check(Number.isInteger(i)&&h&&batch(state.project,h.run_id)===h)
      const c=open(button,`多介质对照 · 第 ${i+1} 批`)
      c.id=h.run_id
      return prepare(c)
    }),
    solventToggle:action((c,b)=>change(c,changeOrder(labels(),c.order,b.dataset.code),b)),
    solventMove:action((c,b)=>change(c,changeOrder(labels(),c.order,b.dataset.code,Number(b.dataset.move)),b)),
    solventClear:action((c,b)=>change(c,[],b)),
    solventExample:action((c,b)=>change(c,['water','acetonitrile'],b)),
    solventPreview:action(prepare),solventRetry:action(prepare),
    solventEdit:action(c=>pick(c)),solventRun:action(c=>run(c)),solventResume:action(c=>run(c,true)),
    solventInputs:action(download),solventDownload:action(download),
    solventPoint:action((c,b)=>{
      const i=Number(b.dataset.i)
      if(!c.ticket?.v.complete||!Number.isInteger(i)||!c.ticket.v.points[i]) return
      c.index=i
      refresh(c,b)
    }),
  }
  return {actions,destroy,get running(){return current?.running},get trigger(){return current?.trigger}}
}
