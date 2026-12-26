// A plane of actual samples: u increases right, v increases up. Array and
// canvas rows therefore run in opposite directions. Indices exposed are 1-based.
import { liCpId, liCpGroups, liCpFormula, sameReferences, validLiCp } from './li-cp.js'

export const axes={x:['y','z'],y:['x','z'],z:['x','y']}
const n=65
const dim=axis=>'xyz'.indexOf(axis)
const eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const small=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<1e-9
const triple=(a,check)=>Array.isArray(a)&&a.length===3&&a.every(check)
const point=a=>triple(a,x=>Number.isFinite(x)&&Math.abs(x)<1.1e5)
const valid=i=>Number.isInteger(i)&&i>=1&&i<=n
const digest=s=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s)
const coordinate=(s,k,i)=>s.origin_angstrom[k]+s.step_angstrom[k]*(i-1)
export const locationAt=(s,indices)=>indices.map((i,k)=>coordinate(s,k,i))
export const sample=(s,indices)=>s.values[indices[dim(s.axes[1])]-1][indices[dim(s.axes[0])]-1]
export function nearestAtom(s,indices) {
  const xyz=locationAt(s,indices)
  let best
  for(const a of s.atoms) {
    const distance=Math.hypot(...xyz.map((x,k)=>x-a.xyz_angstrom[k]))
    if(!best||distance<best.distance) best={atom:a.element+a.index,distance}
  }
  return best
}
// Locate the nearest *sample*, not an interpolated value or a bond assignment.
export function liCpSites(s) {
  if(s.plan_id!==liCpId) return []
  const li=s.atoms.find(a=>a.element==='Li')
  const locate=(title,xyz)=>({title,indices:xyz.map((x,k)=>1+Math.round((x-s.origin_angstrom[k])/s.step_angstrom[k]))})
  const oxygen=s.atoms.filter(a=>a.element==='O').map(a=>({
    ...a,distance:Math.hypot(...a.xyz_angstrom.map((x,k)=>x-li.xyz_angstrom[k]))
  })).sort((a,b)=>a.distance-b.distance||a.index-b.index)
  return [
    ...oxygen.map(a=>locate(`Li${li.index}–O${a.index} 中点 · ${a.distance.toFixed(3)} Å`,
      a.xyz_angstrom.map((x,k)=>(x+li.xyz_angstrom[k])/2))),
    ...[li,...oxygen].map(a=>locate(a.element+a.index+' 原子位置',a.xyz_angstrom))
  ]
}
export const decimal=x=>Math.abs(x)<5e-6?'0':String(Number(x.toFixed(5)))
export const signed=x=>x===0?'0':(x>0?'+':'')+x.toExponential(4)

export function differenceFiles(p,r) {
  const root=`results/${r.run_id}/output/${r.system_id}-pyscf`
  const find=suffix=>{
    const matches=p.files.filter(f=>f.run_id===r.run_id&&f.system_id===r.system_id&&f.path===root+suffix)
    return matches.length===1?matches[0]:null
  }
  return {cube:find('-difference.cube'),input:find('-job.json'),evidence:find('-difference.json')}
}

