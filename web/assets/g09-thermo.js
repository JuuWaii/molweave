// A temporary reader, independent of project evidence and computation jobs.
import { $, $$ } from './ui.js'
import { sha } from './precision.js'
import { fileRequest } from './g09-vibrations.js'
import { thermoStart, thermoViewer, termReading, modeReading } from './g09-thermo-view.js'

const apiPath='/api/gaussian/thermo/'
const archive='MolWeave-G09-thermochemistry.zip'
const changed='文件已变动或无法重读，请重新选择完整日志。'
const expired='热化学预览已过期，请重新读取。'
const invalid='无法核对来源、读数或热化学复算结果，请重新读取。'
const positive=i=>Number.isSafeInteger(i)&&i>0
const finite=Number.isFinite
const text=s=>typeof s==='string'&&s.length<=512&&!!s.trim()&&!/[\u0000-\u001f\u007f]/.test(s)
const printed=(s,n)=>finite(n)&&typeof s==='string'&&s.length<=48&&
  /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][+-]?\d+)?$/.test(s)&&Number(s.replace(/[dD]/,'e'))===n
const requireValid=ok=>{if(!ok) throw Error(invalid)}

// The parser and the numerical tolerances belong to the service. Only render
// complete, correctly bound responses; never reconstruct a missing total.
export function validateThermo(v,parsed,version) {
  const line=i=>positive(i)&&i<v.termination_line
  const reading=r=>line(r?.line)&&printed(r.printed,r.value)
  requireValid(v&&v.version===version&&sha(v.source_sha256)&&
    (parsed.hash?v.source_sha256===parsed.hash&&v.example===null:
      parsed.query.example==='lesson'&&v.example==='lesson'&&v.synthetic)&&typeof v.synthetic==='boolean'&&
    typeof v.preview_id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)&&positive(v.expires_in)&&v.expires_in<=600&&
    [v.revision,v.method,v.scf_method,v.basis].every(text)&&positive(v.termination_line)&&
    [v.route_line,v.basis_line,v.charge_line,v.thermo_line].every(line)&&
    Number.isSafeInteger(v.charge)&&v.multiplicity===1&&typeof v.linear==='boolean'&&
    positive(v.atom_count)&&v.atom_count>=2&&v.atom_count<=100&&
    [v.scf,v.temperature,v.pressure,v.symmetry].every(reading)&&v.scf.line<v.thermo_line&&
    v.temperature.value>0&&v.pressure.value>0&&positive(v.symmetry.value)&&
    [v.constants?.kcal_kj_mol,v.constants?.eh_kj_mol,v.constants?.r_j_mol_k,v.rt_kj_mol,v.ts_kj_mol].every(x=>finite(x)&&x>0)&&
    Array.isArray(v.warnings)&&v.warnings.every(text))
  requireValid(Array.isArray(v.terms)&&v.terms.length===4&&['zpe','e','h','g'].every((key,i)=>{
    const t=v.terms[i]
    return t?.key===key&&reading(t.correction)&&reading(t.total)&&t.correction.line>v.thermo_line&&
      t.total.line>t.correction.line&&finite(t.correction_kj_mol)
  }))
  requireValid(Array.isArray(v.components)&&v.components.length===5&&['total','electronic','translation','rotation','vibration'].every((key,i)=>{
    const r=v.components[i]
    return r?.key===key&&[r.energy,r.cv,r.entropy].every(x=>reading(x)&&x.line===r.line)
  }))
  requireValid(Array.isArray(v.checks)&&v.checks.length<=100&&v.checks.every(k=>
    k?.ok===true&&text(k.key)&&text(k.label)&&text(k.unit)&&[k.left,k.right,k.delta,k.tolerance].every(finite)&&
    Math.abs(k.delta)<=k.tolerance&&Array.isArray(k.lines)&&k.lines.length&&k.lines.every(line)))
  const byKey=new Map(v.checks.map(k=>[k.key,k]))
  requireValid(byKey.size===v.checks.length&&v.terms.every(t=>{
    const check=byKey.get('total_'+t.key)
    return check?.unit==='Eh'&&check.left===t.total.value&&
      [v.scf,t.correction,t.total].every(r=>check.lines.includes(r.line))
  })&&['sum_energy','sum_cv','sum_entropy','thermal_energy','correction_rt','correction_ts',
    'total_rt','total_ts','harmonic_zpe','vib_energy','vib_cv','vib_entropy'].every(key=>byKey.has(key)))
  requireValid(v.mode_count===3*v.atom_count-(v.linear?5:6)&&positive(v.mode_count)&&Array.isArray(v.modes)&&
    v.modes.length===v.mode_count&&v.modes.every((m,i)=>m?.index===i+1&&line(m.line)&&m.line<v.thermo_line&&
      printed(m.frequency_printed,m.frequency_cm1)&&m.frequency_cm1>0&&m.low===(m.frequency_cm1<100)&&
      finite(m.zpe_kj_mol)&&finite(m.entropy_j_mol_k))&&v.low_count===v.modes.filter(m=>m.low).length)
}

