import { $, $$, btn, esc, icon } from './ui.js'
import { Scene, draftXYZ } from './scene.js'
import { supportedFrom } from './releases.js'
import { attachComparison } from './ir-compare.js'
import { digest, sha } from './precision.js'
import { completeFrequencies, waveNumber } from './vibrations.js'
import { motion, largest } from './isotope-view.js'
import { groupAt, initialMode, plotRange, closePair, nearestGroup, plot, reader, modeOptions, summary, reading, table } from './infrared-view.js'

const invalid='无法核对这次红外数据的来源、频率或偶极导数。'
const check=ok=>{if(!ok) throw Error(invalid)}
const same=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((n,i)=>n===b[i])
const finite=Number.isFinite
const vector=v=>Array.isArray(v)&&v.length===3&&v.every(finite)
const near=(a,b)=>finite(a)&&finite(b)&&Math.abs(a-b)<=1e-9*Math.max(Math.abs(a),Math.abs(b))
const versions=supportedFrom('0.61.0')
const route='/xtb/infrared/'
const filename='MolWeave-infrared.zip'

export function infraredQuery(p,r) {
  check(completeFrequencies(p,r)&&r.infrared===true&&p.updated_at&&p.id&&/^[a-f0-9]{12}$/.test(r.run_id))
  return {plan_id:p.selected_plan_id,run_id:r.run_id,updated_at:p.updated_at}
}

// Reject a wrong stencil or a malformed plot before attaching handlers. The
// source replay and the physical calculation belong to the local service.
export function checkStencil(s,r,k,tolerance,floor) {
  check(s?.step_angstrom===r.steps_angstrom[k]&&Array.isArray(s.groups)&&Array.isArray(s.modes)&&
    s.modes.length===r.mode_count&&s.groups.length<=r.mode_count&&
    s.negative_count===s.modes.filter(m=>m.frequency_cm1<0).length&&
    s.low_count===s.modes.filter(m=>Math.abs(m.frequency_cm1)<100).length)
  const members=[]
  for(const [i,m] of s.modes.entries()) {
    const f=m.frequency_cm1,target=r.modes[i][k?'check_frequency_cm1':'frequency_cm1']
    check(m.index===i+1&&finite(f)&&Math.abs(f-target)<=1e-5&&(!i||f>=s.modes[i-1].frequency_cm1)&&
      vector(m.derivative_e_sqrt_u)&&near(m.strength_e2_u,m.derivative_e_sqrt_u.reduce((sum,d)=>sum+d*d,0))&&
      m.strength_e2_u>=0&&Array.isArray(m.displacements)&&m.displacements.length===r.atom_count&&
      m.displacements.every(vector)&&Math.abs(Math.max(...m.displacements.map(v=>Math.hypot(...v)))-1)<1e-6)
    if(f<=0) {check(m.group_index===null);continue}
    // Compare with the first member, not the immediately preceding mode.
    if(!members.length||f-members.at(-1)[0].frequency_cm1>tolerance) members.push([])
    check(m.group_index===members.length)
    members.at(-1).push(m)
  }
  check(members.length===s.groups.length)
  const sums=members.map(ms=>ms.reduce((sum,m)=>sum+m.strength_e2_u,0))
  // Use the verified service sums for decisions at the floating-point floor.
  const top=Math.max(0,...s.groups.map(g=>g.strength_e2_u))
  check(top>floor?near(top,s.max_strength_e2_u):s.max_strength_e2_u===null)
  for(const [i,g] of s.groups.entries()) {
    const ms=members[i],lo=ms[0].frequency_cm1,hi=ms.at(-1).frequency_cm1
    check(g.index===i+1&&same(g.mode_indices,ms.map(m=>m.index))&&g.min_cm1===lo&&g.max_cm1===hi&&
      near(g.frequency_cm1,ms.reduce((sum,m)=>sum+m.frequency_cm1,0)/ms.length)&&
      near(g.strength_e2_u,sums[i])&&g.low===(lo<100))
    if(g.strength_e2_u<=floor) check(g.relative===null)
    else check(g.relative>0&&g.relative<=100&&near(g.relative,100*sums[i]/top))
  }
}

