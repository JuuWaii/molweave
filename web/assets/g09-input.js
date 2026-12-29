// Gaussian input is untrusted data. Keep the File and ticket in this
// dialog only. Never forward a file name, route or title to the draft.
import { $ } from './ui.js'
import { blankSystem } from './model.js'
import { molfileTarget } from './molfile.js'
import { draftXYZ } from './scene.js'
import { digest, sha } from './precision.js'
import { inputStart, inputResult } from './g09-input-view.js'

const prefix='/api/gaussian/input/'
const archive='MolWeave-G09-input.zip'
const limit=256*1024
const invalid='结构、电子态或来源与预览不一致。请重新选择并核对。'
const expired='预览已失效或草稿已变化，请重新打开并预览。'
const changed='无法重读同一份输入或文件已改变。请重新选择。'
const integer=(n,lo=1,hi=limit)=>Number.isSafeInteger(n)&&n>=lo&&n<=hi
const check=condition=>{if(!condition) throw Error(invalid)}
export const gaussianInputKind=file=>/\.(?:gjf|com)$/i.test(file?.name)
const button=(c,key)=>$(`[data-gi="${key}"]`,c.root)

function validateFile(file) {
  if(!gaussianInputKind(file)||!integer(file.size))
    throw Error('请选择单个非空 .gjf 或 .com 文本文件，大小不超过 256 KiB。')
}

const binary='含空字节，不能作为 Gaussian 输入。请使用 UTF-8 或 ASCII 文本，切勿打开可执行程序。'
export async function inputRequest(file) {
  validateFile(file)
  let bytes
  try {bytes=new Uint8Array(await file.arrayBuffer())}
  catch {throw Error(changed)}
  if(bytes.length!==file.size) throw Error(changed)
  if(bytes.includes(0)) throw Error(binary)
  const hash=await crypto.subtle.digest('SHA-256',bytes)
  let raw=''
  for(let i=0;i<bytes.length;i+=8192) raw+=String.fromCharCode(...bytes.subarray(i,i+8192))
  return {query:{content_base64:btoa(raw)},size:bytes.length,
    hash:Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,'0')).join('')}
}

