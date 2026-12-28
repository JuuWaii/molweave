// A frame belongs to the archived parent input, never the displayed image,
// an aligned geometry, or a batch index. Preview and creation are separate.
import { $, btn, esc, option, tool, warnings } from './ui.js'
import { draftXYZ, Scene, sceneHTML } from './scene.js'
import { digest, sha } from './precision.js'
import { currentRelease } from './releases.js'
import { projectSdf, sdfPositions } from './sdf-origin.js'
import { savedTrajectory } from './trajectory-batch.js'
import { sdfProjectFields } from './sdf-group.js'

const roles={primary:'主体',complex:'复合物',polymer:'聚合物'}
const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max
const versions=new Set(['0.8.1',...Array.from({length:Number(currentRelease.split('.')[1])},(_,i)=>'0.'+(i+1)+'.0')])
const token=s=>typeof s==='string'&&/^[\w-]{32}$/.test(s)
const canonical=value=>JSON.stringify(value,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?
  Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v)
const same=(a,b)=>canonical(a)===canonical(b)
const text=s=>typeof s==='string'&&s.trim()&&!/[\p{Cc}\p{Cf}<>]/u.test(s)
const signed=n=>n==null?'待填写':n>0?'+'+n:String(n)
const frameType=o=>o.source==='sdf'?'组内帧':'轨迹帧'
const invalid='原帧、坐标或来源无法核对。请重新打开原项目，检查归档后再试。'
const expired='本次预览已过期，请重新核对原帧。'
const uncertain='未能确认新项目是否已保存，请先检查历史项目，勿重复提交。'
const required='请填写项目名称和方向，并核实总电荷及多重度。'

