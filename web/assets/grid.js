// CP2K grid checks stay separate from the main calculation and its figures.
import { $, btn, esc, icon, warnings } from './ui.js'
import { sha, digest } from './precision.js'
import { gridImporter, originHTML, sameGridOrigin, validOrigin } from './grid-import.js'

const route='/cp2k/grid/'
const points=[['a',500,60],['b',650,60],['c',500,80],['d',650,80]]
const pairs=[['a','b','CUTOFF'],['c','d','CUTOFF'],['a','c','REL_CUTOFF'],['b','d','REL_CUTOFF']]
const status={success:'完成',failed:'未完成',cancelled:'已取消',skipped:'跳过'}
const currentPlan=p=>p?.plans?.find(plan=>plan.id===p.selected_plan_id)
const key=value=>typeof value==='string'&&/^[a-zA-Z0-9_-]{1,128}$/.test(value)
const positive=n=>Number.isInteger(n)&&n>0
const triple=v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite)
const time=iso=>Number.isFinite(Date.parse(iso))?new Date(iso).toLocaleString('zh-CN',{hour12:false}):'时间待核对'
const name=id=>id.toUpperCase()
const direction=r=>name(r.from)+' → '+name(r.to)
const label=(value,sign=false,digits=8)=>{
  const n=Number(value.toPrecision(digits))
  if(!Number.isFinite(n)) return (sign&&value>0?'+':'')+value.toExponential(digits-1)
  return (sign&&value>0?'+':'')+(n!==0&&(Math.abs(n)<1e-4||Math.abs(n)>=1e8)?n.toExponential():String(n))
}
const display=(n,sign=false)=>`<span class="cg-wide">${label(n,sign)}</span><span class="cg-narrow">${label(n,sign,5)}</span>`
const signed=value=>value>0?'+'+value:String(value)

