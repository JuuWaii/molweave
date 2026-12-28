// Only the verified displacements are plotted. No nearest-image search,
// wrapping, or determination of bonds or membership takes place here.
import {esc} from './ui.js'

const maxDraw=96
const clamp=(x,min,max)=>Math.max(min,Math.min(x,max))
const rad=x=>x*Math.PI/180
const px=x=>Number(x.toFixed(3))
export const camera=()=>({yaw:-21,pitch:14,zoom:1,fit:false})
export const imageType=(x,center)=>x.atom===center?'self':x.shift.some(Boolean)?'shifted':'base'

export function cellCorners(cell,origin) {
  // Bit i indicates the positive endpoint of lattice vector i.
  return Array.from({length:8},(_,k)=>origin.map((v,j)=>
    cell.reduce((x,row,i)=>x+((1<<i)&k?row[j]:0),v)))
}
function rotate([x,y,z],view) {
  const a=rad(view.yaw),b=rad(view.pitch)
  const u=x*Math.cos(a)+z*Math.sin(a),v=z*Math.cos(a)-x*Math.sin(a)
  return [u,v*Math.sin(b)-y*Math.cos(b),v*Math.cos(b)+y*Math.sin(b)]
}

export function projectImages(data,count,focus,view,width,height) {
  const {cell,origin,images,center}=data
  const shown=images.slice(0,Math.min(count,maxDraw))
  if(focus>shown.length&&focus<=count) shown[shown.length-1]=images[focus-1]
  const corners=cellCorners(cell,origin).map(p=>rotate(p,view))
  const extent=images[count-1]?.distance||0
  const w=width/2,h=height/2
  // A fixed isotropic scale preserves a readable local frame on rotation.
  let left=-extent,right=extent,top=-extent,bottom=extent
  if(view.fit||!extent) for(const [x,y] of corners) {
    left=Math.min(x,left);right=Math.max(x,right)
    top=Math.min(y,top);bottom=Math.max(y,bottom)
  }
  const scale=Math.min((width-88)/(right-left),(height-92)/(bottom-top))*view.zoom
  const projected=([x,y,z])=>({
    x:w+(x-(left+right)/2)*scale,
    y:h+(y-(top+bottom)/2)*scale,z
  })
  const centerPoint={...projected([0,0,0]),id:0,kind:'center',r:13}
  const points=shown.map(image=>({...projected(rotate(image.delta,view)),id:image.id,
    kind:imageType(image,center),r:image.id===focus?11:shown.length>45?5:shown.length>16?8:10}))
  return {centerPoint,corners:corners.map(projected),points,omitted:count-shown.length}
}

export function pickImage(points,selected,x,y) {
  const hits=points.map(p=>({id:p.id,d:Math.hypot(p.x-x,p.y-y)}))
    .filter(p=>p.d<=16).sort((a,b)=>a.d-b.d)
  if(!hits.length) return
  const ids=hits.filter(p=>p.d<hits[0].d+1).map(p=>p.id).sort((a,b)=>a-b)
  return ids[(ids.indexOf(selected)+1)%ids.length]
}

const colors={
  base:['#baf9eb','#0c9d87','#005548'],
  self:['#d8eaff','#508de5','#254997'],
  center:['#f5fcff','#90a6b7','#43576e'],
  shifted:['#fff2d9','#eaa646','#9c4818']
}
const defs=Object.entries(colors).map(([key,c])=>`<radialGradient id="pn-ink-${key}" cx=".31" cy=".24" r=".82">
  <stop stop-color="${c[0]}"/><stop offset=".53" stop-color="${c[1]}"/><stop offset="1" stop-color="${c[2]}"/></radialGradient>`).join('')
const pos=p=>px(p.x)+' '+px(p.y)
const line=(a,b,css)=>`<path d="M${pos(a)} L${pos(b)}" class="pn-${css}"/>`

function glyph(p) {
  const {r,kind}=p
  const symbol=kind==='shifted'?`<rect x="-${r}" y="-${r}" width="${2*r}" height="${2*r}" rx="3"/>`:
    kind==='self'?`<path d="M0 -${r}L${r} 0 0 ${r} -${r} 0Z"/>`:
    kind==='center'?`<circle class="pn-core" r="${r}"/><path class="pn-cross" d="M-7 0H7 M0 -7V7"/>`:`<circle r="${r}"/>`
  return `<g transform="translate(${pos(p)})" data-pn-point="${p.id}" fill="url(#pn-ink-${kind})" stroke="${colors[kind][2]}">${symbol}</g>`
}

function axes(view,w,h) {
  const start={x:w-40,y:h-39}
  return [0,1,2].map(i=>{
    const [x,y]=rotate([+(i===0),+(i===1),+(i===2)],view)
    const end={x:start.x+20*x,y:start.y+20*y}
    return `<g fill="${['#d46055','#10a087','#5387d6'][i]}">
      <path d="M${pos(start)} L${pos(end)}" stroke="${['#d46055','#10a087','#5387d6'][i]}" stroke-width="2"/>
      <text x="${px(start.x+x*31)}" y="${px(start.y+4+y*31)}">${'XYZ'[i]}</text></g>`
  }).join('')
}

