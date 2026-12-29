// The two traces share a distance axis. g is a shell average at mid;
// N is evaluated strictly below hi, never at the midpoint.
import { btn, esc, icon, option } from './ui.js'

const action=(id,label,style='text',more='')=>`<button type="button" class="${style}" data-rdf="${id}" ${more}>${label}</button>`
const number=(id,title,example,mode='decimal')=>`<label>${title}
  <input id="rdf-${id}" type="text" inputmode="${mode}" autocomplete="off" spellcheck="false" placeholder="${example}" aria-describedby="rdf-hint"></label>`
export const rdfEntry=()=>`<div class="gm-shortcut">
  <small>已有恒定正交盒轨迹？独立统计 g(r) 和累计近邻数，不写入项目。</small>
  ${btn('periodicRdfOpen','周期径向分布','cube','text','aria-haspopup="dialog"')}</div>`

export function start() {
  return `<div id="rdf-root">
    <div id="rdf-body">
      <section id="rdf-input" class="rdf-stack">
        <div class="row wrap between"><h3 tabindex="-1">从多帧 XYZ 开始</h3>
          ${action('example',icon('layers')+'用手工示例','outline')}</div>
        <p>按距离统计 A 周围的 B 如何分布，每个 A 平均有几个近邻。只在本机临时分析，不写入项目。</p>
        <div>
          <div class="row between wrap"><label for="rdf-text">普通 XYZ（Å）</label>
            <input type="file" id="rdf-file" accept=".xyz" hidden>
            ${action('file',icon('upload',16)+'选择 XYZ')}</div>
          <textarea id="rdf-text" dir="ltr" rows="7" spellcheck="false" autocomplete="off" autocorrect="off" autocapitalize="off"
            aria-describedby="rdf-format" placeholder="粘贴至少两帧。每帧依次写原子数、注释行、元素及 x y z。"></textarea>
          <small id="rdf-format">仅限非生物体系。三向周期，盒长恒定且与坐标轴平行。所有帧须等权、同编号、同元素顺序。</small>
        </div>
        <div id="rdf-replace" hidden>
          <p id="rdf-prompt"></p>
          <div class="row wrap end">${action('keep','保留输入')}${action('replace','确认替换','outline')}</div>
        </div>
        <details><summary>输入与规模限制</summary>
          <p>UTF-8，最多 8 MiB。2–2,000 帧，每帧 2–2,048 个原子，所有位置合计最多 20 万。每帧检查所有不同原子对，合计最多 1,250 万对。</p>
          <p>每帧第二行可为空，但不能省略。坐标绝对值最多 100,000 Å，小数最多 12 位。拒绝扩展 XYZ、变盒、额外列与重合原子。文件中的注释也会交给本机核对，请先移除敏感内容。</p>
        </details>
        <div class="row wrap between"><small>跨边界示例为手工构造，无需计算引擎。</small>
          ${action('inspect','核对帧与元素'+icon('next',16),'primary')}</div>
      </section>
      <section id="rdf-setup" class="rdf-stack" hidden></section>
      <section id="rdf-results" class="rdf-stack" hidden></section>
    </div>
    <div id="rdf-status" role="status" tabindex="-1"></div>
    <div id="rdf-wait" hidden>${icon('spinner')}<span></span>${action('stop','取消等待','outline')}</div>
  </div>`
}

const sourceKinds={example:'手工示例 · 非平衡',test:'教学或测试构造',md:'等间隔、等权 MD 采样'}
const demo=`<p class="rdf-demo">手工构造的 4 帧 Ar / Ne，用来核对跨盒与分箱边界。第一帧有一个 Ne 的最近镜像距 Ar 为 1 Å，按示例分箱应计入 [1, 2) Å。未模拟平衡过程，无实验数据。</p>`
const math=`<details><summary>怎样计数和归一化？</summary>
  <p>取所选元素的全部原子。每帧按正交盒最小镜像测距，统计 [下沿, 上沿) 中的有向对 H，恰在最外沿的对排除。A 与 B 相同时排除自身，两个方向各计一次。无拓扑排除，分子内原子对也参与。</p>
  <p>F 为帧数，V 为盒体积，Nₐ 和 Nᵦ 为每帧两类原子数。有效目标数 M = Nᵦ，同元素时减 1。每壳体积 ΔV = 4π(上沿³ − 下沿³) / 3。</p>
  <p>g = H × V / (F × Nₐ × M × ΔV)，表示相对于均匀分布的密度比。N(&lt;上沿) = 累计 H / (F × Nₐ)，单位为个 / 中心。短轨迹、非平衡或界面体系的峰形不能当作均匀体相证据。</p>
</details>`

