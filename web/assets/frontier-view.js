import { btn, esc, option, warnings } from './ui.js'
import { energy, fmt, symbol, unit, planeName } from './frontier-plot.js'

export const methods={'hf-sto3g':['HF','STO-3G'],'pbe0-svp':['PBE0','def2-SVP'],'li-pbe0-svp':['PBE0','def2-SVP']}
const limit='轨道正负表示相位，整体符号可翻转，不能据此判断电荷或电子密度。简并或近简并时，轨道混合可改变单条轨道的形状。'
const gapNote='HOMO–LUMO 间隔不能直接当成吸收能或实验带隙，也不能单独判断反应性或机理。'
const basisNote='有限基组缺少额外弥散函数，虚轨道可能对基组敏感。盒子边界会截去向外延伸的部分，边缘仍有明显振幅时尤其要谨慎。'
const hint='可试「水分子」示例，选 HF/STO-3G 或 PBE0/def2-SVP。'
const fromDate=t=>Number.isFinite(Date.parse(t))?new Date(t).toLocaleString('zh-CN'):''
const method=v=>esc(v.method)+' / '+esc(v.basis)

export function frontierEntry(p,boot) {
  if(!Object.hasOwn(methods,p.selected_plan_id)) return ''
  const ready=p.plans.find(x=>x.id===p.selected_plan_id)?.ready
  return `<div class="fo-start stack">
    <div><h3>前线轨道对照</h3>
      <p>在同一截面比较 HOMO 与 LUMO，可下载 CUBE 与 VMD 脚本。单独计算一次气相整体，不复用普通单点。</p>
    </div>
    ${ready?`<div class="row wrap">${btn('frontierOpen','预览前线轨道对照','orbit','outline')}
      <small>${boot.capabilities.pyscf?.available?'预览后另行授权':'未配置 PySCF，仍可下载输入'}</small></div>`:
      `<small>需先补齐闭壳层单体系的结构和电子态。${hint}</small>`}
  </div>`
}
export function frontierHistory(p) {
  const runs=p.frontier_runs||[]
  if(!runs.length) return ''
  const row=(h,i)=>`<div class="fo-history row between wrap">
    <div><strong>${method(h)}　·　HOMO #${esc(h.homo)} / LUMO #${esc(h.lumo)}</strong>
      <small>${esc(fromDate(h.created_at))}　·　${esc(h.run_id)}　·　打开时复核原件</small></div>
    ${btn('frontierView','对照轨道','orbit','outline',`data-i="${i}" aria-label="对照轨道，第 ${i+1} 次"`)}
  </div>`
  return `<section class="pane" id="fo-history"><h2>前线轨道对照</h2>
    <small>可在同一格点读值、保存图或下载 CUBE。${gapNote}</small>
    ${row(runs.at(-1),runs.length-1)}
    ${runs.length>1?`<details><summary>此前记录（${runs.length-1}）</summary>${runs.slice(0,-1).map(row).reverse().join('')}</details>`:''}
  </section>`
}
const gridInfo=v=>`同盒 49³ 格点 · 每侧延伸 ${v.grid.margin_bohr} bohr · XYZ 步长 ${v.grid.step_angstrom.map(fmt).join(' / ')} Å`
const stateInfo=v=>`${v.atom_count} 个原子　·　${v.electrons} 个电子　·　电荷 ${v.charge>0?'+':''}${v.charge}　·　多重度 ${v.multiplicity}`
const params=v=>`${v.reference}${v.grid_level?' · 积分网格 '+v.grid_level+' 级':''} · SCF 收敛阈值 ${v.conv_tol} Eh · 最多 ${v.max_cycle} 轮`
function provenance(v) {
  return `<details><summary>输入坐标、网格与 SHA-256</summary><div class="stack fo-info">
    <p>${stateInfo(v)}<br>${params(v)}<br>${gridInfo(v)}<br>格点起点 XYZ（Å）　${v.grid.origin_angstrom.join(' / ')}</p>
    <pre>${esc(v.xyz)}</pre>
    <small>几何　${v.geometry_sha256}<br>输入　${v.input_sha256}
    ${(v.orbitals||[]).map(o=>`<br>${symbol(o)} CUBE　${o.cube_sha256}`).join('')}</small>
  </div></details>`
}

