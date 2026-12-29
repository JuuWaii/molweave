// One controller per authorized preview. Only the bounded renderer is shared
// between interactions. Selection, frame and all worker data die on reset.
import {esc,icon} from './ui.js'
import {offset,physical,initialView,nearest,atomPoint} from './mrc-field.js'
import {axis,axes,round,display,units,meaning,layerLabel,meshLabel,paintVolume,slice,planeCSV,picture} from './mrc-plots.js'

const clamp=(x,lo,hi)=>Math.max(lo,Math.min(hi,x))
const wrap=x=>((x+180)%360+360)%360-180
const coords=p=>p.map(x=>round(x,9)).join(', ')
const choice=(id,text)=>`<label class="check"><input type="checkbox" id="mv-${id}">${text}</label>`
const button=(id,text,kind='text')=>`<button type="button" class="${kind}" id="mv-${id}">${text}</button>`
const fallback='此环境暂不能绘制三维图。仍可核对截面、格点和 CSV。'
const complex='等值面过于复杂。请调高阈值或缩小视图。截面和读数仍完整。'
const warnings=(frame,outside)=>frame.issue?(frame.issue==='complex'?complex:fallback):
  [frame.layers.some(l=>l?.edge)?'等值面触及采样盒边界，可能不闭合。':'',
    frame.clipped?'部分投影超出画框，请缩小查看。':'',
    outside?'所选格点投影在画框外。':'',
    !frame.occupied?'当前视角无可见对象，请核对阈值、图层和视角。':''].filter(Boolean).join(' ')

function markup(d) {
  return `<div class="mv-pair">
    <section>
      <div class="row between"><strong>三维等值面</strong>${button('reset','复位视图')}</div>
      <div class="mv-scene">
        <canvas id="mv-volume" tabindex="0" aria-label="三维投影，方向键旋转，加减键缩放，Home 复位" aria-describedby="mv-render mv-warning"></canvas>
        <span id="mv-pending" role="status">正在构建等值面…</span>
      </div>
      <div class="row wrap mv-layers">
        ${d.range[1]>0?choice('pos','<b class="mv-plus">橙 · 正</b>'):''}
        ${d.range[0]<0?choice('neg','<b class="mv-minus">蓝 · 负</b>'):''}
        ${choice('atoms','原子')}${choice('probe','格点标记')}
      </div>
      <div class="mv-level">
        <label for="mv-level">阈值大小</label>
        <input type="number" inputmode="decimal" step="any" min="0" id="mv-level" aria-describedby="mv-level-unit mv-level-problem">
        <small id="mv-level-unit">${units(d)}</small>
      </div>
      <small role="alert" id="mv-level-problem"></small>
      <label class="mv-range">缩放<input id="mv-zoom" type="range" min="35" max="300"><span id="mv-size"></span></label>
      <small id="mv-render" role="status"></small><small id="mv-warning"></small>
    </section>
    <section>
      <div class="row between"><strong id="mv-layer-title"></strong>
        <select id="mv-axis" aria-label="截面法向">${axis.map((a,i)=>`<option value="${i}">沿 ${a}</option>`).join('')}</select>
      </div>
      <canvas id="mv-slice" tabindex="0" aria-label="点选格点或按方向键移动读数，Page Up 和 Page Down 换层" aria-describedby="mv-value mv-point"></canvas>
      <div class="row mv-colors">
        <small id="mv-lo"></small><span aria-hidden="true"></span><small id="mv-hi"></small>${choice('full','全场量程')}
      </div>
      <label class="mv-range">层号<input type="range" id="mv-layer" min="1"><span id="mv-layer-num"></span></label>
      <div class="mv-indices">${axis.map((a,k)=>`<label>${a}<input type="number" id="mv-${a.toLowerCase()}" aria-label="${a} 格号" inputmode="numeric" min="1" max="${d.shape[k]}" step="1"></label>`).join('')}</div>
      <small id="mv-grid-problem" role="alert"></small>
      <small id="mv-color-info"></small>
    </section>
  </div>
  <div class="mv-readout">
    <div aria-live="polite" aria-atomic="true">
      <strong id="mv-value"></strong>
      <div id="mv-point"></div>
      <small id="mv-near"></small>
    </div>
    <div>
      <div class="row wrap">${button('min','找最小值')}${button('max','找最大值')}${button('center','盒中心附近')}</div>
      <div class="row mv-site"><label>原子序号<input type="number" id="mv-atom" min="1" max="${d.atoms.length}" value="1" inputmode="numeric"></label>
        ${button('locate','定位到附近格点','outline')}</div>
      <small id="mv-site-info"></small>
    </div>
  </div>
  <div class="mv-footer">
    <div><small>${meaning[d.quantity]}</small><small>PNG 含结构投影与读数，CSV 含本层全部坐标和场值。分享前请核对授权。</small></div>
    ${button('csv','本层 CSV','outline')}${button('png',icon('download',16)+'双图 PNG','primary')}
  </div>
  <small role="status" id="mv-feedback"></small>
  <details id="mv-help">
    <summary>旋转、读数与图像限制</summary>
    <p>在三维图上拖动，或聚焦后用方向键旋转，＋ / − 缩放，Home 复位。原子球只示意位置，不推测键。格点圆标叠在最前方，不表示真实遮挡。改变阈值只影响本页，不改变 PyMOL 包预设。</p>
    <p>截面点击或用方向键选格，Page Up / Down 沿法向换层，按住 Shift 每次移动五格。格号从 1 起。截面色块以采样点为中心，画面像素有限，请以格点读数为准。极值按原 CUBE 定位，并列时取遍历首项。原子编号沿用原始顺序，最近格点可能在盒边。判断原子是否在采样范围外时计入原预览的格点位置舍入误差。距离相同的原子先列小编号。</p>
    <p>阈值按 Float32 取值。每个网格单元分成六个四面体，边上线性插值，每种符号只绘制当前视角下最近的一层表面。透明度仅为显示。每个符号最多 185,000 个顶点、300,000 个三角形。过于复杂时仅显示完整截面。短边过窄或接近边界时请核对原件。</p>
    <p>空间单位 Å。MRC 单精度场值按 X 最快读取，格号 i 对应原点 + (i−1) × 步长。与原始 CUBE 理论坐标的最大单轴差见「返回预览与 ZIP」。</p>
    <p id="mv-exact"></p>
    <p>MRC SHA-256 <code>${esc(d.hash)}</code></p>
  </details>`
}