function labels(points,focus,w,h,name) {
  const taken=[{x:w-43,y:h-40,w:41,h:39}]
  let result=''
  // Leave crowded labels in the linked list. Never move the underlying point.
  for(const p of [...points].sort((a,b)=>(b.id===focus)-(a.id===focus)||a.id-b.id)) {
    if(taken.length>=13||p.x<0||p.y<0||p.x>w||p.y>h) continue
    const text=name(p.id),half=text.length*3.9+6
    for(const [dx,dy] of [[1,-1],[-1,1],[1,1],[-1,-1],[0,-1],[0,1]]) {
      const x=p.x+dx*(half+9),y=p.y+dy*(p.r+14)
      if(x-half<2||x+half>w-2||y<12||y>h-12) continue
      if(taken.some(r=>Math.abs(r.x-x)<r.w+half+2&&Math.abs(r.y-y)<r.h+11)) continue
      if(points.some(q=>Math.abs(q.x-x)<q.r+half+1&&Math.abs(q.y-y)<q.r+10)) continue
      taken.push({x,y,w:half,h:10})
      const k=p.r/Math.hypot(x-p.x,y-p.y)
      result+=line({x:p.x+k*(x-p.x),y:p.y+k*(y-p.y)},{x,y},'lead')
      result+=`<g class="pn-tag${p.id===focus?' pn-chosen':''}" transform="translate(${px(x)} ${px(y)})">
        <rect x="-${half}" y="-10" width="${2*half}" height="20" rx="5"/>
        <text y="4">${esc(text)}</text></g>`
      break
    }
  }
  return result
}

export function picture(projected,view,focus,width,height,name) {
  const {centerPoint:center,corners,points}=projected
  const selected=points.find(p=>p.id===focus)
  const all=[center,...points]
  const edges=corners.flatMap((p,i)=>[1,2,4].filter(bit=>!(i&bit))
    .map(bit=>line(p,corners[i+bit],'edge')))
  // Depth ordering, with the selection ring drawn last for occlusions.
  const order=all.slice().sort((a,b)=>a.z-b.z)
  return `<svg aria-hidden="true" viewBox="0 0 ${width} ${height}">
    <defs>${defs}</defs>${edges.join('')}
    ${selected?line(center,selected,'vector'):''}
    ${order.map(glyph).join('')}
    ${selected?`<circle class="pn-ring" r="16" cx="${px(selected.x)}" cy="${px(selected.y)}"/>`:''}
    ${axes(view,width,height)}${labels(all,focus,width,height,name)}
  </svg>`
}

export function mountMap(el,{current,data,select}) {
  let drawing,drag,frame,previous
  const render=()=>{
    frame=null
    if(!el.isConnected) return
    const {count,focus,view,name}=data()
    const width=Math.max(200,el.clientWidth),height=Math.max(170,el.clientHeight)
    drawing=projectImages(current,count,focus,view,width,height)
    // Keep a new selection visible even after a previous manual zoom.
    const off=p=>p.x<16||p.x>width-16||p.y<16||p.y>height-16
    if(focus!==previous&&drawing.points.some(p=>p.id===focus&&off(p))) {
      view.zoom=1
      drawing=projectImages(current,count,focus,view,width,height)
    }
    previous=focus
    const fit=el.parentElement.querySelector('[data-act=periodicFit]')
    fit.setAttribute('aria-pressed',String(view.fit||!count))
    fit.lastChild.textContent=view.fit&&count?'回到局域':'完整晶胞'
    el.innerHTML=picture(drawing,view,focus,width,height,name)
    const clipped=drawing.points.some(off)
    el.nextElementSibling.textContent=[
      drawing.omitted?`画出最近 ${drawing.points.length-(focus>maxDraw?1:0)} 个${focus>maxDraw?'及所选项':''}，另 ${drawing.omitted} 个见全表。`:'',
      clipped?'有镜像位于视野外，复位可查看。':'',
      drawing.corners.some(off)?'视野可能截去部分晶胞线。':'显示中心所在晶胞。'
    ].join('')
  }
  function refresh() {
    if(!frame) frame=requestAnimationFrame(render)
  }
  const observer=new ResizeObserver(refresh)
  observer.observe(el)
  const move=(x,y)=>{
    const {view}=data()
    view.yaw=(view.yaw+x)%360
    view.pitch=(view.pitch+y)%360
    refresh()
  }
  const command=key=>{
    const {view}=data()
    if(key==='0') Object.assign(view,camera())
    else if(key==='fit') Object.assign(view,{fit:!view.fit,zoom:1})
    else view.zoom=clamp(view.zoom*(key==='+'?1.24:1/1.24),.5,4)
    refresh()
  }
  el.onkeydown=e=>{
    const delta={ArrowLeft:[-10,0],ArrowRight:[10,0],ArrowUp:[0,10],ArrowDown:[0,-10]}
    if(Object.hasOwn(delta,e.key)) move(...delta[e.key])
    else if(['+','=','-','0'].includes(e.key)) command(e.key==='='?'+':e.key)
    else return
    e.preventDefault()
  }
  el.onpointerdown=e=>{
    if(!e.isPrimary||e.button) return
    el.setPointerCapture(e.pointerId)
    drag={x:e.clientX,y:e.clientY,id:e.pointerId}
  }
  el.onpointermove=e=>{
    if(drag?.id!==e.pointerId) return
    const x=e.clientX-drag.x,y=e.clientY-drag.y
    if(!drag.moved&&Math.hypot(x,y)<4) return
    move(x*.6,y*.6)
    drag={x:e.clientX,y:e.clientY,id:e.pointerId,moved:true}
  }
  el.onpointerup=e=>{
    if(drag?.id!==e.pointerId) return
    const click=!drag.moved
    drag=null
    if(!click||!drawing) return
    const {left,top}=el.getBoundingClientRect()
    const id=pickImage(drawing.points,data().focus,e.clientX-left,e.clientY-top)
    if(id) select(id)
  }
  el.onlostpointercapture=el.onpointercancel=()=>{drag=null}
  render()
  return {refresh,command,destroy:()=>{observer.disconnect();if(frame) cancelAnimationFrame(frame)}}
}