// Recheck the server's view against the selected result and the run-scoped
// input and field. Server-side verification of jobs and original files is mandatory.
export function correctSlice(s,q,p,r,boot,anchor) {
  const d=r?.density_difference,st=p.structures?.find(a=>a.id===r?.system_id)
  const sys=p.systems?.find(a=>a.id===r?.system_id)
  const cp=r?.plan_id===liCpId,expected=cp&&liCpGroups(p)
  if(cp?(!validLiCp(p,r)||!sameReferences(s?.cp_fragments,expected)):s?.cp_fragments!==undefined) return false
  const groups=cp?expected.map(g=>g.atoms):sys?.fragments
  if(!s||!d||!st||!Array.isArray(groups)||r.status!=='success'||r.source!=='pyscf'||r.engine!=='pyscf'||
    p.selected_plan_id!==r.plan_id||!['run_id','system_id','plan_id'].every(k=>s[k]===q[k]&&s[k]===r[k])||
    s.method!==r.method||s.basis!==r.basis||s.grid!==n||d.grid!==n||s.unit!=='e/bohr^3'||s.unit!==d.unit||
    !Number.isFinite(s.trace_delta)||Math.abs(s.trace_delta)>=1e-7||s.trace_delta!==d.trace_delta||d.margin_bohr!==3||
    s.fragment_count!==groups.length||s.fragment_count!==d.fragment_count||
    !digest(s.input_sha256)||!digest(s.cube_sha256)||s.cube_sha256!==d.cube_sha256) return false
  const {input,cube,evidence}=differenceFiles(p,r)
  if(input?.sha256!==s.input_sha256||r.input_sha256!==s.input_sha256||cube?.sha256!==s.cube_sha256||cube?.quantity!=='difference'||
    !digest(d.evidence_sha256)||evidence?.sha256!==d.evidence_sha256||
    [input,cube,evidence].some(f=>f.scope!=='result'||f.url!==`/api/projects/${p.id}/files/${f.id}`)) return false
  const sw=s.software
  if(!sw||sw.version!==boot.version||sw.name!=='MolWeave 机理谱'||sw.authors!=='MolWeave contributors'||
    sw.url!=='https://github.com/JuuWaii/molweave'||sw.license!=='LicenseRef-MolWeave-NC-Attribution-1.0') return false
  if((q.axis!==undefined&&s.axis!==q.axis)||(q.index!==undefined&&s.index!==q.index)||
    typeof s.axis!=='string'||!Object.hasOwn(axes,s.axis)||!eq(s.axes,axes[s.axis])||!valid(s.index)||
    !point(s.origin_angstrom)||!triple(s.step_angstrom,x=>Number.isFinite(x)&&x>0&&x<3500)||
    !small(s.coordinate_angstrom,coordinate(s,dim(s.axis),s.index))||
    !small(d.bohr_angstrom,0.5291772109)||!point(d.step_bohr)||!triple(d.origin_bohr,x=>Number.isFinite(x)&&Math.abs(x)<2e5)||
    s.step_angstrom.some((x,k)=>!small(x,d.step_bohr[k]*d.bohr_angstrom))||
    s.origin_angstrom.some((x,k)=>!small(x,d.origin_bohr[k]*d.bohr_angstrom))) return false
  if(!Array.isArray(s.atoms)||s.atoms.length!==st.atoms?.length||(!cp&&s.atoms.length!==3*groups.length)||
    s.atoms.some((a,i)=>!a||a.index!==i+1||a.element!==st.atoms[i].element||
      a.fragment!==1+groups.findIndex(g=>g.includes(i+1))||!point(a.xyz_angstrom)||
      a.xyz_angstrom.some((x,k)=>!small(x,st.atoms[i]['xyz'[k]])||
        x<s.origin_angstrom[k]||x>coordinate(s,k,n)))) return false
  const margin=d.margin_bohr*d.bohr_angstrom
  for(let k=0;k<3;k++) {
    const xyz=s.atoms.map(a=>a.xyz_angstrom[k])
    if(!small(Math.min(...xyz)-margin,coordinate(s,k,1))||!small(Math.max(...xyz)+margin,coordinate(s,k,n))) return false
  }
  const values=s.values
  if(!Array.isArray(values)||values.length!==n||
    values.some(row=>!Array.isArray(row)||row.length!==n||!row.every(Number.isFinite))) return false
  const flat=values.flat()
  if(s.slice_min!==Math.min(...flat)||s.slice_max!==Math.max(...flat)) return false
  for(const [name,sign] of [['minimum',-1],['maximum',1]]) {
    const peak=s[name]
    if(!peak||!Number.isFinite(peak.value)||peak.value*sign<=0||!point(peak.xyz_angstrom)||
      !triple(peak.indices,valid)||locationAt(s,peak.indices).some((x,k)=>!small(x,peak.xyz_angstrom[k]))||
      (peak.indices[dim(s.axis)]===s.index&&sample(s,peak.indices)!==peak.value)) return false
  }
  if(s.minimum.value>s.slice_min||s.maximum.value<s.slice_max) return false
  // Every other plane must describe precisely the same Cartesian field.
  return !anchor||['origin_angstrom','step_angstrom','atoms','minimum','maximum','cube_sha256','input_sha256']
    .every(k=>eq(s[k],anchor[k]))
}

