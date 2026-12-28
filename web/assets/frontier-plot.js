// One shared, Cartesian cursor for both signed orbitals. Only grid indices inside
// this module are zero-based. CUBE order is X outermost, Z fastest.
import { axes, densityRGB, label, line, signed } from './difference-plot.js'
import { sha } from './precision.js'

const n=49, count=n**3, last=n-1
const dim=a=>'xyz'.indexOf(a)
const bounded=i=>Math.max(0,Math.min(last,Math.round(i)))
const index=([x,y,z])=>(x*n+y)*n+z
const ink='#133948', muted='#4c6570', teal='#006b6b'
export const unit='bohr⁻³ᐟ²'
export const symbol=o=>o.label.replace('-','−')
export const fmt=x=>x.toFixed(4)
export const energy=(x,digits=4)=>x!==0&&Math.abs(x)<.001?x.toExponential(3):x.toFixed(digits)
export const planeName=axis=>axes[axis].join('').toUpperCase()
export const axisValue=(grid,k,i)=>grid.origin_angstrom[k]+grid.step_angstrom[k]*i
export const position=(s,p=s.point)=>p.map((i,k)=>axisValue(s.data.grid,k,i))
export const valueAt=(o,p)=>o.values[index(p)]
export const layer=s=>s.point[dim(s.axis)]
const layers=()=>Array.from({length:3},()=>new Float64Array(n))
export const nearestGrid=(s,xyz)=>xyz.map((x,k)=>bounded((x-s.data.grid.origin_angstrom[k])/s.data.grid.step_angstrom[k]))

function requireField(ok) {
  if(!ok) throw Error('轨道编号、能级或 CUBE 格点不完整，无法对照。请重新核验原始文件。')
}
function readField(o) {
  const encoded=o.values_b64
  requireField(typeof encoded==='string'&&encoded.length===4*Math.ceil(count*8/3))
  const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))
  requireField(bytes.length===count*8)
  const view=new DataView(bytes.buffer),values=new Float64Array(count)
  const peak=layers(),sum=layers()
  let lo=Infinity,hi=-Infinity,i=0
  for(let x=0;x<n;x++) for(let y=0;y<n;y++) for(let z=0;z<n;z++,i++) {
    const v=view.getFloat64(i*8,true)
    requireField(Number.isFinite(v)&&Math.abs(v)<1e6)
    values[i]=v
    lo=Math.min(lo,v)
    hi=Math.max(hi,v)
    peak[0][x]=Math.max(peak[0][x],Math.abs(v))
    peak[1][y]=Math.max(peak[1][y],Math.abs(v))
    peak[2][z]=Math.max(peak[2][z],Math.abs(v))
    sum[0][x]+=v*v
    sum[1][y]+=v*v
    sum[2][z]+=v*v
  }
  requireField(lo===o.min&&hi===o.max&&hi>lo)
  return {...o,values,peak,sum,limit:Math.max(Math.abs(lo),Math.abs(hi))}
}

export function createView(data) {
  const {homo,lumo,electrons,levels,orbitals}=data
  requireField(Number.isInteger(homo)&&homo>=1&&homo*2===electrons&&lumo===homo+1&&
    Array.isArray(levels)&&levels.length>=lumo&&levels.length<=500&&levels.every((o,i)=>
      o.index===i+1&&o.occupation===(i<homo?2:0)&&Number.isFinite(o.energy_eh)&&Number.isFinite(o.energy_ev)&&
      Math.abs(o.energy_eh*27.211386245981-o.energy_ev)<1e-8))
  const gap=levels[lumo-1].energy_eh-levels[homo-1].energy_eh
  requireField(Number.isFinite(data.gap_eh)&&Math.abs(data.gap_eh-gap)<1e-9&&
    Number.isFinite(data.gap_ev)&&Math.abs(data.gap_ev-levels[lumo-1].energy_ev+levels[homo-1].energy_ev)<1e-7)
  requireField(Array.isArray(orbitals)&&orbitals.length>=2&&orbitals.length<=4)
  const map=new Map()
  for(const o of orbitals) {
    const level=levels[o.index-1]
    requireField(level&&!map.has(o.index)&&sha(o.cube_sha256)&&typeof o.label==='string'&&
      ['index','occupation','energy_eh','energy_ev'].every(k=>level[k]===o[k])&&
      ['HOMO-1','HOMO','LUMO','LUMO+1'][o.index-homo+1]===o.label)
    map.set(o.index,readField(o))
  }
  requireField(map.has(homo)&&map.has(lumo)&&new Set(orbitals.map(o=>o.cube_sha256)).size===map.size)
  const s={data,map,a:map.get(homo),b:map.get(lumo),axis:'z',point:[24,24,24],local:true,atoms:true}
  strongest(s)
  return s
}

