import { $, $$, esc, option, tool } from './ui.js'
import { hkl, kind, mountPlot, parseHKL, peakGroups, rounded } from './xrd-plot.js'

const pageSize=7
const quantity=(x,digits)=>x==null?'—':`<span title="${x}">${rounded(x,digits)}</span>`
const stateLabel=p=>p.status==='cancelled'?'整组相消':
  p.cancelled_count?`${kind[p.status]} · 部分相消`:kind[p.status]
const peakLabel=p=>`#${p.index} · ${rounded(p.two_theta,10)}° · ${stateLabel(p)}`
const complex=([a,b])=>`${quantity(a)} ${b<0?'−':'+'} ${quantity(Math.abs(b))}i`

function phase(v,r) {
  const weighted=v.mode==='it92'
  return `<summary>逐元素相位和${weighted?'与结构因子':''}</summary>
    <p>按相同元素分别将 exp(+2πi h·u) 相加。u 是分数坐标，h 代表 (h k l)。各元素相位和的模均 ≤ 10⁻⁸ × 该元素原子数，才列为相消。</p>
    <div class="xr-phase">${v.elements.map((el,i)=>`<div>
      <strong>${esc(el)} × ${v.element_counts[i]}</strong><span>${complex(r.phase[i])}</span>
      <small>模 ${quantity(Math.hypot(...r.phase[i]))}${weighted?' · f₀ = '+quantity(r.f0[i])+' e':''}</small>
    </div>`).join('')}</div>
    ${weighted?`<p>F = ${complex(r.f)} e<br>|F|² = ${quantity(r.f2,10)} e²</p>
    <small>IT92 中性原子 f₀(s²) 乘各元素相位和，再加总得到复数 F。s² = ${quantity(r.s2)} Å⁻²。</small>`:
    '<small>未引入原子散射因子。若有元素未相消，仍不能由几何判断该反射的强弱。</small>'}
    <p>例如金刚石型硅的 (2 0 0) 和 (2 2 2) 按元素相消。岩盐型 NaCl 要把 Na 和 Cl 分开求和，不能套用硅的结果。</p>`
}