function file(p,path,hash) {
  const files=p.files?.filter(f=>f?.path===path)
  if(files?.length!==1) return
  const f=files[0]
  if(f.scope==='structure'&&sha(f.sha256)&&(!hash||hash===f.sha256)&&
    f.url==='/api/projects/'+p.id+'/files/'+f.id) return f
}
export function frameSource(p,index) {
  if(!token(p?.id)||!text(p.updated_at)) return
  const direct=index===null
  const r=direct?null:p.results?.[index]
  const trajectory=!direct&&savedTrajectory(p,r)
  if(!direct&&!trajectory) return
  const positions=direct||sdfPositions(p,r)
  const group=positions?projectSdf(p):null
  if(positions&&!group||direct&&!file(p,'structures/sdf/frames.xyz',group.xyz_sha256)) return
  const system_id=direct?'s1':r.system_id
  const system=p.systems.find(s=>s.id===system_id)
  const st=direct?p.structures.find(s=>s.id===system_id):trajectory.st
  const count=direct?group.frame_count:trajectory.count
  if(!system||!st||!integer(st.atoms?.length,2,20000)||count*st.atoms.length>250000) return
  const query={source:direct?'sdf':'trajectory',system_id,plan_id:p.selected_plan_id,updated_at:p.updated_at,
    ...(direct?{group_sha256:group.group_sha256}:{source_run_id:r.run_id})}
  return {p,index,query,count,system,st,group,hash:direct?group.xyz_sha256:trajectory.raw.sha256}
}
export function frameQuery(src,frame) {
  if(src&&integer(frame,1,src.count)) return {...src.query,frame}
}
function validOrigin(o) {
  if(o?.schema!=='molweave.original-frame.v1'||!['sdf','trajectory'].includes(o.source)||!/^[a-f0-9]{32}$/.test(o.source_project_id)||
    !versions.has(o.source_version)||
    !(o.source==='sdf'?o.source_run_id===null&&!!o.sdf:/^[a-f0-9]{12}$/.test(o.source_run_id)&&text(o.plan_id))||
    !(o.plan_id===null||text(o.plan_id)&&/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/.test(o.plan_id))||!integer(o.system_count,1,8)||!/^s[1-8]$/.test(o.system_id)||Number(o.system_id[1])>o.system_count||
    !integer(o.frame_count,2,2000)||!integer(o.frame,1,o.frame_count)||!integer(o.atom_count,2,20000)||
    o.atom_count*o.frame_count>250000||o.units!=='angstrom'||!sha(o.source_sha256)||!sha(o.xyz_sha256)||
    !Object.hasOwn(roles,o.role)||!(o.charge===null||integer(o.charge,-999,999))||
    !(o.multiplicity===null||integer(o.multiplicity,1,999))||!Array.isArray(o.fragments)||o.fragments.length>128||
    !Array.isArray(o.warnings)||!o.warnings.every(w=>text(w)&&w.length<=1024)) return false
  const ids=new Set()
  for(const part of o.fragments) {
    if(!Array.isArray(part)||!part.length) return false
    for(const n of part) {
      if(!integer(n,1,o.atom_count)||ids.has(n)) return false
      ids.add(n)
    }
  }
  if(ids.size&&ids.size!==o.atom_count) return false
  const s=o.sdf
  return s===null||Boolean(s&&o.system_count===1&&o.system_id==='s1'&&s.group_frame===o.frame&&integer(s.record_count,o.frame_count,100)&&
    integer(s.position,1,s.record_count)&&['V2000','V3000'].includes(s.version)&&
    integer(s.formal_charge,-15*o.atom_count,15*o.atom_count)&&
    [s.file_sha256,s.record_sha256,s.group_sha256,s.graph_sha256].every(sha))
}
function matchesGroup(o,g) {
  if(!g) return o.sdf===null
  const s=o.sdf,f=g.frames[o.frame-1]
  return s&&f&&g.xyz_sha256===o.source_sha256&&f.xyz_sha256===o.xyz_sha256&&
    ['position','record_sha256','version'].every(k=>f[k]===s[k])&&
    ['file_sha256','record_count','formal_charge','group_sha256','graph_sha256'].every(k=>s[k]===g[k])&&
    same(s.graph,g.graph)
}
function coordinate(n) {
  if(n.length>48||!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][+-]?\d+)?$/.test(n)) return false
  const value=Number(n.replace(/[dD]/,'e'))
  return Math.abs(value)<=1e5&&(value!==0||!/[1-9]/.test(n.split(/[eEdD]/,1)[0]))
}
export async function checkFrame(src,q,data) {
  const o=data?.origin,xyz=data?.xyz
  if(!src||!validOrigin(o)||!same(q,frameQuery(src,o.frame))||!token(data.preview_id)||data.expires_in!==600||
    o.source_project_id!==src.p.id||o.source_version!==src.p.version||o.source_run_id!==(q.source_run_id??null)||
    o.system_count!==src.p.systems.length||o.system_id!==q.system_id||o.source!==q.source||o.plan_id!==q.plan_id||
    o.frame_count!==src.count||o.atom_count!==src.st.atoms.length||o.source_sha256!==src.hash||
    o.charge!==(src.system.charge??null)||o.multiplicity!==(src.system.multiplicity??null)||
    o.role!==(Object.hasOwn(roles,src.system.role)?src.system.role:'primary')||
    !same(o.fragments,src.system.fragments||[])||!matchesGroup(o,src.group)||
    typeof xyz!=='string'||xyz.length>4000000||!xyz.endsWith('\n')||await digest(xyz)!==o.xyz_sha256) return
  const lines=xyz.split('\n')
  if(lines[0]!==String(o.atom_count)||lines[1]!=='MolWeave XYZ (Angstrom)'||lines.length!==o.atom_count+3) return
  for(let i=0;i<o.atom_count;i++) {
    const [element,...numbers]=lines[i+2].split(' ')
    if(element!==src.st.atoms[i].element||numbers.length!==3||!numbers.every(coordinate)) return
  }
  // Keep the exact signed digit strings in the preview, hash and download.
  // Only the local display parser needs Fortran exponents in decimal notation.
  const geometry=o.atom_count<=10000?draftXYZ(xyz.replace(/([\d.])[Dd](?=[+-]?\d)/g,'$1e'),!o.sdf):null
  if(!geometry&&o.atom_count<=10000) return
  if(o.sdf) {
    const graph=o.sdf.graph
    if(graph?.atoms?.length!==o.atom_count||graph.atoms.some((a,i)=>a?.element!==geometry.atoms[i].element)||
      !Array.isArray(graph.bonds)||graph.bonds.length!==src.group.bond_count||
      graph.bonds.some(b=>!integer(b?.a,1,o.atom_count)||!integer(b?.b,1,o.atom_count)||b.a===b.b||![1,2,3,4,9].includes(b.order))) return
    geometry.bonds=graph.bonds.map(b=>[b.a,b.b,b.order])
  }
  return {data,q,geometry}
}
export function frameFields(v,fields) {
  const parsed=sdfProjectFields(fields)
  const o=v?.data.origin
  if(!parsed||!o||o.charge!==null&&o.charge!==parsed.charge||
    o.multiplicity!==null&&o.multiplicity!==parsed.multiplicity) return
  return parsed
}
export function frameOrigin(p) {
  const o=p?.frame_origin,s=p?.systems?.[0],st=p?.structures?.[0]
  if(!validOrigin(o)||!sha(o.origin_sha256)||o.source_project_id===p.id||p.sdf_group||p.solvent||
    p.systems?.length!==1||p.structures?.length!==1||s?.id!=='s1'||st?.id!=='s1'||s.format!=='xyz'||
    st.periodic||st.cell?.length||st.atoms?.length!==o.atom_count||!s.text||s.text!==st.original||
    o.role!==s.role||!same(s.fragments,o.fragments)||!integer(s.charge,-999,999)||!integer(s.multiplicity,1,999)||
    o.charge!==null&&s.charge!==o.charge||o.multiplicity!==null&&s.multiplicity!==o.multiplicity||
    o.selected_charge!==s.charge||o.selected_multiplicity!==s.multiplicity||
    !file(p,'structures/frame/selected.xyz',o.xyz_sha256)||!file(p,'structures/frame/origin.json')) return
  return o
}
export function validFrameProject(p,v,fields) {
  const o=frameOrigin(p)
  if(!o||!token(p.id)||p.name!==fields.name||p.direction!==fields.direction||p.selected_plan_id!==null||
     p.systems[0].text!==v.data.xyz||p.systems[0].charge!==fields.charge||p.systems[0].multiplicity!==fields.multiplicity||
     !p.plans?.length||!['results','literature','curated','search_history','selected_literature_ids','selected_bibliography_ids']
       .every(k=>Array.isArray(p[k])&&!p[k].length)) return false
  return Object.entries(v.data.origin).every(([k,value])=>same(o[k],value))
}