export async function verifyInfrared(p,r,boot,v) {
  const q=infraredQuery(p,r)
  check(v&&Object.entries(q).every(([key,value])=>v[key]===value)&&v.project_id===p.id&&v.version===boot.version&&
    versions.includes(v.source_version)&&v.tblite_version==='0.8.0'&&sha(v.source_sha256)&&
    typeof v.preview_id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)&&
    Number.isInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=3600&&
    ['source_run_id','atom_count','charge','multiplicity','linear','rigid_modes','mode_count','evaluations',
      'max_force_eh_bohr','method','basis'].every(k=>v[k]===r[k])&&
    ['geometry_sha256','input_sha256','output_sha256','hessian_sha256'].every(k=>sha(v[k])&&v[k]===r[k])&&
    same(v.elements,p.structures[0].atoms.map(a=>a.element))&&same(v.masses_amu,r.masses_amu)&&
    v.masses_amu.length===r.atom_count&&v.masses_amu.every(n=>finite(n)&&n>0)&&
    vector(v.center_dipole_e_bohr)&&Array.isArray(v.warnings)&&v.warnings.every(s=>typeof s==='string')&&
    finite(v.signal_floor_e2_u)&&finite(v.base_floor_e2_u)&&v.signal_floor_e2_u>=v.base_floor_e2_u&&
    v.base_floor_e2_u>0&&v.group_tolerance_cm1===5&&typeof v.normalization_blocked==='boolean'&&
    finite(v.step_difference_norm_e_sqrt_u)&&v.step_difference_norm_e_sqrt_u>=0&&
    Array.isArray(v.derivative_norms_e_sqrt_u)&&v.derivative_norms_e_sqrt_u.length===2&&
    v.derivative_norms_e_sqrt_u.every(n=>finite(n)&&n>=0)&&
    Array.isArray(v.stencils)&&v.stencils.length===2&&typeof v.xyz==='string')
  const geometry=draftXYZ(v.xyz)
  check(geometry&&same(geometry.atoms.map(a=>a.element),v.elements)&&await digest(v.xyz)===v.geometry_sha256)
  v.stencils.forEach((s,k)=>checkStencil(s,r,k,v.group_tolerance_cm1,v.signal_floor_e2_u))
  if(v.normalization_blocked) check(v.stencils.every(s=>s.max_strength_e2_u===null))
  else check(v.signal_floor_e2_u===v.base_floor_e2_u)
  return geometry
}

