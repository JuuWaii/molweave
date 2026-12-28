// Coordinates and energies are verified by the service. Nothing here infers
// a geometry from a rendered scene or re-zeroes the data after filtering.
import { $, $$, btn, esc, option, tool, warnings } from './ui.js'
import { atomLabel, kindOf, measures, parseSelection, selectionError } from './trajectory.js'
import { parseCutoffs } from './neighbors.js'

const columns=['xtb','pbe0']
const titles={xtb:'GFN2-xTB',pbe0:'PBE0/def2-SVP'}
const kinds=['distance','angle','dihedral','neighbors']
const frameName=r=>'原帧 '+r.frame+(r.position?' · SDF 原条 '+r.position:'')
const numbers=(a,b)=>Array.isArray(a)&&a.length===b.length&&b.every((x,i)=>a[i]===x)
const sequence=(n,max)=>Number.isInteger(n)&&n>=1&&n<=max
const distance=x=>Number.isFinite(x)&&x>=0
const signed=x=>Number.isFinite(x)&&x> -180&&x<=180
const check=ok=>{if(!ok) throw Error('几何量与已核对的帧或测量条件不符。')}
const numeric=(x,d=7)=>String(Number(x.toPrecision(d)))
const raw=(x,unit,d=7)=>{
  const value=numeric(x,d)
  // Preserve the side of a branch cut even at the shorter table precision.
  const label=Math.abs(Number(value))===180&&Math.abs(x)!==180?x:value
  return `<span title="${x} ${unit}">${label} ${unit}</span>`
}
const elementList=st=>st.atoms.map(a=>a.element)
const idName=(elements,n)=>elements[n-1]+n

export function readMetric(st,kind,text,element='',radii='') {
  const atoms=parseSelection(text),n=st.atoms.length
  if(kind==='neighbors') {
    const center=atoms?.[0]
    if(atoms?.length!==1||!sequence(center,n)) throw Error(`请输入一个中心编号，范围 1–${n}。`)
    if(!element) throw Error('请选择要统计的元素。')
    if(!st.atoms.some((a,i)=>i+1!==center&&a.element===element)) throw Error('排除中心后没有该元素，请重新选择。')
    const cutoffs=parseCutoffs(radii)
    if(!cutoffs) throw Error('请按从小到大填写 1–3 个不同的正数，最大 10⁶ Å。')
    return {center,element,cutoffs}
  }
  const error=selectionError(atoms,n)
  if(error) throw Error(error)
  if(kindOf(atoms)!==kind) throw Error(`${measures[kind].name}需要 ${kinds.indexOf(kind)+2} 个编号。`)
  return {atoms}
}

function checkShells(row,previous,elements,m) {
  const {element,center,cutoffs}=m
  // A pair of distances printed identically can fall on opposite sides
  // of the cutoff. Compare against the unrounded, full candidate list.
  const ids=elements.flatMap((s,i)=>s===element&&i+1!==center?[i+1]:[])
  const {candidates}=row
  check(Array.isArray(candidates)&&ids.length&&candidates.length===ids.length&&
    candidates.every((x,i)=>x?.atom===ids[i]&&distance(x.distance)))
  const first=candidates.reduce((a,b)=>a.distance<=b.distance?a:b)
  check(row.nearest_atom===first.atom&&row.nearest_distance===first.distance&&
    row.values.at(-1)===first.distance&&row.reference_frame===(previous?.frame??null))
  check(Array.isArray(row.shells)&&row.shells.length===cutoffs.length)
  for(const [i,r] of cutoffs.entries()) {
    const shell=row.shells[i],members=shell?.members
    const expected=candidates.filter(x=>x.distance<=r)
    check(Array.isArray(members)&&members.length===row.values[i]&&members.length===expected.length&&
      members.every((x,j)=>x?.atom===expected[j].atom&&x.distance===expected[j].distance))
    if(!previous) check(shell.entered===null&&shell.left===null)
    else {
      const current=new Set(members.map(x=>x.atom))
      const prior=new Set(previous.shells[i].members.map(x=>x.atom))
      check(numbers(shell.entered,[...current].filter(n=>!prior.has(n)))&&
        numbers(shell.left,[...prior].filter(n=>!current.has(n))))
    }
  }
}