function identity(o) {
  const s=o.sdf
  return frameType(o)+' '+o.frame+' / '+o.frame_count+
    (s?(o.source==='sdf'?'':' · 组内帧 '+s.group_frame)+' · SDF 原条 '+s.position:'')
}
function snapshot(o) {
  return `<dl class="origin-facts">
    <dt>来源</dt><dd>MolWeave ${esc(o.source_version)} · ${o.source==='sdf'?'SDF 构型组':'轨迹 '+esc(o.source_run_id)} · ${o.system_id}</dd>
    <dt>原项目</dt><dd>${esc(o.source_project_id)}</dd>
    <dt>方案</dt><dd>${esc(o.plan_id||'原项目尚未选定方案')}</dd>
    <dt>总电荷</dt><dd>${signed(o.charge??o.selected_charge)}${o.charge===null&&o.selected_charge!=null?'（建项时填写）':''}</dd>
    <dt>多重度</dt><dd>${o.multiplicity??o.selected_multiplicity??'待填写'}${o.multiplicity===null&&o.selected_multiplicity!=null?'（建项时填写）':''}</dd>
    <dt>多帧 XYZ</dt><dd>${o.source_sha256}</dd>
    <dt>所选 XYZ</dt><dd>${o.xyz_sha256}</dd>
    ${o.sdf?`<dt>原 SDF</dt><dd>${o.sdf.file_sha256}</dd>
      <dt>原条 ${o.sdf.position}</dt><dd>${o.sdf.record_sha256}</dd>`:''}
  </dl>`
}
export function frameOriginPanel(p,download) {
  if(!p?.frame_origin) return ''
  const o=frameOrigin(p)
  if(!o) return '<small class="warning">原帧来源不完整，请重新打开项目，检查归档。</small>'
  return `<details class="origin-panel">
    <summary><strong>原帧来源</strong>　${identity(o)}</summary>
    <small>建项时保存的快照。重新打开仅核对本项目原件，不会重读原项目。原编号从 1 起，帧序不代表时间或布居。</small>
    ${snapshot(o)}
    <div class="row wrap">${download(file(p,'structures/frame/selected.xyz'),'所选 XYZ','text')}
      ${download(file(p,'structures/frame/origin.json'),'来源 JSON','text')}
      <small>文件摘要均为 SHA-256</small></div>
  </details>`
}