export function gridPlan(p) {
  const plan=currentPlan(p)
  return Boolean(plan?.ready&&['cp2k-pbe','cp2k-pbe-d3'].includes(plan.id)&&plan.engines?.includes('cp2k'))
}
export function gridRuns(p) {
  return gridPlan(p)&&Array.isArray(p.grid_runs)?p.grid_runs.filter(r=>r?.plan_id===p.selected_plan_id&&key(r.id)):[]
}
function validGrid(p,v) {
  const plan=currentPlan(p),structure=p.structures?.[0]
  return Boolean(gridPlan(p)&&v?.plan_id===plan.id&&v.method===plan.method&&v.basis===plan.basis&&
    p.systems?.length===1&&p.systems[0].id==='s1'&&p.structures?.length===1&&structure?.periodic===true&&
    ['cif','poscar'].includes(p.systems[0].format)&&['bulk','primary'].includes(p.systems[0].role)&&
    p.systems[0].charge===0&&p.systems[0].multiplicity===1&&
    positive(v.atom_count)&&v.atom_count<=32&&v.atom_count===structure.atoms?.length&&
    Number.isFinite(v.volume_a3)&&v.volume_a3>0&&v.volume_a3<=1000&&
    triple(v.k_mesh)&&v.k_mesh.every(positive)&&v.k_mesh.reduce((a,b)=>a*b,1)<=512&&sha(v.source_sha256)&&
    Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string')&&
    Array.isArray(v.points)&&v.points.length===4&&points.every(([id,c,r],i)=>{
      const point=v.points[i]
      return point?.id===id&&point.cutoff_ry===c&&point.rel_cutoff_ry===r
    }))
}
function validSetup(p,v) {
  return validGrid(p,v)&&key(v.preview_id)&&v.system_name===p.systems[0].name&&
    (v.system_id===undefined||v.system_id==='s1')&&
    (v.d3===undefined||v.d3===(v.plan_id==='cp2k-pbe-d3'))&&
    (v.charge===undefined||v.charge===0)&&(v.multiplicity===undefined||v.multiplicity===1)&&
    (v.elements===undefined||Array.isArray(v.elements)&&v.elements.length===v.atom_count&&
      v.elements.every((el,i)=>el===p.structures[0].atoms[i].element))&&
    Array.isArray(v.cell)&&v.cell.length===3&&v.cell.every((row,i)=>triple(row)&&
      row.every((n,j)=>p.structures[0].cell?.[i]?.[j]===n))
}
export function validGridPreview(p,v) {
  return validSetup(p,v)&&v.origin===undefined&&v.system_id==='s1'&&
    v.timeout===1200&&v.point_timeout===300&&typeof v.ready==='boolean'&&typeof v.detail==='string'
}
function validPoint(t) {
  if(t.status!=='success')
    return ['failed','cancelled','skipped'].includes(t.status)&&t.energy_eh===null&&
      t.energy_eh_printed==null&&t.scf_steps==null
  const raw=t.energy_eh_printed
  return Number.isFinite(t.energy_eh)&&(raw===undefined||
    (typeof raw==='string'&&/^-?\d+(?:\.\d+)?(?:E[+-]?\d+)?$/.test(raw)&&Number(raw)===t.energy_eh))&&
    (t.scf_steps===undefined||positive(t.scf_steps)&&t.scf_steps<=120)
}
export function validGridResult(p,v,id) {
  const records=gridRuns(p).filter(r=>r.id===id)
  if(!validGrid(p,v)||records.length!==1||v.run_id!==id||!key(v.snapshot_id)||
     records[0].created_at!==v.created_at||records[0].status!==v.status||
     !sameGridOrigin(records[0].origin,v.origin)||v.origin?.run_id===id) return false
  return validSummary(p,v)
}
export function validImportPreview(p,v,archive) {
  return validSetup(p,v)&&/^[A-Za-z0-9_-]{32}$/.test(v.preview_id)&&
    (v.max_scf===undefined||v.max_scf===120)&&(v.eps_scf===undefined||v.eps_scf===1e-7)&&
    typeof v.d3==='boolean'&&Array.isArray(v.elements)&&validOrigin(v.origin)&&v.origin.archive_sha256===archive&&
    v.run_id===undefined&&v.snapshot_id===undefined&&v.created_at===undefined&&
    !gridRuns(p).some(r=>r.id===v.origin.run_id||r.origin?.run_id===v.origin.run_id||r.origin?.archive_sha256===archive)&&
    validSummary(p,v)
}
function validSummary(p,v) {
  if(!['success','failed','cancelled'].includes(v.status)||!Array.isArray(v.comparisons)||!v.points.every(validPoint)) return false
  if(v.origin&&(v.status!=='success'||v.points.some(t=>!t.energy_eh_printed||!t.scf_steps))) return false
  if(v.status!=='success') {
    const end=v.points.findIndex(t=>t.status!=='success')
    return v.comparisons.length===0&&v.points[end]?.status===v.status&&v.points.slice(end+1).every(t=>t.status==='skipped')
  }
  return v.points.every(t=>t.status==='success')&&v.comparisons.length===4&&
    pairs.every(([from,to,parameter],i)=>{
      const row=v.comparisons[i]
      return row?.from===from&&row.to===to&&row.parameter===parameter&&
        Number.isFinite(row.delta_mev_per_atom)&&Number.isFinite(row.max_force_delta_ev_a)&&row.max_force_delta_ev_a>=0&&
        positive(row.atom)&&row.atom<=v.atom_count&&row.element===p.structures[0].atoms[row.atom-1]?.element
    })
}

