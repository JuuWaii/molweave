// One orthographic frame for coordinates and vectors. The two scales are
// independent: Angstrom for positions and E_h/bohr for force. Never wrap sites.
import {esc} from './ui.js'
import {cellCorners,pickImage} from './periodic-map.js'

export const floor=1e-8
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
const project=(rows,v)=>rows.map(row=>dot(row,v))
const limit=(value,min,max)=>Math.max(min,Math.min(value,max))
const fmt=x=>Number(x.toFixed(4))
const point=(x,y)=>fmt(x)+' '+fmt(y)
const X=[1,0,0],Y=[0,1,0],Z=[0,0,1]
const planes={XY:[X,Y,Z],XZ:[X,Z,[0,-1,0]],YZ:[Y,Z,X]}

// Positive view depth is towards the observer. Re-orthogonalize after drags.
function unit(a) {
  const n=Math.hypot(...a)
  return a.map(x=>x/n)
}
function cross([a,b,c],[d,e,f]) {
  return [b*f-c*e,c*d-a*f,a*e-b*d]
}
export function turn([u,v,w],dx,dy) {
  const mix=(a,b,deg)=>a.map((x,i)=>Math.cos(deg*Math.PI/180)*x+Math.sin(deg*Math.PI/180)*b[i])
  const x=unit(mix(u,w,dx))
  const z=unit(mix(cross(x,v),v,-dy))
  return [x,unit(cross(z,x)),z]
}
export const orientation=plane=>Object.hasOwn(planes,plane)?planes[plane]:turn(planes.XY,-30,-23)

function classify(norm,vector,length) {
  if(norm===0) return 'zero'
  if(norm<floor) return 'tiny'
  if(Math.hypot(vector[0],vector[1])<=norm*1e-12) return vector[2]>0?'toward':'away'
  return length<3?'short':'arrow'
}

export function projectForces(v,view,width,height) {
  const {basis,scale,selected,element,solo}=view
  const ref=Math.max(v.max_force,1e-5)
  const base=Math.min(52,Math.min(width,height)*.136)
  const factor=base/ref
  const sites=v.atoms.map(a=>project(basis,a.xyz))
  const vectors=v.atoms.map(a=>project(basis,a.force))
  const corners=v.periodic?cellCorners(v.cell,[0,0,0]).map(p=>project(basis,p)):[]
  const points=sites.concat(corners)
  // Reserve room for the longest projected tip at 2×. The geometry stays
  // fixed while sorting, filtering, selecting or changing arrow magnification.
  const bounds=[0,1].map(i=>{
    const coordinates=points.map(p=>p[i]),lo=Math.min(...coordinates),hi=Math.max(...coordinates)
    const pad=Math.max(...vectors.map(p=>Math.abs(p[i])))*factor*2
    return {mid:(lo+hi)/2,span:hi-lo,pad}
  })
  const pixels=Math.min(...bounds.map((b,i)=>((i?height:width)-38-2*b.pad)/Math.max(b.span,1e-8)))
  const pos=p=>({x:width/2+(p[0]-bounds[0].mid)*pixels,y:height/2-(p[1]-bounds[1].mid)*pixels,z:p[2]})
  const atoms=v.atoms.map((a,i)=>{
    const pos0=pos(sites[i]),vector=vectors[i]
    const dx=vector[0]*factor*scale,dy=-vector[1]*factor*scale
    const length=Math.hypot(dx,dy)
    const included=!element||a.element===element
    const active=included&&(!solo||selected===a.index)
    const kind=classify(a.norm,vector,length)
    return {...pos0,id:a.index,name:a.element+a.index,dx,dy,vector,length,kind,included,active}
  })
  return {atoms,corners:corners.map(pos),factor:factor*scale,reference:ref,bar:base*scale}
}

function wire(corners) {
  return corners.flatMap((p,i)=>[1,2,4].filter(mask=>!(i&mask)).map(mask=>{
    const q=corners[i+mask]
    return `<path class="fv-edge" d="M${point(p.x,p.y)}L${point(q.x,q.y)}"/>`
  })).join('')
}
function glyph(p,chosen,r) {
  const at=point(p.x,p.y)
  return `<g data-fv-atom="${p.id}" class="fv-dot${p.included?'':' fv-dim'}" transform="translate(${at})">
    <circle r="${chosen?8:r}"/>${chosen?'<circle class="fv-halo" r="12"/>':''}</g>`
}
function arrow(p,selected) {
  const {x,y,dx,dy,length,kind}=p
  if(!p.active||!['arrow','toward','away'].includes(kind)) return ''
  const attrs=`data-fv-vector="${p.id}" class="fv-vector${selected?' fv-selected':''}"`
  if(kind!=='arrow') return `<g ${attrs} transform="translate(${point(x,y)})">
    <circle class="fv-pole" r="7"/>${kind==='toward'?'<circle r="2.4"/>':'<path d="M-3 -3L3 3M3 -3L-3 3"/>'}</g>`
  // The end of the triangle, not its base, is the projected vector endpoint.
  const u=dx/length,v=dy/length,h=Math.min(length*.54,selected?10:8)
  const tip=point(x+dx,y+dy),bx=x+dx-h*u,by=y+dy-h*v,w=h*.49
  return `<g ${attrs}><path d="M${point(x,y)}L${point(bx+u*h*.14,by+v*h*.14)}"/>
    <polygon points="${tip} ${point(bx-w*v,by+w*u)} ${point(bx+w*v,by-w*u)}"/></g>`
}