export function choose(s,key,id) {
  const other=key==='a'?'b':'a'
  requireField(['a','b'].includes(key)&&s.map.has(id))
  if(s[other].index===id) s[other]=s[key]
  s[key]=s.map.get(id)
}

// Maximize the product of summed squared amplitudes on the two planes, with
// ties resolved nearest the middle of the box. This only chooses a view.
export function strongest(s) {
  const d=dim(s.axis)
  const score=i=>s.a.sum[d][i]*s.b.sum[d][i]
  let best=24
  for(let i=0;i<n;i++) {
    if(score(i)>score(best)||score(i)===score(best)&&Math.abs(i-24)<Math.abs(best-24)) best=i
  }
  s.point[d]=best
}
export function range(s) {
  const d=dim(s.axis),i=layer(s)
  const full=Math.max(s.a.limit,s.b.limit)
  // Don't autoscale tiny tails or a nodal plane to full contrast.
  return s.local?Math.max(s.a.peak[d][i],s.b.peak[d][i],full*.02):full
}
export function nudge(s,key,step=1) {
  const [x,y]=axes[s.axis].map(dim)
  const z=dim(s.axis)
  const move={ArrowLeft:[x,-1],ArrowRight:[x,1],ArrowDown:[y,-1],ArrowUp:[y,1],PageDown:[z,-1],PageUp:[z,1]}
  if(!Object.hasOwn(move,key)) return false
  const [axis,delta]=move[key]
  s.point[axis]=bounded(s.point[axis]+delta*step)
  return true
}