function runRow(r) {
  const hint=({success:'待复核',failed:'未完成',cancelled:'已取消'})[r.status]||'待核'
  const native=r.origin===undefined
  return `<div class="row wrap between cg-run">
    <div><strong>${native?'本机运行':'外部导入'} · ${esc(hint)}</strong>
      ${validOrigin(r.origin)?`<small>原包 ${esc(r.origin.archive_version)} · SHA-256 ${esc(r.origin.archive_sha256.slice(0,12))}…</small>`:''}
      <small>${esc(time(r.created_at))} · ${native?'批次':'本地记录'} ${esc(r.id)}</small></div>
    ${btn('gridResult','复核批次','eye','text',`data-grid-id="${esc(r.id)}" aria-haspopup="dialog"`)}</div>`
}
export function gridEntry(p) {
  if(!gridPlan(p)) return ''
  const runs=gridRuns(p)
  return `<section class="cg-entry" aria-label="CP2K 网格敏感性" tabindex="-1">
    <div class="row wrap between"><h3>CP2K 网格敏感性</h3>
      <div class="row wrap cg-actions">${btn('gridPreview','预览四点','layers','outline','aria-haspopup="dialog"')}
        ${btn('gridImport','核验结果 ZIP','upload','outline','aria-haspopup="dialog"')}</div></div>
    <p>用同一晶胞做四次能量与力单点，分别检查两个网格截断参数。未配置 CP2K 也能下载输入或核验其他机器的四点结果。</p>
    <small>仅限非磁性、非金属的三维体相小晶胞，最多 32 个原子。实验批次单独保存。</small>
    ${runs.length?`<div class="cg-history"><b>本方案批次记录（${runs.length}）</b>${runRow(runs[0])}
      ${runs.length>1?`<details><summary>较早批次（${runs.length-1}）</summary>${runs.slice(1).map(runRow).join('')}</details>`:''}</div>`:''}
  </section>`
}
const constraints='仅比较这四组网格，不能据此认定普遍收敛、材料稳定性或机理。轨道基组完备性、k 点和 SCF 收敛要分别检验。'
function positions(v,structure) {
  const atoms=structure?.atoms
  if(!atoms||atoms.length!==v.atom_count||!atoms.every(a=>triple([a.x,a.y,a.z]))) return ''
  return `<table class="cg-atoms"><caption>当前项目 · 笛卡尔坐标 / Å</caption>
    <thead><tr><th scope="col">原子</th>${['x','y','z'].map(k=>`<th scope="col">${k}</th>`).join('')}</tr></thead>
    <tbody>${atoms.map((a,i)=>`<tr><th scope="row">${esc(a.element)}${i+1}</th>
      ${[a.x,a.y,a.z].map(n=>`<td>${n}</td>`).join('')}</tr>`).join('')}</tbody></table>`
}
function setup(v,structure) {
  const cell=structure?.cell||v.cell
  return `<div class="cg-setup">
    <strong>${esc(v.method)} · ${esc(v.basis)}</strong>
    <span>${v.atom_count} 个原子　${label(v.volume_a3)} Å³　k 点 ${v.k_mesh.join(' × ')}</span>
    <details><summary>${structure?'晶胞、坐标、固定条件与来源':'固定条件与来源'}</summary>
      <p>中性单重态，假设非金属、非磁性、整数占据。保持晶胞、几何、原子顺序、泛函及色散设置、轨道基组、赝势、k 点和 SCF 设置不变。只做 ENERGY_FORCE，不松弛原子。</p>
      ${Array.isArray(cell)&&cell.length===3&&cell.every(triple)?`<b>晶格矢量 / Å</b>${cell.map((line,i)=>`<div>${'abc'[i]}　${line.join('　')}</div>`).join('')}`:''}
      ${positions(v,structure)}
      ${positive(v.max_scf)&&Number.isFinite(v.eps_scf)?`<div>MAX_SCF　${v.max_scf}　 EPS_SCF　${v.eps_scf}</div>`:''}
      <small>当前结构文本 SHA-256　${esc(v.source_sha256)}</small>
    </details>
  </div>`
}
function matrix(v,output) {
  const tile=point=>{
    const energy=point.status==='success'
    return `<td><b>${name(point.id)}</b>${output?energy?`<span title="${point.energy_eh} Eh">${label(point.energy_eh)}</span>`:
      `<span class="muted">${status[point.status]}</span>`:`<span>${point.cutoff_ry} / ${point.rel_cutoff_ry}</span>`}</td>`
  }
  return `<table class="cg-matrix">
    <caption>${output?'四点总能量 / Eh':'四点输入 · CUTOFF / REL_CUTOFF，单位 Ry'}</caption>
    <thead><tr><th rowspan="2" scope="col">REL_<wbr>CUTOFF ↓</th><th colspan="2" scope="colgroup">CUTOFF →</th></tr>
      <tr><th scope="col">500 Ry</th><th scope="col">650 Ry</th></tr></thead>
    <tbody>${[0,2].map(i=>`<tr><th scope="row">${v.points[i].rel_cutoff_ry} Ry</th>${tile(v.points[i])}${tile(v.points[i+1])}</tr>`).join('')}</tbody>
  </table>`
}
const meaning=`<div class="cg-meaning">
    <p><strong>横向 A → B、C → D</strong> 只提高 CUTOFF，检查更细的实空间网格对结果的影响。</p>
    <p><strong>纵向 A → C、B → D</strong> 只提高 REL_CUTOFF，检查高斯函数乘积分配到不同网格时的影响。</p>
  </div>`