export function preview(v) {
  return `<div class="stack">
    <div><h3>${method(v)} · 固定输入几何</h3>
      <p>${stateInfo(v)}</p><small>${params(v)}</small></div>
    <div class="fo-brief"><strong>一次气相 SCF，最多四条轨道</strong>
      <p>对整个体系计算一次${v.fragment_count?'，不分片、不做反平衡校正':''}。用同一组系数输出最高占据轨道 HOMO、最低未占据轨道 LUMO，及存在的 HOMO−1 和 LUMO+1。</p>
      <small>${gridInfo(v)}</small></div>
    ${provenance(v)}
    <div><strong>本机 PySCF ${esc(v.pyscf_version)}　·　${v.threads} 线程　·　内存参数 ${v.max_memory_mb} MB　·　上限 ${v.timeout_seconds} 秒</strong>
      <small>${v.available?'入口已配置，执行时核对版本。':'当前无法运行，可先下载输入。'} ${esc(v.detail)}</small></div>
    <details><summary>适用范围与读图限制</summary>
      <p>仅支持非周期闭壳层单体系，普通中性 H/C/N/O/F 或专项单锂 +1。2–24 个原子（HF 最多 12），至多 80 个电子。${hint}</p>
      <p></p>${warnings(v.limitations.length?v.limitations:[limit,basisNote,gapNote])}</details>
    <small>下载包含坐标与参数。预览与授权仅限这次输入，改变方案后需重新核对。</small>
    ${v.available?`<label class="check"><input type="checkbox" id="fo-consent">我已核对结构和电子态，允许本机仅运行本次 PySCF 前线轨道对照，独立保存结果。</label>`:''}
    <div class="row between wrap">${btn('frontierSave','下载输入 ZIP','download','outline','data-format="inputs"')}
      ${v.available?btn('frontierRun','运行前线轨道对照','play','primary','disabled'):btn('close','关闭','','outline')}</div>
  </div>`
}

