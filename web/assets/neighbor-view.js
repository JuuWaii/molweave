import { $, $$, btn, esc, tool } from './ui.js'
import { sceneHTML } from './scene.js'

export const framePage=12
const percent=f=>+(100*f).toFixed(2)+'%'
const summaryValue=n=>+n.toFixed(3)
const longLabels=d=>d.cutoffs.some(v=>String(v).length>4)
const nearText=(d,f)=>`${d.element}${f.nearest_atom} · ${f.nearest_distance} Å`
const swap=(d,f,k)=>f.changed[k]&&f.counts[k]===d.frames[f.frame-2].counts[k]

export function controls({source:{st,count},r,example}) {
  const n=st.atoms.length
  return `<div id="neighbor-controls" class="stack">
    <div class="row between wrap">
      <div><strong>${esc(st.name)} · ${n} 个原子</strong>
        <small>原始 XYZ · ${count} 帧 · 轨迹 ${r.run_id}</small></div>
      <div class="row wrap">${n<=500?btn('neighborPick','在结构上选中心','cube','text','aria-controls="neighbor-picker" aria-expanded="false"'):''}
      ${example?btn('neighborExample','填入示例条件','layers','text'):''}</div></div>
    ${n<=500?`<div class="trajectory-pick" id="neighbor-picker" hidden>${sceneHTML()}</div>`:''}
    <div id="neighbor-inputs">
      <label>中心编号 <b id="neighbor-symbol"></b><input id="neighbor-center" inputmode="numeric"
        placeholder="1–${n}" autocomplete="off" aria-describedby="neighbor-note"></label>
      <label>近邻元素<select id="neighbor-element" aria-describedby="neighbor-note"></select></label>
      <label>截断距离（Å）<input id="neighbor-cutoffs" spellcheck="false" autocomplete="off"
        placeholder="1–3 个递增正数，用空格分隔" aria-describedby="neighbor-note"></label>
      ${btn('neighborPreview','本机统计','','primary','disabled')}
    </div>
    <small role="status" id="neighbor-note"></small></div>
    <div id="neighbor-result"></div>`
}

export function results({data:d,limit,index}) {
  const n=d.frame_count
  return `<div class="row between wrap">
    <h3 id="neighbor-heading" tabindex="-1">${d.center_element}${d.center} 周围的 ${d.element} · 共 ${d.candidate_count} 个候选原子</h3>
    ${btn('neighborZip','下载近邻摘要 ZIP','download','outline')}</div>
  <div id="neighbor-radii" class="${longLabels(d)?'long-cutoffs':''}" role="group" aria-label="切换图表使用的截断距离">
    ${d.summaries.map((s,k)=>btn('neighborRadius',
      `<b>≤ ${s.cutoff} Å</b><span title="平均近邻数 ${s.mean_count}">均值 ${summaryValue(s.mean_count)}</span><span>零近邻 ${s.empty_frames} 帧</span>`,
      '','',`data-i="${k}" aria-pressed="${!k}"`)).join('')}
  </div>
  <div class="neighbor-plots">
    <section>
      <div class="row between wrap"><strong id="neighbor-axis"></strong>
        ${btn('neighborSwap','定位近邻更替','next','text','aria-describedby="neighbor-changes"')}</div>
      <div id="neighbor-graph" aria-hidden="true"></div>
      <div class="row neighbor-navigation">
        ${tool('neighborPrev','上一原帧','back')}
        <input type="range" id="neighbor-range" min="1" max="${n}" aria-label="浏览原始帧" step="1">
        ${tool('neighborNext','下一原帧','next')}
        <label>原帧 <input id="neighbor-frame" type="number" required aria-describedby="neighbor-error" inputmode="numeric" min="1" max="${n}"> / ${n}</label>
      </div>
      <small id="neighbor-error" role="alert"></small>
      <small id="neighbor-changes"></small>
    </section>
    <section>
      <strong>近邻数分布</strong><small>占全部 ${n} 帧，含零近邻帧</small>
      <div id="neighbor-hist" role="group" aria-label="近邻数直方图"></div>
    </section>
  </div>
  <div class="neighbor-reading">
    <div><div id="neighbor-current" aria-live="polite" aria-atomic="true"></div>
      <div class="row wrap">${btn('neighborStructure','查看本帧结构','cube','text','aria-expanded="false" aria-controls="neighbor-structure"')}
        ${btn('frameOpen','以本帧另建项目','plus','text',`data-i="${index}"`)}</div></div>
    ${limit?`<div class="row between wrap neighbor-pick">
      <div>${btn('neighborToggle','','plus','text')}<small id="neighbor-order" role="status"></small></div>
      ${btn('neighborBatch','带到单点比较','layers','outline','aria-haspopup="dialog" disabled')}
    </div>`:''}
  </div>
  <section id="neighbor-structure" aria-label="原帧近邻结构" hidden></section>
  <div>
    <div class="row between wrap">
      <div id="neighbor-tabs" role="group" aria-label="查看明细">
        ${[['frames','逐帧'],['frame','本帧成员'],['atoms','逐原子']].map(([section,label])=>
          btn('neighborTable',label,'','',`data-section="${section}" aria-controls="neighbor-table"`)).join('')}
      </div>
      <div class="row neighbor-pages">
        ${tool('neighborBack','上一页','back')}<span id="neighbor-page" role="status"></span>${tool('neighborMore','下一页','next')}
      </div>
    </div>
    <div id="neighbor-table"></div>
  </div>
  <details><summary>统计口径、限制与导出</summary>
    ${d.warnings.map(text=>`<p>${esc(text)}</p>`).join('')}
    <p>位置和元素顺序由输入者核对。ZIP 含本次全部截断的逐帧、成员、逐原子与分布 CSV，以及 JSON、说明和校验文件。不会写回项目。若预览过期，请重新统计。</p>
    <small>原始 XYZ · SHA-256　<code>${d.trajectory_sha256}</code></small>
  </details>`
}