export function gridPreviewHTML(v) {
  return `<div class="stack cg-preview">
    <div><div class="row between wrap"><h3>${esc(v.system_name)} · 固定晶胞与几何</h3>
      <span class="badge ${v.ready?'':'neutral'}">${v.ready?'可授权本机运行':'仅下载输入'}</span></div>${setup(v)}</div>
    <div>${matrix(v,false)}${meaning}</div>
    <small>仅限非金属、非磁性、整数占据的单个体相晶胞。最多 32 个原子、1,000 Å³，k 网格积不超过 512。${constraints}</small>
    <div class="row wrap between cg-input">
      <div><b>仅下载输入</b><small>ZIP 包含四份输入、结构与说明，不启动软件。预览有效期 10 分钟。</small></div>
      ${btn('gridInputs','下载输入 ZIP','download','outline')}
    </div>
    <div class="cg-consent">
      <h3>本机 CP2K · 串行运行 4 次</h3>
      <p>单点最长 ${v.point_timeout} 秒，整批最长 ${v.timeout/60} 分钟。更细的网格可能占用更多内存。失败或取消后停止后续点。</p>
      <small>${esc(v.detail)}</small>
      ${v.warnings.length?`<details><summary>运行边界与提醒（${v.warnings.length}）</summary>${warnings(v.warnings)}</details>`:''}
      ${v.ready?`<label class="check"><input type="checkbox" autocomplete="off" id="grid-consent">同意本次用已配置的 CP2K 处理上述晶胞与结构，保留本批输入、输出和运行记录。</label>
      <div class="row end">${btn('gridRun','运行本批四点','play','primary','disabled')}</div>`:
        '<p class="cg-unavailable">本批暂不可运行。请核对本机 CP2K 程序和数据目录，配置后重新预览。</p>'}
    </div>
  </div>`
}