const directions=['GFN2-xTB 气相固定几何单点能','电子结构与电荷分布','几何优化与振动频率']
const action=(k,root=document)=>$('[data-act=frame'+k+']',root)
function controls(src,back) {
  const {query:q,count,group,system,st}=src
  const jump=count<=8?`<div class="origin-chips" role="group" aria-label="按帧号查看">${Array.from({length:count},(_,i)=>
    btn('frameJump',`帧 ${i+1}${group?`<small>原条 ${group.frames[i].position}</small>`:''}`,'','outline',`data-frame="${i+1}" aria-pressed="false"`)).join('')}</div>`:''
  return `<section id="origin-review" class="stack">
    <div class="row wrap between">
      <div><strong>${q.source==='sdf'?'SDF 构型组':'轨迹 '+esc(q.source_run_id)} · ${count} 帧</strong>
        <small>${esc(system.name)} · ${esc(system.id)} · ${st.atoms.length} 个原子。按原始帧号查看，不使用对齐坐标。</small></div>
      ${back?btn('frameBack','返回'+back,'back','text'):''}
    </div>
    ${jump}
    <div class="row wrap origin-nav">
      <div class="row">
        ${tool('framePrev','上一帧','back','disabled')}
        <label>${frameType(q)}<input id="origin-frame" type="number" inputmode="numeric" min="1" max="${count}" step="1" placeholder="1–${count}" aria-describedby="origin-status"></label>
        ${tool('frameNext','下一帧','next','disabled')}
      </div>
      ${group&&!jump?`<select id="origin-position" aria-label="按 SDF 原条定位组内帧">${option('','按原条号定位','')}
        ${[...group.frames].sort((a,b)=>a.position-b.position).map(f=>option(f.frame,'原条 '+f.position+' · 帧 '+f.frame)).join('')}</select>`:''}
      ${btn('framePreview','预览原帧','eye','outline','disabled')}
      ${btn('frameStop','取消等待','','text','hidden')}
    </div>
    <div id="origin-status" role="status" tabindex="-1"></div>
    <div id="origin-detail" aria-busy="false"></div>
  </section>`
}
function stateField(o,id,label,key) {
  const n=o[key]
  return `<label>${label}${n===null?' · 待填':' · 原值'}
    <input id="origin-${id}" type="number" min="${key==='charge'?'-999':'1'}" max="999" step="1" autocomplete="off"
      ${n===null?'required':`value="${n}" readonly`}></label>`
}
function review(v,dirty) {
  const {origin:o,xyz}=v.data
  const state=o.charge===null||o.multiplicity===null
  const bonds=o.sdf?'连线取自 SDF 显式键表，仅表示连接。':o.atom_count>500?'原子较多，仅显示位置。':'连线按距离估计，仅供定位。'
  const frag=o.fragments.length?`<details><summary>核对 ${o.fragments.length} 个原分片</summary>
    <ol>${o.fragments.map(f=>`<li>${f.join('、')}</li>`).join('')}</ol></details>`:''
  return `<div class="mf-detail">
    <div>${v.geometry?sceneHTML():'<p class="warning">原子数超过 10,000，已省略画布。坐标与下载仍保留完整原帧。</p>'}
      <small>${v.geometry?bonds:''}原始坐标 · Å。新项目 XYZ 连线按几何估计，不保留键级或立体标志。</small>
      <div class="row wrap mf-downloads">${btn('frameDownload','下载本帧 XYZ','download','text')}</div>
    </div>
    <div class="stack">
      <div><h3 id="origin-identity" aria-live="polite" aria-atomic="true">${identity(o)}</h3>
        <small>仅取 ${o.system_id}${o.system_count>1?'（原项目共 '+o.system_count+' 套体系）':''} · ${roles[o.role]} · ${o.fragments.length?o.fragments.length+' 个分片':'无指定分片'}。帧序不表示时间或布居。</small>
        ${o.sdf?`<small>${o.sdf.version} · 形式电荷合计 ${signed(o.sdf.formal_charge)}，仅供核对。</small>
          ${o.charge!==o.sdf.formal_charge?'<small class="sdf-alert">与原项目总电荷不同，请核实电子态后再建项。</small>':''}`:''}</div>
      ${frag}
      <details><summary>原帧 XYZ 坐标（Å）</summary><textarea id="origin-xyz" class="structure" aria-label="所选帧 XYZ" readonly spellcheck="false" rows="5" wrap="off">${esc(xyz)}</textarea></details>
      <details><summary>检查范围与来源 · SHA-256</summary>${snapshot(o)}${warnings(o.warnings)}</details>
      <div id="origin-editor" class="stack">
        <div class="line">${stateField(o,'charge','总电荷','charge')}${stateField(o,'multiplicity','多重度','multiplicity')}</div>
        ${state?'<small>原输入未明确给出全部电子态，请按该构型核实后填写。</small>':''}
        <label>新项目名称<input id="origin-name" required maxlength="128" autocomplete="off" placeholder="如 构型 ${o.frame} 对照"></label>
        <label>研究方向<textarea id="origin-direction" required maxlength="1200" rows="2" placeholder="填写方向或用下方快捷项"></textarea></label>
        <div id="origin-hints" class="row wrap">${['GFN2-xTB 单点','电荷分布','优化与频率'].map((label,i)=>btn('frameDirection',label,'plus','text',`data-i="${i}"`)).join('')}</div>
        <small>单独保存此帧。原项目保留，不带入溶剂环境、其他体系、结果、文献或授权。方法另选，不自动计算。${dirty?'当前另有未保存的编辑，建项后可保留当前页面。':''}</small>
        <label class="check"><input type="checkbox" id="origin-consent" autocomplete="off" disabled>
          已核对原帧、原子编号、电子态、显式氢、立体化学和分片，仅使用上述非周期体系。</label>
        <small id="origin-note" role="status">${required}</small>
        <div class="row wrap end">${btn('frameCreate','另建项目并查看方案','next','primary','disabled')}</div>
      </div>
    </div>
  </div>`
}

