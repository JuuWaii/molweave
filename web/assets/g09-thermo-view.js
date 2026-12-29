// Keep the four printed totals visible. The bars share one scale and
// represent corrections to the same SCF energy, never cumulative offsets.
import { btn, esc, icon, option, warnings } from './ui.js'

const action=(id,label,glyph='',style='outline',attrs='')=>btn('g09Thermo'+id,label,glyph,style,attrs)
const concise=(n,digits=7)=>Number(n.toPrecision(digits)).toString()
const signed=x=>x>0?'+'+x:String(x)
const printed=r=>esc(r.printed)
const label={zpe:'零点能 ZPE',e:'内能 E',h:'焓 H',g:'吉布斯自由能 G'}
const totalName={...label,zpe:'电子能 + ZPE'}
const gaussianName={zpe:'zero-point Energies',e:'thermal Energies',h:'thermal Enthalpies',g:'thermal Free Energies'}
const explanation={
  zpe:'各谐振模式在基态仍有零点能。此行只给电子能加上零点能。',
  e:'热校正已含零点能及平动、转动、振动等贡献。不要再加一次 ZPE。',
  h:'理想气体每摩尔的焓比内能多 RT。请用同一温度下的 E 核对。',
  g:'若要引用本次打印的 G，取总量列。校正已包含焓的校正及 −TS 项。'
}
const components={total:'合计',electronic:'电子',translation:'平动',rotation:'转动',vibration:'振动'}

export function thermoStart() {
  return `<div id="gt-root">
    <input type="file" accept=".log,.out" hidden id="gt-file" aria-label="Gaussian 09 频率日志">
    <div id="gt-status" role="status" tabindex="-1"></div>
    <div id="gt-start" class="stack">
      <section class="gm-welcome">
        ${icon('ruler',26)}
        <h3>哪一行才是吉布斯自由能？</h3>
        <p>选一份独立的 Gaussian 09 Freq 输出，逐项核对电子能、热校正和打印总量。单个 .log 或 .out 最多 4 MiB。</p>
        <div class="row wrap">${action('Choose','选择频率日志','upload','primary')}
          ${action('Return','转到振动阅读器','profile','text','hidden')}</div>
      </section>
      <section id="gt-exercises">
        <strong>用虚构数据练习</strong>
        <div class="row wrap">${action('Lesson','读一份完整示例','file')}${action('Conflict','试试重复加零点能','warn')}</div>
      </section>
      <small>只选有权使用的日志，原文可能包含路径和姓名。在本机服务内存中核对，不保存到项目、不联网、不运行计算。</small>
      <details><summary>适用范围与限制</summary>
        <p>单作业、气相基态、闭壳层单重态，受支持的 HF 或 DFT 和标准基组。需要完整标准精度振动表、全部正频率和理想气体刚性转子与谐振子（RRHO）热化学段。</p>
        <p>支持 10–3000 K、0.01–100 atm。组合 Opt Freq、特殊模型、溶剂、缩放、受阻转子修正及虚频等不适用。若只需查看振型，可用「读取 Gaussian 振动」。</p>
      </details>
    </div>
    <div id="gt-loading" hidden>${action('Stop','取消读取')}</div>
    <div id="gt-result"></div>
  </div>`
}

// One domain includes zero even if every correction has the same sign.
export function bars(terms) {
  const values=terms.map(t=>t.correction.value)
  const lo=Math.min(0,...values),hi=Math.max(0,...values)
  const zero=hi===lo?50:-100*lo/(hi-lo)
  return values.map(x=>{
    const width=hi===lo?0:Math.abs(x)*100/(hi-lo)
    return {zero,left:x<0?Math.max(0,zero-width):zero,width}
  })
}

function ledger(v) {
  const data=bars(v.terms)
  return `<section id="gt-ledger">
    <div class="row between wrap gt-topline">
      <h3>电子能 ${printed(v.scf)} Eh <small>SCF Done · 第 ${v.scf.line} 行</small></h3>
      <small>每行只加一项校正。共用零线，左负右正。</small>
    </div>
    <div class="gt-head" aria-hidden="true"><span>点选或按 ↑ ↓</span><span>校正量 / Eh</span><span>相对电子能</span><span>打印总量 / Eh</span></div>
    ${v.terms.map((t,i)=>{
      const d=data[i]
      const delta=t.correction.value>0&&!t.correction.printed.startsWith('+')?'+'+printed(t.correction):printed(t.correction)
      return action('Term',`<strong>${label[t.key]}</strong>
        <span class="gt-number"><small>校正量 / Eh</small>${delta}</span>
        <span class="gt-track" aria-hidden="true" style="--gt-zero:${d.zero}%;--gt-left:${d.left}%;--gt-width:${d.width}%">
          <i class="${t.correction.value<0?'gt-negative':''}"></i></span>
        <span class="gt-number"><small>打印总量 / Eh</small>${printed(t.total)}</span>`,
        '','gt-term',`data-term="${t.key}" aria-controls="gt-reading" aria-pressed="false" aria-label="${label[t.key]}，校正 ${delta} Eh，总量 ${printed(t.total)} Eh"`)
    }).join('')}
    <div id="gt-reading" aria-live="polite"></div>
    <small>Eh 为 Hartree。E 的校正已含 ZPE，不能再加一次。各项分别舍入，复算末位可能不同。</small>
  </section>`
}