function marker(value,max,symmetric) {
  const zero=symmetric?50:0,x=zero+(max?value/max:0)*(100-zero)
  return `<svg class="cg-scale" viewBox="-2 0 104 9" preserveAspectRatio="none" aria-hidden="true">
    <path d="M0 4.5H100" class="cg-axis"/><path d="M${zero} 0V9" class="cg-zero"/>
    <line x1="${zero}" x2="${x}" y1="4.5" y2="4.5"/><rect x="${x-1}" y="1.5" width="2" height="6" rx=".6"/>
  </svg>`
}
function comparisons(v) {
  const rows=v.comparisons
  const energyMax=Math.max(...rows.map(r=>Math.abs(r.delta_mev_per_atom)))
  const forceMax=Math.max(...rows.map(r=>r.max_force_delta_ev_a))
  const edge=r=>{
    const horizontal=r.parameter==='CUTOFF'
    const src=v.points.find(t=>t.id===r.from)
    const e=r.delta_mev_per_atom,f=r.max_force_delta_ev_a
    return `<tr>
      <th scope="row">${direction(r)}<small>${horizontal?'REL 固定 '+src.rel_cutoff_ry:'CUTOFF 固定 '+src.cutoff_ry} Ry</small></th>
      <td title="${signed(e)} meV/原子">${display(e,true)}${marker(e,energyMax,true)}</td>
      <td title="${f} eV/Å">${display(f)} <small>${esc(r.element)}${r.atom}</small>${marker(f,forceMax,false)}</td>
    </tr>`
  }
  return `<div>
    <table class="cg-deltas"><caption>每次只改变一项</caption>
      <thead><tr><th scope="col">对照方向</th><th scope="col">ΔE<small>meV / 原子</small></th>
      <th scope="col">最大力差<small>eV/Å，原子号</small></th></tr></thead>
      <tbody><tr class="cg-group"><th colspan="3" scope="rowgroup">CUTOFF　500 → 650 Ry</th></tr>
        ${edge(rows[0])}${edge(rows[1])}</tbody>
      <tbody><tr class="cg-group"><th colspan="3" scope="rowgroup">REL_CUTOFF　60 → 80 Ry</th></tr>
        ${edge(rows[2])}${edge(rows[3])}</tbody>
    </table>
    <small>两列各用同一批次的刻度。ΔE 中线为 0${energyMax?'，左右端为 ±'+label(energyMax):'，各项均为 0'}。力差从 0 ${forceMax?'到 '+label(forceMax):'起，各项均为 0'}。</small>
    <div class="cg-read"><p><strong>沿箭头用终点减起点。</strong>ΔE 按晶胞内原子数平均，正值表示总能量上升。逐原子相减三维力向量，取二范数最大者，编号从 1 起，并列取最小编号。</p>
      <p>分别看同一参数的两行，再与研究所需的能量和力容差比较。不可跨批次、跨晶体或跨方法相减。</p>
    </div>
  </div>`
}
function precision(v) {
  return `<details class="cg-raw"><summary>逐点信息与原始数值</summary>
    ${v.points.map(t=>`<p><strong>${name(t.id)} · ${status[t.status]}</strong>　${t.energy_eh!==null?esc(t.energy_eh_printed??t.energy_eh)+' Eh'+(t.scf_steps?' · SCF '+esc(t.scf_steps)+' 步':''):''}
      <small>${esc(t.message)}</small></p>`).join('')}
    ${v.comparisons.length?'<p>按日志数值计算，ΔE = (E 后 − E 前) × 27211.386245981 ÷ 原子数，单位 meV/原子。力差从 Eh/bohr 换算到 eV/Å。逐原子的三个分量及范数见 ZIP 中的 force-deltas.csv。</p>':''}
    ${v.comparisons.map(r=>`<p><strong>${direction(r)}</strong>　ΔE ${signed(r.delta_mev_per_atom)} meV/原子
      <br>最大力差 ${r.max_force_delta_ev_a} eV/Å（${esc(r.element)}${r.atom}）</p>`).join('')}
  </details>`
}
export function importReviewHTML(v,structure) {
  return `<div class="cg-verified" tabindex="-1"><h3>四点核验通过 · 尚未保存</h3>
    ${originHTML(v)}</div>
    <div><b>${esc(v.system_name)} · D3 ${v.d3?'开启':'关闭'}</b>
      <small>原子顺序　${esc(v.elements.join(' · '))}</small>${setup(v,structure)}</div>
    <div>${matrix(v,true)}${precision(v)}
      <details class="cg-raw"><summary>查看能量与力差</summary>${comparisons(v)}</details></div>
    ${warnings(v.warnings)}`
}
export function gridResultHTML(v,structure) {
  const ok=v.status==='success',external=Boolean(v.origin)
  return `<div class="cg-result stack">
    <div><h3>${ok?'四点复核通过':v.status==='cancelled'?'批次已取消':'批次未完成'} · ${esc(time(v.created_at))}</h3>
      <small>${external?'本地记录':'本机运行 · 批次'} ${esc(v.run_id)} · 与主单点分开记录</small>
      ${external?originHTML(v):''}${setup(v,external?structure:null)}</div>
    ${ok?comparisons(v):warnings([v.message,'本批没有通过完整四点核验，不提供差值。请检查逐点信息与诊断文件。'])}
    ${warnings(v.warnings)}
    <div>${matrix(v,true)}${precision(v)}</div>
    <div class="cg-input row wrap between"><div><b>${external?'派生复核包 · 不可再次导入':ok?'下载本批实验记录':'下载本批诊断记录'}</b>
      <small>${external?'换机时请保留原机导出的结果包。':''}ZIP 含结构、输入、已有输出与运行记录${ok?'、对照表、逐原子力差和 SVG 图':''}。日志可能包含路径与环境信息，分享前请检查。</small>
      </div>${btn('gridDownload',external?'下载复核 ZIP':ok?'下载结果 ZIP':'下载诊断 ZIP','download','outline')}</div>
  </div>`
}