export function setup(s) {
  const select=(id,label,value)=>`<label>${label}
    <select id="rdf-${id}">${option('','请选择')+s.elements.map(e=>option(e.symbol,e.symbol+' × '+e.count,s.example?value:'')).join('')}</select></label>`
  return `<div class="row between wrap"><h3 tabindex="-1">${s.frames} 帧 · 每帧 ${s.atoms} 个原子</h3>
      ${action('source',icon('edit',15)+'查看或更换轨迹')}</div>
    ${s.example?demo:''}
    <div class="rdf-fields">
      ${select('a','中心 A','Ar')}${select('b','近邻 B','Ne')}
      <label>轨迹来源<select id="rdf-kind" ${s.example?'disabled':''}>
        ${s.example?option('example',sourceKinds.example):option('','请选择')+option('md',sourceKinds.md)+option('test',sourceKinds.test)}
      </select></label>
    </div>
    <div class="rdf-fields rdf-box">
      ${['x','y','z'].map(k=>number(k,k.toUpperCase()+' 边长 / Å','1–1000')).join('')}
    </div>
    <div class="rdf-fields rdf-bins">
      ${number('radius','最大半径 / Å','≥ 0.01')}
      ${number('bins','等宽分箱数','1–500','numeric')}
      <small id="rdf-hint" role="status"></small>
    </div>
    ${math}
    <label class="check"><input id="rdf-consent" type="checkbox" autocomplete="off">
      已核实有权使用的非生物轨迹、采样来源、Å 单位、恒定正交盒、三向周期和同编号等权帧。示例或非平衡数据仅作演示。</label>
    <div class="row wrap between">
      <small>计算前检查 ${s.pairs.toLocaleString('zh-CN')} 个原子对是否重合。</small>
      ${action('run',icon('profile')+'在本机计算','primary','disabled')}</div>`
}

export function fmt(x,n=6) {
  if(!Number.isFinite(x)) return '—'
  if(x===0) return '0'
  const rounded=Number(x.toPrecision(n))
  return Math.abs(rounded)>=1e5||Math.abs(rounded)<1e-4?rounded.toExponential().replace('e+','e'):String(rounded)
}
const num=(x,n)=>`<span title="${x}">${fmt(x,n)}</span>`
const range=r=>{
  const lo=fmt(r.lo,12),hi=fmt(r.hi,12)
  return (Number(lo)===r.lo&&Number(hi)===r.hi?'':'约 ')+`[${lo}, ${hi})`
}
export const pageSize=10

export function shellInfo(v,i) {
  const r=v.rows[i]
  const cells=z=>`<td>${z.count}</td><td>${num(z.g)}</td><td>${num(z.n)}</td>`
  return `<div class="row wrap between"><h4>第 ${r.index} 壳</h4><b>${range(r)} Å</b></div>
    <dl class="rdf-values">
      <div><dt>壳内计数 H</dt><dd>${r.count}</dd></div>
      <div><dt>累计计数</dt><dd>${r.cumulative}</dd></div>
      <div><dt>径向分布 g</dt><dd class="rdf-g">${num(r.g,8)}</dd></div>
      <div><dt>累计近邻数 N</dt><dd class="rdf-n">${num(r.n,8)}</dd></div>
    </dl>
    <p>严格小于本壳上沿时，每个 ${v.center} 平均有 ${num(r.n)} 个 ${v.neighbor} 近邻。</p>
    <table aria-label="同一壳前后段对照">
      <thead><tr><th scope="col">帧号</th><th scope="col">H</th><th scope="col">g</th><th scope="col">N</th></tr></thead>
      <tbody>${v.blocks.map(b=>`<tr><th scope="row">${b.first}–${b.last}</th>${cells(b.rows[i])}</tr>`).join('')}</tbody>
    </table>
    <small>两段各用本段帧数归一，供检查采样差异。不能据此给出误差或认定平衡。</small>`
}

