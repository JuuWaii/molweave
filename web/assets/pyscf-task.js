// Shared lifecycle for independent fixed-geometry PySCF jobs. Tickets,
// jobs and verified record IDs are scoped to the originating experiment.
import { $, btn, esc, icon, warnings } from './ui.js'
import { draftXYZ } from './scene.js'
import { sha, digest } from './precision.js'

const hex=(v,n)=>typeof v==='string'&&v.length===n&&/^[a-f0-9]+$/.test(v)
const triple=v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite)
const close=(x,y)=>Number.isFinite(y)&&Math.abs(x-y)<1e-8
export const fieldMethods={'hf-sto3g':['HF','STO-3G'],'pbe0-svp':['PBE0','def2-SVP'],'li-pbe0-svp':['PBE0','def2-SVP']}
const atomic={H:1,Li:3,C:6,N:7,O:8,F:9}
export function check(valid) {
  if(!valid) throw Error('核验记录与所选方案、输入或计算批次不一致，无法使用。')
}
export function history(p,id,task) {
  const records=p[task+'_runs']?.filter(r=>r.run_id===id)
  check(hex(id,12)&&records?.length===1&&records[0].status==='success'&&records[0].plan_id===p.selected_plan_id)
  return records[0]
}
// Recheck the visible labels, XYZ, common box and run against the active
// project. Only the local service can reverify the original wavefunction files.
export async function verifyInput(p,v,run,marginBohr) {
  const plan=p.selected_plan_id,s=p.systems[0],st=p.structures[0],g=v?.grid
  const hf=plan==='hf-sto3g',charge=Number(plan==='li-pbe0-svp')
  check(Object.hasOwn(fieldMethods,plan)&&v?.plan_id===plan&&p.systems.length===1&&p.structures.length===1&&
    s.id==='s1'&&st.id===s.id&&v.system_id===s.id&&v.method===fieldMethods[plan][0]&&v.basis===fieldMethods[plan][1]&&
    v.charge===charge&&v.charge===s.charge&&v.multiplicity===1&&v.multiplicity===s.multiplicity&&
    v.reference===(hf?'RHF':'RKS')&&v.grid_level===(hf?null:3)&&v.conv_tol===1e-10&&v.max_cycle===80&&
    v.threads===1&&v.max_memory_mb===512&&v.timeout_seconds===300&&v.pyscf_version==='2.15.0'&&
    v.atom_count===st.atoms.length&&v.atom_count>=2&&v.atom_count<=(hf?12:24)&&Array.isArray(v.atoms)&&
    v.atoms.length===v.atom_count&&g?.size===49&&g.margin_bohr===marginBohr&&triple(g.step_angstrom)&&triple(g.origin_angstrom)&&
    Number.isSafeInteger(v.expires_in)&&v.expires_in>=1&&v.expires_in<=600&&
    typeof v.preview_id==='string'&&/^[\w-]{32}$/.test(v.preview_id)&&sha(v.input_sha256)&&
    typeof v.xyz==='string'&&v.xyz.length<10000&&v.xyz===st.xyz&&v.geometry_sha256===await digest(v.xyz)&&
    v.source_sha256===await digest(s.text)&&v.medium==='gas')
  check(v.fragment_count===(st.fragments?.length||0))
  const xyz=draftXYZ(v.xyz,false)
  check(xyz?.atoms.length===v.atom_count&&v.atoms.every((a,i)=>a.index===i+1&&Object.hasOwn(atomic,a.element)&&
    a.element===st.atoms[i].element&&a.element===xyz.atoms[i].element&&triple(a.xyz_angstrom)&&
    a.xyz_angstrom.every((x,k)=>close(x,st.atoms[i]['xyz'[k]])&&close(x,xyz.atoms[i]['xyz'[k]])))&&
    v.atoms.filter(a=>a.element==='Li').length===charge&&v.electrons===v.atoms.reduce((m,a)=>m+atomic[a.element],-charge)&&
    v.electrons%2===0&&v.electrons>=2&&v.electrons<=80)
  check(g.step_angstrom.every(x=>x>0))
  if(!run) check(typeof v.available==='boolean'&&Array.isArray(v.limitations)&&v.limitations.every(w=>typeof w==='string'))
}

