// Original-frame neighborhood. Geometry is validated before drawing. The
// static file is rebuilt from these numbers, never from the document or HTML.
import { esc } from './ui.js'

const point=v=>Array.isArray(v)&&v.length===3&&v.every(x=>Number.isFinite(x)&&Math.abs(x)<=1e5)
const distance=x=>Number.isFinite(x)&&x>=0
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const population=(x,n)=>Number.isInteger(x)&&x>=0&&x<=n
const statusOf=(now,prev,limit)=>now<=limit?
  (prev===null?'initial':prev<=limit?'retained':'entered'):(prev!==null&&prev<=limit?'left':'outside')

export function checkedStructure(s,q,d,st) {
  const k=q.cutoff_index-1,f=d.frames[q.frame-1],prev=d.frames[q.frame-2],n=d.candidate_count
  if(!s||!f||!Number.isInteger(k)||k<0||k>=d.cutoffs.length||
    !['plan_id','system_id','run_id','trajectory_sha256','preview_id','center','element','cutoffs'].every(
      key=>equal(s[key],q[key])&&equal(s[key],d[key]))||
    s.frame!==q.frame||s.cutoff_index!==q.cutoff_index||s.cutoff!==d.cutoffs[k]||s.focus_atom!==(q.focus_atom??null)||
    s.center_element!==d.center_element||s.center_element!==st.atoms[s.center-1]?.element||!point(s.center_xyz)||
    s.candidate_count!==n||s.count!==f.counts[k]||s.previous_frame!==(prev?.frame??null)||
    s.previous_count!==(prev?.counts[k]??null)||s.limit!==48||!Array.isArray(s.atoms)||
    s.atoms.length!==Math.min(n,s.limit)||s.omitted!==n-s.atoms.length||
    !Array.isArray(s.warnings)||!s.warnings.every(w=>typeof w==='string')) return false
  const {count,entered,left,retained,previous_count:before}=s
  if(prev) {
    if(![entered,left,retained].every(x=>population(x,n))||entered+retained!==count||
      left+retained!==before||count+left>n||(entered+left>0)!==f.changed[k]) return false
  } else if([entered,left,retained].some(x=>x!==null)) return false
  const remaining={initial:prev?0:count,entered:entered??0,retained:retained??0,left:left??0,outside:n-count-(left??0)}
  const seen=new Set()
  for(const [i,a] of s.atoms.entries()) {
    const b=s.atoms[i-1]
    if(!a||!Number.isInteger(a.atom)||a.atom===q.center||st.atoms[a.atom-1]?.element!==q.element||
      seen.has(a.atom)||!point(a.xyz)||!distance(a.distance)||
      (prev?!distance(a.previous_distance):a.previous_distance!==null)||
      (prev&&a.atom===prev.nearest_atom&&a.previous_distance!==prev.nearest_distance)||
      (b&&(a.distance<b.distance||a.distance===b.distance&&a.atom<b.atom))||
      a.status!==statusOf(a.distance,a.previous_distance,s.cutoff)||--remaining[a.status]<0) return false
    // This tolerance is only for the consistency of the coordinates and
    // math.dist across runtimes. Membership always uses the unrounded <=.
    const length=Math.hypot(...a.xyz.map((v,j)=>v-s.center_xyz[j]))
    if(Math.abs(length-a.distance)>Math.max(Number.MIN_VALUE,Number.EPSILON*8*a.distance)) return false
    seen.add(a.atom)
  }
  const nearest=s.atoms[0]
  return nearest?.atom===f.nearest_atom&&nearest.distance===f.nearest_distance&&
    (s.focus_atom===null||seen.has(s.focus_atom))&&
    Object.values(remaining).reduce((x,y)=>x+y,0)===s.omitted
}

