// Orthographic CPU rasterizer. Pixel depth resolves sphere/cylinder intersections
// even on desktop browsers where WebGL is disabled. All lengths are in Å.
import { btn, icon, tool, esc } from './ui.js'

const palette = {
  H:'#edf2f7', C:'#536072', O:'#f2393b', N:'#3177ee', F:'#58cb95', B:'#ffa791',
  S:'#f8c432', Cl:'#40ba58', Br:'#ae5337', I:'#ac64e4', P:'#f49233', Fe:'#bc663d',
  Si:'#c59d75', Au:'#e5a92b', Cu:'#bd703c', Li:'#ae82fd', Na:'#8170e6', Mg:'#51bf72',
  Zn:'#799cb2', Ca:'#71bb50', Co:'#6b80c7', Al:'#aac2de', Pt:'#a1b1c8', Ag:'#becbd7'
}
const color = el => Object.hasOwn(palette,el) ? palette[el] : '#71babc'
const radius = el => ({H:.31,C:.76,N:.71,O:.66,F:.57,P:1.07,S:1.05,Cl:1.02,Si:1.11,Br:1.2,I:1.39})[el] || .93
const distance = (a,b) => Math.hypot(a.x-b.x,a.y-b.y,a.z-b.z)
const pairLength = (atoms, [i,j]) => distance(atoms[i], atoms[j])
const clamp = (n,min,max) => Math.min(max, Math.max(min,n))

// Lightweight live preview of a single XYZ frame; never feeds the calculation.
export function draftXYZ(text,inferBonds=true) {
  if(!/^\s*[0-9]{1,5}\s*$/.test(text.trimStart().split('\n',1)[0])) return
  const lines = text.trim().split(/\r?\n/)
  const n = Number(lines[0])
  if (!Number.isInteger(n) || n<1 || n>10000 || lines.length!==n+2) return
  const atoms=[], bonds=[], counts=new Map()
  for(const row of lines.slice(2)) {
    const [element, ...xyz] = row.trim().split(/\s+/)
    if(!/^[A-Z][a-z]?$/.test(element) || xyz.length!==3 ||
        !xyz.every(s=>/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(s) && Math.abs(+s)<1e6)) return
    const [x,y,z] = xyz.map(Number)
    const atom = {x,y,z,element}
    counts.set(element,(counts.get(element)||0)+1)
    if(inferBonds&&n<=500) atoms.forEach((b,i)=>{
      const d = distance(atom,b)
      if(d>.35 && d<1.19*(radius(element)+radius(b.element))) bonds.push([i+1, atoms.length+1,1])
    })
    atoms.push(atom)
  }
  const formula = [...counts].sort(([a],[b])=>a.localeCompare(b)).map(([k,v])=>k+(v===1?'':v)).join('')
  return {atoms,bonds,formula}
}

export function sceneHTML() {
  return `<section class="scene" aria-label="交互式结构预览">
    <canvas tabindex="0" aria-label="分子模型，方向键旋转，加减键缩放，0 复位"></canvas>
    <div class="scene-title"></div>
    <div class="scene-view group">
      <label>${icon('cube')}<select aria-label="显示模型"><option value="ball">球棍模型</option><option value="space">空间填充</option><option value="stick">细棒模型</option></select>${icon('down',14)}</label>
      ${tool('expand','展开画布','expand')}
    </div>
    <div class="scene-zoom group">
      ${tool('zoomIn','放大','plus')}${tool('zoomOut','缩小','minus')}${tool('reset','重置视角','reset')}
    </div>
    <div class="scene-tools group">
      ${btn('rotate','旋转','orbit','','aria-pressed="true"')}
      ${btn('measure','测距','ruler','','aria-pressed="false"')}
      ${btn('labels','标签','label','','aria-pressed="false"')}
      ${tool('saveImage','保存当前视图 PNG','download')}
    </div>
    <div class="scene-help" role="status"></div>
    <div class="scene-empty"></div>
    <div class="scene-key"></div>
  </section>`
}
function vectors(rx,ry,rz) {
  const a=Math.cos(rx), b=Math.sin(rx), c=Math.cos(ry), d=Math.sin(ry), e=Math.cos(rz), f=Math.sin(rz)
  return [[e*c,-f*c,-d],[e*d*b-f*a,-f*d*b-e*a,c*b],[e*d*a+f*b,-f*d*a+e*b,c*a]]
}
const channels = el => color(el).slice(1).match(/../g).map(hex=>parseInt(hex,16))