export function infrared({state,api,endpoint,dialog,downloadPath}) {
  let active
  const live=c=>c&&active===c&&c.root.isConnected&&state.step===3&&state.project===c.p&&c.p.id===c.pid&&
    c.p.selected_plan_id===c.q.plan_id&&c.p.updated_at===c.q.updated_at&&c.p.results[c.index]===c.r&&c.r.run_id===c.q.run_id
  const status=(c,text,bad=false)=>{
    c.status.textContent=text
    c.status.classList.toggle('ir-risk',bad)
    c.root.setAttribute('aria-busy',String(!!c.op))
  }
  const action=(c,name)=>$('[data-act=infrared'+name+']',c.root)
  function stop(c) {
    if(!c.animation) return
    cancelAnimationFrame(c.animation)
    c.animation=0
    const b=action(c,'Play')
    if(b) {b.innerHTML=icon('play')+'播放';b.setAttribute('aria-pressed','false')}
  }
  function reset(c) {
    c.comparison?.close()
    c.comparison=null
    c.op?.abort()
    c.op=null
    stop(c)
    clearTimeout(c.timer)
    c.scene?.destroy()
    c.scene=c.view=null
  }
  function destroy() {
    if(active) reset(active)
    active=null
  }
  function failure(c,reason) {
    reset(c)
    status(c,reason,true)
    c.root.innerHTML=`<p>请检查原松弛、频率与总偶极文件是否齐全。项目或本机服务已变动时请重开项目。</p>
      <div>${btn('infraredRetry','重新核对','reset','outline')}</div>`
    action(c,'Retry').focus()
  }
  function fresh(c) {
    if(!live(c)||!c.view) return false
    if(Date.now()<c.expires) return true
    failure(c,'本次棒谱已过期，请重新核对来源。')
    return false
  }
  async function request(c,download=false) {
    if(!live(c)||c.op||download&&!fresh(c)) return
    const op=c.op=new AbortController(),start=Date.now()
    const body=download?{...c.q,source_sha256:c.view.source_sha256,preview_id:c.view.preview_id}:c.q
    if(download) {
      stop(c)
      action(c,'Download').disabled=true
      action(c,'Download').innerHTML=icon('spinner')+'正在复核…'
    } else c.root.replaceChildren()
    status(c,download?'正在复核原件并准备 ZIP…':'正在本机核对双步长梯度、总偶极和振型…')
    try {
      const reply=await api(endpoint(route+(download?'download':'view')),body,download?{attachment:filename}:false,op.signal)
      if(!live(c)||c.op!==op) return
      if(download) {
        if(!fresh(c)) return
        check(reply.size>0)
        const url=URL.createObjectURL(reply)
        try {downloadPath(url,filename)}
        finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        c.op=null
        action(c,'Download').innerHTML=icon('download')+'下载红外 ZIP'
        action(c,'Download').disabled=false
        status(c,'已生成红外核对包，请先检查结构和逐点数据再分享。')
        return
      }
      const geometry=await verifyInfrared(c.p,c.r,state.boot,reply)
      if(!live(c)||c.op!==op) return
      c.op=null
      c.view=reply
      c.expires=start+reply.expires_in*1000
      if(!fresh(c)) return
      c.timer=setTimeout(()=>{if(live(c)&&c.view===reply) failure(c,'本次预览已过期，请重新核对。')},c.expires-Date.now())
      status(c,'')
      present(c,geometry)
    } catch(e) {
      if(live(c)&&!op.signal.aborted) failure(c,e.message===invalid?invalid:
        e.httpStatus===409?'原件、项目或预览状态已变化，本次未使用旧结果。':'未能核验本次红外资料，请检查本机服务和项目原件。')
    }
  }
  function open(trigger) {
    if(active||state.step!==3) return
    const p=state.project,index=Number(trigger.dataset.i),r=p.results[index]
    const q=infraredQuery(p,r)
    dialog('红外棒谱','<div id="ir-status" role="status"></div><div id="ir-body"></div>','ir-modal')
    const c=active={trigger,p,pid:p.id,index,r,q,root:$('#ir-body'),status:$('#ir-status')}
    return request(c)
  }
  function frame(c,i,quick=false) {
    if(!c.frames?.[i]) return
    const slider=$('#ir-frame',c.root),title=i===10?'中心':i<10?'负向':'正向'
    slider.value=i
    slider.setAttribute('aria-valuetext',`${title} · ${i+1}/21`)
    $('#ir-frame-label',c.root).textContent=title
    c.scene.data.atoms=c.frames[i]
    if(c.scene.measuring) c.scene.hint()
    c.scene.request(quick)
  }
  function play(c,button) {
    if(c.animation) {stop(c);frame(c,Number($('#ir-frame',c.root).value));return}
    button.innerHTML=icon('pause')+'暂停'
    button.setAttribute('aria-pressed','true')
    let last=0,i=Number($('#ir-frame',c.root).value),step=1
    const advance=time=>{
      if(!fresh(c)) return
      if(time-last>=70) {
        if(i===20) step=-1
        if(i===0) step=1
        i+=step
        frame(c,i,true)
        last=time
      }
      c.animation=requestAnimationFrame(advance)
    }
    c.animation=requestAnimationFrame(advance)
  }
  document.addEventListener('visibilitychange',()=>{if(active&&document.hidden) stop(active)})

  function draw(c) {
    const s=c.stencil,g=groupAt(s,c.mode),track=$('#ir-track',c.root)
    c.range=plotRange(s,g,c.zoom)
    $('#ir-title',c.root).textContent=s.max_strength_e2_u===null?'峰组位置 · 不归一化':'相对棒高 · 全谱最大为 100'
    $('#ir-factor',c.root).textContent=c.zoom+'×'
    action(c,'ZoomIn').disabled=!g||c.zoom>=64
    action(c,'ZoomOut').disabled=action(c,'Reset').disabled=c.zoom===1
    c.pair=c.zoom<64?closePair(s,g,c.range):null
    $('#ir-close',c.root).hidden=!c.pair
    if(c.pair) action(c,'Pair').textContent=`放大相邻峰组 ${c.pair.a.index} 与 ${c.pair.b.index}`
    track.innerHTML=plot(s,g,c.range)
    track.tabIndex=s.groups.length?0:-1
    if(s.groups.length) {
      track.setAttribute('role','slider')
      track.setAttribute('aria-valuemin','1')
      track.setAttribute('aria-valuemax',String(s.groups.length))
      track.setAttribute('aria-valuenow',String(g?.index||1))
      track.setAttribute('aria-valuetext',g?`峰组 ${g.index}，${waveNumber(g.frequency_cm1)} cm⁻¹，${g.relative===null?'不归一化':'相对棒高 '+g.relative.toPrecision(5)}`:'非正振型，方向键选择正实峰组')
    } else for(const attr of ['role','aria-valuemin','aria-valuemax','aria-valuenow','aria-valuetext']) track.removeAttribute(attr)
  }
  function choose(c,index) {
    const m=c.stencil.modes[index-1]
    if(!m) return
    stop(c)
    c.selected[c.side]=index
    c.mode=m
    if(!m.group_index) c.zoom=1
    $('#ir-mode',c.root).value=index
    action(c,'Prev').disabled=index===1
    action(c,'Next').disabled=index===c.stencil.modes.length
    $('#ir-reading',c.root).innerHTML=reading(c.stencil,m)
    for(const button of $$('[data-act=infraredRow]',c.root)) {
      const selected=Number(button.dataset.mode)===index
      button.setAttribute('aria-pressed',String(selected))
      button.closest('tr').classList.toggle('ir-current',selected)
    }
    draw(c)
    c.frames=Array.from({length:21},(_,i)=>motion(c.geometry,m,i))
    c.scene.frameBounds=[...c.frames[0],...c.frames.at(-1)]
    c.scene.highlight(largest(m))
    $('.scene-title',c.root).innerHTML=`<h2>振型 ${index}</h2>`
    frame(c,10)
    c.comparison?.sync()
  }
  function step(c,side) {
    const s=c.view.stencils[side]
    if(!s||c.side===side) return
    c.comparison?.close()
    c.side=side
    c.stencil=s
    c.zoom=1
    for(const b of $$('[data-act=infraredStep]',c.root)) b.setAttribute('aria-pressed',String(Number(b.dataset.step)===side))
    $('#ir-mode',c.root).innerHTML=modeOptions(s)
    $('#ir-summary',c.root).innerHTML=summary(s)
    $('#ir-table-step',c.root).textContent=`· ${s.step_angstrom.toFixed(3)} Å`
    $('#ir-rows',c.root).innerHTML=table(s)
    choose(c,c.selected[side])
  }
  function present(c,geometry) {
    c.root.innerHTML=reader(c.view)
    c.geometry=geometry
    c.side=null
    c.selected=c.view.stencils.map(initialMode)
    c.scene=new Scene($('.scene',c.root))
    c.scene.set({...geometry},'','','')
    c.scene.zoom=.82
    c.scene.labels=geometry.atoms.length<=8
    $('#ir-mode',c.root).onchange=e=>{if(fresh(c)) choose(c,Number(e.target.value))}
    $('#ir-frame',c.root).oninput=e=>{if(fresh(c)){stop(c);frame(c,e.target.valueAsNumber)}}
    const track=$('#ir-track',c.root)
    function selectGroup(group) {
      if(group) choose(c,group.mode_indices[0])
    }
    track.onclick=e=>{
      if(!fresh(c)) return
      const box=track.getBoundingClientRect()
      selectGroup(nearestGroup(c.stencil,c.range,(e.clientX-box.x)/box.width))
    }
    track.onkeydown=e=>{
      if(!fresh(c)) return
      const groups=c.stencil.groups,n=groups.length,g=c.mode.group_index||0
      const keys={Home:n,End:1,ArrowLeft:g+1,ArrowUp:g+1,ArrowRight:g-1,ArrowDown:g-1}
      if(n&&Object.hasOwn(keys,e.key)) {
        e.preventDefault()
        selectGroup(groups[Math.min(n,Math.max(1,keys[e.key]))-1])
      }
    }
    step(c,0)
    c.comparison=attachComparison({
      root:c.root,kind:'xtb',view:c.view,getSide:()=>c.side,getMode:()=>c.mode,
      select:i=>choose(c,i),fresh:()=>fresh(c),downloadPath,
      prepare:()=>{if(c.op) return false;stop(c);status(c,'');return true},
      invalidate:reason=>failure(c,reason),
      verify:signal=>api(endpoint(route+'verify'),{...c.q,preview_id:c.view.preview_id,source_sha256:c.view.source_sha256},false,signal)
    })
    action(c,'Step').focus({preventScroll:true})
  }
  const withView=fn=>button=>{if(fresh(active)&&active.root.contains(button)) return fn(active,button)}
  const zoom=factor=>withView(c=>{c.zoom=Math.max(1,Math.min(64,c.zoom*factor));draw(c)})
  const actions={
    infraredOpen:open,
    infraredRetry:()=>request(active),
    infraredDownload:withView(c=>request(c,true)),
    infraredStep:withView((c,b)=>step(c,Number(b.dataset.step))),
    infraredPrev:withView(c=>choose(c,c.mode.index-1)),
    infraredNext:withView(c=>choose(c,c.mode.index+1)),
    infraredMember:withView((c,b)=>{
      const index=Number(b.dataset.mode)
      choose(c,index)
      $('[data-act=infraredMember][data-mode="'+index+'"]',c.root)?.focus({preventScroll:true})
    }),
    infraredRow:withView((c,b)=>{
      choose(c,Number(b.dataset.mode))
      const selector=$('#ir-mode',c.root)
      selector.focus({preventScroll:true})
      $('#ir-reading',c.root).scrollIntoView({block:'center'})
    }),
    infraredPlay:withView(play),
    infraredCenter:withView(c=>{stop(c);frame(c,10)}),
    infraredPair:withView(c=>{
      if(!c.pair) return
      const {a,b,gap}=c.pair
      const target=c.mode.group_index===b.index?b:a
      const mode=target.index===c.mode.group_index?c.mode.index:target.mode_indices[0]
      while(c.zoom<64&&plotRange(c.stencil,target,c.zoom).span>5*gap) c.zoom*=2
      choose(c,mode)
      $('#ir-track',c.root).focus({preventScroll:true})
    }),
    infraredZoomIn:zoom(2),infraredZoomOut:zoom(.5),infraredReset:zoom(0)
  }
  return {actions,destroy,get trigger(){return active?.trigger}}
}