export const atomStyles={
  center:{label:'中心',symbol:'◎',glow:'#dec7ff',mid:'#9665dd',edge:'#532692'},
  initial:{label:'初始在内',symbol:'●',glow:'#9ad9ff',mid:'#327fc2',edge:'#154f87'},
  retained:{label:'仍在内',symbol:'=',glow:'#a4dfff',mid:'#3689c5',edge:'#18538f'},
  entered:{label:'进入',symbol:'+',glow:'#8df7d7',mid:'#0caa8a',edge:'#006453'},
  left:{label:'离开',symbol:'−',glow:'#ffddae',mid:'#df7d32',edge:'#9c4016'},
  outside:{label:'范围外',symbol:'○',glow:'#fbffff',mid:'#c6d4dd',edge:'#5e7381'}
}
export const legend=s=>s.frame===1?['center','initial','outside']:['center','retained','entered','left','outside']
export const detailAtom=s=>s.atoms.find(a=>a.atom===s.focus_atom)||s.atoms[0]
export const cameraStart=()=>({yaw:32,pitch:21})
const fmt=n=>+n.toFixed(3)
const radians=a=>a*Math.PI/180
const font="'PingFang SC','Microsoft YaHei','Noto Sans CJK SC',sans-serif"
const text=(x,y,value,size=16,color='#193644',bold=500,anchor='start')=>
  `<text x="${fmt(x)}" y="${fmt(y)}" font-size="${size}" fill="${color}" font-weight="${bold}" text-anchor="${anchor}">${esc(value)}</text>`

const defs=`<defs>${Object.entries(atomStyles).map(([key,c])=>`<radialGradient id="mw-near-${key}" cx=".31" cy=".25" r=".78">
  <stop offset="0" stop-color="${c.glow}"/><stop offset=".53" stop-color="${c.mid}"/><stop offset="1" stop-color="${c.edge}"/>
</radialGradient>`).join('')}</defs>`

function rotate([x,y,z],camera) {
  const yaw=radians(camera.yaw),pitch=radians(camera.pitch)
  const a=x*Math.cos(yaw)+z*Math.sin(yaw),b=-x*Math.sin(yaw)+z*Math.cos(yaw)
  return [a,b*Math.sin(pitch)-y*Math.cos(pitch),y*Math.sin(pitch)+b*Math.cos(pitch)]
}

export function projectedAtoms(s,camera) {
  const scale=s.atoms.at(-1).distance||1
  const dense=s.atoms.length>14,bump=camera.compact?3:0
  const center={x:280,y:195,z:0,id:s.center,status:'center',label:s.center_element+s.center,r:21+bump}
  return [center,...s.atoms.map(a=>{
    // Divide before scaling. Even very small, nonzero distances must not
    // produce an unbounded scale or lose a boundary to display rounding.
    const p=a.xyz.map((v,i)=>(v-s.center_xyz[i])/scale)
    const [x,y,z]=rotate(p,camera)
    const focus=a.atom===s.focus_atom
    const r=focus?18+bump:a.status==='outside'?(dense?6:12+bump):dense?10:17+bump
    return {x:280+153*x,y:195+153*y,z,id:a.atom,status:a.status,label:s.element+a.atom,r,focus}
  })]
}

function glyph(status,x,y,r) {
  const color=atomStyles[status].edge
  const stroke=status==='outside'?color:'#fff'
  const line=`stroke="${stroke}" stroke-width="${r>12?2.6:1.8}" stroke-linecap="round"`
  const h=r*.41
  const shape=({
    entered:`<path d="M-${h} 0H${h}M0 -${h}V${h}" ${line}/>`,
    left:`<path d="M-${h} 0H${h}" ${line}/>`,
    retained:`<path d="M-${h} -${h/2}H${h}M-${h} ${h/2}H${h}" ${line}/>`,
    center:`<circle r="${h*1.15}" fill="none" ${line}/><circle r="${h*.38}" fill="#fff"/>`,
    initial:`<circle r="${h*.72}" fill="#fff"/>`,
    outside:`<circle r="${h}" fill="none" ${line}/>`
  })[status]
  return `<g transform="translate(${fmt(x)} ${fmt(y)})"><circle r="${r}" fill="url(#mw-near-${status})" stroke="${color}"/>${shape}</g>`
}

// Reserve space for the axis key and avoid both atom disks and existing
// labels. Center and focus get first choice, even in a dense projection.
function positionLabels(points,compact) {
  const rank=p=>p.status==='center'?0:p.focus?1:['entered','left'].includes(p.status)?2:p.status==='outside'?4:3
  const placed=[]
  for(const p of [...points].sort((a,b)=>rank(a)-rank(b))) {
    if(placed.length>=12) break
    const w=12+p.label.length*(compact?15:11.6),h=compact?31:27
    const angle=Math.atan2(p.y-195,p.x-280)
    const options=[]
    for(const gap of [7,27,54,95,137]) {
      for(const offset of [0,1,-1,2,-2,3,-3,4]) {
        const t=angle+offset*Math.PI/4
        const x=p.x+Math.cos(t)*(p.r+gap+w/2),y=p.y+Math.sin(t)*(p.r+gap+h/2)
        if(x<w/2+5||x>555-w/2||y<h/2+5||y>385-h/2||x<102+w/2&&y>292-h/2||
          placed.some(a=>Math.abs(x-a.x)<(a.w+w)/2+5&&Math.abs(y-a.y)<h+4)) continue
        const conflicts=points.filter(o=>Math.hypot(Math.max(0,Math.abs(o.x-x)-w/2),
          Math.max(0,Math.abs(o.y-y)-h/2))<o.r+3).length
        if(!conflicts||rank(p)<2) options.push({x,y,w,h,p,gap,cost:conflicts*200+gap+Math.abs(offset)})
      }
      if(options.some(a=>a.cost<200)||rank(p)>=2&&gap>=54) break
    }
    if(options.length) placed.push(options.sort((a,b)=>a.cost-b.cost)[0])
  }
  return placed
}