export function checkGeometry(st,energy,metric,g) {
  const elements=elementList(st)
  check(g?.preview_id===energy.preview_id&&typeof g.geometry_id==='string'&&/^[\w-]{32}$/.test(g.geometry_id)&&
    g.geometry_id!==g.preview_id&&g.expires_in===600&&numbers(g.elements,elements)&&
    elements.every(s=>/^[A-Z][a-z]?$/.test(s))&&Array.isArray(g.rows)&&g.rows.length===energy.rows.length&&
    Array.isArray(g.axes)&&Array.isArray(g.warnings)&&g.warnings.every(x=>typeof x==='string'&&x.length<=2048))
  const single=Boolean(metric.atoms),actual=g.metric
  check(actual&&Object.keys(actual).length===(single?1:3)&&(single?numbers(actual.atoms,metric.atoms):
    actual.center===metric.center&&actual.element===metric.element&&numbers(actual.cutoffs,metric.cutoffs)))
  const axes=single?[kindOf(metric.atoms)]:[...metric.cutoffs.map(()=>'count'),'nearest']
  check(g.axes.length===axes.length&&g.axes.every((a,i)=>a?.kind===axes[i]&&a.unit===(measures[a.kind]?.unit||
    (a.kind==='count'?'个':'Å'))&&typeof a.label==='string'&&a.label.trim()&&a.label.length<256))
  for(const [i,row] of g.rows.entries()) {
    const item=energy.rows[i]
    check(item.frame===row?.frame&&item.position===row.position&&Array.isArray(row.values)&&row.values.length===axes.length)
    if(!single) checkShells(row,g.rows[i-1],elements,metric)
    else {
      const x=row.values[0]
      check(axes[0]==='distance'?distance(x):x===null||(axes[0]==='angle'?distance(x)&&x<=180:signed(x)))
    }
  }
  return g
}

// Keep the literal physical position of every point, including coincident
// ones. Only tick labels are rounded. Very close ticks share an explicit offset.
function xTicks(min,max,n,integer) {
  if(min===max) return [min]
  const steps=integer?Math.min(n-1,max-min):n-1
  return Array.from({length:steps+1},(_,i)=>{
    const v=i===steps?max:min+(max-min)*i/steps
    return integer?Math.round(v):v
  }).filter((x,i,a)=>!i||x!==a[i-1])
}
export function diagram(g,energy,axis,width) {
  const {kind}=g.axes[axis]
  const points=[],xs=[]
  for(const [i,row] of g.rows.entries()) {
    const x=row.values[axis]
    if(x===null) continue
    xs.push(x)
    for(const method of columns) {
      const y=energy.rows[i][method]?.relative_kj_mol
      if(Number.isFinite(y)) points.push({i,method,x,y})
    }
  }
  if(!points.length) return {points,width,missing:g.rows.length-xs.length}
  const top=18,bottom=width<380?158:204
  const ymin=0,ymax=Math.max(...points.map(p=>p.y))
  const ys=xTicks(ymin,ymax,5,false).map(v=>({value:v,text:numeric(v,4)}))
  const left=24+Math.max(4,...ys.map(y=>y.text.length))*7
  const min=kind==='dihedral'?-180:Math.min(...xs)
  const max=kind==='dihedral'?180:Math.max(...xs)
  const offset=min!==max&&numeric(min,6)===numeric(max,6)?min:0
  const ticks=n=>xTicks(min,max,n,kind==='count').map(v=>({value:v,text:numeric(v-offset,6)}))
  let xt=ticks(width<420?3:5)
  if((new Set(xt.map(t=>t.text))).size<xt.length||Math.max(...xt.map(t=>t.text.length))*7+10>(width-left-32)/(xt.length-1))
    xt=ticks(2)
  const right=width-Math.max(18,xt.at(-1).text.length*3.6+3)
  const atX=v=>min===max?(left+right)/2:left+(right-left)*((v-min)/(max-min))
  const atY=v=>ymax?bottom-(bottom-top)*(v/ymax):bottom
  for(const p of points) {p.cx=atX(p.x);p.cy=atY(p.y)}
  return {points,left,right,top,bottom,width,offset,missing:g.rows.length-xs.length,
    xs:xt.map(t=>({...t,px:atX(t.value)})),ys:ys.map(t=>({...t,py:atY(t.value)}))}
}