function detail(v,p,r,groups) {
  const weighted=v.mode==='it92'
  const position=p.rows.indexOf(r)
  const other=[groups[p.index-2],groups[p.index]].filter(Boolean).sort((x,y)=>
    Math.abs(x.two_theta-p.two_theta)-Math.abs(y.two_theta-p.two_theta))[0]
  return `<div class="xr-reading" aria-live="polite" aria-atomic="true">
      <div class="row between wrap"><strong>#${p.index}　${hkl(r)}</strong><span class="badge${r.cancelled?' amber':''}">${r.cancelled?'本项相消':'本项未相消'}</span></div>
      <div class="xr-values"><span><small>2θ (°)</small>${quantity(r.two_theta,10)}</span>
        <span><small>d (Å)</small>${quantity(r.d,9)}</span></div>
      <p>组内共 ${p.multiplicity} 项（含正负指标），相消 ${p.cancelled_count} 项。</p>
      ${weighted?`<div class="xr-values"><span><small>组 Σ|F|² (e²)</small>${quantity(p.sum_f2)}</span>
        <span><small>组相对权重</small>${quantity(p.relative)}</span></div>`:''}
      ${other?`<small>最近角组 #${other.index} 相差 ${quantity(Math.abs(other.two_theta-p.two_theta))}°</small>`:''}
    </div>
    <label>查看同组的 h k l<select id="xr-member">${p.rows.map((a,i)=>
      option(i,hkl(a)+(a.cancelled?' · 相消':'')+'　'+(i+1)+' / '+p.rows.length,position)).join('')}</select></label>
    <details id="xr-phase">${phase(v,r)}</details>
    <details id="xr-values"><summary>本项数值与组内范围</summary>
      <p>2θ = ${r.two_theta}°<br>d = ${r.d} Å<br>s² = ${r.s2} Å⁻²</p>
      ${weighted?`<p>F 实部 ${r.f[0]} e<br>F 虚部 ${r.f[1]} e<br>|F|² = ${r.f2} e²</p>`:''}
      <p>组内角差 ${p.rows.at(-1).two_theta-p.two_theta}°。以组首角为准，10⁻⁷° 内一并计数。按记录值显示，末位不代表测量精度。</p></details>`
}

function table(v,groups,page,current) {
  const total=Math.ceil(groups.length/pageSize),start=page*pageSize,weighted=v.mode==='it92'
  return `<div class="row between wrap"><strong>逐组核对</strong>
    <div class="row">${tool('xrdPrev','上一页','back',!page?'disabled':'')}
      <select id="xr-page" aria-label="角组分页">${Array.from({length:total},(_,i)=>
        option(i,(i+1)+' / '+total+' 页',page)).join('')}</select>
      ${tool('xrdNext','下一页','next',page===total-1?'disabled':'')}</div></div>
    <table class="xr-table"><thead><tr><th>组号 · 代表项</th><th>2θ (°)</th><th>d (Å)</th>
      <th>重数</th><th>分类</th>${weighted?'<th>相对权重</th>':''}</tr></thead>
      <tbody>${groups.slice(start,start+pageSize).map(g=>`<tr class="${g.index===current?'xr-active':''}">
        <th scope="row"><button type="button" data-act="xrdRow" data-i="${g.index}" aria-pressed="${g.index===current}">#${g.index}　${hkl(g.lead)}</button></th>
        <td data-key="2θ (°)">${quantity(g.two_theta,10)}</td>
        <td data-key="d (Å)">${quantity(g.d,9)}</td>
        <td data-key="重数">${g.multiplicity}</td><td data-key="分类">${stateLabel(g)}</td>
        ${weighted?`<td data-key="相对权重">${quantity(g.relative)}</td>`:''}
      </tr>`).join('')}</tbody></table>
    <small>角度和 d 取组内首项，代表项只是本组的一个真实指标。重数包含本组所有 h k l，等角未必对称等价。点组号回图核对。</small>`
}

export function plotArea(v) {
  if(!v.peak_count) return `<div class="xr-blank"><h3>窗口内没有非零 h k l</h3>
    <p>请扩大 2θ 范围，或核对波长和晶胞单位。仍可保存或下载这次空窗口的几何记录。</p></div>`
  const weighted=v.mode==='it92'
  const hasScale=weighted&&v.peaks.some(g=>g.relative!=null&&g.status!=='cancelled')
  const missing=v.cancelled_count===v.reflection_count
  return `<div class="xr-columns">
    <section class="xr-chart">
      <div class="row between wrap"><h3>${hasScale?'相对结构因子权重':'几何峰位'}</h3>
        <button type="button" class="text" data-act="xrdZoom" aria-pressed="false" ${v.peak_count<2?'disabled':''}>局部放大</button></div>
      <small id="xr-legend">${!missing?`<b>┃</b> ${hasScale?'Σ|F|²，窗口最大值为 100':'等高标记位置，无强度含义'}　`:''}
        <em>×</em> ${v.peaks.some(g=>g.cancelled_count&&g.status!=='cancelled')?'含相消项':'整组相消'}${hasScale&&v.peaks.some(g=>g.status==='weak')?'　◇ 弱项（&lt; 0.01）':''}</small>
      <div id="xr-plot" role="slider" aria-label="选择 2θ 角组" aria-describedby="xr-legend xr-keys"
        aria-valuemin="1" aria-valuemax="${v.peak_count}" tabindex="0"></div>
      <div class="row between" id="xr-jump">
        ${tool('xrdBack','上一角组','back')}<strong id="xr-picked"></strong>${tool('xrdForward','下一角组','next')}</div>
      <small id="xr-keys">点图或用 ← → 选组。密集处可放大或逐组核对。${missing?'窗口内各项均相消。':''}${weighted&&!hasScale?'无可归一的正权重。':''}</small>
      <div class="xr-find">
        <label for="xr-hkl">查 h k l</label>
        <input id="xr-hkl" type="text" maxlength="32" placeholder="例 1 1 −1" spellcheck="false" autocomplete="off">
        <button type="button" class="outline" data-act="xrdFind">定位</button>
      </div>
      <small id="xr-found" role="status"></small>
      <div id="xr-quick" class="row wrap"></div>
    </section>
    <section id="xr-detail"></section>
  </div><section id="xr-list"></section>`
}

export function mountPeaks(root,v,initial) {
  if(!v.peak_count) return
  const groups=peakGroups(v),find=s=>$(s,root)
  const plot=find('#xr-plot'),input=find('#xr-hkl'),note=find('#xr-found'),detailBox=find('#xr-detail')
  const tableBox=find('#xr-list'),toggle=find('[data-act=xrdZoom]')
  const index=new Map(v.reflections.map(r=>[r.hkl.join(' '),r]))
  const suggestions=['1 1 1','2 2 0','2 0 0','2 2 2'].filter(s=>index.has(s))
  find('#xr-quick').innerHTML=suggestions.map(s=>`<button class="xr-chip" type="button" data-act="xrdHKL" data-hkl="${s}">(${s})</button>`).join('')
  let current,member,page=-1,zoom=false
  const chart=mountPlot(plot,v,groups,pick)
  function pick(id,r,focus=false) {
    const g=groups[id-1]
    if(!g) return
    current=id
    member=r||g.lead
    chart.update(id,member,zoom)
    note.textContent=''
    note.classList.remove('xr-hit')
    find('#xr-picked').textContent=peakLabel(g)
    find('[data-act=xrdBack]').disabled=id===1
    find('[data-act=xrdForward]').disabled=id===groups.length
    const expanded=['#xr-phase','#xr-values'].filter(s=>find(s)?.open)
    detailBox.innerHTML=detail(v,g,member,groups)
    for(const s of expanded) find(s).open=true
    const newPage=Math.floor((id-1)/pageSize)
    if(page!==newPage) {
      page=newPage
      tableBox.innerHTML=table(v,groups,page,current)
    }
    for(const b of $$('[data-act=xrdRow]',root)) {
      const on=Number(b.dataset.i)===id
      b.setAttribute('aria-pressed',String(on))
      b.closest('tr').classList.toggle('xr-active',on)
    }
    for(const b of $$('[data-act=xrdHKL]',root)) b.setAttribute('aria-pressed',String(b.dataset.hkl===member.hkl.join(' ')))
    if(focus) {
      plot.focus({preventScroll:true})
      find('.xr-columns').scrollIntoView({block:'start'})
    }
  }
  function search() {
    note.classList.remove('xr-hit')
    const key=parseHKL(input.value)
    if(!key) note.textContent='用空格分隔三个整数，负号写在对应数字前。'
    else if(!key.some(Boolean)) note.textContent='原点 (0 0 0) 不计入反射。'
    else {
      const r=index.get(key.join(' '))
      if(!r) note.textContent='本窗口内没有这个指标。请核对波长与 2θ 范围。'
      else {
        pick(r.peak_index,r)
        note.classList.add('xr-hit')
        note.textContent=`已定位 ${hkl(r)} · ${r.cancelled?'按元素相消':'未相消'}`
      }
    }
  }
  input.oninput=()=>{note.textContent=''}
  input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();search()}}
  function flip(i) {
    if(!groups[i*pageSize]) return
    pick(i*pageSize+1)
    find('#xr-page').focus({preventScroll:true})
    tableBox.scrollIntoView({block:'nearest'})
  }
  tableBox.onchange=e=>{if(e.target.id==='xr-page') flip(Number(e.target.value))}
  detailBox.onchange=e=>{
    if(e.target.id!=='xr-member') return
    pick(current,groups[current-1].rows[Number(e.target.value)])
    find('#xr-member').focus({preventScroll:true})
  }
  const strongest=groups.reduce((a,b)=>(b.relative??-1)>(a.relative??-1)?b:a)
  const start=initial&&index.get(initial)
  pick(start?.peak_index||((strongest.relative>0?strongest:null)||groups.find(g=>g.status!=='cancelled')||groups[0]).index,start)
  return {
    destroy:()=>chart.destroy(),get selected(){return member.hkl.join(' ')},
    act(b) {
      switch(b.dataset.act) {
        case 'xrdZoom':
          zoom=!zoom
          toggle.setAttribute('aria-pressed',String(zoom))
          toggle.textContent=zoom?'恢复全窗':'局部放大'
          return chart.update(current,member,zoom)
        case 'xrdRow':return pick(Number(b.dataset.i),null,true)
        case 'xrdPrev':return flip(page-1)
        case 'xrdNext':return flip(page+1)
        case 'xrdBack':return pick(current-1)
        case 'xrdForward':return pick(current+1)
        case 'xrdHKL':input.value=b.dataset.hkl;return search()
        case 'xrdFind':return search()
      }
    }
  }
}