function axes(camera) {
  return ['X','Y','Z'].map((letter,i)=>{
    const [x,y]=rotate([0,1,2].map(k=>Number(i===k)),camera)
    const color=['#b75e49','#0c806d','#3970ae'][i]
    return `<path d="M51 341l${fmt(x*28)} ${fmt(y*28)}" stroke="${color}" stroke-width="2"/>`+
      text(51+39*x,346+39*y,letter,14,color,650,'middle')
  }).join('')
}

export function diagram(s,camera,interactive=false) {
  const points=projectedAtoms(s,camera),labels=positionLabels(points,camera.compact)
  const focus=points.find(p=>p.focus)
  const id=p=>interactive?` data-near-atom="${p.id}"`:''
  const bodies=[...points].sort((a,b)=>a.z-b.z).map(p=>
    `<g${id(p)}>${glyph(p.status,p.x,p.y,p.r)}</g>`).join('')
  const ring=p=>`<circle cx="${fmt(p.x)}" cy="${fmt(p.y)}" r="${p.r+4}" fill="none" stroke="${atomStyles[p.status].edge}"
    stroke-width="2" stroke-dasharray="${p.focus?'4 3':'2 2'}"/>`
  const line=(p,x,y,color,dash='')=>`<line x1="${fmt(p.x)}" y1="${fmt(p.y)}" x2="${fmt(x)}" y2="${fmt(y)}"
    stroke="${color}" stroke-width="1.3" stroke-dasharray="${dash||'none'}"/>`
  const connectors=labels.filter(a=>a.gap>7).map(a=>line(a.p,a.x,a.y,'#99aeb9')).join('')
  const names=labels.map(({x,y,w,h,p})=>`<g${id(p)}>
    <rect x="${fmt(x-w/2)}" y="${fmt(y-h/2)}" width="${fmt(w)}" height="${h}" rx="6" fill="#ffffff" fill-opacity=".94" stroke="#d4e1e5"/>
    ${text(x,y+(camera.compact?8:6),p.label,camera.compact?24:19,atomStyles[p.status].edge,650,'middle')}</g>`).join('')
  const markup=`<svg xmlns="http://www.w3.org/2000/svg" width="560" height="390" viewBox="0 0 560 390" font-family="${font}">
    ${defs}<rect width="560" height="390" fill="#f7fafb" rx="12"/>
    ${axes(camera)}${connectors}${focus?line(points[0],focus.x,focus.y,'#547687','5 5'):''}
    ${bodies}${ring(points[0])}${focus?ring(focus):''}${names}</svg>`
  return {markup,unlabeled:points.length-labels.length}
}

export const comparisonText=s=>s.frame===1?'首帧，无前帧':
  `与原帧 ${s.previous_frame} 相比 · 进入 ${s.entered}，离开 ${s.left}，仍在内 ${s.retained}`
export const viewText=({yaw,pitch})=>`方位 ${fmt(yaw)}° · 俯仰 ${fmt(pitch)}°`