export function precision(v,i) {
  const r=v.rows[i]
  return `<p>壳范围 [${r.lo}, ${r.hi}) Å · 中点 ${r.mid} Å · 壳体积 ${r.shell_volume} Å³</p>
    <p>上沿按 ${v.radius} × ${r.index} / ${v.bins} Å 确定。仅显示可能舍入，分箱不使用显示值。</p>
    <p>全部帧　g = ${r.g}，N = ${r.n}</p>${v.blocks.map(b=>
      `<p>第 ${b.first}–${b.last} 帧　g = ${b.rows[i].g}，N = ${b.rows[i].n}</p>`).join('')}`
}

export function shellTable(v,page,i) {
  const start=page*pageSize,pages=Math.ceil(v.rows.length/pageSize)
  return `<table class="rdf-data" aria-label="全部帧的逐壳结果">
    <thead><tr><th scope="col">壳号</th><th scope="col">范围 / Å</th><th scope="col">H</th>
      <th scope="col">g</th><th scope="col">累计 H</th><th scope="col">N</th></tr></thead>
    <tbody>${v.rows.slice(start,start+pageSize).map(r=>`<tr data-index="${r.index}" ${r.index===i+1?'aria-current="true"':''}>
        <th scope="row">${action('select',String(r.index),'outline',`data-index="${r.index}" aria-label="查看第 ${r.index} 壳"`)}</th>
        <td>${range(r)}</td><td>${r.count}</td><td>${num(r.g)}</td><td>${r.cumulative}</td><td>${num(r.n)}</td></tr>`).join('')}
    </tbody></table>
    ${pages>1?`<div class="row end">${action('prev','上一页','text',page?'':'disabled')}<small>${page+1} / ${pages}</small>${action('next','下一页','text',page+1<pages?'':'disabled')}</div>`:''}`
}

export function results(v) {
  return `<div class="row wrap between">
      <div><h3 tabindex="-1">${v.center} → ${v.neighbor}　${v.frames} 帧 · ${sourceKinds[v.source_type]}</h3>
        <small>正交盒 ${v.box.join(' × ')} Å · ${v.bins} 壳 · 壳宽 ${num(v.bin_width,10)} Å · r &lt; ${v.radius} Å</small></div>
      ${action('edit',icon('edit',16)+'修改条件','outline')}</div>
    ${v.rows.at(-1).cumulative?'':'<p class="rdf-demo">半径内计数为零。请核对元素、单位与盒长，再按需调整半径。不能据此推断不存在相互作用。</p>'}
    <div class="rdf-reading">
      <div>
        <div id="rdf-plot"></div>
        <div class="rdf-slider">
          ${action('left',icon('back'),'square','aria-label="上一壳"')}
          <input id="rdf-shell" aria-label="选择距离壳" type="range" min="1" max="${v.bins}" value="1" step="1">
          ${action('right',icon('next'),'square','aria-label="下一壳"')}
        </div>
        <small>点图或用滑杆、方向键选壳。上图按壳中点，下图按上沿读数。蓝色虚线只引导视线。</small>
      </div>
      <aside class="rdf-side"><div id="rdf-detail"></div>
        <details><summary>核对未缩写数值</summary><div id="rdf-precision"></div></details></aside>
    </div>
    <div class="rdf-delivery">
      <label class="check"><input type="checkbox" autocomplete="off" id="rdf-share">
        <span>确认附上全部帧坐标、元素顺序与 XYZ 摘要。分享前请核对。
          <small>ZIP 含参数、CSV、JSON、SVG、说明和校验，移除原注释。</small></span></label>
      ${action('download',icon('download')+'下载复核 ZIP','primary','disabled')}
    </div>
    <details id="rdf-list"><summary>逐壳数表 · 全部帧</summary><div id="rdf-table"></div></details>
    <details><summary>参数、来源与计算边界</summary>
      <p>每帧 ${v.atoms} 个原子，${v.center} 中心 ${v.n_a} 个，${v.neighbor} 目标 ${v.n_b} 个，每中心有效目标 ${v.effective_b} 个。V = ${v.volume} Å³。</p>
      <p>提交的 XYZ · SHA-256　<code>${v.source_sha256}</code></p>
      ${v.notes.map(note=>`<p>${esc(note)}</p>`).join('')}
    </details>
    ${math}
    <small>含分子内原子对。不能从峰位自动确定第一壳、键合或价态。${v.example?'手工示例仅用于核对边界，不代表体相或实验。':''}</small>`
}

