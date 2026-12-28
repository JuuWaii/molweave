// Orthographic projection of verified grid-edge intersections. Point number
// is always the row in the CSV (1-based), independent of draw order.
import {orientation,turn} from './force-map.js'
export const unit='Eh/e'
export const fixed=x=>Number(x).toFixed(5)
export const potential=x=>(x>0?'+':'')+(x===0?'0':Math.abs(x)<1e-4?x.toExponential(4):String(Number(x.toPrecision(6))))
const clamp=(x,lo,hi)=>Math.max(lo,Math.min(x,hi))
const diff=(a,b)=>[a[0]-b[0],a[1]-b[1],a[2]-b[2]]
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
const cross=([a,b,c],[x,y,z])=>[b*z-c*y,c*x-a*z,a*y-b*x]
const normalize=v=>v.map(x=>x/Math.hypot(...v))
export const axisLabels=['X','Y','Z']
export const negative=[190,29,59],positive=[29,87,199]

// Symmetric and fixed. No shading of the data colors, even in dark mode.
export function color(v,limit=.05) {
  const end=v<0?negative:positive
  return 'rgb('+end.map(c=>Math.round(255+(c-255)*Math.min(Math.abs(v)/limit,1))).join(',')+')'
}

export function palette(s,wide) {
  const limit=wide&&s.data.charge===1 ? .6 : .05
  s.limit=limit
  s.below=0
  s.above=0
  s.colors=s.data.points.map(p=>{
    if(p[3]<-limit) s.below++
    if(p[3]>limit) s.above++
    return color(p[3],limit)
  })
}
export function createView(data) {
  const low=[Infinity,Infinity,Infinity],high=low.map(n=>-n)
  for(const p of data.points) for(let i=0;i<3;i++) {
    low[i]=Math.min(low[i],p[i])
    high[i]=Math.max(high[i],p[i])
  }
  const origin=low.map((x,i)=>(x+high[i])/2)
  const s={data,origin,points:data.points.map(p=>diff(p,origin)),
    sites:data.atoms.map(a=>diff(a.xyz_angstrom,origin)),step:Math.max(...data.grid.step_angstrom),
    basis:orientation('iso'),plane:'iso',selected:data.minimum_index,labels:true,fine:false}
  palette(s,false)
  return s
}
export function closestAtom(s) {
  let atom,distance=Infinity
  for(const a of s.data.atoms) {
    const d=Math.hypot(...diff(a.xyz_angstrom,s.data.points[s.selected]))
    if(d<distance) {atom=a;distance=d}
  }
  return {atom,distance}
}
export function locate(s,index) {
  if(!Number.isInteger(index)||index<0||index>=s.points.length) return
  s.selected=index
  // Aim from the closest nucleus through the selected crossing, preserving
  // the previous up direction where possible. Projection can still overlap.
  const n=diff(s.data.points[index],closestAtom(s).atom.xyz_angstrom)
  if(Math.hypot(...n)<1e-12) return
  const w=normalize(n),up=Math.abs(dot(w,s.basis[1]))<.98?s.basis[1]:s.basis[0]
  const u=normalize(cross(up,w))
  s.basis=[u,cross(w,u),w]
  s.plane=''
}
export function rotate(s,dx,dy) {
  s.basis=turn(s.basis,dx,dy)
  s.plane=''
}
export function orient(s,plane) {
  if(!['iso','XY','XZ','YZ'].includes(plane)) return
  s.basis=orientation(plane)
  s.plane=plane
}

export function project(s,width,height) {
  const [u,v,w]=s.basis
  let left=Infinity,right=-Infinity,bottom=Infinity,top=-Infinity
  const nodes=s.points.map((p,id)=>{
    const x=dot(u,p),y=dot(v,p)
    left=Math.min(left,x);right=Math.max(right,x)
    bottom=Math.min(bottom,y);top=Math.max(top,y)
    return {id,x,y,z:dot(w,p)}
  })
  const pad=width<360?14:21
  const scale=Math.min((width-pad*2)/(right-left+s.step*2),(height-pad*2)/(top-bottom+s.step*2))
  const radius=clamp(scale*s.step*(s.fine ? .25 : .78),s.fine ? .85 : 1.4,Math.min(width,height)/18)
  const X=x=>width/2+(x-(left+right)/2)*scale
  const Y=y=>height/2-(y-(bottom+top)/2)*scale
  const atoms=s.sites.map((p,id)=>({id,x:X(dot(u,p)),y:Y(dot(v,p))}))
  for(const n of nodes) {n.x=X(n.x);n.y=Y(n.y)}
  const selected=nodes[s.selected]
  nodes.sort((a,b)=>a.z-b.z||a.id-b.id)
  return {width,height,radius,scale,nodes,selected,atoms}
}

