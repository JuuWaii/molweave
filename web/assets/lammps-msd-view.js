// No input rows, paths or user-supplied labels are rendered here.
import { esc, icon, option } from './ui.js'
import { stepsText } from './lammps-dump.js'

const button=(key,label,style='text',attrs='')=>`<button type="button" data-msd="${key}" class="${style}" ${attrs}>${label}</button>`
const originLabel={window:'窗口平均',single:'首帧起算'}
export const axes={total:'总量',x:'X',y:'Y',z:'Z'}
export const fmt=(x,n=7)=>String(Number(x.toPrecision(n)))
const kinds={
  xu:'展开坐标 xu yu zu，直接按 Å 读取',
  xsu:'展开分数坐标 xsu ysu zsu，各轴乘盒长后加下界',
  'x+image':'坐标 x y z 加上各轴镜像编号乘盒长',
  'xs+image':'分数坐标 xs ys zs 加上各轴镜像编号，再乘盒长、加下界'
}
export const unit=u=>u==='real'?'fs':u==='metal'?'ps':'先选单位'
const group=v=>v.atom_type===null?'全部原子':'type '+v.atom_type
const types=s=>s.types.map(t=>`type ${t.type} × ${t.count}`).join('，')
const change=button('change','换轨迹','outline')
const sizeLimit='UTF-8 纯文本，单个文件最多 8 MiB。2–2,000 帧，每帧 1–2,048 个原子，至多 64 种类型、20 万个位置。选段窗口的非零滞后样本对合计不超过 2,000 万。'

export function start() {
  return `<div id="msd-root">
    <div id="msd-status" role="status" tabindex="-1"></div>
    <div id="msd-wait" hidden>${icon('spinner')}<span role="status"></span>${button('stop','取消等待','outline')}</div>
    <div id="msd-body">
      <section id="msd-input" class="rdf-stack">
        <input type="file" id="msd-file" aria-label="LAMMPS dump 文本" hidden>
        <div class="gm-welcome">
          ${icon('profile',26)}<h3 tabindex="-1">跨越周期边界后，位移有多大？</h3>
          <p>按原子 ID 追踪展开位置，比较不同时间间隔的均方位移（MSD）。可看全部原子，或单独看一种 type。</p>
          <div class="row wrap">${button('file',icon('upload')+'选择并核对 dump','primary')}<small>只读本机文件 · 最多 8 MiB</small></div>
        </div>
        <div class="msd-lessons">
          <strong>用手工轨迹练习</strong>
          <div class="row wrap">${button('walk',icon('layers')+'跨盒示例','outline')}${button('wrapped','试试缺少镜像的文件')}</div>
          <small>四帧、两种类型，手算即可复核。无模拟或实验数据。</small>
        </div>
        <small>仅用有权使用的普通非生物无机或惰性材料轨迹。文件在本机服务内存中核对，不写入项目、不联网、不启动 LAMMPS。</small>
        <details><summary>我需要哪些列和单位？</summary>
          <p>选择单个 dump custom。原子表含 id、type，另选一组坐标，列顺序可调。只含折回坐标时无法知道原子穿越了几个盒子。</p>
          <ul><li>展开坐标 xu yu zu 或 xsu ysu zsu。</li><li>x y z 或 xs ys zs，加全部镜像标记 ix iy iz。</li></ul>
          <p>固定正交盒，三向周期 pp pp pp，边长 1–1,000 Å。各帧 ID、类型和列保持一致，步号等间隔递增。需要从原设置查到 real 或 metal 和每个积分步的实际时长。</p>
          <p>${sizeLimit}</p>
        </details>
      </section>
      <section hidden id="msd-setup" class="rdf-stack"></section>
      <section hidden id="msd-result" class="rdf-stack"></section>
    </div>
  </div>`
}

