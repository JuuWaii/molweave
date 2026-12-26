// A validated plane is the anchor. The line consists of direct AO samples.
// Nearest CUBE values are independent readouts at different coordinates.
import { label, line, locationAt, sample, signed, decimal } from './difference-plot.js'
import { liCpId, liCpFormula } from './li-cp.js'

const eq=(x,y)=>JSON.stringify(x)===JSON.stringify(y)
const close=(x,y)=>Number.isFinite(x)&&Math.abs(x-y)<1e-9
const triple=v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite)
const here=(x,y)=>triple(x)&&x.every((v,k)=>close(v,y[k]))
const distance=(a,b)=>Math.hypot(...a.map((v,k)=>v-b[k]))
const validPair=(atoms,a,b)=>a!==b&&[a,b].every(i=>Number.isInteger(i)&&i>=1&&i<=atoms.length)
export const atomName=(s,i)=>s.atoms[i-1].element+i
export const pairLabel=s=>atomName(s,s.a)+' → '+atomName(s,s.b)

export function contacts(s) {
  const pairs=[]
  for(const a of s.atoms) {
    if(a.element!==(s.plan_id===liCpId?'Li':'H')) continue
    for(const b of s.atoms) if(b.element==='O'&&a.fragment!==b.fragment)
      pairs.push({a:a.index,b:b.index,distance:distance(a.xyz_angstrom,b.xyz_angstrom)})
  }
  return pairs.sort((x,y)=>x.distance-y.distance||x.a-y.a||x.b-y.b)
}

export function correctLine(s,q,plane) {
  if(!s||!q||!plane||!validPair(plane.atoms,q.a,q.b)||q.a!==s.a||q.b!==s.b||
    !['run_id','system_id','plan_id'].every(k=>s[k]===q[k]&&s[k]===plane[k])||
    !['method','basis','grid','unit','fragment_count','trace_delta','input_sha256','cube_sha256',
      'origin_angstrom','step_angstrom','atoms','cp_fragments','software'].every(k=>eq(plane[k],s[k]))||
    !Array.isArray(s.points)||s.points.length!==201) return false
  const a=s.atoms[s.a-1].xyz_angstrom,b=s.atoms[s.b-1].xyz_angstrom,d=distance(a,b)
  if(!(d>0)||!close(s.distance_angstrom,d)) return false
  const seen=new Map(),axis='xyz'.indexOf(plane.axis)
  for(const [i,p] of s.points.entries()) {
    const n=p?.nearest
    if(!n||p.index!==i+1||!Number.isFinite(p.value)||!close(p.distance_angstrom,d*i/200)||
      !here(p.xyz_angstrom,a.map((v,k)=>v+(b[k]-v)*i/200))||!triple(n.indices)||
      n.indices.some(j=>!Number.isInteger(j)||j<1||j>65)||!Number.isFinite(n.value)||
      n.value<plane.minimum.value||n.value>plane.maximum.value||n.offset_angstrom<0) return false
    const xyz=locationAt(s,n.indices),key=n.indices.join(',')
    // Same convention as the server: a half-step rounds up on that axis.
    if(!here(n.xyz_angstrom,xyz)||!close(n.offset_angstrom,distance(xyz,p.xyz_angstrom))||
      n.indices.some((v,k)=>v!==1+Math.floor((p.xyz_angstrom[k]-s.origin_angstrom[k])/s.step_angstrom[k]+.5))||
      seen.has(key)&&seen.get(key)!==n.value||
      n.indices[axis]===plane.index&&sample(plane,n.indices)!==n.value) return false
    seen.set(key,n.value)
  }
  return true
}

export const windows={
  all:{title:'全程',start:1,end:201},
  first:{title:'A 端',start:1,end:51},
  middle:{title:'中段',start:51,end:151},
  last:{title:'B 端',start:151,end:201}
}
export function windowLabel(key) {
  const w=windows[key]
  return w.title+' '+(w.start-1)/2+'–'+(w.end-1)/2+'%'
}
export function lineMove(view,key,shift) {
  const {start,end}=windows[view.window]
  const n=shift?10:1
  const changes={ArrowLeft:-n,ArrowDown:-n,ArrowRight:n,ArrowUp:n,PageUp:10,PageDown:-10}
  if(key==='Home') return start
  if(key==='End') return end
  if(Object.hasOwn(changes,key)) return Math.max(start,Math.min(end,view.index+changes[key]))
  return null
}

