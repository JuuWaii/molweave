import { $, $$, esc, icon } from './ui.js'
import { landingView, viewer as landings } from './path-descent-view.js'
import { nebView, viewer as path } from './path-neb-view.js'
import { peakView, viewer as curvature } from './path-curvature-view.js'

const tools=[
  ['sides','两侧落点',landingView,landings,'result'],
  ['neb','能量路径',nebView,path,'neb'],
  ['peak','峰顶曲率',peakView,curvature,'peak']
]

export function replayPicker() {
  return `<div id="ps" class="stack pr-replay">
    <div id="pr-intro"><strong>两侧松弛后，分别接近 A 还是 B？</strong>
      <small>选择机理谱 0.122.0、0.123.0 或 0.124.0 的原始 MolWeave-path-descent.zip。无需解压、项目或求解器。仅有 NEB 或峰顶曲率报告时，请向发件人索取两侧松弛包。</small>
    </div>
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
        <small>限同一键连的普通非生物气相中性单重态分子（C、H、N、O、F）。不执行包内文件，不联网，不导入项目或交给 AI。重放记录无法验证来源真伪，也不会重算电子结构。</small>
        <button type="button" id="pr-check" class="primary" disabled>开始核对与回放</button>
      </div>
    </div>
    <div class="row wrap"><span id="pr-status" role="status"></span>
      <button type="button" id="pr-cancel" class="outline" hidden>取消等待</button></div>
    <div id="pr-error" tabindex="-1" class="ps-risk" role="alert"></div>
    <div id="pr-result" class="stack" hidden></div>
  </div>`
}

export function replayView(v) {
  return `<div class="row wrap between">
      <h3 id="pr-title" tabindex="-1">包内核对通过 · ${esc(v.seed.formula)} · ${v.seed.atoms_count} 个原子${v.result.matched?'':' · 落点未能配对'}</h3>
      <button type="button" id="pr-save" class="outline">${icon('download')}保存对照图 SVG</button>
    </div>
    <div><small>${v.compared?'外部提供的整包摘要相符':'未提供外部摘要'} · 仅按包内日志重放，未独立重算电子结构，无法验证来源真伪。</small>
      <small>SVG 含结构和电子能，以峰顶为零。优化步骤不表示物理时间，局部松弛不等同于 IRC。</small>
    </div>
    <details><summary>核对依据、整包摘要与局限 · ${v.package_version}</summary>
      <small>机理谱 ${v.version} 只读核对 ${v.file_count} 项，比较原始输入、梯度日志、轨迹、重建能量与两种配对。用下方「能量路径」查初值与末轮，「峰顶曲率」查负模和两侧探针。</small>
      <small>整包 SHA-256　<code id="pr-sha">${v.sha256}</code></small>
      ${v.limits.map(x=>`<small>${esc(x)}</small>`).join('')}
    </details>
    <div class="pr-switch" role="group" aria-label="选择回放内容">
      ${tools.map(([id,label])=>`<button class="outline" type="button" id="pr-${id}">${label}</button>`).join('')}
    </div>
    <div id="ps-neb" class="stack"></div>
    <details><summary>如何用 VMD 对照原始轨迹？</summary>
      <p>如有权在本机保留原文件，可自行从原 ZIP 取出 <code>negative/trajectory.xyz</code>（负侧）和 <code>positive/trajectory.xyz</code>（正侧）。在 VMD 的 File → New Molecule 中分别按 XYZ 载入为两个分子，勿串成一条轨迹。</p>
      <p>每条文件帧号从 0 开始，与这里的接受步一致。0 为探针原位，1 为首个接受步。试算号从 1 起，包含被拒绝的回退试算，可查 <code>energies.csv</code>，不能直接当帧号。显示连线不证明成键。</p>
    </details>`
}

// A read-only viewer never mounts a submit, grant or live job controller.
export function mountReplay(root,v) {
  const panel=$('#ps-neb',root)
  const choices=$$('.pr-switch button',root)
  let dispose
  function show(i) {
    dispose?.()
    const [,,html,viewer,key]=tools[i]
    panel.innerHTML=html(v[key],v.seed)
    dispose=viewer(panel,v[key],v.seed,v.peak)
    choices.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)))
  }
  choices.forEach((b,i)=>b.onclick=()=>show(i))
  show(0)
  return ()=>dispose?.()
}