function receipt(s) {
  return `<details><summary>原始列、盒与来源摘要</summary>
    <p>原列 <code>${esc(s.columns.join(' '))}</code>。${kinds[s.coordinates]}。按 ID 对齐，同 type 原子不互换。</p>
    <p>正交盒 ${s.box.join(' × ')} Å · 下界 (${s.origin.join(', ')}) Å。原文件 ${s.frames} 帧，步 ${s.steps[0]}–${s.steps.at(-1)}，每帧 ${s.atoms} 个原子。</p>
    <p>${types(s)}。类型号由原文件定义，不自动推断元素。</p>
    ${s.notes.map(t=>`<p>${esc(t)}</p>`).join('')}
    <small>原始字节 SHA-256 · <code>${s.source_sha256}</code></small>
  </details>`
}
const unitNames={real:'real · Å, fs',metal:'metal · Å, ps'}
const rangeField=(k,title,n)=>`<label>${title}<input id="msd-${k}" type="text" inputmode="numeric" value="${n}" maxlength="5" autocomplete="off" aria-describedby="msd-hint"></label>`
export function setup(s) {
  const declared=s.units
  return `<div class="row wrap between"><h3 tabindex="-1">${s.example?'手工跨盒示例':'核对采样条件'}</h3>${change}</div>
    <div class="rdf-meta">
      <strong>${s.frames} 帧 · 每帧 ${s.atoms} 个原子 · ${s.types.length} 种类型</strong>
      <p>步 ${s.steps[0]}–${s.steps.at(-1)}，每 ${s.stride} 步一帧。${kinds[s.coordinates]}。</p>
      ${receipt(s)}
    </div>
    ${s.example?'<div class="rdf-demo">本例每步 <b>0.002 ps</b>（metal），相当于 2 fs（real）。ID 11（type 4）的展开 x 为 5.5、6.5、8.5、11.5 Å。另两颗 type 9 各沿 Y、Z 每帧移动 1、2 Å。</div>':''}
    <div>
      <div class="msd-fields">
        <label>单位制 ${declared?'· 原文件声明':''}<select id="msd-units" ${declared?'disabled':''}>${declared?option(declared,unitNames[declared]):
          option('','请选择 units')+Object.entries(unitNames).map(([u,t])=>option(u,t)).join('')}</select></label>
        <label>积分步长（<span id="msd-unit">${unit(declared)}</span>）<input type="text" id="msd-dt" autocomplete="off" inputmode="decimal" spellcheck="false" aria-describedby="msd-dt-help msd-hint" maxlength="40" placeholder="每一步的时长"></label>
      </div>
      <small id="msd-dt-help">核对原设置中的 timestep，勿填两帧间隔。real 用 fs，metal 用 ps。</small>
    </div>
    <div>
      <div class="rdf-fields">
        ${rangeField('first','首帧（含）',1)}${rangeField('last','末帧（含）',s.frames)}
        <label>按原子类型选择<select id="msd-type" aria-describedby="msd-hint">${option('','全部原子 × '+s.atoms)}${s.types.map(({type,count})=>option(type,`type ${type} × ${count}`)).join('')}</select></label>
      </div>
      <div class="row wrap rdf-steps between">
        <small>按原帧号选择，至少连续两帧。</small>
        <div class="row wrap">${s.steps[0]===0&&s.frames>2?button('skip','排除步 0'):''}${button('all','用全部帧')}</div>
      </div>
      <div id="msd-hint" role="status"></div>
    </div>
    <label class="check"><input type="checkbox" id="msd-consent" autocomplete="off" disabled>我有权使用此轨迹，已核对单位和恒定积分步长，确认采样连续、镜像计数未重置。保留整体漂移，不扣质心。</label>
    <div class="row wrap between"><small>只做位移统计，不拟合扩散系数。</small>${button('run','计算均方位移'+icon('next'),'primary','disabled')}</div>`
}

export function conditions(s,p) {
  return `${stepsText(s,p.first,p.last)} · ${p.selected_frames} 帧 · ${p.selected_atoms} 个原子 · ${group(p)}${p.selected_atoms===s.atoms?'':'（按类型号）'}。${s.stride} 步 × ${p.timestep} ${unit(p.units)} = ${fmt(p.frame_ps,10)} ps/帧。${p.pairs.toLocaleString('zh-CN')} 个非零滞后样本对。`
}