export function bounds(s,width) {
  const [x,y]=axes[s.axis].map(dim)
  const [dx,dy]=[x,y].map(k=>s.data.grid.step_angstrom[k])
  const height=width*.73
  const px=Math.min((width-90)/(last*dx),(height-48)/(last*dy))
  const w=last*dx*px,h=last*dy*px
  return {x,y,w,h,left:(width-w)/2+21,top:(height-h)/2-10,width,height,px}
}
export function pointAt(s,g,x,y) {
  const p=s.point.slice()
  p[g.x]=bounded(last*(x-g.left)/g.w)
  p[g.y]=bounded(last*(1-(y-g.top)/g.h))
  return p
}
function plane(s,o,g,limit) {
  const map=document.createElement('canvas')
  map.width=map.height=n
  const ctx=map.getContext('2d'),img=ctx.createImageData(n,n),p=s.point.slice()
  for(let j=0;j<n;j++) {
    p[g.y]=last-j
    for(let i=0;i<n;i++) {
      p[g.x]=i
      img.data.set([...densityRGB(valueAt(o,p),limit),255],4*(j*n+i))
    }
  }
  ctx.putImageData(img,0,0)
  return map
}
function atomLabels(ctx,s,g) {
  const placed=[],groups=[]
  let omitted=0
  const grid=s.data.grid,z=dim(s.axis)
  const boxes=[[g.left+s.point[g.x]*g.w/last,g.top+g.h-s.point[g.y]*g.h/last,10,10]]
  const items=s.data.atoms.map(({index,element,xyz_angstrom:q})=>({
    tag:element+index,x:g.left+(q[g.x]-grid.origin_angstrom[g.x])*g.px,
    y:g.top+g.h-(q[g.y]-grid.origin_angstrom[g.y])*g.px,
    offset:Math.abs(q[z]-axisValue(grid,z,layer(s)))
  })).sort((a,b)=>a.offset-b.offset)
  for(const {x,y,offset,tag} of items) {
    // Identical 2-D projections can belong to different atoms along the normal.
    const prior=groups.find(p=>Math.hypot(p.x-x,p.y-y)<.5)
    if(prior) {prior.tags.push(tag);continue}
    groups.push({x,y,tags:[tag]})
    ctx.beginPath()
    ctx.arc(x,y,4.4,0,Math.PI*2)
    ctx.lineWidth=3
    ctx.strokeStyle='white'
    ctx.stroke()
    ctx.setLineDash(offset>grid.step_angstrom[z]/2?[3,2]:[])
    ctx.lineWidth=1.6
    ctx.strokeStyle=ink
    ctx.stroke()
    ctx.setLineDash([])
    boxes.push([x,y,7,7])
  }
  for(const {x,y,tags} of groups) {
    const tag=tags.join('/'),w=4.5*tag.length+1
    let spot
    for(const [a,b] of [[0,-16],[0,16],[w+8,0],[-w-8,0],[w+6,-15],[-w-6,15]]) {
      const i=x+a,j=y+b
      if(i-w<g.left||j-9<g.top||i+w>g.left+g.w||j+9>g.top+g.h) continue
      if(boxes.every(([u,v,c,d])=>Math.abs(i-u)>c+w||Math.abs(j-v)>d+8)) {
        spot=[i,j,w,8]
        break
      }
    }
    if(!spot) {omitted+=tags.length;continue}
    boxes.push(spot)
    placed.push([tag,...spot])
  }
  for(const [text,x,y] of placed) label(ctx,text,x,y,13,'center',ink,true,true)
  return {omitted,coincident:groups.some(p=>p.tags.length>1)}
}
function drawPlane(ctx,s,o,g,limit) {
  const {left:l,top:t,w,h,x,y}=g,grid=s.data.grid
  ctx.fillStyle='white'
  ctx.fillRect(0,0,g.width,g.height)
  // Map the centers of the 49 pixels to the physical endpoints, not their edges.
  ctx.save()
  ctx.beginPath()
  ctx.rect(l,t,w,h)
  ctx.clip()
  ctx.drawImage(plane(s,o,g,limit),l-w/last/2,t-h/last/2,w*n/last,h*n/last)
  ctx.restore()
  ctx.strokeStyle='#a1b8be'
  ctx.lineWidth=1
  ctx.strokeRect(l,t,w,h)
  const tick=(k,i)=>axisValue(grid,k,i).toFixed(2)
  for(const i of [0,last]) {
    label(ctx,tick(x,i),l+w*i/last,t+h+15,12,w<134?(i?'left':'right'):'center',muted,false,false,45)
    label(ctx,tick(y,i),l-6,t+h*(1-i/last),12,'right',muted,false,false,56)
  }
  label(ctx,'XYZ'[x]+' / Å',l+w/2,t+h+17,13,'center',ink,true)
  label(ctx,'XYZ'[y]+' / Å',l-7,t+h/2,13,'right',ink,true)
  const labels=s.atoms?atomLabels(ctx,s,g):{omitted:0,coincident:false}
  const u=l+s.point[x]*w/last,v=t+h-s.point[y]*h/last
  for(const [color,size] of [['#fff',4],[teal,2]]) for(const d of [-1,1]) {
    line(ctx,u+3*d,v,u+11*d,v,color,size)
    line(ctx,u,v+3*d,u,v+11*d,color,size)
  }
  return labels
}

export function drawPair(canvases,s) {
  const width=Math.max(260,Math.min(480,canvases[0].clientWidth))
  const g=bounds(s,width),limit=range(s)
  let labels
  for(const [i,canvas] of canvases.entries()) {
    const ctx=canvas.getContext('2d')
    ctx.setTransform(canvas.width/g.width,0,0,canvas.height/g.height,0,0)
    labels=drawPlane(ctx,s,i?s.b:s.a,g,limit)
  }
  return {g,...labels}
}
export function legend(ctx,width,height,limit) {
  for(let i=0;i<width;i++) {
    ctx.fillStyle='rgb('+densityRGB((2*i/(width-1)-1)*limit,limit).join(',')+')'
    ctx.fillRect(i,0,1,height)
  }
}