export function differenceCSV(s) {
  const k=dim(s.axis),u=dim(s.axes[0]),v=dim(s.axes[1])
  const cp=s.plan_id===liCpId
  const columns=cp?'plan_id,li_plus_atom_index,reference_a,reference_b,':''
  const source=cp?[liCpId,s.cp_fragments[0].atoms[0],'Li_plus_singlet','all_remaining_neutral_singlet']:[]
  const lines=['slice_axis,slice_index,ix,iy,iz,x_angstrom,y_angstrom,z_angstrom,delta_rho_e_per_bohr3,method,basis,'+columns+'cube_sha256']
  const ijk=[1,1,1]
  ijk[k]=s.index
  for(ijk[v]=1;ijk[v]<=n;ijk[v]++) for(ijk[u]=1;ijk[u]<=n;ijk[u]++) {
    lines.push([s.axis,s.index,...ijk,...locationAt(s,ijk),sample(s,ijk),s.method,s.basis,...source,s.cube_sha256].join(','))
  }
  return lines.join('\r\n')+'\r\n'
}

export function amplitude(s,local) {
  const a=local?Math.max(Math.abs(s.slice_min),Math.abs(s.slice_max)):0
  return a||Math.max(-s.minimum.value,s.maximum.value)
}
// Uniform samples get a square-root, sign-preserving color scale. The midpoint
// on either half of the bar therefore represents a quarter of the maximum.
const white=[255,255,255],blue=[[100,174,230],[14,60,136]],warm=[[253,171,83],[174,48,12]]
export function densityRGB(value,limit) {
  const t=Math.min(1,Math.sqrt(Math.abs(value)/limit))*2
  const [mid,end]=value<0?blue:warm
  const [a,b,f]=t<1?[white,mid,t]:[mid,end,t-1]
  return a.map((x,i)=>Math.round(x+(b[i]-x)*f))
}

export function samplePlane(s,width) {
  const u=dim(s.axes[0]),v=dim(s.axes[1]),k=dim(s.axis)
  const left=width<470?62:79,right=width<470?25:36,top=19
  const scale=Math.min((width-left-right)/(n*s.step_angstrom[u]),width*.76/(n*s.step_angstrom[v]))
  const dx=s.step_angstrom[u]*scale,dy=s.step_angstrom[v]*scale
  const w=n*dx,h=n*dy,x=left+(width-left-right-w)/2
  return {u,v,k,x,y:top,dx,dy,w,h,width,height:Math.ceil(top+h+129)}
}
export function pointAt(s,g,x,y) {
  const pos=[1,1,1]
  pos[g.k]=s.index
  if(x<g.x||y<g.y||x>g.x+g.w||y>g.y+g.h) return null
  pos[g.u]=Math.min(n,1+Math.floor((x-g.x)/g.dx))
  pos[g.v]=Math.max(1,n-Math.floor((y-g.y)/g.dy))
  return pos
}
export function movePoint(s,point,key,step) {
  const moves={ArrowLeft:[0,-1],ArrowRight:[0,1],ArrowUp:[1,1],ArrowDown:[1,-1]}
  if(!Object.hasOwn(moves,key)) return
  const [direction,sign]=moves[key],k=dim(s.axes[direction])
  const next=point.slice()
  next[k]=Math.max(1,Math.min(n,next[k]+step*sign))
  return next
}