const legend=(key)=>`<span class="msd-${key}">${originLabel[key]}</span>`
const theory=`<details><summary>窗口平均、首帧起算和整体漂移</summary>
  <p>用展开坐标按 ID 配对。同一原子两帧的坐标相减，各轴分别平方再求等权平均，三轴相加得到总 MSD（Å²）。不使用最小镜像、不做质量加权、不扣质心或平移。</p>
  <p>设选了 F 帧、M 个原子，滞后 k 帧。窗口平均用每个相隔 k 帧的帧对，共 F − k 个时间原点，每个原点有 M 个样本对。首帧起算只用选段第一帧作原点，统计 M 个样本对，可对照相同分组及起点的 LAMMPS compute msd（com no，average no）。</p>
  <p>重叠窗口共享帧，样本对数不表示独立样本量。末端只有一个时间原点。检查整体漂移、采样长度和时间尺度，不凭短时弹道运动、受限运动或单段曲线断言扩散。</p>
</details>`
function exampleCheck(v) {
  if(!v.example) return ''
  const note=v.selected_frames!==4?'这是选段结果。可用全部 4 帧手算复核，再看看改变首帧对两种读数的影响。':
    v.atom_type===4?'type 4 相邻帧沿 X 移动 1、2、3 Å。滞后 1 帧时，窗口平均为 (1² + 2² + 3²) / 3 = 14/3 Å²，首帧起算为 1 Å²。':
    v.atom_type===9?'两颗 type 9 每帧分别沿 Y、Z 移动 1、2 Å。滞后 1 帧时，两种口径的总量均为 (1² + 2²) / 2 = 2.5 Å²。':
    '滞后 1 帧时，窗口平均取 9 个样本对，总量为 29/9 Å²。首帧起算只取 3 对，总量为 2 Å²。可改选 type 4 单看跨界的原子。'
  return `<div class="rdf-demo">手工轨迹仅作演示。${note}</div>`
}
export function results(v) {
  return `<div class="row between wrap">
      <h3 tabindex="-1">${v.example?'手工示例 · ':''}均方位移 · ${group(v)}（${v.selected_atoms} 个）</h3>
      <div class="row wrap">${button('export','查看导出范围') + button('edit','调整条件','outline')}</div>
    </div>
    <div class="rdf-meta"><strong>${stepsText(v,v.first,v.last)} · ${v.selected_frames} 帧 · ${fmt(v.frame_ps,10)} ps/帧</strong>
      <small>${v.units} · ${v.stride} 步 × ${esc(v.timestep)} ${unit(v.units)} · 等权原子，保留整体漂移，未扣质心</small>
    </div>
    <div class="rdf-reading">
      <section>
        <div class="msd-switch" role="group" aria-label="绘制总量或分轴均方位移">${Object.entries(axes).map(([key,label])=>
          button('axis',label,'text',`data-axis="${key}" aria-pressed="${key==='total'}" aria-label="${label} 均方位移"`)).join('')}</div>
        <div class="msd-legend row wrap">${legend('window')}${legend('single')}</div>
        <div id="msd-plot"></div>
        <div class="rdf-slider">
          ${button('prev',icon('back'),'square','aria-label="上一滞后"')}
          <input id="msd-lag" type="range" min="0" max="${v.rows.length-1}" step="1" value="1" aria-label="选择滞后帧数" aria-describedby="msd-plot-help">
          ${button('next',icon('next'),'square','aria-label="下一滞后"')}
        </div>
        <small id="msd-plot-help">点图、拖动滑块或用 ← → 逐点读数。连线只引导阅读。<span id="msd-overlap"></span></small>
      </section>
      <section class="rdf-side" id="msd-read" aria-live="polite" aria-atomic="true"></section>
    </div>
    ${exampleCheck(v)}
    <small>重叠窗口彼此相关，尾部原点少。这里未拟合扩散系数，整体漂移也可能使数值增大。</small>
    <details id="msd-list"><summary>逐滞后读数 · ${v.rows.length} 行</summary><div id="msd-table"></div></details>
    ${theory}
    ${receipt(v)}
    <section class="rdf-delivery">
      <label class="check"><input type="checkbox" id="msd-share" autocomplete="off">确认导出全部滞后、总量和各轴读数。包含盒、步号、类型及原文件摘要，不含原始坐标、原文或文件名。</label>
      ${button('download',icon('download')+'下载核对 ZIP','primary','disabled')}
    </section>`
}

// Uniform sampling makes x proportional to lag, including both endpoints.
const H=244
function tick(n) {
  if(n===0) return '0'
  return Math.abs(n)>=1e4||Math.abs(n)<.001?n.toExponential(2).replace('e+','e'):fmt(n,4)
}

