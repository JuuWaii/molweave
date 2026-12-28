import { $, $$, btn, esc, icon, warnings } from './ui.js'
import { draftXYZ } from './scene.js'
import { sha, digest } from './precision.js'
import { signed } from './difference-plot.js'
import { methods, preview, viewer } from './frontier-view.js'
import { createView, choose, strongest, nudge, planeName, symbol, unit, energy, fmt, position, nearestGrid,
  valueAt, range, layer, pointAt, drawPair, legend, sliceCSV, saveImage } from './frontier-plot.js'

const hex=(v,n)=>typeof v==='string'&&v.length===n&&/^[a-f0-9]+$/.test(v)
const triple=v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite)
const close=(x,y)=>Number.isFinite(y)&&Math.abs(x-y)<1e-8
const fields=['run_id','created_at','plan_id','system_id','status','method','basis','homo','lumo','gap_ev']
const atomic={H:1,Li:3,C:6,N:7,O:8,F:9}
const path='/frontier/'
function check(valid) {
  if(!valid) throw Error('轨道记录与所选方案、输入或计算批次不一致，无法使用。')
}
function history(p,id) {
  const records=p.frontier_runs?.filter(r=>r.run_id===id)
  check(hex(id,12)&&records?.length===1&&records[0].status==='success'&&records[0].plan_id===p.selected_plan_id)
  return records[0]
}
// Recheck the visible labels, XYZ, common box and run against the active
// project. Only the local service can reverify the original wavefunction files.
export async function verifyFrontier(p,v,run) {
  const plan=p.selected_plan_id,s=p.systems[0],st=p.structures[0],g=v?.grid
  const hf=plan==='hf-sto3g',charge=Number(plan==='li-pbe0-svp')
  check(Object.hasOwn(methods,plan)&&v?.plan_id===plan&&p.systems.length===1&&p.structures.length===1&&
    s.id==='s1'&&st.id===s.id&&v.system_id===s.id&&v.method===methods[plan][0]&&v.basis===methods[plan][1]&&
    v.charge===charge&&v.charge===s.charge&&v.multiplicity===1&&v.multiplicity===s.multiplicity&&
    v.reference===(hf?'RHF':'RKS')&&v.grid_level===(hf?null:3)&&v.conv_tol===1e-10&&v.max_cycle===80&&
    v.threads===1&&v.max_memory_mb===512&&v.timeout_seconds===300&&v.pyscf_version==='2.15.0'&&
    v.atom_count===st.atoms.length&&v.atom_count>=2&&v.atom_count<=(hf?12:24)&&Array.isArray(v.atoms)&&
    v.atoms.length===v.atom_count&&g?.size===49&&g.margin_bohr===4&&triple(g.step_angstrom)&&triple(g.origin_angstrom)&&
    Number.isSafeInteger(v.expires_in)&&v.expires_in>=1&&v.expires_in<=600&&
    typeof v.preview_id==='string'&&/^[\w-]{32}$/.test(v.preview_id)&&sha(v.input_sha256)&&
    typeof v.xyz==='string'&&v.xyz.length<10000&&v.xyz===st.xyz&&v.geometry_sha256===await digest(v.xyz)&&
    v.source_sha256===await digest(s.text)&&v.amplitude_unit==='bohr^(-3/2)'&&v.medium==='gas')
  check(v.fragment_count===(st.fragments?.length||0))
  const xyz=draftXYZ(v.xyz,false)
  check(xyz?.atoms.length===v.atom_count&&v.atoms.every((a,i)=>a.index===i+1&&Object.hasOwn(atomic,a.element)&&
    a.element===st.atoms[i].element&&a.element===xyz.atoms[i].element&&triple(a.xyz_angstrom)&&
    a.xyz_angstrom.every((x,k)=>close(x,st.atoms[i]['xyz'[k]])&&close(x,xyz.atoms[i]['xyz'[k]])))&&
    v.atoms.filter(a=>a.element==='Li').length===charge&&v.electrons===v.atoms.reduce((m,a)=>m+atomic[a.element],-charge)&&
    v.electrons%2===0&&v.electrons>=2&&v.electrons<=80)
  for(let i=0;i<3;i++) {
    const values=v.atoms.map(a=>a.xyz_angstrom[i]),margin=4*.52917721092
    check(close(Math.min(...values)-margin,g.origin_angstrom[i])&&
      close(Math.max(...values)+margin,g.origin_angstrom[i]+48*g.step_angstrom[i]))
  }
  if(run) {
    const h=history(p,run)
    check(Array.isArray(v.orbitals)&&v.orbitals.length===2+Number(v.homo>1)+Number(v.lumo<v.basis_functions)&&
      fields.every(k=>v[k]===h[k])&&Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string')&&
      v.levels?.length===v.basis_functions&&Number.isFinite(v.total_energy_eh)&&Number.isInteger(v.cycles)&&v.cycles>=1&&v.cycles<=80)
  } else {
    check(typeof v.available==='boolean'&&Array.isArray(v.limitations)&&v.limitations.every(w=>typeof w==='string'))
  }
}

