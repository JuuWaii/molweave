import { btn, esc } from './ui.js'
import { waveNumber } from './vibrations.js'

export function form(r) {
  const hint=r.linear?'线性分子只可填 1 或 2。':'正整数 1–120。'
  return `<section id="xt" class="stack"><div id="xt-main" class="stack">
    <div>
      <h3>GFN2-xTB · ${r.linear?'线性':'非线性'} · ${r.atom_count} 原子 · ${r.mode_count} 振型</h3>
      <small>精细松弛末态 · 频率记录 ${esc(r.run_id)} · ${esc(r.recorded_at)}<br>
        热校正只读取原件，使用原始质量和全部振型。PBE0 单点需另行授权。</small>
    </div>
    <div>${btn('xtbRefineHistory','两点复核记录','history','text')} <small>当前频率的 PBE0 历史</small></div>
    <div id="xp" hidden></div>
    <div id="xt-conditions" class="stack">
      <div class="xt-fields">
        <label>温度 T（K）<input type="number" id="xt-t" required value="298.15" min="1" max="5000" step="any" inputmode="decimal"></label>
        <label>分压 p（kPa）<input type="number" id="xt-p" required value="101.325" min="0.001" max="10000" step="any" inputmode="decimal" aria-describedby="xt-p-help"></label>
        <label><span id="xt-s-label">外部转动对称数 σ</span><input type="number" id="xt-sigma" required min="1" max="${r.linear?2:120}" step="1" inputmode="numeric" placeholder="请核实后填写" aria-describedby="xt-s-help"></label>
        <label id="xp-b-label" hidden>B 的转动对称数 σ<input type="number" id="xp-sigma" min="1" max="120" step="1" inputmode="numeric" placeholder="选 B 后填写" aria-describedby="xt-s-help" disabled></label>
      </div>
      <small id="xt-p-help">1 atm = 101.325 kPa，1 bar = 100 kPa。此温度用于气相热运动，与 tblite 电子占据展宽分开。</small>
      <small id="xt-s-help"><span id="xt-s-range">${hint}</span>σ 计入使分子与自身重合的不同正旋转（含恒等），只允许相同原子互换。请按实际对称性核实，不能按原子数猜。常见示例有 CO（1）、CO₂（2）、弯曲 H₂O（2）、锥形 NH₃（3）。</small>
    </div>
    ${r.negative_count||r.uncertain_count?'<p class="xt-risk">这份记录有负频或待复核项。核对后可查具体振型，不给出热化学总量。</p>':''}
    <div class="row wrap">
      ${btn('xtbThermoPreview','核对热校正','profile','primary','disabled')}
      ${btn('xtbPairOpen','比较另一份','swap','outline','aria-controls="xp"')}
      ${btn('xtbPairPreview','对照 B − A','profile','primary','hidden disabled')}
      <small id="xt-status" role="status">请先填写 σ。</small>
    </div>
    <div id="xt-result" class="stack" aria-busy="false"></div>
    <small>仅供普通气相分子的粗筛。假设理想气体、闭壳层非简并基态、高温刚性转子和未缩放谐振子（RRHO）。
      不套用 xTB 命令行的低频修正，不等同于 Gaussian 输出。不能据此判定稳定性、溶液性质、自旋态、反应速率或丰度。</small>
  </div><section id="xb" class="stack" hidden></section></section>`
}
const number=n=>n===0?'0':Math.abs(n)<.00001||Math.abs(n)>=1e6?n.toExponential(5):n.toFixed(6)
const cell=(n,name='')=>`<td data-name="${name}" title="${n}">${number(n)}</td>`
const list=a=>a.length?`<ul class="xt-risk">${a.map(s=>`<li>${esc(s)}</li>`).join('')}</ul>`:''
const table=(name,heads,rows)=>`<div class="table-scroll comparison-table" role="region" aria-label="${name}" tabindex="0">
  <table><thead><tr>${heads.map(h=>`<th scope="col">${h}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>
