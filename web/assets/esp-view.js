import {btn,esc,warnings,tool} from './ui.js'
import {fieldMethods} from './pyscf-task.js'
import {potential,unit} from './esp-plot.js'

const method=v=>esc(v.method)+' / '+esc(v.basis)
const stateInfo=v=>`${v.atom_count} 个原子 · ${v.electrons} 个电子 · 电荷 ${v.charge>0?'+':''}${v.charge} · 多重度 ${v.multiplicity}`
const stamp=t=>Number.isFinite(Date.parse(t))?new Date(t).toLocaleString('zh-CN'):''
const restriction='电势取决于几何、电子结构模型和选定的表面，不能据此指认原子电荷、反应位点、酸碱性、能垒或溶剂自由能。'
const charged='这是气相 +1 体系。净电荷会影响整体电势，即使所有采样值为正，位置之间仍可有数值差异。'
const iso='ρ = 0.001 e/bohr³'
const quantity='对单位正试探电荷，负势对应较无穷远更低的静电势能，正势对应更高。'

export function espEntry(p,boot) {
  if(!Object.hasOwn(fieldMethods,p.selected_plan_id)) return ''
  const ready=p.plans.find(x=>x.id===p.selected_plan_id)?.ready
  return `<div class="fo-start stack esp-entry">
    <div><h3>分子表面静电势</h3><p>沿等密度面看哪里电势更高或更低。单独计算一次气相整体，提供可旋转的采样点图和 VMD 双场文件。</p></div>
    ${ready?`<div class="row wrap">${btn('espOpen','预览表面静电势','molecule','outline','aria-haspopup="dialog"')}
      <small>${boot.capabilities.pyscf?.available?'预览后单独授权':'未配置 PySCF，可先下载输入'}</small></div>`:
      '<small>需补齐单体系几何和闭壳层电子态。可试「水分子」，选择 HF 或 PBE0。</small>'}
  </div>`
}
export function espHistory(p) {
  const runs=p.esp_runs||[]
  if(!runs.length) return ''
  const row=(h,i)=>`<div class="fo-history row between wrap">
    <div><strong>${method(h)} · ${esc(h.point_count)} 个采样点</strong>
      <small>${esc(stamp(h.created_at))}　·　${esc(h.run_id)}　·　打开时复核本次原件</small></div>
    ${btn('espView','查看静电势图','molecule','outline',`data-i="${i}" aria-haspopup="dialog" aria-label="查看静电势图，第 ${i+1} 次"`)}
  </div>`
  return `<section class="pane" id="esp-history"><h2>分子表面静电势</h2>
    <small>在 ${iso} 面上对照采样值，可导出图、数值与双场 CUBE。</small>
    ${row(runs.at(-1),runs.length-1)}
    ${runs.length>1?`<details><summary>此前记录（${runs.length-1}）</summary>${runs.slice(0,-1).map(row).reverse().join('')}</details>`:''}
  </section>`
}

