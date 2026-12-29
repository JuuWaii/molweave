// A point is a printed SCF / geometry / criteria tuple, never an interpolated frame.
import { btn, esc, icon, option, warnings } from './ui.js'
import { sceneHTML } from './scene.js'

export const criteria=['max_force','rms_force','max_displacement','rms_displacement']
const labels=['最大力','RMS 力','最大位移','RMS 位移']
const action=(id,title,glyph='',style='outline',attrs='')=>btn('g09Opt'+id,title,glyph,style,attrs)
const failed=s=>s.criteria.flatMap((c,i)=>c.flag==='NO'?[labels[i]]:[])
const fixed=x=>Number(x.toFixed(6))===x?x.toFixed(6):String(x)
const concise=(x,n=5)=>Number(x.toPrecision(n)).toString()
export const delta=x=>x==null?'—':(x>0?'+':'')+concise(x,7)
const ratio=x=>x!==1&&+concise(x)===1?String(x):concise(x)

export function optStart() {
  return `<input id="gopt-file" type="file" accept=".log,.out" hidden>
    <div id="gopt-status" role="status"></div>
    <div class="stack" id="gopt-start">
      <div class="gm-welcome">
        ${icon('layers',28)}
        <h3>能量在降，几何收敛了吗？</h3>
        <p>选择 Gaussian 09 单独 Opt 的 .log 或 .out 文件（最多 4 MiB），逐步核对能量、四项判据和结构。</p>
        <div class="row wrap">${action('Choose','选择日志','upload','primary')}
          ${action('Pair','核对优化与频率','swap','text')}</div>
      </div>
      <div class="gopt-lessons"><strong>先用合成水分子示例练习</strong>
        <small>两份示例均为虚构数据，仅用于熟悉读图。</small>
        <div class="row wrap">${action('Converged','优化完成','check')}${action('Exhausted','步数耗尽','warn')}</div>
      </div>
      <small>请仅选有权使用的文件，日志可能含姓名和路径。只在本机内存核对，不存入项目、不联网、不运行 Gaussian。</small>
      <details><summary>支持哪些日志？</summary>
        <p>单作业、气相基态、闭壳层单重态、常规 HF 或受支持的 DFT，标准基组，无约束几何优化。最多 200 个原子、500 步，步数乘原子数不超过 50,000。</p>
        <p>每步需有标准取向、SCF 能量、步号和完整判据。只接受明确完成并正常结束，或明确耗尽步数并错误结束的输出。扫描、TS、IRC、溶剂、激发态和截断等日志不适用。单份 Opt Freq 请用「读取 Gaussian 连算」。</p>
      </details>
    </div>
    <div id="gopt-content"></div>`
}

// Plot one cell per printed step, centered over the four aligned flag strips.
export function optAxis(steps) {
  const ys=steps.map(s=>s.delta_first_kj_mol)
  const low=Math.min(...ys),high=Math.max(...ys)
  const points=ys.map((y,i)=>({
    x:(i+.5)*100/ys.length,
    y:low===high?50:100*(high-y)/(high-low)
  }))
  return {low,high,points}
}
export function nearestStep(fraction,count) {
  return Math.max(1,Math.min(count,Math.floor(fraction*count)+1))
}

