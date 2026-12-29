// An independent view of two logs. All numerical decisions come from the
// local verifier. Projecting onto a plane is only a reading aid.
import { btn, esc, option, warnings } from './ui.js'

const action=(id,text,icon='',style='outline',extra='')=>btn('g09Pair'+id,text,icon,style,extra)
const show=x=>Number(x.toPrecision(6)).toString()
const format=v=>v.map(show).join('  ')
const negative=m=>m.frequency_cm1<0
const low=m=>Math.abs(m.frequency_cm1)<100
const flags=m=>[negative(m)&&'虚频',low(m)&&'低频'].filter(Boolean).join(' · ')

export function pairStart() {
  const source=(kind,title,hint)=>`<div class="gp-file">
    <input type="file" hidden accept=".log,.out" id="gp-${kind}" aria-label="${title}">
    <div><strong>${title}</strong><small id="gp-${kind}-name" dir="auto">${hint}</small></div>
    <div class="row wrap">${action('Pick','选文件','folder','outline',`data-kind="${kind}" aria-label="选择${title}" aria-describedby="gp-${kind}-name"`)}
      ${action('Remove','移除','','text',`data-kind="${kind}" aria-label="移除${title}" hidden`)}</div>
  </div>`
  return `<div id="gp-root">
    <div id="gp-status" role="status" tabindex="-1"></div>
    <div id="gp-start" class="stack">
      <section class="gp-panel">
        <h3>频率算的是优化结束时的结构吗？</h3>
        <p>选两份独立的 Gaussian 09 日志。只有 Opt 时，可先准备 Freq 输入。</p>
        ${source('opt','优化日志 · Opt','必选，常规无约束优化')}
        ${source('freq','频率日志 · Freq','已有独立频率结果时选择')}
        <div class="row wrap">${action('View','核对两份日志','check','primary','disabled')}${action('Clear','清空','','text','hidden')}</div>
      </section>
      <small>限有权使用的 .log 或 .out，每份最多 4 MiB。日志可能含路径和姓名，仅在本机内存读取，不联网、不写入项目、不运行 Gaussian。</small>
      <div id="gp-exercises">
        <strong>用虚构数据练习</strong>
        <div class="row wrap">${action('Rotated','同一构型换方向','swap')}${action('Different','拿错构型','warn')}</div>
      </div>
      <details><summary>哪些文件可以一起核对？</summary>
        <p>常规气相、基态、闭壳层单重态的独立单作业，使用支持的 HF 或 DFT 方法和标准基组。需要相同原子顺序、标准取向和可核对的 SCF 记录。Freq 需有完整标准精度振动表，限 2–100 个原子。</p>
        <p>单份 Opt Freq 请用「读取 Gaussian 连算」，不能拆成两份日志。扫描、过渡态搜索、溶剂、激发态或截断的日志不适用。优化未完成时只能查原因。</p>
      </details>
    </div>
    <div id="gp-busy" hidden>${action('Stop','取消读取')}</div>
    <div id="gp-result"></div>
  </div>`
}

function identity(s,isOpt) {
  return `<section class="gp-info">
    <strong>${isOpt?'Opt · 第 '+s.step_count+' 步'+(s.status==='converged'?' · 已完成':' · 步数耗尽'):'Freq · 独立作业'}</strong>
    <small id="gp-${isOpt?'opt':'freq'}-label" class="gp-name" dir="auto" hidden></small>
    <div>${esc(s.method)} / ${esc(s.basis)}</div>
    <div>${esc(s.revision)} · 电荷 ${s.charge} · 多重度 ${s.multiplicity} · ${s.atom_count} 原子</div>
    <div>${esc(s.scf_method)} · ${esc(s.energy_printed)} Eh</div>
    <small>${s.settings.length?esc(s.settings.join(' · '))+' · ':''}SHA-256 ${s.source_sha256.slice(0,12)}…</small>
    <details><summary>原行号、坐标与完整摘要</summary>
      <p>计算路线 ${s.route_line} · 电荷与多重度 ${s.charge_line} · 标准取向 ${s.orientation_line}（原子 ${s.first_atom_line}–${s.last_atom_line}） · 基组 ${s.basis_line} · SCF Done ${s.scf_line} · ${isOpt?`步号 ${s.step_line} · 优化状态 ${s.status_line}`:`频率 ${s.frequency_line}`} · 终止 ${s.termination_line}</p>
      <small>原子序 · ${esc(s.elements.map((e,j)=>e+(j+1)).join(' '))}</small>
      <pre tabindex="0" aria-label="${isOpt?'优化末步':'频率'}标准取向，Å">${esc(s.xyz)}</pre>
      <small>SHA-256 · ${s.source_sha256}</small>
    </details>
  </section>`
}

