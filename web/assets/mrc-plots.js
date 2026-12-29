// MolWeave 机理谱 · © 2026 MolWeave contributors. See LICENSE and NOTICE.
// Adapted from MapLab plots.js. Each unsmoothed pixel cell is centred on a
// stored MRC sample. Marker positions and picking share the same transform.
import {offset,physical} from './mrc-field.js'
import {pose} from './mrc-mesh.js'

export const axis=["X","Y","Z"],axes=[[1,2],[0,2],[0,1]];
const ratio=(x,min,max)=>Math.min(max,Math.max(min,x));
export const round=(v,digits=5)=>Number(v.toPrecision(digits)).toString().replace(/^-/,"−");
const format=(v,digits=6)=>((v>0?"+":"")+round(v,digits));
export const units=d=>d.quantity==="orbital"?"bohr⁻³ᐟ²":"e/bohr³";
export const display=(d,v)=>d.quantity==="density"?round(v,7):format(v,7);
const rgb=(color)=>"rgb("+color.join(",")+")";
const positive=[237,133,34],negative=[35,96,206],zero=[245,247,249]
function valRGB(v,top,out=[],at=0){
  const t=top?ratio(Math.abs(v)/top,0,1):0,c=v<0?negative:positive
  for(let k=0;k<3;k++)out[at+k]=Math.round(zero[k]+(c[k]-zero[k])*t)
  return out
}
function pointMark(ctx,x,y,r){
   ctx.save();ctx.strokeStyle="white";ctx.lineWidth=Math.max(3,r*.65);ctx.beginPath();
   ctx.arc(x,y,r,0,Math.PI*2);
   ctx.stroke();ctx.lineWidth=Math.max(1,r*.25);ctx.strokeStyle="#112839";ctx.stroke();
   ctx.beginPath()
   ctx.moveTo(x-r*1.8,y);ctx.lineTo(x-r*.7,y)
   ctx.moveTo(x+r*.7,y);ctx.lineTo(x+r*1.8,y)
   ctx.moveTo(x,y-r*1.8);ctx.lineTo(x,y-r*.7)
   ctx.moveTo(x,y+r*.7);ctx.lineTo(x,y+r*1.8)
   ctx.stroke()
   ctx.restore()
}
export function slice(canvas,d,s,dark=false,print=false){
  const w=canvas.width,h=canvas.height,ctx=canvas.getContext("2d"),k=s.axis,[a,b]=axes[k],nx=d.shape[a],ny=d.shape[b];
  const base=print?1.65:Math.max(1,w/(canvas.clientWidth||w)),f=Math.round((print?15:12)*base);
  const fg=dark?"#c4dbe0":"#314f5a",bg=dark?"#21363f":"#f0f5f5";
  const left=f*3.65,right=f*1.52,up=f*.93,bottom=f*2.7;
  const scale=Math.min((w-left-right)/(nx*d.step[a]),(h-up-bottom)/(ny*d.step[b]));
  const dx=scale*d.step[a],dy=scale*d.step[b],rw=nx*dx,rh=ny*dy;
  const ox=(w+left-right-rw)/2,oy=(h+up-bottom-rh)/2;
  const pos=s.pos.slice(),max=Math.max(...d.range.map(Math.abs)),limit=s.full||max===0?max:Math.min(max,s.level*4);
  const dest=document.createElement("canvas");dest.width=nx;dest.height=ny;
  const buffer=dest.getContext("2d"),pic=buffer.createImageData(nx,ny);let clipped=0;
  for(let y=0;y<ny;y++){
    pos[b]=y;
    for(let x=0;x<nx;x++){
      pos[a]=x;
      const v=d.values[offset(d.shape,pos)],addr=((ny-1-y)*nx+x)*4;
      if(Math.abs(v)>limit)clipped++;
      valRGB(v,limit,pic.data,addr);pic.data[addr+3]=255
    }
  }
  buffer.putImageData(pic,0,0);
  ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
  ctx.imageSmoothingEnabled=false;ctx.drawImage(dest,ox,oy,rw,rh);
  ctx.strokeStyle=dark?"#7a989f":"#abc2c8";ctx.lineWidth=Math.max(1,base*.75);ctx.strokeRect(ox,oy,rw,rh);
  ctx.font="500 "+f+"px system-ui,sans-serif";ctx.fillStyle=fg;
  ctx.textAlign="center";ctx.textBaseline="middle";
  const ticks=(n,len)=>{if(len<f*4.8)return [0];return n>4&&len>f*11?[0,Math.floor(n/2),n-1]:[0,n-1]};
  for(const t of ticks(nx,rw))ctx.fillText(String(t+1),ox+dx*(t+.5),oy+rh+f*.85);
  ctx.fillText(axis[a]+" · 格号",ox+rw/2,h-f*.67);
  ctx.textAlign="right";
  for(const t of ticks(ny,rh))ctx.fillText(String(t+1),ox-f*.53,oy+dy*(ny-t-.5));
  ctx.save();ctx.textAlign="center";ctx.translate(f*.65,oy+rh/2);ctx.rotate(-Math.PI/2);ctx.fillText(axis[b]+" · 格号",0,0);ctx.restore();
  const location=pt=>[ox+dx*(pt[a]+.5),oy+dy*(ny-pt[b]-.5)];
  const [x,y]=location(s.pos);ctx.strokeStyle="#11283987";ctx.setLineDash([3*base,4*base]);ctx.lineWidth=base*.85;
  ctx.beginPath();ctx.moveTo(ox,y);ctx.lineTo(ox+rw,y);ctx.moveTo(x,oy);ctx.lineTo(x,oy+rh);ctx.stroke();ctx.setLineDash([]);
  pointMark(ctx,x,y,f*.49);
  const hit=(x,y,allowOutside=false)=>{
     if(!allowOutside&&(x<ox||x>=ox+rw||y<oy||y>=oy+rh))return null;
     const pt=s.pos.slice();
     pt[a]=ratio(Math.floor((x-ox)/dx),0,nx-1);pt[b]=ratio(ny-1-Math.floor((y-oy)/dy),0,ny-1);
     return pt
  };
  return {limit,clipped,hit,ox,oy,rw,rh,nx,ny}
}
export function overlay(canvas,d,s,paint,dark=false){
  const {project,r}=paint,w=canvas.width,h=canvas.height,ctx=canvas.getContext('2d');
  const ratio=w/(canvas.clientWidth||w/1.5),a=ratio*22,cx=ratio*38,cy=h-ratio*38;
  const [px,py]=project(physical(d,s.pos))
  const probeOutside=s.probe&&(px<0||px>=w||py<0||py>=h)
  if(s.probe&&!probeOutside)pointMark(ctx,px,py,ratio*6)
  ctx.save();ctx.lineCap="round";ctx.font="bold "+Math.round(10.8*ratio)+"px system-ui";ctx.textAlign="center";ctx.textBaseline="middle";
  for(const k of [0,1,2].sort((x,y)=>r[x+6]-r[y+6])){
     const x=r[k],y=-r[k+3],color=(dark?["#ff9c83","#7ee2b6","#91c4fe"]:["#b53a24","#008361","#235fbd"])[k];
     ctx.strokeStyle=color;ctx.fillStyle=color;ctx.lineWidth=ratio*1.85;
     ctx.beginPath();ctx.moveTo(cx,cy);ctx.lineTo(cx+x*a,cy+y*a);ctx.stroke();
     const X=cx+x*(a+ratio*8),Y=cy+y*(a+ratio*8);
     ctx.lineWidth=ratio*2;ctx.strokeStyle=dark?"#172931":"#f0f5f5";
     ctx.strokeText(axis[k],X,Y);ctx.fillText(axis[k],X,Y)
  }
  ctx.restore()
  return probeOutside
}