const ink='#173548',muted='#415e70'
export function label(ctx,text,x,y,size,align='left',color=ink,bold=false,halo=false,maxWidth=Infinity) {
  ctx.font=`${bold?'600':'400'} ${size}px -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif`
  ctx.textAlign=align
  ctx.textBaseline='middle'
  if(halo) {
    ctx.lineJoin='round'
    ctx.lineWidth=3
    ctx.strokeStyle='white'
    ctx.strokeText(text,x,y)
  }
  ctx.fillStyle=color
  if(Number.isFinite(maxWidth)) ctx.fillText(text,x,y,maxWidth)
  else ctx.fillText(text,x,y)
}
export function line(ctx,x,y,u,v,color=ink,weight=1) {
  ctx.beginPath()
  ctx.moveTo(x,y)
  ctx.lineTo(u,v)
  ctx.lineWidth=weight
  ctx.strokeStyle=color
  ctx.stroke()
}
function drawHeatmap(ctx,g,s,limit) {
  // One pixel in the source image per original CUBE sample, no smoothing.
  const raster=document.createElement('canvas')
  raster.width=raster.height=n
  const surface=raster.getContext('2d')
  const image=surface.createImageData(n,n)
  for(let j=0;j<n;j++) for(let i=0;i<n;i++) {
    image.data.set([...densityRGB(s.values[n-1-j][i],limit),255],(j*n+i)*4)
  }
  surface.putImageData(image,0,0)
  ctx.imageSmoothingEnabled=false
  ctx.drawImage(raster,g.x,g.y,g.w,g.h)
  ctx.strokeStyle='#bacbd3'
  ctx.lineWidth=1
  ctx.strokeRect(g.x,g.y,g.w,g.h)
}
function drawAxes(ctx,g,s) {
  const {x,y,dx,dy,w,h,width,u,v}=g
  const font=width<470?13:17
  for(const i of [1,33,n]) {
    const a=x+(i-.5)*dx,b=y+(n-i+.5)*dy
    if(i===33||w>font*7) {
      line(ctx,a,y+h,a,y+h+5)
      label(ctx,coordinate(s,u,i).toFixed(2),a,y+h+17,font,'center',muted,false,false,Math.min((width-a)*2-1,4.4*font))
    }
    if(i===33||h>font*3) {
      line(ctx,x-5,b,x,b)
      label(ctx,coordinate(s,v,i).toFixed(2),x-8,b,font,'right',muted,false,false,x-27)
    }
  }
  label(ctx,`${s.axes[0].toUpperCase()} (Å) →`,x+w/2,y+h+40,font+1,'center',ink,true)
  ctx.save()
  ctx.translate(12,y+h/2)
  ctx.rotate(-Math.PI/2)
  label(ctx,`${s.axes[1].toUpperCase()} (Å) →`,0,0,font+1,'center',ink,true)
  ctx.restore()
}
function drawScale(ctx,g,limit,local) {
  const font=g.width<470?13:16,y=g.y+g.h+66
  const w=g.width-116,x=(g.width-w)/2
  label(ctx,'减少 −',x-7,y+7,font,'right','#164d90',true)
  label(ctx,'+ 增加',x+w+7,y+7,font,'left','#9d370e',true)
  for(let i=0;i<w;i++) {
    const f=(i/(w-1))*2-1
    ctx.fillStyle=`rgb(${densityRGB(Math.sign(f)*f*f,1).join(',')})`
    ctx.fillRect(x+i,y,1.1,14)
  }
  for(const t of [-1,0,1]) {
    const a=x+(t+1)*w/2
    line(ctx,a,y+14,a,y+19)
    label(ctx,t?signed(t*limit):'0',a,y+32,font,'center',ink,true)
  }
  label(ctx,`Δρ (e/bohr³)   ·   ${local?'本层':'全场'}对称平方根色标`,g.width/2,y+54,font,'center',muted)
}
function projections(ctx,g,s,{indices,sitesOnly}) {
  const font=g.width<470?12:15
  const marks=s.atoms.filter(a=>!sitesOnly||a.element==='Li'||a.element==='O').map(a=>{
    const x=g.x+((a.xyz_angstrom[g.u]-s.origin_angstrom[g.u])/s.step_angstrom[g.u]+.5)*g.dx
    const y=g.y+g.h-((a.xyz_angstrom[g.v]-s.origin_angstrom[g.v])/s.step_angstrom[g.v]+.5)*g.dy
    return {x,y,name:a.element+a.index}
  })
  const boxes=[indices,s.minimum.indices,s.maximum.indices].filter(pos=>pos[g.k]===s.index).map(pos=>({
    a:g.x+(pos[g.u]-.5)*g.dx,b:g.y+(n-pos[g.v]+.5)*g.dy,half:6
  }))
  let omitted=0
  for(const {x,y,name} of marks) {
    ctx.beginPath()
    ctx.arc(x,y,font*.31,0,Math.PI*2)
    ctx.strokeStyle='white'
    ctx.lineWidth=3.8
    ctx.stroke()
    ctx.strokeStyle=ink
    ctx.lineWidth=1.6
    ctx.stroke()
    const half=name.length*font*.34+1
    const choices=[[0,-font-3],[0,font+3],[half+7,0],[-half-7,0],[half+5,-font],[-half-5,font]]
    const offset=choices.find(([dx,dy])=>{
      const a=x+dx,b=y+dy
      return a-half>g.x&&a+half<g.x+g.w&&b-font*.6>g.y&&b+font*.6<g.y+g.h&&
        !marks.some(m=>Math.abs(a-m.x)<half+6&&Math.abs(b-m.y)<font)&&
        !boxes.some(t=>Math.abs(a-t.a)<half+t.half&&Math.abs(b-t.b)<font+1)
    })
    if(!offset) {omitted++;continue}
    const a=x+offset[0],b=y+offset[1]
    boxes.push({a,b,half})
    label(ctx,name,a,b,font,'center',ink,true,true)
  }
  return omitted
}
function crosshair(ctx,g,indices) {
  const x=g.x+(indices[g.u]-.5)*g.dx,y=g.y+(n-indices[g.v]+.5)*g.dy
  for(const [a,b] of [[0,1],[0,-1],[1,0],[-1,0]]) {
    line(ctx,x+2*a,y+2*b,x+10*a,y+10*b,'white',3.5)
    line(ctx,x+2*a,y+2*b,x+10*a,y+10*b,'#182b39',1.6)
  }
}
function caption(ctx,s,view,g,omitted) {
  const end=g.width-21,base=103+g.height,cp=s.plan_id===liCpId
  label(ctx,'固定几何差分电子密度',22,28,25,'left',ink,true)
  label(ctx,`${s.method}/${s.basis}   ·   ${cp?'Li⁺ 与其余全部':s.fragment_count+' 个水片段'}`,end,28,18,'right',muted)
  label(ctx,cp?liCpFormula+' · Li 编号 '+s.cp_fragments[0].atoms[0]+'，配体中性，均为单重态':'Δρ = ρ 整簇 − Σρ 中性单重态水片段（固定坐标，全簇基组）',22,60,17)
  label(ctx,`${s.axes.join('').toUpperCase()} 截面   ·   ${s.axis.toUpperCase()} = ${decimal(s.coordinate_angstrom)} Å   ·   第 ${s.index} / ${n} 层`,22,87,16)
  label(ctx,view.atoms?`○ ${view.sitesOnly?'仅 Li、O 投影':'原子投影'}${omitted?' · 省略 '+omitted+' 个标签':''}`:'未显示原子投影',end,87,15,'right',muted)
  const xyz=locationAt(s,view.indices).map(decimal).join(', ')
  label(ctx,`取样点 (X, Y, Z) = (${xyz}) Å    Δρ = ${signed(sample(s,view.indices))} e/bohr³`,22,base+21,16,'left',ink,true,false,end-22)
  const near=nearestAtom(s,view.indices)
  label(ctx,`格点 (${view.indices.join(', ')})    ·    最近原子 ${near.atom}    ·    三维距离 ${decimal(near.distance)} Å`,22,base+48,15)
  label(ctx,cp?'相对两片段参考态的局部增减，不能据此判定键级、转移电荷量或迁移路径。':'仅表示相对片段参考态的局部增减，不能据此判断电子迁移路径、键强或机理。',22,base+73,15)
  label(ctx,`差分 CUBE · SHA-256   ${s.cube_sha256}`,22,base+100,13,'left',muted)
  line(ctx,22,base+119,end,base+119,'#c6d6df')
  label(ctx,`MolWeave 机理谱 ${s.software.version}   ·   MolWeave contributors   ·   非商业使用须署名，商用须另获许可`,22,base+142,14)
  label(ctx,s.software.url,22,base+164,14,'left',muted)
}

