import { markedSdf, sdfPositions } from './sdf-origin.js'
import { $, btn, esc, icon, option, tool } from './ui.js'
import { atomLabel, kindOf, measures, measurementList, trajectorySystems } from './trajectory.js'

const perPage=10
const validValue=(value,kind)=>Number.isFinite(value)&&(kind==='distance'?value>=0:
  value<=(180+1e-9)&&value>=(kind==='angle'?0:-180-1e-9))
const matches=(v,n)=>Number.isFinite(v)&&Math.abs(v-n)<=Math.max(1,Math.abs(n))*1e-10

// Verify identity, units and coverage of the stored readings. Do not recompute geometry in the browser.
export function checkedSeries(p,r) {
  const n=r?.frame_count
  if(markedSdf(r)&&!sdfPositions(p,r)) return false
  if(r?.engine!=='trajectory'||r.source!=='trajectory'||r.status!=='success'||!r.run_id||
    r.plan_id!==p.selected_plan_id||!Number.isInteger(n)||n<2||n>2000||!r.measurements?.length) return false
  const st=trajectorySystems(p).find(s=>s.id===r.system_id)
  if(!st||n*st.atoms.length>250000) return false
  try {measurementList(r.measurements,st)} catch {return false}
  return r.measurements.every(m=>{
    if(m.kind!==kindOf(m.atoms)||m.unit!==measures[m.kind].unit||m.label!==atomLabel(m.atoms,st)||
      !Array.isArray(m.elements)||m.elements.length!==m.atoms.length||
      m.atoms.some((id,i)=>m.elements[i]!==st.atoms[id-1].element)||
      !Array.isArray(m.series)||m.series.length!==n) return false
    const values=m.series.filter(v=>v!==null)
    if(values.some(v=>!validValue(v,m.kind))||m.valid_count!==values.length||m.undefined_count!==n-values.length) return false
    if(!values.length||m.kind==='dihedral') return [m.mean,m.minimum,m.maximum].every(v=>v===null)
    return matches(m.minimum,Math.min(...values))&&matches(m.maximum,Math.max(...values))&&
      matches(m.mean,values.reduce((a,b)=>a+b,0)/values.length)
  })
}
const key=r=>r.system_id+'-trajectory-measurements'
const belongs=(f,r)=>f.run_id===r.run_id&&f.system_id===r.system_id
const name=f=>f.path?.split('/').pop()
export function seriesFigure(p,r) {
  if(!checkedSeries(p,r)) return -1
  return p.figures.findIndex(f=>belongs(f,r)&&name(f)===key(r)+'.png')
}
function csv(p,r,download) {
  return download(p.files.find(f=>belongs(f,r)&&f.kind==='csv'&&name(f)===key(r)+'.csv'),'逐帧 CSV','text')
}
function coverage(m) {
  return `有效 ${m.valid_count} / ${m.series.length} 帧 · 未定义 ${m.undefined_count} 帧`
}
function stats(m,format) {
  if(!m.valid_count) return '全部帧均未定义'
  if(m.kind==='dihedral') return '带符号读数 · 不作线性汇总'
  if(m.minimum===m.maximum) return `各有效帧均为 ${format(m.mean)} ${m.unit}`
  return `均值 ${format(m.mean)} ${m.unit} · 范围 ${format(m.minimum)}–${format(m.maximum)} ${m.unit}`
}
export function trajectoryReport(p,r,index,format,download,figure) {
  if(r.engine!=='trajectory'||r.measurements===undefined||Array.isArray(r.measurements)&&!r.measurements.length) return ''
  if(!checkedSeries(p,r)) return '<p class="warning">原子编号、单位或帧数据无法核对，请检查本次原始 XYZ 和导出记录。</p>'
  const raw=p.files.find(f=>belongs(f,r)&&f.kind==='xyz'&&name(f)==='trajectory.xyz')
  const plots=p.figures.map((f,i)=>belongs(f,r)?btn('viewRunFigure',
    name(f)===key(r)+'.png'?'测量图'+(r.measurements.length>3?' Ⅰ':''):
    name(f)===key(r)+'-2.png'?'测量图 Ⅱ':'RMSD 与 Rg','','',`data-i="${i}" aria-pressed="${i===figure}" title="${esc(f.title)}"`):'').join('')
  return `<section class="trajectory-report">
    <div class="row between wrap"><strong>逐帧几何测量</strong><small>点选一项查看曲线与表格</small></div>
    ${r.measurements.map((m,i)=>btn('trajectoryDetail',`<span><b>${esc(m.label)}</b>　${measures[m.kind].name} · ${m.unit}
      <small>${stats(m,format)}</small><small class="${m.undefined_count?'missing':''}">${coverage(m)}</small></span>${icon('next',16)}`,
      '','trajectory-item',`data-i="${index}" data-measure="${i}" aria-haspopup="dialog"`)).join('')}
    <div class="row wrap batch-figures">${plots}</div>
    <div class="row wrap">${csv(p,r,download)}${download(raw,'原始 XYZ','text')}${btn('trajectoryPackage','报告与 ZIP','archive','text')}</div>
  </section>`
}