function checks(v) {
  const rows=v.checks.map(k=>`<div><strong class="${k.ok?'':'ir-risk'}">${k.ok?'通过':'未通过'} · ${esc(k.label)}</strong><p>${esc(k.detail)}</p></div>`)
  return `<details id="gp-evidence"><summary>逐项核查与判据 · ${v.checks.filter(k=>k.ok).length} / ${rows.length} 通过</summary>
    <div class="gp-checks">${rows.join('')}</div>
    ${v.geometry?`<p>坐标按六位小数 Å 打印。两次舍入的三维误差按 √3 × 10⁻⁶ Å 估计，原子间距按两端计，另留 10⁻¹⁰ Å 数值余量。对齐 RMSD、最大残差和最大间距差的限值依次为 ${[v.geometry.rmsd_limit_a,v.geometry.residual_limit_a,v.geometry.pair_limit_a].map(show).join('、')} Å。以未缩短的数值判定。</p>`:''}
    ${v.freq?`<p>SCF 能量只作来源核对，差值方向为 Freq 减 Opt 末步，限值 ${v.energy_tolerance_eh} Eh。不能用来排列不同构型的稳定性。</p>`:''}
    ${warnings(v.warnings)}
  </details>`
}

const table=(labels,rows)=>`<div class="gm-table"><div class="table-scroll" tabindex="0">
  <table><thead><tr>${labels.map(l=>`<th scope="col">${l}</th>`).join('')}</tr></thead><tbody>
  ${rows.map(cells=>`<tr>${cells.map((s,i)=>`<td data-label="${labels[i]}">${s}</td>`).join('')}</tr>`).join('')}
  </tbody></table></div></div>`

function modes(v) {
  const m=v.vibrations
  const review=m.negative_count||m.low_count
  return `<section class="gp-info" id="gp-modes">
    <h3>${m.mode_count} 个振型 · 虚频 ${m.negative_count} · 低频 ${m.low_count}</h3>
    <small>负值标虚频，|ν| &lt; 100 cm⁻¹ 标低频，两者可重叠。</small>
    <label>按原编号查看<select id="gp-mode">${m.modes.map(x=>option(x.index,`${x.index}　 ${x.frequency_cm1.toFixed(4)} cm⁻¹　${flags(x)}`)).join('')}</select></label>
    <div id="gp-reading" aria-live="polite"></div>
    ${!v.example?`${action('ReadFreq','转到振动页看位移','profile','outline')}
      <small>转页将退出本次核对，只带入 Freq 文件。</small>`:''}
    <p>${review?'回看位移和优化判据，尤其留意小虚频、柔软运动与数值精度。':'仍需回看位移和优化判据。'}仅凭配对或虚频数不能证明极小值、物种或机理。</p>
    <details><summary>全部振型与原行号</summary>
      ${table(['编号','波数 / cm⁻¹','IR / km·mol⁻¹','频率行','提示'],m.modes.map(x=>[
        action('Mode',x.index,'','text',`data-index="${x.index}" aria-label="定位振型 ${x.index}"`),
        x.frequency_cm1.toFixed(4),x.ir_km_mol,x.line,flags(x)||'—']))}
    </details>
  </section>`
}

export const firstMode=modes=>(modes.find(negative)||modes.find(low)||modes[0]).index
export const modeReading=m=>`<strong class="${flags(m)?'ir-risk':''}">${flags(m)} ${m.frequency_cm1.toFixed(4)} cm⁻¹</strong> · IR ${m.ir_km_mol} km/mol
  <small>Freq 第 ${m.line} 行 · 位移 ${m.first_atom_line}–${m.last_atom_line} 行</small>`

