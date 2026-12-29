// Standalone G09 reader. Keep the printed values separate from animation
// scaling and from the xTB viewer's independently normalized group spectrum.
import { btn, esc, icon, option, tool, warnings } from './ui.js'
import { sceneHTML } from './scene.js'

export const ir='ir_km_mol',raman='raman_a4_amu'
const fmt=(x,digits=4)=>x===null?'—':x.toFixed(digits)
const low=m=>Math.abs(m.frequency_cm1)<100
const note=m=>[m.frequency_cm1<0?'虚频':m.frequency_cm1===0?'零频':'',low(m)?'低频':''].filter(Boolean).join(' · ')
const entry=(action,label,glyph='',css='',attrs='')=>btn('g09Modes'+action,label,glyph,css,attrs)
const modeLabel=m=>`振型 ${m.index} · ${fmt(m.frequency_cm1)} cm⁻¹${note(m)?' · '+note(m):''}`
const metric=k=>k===ir?'IR 强度 / km/mol':'Raman 活性 / Å⁴/u'
const atomLabel=(v,i)=>v.elements[i-1]+i
export const extent=m=>Math.max(...m.displacements.map(d=>Math.hypot(...d)))
export function leader(m) {
  const largest=extent(m)
  return m.displacements.findIndex(d=>Math.hypot(...d)===largest)+1
}