function provenance(v) {
  return `<details><summary>核对原子编号、坐标与参数</summary>
    <div class="stack esp-info"><p>XYZ 按输入顺序从 1 编号，单位 Å。${stateInfo(v)}。</p>
      <p>${v.atoms.map(a=>esc(a.element+a.index)).join(' · ')}</p>
      <pre>${esc(v.xyz)}</pre>
      <p>${v.reference} · ${v.basis_functions} 个基函数${v.grid_level?' · DFT 积分网格 3 级':''} · SCF 收敛阈值 ${v.conv_tol} Eh · 最多 ${v.max_cycle} 轮</p>
      <p>同盒 49³ 格点，每侧预留约 5.5 bohr，格点避开原子核。<br>原点 XYZ（Å）　${v.grid.origin_angstrom.join(' / ')}<br>步长 XYZ（Å）　${v.grid.step_angstrom.join(' / ')}</p>
      <small>SHA-256<br>原始输入　${v.source_sha256}<br>几何　${v.geometry_sha256}<br>任务输入　${v.input_sha256}${v.cube_sha256?`<br>密度 CUBE　${esc(v.cube_sha256['density.cube'])}<br>电势 CUBE　${esc(v.cube_sha256['potential.cube'])}`:''}</small>
    </div></details>`
}
export function preview(v) {
  return `<div class="stack">
    <div><h3>${method(v)} · 固定输入几何</h3>
      <p>${stateInfo(v)}</p><small>输入顺序　${v.atoms.map(a=>esc(a.element+a.index)).join('　')}</small>
      <small>${v.method==='HF'?'最小基组适合快速教学，未计电子相关，数值仅作初步比较。':'混合泛函与极化双ζ基组兼顾成本和空间分布，未加额外弥散函数，远端电子密度仍有基组误差。'}</small></div>
    <div class="esp-brief"><strong>一次气相 ${v.reference} 自洽场计算</strong>
      <p>同一密度矩阵生成 49³ 同格点的电子密度与静电势。核电势减去电子贡献，无穷远为零，在 ${iso} 面上读取 V（${unit}）。</p>
      <small>不改变几何，不复用旧单点。${v.fragment_count?'只计算完整体系，不分片或做反平衡校正。':''}${v.charge?charged:''}</small></div>
    ${provenance(v)}
    <div><strong>本机 PySCF ${v.pyscf_version} · ${v.threads} 线程 · 内存参数 ${v.max_memory_mb} MB · 上限 ${v.timeout_seconds} 秒</strong>
      <small>${v.available?'启动时核对版本。':'未配置可用引擎，仍可下载计算输入。'} ${esc(v.detail)}</small></div>
    <details><summary>可用范围、文件与限制</summary>
      <p>仅限非周期单体系、闭壳层 H/C/N/O/F 中性分子或专项单锂 +1，2–80 个电子，最多 ${v.method==='HF'?12:24} 个原子。每个方案最多保留 8 次，受项目剩余空间限制。</p>
      <p>成功后提供密度与电势 CUBE、采样 CSV、图和 VMD 脚本。${restriction}</p>
      ${warnings(v.limitations)}</details>
    <small>输入 ZIP 含结构和参数。请核对构型、电子态和分享范围，不会启动外部查看器。</small>
    ${v.available?'<label class="check"><input type="checkbox" id="esp-consent">我已核对输入，仅允许本机 PySCF 运行本次静电势计算并单独保存结果。</label>':''}
    <div class="row between wrap">${btn('espSave','下载输入 ZIP','download','outline','data-format="inputs"')}
      ${v.available?btn('espRun','计算表面静电势','play','primary','disabled'):btn('close','关闭','','outline')}</div>
  </div>`
}