function nestedView(modal,html,title) {
  // Retain the exact cursor, export view and picked batch while inspecting a
  // frame from a plot. The archived source, never this DOM, supplies the XYZ.
  const prev=$('.modal-body',modal),heading=$('#modal-title',modal)
  const saved={title:heading.textContent,classes:modal.className,scroll:modal.scrollTop}
  const body=document.createElement('div')
  body.className='modal-body'
  body.innerHTML=html
  prev.hidden=true
  prev.before(body)
  modal.className='origin-modal'
  modal.scrollTop=0
  heading.textContent=title
  return ()=>{
    body.remove()
    prev.hidden=false
    heading.textContent=saved.title
    modal.className=saved.classes
    modal.scrollTop=saved.scroll
  }
}

function remember(c) {
  const panel=$('#origin-editor',c.root)
  if(!panel) return
  const scene=c.scene
  // Atom indices are common within one source. Recompute distances on the new
  // raw frame while preserving orientation, representation and picked atoms.
  if(scene) c.camera={rx:scene.rx,ry:scene.ry,rz:scene.rz,tx:scene.tx,ty:scene.ty,zoom:scene.zoom,mode:scene.mode,
    labels:scene.labels,measuring:scene.measuring,pair:scene.pair.slice()}
  c.values={frame:c.view.q.frame}
  for(const key of ['name','direction','charge','multiplicity']) c.values[key]=$('#origin-'+key,panel).value
}
function discard(c,message='') {
  clearTimeout(c.timer)
  c.op?.abort()
  c.op=null
  c.scene?.destroy()
  c.scene=null
  c.view=c.accepted=null
  c.detail.replaceChildren()
  c.detail.setAttribute('aria-busy','false')
  c.modal.classList.remove('origin-wide')
  c.status.textContent=message
  c.status.classList.toggle('sdf-alert',Boolean(message))
  action('Stop',c.root).hidden=true
}
function number(c) {
  const value=c.field.value
  if(/^\d{1,4}$/.test(value)&&integer(Number(value),1,c.src.count)) return Number(value)
}
function fieldValues(c) {
  return frameFields(c.view,Object.fromEntries(['name','direction','charge','multiplicity']
    .map(k=>[k,$('#origin-'+k,c.root).value])))
}