function plot(v,axis) {
  const {points,low,high}=axis,n=points.length
  const ticks=[...new Set([0,...(n>2?[Math.floor(n/2)]:[]),n-1])]
  const grid=high===low?[0.5]:[0,.5,1]
  return `<div class="gopt-chart">
    <div class="row wrap between"><strong>相对首步能量 · kJ/mol</strong>
      <small>点图或按 ← → 选步</small></div>
    <div class="gopt-inner"><div id="gopt-track" role="slider" tabindex="0" aria-label="优化步，左右键逐步查看，Home 首步，End 末步"
      aria-valuemin="1" aria-valuemax="${n}">
      <div aria-hidden="true">
        <div class="gopt-curve">
          ${grid.map(k=>`<span class="gopt-grid" style="top:${k*100}%"><b>${concise(high-k*(high-low),4)}</b></span>`).join('')}
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" width="100%" height="100%">
            <polyline fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke"
              points="${points.map(p=>p.x+','+p.y).join(' ')}"/>
          </svg>
          ${points.map((p,i)=>`<i style="left:${p.x}%;top:${p.y}%" title="第 ${i+1} 步 · ${delta(v.steps[i].delta_first_kj_mol)} kJ/mol"></i>`).join('')}
          <i id="gopt-dot"></i>
        </div>
        <div class="gopt-axis"><b>优化步</b>${ticks.map(i=>`<span style="left:${points[i].x}%">${i+1}</span>`).join('')}</div>
        ${labels.map((label,i)=>`<div class="gopt-strip"><b>${label}</b>${v.steps.map(s=>{
          const c=s.criteria[i]
          return `<span class="gopt-${c.flag}" title="第 ${s.index} 步 · ${label} ${c.flag} · ${ratio(c.ratio)} 倍">${n<=12?(c.flag==='YES'?'✓':'×'):''}</span>`
        }).join('')}</div>`).join('')}
      </div>
    </div></div>
    <small>四行对应原表标记　<span class="gopt-yes">✓ YES</span>　<span class="gopt-no">× NO</span>　连线仅示步序</small>
  </div>`
}

export function optReading(s) {
  const fields=[['SCF 能量 · Eh',esc(s.energy_printed)],['较首步 · kJ/mol',delta(s.delta_first_kj_mol)],['较上步 · kJ/mol',delta(s.delta_previous_kj_mol)]]
  const no=failed(s)
  const note=no.length?`${s.delta_previous_kj_mol<0?'能量下降，':''}${no.join('、')}仍标为 NO。`:'本步四项均为 YES。结束状态以程序输出为准。'
  return `<div class="gopt-counts">${fields.map(([name,value])=>`<div><small>${name}</small><strong>${value}</strong></div>`).join('')}</div>
    <p class="gopt-explain">第 ${s.index} 步 · ${note}</p>
    <div class="gopt-criteria" role="group" aria-label="四项收敛判据，原表原子单位">
      ${s.criteria.map((c,i)=>`<section>
        <div class="row between"><strong>${labels[i]}</strong><b class="gopt-${c.flag.toLowerCase()}">${c.flag}</b></div>
        <span>${fixed(c.value)} / ${fixed(c.threshold)}</span>
        <small>${ratio(c.ratio)} 倍 · 第 ${c.line} 行</small>
      </section>`).join('')}
    </div>
    <small>数值 / 阈值，均为原表原子单位。倍数由打印值计算，临界时看原始 YES / NO。</small>`
}

function provenance(v,combined) {
  return `<details id="gopt-proof" class="gm-proof"><summary>原日志行号、读图依据与限制</summary>
    <p>第 ${v.route_line} 行路线 · 第 ${v.charge_line} 行电荷和多重度。</p>
    <p>第 ${v.status_line}–${v.status_line+1} 行${v.status==='converged'?'优化完成（Optimization completed）':'优化停止（Optimization stopped），步数耗尽'} · 第 ${v.termination_line} 行${v.status==='converged'?'正常结束':'错误结束'}。</p>
    ${v.trailing_orientation_line?`<p>第 ${v.trailing_orientation_line} 行重印末步标准取向，没有新的 SCF 能量，未计作新步骤。</p>`:''}
    <p>最大值反映个别分量，RMS 是均方根。力衡量能量对坐标的变化，位移反映优化步幅。原表可能采用内部坐标，位移不能当作相邻两帧 XYZ 坐标之差。</p>
    <p>能差为本步减首步或上步，1 Eh = 2625.499639479163 kJ/mol。只看同一日志内未经热校正的 SCF 电子能。优化步不代表物理时间，标准取向可能逐步重定向。</p>
    <p>${combined?'可接着查看本文件的频率和振型。优化完成本身不能证明极小值。':v.status==='converged'?'请用独立频率计算进一步核对驻点。优化完成本身不能证明极小值。':'请回看末几步仍标 NO 的项目，核对结构和计算设置，再决定是否继续优化。不能将末步视为已收敛构型。'}</p>
    <p>来源 SHA-256　<code>${v.source_sha256}</code></p>
    ${warnings(v.warnings)}
  </details>`
}