// Test against the same footprint and depth order that was actually drawn.
export function pick(frame,x,y) {
  for(let i=frame.nodes.length-1;i>=0;i--) {
    const p=frame.nodes[i]
    if((x-p.x)**2+(y-p.y)**2<=frame.radius**2) return p.id
  }
  return -1
}
const face='system-ui,"PingFang SC","Microsoft YaHei",sans-serif'
function disk(ctx,x,y,r,fill,stroke,line=1) {
  ctx.beginPath()
  ctx.arc(x,y,r,0,2*Math.PI)
  if(fill){ctx.fillStyle=fill;ctx.fill()}
  if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=line;ctx.stroke()}
}
function line(ctx,x,y,a,b,stroke,width=1) {
  ctx.beginPath()
  ctx.moveTo(x,y)
  ctx.lineTo(a,b)
  ctx.strokeStyle=stroke
  ctx.lineWidth=width
  ctx.stroke()
}
function axes(ctx,s,x,y,fg,bg) {
  ctx.font='600 11px '+face
  ctx.lineJoin='round'
  ctx.textAlign='center'
  ctx.textBaseline='middle'
  for(let i=0;i<3;i++) {
    const dx=s.basis[0][i],dy=-s.basis[1][i]
    if(Math.hypot(dx,dy)<.15) continue
    const a=x+dx*32,b=y+dy*32
    line(ctx,x,y,a,b,bg,4)
    line(ctx,x,y,a,b,fg,1.4)
    ctx.lineWidth=4
    ctx.strokeStyle=bg
    ctx.strokeText(axisLabels[i],a,b)
    ctx.fillStyle=fg
    ctx.fillText(axisLabels[i],a,b)
  }
  disk(ctx,x,y,2,fg)
}
function labels(ctx,frame,s) {
  ctx.font='600 12px '+face
  ctx.textAlign='center'
  ctx.textBaseline='middle'
  const taken=[{x:frame.selected.x,y:frame.selected.y,w:17}]
  let skipped=0
  for(const {id,x,y} of frame.atoms) {
    const atom=s.data.atoms[id],label=atom.element+atom.index,w=ctx.measureText(label).width/2+5
    if(taken.some(p=>Math.abs(x-p.x)<w+p.w+1&&Math.abs(y-p.y)<21)) {skipped++;continue}
    taken.push({x,y,w})
    ctx.fillStyle='#132334ec'
    ctx.fillRect(x-w,y-9,w*2,18)
    ctx.strokeStyle='#ffffffbc';ctx.lineWidth=1
    ctx.strokeRect(x-w,y-9,w*2,18)
    ctx.fillStyle='#fff'
    ctx.fillText(label,x,y+.5)
  }
  return skipped
}
function paint(ctx,s,width,height,dark=false) {
  const frame=project(s,width,height),{selected,radius,scale}=frame
  const bg=dark?'#0e1a28':'#f2f6f8',fg=dark?'#d9e6f6':'#2d4359'
  ctx.save()
  ctx.fillStyle=bg
  ctx.fillRect(0,0,width,height)
  for(const p of frame.nodes) disk(ctx,p.x,p.y,radius,s.colors[p.id],
    radius>2?'rgba(9,24,56,.20)':null,Math.min(1,radius*.1))
  const r=clamp(radius+3,8,15)
  disk(ctx,selected.x,selected.y,r,null,'white',4)
  disk(ctx,selected.x,selected.y,r,null,'#102334',2)
  disk(ctx,selected.x,selected.y,3,'#142430','white',1.5)
  frame.skipped=s.labels?labels(ctx,frame,s):0
  const left=selected.x>width/2
  axes(ctx,s,left?44:width-44,height-44,fg,bg)
  const bar=scale>width*.25 ? .5 : 1
  const x=left?width-18-scale*bar:18,y=height-20
  line(ctx,x,y,x+scale*bar,y,bg,5)
  line(ctx,x,y,x+scale*bar,y,fg,2)
  for(const a of [x,x+scale*bar]) line(ctx,a,y-4,a,y+4,fg,1.5)
  ctx.strokeStyle=bg;ctx.lineWidth=4
  ctx.strokeText(bar+' Å',x+scale*bar/2,y-12)
  ctx.fillStyle=fg
  ctx.fillText(bar+' Å',x+scale*bar/2,y-12)
  ctx.restore()
  frame.hidden=pick(frame,selected.x,selected.y)!==selected.id
  return frame
}

