// The entire read session belongs to a single dialog, independent of the
// current project. No file names or client-supplied coordinates cross the API.
import { $, $$, icon } from './ui.js'
import { draftXYZ, Scene } from './scene.js'
import { sha } from './precision.js'
import { attachComparison } from './ir-compare.js'
import { ir, raman, extent, leader, motion, initialMode, rangeOf, orderOf, pickedMode, plot,
  upload, viewer, selected, atomTable } from './g09-modes-view.js'

const rootPath='/api/gaussian/vibrations/'
const archive='MolWeave-G09-vibrations.zip'
const invalid='无法核对这份输出的来源、振型与标准取向，请重新选择完整日志。'
const expired='预览已过期，请重新选择文件或合成示例。'
const check=ok=>{if(!ok) throw Error(invalid)}
const integer=Number.isInteger,finite=Number.isFinite
const safeText=s=>typeof s==='string'&&s.length<=256&&!/[\u0000-\u001f\u007f]/.test(s)
const vector=d=>Array.isArray(d)&&d.length===3&&d.every(finite)
const positive=i=>integer(i)&&i>0
const limit=4*1024*1024

export async function fileRequest(file,live) {
  if(!file||!/\.(?:log|out)$/i.test(file.name)||!positive(file.size)||file.size>limit)
    throw Error('请选择单个非空的 .log 或 .out 文件，最大 4 MiB。')
  let bytes
  try {bytes=new Uint8Array(await file.arrayBuffer())}
  catch {throw Error('无法读取所选文件，请核对访问权限后重选。')}
  if(!live()) return
  if(bytes.length!==file.size) throw Error('文件大小已改变，请重新选择。')
  const hash=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))
  if(!live()) return
  const chunks=[]
  // Retain original bytes and line endings, including any unknown encoding.
  for(let i=0;i<bytes.length;i+=24576) chunks.push(btoa(String.fromCharCode(...bytes.subarray(i,i+24576))))
  return {query:{content_base64:chunks.join('')},hash:Array.from(hash,x=>x.toString(16).padStart(2,'0')).join('')}
}

// The service parses and revalidates the source. Also refuse mismatched or
// malformed view payloads before printing any scalar or animating any atom.
export function validateModes(v,parsed,version) {
  check(v&&v.version===version&&v.example===(parsed.query.example===true)&&sha(v.source_sha256)&&
    (v.example||v.source_sha256===parsed.hash)&&typeof v.preview_id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)&&
    positive(v.expires_in)&&v.expires_in<=600&&[v.revision,v.basis,v.method,v.scf_method].every(s=>safeText(s)&&s.trim().length)&&
    integer(v.charge)&&positive(v.multiplicity)&&typeof v.linear==='boolean'&&typeof v.has_raman==='boolean'&&
    integer(v.atom_count)&&v.atom_count>=2&&v.atom_count<=100&&Array.isArray(v.elements)&&v.elements.length===v.atom_count&&
    v.mode_count===3*v.atom_count-(v.linear?5:6)&&Array.isArray(v.modes)&&v.mode_count===v.modes.length&&
    Array.isArray(v.warnings)&&v.warnings.every(safeText)&&typeof v.xyz==='string'&&
    [v.orientation_line,v.frequency_line,v.termination_line].every(positive)&&
    v.orientation_line<v.frequency_line&&v.frequency_line<v.termination_line)
  const geometry=draftXYZ(v.xyz)
  check(geometry?.atoms.length===v.atom_count&&geometry.atoms.every((a,i)=>a.element===v.elements[i]))
  for(const [i,m] of v.modes.entries()) {
    check(m?.index===i+1&&safeText(m.symmetry)&&finite(m.frequency_cm1)&&finite(m[ir])&&m[ir]>=0&&
      (v.has_raman?finite(m[raman])&&m[raman]>=0:m[raman]===null)&&
      finite(m.reduced_mass_u)&&m.reduced_mass_u>0&&finite(m.force_constant_mdyne_a)&&
      Array.isArray(m.displacements)&&m.displacements.length===v.atom_count&&m.displacements.every(vector)&&
      (!i||m.frequency_cm1>=v.modes[i-1].frequency_cm1)&&extent(m)>0&&finite(extent(m))&&[m.line,m.first_atom_line,m.last_atom_line].every(positive)&&
      m.line>=v.frequency_line&&m.line<m.first_atom_line&&m.last_atom_line===m.first_atom_line+v.atom_count-1&&
      m.last_atom_line<v.termination_line&&Array.isArray(m.near_indices))
    const peers=v.modes.filter(x=>x!==m&&x.frequency_cm1>0&&m.frequency_cm1>0&&
      Math.abs(Math.round(x.frequency_cm1*1e4)-Math.round(m.frequency_cm1*1e4))<=50000).map(x=>x.index)
    check(peers.length===m.near_indices.length&&peers.every(j=>m.near_indices.includes(j)))
  }
  check(v.negative_count===v.modes.filter(m=>m.frequency_cm1<0).length&&
    v.low_count===v.modes.filter(m=>Math.abs(m.frequency_cm1)<100).length)
  return geometry
}