// Studio light, cool skylight, broad softbox reflection and local contact shading.
function shade(data, k, rgb, nx,ny,nz,occlusion,gloss) {
  const light = -.44*nx-.68*ny+.585*nz
  const sky = .5-.5*ny
  const rim = (1-nz)**3
  const bounce = Math.max(0,.62*nx+.78*ny-.44*nz)
  const base = (.37+.29*sky+.49*Math.max(0,light*.76+.24)+.22*bounce+.10*rim)*occlusion
  const h1 = Math.max(0,-.324*nx-.465*ny+.824*nz)
  const h2 = Math.max(0,.63*nx-.66*ny+.407*nz)
  const reflection = (Math.pow(h1,58)*97+Math.pow(h1,14)*32+Math.pow(h2,25)*48)*gloss
  const spec = (reflection+rim*38+sky*6+10*bounce)*occlusion
  const diffuse=rgb[0]===237 ? .15+base*.71 : base
  data[k]=rgb[0]*diffuse+spec
  data[k+1]=rgb[1]*diffuse+spec+3
  data[k+2]=rgb[2]*diffuse+spec+9
  data[k+3]=255
}

function sphere(frame,p) {
  const {image:{data,width:w,height:h},depth} = frame
  const {x,y,z,r,ink,near} = p
  const inv = 1/r, last = Math.min(h-1,Math.floor(y+r))
  for(let j=Math.max(0,Math.ceil(y-r));j<=last;j++) {
    const ny=(j-y)*inv, rest=1-ny*ny, span=r*Math.sqrt(Math.max(0,rest))
    const end = Math.min(w-1, Math.floor(x+span))
    for(let i=Math.max(0,Math.ceil(x-span));i<=end;i++){
      const nx=(i-x)*inv,nz=Math.sqrt(Math.max(0,rest-nx*nx)),k=j*w+i,front=z+r*nz
      if(front<depth[k]) continue
      depth[k]=front
      let ao=1
      for(let t=0;t<near.length;t++){
        const a=near[t], dot=nx*a[0]+ny*a[1]+nz*a[2]
        if(dot>.3) ao*=1-a[3]*(dot-.3)*(dot-.3)
      }
      shade(data,k*4,ink,nx,ny,nz,ao,1)
    }
  }
}
const metal = [173,186,197]
function cylinder(frame,a,b,r) {
  const {image:{data,width:w,height:h},depth} = frame
  const x=b.x-a.x,y=b.y-a.y,z=b.z-a.z,len=Math.hypot(x,y)
  if(len<.1) return
  const ux=x/len,uy=y/len,slope=z/len,stretch=Math.hypot(1,slope)
  const endX=Math.min(w-1,Math.ceil(Math.max(a.x,b.x)+r))
  const endY=Math.min(h-1,Math.ceil(Math.max(a.y,b.y)+r))
  for(let j=Math.max(0,Math.floor(Math.min(a.y,b.y)-r));j<=endY;j++) {
    for(let i=Math.max(0,Math.floor(Math.min(a.x,b.x)-r));i<=endX;i++) {
      const cross=(-(i-a.x)*uy+(j-a.y)*ux)/r
      if(Math.abs(cross)>1) continue
      const along=(i-a.x)*ux+(j-a.y)*uy, face=Math.sqrt(1-cross*cross)
      const nz=face/stretch, proj=along+nz*r*slope
      if(proj<0||proj>len) continue
      const k=j*w+i,front=a.z+along*slope+r*face*stretch
      if(front<depth[k]) continue
      depth[k]=front
      const contact = clamp(Math.min(proj*stretch/a.r,(len-proj)*stretch/b.r)-.9,0,.52)
      shade(data,k*4,metal,-cross*uy-nz*slope*ux,cross*ux-nz*slope*uy,nz,.58+.8*contact,.56)
    }
  }
}

function axes(ctx,v,x,y,size) {
  ctx.save()
  ctx.translate(x,y)
  ctx.lineWidth=2
  ctx.font='600 11px system-ui'
  ctx.textAlign='center'
  ctx.textBaseline='middle'
  v.forEach(([a,b],i)=>{
    ctx.fillStyle=ctx.strokeStyle=['#d96159','#159979','#477cc6'][i]
    ctx.beginPath()
    ctx.moveTo(0,0)
    ctx.lineTo(a*size,b*size)
    ctx.stroke()
    ctx.beginPath()
    ctx.arc(a*size,b*size,2.8,0,2*Math.PI)
    ctx.fill()
    ctx.fillText('XYZ'[i],a*(size+11),b*(size+11))
  })
  ctx.fillStyle='#526775'
  ctx.beginPath()
  ctx.arc(0,0,3.3,0,2*Math.PI)
  ctx.fill()
  ctx.restore()
}