function labels(atoms,index,width,height) {
  let out=''
  const taken=[]
  for(const p of atoms.slice(0,48)) {
    if(taken.length>=12) break
    if(!p.included) continue
    const w=7+p.name.length*3.8
    for(const [sx,sy] of [[1,-1],[-1,1],[-1,-1],[1,1],[0,1],[0,-1],[1,0],[-1,0]]) {
      const x=p.x+sx*(w+12),y=p.y+sy*23
      if(x<w||x>width-w||y<12||y>height-12) continue
      if(taken.some(q=>Math.abs(q.x-x)<q.w+w+2&&Math.abs(q.y-y)<22)) continue
      if(atoms.some(q=>{
        if(Math.abs(q.x-x)<w+8&&Math.abs(q.y-y)<18) return true
        if(!q.active||q.kind!=='arrow') return false
        const t=limit(((x-q.x)*q.dx+(y-q.y)*q.dy)/q.length**2,0,1)
        return Math.abs(q.x+t*q.dx-x)<w+3&&Math.abs(q.y+t*q.dy-y)<14
      })) continue
      taken.push({x,y,w})
      out+=`<g class="fv-tag${index===p.id?' fv-selected':''}">
        <path d="M${point(p.x,p.y)}L${point(x,y)}"/>
        <rect x="${fmt(x-w)}" y="${fmt(y-10)}" rx="5" width="${2*w}" height="20"/>
        <text x="${fmt(x)}" y="${fmt(y+4)}">${esc(p.name)}</text></g>`
      break
    }
  }
  return out
}
function axes(basis) {
  // The sign of an axis parallel to the sight line is stated in the view key.
  return [X,Y,Z].map((axis,i)=>{
    const [x,y]=project(basis,axis)
    return Math.hypot(x,y)<1e-6?'':`<g class="fv-axis-${i}"><path d="M38 38L${point(38+22*x,38-22*y)}"/>
      <text x="${fmt(38+31*x)}" y="${fmt(42-31*y)}">${'XYZ'[i]}</text></g>`
  }).join('')
}
export function forcePicture(scene,view,width,height) {
  const {atoms,corners}=scene
  const other=atoms.filter(a=>a.id!==view.selected).sort((a,b)=>a.z-b.z)
  const chosen=atoms[view.selected-1],ordered=other.concat(chosen)
  // Keep a selected site and its force readable even in exact projections.
  return `<svg aria-hidden="true" viewBox="0 0 ${width} ${height}">
    ${wire(corners)}
    ${labels([chosen,...other.reverse()],view.selected,width,height)}
    ${ordered.map(a=>glyph(a,a===chosen,atoms.length>80?3:atoms.length>32?4:6)).join('')}
    ${ordered.map(a=>arrow(a,a===chosen)).join('')}</svg>
    <svg class="fv-axes" aria-hidden="true" viewBox="0 0 76 76">${axes(view.basis)}</svg>`
}

export function mountForces(el,v,view,select,legend) {
  let drag,frame,scene
  const paint=()=>{
    frame=null
    if(!el.isConnected) return
    const width=Math.max(el.clientWidth,200),height=Math.max(el.clientHeight,200)
    scene=projectForces(v,view,width,height)
    el.innerHTML=forcePicture(scene,view,width,height)
    legend(scene)
  }
  const refresh=()=>{if(!frame) frame=requestAnimationFrame(paint)}
  const resize=new ResizeObserver(refresh)
  resize.observe(el)
  function move(x,y) {
    view.basis=turn(view.basis,x,y)
    view.plane='free'
    refresh()
  }
  function plane(id) {
    view.basis=orientation(id)
    view.plane=id
    refresh()
  }
  el.onkeydown=e=>{
    const steps={ArrowUp:[0,-10],ArrowDown:[0,10],ArrowLeft:[-10,0],ArrowRight:[10,0]}
    if(Object.hasOwn(steps,e.key)) move(...steps[e.key])
    else if(e.key==='0'||e.key==='Home') plane('iso')
    else return
    e.preventDefault()
  }
  el.onpointerdown=e=>{
    if(!e.isPrimary||e.button) return
    el.setPointerCapture(e.pointerId)
    drag={x:e.clientX,y:e.clientY,id:e.pointerId}
  }
  el.onpointermove=e=>{
    if(!drag||e.pointerId!==drag.id) return
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y
    if(!drag.moved&&Math.hypot(dx,dy)<4) return
    move(dx*.6,-dy*.6)
    drag={x:e.clientX,y:e.clientY,id:e.pointerId,moved:true}
  }
  el.onpointerup=e=>{
    if(!drag||e.pointerId!==drag.id) return
    const click=!drag.moved
    drag=null
    if(!click||!scene) return
    const {left,top}=el.getBoundingClientRect()
    const id=pickImage(scene.atoms.filter(a=>a.included),view.selected,e.clientX-left,e.clientY-top)
    if(id) select(id)
  }
  el.onlostpointercapture=el.onpointercancel=()=>{drag=null}
  paint()
  return {plane,refresh,destroy(){resize.disconnect();if(frame) cancelAnimationFrame(frame)}}
}
