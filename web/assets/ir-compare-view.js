// Both verified readers share one presentation. The curve, source and
// explicit matches are supplied by the local ir-compare.mjs numerical module.
import {esc,icon,option} from './ui.js'

const button=(id,text,glyph='',cls='outline',attrs='')=>
  `<button type="button" id="ic-${id}" class="${cls}" data-ic="${id}" ${attrs}>${glyph?icon(glyph):''}${text}</button>`
const small=(id,label,glyph)=>button(id,'',glyph,'square',`aria-label="${label}" title="${label}"`)
export const number=n=>n===0?'0':Math.abs(n)<.0001||Math.abs(n)>=1e6?n.toExponential(4):String(+n.toPrecision(7))
export const delta=n=>n===null?'未配对':(n>0?'+':'')+number(n)
export const nameOf=(s,b)=>`${s.kind==='g09'?'振型':'组'} ${b.index}`
export const axisName=s=>s.kind==='g09'?'IR 强度 / km/mol':s.sticks.some(b=>b.y>0)?'峰组相对棒高（最大 100）':'峰组位置 · 不归一'
export const wave=(s,b)=>s.kind==='g09'?b.x.toFixed(4):number(b.x)
export const reason=(c,b)=>b.reason||(b.x<c.min||b.x>c.max?'超出曲线范围':'')
export const unitLabel=u=>({A:'吸光度 A',T:'透射比 T','%T':'百分透射比 %T'})[u]
const field=(id,label,options)=>`<label>${label}<select id="ic-${id}">${options.map(([value,text])=>option(value,text)).join('')}</select></label>`

export function intro(source) {
  return `<div class="ic-welcome">
    <h3>用采样点核对计算波数</h3>
    <p>选择本机两列 CSV、TSV 或 TXT，按原行号手动对照${source.kind==='g09'?' Gaussian IR 振型':'当前步长的 xTB 峰组'}。</p>
    <div class="row wrap">${button('file','选择曲线','upload','primary')}${button('demo','试用合成曲线','profile')}</div>
    <div class="ic-example">
      <small>教学用自造 %T 数据，无真实仪器测量。</small>
      ${button('sample','下载示例 CSV','download','text')}
    </div>
  </div>
  <small>曲线仅留在当前页面内存，不上传、不写入项目。请先确认有权使用。返回棒谱、换文件、切步长或预览过期后会清除本次对照。</small>
  <details><summary>支持的格式与单位</summary>
    <p>UTF-8，最多 2 MiB，2–50,000 个采样点。逗号或制表符分列，可有一行列名。波数（cm⁻¹）须严格递增或递减，大于 0 且不超过 50,000。</p>
    <p>另一列可用十进吸光度 A（绝对值 ≤ 100）、透射比 0 &lt; T ≤ 1 或百分透射比 0 &lt; %T ≤ 100。百分数先除以 100，再按 A = −log₁₀ T 转换。不猜列、不校准、不自动选峰。</p>
  </details>`
}
export function preview(raw,demo) {
  const unitOptions=[['','请选择'],...['A','T','%T'].map(u=>[u,unitLabel(u)])]
  const cells=raw.rows.map(r=>`<tr><th scope="row">${r.line}</th>${r.cells.map(t=>`<td>${esc(t)}</td>`).join('')}</tr>`).join('')
  return `<div class="row wrap between"><strong>${demo?'合成曲线 · 教学示例':'先核对原始列'}</strong>
    ${button('change','重选文件','back','text')}</div>
  <small>${raw.row_count} 行 · ${raw.delimiter===','?'逗号':'制表符'}分隔 · 前 ${raw.rows.length} 行</small>
  <table class="ic-preview"><thead><tr><th scope="col">原行</th><th scope="col">第 1 列</th><th scope="col">第 2 列</th></tr></thead>
    <tbody>${cells}</tbody></table>
  <div class="ic-fields">
    ${field('x','波数 / cm⁻¹',[['','请选择'],[1,'第 1 列'],[2,'第 2 列']])}
    ${field('y','另一列的读数',unitOptions)}
  </div>
  <label class="check"><input id="ic-header" type="checkbox">首行是列名</label>
  <small id="ic-convert"></small>
  <div id="ic-check" role="status"></div>
  <div class="row wrap">${button('parse','核对全表','check')}${button('use','用于对照','next','primary','disabled')}</div>
  <small>按原始数据逐行核对，不会自动纠正单位、跳过数据行或补零。</small>`
}
export const conversion=unit=>unit==='A'?'按十进吸光度原值绘制。':unit==='T'?'0 < T ≤ 1，转换为 A = −log₁₀ T。':
  unit==='%T'?'0 < %T ≤ 100，先除以 100，再用 A = −log₁₀ T。':'请手动指定波数列和另一列单位。'