// One continuous path per layer, independent of the number of frames. A
// full-resolution row for every frame stays accessible by keyboard and page.
function graph(d,k) {
  const {frames,frame_count:n,summaries}=d,s=summaries[k]
  const max=Math.max(1,s.max_count),step=1000/n,width=+(step*Math.min(1,.78+n/500)).toFixed(3)
  let bars='',changes=''
  for(const [i,f] of frames.entries()) {
    const x=step*(i+.5)
    const y=108-100*f.counts[k]/max
    if(f.counts[k]) bars+=`M${+(x-width/2).toFixed(3)} 108V${+y.toFixed(4)}h${width}V108Z`
    if(swap(d,f,k)) changes+=`M${+x.toFixed(3)} 114v7`
  }
  const ticks=n<=6?frames.map(f=>f.frame):[1,Math.ceil(n/2),n]
  return `<div><span>${max}</span><span>0</span></div>
    <svg viewBox="0 0 1000 124" preserveAspectRatio="none">
      <path d="M0 8H1000M0 58H1000M0 108H1000" stroke="var(--edge)" stroke-dasharray="5 4"/>
      <path fill="var(--teal)" opacity=".68" d="${bars}"/>
      <path d="${changes}" stroke="var(--warning)" stroke-width="5" vector-effect="non-scaling-stroke"/>
      <line y1="1" y2="109" stroke="var(--ink)" stroke-width="2" vector-effect="non-scaling-stroke"/>
    </svg>
    <small>帧</small><div class="neighbor-ticks">${ticks.map(frame=>
      `<span style="left:clamp(5px, ${100*(frame-.5)/n}%, 100% - 16px)">${frame}</span>`).join('')}</div>`
}
export function showCutoff(c) {
  const {data:d,k}=c,s=d.summaries[k]
  $$('#neighbor-radii button').forEach((b,i)=>b.setAttribute('aria-pressed',String(i===k)))
  $('#neighbor-axis').textContent=`近邻数 · ≤ ${s.cutoff} Å`
  $('#neighbor-graph').innerHTML=graph(d,k)
  const jumps=$('[data-act=neighborSwap]')
  jumps.hidden=!s.same_count_changes
  jumps.title='定位与上一帧相比，近邻数相同但原子编号有变化的帧'
  $('#neighbor-changes').innerHTML=`范围 ${s.min_count}–${s.max_count} 个 · 成员变化 ${s.changes} 次${s.same_count_changes?`，其中 <b>${s.same_count_changes} 次数量不变，近邻已更换</b>。点「定位近邻更替」逐帧查看。`:''}`
  const hist=$('#neighbor-hist')
  hist.innerHTML=s.histogram.map(h=>`<div><span>${h.count} 个</span>
    <span><i style="width:${100*h.fraction}%"></i></span><span>${h.frames} 帧 · ${percent(h.fraction)}</span></div>`).join('')
  hist.tabIndex=s.histogram.length>4?0:-1
  hist.scrollTop=0
  showFrame(c)
}

function comparison(d,f,k) {
  if(f.frame===1) return '首帧'
  if(!f.changed[k]) return '未变'
  if(swap(d,f,k)) return '<b>近邻更替</b>'
  const delta=f.counts[k]-d.frames[f.frame-2].counts[k]
  return (delta>0?'+':'')+delta+' 个'
}
export function showFrame(c) {
  const {data:d,frame,k,ids,limit}=c,f=d.frames[frame-1],n=f.counts[k]
  const line=$('#neighbor-graph line')
  for(const attr of ['x1','x2']) line.setAttribute(attr,1000*(frame-.5)/d.frame_count)
  $('#neighbor-range').value=frame
  $('#neighbor-range').setAttribute('aria-valuetext',`第 ${frame} 帧，${n} 个近邻`)
  $('#neighbor-error').textContent=''
  $('#neighbor-frame').value=frame
  $('[data-act=frameOpen]',$('#neighbor-result')).dataset.frame=String(frame)
  $('[data-act=neighborPrev]').disabled=frame===1
  $('[data-act=neighborNext]').disabled=frame===d.frame_count
  $('#neighbor-current').innerHTML=`<strong>原帧 ${frame} · ${n} 个近邻</strong> <span>${comparison(d,f,k)}</span>${swap(d,f,k)?' · 数量不变，原子编号已变':''}
    <div>最近 ${nearText(d,f)}${n?'':'（截断外）'}</div>`
  if(limit) {
    const active=ids.includes(frame),toggle=$('[data-act=neighborToggle]')
    toggle.textContent=`${active?'移除':'选入'}原帧 ${frame}`
    toggle.setAttribute('aria-pressed',String(active))
    toggle.disabled=!active&&ids.length===limit
    $('#neighbor-order').textContent=ids.length?`已选 ${ids.length} / ${limit}　${ids.join(' → ')}`:
      `GFN2-xTB · 手选 ${limit===2?'2':'2–'+limit} 帧，另行预览与授权`
    $('[data-act=neighborBatch]').disabled=ids.length<2
  }
  showTable(c)
}