export function verifyJob(p,j,prior) {
  check(j&&hex(j.id,32)&&j.project_id===p.id&&hex(j.frontier_run_id,12)&&
    !p.frontier_runs?.some(r=>r.run_id===j.frontier_run_id)&&
    (!prior||j.id===prior.id&&j.frontier_run_id===prior.frontier_run_id)&&
    ['queued','running','success','failed','cancelled'].includes(j.status))
}
function focus(element) {
  if(!element?.isConnected) return
  element.focus({preventScroll:true})
  element.scrollIntoView({block:'nearest'})
}
function plot(s) {
  const canvases=[$('#fo-plane-a'),$('#fo-plane-b')]
  const {g,omitted,coincident}=drawPair(canvases,s),z='xyz'.indexOf(s.axis)
  const p=position(s),limit=range(s)
  s.g=g
  const output=(target,text)=>{$(target).textContent=text}
  for(const k of ['a','b']) {
    const o=s[k]
    $('#fo-'+k).value=o.index
    output('#fo-energy-'+k,`占据 ${o.occupation}　${energy(o.energy_ev)} eV`)
    $('#fo-energy-'+k).title=o.energy_eh+' Eh'
    output('#fo-val-'+k,`ψ${k.toUpperCase()} = ${signed(valueAt(o,s.point))} ${unit}`)
    $('#fo-plane-'+k).setAttribute('aria-label',`轨道 ${k.toUpperCase()} · ${symbol(o)} · 第 ${o.index} 轨道，${planeName(s.axis)} 面振幅图`)
  }
  const label=`${s.axis.toUpperCase()} = ${fmt(p[z])} Å　${layer(s)+1} / 49`
  output('#fo-layer',label)
  $('#fo-slice').value=layer(s)+1
  $('#fo-slice').setAttribute('aria-valuetext',label)
  $$('.fo-tools [data-axis]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.axis===s.axis))
  legend($('#fo-color').getContext('2d'),401,14,limit)
  output('#fo-neg','−'+limit.toExponential(3))
  output('#fo-pos','+'+limit.toExponential(3))
  output('#fo-omit',(coincident?'斜线分隔重叠的原子投影，圈线按最近者绘制。':'')+
    (omitted?'本视角省略 '+omitted+' 个标签，完整编号见下方。':''))
  $('#fo-readout').innerHTML=`<strong>XYZ（Å）　${p.map(fmt).join(' , ')}</strong>
    <small>格号 ${s.point.map(i=>i+1).join(' , ')}　·　ψA ${signed(valueAt(s.a,s.point))}　·　ψB ${signed(valueAt(s.b,s.point))} ${unit}</small>`
  $('#fo-offsets').innerHTML=s.data.atoms.map(a=>`<div><strong>${a.element}${a.index}</strong>
    <span>XYZ（Å）　${a.xyz_angstrom.map(fmt).join(' , ')}</span>
    <span>${s.axis.toUpperCase()} 层距 ${fmt(a.xyz_angstrom[z]-p[z])} Å</span></div>`).join('')
}
function connect(c,ready) {
  const s=c.view
  const update=(fn,reset=false)=>{
    if(!ready(c)) return
    fn()
    if(reset) $('#fo-atom').value=''
    plot(s)
  }
  $('#fo-slice').oninput=e=>update(()=>{s.point['xyz'.indexOf(s.axis)]=Number(e.target.value)-1},true)
  $('#fo-atom').onchange=e=>update(()=>{
    const a=s.data.atoms[Number(e.target.value)-1]
    if(a) s.point=nearestGrid(s,a.xyz_angstrom)
  })
  $('#fo-atoms').onchange=e=>update(()=>{s.atoms=e.target.checked})
  $('#fo-full').onchange=e=>update(()=>{s.local=!e.target.checked})
  for(const k of ['a','b']) {
    $('#fo-'+k).onchange=e=>update(()=>choose(s,k,Number(e.target.value)))
    const canvas=$('#fo-plane-'+k)
    canvas.onkeydown=e=>{
      if(e.metaKey||e.altKey||e.ctrlKey||!ready(c)||!nudge(s,e.key,e.shiftKey?5:1)) return
      e.preventDefault()
      $('#fo-atom').value=''
      plot(s)
    }
    canvas.onclick=e=>update(()=>{
      const r=canvas.getBoundingClientRect()
      s.point=pointAt(s,s.g,(e.clientX-r.left)*s.g.width/r.width,(e.clientY-r.top)*s.g.height/r.height)
    },true)
  }
  plot(s)
  c.observer=new ResizeObserver(()=>{if(ready(c)) plot(s)})
  c.observer.observe($('#fo-plane-a'))
}

export function frontierController({state,api,endpoint,dialog,load,toast,downloadPath,busy}) {
  let current
  const live=c=>c&&c===current&&c.root.isConnected&&c.p===state.project&&c.p.id===c.pid&&
    c.p.updated_at===c.revision&&c.p.selected_plan_id===c.plan_id&&state.step===c.step
  function reset(c) {
    clearTimeout(c.timer)
    c.observer?.disconnect()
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
    dialog('前线轨道对照'+(id?'':' · 预览'),'<section id="fo-body"></section><div role="status" id="fo-status"></div>',id?'fo-modal fo-wide':'fo-modal')
    return current={p,pid:p.id,step:state.step,plan_id:p.selected_plan_id,revision:p.updated_at,
      root:$('#fo-body'),trigger,id}
  }
  function fail(c,reason='本次核验已过期。') {
    if(!live(c)) return
    reset(c)
    $('#fo-status').textContent=''
    c.root.innerHTML=`<div id="fo-error" class="stack" role="alert">${warnings([reason])}
      <p>${c.id?'请确认本批原始文件完整，或从历史项目重新打开。':'请核对本机服务、项目和电子态。可用「水分子」示例试算。'}不会自动运行。</p>
      <div class="row end wrap">${btn('close','关闭','','outline')}${btn('frontierRefresh',c.id?'重新核验':'重新预览','reset','primary')}</div></div>`
    focus($('[data-act=frontierRefresh]'))
  }
  function ready(c) {
    if(!live(c)||c.pending||!c.ticket||c.running) return false
    if(Date.now()>=c.expires) {fail(c);return false}
    return true
  }
  async function prepare(c) {
    if(!live(c)||c.pending||c.running||c.ticket) return
    const op=c.pending=new AbortController(),start=Date.now()
    const q={plan_id:c.plan_id}
    if(c.id) q.run_id=c.id
    c.root.innerHTML=`<div class="row" role="status">${icon('spinner')} ${c.id?'正核对本批结构、能级与轨道文件…':'正核对输入结构与计算条件…'}</div>`
    try {
      const v=await api(endpoint(path+(c.id?'result':'preview')),q,false,op.signal)
      if(!live(c)||op!==c.pending) return
      await verifyFrontier(c.p,v,c.id)
      if(!live(c)||op!==c.pending) return
      c.expires=start+v.expires_in*1000
      c.ticket={q:{...q,preview_id:v.preview_id},v}
      c.pending=null
      if(!ready(c)) return
      c.timer=setTimeout(()=>fail(c),c.expires-Date.now())
      if(c.id) {
        c.view=createView(v)
        c.root.innerHTML=viewer(c.view)
        connect(c,ready)
      } else {
        c.root.innerHTML=preview(v)
        if(v.available) $('#fo-consent').onchange=e=>{
          if(ready(c)) $('[data-act=frontierRun]').disabled=!e.target.checked
        }
      }
      $('dialog.fo-modal').scrollTop=0
    } catch(error) {
      if(live(c)&&!op.signal.aborted) fail(c,error.message)
    }
  }
  async function save(c,button) {
    if(!ready(c)) return
    const format=button.dataset.format
    const local=['png','csv'].includes(format)
    if(c.id?!local&&format!=='download':format!=='inputs') return
    const name='MolWeave-frontier'+(local?'-slice.'+format:format==='inputs'?'-inputs.zip':'.zip')
    const op=c.pending=new AbortController()
    c.root.inert=true
    c.root.setAttribute('aria-busy','true')
    $('#fo-status').textContent='正在复核本次输入与原件…'
    try {
      const response=await api(endpoint(path+(local?'check':format)),c.ticket.q,local?false:{attachment:name},op.signal)
      if(!live(c)||op!==c.pending) return
      if(local) check(response?.valid===true&&response.run_id===c.id)
      const blob=format==='png'?await saveImage(c.view,state.boot.version):
        format==='csv'?new Blob([sliceCSV(c.view)],{type:'text/csv;charset=utf-8'}):response
      if(!live(c)||op!==c.pending) return
      c.pending=null
      if(!ready(c)) return
      check(blob?.size>0)
      const url=URL.createObjectURL(blob)
      downloadPath(url,name)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      $('#fo-status').textContent='核验通过，已请求下载 '+name
      c.root.inert=false
      c.root.removeAttribute('aria-busy')
      if(c.view) plot(c.view)
      focus(button)
    } catch(error) {
      if(live(c)&&!op.signal.aborted) fail(c,error.message)
    }
  }
  async function cancel(c,button) {
    if(!live(c)||!c.running||!c.task||c.cancelled||button.disabled) return
    button.disabled=true
    $('#fo-status').textContent='正在请求停止…'
    try {
      const j=await api(endpoint(path+'cancel'),{plan_id:c.plan_id,job_id:c.task.id})
      if(!live(c)||!c.running) return
      verifyJob(c.p,j,c.task)
      c.cancelled=true
      $('#fo-status').textContent='已请求停止，请等待任务返回最终状态。'
    } catch(error) {
      if(!live(c)||!c.running) return
      $('#fo-status').textContent='未收到取消回执。'+error.message
      button.disabled=false
    }
  }
  function run(previous,resume=false) {
    if(previous.running||previous.pending) return
    if(resume?!previous.task:!ready(previous)||!previous.ticket.v.available||!$('#fo-consent')?.checked) return
    const q=resume?null:{...previous.ticket.q,consent:true}
    return busy('正在核对本机前线轨道任务…',async()=>{
      const c=open(previous.trigger)
      Object.assign(c,{task:previous.task,running:true,cancelled:previous.cancelled,start:previous.start||Date.now()})
      const close=$('.fo-modal header [data-act=close]')
      close.disabled=true
      $('#modal-title').textContent='前线轨道对照 · 本机计算'
      c.root.innerHTML=`<div class="stack">
        <strong class="row">${icon('spinner')} 气相整体 SCF · 生成同盒轨道文件</strong>
        <p tabindex="-1" id="fo-progress"><span role="status" id="fo-state">${resume?'正在核对原任务…':'正在提交本次已授权的任务…'}</span><span id="fo-time"></span></p>
        <small>请保持本机服务运行，最长 300 秒。未收敛、取消或文件未通过检查时，不提供轨道图。</small>
        <div class="row end"> <button type="button" id="fo-cancel" class="outline danger" disabled>请求取消</button></div></div>`
      const stop=$('#fo-cancel')
      stop.onclick=()=>cancel(c,stop)
      focus($('#fo-progress'))
      const poll=()=>api('/api/jobs/'+c.task.id)
      try {
        let j=resume?await poll():await api(endpoint(path+'run'),q)
        while(live(c)) {
          verifyJob(c.p,j,c.task)
          c.task=j
          if(!['queued','running'].includes(j.status)) break
          if(!c.cancelled&&!$('#fo-status').textContent) stop.disabled=false
          $('#fo-state').textContent=j.message||'正在计算'
          $('#fo-time').textContent=' · '+Math.floor((Date.now()-c.start)/1000)+' 秒'
          await new Promise(resolve=>setTimeout(resolve,800))
          if(!live(c)) return
          j=await poll()
        }
        if(!live(c)) return
        stop.disabled=true
        c.running=false
        close.disabled=false
        if(j.status!=='success') {
          c.root.innerHTML=`<div class="stack" id="fo-failed" role="alert"><h3>${j.status==='cancelled'?'计算已取消':c.cancelled?'取消后未保存结果':'本次计算未完成'}</h3>
            <p>${esc(j.message)}</p><small>本次不提供轨道对照。再次运行需重新预览并确认。</small>
            <div class="row end">${btn('close','关闭','','outline')}</div></div>`
          $('#fo-status').textContent=''
          focus($('#fo-failed button'))
          return
        }
        close.disabled=true
        const p=await api(endpoint())
        if(!live(c)) return
        check(p?.id===c.pid&&p.selected_plan_id===c.plan_id)
        const h=history(p,j.frontier_run_id),i=p.frontier_runs.indexOf(h)
        load(p,3,false,true)
        const link=$(`[data-act=frontierView][data-i="${i}"]`)
        if(link?.closest('details')) link.closest('details').open=true
        setTimeout(()=>{if(state.project===p&&!$('dialog').open) focus(link)},0)
        toast('已保存前线轨道。点「对照轨道」查看本次 HOMO 和 LUMO。')
      } catch(error) {
        if(!live(c)) return
        c.running=false
        close.disabled=false
        if(!c.task&&[403,409,422].includes(error.httpStatus)) return fail(c,error.message+' 请重新核对并预览。')
        $('#modal-title').textContent='任务状态待核对'
        c.root.innerHTML=`<div class="stack" id="fo-unknown">${warnings([error.message])}
          <p>${c.task?'可继续查询已提交的任务，不会重新运行。':'未取得有效回执，请重新打开历史项目检查记录，避免重复计算。'}</p>
          <div class="row end wrap">${btn('close','关闭','','outline')}${c.task?btn('frontierResume','继续查询原任务','reset','primary'):''}</div></div>`
        focus($('#fo-unknown button'))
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
    frontierOpen:entry(b=>prepare(open(b))),
    frontierView:entry(b=>{
      const id=state.project.frontier_runs?.[Number(b.dataset.i)]?.run_id
      history(state.project,id)
      return prepare(open(b,id))
    }),
    frontierSave:action(save),
    frontierFiles:action(c=>{if(ready(c)) focus($('.fo-footer button'))}),
    frontierRefresh:action(c=>prepare(c)),
    frontierRun:action(c=>run(c)),
    frontierResume:action(c=>run(c,true)),
    frontierAxis:chart((s,b)=>{if(['x','y','z'].includes(b.dataset.axis)) s.axis=b.dataset.axis}),
    frontierStrong:chart(s=>{strongest(s);$('#fo-atom').value=''}),
    frontierSwap:chart(s=>choose(s,'a',s.b.index))
  }
  return {actions,destroy,get trigger(){return current?.trigger},get running(){return !!current?.running}}
}