function mark(point,selected) {
  const {i,method,cx,cy}=point
  return `<g class="eg-point eg-${method}" data-point="${i}" transform="translate(${cx} ${cy})">
    ${selected?'<circle r="10" class="eg-focus"/>':''}
    ${method==='xtb'?'<circle r="6"/>':'<path d="M0 -4.8 4.8 0 0 4.8 -4.8 0Z"/>'}
  </g>`
}
export function drawDiagram(d,index,single) {
  if(!d.points.length) return `<p class="eg-nodata">${single?'每个已选方法均只有一帧，仅列总能，不绘制相对能。':
    '没有同时具备几何读数和相对能的点，请核对下表。'}</p>`
  const {width,top,bottom,left,right,xs,ys}=d
  return `<svg aria-hidden="true" width="100%" viewBox="0 0 ${width} ${bottom+35}" class="eg-svg">
    ${ys.map(t=>`<path d="M${left} ${t.py} H${right}"/><text x="${left-16}" y="${t.py+4}" text-anchor="end">${t.text}</text>`).join('')}
    <path d="M${left} ${top}V${bottom}H${right}" class="eg-axis"/>
    ${xs.map(t=>`<path d="M${t.px} ${bottom}v5" class="eg-axis"/><text x="${t.px}" y="${bottom+25}" text-anchor="middle">${t.text}</text>`).join('')}
    ${d.points.filter(p=>p.i!==index).map(p=>mark(p,false)).join('')}
    ${d.points.filter(p=>p.i===index).map(p=>mark(p,true)).join('')}
  </svg>`
}

const countName='按距离统计近邻'
function fields(c) {
  const d=c.geoDraft,near=d.kind==='neighbors',size=kinds.indexOf(d.kind)+2
  const ids=near?d.center:d[d.kind]
  const symbols=new Set(elementList(c.src.st))
  return `<div class="eg-condition">
    <label>${near?'中心原子编号':'按顺序输入 '+size+' 个原子编号'}
      <input id="eg-atoms" autocomplete="off" spellcheck="false" maxlength="128" value="${esc(ids)}" aria-describedby="eg-hint"
        placeholder="${near?'中心编号':'例如 '+[1,2,3,4].slice(0,size).join(' ')}"></label>
    ${near?`<label>近邻元素<select id="eg-element"><option value="">请选择</option>
      ${[...symbols].map(s=>option(s,s,d.element)).join('')}</select></label>
    <label>截断距离（Å）<input id="eg-radii" autocomplete="off" value="${esc(d.radii)}" maxlength="256" placeholder="1–3 个递增正数"></label>`:''}
    </div>
    <small id="eg-hint">${near?'排除中心自身。距离等于截断也计入，多值用空格分隔。不推断配位关系。':
      d.kind==='angle'?'第二个编号是顶点。用空格或逗号分隔。':d.kind==='dihedral'?
        '按四个编号的顺序绕中间轴读角，范围 (−180°, 180°]。用空格或逗号分隔。':'用空格或逗号分隔，编号从 1 起。'}</small>`
}
const geometryHeader=()=>`<div class="row wrap between">
  ${btn('energyTotals','返回单点能','back','text')}
  ${btn('energyEdit','调整选择','edit','text')}</div>`
