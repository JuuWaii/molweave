// CP2K grid checks stay separate from the main calculation and its figures.
import { $, btn, esc, icon, warnings } from './ui.js'
import { sha, digest } from './precision.js'
import { validVolume, validVolumeDecks, validVolumeSummary, volumeTable, volumeReading } from './volume.js'
import { gridSpec, gridImporter, originHTML, sameGridOrigin, validOrigin } from './grid-import.js'
import {
  validSampling, validDecks, samplingEdges, samplingConstraint, samplingTable,
  samplingDecks, samplingEnergies, samplingReading, consistentEnergy
} from './kpoints.js'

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
export function gridRuns(p,k=false) {
  const runs=p?.[gridSpec(k).collection]
  return gridPlan(p)&&Array.isArray(runs)?runs.filter(r=>r?.plan_id===p.selected_plan_id&&key(r.id)):[]
}
const matchesCell=(structure,cell)=>Array.isArray(cell)&&cell.length===3&&cell.every((row,i)=>triple(row)&&
  row.every((n,j)=>structure.cell?.[i]?.[j]===n))
const matchesElements=(structure,v)=>Array.isArray(v.elements)&&v.elements.length===v.atom_count&&
  v.elements.every((el,i)=>el===structure.atoms[i].element)
function validSamplingSource(p,v,structure,mode) {
  const volume=mode==='volume',ids=volume?'abcdefg':'abc'
  const plans=p.files?.filter(f=>f.scope==='plan'&&f.path===`inputs/cp2k/s1-${v.plan_id}.inp`)
  return plans?.length===1&&plans[0].system_id==='s1'&&!plans[0].run_id&&
    sha(v.base_input_sha256)&&v.base_input_sha256===plans[0].sha256&&
    [...ids].every(id=>sha(v.inputs_sha256?.[id]))&&
    matchesCell(structure,v.cell)&&matchesElements(structure,v)&&
    (volume?validVolume(v)&&v.inputs_sha256.d===v.base_input_sha256&&
      Object.keys(v.inputs_sha256).length===7&&new Set(Object.values(v.inputs_sha256)).size===7:validSampling(v,structure.cell))&&
    v.system_id==='s1'&&v.charge===0&&v.multiplicity===1&&v.d3===(v.plan_id==='cp2k-pbe-d3')&&
    v.eps_scf===1e-7&&v.max_scf===120&&v.timeout===gridSpec(mode).minutes*60&&v.point_timeout===300
}
function validGrid(p,v,k) {
  const plan=currentPlan(p),structure=p.structures?.[0]
  return Boolean(gridPlan(p)&&v?.plan_id===plan.id&&v.method===plan.method&&v.basis===plan.basis&&
    p.systems?.length===1&&p.systems[0].id==='s1'&&p.structures?.length===1&&structure?.periodic===true&&
    ['cif','poscar'].includes(p.systems[0].format)&&['bulk','primary'].includes(p.systems[0].role)&&
    p.systems[0].charge===0&&p.systems[0].multiplicity===1&&
    positive(v.atom_count)&&v.atom_count<=32&&v.atom_count===structure.atoms?.length&&
    Number.isFinite(v.volume_a3)&&v.volume_a3>0&&v.volume_a3<=1000&&
    triple(v.k_mesh)&&v.k_mesh.every(positive)&&v.k_mesh.reduce((a,b)=>a*b,1)<=512&&sha(v.source_sha256)&&
    Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string')&&
    (k?validSamplingSource(p,v,structure,k):
    v.experiment===undefined&&Array.isArray(v.points)&&v.points.length===4&&points.every(([id,c,r],i)=>{
      const point=v.points[i]
      return point?.id===id&&point.cutoff_ry===c&&point.rel_cutoff_ry===r
    })))
}
function validSetup(p,v,k) {
  return validGrid(p,v,k)&&key(v.preview_id)&&v.system_name===p.systems[0].name&&
    (v.system_id===undefined||v.system_id==='s1')&&
    (v.d3===undefined||v.d3===(v.plan_id==='cp2k-pbe-d3'))&&
    (v.charge===undefined||v.charge===0)&&(v.multiplicity===undefined||v.multiplicity===1)&&
    (v.elements===undefined||matchesElements(p.structures[0],v))&&matchesCell(p.structures[0],v.cell)
}
export function validGridPreview(p,v,k=false) {
  return validSetup(p,v,k)&&v.origin===undefined&&v.system_id==='s1'&&
    v.timeout===gridSpec(k).minutes*60&&v.point_timeout===300&&typeof v.ready==='boolean'&&typeof v.detail==='string'&&
    (!k||(k==='volume'?validVolumeDecks(v,p.structures[0]):validDecks(v))&&v.points.every(t=>t.status===undefined&&t.energy_eh===undefined)&&v.run_id===undefined)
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
export function validGridResult(p,v,id,k=false) {
  const records=gridRuns(p,k).filter(r=>r.id===id)
  if(!validGrid(p,v,k)||records.length!==1||v.run_id!==id||!key(v.snapshot_id)||
     records[0].created_at!==v.created_at||records[0].status!==v.status||
     !sameGridOrigin(records[0].origin,v.origin,k)||v.origin?.run_id===id) return false
  return validSummary(p,v,k)
}
export function validImportPreview(p,v,archive,k=false) {
  return validSetup(p,v,k)&&/^[A-Za-z0-9_-]{32}$/.test(v.preview_id)&&
    (v.max_scf===undefined||v.max_scf===120)&&(v.eps_scf===undefined||v.eps_scf===1e-7)&&
    typeof v.d3==='boolean'&&Array.isArray(v.elements)&&validOrigin(v.origin,k)&&v.origin.archive_sha256===archive&&
    v.run_id===undefined&&v.snapshot_id===undefined&&v.created_at===undefined&&
    !gridRuns(p,k).some(r=>r.id===v.origin.run_id||r.origin?.run_id===v.origin.run_id||r.origin?.archive_sha256===archive)&&
    validSummary(p,v,k)
}
function validSummary(p,v,k) {
  if(!['success','failed','cancelled'].includes(v.status)||!v.points.every(validPoint)) return false
  if(k&&(v.decks!==undefined||v.points.some(t=>t.status==='success'&&(!t.energy_eh_printed||!t.scf_steps)))) return false
  if(v.origin&&(v.status!=='success'||v.points.some(t=>!t.energy_eh_printed||!t.scf_steps))) return false
  if(k==='volume') return validVolumeSummary(v)
  if(!Array.isArray(v.comparisons)) return false
  if(v.status!=='success') {
    const end=v.points.findIndex(t=>t.status!=='success')
    return v.comparisons.length===0&&v.points[end]?.status===v.status&&v.points.slice(end+1).every(t=>t.status==='skipped')
  }
  const edges=k?samplingEdges:pairs
  return v.points.every(t=>t.status==='success')&&v.comparisons.length===edges.length&&
    edges.every(([from,to,parameter],i)=>{
      const row=v.comparisons[i]
      return row?.from===from&&row.to===to&&row.parameter===parameter&&
        (!k||consistentEnergy(v.points.find(t=>t.id===from).energy_eh_printed,
          v.points.find(t=>t.id===to).energy_eh_printed,v.atom_count,row.delta_mev_per_atom))&&
        Number.isFinite(row.delta_mev_per_atom)&&Number.isFinite(row.max_force_delta_ev_a)&&row.max_force_delta_ev_a>=0&&
        positive(row.atom)&&row.atom<=v.atom_count&&row.element===p.structures[0].atoms[row.atom-1]?.element
    })
}

function runRow(r,k) {
  const {kind,label}=gridSpec(k)
  const hint=({success:'待复核',failed:'未完成',cancelled:'已取消'})[r.status]||'待核'
  const native=r.origin===undefined
  return `<div class="row wrap between cg-run">
    <div><strong>${native?'本机运行':'外部导入'} · ${esc(hint)}</strong>
      ${validOrigin(r.origin,k)?`<small>原包 ${esc(r.origin.archive_version)} · SHA-256 ${esc(r.origin.archive_sha256.slice(0,12))}…</small>`:''}
      <small>${esc(time(r.created_at))} · ${native?'批次':'本地记录'} ${esc(r.id)}</small></div>
    ${btn(kind+'Result','复核'+label+'批次','eye','text',`data-${kind}-id="${esc(r.id)}" aria-haspopup="dialog"`)}</div>`
}
export function gridEntry(p,k=false) {
  if(!gridPlan(p)) return ''
  const runs=gridRuns(p,k),{kind,title,entry,group,importLabel,label}=gridSpec(k)
  const note=k==='volume'?'均匀压缩或拉伸至原体积的 94%–106%，比较固定分数坐标下的能量与力。':
    k?'固定实空间截断 500 / 60 Ry，比较三档布里渊区采样。可先查看网格、实际间距和输入文件。':
    '固定 k 点网格，分四次单点检查实空间 CUTOFF 与 REL_CUTOFF。'
  return `<section class="${entry}" aria-label="${title}" tabindex="-1">
    <div class="row wrap between"><h3>${title}</h3>
      <div class="row wrap cg-actions">${btn(kind+'Preview','预览'+group,'layers','outline','aria-haspopup="dialog"')}
        ${btn(kind+'Import',importLabel,'upload','outline','aria-haspopup="dialog"')}</div></div>
    <p>${note}</p>
    ${runs.length?`<div class="cg-history"><b>本方案${label}批次记录（${runs.length}）</b>${runRow(runs[0],k)}
      ${runs.length>1?`<details><summary>较早批次（${runs.length-1}）</summary>${runs.slice(1).map(r=>runRow(r,k)).join('')}</details>`:''}</div>`:''}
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
function setup(v,structure,k=false) {
  const volume=k==='volume'
  const cell=structure?.cell||v.cell
  return `<div class="cg-setup">
    <strong>${esc(v.method)} · ${esc(v.basis)}</strong>
    <span>${v.atom_count} 个原子　${volume?'参考体积 ':''}${label(v.volume_a3)} Å³　${k===true?'截断 500 / 60 Ry':'k 点 '+v.k_mesh.join(' × ')}${volume?'　截断 500 / 60 Ry':''}</span>
    <details><summary>${structure?'晶胞、坐标、固定条件与来源':'固定条件与来源'}</summary>
      <p>中性单重态，假设非金属、非磁性、整数占据。保持${volume?'晶胞形状、分数坐标、':'晶胞、几何、'}原子顺序、泛函及色散设置、轨道基组、赝势、${k?'CUTOFF 500 Ry、REL_CUTOFF 60 Ry':'k 点'}${volume?'、整数 k 点网格':''}和 SCF 设置不变。只做 ENERGY_FORCE，不松弛原子。</p>
      ${Array.isArray(cell)&&cell.length===3&&cell.every(triple)?`<b>${volume?'参考':''}晶格矢量 / Å</b>${cell.map((line,i)=>`<div>${'abc'[i]}　${line.join('　')}</div>`).join('')}`:''}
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
export function gridPreviewHTML(v,k=false,structure) {
  const {kind,count,group}=gridSpec(k),volume=k==='volume'
  return `<div class="stack cg-preview">
    <div><div class="row between wrap"><h3>${esc(v.system_name)} · ${volume?'体积与能量':'固定晶胞与几何'}</h3>
      <span class="badge ${v.ready?'':'neutral'}">${v.ready?'可授权本机运行':'仅下载输入'}</span></div>${setup(v,structure,k)}</div>
    ${volume?volumeTable(v):k?samplingTable(v)+samplingDecks(v):`<div>${matrix(v,false)}${meaning}</div>`}
    <small>仅限非金属、非磁性、整数占据的单个体相晶胞。最多 32 个原子、1,000 Å³，每档 k 网格积不超过 512。${volume?'不可用于层状、表面、含真空或孤立模型。各档均须符合体相限制。':k?samplingConstraint:constraints}</small>
    <div class="row wrap between cg-input">
      <div><b>仅下载输入</b><small>ZIP 包含${count}份输入、结构与说明，不启动软件。预览有效期 10 分钟。</small></div>
      ${btn(kind+'Inputs','下载输入 ZIP','download','outline')}
    </div>
    <div class="cg-consent">
      <h3>本机 CP2K · 串行运行 ${v.points.length} 次</h3>
      <p>单点最长 ${v.point_timeout} 秒，整批最长 ${v.timeout/60} 分钟。${volume?'七次独立单点，不松弛结构。':'更细的网格可能占用更多内存。'}失败或取消后停止后续点。</p>
      <small>${esc(v.detail)}</small>
      ${v.warnings.length?`<details><summary>运行边界与提醒（${v.warnings.length}）</summary>${warnings(v.warnings)}</details>`:''}
      ${v.ready?`<label class="check"><input type="checkbox" autocomplete="off" id="${kind}-consent">${volume?'已核实该结构是非磁性、整数占据的三维非金属体相。':''}同意本次用已配置的 CP2K 处理上述晶胞与结构，保留本批输入、输出和运行记录。</label>
      <div class="row end">${btn(kind+'Run','运行本批'+group,'play','primary','disabled')}</div>`:
        '<p class="cg-unavailable">本批暂不可运行。请按上方提示核对 CP2K 配置与项目余量，再重新预览。</p>'}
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
function comparisons(v,k=false) {
  const rows=v.comparisons
  const energyMax=Math.max(...rows.map(r=>Math.abs(r.delta_mev_per_atom)))
  const forceMax=Math.max(...rows.map(r=>r.max_force_delta_ev_a))
  const edge=r=>{
    const horizontal=r.parameter==='CUTOFF'
    const src=v.points.find(t=>t.id===r.from)
    const fixed=horizontal?'REL 固定 '+src.rel_cutoff_ry:'CUTOFF 固定 '+src.cutoff_ry
    const kind=r.from==='a'&&r.to==='c'?'首末':'相邻'
    const e=r.delta_mev_per_atom,f=r.max_force_delta_ev_a
    return `<tr>
      <th scope="row">${direction(r)}<small>${k?kind:fixed+' Ry'}</small></th>
      <td title="${signed(e)} meV/原子">${display(e,true)}${marker(e,energyMax,true)}</td>
      <td title="${f} eV/Å">${display(f)} <small>${esc(r.element)}${r.atom}</small>${marker(f,forceMax,false)}</td>
    </tr>`
  }
  return `<div>
    <table class="cg-deltas"><caption>${k?'加密 k 点后的变化':'每次只改变一项'}
      ${k?`<small class="kg-labels">${v.points.map(t=>`<span>${name(t.id)}　${t.k_mesh.join('×')}</span>`).join('')}</small>`:''}
    </caption>
      <thead><tr><th scope="col">对照方向</th><th scope="col">ΔE<small>meV / 原子</small></th>
      <th scope="col">最大力差<small>eV/Å，原子号</small></th></tr></thead>
      ${k?`<tbody>${rows.map(edge).join('')}</tbody>`:`<tbody><tr class="cg-group"><th colspan="3" scope="rowgroup">CUTOFF　500 → 650 Ry</th></tr>
        ${edge(rows[0])}${edge(rows[1])}</tbody>
      <tbody><tr class="cg-group"><th colspan="3" scope="rowgroup">REL_CUTOFF　60 → 80 Ry</th></tr>
        ${edge(rows[2])}${edge(rows[3])}</tbody>`}
    </table>
    <small>两列各用同一批次的刻度。ΔE 中线为 0${energyMax?'，左右端为 ±'+label(energyMax):'，各项均为 0'}。力差从 0 ${forceMax?'到 '+label(forceMax):'起，各项均为 0'}。</small>
    <div class="cg-read"><p><strong>沿箭头用终点减起点。</strong>ΔE 按晶胞内原子数平均，正值表示总能量上升。逐原子相减三维力向量，取二范数最大者，编号从 1 起，并列取最小编号。</p>
      ${k?samplingReading(v):'<p>分别看同一参数的两行，再与研究所需的能量和力容差比较。不可跨批次、跨晶体或跨方法相减。</p>'}
    </div>
  </div>`
}
function limitations(v,k) {
  if(!k||!v.warnings.length) return warnings(v.warnings)
  return `<details class="cg-raw"><summary>运行说明与限制（${v.warnings.length}）</summary>
    ${warnings(v.warnings)}</details>`
}
function precision(v) {
  return `<details class="cg-raw"><summary>逐点信息与原始数值</summary>
    ${v.points.map(t=>`<p><strong>${name(t.id)} · ${status[t.status]}</strong>　${t.energy_eh!==null?esc(t.energy_eh_printed??t.energy_eh)+' Eh'+(t.scf_steps?' · SCF '+esc(t.scf_steps)+' 步':''):''}
      <small>${esc(t.message)}</small></p>`).join('')}
    ${v.comparisons.length?'<p>按日志数值计算，ΔE = (E 后 − E 前) × 27211.386245981 ÷ 原子数，单位 meV/原子。力差从 Eh/bohr 换算到 eV/Å。逐原子的三个分量及范数见 ZIP 中的 force-deltas.csv。</p>':''}
    ${v.experiment==='kpoints'&&v.comparisons.length?'<p>原子力按 x、y、z 顺序列在 ZIP 中各档的 forces.csv，单位 Eh/bohr。三档原始日志分别见 a、b、c 目录下的 output.out。</p>':''}
    ${v.comparisons.map(r=>`<p><strong>${direction(r)}</strong>　ΔE ${signed(r.delta_mev_per_atom)} meV/原子
      <br>最大力差 ${r.max_force_delta_ev_a} eV/Å（${esc(r.element)}${r.atom}）</p>`).join('')}
  </details>`
}
export function importReviewHTML(v,structure,k=false) {
  return `<div class="cg-verified" tabindex="-1"><h3>${k==='volume'?'体积七点':k?'k 点三档':'四点'}核验通过 · 尚未保存</h3>
    ${originHTML(v,k)}</div>
    <div><b>${esc(v.system_name)} · D3 ${v.d3?'开启':'关闭'}</b>
      <small>原子顺序　${esc(v.elements.join(' · '))}</small>${setup(v,structure,k)}</div>
    ${k==='volume'?volumeReading(v,status):`<div>${k?samplingEnergies(v,status):matrix(v,true)}${precision(v)}
      <details class="cg-raw"><summary>查看能量与力差</summary>${comparisons(v,k)}</details></div>
    ${k?samplingTable(v):''}`}${limitations(v,k)}`
}
export function gridResultHTML(v,structure,k=false) {
  const ok=v.status==='success',external=Boolean(v.origin),volume=k==='volume'
  const {kind,group}=gridSpec(k)
  return `<div class="cg-result stack">
    <div><h3>${ok?volume?'体积七点复核通过':k?'k 点三档复核通过':'四点复核通过':v.status==='cancelled'?'批次已取消':'批次未完成'} · ${esc(time(v.created_at))}</h3>
      <small>${external?'本地记录':'本机运行 · 批次'} ${esc(v.run_id)} · 与主单点分开记录</small>
      ${external?originHTML(v,k):''}${setup(v,k||external?structure:null,k)}</div>
    ${ok?(volume?volumeReading(v,status):comparisons(v,k)):warnings([v.message,'本批没有通过完整'+group+'核验，'+(volume?'不提供最低点、相对能或拟合。':'不提供差值。')+'请检查逐点信息与诊断文件。'])}
    ${limitations(v,k&&ok)}
    ${volume?(ok?'':volumeReading(v,status)):`<div>${k?samplingEnergies(v,status):matrix(v,true)}${precision(v)}</div>
    ${k?samplingTable(v):''}`}
    <div class="cg-input row wrap between"><div><b>${external?'派生复核包 · 不可再次导入':ok?'下载本批实验记录':'下载本批诊断记录'}</b>
      <small>${external?'换机时请保留原机导出的结果包。':''}ZIP 含结构、输入、已有输出与运行记录${ok?volume?'、逐点 CSV 和能量图。解压后打开 report.html 查看独立报告':'、对照表、逐原子力差和 SVG 图':''}。日志可能包含路径与环境信息，分享前请检查。</small>
      </div>${btn(kind+'Download',external?'下载复核 ZIP':ok?'下载结果 ZIP':'下载诊断 ZIP','download','outline')}</div>
  </div>`
}

function validJob(p,job,id) {
  return job?.project_id===p.id&&key(job.id)&&(!id||job.id===id)&&['queued','running','success','failed'].includes(job.status)
}
// Each experiment owns a separate set of route, actions, consent and job
// state. Closing the shared modal invalidates reads in all three controllers.
export function gridController(deps) {
  const checks=[false,true,'volume'].map(mode=>experiment(deps,mode))
  return {destroy(){checks.forEach(c=>c.destroy())},
    get trigger(){return checks.find(c=>c.trigger)?.trigger},
    get running(){return checks.some(c=>c.running)},
    actions:Object.assign({},...checks.map(c=>c.actions))}
}
function experiment({state,api,endpoint,busy,dialog,load,toast,downloadPath},k) {
  const {kind,entry,group,count,label,minutes,title}=gridSpec(k)
  const route='/cp2k/'+kind+'/',volume=k==='volume'
  const problem=`无法核对当前方案、晶胞或${group}数据，请重新打开项目检查。`
  const consentSelector='#'+kind+'-consent'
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
    const consent=$(consentSelector)
    if(!consent) return
    const button=$('[data-act='+kind+'Run]')
    consent.checked=false
    button.disabled=true
    consent.onchange=()=>{button.disabled=!current(c)||!consent.checked}
  }
  function read(button) {
    const c=context(),result=button.dataset.act===kind+'Result',run_id=button.dataset[kind+'Id']
    if(!here(c)||!gridPlan(c.p)||result&&!gridRuns(c.p,k).some(r=>r.id===run_id)) return
    const body={plan_id:c.plan_id,...(result?{run_id}:{})}
    return busy(result?'正在本机复核'+group+'原件与记录…':'正在核对周期输入与网格设置…',async()=>{
      let v
      try {v=await api(endpoint(route+(result?'result':'preview')),body)}
      catch(error) {
        if(!here(c)) return
        if(!k||result||error.httpStatus!==409) throw error
        show(volume?'体积扫描暂不可用':'k 点采样暂不可用',`<div class="stack">
          ${warnings([error.message])}
          <p>${volume?'请确认是真正的三维体相，七档均需通过体积、间距和几何筛查。':'三档须对应不同网格，每档名义点数最多 512。请先核对晶胞与单位。'}未启动计算，未改变当前方案。</p>
          <div class="row end">${btn('close','返回','','outline')}</div></div>`,{trigger:button})
        return
      }
      if(!here(c)) return
      const source=await digest(c.p.systems[0].text)
      if(!here(c)) return
      if(source!==v.source_sha256) throw Error(problem)
      if(result) {
        if(!validGridResult(c.p,v,run_id,k)) throw Error(problem)
        show(title+' · 批次记录',gridResultHTML(v,c.p.structures[0],k),{v,result,trigger:button})
      } else {
        if(!validGridPreview(c.p,v,k)) throw Error(problem)
        if(k) {
          // D (volume) matches the original file exactly. B (sampling) only
          // differs in its job suffix. Verify every deck before displaying it.
          const base=volume?v.decks.d:v.decks.b.replace(/^(  PROJECT mw_s1_(?:pbe|d3))_k_b$/m,'$1')
          const verified=await Promise.all(v.points.map(async t=>
            await digest(v.decks[t.id])===v.inputs_sha256[t.id]))
          const matches=await digest(base)===v.base_input_sha256
          if(!here(c)) return
          if(!matches||!verified.every(Boolean)) throw Error(group+'输入与原始方案摘要不符，请重新预览。')
        }
        const next=show(title+' · '+group+'预览',gridPreviewHTML(v,k,k?c.p.structures[0]:undefined),{v,result,trigger:button})
        previewConsent(next)
        if(k) next.timer=setTimeout(()=>{
          if(!current(next)) return
          show(volume?'体积扫描预览已过期':'k 点预览已过期',`<div class="stack"><p>请重新核对当前结构和${volume?'七点设置':'三档网格'}，再下载或授权运行。</p>
            <div class="row end">${btn(kind+'Preview','重新预览','reset','primary')}</div></div>`)
        },600000)
      }
    })
  }
  function download(button) {
    const c=active,result=button.dataset.act===kind+'Download'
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
        downloadPath(url,`MolWeave-${kind}-${v.origin?'review':result?'results':'inputs'}.zip`)
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        toast(result?'本批记录已生成，分享前请检查日志。':count+'份输入已生成，未启动 CP2K。')
      } catch(error) {
        if(!current(c)) return
        show('本次未下载',`<div class="stack">${warnings([error.message])}
          <p>原预览与授权已失效。请重新核对当前${result?'批次原件':'输入'}。</p>
          <div class="row end">${result?btn(kind+'Result','重新复核','reset','outline',`data-${kind}-id="${esc(v.run_id)}"`):btn(kind+'Preview','重新预览','reset','outline')}</div></div>`)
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
    const prior=active,resume=button.dataset.act===kind+'Resume'
    if(!current(prior)) return
    if(resume) {
      if(!prior.jobId||prior.running) return
    } else {
      if(prior.result!==false||!prior.v.ready||!$(consentSelector)?.checked) return
      previewConsent(prior)
    }
    return busy('正在核对本机任务…',async()=>{
      const c=show(title+' · 本机任务',`<div class="stack">
        <h3 class="row">${icon('spinner')} 串行${group} · ${esc(currentPlan(prior.p).method)}</h3>
        <p tabindex="-1" id="grid-progress"><span id="grid-message" role="status">${resume?'正在查询原任务…':'正在提交本次已授权的计算…'}</span><span id="grid-elapsed"></span></p>
        <small>整批最多 ${minutes} 分钟。请保留本页面，关闭窗口不会请求取消。计算结束后请点「复核${label}批次」查看记录。</small>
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
        $('.'+entry)?.scrollIntoView({block:'nearest'})
        toast(job.message||'任务已结束，请复核批次记录。',job.status!=='success')
      } catch(error) {
        if(!current(c)) return
        if(!c.jobId&&[403,409,422].includes(error.httpStatus)) {
          show('本次未启动',`<div class="stack">${warnings([error.message])}
            <p>请核对条件并重新预览。原授权不再使用。</p>
            <div class="row end">${btn(kind+'Preview','重新预览','reset','outline')}</div></div>`)
          return
        }
        show('未能确认本批状态',`<div class="stack">${warnings([error.message])}
          <p>本机任务可能仍在运行。请勿重复提交，可重开项目查看已保存的批次。再次运行须重新预览并确认。</p>
          <div class="row end">${btn('close','关闭','','outline')}${c.jobId?btn(kind+'Resume','继续查询原任务','reset','primary'):''}</div></div>`,
          {jobId:c.jobId,started:c.started,cancelled:c.cancelled})
      }
    })
  }
  return {destroy,get trigger(){return active?.trigger},get running(){return Boolean(active?.running)},actions:{
    ...gridImporter({state,api,endpoint,busy,show,current,active:()=>active,load,toast,gridPlan,
      validate:validImportPreview,reviewHTML:importReviewHTML},k),
    [kind+'Preview']:read,[kind+'Result']:read,[kind+'Inputs']:download,
    [kind+'Download']:download,[kind+'Run']:run,[kind+'Resume']:run
  }}
}
