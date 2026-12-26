// Local read-only exploration of a verified run. Revalidate the complete
// profile on export. Pointer and keyboard movement never touch the server.
import { $, $$, btn, esc, tool, warnings } from './ui.js'
import { signed, decimal } from './difference-plot.js'
import {
  atomName, contacts, correctLine, drawLine, lineDownload, lineIndex, lineMove, pairLabel, windowLabel, windows
} from './difference-line-plot.js'

const unit='e/bohr³'
const xyz=p=>p.xyz_angstrom.map(decimal).join('，')
const value=p=>`<b class="${p.value<0?'diff-blue':p.value>0?'diff-orange':''}" title="${p.value} ${unit}">${signed(p.value)} ${unit}</b>`

export function lineControls(reference) {
  return `<section id="diff-line" hidden aria-label="沿原子连线读取差分电子密度">
    <div class="dl-pair">
      <div class="dl-ends">
        <label>起点 A<select id="diff-line-a" autocomplete="off"></select></label>
        ${tool('differenceLineSwap','互换起点与终点','swap')}
        <label>终点 B<select id="diff-line-b" autocomplete="off"></select></label>
      </div>
      <label>跨片段距离<select id="diff-line-contact" autocomplete="off"></select></label>
    </div>
    <div id="diff-line-error" role="alert"></div>
    <div id="diff-line-body" hidden>
      <div class="diff-columns">
        <section>
          <div class="row wrap between dl-heading">
            <h3 id="diff-line-title"></h3>
            <div class="row dl-ranges" role="group" aria-label="曲线显示范围">
            ${Object.entries(windows).map(([k,w])=>btn('differenceLineWindow',w.title,'','',
              `data-window="${k}" aria-label="${windowLabel(k)}" title="${windowLabel(k)}"`)).join('')}
            </div>
          </div>
          <canvas id="diff-line-canvas" tabindex="0" role="slider" aria-label="曲线取样点" aria-describedby="diff-line-help"></canvas>
          <div class="diff-range">
            ${tool('differenceLinePrev','前一点','back')}
            <input type="range" id="diff-line-index" step="1" min="1" max="201" aria-label="曲线点号" autocomplete="off">
            ${tool('differenceLineNext','后一点','next')}
            <output for="diff-line-index" id="diff-line-number"></output>
          </div>
          <div id="diff-line-readout" role="status"></div>
          <small id="diff-line-help">在图上拖动或按方向键逐点读取，按住 Shift 每次移动 10 点。核附近峰值过高时可放大中段，纵轴随显示范围调整。</small>
        </section>
        <section class="diff-side dl-side">
          <div class="row wrap between">
            <h3>最近 CUBE 格点</h3>
            <label class="check"><input id="diff-line-grid" type="checkbox" autocomplete="off">叠加空心点</label>
          </div>
          <div id="diff-line-nearest"></div>
          ${btn('differenceLineGrid','在截面定位','layers','outline')}
          <small>格点可能偏离所选连线。三维偏移是两处取样位置的距离，格点值不参与曲线求值。</small>
          <div class="row wrap diff-save">
            ${btn('differenceLinePNG','曲线 PNG','download','primary')}
            ${btn('differenceLineCSV','曲线 CSV','download','outline')}
          </div>
          <small>PNG 保留当前窗口和标记。CSV 含全程 201 个点、两组 XYZ 坐标和读数。下载前复核原件。</small>
          <details><summary>端点与当前点原始数值</summary><div id="diff-line-precision"></div></details>
        </section>
      </div>
      <p class="diff-note">${esc(reference)}。沿两核连线等距取 201 点，用原子轨道与差分密度矩阵直接求值，不作网格插值，不重算 SCF。正值为局部增加，负值为局部减少。峰谷不能说明键级、转移电荷量或能垒。</p>
    </div>
  </section>`
}