export function sliceCSV(s) {
  const head=['run','method','basis','axis','layer','i','j','k','x_angstrom','y_angstrom','z_angstrom',
    'A_number','A_label','A_bohr^-3/2','B_number','B_label','B_bohr^-3/2','symmetric_limit_bohr^-3/2']
  const rows=[head.join(',')],p=s.point.slice(),[x,y]=axes[s.axis].map(dim),limit=range(s)
  for(let j=0;j<n;j++) for(let i=0;i<n;i++) {
    p[x]=i
    p[y]=j
    rows.push(['run_'+s.data.run_id,s.data.method,s.data.basis,s.axis,layer(s)+1,
      ...p.map(k=>k+1),...position(s,p),s.a.index,s.a.label,valueAt(s.a,p),
      s.b.index,s.b.label,valueAt(s.b,p),limit].join(','))
  }
  return rows.join('\r\n')+'\r\n'
}

export function saveImage(s,version) {
  const canvas=document.createElement('canvas')
  canvas.width=2160
  canvas.height=1450
  const ctx=canvas.getContext('2d'),d=s.data,z=dim(s.axis),xyz=position(s)
  ctx.scale(2,2)
  ctx.fillStyle='white'
  ctx.fillRect(0,0,1080,725)
  const text=(v,x,y,size=15,color=muted,bold=false,width=1040-x)=>label(ctx,v,x,y,size,'left',color,bold,false,width)
  text('前线轨道对照  /  '+d.method+' · '+d.basis,40,38,25,ink,true)
  text(`PySCF ${d.pyscf_version}   /   ${d.reference}   /   ${d.electrons} 电子   /   气相${d.charge?' +1':''}   /   LUMO #${d.lumo} − HOMO #${d.homo} = ${energy(d.gap_ev)} eV`,40,74)
  text(`${planeName(s.axis)} 面   ·   ${s.axis.toUpperCase()} = ${fmt(xyz[z])} Å   ·   第 ${layer(s)+1} / 49 层`,664,38,16,teal,true)
  let labels
  for(const [i,o] of [s.a,s.b].entries()) {
    const x=40+i*520
    text(`${i?'B':'A'}   ${symbol(o)}  #${o.index}   ·   占据 ${o.occupation}   ·   ${energy(o.energy_ev)} eV   /   ${energy(o.energy_eh,6)} Eh`,x,114,17,ink,true,480)
    ctx.save()
    ctx.translate(x,128)
    labels=drawPlane(ctx,s,o,bounds(s,480),range(s))
    ctx.restore()
    text(`十字格点 ψ${i?'B':'A'} = ${signed(valueAt(o,s.point))} ${unit}`,x,496,16,teal,true)
  }
  const cap=range(s).toExponential(3)
  text('负  −'+cap,40,540,16,ink)
  ctx.save()
  ctx.translate(174,531)
  legend(ctx,420,17,range(s))
  ctx.restore()
  label(ctx,'0',384,561,14,'center',ink)
  text(`+${cap}  正   ${unit}   ·   共用色阶，按振幅绝对值开平方着色`,604,540,15,ink)
  text(`格点 XYZ (Å)   ${xyz.map(fmt).join(' , ')}     ·     格号 ${s.point.map(i=>i+1).join(' , ')} / 49     ·     同盒 49³，颜色平滑显示，数值取自 CUBE。`,40,586)
  text(s.atoms?'圆圈为原子投影，编号按输入顺序。虚圈距截面超过半层。'+(labels.coincident?'斜线分隔重叠投影，圈线按最近者绘制。':'')+(labels.omitted?'省略 '+labels.omitted+' 个标签。':''):'原子投影已隐藏。',40,613)
  text('正负代表波函数相位，整体可翻转。简并轨道可混合。轨道间隔不能直接解释为激发能、实验带隙或反应性。',40,640)
  line(ctx,40,661,1040,661,'#c1cdd1')
  text(`机理谱 MolWeave ${version} · MolWeave contributors   /   github.com/JuuWaii/molweave   /   批次 ${d.run_id}`,40,689,15,muted,true)
  return new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('当前浏览器无法生成图片。')),'image/png'))
}