// The export contains only the displayed candidates, aggregate counts,
// view parameters and attribution. No source markup, XYZ, paths or tokens.
export function structureSVG(s,camera,boot) {
  const source='https://github.com/JuuWaii/molweave'
  const credit=boot.attribution?.copyright
  if(typeof boot.version!=='string'||!/^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(boot.version)||
    boot.attribution?.source!==source||typeof credit!=='string'||!/^Copyright \(c\) 20\d{2} MolWeave contributors$/.test(credit)) throw Error('无法核对软件版本和来源。')
  const {markup,unlabeled}=diagram(s,camera),a=detailAtom(s),style=atomStyles[a.status]
  const width=1400,rows=Math.ceil(s.atoms.length/2),foot=750+rows*36,height=foot+181
  const dark='#133441',teal='#006859',muted='#455f6d'
  const rule=y=>`<path d="M40 ${y}H1360" stroke="#d2e2e5" stroke-width="2"/>`
  const key=legend(s).map((kind,i)=>{
    const x=830+(i%3)*170,y=463+Math.floor(i/3)*46
    return glyph(kind,x,y,14)+text(x+24,y+6,atomStyles[kind].label,20)
  }).join('')
  const head=(s.atoms.length===1?[40]:[40,714]).map(x=>text(x,726,'原子',17,muted)+text(x+99,726,'状态',17,muted)+
    text(x+206,726,'前帧距离 / Å',17,muted)+text(x+439,726,'当前距离 / Å',17,muted)).join('')
  const table=s.atoms.map((atom,i)=>{
    const x=i<rows?40:714,y=763+(i%rows)*36,kind=atomStyles[atom.status]
    return text(x,y,s.element+atom.atom,18,dark,650)+text(x+99,y,kind.label,17,kind.edge,650)+
      text(x+206,y,atom.previous_distance??'—',16)+text(x+439,y,atom.distance,16)
  }).join('')
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" font-family="${font}">
    <title>原帧 ${s.frame} · ${esc(s.center_element)}${s.center} 周围的 ${esc(s.element)} 近邻</title>
    <rect width="100%" height="100%" fill="#fff"/>
    ${text(40,56,`原帧 ${s.frame}   /   ${s.center_element}${s.center} 周围的 ${s.element} 近邻`,33,dark,700)}
    ${text(1360,54,'MolWeave  机理谱',27,teal,650,'end')}${rule(83)}
    <g transform="translate(40 112) scale(1.3)">${markup}</g>
    ${text(810,141,`截断距离 ≤ ${s.cutoff} Å`,24,teal,650)}
    ${text(810,202,`近邻 ${s.count} 个`,36,dark,700)}
    ${text(810,246,comparisonText(s),s.candidate_count>999?17:20)}
    ${text(810,294,`候选 ${s.candidate_count} 个 · 图中 ${s.atoms.length} 个 · 省略 ${s.omitted} 个`,20,muted)}
    ${text(810,346,`${s.focus_atom?'指定':'最近'}候选   ${s.element}${a.atom}   /   ${style.label}`,23,style.edge,650)}
    ${text(810,386,`到中心距离   ${a.distance} Å`,21)}
    ${key}
    ${text(810,563,viewText(camera),18,muted)}
    ${text(810,599,unlabeled?`省略 ${unlabeled} 个编号，绘制的候选均列于下表。`:'绘制的候选均列于下表。',18,muted)}
    ${text(40,666,'原始 XYZ · 当前帧正交投影。离开范围的原子按本帧位置绘制。标记大小与投影间距不能用于测距或判断成键。',20,muted)}
    ${rule(690)}${head}${table}${rule(foot+1)}
    ${text(40,foot+36,'近邻按未舍入的三维距离判定，计数含未绘候选。仅非周期几何统计，帧序不代表时间。',18,muted)}
    ${text(40,foot+73,`原始 XYZ   SHA-256   ${s.trajectory_sha256}`,17,muted)}
    ${text(40,foot+111,`MolWeave 机理谱 ${boot.version}   ·   ${credit}   ·   ${source}`,18,teal,650)}
    ${text(40,foot+147,'非商业免费，商用须事先另获书面许可。下载、使用、修改和分发均须保留来源。',17,muted)}
  </svg>`
}

export async function structureImage(svg,format) {
  const vector=new Blob([svg],{type:'image/svg+xml;charset=utf-8'})
  if(format==='svg') return vector
  if(format!=='png') throw Error('请选择 SVG 或 PNG。')
  const url=URL.createObjectURL(vector)
  try {
    const img=new Image()
    img.src=url
    await img.decode()
    const canvas=document.createElement('canvas')
    canvas.width=img.naturalWidth*2
    canvas.height=img.naturalHeight*2
    const ctx=canvas.getContext('2d')
    if(!ctx||canvas.width!==2800||canvas.height>4000) throw Error('浏览器无法生成图片。')
    ctx.drawImage(img,0,0,canvas.width,canvas.height)
    const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'))
    if(!blob?.size) throw Error('浏览器无法生成图片。')
    return blob
  } finally {URL.revokeObjectURL(url)}
}