export function lineController(c,{api,endpoint,downloadPath,busy,ready,current,back}) {
  const el=k=>c.el('line-'+k),button=s=>$('[data-act=differenceLine'+s+']',c.root)
  const canvas=el('canvas'),slider=el('index'),panel=el('body')
  let data,geometry,drag,frame,choices,view={index:101,window:'all',grid:false}
  const visible=()=>current(c,c.serial)&&!c.el('line').hidden
  const active=()=>visible()&&data&&!panel.inert
  const selected=()=>({a:Number(el('a').value),b:Number(el('b').value)})
  const pending=(id,q)=>visible()&&current(c,id)&&selected().a===q.a&&selected().b===q.b

  function clear() {
    drag=geometry=data=null
    panel.hidden=true
    panel.inert=false
    canvas.width=canvas.height=1
    for(const key of ['title','readout','nearest','precision','error']) el(key).replaceChildren()
  }
  function reject(e) {
    clear()
    ready(c)
    el('error').innerHTML=warnings([e.message||'本次曲线核对失败。','已停止显示和下载。请核对本次运行的原件，或重新读取。'])+
      btn('differenceLineRetry','重新核对','reset','outline')
    el('error').scrollIntoView({block:'nearest'})
  }
  function annotate(p) {
    const n=p.nearest,desc=`第 ${p.index} 点，距 A ${decimal(p.distance_angstrom)} Å，直接值 ${signed(p.value)} ${unit}`
    const bounds=windows[view.window]
    canvas.setAttribute('aria-valuemin',bounds.start)
    canvas.setAttribute('aria-valuemax',bounds.end)
    canvas.setAttribute('aria-valuenow',p.index)
    canvas.setAttribute('aria-valuetext',desc)
    slider.setAttribute('aria-valuetext',desc)
    slider.min=bounds.start
    slider.max=bounds.end
    slider.value=p.index
    button('Prev').disabled=p.index<=bounds.start
    button('Next').disabled=p.index>=bounds.end
    el('number').textContent=p.index+' / 201'
    el('readout').innerHTML=`<div class="row wrap between"><strong>距 ${atomName(data,data.a)}　${decimal(p.distance_angstrom)} Å</strong>
      <span>直接值 ${value(p)}</span></div>
      <small><span>XYZ（Å） ${xyz(p)}</span> <span>${windowLabel(view.window)}</span></small>`
    el('nearest').innerHTML=`<div class="row wrap between"><span>${n.indices.join(' · ')}</span>${value(n)}</div>
      <small>XYZ（Å） ${xyz(n)}<br>三维偏移　${decimal(n.offset_angstrom)} Å</small>`
    if(details.open) precision(p)
  }
  const details=$('details',panel)
  details.ontoggle=()=>{if(data&&details.open) precision(data.points[view.index-1])}
  function precision(p) {
    const n=p.nearest
    const original=(label,pt)=>`<p>${label}（Å）<br>${pt.xyz_angstrom.join('，')}</p>`
    el('precision').innerHTML=original('A · '+atomName(data,data.a),data.atoms[data.a-1])+
      original('B · '+atomName(data,data.b),data.atoms[data.b-1])+
      `<p>总长 ${data.distance_angstrom} Å<br>距起点 ${p.distance_angstrom} Å</p>`+
      original('直接求值点',p)+original('最近格点',n)+
      `<p>偏移 ${n.offset_angstrom} Å<br>直接值 ${p.value} ${unit}<br>格点值 ${n.value} ${unit}</p>`
  }
  function draw() {
    if(!visible()||!data) return
    try {geometry=drawLine(canvas,data,view)}
    catch(e) {reject(e)}
  }
  function paint(index=view.index) {
    if(!active()) return
    const {start,end}=windows[view.window]
    view.index=Math.max(start,Math.min(end,index))
    annotate(data.points[view.index-1])
    draw()
  }
  function zoom(key) {
    if(!active()||!Object.hasOwn(windows,key)) return
    view.window=key
    for(const b of $$('[data-window]',c.el('line'))) b.setAttribute('aria-pressed',String(key===b.dataset.window))
    const {start,end}=windows[key]
    paint(view.index<start||view.index>end?(start+end)/2:view.index)
  }
  function show(s) {
    data=s
    el('title').textContent=pairLabel(s)+'  ·  '+decimal(s.distance_angstrom)+' Å'
    button('Grid').textContent='定位到 '+c.axis.toUpperCase()+' 法向截面'
    panel.hidden=false
    ready(c)
    zoom(view.window)
  }
  function sync(q) {
    for(const k of ['a','b']) {
      const other=k==='a'?q.b:q.a
      for(const opt of el(k).options) opt.disabled=Number(opt.value)===other
      el(k).value=String(q[k])
    }
    const i=choices.findIndex(p=>p.a===q.a&&p.b===q.b)
    el('contact').value=String(i)
  }
  async function load(pair,intent='reset') {
    if(!visible()) return
    const id=++c.serial
    clear()
    if(intent==='reset') {view.window='all';view.index=101}
    if(intent==='swap') {
      view.index=202-view.index
      view.window=({first:'last',last:'first'})[view.window]||view.window
    }
    const q={...c.query,a:pair.a,b:pair.b}
    sync(q)
    if(q.a===q.b||!q.a||!q.b) return reject(Error('请指定两个不同的原子。'))
    busy(c,'正在核对原件并读取 201 个直接求值点…')
    try {
      const result=await api(endpoint('/pyscf/difference/line'),q)
      if(!pending(id,q)) return
      if(!correctLine(result,q,c.s)) throw Error('原子对、差分场或 201 点坐标与本次运行不符。')
      show(result)
    } catch(e) {if(pending(id,q)) reject(e)}
  }
  async function save(type) {
    if(!active()) return
    const id=++c.serial,q={...c.query,...selected()},source=data,mark={...view}
    const focus=document.activeElement
    panel.inert=true
    busy(c,'正在复核当前连线与原始差分场…')
    try {
      const result=await api(endpoint('/pyscf/difference/line'),q)
      if(!pending(id,q)) return
      if(!correctLine(result,q,c.s)||JSON.stringify(source)!==JSON.stringify(result))
        throw Error('重新读取的曲线与当前显示不一致，已取消下载。')
      const blob=await lineDownload(result,mark,type)
      if(!pending(id,q)) return
      const url=URL.createObjectURL(blob)
      downloadPath(url,`MolWeave-line-${atomName(source,q.a)}-${atomName(source,q.b)}.${type}`)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      ready(c)
    } catch(e) {if(pending(id,q)) reject(e)}
    finally {
      if(pending(id,q)) {
        panel.inert=false
        if(data&&document.activeElement===document.body) focus?.focus({preventScroll:true})
      }
    }
  }

  function open() {
    if(!c.s||!c.el('line').hidden) return
    c.el('line').hidden=false
    if(!choices) {
      choices=contacts(c.s)
      for(const k of ['a','b']) {
        const options=c.s.atoms.map(a=>new Option(atomName(c.s,a.index)+' · 片段 '+a.fragment,a.index))
        el(k).replaceChildren(...options)
      }
      const blank=new Option('自选原子对',-1)
      blank.disabled=true
      el('contact').replaceChildren(blank,...choices.map((p,i)=>new Option(
        atomName(c.s,p.a)+' → '+atomName(c.s,p.b)+' · '+p.distance.toFixed(4)+' Å',i)))
      return load(choices[0])
    }
    return load(selected(),'retain')
  }
  function locate() {
    if(!active()) return
    back({point:data.points[view.index-1],pair:pairLabel(data)})
  }
  function track(e) {
    if(!active()||!geometry) return
    const rect=canvas.getBoundingClientRect()
    const i=lineIndex(geometry,(e.clientX-rect.left)*geometry.width/rect.width)
    if(i!==view.index) paint(i)
  }
  canvas.onpointerdown=e=>{
    if(!active()||!e.isPrimary||e.button!==0) return
    canvas.focus({preventScroll:true})
    drag=e.pointerId
    canvas.setPointerCapture(drag)
    track(e)
  }
  canvas.onpointermove=e=>{if(e.pointerId===drag) track(e)}
  canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=e=>{if(e.pointerId===drag) drag=null}
  canvas.onkeydown=e=>{
    if(!active()||e.ctrlKey||e.altKey||e.metaKey) return
    const next=lineMove(view,e.key,e.shiftKey)
    if(next!==null) {e.preventDefault();paint(next)}
  }
  slider.oninput=()=>paint(slider.valueAsNumber)
  el('grid').onchange=()=>{if(active()) {view.grid=el('grid').checked;draw()}}
  el('a').onchange=el('b').onchange=()=>load(selected())
  el('contact').onchange=()=>{
    const pair=choices?.[el('contact').value]
    if(pair) load(pair)
  }
  const observer=new ResizeObserver(()=>{
    if(!active()||frame) return
    frame=requestAnimationFrame(()=>{
      frame=null
      if(active()&&geometry?.width!==Math.max(318,Math.round(canvas.clientWidth))) draw()
    })
  })
  observer.observe(canvas)
  function close() {
    c.el('line').hidden=true
    clear()
  }
  return {open,close,destroy(){
    observer.disconnect()
    if(frame) cancelAnimationFrame(frame)
  },actions:{
    differenceLineRetry:()=>load(selected()),
    differenceLineSwap:()=>{const p=selected();return load({a:p.b,b:p.a},'swap')},
    differenceLineWindow:b=>zoom(b.dataset.window),
    differenceLineGrid:locate,
    differenceLinePrev:()=>paint(view.index-1),
    differenceLineNext:()=>paint(view.index+1),
    differenceLineCSV:()=>save('csv'),
    differenceLinePNG:()=>save('png')
  }}
}