// Orthogonal, aligned plots. The zero-count case keeps a visible zero axis.
const left=57,pad=19
export function chartLayout(width,v) {
  const w=Math.max(234,Math.round(width)),span=w-left-pad,dx=span/v.bins
  const top=32,base=151,lower=198,bottom=295
  const gMax=Math.max(...v.rows.map(r=>r.g))||1,nMax=v.rows.at(-1).n||1
  return {w,span,dx,top,base,lower,bottom,gMax,nMax,
    mid:i=>left+(i+.5)*dx,hi:i=>left+(i+1)*dx,
    g:i=>base-(base-top)*v.rows[i].g/gMax,n:i=>bottom-(bottom-lower)*v.rows[i].n/nMax}
}
export function nearestBin(v,L,x,y) {
  const pos=(x-left)/L.dx-(y<(L.base+L.lower)/2?0:.5)
  return Math.max(0,Math.min(v.bins-1,Math.floor(pos+1e-10)))
}

export function marker(L,i) {
  const h=L.hi(i),m=L.mid(i),g=L.g(i),n=L.n(i)
  return `<rect x="${h-L.dx}" y="${L.top}" width="${L.dx}" height="${L.base-L.top}" class="rdf-band"/>
    <path d="M${m} ${L.top}V${L.base} M${h} ${L.lower}V${L.bottom}" class="rdf-mark"/>
    <circle cx="${m}" cy="${g}" r="5" class="rdf-g"/>
    <circle cx="${h}" cy="${n}" r="5" class="rdf-n"/>`
}
export function chart(v,L,i) {
  const {w,span,dx,top,base,lower,bottom}=L
  const scale=(limit,y0,y1)=>[0,.5,1].map(t=>{
    const y=y1-(y1-y0)*t
    return `<path d="M${left} ${y}h${span}" class="rdf-guide"/>
      <text x="${left-7}" y="${y+4}" text-anchor="end">${fmt(limit*t,3)}</text>`
  }).join('')
  const cap=Math.max(2,Math.min(6,Math.floor(span/65)))
  const ticks=[6,5,4,3,2].find(n=>n<=cap&&v.bins%n===0)||Math.min(4,cap)
  const xs=Array.from({length:ticks+1},(_,k)=>{
    const x=left+span*k/ticks
    return `<text x="${x}" y="315" text-anchor="${k===ticks?'end':'middle'}">${fmt(v.radius*k/ticks,4)}</text>`
  })
  const d=v.rows.map((r,k)=>`M${L.mid(k)-dx/2} ${base}V${L.g(k)}h${dx}V${base}Z`).join('')
  const dots=v.rows.map((r,k)=>`<circle cx="${L.hi(k)}" cy="${L.n(k)}" r="${Math.min(3,Math.max(.85,dx*.32))}"/>`)
  return `<svg viewBox="0 0 ${w} 343" role="img" aria-label="${v.center} 到 ${v.neighbor} 的径向分布和累计近邻数，下方滑杆可逐壳读取">
    <text x="2" y="15" class="rdf-g">g(r)　径向分布 · 无量纲</text>
    ${scale(L.gMax,top,base)}${scale(L.nMax,lower,bottom)}
    <g class="rdf-g"><path d="${d}" fill-opacity=".25"/>
      <path d="${v.rows.map((_,k)=>`M${L.hi(k)-dx} ${L.g(k)}h${dx}`).join('')}" fill="none" stroke="currentColor" stroke-width="2"/></g>
    <text x="2" y="182" class="rdf-n">N(&lt;r)　累计近邻数 · 个 / 中心</text>
    <g class="rdf-n">
      <polyline points="${v.rows.map((_,k)=>L.hi(k)+','+L.n(k)).join(' ')}" stroke="currentColor" fill="none" stroke-dasharray="3 3"/>
      ${dots.join('')}</g>
    ${xs.join('')}<text x="${left+span/2}" y="337" text-anchor="middle">距离 r / Å</text>
    <g id="rdf-marker">${marker(L,i)}</g>
  </svg>`
}
