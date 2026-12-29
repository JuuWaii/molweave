// The service supplies physical derivatives, groups, and display-only
// displacements separately. Never infer an intensity from a plotted vector.
import { btn, esc, option, tool, warnings } from './ui.js'
import { sceneHTML } from './scene.js'
import { waveNumber } from './vibrations.js'

export const number=n=>n===0?'0':Math.abs(n)<.0001||Math.abs(n)>=10000?n.toExponential(4):String(+n.toPrecision(6))
const strength=n=>`<span title="${n}">${number(n)}</span>`
const wave=n=>`<span title="${n} cm⁻¹">${waveNumber(n)}</span>`
const height=g=>g.relative===null?'未归一化':number(g.relative)
const groupTitle=g=>`峰组 ${g.index} · ${waveNumber(g.frequency_cm1)} cm⁻¹ · ${g.relative===null?'不归一化':'相对值 '+height(g)}`
const flags=m=>[m.frequency_cm1<0?'虚频':m.frequency_cm1===0?'零频':'',Math.abs(m.frequency_cm1)<100?'低频':''].filter(Boolean).join(' · ')
export const groupAt=(s,m)=>m.group_index===null?null:s.groups[m.group_index-1]
export function initialMode(s) {
  const g=s.groups.find(g=>g.relative===100)??s.groups[0]
  return g?.mode_indices[0]??1
}
// Horizontal zoom keeps the entire stencil's reference. Wavenumbers decrease
// left to right. Unresolved/suppressed members retain their true group position.
export function plotRange(s,current,zoom) {
  const limit=Math.max(100,Math.ceil(Math.max(0,s.modes.at(-1).frequency_cm1)*1.05/100)*100)
  const span=limit/zoom
  const center=current?.frequency_cm1??limit/2
  const left=Math.max(span,Math.min(limit,center+span/2))
  return {left,right:left-span,span}
}
// A display aid only. Preserve both group centers and the full-scale reference.
export function closePair(s,current,range) {
  const pairs=[]
  for(let i=1;i<s.groups.length;i++) {
    const a=s.groups[i-1],b=s.groups[i],gap=b.frequency_cm1-a.frequency_cm1
    if(a.frequency_cm1>=range.right&&b.frequency_cm1<=range.left&&gap<range.span*.03)
      pairs.push({a,b,gap})
  }
  return pairs.find(({a,b})=>current===a||current===b)??pairs[0]
}
const pos=(range,value)=>100*(range.left-value)/range.span
export function nearestGroup(s,range,fraction) {
  const f=range.left-fraction*range.span
  let selected
  for(const g of s.groups) {
    if(g.frequency_cm1<range.right||g.frequency_cm1>range.left) continue
    if(!selected||Math.abs(g.frequency_cm1-f)<Math.abs(selected.frequency_cm1-f)) selected=g
  }
  return selected
}
export function plot(s,current,range) {
  if(!s.groups.length) return '<div class="ir-none">没有正实波数，请检查下方逐振型表。</div>'
  const off=s.max_strength_e2_u===null
  const grid=off?'<div class="ir-none">此步长不归一化。<br>空心圆只标位置，原值见表。</div>':
    [0,25,50,75,100].map(y=>`<span class="ir-gridline" style="bottom:${y}%"><b>${y}</b></span>`).join('')
  const ticks=Array.from({length:5},(_,i)=>{
    const x=range.left-range.span*i/4
    return `<span class="ir-tick" style="left:${i*25}%">${Number(x.toFixed(range.span<20?2:1))}</span>`
  }).join('')
  const sticks=s.groups.filter(g=>g.frequency_cm1>=range.right&&g.frequency_cm1<=range.left).map(g=>{
    const x=pos(range,g.frequency_cm1)
    const css=g.relative===null?'ir-muted':'ir-stick'
    return `<span class="${css}${g===current?' ir-active':''}" data-group="${g.index}"
      title="${groupTitle(g)}" style="left:${x}%;${g.relative===null?'':`height:${g.relative}%`}"></span>`
  }).join('')
  const pointer=current?`<span class="ir-pointer" style="left:${pos(range,current.frequency_cm1)}%"><b>组 ${current.index}</b></span>`:''
  return `<div aria-hidden="true">${grid}${ticks}${pointer}${sticks}</div>`
}

