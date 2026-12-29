// All text from the original file stays out of the UI. Only show the
// validated structure, literal coordinate tokens and their line numbers.
import { $, esc, icon, warnings } from './ui.js'
import { Scene, sceneHTML } from './scene.js'

const action=(key,label,glyph,style='outline',attrs='')=>
  `<button type="button" class="${style}" data-gi="${key}" ${attrs}>${icon(glyph)}${label}</button>`
const sign=n=>n>0?'+'+n:String(n)
const tag=a=>a.element+a.index

export function inputStart() {
  return `<div id="gi-root" class="stack">
    <input type="file" id="gi-file" hidden accept=".gjf,.com" aria-label="选择单份 Gaussian 输入">
    <div id="gi-start" class="stack">
      <p>核对已有结构的坐标和电子态，带入新研究或下载单帧 XYZ。</p>
      <div class="gi-source">
        ${action('choose','选择 .gjf / .com','file','primary')}
        <span>单个作业 · 笛卡尔坐标（Å）<br>UTF-8 或 ASCII · ≤ 256 KiB · 1–512 个原子</span>
      </div>
      <div id="gi-ready" hidden>
        <p></p>
        <div class="row wrap">${action('preview','在本机预览','eye','primary')}${action('unpick','取消选择','close','text')}</div>
      </div>
      <small>只选你有权使用的普通非生物分子输入。Windows 的 .com 可能是程序，切勿双击运行。完整文件仅交本机服务按文本临时核对，不执行、不联网、不读取检查点。</small>
      <details><summary>哪些内容会保留？</summary>
        <p>保留原子顺序、坐标、总电荷和自旋多重度。支持元素符号或原子序数，默认 Å 或显式 Units=Angstrom 或 Units=Ang。不会补氢、优化或沿用原文件的标题、Link 0 指令、路由、方法和基组。</p>
        <p>请提供单份完整的显式结构。无法读取多步作业、Z 矩阵、片段、约束、外部引用或依赖检查点的结构。</p>
      </details>
      <section class="gi-examples"><strong>没有文件？试用虚构教学输入</strong>
        <div class="row wrap">${action('water','水分子','eye')}${action('checkpoint','反例 · 只有检查点','warn')}</div>
      </section>
    </div>
    <div id="gi-status" role="status" tabindex="-1"></div>
    ${action('stop','取消等待','close','outline','hidden')}
    <div id="gi-report"></div>
  </div>`
}

function transfer(v,target) {
  const add=target>0
  const keep=add?`保留已有 ${target} 套体系、方向和溶剂设置。若只研究这份输入，请先保留手头的编辑，再点“新建”并重新读取。`:
    '填入空白体系，保留当前研究方向和溶剂设置。下一步可编辑方向并生成方案。'
  return `<section class="gi-action">
    <h3>带入体系与机理</h3>
    ${target>=8?'<p>已有 8 套体系，不能继续追加。请先在“管理体系”腾出位置，可先下载 XYZ。</p>':`
      <p>${keep}此步可撤销，不修改原项目或启动计算。</p>
      <label class="check"><input type="checkbox" id="gi-state">我已核对总电荷 ${sign(v.charge)} 和自旋多重度 ${v.multiplicity}</label>
      ${action('select',add?`追加为第 ${target+1} 套体系`:'带入空白体系','next','primary','disabled')}`}
    </section>
    <section class="gi-action">
      <h3>单独带走结构</h3>
      <p>单帧 XYZ 和来源说明。电荷和多重度见 source.json，XYZ 不会设置电子态。请保留原输入核对摘要和行号。包中不含原文件、标题、路径或原作业指令。</p>
      <label class="check"><input type="checkbox" id="gi-coordinates">我确认下载包含坐标、电子态和来源摘要的文件</label>
      ${action('download','下载 XYZ 与来源 ZIP','download','outline','disabled')}
    </section>`
}