// The same renderer drives the displayed canvas and the standalone PNG. No
// captured DOM, arbitrary project titles or external fonts/images are used.
export function drawDifference(canvas,s,view,share=false) {
  const width=share?744:canvas.clientWidth<440?356:640
  const g=samplePlane(s,width),scale=share?3:2
  canvas.width=g.width*scale
  canvas.height=(g.height+(share?294:0))*scale
  const ctx=canvas.getContext('2d')
  if(!ctx) throw Error('浏览器无法绘制差分场。')
  ctx.scale(scale,scale)
  ctx.fillStyle='white'
  ctx.fillRect(0,0,canvas.width,canvas.height)
  ctx.save()
  if(share) ctx.translate(0,103)
  const local=view.local&&(s.slice_min!==0||s.slice_max!==0),limit=amplitude(s,local)
  drawHeatmap(ctx,g,s,limit)
  drawAxes(ctx,g,s)
  drawScale(ctx,g,limit,local)
  const omitted=view.atoms?projections(ctx,g,s,view):0
  crosshair(ctx,g,view.indices)
  ctx.restore()
  if(share) caption(ctx,s,view,g,omitted)
  return {geometry:g,omitted}
}

export async function differenceDownload(s,view,format) {
  if(format==='csv') return new Blob([differenceCSV(s)],{type:'text/csv;charset=utf-8'})
  if(format!=='png') throw Error('请选择 PNG 或 CSV。')
  const canvas=document.createElement('canvas')
  drawDifference(canvas,s,view,true)
  const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'))
  if(!blob) throw Error('当前截面未能生成 PNG。')
  return blob
}