function pane(key,s) {
  return `<div class="fo-field"><div class="fo-name row between wrap">
    <label class="row">${key.toUpperCase()}<select id="fo-${key}" aria-label="轨道 ${key.toUpperCase()}">
    ${Array.from(s.map.values(),o=>option(o.index,`#${o.index} ${symbol(o)}`,s[key].index)).join('')}</select></label>
    <div id="fo-energy-${key}"></div></div>
    <canvas id="fo-plane-${key}" role="img" aria-describedby="fo-guide fo-readout" tabindex="0" width="960" height="701">选择格点核对有符号轨道振幅</canvas>
    <output id="fo-val-${key}"></output></div>`
}

export function viewer(s) {
  const v=s.data
  return `<div id="fo-view" class="stack">
    <div class="row between wrap">
      <div><strong>${method(v)} · PySCF ${esc(v.pyscf_version)}</strong>
        <small>${v.run_id}　·　气相 ${v.reference}　·　${v.cycles} 轮收敛</small></div>
      <div><strong>HOMO–LUMO 间隔　${energy(v.gap_ev)} eV</strong>
        <small>#${v.lumo} − #${v.homo}　·　${v.gap_eh.toPrecision(7)} Eh　·　固定差值，不随 A / B 选图改变</small></div>
      ${btn('frontierFiles','保存与 VMD','download','text')}
    </div>
    <div class="fo-tools">
      <div class="row" role="group" aria-label="切片平面">${['z','y','x'].map(axis=>btn('frontierAxis',planeName(axis),'','outline',`data-axis="${axis}" aria-pressed="${s.axis===axis}"`)).join('')}</div>
      <label for="fo-slice" id="fo-layer"></label>
      <input type="range" id="fo-slice" min="1" max="49" step="1" value="1">
      ${btn('frontierStrong','定位强信号层','profile','text')}
    </div>
    <div class="fo-pair">${pane('a',s)}${pane('b',s)}</div>
    <div class="fo-scale"><span id="fo-neg"></span><canvas width="401" height="14" aria-hidden="true" id="fo-color"></canvas><span id="fo-pos"></span></div>
    <small class="fo-note">中点 0　·　共用色阶 ${unit}　·　蓝负橙正表示相位，整体正负号可翻转</small>
    <div class="fo-brief"><div class="row between wrap">
      <div id="fo-readout" role="status" aria-atomic="true"></div>
      <label class="row">定位原子<select id="fo-atom">${option('','最近格点','')}
        ${v.atoms.map(a=>option(a.index,a.element+a.index)).join('')}</select></label>
    </div><small id="fo-guide">点按任一图联动取值。聚焦图后用方向键移动，Page Up / Down 换层。实圈为距切面半层内的原子，虚圈为其他原子投影。<span id="fo-omit"></span></small></div>
    <div class="row wrap between">
      <label class="check"><input type="checkbox" id="fo-atoms" checked>显示原子投影</label>
      <label class="check"><input type="checkbox" id="fo-full">锁定两轨道全盒色阶</label>
      ${btn('frontierSwap','交换 A / B','swap','text')}
    </div>
    <small>${limit}${gapNote}${basisNote}</small>
    ${warnings(v.warnings)}
    <details id="fo-levels"><summary>全部 ${v.levels.length} 个能级与 SCF 总能量</summary>
      <p>固定几何 SCF 总能量（含核排斥） ${v.total_energy_eh} Eh。轨道从 1 开始编号，可选图的轨道附有标签。</p>
      <div class="fo-table">${v.levels.map(o=>`<div>
        <strong>#${o.index} ${s.map.has(o.index)?symbol(s.map.get(o.index)):''}</strong><span>占据 ${o.occupation}</span>
        <span title="${o.energy_eh}">${o.energy_eh.toPrecision(8)} Eh</span><span title="${o.energy_ev}">${o.energy_ev.toPrecision(8)} eV</span></div>`).join('')}</div>
    </details>
    <details><summary>原子编号、截面位置与色阶</summary>
      <p>当前层从 1 起编号。每个圈按原子 XYZ 投影，层距为原子在法向坐标减去切片位置。定位取最近格点，不插值。</p>
      <div id="fo-offsets" class="fo-table"></div>
      <p>画面平滑显示，读数取原始 CUBE 格点。两图共用 ± 截面最大绝对振幅，色阶下限为两份全盒峰值的 2%，避免放大节点与边缘噪声。颜色按绝对值开平方映射。锁定全盒色阶可跨层对照。</p>
      <p>「定位强信号层」在当前轴上挑选两轨道截面振幅平方和乘积最大的层，便于避开节点面，不代表存在轨道重叠或相互作用。切换轨道时保留层位，若选中对侧轨道则互换。</p>
    </details>
    ${provenance(v)}
    <div class="fo-footer stack"><div class="row wrap between">
      ${btn('frontierSave','双图 PNG','download','outline','data-format="png"')}
      ${btn('frontierSave','当前层 CSV','download','outline','data-format="csv"')}
      ${btn('frontierSave','CUBE 与 VMD · ZIP','download','primary','data-format="download"')}
    </div><small>每次保存先核验原件。PNG 和 CSV 使用当前 A / B，ZIP 提供本次全部轨道的原始 CUBE、坐标、能级与复核材料，含固定的 HOMO / LUMO 示意图和 view.vmd。解压后先检查脚本，再按包内说明在 VMD 手动打开。分享前请核对结构与计算信息。</small></div>
  </div>`
}