function reportHTML(v,target) {
  const opts=v.atoms.map(a=>`<option value="${a.index}">${tag(a)} · 第 ${a.line} 行</option>`).join('')
  return `<div class="row wrap between">
      <h3 id="gi-summary" tabindex="-1">${v.synthetic?'虚构教学示例 · ':''}${esc(v.formula)} · ${v.atom_count} 个原子</h3>
      ${action('clear','换文件或示例','reset','text')}
    </div>
    <div class="gi-layout">
      <div id="gi-model">${sceneHTML()}</div>
      <section class="gi-readings">
        <div class="gi-state"><span>总电荷 <b>${sign(v.charge)}</b></span><span>多重度 <b>${v.multiplicity}</b></span><span>电子数 <b>${v.electrons}</b></span></div>
        <small>电子态来自第 ${v.charge_line} 行。只检查数值范围与奇偶，化学合理性需自行核对。</small>
        <div class="gi-atoms">
          <label>原子 A<select id="gi-a">${opts}</select></label>
          ${v.atom_count>1?`<label>原子 B<select id="gi-b">${opts}</select></label>`:''}
        </div>
        <div id="gi-distance" role="status"></div>
        <div id="gi-lines"></div>
        <small>按文件顺序从 1 编号，坐标为 x、y、z（Å，${v.units_explicit?'输入已指定':'默认单位'}）。${v.atom_count>1?'图上点击可改选 A。连线仅量距，未读取键级。':'单原子无法测距。'}</small>
      </section>
    </div>
    <details id="gi-proof"><summary>核对全部 XYZ 与来源 · 第 ${v.first_atom_line}–${v.last_atom_line} 行</summary>
      <p>源文件 ${v.source_bytes} 字节 · 路由起始于第 ${v.route_line} 行。只提取结构与电子态，不沿用标题、Link 0、方法、基组或计算参数。</p>
      <p>源文件 SHA-256 <code>${v.source_sha256}</code></p><p>XYZ SHA-256 <code>${v.xyz_sha256}</code></p>
      <pre tabindex="0" aria-label="单帧 XYZ">${esc(v.xyz)}</pre>
      ${warnings(v.warnings)}
    </details>
    <small>仅复用结构与电子态，方法、基组和计算条件需重新选择。不读取旧检查点。预览有效期 10 分钟。</small>
    <div class="gi-actions">${transfer(v,target)}</div>
    <div id="gi-message" role="status" tabindex="-1"></div>
    ${action('abort','取消本次核对','close','outline','hidden')}`
}

export const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y,a.z-b.z)

export function inputResult(box,v,geometry,target) {
  box.innerHTML=reportHTML(v,target)
  const root=$('.scene',box),a=$('#gi-a',box),b=$('#gi-b',box)
  $('option[value=ball]',root).textContent='原子位置'
  $('option[value=stick]',root).remove()
  $('[data-act=saveImage]',root).remove()
  $('[data-act=measure]',root).hidden=true
  const scene=new Scene(root,index=>{a.value=String(index);show(a)})
  scene.set(geometry,'','','')
  let previous
  function show(changed) {
    if(b&&a.value===b.value) (changed===a?b:a).value=previous[changed===a?0:1]
    previous=b?[a.value,b.value]:[a.value]
    const picked=previous.map(i=>v.atoms[i-1])
    scene.pair=scene.defaultPair=picked.map(atom=>atom.index-1)
    scene.request()
    const [p,q]=picked
    $('#gi-distance',box).textContent=q?`${tag(p)} – ${tag(q)} 直线距离 ${Number(distance(p,q).toPrecision(10))} Å`:tag(p)
    $('#gi-lines',box).innerHTML=picked.map(x=>`<div><strong>${tag(x)} · 原子序数 ${x.atomic_number} · 第 ${x.line} 行</strong>
      <code>${esc(x.x)}  ${esc(x.y)}  ${esc(x.z)}</code></div>`).join('')
    hint()
  }
  function hint() {
    $('.scene-help',root).textContent='点击选 A · 拖动或方向键旋转'
  }
  root.addEventListener('click',hint)
  root.addEventListener('keydown',hint)
  scene.labels=v.atom_count<=12
  a.onchange=()=>show(a)
  if(b) {b.value='2';b.onchange=()=>show(b)}
  show()
  return scene
}
