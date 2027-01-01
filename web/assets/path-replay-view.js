import { $, $$, esc, icon } from './ui.js'
import { landingView, viewer as landings } from './path-descent-view.js'
import { nebView, viewer as path } from './path-neb-view.js'
import { peakView, viewer as curvature } from './path-curvature-view.js'
import { frequencyView, viewer as frequencies } from './path-minima-view.js'
import { exchangeFrames, exchangeView } from './path-exchange.js'
import { panel as matchPanel } from './path-match-view.js'
import { panel as g09Panel } from './path-g09-view.js'
import { panel as pbe0Panel } from './path-pbe0-view.js'

const tools=[
  ['sides','两侧落点',landingView,landings,'result'],
  ['neb','能量路径',nebView,path,'neb'],
  ['peak','峰顶曲率',peakView,curvature,'peak']
]

const endTool=['frequencies','末态频率',frequencyView,frequencies,'result']
const withEnd=[endTool,...tools]
const spectrum=v=>v.kind==='path-minima'
const tabs=v=>spectrum(v)?withEnd:tools

export function replayHint(end) {
  return end?`<strong>两个落点附近，还有下降的振动方向吗？</strong>
    <small>选择 0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0 的 MolWeave-path-minima.zip 原包。先核对两侧松弛、原始梯度与双步长振型。有 PySCF 或 Gaussian 09 三点结果 ZIP？通过后展开「重看三点结果」，无需安装引擎。</small>`:
    `<strong>两侧松弛后，分别接近 A 还是 B？</strong>
    <small>选择 0.122.0 至 0.130.0 的 MolWeave-path-descent.zip 原包。可重放路径和落点，保存结构对照图。如收到 path-minima.zip，请切到「末态频率」。</small>`
}

export function replayPicker() {
  return `<div id="ps" class="stack pr-replay">
    <div class="pr-kinds" role="group" aria-label="选择收到的报告类型">
      <button type="button" class="outline" id="pr-kind-descent">两侧松弛</button>
      <button type="button" class="outline" id="pr-kind-minima">末态频率</button>
    </div>
    <div id="pr-intro"></div>
    <div class="row wrap report-pick">
      <label class="outline">${icon('archive')}<span id="pr-label">选择原始 ZIP</span>
        <input id="pr-zip" type="file" accept=".zip,application/zip" autocomplete="off" aria-describedby="pr-source"></label>
      <span id="pr-source" role="status">单份，最多 32 MiB</span>
      <button id="pr-edit" type="button" class="text" hidden>修改摘要并重核</button>
      <button id="pr-clear" type="button" class="text" hidden>清除</button>
    </div>
    <div id="pr-options" class="ps-read">
      <label for="pr-expected">另行收到的整包 SHA-256 <span class="optional">可选</span></label>
      <input id="pr-expected" type="text" placeholder="64 位十六进制字符" autocomplete="off" spellcheck="false" autocapitalize="off" aria-describedby="pr-hint">
      <small id="pr-hint">可与独立渠道收到的摘要比对。留空仍会复核清单、输入、轨迹和原始计算日志。</small>
      <div class="ps-ack">
        <label class="check"><input type="checkbox" id="pr-consent" disabled autocomplete="off">我有权查看此包，同意将这份 ZIP 交给当前本机服务，在内存中只读核对。</label>
        <small>限同一键连的普通非生物气相中性单重态分子，4–32 个原子（C、H、N、O、F）。无需解压、项目或求解器。不执行包内文件，不联网，不导入项目或交给 AI。只能核对包内一致性，无法验证来源真伪或确认 IRC，不重算电子结构。</small>
        <button type="button" id="pr-check" class="primary" disabled>开始核对与回放</button>
      </div>
    </div>
    <div id="pr-wait" class="row wrap" hidden><span id="pr-status" role="status"></span>
      <button type="button" id="pr-cancel" class="outline" hidden>取消等待</button></div>
    <div id="pr-error" tabindex="-1" class="ps-risk" role="alert"></div>
    <div id="pr-result" class="stack" hidden></div>
  </div>`
}