export function summary(c) {
  return `<b>${c.synthetic?'合成教学曲线 · ':''}${c.count} 个采样点</b> · ${c.descending?'降序':'升序'}<br>
    ${c.min} – ${c.max} cm⁻¹ · ${unitLabel(c.y_unit)}<br>第 ${c.points[0].line} 行转换后 A = ${number(c.points[0].a)}`
}

export function graph(c,s,eligible) {
  const example=c.synthetic&&s.example&&s.kind==='g09'
  const active=s.sticks.filter(b=>b.x>0)
  return `<div class="row wrap between ic-tools">
      <strong>${c.synthetic?'合成曲线':'本地曲线'} · ${c.count} 点</strong>
      <div class="row ir-zoom">${small('out','缩小波数轴','minus')}<span id="ic-zoom"></span>${small('in','放大所选位置','plus')}
        ${button('reset','全图','','text')}${button('change','换曲线','','text')}</div>
    </div>
    <div id="ic-graph">
      <div class="ic-axis"><strong>吸光度 A</strong><span id="ic-apoint"></span></div>
      <div class="ic-axis-area" id="ic-line" role="slider" aria-label="按波数选择曲线采样点" aria-describedby="ic-tips" tabindex="0">
        <div id="ic-curve" aria-hidden="true"></div><div id="ic-pins" aria-hidden="true"></div><span id="ic-cursor" aria-hidden="true"></span>
      </div>
      <div class="ic-axis"><strong>${axisName(s)}</strong><span id="ic-bpoint"></span></div>
      <div class="ic-axis-area" id="ic-bars" ${active.length?'role="slider" tabindex="0" aria-label="按波数查看计算棒" aria-describedby="ic-tips"':''}>
        <div id="ic-sticks" aria-hidden="true"></div><span id="ic-current" aria-hidden="true"></span>
      </div>
      <div class="ic-x" id="ic-axis" aria-hidden="true"></div>
      <div class="ic-xname">波数 / cm⁻¹</div>
    </div>
    <small id="ic-tips">点或拖上图选原始行，点下图看振型。聚焦后按 ← → 逐个移动。${active.some(b=>reason(c,b))?'灰色仅供定位。':''}</small>
    <div class="row ic-jump">
      <select id="ic-by" aria-label="按什么定位采样点">${option('wave','波数')+option('line','原行号')}</select>
      <input id="ic-search" type="text" inputmode="decimal" autocomplete="off" maxlength="32" placeholder="cm⁻¹" aria-label="波数或原行号">
      ${button('locate','定位')}${example?button('try','试 1598','','text'):''}
    </div>
    <div id="ic-detail">
      <div id="ic-reading" aria-live="polite" aria-atomic="true"></div>
      <div class="row wrap ic-actions">
        ${button('pin','标记此点','plus')}
        ${button('pair','与此棒对照','','primary')}
        ${button('unpair','取消配对','','text')}
      </div>
    </div>
    <small>${example?'示例可试 1598 对振型 1。':''}${eligible.length?'仅手选对照，Δ = 采样波数 − 计算波数。':'本范围无可配对的正强度棒，仍可标记曲线。'}</small>`
}