export function summary(v,below=v.below_scale,above=v.above_scale) {
  const {minimum_au:lo,maximum_au:hi}=v
  const signs=lo<0&&hi>0?'有正势和负势':lo===0&&hi===0?'数值均为零':lo>=0?(lo>0?'均为正势':'未见负势'):(hi<0?'均为负势':'未见正势')
  const clipped=above+below
  return `本次 ${v.point_count} 个采样点${signs}。${clipped?
    `其中 ${below} 点低于色阶下限、${above} 点高于上限，仅颜色饱和，读数保留原值。`:'所有采样值均在色阶内。'}`
}
function peak(v,which,title) {
  const index=v[which+'_index'],p=v.points[index]
  return btn('espPeak',`<span>${title} · #${index+1}</span><strong>${potential(p[3])} ${unit}</strong>`,
    '','outline',`data-point="${index}" aria-label="定位采样${title}，点号 ${index+1}，${potential(p[3])} ${unit}"`)
}
export function viewer(s) {
  const v=s.data
  return `<div class="stack" id="esp-view">
    <div class="row between wrap"><div><strong>${method(v)} · ${iso}</strong>
      <small>运行 ${v.run_id} · PySCF ${v.pyscf_version} · 气相定构型 · 电荷 ${v.charge?'+1':'0'}</small></div>
      ${btn('espFiles','保存与 VMD','download','text')}</div>
    <div class="esp-grid">
      <div>
        <div class="esp-mobile-value" aria-hidden="true"></div>
        <div id="esp-board">
          <canvas id="esp-map" tabindex="0" role="img" aria-label="静电势三维采样点图，方向键旋转，Home 复位" aria-describedby="esp-guide esp-reading">从右侧或下方按点号查阅坐标与静电势。</canvas>
          <div class="esp-legend"><span id="esp-low">−0.05　负势</span><span>0 ${unit}</span><span id="esp-high">正势　+0.05</span></div>
        </div>
        <div class="esp-tools"><div class="row" role="group" aria-label="投影视角">
          ${['iso','XY','XZ','YZ'].map((key,i)=>btn('espPlane',i?key:'复位',i?'':'reset','outline',`data-view="${key}" aria-pressed="${!i}"`)).join('')}
        </div><label class="check"><input type="checkbox" id="esp-labels" checked>原子编号</label>
          <label class="check"><input type="checkbox" id="esp-fine">细点</label></div>
        <small id="esp-guide">拖动或方向键旋转，Home 复位。点按图面读取前方采样点，也可按点号或 Page Up / Down 逐个核对。</small>
      </div>
      <div class="esp-side">
        <div class="esp-peaks">${peak(v,'minimum','最小值')}${peak(v,'maximum','最大值')}</div>
        <div class="esp-readout"><div class="esp-number">
          <label for="esp-index">点号</label>${tool('espPrev','上一点','back')}
          <input id="esp-index" type="number" min="1" max="${v.point_count}" step="1" inputmode="numeric" value="${s.selected+1}">
          ${tool('espNext','下一点','next')}
          ${btn('espFace','朝前','eye','text','title="让所选点朝向观察者，投影仍可能重叠" aria-label="转到所选点朝前的视角"')}</div>
          <div role="status" id="esp-reading"></div>
          <small id="esp-overlap"></small>
        </div>
        <div class="esp-summary">${v.charge?'<label class="check"><input type="checkbox" id="esp-wide-scale">改看 ±0.60 Eh/e，区分同号高值</label>':''}<p id="esp-summary">${summary(v)}</p>${v.charge?`<p>${charged}</p>`:''}
          <small>${quantity} 只比较采样值，未确定连续表面的极值。</small></div>
      </div>
    </div>
    <details><summary>精确读数、投影与插值方式</summary>
      <div id="esp-exact"></div>
      <p>点号从 1 开始，与 CSV 同序。若出现并列极值，按钮定位首个对应点。只取密度跨越阈值的 X、Y、Z 格边，线性内插坐标和电势。图为正交投影，圆点大小只为便于观察，非面积权重。编号标签为原子核投影，不在等密度面上。遮挡时可切换视角。</p>
      <p>红色为负势，白色近零，蓝色为正势。零点在无穷远，默认固定色阶 ±0.05 ${unit}。${v.charge?'可另选 ±0.60 Eh/e 色阶，仅改变颜色映射。':''}点间没有额外计算。构型、基组、离散步长和密度阈值均可影响读数。</p>
    </details>
    <details><summary>收敛与解释边界</summary>
      <p>${v.reference} 经 ${v.iterations} 轮收敛 · 总能量 ${v.energy_hartree} Eh · Tr(DS) = ${v.trace_ds}，预期 ${v.electrons} 个电子。盒子边界最大密度 ${potential(v.boundary_max_density)} e/bohr³。</p>
      <p>${restriction}</p>
      <small>MolWeave ${esc(v.producer_version)} · NumPy ${esc(v.versions.numpy)} · Python ${esc(v.versions.python)}</small>
      ${warnings(v.warnings)}</details>
    ${provenance(v)}
    <div class="esp-footer">
      <div class="row between wrap"><strong>保存本次结果</strong>
        <div class="row wrap">${btn('espSave','当前视角 PNG','download','outline','data-format="png"')}
        ${btn('espSave','双场与数据 ZIP','download','primary','data-format="download"')}</div></div>
      <small>图片显示当前点号和视角。ZIP 含坐标、两份 CUBE、逐点 CSV 与 VMD 脚本，分享前请检查。不自动调用 VMD。</small>
      <details><summary>在 VMD 里查看同一批数据</summary>
        <p>将可信包完整解压到单独目录，核读后按包内说明手动运行 view.tcl。它会改变 VMD 的全局色阶。</p>
        <p>也可将 density.cube、potential.cube 依次载入同一分子。用数据 0 画 0.001 等密度面，用数据 1 做 Volume 着色，色表 RWB，范围 −0.05 至 +0.05。三角化与光照会影响观感，数值请核对 surface.csv。</p>
      </details>
    </div>
  </div>`
}
