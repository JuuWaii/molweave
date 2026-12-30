// CTAB exchange. The single-record draft and group project are separate.
// Raw bytes and preview tickets always stay out of drafts.
import { sdfController, sdfRow, exampleHint } from './sdf-group.js'
import { $, btn, esc, icon, warnings } from './ui.js'
import { blankSystem, importedXYZ } from './model.js'
import { Scene, draftXYZ, sceneHTML } from './scene.js'
import { digest, sha } from './precision.js'
import { currentRelease } from './releases.js'

const limit=4194304,pageSize=6
const mismatch='文件、原记录或 XYZ 与本次预览不符。请重新选择文件。'
const expired='预览已过期或来源已变化，请重新预览。'
const number=(n,min,max)=>Number.isInteger(n)&&n>=min&&n<=max
const fields=(o,list)=>o&&typeof o==='object'&&!Array.isArray(o)&&
  Object.keys(o).length===list.length&&list.every(k=>Object.hasOwn(o,k))
const note=s=>typeof s==='string'&&s.trim()&&s.length<=512&&!/[\p{Cc}\p{Cf}<>]/u.test(s)
const sign=n=>n>0?'+'+n:String(n)
const header=['kind','file_sha256','file_bytes','record_count','method','rdkit_version']
const basic=['position','valid','record_sha256']
const full=[...basic,'version','atom_count','bond_count','fragment_count','hydrogen_count','formula','formal_charge','xyz_sha256','warnings']

export const molfileKind=file=>/\.(mol|sdf)$/i.exec(file?.name)?.[1].toLowerCase()
export function molfileError(file,kind) {
  if(!file||!molfileKind(file)) return '请选择一个 .mol 或 .sdf 文件。'
  if(molfileKind(file)!==kind) return '格式和扩展名不一致，请核对后重新预览。'
  if(!number(file.size,1,limit)) return '文件须非空且不超过 4 MiB。可先按记录拆分 SDF。'
  return ''
}
async function hash(bytes) {
  const result=await crypto.subtle.digest('SHA-256',bytes)
  return Array.from(new Uint8Array(result),b=>b.toString(16).padStart(2,'0')).join('')
}
// Match only a complete $$$$ line at the byte level. Never decode SDF
// properties as text or normalize their line endings before hashing.
async function recordHashes(bytes) {
  const hashes=[]
  let start=0
  for(let line=0;line<bytes.length;) {
    let end=bytes.indexOf(10,line)
    if(end<0) end=bytes.length
    const stop=end<bytes.length&&bytes[end-1]===13?end-1:end
    if(stop-line===4&&bytes.subarray(line,stop).every(b=>b===36)) {
      if(hashes.length===100) break
      hashes.push(hash(bytes.subarray(start,line)))
      start=end+1
    }
    line=end+1
  }
  if(bytes.subarray(start).some(b=>![9,10,13,32].includes(b))) hashes.push(hash(bytes.subarray(start)))
  return Promise.all(hashes)
}
export async function readMolfile(file,kind) {
  const problem=molfileError(file,kind)
  if(problem) throw Error(problem)
  const bytes=new Uint8Array(await file.arrayBuffer())
  if(bytes.length!==file.size) throw Error(mismatch)
  const file_sha256=await hash(bytes)
  const records=kind==='mol'?[file_sha256]:await recordHashes(bytes)
  const chunks=[],size=24576 // multiple of 3, so only the final block needs padding
  for(let i=0;i<bytes.length;i+=size) chunks.push(btoa(String.fromCharCode(...bytes.subarray(i,i+size))))
  return {kind,file_bytes:bytes.length,file_sha256,records,data_base64:chunks.join('')}
}