export function verifyJob(p,j,prior,task='frontier') {
  check(j&&hex(j.id,32)&&j.project_id===p.id&&hex(j[task+'_run_id'],12)&&
    !p[task+'_runs']?.some(r=>r.run_id===j[task+'_run_id'])&&
    (!prior||j.id===prior.id&&j[task+'_run_id']===prior[task+'_run_id'])&&
    ['queued','running','success','failed','cancelled'].includes(j.status))
}
function focus(element) {
  if(!element?.isConnected) return
  element.focus({preventScroll:true})
  element.scrollIntoView({block:'nearest'})
}
export function fieldController({state,api,endpoint,dialog,load,toast,downloadPath,busy},config) {
  const {task,prefix,title,preview,createView,viewer,connect,verify,plot}=config
  const path='/'+task+'/'
  const {confirmFragments=false,example='水分子',progress='气相整体 SCF',budget='最长 300 秒'}=config
  const get=id=>$('#'+prefix+'-'+id)
  const approved=()=>get('consent')?.checked&&(!confirmFragments||get('fragments')?.checked)
  const byAction=suffix=>$('[data-act='+task+suffix+']')
  let current
  const live=c=>c&&c===current&&c.root.isConnected&&c.root.closest('dialog')?.open&&c.p===state.project&&c.p.id===c.pid&&
    c.p.updated_at===c.revision&&c.p.selected_plan_id===c.plan_id&&state.step===c.step
  function reset(c) {
    clearTimeout(c.timer)
    c.observer?.disconnect()
    c.detach?.()
    c.detach=null
    c.observer=null
    c.pending?.abort()
    c.pending=c.ticket=c.view=null
    c.root.inert=false
    c.root.removeAttribute('aria-busy')
  }
  function destroy() {
    if(current) reset(current)
    current=null
  }
  function open(trigger,id) {
    const p=state.project
    dialog(title+(id?'':' · 预览'),`<section id="${prefix}-body"></section><div role="status" id="${prefix}-status"></div>`,prefix+'-modal'+(id?' '+prefix+'-wide':''))
    return current={p,pid:p.id,step:state.step,plan_id:p.selected_plan_id,revision:p.updated_at,
      root:get('body'),trigger,id}
  }
  function fail(c,reason='本次核验已过期。') {
    if(!live(c)) return
    reset(c)
    get('status').textContent=''
    c.root.innerHTML=`<div id="${prefix}-error" class="stack" role="alert">${warnings([reason])}
      <p>${c.id?'请确认本批原始文件完整，或从历史项目重新打开。':`请核对本机服务、项目和电子态。可用「${esc(example)}」示例试算。`}不会自动运行。</p>
      <div class="row end wrap">${btn('close','关闭','','outline')}${btn(task+'Refresh',c.id?'重新核验':'重新预览','reset','primary')}</div></div>`
    focus(byAction('Refresh'))
  }
  function ready(c) {
    if(!live(c)||c.pending||!c.ticket||c.running) return false
    if(Date.now()>=c.expires) {fail(c);return false}
    return true
  }
  async function prepare(c) {
    if(!live(c)||c.pending||c.running||c.ticket) return
    const op=c.pending=new AbortController(),start=Date.now()
    $('#modal-title').textContent=title+(c.id?'':' · 预览')
    const q={plan_id:c.plan_id}
    if(c.id) q.run_id=c.id
    c.root.innerHTML=`<div class="row" role="status">${icon('spinner')} ${c.id?config.reading:'正核对输入结构与计算条件…'}</div>`
    try {
      const v=await api(endpoint(path+(c.id?'result':'preview')),q,false,op.signal)
      if(!live(c)||op!==c.pending) return
      await verify(c.p,v,c.id)
      if(!live(c)||op!==c.pending) return
      c.expires=start+v.expires_in*1000
      c.ticket={q:{...q,preview_id:v.preview_id},v}
      c.pending=null
      if(!ready(c)) return
      c.timer=setTimeout(()=>fail(c),c.expires-Date.now())
      if(c.id) {
        c.view=createView?createView(v):v
        c.root.innerHTML=viewer(c.view,c.p)
        c.detach=connect?.(c,ready)
      } else {
        c.root.innerHTML=preview(v,c.p)
        if(v.available) {
          const update=()=>{if(ready(c)) byAction('Run').disabled=!approved()}
          get('consent').onchange=update
          if(confirmFragments) get('fragments').onchange=update
        }
      }
      $('dialog.'+prefix+'-modal').scrollTop=0
    } catch(error) {
      if(live(c)&&!op.signal.aborted) fail(c,error.message)
    }
  }
  async function save(c,button) {
    if(!ready(c)) return
    const format=button.dataset.format
    const local=Object.hasOwn(config.local||{},format)
    if(c.id?!local&&format!=='download':format!=='inputs') return
    const name='MolWeave-'+task+(local?config.local[format].suffix:format==='inputs'?'-inputs.zip':'.zip')
    const op=c.pending=new AbortController()
    c.root.inert=true
    c.root.setAttribute('aria-busy','true')
    get('status').textContent='正在复核本次输入与原件…'
    try {
      const response=await api(endpoint(path+(local?'check':format)),c.ticket.q,local?false:{attachment:name},op.signal)
      if(!live(c)||op!==c.pending) return
      if(local) check(response?.valid===true&&response.run_id===c.id)
      const blob=local?await config.local[format].make(c.view,state.boot.version):response
      if(!live(c)||op!==c.pending) return
      c.pending=null
      if(!ready(c)) return
      check(blob?.size>0)
      const url=URL.createObjectURL(blob)
      downloadPath(url,name)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      get('status').textContent='核验通过，已请求下载 '+name
      c.root.inert=false
      c.root.removeAttribute('aria-busy')
      if(c.view) plot?.(c.view)
      focus(button)
    } catch(error) {
      if(live(c)&&!op.signal.aborted) fail(c,error.message)
    }
  }
  async function cancel(c,button) {
    if(!live(c)||!c.running||!c.task||c.cancelled||button.disabled) return
    button.disabled=true
    get('status').textContent='正在请求停止…'
    try {
      const j=await api(endpoint(path+'cancel'),{plan_id:c.plan_id,job_id:c.task.id})
      if(!live(c)||!c.running) return
      verifyJob(c.p,j,c.task,task)
      c.cancelled=true
      get('status').textContent='已请求停止，请等待任务返回最终状态。'
    } catch(error) {
      if(!live(c)||!c.running) return
      get('status').textContent='未收到取消回执。'+error.message
      button.disabled=false
    }
  }
  function run(previous,resume=false) {
    if(previous.running||previous.pending) return
    if(resume?!previous.task:!ready(previous)||!previous.ticket.v.available||!approved()) return
    const q=resume?null:{...previous.ticket.q,...(confirmFragments?{confirm_fragments:true}:{}),consent:true}
    return busy('正在核对本机'+title+'任务…',async()=>{
      const c=open(previous.trigger)
      Object.assign(c,{task:previous.task,running:true,cancelled:previous.cancelled,start:previous.start||Date.now()})
      const close=$('.'+prefix+'-modal header [data-act=close]')
      close.disabled=true
      $('#modal-title').textContent=title+' · 本机计算'
      c.root.innerHTML=`<div class="stack">
        <strong class="row">${icon('spinner')} ${progress} · ${config.calculating}</strong>
        <p tabindex="-1" id="${prefix}-progress"><span role="status" id="${prefix}-state">${resume?'正在核对原任务…':'正在提交本次已授权的任务…'}</span><span id="${prefix}-time"></span></p>
        <small>请保持本机服务运行，${budget}。未收敛、取消或文件未通过检查时，不提供${title}结果。</small>
        <div class="row end"> <button type="button" id="${prefix}-cancel" class="outline danger" disabled>请求取消</button></div></div>`
      const stop=get('cancel')
      stop.onclick=()=>cancel(c,stop)
      focus(get('progress'))
      const poll=()=>api('/api/jobs/'+c.task.id)
      try {
        let j=resume?await poll():await api(endpoint(path+'run'),q)
        while(live(c)) {
          verifyJob(c.p,j,c.task,task)
          c.task=j
          if(!['queued','running'].includes(j.status)) break
          if(!c.cancelled&&!get('status').textContent) stop.disabled=false
          get('state').textContent=j.message||'正在计算'
          get('time').textContent=' · '+Math.floor((Date.now()-c.start)/1000)+' 秒'
          await new Promise(resolve=>setTimeout(resolve,800))
          if(!live(c)) return
          j=await poll()
        }
        if(!live(c)) return
        stop.disabled=true
        c.running=false
        close.disabled=false
        if(j.status!=='success') {
          c.root.innerHTML=`<div class="stack" id="${prefix}-failed" role="alert"><h3>${j.status==='cancelled'?'计算已取消':c.cancelled?'取消后未保存结果':'本次计算未完成'}</h3>
            <p>${esc(j.message)}</p><small>本次不提供${title}。再次运行需重新预览并确认。</small>
            <div class="row end">${btn('close','关闭','','outline')}</div></div>`
          get('status').textContent=''
          focus($('button',get('failed')))
          return
        }
        close.disabled=true
        const p=await api(endpoint())
        if(!live(c)) return
        check(p?.id===c.pid&&p.selected_plan_id===c.plan_id)
        const h=history(p,j[task+'_run_id'],task),i=p[task+'_runs'].indexOf(h)
        load(p,3,false,true)
        const link=$(`[data-act=${task}View][data-i="${i}"]`)
        if(link?.closest('details')) link.closest('details').open=true
        setTimeout(()=>{if(state.project===p&&!$('dialog').open) focus(link)},0)
        toast(config.done)
      } catch(error) {
        if(!live(c)) return
        c.running=false
        close.disabled=false
        if(!c.task&&[403,409,422].includes(error.httpStatus)) return fail(c,error.message+' 请重新核对并预览。')
        $('#modal-title').textContent='任务状态待核对'
        c.root.innerHTML=`<div class="stack" id="${prefix}-unknown">${warnings([error.message])}
          <p>${c.task?'可继续查询已提交的任务，不会重新运行。':'未取得有效回执，请重新打开历史项目检查记录，避免重复计算。'}</p>
          <div class="row end wrap">${btn('close','关闭','','outline')}${c.task?btn(task+'Resume','继续查询原任务','reset','primary'):''}</div></div>`
        focus($('button',get('unknown')))
      }
    })
  }
  const action=fn=>b=>{
    const c=current
    if(live(c)&&c.root.contains(b)&&!b.disabled) return fn(c,b)
  }
  const chart=fn=>action((c,b)=>{
    if(!ready(c)||!c.view) return
    fn(c.view,b)
    plot(c.view)
  })
  const entry=fn=>b=>{
    if(!current&&!$('dialog').open&&b.isConnected&&[2,3].includes(state.step)) return fn(b)
  }
  const actions={
    [task+'Open']:entry(b=>prepare(open(b))),
    [task+'View']:entry(b=>{
      const id=state.project[task+'_runs']?.[Number(b.dataset.i)]?.run_id
      history(state.project,id,task)
      return prepare(open(b,id))
    }),
    [task+'Save']:action(save),
    [task+'Refresh']:action(c=>prepare(c)),
    [task+'Run']:action(c=>run(c)),
    [task+'Resume']:action(c=>run(c,true)),
    [task+'Files']:action(c=>{if(ready(c)) focus($('.'+prefix+'-footer button'))})
  }
  for(const [suffix,fn] of Object.entries(config.controls||{})) actions[task+suffix]=chart(fn)
  return {actions,destroy,get trigger(){return current?.trigger},get running(){return !!current?.running}}
}