export async function validateInput(v,source,version) {
  const demo=source.query.example==='water'
  check(v&&v.version===version&&v.example===demo&&typeof v.synthetic==='boolean'&&(!demo||v.synthetic)&&
    (demo||source.query.example===undefined)&&v.expires_in===600&&typeof v.preview_id==='string'&&/^[a-z0-9_-]{32}$/i.test(v.preview_id)&&
    sha(v.source_sha256)&&integer(v.source_bytes)&&(demo||v.source_sha256===source.hash&&v.source_bytes===source.size)&&
    sha(v.xyz_sha256)&&typeof v.xyz==='string'&&v.xyz.length<=limit*2&&v.xyz.endsWith('\n')&&
    integer(v.atom_count,1,512)&&Array.isArray(v.atoms)&&v.atoms.length===v.atom_count&&
    typeof v.formula==='string'&&/^(?:[A-Z][a-z]?\d*)+$/.test(v.formula)&&v.formula.length<=2048&&
    v.unit==='angstrom'&&typeof v.units_explicit==='boolean'&&integer(v.charge,-999,999)&&
    integer(v.electrons)&&integer(v.multiplicity,1,Math.min(v.electrons+1,999))&&
    (v.electrons-v.multiplicity+1)%2===0&&integer(v.route_line)&&integer(v.charge_line,v.route_line+1)&&
    v.first_atom_line===v.charge_line+1&&v.last_atom_line===v.charge_line+v.atom_count&&
    Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string'))
  const lines=v.xyz.split('\n'),geometry=draftXYZ(v.xyz,false)
  check(geometry?.atoms.length===v.atom_count&&lines.length===v.atom_count+3&&lines[0]===String(v.atom_count)&&
    lines[1]===`MolWeave G09 input${v.synthetic?' SYNTHETIC':''} Angstrom sha256=${v.source_sha256} `+
      `state-line=${v.charge_line} atom-lines=${v.first_atom_line}-${v.last_atom_line}`)
  const counts=new Map()
  let electrons=-v.charge
  for(const [i,a] of v.atoms.entries()) {
    check(a&&a.index===i+1&&a.line===v.first_atom_line+i&&integer(a.atomic_number,1,118)&&
      a.element===geometry.atoms[i].element&&[a.x,a.y,a.z].every(t=>typeof t==='string'&&t&&t.length<=48&&!/\s/.test(t)&&Math.abs(+t)<1e5)&&
      lines[i+2]===[a.element,a.x,a.y,a.z].join(' '))
    counts.set(a.element,(counts.get(a.element)||0)+1)
    electrons+=a.atomic_number
  }
  const elements=[...counts.keys()].sort()
  const order=counts.has('C')?['C','H',...elements.filter(k=>k!=='C'&&k!=='H')].filter(k=>counts.has(k)):elements
  check(order.map(k=>k+(counts.get(k)>1?counts.get(k):'')).join('')===v.formula)
  check(electrons===v.electrons&&await digest(v.xyz)===v.xyz_sha256)
  return geometry
}

export function checkSelection(data,v) {
  check(data&&['xyz','source_sha256','xyz_sha256','charge','multiplicity'].every(key=>data[key]===v[key]))
}

export function gaussianInput({state,api,dialog,downloadPath,editSystems}) {
  let active
  const unchanged=(source,snapshot)=>Object.keys(snapshot).every(key=>snapshot[key]===source[key])
  const live=c=>active===c&&c.modal.open&&c.root.isConnected&&c.step===state.step&&c.draft===state.draft&&
    c.project===state.project&&c.plan===state.project?.selected_plan_id&&c.updated===state.project?.updated_at&&
    c.index===state.active&&unchanged(c.draft,c.fields)&&c.systems.length===c.draft.systems.length&&
    c.systems.every((system,i)=>unchanged(c.draft.systems[i],system))
  const fresh=c=>Date.now()<c.until&&performance.now()<c.deadline
  function reset(c) {
    c.op?.abort()
    clearTimeout(c.timer)
    c.scene?.destroy()
    c.op=c.scene=c.file=c.example=c.view=null
    c.input.value=''
    c.report.replaceChildren()
    c.report.removeAttribute('aria-busy')
    c.ready.hidden=button(c,'stop').hidden=true
    c.start.hidden=false
    c.modal.classList.remove('gm-wide')
  }
  function destroy() {
    if(active) {
      active.modal.removeEventListener('cancel',active.shrink,true)
      reset(active)
      active=null
    }
  }
  function clear(c,message='') {
    if(active!==c) return
    reset(c)
    c.status.textContent=message
    c.status.classList.toggle('ir-risk',Boolean(message))
    c.root.closest('.modal-body').scrollTop=0
    button(c,'choose').focus()
  }
  function failure(c,error) {
    if(error.httpStatus===403) return clear(c,'本机服务会话已失效。请先保留草稿，刷新后重选文件。')
    if(error.httpStatus===409) return clear(c,c.view?expired:'本机正忙或预览已失效，请稍后重新选择。')
    if([413,422].includes(error.httpStatus)||[invalid,changed,binary].includes(error.message)) return clear(c,error.message)
    clear(c,c.view?'未能重核输入或下载包。请重新选择并核对。':'本机读取失败，请检查文件和工作台后重试。')
  }
  function picked(c,file) {
    if(active!==c) return
    if(!live(c)) return clear(c,expired)
    clear(c)
    try {validateFile(file)}
    catch(error){return clear(c,error.message)}
    c.file=file
    $('p',c.ready).textContent=`已选 ${file.size} 字节。预览不会更改项目或草稿。`
    c.ready.hidden=false
    button(c,'preview').focus()
  }
  function current(c,op) {
    if(c!==active||c.op!==op) return false
    if(live(c)&&(!c.view||fresh(c))) return true
    clear(c,expired)
    return false
  }
  const request=c=>c.file?inputRequest(c.file):{query:{example:c.example}}
  async function preview(c,example) {
    if(c.op||c.view||!(example||c.file)) return
    if(!live(c)) return clear(c,expired)
    if(example) {c.example=example;c.file=null}
    const op=c.op=new AbortController()
    c.start.hidden=true
    button(c,'stop').hidden=false
    button(c,'stop').focus()
    c.status.classList.remove('ir-risk')
    c.status.textContent='正在本机核对完整输入…'
    const started=Date.now(),clock=performance.now()
    try {
      const source=await request(c)
      if(!current(c,op)) return
      const view=await api(prefix+'view',source.query,false,op.signal)
      if(!current(c,op)) return
      const geometry=await validateInput(view,source,state.boot.version)
      if(!current(c,op)) return
      c.until=started+view.expires_in*1000
      c.deadline=clock+view.expires_in*1000
      if(!fresh(c)) return clear(c,expired)
      c.view=view
      c.modal.classList.add('gm-wide')
      button(c,'stop').hidden=true
      c.status.textContent=''
      c.scene=inputResult(c.report,view,geometry,molfileTarget(c.draft))
      c.op=null
      c.timer=setTimeout(()=>{if(c.view===view) clear(c,expired)},c.deadline-performance.now())
      $('#gi-summary',c.report).focus()
      c.root.closest('.modal-body').scrollTop=0
    } catch(error) {
      if(current(c,op)) failure(c,error)
    }
  }
  function controls(c,message='') {
    const pending=!!c.op
    for(const [key,id] of [['download','gi-coordinates'],['select','gi-state']]) {
      const box=$('#'+id,c.report)
      if(!box) continue
      if(pending) box.checked=false
      box.disabled=pending
      button(c,key).disabled=pending||!box.checked
    }
    c.report.setAttribute('aria-busy',String(pending))
    button(c,'abort').hidden=!pending
    $('#gi-message',c.report).textContent=message
    if(pending) button(c,'abort').focus()
    else if(message) $('#gi-message',c.report).focus()
  }
  async function confirm(c,key) {
    const add=key==='select',view=c.view
    if(c.op||!view||!$(add?'#gi-state':'#gi-coordinates',c.report)?.checked) return
    if(!live(c)||!fresh(c)) return clear(c,expired)
    const op=c.op=new AbortController()
    controls(c,'正在重读输入并核对预览…')
    try {
      const source=await request(c)
      if(!current(c,op)) return
      if(c.file&&source.hash!==view.source_sha256) throw Error(changed)
      const body={...source.query,preview_id:view.preview_id,source_sha256:view.source_sha256,xyz_sha256:view.xyz_sha256,
        [add?'confirm_state':'confirm_coordinates']:true}
      const data=await api(prefix+key,body,add?false:{attachment:archive},op.signal)
      if(!current(c,op)) return
      if(add) {
        checkSelection(data,view)
        const target=molfileTarget(c.draft)
        check(target<8)
        const name='Gaussian · '+(view.formula.length<=96?view.formula:'输入结构')
        editSystems('已带入结构和电子态，请核对方向、角色与溶剂后再生成方案',()=>{
          c.draft.systems[target]={...blankSystem(),name,format:'xyz',text:data.xyz,
            charge:String(data.charge),multiplicity:String(data.multiplicity)}
          state.active=target
        })
        $('[data-system=name]').focus()
      } else {
        check(data instanceof Blob&&data.size>22&&await data.slice(0,4).text()==='PK\u0003\u0004')
        if(!current(c,op)) return
        const url=URL.createObjectURL(data)
        try {downloadPath(url,archive)}
        finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        c.op=null
        controls(c,'已请求下载。带入草稿仍需单独核对电子态。')
      }
    } catch(error) {
      if(current(c,op)) failure(c,error)
    }
  }
  function open(trigger,file) {
    if(active||state.step!==0||!trigger?.isConnected) return
    dialog('读取 Gaussian 输入',inputStart(),'gm-modal gopt-modal gi-modal')
    const root=$('#gi-root'),modal=root.closest('dialog')
    const c=active={trigger,root,modal,step:state.step,draft:state.draft,index:state.active,fields:{...state.draft},
      systems:state.draft.systems.map(s=>({...s})),
      project:state.project,plan:state.project?.selected_plan_id,updated:state.project?.updated_at,
      input:$('#gi-file',root),start:$('#gi-start',root),ready:$('#gi-ready',root),
      report:$('#gi-report',root),status:$('#gi-status',root)}
    c.shrink=e=>{
      const expand=$('.scene.expanded [data-act=expand]',root)
      if(e.target!==modal||!expand) return
      e.preventDefault()
      e.stopImmediatePropagation()
      expand.click()
      expand.focus()
    }
    modal.addEventListener('cancel',c.shrink,true)
    c.input.onchange=()=>{
      const next=c.input.files[0]
      c.input.value=''
      if(next) picked(c,next)
    }
    root.onchange=e=>{
      if(c.view&&!c.op&&e.target.matches('#gi-state,#gi-coordinates')) controls(c)
    }
    root.onclick=e=>{
      const b=e.target.closest('[data-gi]')
      if(!b||b.disabled||active!==c) return
      switch(b.dataset.gi) {
        case 'choose':return c.input.click()
        case 'water':case 'checkpoint':return preview(c,b.dataset.gi)
        case 'preview':return preview(c)
        case 'unpick':case 'clear':return clear(c)
        case 'stop':return clear(c,'已取消预览。草稿未更改。')
        case 'abort':
          if(c.view&&c.op) {
            c.op.abort()
            c.op=null
            controls(c,'已取消核对。请重新勾选后再操作。')
          }
          return
        case 'select':case 'download':return confirm(c,b.dataset.gi)
      }
    }
    if(file) picked(c,file)
    else button(c,'choose').focus()
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