export function validRow(r,position) {
  if(!r||r.position!==position||!sha(r.record_sha256)) return false
  if(r.valid===false) return fields(r,[...basic,'error'])&&note(r.error)
  return r.valid===true&&fields(r,full)&&['V2000','V3000'].includes(r.version)&&
    number(r.atom_count,1,512)&&number(r.fragment_count,1,r.atom_count)&&
    number(r.bond_count,r.atom_count-r.fragment_count,Math.min(1024,r.atom_count*(r.atom_count-1)/2))&&
    number(r.hydrogen_count,0,r.atom_count)&&number(r.formal_charge,-15*r.atom_count,15*r.atom_count)&&sha(r.xyz_sha256)&&
    typeof r.formula==='string'&&r.formula.length<=1024&&/^(?:[A-Z][a-z]?[0-9]*)+$/.test(r.formula)&&
    Array.isArray(r.warnings)&&r.warnings.length<=32&&r.warnings.every(note)
}
export function validMolfilePreview(v,source) {
  return Boolean(fields(v,[...header,'records','valid_count','preview_id','expires_in'])&&
    ['mol','sdf'].includes(v.kind)&&v.kind===source.kind&&v.file_sha256===source.file_sha256&&
    sha(v.file_sha256)&&v.file_bytes===source.file_bytes&&number(v.file_bytes,1,limit)&&
    typeof v.preview_id==='string'&&/^[a-z0-9_-]{32}$/i.test(v.preview_id)&&v.expires_in===600&&
    v.method==='molweave-ctab-xyz-v1'&&typeof v.rdkit_version==='string'&&/^[\w.+-]{1,64}$/.test(v.rdkit_version)&&
    number(v.record_count,1,v.kind==='mol'?1:100)&&Array.isArray(v.records)&&v.records.length===v.record_count&&
    v.record_count===source.records.length&&v.records.every((r,i)=>validRow(r,i+1)&&r.record_sha256===source.records[i])&&
    v.valid_count===v.records.filter(r=>r.valid).length)
}

// The original position includes failed rows. Identical structures at two
// positions may share a digest, so matching just the XYZ is insufficient.
export async function checkMolfileSelection(data,v,position) {
  const r=v.records[position-1],receipt=data?.receipt
  if(!number(position,1,v.record_count)||!r?.valid||!fields(data,['receipt','xyz'])||
     !fields(receipt,[...header,'record','software','version','source','units'])||
     receipt.software!=='MolWeave'||receipt.version!==currentRelease||
     receipt.source!=='https://github.com/JuuWaii/molweave'||receipt.units!=='angstrom'||
     !header.every(k=>v[k]===receipt[k])||!validRow(receipt.record,position)||
     !full.every(k=>k==='warnings'?JSON.stringify(r[k])===JSON.stringify(receipt.record[k]):r[k]===receipt.record[k])) return
  const xyz=data.xyz
  if(typeof xyz!=='string'||xyz.length>262144||!xyz.endsWith('\n')||/[^\x20-\x7e\n]/.test(xyz)||
    !xyz.startsWith(r.atom_count+'\nMolWeave XYZ (Angstrom)\n')||await digest(xyz)!==r.xyz_sha256) return
  const geometry=draftXYZ(xyz)
  if(geometry?.atoms.length!==r.atom_count||geometry.atoms.filter(a=>a.element==='H').length!==r.hydrogen_count) return
  return geometry
}

export function molfileTarget(draft) {
  const systems=draft.systems
  const pristine=systems.length===1&&Object.entries(blankSystem()).every(([key,value])=>systems[0][key]===value)
  return pristine?0:systems.length
}

