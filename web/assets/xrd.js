// Independent, input-bound powder records; there is no CP2K prerequisite.
import { $, btn, esc, option, warnings } from './ui.js'
import { periodicSystems } from './periodic-neighbors.js'
import { sha } from './precision.js'
import { supportedFrom } from './releases.js'
import { rounded } from './xrd-plot.js'
import { mountPeaks, plotArea } from './xrd-view.js'

const archive='MolWeave-xrd.zip'
const path='/xrd/'
const expired='本次凭证已过期，请重新预览或打开已存记录。'
const invalid='无法核对项目、输入与衍射数据，请重开项目再试。'
const finite=Number.isFinite
const length=(a,n)=>Array.isArray(a)&&a.length===n
const vector=(a,n)=>length(a,n)&&a.every(finite)
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const textList=a=>Array.isArray(a)&&a.every(s=>typeof s==='string'&&s.length<=2048)
const validId=s=>typeof s==='string'&&/^[a-f0-9]{12}$/.test(s)
const sourceKeys=['system_id','wavelength','two_theta_min','two_theta_max']
const modeName=m=>m==='it92'?'结构因子 · IT92':'几何峰位'
const modeLink=(r,v)=>r&&v&&r.run_id===v.run_id&&r.status==='success'&&
  [...sourceKeys,'mode','created_at','reflection_count','peak_count','cancelled_count'].every(k=>r[k]===v[k])
const systems=p=>periodicSystems(p).filter(st=>['primary','bulk','reference'].includes(st.role)&&
  p.systems.find(s=>s.id===st.id)?.role===st.role)
const binding=(p,id)=>({system_id:id,plan_id:p.selected_plan_id??null,updated_at:p.updated_at})

export function xrdEntry(p) {
  const n=p.xrd_runs?.length
  return systems(p).length?btn('xrdOpen','粉末衍射'+(n?' · '+n:''),'profile','outline','aria-haspopup="dialog"'):''
}

export function xrdQuery(p,id,lambda,start,end) {
  if(!systems(p).some(s=>s.id===id)) throw Error('请核对原始三维晶体。')
  const parse=s=>/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(s.trim())?Number(s):NaN
  const wavelength=parse(lambda),two_theta_min=parse(start),two_theta_max=parse(end)
  if(!(wavelength>=.5&&wavelength<=3)) throw Error('请输入 0.5 至 3 Å 的单色波长。')
  if(!(two_theta_min>=0&&two_theta_min<two_theta_max&&two_theta_max<=165))
    throw Error('请填写 0 至 165° 的 2θ 窗口，终点须大于起点。')
  return {...binding(p,id),wavelength,two_theta_min,two_theta_max}
}

