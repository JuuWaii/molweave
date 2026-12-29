// One file, one preview. Only the currently visible reader has a live Scene.
// Never forward a combined file to either single-job endpoint.
import { $ } from './ui.js'
import { draftXYZ } from './scene.js'
import { validateOpt } from './g09-opt.js'
import { fileRequest, validateModes } from './g09-vibrations.js'
import { combinedStart, combinedResult } from './g09-combined-view.js'

const prefix='/api/gaussian/combined/'
const archive='MolWeave-G09-combined.zip'
const invalid='无法核对两段来源、优化末步或振型。请重新选择完整的 Opt Freq 连算日志。'
const expired='连算预览已失效，请重新选择日志或示例。'
const changed='无法重读同一份日志或文件已改变，请重新选择。'
const check=condition=>{if(!condition) throw Error(invalid)}
const ordered=(...lines)=>lines.every((n,i)=>Number.isSafeInteger(n)&&n>0&&(!i||lines[i-1]<n))

// The service checks handedness and proper rotation. Independently reject
// views with swapped step or mode geometry before drawing the two scenes.
function validateAlignment(last,geometry,d) {
  const a=draftXYZ(last.xyz,false).atoms,b=geometry.atoms
  const rounded=Math.sqrt(3)*1e-6,limit=2*rounded+1e-10
  check(d.rmsd_a<=rounded+1e-10&&d.max_residual_a<=limit&&d.max_distance_delta_a<=limit)
  const distance=(p,q)=>Math.hypot(p.x-q.x,p.y-q.y,p.z-q.z)
  let max=0
  for(let i=1;i<a.length;i++) for(let j=0;j<i;j++)
    max=Math.max(max,Math.abs(distance(a[i],a[j])-distance(b[i],b[j])))
  check(Math.abs(max-d.max_distance_delta_a)<=1e-10)
}

export function validateCombined(v,parsed,version) {
  const example=parsed.query.example
  check(v?.opt&&v.freq&&v.checks&&(!example||example==='matched')&&v.example===!!example)
  const {opt:o,freq:f,checks:d,thermo:t}=v
  for(const key of ['version','example','synthetic','source_sha256','preview_id','expires_in'])
    check(v[key]===o[key]&&o[key]===f[key])
  const bounds=validateOpt(o,example?{query:{example:'converged'}}:parsed,version)
  const geometry=validateModes(f,example?{query:{example:true}}:parsed,version)
  for(const key of ['revision','method','scf_method','basis','charge','multiplicity','atom_count'])
    check(o[key]===f[key])
  check(o.elements.every((e,i)=>f.elements[i]===e)&&o.status==='converged'&&
    o.end_line===o.termination_line&&f.end_line===f.termination_line&&v.link_line===f.start_line&&
    ordered(o.start_line,o.route_line,o.end_line,f.start_line,f.route_line,f.charge_line,
      f.orientation_line,f.basis_line,f.scf_line,f.frequency_line,f.end_line))
  if(f.checkpoint_line!=null) check(ordered(f.route_line,f.checkpoint_line,f.charge_line))
  if(f.stationary_check!=null) {
    const tail=f.stationary_check
    check(ordered(f.modes.at(-1).last_atom_line,tail.step_line,tail.table_line,tail.status_line,f.end_line))
  }
  const last=o.steps.at(-1)
  check(typeof f.energy_printed==='string'&&[last.energy_printed,f.energy_printed].every(s=>/^[+-]?\d{1,8}\.\d{6,16}$/.test(s))&&
    Number(f.energy_printed)===f.energy_eh&&
    [d.rmsd_a,d.max_residual_a,d.max_distance_delta_a,d.energy_tolerance_eh].every(x=>Number.isFinite(x)&&x>=0)&&
    Number.isFinite(d.energy_delta_eh)&&Math.abs(d.energy_delta_eh)<=d.energy_tolerance_eh&&
    Math.abs(f.energy_eh-last.energy_eh-d.energy_delta_eh)<=
      2*Number.EPSILON*Math.max(1,Math.abs(f.energy_eh),Math.abs(last.energy_eh)))
  validateAlignment(last,geometry,d)
  check(Array.isArray(v.warnings)&&v.warnings.every(s=>typeof s==='string'&&s.length<=512))
  check(t===null||t&&[t.temperature_k,t.pressure_atm,t.zpe_eh].every(x=>Number.isFinite(x)&&x>0)&&
    Number.isFinite(t.gibbs_eh)&&ordered(f.modes.at(-1).last_atom_line,t.temperature_line,t.zpe_line,t.gibbs_line,f.end_line))
  return {bounds,geometry}
}