export function mountView(root,d,active,downloadPath) {
  root.innerHTML=markup(d)
  const el=id=>root.querySelector('#mv-'+id)
  const text=(id,t)=>{el(id).textContent=t}
  const media=matchMedia('(prefers-color-scheme: dark)')
  const image=el('volume'),plane=el('slice'),png=el('png'),csv=el('csv')
  const fields=axis.map(k=>el(k.toLowerCase()))
  const [lo,hi]=d.range
  let s=initialView(d),worker,frame,map,drag,observer,timeout,queued,pending,paint,serial=0,revision=0
  let visible=false,closed=false,autoFit=false,saving=false,invalidLevel=false,invalidPoint=false
  const alive=()=>visible&&!closed&&active()
  const on=(id,fn)=>el(id).addEventListener('click',()=>{if(alive())fn()})
  function canSave() {
    const disabled=invalidLevel||invalidPoint||saving||!visible
    png.disabled=disabled||!frame||!!paint||!!pending||!!queued||!!drag
    csv.disabled=disabled
  }
  function changed() {
    revision++
    text('feedback','')
    canSave()
  }
  function measure() {
    const pos=physical(d,s.pos),val=d.values[offset(d.shape,s.pos)]
    const near=nearest(d,s.pos)
    text('point',`格号 (${s.pos.map(x=>x+1).join(', ')}) · (${coords(pos)}) Å`)
    text('value',`${display(d,val)} ${units(d)}`)
    text('near',`最近原子 ${near.symbol} ${near.index+1} · 相距 ${round(near.distance,6)} Å`)
    text('exact',`格点坐标 (${pos.join(', ')}) Å。场值 ${val} ${units(d)}。原点 (${d.origin.join(', ')}) Å。步长 (${d.step.join(', ')}) Å。`)
    text('layer-title',layerLabel(d,s))
    text('layer-num',`${s.pos[s.axis]+1} / ${d.shape[s.axis]}`)
    el('layer').max=d.shape[s.axis]
    el('layer').value=s.pos[s.axis]+1
    fields.forEach((field,i)=>{if(field.valueAsNumber!==s.pos[i]+1)field.value=s.pos[i]+1})
  }
  function size(canvas,fast=false) {
    const w=canvas.clientWidth,h=canvas.clientHeight
    if(w<1||h<1)return
    const scale=Math.min(fast ? .85 : Math.max(1.65,Math.min(2.25,window.devicePixelRatio||1)),
      (fast?480:1080)/w,(fast?380:810)/h)
    return [Math.max(1,Math.round(w*scale)),Math.max(1,Math.round(h*scale))]
  }
  function drawSlice() {
    const box=size(plane)
    if(!box)return
    const [w,h]=box
    if(plane.width!==w)plane.width=w
    if(plane.height!==h)plane.height=h
    map=slice(plane,d,s,media.matches)
    const limit=map.limit
    text('lo',round(d.quantity==='density'?0:-limit))
    text('hi',round(limit))
    root.classList.toggle('mv-positive',d.quantity==='density')
    root.classList.toggle('mv-zero',!limit)
    text('color-info',`${s.full?'全场极值色标':'色标上限取 4 倍阈值与全场最大绝对值中的较小值'} · ${units(d)}。本层 ${map.clipped} 格超出色标，仅颜色饱和。`)
  }
  function drawSurface() {
    if(!frame||frame.issue)return
    const outside=paintVolume(image,d,s,frame,media.matches)
    text('warning',warnings(frame,outside))
  }
  function settled(result) {
    frame=result
    if(frame.issue) {
      image.getContext('2d').clearRect(0,0,image.width,image.height)
      text('warning',warnings(frame))
    } else drawSurface()
    el('pending').hidden=!frame.issue
    if(frame.issue)text('pending','三维未绘制')
    text('render',frame.issue?'':meshLabel(s,frame.layers))
    canSave()
  }
  function unavailable() {
    clearTimeout(timeout)
    pending=queued=null
    worker?.terminate()
    worker=null
    if(alive())settled({issue:'unavailable'})
  }
  function send() {
    if(pending||!queued||!alive())return
    if(!worker)return unavailable()
    pending=queued
    queued=null
    timeout=setTimeout(unavailable,12000)
    try {worker.postMessage(pending)} catch {unavailable()}
  }
  function start() {
    try {
      worker=new Worker(new URL('./mrc-worker.js',import.meta.url),{type:'module'})
      worker.onerror=e=>{e.preventDefault();unavailable()}
      worker.onmessageerror=unavailable
      worker.onmessage=({data})=>{
        if(!pending||pending.id!==data.id)return
        const {w:width,h:height,camera}=pending
        pending=null
        clearTimeout(timeout)
        if(!alive())return
        if(!data.issue&&(!(data.rgba instanceof Uint8ClampedArray)||data.rgba.length!==4*width*height))return unavailable()
        if(queued||needsMesh) {
          // Keep up with a long drag, but use the camera belonging to these
          // pixels, never a newer screen transform for the marker or axes.
          if(drag&&!data.issue&&camera.level===s.level&&camera.pos===s.posOn&&camera.neg===s.neg&&camera.atoms===s.atoms)
            paintVolume(image,d,{...s,...camera,pos:s.pos},{...data,width,height},media.matches)
          if(!needsMesh)send()
          return
        }
        if(autoFit) {
          autoFit=false
          if(data.clipped) {
            el('zoom').value=68
            el('zoom').dispatchEvent(new Event('input'))
            return
          }
        }
        settled({...data,width,height})
      }
      worker.postMessage({grid:{shape:d.shape,step:d.step,origin:d.origin,range:d.range,atoms:d.atoms,values:d.values}})
    } catch {unavailable()}
  }
  function render() {
    const box=size(image,!!drag)
    if(!box)return
    const [w,h]=box
    const {angle,tilt,alpha,zoom,atoms,posOn:pos,neg,level}=s
    queued={id:++serial,w,h,camera:{angle,tilt,alpha,zoom,atoms,pos,neg,level}}
    send()
  }
  let needsMesh=false
  function schedule(mesh=false) {
    if(!alive())return
    changed()
    if(mesh) {
      if(!drag)image.getContext('2d').clearRect(0,0,image.width,image.height)
      frame=null
      queued=null
      needsMesh=true
      el('pending').hidden=false
      text('pending','绘制中…')
      text('warning','')
      text('render','')
    }
    if(!paint)paint=requestAnimationFrame(()=>{
      paint=null
      if(!alive())return
      drawSlice()
      if(needsMesh) {needsMesh=false;render()}
      else drawSurface()
      canSave()
    })
    canSave()
  }

  function pick(pos,fromAtom=false) {
    if(!alive())return
    invalidPoint=false
    text('grid-problem','')
    if(!fromAtom)text('site-info','')
    s.pos=pos
    measure()
    schedule()
  }
  function shift(k,n) {
    const next=s.pos.slice()
    next[k]=clamp(next[k]+n,0,d.shape[k]-1)
    pick(next)
  }
  function defaults() {
    const {pos,axis,full}=s
    s={...initialView(d),pos,axis,full}
    for(const [key,value] of Object.entries({pos:s.posOn,neg:s.neg,atoms:s.atoms,probe:s.probe,full:s.full}))
      if(el(key))el(key).checked=value
    el('axis').value=axis
    el('level').value=s.level
    el('level').setAttribute('aria-invalid','false')
    autoFit=true
    el('zoom').value=Math.round(100*s.zoom)
    text('size',el('zoom').value+'%')
    if(lo===hi)el('level').disabled=true
    invalidLevel=false
    text('level-problem',lo===hi?'全场恒定，无可区分的等值面。':s.fallback?'预设等值超出量程，本页改用量程内的示意阈值。':'')
    pick(pos)
    schedule(true)
  }
  on('reset',defaults)
  on('min',()=>pick(d.min.slice()))
  on('max',()=>pick(d.max.slice()))
  on('center',()=>pick(initialView(d).pos))
  on('locate',()=>{
    const i=el('atom').valueAsNumber-1
    if(!Number.isInteger(i)||i<0||i>=d.atoms.length) {
      text('site-info','请输入 1 至 '+d.atoms.length+' 的原子序号。')
      el('atom').focus()
      return
    }
    const atom=d.atoms[i],pos=atomPoint(d,i)
    const outside=atom.pos.some((x,k)=>x<d.origin[k]-d.deviation||x>d.origin[k]+(d.shape[k]-1)*d.step[k]+d.deviation)
    text('site-info',`${atom.symbol} ${i+1} · (${coords(atom.pos)}) Å。${outside?'原子在采样范围之外，已定位盒边最近格点。':'读数为附近格点值。'}`)
    pick(pos,true)
  })
  el('atom').oninput=()=>text('site-info','')
  fields.forEach(field=>field.oninput=()=>{
    if(!alive())return
    const p=fields.map(x=>x.valueAsNumber-1)
    if(p.every((x,i)=>Number.isInteger(x)&&x>=0&&x<d.shape[i]))return pick(p)
    invalidPoint=true
    text('grid-problem',`格号从 1 起，上限分别为 ${d.shape.join('、')}。图上保留上次读数。`)
    changed()
  })
  el('axis').onchange=e=>{
    if(!alive())return
    s.axis=Number(e.target.value)
    pick(s.pos)
  }
  el('layer').oninput=e=>shift(s.axis,e.target.valueAsNumber-1-s.pos[s.axis])
  el('level').oninput=e=>{
    if(!alive())return
    const v=e.target.valueAsNumber
    invalidLevel=!(Math.fround(v)>0&&Number.isFinite(Math.fround(v)))
    el('level').setAttribute('aria-invalid',String(invalidLevel))
    if(invalidLevel) {
      text('level-problem','请输入可用的正数。当前仍显示上次有效阈值。')
      changed()
      return
    }
    text('level-problem','')
    autoFit=false
    s.level=v
    schedule(true)
  }
  el('zoom').oninput=e=>{
    if(!alive())return
    autoFit=false
    s.zoom=e.target.valueAsNumber/100
    text('size',e.target.value+'%')
    schedule(true)
  }
  for(const [id,k] of Object.entries({pos:'posOn',neg:'neg',atoms:'atoms',probe:'probe',full:'full'})) {
    const input=el(id)
    if(input)input.onchange=()=>{
      if(!alive())return
      autoFit=false
      s[k]=input.checked
      schedule(!['probe','full'].includes(k))
    }
  }
  function turn(x,y) {
    autoFit=false
    s.angle=wrap(x)
    s.tilt=wrap(y)
    schedule(true)
  }
  function arrows(e,n) {
    return {ArrowLeft:[-n,0],ArrowRight:[n,0],ArrowDown:[0,-n],ArrowUp:[0,n]}[e.key]
  }
  image.onkeydown=e=>{
    if(e.altKey||e.metaKey||e.ctrlKey||!alive())return
    const move=arrows(e,e.shiftKey?20:5)
    if(move)turn(s.angle+move[0],s.tilt+move[1])
    else if(e.key==='Home')defaults()
    else if(['+','=','-','_'].includes(e.key)) {
      const slider=el('zoom')
      slider.value=clamp(slider.valueAsNumber+(e.key==='-'||e.key==='_'?-10:10),35,300)
      slider.dispatchEvent(new Event('input'))
    } else return
    e.preventDefault()
    e.stopPropagation()
  }
  image.onpointerdown=e=>{
    if(!alive()||drag||e.button!==0)return
    image.setPointerCapture(e.pointerId)
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,angle:s.angle,tilt:s.tilt}
    canSave()
  }
  image.onpointermove=e=>{
    if(!drag||drag.id!==e.pointerId||!alive())return
    turn(drag.angle+(e.clientX-drag.x)*200/image.clientWidth,drag.tilt+(drag.y-e.clientY)*200/image.clientHeight)
  }
  image.onlostpointercapture=image.onpointercancel=image.onpointerup=e=>{
    if(drag?.id===e.pointerId) {
      drag=null
      schedule(true)
    }
  }
  plane.onkeydown=e=>{
    if(e.altKey||e.metaKey||e.ctrlKey||!alive())return
    const n=e.shiftKey?5:1,move=arrows(e,n)
    if(move)shift(axes[s.axis][move[0]?0:1],move[0]||move[1])
    else if(['PageUp','PageDown'].includes(e.key))shift(s.axis,e.key==='PageUp'?n:-n)
    else return
    e.preventDefault()
    e.stopPropagation()
  }
  plane.onclick=e=>{
    if(!map||paint||!alive())return
    const box=plane.getBoundingClientRect()
    const point=map.hit((e.clientX-box.left)*plane.width/box.width,(e.clientY-box.top)*plane.height/box.height)
    if(point)pick(point)
  }
  async function save(exportPNG) {
    if((exportPNG?png:csv).disabled||!alive())return
    saving=true
    canSave()
    text('feedback','正在本机准备…')
    const version=revision
    const ok=()=>alive()&&version===revision
    const kind=exportPNG?'plot.png':axis[s.axis]+(1+s.pos[s.axis])+'.csv'
    try {
      const blob=await (exportPNG?picture(d,s,frame):planeCSV(d,s,ok))
      if(!ok())return
      if(!blob?.size)throw Error()
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,'MolWeave-'+d.quantity+'-'+kind)}
      finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      text('feedback',exportPNG?'已请求下载当前视图。':'已请求下载当前截面全部格点。')
    } catch {
      if(ok())text('feedback','未生成文件，请核对当前视图后重试。')
    } finally {
      saving=false
      canSave()
    }
  }
  on('png',()=>save(true))
  on('csv',()=>save(false))
  const resize=()=>{if(visible)schedule(true)}
  const theme=()=>{if(visible)schedule()}
  observer=new ResizeObserver(resize)
  observer.observe(image)
  observer.observe(plane)
  media.addEventListener('change',theme)
  function show() {
    if(closed)return
    visible=true
    measure()
    schedule(true)
    image.focus({preventScroll:true})
  }
  function hide() {
    visible=false
    revision++
    drag=null
    queued=null
    cancelAnimationFrame(paint)
    paint=null
    text('feedback','')
  }
  function destroy() {
    hide()
    closed=true
    clearTimeout(timeout)
    observer.disconnect()
    media.removeEventListener('change',theme)
    worker?.terminate()
    worker=frame=map=pending=null
    root.replaceChildren()
  }
  visible=true
  defaults()
  start()
  return {show,hide,destroy}
}