function tag(ctx,text,x,y,bg,fg,pad=9) {
  ctx.save()
  ctx.textAlign='center'
  ctx.textBaseline='middle'
  const width=ctx.measureText(text).width+pad*2
  const height=pad+18
  ctx.fillStyle=bg
  ctx.shadowColor='#203c5526'
  ctx.shadowBlur=7
  ctx.shadowOffsetY=1
  ctx.beginPath()
  ctx.roundRect(x-width/2,y-height/2,width,height,Math.min(8,pad))
  ctx.fill()
  ctx.shadowColor='transparent'
  ctx.fillStyle=fg
  ctx.fillText(text,x,y+.5)
  ctx.restore()
}

// A projected pair of anchors can nearly coincide on a small screen.
// Move only colliding labels and keep each leader tied to the actual atom.
function atomTags(ctx,data,points,w,h,marked=null) {
  const boxes=[]
  const indices=marked?[...new Set([...marked,...points.keys()])]:data.anchors
  indices.forEach((n,i)=>{
    const p=points[n],label=(marked?'':'ABCD'[i]+'·')+data.atoms[n].element+(n+1)
    const ink=marked?(marked.includes(n)?'#00685e':'#183b49de'):i<2?'#006e68ed':'#9b4909ed'
    const half=ctx.measureText(label).width/2+6
    if(p.x<0||p.y<0||p.x>w||p.y>h) return
    const offsets=[[0,0],[0,-28],[0,28],[-48,0],[48,0],[-36,-28],[36,-28],[-36,28],[36,28]]
    if(marked) offsets.push([0,-56],[0,56],[-48,-56],[48,-56],[-48,56],[48,56])
    for(const [dx,dy] of offsets) {
      const x=clamp(p.x+dx,half,w-half),y=clamp(p.y+dy,13,h-13)
      if(marked&&((x+half>w-54&&Math.abs(y-h/2)<78)||(x-half<66&&y<44))) continue
      if(boxes.some(b=>Math.abs(b.x-x)<b.half+half&&Math.abs(b.y-y)<25)) continue
      if(dx||dy) {
        ctx.strokeStyle=ink
        ctx.lineWidth=1.5
        ctx.beginPath()
        ctx.moveTo(p.x,p.y)
        ctx.lineTo(x,y)
        ctx.stroke()
      }
      boxes.push({x,y,half,label,ink,n})
      break
    }
  })
  for(const b of boxes) tag(ctx,b.label,b.x,b.y,b.ink,'#fff',5)
  return boxes
}