function steps(v) {
  return v.stencils.map((s,i)=>btn('infraredStep',`${i?'复核步长':'主步长'} ${s.step_angstrom.toFixed(3)} Å`,'','',
    `data-step="${i}" aria-pressed="${!i}"`)).join('')
}
export function reader(v) {
  const negative=v.stencils.some(s=>s.negative_count)
  const blocked=v.normalization_blocked
  return `<div class="row wrap between ir-header">
      <div><h3>GFN2-xTB · 气相谐振</h3>
        <small>${v.linear?'线性':'非线性'} · ${v.atom_count} 个原子 · 电荷 ${v.charge} e · ${v.mode_count} 个振型${v.charge?' · 固定原点':''}</small></div>
      <div class="ir-switch" role="group" aria-label="切换中心差分步长">${steps(v)}</div>
    </div>
    ${negative?'<p class="ir-alert">至少一套步长有虚频。本次谱只供诊断，请复查松弛和局部曲率。</p>':''}
    ${blocked?'<p class="ir-alert">两套步长的总偶极导数差异较大或只有一套超过基础显示限。两套均只读原值，暂不比较相对棒高。</p>':''}
    <div class="ir-layout">
      <section class="ir-chart">
        <div class="row between wrap">
          <strong id="ir-title">相对棒高</strong>
          <div class="row ir-zoom">
            ${tool('infraredZoomOut','缩小波数轴','minus')}<span id="ir-factor">1×</span>
            ${tool('infraredZoomIn','放大当前峰组附近的波数轴','plus')}
            ${btn('infraredReset','全谱','','text')}
          </div>
        </div>
        <div class="ir-plot-wrap">
          <div id="ir-track" aria-label="选择峰组，波数从左向右递减" aria-describedby="ir-instruction"></div>
          <small>波数 / cm⁻¹</small>
        </div>
        <small id="ir-instruction">点峰或用 ← → 读组。空心圆仅标位置，横向放大保留全谱参照。</small>
        <div id="ir-close" hidden>${btn('infraredPair','放大相邻峰组','','text')}</div>
        <div id="ir-reading" aria-live="polite" aria-atomic="true"></div>
        <div id="ir-summary"></div>
      </section>
      <section class="ir-view">
        <div class="row ir-nav">
          ${tool('infraredPrev','本步长上一振型','back')}
          <select id="ir-mode" aria-label="本步长的振型与波数"></select>
          ${tool('infraredNext','本步长下一振型','next')}
        </div>
        <div id="ir-structure">${sceneHTML()}</div>
        <div class="row ir-move">
          ${btn('infraredPlay','播放','play','outline','aria-pressed="false"')}
          <label><input id="ir-frame" type="range" min="0" max="20" value="10" step="1" aria-label="示意位移">
            <span class="row between"><span>负向</span><span id="ir-frame-label">中心</span><span>正向</span></span>
          </label>${btn('infraredCenter','复位','','text')}
        </div>
        <small>标圈为最大相对位移原子。两端最大位移 0.10 Å，速度和幅度仅供示意，与棒高无关。</small>
      </section>
    </div>
    <div class="ir-delivery">
      <div><strong>核对两套步长</strong><small>独立分组、各自归一，同序不保证是同一振型。ZIP 含结构、原始偶极与梯度、谱图、数表及校验，请确认可分享。</small></div>
      ${btn('infraredDownload','下载红外 ZIP','download','primary')}
    </div>
    <details class="ir-table"><summary>逐振型与峰组原值 <span id="ir-table-step"></span></summary>
      <div id="ir-rows"></div>
    </details>
    <details class="ir-proof"><summary>计算依据、归一化和局限</summary>
      <p>每个步长单独沿固定笛卡尔坐标做分子总偶极的正负位移中心差分，经质量加权、去平移和转动后投影到简正坐标 Q。X、Y、Z 是原始坐标轴方向的 ∂μ/∂Q 分量，单位 e/√u。旋转画面不改变这些轴。振型反向会令三个分量同时反号，平方和 S 不变。</p>
      <p>仅将正实波数升序分组，从组内最低波数起，跨度不超过 ${v.group_tolerance_cm1} cm⁻¹。棒位是算术中心，组强度为组内 S 之和。简并或近简并时，方向和单个分量可能随子空间选取改变，优先比较组和。</p>
      <p>每套以有效最大组和为 100。基础显示限为 ${number(v.base_floor_e2_u)} e²/u，用于抑制数值噪声。若仅一套超过该限，或把两套偶极导数矩阵投影到同一主振动基后，差的 Frobenius 范数超过两套中较小范数的一半，两套均不归一化。</p>
      <p>两套范数为 ${v.derivative_norms_e_sqrt_u.map(number).join('、')} e/√u，差的范数为 ${number(v.step_difference_norm_e_sqrt_u)} e/√u。本次组和 ≤ ${strength(v.signal_floor_e2_u)} e²/u 的只列原值。绝对波数低于 100 cm⁻¹ 的振型对数值敏感。负值表示虚频，非正波数保留数学导数，不参与读峰。</p>
      ${v.charge?'<p class="ir-alert">带电体系的总偶极依赖原点。本次固定原点与坐标轴，原点固定平移带来的常数项在中心差分中消去。投影已排除整体平移和转动，请勿直接比较不同原点的总偶极。</p>':''}
      <p>局部谐振、电偶极近似，沿用标准原子量。强度随总偶极沿振型的变化而来。不能据此认定实验峰、拉曼强度、非谐效应、热力学或反应机理。</p>
      <p>tblite ${esc(v.tblite_version)} · ${esc(v.method)} / ${esc(v.basis)} · ${v.evaluations} 次评估 · 剔除 ${v.rigid_modes} 个刚体自由度。中心最大原子力 ${number(v.max_force_eh_bohr)} Eₕ/bohr。中心总偶极 (X, Y, Z) = (${v.center_dipole_e_bohr.map(number).join('，')}) e·bohr。</p>
      <small>来源版本 ${esc(v.source_version)} · 松弛 ${esc(v.source_run_id)} · 频率 ${esc(v.run_id)} · 中心几何（Å）</small>
      <pre tabindex="0">${esc(v.xyz)}</pre>
      <small>几何 SHA-256　${v.geometry_sha256}</small>
      <small>来源 SHA-256　${v.source_sha256}</small>
      ${warnings(v.warnings)}
    </details>`
}
export function modeOptions(s) {
  return s.modes.map(m=>option(m.index,`振型 ${m.index} · ${waveNumber(m.frequency_cm1)} cm⁻¹${flags(m)?' · '+flags(m):''}`)).join('')
}
export function summary(s) {
  const shown=s.groups.filter(g=>g.relative!==null).length
  return `<small>正实峰组 ${s.groups.length} · 超过显示限 ${shown} · 低频 ${s.low_count} · 虚频 ${s.negative_count}</small>
    <small>${s.max_strength_e2_u===null?'本步长无可归一信号。':`本步长参照　${strength(s.max_strength_e2_u)} e²/u = 100。`}限谐振电偶极近似，不能据此认定实验峰。</small>`
}
export function reading(s,m) {
  const g=groupAt(s,m)
  const many=g&&g.mode_indices.length>1
  const flagsText=flags(m)
  return `${g?`<div class="ir-group">
        <div><small>峰组 ${g.index} · 算术中心</small><b>${wave(g.frequency_cm1)}</b> cm⁻¹</div>
        <div><small>组和 / e²/u</small><b>${strength(g.strength_e2_u)}</b></div>
        <div><small>相对棒高</small><b>${height(g)}</b></div>
      </div>
      ${many?`<div class="ir-members row wrap"><span>同组振型</span>${g.mode_indices.map(i=>btn('infraredMember',String(i),'','',
         `data-mode="${i}" aria-pressed="${m.index===i}" aria-label="查看同组振型 ${i}"`)).join('')}
        <small>${wave(g.min_cm1)}–${wave(g.max_cm1)} cm⁻¹ · 近简并优先看组和</small></div>`:''}
      ${g.relative===null?'<small>组和未超过本次显示限，原值可查。不能据此判定信号严格为零。</small>':''}`:
      '<p class="ir-alert">非正波数不参与棒谱。仅检查导数与位移。</p>'}
      <div class="ir-one"><b>振型 ${m.index} · ${wave(m.frequency_cm1)} cm⁻¹</b>
        ${flagsText?`<strong class="ir-risk">${flagsText}，需复核</strong>`:''}
        <span>S = ${strength(m.strength_e2_u)} e²/u</span></div>
      <small>沿本振型的总偶极导数 / (e/√u) · 原坐标轴，S 为三分量平方和</small>
      <div class="ir-axes">${m.derivative_e_sqrt_u.map((n,i)=>`<span><b>${'XYZ'[i]}</b> ${strength(n)}</span>`).join('')}</div>`
}
export function table(s) {
  const cell=(k,x)=>`<td data-label="${k}">${x}</td>`
  const heads=['振型','波数','X','Y','Z','S','峰组','组和','相对棒高']
  return `<small>波数 cm⁻¹，偶极导数 X、Y、Z 为 e/√u，S 与组和为 e²/u。同一组在多行重复显示组和，勿重复相加。点编号查看振型。</small>
    <div class="table-scroll" tabindex="0" role="region" aria-label="本步长振型与峰组">
      <table><thead><tr>${heads.map(x=>`<th scope="col">${x}</th>`).join('')}</tr></thead>
      <tbody>${s.modes.map(m=>{
        const g=groupAt(s,m)
        return `<tr><th scope="row">${btn('infraredRow',String(m.index),'','text',`data-mode="${m.index}" aria-label="查看振型 ${m.index}"`)}</th>
          ${cell('波数',wave(m.frequency_cm1)+(flags(m)?' '+flags(m):''))}
          ${m.derivative_e_sqrt_u.map((x,i)=>cell('XYZ'[i],strength(x))).join('')}
          ${cell('S',strength(m.strength_e2_u))}${cell('峰组',g?.index??'—')}
          ${cell('组和',g?strength(g.strength_e2_u):'—')}${cell('相对棒高',g?height(g):'—')}</tr>`
      }).join('')}</tbody></table>
    </div>`
}