function editor(c) {
  const d=c.geoDraft,n=c.src.st.atoms.length
  return `<section id="eg-editor" class="stack">
    ${geometryHeader()}
    <div><h3>按几何量看能量</h3><small>复核已选 ${c.view.rows.length} 帧的原始未对齐坐标。沿用各列零点，不运行计算引擎。</small></div>
    <label>几何量<select id="eg-kind">${kinds.filter((k,i)=>k==='neighbors'||n>=i+2)
      .map(k=>option(k,measures[k]?.name||countName,d.kind)).join('')}</select></label>
    <div class="stack" id="eg-fields">${fields(c)}</div>
    <div id="eg-atlas" class="stack">
      <div class="row between wrap"><strong>按原编号点选</strong>${btn('energyAtomClear','清空编号','reset','text')}</div>
      <div id="eg-atoms-list"></div>
    </div>
    <div class="row wrap between"><span id="eg-parsed" role="status"></span>
      ${btn('energyMeasure','核对并查看','ruler','primary','disabled')}</div>
  </section>`
}
const pageSize=36
function atomPage(c) {
  const elements=elementList(c.src.st),pages=Math.ceil(elements.length/pageSize),page=c.atomPage
  const begin=page*pageSize
  $('#eg-atoms-list',c.work).innerHTML=`<div class="eg-atoms">${elements.slice(begin,begin+pageSize).map((s,i)=>
    btn('energyAtom',esc(s)+(begin+i+1),'','outline',`data-n="${begin+i+1}" aria-pressed="false"`)).join('')}</div>
    ${pages>1?`<select id="eg-atom-page" aria-label="原子编号范围">${Array.from({length:pages},(_,i)=>
      option(i,`编号 ${i*pageSize+1}–${Math.min((i+1)*pageSize,elements.length)}`,page)).join('')}</select>`:''}`
}
function readForm(c) {
  const near=$('#eg-kind',c.work).value==='neighbors'
  return readMetric(c.src.st,$('#eg-kind',c.work).value,$('#eg-atoms',c.work).value,
    near?$('#eg-element',c.work).value:'',near?$('#eg-radii',c.work).value:'')
}
// Also check what remains on screen after an asynchronous preview or
// download. Controls are normally inert throughout the request.
export function matchesGeometry(c,metric) {
  if(!c.geo) return JSON.stringify(readForm(c))===JSON.stringify(metric)
  const {g,index,axis,cutoff}=c.geo
  return g.metric===metric&&$('#eg-frame',c.work)?.value===String(index)&&(!metric.cutoffs||
    $('#eg-radius',c.work)?.value===String(cutoff)&&$('#eg-axis',c.work)?.value===g.axes[axis]?.kind)
}
function syncForm(c) {
  const d=c.geoDraft,near=d.kind==='neighbors',text=$('#eg-atoms',c.work).value
  d[near?'center':d.kind]=text
  if(near) {
    d.element=$('#eg-element',c.work).value
    d.radii=$('#eg-radii',c.work).value
  }
  const atoms=parseSelection(text)||[],hint=$('#eg-parsed',c.work)
  const submit=$('[data-act=energyMeasure]',c.work)
  for(const b of $$('[data-act=energyAtom]',c.work)) {
    const on=atoms.includes(Number(b.dataset.n))
    b.setAttribute('aria-pressed',String(on))
    b.disabled=!on&&!near&&atoms.length>=kinds.indexOf(d.kind)+2
  }
  submit.disabled=true
  hint.classList.remove('sdf-alert')
  try {
    const m=readForm(c)
    hint.textContent=m.atoms?atomLabel(m.atoms,c.src.st):
      `${idName(elementList(c.src.st),m.center)} 周围的 ${m.element} · ${m.cutoffs.join(' / ')} Å`
    submit.disabled=false
  } catch(e) {
    const filling=!text.trim()||!near&&atoms.length&&atoms.length<kinds.indexOf(d.kind)+2&&
      atoms.every(n=>sequence(n,c.src.st.atoms.length))&&new Set(atoms).size===atoms.length
    hint.textContent=filling?(atoms.length?atomLabel(atoms,c.src.st)+' · 继续选择':'请输入编号或点选上方原子。'):e.message
    hint.classList.toggle('sdf-alert',!filling)
  }
}
function cell(c,i,id,total=false) {
  const row=c.view.rows[i],item=row[id],method=id==='xtb'?'GFN2-xTB':'PBE0'
  const name=total?`<b class="eg-${id}">${id==='xtb'?'○':'◆'} ${method}</b> `:''
  if(!item) return name+`<span class="dim">${c.rows[row.frame-1][id].length?'未选择':'未找到'}</span>`
  if(item.relative_kj_mol===null) return name+`<small>仅总能</small>${raw(item.energy_eh,'Eₕ',10)}`
  return name+raw(item.relative_kj_mol,total?'kJ/mol':'')+(total?`<small>${raw(item.energy_eh,'Eₕ',11)}</small>`:'')
}
function candidates(c) {
  const {g,index,cutoff,candidatePage}=c.geo,cut=g.metric.cutoffs[cutoff]
  const start=candidatePage*pageSize
  return g.rows[index].candidates.slice(start,start+pageSize).map(x=>
    `<span data-eg-candidate="${x.atom}">${idName(g.elements,x.atom)}　${x.distance} Å　${x.distance<=cut?'内':'外'}</span>`).join('')
}
function shellDetails(c,i) {
  const {g,cutoff}=c.geo,row=g.rows[i],s=row.shells[cutoff],r=g.metric.cutoffs[cutoff]
  const all=row.candidates,n=Math.ceil(all.length/pageSize)
  const pages=n>1?`<select id="eg-candidate-page" aria-label="候选原子范围">${Array.from({length:n},(_,j)=>
    option(j,idName(g.elements,all[j*pageSize].atom)+'–'+idName(g.elements,all[Math.min((j+1)*pageSize,all.length)-1].atom),c.geo.candidatePage)).join('')}</select>`:''
  const same=s.entered?.length&&s.entered.length===s.left.length
  const names=ns=>ns.length?ns.slice(0,pageSize).map(n=>idName(g.elements,n)).join('、')+
    (ns.length>pageSize?'…共 '+ns.length+' 个，详见 ZIP':''):'无'
  const nearest='最近 · '+idName(g.elements,row.nearest_atom)+'　'+row.nearest_distance+' Å'
  return `<section class="eg-members">
    <div><strong>≤ ${r} Å · ${s.members.length} 个近邻</strong>
    <small>${nearest}${row.nearest_distance>r?'（截断外）':''}</small></div>
    ${row.reference_frame===null?'<p>首个已选原帧，无前一项。</p>':
      `<div><p>与上一已选原帧 ${row.reference_frame} 相比</p>
        ${same?'<strong class="eg-swap">近邻数相同，原子不同</strong>':''}
        <small>进入　${names(s.entered)}<br>离开　${names(s.left)}</small></div>`}
    ${s.members.length&&s.members.length<=pageSize?`<details ${s.members.length<=8?'open':''}><summary>范围内编号与距离（Å）</summary>
      <div class="eg-distances" tabindex="0" aria-label="范围内逐原子距离">${s.members.map(x=>`<span>${idName(g.elements,x.atom)}　${x.distance}</span>`).join('')}</div></details>`:''}
    <details id="eg-candidates"><summary>全部 ${g.metric.element} 候选 · ${all.length} 个（含截断外）</summary>
      <small>未舍入距离 · 对照 ${r} Å，等于截断计入。</small>
      ${pages}<div id="eg-candidate-values" class="eg-distances" tabindex="0" aria-label="全部候选逐原子距离">${candidates(c)}</div></details>
    </section>`
}
function detail(c) {
  const {g,index:i,axis}=c.geo,row=g.rows[i],entry=c.view.rows[i],v=row.values[axis]
  const precise=columns.filter(id=>entry[id]).map(id=>{
    const e=entry[id]
    return `<small>${titles[id]} · ${e.energy_eh} Eₕ${e.relative_kj_mol===null?'':' · '+e.relative_kj_mol+' kJ/mol'}<br>
      项目 ${e.project_id.slice(0,8)} · 运行 ${e.run_id}</small>`
  }).join('')
  const near=row.shells
  return `<h4>${frameName(row)}　${v===null?'未定义':raw(v,g.axes[axis].unit,9)}</h4>
    <div class="eg-values">${columns.map(m=>`<div>${cell(c,i,m,true)}</div>`).join('')}</div>
    ${near?shellDetails(c,i):''}
    <details class="eg-raw"><summary>未舍入读数与运行</summary>
      ${row.values.map((x,k)=>`<small>${esc(g.axes[k].label)}　${x===null?'未定义':x+' '+g.axes[k].unit}</small>`).join('')}
      ${precise}
    </details>`
}
const axisName=(g,axis)=>esc(g.axes[axis].label)+'（'+g.axes[axis].unit+'）'
function table(c) {
  const {g,axis}=c.geo
  return `<table class="eg-table"><caption>原帧顺序 · ${axisName(g,axis)} · ΔE（kJ/mol）</caption>
    <thead><tr><th scope="col">原帧</th><th scope="col">${({count:'近邻数',nearest:'最近距离'})[g.axes[axis].kind]||'测量值'}</th>
      <th scope="col">GFN2-<wbr>xTB</th><th scope="col">PBE0</th></tr></thead>
    <tbody>${g.rows.map((r,i)=>`<tr data-eg-row="${r.frame}">
      <th scope="row">${btn('energyPoint',String(r.frame)+(r.position?`<small>原条 ${r.position}</small>`:''),'','text',
        `data-i="${i}" aria-label="定位${frameName(r)}"`)}</th>
      <td>${r.values[axis]===null?'未定义':raw(r.values[axis],'',8)}</td>
      ${columns.map(m=>`<td>${cell(c,i,m)}</td>`).join('')}</tr>`).join('')}</tbody>
    </table>`
}
function viewer(c) {
  const {g}=c.geo,near=g.metric.cutoffs
  const names=c.view.methods.map(m=>`<span class="eg-${m.id}">${m.id==='xtb'?'○':'◆'} ${titles[m.id]} · ${m.count} 帧 · ${m.count===1?'仅总能':'零点在原帧 '+m.zero_frames.join('、')}</span>`)
  return `<section id="eg-view" class="stack">
    ${geometryHeader()}
    <div class="row between wrap"><h3>${near?`${idName(g.elements,g.metric.center)} 周围的 ${g.metric.element}`:atomLabel(g.metric.atoms,c.src.st)+' · '+measures[g.axes[0].kind].name}</h3>
      ${btn('energyMetric','换测量','ruler','text')}</div>
    ${near?`<div class="eg-axis-options"><label>横轴<select id="eg-axis">${option('count','近邻数','count')}${option('nearest','最近距离','count')}</select></label>
      <label>核对截断<select id="eg-radius">${near.map((x,i)=>option(i,x+' Å',0)).join('')}</select></label></div>`:''}
    <div class="eg-legend">${names.join('')}</div>
    <div class="eg-panels">
      <div class="eg-plot"><b>相对电子能 ΔE（kJ/mol）</b>
        <div id="eg-chart" tabindex="0" role="slider" aria-label="沿原帧顺序核对散点" aria-valuemin="1" aria-valuemax="${g.rows.length}"></div>
        <strong id="eg-label"></strong>
        <small id="eg-explain"></small>
        ${near?'<small class="eg-caution">以未舍入的原坐标距离判定。显示相同的值也可能分处截断两侧，可换邻近阈值核对。勿据微小差异解释物理变化。</small>':''}
      </div>
      <div id="eg-selected">
        <div class="eg-nav">${tool('energyPrev','上一已选帧','back')}<select id="eg-frame" aria-label="定位原帧">${g.rows.map((r,i)=>option(i,frameName(r),0)).join('')}</select>${tool('energyNext','下一已选帧','next')}</div>
        <div id="eg-detail" aria-live="polite"></div>
      </div>
    </div>
    <div class="row wrap between eg-export">${btn('energySVG','当前横轴 SVG','download','outline')}${btn('energyData','全部数据 ZIP','download','primary')}</div>
    <small>下载时重新核对原件。各方法在本列所选帧中独立归零。只看固定几何，不跨方法相减总能。微小差值需谨慎核查。</small>
    <div id="eg-tbl"></div>
    <small>原始未对齐 XYZ，帧号不表示时间。${near?'按未舍入距离 ≤ 截断计数，排除中心。最近原子可在截断外，等距取较小编号。不推断成键、配位或周期镜像。':
       g.axes[0].kind==='dihedral'?'有符号二面角在 ±180° 处折返。共线等退化几何可使角度未定义。':''}
       散点不表示路径、自由能、势垒、布居或因果关系。</small>
    ${g.warnings.length?`<details><summary>核对说明</summary>${warnings(g.warnings)}</details>`:''}
  </section>`
}