export function lineCSV(s) {
  // First 23 columns match the independently generated report CSV.
  const columns=[
    'index','distance_angstrom','x_angstrom','y_angstrom','z_angstrom','delta_rho_e_per_bohr3',
    'nearest_ix','nearest_iy','nearest_iz','nearest_x_angstrom','nearest_y_angstrom','nearest_z_angstrom',
    'nearest_delta_rho_e_per_bohr3','offset_angstrom','atom_a','fragment_a','atom_b','fragment_b',
    'method','basis','run_id','input_sha256','cube_sha256',
    'ab_angstrom','plan_id','reference','sampling','nearest_source','molweave_version'
  ]
  const source=[atomName(s,s.a),s.atoms[s.a-1].fragment,atomName(s,s.b),s.atoms[s.b-1].fragment,
    s.method,s.basis,s.run_id,s.input_sha256,s.cube_sha256,s.distance_angstrom,s.plan_id,
    s.plan_id===liCpId?'Li_plus_and_all_other_atoms_neutral_full_basis':'neutral_waters_full_basis',
    'direct_ao','cube_65x65x65',s.software.version]
  if(source.some(v=>/^[=+\-@\s]|[,"\r\n]/.test(String(v)))) throw Error('来源标识有误，未导出。')
  const rows=s.points.map(p=>{
    const n=p.nearest
    return [p.index,p.distance_angstrom,...p.xyz_angstrom,p.value,...n.indices,...n.xyz_angstrom,
      n.value,n.offset_angstrom,...source].join(',')
  })
  return [columns.join(','),...rows,''].join('\r\n')
}

const ink='#143047',muted='#466374',teal='#006d67',pos='#b94710',neg='#125eaa'
const color=value=>value>0?pos:value<0?neg:ink

// Keep the zero baseline visible, including when a zoom shows only one sign.
// Area and stroke use a linear scale. Neither values nor the zero are shifted.
export function lineGeometry(s,view,width) {
  const {start,end}=windows[view.window],small=width<465
  const x=small?55:68,y=39,w=width-x-(small?27:33),h=small?181:width>700?304:241
  const points=s.points.slice(start-1,end)
  const values=points.map(p=>p.value)
  if(view.grid) for(const p of points) values.push(p.nearest.value)
  const min=Math.min(0,...values),max=Math.max(0,...values),scale=Math.max(max,-min)||1
  const unit=10**Math.floor(Math.log10(scale))||scale
  const high=Math.max(max,.14*scale)*1.08,low=Math.min(min,-.14*scale)*1.08
  if(!Number.isFinite(high-low)||high===low) throw Error('当前数值范围无法可靠显示。')
  return {start,end,width,x,y,w,h,height:y+h+58,high,low,unit,
    X:i=>x+w*(i-start)/(end-start),Y:v=>y+(high-v)*h/(high-low)}
}
export const lineIndex=(g,x)=>Math.max(g.start,Math.min(g.end,Math.round(g.start+(x-g.x)*(g.end-g.start)/g.w)))

function ring(ctx,x,y,r,stroke,fill,weight=1.6) {
  ctx.beginPath()
  ctx.arc(x,y,r,0,Math.PI*2)
  ctx.fillStyle=fill
  ctx.fill()
  ctx.lineWidth=weight
  ctx.strokeStyle=stroke
  ctx.stroke()
}
function scales(ctx,s,g,view) {
  const {x,y,w,h,X,Y,unit,low,high}=g
  const small=g.width<465,font=small?13:14,zero=Y(0)
  const power=Math.round(Math.log10(unit))
  const scale=power===0?'':'10'+String(power).split('').map(v=>v==='-'?'⁻':'⁰¹²³⁴⁵⁶⁷⁸⁹'[v]).join('')+' '
  label(ctx,'Δρ ('+scale+'e/bohr³)',10,16,font,'left',ink,true)
  label(ctx,view.grid?'● 直接值　○ CUBE':'AO 直接求值',g.width-10,16,font,'right',teal,true)
  const tick=(v,title)=>{
    line(ctx,x,Y(v),x+w,Y(v),v===0?'#768c98':'#e3ecf0',v===0?1.45:1)
    label(ctx,title,x-8,Y(v),font,'right',color(v))
  }
  tick(0,'0')
  // Use 1/2/5 ticks with the exponent stated once at upper left.
  const spacing=(high-low)/unit/(small?5:7)
  const step=[.02,.05,.1,.2,.5,1,2,5,10].find(v=>v>=spacing)||10
  for(let k=1;k<=10;k++) for(const sign of [-1,1]) {
    const v=sign*k*step*unit
    if(v>=low&&v<=high) tick(v,String(Number((sign*k*step).toFixed(2))))
  }
  const ticks=small?2:4
  for(let i=0;i<=ticks;i++) {
    const idx=g.start+(g.end-g.start)*i/ticks,u=X(idx)
    line(ctx,u,y,u,y+h,'#e3ecf0')
    line(ctx,u,y+h,u,y+h+4,muted)
    // A tick may fall between samples, e.g. a quarter of a 50-interval zoom.
    label(ctx,String(+(s.distance_angstrom*(idx-1)/200).toFixed(3)),u,y+h+17,font,'center',muted)
  }
  label(ctx,'距起点 '+atomName(s,s.a)+'（Å）',x+w/2,y+h+42,font,'center',ink,true)
  return zero
}

function chart(ctx,s,g,view) {
  const {X,Y,y,h,x,w,start,end}=g
  const zero=scales(ctx,s,g,view)
  // Two clipped fills share one path; no spline or intervening samples.
  const points=s.points.slice(start-1,end)
  for(const [top,bottom,tint,fill] of [[y,zero,pos,'#fce7d6'],[zero,y+h,neg,'#d6ebff']]) {
    ctx.save()
    ctx.beginPath()
    ctx.rect(x-2,top,w+4,bottom-top)
    ctx.clip()
    ctx.beginPath()
    for(const p of points) ctx.lineTo(X(p.index),Y(p.value))
    ctx.strokeStyle=tint
    ctx.lineWidth=2.25
    ctx.lineJoin='round'
    ctx.stroke()
    ctx.lineTo(x+w,zero)
    ctx.lineTo(x,zero)
    ctx.globalAlpha=.62
    ctx.fillStyle=fill
    ctx.fill()
    ctx.restore()
  }
  if(view.grid) for(const p of points)
    ring(ctx,X(p.index),Y(p.nearest.value),Math.min(2.3,Math.max(1.15,w/(end-start)*.36)),'#486659aa','#ffffffe0',1)
  const pt=s.points[view.index-1],at=X(view.index)
  ctx.setLineDash([4,4])
  line(ctx,at,y,at,y+h,teal,1.25)
  ctx.setLineDash([])
  if(view.grid) ring(ctx,at,Y(pt.nearest.value),5,teal,'white',2)
  ring(ctx,at,Y(pt.value),5,'white',color(pt.value),2)
}

function imprint(ctx,s,view,g) {
  const cp=s.plan_id===liCpId,l=24,r=g.width-l
  const p=s.points[view.index-1],n=p.nearest,base=g.height+134
  const row=(value,y,font=16,strong=false)=>label(ctx,value,l,y,font,'left',ink,strong,false,r-l)
  row('差分电子密度　'+pairLabel(s),30,25,true)
  label(ctx,s.method+' / '+s.basis+'   ·   气相固定几何',r,30,17,'right',muted)
  row((cp?liCpFormula:'Δρ = ρ 整簇 − Σρ 中性单重态水片段（全簇基组）')+
    '   ·   201 点直接求值   ·   '+windowLabel(view.window),64)
  row('A  '+atomName(s,s.a)+'（片段 '+s.atoms[s.a-1].fragment+'）   →   B  '+atomName(s,s.b)+
    '（片段 '+s.atoms[s.b-1].fragment+'）    间距 '+decimal(s.distance_angstrom)+' Å',94,16,true)
  label(ctx,'正值增加   /   负值减少',r,94,15,'right',muted)
  const xyz=t=>t.map(decimal).join(', ')
  row('第 '+p.index+' 点   ·   距 A '+decimal(p.distance_angstrom)+' Å   ·   Δρ = '+signed(p.value)+
    ' e/bohr³   ·   XYZ ('+xyz(p.xyz_angstrom)+') Å',base,16,true)
  row('最近 CUBE 格点 ('+n.indices.join(', ')+')    Δρ = '+signed(n.value)+' e/bohr³    偏移 '+
    decimal(n.offset_angstrom)+' Å    XYZ ('+xyz(n.xyz_angstrom)+') Å',base+27,15)
  row('沿两核连线用原子轨道与差分矩阵直接求值。格点为近旁样本，坐标可能不同，不参与插值。',base+56,15)
  row('仅表示相对所选片段参考态的局部增减，不可据此推断键级、转移电荷量或能垒。',base+81,15)
  row('运行 '+s.run_id+'   ·   '+s.plan_id+'   ·   '+(cp?'片段 1 为 Li⁺，2 为其余全部中性配体':'水片段 '+s.fragment_count+' 个'),base+111,14)
  row('输入 SHA-256   '+s.input_sha256,base+133,13)
  row('CUBE SHA-256   '+s.cube_sha256,base+154,13)
  line(ctx,l,base+174,r,base+174,'#c5d4df')
  row('MolWeave 机理谱 '+s.software.version+'   ·   MolWeave contributors   ·   非商业使用须署名，商用须另获许可',base+196,14)
  row(s.software.url,base+218,14)
}

export function drawLine(canvas,s,view,share=false) {
  const scale=share?3:2
  const width=share?860:Math.max(318,Math.round(canvas.clientWidth))
  const g=lineGeometry(s,view,width)
  // Reuse the backing store during a drag rather than reallocating it on every point.
  const height=(g.height+(share?374:0))*scale
  if(canvas.width!==g.width*scale) canvas.width=g.width*scale
  if(canvas.height!==height) canvas.height=height
  const ctx=canvas.getContext('2d')
  if(!ctx) throw Error('浏览器无法绘制曲线。')
  ctx.setTransform(scale,0,0,scale,0,0)
  ctx.fillStyle='#ffffff'
  ctx.fillRect(0,0,canvas.width,canvas.height)
  ctx.save()
  if(share) ctx.translate(0,113)
  chart(ctx,s,g,view)
  ctx.restore()
  if(share) imprint(ctx,s,view,g)
  return g
}

export async function lineDownload(s,view,type) {
  if(type==='csv') return new Blob([lineCSV(s)],{type:'text/csv;charset=utf-8'})
  if(type!=='png') throw Error('请选择 PNG 或 CSV。')
  const canvas=document.createElement('canvas')
  drawLine(canvas,s,view,true)
  const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'))
  if(!blob) throw Error('曲线未能生成 PNG。')
  return blob
}