function overlay(g) {
  return `<section id="gp-overlay" class="gp-info">
    <h3>同编号原子叠合</h3>
    <div class="row wrap">
      <label>Freq 取向<select id="gp-orientation"><option value="aligned">对齐后</option><option value="raw">原取向</option></select></label>
      <label>投影<select id="gp-plane">${['XY','XZ','YZ'].map(p=>option(p,p)).join('')}</select></label>
      <label>原子<select id="gp-atom">${g.atoms.map(a=>option(a.index,a.element+a.index,g.max_atom)).join('')}</select></label>
    </div>
    <div id="gp-plot"></div>
    <div class="row wrap gp-key"><span>○ Opt 末步</span><span>＋ Freq</span><small>虚线圈为所选编号</small></div>
    <div id="gp-vector" aria-live="polite"></div>
    <small>横轴向右、纵轴向上。投影可重叠，请核对三维偏移（Freq − Opt）。</small>
    ${g.degenerate?'<p class="ir-risk">几何退化或近共线，对齐朝向可能不唯一。</p>':''}
    <details><summary>全部原子偏移 · Å</summary>${table(['原子','原始 Δx Δy Δz','对齐 Δx Δy Δz','对齐残差'],g.atoms.map(a=>[
      action('Atom',a.element+a.index,'','text',`data-index="${a.index}"`),format(a.raw_a),format(a.aligned_a),show(a.residual_a)]))}</details>
  </section>`
}

// One origin and scale for both layers of the current projection. Derive points from reported
// signed differences so tiny residuals survive XYZ display rounding.
export function projection(atoms,g) {
  const opt=atoms.map(a=>[a.x,a.y,a.z])
  const moved=k=>opt.map((p,i)=>p.map((x,j)=>x+g.atoms[i][k][j]))
  const sets={aligned:moved('aligned_a'),raw:moved('raw_a')}
  // A view along a molecular axis must not magnify round-off into
  // a separation of end-on points. Limit zoom by the 3D span.
  const span=axis=>{
    const vs=opt.map(a=>a[axis])
    return Math.max(...vs)-Math.min(...vs)
  }
  const scaleLimit=299/Math.max(1e-6,span(0),span(1),span(2))
  const extents=['XY','XZ','YZ'].map(plane=>{
    const [i,j]=Array.from(plane,c=>'XYZ'.indexOf(c))
    return {plane,i,j,score:span(i)+span(j)}
  })
  return {
    plane:extents.sort((a,b)=>b.score-a.score)[0].plane,
    draw(plane,orientation,index) {
      const {i,j}=extents.find(p=>p.plane===plane)
      const points=[...opt,...sets[orientation]]
      const range=k=>{
        const values=points.map(p=>p[k])
        const min=Math.min(...values),max=Math.max(...values)
        return [(max+min)/2,max-min]
      }
      const [cx,w]=range(i),[cy,h]=range(j),scale=Math.min(299/w,133/h,scaleLimit)
      const marker=(p,n)=>{
        const x=+(170+(p[i]-cx)*scale).toFixed(3),y=+(96-(p[j]-cy)*scale).toFixed(3)
        const selected=n%opt.length===index-1
        const atom=n<opt.length?`<circle r="6" stroke="var(--active)"/>`:`<path d="M-5 0H5M0 -5V5" stroke="var(--ir-peak)"/>`
        return `<g transform="translate(${x} ${y})">${selected?'<circle r="11" stroke="var(--ink)" stroke-width="1" stroke-dasharray="2 2"/>':''}${atom}</g>`
      }
      const a=g.atoms[index-1],name=a.element+a.index
      return {svg:`<svg viewBox="0 0 340 180" fill="none" stroke-width="2.3" role="img" aria-label="${plane} 面投影，选中 ${name}">
        ${points.map(marker).join('')}<text x="8" y="13" fill="var(--body)" font-size="11">${plane[0]} →　${plane[1]} ↑</text></svg>`,
        text:`${name} · ${orientation==='raw'?'原取向':'对齐后'} Δ(x, y, z) = (${format(a[orientation+'_a'])}) · |Δ| = ${show(orientation==='raw'?Math.hypot(...a.raw_a):a.residual_a)} Å`}
    }
  }
}