export function clearGeometry(c) {
  c.observer?.disconnect()
  if(c.geo?.redraw) cancelAnimationFrame(c.geo.redraw)
  c.observer=null
  c.geo=null
}
function active(c) {
  return c.geo&&!c.op&&c.work.isConnected&&Date.now()<c.until
}
function plot(c) {
  const {g,axis,index}=c.geo,chart=$('#eg-chart',c.work)
  const width=Math.max(190,chart.clientWidth)
  const d=c.geo.diagram=diagram(g,c.view,axis,width)
  chart.innerHTML=drawDiagram(d,index,c.view.methods.every(m=>m.count===1))
  $('#eg-label',c.work).innerHTML=axisName(g,axis)+(d.offset?`<small>刻度以 ${d.offset} 为起点，读数需加回该值。</small>`:'')
  const note=d.missing?`${d.missing} 帧未定义，保留在表中及归零选集内。`:''
  $('#eg-explain',c.work).textContent=note+(d.points.length?'点选或用方向键换帧。重叠时再点一次，或按表中原帧号定位。':'')
}
function select(c,i) {
  const {g}=c.geo
  if(!g.rows[i]) return
  c.geo.index=i
  const chart=$('#eg-chart',c.work)
  $('#eg-frame',c.work).value=i
  const expanded=$('#eg-candidates',c.work)?.open
  $('#eg-detail',c.work).innerHTML=detail(c)
  if(expanded) $('#eg-candidates',c.work).open=true
  chart.setAttribute('aria-valuenow',i+1)
  chart.setAttribute('aria-valuetext',$('#eg-detail h4',c.work).textContent)
  for(const [j,tr] of $$('.eg-table tbody tr',c.work).entries()) {
    $('button',tr).setAttribute('aria-pressed',String(i===j))
    tr.classList.toggle('eg-current',i===j)
  }
  plot(c)
}
function showAxis(c) {
  const {g}=c.geo
  if(g.metric.cutoffs) {
    c.geo.cutoff=Number($('#eg-radius',c.work).value)
    c.geo.axis=$('#eg-axis',c.work).value==='count'?c.geo.cutoff:g.axes.length-1
  }
  $('#eg-tbl',c.work).innerHTML=table(c)
  select(c,c.geo.index)
}
export function nearestPoint(points,index,x,y) {
  // Cycle through actual overlaps without jittering either coordinate.
  const near=points.map(p=>({...p,d:Math.hypot(x-p.cx,y-p.cy)})).sort((a,b)=>a.d-b.d)
  if(!near.length||near[0].d>16) return
  const group=[...new Set(near.filter(p=>p.d<=near[0].d+1).map(p=>p.i))].sort((a,b)=>a-b)
  return group[(group.indexOf(index)+1)%group.length]
}
export function showGeometry(c,g) {
  clearGeometry(c)
  const local=c.geo={g,index:0,axis:0,cutoff:0,candidatePage:0}
  c.work.innerHTML=viewer(c)
  const chart=$('#eg-chart',c.work)
  const current=()=>active(c)&&local===c.geo
  const view=$('#eg-view',c.work)
  view.onchange=e=>{
    if(!current()) return
    if(e.target.id==='eg-frame') select(c,Number(e.target.value))
    else if(e.target.id==='eg-candidate-page') {
      local.candidatePage=Number(e.target.value)
      $('#eg-candidate-values',c.work).innerHTML=candidates(c)
    } else showAxis(c)
  }
  chart.onkeydown=e=>{
    if(!current()) return
    const i=local.index
    const keys={ArrowLeft:i-1,ArrowDown:i-1,ArrowRight:i+1,ArrowUp:i+1,Home:0,End:g.rows.length-1}
    if(!Object.hasOwn(keys,e.key)) return
    e.preventDefault()
    select(c,keys[e.key])
  }
  chart.onclick=e=>{
    if(!current()) return
    const svg=$('.eg-svg',chart)
    if(!svg) return
    const point=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse())
    const i=nearestPoint(local.diagram.points,local.index,point.x,point.y)
    if(i!==undefined) select(c,i)
  }
  showAxis(c)
  c.observer=new ResizeObserver(()=>{
    // The plot height changes at the mobile breakpoint. Do not write inside
    // the resize callback and synchronously trigger another layout.
    if(!current()||local.redraw||local.diagram.width===Math.max(190,chart.clientWidth)) return
    local.redraw=requestAnimationFrame(()=>{
      local.redraw=null
      if(current()&&local.diagram.width!==Math.max(190,chart.clientWidth)) plot(c)
    })
  })
  c.observer.observe(chart)
  $('dialog').scrollTop=0
  chart.focus({preventScroll:true})
}
export function metricForm(c) {
  clearGeometry(c)
  c.geoDraft??={kind:'distance',distance:'',angle:'',dihedral:'',center:'',element:'',radii:''}
  c.work.innerHTML=editor(c)
  const panel=$('#eg-editor',c.work)
  c.atomPage=0
  atomPage(c)
  syncForm(c)
  panel.oninput=e=>{
    if(c.op||!panel.isConnected) return
    if(e.target.id==='eg-kind') {
      c.geoDraft.kind=e.target.value
      $('#eg-fields',panel).innerHTML=fields(c)
    }
    if(e.target.id==='eg-atom-page') {
      c.atomPage=Number(e.target.value)
      atomPage(c)
      $('#eg-atom-page',panel).focus()
    }
    syncForm(c)
  }
  $('dialog').scrollTop=0
  $('#eg-kind',panel).focus({preventScroll:true})
}