export function paintSurface(canvas,s) {
  const w=canvas.clientWidth,h=canvas.clientHeight
  if(w<100||h<100) return
  const d=clamp(window.devicePixelRatio||1,1,3)
  canvas.width=Math.round(w*d)
  canvas.height=Math.round(h*d)
  const ctx=canvas.getContext('2d')
  ctx.scale(canvas.width/w,canvas.height/h)
  return paint(ctx,s,w,h,matchMedia('(prefers-color-scheme: dark)').matches)
}

export function saveImage(s,version) {
  const v=s.data,p=v.points[s.selected]
  const canvas=document.createElement('canvas')
  canvas.width=2048;canvas.height=1680
  const ctx=canvas.getContext('2d')
  ctx.scale(2,2)
  ctx.fillStyle='#ffffff';ctx.fillRect(0,0,1024,840)
  const text=(t,x,y,size=16,bold=false)=>{
    ctx.fillStyle='#172f40'
    ctx.font=(bold?'600 ':'')+size+'px '+face
    ctx.fillText(t,x,y,960)
  }
  text('分子表面静电势   ·   '+v.method+' / '+v.basis,32,43,25,true)
  text(`气相定构型   ·   电荷 ${v.charge}   ·   多重度 1   ·   ρ = 0.001 e/bohr³   ·   49³ 同盒格点   ·   采样 ${v.point_count} 点`,32,74)
  ctx.save()
  ctx.translate(32,94)
  const frame=paint(ctx,s,960,470)
  ctx.restore()
  const bar=ctx.createLinearGradient(32,0,992,0)
  for(const x of [-1,0,1]) bar.addColorStop((x+1)/2,color(x*s.limit,s.limit))
  ctx.fillStyle=bar;ctx.fillRect(32,580,960,15)
  text('−'+s.limit.toFixed(2)+'  负势',32,618)
  text('0  Eh/e',480,618)
  text('正势  +'+s.limit.toFixed(2),902,618)
  const val=x=>potential(x)+' Eh/e'
  text(`采样最小  #${v.minimum_index+1}   ${val(v.minimum_au)}      采样最大  #${v.maximum_index+1}   ${val(v.maximum_au)}`,32,653,17,true)
  text(`圈选  #${s.selected+1}   ${val(p[3])}     XYZ (Å)   ${p.slice(0,3).map(fixed).join(' , ')}${frame.hidden?'   ·   存在遮挡':''}`,32,685)
  const clipped=s.below+s.above?`低于色阶 ${s.below} 点，高于色阶 ${s.above} 点，仅颜色饱和。`:'所有采样值均在色阶内。'
  text(clipped+'点为格边线性插值，极值限于采样点。',32,714,15)
  text(`正交投影${s.labels?'，原子编号按输入顺序':''}${frame.skipped?'，省略 '+frame.skipped+' 个重叠标签':''}。静电势对应单位正试探电荷，不能据此判定原子电荷或反应性。`,32,743,15)
  text(`PySCF ${v.pyscf_version}   ·   运行 ${v.run_id}   ·   MolWeave ${version} 机理谱 / MolWeave contributors`,32,782,15,true)
  text('https://github.com/JuuWaii/molweave   ·   未经许可禁止商业使用，使用或修改请保留署名并注明改动。',32,810,14)
  return new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('未能生成静电势图，请重试。')),'image/png'))
}