function validJob(p,job,id) {
  return job?.project_id===p.id&&key(job.id)&&(!id||job.id===id)&&['queued','running','success','failed'].includes(job.status)
}
const problem='无法核对当前方案、晶胞或四点数据，请重新打开项目检查。'
export function gridController({state,api,endpoint,busy,dialog,load,toast,downloadPath}) {
  let active,revision=0
  function destroy() {clearTimeout(active?.timer);active=null;revision++}
  const here=c=>c&&c.version===revision&&state.project===c.p&&c.plan_id===c.p.selected_plan_id&&state.step===2
  const current=c=>here(c)&&active===c&&c.root?.isConnected
  const context=()=>({p:state.project,plan_id:state.project.selected_plan_id,version:revision})
  function show(title,html,data={}) {
    const trigger=active?.trigger||data.trigger
    dialog(title,html,'cg-modal')
    active={...context(),...data,trigger,root:$('.cg-modal .modal-body')}
    return active
  }
  function previewConsent(c) {
    const consent=$('#grid-consent')
    if(!consent) return
    const button=$('[data-act=gridRun]')
    consent.checked=false
    button.disabled=true
    consent.onchange=()=>{button.disabled=!current(c)||!consent.checked}
  }
  function read(button) {
    const c=context(),result=button.dataset.act==='gridResult',run_id=button.dataset.gridId
    if(!here(c)||!gridPlan(c.p)||result&&!gridRuns(c.p).some(r=>r.id===run_id)) return
    const body={plan_id:c.plan_id,...(result?{run_id}:{})}
    return busy(result?'正在本机复核四点原件与记录…':'正在核对周期输入与网格设置…',async()=>{
      const v=await api(endpoint(route+(result?'result':'preview')),body)
      if(!here(c)) return
      const source=await digest(c.p.systems[0].text)
      if(!here(c)) return
      if(source!==v.source_sha256) throw Error(problem)
      if(result) {
        if(!validGridResult(c.p,v,run_id)) throw Error(problem)
        show('CP2K 网格敏感性 · 批次记录',gridResultHTML(v,c.p.structures[0]),{v,result,trigger:button})
      } else {
        if(!validGridPreview(c.p,v)) throw Error(problem)
        const next=show('CP2K 网格敏感性 · 四点预览',gridPreviewHTML(v),{v,result,trigger:button})
        previewConsent(next)
      }
    })
  }
  function download(button) {
    const c=active,result=button.dataset.act==='gridDownload'
    if(!current(c)||result!==c.result) return
    const {v,plan_id}=c
    if(!result) previewConsent(c)
    const body=result?{plan_id,run_id:v.run_id,snapshot_id:v.snapshot_id}:{plan_id,preview_id:v.preview_id}
    return busy('正在核对并生成独立 ZIP…',async()=>{
      try {
        const data=await api(endpoint(route+(result?'download':'inputs')),body,true)
        const head=new Uint8Array(await data.slice(0,4).arrayBuffer())
        if(!current(c)) return
        if(head.join(',')!=='80,75,3,4') throw Error('未收到有效的 ZIP 文件。')
        const url=URL.createObjectURL(data)
        downloadPath(url,v.origin?'MolWeave-grid-review.zip':result?'MolWeave-grid-results.zip':'MolWeave-grid-inputs.zip')
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        toast(result?'本批记录已生成，分享前请检查日志。':'四份输入已生成，未启动 CP2K。')
      } catch(error) {
        if(!current(c)) return
        show('本次未下载',`<div class="stack">${warnings([error.message])}
          <p>原预览与授权已失效。请重新核对当前${result?'批次原件':'输入'}。</p>
          <div class="row end">${result?btn('gridResult','重新复核','reset','outline',`data-grid-id="${esc(v.run_id)}"`):btn('gridPreview','重新预览','reset','outline')}</div></div>`)
      }
    }).finally(()=>{if(current(c)) button.focus({preventScroll:true})})
  }
  // The ordinary job lock remains held. Only this job's cancel control is live.
  async function cancel(c,button) {
    if(!current(c)||!c.jobId||button.disabled||c.cancelled) return
    button.disabled=true
    const note=$('#grid-cancel-note')
    note.textContent='正在请求取消…'
    try {
      const reply=await api(endpoint(route+'cancel'),{plan_id:c.plan_id,job_id:c.jobId})
      if(!current(c)) return
      if(!validJob(c.p,reply,c.jobId)) throw Error('未能核对取消回执。')
      c.cancelled=true
      note.textContent='已请求取消，等待任务结束并核对实际状态。'
    } catch(error) {
      if(!current(c)) return
      note.textContent=error.message+' 继续核对任务状态。'
      button.disabled=false
    }
  }
  function run(button) {
    const prior=active,resume=button.dataset.act==='gridResume'
    if(!current(prior)) return
    if(resume) {
      if(!prior.jobId||prior.running) return
    } else {
      if(prior.result!==false||!prior.v.ready||!$('#grid-consent')?.checked) return
      previewConsent(prior)
    }
    return busy('正在核对本机任务…',async()=>{
      const c=show('CP2K 网格敏感性 · 本机任务',`<div class="stack">
        <h3 class="row">${icon('spinner')} 串行四点 · ${esc(currentPlan(prior.p).method)}</h3>
        <p tabindex="-1" id="grid-progress"><span id="grid-message" role="status">${resume?'正在查询原任务…':'正在提交本次已授权的计算…'}</span><span id="grid-elapsed"></span></p>
        <small>整批最多 20 分钟。请保留本页面，关闭窗口不会请求取消。计算结束后请点「复核批次」查看记录。</small>
        <div id="grid-cancel-note" role="status"></div>
        <div class="row end"><button id="grid-cancel" class="outline danger" type="button" disabled>请求取消本批</button></div>
      </div>`,{running:true,jobId:prior.jobId,started:prior.started||Date.now(),cancelled:prior.cancelled})
      $('.cg-modal header [data-act=close]').disabled=true
      const stop=$('#grid-cancel')
      stop.onclick=()=>cancel(c,stop)
      const poll=()=>api('/api/jobs/'+encodeURIComponent(c.jobId))
      try {
        let job=resume?await poll():await api(endpoint(route+'run'),{plan_id:c.plan_id,preview_id:prior.v.preview_id,consent:true})
        if(!current(c)) return
        if(!validJob(c.p,job,c.jobId)) throw Error('无法核对任务标识或所属项目。')
        c.jobId=job.id
        stop.disabled=Boolean(c.cancelled)
        $('#grid-progress').focus({preventScroll:true})
        while(['queued','running'].includes(job.status)) {
          const message=job.message||'正在处理'
          if($('#grid-message').textContent!==message) $('#grid-message').textContent=message
          $('#grid-elapsed').textContent=` · 已用 ${Math.floor((Date.now()-c.started)/1000)} 秒`
          await new Promise(resolve=>setTimeout(resolve,1000))
          if(!current(c)) return
          job=await poll()
          if(!current(c)) return
          if(!validJob(c.p,job,c.jobId)) throw Error('任务回执不匹配。')
        }
        stop.disabled=true
        $('#grid-progress').textContent='正在刷新本机项目记录…'
        const p=await api(endpoint())
        if(!current(c)) return
        if(p.id!==c.p.id||p.selected_plan_id!==c.plan_id) throw Error('项目或方案已经改变。')
        load(p,2,true,true)
        $('.cg-entry')?.scrollIntoView({block:'nearest'})
        toast(job.message||'任务已结束，请复核批次记录。',job.status!=='success')
      } catch(error) {
        if(!current(c)) return
        if(!c.jobId&&[403,409,422].includes(error.httpStatus)) {
          show('本次未启动',`<div class="stack">${warnings([error.message])}
            <p>请核对条件并重新预览。原授权不再使用。</p>
            <div class="row end">${btn('gridPreview','重新预览','reset','outline')}</div></div>`)
          return
        }
        show('未能确认本批状态',`<div class="stack">${warnings([error.message])}
          <p>本机任务可能仍在运行。请勿重复提交，可重开项目查看已保存的批次。再次运行须重新预览并确认。</p>
          <div class="row end">${btn('close','关闭','','outline')}${c.jobId?btn('gridResume','继续查询原任务','reset','primary'):''}</div></div>`,
          {jobId:c.jobId,started:c.started,cancelled:c.cancelled})
      }
    })
  }
  return {destroy,get trigger(){return active?.trigger},get running(){return Boolean(active?.running)},actions:{
    ...gridImporter({state,api,endpoint,busy,show,current,active:()=>active,load,toast,gridPlan,
      validate:validImportPreview,reviewHTML:importReviewHTML}),
    gridPreview:read,gridResult:read,gridInputs:download,gridDownload:download,gridRun:run,gridResume:run
  }}
}