export function optRows(v) {
  const heads=['步','SCF · Eh','较首步¹','较上步¹','标为 NO 的项目','取向行','SCF 行','步号行','判据行']
  return `<small>¹ 单位 kJ/mol。点步号回到曲线和对应结构。行号从 1 开始。</small>
    <div class="table-scroll" tabindex="0" role="region" aria-label="所有优化步">
      <table><thead><tr>${heads.map(h=>`<th scope="col">${h}</th>`).join('')}</tr></thead>
      <tbody>${v.steps.map(s=>{
        const cells=[action('Row',String(s.index),'','text',`data-step="${s.index}" aria-label="查看第 ${s.index} 步"`),
          esc(s.energy_printed),delta(s.delta_first_kj_mol),delta(s.delta_previous_kj_mol),failed(s).join('、')||'无',
          s.orientation_line,s.scf_line,s.step_line,`${s.table_line+1}–${s.table_line+4}`]
        return `<tr>${cells.map((value,i)=>`<td data-label="${heads[i]}">${value}</td>`).join('')}</tr>`
      }).join('')}</tbody></table>
    </div>`
}

export function optViewer(v,axis,combined=false) {
  const ok=v.status==='converged'
  return `${combined?'':`<div class="gm-source row between wrap">
    <div><div class="row wrap"><h3 class="${ok?'gopt-yes':'gopt-no'}" id="gopt-outcome">
      ${ok?'优化完成 · 正常结束':'步数耗尽 · 未收敛（错误结束）'}</h3>
      <span class="badge ${v.synthetic?'amber':'neutral'}">${v.synthetic?'合成示例 · 数据虚构':'外部输出 · 只读'}</span></div>
      <small>${esc(v.revision)} · ${esc(v.method)} / ${esc(v.basis)} · ${v.atom_count} 原子 · 电荷 ${v.charge} · 多重度 ${v.multiplicity} · 共 ${v.step_count} 步（上限 ${v.max_steps}）</small></div>
    ${action('Pair',v.example?'核对优化与频率':v.status==='converged'?'用末步准备或核对频率':'核对优化与频率','swap','text')}
    ${action('Clear','换一份日志','folder')}
  </div>`}
  <div class="gopt-layout">
    <div class="gopt-left">
      <div class="gopt-navigation row wrap between">
        ${action('Prev','上一步','back')}
        <select id="gopt-step" aria-label="查看优化步">${v.steps.map(s=>option(s.index,'第 '+s.index+' 步',v.step_count)).join('')}</select>
        ${action('Next','下一步','next')}
      </div>
      ${plot(v,axis)}
      <div id="gopt-reading"></div>
    </div>
    <div class="gopt-right">
      <div id="gopt-structure">${sceneHTML()}</div>
      <div class="gopt-atom row wrap"><label>标准取向 · Å
        <select id="gopt-atom" aria-label="按编号查看原子">${v.elements.map((e,i)=>option(i+1,e+(i+1),1)).join('')}</select></label>
        <span id="gopt-coords"></span></div>
      <small id="gopt-lines"></small>
      <small>按原子序号对照。连线按距离示意，取向可变。优化步不代表时间，能量下降不能证明收敛或极小值。</small>
      <div class="gopt-handoff">
        <strong id="gopt-selection" aria-live="polite"></strong>
        ${combined?btn('g09CombinedFreq','查看末步对应的振动','next','primary'):`<label class="check"><input id="gopt-confirm" type="checkbox" autocomplete="off"><span>我确认下载所选步及全部 ${v.step_count} 步的结构坐标和诊断资料。</span></label>
        <div class="row wrap">${action('Download','下载诊断 ZIP','download','primary','disabled')}
          ${action('Cancel','取消下载','','text','hidden')}</div>
        <small id="gopt-save-note" role="status"></small>
        <small>用 VMD 打开 trajectory.xyz 逐帧核对（从 0 起），或用 selected.xyz 单看此步。包内不含原始日志。</small>`}
      </div>
    </div>
  </div>
  <details class="gm-table" id="gopt-all"><summary>逐步数表与定位（${v.step_count} 步）</summary></details>
  ${provenance(v,combined)}`
}