function delivery(v) {
  const input=v.can_prepare
  return `<section class="gp-panel gp-delivery">
    ${input?`<h3>独立 Freq 输入 · 第 ${v.opt.step_count} 步</h3>
      <pre>${esc(v.route)}</pre>
      <p>电荷 ${v.opt.charge} · 多重度 ${v.opt.multiplicity} · 标准取向 / Å</p>
      <pre tabindex="0" aria-label="输入坐标核对">${esc(v.opt.xyz.trimEnd().split('\n').slice(2).join('\n'))}</pre>
      <p>只按打印精度与可重建选项生成单一作业。不能复现全部隐含设置。请自行核对路线、坐标和计算资源，在有授权的环境运行后再选回 Freq 输出。</p>`:
    `<h3>核对包 · 两帧 XYZ、全部原子与振型、图和来源</h3>
      <p>在 VMD 中分别打开 original.xyz 和 aligned.xyz。第 0 帧均为 Opt 末步，第 1 帧分别是 Freq 原取向和对齐取向。请自行保留原日志。</p>`}
    <label class="check"><input type="checkbox" id="gp-confirm" autocomplete="off">我确认下载${v.synthetic?'合成示例的':''}${input?'含末步坐标的 .gjf 输入，不运行计算':'含原子坐标与数值的 ZIP，不含原日志或路径'}</label>
    <div class="row wrap">${action('Download',input?'下载 Freq 输入 .gjf':'下载核对 ZIP','download','primary','disabled')}
      ${action('Cancel','取消下载','','text','hidden')}<span id="gp-save" role="status"></span></div>
  </section>`
}

export function pairResult(v) {
  const {opt:o,freq:f,geometry:g}=v
  const title=v.status==='matched'?'频率与优化末步相符':f?'核对未通过，不能联合解读':v.can_prepare?'可准备独立频率输入':'暂不能准备频率输入'
  const reasons=v.checks.filter(k=>!k.ok).map(k=>k.label+' · '+k.detail)
  const risks=v.warnings.filter(x=>x.includes('较早步')||x.includes('读取选项'))
  return `<div class="stack">
    <div class="row between wrap">
      <div><small>${v.example?'合成示例 · 虚构数据，仅供练习':v.synthetic?'文件含虚构标记 · 仅供练习':'外部文件 · 仅本机核对'}</small>
        <h3 id="gp-title" tabindex="-1">${title}</h3></div>
      ${action('Back',v.example?'返回选文件':f?'更换日志':'补选 Freq 或换文件','folder')}
    </div>
    ${warnings([...risks,...reasons])}
    ${v.status==='matched'?'<p>同一原子序、层级与末步结构通过核查。请核对两份日志的实际设置，不能保证所有隐含选项相同。</p>':''}
    ${f?`<div class="gp-grid">${identity(o,true)}${identity(f,false)}</div>`:identity(o,true)}
    ${g?`<div class="gp-stats${v.status==='mismatch'?' gp-mismatch':''}">
      <div><small>原始 → 对齐 RMSD / Å</small><strong>${show(g.raw_rmsd_a)} → ${show(g.rmsd_a)}</strong></div>
      <div><small>最大残差 · ${o.elements[g.max_atom-1]}${g.max_atom} / Å</small><strong>${show(g.max_residual_a)}</strong></div>
      <div><small>最大间距差 · ${g.max_pair.join('、')} 号 / Å</small><strong>${show(g.max_pair_delta_a)}</strong></div>
      <div><small>ΔE · Freq − Opt / Eh</small><strong>${v.energy_delta_eh===null?'不可比':show(v.energy_delta_eh)}</strong></div>
    </div><small>各原子等权。只允许平移和旋转（Kabsch，行列式 +1）。不反射、不缩放、不交换原子。能量差仅核对来源。</small>`:''}
    ${checks(v)}
    ${g?`<div class="gp-grid">${overlay(g)}${v.vibrations?modes(v):''}</div>`:''}
    ${v.can_prepare||v.can_download?delivery(v):''}
    ${v.example?'<small>虚构数据不能用于生成计算输入。</small>':f?'<small>如需检查能否从 Opt 准备新输入，点「更换日志」，移除 Freq 后重新预览。</small>':''}
    ${v.example?'':`<div class="row wrap gp-switch"><small>转到单份日志将退出本次核对。</small>
      ${action('ReadOpt','逐步看优化','layers','text')}${f&&!v.vibrations?action('ReadFreq','单独看频率','profile','text'):''}</div>`}
  </div>`
}