export class Scene {
  constructor(root,onAtomPick=null) {
    this.onAtomPick=onAtomPick
    this.marked=[]
    this.root=root
    const get = sel=>root.querySelector(sel)
    this.canvas=get('canvas')
    this.ctx=this.canvas.getContext('2d')
    this.mode='ball'
    this.reset()
    this.observer=new ResizeObserver(()=>this.request())
    this.observer.observe(root)
    get('select').onchange=e=>{this.mode=e.target.value;this.request()}
    root.onclick=e=>{
      const act=e.target.closest('button')?.dataset.act
      if(act==='expand') {
        const expanded=root.classList.toggle('expanded')
        const button=get('[data-act=expand]')
        button.innerHTML=icon(expanded?'shrink':'expand')
        button.title=expanded?'收起画布':'展开画布'
        button.setAttribute('aria-label',button.title)
      }
      if(act==='rotate' || act==='measure') {
        this.measuring=act==='measure'
        if(this.measuring) this.pair=[]
        else if(this.data?.anchors) this.pair=this.defaultPair.slice()
        this.hint()
      }
      if(act==='labels') this.labels=!this.labels
      if(act==='reset') this.reset()
      if(act==='zoomIn') this.zoomBy(1.2)
      if(act==='zoomOut') this.zoomBy(1/1.2)
      if(act==='saveImage') this.save()
      if(act) this.request()
    }
    this.canvas.onwheel=e=>{
      if(e.ctrlKey||!this.data?.atoms?.length) return
      e.preventDefault()
      this.zoomBy(Math.exp(clamp(-e.deltaY*.002,-.3,.3)))
    }
    this.canvas.onkeydown=e=>{
      const keys = {ArrowUp:[0,-20], ArrowDown:[0,20], ArrowLeft:[-20,0], ArrowRight:[20,0]}
      if(Object.hasOwn(keys,e.key)) this.rotate(...keys[e.key])
      else if(e.key==='0') this.reset()
      else if(['-','+','='].includes(e.key)) this.zoomBy(e.key==='-'? .84:1.2)
      else return
      e.preventDefault()
      this.request()
    }
    let last=null
    this.canvas.onpointerdown=e=>{
      if(!e.isPrimary) return
      this.canvas.setPointerCapture(e.pointerId)
      last={x:e.clientX,y:e.clientY,moved:0}
    }
    this.canvas.onpointermove=e=>{
      if(!last||!e.isPrimary) return
      const x=e.clientX-last.x,y=e.clientY-last.y
      last={x:e.clientX,y:e.clientY,moved:last.moved+Math.hypot(x,y)}
      if(e.shiftKey||e.buttons===2){this.tx+=x;this.ty+=y}
      else this.rotate(x,y)
      this.request(true)
    }
    this.canvas.oncontextmenu=e=>e.preventDefault()
    this.canvas.onpointerup=e=>{
      if(!e.isPrimary) return
      if(last && last.moved<5 && (this.measuring||this.onAtomPick)) this.pick(e.offsetX,e.offsetY)
      last=null
      this.request()
    }
    this.canvas.onpointercancel=()=>{last=null;this.request()}
  }
  request(quick=false) {
    this.quick=quick
    if(!this.raf) this.raf=requestAnimationFrame(()=>{this.raf=0; this.draw(this.quick)})
  }
  destroy(){this.observer.disconnect();cancelAnimationFrame(this.raf);this.frame=null}
  rotate(x,y){this.ry+=x*.009;this.rx+=y*.009}
  zoomBy(scale){this.zoom=clamp(this.zoom*scale,.3,7);this.request()}
  reset() {
    this.rx=-.53
    this.ry=.33
    this.rz=.31
    this.zoom=1
    this.tx=this.ty=0
    this.labels=this.measuring=false
    this.pair=this.defaultPair?.slice()||[]
    this.hint()
  }
  set(data,title,detail,empty,initialPair=[]) {
    this.data=data
    this.tagBoxes=null
    this.defaultPair=initialPair
    this.root.querySelector('.scene-title').innerHTML=title
    this.root.classList.toggle('empty',!data?.atoms?.length)
    this.root.querySelector('.scene-empty').innerHTML=empty
    this.root.querySelector('.scene-key').innerHTML=detail
    const atoms=data?.atoms||[]
    this.cellCorners=data?.cell?.length===3?Array.from({length:8},(_,i)=>{
      const component=k=>data.cell.reduce((sum,row,j)=>sum+((i>>j)&1)*row[k],0)
      return {x:component(0),y:component(1),z:component(2)}
    }):[]
    const geometry=data?.anchors&&data.frameBounds?data.frameBounds:atoms.concat(this.cellCorners)
    this.frameBounds=data?.frameBounds
    this.colors=atoms.map(a=>channels(a.element))
    this.center=['x','y','z'].map(key=>{
      let min=Infinity,max=-Infinity
      for(const a of geometry) {min=Math.min(min,a[key]);max=Math.max(max,a[key])}
      return geometry.length?(min+max)/2:0
    })
    this.reset()
    this.request()
  }
  hint(){
    const n=this.pair.length
    const note=this.data?.periodic?' · 未折回晶胞':''
    const length=n===2?pairLength(this.data.atoms,this.pair).toFixed(3)+' Å':''
    this.root.querySelector('.scene-help').textContent=this.measuring?
      (n===2?'已测量直线距离 '+length+note:n===1?'再点击一个原子':'依次点击两个原子测量间距'):'拖动旋转 · 滚轮缩放 · Shift 拖动平移'
    if(this.onAtomPick) this.root.querySelector('.scene-help').textContent='点击选取或取消 · 拖动旋转'
    this.canvas.classList.toggle('measure',this.measuring||Boolean(this.onAtomPick))
  }
  highlight(indices) {
    this.marked=indices
    this.request()
  }
  pick(x,y) {
    const label=this.tagBoxes?.find(b=>Math.abs(x-b.x)<b.half&&Math.abs(y-b.y)<12)
    if(label) return this.pickIndex(label.n)
    let index=-1, nearest=-Infinity
    this.points?.forEach((p,i)=>{
      const d=Math.hypot(p.x-x,p.y-y)
      if(d<=Math.max(9,p.r)&&p.z>nearest) {index=i;nearest=p.z}
    })
    this.pickIndex(index)
  }
  pickIndex(index) {
    if(!Number.isInteger(index)||index<0||!this.data?.atoms?.[index]) return
    if(this.onAtomPick) return this.onAtomPick(index+1)
    if(this.pair.length===2) this.pair=[]
    if(!this.pair.includes(index)) this.pair.push(index)
    this.hint()
  }
  save(){
    this.draw(false)
    const out=document.createElement('canvas')
    out.width=this.canvas.width
    out.height=this.canvas.height
    const ctx=out.getContext('2d')
    ctx.fillStyle='#f3f7f9'
    ctx.fillRect(0,0,out.width,out.height)
    ctx.drawImage(this.canvas,0,0)
    out.toBlob(blob=>{
      if(!blob) return
      const a=document.createElement('a')
      a.href=URL.createObjectURL(blob)
      a.download='MolWeave-view.png'
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    })
  }
  draw(quick) {
    const {canvas,ctx,data}=this
    const w=canvas.clientWidth,h=canvas.clientHeight
    if(!w||!h||!data?.atoms?.length) return
    const {atoms,bonds=[]}=data
    const ratio=Math.min(Math.sqrt(5000000/w/h),quick?1:Math.max(devicePixelRatio,2))
    const px=Math.ceil(w*ratio),py=Math.ceil(h*ratio)
    if(canvas.width!==px || canvas.height!==py) {canvas.width=px;canvas.height=py}
    const v=vectors(this.rx,this.ry,this.rz)
    const [cx,cy,cz]=this.center
    const stick=this.mode==='stick',space=this.mode==='space'
    const radii=atoms.map(a=>space?(a.element==='H'?1.2:1.6):stick?.145:a.element==='H'?.325:.43+radius(a.element)*.11)
    let bound=0
    const points=atoms.map(({x,y,z},i)=>{
      const a=x-cx,b=y-cy,c=z-cz
      const coord=k=>a*v[0][k]+b*v[1][k]+c*v[2][k]
      bound=Math.max(bound, Math.hypot(a,b,c)+radii[i])
      return {x:coord(0),y:coord(1),z:coord(2),r:radii[i],ink:this.colors[i],near:[]}
    })
    // Use one bounding sphere for all mode poses so apparent amplitudes retain a common scale.
    if(this.frameBounds) for(const [i,p] of this.frameBounds.entries())
      bound=Math.max(bound,Math.hypot(p.x-cx,p.y-cy,p.z-cz)+radii[i%radii.length])
    for(const p of this.cellCorners) bound=Math.max(bound,Math.hypot(p.x-cx,p.y-cy,p.z-cz))
    const scale=this.zoom*Math.min(w*(w<550?.374:.406),h*(this.frameBounds ? .367 : .426))/Math.max(bound,1)
    const X=w/2+this.tx-(w<550?12:0),Y=h/2+this.ty-(h>420?5:0)
    const project=p=>({ ...p,x:X+p.x*scale,y:Y+p.y*scale,z:p.z*scale,r:p.r*scale })
    this.points=points.map(project)
    for(const p of points){
      p.x=(X+p.x*scale)*ratio;p.y=(Y+p.y*scale)*ratio;p.z*=scale*ratio;p.r*=scale*ratio
    }
    if(!this.frame||this.frame.image.width!==px||this.frame.image.height!==py) {
      this.frame={image:ctx.createImageData(px,py),depth:new Float32Array(px*py)}
    }
    const frame=this.frame
    frame.image.data.fill(0)
    frame.depth.fill(-Infinity)
    if(!space) for(const [i,j] of bonds) {
      const a=points[i-1],b=points[j-1]
      if(!a||!b) continue
      cylinder(frame,a,b,(stick?.09:.12)*scale*ratio)
      const d=distance(a,b)||1
      for(const [p,q] of [[a,b],[b,a]]) if(p.near.length<6) {
        p.near.push([(q.x-p.x)/d,(q.y-p.y)/d,(q.z-p.z)/d,1.24])
      }
    }
    for(const p of points) sphere(frame,p)
    ctx.putImageData(frame.image,0,0)
    ctx.setTransform(ratio,0,0,ratio,0,0)
    const small=w<550||h<420
    if(this.cellCorners.length) {
      const corners=this.cellCorners.map(({x,y,z})=>{
        const coord=k=>(x-cx)*v[0][k]+(y-cy)*v[1][k]+(z-cz)*v[2][k]
        return {x:X+coord(0)*scale,y:Y+coord(1)*scale}
      })
      ctx.save()
      ctx.globalCompositeOperation='destination-over'
      ctx.strokeStyle='#43827999'
      ctx.setLineDash([5,4])
      corners.forEach((p,i)=>[1,2,4].forEach(bit=>{
        if(i&bit) return
        const q=corners[i|bit]
        ctx.beginPath();ctx.moveTo(p.x,p.y);ctx.lineTo(q.x,q.y);ctx.stroke()
      }))
      ctx.restore()
    }
    if(!this.measuring) this.drawGuide?.(ctx,this.points)
    const selected=this.pair.map(i=>this.points[i])
    if(this.measuring) for(const p of selected) {
      ctx.beginPath()
      ctx.arc(p.x,p.y,p.r+4,0,2*Math.PI)
      ctx.strokeStyle='#008b78';ctx.lineWidth=2;ctx.stroke()
    }
    if(selected.length===2) {
      const [a,b]=selected
      const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1
      const t=clamp(.5+(a.r-b.r)/(2*d),.18,.82)
      if(d>a.r+b.r) {
        ctx.save()
        ctx.lineWidth=small?1.65:2.5
        ctx.strokeStyle='#118f84'
        ctx.setLineDash([5,6]); ctx.lineCap='round'
        ctx.beginPath()
        ctx.moveTo(a.x+dx*a.r/d,a.y+dy*a.r/d)
        ctx.lineTo(b.x-dx*b.r/d,b.y-dy*b.r/d)
        ctx.stroke()
        ctx.restore()
      }
      const label=pairLength(atoms,this.pair).toFixed(3)+' Å'
      const offset=small?19:25, sign=dx<0?-1:1
      ctx.font=`600 ${small?12:14}px system-ui`
      tag(ctx,label,a.x+dx*t+sign*dy*offset/d,a.y+dy*t-sign*dx*offset/d,'#ffffffed','#006e68',small?6:9)
    }
    if(data.anchors&&!this.measuring&&!this.labels) {
      ctx.font='600 12px system-ui'
      if(data.torsion) atomTags(ctx,data,this.points,w,h)
      else data.anchors.forEach((index,i)=>{
        const p=this.points[index]
        tag(ctx,atoms[index].element+(index+1),p.x,p.y,i?'#6055a5ed':'#006e68ed','#fff',5)
      })
    }
    // A linked table can mark atoms without turning on all labels or enabling picking.
    if(this.labels || this.measuring || this.onAtomPick || this.marked.length) {
      ctx.font='600 12px system-ui'
      for(const [index,p] of this.points.entries()){
        const marked=this.marked.includes(index)
        if(!marked&&!this.pair.includes(index)&&(!this.labels||index>=300)) continue
        if(marked) {
          ctx.beginPath()
          ctx.arc(p.x,p.y,p.r+4,0,2*Math.PI)
          ctx.strokeStyle='#009985'
          ctx.lineWidth=3
          ctx.stroke()
        }
        if(!data.separateLabels) tag(ctx,atoms[index].element+(index+1),p.x,p.y,marked?'#00685e':'#183b49de','#fff',5)
      }
      if(data.separateLabels) this.tagBoxes=atomTags(ctx,data,this.points,w,h,this.marked)
      if(this.labels && atoms.length>300) this.root.querySelector('.scene-help').textContent='仅标注前 300 个原子'
    } else if(!this.measuring) this.hint()
    if(!small) axes(ctx,v,60,h-65,33)
    for(const [act,active] of Object.entries({rotate:!this.measuring,measure:this.measuring,labels:this.labels})) {
      this.root.querySelector(`[data-act=${act}]`).setAttribute('aria-pressed',String(active))
    }
  }
}

export function legend(atoms=[]) {
  const elements=[...new Set(atoms.map(a=>a.element))]
  return elements.slice(0,5).map(el=>`<span><i style="background:${color(el)}"></i>${esc(el)}</span>`).join('')+(elements.length>5?'…':'')
}