export function readPoint(c,s,p,mode,stick,mark) {
  const why=stick?reason(c,stick):'当前振型不在正波数峰组内'
  const initial=s.kind==='g09'?'振型':'峰组'
  const source=stick?`${initial} ${stick.index} · ${wave(s,stick)} cm⁻¹`:'无正波数棒'
  const detail=s.kind==='g09'?
    (stick?`IR ${number(stick.y)} km/mol · 日志第 ${stick.line} 行`:''):
    (stick?`振型 ${stick.mode_indices.join('、')} · 当前 ${mode.index} · ${stick.y===null?'未归一':`相对棒高 ${number(stick.y)}`}`:'')
  const association=mark?.stick?`已对照${nameOf(s,mark.stick)} · Δ ${delta(mark.delta)} cm⁻¹`:mark?'已标记 · 未配对':'尚未标记'
  return `<div class="ic-both">
      <div><b>原行 ${p.line} · ${esc(p.raw_x)} cm⁻¹</b><small>${esc(p.raw_y)} ${unitLabel(c.y_unit)}${c.y_unit==='A'?'':` · A ${number(p.a)}`}</small></div>
      <div><b>${source}</b><small>${detail}</small></div></div>
    ${why?`<div class="ir-risk">${esc(why)}，仅供查看。</div>`:''}
    <div id="ic-match">${association}</div>`
}
export function footer(c,s) {
  return `<div class="ic-report row between wrap">
      <div><strong id="ic-count"></strong><small>ZIP 含完整曲线数表、计算棒、标记、SVG 与摘要，不含原日志、文件名或坐标。换曲线、${s.kind==='xtb'?'切步长、':''}离开对照均会清除标记。</small></div>
      <div class="row wrap">${button('clear','清空标记','','text')}${button('download','下载对照 ZIP','download','primary')}</div>
    </div>
    <div id="ic-report-status" role="status"></div>
    <div id="ic-marks"></div>
    <details class="ic-notes"><summary>对照依据与读图限制</summary>
      <p>${esc(s.label)}。${c.synthetic?'当前曲线为自造教学数据。':''}
        曲线从第 ${c.x_column} 列读取波数。${esc(conversion(c.y_unit))}采样点之间的连线仅供查看，密集区保留每一小段的极值作图。定位始终读取原行。</p>
      <p>只对照曲线范围内有正信号的计算棒。零值、非正波数、无法归一的组不能配对。${s.kind==='xtb'?'低于显示限的组仅标位置，组内振型不能单凭频率唯一辨认。':'Raman 活性不参与对照。'}吸光度与棒高的纵轴独立，不直接比较大小。</p>
      <p>上图定位最近的实际采样行，等距时取较低波数。下图点棒附近 10 像素内可定位，同波数再点切换，重叠时也可按号选择。仅移动光标不会认领配对。虚线圆点表示未配对标记，方点表示手动配对。</p>
      <p>Δ 为原始采样波数减计算波数（cm⁻¹）。只记录手选位置，不自动拟合、校准或认峰。样品环境、分辨率和谐振近似都会影响比较。回到原棒谱、切换步长或关闭后清除本次曲线和标记。</p>
      <small>曲线 SHA-256　${esc(c.sha256)}</small><small>计算 SHA-256　${esc(s.source_sha256)}</small>
    </details>`
}
export function marks(rows,s) {
  if(!rows.length) return ''
  return rows.map(({point:p,stick:b,delta:d},i)=>`<div class="ic-mark" data-line="${p.line}">
      <button type="button" class="text" data-ic="recall" data-i="${i}"><b>${i+1}</b>原行 ${p.line} · ${esc(p.raw_x)} cm⁻¹</button>
      <span>${b?`${nameOf(s,b)} · ${wave(s,b)} cm⁻¹${b.line?' · 日志行 '+b.line:''}`:'未配对'}</span>
      <strong>${b?'Δ '+delta(d)+' cm⁻¹':'—'}</strong>
      <div class="row">${b?`<button type="button" class="text" data-ic="detach" data-i="${i}" aria-label="取消原行 ${p.line} 的配对">取消配对</button>`:''}
      <button type="button" class="square" data-ic="remove" data-i="${i}" aria-label="删除原行 ${p.line} 的标记">${icon('trash')}</button></div></div>`).join('')
}