export function frameProjects({state,api,endpoint,dialog,busy,downloadPath,hasChanges,openProject}) {
  let active
  function destroy() {
    const c=active
    if(!c) return
    active=null
    discard(c)
  }
  function back() {
    const c=active
    if(!c?.restore) return false
    destroy()
    c.restore()
    c.trigger.focus({preventScroll:true})
    return true
  }
  const current=c=>Boolean(c&&c===active&&c.root.isConnected&&state.project===c.src.p&&state.step===c.step&&
    c.src.query.plan_id===state.project.selected_plan_id&&c.src.query.updated_at===state.project.updated_at)
  function nav(c) {
    const id=number(c),valid=id!==undefined
    action('Prev',c.root).disabled=!valid||id===1
    action('Next',c.root).disabled=!valid||id===c.src.count
    action('Preview',c.root).disabled=!valid||!!c.op
    action('Stop',c.root).hidden=!c.op
    c.field.setAttribute('aria-invalid',String(!valid&&!!c.field.value))
    for(const b of c.root.querySelectorAll('[data-act=frameJump]'))
      b.setAttribute('aria-pressed',String(Number(b.dataset.frame)===id))
    if(c.record) c.record.value=id||''
  }
  function edit(c) {
    if(!current(c)||c.saving) return
    remember(c)
    discard(c)
    nav(c)
    const id=number(c)
    if(id) {
      const f=c.src.group?.frames[id-1]
      c.status.textContent=(f?'SDF 原条 '+f.position+'。':'')+'点「预览原帧」或按回车核对坐标。'
    } else c.status.textContent='请选 1 至 '+c.src.count+' 的整数帧号。'
  }
  function open(trigger) {
    if(active||!trigger.isConnected||!state.project) return
    const direct=trigger.dataset.source==='sdf'
    const src=frameSource(state.project,direct?null:Number(trigger.dataset.i))
    if(!src||!([1,2,3].includes(state.step))||(!direct&&state.step!==3)) throw Error(invalid)
    const modal=$('dialog'),nested=modal.open
    const back=nested&&(modal.classList.contains('trajectory-detail')?'测量':modal.classList.contains('neighbor-modal')?'近邻':'')
    if(nested&&(!back||!modal.contains(trigger))) return
    const title='查看原帧 · 另建项目',html=controls(src,back)
    const restore=nested?nestedView(modal,html,title):null
    if(!nested) dialog(title,html,'origin-modal')
    const c=active={trigger,src,restore,modal,step:state.step,root:$('#origin-review'),status:$('#origin-status'),
      field:$('#origin-frame'),detail:$('#origin-detail'),record:$('#origin-position'),values:{}}
    c.field.oninput=()=>edit(c)
    c.field.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing) {e.preventDefault();preview(c)}
    }
    if(c.record) c.record.onchange=()=>{
      if(c.record.value) jump(c,Number(c.record.value))
      else {c.field.value='';edit(c)}
    }
    edit(c)
    c.field.focus()
    if(trigger.dataset.frame) return jump(c,Number(trigger.dataset.frame))
  }
  function jump(c,id) {
    if(!current(c)||c.saving||!integer(id,1,c.src.count)) return
    if((c.op||c.view)&&id===number(c)) return
    c.field.value=String(id)
    return preview(c)
  }
  function failure(c,message) {
    remember(c)
    discard(c,message)
    nav(c)
    c.status.focus()
  }

  async function preview(c) {
    if(!current(c)||c.saving) return
    const q=frameQuery(c.src,number(c))
    if(!q) return edit(c)
    if(c.op&&c.pending===q.frame) return
    const fresh=frameSource(state.project,c.src.index)
    if(!same(q,frameQuery(fresh,q.frame))||fresh.hash!==c.src.hash) return failure(c,invalid)
    remember(c)
    discard(c)
    const op=c.op=new AbortController()
    c.pending=q.frame
    const start=Date.now()
    c.status.textContent='正在本机重验第 '+q.frame+' 帧及来源…'
    c.detail.setAttribute('aria-busy','true')
    nav(c)
    const live=()=>current(c)&&c.op===op&&number(c)===q.frame
    try {
      const reply=await api(endpoint('/frame/preview'),q,false,op.signal)
      if(!live()) return
      const v=await checkFrame(c.src,q,reply)
      if(!live()) return
      if(!v) return failure(c,invalid)
      c.until=start+reply.expires_in*1000
      if(Date.now()>=c.until) return failure(c,expired)
      c.op=null
      nav(c)
      c.status.textContent=''
      c.detail.setAttribute('aria-busy','false')
      c.detail.innerHTML=review(v,hasChanges())
      c.view=v
      c.modal.classList.add('origin-wide')
      if(v.geometry) {
        c.scene=new Scene($('.scene',c.detail))
        c.scene.set(v.geometry,'','','')
        Object.assign(c.scene,c.camera||{labels:reply.origin.atom_count<=14})
        $('select',c.scene.root).value=c.scene.mode
        c.scene.hint()
      }
      for(const k of ['name','direction','charge','multiplicity']) {
        const el=$('#origin-'+k,c.detail)
        if(!el.readOnly&&(k==='name'||k==='direction'||c.values.frame===q.frame)) el.value=c.values[k]||''
      }
      $('#origin-editor',c.root).oninput=e=>validate(c,e.target)
      validate(c)
      c.timer=setTimeout(()=>{if(active===c&&c.view===v&&!c.saving) failure(c,expired)},c.until-Date.now())
      if(!c.root.contains(document.activeElement)) c.field.focus({preventScroll:true})
    } catch(e) {
      if(!live()) return
      failure(c,e.httpStatus===409?'项目或归档已变化、已过期或正忙，请重试或重新打开原项目。':
        e.httpStatus===422?'本帧或所选体系不满足独立建项要求。请检查非周期结构、原子编号、分片和电子态。':
        '未能核对原帧，请检查本机服务后重新预览。')
    }
  }
  function verified(c) {
    if(!current(c)||!c.view||c.saving) return false
    if(number(c)!==c.view.q.frame) {edit(c);return false}
    if(Date.now()>=c.until) {failure(c,expired);return false}
    return true
  }
  function validate(c,target) {
    if(!verified(c)) return
    const fields=fieldValues(c),consent=$('#origin-consent',c.root)
    if(target!==consent||!fields) consent.checked=false
    consent.disabled=!fields
    c.accepted=consent.checked?fields:null
    action('Create',c.root).disabled=!c.accepted
    $('#origin-hints',c.root).hidden=Boolean($('#origin-direction',c.root).value)
    const note=$('#origin-note',c.root)
    note.classList.remove('sdf-alert')
    note.textContent=!fields?required:'仅写入独立项目，不启动计算。'
  }
  function download(c) {
    if(!verified(c)) return
    const {xyz,origin:o}=c.view.data
    const url=URL.createObjectURL(new Blob([xyz],{type:'text/plain;charset=utf-8'}))
    downloadPath(url,'MolWeave-frame-'+o.frame+(o.sdf?'-record-'+o.sdf.position:'')+'.xyz')
    setTimeout(()=>URL.revokeObjectURL(url),30000)
  }
  function create(c) {
    if(!verified(c)) return
    const fields=c.accepted,v=c.view
    if(!fields||!$('#origin-consent',c.root).checked||!same(fields,fieldValues(c))) return validate(c)
    const fresh=frameSource(state.project,c.src.index)
    if(!same(v.q,frameQuery(fresh,number(c)))||fresh.hash!==c.src.hash) return failure(c,invalid)
    c.saving=true
    const body={...v.q,preview_id:v.data.preview_id,xyz_sha256:v.data.origin.xyz_sha256,...fields,confirmed:true}
    return busy('正在核对并另存所选原帧…',async()=>{
      try {
        const child=await api(endpoint('/frame/project'),body)
        if(!current(c)) return
        if(c.view!==v||!same(fields,fieldValues(c))||!validFrameProject(child,v,fields)) return failure(c,uncertain)
        openProject(child)
      } catch(e) {
        if(!current(c)) return
        c.saving=false
        if(e.httpStatus===409||e.httpStatus===403||Date.now()>=c.until)
          return failure(c,'无法确认本次预览，请重新核对原帧。项目若已变化，请重新打开。')
        if(e.httpStatus!==422) return failure(c,uncertain)
        failure(c,'未能建项。请重新预览，核对名称、研究方向、结构与电荷和多重度，再确认。')
      } finally {
        c.saving=false
      }
    })
  }
  return {destroy,back,get trigger(){return active?.trigger},actions:{
    frameOpen:open,frameBack:back,framePreview:()=>preview(active),
    frameStop:()=>{if(active?.op) failure(active,'已取消等待，未创建项目。')},
    framePrev:()=>jump(active,number(active)-1),frameNext:()=>jump(active,number(active)+1),
    frameJump:b=>jump(active,Number(b.dataset.frame)),frameDownload:()=>download(active),
    frameDirection:b=>{
      const c=active
      if(!verified(c)) return
      const field=$('#origin-direction',c.root)
      if(field.value||!directions[b.dataset.i]) return
      field.value=directions[b.dataset.i]
      validate(c)
      field.focus()
    },
    frameCreate:()=>create(active)
  }}
}