</div>`

function balance({totals:t,components}) {
  const scale=Math.max(1,...components.map(x=>Math.abs(x.s_j_mol_k)))
  const rows=components.map(c=>`<tr><th scope="row">${esc(c.label)}</th>${cell(c.zpe_kj_mol)}${cell(c.u_kj_mol)}${cell(c.h_kj_mol)}${cell(c.g_kj_mol)}${cell(c.s_j_mol_k)}</tr>`).join('')
  const values=[['零点能 ZPE',t.zpe_kj_mol],['内能 U',t.u_kj_mol],['焓 H',t.h_kj_mol],['吉布斯能 G',t.g_kj_mol]]
  return `<div class="xt-values">
    ${[...values,['熵 S',t.s_j_mol_k]].map(([label,n],i)=>`<div><small>${label}</small><strong>${number(n)}</strong><small>${i===4?'J/(mol·K)':'kJ/mol'}</small></div>`).join('')}
  </div>
  <p>U、H、G 都是相对模型能量的校正，已含一次 ZPE，不要再加。H − U = RT，G = H − TS，计算 TS 时要把 J 换算为 kJ。GFN2-xTB 的归档基准仅为模型能量。</p>
  <details>
    <summary>熵从哪里来 · 校正分项</summary>
    <small>熵 S（J/(mol·K)），条长按本次各项绝对值中最大的一项缩放，符号见读数。</small>
    ${components.map(c=>`<div class="xt-bar"><span>${esc(c.label)}</span><meter aria-hidden="true" min="0" max="${scale}" value="${Math.abs(c.s_j_mol_k)}"></meter><span>${number(c.s_j_mol_k)}</span></div>`).join('')}
    <small>ZPE、U、H、G 用 kJ/mol，S 用 J/(mol·K)。</small>
    ${table('各项热校正与熵',['分项','ZPE','U','H','G','S'],rows)}
  </details>`
}
// Do not round a blocked low frequency up to 100.00.
const wave=f=>f<100&&f>=99.995?String(f):waveNumber(f)
export function modeRows(v,id='xt-modes') {
  const heads=['序号','主波数','对照波数',...(v.ready?['ZPE','振动熵 S']:['核对提示'])]
  const rows=v.modes.map(m=>`<tr><th scope="row">${m.index}</th>
    <td title="${m.frequency_cm1}">${wave(m.frequency_cm1)}</td>
    <td title="${m.check_frequency_cm1}">${wave(m.check_frequency_cm1)}</td>
    ${v.ready?cell(m.zpe_kj_mol,'ZPE')+cell(m.s_j_mol_k,'振动熵 S'):`<td class="xt-issues" data-name="核对提示">${esc(m.issues.join(' · ')||'—')}</td>`}</tr>`).join('')
  return `<details class="xt-modes" id="${id}" ${v.ready?'':'open'}>
    <summary>双步长核对 · ${v.modes.length} 个振型</summary>
    <small>波数 cm⁻¹ · 主步长 0.005 Å，对照 0.010 Å。按各自波数排序，同序未必是同一振型。
      ${v.ready?'按主步长给出 ZPE（kJ/mol）和振动熵 S（J/(mol·K)）。':'任一档出现低正频（低于 100 cm⁻¹）时熵对波数很敏感。虚频、零频或步长不可靠也会阻断。请回到频率记录查看位移，核对精细松弛和结构，不删模、不取绝对值或抬高低频。'}</small>
    ${table('振型对照表',heads,rows)}
  </details>`
}
export function report(v) {
  const {source:r,conditions:q}=v
  return `<h3 tabindex="-1">${v.ready?'气相热校正与熵':'仅显示诊断 · 无总量'} · ${q.temperature_k} K · ${q.pressure_kpa} kPa（${q.pressure_pa} Pa） · σ = ${q.symmetry_number}</h3>
    ${list(v.blockers)}${list(v.warnings)}
    ${v.ready?balance(v):''}
    ${modeRows(v)}
    <details id="xt-source">
      <summary>质量、转动与原件依据</summary>
      <p>总质量 ${v.mass_amu} u · 惯量主值（u·Å²）${v.moments_amu_angstrom2.join('、')}<br>
        ${v.linear?'两横轴平均惯量对应的转动温度':'三轴转动温度'}（K）${v.rotational_temperatures_k.join('、')||'—'}</p>
      <p>归档 GFN2-xTB 模型能量 ${r.energy_eh} Eh（tblite ${esc(r.tblite_version)}，电子占据展宽 ${r.electronic_temperature_k} K）。不能当作严格的零温从头算电子能或实验标准生成量。</p>
      <small>原版本 ${esc(r.source_version)} · 频率 ${esc(r.run_id)} · ${esc(r.recorded_at)}<br>
        来源松弛 ${esc(r.source_run_id)} · ${esc(r.relaxation_recorded_at)}<br>
        末态 SHA-256 <code>${r.geometry_sha256}</code><br>原件联合摘要 SHA-256 <code>${r.source_sha256}</code></small>
      ${table('原子质量表',['编号','元素','原始质量（u）'],v.atoms.map(a=>`<tr><th scope="row">${a.index}</th><td>${esc(a.element)}</td><td>${a.mass_amu}</td></tr>`).join(''))}
    </details>
    ${v.ready?`<div id="xt-save" class="stack">
      <label class="check"><input id="xt-confirm" type="checkbox">我确认保存含末态坐标、质量、频率、运行标识与摘要的报告，仅向获准人员分享。</label>
      <div class="row wrap">${btn('xtbThermoDownload','下载报告 ZIP','download','outline','disabled')}
        <small>离线 HTML、JSON、CSV 和校验 · 10 分钟内限一次</small></div>
    </div>`:''}`
}