// Plot coordinates are screen-only. Always return the original sample object,
// never a position on the connecting line, a bucket or a rounded wave number.
export function nearest(points,x) {
  let lo=0,hi=points.length-1
  while(lo<hi) {
    const mid=(lo+hi)>>>1
    if(points[mid].x<x) lo=mid+1
    else hi=mid
  }
  return lo&&x-points[lo-1].x<=points[lo].x-x?lo-1:lo
}
export const visible=(r,x)=>x>=r.lo&&x<=r.hi
export const position=(r,x)=>100*(r.hi-x)/(r.hi-r.lo)
export function bounds(points,sticks) {
  const a=Math.min(points[0].x,...sticks.map(b=>b.x))
  const b=Math.max(points.at(-1).x,...sticks.map(b=>b.x))
  // A small margin keeps the end samples and stick heads inside the frame.
  const span=Math.max(b-a,1e-6),lo=Math.max(0,a-span*.025),hi=b+span*.025
  let top=-Infinity,bottom=Infinity
  for(const p of points) {top=Math.max(top,p.a);bottom=Math.min(bottom,p.a)}
  const pad=Math.max((top-bottom)*.08,1e-10)
  const base=Math.max(...sticks.map(b=>b.y||0),0)
  return {lo,hi,top:top+pad,bottom:bottom-pad,base}
}
export function zoomed(full,x,zoom) {
  if(zoom===1) return full
  const span=Math.min(full.hi-full.lo,Math.max((full.hi-full.lo)/zoom,Number.EPSILON*full.hi*32))
  const lo=Math.max(full.lo,Math.min(full.hi-span,x-span/2))
  return {...full,lo,hi:Math.min(full.hi,lo+span)}
}
export const ordinate=(r,p)=>100*(r.top-p.a)/(r.top-r.bottom)
export function tracePath(r,points) {
  const start=Math.max(0,nearest(points,r.lo)-1),end=Math.min(points.length-1,nearest(points,r.hi)+1)
  const path=[]
  // A dense region is drawn as an ordered min/max envelope, bounded even
  // for irregular spacing. Keep adjacent endpoints for clipping at the edges.
  const add=p=>path.push((path.length?'L':'M')+(position(r,p.x)*10).toFixed(3)+' '+ordinate(r,p).toFixed(4))
  if(end-start<4800) {
    for(let i=start;i<=end;i++) add(points[i])
  } else {
    add(points[start])
    let i=start+1
    while(i<end) {
      const bin=Math.floor(position(r,points[i].x)*20)
      let min=i,max=i
      while(i<end&&Math.floor(position(r,points[i].x)*20)===bin) {
        if(points[i].a<points[min].a) min=i
        if(points[i].a>points[max].a) max=i
        i++
      }
      add(points[Math.min(min,max)])
      if(min!==max) add(points[Math.max(min,max)])
    }
    add(points[end])
  }
  return path.join(' ')
}
const tickLabel=n=>Math.abs(n)>=1e5||Math.abs(n)>0&&Math.abs(n)<.001?n.toExponential(1):String(+n.toPrecision(4))
const tick=(at,n)=>`<span class="ic-rule" style="top:${at}%"><span title="${n}">${tickLabel(n)}</span></span>`
export function layers(c,r,points,sticks) {
  const path=tracePath(r,points)
  const center=(r.top+r.bottom)/2
  const labels=new Set([r.top,center,r.bottom].map(tickLabel)).size<3
    ?tick(50,center):tick(0,r.top)+tick(50,center)+tick(100,r.bottom)
  const line=labels+
    `<svg viewBox="0 0 1000 100" preserveAspectRatio="none" focusable="false">
      <path d="${path}" fill="none" stroke="currentColor" stroke-width="1.8" vector-effect="non-scaling-stroke"/></svg>`
  const bars=(r.base?tick(0,r.base)+tick(100,0):'')+sticks.filter(b=>visible(r,b.x)).map(b=>{
    const visibleHeight=b.y>0
    const h=visibleHeight?`height:${100*b.y/r.base}%`:''
    return `<span class="${visibleHeight?'ir-stick':'ir-muted'}${reason(c,b)?' ic-out':''}" data-ic-stick="${b.index}"
        style="left:${position(r,b.x)}%;${h}"></span>`
  }).join('')+(!r.base?'<small class="ir-none">本谱无可绘制的正棒高</small>':'')
  const span=r.hi-r.lo,precision=Math.min(12,Math.max(0,Math.ceil(Math.log10(8/span))))
  const ticks=Array.from({length:5},(_,i)=>{
    const n=r.hi-span*i/4
    return `<span style="left:${i*25}%" title="${n}">${Number(n.toFixed(precision))}</span>`
  }).join('')
  return {line,bars,ticks}
}