export function gaussianThermo({state,api,dialog,downloadPath,openModes}) {
  let active
  const live=c=>c&&active===c&&c.root.isConnected&&c.step===state.step&&c.project===state.project&&
    c.plan===state.project?.selected_plan_id&&c.updated===state.project?.updated_at
  const act=(c,a)=>$('[data-act=g09Thermo'+a+']',c.root)
  const message=(c,note='',risk=false)=>{
    c.note.classList.toggle('ir-risk',risk)
    c.note.textContent=note
    c.result.setAttribute('aria-busy',String(!!c.op))
  }
  function reset(c) {
    c.op?.abort()
    clearTimeout(c.timer)
    c.result.onkeydown=null
    c.result.replaceChildren()
    c.input.value=''
    c.view=c.source=c.op=c.confirm=c.transfer=c.mode=null
    act(c,'Return').hidden=true
  }
  function destroy() {
    if(active) reset(active)
    active=null
  }
  function clear(c,note='') {
    reset(c)
    c.root.closest('dialog').classList.remove('gm-wide')
    c.start.hidden=false
    c.loading.hidden=true
    message(c,note,!!note)
    c.root.closest('.modal-body').scrollTop=0
    act(c,'Choose').focus({preventScroll:true})
  }
  function fresh(c) {
    if(!live(c)||!c.view) return false
    if(Date.now()<c.expires) return true
    clear(c,expired)
    return false
  }
  function failure(c,e) {
    if(e.httpStatus===409) return clear(c,'预览已失效、来源不符或服务繁忙，请重新读取。')
    if(e.httpStatus===403) return clear(c,'当前会话无效，请重新打开工作台。')
    if([413,422].includes(e.httpStatus)||e.message===invalid) return clear(c,e.message)
    clear(c,'无法完成本机核对。请确认本机服务可用后重新读取。')
  }
  function open(trigger,transfer) {
    if(active||!trigger.isConnected) return
    dialog('核对 Gaussian 热化学',thermoStart(),'gm-modal gt-modal')
    const root=$('#gt-root')
    const c=active={trigger,root,step:state.step,project:state.project,plan:state.project?.selected_plan_id,
      updated:state.project?.updated_at,start:$('#gt-start',root),loading:$('#gt-loading',root),
      input:$('#gt-file',root),note:$('#gt-status',root),result:$('#gt-result',root)}
    c.input.onchange=()=>{
      const file=c.input.files[0]
      c.input.value=''
      if(file) load(c,file)
    }
    act(c,'Choose').focus()
    if(transfer?.kind==='freq'&&transfer.file&&sha(transfer.hash)) return load(c,transfer.file,transfer)
  }
  const request=(source,current)=>typeof source==='string'?{query:{example:source}}:fileRequest(source,current)
  async function load(c,source,transfer) {
    if(!live(c)||c.op||c.view) return
    const op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op
    c.transfer=null
    c.start.hidden=true
    c.loading.hidden=false
    act(c,'Stop').focus()
    message(c,'正在本机核对打印读数、热化学关系与振型…')
    let parsed
    try {parsed=await request(source,current)}
    catch(e) {if(current()) clear(c,e.message);return}
    if(!current()) return
    if(transfer&&parsed.hash!==transfer.hash) return clear(c,changed)
    const start=Date.now()
    try {
      const v=await api(apiPath+'view',parsed.query,false,op.signal)
      if(!current()) return
      validateThermo(v,parsed,state.boot.version)
      c.view=v
      c.source=source
      c.expires=start+1000*v.expires_in
      if(!fresh(c)) return
      c.timer=setTimeout(()=>{if(live(c)&&c.view===v) clear(c,expired)},c.expires-Date.now())
      c.op=null
      c.loading.hidden=true
      message(c)
      present(c,transfer?.mode)
    } catch(e) {
      if(!live(c)||op.signal.aborted) return
      failure(c,e)
      if(transfer&&e.httpStatus===422) {
        c.transfer=transfer
        act(c,'Return').hidden=false
      }
    }
  }
  function term(c,key,reveal=true) {
    const t=c.view.terms.find(r=>r.key===key)
    if(!t) return
    for(const b of $$('.gt-term',c.root)) b.setAttribute('aria-pressed',String(b.dataset.term===key))
    const note=$('#gt-reading',c.root)
    note.innerHTML=termReading(c.view,t)
    if(reveal) note.scrollIntoView({block:'nearest'})
  }
  // Scroll just the table. A long list must not move the focus or the
  // surrounding dialog away from the chosen mode and its contribution.
  function revealMode(c) {
    const table=$('#gt-modes .table-scroll',c.root)
    if(!table?.clientHeight) return
    const row=$('[aria-pressed=true]',table).closest('tr')
    const dst=row.getBoundingClientRect(),box=table.getBoundingClientRect()
    table.scrollTop+=dst.top-box.top-(box.height-dst.height)/2
  }
  function mode(c,index) {
    const m=c.view.modes[index-1]
    if(!m) return
    c.mode=m.index
    $('#gt-mode',c.root).value=c.mode
    $('#gt-mode-note',c.root).innerHTML=modeReading(m)
    for(const b of $$('#gt-modes [data-mode]',c.root)) b.setAttribute('aria-pressed',String(Number(b.dataset.mode)===index))
    revealMode(c)
  }
  function present(c,index) {
    c.root.closest('dialog').classList.add('gm-wide')
    c.result.innerHTML=thermoViewer(c.view)
    c.confirm=$('#gt-confirm',c.root)
    c.confirm.onchange=()=>{if(fresh(c)) act(c,'Download').disabled=!!c.op||!c.confirm.checked}
    c.result.onkeydown=e=>{
      if(e.isComposing||e.altKey||e.ctrlKey||e.metaKey||!e.target.matches('.gt-term')||!fresh(c)) return
      const buttons=$$('.gt-term',c.root),i=buttons.indexOf(e.target)
      const keys={ArrowUp:i-1,ArrowDown:i+1,Home:0,End:buttons.length-1}
      if(!Object.hasOwn(keys,e.key)) return
      e.preventDefault()
      const b=buttons[Math.max(0,Math.min(keys[e.key],buttons.length-1))]
      term(c,b.dataset.term)
      b.focus()
    }
    $('#gt-modes',c.root).ontoggle=()=>{if(fresh(c)) revealMode(c)}
    $('#gt-mode',c.root).onchange=e=>{if(fresh(c)) mode(c,Number(e.target.value))}
    term(c,'g',false)
    mode(c,c.view.modes[index-1]?.index||1)
    c.root.closest('.modal-body').scrollTop=0
    $('#gt-heading',c.root).focus({preventScroll:true})
  }
  function revoke(c,note) {
    c.op?.abort()
    c.op=null
    c.confirm.checked=c.confirm.disabled=false
    act(c,'Cancel').hidden=true
    act(c,'Download').disabled=true
    $('#gt-save-status',c.root).textContent=note
    message(c)
    c.confirm.focus({preventScroll:true})
  }
  async function download(c) {
    if(c.op||!c.confirm.checked) return
    const v=c.view,op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op&&c.view===v&&fresh(c)
    c.confirm.checked=false
    c.confirm.disabled=true
    act(c,'Download').disabled=true
    act(c,'Cancel').hidden=false
    act(c,'Cancel').focus({preventScroll:true})
    $('#gt-save-status',c.root).textContent='正在复核本次来源与读数…'
    message(c)
    let parsed
    try {parsed=await request(c.source,current)}
    catch {if(current()) clear(c,changed);return}
    if(!current()) return
    if(!v.example&&parsed.hash!==v.source_sha256) return clear(c,changed)
    try {
      const body={...parsed.query,preview_id:v.preview_id,source_sha256:v.source_sha256,confirm_export:true}
      const blob=await api(apiPath+'download',body,{attachment:archive},op.signal)
      if(!current()) return
      const magic=new DataView(await blob.slice(0,4).arrayBuffer())
      if(!current()) return
      if(magic.byteLength!==4||magic.getUint32(0)!==0x504b0304) throw Error()
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,archive)}
      finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      revoke(c,'已生成本次核查包，分享前请核对内容。')
    } catch(e) {if(current()) failure(c,e)}
  }
  const start=fn=>b=>{if(live(active)&&active.root.contains(b)) return fn(active,b)}
  const run=fn=>start((c,b)=>{if(fresh(c)) return fn(c,b)})
  const actions={
    g09ThermoOpen:open,
    g09ThermoChoose:start(c=>{if(!c.view&&!c.op) c.input.click()}),
    g09ThermoLesson:start(c=>load(c,'lesson')),
    g09ThermoConflict:start(c=>load(c,'conflict')),
    g09ThermoReturn:start(c=>{
      const t=c.transfer
      if(t&&!c.op) return openModes(c.trigger,t.file,t.hash,t.mode)
    }),
    g09ThermoStop:start(c=>clear(c)),
    g09ThermoClear:start(c=>clear(c)),
    g09ThermoTerm:run((c,b)=>term(c,b.dataset.term)),
    g09ThermoMode:run((c,b)=>{
      mode(c,Number(b.dataset.mode))
      $('#gt-mode',c.root).focus()
      $('#gt-mode-note',c.root).scrollIntoView({block:'center'})
    }),
    g09ThermoModes:run(c=>{if(!c.op&&!c.view.example) return openModes(c.trigger,c.source,c.view.source_sha256,c.mode)}),
    g09ThermoExport:run(c=>{
      $('.gt-save',c.root).scrollIntoView({block:'center'})
      const target=c.op?act(c,'Cancel'):c.confirm
      target.focus({preventScroll:true})
    }),
    g09ThermoDownload:run(download),
    g09ThermoCancel:run(c=>{if(c.op) revoke(c,'下载已取消。')})
  }
  return {actions,destroy,open,get trigger(){return active?.trigger}}
}