function listHTML(v,page,order) {
  const start=page*pageSize,pages=Math.ceil(v.record_count/pageSize)
  const rows=v.records.slice(start,start+pageSize).map(r=>`<li>
    <span class="mf-index">${r.position}</span>
    ${r.valid?`<div><strong>${esc(r.formula)}</strong> <small>${r.version} · ${r.atom_count} 原子 · ${r.fragment_count} 片段 · 形式电荷 ${sign(r.formal_charge)}</small></div>
      <div class="mf-view">${sdfRow(r,order)}${btn('molfileView','查看','next','outline',`data-i="${r.position}" aria-label="查看第 ${r.position} 条 ${esc(r.formula)}"`)}</div>`:
      `<div class="mf-reject"><strong>不可用</strong><small>${esc(r.error)}</small></div>`}
  </li>`).join('')
  const pager=pages>1?`<div class="row mf-pages">
    ${btn('molfilePrev','上一页','back','text',page===0?'disabled':'')}
    <select id="molfile-page" aria-label="记录页码">${Array.from({length:pages},(_,i)=>
      `<option value="${i}" ${i===page?'selected':''}>${i+1} / ${pages}</option>`).join('')}</select>
    ${btn('molfileNext','下一页','next','text',page+1===pages?'disabled':'')}
  </div>`:''
  return `<div class="row between wrap">
    <h3 tabindex="-1" id="molfile-heading">${v.valid_count} 条可查看 <small>共 ${v.record_count} 条 · 保留原序号</small></h3>${pager}
    </div>
    <div id="sdf-controls"></div>
    <ol class="mf-rows" start="${start+1}" aria-label="文件中的结构记录">${rows}</ol>
    <small>${order?'点击已选帧可移出。形式电荷只供核对。':v.valid_count?'选择一条查看三维结构和 XYZ。形式电荷只供核对。':'未找到可转换的三维记录。请核对格式和结构完整性。'}</small>`
}

