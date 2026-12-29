// One read-only dialog. Neither the source file nor this preview enters a project.
import { $ } from './ui.js'
import { draftXYZ, Scene } from './scene.js'
import { sha } from './precision.js'
import { fileRequest } from './g09-vibrations.js'
import { criteria, delta, nearestStep, optAxis, optReading, optRows, optStart, optViewer } from './g09-opt-view.js'

const rootPath='/api/gaussian/optimization/'
const archive='MolWeave-G09-optimization.zip'
const invalid='优化步骤、来源或标准取向不一致，请重新选择完整日志。'
const expired='优化预览已过期，请重新选择日志或示例。'
const changed='无法重新读取同一份日志或文件已改变，请重新选择。'
const check=ok=>{if(!ok) throw Error(invalid)}
const positive=n=>Number.isSafeInteger(n)&&n>0
const field=s=>typeof s==='string'&&s.trim().length&&s.length<=256&&!/[\x00-\x1f\x7f]/.test(s)
const ordered=(...lines)=>lines.every((n,i)=>positive(n)&&(!i||n>lines[i-1]))
const consistent=(x,y)=>Number.isFinite(x)&&Number.isFinite(y)&&Math.abs(x-y)<=1e-12*Math.abs(y)
// Subtract the printed decimals before conversion, including tiny changes on
// a large total energy. No arbitrary-precision value is used for plotting.
function printed(s) {
  const [whole,fraction]=s.energy_printed.split('.')
  return BigInt(whole+fraction.padEnd(16,'0'))
}
const energyDiff=(a,b)=>Number(printed(a)-printed(b))/1e16*2625.499639479163

// Verify the shape of a returned step before exposing controls. Read flags as
// printed. Rounded values alone cannot reproduce the engine's decision.
export function validateOpt(v,parsed,version) {
  check(v&&v.version===version&&v.example===!!parsed.query.example&&typeof v.synthetic==='boolean'&&(!v.example||v.synthetic)&&sha(v.source_sha256)&&
    (v.example?v.status===parsed.query.example:v.source_sha256===parsed.hash)&&
    typeof v.preview_id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)&&
    positive(v.expires_in)&&v.expires_in<=600&&[v.revision,v.method,v.basis,v.scf_method].every(field)&&
    Number.isSafeInteger(v.charge)&&v.multiplicity===1&&
    positive(v.atom_count)&&v.atom_count<=200&&Array.isArray(v.elements)&&v.elements.length===v.atom_count&&
    positive(v.step_count)&&v.step_count<=500&&v.step_count*v.atom_count<=50000&&
    positive(v.max_steps)&&v.max_steps>=v.step_count&&Array.isArray(v.steps)&&v.steps.length===v.step_count&&
    (v.status==='converged'||v.status==='exhausted'&&v.max_steps===v.step_count)&&Array.isArray(v.warnings)&&v.warnings.every(field)&&
    ordered(v.route_line,v.charge_line,v.status_line,v.termination_line)&&
    (v.trailing_orientation_line===null||ordered(v.status_line,v.trailing_orientation_line,v.termination_line)))
  const frames=[]
  let previous=v.charge_line
  for(const [i,s] of v.steps.entries()) {
    check(s?.index===i+1&&Number.isFinite(s.energy_eh)&&field(s.energy_printed)&&
      /^[+-]?\d{1,8}\.\d{4,16}$/.test(s.energy_printed)&&
      Number(s.energy_printed)===s.energy_eh&&
      consistent(s.delta_first_kj_mol,energyDiff(s,v.steps[0]))&&
      (i?consistent(s.delta_previous_kj_mol,energyDiff(s,v.steps[i-1])):s.delta_previous_kj_mol===null)&&
      ordered(previous,s.orientation_line,s.first_atom_line,s.basis_line,s.scf_line,s.step_line,s.table_line)&&
      s.last_atom_line===s.first_atom_line+v.atom_count-1&&s.last_atom_line<s.basis_line&&
      typeof s.xyz==='string'&&Array.isArray(s.criteria)&&s.criteria.length===criteria.length)
    const g=draftXYZ(s.xyz,false)
    check(g?.atoms.length===v.atom_count&&g.atoms.every((a,j)=>a.element===v.elements[j]))
    frames.push(g.atoms)
    for(const [j,c] of s.criteria.entries()) {
      check(c?.key===criteria[j]&&c.line===s.table_line+j+1&&['YES','NO'].includes(c.flag)&&
        Number.isFinite(c.value)&&c.value>=0&&Number.isFinite(c.threshold)&&c.threshold>0&&
        consistent(c.ratio,c.value/c.threshold))
    }
    previous=s.table_line+4
  }
  check(previous<v.status_line)
  // Hold the same view centre and scale across geometries. Only the farthest
  // point per atom is needed for Scene's element-dependent bounding sphere.
  const center=['x','y','z'].map(k=>{
    let min=Infinity,max=-Infinity
    for(const atoms of frames) for(const a of atoms) {
      min=Math.min(min,a[k])
      max=Math.max(max,a[k])
    }
    return (min+max)/2
  })
  const radius=[],frameBounds=[]
  for(const atoms of frames) atoms.forEach((a,i)=>{
    const d=Math.hypot(a.x-center[0],a.y-center[1],a.z-center[2])
    if(!frameBounds[i]||d>radius[i]) {radius[i]=d;frameBounds[i]=a}
  })
  return {center,frameBounds}
}