// One path per layer keeps the chart small even at 2000 frames.
export function plotSeries(m,start=1,count=m.series.length) {
  const signed=m.kind==='dihedral',values=m.series.slice(start-1,start-1+count)
  const span=Math.max(m.maximum-m.minimum,1e-5*Math.max(1,m.maximum))
  const mid=(m.minimum+m.maximum)/2
  const low=signed?-180:Math.max(0,mid-span*.55)
  const high=signed?180:Math.min(m.kind==='angle'?180:Infinity,mid+span*.55)
  const points=values.map((value,i)=>({
    x:values.length===1?500:Number((1000*i/(values.length-1)).toFixed(2)),
    y:value===null?null:Number((160*(high-value)/(high-low)).toFixed(3))
  }))
  let line='',dots='',missing=''
  points.forEach(({x,y},i)=>{
    if(y===null) {missing+=`M${x} 153v7`;return}
    const join=i>0&&values[i-1]!==null&&(!signed||Math.abs(values[i]-values[i-1])<=180)
    line+=(join?'L':'M')+x+' '+y
    dots+=`M${x} ${y}h.01`
  })
  return {line,dots,missing,points,low,high,start,end:start+values.length-1}
}
function curve(m,plot,format) {
  if(!plot.dots) return `<div class="trajectory-empty">${m.valid_count?'本页各帧':'全部帧'}均未定义，无可绘制的测量值。</div>`
  return `<div class="trajectory-chart">
    <div class="trajectory-y"><span>${format(plot.high)}</span><b>${m.unit}</b><span>${format(plot.low)}</span></div>
    <svg viewBox="0 0 1000 160" preserveAspectRatio="none" aria-hidden="true">
      <path d="M0 0 H1000 M0 80 H1000 M0 160 H1000" class="gridline"/>
      <path d="${plot.line}"/><path d="${plot.dots}" class="dots ${plot.points.length<48?'sparse':''}"/>
      <path d="${plot.missing}" class="gap"/>
      <path id="trajectory-guide"/><path id="trajectory-point"/>
    </svg>
    <div class="row between"><span>${plot.start===plot.end?'':plot.start}</span><span>输入帧号${plot.start===plot.end?' '+plot.start:''}</span><span>${plot.start===plot.end?'':plot.end}</span></div>
  </div>`
}
function note(m) {
  const atom=i=>m.elements[i]+m.atoms[i]
  const meaning=m.kind==='dihedral'?`以 ${atom(1)} → ${atom(2)} 为正轴，按右手规则计角。±180° 等价，相邻读数相差超过 180° 时断线。`:
    m.kind==='angle'?`以 ${atom(1)} 为顶点，范围 0° 至 180°。`:'测量两原子之间的直线距离。'
  const missing=m.undefined_count?(m.valid_count?'橙色短线标出未定义帧。':'')+
    (m.kind==='dihedral'?'相邻边过短、共线或近共线时方向不定。':'角边过短时方向不定。')+'未定义帧不插值、不参与统计。':''
  return esc(meaning+missing)
}
export function frameRows(m,frame,format,ids,positions) {
  const start=Math.floor((frame-1)/perPage)*perPage
  return m.series.slice(start,start+perPage).map((v,i)=>{
    const id=start+i+1
    return `<tr ${id===frame?'aria-current="true"':''}>
      ${ids?`<td><label><input type="checkbox" aria-label="选择原帧 ${id}${positions?'，SDF 原条 '+positions[id-1]:''}" value="${id}" ${ids.includes(id)?'checked':''}></label></td>`:''}
      <th scope="row">${id}${positions?' / '+positions[id-1]:''}</th>${v===null?'<td class="missing">未定义</td>':`<td title="原始值 ${v} ${m.unit}">${format(v)}</td>`}
    </tr>`
  }).join('')
}