export function termReading(v,t) {
  const {kcal_kj_mol}=v.constants
  const kj=t.correction_kj_mol,check=v.checks.find(r=>r.key===`total_${t.key}`)
  return `<div class="row between wrap"><strong>${totalName[t.key]} · ${printed(t.total)} Eh</strong>
    <small>校正第 ${t.correction.line} 行 · 总量第 ${t.total.line} 行</small></div>
    <p>${explanation[t.key]}</p>
    <small>总量栏对应 Sum of electronic and ${gaussianName[t.key]}</small>
    <small>校正量换算约 ${signed(concise(kj))} kJ/mol（${signed(concise(kj/kcal_kj_mol))} kcal/mol）</small>
    <small>打印总量 −（SCF + 校正）= ${signed(concise(check.delta))} Eh，容许 ±${concise(check.tolerance)} Eh</small>`
}

function table(headers,rows,caption) {
  return `<div class="gm-table"><div class="table-scroll" role="region" aria-label="${caption}" tabindex="0">
    <table aria-label="${caption}"><thead><tr>${headers.map(t=>`<th scope="col">${t}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r=>`<tr>${r.map((x,i)=>`<td data-label="${headers[i]}">${x}</td>`).join('')}</tr>`).join('')}</tbody>
    </table></div></div>`
}

function compare(v) {
  const energy=key=>v.checks.find(c=>c.key===key).left
  const s=v.components.find(r=>r.key==='total').entropy
  return `<div class="gt-grid">
    <section><h3>H − E ≈ RT</h3>
      <p>总量差 ${concise(energy('total_rt'))} kJ/mol · RT ${concise(v.rt_kj_mol)} kJ/mol</p>
      <small>理想气体，按 ${printed(v.temperature)} K 复算。温度见第 ${v.temperature.line} 行。</small></section>
    <section><h3>H − G ≈ TS</h3>
      <p>总量差 ${concise(energy('total_ts'))} kJ/mol · TS ${concise(v.ts_kj_mol)} kJ/mol</p>
      <small>总熵 S = ${printed(s)} cal/(mol·K)，见第 ${s.line} 行。G = H − TS。</small></section>
  </div>`
}

function checks(v) {
  return `<details id="gt-checks"><summary>复算差值与容许误差 · ${v.checks.length} 项主核查通过</summary>
    <p>差值为左值减右值。核查时按原打印位数考虑舍入误差，单位换算与模型估算另留数值余量。差值的绝对值不超过容许误差才通过。此处为便于阅读缩短显示。</p>
    ${table(['核查项','单位','左值','右值','差值','容许误差','原行号'],v.checks.map(k=>[
      esc(k.label),esc(k.unit),concise(k.left,10),concise(k.right,10),signed(concise(k.delta)),concise(k.tolerance),k.lines.length<=8?k.lines.join('、'):`<details><summary>${k.lines.length} 行</summary>${k.lines.join('、')}</details>`
    ]),'逐项热化学复算')}
    <small>1 Eh 对应 ${v.constants.eh_kj_mol} kJ/mol · 1 kcal = ${v.constants.kcal_kj_mol} kJ · R = ${v.constants.r_j_mol_k} J/(mol·K)</small>
    <small>附加核查随 ZIP 提供，可查看 checks.csv 中的 supplemental 行。</small>
  </details>`
}

function partition(v) {
  return `<details id="gt-components"><summary>热能、恒容热容与熵 · 原表分项</summary>
    <p>原表 E(Thermal) 用 kcal/mol 表示，合计对应 E 的热校正。Cv 是恒容热容，S 是熵，两者均用 cal/(mol·K)。</p>
    ${table(['分项','E(Thermal) / kcal·mol⁻¹','Cv / cal·mol⁻¹·K⁻¹','S / cal·mol⁻¹·K⁻¹','原行号'],v.components.map(k=>[
      components[k.key],printed(k.energy),printed(k.cv),printed(k.entropy),k.line
    ]),'热化学分项原始读数')}
  </details>`
}

export const modeReading=m=>`<strong>振型 ${m.index} · ${esc(m.frequency_printed)} cm⁻¹${m.low?' · 低频':''}</strong> · 频率第 ${m.line} 行
  <small>估算 ZPE ${concise(m.zpe_kj_mol)} kJ/mol · 振动熵 ${concise(m.entropy_j_mol_k)} J/(mol·K)</small>`

function modes(v) {
  const low=v.modes.filter(m=>m.low)
  const entropy=low.reduce((sum,m)=>sum+m.entropy_j_mol_k,0)
  return `<details id="gt-modes"><summary>逐振型贡献 · ${v.mode_count} 个正频率，${v.low_count} 个低频</summary>
    <p>按原波数独立作未缩放的谐振估计。此处振动熵用 J/(mol·K)，注意与原表的 cal 区分。${low.length?`低于 100 cm⁻¹ 的振动熵合计约 ${concise(entropy)} J/(mol·K)。低频可能对柔性转动和数值误差敏感，请回看位移。`:'未见低于 100 cm⁻¹ 的频率。'}</p>
    <div class="row wrap gt-jump"><label>振型 <select id="gt-mode">${v.modes.map(m=>option(m.index,`${m.index}　${m.frequency_printed} cm⁻¹${m.low?' · 低频':''}`)).join('')}</select></label>
      ${!v.example?action('Modes','转到振动页看位移','profile'):''}</div>
    <div id="gt-mode-note" aria-live="polite"></div>
    ${table(['编号','波数 / cm⁻¹','估算 ZPE / kJ·mol⁻¹','估算振动熵 / J·mol⁻¹·K⁻¹','频率行'],v.modes.map(m=>[
      action('Mode',m.index,'','text',`data-mode="${m.index}" aria-controls="gt-mode-note" aria-label="定位振型 ${m.index}"`),esc(m.frequency_printed)+(m.low?' · 低频':''),
      concise(m.zpe_kj_mol),concise(m.entropy_j_mol_k),m.line
    ]),'未缩放谐振估计')}
  </details>`
}

export function thermoViewer(v) {
  return `<div class="stack">
    <div class="gm-source row between wrap">
      <div><div class="row wrap"><span class="badge ${v.synthetic?'amber':'neutral'}">${v.synthetic?'合成示例 · 虚构读数':'外部文件 · 只读'}</span>
        <strong id="gt-heading" tabindex="-1">${esc(v.method)} / ${esc(v.basis)}</strong></div>
        <small>${esc(v.revision)} · ${v.atom_count} 原子 · ${v.linear?'线性':'非线性'} · ${printed(v.temperature)} K · ${printed(v.pressure)} atm · 旋转对称数 ${printed(v.symmetry)}</small>
      </div>
      ${action('Export','查看导出范围','download','text','aria-controls="gt-confirm"')}
      ${action('Clear','换文件或示例','folder')}
    </div>
    ${ledger(v)}
    ${compare(v)}
    <div id="gt-detail">
      ${checks(v)}
      ${partition(v)}
      ${modes(v)}
      <details id="gt-source"><summary>来源、假设与原行号</summary>
        <p>计算路线第 ${v.route_line} 行 · 基组第 ${v.basis_line} 行 · ${esc(v.scf_method)} 能量第 ${v.scf.line} 行 · 电荷 ${v.charge}，多重度 ${v.multiplicity}（第 ${v.charge_line} 行）。</p>
        <p>热化学段从第 ${v.thermo_line} 行开始，温度第 ${v.temperature.line} 行，压力第 ${v.pressure.line} 行，旋转对称数第 ${v.symmetry.line} 行。正常终止第 ${v.termination_line} 行。</p>
        <small>原始字节 SHA-256 · ${v.source_sha256}</small>
        ${warnings(v.warnings)}
      </details>
    </div>
    <small>理想气体、刚性转子与谐振子近似。${v.low_count?`有 ${v.low_count} 个低频，建议复核振动熵与原子位移。`:''}单份输出不能证明极小值、稳定性、活化自由能或溶液平衡。</small>
    <section class="gt-save">
      <label class="check"><input type="checkbox" id="gt-confirm" autocomplete="off">确认导出全部核查表与图，含数值、方法、行号和原件摘要，不含原日志、坐标、路径或文件名。</label>
      <div class="row wrap">${action('Download','下载核查 ZIP','download','primary','disabled')}
        ${action('Cancel','取消下载','','text','hidden')}<small id="gt-save-status" role="status"></small></div>
    </section>
  </div>`
}