export const sourceName={
  example:'虚构教学场 · 未实算',pyscf:'项目实算 · PySCF',imported:'项目导入 · 用户声明',file:'外部 CUBE · 用户声明'
}
export const meaning={
  difference:'正负表示相对参考态的局部密度增减。不能据此判断净电荷转移或成键。',
  orbital:'正负表示轨道振幅的相位。整体符号可翻转，不能解释为电子得失。',
  density:'总电子密度非负。等值面形状不能直接给出原子电荷。'
}
export const planeLabel=s=>axes[s.axis].map(i=>axis[i]).join('')
export const layerLabel=(d,s)=>planeLabel(s)+' 截面 · '+axis[s.axis]+' 第 '+(1+s.pos[s.axis])+' 层 / '+d.shape[s.axis]
export function meshLabel(s,layers) {
  return ['正','负'].map((sign,i)=>{
    if(!(i?s.neg:s.posOn)) return ''
    const l=layers?.[i]
    return l?sign+'值面 '+l.count.toLocaleString('zh-CN')+' 个三角形':sign+'值面无交点'
  }).filter(Boolean).join(' · ')||'等值面已隐藏'
}

export function paintVolume(canvas,d,s,frame,dark=false) {
  const {width:w,height:h,rgba}=frame
  if(canvas.width!==w) canvas.width=w
  if(canvas.height!==h) canvas.height=h
  canvas.getContext('2d').putImageData(new ImageData(rgba,w,h),0,0)
  return overlay(canvas,d,s,pose(d,s.angle,s.tilt,s.zoom,w,h),dark)
}