// Validate chart/table correspondence and reject stale geometry or a mix
// of geometry and IT92 fields. The service replays the scientific calculation.
export function checkedPattern(v) {
  const weighted=v.mode==='it92'
  if(!['geometry','it92'].includes(v.mode)||v.gemmi_version!==(weighted?'0.7.5':null)||
     !length(v.peaks,v.peak_count)||!length(v.reflections,v.reflection_count)||v.reflection_count>8192||
     v.atom_count*v.reflection_count>500000||weighted&&!v.reflection_count) return false
  const seen=new Set(),n=v.elements.length
  let total=0,offset=0,previous=-1,max=0
  for(const [i,g] of v.peaks.entries()) {
    if(g?.index!==i+1||!Number.isSafeInteger(g.multiplicity)||g.multiplicity<1||
       g.multiplicity>v.reflection_count-offset||i&&g.two_theta-v.peaks[i-1].two_theta<=1e-7) return false
    let cancelled=0,sum=0
    for(let j=0;j<g.multiplicity;j++) {
      const r=v.reflections[offset++]
      if(r?.peak_index!==g.index||!length(r.hkl,3)||!r.hkl.every(k=>Number.isSafeInteger(k)&&Math.abs(k)<=300000)||
         !r.hkl.some(Boolean)||seen.has(r.hkl.join())||!finite(r.two_theta)||!finite(r.d)||r.d<=0||!finite(r.s2)||r.s2<=0||
         r.two_theta<previous||r.two_theta<v.two_theta_min||r.two_theta>v.two_theta_max||
         (!j&&(g.two_theta!==r.two_theta||g.d!==r.d))||r.two_theta-g.two_theta>1e-7||
         !length(r.phase,n)||!r.phase.every(a=>vector(a,2))||typeof r.cancelled!=='boolean') return false
      // Sanity checks on returned values only. Do not infer a phase
      // classification or fit a structure from the displayed decimals.
      if(Math.abs(4*r.d*r.d*r.s2-1)>1e-10||
        Math.abs(2*Math.sin(r.two_theta*Math.PI/360)-v.wavelength/r.d)>1e-10) return false
      if(weighted) {
        if(!vector(r.f0,n)||!vector(r.f,2)||!finite(r.f2)||r.f2<0||
          Math.abs(Math.hypot(...r.f)**2-r.f2)>1e-11*Math.max(r.f2,1)) return false
        sum+=r.f2
      } else if(r.f0!==null||r.f!==null||r.f2!==null) return false
      previous=r.two_theta
      seen.add(r.hkl.join())
      if(r.cancelled) cancelled++
    }
    if(g.cancelled_count!==cancelled||(g.status==='cancelled')!==(cancelled===g.multiplicity)) return false
    if(weighted) {
      if(!finite(g.sum_f2)||g.sum_f2<0||!finite(sum)||Math.abs(sum-g.sum_f2)>1e-11*Math.max(sum,g.sum_f2)) return false
      if(g.status!=='cancelled') max=Math.max(max,g.sum_f2)
    } else if(g.sum_f2!==null||g.relative!==null||!['candidate','cancelled'].includes(g.status)) return false
    total+=cancelled
  }
  if(total!==v.cancelled_count||offset!==v.reflection_count) return false
  if(weighted) for(const g of v.peaks) {
    if(max===0) {if(g.relative!==null) return false}
    else if(!finite(g.relative)||g.relative<0||g.relative>100+1e-12||
      Math.abs(g.relative-(g.status==='cancelled'?0:100*g.sum_f2/max))>1e-11) return false
    if(g.status!=='cancelled'&&g.status!==(g.relative<.01?'weak':'weighted')) return false
  }
  return true
}

export function checkedXrd(p,q,v,run=null) {
  if(v?.schema!=='molweave.xrd.v1'||!supportedFrom('0.59.0').includes(v.producer_version)||
     ![...sourceKeys,'updated_at','plan_id'].every(k=>v[k]===q[k])||
     typeof v.preview_id!=='string'||!/^[\w-]{32}$/.test(v.preview_id)||v.expires_in!==600||
     !sha(v.input_sha256)||!sha(v.source_sha256)||!sha(v.structure_sha256)||
     !textList(v.warnings)||!textList(v.limitations)||typeof v.detail!=='string'||
     typeof v.can_save!=='boolean'||typeof v.available!=='boolean'||v.timeout_seconds!==15) return false
  if(run?(!validId(run.run_id)||!modeLink(run,v)):(v.run_id!==null||v.created_at!==null||v.mode!=='geometry')) return false
  const st=systems(p).find(s=>s.id===v.system_id),base='structures/'+v.system_id+'/'+v.system_id
  const matches=(suffix,hash)=>p.files?.some(f=>f.scope==='structure'&&f.system_id===v.system_id&&
    f.path===base+suffix&&f.sha256===hash)
  if(!st||v.format!==st.format||!matches('-original.'+st.format,v.source_sha256)||!matches('.xyz',v.structure_sha256)||
     !same(st.cell,v.cell)||!finite(v.volume)||v.volume<=0||st.atoms.length!==v.atom_count||
     v.atom_count>256||!length(v.atoms,v.atom_count)) return false
  const counts=new Map()
  for(const [i,a] of st.atoms.entries()) {
    const row=v.atoms[i]
    if(row?.index!==i+1||a.element!==row.element||!same(row.xyz,[a.x,a.y,a.z])||!vector(row.fractional,3)) return false
    counts.set(a.element,(counts.get(a.element)||0)+1)
  }
  return counts.size<=16&&same([...counts.keys()],v.elements)&&same([...counts.values()],v.element_counts)&&checkedPattern(v)
}