export function gaussianOptimization({state,api,dialog,downloadPath,openPair}) {
  let active
  const live=c=>c&&active===c&&c.root.isConnected&&state.step===c.step&&state.project===c.project&&
    c.plan===state.project?.selected_plan_id&&c.updated===state.project?.updated_at
  const act=(c,id)=>$('[data-act=g09Opt'+id+']',c.root)
  function status(c,text='',warning=false) {
    c.note.textContent=text
    c.note.classList.toggle('ir-risk',warning)
    c.content.setAttribute('aria-busy',String(!!c.op))
  }
  function reset(c) {
    c.op?.abort()
    clearTimeout(c.timer)
    c.scene?.destroy()
    c.bounds=c.hint=c.op=c.scene=c.view=c.source=c.axis=c.selected=c.confirm=null
    if(c.file) c.file.value=''
    c.content.onkeydown=null
    c.content.replaceChildren()
  }
  function destroy() {
    if(active) reset(active)
    active=null
  }
  function clear(c,message='') {
    reset(c)
    c.root.closest('dialog').classList.remove('gm-wide')
    c.start.hidden=false
    c.root.closest('.modal-body').scrollTop=0
    status(c,message,!!message)
    act(c,'Choose').focus()
  }
  function fresh(c) {
    if(!live(c)||!c.view) return false
    if(c.embedded) return c.embedded.fresh()
    if(Date.now()<c.expires) return true
    clear(c,expired)
    return false
  }
  function failure(c,e) {
    if(e.httpStatus===409) return clear(c,'预览已失效、来源不符或本机正忙，请重新读取。')
    if([413,422].includes(e.httpStatus)||e.message===invalid) return clear(c,e.message)
    clear(c,'本机读取或复核失败。请确认服务可用后重新选择日志。')
  }
  function open(trigger) {
    if(active||!trigger.isConnected) return
    dialog('读取 Gaussian 优化',`<div id="gopt-root">${optStart()}</div>`,'gm-modal gopt-modal')
    const root=$('#gopt-root')
    const c=active={root,trigger,step:state.step,project:state.project,plan:state.project?.selected_plan_id,
      updated:state.project?.updated_at,start:$('#gopt-start',root),file:$('#gopt-file',root),
      note:$('#gopt-status',root),content:$('#gopt-content',root)}
    c.file.onchange=()=>{
      const file=c.file.files[0]
      c.file.value=''
      if(file) load(c,file)
    }
    act(c,'Choose').focus()
  }
  function request(source,current) {
    return typeof source==='string'?{query:{example:source}}:fileRequest(source,current)
  }
  async function load(c,source,expected) {
    if(!live(c)||c.op||c.view) return
    const op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op
    c.start.hidden=true
    c.content.innerHTML='<button type="button" class="outline" data-act="g09OptClear">取消读取</button>'
    act(c,'Clear').focus()
    status(c,'正在本机核对标准取向、能量与优化判据…')
    try {
      let parsed
      try {parsed=await request(source,current)}
      catch(e) {if(current()) clear(c,e.message);return}
      if(!current()) return
      if(expected&&parsed.hash!==expected) return clear(c,'日志与核对时的内容不同，请重新选择文件。')
      const start=Date.now()
      const v=await api(rootPath+'view',parsed.query,false,op.signal)
      if(!current()) return
      c.bounds=validateOpt(v,parsed,state.boot.version)
      c.op=null
      c.source=source
      c.view=v
      c.expires=start+v.expires_in*1000
      if(!fresh(c)) return
      c.timer=setTimeout(()=>{if(live(c)&&c.view===v) clear(c,expired)},c.expires-Date.now())
      status(c)
      present(c)
    } catch(e) {if(live(c)&&!op.signal.aborted) failure(c,e)}
  }
  function revoke(c,message='') {
    c.op?.abort()
    c.op=null
    c.confirm.checked=false
    c.confirm.disabled=false
    act(c,'Cancel').hidden=true
    act(c,'Download').disabled=true
    $('#gopt-save-note',c.root).textContent=message
    status(c)
  }
  async function download(c) {
    if(!fresh(c)||c.op||!c.confirm.checked) return
    const v=c.view,s=c.selected,op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op&&c.view===v&&c.selected===s&&fresh(c)
    c.confirm.checked=false
    c.confirm.disabled=true
    act(c,'Download').disabled=true
    act(c,'Cancel').hidden=false
    $('#gopt-save-note',c.root).textContent='正在复核同一来源与所选步…'
    status(c)
    try {
      let parsed
      try {parsed=await request(c.source,current)}
      catch {if(current()) clear(c,changed);return}
      if(!current()) return
      if(!v.example&&parsed.hash!==v.source_sha256) return clear(c,changed)
      const body={...parsed.query,preview_id:v.preview_id,source_sha256:v.source_sha256,
        step_index:s.index,confirm_coordinates:true}
      const blob=await api(rootPath+'download',body,{attachment:archive},op.signal)
      if(!current()) return
      const magic=new DataView(await blob.slice(0,4).arrayBuffer())
      if(!current()) return
      if(magic.byteLength!==4||magic.getUint32(0)!==0x504b0304) throw Error()
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,archive)}
      finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      revoke(c,`已生成第 ${s.index} 步与全程坐标包，分享前请核对。`)
    } catch(e) {if(current()) failure(c,e)}
  }

  function atom(c,n,pin=true) {
    const a=c.scene.data.atoms[n-1]
    if(!a) return
    if(pin&&c.embedded) c.embedded.pin(n)
    c.scene.highlight([n-1])
    $('#gopt-atom',c.root).value=n
    const xyz=[a.x,a.y,a.z].map(x=>x.toFixed(6)).join('  ')
    $('#gopt-coords',c.root).textContent=`${a.element}${n} · 第 ${c.selected.first_atom_line+n-1} 行 · x y z\n${xyz}`
  }
  function structure(c,s) {
    const scene=c.scene,data=draftXYZ(s.xyz)
    const keep=Object.fromEntries(['rx','ry','rz','zoom','tx','ty','labels'].map(k=>[k,scene[k]]))
    const initial=!scene.data
    data.frameBounds=c.bounds.frameBounds
    scene.set(data,`<h2>第 ${s.index} 步</h2>`,'','')
    scene.center=c.bounds.center
    if(!initial) Object.assign(scene,keep)
    else {
      if(data.atoms.every(a=>a.y===0)) Object.assign(scene,{rx:-1.24,ry:.05,rz:0})
      scene.labels=data.atoms.length<=6
      scene.zoom=.93
    }
    c.hint()
    atom(c,Number($('#gopt-atom',c.root).value),false)
  }
  function markRow(c) {
    const table=$('#gopt-all',c.root)
    const old=$('[aria-current]',table)
    old?.closest('tr').classList.remove('gm-current')
    old?.removeAttribute('aria-current')
    const current=$(`[data-step="${c.selected.index}"]`,table)
    current?.setAttribute('aria-current','step')
    current?.closest('tr').classList.add('gm-current')
  }
  function select(c,n) {
    if(!fresh(c)||!positive(n)||n>c.view.step_count) return
    const s=c.view.steps[n-1]
    if(c.selected===s) return
    if(!c.embedded) revoke(c,c.op?'已取消上一优化步的下载。':'')
    c.selected=s
    const {root,view:v}=c
    const focused=document.activeElement
    act(c,'Prev').disabled=n===1
    act(c,'Next').disabled=n===v.step_count
    $('#gopt-step',root).value=n
    const track=$('#gopt-track',root),p=c.axis.points[n-1]
    track.style.setProperty('--go-x',p.x+'%')
    track.style.setProperty('--go-y',p.y+'%')
    if(focused?.disabled&&focused.closest('.gopt-navigation')) track.focus({preventScroll:true})
    track.setAttribute('aria-valuenow',n)
    track.setAttribute('aria-valuetext',`第 ${n} 步，较首步 ${delta(s.delta_first_kj_mol)} kJ/mol，${s.criteria.filter(k=>k.flag==='NO').length} 项 NO`)
    $('#gopt-reading',root).innerHTML=optReading(s)
    $('#gopt-lines',root).textContent=`原日志行号 · 标准取向 ${s.orientation_line}（坐标 ${s.first_atom_line}–${s.last_atom_line}） · 基组 ${s.basis_line} · SCF Done（${v.scf_method}）能量 ${s.scf_line} · 步号 ${s.step_line} · 判据表 ${s.table_line}`
    const selection=$('#gopt-selection',root)
    if(c.embedded) selection.textContent=n===v.step_count?'优化末步 · Freq 从这一步继续。':
      '当前为中间结构。Freq 只对应末步（第 '+v.step_count+' 步）。'
    else selection.textContent=`第 ${n} 步 → 全程 XYZ 的 VMD 第 ${n-1} 帧${v.status==='exhausted'?' · 本次未收敛':n<v.step_count?' · 中间结构':''}${v.synthetic?' · 合成示例':''}`
    structure(c,s)
    markRow(c)
  }
  function present(c) {
    const {root,view:v}=c
    root.closest('dialog').classList.add('gm-wide')
    c.axis=optAxis(v.steps)
    c.content.innerHTML=optViewer(v,c.axis,!!c.embedded)
    if(!c.embedded) {
      c.confirm=$('#gopt-confirm',root)
      c.confirm.onchange=()=>{if(fresh(c)) act(c,'Download').disabled=!!c.op||!c.confirm.checked}
    }
    $('#gopt-step',root).onchange=e=>select(c,Number(e.target.value))
    if(c.embedded?.pinned) $('#gopt-atom',root).value=c.embedded.pinned
    $('#gopt-atom',root).onchange=e=>{if(fresh(c)) atom(c,Number(e.target.value))}
    const scene=$('#gopt-structure .scene',root)
    $('[data-act=saveImage]',scene).remove()
    c.scene=new Scene(scene,n=>{if(fresh(c)) atom(c,n)})
    c.hint=()=>{$('.scene-help',scene).textContent='点选原子 · 拖动旋转'}
    scene.addEventListener('click',c.hint)
    scene.addEventListener('keydown',c.hint)
    c.content.onkeydown=e=>{
      if(e.key!=='Escape'||!scene.classList.contains('expanded')) return
      e.preventDefault()
      const expand=$('[data-act=expand]',scene)
      expand.click()
      expand.focus()
    }
    const all=$('#gopt-all',root)
    all.ontoggle=()=>{
      if(!all.open||$('table',all)||c.view!==v||!fresh(c)) return
      all.insertAdjacentHTML('beforeend',optRows(v))
      markRow(c)
    }
    const track=$('#gopt-track',root)
    track.onclick=e=>{
      const r=track.getBoundingClientRect()
      track.focus({preventScroll:true})
      select(c,nearestStep((e.clientX-r.left)/r.width,v.step_count))
    }
    track.onkeydown=e=>{
      const n=c.selected.index
      const keys={Home:1,End:v.step_count,ArrowLeft:n-1,ArrowRight:n+1,ArrowUp:n+1,ArrowDown:n-1}
      if(!Object.hasOwn(keys,e.key)) return
      e.preventDefault()
      select(c,keys[e.key])
    }
    select(c,v.step_count)
    $('#gopt-step',root).focus({preventScroll:true})
    root.closest('.modal-body').scrollTop=0
  }
  const actions={
    g09OptOpen:open,
    g09OptPair:b=>{
      const c=active
      if(!live(c)||c.op||!c.root.contains(b)||c.view&&!fresh(c)) return
      openPair(c.trigger,c.view&&!c.view.example?{kind:'opt',file:c.source,hash:c.view.source_sha256}:null)
    },
    g09OptChoose:()=>{if(live(active)&&!active.op&&!active.view) active.file.click()},
    g09OptConverged:()=>load(active,'converged'),
    g09OptExhausted:()=>load(active,'exhausted'),
    g09OptClear:()=>{if(live(active)) clear(active)},
    g09OptPrev:()=>select(active,active.selected.index-1),
    g09OptNext:()=>select(active,active.selected.index+1),
    g09OptRow:b=>{
      const c=active
      select(c,Number(b.dataset.step))
      if(!fresh(c)) return
      const track=$('#gopt-track',c.root)
      track.focus({preventScroll:true})
      track.scrollIntoView({block:'center'})
    },
    g09OptDownload:()=>download(active),
    g09OptCancel:()=>{if(fresh(active)) {revoke(active,'已取消，请重新确认后再下载。');active.confirm.focus()}}
  }
  function openFile(trigger,file,hash) {
    if(active||!trigger.isConnected) return
    open(trigger)
    return load(active,file,hash)
  }
  // The combined reader owns the source, ticket, clock and export.
  function mount(root,view,bounds,embedded) {
    if(active) throw Error(invalid)
    active={root,view,bounds,embedded,content:$('#gopt-content',root),step:state.step,project:state.project,
      plan:state.project?.selected_plan_id,updated:state.project?.updated_at}
    present(active)
  }
  return {actions,destroy,openFile,mount,get trigger(){return active?.trigger}}
}