export function memberChange(d,k,[current,other]) {
  if(!current||!other||current.offset||other.offset||current.preview_id!==d.preview_id||
    other.preview_id!==d.preview_id||Math.abs(current.frame-other.frame)!==1) return ''
  const [a,b]=current.frame<other.frame?[current,other]:[other,current]
  if(!d.frames[b.frame-1].changed[k]||[a,b].some(p=>p.rows.length<d.frames[p.frame-1].counts[k])) return ''
  const ids=p=>p.rows.filter(r=>r.inside[k]).map(r=>r.atom)
  const before=ids(a),after=ids(b)
  const diff=(x,y)=>x.filter(n=>!y.includes(n)).map(n=>d.element+n).join('、')||'无'
  return `原帧 ${a.frame} → ${b.frame}（≤ ${d.cutoffs[k]} Å）· 进入 ${diff(after,before)} · 离开 ${diff(before,after)}`
}

export function showTable({data:d,k,frame,section,offset,page,recentMembers}) {
  const frames=section==='frames',members=section==='frame'
  const total=frames?d.frame_count:d.candidate_count,size=frames?framePage:50
  $$('#neighbor-tabs button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.section===section)))
  $('#neighbor-page').textContent=`${offset+1}–${Math.min(offset+size,total)} / ${total}`
  $('.neighbor-pages').hidden=total<=size
  $('[data-act=neighborBack]').disabled=offset===0
  $('[data-act=neighborMore]').disabled=offset+size>=total
  const compact=longLabels(d)
  const radii=d.cutoffs.map((v,i)=>`<th scope="col" ${k===i?'class="chosen"':''} title="≤ ${v} Å">${
    compact?'截断 '+(i+1):`≤ ${v} Å`}</th>`).join('')
  let hint,head,rows
  if(frames) {
    hint=`各截断内的近邻数。成员变化按 ≤ ${d.cutoffs[k]} Å 与上一原帧比较。点帧号可定位。`
    head=`<th scope="col">原帧</th>${radii}<th scope="col">成员变化</th><th scope="col">最近候选 · Å</th>`
    rows=d.frames.slice(offset,offset+size).map(f=>`<tr ${f.frame===frame?'aria-current="true"':''}>
      <th scope="row">${btn('neighborFrame',f.frame,'','text',`data-i="${f.frame}" aria-label="定位原帧 ${f.frame}"`)}</th>
      ${f.counts.map((n,i)=>`<td class="${i===k?'chosen':''}">${n}</td>`).join('')}
      <td>${comparison(d,f,k)}</td><td><span class="neighbor-mobile">最近 </span>${nearText(d,f)}</td></tr>`).join('')
  } else {
    hint=members?`原帧 ${frame} · 全部 ${total} 个候选，按距离升序。用未舍入值判定，等于截断也在内。`:
      `每个候选的出现帧数与占比，分母为全部 ${d.frame_count} 帧。包含从未进入截断的原子。`
    hint+='点原子编号查看它在本帧的位置。'
    if(members) {
      const change=memberChange(d,k,recentMembers)
      if(change) hint+=`<strong class="neighbor-change">${change}</strong>`
    }
    head=`<th scope="col">原子</th>${members?'<th scope="col">距离 · Å</th>':''}${radii}`
    rows=page.rows.map(r=>`<tr><th scope="row">${btn('neighborInspect',d.element+r.atom,'','text',
        `data-atom="${r.atom}" aria-label="查看 ${d.element}${r.atom} 在原帧 ${frame} 的位置"`)}</th>${members?`<td>${r.distance}<span class="neighbor-mobile"> Å</span></td>`:''}
      ${d.cutoffs.map((_,i)=>`<td class="${i===k?'chosen':''}">${members?(r.inside[i]?'内':'外'):
        `${r.occurrences[i]} 帧<small>${percent(r.fractions[i])}</small>`}</td>`).join('')}</tr>`).join('')
  }
  if(compact) hint+=`<span class="neighbor-legend">${d.cutoffs.map((v,i)=>
    `<span>截断 ${i+1} ≤ ${v} Å</span>`).join('')}</span>`
  $('#neighbor-table').innerHTML=`<table class="${section}" style="--radii:${d.cutoffs.length}"><caption>${hint}</caption><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`
}