// No file names, CUBE comments, project labels, tokens or free text.
// Bound transient string allocation even on a 512 × 512 slice.
export async function planeCSV(d,s,alive) {
  const [a,b]=axes[s.axis],p=s.pos.slice()
  const field=d.quantity+(d.quantity==='orbital'?'_bohr_pow_minus_1p5':'_e_per_bohr3')
  const chunks=['ix_1,iy_1,iz_1,x_angstrom,y_angstrom,z_angstrom,'+field+
    ',mrc_sha256,source_sha256,source,version,attribution\r\n']
  const suffix=[d.hash,d.sourceSHA,d.source,d.version,'MolWeave contributors https://github.com/JuuWaii/molweave'].join(',')
  let lines=[]
  for(let y=0;y<d.shape[b];y++){
    p[b]=y
    for(let x=0;x<d.shape[a];x++){
      p[a]=x
      lines.push([...p.map(i=>i+1),...physical(d,p),d.values[offset(d.shape,p)],suffix].join(','))
    }
    if(lines.length>=4096) {
      chunks.push(new Blob([lines.join('\r\n')+'\r\n']))
      lines=[]
      await new Promise(resolve=>setTimeout(resolve,0))
      if(!alive()) return null
    }
  }
  if(lines.length) chunks.push(lines.join('\r\n')+'\r\n')
  return alive()?new Blob(chunks,{type:'text/csv;charset=utf-8'}):null
}

// Local figure with the exact same worker frame, projection, layer and
// markers as the view. Rerender the unsmoothed slice for print.
export function picture(d,s,frame) {
  const panel=(w,h)=>{
    const c=document.createElement('canvas')
    c.width=w;c.height=h
    return c
  }
  const pic=panel(2000,1320),ctx=pic.getContext('2d')
  const left=panel(960,650),right=panel(870,650)
  const write=(text,x,y,size,weight=500,color='#274257',max=1888)=>{
    ctx.fillStyle=color
    ctx.font=weight+' '+size+'px system-ui,sans-serif'
    ctx.fillText(text,x,y,max)
  }
  ctx.fillStyle='#fff'
  ctx.fillRect(0,0,pic.width,pic.height)
  write('机理谱   /   '+sourceName[d.source],56,65,29,670,'#00665b')
  write(d.name+' · '+units(d),56,132,48,700)
  const label=frame.issue?'三维未绘制':meshLabel(s,frame.layers)
  write('阈值大小 '+round(s.level,8)+'    '+label,56,189,28,590,'#264050',965)
  write(layerLabel(d,s),1070,189,28,590)
  ctx.fillStyle='#f0f5f5'
  ctx.fillRect(56,215,960,650)
  let outside=false
  if(!frame.issue) {
    outside=paintVolume(left,d,s,frame)
    const fit=Math.min(960/left.width,650/left.height),w=left.width*fit,h=left.height*fit
    ctx.drawImage(left,56+(960-w)/2,215+(650-h)/2,w,h)
  } else write('三维未绘制，右图仍为本层实际样值。',175,540,32)
  const plane=slice(right,d,s,false,true)
  ctx.drawImage(right,1070,215)
  write('格点 ('+s.pos.map(n=>n+1).join(', ')+')   ·   '+d.values[offset(d.shape,s.pos)]+' '+units(d),56,921,30,670,'#112e40',980)
  const lo=d.quantity==='density'?0:-plane.limit,hi=plane.limit
  const gradient=ctx.createLinearGradient(1250,0,1740,0)
  gradient.addColorStop(0,rgb(valRGB(lo,hi)))
  if(lo<0)gradient.addColorStop(.5,rgb(valRGB(0,hi)))
  gradient.addColorStop(1,rgb(valRGB(hi,hi)))
  ctx.fillStyle=gradient
  ctx.fillRect(1250,900,490,19)
  write(round(lo),1070,921,25,560,'#274257',162)
  write(round(hi),1762,921,25,560,'#274257',164)
  write('格点位置 ('+physical(d,s.pos).map(x=>round(x,10)).join(', ')+') Å   ·   截面 '+plane.clipped+' 格超出色标，仅颜色饱和。',56,975,26)
  const limits=[frame.clipped?'投影超出画框':'',frame.layers?.some(l=>l?.edge)?'表面触及盒边':''].filter(Boolean)
  const signs=d.quantity==='density'?'橙色为正':'橙正蓝负'
  write([signs,'等值面为线性插值，截面取 MRC 单精度样点',...limits,meaning[d.quantity]].join('。').replace('。。','。'),56,1028,26)
  write('视角 '+round(s.angle)+'° / '+round(s.tilt)+'°  ·  缩放 '+Math.round(s.zoom*100)+'%  ·  '+
    (s.atoms?'原子仅作位置参照，无连线':'原子隐藏')+(outside?'  ·  格点投影在画框外':s.probe?'  ·  圆标为格点投影':'  ·  三维格点标记隐藏')+'。分享前请核实授权。',56,1080,25)
  write('MRC SHA-256      '+d.hash,56,1140,23)
  write('原件 SHA-256      '+d.sourceSHA,56,1182,23)
  write('机理谱 MolWeave '+d.version+'  ·  https://github.com/JuuWaii/molweave  ·  © 2026 MolWeave contributors',56,1243,24,600,'#00665b')
  write('下载、使用、修改和分发须保留原项目来源与许可。商业使用须另获书面许可。',56,1284,23,500,'#00665b')
  return new Promise(resolve=>pic.toBlob(resolve,'image/png'))
}