function structure(st) {
  const atoms=new Map()
  for(const a of st.atoms) atoms.set(a.element,(atoms.get(a.element)||0)+1)
  return `<details><summary><span>${[...atoms].map(([e,n])=>esc(e)+(n>1?'<sub>'+n+'</sub>':'')).join(' ')}</span> · ${st.atoms.length} 个原子 · 晶胞与坐标</summary>
    <small>晶格行向量（Å）</small>
    <div class="xr-cell">${st.cell.map((row,i)=>`<span>${'abc'[i]}</span><code>${row.join('　')}</code>`).join('')}</div>
    <small>原始顺序 · 笛卡尔坐标（Å）</small>
    <div class="xr-coords" tabindex="0" role="region" aria-label="输入坐标">${st.atoms.map((a,i)=>
      `<div>${esc(a.element)}${i+1}　${[a.x,a.y,a.z].join('　')}</div>`).join('')}</div></details>`
}

function setup(c) {
  const runs=(c.p.xrd_runs||[]).slice().reverse()
  return `<div id="xr-inputs" class="stack">
    <div><h3>从晶胞查峰位</h3><p>只用已保存的输入晶胞，无需 CP2K。限完整展开、全占位的三维晶体，薄板、真空层和无序结构不适用。</p></div>
    <label>输入体系<select id="xr-system">${c.systems.map(st=>option(st.id,st.id+' · '+st.name+' · '+st.format.toUpperCase(),c.st.id)).join('')}</select></label>
    <div id="xr-cell">${structure(c.st)}</div>
    <div class="xr-numbers">
      <label>波长 λ (Å)<input id="xr-wave" inputmode="decimal" maxlength="24" value="1.540598"></label>
      <label>起始 2θ (°)<input id="xr-low" inputmode="decimal" maxlength="24" value="10"></label>
      <label>结束 2θ (°)<input id="xr-high" inputmode="decimal" maxlength="24" value="90"></label>
    </div>
    <div class="row between wrap"><small>单色 0.5–3 Å · 2θ 在 0–165° 内，含端点</small>${btn('xrdReset','恢复示例参数','reset','text')}</div>
    <details><summary>计算范围与上限</summary><p>为完整枚举晶胞中的反射，最多 256 个原子、16 种元素，候选格点包围盒最多 30 万项。窗口内最多 8192 条 h k l，原子数乘反射数最多 50 万。超限时可降低 2θ 上限或增大波长。</p></details>
    <div class="row between wrap"><small>本机只读，可直接下载<br>预览后可保存或计算结构因子</small>
      ${btn('xrdPreview','预览几何峰位','profile','primary')}</div>
    <small id="xr-check" role="status"></small>
    ${runs.length?`<section id="xr-history"><h3>已保存 · ${runs.length} / 8</h3>
      <small>核对输入和记录后打开，不调用外部程序。</small>
      ${runs.map(r=>btn('xrdResult',`<span><strong>${modeName(r.mode)}</strong> · ${esc(r.system_id)} · ${esc(r.wavelength)} Å · ${esc(r.two_theta_min)}–${esc(r.two_theta_max)}°
        <small>${esc(new Date(r.created_at).toLocaleString('zh-CN'))} · ${esc(r.peak_count)} 组 · #${esc(r.run_id)}</small></span>`,
      'history','',`data-run="${esc(r.run_id)}"`)).join('')}</section>`:''}
  </div>`
}