export function layout(v,width,axis) {
  const w=Math.max(236,Math.floor(width)),left=67,right=w-32,top=28,bottom=H-43
  const max=Math.max(...v.rows.flatMap(r=>[r.window[axis],r.single[axis]]))
  const last=v.rows.length-1
  const x=i=>left+(right-left)*i/last
  const y=n=>bottom-(bottom-top)*(max?n/max:0)
  return {w,left,right,top,bottom,max,x,y,last}
}
export function nearest(L,p) {
  return Math.max(0,Math.min(L.last,Math.round((p-L.left)*L.last/(L.right-L.left))))
}
export function marker(r,L,axis) {
  const x=L.x(r.lag),a=L.y(r.window[axis]),b=L.y(r.single[axis])
  return `<path d="M${x} ${L.top}V${L.bottom}" class="rdf-mark"/>
    <circle cx="${x}" cy="${a}" r="6" class="rdf-g"/>
    <path d="M${x} ${b-4}l4 4 -4 4 -4 -4Z" class="rdf-n"/>`
}
export function chart(v,L,axis,i) {
  const ticks=Math.min(L.last,Math.max(1,Math.min(5,Math.floor((L.right-L.left)/75))))
  const lines=key=>v.rows.map(r=>L.x(r.lag).toFixed(3)+','+L.y(r[key][axis]).toFixed(3)).join(' ')
  return `<svg viewBox="0 0 ${L.w} ${H}" role="img" aria-label="${axes[axis]}均方位移（平方埃）随滞后时间（皮秒）的变化，实线窗口平均，虚线首帧起算">
    <text x="4" y="14">${axes[axis]} MSD / Å²</text>
    ${Array.from({length:L.max?5:1},(_,k)=>{
      const n=k*L.max/4,y=L.y(n)
      return `<path d="M${L.left} ${y}H${L.right}" class="rdf-guide"/><text x="${L.left-8}" y="${y+4}" text-anchor="end">${tick(n)}</text>`
    }).join('')}
    ${Array.from({length:ticks+1},(_,k)=>{
      const r=v.rows[Math.round(k*L.last/ticks)],x=L.x(r.lag)
      return `<text x="${x}" y="${L.bottom+17}" text-anchor="middle">${tick(r.time_ps)}</text>`
    }).join('')}
    <text x="${(L.left+L.right)/2}" y="${H-4}" text-anchor="middle">滞后时间 / ps</text>
    <polyline class="rdf-g" points="${lines('window')}"/>
    <polyline class="rdf-n" stroke-dasharray="6 4" points="${lines('single')}"/>
    <g id="msd-marker">${marker(v.rows[i],L,axis)}</g>
  </svg>`
}

const value=n=>`<span title="${n}">${fmt(n,9)}</span>`
export function reading(v,r,axis) {
  const a=r.window[axis],b=r.single[axis],last=v.selected_frames-1
  return `<h4>滞后 ${r.lag} 帧 · ${r.delta_steps} 步 · ${fmt(r.time_ps,10)} ps</h4>
    <dl class="rdf-values">
      <div><dt class="rdf-g">窗口平均 / Å²</dt><dd>${value(a)}</dd></div>
      <div><dt class="rdf-n">首帧起算 / Å²</dt><dd>${value(b)}</dd></div>
    </dl>
    <p>窗口用 ${r.origins} 个原点，${r.pairs} 个样本对。${r.lag===last?'尾端只剩一对帧，两种算法在此重合。':r.lag===0?'同帧相减，位移为零。':''}</p>
    <p>首帧起算用 ${v.selected_atoms} 个样本对，原帧 ${v.first} → ${r.frame}（步 ${v.steps[v.first-1]} → ${r.step}）。</p>
    <table aria-label="各轴及总均方位移，单位平方埃"><thead><tr><th scope="col">Å²</th><th scope="col">窗口平均</th><th scope="col">首帧起算</th></tr></thead>
    <tbody>${Object.entries(axes).map(([key,name])=>`<tr class="${axis===key?'msd-highlight':''}"><th scope="row">${name}</th>
      <td>${value(r.window[key])}</td><td>${value(r.single[key])}</td></tr>`).join('')}</tbody></table>`
}

export const pageSize=10
export function table(v,i,page,axis) {
  const offset=pageSize*page,pages=Math.ceil(v.rows.length/pageSize)
  const headers=['滞后帧','时间 / ps','步差','原帧','原步号','窗口原点','窗口样本对','窗口 / Å²','首帧 / Å²']
  return `<div class="row wrap between">
      <strong>${axes[axis]} · 第 ${page+1} / ${pages} 页</strong>
      <div class="row">${button('pagePrev','上一页','text',page===0?'disabled':'')}${button('pageNext','下一页','text',page===pages-1?'disabled':'')}</div>
    </div>
    <small>从原帧 ${v.first} 起算时，原帧和原步号列给出对应的终点。两种读数均采用图中所选分量。</small>
    <table><thead><tr>${headers.map(h=>`<th scope="col">${h}</th>`).join('')}</tr></thead>
      <tbody>${v.rows.slice(offset,offset+pageSize).map(r=>`<tr ${r.lag===i?'aria-current="true"':''}>
        <th scope="row">${button('row',r.lag,'outline',`data-index="${r.lag}" aria-label="查看滞后 ${r.lag} 帧"`)}</th>
        ${[fmt(r.time_ps,10),r.delta_steps,r.frame,r.step,r.origins,r.pairs,value(r.window[axis]),value(r.single[axis])].map((x,j)=>`<td data-label="${headers[j+1]}">${x}</td>`).join('')}
      </tr>`).join('')}</tbody>
    </table>`
}