function detailHTML({receipt,xyz},slot) {
  const r=receipt.record,full=slot>=8
  return `<div class="row between wrap">
    ${btn('molfileBack','返回记录','back','text')}
    <h3 tabindex="-1" id="molfile-heading">${receipt.kind.toUpperCase()} 第 ${r.position} 条 · ${r.version}</h3>
  </div>
  <div class="mf-detail">
    <div>${sceneHTML()}<small>原序坐标 · Å。仅显示原子位置，成键请对照原文件。</small></div>
    <div class="stack">
      <div><h2>${esc(r.formula)}</h2>
        <p>${r.atom_count} 个原子，含 ${r.hydrogen_count} 个显式氢</p>
        <small>文件键表 ${r.bond_count} 个键 · ${r.fragment_count} 个连通片段</small></div>
      <div><strong>形式电荷合计 ${sign(r.formal_charge)}</strong>
        <small>仅供参考。草稿的总电荷、自旋多重度和片段划分均留空。</small></div>
      ${warnings(r.warnings)}
      <details><summary>查看 XYZ 坐标（Å）</summary><textarea id="molfile-xyz" aria-label="XYZ 原序坐标" readonly wrap="off" class="structure" rows="6" spellcheck="false">${esc(xyz)}</textarea></details>
      <details><summary>来源与转换摘要</summary>
        <small>MolWeave ${currentRelease} · RDKit ${esc(receipt.rdkit_version)}<br>${esc(receipt.method)} · SHA-256</small>
        <dl>${[['原文件',receipt.file_sha256],['原记录',r.record_sha256],['XYZ',r.xyz_sha256]].map(([k,v])=>`<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>
        <small>来源 JSON 不含坐标和文件名。请单独留存，创建项目只使用 XYZ。</small>
      </details>
      <div class="row wrap mf-downloads">
        ${btn('molfileXYZ','下载 XYZ','download','text')}
        ${btn('molfileReceipt','来源 JSON','download','text')}
      </div>
    </div>
  </div>
  <small>按原顺序保留元素和坐标，未增删氢、重新嵌入或优化。加入后，草稿画布的连线仅按距离估计。</small>
  <div class="mf-add row between wrap">
    <small>${full?'已使用全部 8 套体系位置，仍可下载文件。':slot?`将新增体系 ${slot+1}，保留已有体系。若只需这一条，请从「新建」开始。`:'将填入首个空白体系。'}不会创建项目或自动计算。</small>
    ${btn('molfileAdd','加入 XYZ 草稿','plus','primary',full?'disabled':'')}
  </div>`
}

const initial=()=>`<div class="mf-file">
  <input type="file" accept=".mol,.sdf" id="molfile-input" hidden>
  ${btn('molfileChoose','选择文件','upload','outline')}
  <small id="molfile-info">.mol 或 .sdf · ≤ 4 MiB</small>
  <select id="molfile-kind" aria-label="文件格式" disabled>
    <option value="">格式</option><option value="mol">MOL</option><option value="sdf">SDF</option>
  </select>
  ${btn('molfilePreview','本机预览','eye','primary','disabled')}
</div>
<div id="molfile-note"><small>仅在本机核对文件，不保存原件。支持三维 V2000 / V3000，每条最多 512 个原子和 1,024 个键。SDF 最多 100 条，可单条查看或选取同一体系的多构型。</small>${exampleHint()}</div>
<div id="molfile-status" role="status" tabindex="-1"></div>
${btn('molfileStop','取消等待','','outline','hidden')}
<div id="molfile-content"></div>`

const failure=error=>{
  // Browser errors may contain paths. Do not render native exceptions or arbitrary response bodies.
  if(error.httpStatus===409) return error.message==='本机正在核对结构，请稍后重试。'?'本机正在核对另一份结构，请稍后重新预览。':expired
  if(error.httpStatus===413) return '文件超出大小限制。请使用不超过 4 MiB 的文件。'
  if(error.httpStatus===422) return '无法按此格式读取。请检查文件格式、分隔行、记录数量和完整性。'
  if(error.httpStatus===429||error.httpStatus===503) return '本机解析繁忙或超时，请稍后重新预览。'
  return '无法核对结构。请检查文件是否可读、本机工作台是否在运行，再重新预览。'
}

export function molfileController({state,api,dialog,downloadPath,editSystems,busy,openProject,hasChanges}) {
  let active
  const groups=sdfController({active:()=>active,live:c=>live(c),ready,controls,clearView,list,focus,
    reset,readMolfile,api,busy,downloadPath,openProject,hasChanges,pageSize})
  // Shallow snapshots keep even a large draft isolated without repeatedly
  // serializing its structure texts. Draft system fields are primitives.
  const same=(object,snapshot)=>Object.keys(snapshot).every(key=>object[key]===snapshot[key])
  const live=c=>active===c&&c?.box.isConnected&&state.step===0&&state.project===c.project&&
    state.draft===c.draft&&state.active===c.index&&same(c.draft,c.saved)&&
    c.draft.systems.length===c.systems.length&&c.draft.systems.every((s,i)=>same(s,c.systems[i]))

  function clearView(c) {
    c.scene?.destroy()
    c.scene=c.selected=c.group=c.consent=null
    c.box.replaceChildren()
    c.modal.classList.remove('mf-inspect')
    c.note.hidden=false
  }
  function controls(c,op=null) {
    c.pending=op
    c.preview.disabled=Boolean(op||molfileError(c.file,c.kind.value))
    c.stop.hidden=!op
    c.box.setAttribute('aria-busy',String(Boolean(op)))
  }
  function reset(c,msg='') {
    clearTimeout(c.timer)
    c.pending?.abort()
    clearView(c)
    c.view=c.order=null
    c.checking=false
    controls(c)
    c.status.textContent=msg
    if(msg) c.status.focus()
  }
  function destroy() {
    if(!active) return
    const c=active
    active=null
    reset(c)
    c.file=null
  }
  function changed(c,file,example=false) {
    if(!live(c)) return
    c.file=file
    c.example=example
    $('[data-act=sdfTry]',c.modal).hidden=true
    $('.sdf-example',c.modal).open=false
    c.kind.value=molfileKind(file)||''
    c.kind.disabled=!c.kind.value
    c.info.textContent=c.kind.value?(example?'乙醇示例 · ':'')+c.kind.value.toUpperCase()+' · '+file.size.toLocaleString('zh-CN')+' 字节':'仅限 .mol / .sdf'
    c.choose.innerHTML=icon('upload')+'更换文件'
    const issue=molfileError(file,c.kind.value)
    reset(c,issue)
    if(!issue) c.preview.focus()
  }
  async function tryExample(c) {
    if(!live(c)||c.pending||c.file) return
    const op=new AbortController()
    controls(c,op)
    c.status.textContent='正在读取本机乙醇示例…'
    c.stop.focus()
    try {
      const blob=await api('/api/sdf-example',null,'sdf',op.signal)
      if(!live(c)||c.pending!==op||c.file) return
      changed(c,new File([blob],'MolWeave-ethanol.sdf'),true)
      return inspect(c)
    } catch {
      if(live(c)&&c.pending===op) reset(c,'未能读取本机示例，可下载后自行选择文件。')
    }
  }
  function open(trigger,file) {
    if(state.step!==0||active) return
    dialog('导入三维结构 · MOL / SDF',initial(),'molfile-modal')
    const c=active={trigger,project:state.project,draft:state.draft,index:state.active,saved:{...state.draft},
      systems:state.draft.systems.map(s=>({...s})),
      modal:$('dialog'),box:$('#molfile-content'),kind:$('#molfile-kind'),input:$('#molfile-input'),
      status:$('#molfile-status'),info:$('#molfile-info'),note:$('#molfile-note'),
      choose:$('[data-act=molfileChoose]'),preview:$('[data-act=molfilePreview]'),stop:$('[data-act=molfileStop]')}
    c.input.onchange=()=>{
      const selected=c.input.files[0]
      c.input.value=''
      if(selected) changed(c,selected)
    }
    c.kind.onchange=()=>reset(c,molfileError(c.file,c.kind.value))
    if(file) changed(c,file)
    else c.choose.focus()
  }
  function ready(c) {
    if(!c?.view||c.pending) return false
    if(!live(c)||c.kind.value!==c.view.kind||Date.now()>=c.until) {
      reset(c,expired)
      return false
    }
    return true
  }
  function focus(c,selector='#molfile-heading') {
    c.modal.scrollTop=0
    $(selector,c.box)?.focus()
  }
  function list(c,page,previous) {
    if(!ready(c)||!number(page,0,Math.ceil(c.view.record_count/pageSize)-1)) return
    clearView(c)
    c.page=page
    c.box.innerHTML=listHTML(c.view,page,c.order)
    groups.refresh(c)
    focus(c,previous?`[data-act=molfileView][data-i="${previous}"]`:undefined)
    $('#molfile-page',c.box)?.addEventListener('change',e=>list(c,Number(e.target.value)))
  }
  function show(c,data,geometry) {
    clearView(c)
    c.selected=data
    c.modal.classList.add('mf-inspect')
    c.note.hidden=true
    c.box.innerHTML=detailHTML(data,molfileTarget(c.draft))
    if(c.order) $('.mf-add',c.box).innerHTML=btn('molfileBack','返回并继续选取','back','outline')
    const root=$('.scene',c.box)
    // The receipt gives counts, not bond indices. In particular a short
    // Li–O distance must not look like a bond asserted by the original file.
    $('option[value="ball"]',root).textContent='原子位置'
    $('option[value="stick"]',root).remove()
    c.scene=new Scene(root)
    c.scene.set({...geometry,bonds:[]},'','','')
    focus(c)
  }
  async function inspect(c,row=null) {
    if(c!==active||!c||c.pending) return
    if(!live(c)) return reset(c,expired)
    const file=c.file,kind=c.kind.value,issue=molfileError(file,kind)
    if(issue) return reset(c,issue)
    if(row) {
      if(!ready(c)||c.selected||!row.valid||c.view.records[row.position-1]!==row||
        Math.floor((row.position-1)/pageSize)!==c.page) return
      clearView(c)
    } else reset(c)
    const op=new AbortController(),started=Date.now()
    const current=()=>{
      if(c!==active||c.pending!==op) return false
      if(live(c)&&file===c.file&&kind===c.kind.value&&(!row||Date.now()<c.until)) return true
      reset(c,expired)
      return false
    }
    controls(c,op)
    c.status.textContent=row?'正在核对原记录与坐标…':'正在本机读取三维结构…'
    c.stop.focus()
    try {
      const src=await readMolfile(file,kind)
      if(!current()) return
      const body={kind,data_base64:src.data_base64}
      if(row) {
        const v=c.view
        if(src.file_bytes!==v.file_bytes||src.file_sha256!==v.file_sha256) return reset(c,mismatch)
        Object.assign(body,{preview_id:v.preview_id,file_sha256:v.file_sha256,position:row.position,
          record_sha256:row.record_sha256,xyz_sha256:row.xyz_sha256})
      }
      const res=await api('/api/molfile/'+(row?'select':'preview'),body,false,op.signal)
      if(!current()) return
      if(row) {
        const geometry=await checkMolfileSelection(res,c.view,row.position)
        if(!current()) return
        if(!geometry) return reset(c,mismatch)
        c.status.textContent=''
        show(c,res,geometry)
        controls(c)
      } else {
        if(!validMolfilePreview(res,src)) return reset(c,mismatch)
        c.view=res
        c.until=started+1000*res.expires_in
        if(Date.now()>=c.until) return reset(c,expired)
        c.timer=setTimeout(()=>{if(active===c&&!c.saving&&c.view===res) reset(c,expired)},c.until-Date.now())
        controls(c)
        c.status.textContent=''
        list(c,0)
      }
    } catch(error) {
      if(active===c&&c.pending===op) reset(c,failure(error))
    }
  }
  function save(c,summary) {
    if(!ready(c)||!c.selected) return
    const {receipt,xyz}=c.selected
    const blob=new Blob([summary?JSON.stringify(receipt,null,2)+'\n':xyz],{type:summary?'application/json':'text/plain;charset=utf-8'})
    const url=URL.createObjectURL(blob)
    downloadPath(url,`MolWeave-${receipt.kind}-${receipt.record.position}.${summary?'json':'xyz'}`)
    setTimeout(()=>URL.revokeObjectURL(url),30000)
  }
  function add(c) {
    if(!ready(c)||!c.selected) return
    const target=molfileTarget(c.draft)
    if(target>=8) return
    const {receipt,xyz}=c.selected
    const name=receipt.kind.toUpperCase()+' 记录 '+receipt.record.position
    c.selected=null
    editSystems('已加入 '+name+'，请核对电荷和自旋',()=>{
      c.draft.systems[target]=importedXYZ(name,xyz,receipt.record)
      state.active=target
    })
    $('[data-system=name]').focus()
  }
  return {open,destroy,get trigger(){return active?.trigger},actions:{
    ...groups.actions,
    sdfTry:()=>tryExample(active),
    molfileOpen:b=>open(b),
    molfileChoose:()=>{if(live(active)) active.input.click()},
    molfilePreview:()=>inspect(active),
    molfileStop:()=>{if(active?.checking) return groups.stop(active);if(active?.pending) reset(active,'已取消等待，未更改草稿。')},
    molfileView:b=>{
      const n=Number(b.dataset.i)
      if(active?.box.contains(b)&&number(n,1,active.view?.record_count)) return inspect(active,active.view.records[n-1])
    },
    molfilePrev:()=>list(active,active.page-1),molfileNext:()=>list(active,active.page+1),
    molfileBack:()=>list(active,active.page,active.selected?.receipt.record.position),
    molfileAdd:()=>add(active),molfileXYZ:()=>save(active,false),molfileReceipt:()=>save(active,true)
  }}
}