export function gaussianCombined({state,api,dialog,downloadPath,opt,freq}) {
  let active
  const live=c=>active===c&&c.root.isConnected&&c.root.closest('dialog')?.open&&
    state.step===c.step&&state.project===c.project&&state.project?.selected_plan_id===c.plan&&
    state.project?.updated_at===c.updated
  const button=(c,name)=>$('[data-gc="'+name+'"]',c.root)
  function status(c,text='',warning=false) {
    c.note.textContent=text
    c.note.classList.toggle('ir-risk',warning)
    c.report.setAttribute('aria-busy',String(!!c.op))
  }
  function reset(c) {
    c.op?.abort()
    clearTimeout(c.timer)
    c.reader?.destroy()
    c.op=c.reader=c.source=c.view=c.data=c.mode=c.pinned=c.confirm=null
    c.file.value=''
    c.report.replaceChildren()
  }
  function destroy() {
    if(active) {
      active.modal.removeEventListener('cancel',active.shrink,true)
      reset(active)
    }
    active=null
  }
  function clear(c,text='') {
    reset(c)
    c.root.closest('dialog').classList.remove('gm-wide')
    button(c,'stop').hidden=true
    c.start.hidden=false
    status(c,text,!!text)
    c.root.closest('.modal-body').scrollTop=0
    button(c,'choose').focus()
  }
  function fresh(c) {
    if(!live(c)||!c.view) return false
    if(Date.now()<c.expires&&performance.now()<c.deadline) return true
    clear(c,expired)
    return false
  }
  function revoke(c,message='') {
    c.op?.abort()
    c.op=null
    c.confirm.checked=false
    c.confirm.disabled=false
    button(c,'abort').hidden=true
    button(c,'save').disabled=true
    $('#gc-feedback',c.root).textContent=message
    status(c)
  }
  function stage(c,reader) {
    if(!fresh(c)||reader===c.reader) return
    revoke(c)
    c.reader?.destroy()
    c.reader=reader
    const showFreq=reader===freq,root=c.root,pane=$('#gc-pane',root)
    button(c,'opt').setAttribute('aria-pressed',String(!showFreq))
    button(c,'freq').setAttribute('aria-pressed',String(showFreq))
    $('#gc-export',root).hidden=button(c,'review').hidden=!showFreq
    $('#gc-proof',root).open=false
    const id=showFreq?'gm':'gopt'
    pane.innerHTML=`<div id="${id}-root"><div id="${id}-content"></div></div>`
    const mounted=pane.firstElementChild
    const current=()=>c.reader===reader&&mounted.isConnected&&fresh(c)
    // Transfer only a manually chosen atom, never the default selection.
    const pin=n=>{if(c.reader===reader&&mounted.isConnected) c.pinned=n}
    const selected=n=>{
      if(!current()) return
      const m=c.view.freq.modes[n-1]
      if(c.mode!==n) revoke(c,c.op?'已取消上一振型的下载。':'')
      c.mode=n
      $('#gc-selection',root).textContent=`${c.view.synthetic?'虚构示例 · ':''}振型 ${n} · ${m.frequency_cm1.toFixed(4)} cm⁻¹ · 24 帧 XYZ`
    }
    try {
      reader.mount(mounted,showFreq?c.view.freq:c.view.opt,showFreq?c.data.geometry:c.data.bounds,
        {fresh:current,selected,pin,pinned:c.pinned},c.mode)
      if(!current()) return
      button(c,showFreq?'freq':'opt').focus({preventScroll:true})
      root.closest('.modal-body').scrollTop=0
    } catch {if(live(c)) clear(c,invalid)}
  }
  function request(source,current) {
    return typeof source==='string'?{query:{example:source}}:fileRequest(source,current)
  }
  function failure(c,e) {
    if(e.httpStatus===403) return clear(c,'本机服务会话已失效。请先保留草稿，刷新工作台后重选文件。')
    if(e.httpStatus===409) return clear(c,c.view?expired:'本机正忙或预览已失效，请稍后重新选择。')
    if([413,422].includes(e.httpStatus)) return clear(c,e.message)
    if(c.view) return clear(c,'未能核对连算文件或下载包，请重新读取后再试。')
    clear(c,e.message===invalid?invalid:'本机读取失败，请核对工作台服务与文件后重试。')
  }
  async function load(c,source) {
    if(!live(c)||c.op||c.view) return
    const op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op
    c.start.hidden=true
    button(c,'stop').hidden=false
    button(c,'stop').focus()
    status(c,'正在本机核对整份日志、优化末步和频率段…')
    try {
      let parsed
      try {parsed=await request(source,current)}
      catch(e) {if(current()) clear(c,e.message);return}
      if(!current()) return
      const start=Date.now(),clock=performance.now()
      const v=await api(prefix+'view',parsed.query,false,op.signal)
      if(!current()) return
      c.data=validateCombined(v,parsed,state.boot.version)
      c.op=null
      c.view=v
      c.source=source
      c.expires=start+v.expires_in*1000
      c.deadline=clock+v.expires_in*1000
      if(!fresh(c)) return
      c.timer=setTimeout(()=>{if(live(c)&&c.view===v) clear(c,expired)},c.deadline-performance.now())
      c.report.innerHTML=combinedResult(v)
      button(c,'stop').hidden=true
      c.confirm=$('#gc-confirm',c.root)
      c.confirm.onchange=()=>{if(fresh(c)) button(c,'save').disabled=!!c.op||!c.confirm.checked}
      stage(c,opt)
    } catch(e) {if(live(c)&&!op.signal.aborted) failure(c,e)}
  }
  async function download(c) {
    if(!fresh(c)||c.op||c.reader!==freq||!c.confirm.checked) return
    const v=c.view,n=c.mode,op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op&&c.view===v&&c.reader===freq&&c.mode===n&&fresh(c)
    c.confirm.checked=false
    c.confirm.disabled=true
    button(c,'save').disabled=true
    button(c,'abort').hidden=false
    button(c,'abort').focus({preventScroll:true})
    $('#gc-feedback',c.root).textContent='正在重读原件、复核两段与所选振型…'
    status(c)
    try {
      let parsed
      try {parsed=await request(c.source,current)}
      catch {if(current()) clear(c,changed);return}
      if(!current()) return
      if(!v.example&&parsed.hash!==v.source_sha256) return clear(c,changed)
      const body={...parsed.query,preview_id:v.preview_id,source_sha256:v.source_sha256,
        mode_index:n,confirm_coordinates:true}
      const blob=await api(prefix+'download',body,{attachment:archive},op.signal)
      if(!current()) return
      const magic=new DataView(await blob.slice(0,4).arrayBuffer())
      if(!current()) return
      if(magic.byteLength!==4||magic.getUint32(0)!==0x504b0304) throw Error()
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,archive)}
      finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      const restore=document.activeElement===button(c,'abort')
      revoke(c,'已生成连算 ZIP，包含振型 '+n+' 的动画和全部优化步。分享前请核对。')
      if(restore) c.confirm.focus({preventScroll:true})
    } catch(e) {if(current()) failure(c,e)}
  }
  function open(trigger) {
    if(active||!trigger.isConnected) return
    dialog('读取 Gaussian 连算',combinedStart(),'gm-modal gopt-modal gc-modal')
    const root=$('#gc-root')
    const c=active={root,trigger,step:state.step,project:state.project,plan:state.project?.selected_plan_id,
      updated:state.project?.updated_at,start:$('#gc-start',root),file:$('#gc-file',root),
      note:$('#gc-status',root),report:$('#gc-report',root)}
    // WebKit may put focus outside the scene after a pointer click. In
    // that case Esc goes straight to dialog.cancel, bypassing the canvas.
    c.modal=root.closest('dialog')
    c.shrink=e=>{
      const expand=$('.scene.expanded [data-act=expand]',root)
      if(e.target!==c.modal||!expand) return
      e.preventDefault()
      e.stopImmediatePropagation()
      expand.click()
      expand.focus()
    }
    c.modal.addEventListener('cancel',c.shrink,true)
    c.file.onchange=()=>{
      const file=c.file.files[0]
      c.file.value=''
      if(file) load(c,file)
    }
    root.onclick=e=>{
      if(!live(c)) return
      const b=e.target.closest('button')
      if(!b||b.disabled) return
      if(b.dataset.act==='g09CombinedFreq') {
        e.stopPropagation()
        stage(c,freq)
        return
      }
      switch(b.dataset.gc) {
        case 'choose': if(!c.op&&!c.view) c.file.click();break
        case 'matched':case 'conflict': load(c,b.dataset.gc);break
        case 'reset':case 'stop': clear(c);break
        case 'opt': stage(c,opt);break
        case 'freq': stage(c,freq);break
        case 'review': if(fresh(c)) c.confirm.focus();break
        case 'save': download(c);break
        case 'abort': if(fresh(c)) {revoke(c,'已取消下载。');c.confirm.focus()}break
      }
    }
    button(c,'choose').focus()
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