export function geometryAction(c,button,request) {
  const action=button.dataset.act
  if(Date.now()>=c.until) return
  if(action==='energyMetric') return metricForm(c)
  if($('#eg-editor',c.work)) {
    if(action==='energyMeasure') return request(c,'geometry',readForm(c))
    const field=$('#eg-atoms',c.work)
    if(action==='energyAtom') {
      const n=Number(button.dataset.n),atoms=parseSelection(field.value)||[]
      field.value=(atoms.includes(n)?atoms.filter(x=>x!==n):c.geoDraft.kind==='neighbors'?[n]:[...atoms,n]).join(' ')
    } else if(action==='energyAtomClear') field.value=''
    syncForm(c)
  } else if(active(c)) {
    if(action==='energyPoint') {
      select(c,Number(button.dataset.i))
      const chart=$('#eg-chart',c.work)
      chart.focus({preventScroll:true})
      $('.eg-panels',c.work).scrollIntoView({block:'start'})
    }
    if(action==='energyPrev'||action==='energyNext') {
      const n=c.geo.g.rows.length
      select(c,(c.geo.index+(action==='energyNext'?1:-1)+n)%n)
    }
    if(action==='energyData'||action==='energySVG')
      return request(c,action==='energySVG'?'geometry/svg':'geometry/download',c.geo.g.metric)
  }
}