export function replayView(v) {
  const end=spectrum(v),parent=end?v.descent:v,s=parent.seed
  return `<div class="row wrap between">
      <h3 id="pr-title" tabindex="-1">包内核对通过 · ${esc(s.formula)} · ${s.atoms_count} 个原子${parent.result.matched?'':' · 落点未能配对'}</h3>
      <button type="button" id="pr-save" class="outline">${icon('download')}<span id="pr-save-label">${end?'保存两侧全谱 SVG':'保存对照图 SVG'}</span></button>
    </div>
    <div><small>${v.compared?'外部提供的整包摘要相符':'未提供外部摘要'} · 仅按包内日志重放，未独立重算电子结构，无法验证来源真伪或确认 IRC。</small>
      <small id="pr-scope"></small>
    </div>
    <details><summary>核对依据、整包摘要与局限 · ${v.package_version}</summary>
      <small>机理谱 ${v.version} 只读核对 ${v.file_count} 项${end?'，另核对内含松弛包的 '+parent.file_count+' 项。按末态原始梯度重建两档 Hessian，重新投影、求振型并核对两侧判断。':'，比较原始输入、梯度日志、轨迹、重建能量与两种配对。'}用「能量路径」查初值与末轮，「峰顶曲率」查负模和两侧探针。</small>
      <small>整包 SHA-256　<code id="pr-sha">${v.sha256}</code></small>
      ${end?`<small>内含松弛包 SHA-256　<code id="pr-upstream">${parent.sha256}</code></small>`:''}
      ${[...new Set([...v.limits,...parent.limits])].map(x=>`<small>${esc(x)}</small>`).join('')}
    </details>
    ${end&&exchangeFrames(v)?`<div class="pr-three" role="group" aria-label="A 落点、峰帧与 B 落点">
      ${exchangeView(v)}${g09Panel()}${pbe0Panel()}${matchPanel()}
    </div>`:exchangeView(v)}
    <div class="pr-switch${end?' pr-four':''}" role="group" aria-label="选择回放内容">
      ${tabs(v).map(([id,label])=>`<button class="outline" type="button" id="pr-${id}">${label}</button>`).join('')}
    </div>
    <div id="ps-neb" class="stack"></div>
    <details><summary>如何用 VMD 对照原始轨迹？</summary>
      <p>如有权在本机保留原文件，可自行从${end?'内含的 <code>source/path-descent.zip</code>':'原 ZIP'} 取出 <code>negative/trajectory.xyz</code>（负侧）和 <code>positive/trajectory.xyz</code>（正侧）。在 VMD 的 File → New Molecule 中分别按 XYZ 载入为两个分子，勿串成一条轨迹。</p>
      <p>每条文件帧号从 0 开始，与这里的接受步一致。0 为探针原位，1 为首个接受步。试算号从 1 起，包含被拒绝的回退试算，可查 <code>energies.csv</code>，不能直接当帧号。显示连线不证明成键。</p>
    </details>`
}

// A read-only viewer never mounts a submit, grant or live job controller.
export function mountReplay(root,v,changed) {
  const panel=$('#ps-neb',root)
  const choices=$$('.pr-switch button',root),parent=spectrum(v)?v.descent:v
  let dispose
  function show(i) {
    dispose?.()
    const tool=tabs(v)[i],end=tool===endTool
    const [,,html,viewer,key]=tool
    const current=end?v:parent
    changed(current)
    $('#pr-save-label',root).textContent=end?'保存两侧全谱 SVG':'保存对照图 SVG'
    $('#pr-scope',root).textContent=end?
      'SVG 对照两侧全部振动波数和两个步长，不随下方筛选改变。圆点位置只表示波数，不表示强度。':
      'SVG 含两侧松弛结构和电子能，以峰顶为零。优化步骤不表示物理时间，局部松弛不等同于 IRC。'
    panel.innerHTML=html(current[key],parent.seed)
    dispose=viewer(panel,current[key],parent.seed,parent.peak)
    choices.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)))
  }
  choices.forEach((b,i)=>b.onclick=()=>show(i))
  show(0)
  return ()=>dispose?.()
}