export function gaussianVibrations({state,api,dialog,downloadPath,openPair,openThermo}) {
  let active
  const live=c=>c&&active===c&&c.root.isConnected&&c.step===state.step&&c.project===state.project&&
    c.updated===state.project?.updated_at&&c.plan===state.project?.selected_plan_id
  const act=(c,a)=>$('[data-act=g09Modes'+a+']',c.root)
  function status(c,text='',error=false) {
    c.note.classList.toggle('ir-risk',error)
    c.note.textContent=text
    c.content.setAttribute('aria-busy',String(!!c.op))
  }
  function stop(c) {
    if(!c.animation) return
    cancelAnimationFrame(c.animation)
    c.animation=0
    c.scene?.request()
    const play=act(c,'Play')
    if(play) {play.innerHTML=icon('play')+'播放';play.setAttribute('aria-pressed','false')}
  }
  function reset(c) {
    c.comparison?.close()
    c.comparison=null
    c.op?.abort()
    c.op=null
    clearTimeout(c.timer)
    stop(c)
    c.scene?.destroy()
    c.scene=c.geometry=c.mode=c.view=c.source=c.query=c.ordered=c.frames=c.pinned=null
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
    if(e.httpStatus===409) return clear(c,c.view?'核对已过期、来源不符或本机正忙，请重新读取。':'本机正忙或预览已失效，请稍后重选。')
    if(e.httpStatus===422||e.httpStatus===413||e.message===invalid) return clear(c,e.message)
    clear(c,'本机读取或复核失败。请确认服务可用后重新选择日志。')
  }
  async function load(c,file,expected,mode) {
    if(!live(c)||c.op||c.view) return
    const op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op
    c.start.hidden=true
    c.content.innerHTML='<button type="button" class="outline" data-act="g09ModesClear">取消读取</button>'
    act(c,'Clear').focus()
    status(c,'正在本机核对标准取向与全部振型…')
    try {
      let parsed
      try {parsed=file?await fileRequest(file,current):{query:{example:true}}}
      catch(e) {if(current()) clear(c,e.message);return}
      if(!current()) return
      if(expected&&parsed.hash!==expected) return clear(c,'日志与核对时的内容不同，请重新选择文件。')
      const start=Date.now()
      const v=await api(rootPath+'view',parsed.query,false,op.signal)
      if(!current()) return
      c.geometry=validateModes(v,parsed,state.boot.version)
      c.view=v
      c.source=file
      c.query=parsed.query
      c.op=null
      c.expires=start+v.expires_in*1000
      if(!fresh(c)) return
      c.timer=setTimeout(()=>{if(live(c)&&c.view===v) clear(c,expired)},c.expires-Date.now())
      status(c)
      present(c,mode)
    } catch(e) {if(live(c)&&!op.signal.aborted) failure(c,e)}
  }
  function open(trigger) {
    if(active||!trigger.isConnected) return
    dialog('读取 Gaussian 振动',`<div id="gm-root">${upload()}</div>`,'gm-modal')
    const root=$('#gm-root')
    const c=active={root,trigger,step:state.step,project:state.project,updated:state.project?.updated_at,
      plan:state.project?.selected_plan_id,file:$('#gm-file',root),note:$('#gm-status',root),
      start:$('#gm-start',root),content:$('#gm-content',root)}
    c.file.onchange=()=>{
      const file=c.file.files[0]
      c.file.value=''
      if(file&&c.file.isConnected) load(c,file)
    }
    act(c,'Choose').focus()
  }
  function abortDownload(c) {
    if(!c.op) return
    c.op.abort()
    c.op=null
    status(c,'已取消上一振型的下载，请核对当前序号。')
    act(c,'Download').disabled=false
    act(c,'Download').innerHTML=icon('download')+'下载核对 ZIP'
  }
  async function download(c) {
    if(c.op) return
    stop(c)
    const op=c.op=new AbortController(),v=c.view,m=c.mode
    const body={...c.query,preview_id:v.preview_id,source_sha256:v.source_sha256,mode_index:m.index}
    const button=act(c,'Download')
    button.disabled=true
    button.innerHTML=icon('spinner')+'正在复核…'
    status(c,'正在本机复核来源与振型…')
    const current=()=>live(c)&&c.op===op&&c.view===v&&c.mode===m&&fresh(c)
    try {
      const blob=await api(rootPath+'download',body,{attachment:archive},op.signal)
      if(!current()) return
      const magic=new DataView(await blob.slice(0,4).arrayBuffer())
      if(!current()) return
      if(magic.byteLength!==4||magic.getUint32(0)!==0x504b0304) throw Error()
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,archive)}
      finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      c.op=null
      button.disabled=false
      button.innerHTML=icon('download')+'下载核对 ZIP'
      status(c,`已生成振型 ${m.index} 的核对包，分享前请检查坐标。`)
    } catch(e) {if(current()) failure(c,e)}
  }
  function frame(c,k,quick=false) {
    c.scene.data.atoms=c.frames[k]
    const slider=$('#gm-frame',c.root)
    slider.value=k
    slider.setAttribute('aria-valuetext',`第 ${k+1} 帧，共 24 帧`)
    $('#gm-frame-label',c.root).textContent=`第 ${k+1} 帧${k%12?'':' · 中心'}`
    c.scene.request(quick)
  }
  function play(c) {
    const i=Number($('#gm-frame',c.root).value)
    if(c.animation) {stop(c);frame(c,i);return}
    const b=act(c,'Play')
    b.innerHTML=icon('pause')+'暂停'
    b.setAttribute('aria-pressed','true')
    const start=performance.now()
    let last=i
    const tick=time=>{
      if(!fresh(c)) return
      const k=(i+Math.floor(Math.max(0,time-start)/70))%24
      if(k!==last) {frame(c,k,true);last=k}
      c.animation=requestAnimationFrame(tick)
    }
    c.animation=requestAnimationFrame(tick)
  }
  function mark(c,key,n) {
    const selector=key==='atom'?'.gm-table [data-atom]':'.gm-table [data-mode]'
    for(const b of $$(selector,c.root)) {
      const current=Number(b.dataset[key])===n
      b.closest('tr').classList.toggle('gm-current',current)
      b.setAttribute('aria-pressed',String(current))
    }
  }
  function atom(c,n,pin=true) {
    const d=c.mode.displacements[n-1]
    if(!d) return
    c.pinned=pin?n:null
    if(c.embedded) c.embedded.pin(c.pinned)
    $('#gm-atom',c.root).value=n
    act(c,'Leader').setAttribute('aria-pressed',String(!pin))
    $('#gm-follow',c.root).textContent=pin?'切换振型时保留此原子。':'跟随每个振型中位移最长的原子。'
    $('#gm-line',c.root).textContent=`位移第 ${c.mode.first_atom_line+n-1} 行`
    $('#gm-components',c.root).innerHTML=d.map((x,j)=>`<span><b>${'XYZ'[j]}</b> ${x.toFixed(2)}</span>`).join('')
    mark(c,'atom',n)
    c.scene.highlight([n-1])
  }
  function draw(c) {
    const track=$('#gm-track',c.root),m=c.mode
    c.range=rangeOf(c.view,m,c.zoom)
    $('#gm-factor',c.root).textContent=c.zoom+'×'
    act(c,'In').disabled=c.zoom===128
    act(c,'Reset').disabled=act(c,'Out').disabled=c.zoom===1
    track.innerHTML=plot(c.view,m,c.range,c.key)
    track.setAttribute('aria-valuemin','1')
    track.setAttribute('aria-valuemax',String(c.ordered.length))
    track.setAttribute('aria-valuenow',String(c.ordered.indexOf(m)+1))
    track.setAttribute('aria-valuetext',`振型 ${m.index}，${m.frequency_cm1} cm⁻¹，${c.key===ir?'IR 强度':'Raman 活性'} ${m[c.key]} ${c.key===ir?'km/mol':'Å⁴/u'}${m.frequency_cm1<0?'，虚频':''}`)
  }
  function metric(c,key) {
    if(key!==ir&&(key!==raman||!c.view.has_raman)) return
    c.key=key
    for(const b of $$('[data-act=g09ModesMetric]',c.root)) b.setAttribute('aria-pressed',String(b.dataset.key===key))
    $('#gm-unit',c.root).textContent=key===ir?'IR 强度 / km/mol':'Raman 活性 / Å⁴/u'
    $('#gm-caution',c.root).textContent=key===ir?'按日志打印值读数，不与 xTB 相对棒高直接比较。'+
      (c.view.has_raman?'':'本表未提供 Raman 活性。'):'Raman 活性不能直接当作散射强度或实验峰高。'
    draw(c)
  }
  function choose(c,m) {
    if(!m) return
    if(c.embedded) c.embedded.selected(m.index)
    else if(c.op) abortDownload(c)
    else status(c)
    stop(c)
    c.mode=m
    $('#gm-mode',c.root).value=m.index
    act(c,'Prev').disabled=m.index===1
    act(c,'Next').disabled=m.index===c.view.mode_count
    mark(c,'mode',m.index)
    $('#gm-reading',c.root).innerHTML=selected(c.view,m)
    if(!c.embedded) $('#gm-pack',c.root).textContent=`${c.view.example?'合成示例':'本机核对'} · 振型 ${m.index} · ${m.frequency_cm1.toFixed(4)} cm⁻¹`
    $('#gm-atoms-title',c.root).textContent=`振型 ${m.index} · 中心坐标为 Å，位移为未作动画缩放的原表分量。点编号在图中圈选。`
    $('#gm-rows',c.root).innerHTML=atomTable(c.geometry,c.view,m)
    c.frames=Array.from({length:24},(_,k)=>motion(c.geometry,m,k))
    c.scene.frameBounds=[...c.frames[6],...c.frames[18]]
    $('.scene-title',c.root).innerHTML=`<h2>振型 ${m.index}</h2>`
    frame(c,0)
    atom(c,c.pinned||leader(m),!!c.pinned)
    draw(c)
    c.comparison?.sync()
  }
  function present(c,mode) {
    c.root.closest('dialog').classList.add('gm-wide')
    c.content.innerHTML=viewer(c.view,!!c.embedded)
    if(c.embedded) $('[data-act=saveImage]',c.content).remove()
    c.scene=new Scene($('.scene',c.root),n=>{if(fresh(c)) atom(c,n)})
    c.scene.set({...c.geometry},'','','')
    const scene=$('.scene',c.root)
    const hint=()=>{$('.scene-help',c.root).textContent='点选原子 · 拖动旋转'}
    // Look across the molecule's plane when all printed Y coordinates
    // vanish (e.g. the illustrative water). Never change the numerical axes.
    if(c.geometry.atoms.every(a=>a.y===0)) {
      c.scene.rx=-1.24
      c.scene.ry=.05
      c.scene.rz=0
    }
    hint()
    scene.addEventListener('click',hint)
    scene.addEventListener('keydown',hint)
    c.scene.zoom=.93
    c.content.onkeydown=e=>{
      if(e.key!=='Escape'||!$('.scene.expanded',c.root)) return
      e.preventDefault()
      const expand=$('.scene [data-act=expand]',c.root)
      expand.click()
      expand.focus()
    }
    c.scene.labels=c.view.atom_count<=6
    c.ordered=orderOf(c.view)
    c.zoom=1
    c.key=ir
    const track=$('#gm-track',c.root)
    track.onclick=e=>{
      if(!fresh(c)) return
      const b=track.getBoundingClientRect()
      choose(c,pickedMode(c.view,c.mode,c.range,(e.clientX-b.x)/b.width))
    }
    track.onkeydown=e=>{
      if(!fresh(c)) return
      const i=c.ordered.indexOf(c.mode),last=c.ordered.length-1
      const keys={Home:last,End:0,ArrowLeft:i+1,ArrowRight:i-1,ArrowUp:i+1,ArrowDown:i-1}
      if(!Object.hasOwn(keys,e.key)) return
      e.preventDefault()
      choose(c,c.ordered[Math.min(last,Math.max(0,keys[e.key]))])
    }
    $('#gm-mode',c.root).onchange=e=>{if(fresh(c)) choose(c,c.view.modes[Number(e.target.value)-1])}
    $('#gm-atom',c.root).onchange=e=>{if(fresh(c)) atom(c,Number(e.target.value))}
    $('#gm-frame',c.root).oninput=e=>{if(fresh(c)){stop(c);frame(c,e.target.valueAsNumber)}}
    choose(c,c.view.modes[mode-1]||initialMode(c.view))
    metric(c,ir)
    if(!c.embedded) c.comparison=attachComparison({
      root:c.content,kind:'g09',view:c.view,getSide:()=>null,getMode:()=>c.mode,
      select:i=>choose(c,c.view.modes[i-1]),fresh:()=>fresh(c),downloadPath,
      prepare:()=>{if(c.op) return false;stop(c);metric(c,ir);status(c);return true},
      invalidate:reason=>clear(c,reason),
      verify:signal=>api(rootPath+'verify',{...c.query,preview_id:c.view.preview_id,source_sha256:c.view.source_sha256},false,signal)
    })
    act(c,'Metric').focus({preventScroll:true})
  }
  document.addEventListener('visibilitychange',()=>{if(active&&document.hidden) stop(active)})
  const start=fn=>b=>{if(live(active)&&active.root.contains(b)) return fn(active,b)}
  const run=fn=>start((c,b)=>{if(fresh(c)) return fn(c,b)})
  const zoom=factor=>run(c=>{c.zoom=Math.max(1,Math.min(128,c.zoom*factor));draw(c)})
  const transfer=show=>start(c=>{
    if(c.op||c.view&&!fresh(c)||c.content.classList.contains('ic-on')) return
    return show(c.trigger,c.view&&!c.view.example?{kind:'freq',file:c.source,hash:c.view.source_sha256,mode:c.mode.index}:null)
  })
  const actions={
    g09ModesOpen:open,
    g09ModesPair:transfer(openPair),
    g09ModesThermo:transfer(openThermo),
    g09ModesChoose:start(c=>c.file.click()),
    g09ModesExample:start(c=>load(c)),
    g09ModesClear:start(c=>clear(c)),
    g09ModesMetric:run((c,b)=>metric(c,b.dataset.key)),
    g09ModesNext:run(c=>choose(c,c.view.modes[c.mode.index])),
    g09ModesPrev:run(c=>choose(c,c.view.modes[c.mode.index-2])),
    g09ModesIn:zoom(2),g09ModesOut:zoom(.5),g09ModesReset:zoom(0),
    g09ModesDetail:run(c=>{
      const far=Math.max(5,...c.mode.near_indices.map(n=>Math.abs(c.view.modes[n-1].frequency_cm1-c.mode.frequency_cm1)))
      const span=rangeOf(c.view,c.mode,1).span
      c.zoom=1
      while(c.zoom<128&&span/c.zoom>=5*far) c.zoom*=2
      draw(c)
      $('#gm-track',c.root).focus()
    }),
    g09ModesLeader:run(c=>atom(c,leader(c.mode),false)),
    g09ModesPlay:run(play),
    g09ModesCenter:run(c=>{stop(c);frame(c,0)}),
    g09ModesNear:run((c,b)=>{choose(c,c.view.modes[Number(b.dataset.mode)-1]);$('#gm-mode',c.root).focus({preventScroll:true})}),
    g09ModesRow:run((c,b)=>{
      choose(c,c.view.modes[Number(b.dataset.mode)-1])
      $('#gm-mode',c.root).focus({preventScroll:true})
      $('#gm-reading',c.root).scrollIntoView({block:'center'})
    }),
    g09ModesAtom:run((c,b)=>{
      atom(c,Number(b.dataset.atom))
      $('#gm-atom',c.root).focus({preventScroll:true})
      $('#gm-structure',c.root).scrollIntoView({block:'center'})
    }),
    g09ModesDownload:run(download)
  }
  function openFile(trigger,file,hash,mode) {
    if(active||!trigger.isConnected) return
    open(trigger)
    return load(active,file,hash,mode)
  }
  // The combined reader owns the source, ticket, clock and export.
  function mount(root,view,geometry,embedded,mode) {
    if(active) throw Error(invalid)
    active={root,view,geometry,embedded,pinned:embedded.pinned,content:$('#gm-content',root),step:state.step,project:state.project,
      plan:state.project?.selected_plan_id,updated:state.project?.updated_at}
    present(active,mode)
  }
  return {actions,destroy,openFile,mount,get trigger(){return active?.trigger}}
}