function confirmation(v) {
  const enabled=v.available&&v.reflection_count>0
  return `<section id="xr-confirm" hidden>
    <p>本次结果将独立保存在当前项目，不改变结构和方案。每个项目最多保存 8 次。</p>
    <label class="check"><input type="checkbox" id="xr-accept">我已核对三维晶体、完整占位与计算条件，同意保存本次结果。</label>
    <div class="xr-actions">
      <div><b>只保存几何</b><small>保留峰位、重数和按元素相位和。</small>
        ${btn('xrdSave','保存几何峰位','','outline','disabled')}</div>
      <div><b>计算结构因子</b>
        <small>Gemmi 0.7.5 · 中性原子 IT92。仅限本机管理员配置的解释器，执行时核对版本，限时 ${v.timeout_seconds} 秒。</small>
        <small>${esc(v.detail)}</small>
        ${enabled?'<label class="check"><input type="checkbox" id="xr-engine">另同意本次在本机调用一次 Gemmi。</label>':''}
        ${btn('xrdCompute','计算权重并保存','lab','primary','disabled')}</div>
    </div>
    ${btn('xrdRevoke','取消并撤回勾选','','text')}
  </section>`
}

function result(st,v) {
  const past=Boolean(v.run_id)
  return `<div class="row between wrap xr-head">
    <div><h3 tabindex="-1" id="xr-title">${modeName(v.mode)} · ${past?'已存记录':'只读预览'}</h3>
      <small>${esc(st.name)} · λ ${v.wavelength} Å · 2θ ${v.two_theta_min}–${v.two_theta_max}°</small></div>
    <div class="row wrap">${btn('xrdEdit','条件与历史','back','text')}
      ${past?btn('xrdUse','复用参数','edit','text'):''}
      ${btn('xrdDownload','下载 ZIP','download','outline')}
      ${!past&&v.can_save?btn('xrdConfirm','保存或计算权重','','primary','aria-expanded="false" aria-controls="xr-confirm"'):''}</div>
    </div>
    ${!past?(v.can_save?confirmation(v):`<small>${esc(v.detail)} 可直接下载几何预览。</small>`):''}
    <div class="xr-counts"><strong>${v.peak_count} 个角组</strong><span>${v.reflection_count} 条 h k l</span>
      <span>其中 ${v.cancelled_count} 条相消</span><span>${v.mode==='it92'?'理想权重，不代表实测强度':'未计算权重'}</span></div>
    ${plotArea(v)}
    ${warnings(v.warnings)}
    <details><summary>计算约定与读图限制</summary>
      <p>倒易矢量不含 2π，g = (h k l)·inv(cell)ᵀ，1/d = |g|，2d sin θ = λ。s² = 1/(4d²)。2θ 保留 12 位小数后判断是否在闭区间内。</p>
      ${v.limitations.map(s=>'<p>'+esc(s)+'</p>').join('')}
      <p>邻近角组在实测中可能无法分辨。相消分类保留结构因子计算的微小残差，不能将其解读成实测弱峰。${v.mode==='it92'?'非相消组中相对权重小于 0.01 标为弱项。':''}</p></details>
    ${structure(st)}
    <details><summary>来源与下载内容</summary>
      <p>${esc(st.format.toUpperCase())} · ${st.atoms.length} 个原子 · ${rounded(v.volume)} Å³ · MolWeave ${esc(v.producer_version)}
      ${v.gemmi_version?' · Gemmi '+v.gemmi_version:''}${past?' · #'+v.run_id+' · '+esc(new Date(v.created_at).toLocaleString('zh-CN')):''}</p>
      <small>原文件 SHA-256　${v.source_sha256}<br>结构 SHA-256　${v.structure_sha256}<br>计算输入 SHA-256　${v.input_sha256}</small></details>
    <small>下载前重新核对记录。ZIP 含晶胞、原子坐标、计算条件、CSV、SVG、说明与校验清单，分享前请核对。</small>`
}