export function showSeries(dialog,p,r,initial,format,download,picker) {
  if(!checkedSeries(p,r)||!r.measurements[initial]) throw Error('该条轨迹测量不可用，请重新打开项目。')
  const n=r.frame_count,ids=[],positions=sdfPositions(p,r)
  dialog('逐帧几何测量',`<div class="stack">
    <label>${esc(p.systems.find(s=>s.id===r.system_id).name)} · ${n} 帧
      <select id="trajectory-item" aria-label="测量项">${r.measurements.map((m,i)=>option(i,`${i+1}. ${m.label} · ${m.kind==='dihedral'?'二面角':measures[m.kind].name}`,initial)).join('')}</select>
    </label>
    <div class="trajectory-grid">
      <div>
        <div id="trajectory-readout" class="row between wrap" role="status"></div>
        <div class="row between wrap trajectory-scope"><small id="trajectory-label"></small>
          ${n>perPage?btn('seriesScope','放大本页','expand','text','aria-pressed="false"'):''}
        </div>
        <div id="trajectory-plot"></div>
        <div class="row"><label for="trajectory-frame">帧号</label><input id="trajectory-frame" type="number" min="1" max="${n}" value="1" step="1">
          <input id="trajectory-slider" type="range" min="1" max="${n}" value="1" step="1" aria-label="浏览轨迹帧"></div>
        ${btn('frameOpen','以本帧另建项目','plus','text',`data-i="${p.results.indexOf(r)}"`)}
        <small id="trajectory-explanation"></small>
      </div>
      <div>
        <table><thead><tr>${picker?'<th scope="col">选帧</th>':''}<th scope="col">${positions?'帧号 / 原条':'帧号'}</th><th scope="col" id="trajectory-unit"></th></tr></thead>
          <tbody id="trajectory-values"></tbody></table>
        <div class="row between" id="trajectory-pages">
          ${tool('seriesPrev','上一页','back')}<small></small>${tool('seriesNext','下一页','next')}
        </div>
      </div>
    </div>
    ${picker?`<div class="row between wrap trajectory-order">
      <div><strong>GFN2-xTB · 按勾选顺序比较</strong><small role="status" id="trajectory-order"></small></div>
      <div class="row"><button type="button" class="text" id="trajectory-clear" disabled>清空</button>
        <button type="button" class="primary" id="trajectory-next" disabled>核对选帧 ${icon('next')}</button></div>
    </div>`:''}
    <div class="row between wrap"><small>仅描述原始几何，不判断成键或动力学。</small>${csv(p,r,download)}</div>
  </div>`,'trajectory-detail')
  const select=$('#trajectory-item'),number=$('#trajectory-frame'),slider=$('#trajectory-slider')
  const prev=$('[data-act=seriesPrev]'),next=$('[data-act=seriesNext]')
  const scope=$('[data-act=seriesScope]')
  let m,plot,frame=1,zoom=false
  const table=$('#trajectory-values')
  function order() {
    $('#trajectory-order').textContent=ids.length?`已选 ${ids.length} / ${picker.limit} · 原帧 ${ids.join(' → ')}${positions?' · SDF 原条 '+ids.map(id=>positions[id-1]).join(' → '):''}`:
      `从表格中勾选 ${picker.limit===2?'2':'2–'+picker.limit} 帧。仅核对选择，不会启动计算。`
    $('#trajectory-next').disabled=ids.length<2
    $('#trajectory-clear').disabled=!ids.length
    for(const input of table.querySelectorAll('input')) input.disabled=!input.checked&&ids.length>=picker.limit
  }
  if(picker) {
    table.onchange=({target})=>{
      const id=Number(target.value)
      if(target.checked) ids.push(id)
      else ids.splice(ids.indexOf(id),1)
      order()
    }
    $('#trajectory-clear').onclick=()=>{
      ids.length=0
      update(frame)
      table.querySelector('input').focus()
    }
    $('#trajectory-next').onclick=()=>picker.open(ids.slice())
  }
  function draw(start) {
    plot=plotSeries(m,start,zoom?perPage:n)
    $('#trajectory-plot').innerHTML=curve(m,plot,format)
    const graph=$('#trajectory-plot svg')
    if(graph) graph.onclick=e=>{
      const bounds=graph.getBoundingClientRect()
      update(plot.start+Math.round((e.clientX-bounds.left)/bounds.width*(plot.end-plot.start)))
    }
  }
  function update(id) {
    if(Number.isInteger(id)&&id>=1&&id<=n) frame=id
    slider.value=number.value=frame
    const project=$('[data-act=frameOpen]',$('.trajectory-grid'))
    project.dataset.frame=String(frame)
    project.setAttribute('aria-label','以第 '+frame+' 帧另建项目')
    const value=m.series[frame-1],readout=value===null?'未定义':format(value)+' '+m.unit
    const label='第 '+frame+' 帧'+(positions?' · SDF 原条 '+positions[frame-1]:'')
    $('#trajectory-readout').innerHTML=`<span>${label}</span><strong class="${value===null?'missing':''}">${readout}</strong>`
    slider.setAttribute('aria-valuetext',`${label} · ${readout}`)
    const start=1+Math.floor((frame-1)/perPage)*perPage
    if(!plot||zoom&&plot.start!==start) draw(zoom?start:1)
    if(plot.dots) {
      const {x,y}=plot.points[frame-plot.start]
      $('#trajectory-guide').setAttribute('d',`M${x} 0v160`)
      $('#trajectory-point').setAttribute('d',y===null?'':`M${x} ${y}h.01`)
    }
    table.innerHTML=frameRows(m,frame,format,picker&&ids,positions)
    if(picker) order()
    $('#trajectory-pages small').textContent=`${start}–${Math.min(start+perPage-1,n)} / ${n}`
    prev.disabled=start===1
    next.disabled=start+perPage>n
    $('#trajectory-pages').hidden=n<=perPage
  }
  function change() {
    m=r.measurements[Number(select.value)]
    plot=null
    $('#trajectory-label').textContent=m.label+' · '+measures[m.kind].name+' ('+m.unit+')'
    if(scope) scope.disabled=!m.valid_count
    $('#trajectory-unit').textContent=measures[m.kind].name+' · '+m.unit
    $('#trajectory-explanation').innerHTML=`<b>${coverage(m)}</b><br>${stats(m,format)}<br>${note(m)}`
    update(frame)
  }
  if(scope) scope.onclick=()=>{
    zoom=!zoom
    scope.setAttribute('aria-pressed',String(zoom))
    scope.innerHTML=zoom?icon('shrink')+'查看全程':icon('expand')+'放大本页'
    plot=null
    update(frame)
  }
  select.onchange=change
  slider.oninput=()=>update(slider.valueAsNumber)
  number.onchange=()=>update(number.valueAsNumber)
  number.onkeydown=e=>{if(e.key==='Enter') {e.preventDefault();update(number.valueAsNumber)}}
  next.onclick=()=>update(Math.min(n,frame+perPage))
  prev.onclick=()=>update(Math.max(1,frame-perPage))
  change()
  select.focus()
}