// Same 24 display phases as the exported XYZ. The input components and
// Cartesian axes remain unchanged in the numerical readout.
export function motion(geometry,m,k) {
  const factor=.35*Math.sin(2*Math.PI*k/24)/extent(m)
  return geometry.atoms.map(({element,x,y,z},i)=>{
    const [u,v,w]=m.displacements[i]
    return {element,x:x+u*factor,y:y+v*factor,z:z+w*factor}
  })
}
export function initialMode(v) {
  const real=v.modes.filter(m=>m.frequency_cm1>0)
  return real.reduce((best,m)=>m[ir]>best[ir]?m:best,real[0]??v.modes[0])
}
export function rangeOf(v,m,zoom) {
  const f=v.modes.map(r=>r.frequency_cm1)
  const min=Math.min(0,...f),max=Math.max(0,...f)
  const pad=Math.max(5,.04*(max-min))
  const high=Math.ceil((max+pad)/50)*50,low=min<0?Math.floor((min-pad)/50)*50:0
  const span=(high-low)/zoom
  const left=Math.min(high,Math.max(low+span,m.frequency_cm1+span/2))
  return {left,right:left-span,span}
}
export const orderOf=v=>v.modes.slice().sort((a,b)=>a.frequency_cm1-b.frequency_cm1||a.index-b.index)
const inRange=(range,m)=>m.frequency_cm1>=range.right&&m.frequency_cm1<=range.left
const at=(range,m)=>(range.left-m.frequency_cm1)*100/range.span
export function pickedMode(v,current,range,fraction) {
  const target=range.left-fraction*range.span
  let hits=[],distance=Infinity
  for(const m of v.modes) {
    if(!inRange(range,m)) continue
    const d=Math.abs(target-m.frequency_cm1)
    if(d<distance) {distance=d;hits=[m]}
    else if(d===distance) hits.push(m)
  }
  return hits.length?hits[(hits.indexOf(current)+1)%hits.length]:null
}
export function plot(v,current,range,key) {
  const shown=v.modes.filter(m=>inRange(range,m))
  const real=v.modes.filter(m=>m.frequency_cm1>0)
  const max=Math.max(0,...real.map(m=>m[key]))
  const grid=max?[0,.5,1].map(y=>{
    const value=max*y
    const label=value>0&&(value<.001||value>=10000)?value.toExponential(1):String(+value.toPrecision(4))
    return `<span class="ir-gridline" style="bottom:${100*y}%"><b title="${value}">${label}</b></span>`
  }).join(''):`<div class="ir-none">${real.length?'正波数的打印值均为 0。':'没有正波数。'}<br>仅标位置，不绘制棒高。</div>`
  const ticks=Array.from({length:5},(_,i)=>
    `<span class="ir-tick" style="left:${25*i}%">${Number((range.left-range.span*i/4).toFixed(range.span<5?2:1))}</span>`).join('')
  const marks=shown.map(m=>{
    const real=m.frequency_cm1>0
    const cls=!real?'gm-diagnostic':m[key]===0?'ir-muted':'ir-stick'
    const h=real&&m[key]>0?`height:${m[key]/max*100}%`:''
    return `<span data-gm-index="${m.index}" class="${cls}${m===current?' ir-active':''}" style="left:${at(range,m)}%;${h}"
      title="${modeLabel(m)} · ${metric(key)}　${fmt(m[key])}">${real?'':'×'}</span>`
  }).join('')
  return `<div aria-hidden="true">${grid}${ticks}${marks}
      <span class="ir-pointer" style="left:${at(range,current)}%"><b>${current.index}</b></span></div>`
}
export function upload() {
  return `<input type="file" id="gm-file" accept=".log,.out" hidden>
    <div id="gm-start" class="stack">
      <div class="gm-welcome">
        ${icon('profile',30)}
        <h3>用已有的频率输出看振型</h3>
        <p>选择一份 Gaussian 09 独立 Freq 的 .log 或 .out 文件（最多 4 MiB）。也可用合成水分子试读，并在「对照红外曲线」中练习标记。</p>
        <div class="row wrap">${entry('Choose','选择日志','upload','primary')}${entry('Example','合成示例','molecule','outline')}
          ${entry('Pair','核对优化与频率','swap','text')}
          ${entry('Thermo','核对热化学','ruler','text')}</div>
      </div>
      <small>选择后仅在本机服务内存中核对。日志可能含路径和姓名，请确认有权读取。不会写入项目、联网、运行计算或发给 AI。</small>
      <details><summary>支持哪些输出？</summary>
        <p>单次正常结束，2–100 个原子，常规 HF、部分 DFT 和半经验方法。需要单一 Standard orientation、完整标准精度位移、IR 强度、约化质量、力常数和热化学质量表。可含 Raman 活性。</p>
        <p>单份 Opt Freq 请用「读取 Gaussian 连算」。单点、多步、HPModes、同位素替换等特殊处理或表格残缺时请改选支持的独立频率输出。原有项目日志导入仍在「计算与导入」。</p>
      </details>
    </div>
    <div id="gm-status" role="status" aria-live="polite"></div>
    <div id="gm-content"></div>`
}
export function viewer(v,combined=false) {
  return `${combined?'':`<div class="row between wrap gm-source">
      <div><div class="row wrap"><span class="badge ${v.example?'amber':'neutral'}">${v.example?'合成示例 · 非实算':'外部文件 · 只读'}</span>
        <strong>${esc(v.method)} / ${esc(v.basis)}</strong></div>
        <small>${esc(v.revision)} · ${esc(v.scf_method)} · ${v.linear?'线性':'非线性'} · ${v.atom_count} 个原子 · ${v.mode_count} 个振型 · 虚频 ${v.negative_count} · 低频 ${v.low_count}</small></div>
      ${entry('Pair',v.example?'核对优化与频率':'用此文件核对优化末步','swap','text')}
      ${entry('Thermo',v.example?'核对热化学':'用此文件核对热化学','ruler','text')}
      ${entry('Clear','换文件','file','outline')}
    </div>`}
    ${v.negative_count?'<p class="ir-alert">有虚频，请核对结构与计算条件。非正波数只标位置，不作为正常吸收峰。</p>':''}
    <div class="ir-layout">
      <section class="ir-chart">
        <div class="row between wrap">
          <div class="ir-switch" role="group" aria-label="纵轴读数">
            ${entry('Metric','IR 强度','','','data-key="'+ir+'" aria-pressed="true"')}
            ${v.has_raman?entry('Metric','Raman 活性','','','data-key="'+raman+'" aria-pressed="false"'):''}
          </div>
          <div class="row ir-zoom">${tool('g09ModesOut','缩小波数轴','minus')}<span id="gm-factor"></span>
            ${tool('g09ModesIn','放大所选振型附近波数轴','plus')}${entry('Reset','全谱','','text')}</div>
        </div>
        <div class="ir-plot-wrap">
          <strong id="gm-unit"></strong>
          <div id="gm-track" role="slider" aria-label="按波数选择振型" aria-describedby="gm-hint" tabindex="0"></div>
          <small>波数 / cm⁻¹</small>
        </div>
        <small id="gm-hint">点峰或用 ← → 逐一读数。同波数再点可切换。○ 表示打印为零${v.negative_count||v.modes.some(m=>!m.frequency_cm1)?'，× 表示非正波数':''}。</small>
        <div id="gm-reading" aria-live="polite" aria-atomic="true"></div>
        <small id="gm-caution"></small>
      </section>
      <section class="ir-view">
        <div class="row ir-nav">
          ${tool('g09ModesPrev','上一振型','back')}
          <select id="gm-mode" aria-label="按原序号选择振型">${v.modes.map(m=>option(m.index,modeLabel(m))).join('')}</select>
          ${tool('g09ModesNext','下一振型','next')}
        </div>
        <div id="gm-structure">${sceneHTML()}</div>
        <div class="row ir-move">${entry('Play','播放','play','outline','aria-pressed="false"')}
          <label><input id="gm-frame" type="range" min="0" max="23" value="0" step="1" aria-label="示意帧">
          <span class="row between"><span id="gm-frame-label"></span><span>共 24 帧</span></span></label>
          ${entry('Center','复位','','text')}</div>
        <div class="gm-atom"><div class="row wrap"><label for="gm-atom">原子</label>
          <select id="gm-atom" aria-label="按原子编号查看位移" aria-describedby="gm-follow">${v.elements.map((e,i)=>option(i+1,atomLabel(v,i+1))).join('')}</select>
          ${entry('Leader','跟随最大位移','','text','aria-pressed="true"')}<small id="gm-line"></small></div>
          <div class="ir-axes" id="gm-components" aria-live="polite"></div></div>
        <small><span id="gm-follow" aria-live="polite"></span>点模型可换原子。原表分量保留两位小数。动画最大偏移 0.35 Å，整体正负号可反转，速度与振幅仅供示意。</small>
      </section>
    </div>
    ${combined?'':`<div class="ir-delivery">
      <div><strong id="gm-pack"></strong><small>含结构坐标、24 帧 XYZ、全部模式数表、谱图与校验。请先核对可分享范围，不含原日志。</small></div>
      ${entry('Download','下载核对 ZIP','download','primary')}
    </div>`}
    <details class="gm-table"><summary>全部振型与原文行号</summary>
      <small>IR 强度 km/mol，Raman 活性 Å⁴/u，约化质量 u，力常数 mDyne/Å。选择编号查看。横线表示未提供。</small>
      ${modeTable(v)}
    </details>
    <details class="gm-table"><summary>逐原子位移与标准取向</summary>
      <small id="gm-atoms-title"></small><div id="gm-rows"></div>
    </details>
    <details class="gm-proof"><summary>来源、精度与读图限制</summary>
      <p>${v.example||combined&&v.synthetic?'教学数值为人工构造，没有运行 Gaussian。':'仅展示外部日志中的打印值。'}取 Standard orientation（第 ${v.orientation_line} 行），电荷 ${v.charge} e，多重度 ${v.multiplicity}。谐振表第 ${v.frequency_line} 行，正常结束标记第 ${v.termination_line} 行。行号从 1 开始。</p>
      <p>${v.linear?'线性体系按 3N − 5':'非线性体系按 3N − 6'} 核对振型总数，N 为原子数。仅对正波数绘制棒高，按原表读数，邻峰不合并。不能凭邻近波数确认实验峰。</p>
      <p>位移为沿标准取向坐标轴的打印向量，旋转视角不改变 X、Y、Z。动画与导出按同一正弦相位缩放，首帧为中心几何。示意连线按中心间距推测，不表示键级或真实运动。XYZ 可在 VMD 中手动打开。</p>
      <small>来源 SHA-256　${v.source_sha256}</small>
      ${warnings(v.warnings)}
    </details>`
}
export function selected(v,m) {
  const value=(label,n)=>`<div><small>${label}</small><b>${fmt(n)}</b></div>`
  const nearby=m.near_indices
  return `<div class="ir-group">${value('波数 / cm⁻¹',m.frequency_cm1)}${value('IR / km/mol',m[ir])}
      ${v.has_raman?value('Raman / Å⁴/u',m[raman]):''}</div>
    <div class="ir-one"><b>振型 ${m.index}　${esc(m.symmetry)}</b>${note(m)?`<strong class="ir-risk">${note(m)} · 需核对</strong>`:''}
      <span>频率第 ${m.line} 行</span></div>
    <div class="ir-one"><span>约化质量 ${fmt(m.reduced_mass_u)} u</span>
      <span>力常数 ${fmt(m.force_constant_mdyne_a)} mDyne/Å</span></div>
    ${nearby.length?`<div class="ir-members row wrap"><small>相邻 ≤ 5 cm⁻¹</small>
      ${nearby.map(i=>entry('Near',String(i),'','',`data-mode="${i}" aria-label="选择相邻振型 ${i}"`)).join('')}
      ${entry('Detail','放大附近')}<small>简并时方向可变，各自读数。</small></div>`:''}
    ${m.frequency_cm1<=0?'<small class="ir-risk">仅供检查位移，未作为实峰。</small>':''}`
}
function grid(label,heads,rows) {
  return `<div tabindex="0" class="table-scroll" role="region" aria-label="${label}">
    <table><thead><tr>${heads.map(k=>`<th scope="col">${k}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(([button,...cols])=>`<tr><th scope="row">${button}</th>${cols.map((s,i)=>
      `<td data-label="${heads[i+1]}">${esc(s)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
}
export function modeTable(v) {
  return grid('振型与标量',['振型','波数 / cm⁻¹','对称性','IR','Raman','约化质量','力常数','频率行','位移行'],v.modes.map(m=>[
    entry('Row',String(m.index),'','text',`data-mode="${m.index}" aria-label="选择振型 ${m.index}"`),
    [fmt(m.frequency_cm1),note(m)].filter(Boolean).join(' · '),m.symmetry,fmt(m[ir]),fmt(m[raman]),
    fmt(m.reduced_mass_u),fmt(m.force_constant_mdyne_a),m.line,`${m.first_atom_line}–${m.last_atom_line}`]))
}
export function atomTable(g,v,m) {
  return grid('中心坐标与所选振型位移',['原子','X / Å','Y / Å','Z / Å','位移 X','位移 Y','位移 Z','原文行'],g.atoms.map((a,i)=>[
    entry('Atom',atomLabel(v,i+1),'','text',`data-atom="${i+1}"`),
    ...[a.x,a.y,a.z].map(n=>fmt(n,6)),...m.displacements[i].map(n=>fmt(n,2)),m.first_atom_line+i]))
}