export function xrdController({state,api,endpoint,dialog,busy,render,downloadPath}) {
  let active
  const live=c=>c&&active===c&&c.root.isConnected&&state.project===c.p&&state.step===c.step&&
    c.p.updated_at===c.updated&&(c.p.selected_plan_id??null)===c.plan
  const get=(c,s)=>$(s,c.root)
  const action=(c,s)=>get(c,'[data-act=xrd'+s+']')
  const fields=c=>['#xr-system','#xr-wave','#xr-low','#xr-high'].map(s=>get(c,s).value)
  function drop(c) {
    clearTimeout(c.timer)
    c.op?.abort()
    c.chart?.destroy()
    c.chart=c.view=c.op=null
  }
  function destroy() {
    if(active) drop(active)
    active=null
  }
  function message(c,msg='',error=false) {
    c.status.textContent=msg
    c.status.classList.toggle('xr-error',error)
  }
  function waiting(c,op) {
    c.op=op
    c.work.inert=Boolean(op)
    c.work.setAttribute('aria-busy',String(Boolean(op)))
    c.stop.hidden=!op
    if(op) {
      c.root.closest('dialog').scrollTop=0
      c.stop.focus({preventScroll:true})
    }
  }
  function sync(c) {
    const read=get(c,'#xr-check')
    try {
      xrdQuery(c.p,...fields(c))
      read.textContent=''
      action(c,'Preview').disabled=false
    } catch(e) {
      read.textContent=e.message
      action(c,'Preview').disabled=true
    }
  }
  function edit(c,msg='',error=false) {
    drop(c)
    waiting(c,null)
    message(c,msg,error)
    get(c,'#xr-inputs').hidden=false
    get(c,'#xr-cell').innerHTML=structure(c.st)
    get(c,'#xr-view').replaceChildren()
    sync(c)
    c.root.closest('dialog').classList.remove('xr-results')
    c.root.closest('dialog').scrollTop=0
    ;(msg?c.status:get(c,'#xr-wave')).focus({preventScroll:true})
  }
  function consent(c,open) {
    const panel=get(c,'#xr-confirm'),engine=get(c,'#xr-engine'),ack=get(c,'#xr-accept')
    if(!panel) return
    if(open!==undefined) {
      message(c)
      panel.hidden=!open
      action(c,'Confirm').setAttribute('aria-expanded',String(open))
      ack.checked=false
      if(engine) engine.checked=false
      if(open) ack.focus()
      else action(c,'Confirm').focus()
    }
    if(!ack.checked&&engine) engine.checked=false
    if(engine) engine.disabled=!ack.checked
    const ready=ack.checked&&!panel.hidden
    action(c,'Save').disabled=!ready||Boolean(engine?.checked)
    action(c,'Compute').disabled=!ready||!engine?.checked
  }
  function open(trigger) {
    if(active||!trigger?.isConnected||$('dialog').open||![1,2,3].includes(state.step)) return
    const p=state.project,items=systems(p)
    if(!items.length) return
    const c={p,trigger,systems:items,st:items[0],step:state.step,updated:p.updated_at,plan:p.selected_plan_id??null}
    dialog('粉末衍射',`<div id="xr-root">
      <div class="row between wrap xr-progress"><span id="xr-status" role="status" tabindex="-1"></span>
        ${btn('xrdStop','取消等待','','text','hidden')}</div>
      <div id="xr-work">${setup(c)}<div id="xr-view"></div></div>
    </div>`,'xr-modal')
    active=c
    c.root=$('#xr-root')
    c.work=get(c,'#xr-work')
    c.status=get(c,'#xr-status')
    c.stop=action(c,'Stop')
    const form=get(c,'#xr-inputs')
    form.oninput=e=>{
      if(!live(c)||c.saving) return
      if(e.target.id==='xr-system') {
        const st=c.systems.find(s=>s.id===e.target.value)
        if(!st) return edit(c,invalid,true)
        c.st=st
        get(c,'#xr-cell').innerHTML=structure(c.st)
      }
      if(c.view||c.op) return edit(c,expired,true)
      message(c)
      sync(c)
    }
    form.onkeydown=e=>{
      if(e.target.matches('input')&&e.key==='Enter'&&!e.isComposing) {
        e.preventDefault()
        action(c,'Preview').click()
      }
    }
    c.work.onchange=e=>{
      if(live(c)&&c.view&&!c.op&&!c.saving&&['xr-accept','xr-engine'].includes(e.target.id)) consent(c)
    }
    sync(c)
    get(c,'#xr-wave').focus({preventScroll:true})
    return c
  }
  function show(c,v,q,started,selected) {
    c.until=started+v.expires_in*1000
    if(c.until<=Date.now()) return edit(c,expired,true)
    c.timer=setTimeout(()=>{if(live(c)&&c.view===v&&!c.saving) edit(c,expired,true)},c.until-Date.now())
    c.view=v
    c.q=q
    c.snapshot=fields(c)
    get(c,'#xr-inputs').hidden=true
    const st=c.systems.find(s=>s.id===v.system_id)
    const root=get(c,'#xr-view')
    c.root.closest('dialog').classList.add('xr-results')
    root.innerHTML=result(st,v)
    c.chart=mountPeaks(root,v,selected)
    c.root.closest('dialog').scrollTop=0
    get(c,'#xr-title').focus({preventScroll:true})
  }
  function failure(c,e,saving=false) {
    const msg=e.message===invalid||[409,422,403,429].includes(e.httpStatus)?e.message:
      saving?'保存状态未能核实。请重开项目查看历史，避免重复提交。':'未完成核对，请检查本机服务和文件。'
    edit(c,msg+(e.httpStatus===409?' 请重开项目或重新预览。':''),true)
  }
  async function read(c,type,run) {
    const started=Date.now(),op=new AbortController(),initial=fields(c)
    const zip=type==='download'
    const q=zip?c.q:run?{...binding(c.p,run.system_id),...Object.fromEntries(sourceKeys.map(k=>[k,run[k]]))}:
      xrdQuery(c.p,...initial)
    const body=zip?{...q,mode:c.view.mode,run_id:c.view.run_id,preview_id:c.view.preview_id}:
      run?{...binding(c.p,run.system_id),run_id:run.run_id}:q
    const current=()=>live(c)&&c.op===op&&!op.signal.aborted
    message(c,zip?'正在重核原件并生成 ZIP…':run?'正在核对历史记录与输入…':'正在枚举 h k l、核对按元素相位和…')
    waiting(c,op)
    try {
      const data=await api(endpoint(path+type),body,zip?{attachment:archive}:false,op.signal)
      if(!current()) return
      if(!same(initial,fields(c))) return edit(c,expired,true)
      if(zip) {
        const bytes=new Uint8Array(await data.slice(0,4).arrayBuffer())
        if(!current()) return
        if(!same(initial,fields(c))||Date.now()>=c.until) return edit(c,expired,true)
        if(bytes.join()!=='80,75,3,4') throw Error(invalid)
        const url=URL.createObjectURL(data)
        downloadPath(url,archive)
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        waiting(c,null)
        message(c,'已重核本次条件并请求下载。')
        action(c,'Download').focus()
      } else {
        if(!checkedXrd(c.p,q,data,run)) throw Error(invalid)
        message(c)
        waiting(c,null)
        show(c,data,q,started)
      }
    } catch(e) {
      if(live(c)&&(current()||!c.op&&!op.signal.aborted)) failure(c,e)
    }
  }
  async function save(c,mode) {
    const v=c.view
    if(v.run_id||!v.can_save||get(c,'#xr-confirm')?.hidden!==false||!get(c,'#xr-accept')?.checked||
      Boolean(get(c,'#xr-engine')?.checked)!==(mode==='it92')||mode==='it92'&&(!v.available||!v.reflection_count)) return
    const query={...c.q,preview_id:v.preview_id,mode,consent:true}
    const started=Date.now(),selected=c.chart?.selected
    let next
    c.saving=true
    clearTimeout(c.timer)
    await busy(mode==='it92'?'正在调用本机 Gemmi 并核对结果…':'正在核对并保存几何峰位…',async()=>{
      try {
        const {project:p,view}=await api(endpoint(path+'save'),query)
        if(!live(c)) return
        const run=p?.xrd_runs?.find(r=>r.run_id===view?.run_id)
        const q={...c.q,updated_at:p?.updated_at}
        if(!run||p.id!==c.p.id||!p.updated_at||(p.selected_plan_id??null)!==c.plan||run.mode!==mode||
           c.p.xrd_runs?.some(r=>r.run_id===run.run_id)||!checkedXrd(p,q,view,run)||
           v.source_sha256!==view.source_sha256||v.structure_sha256!==view.structure_sha256||
           v.reflection_count!==view.reflection_count||v.peak_count!==view.peak_count||
           !same(c.snapshot,fields(c))) throw Error(invalid)
        // Only an independent history entry was added: preserve the current
        // plan tab, pending literature edits and the active results page.
        state.project=p
        render(true)
        next=open($('[data-act=xrdOpen]'))
        if(next) show(next,view,q,started,selected)
      } catch(e) {
        if(live(c)) failure(c,e,true)
        else if(live(next)) failure(next,e,true)
      } finally {c.saving=false}
    })
  }
  function act(b) {
    const name=b.dataset.act,c=active
    if(name==='xrdOpen') return open(b)
    if(!live(c)||!b.isConnected||!c.root.contains(b)||c.saving||b.disabled) return
    if(c.op) {
      if(b===c.stop) edit(c,'已取消等待，未写入项目。')
      return
    }
    if(!c.view) {
      if(name==='xrdReset') {
        get(c,'#xr-wave').value='1.540598'
        get(c,'#xr-low').value='10'
        get(c,'#xr-high').value='90'
        return edit(c)
      }
      if(name==='xrdPreview') {
        sync(c)
        if(!b.disabled) return read(c,'preview')
      }
      if(name==='xrdResult') {
        const r=c.p.xrd_runs?.find(r=>r.run_id===b.dataset.run)
        if(!r||!validId(r.run_id)||r.status!=='success'||!c.systems.some(st=>st.id===r.system_id)) return edit(c,invalid,true)
        return read(c,'result',r)
      }
      return
    }
    if(!same(c.snapshot,fields(c))||Date.now()>=c.until) return edit(c,expired,true)
    if(name==='xrdEdit') return edit(c)
    if(name==='xrdUse'&&c.view.run_id) {
      c.st=c.systems.find(s=>s.id===c.view.system_id)
      get(c,'#xr-system').value=c.st.id
      get(c,'#xr-wave').value=c.view.wavelength
      get(c,'#xr-low').value=c.view.two_theta_min
      get(c,'#xr-high').value=c.view.two_theta_max
      return edit(c,'已填入这组参数。请核对后重新预览。')
    }
    if(name==='xrdDownload') return read(c,'download')
    if(name==='xrdConfirm'||name==='xrdRevoke') return consent(c,name==='xrdConfirm'&&get(c,'#xr-confirm').hidden)
    if(name==='xrdSave'||name==='xrdCompute') return save(c,name==='xrdSave'?'geometry':'it92')
    c.chart?.act(b)
  }
  return {act,destroy,get trigger(){return active?.trigger},get running(){return Boolean(active?.saving)}}
}
