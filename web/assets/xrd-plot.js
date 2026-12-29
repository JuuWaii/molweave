// One horizontal coordinate per angular group. Geometry is categorical:
// equal marks for candidates, a separate cancellation lane, no y scale.
const clamp=(x,lo,hi)=>Math.min(hi,Math.max(lo,x))
export const rounded=(x,n=7)=>x==null?'—':String(Number(x.toPrecision(n)))
export const hkl=r=>'('+r.hkl.join(' ')+')'
export const kind={candidate:'候选',cancelled:'相消',weak:'弱项',weighted:'有权重'}
export function parseHKL(raw) {
  let s=raw.trim().replaceAll('−','-')
  if(s.startsWith('(')&&s.endsWith(')')) s=s.slice(1,-1).trim()
  const parts=/^(?:[+-]?\d){3}$/.test(s)?s.match(/[+-]?\d/g):s.split(/\s*[,，]\s*|\s+/)
  if(parts.length!==3||!parts.every(v=>/^[+-]?\d{1,6}$/.test(v))) return null
  return parts.map(Number)
}

// Use a real member for the label. Prefer the customary nonnegative,
// descending indices when they exist; never infer a family by symmetry.
export function peakGroups(v) {
  let offset=0
  return v.peaks.map(p=>{
    const rows=v.reflections.slice(offset,offset+p.multiplicity)
    offset+=p.multiplicity
    const visible=p.status==='cancelled'?rows:rows.filter(r=>!r.cancelled)
    const lead=visible.find(({hkl:[a,b,c]})=>a>=b&&b>=c&&c>=0)||
      visible.find(r=>r.hkl.every(i=>i>=0))||visible[0]
    return {...p,rows,lead}
  })
}

export function layout(v,groups,current,zoom,width) {
  const scale=v.mode==='it92'&&groups.some(p=>p.relative!=null&&p.status!=='cancelled')
  const left=scale?37:18,right=width-18,base=scale?152:92,top=32,cross=base+21
  let min=v.two_theta_min,max=v.two_theta_max
  if(zoom&&groups.length>1) {
    const angle=groups[current-1].two_theta
    const span=Math.min(max-min,Math.max(angle-groups[Math.max(0,current-4)].two_theta,
      groups[Math.min(groups.length-1,current+2)].two_theta-angle)*2.4,(max-min)*0.015)
    const half=Math.min(span/2,(max-min)/6)
    min=Math.max(min,angle-half)
    max=Math.min(max,angle+half)
  }
  const x=angle=>left+(angle-min)/(max-min)*(right-left)
  const points=[]
  for(const g of groups) {
    if(g.two_theta<min||g.two_theta>max) continue
    const cancelled=g.status==='cancelled'
    const y=cancelled?cross:scale?base-(base-top)*g.relative/100:top
    points.push({g,x:x(g.two_theta),y,cancelled})
  }
  // Draw ticks at their labelled value, not an arbitrary division whose
  // rounded caption can shift a peak by a fraction of a degree.
  const ticks=[],raw=(max-min)/Math.max(2,Math.floor((right-left)/64))
  const unit=10**Math.floor(Math.log10(raw))
  const step=unit*[1,2,2.5,5,10].find(n=>n*unit>=raw)
  const digits=clamp(1-Math.floor(Math.log10(step)),0,12)
  for(let i=0;i<40;i++) {
    const value=Number(((Math.ceil(min/step)+i)*step).toFixed(digits))
    if(!Number.isFinite(value)||value>max) break
    const pos=x(value),label=String(value)
    if(value>=min&&(!ticks.length||pos-ticks.at(-1).x>=Math.max(45,label.length*8+8)))
      ticks.push({x:pos,label})
  }
  if(ticks.length<2) {
    // A small phone may fit only one round-number division. Always show
    // both edges then, including in the local magnification view.
    const edge=value=>String(Number(value.toFixed(Math.min(12,digits+3))))
    ticks.splice(0,ticks.length,{x:left,label:edge(min)},{x:right,label:edge(max)})
    if(right-left>=196&&Math.max(...ticks.map(t=>t.label.length))<8)
      ticks.splice(1,0,{x:(left+right)/2,label:edge((min+max)/2)})
  }
  return {points,ticks,left,right,base,top,cross,scale,width,height:cross+48}
}

export function nearestPeak(model,x,y) {
  // Favor the pointed row in dense regions, then the nearest true angle.
  let best,score=Infinity
  for(const p of model.points) {
    const penalty=(y>model.base+10&&y<model.cross+12?!p.g.cancelled_count:p.cancelled)?9:0
    const d=Math.abs(x-p.x)+penalty
    if(d<score) {score=d;best=p.g.index}
  }
  return best
}

function draw(model,current,reflection) {
  const {points,ticks,left,right,base,top,cross,scale,width,height}=model
  const selected=points.find(p=>p.g.index===current)
  const levels=scale?[0,50,100]:[]
  const title='#'+current+'  '+hkl(reflection)
  const guide=`<line x1="${left}" y1="${base}" x2="${right}" y2="${base}" class="xr-axis"/>
    ${levels.map(l=>{
      const y=base-(base-top)*l/100
      return `<path d="M${left} ${y}H${right}" class="xr-axis" stroke-dasharray="4 4"/>
        <text x="${left-8}" y="${y+4}" text-anchor="end">${l}</text>`
    }).join('')}
    ${ticks.map((t,i)=>`<path class="xr-axis" d="M${t.x} ${top}V${cross+8}"/>
      <text x="${t.x}" y="${cross+24}" text-anchor="${!i?'start':i===ticks.length-1?'end':'middle'}">${t.label}</text>`).join('')}
    <text x="${(left+right)/2}" y="${height-4}" text-anchor="middle">2θ (°)</text>`
  // Batch the tick paths for large, skewed cells. Keep exact coordinates
  // even for weak weights below a pixel. The symbol is not part of the bar.
  const bars=[],extinct=[],weak=[]
  for(const p of points) {
    if(p.g.cancelled_count) extinct.push(`M${p.x-3} ${cross-3}l6 6m-6 0l6 -6`)
    if(!p.cancelled) {
      bars.push(`M${p.x} ${base}V${p.y}`)
      if(scale&&p.g.status==='weak') weak.push(`M${p.x} ${base+3}l3 3 -3 3 -3 -3Z`)
    }
  }
  const x=selected.x,y=reflection.cancelled?cross:selected.y
  return `<svg aria-hidden="true" width="100%" height="${height}" viewBox="0 0 ${width} ${height}">
    ${guide}
    <path d="M${x} 24V${cross+7}" stroke-width="12" stroke="var(--teal)" opacity=".12"/>
    <path class="xr-bars" d="${bars.join('')}" stroke-width="${points.length>width/6?1.2:2.6}"/>
    <path class="xr-cross" d="${extinct.join('')}"/><path class="xr-weak" d="${weak.join('')}"/>
    <path d="M${x} 22V${y}" stroke="var(--ink)" stroke-dasharray="3 3"/>
    <circle cx="${x}" cy="${y}" r="5" fill="var(--paper)" stroke="var(--ink)" stroke-width="2"/>
    <text class="xr-mark" text-anchor="middle" x="${clamp(x,Math.min(84,width/2),Math.max(width/2,width-84))}" y="15">${title}</text>
    </svg>`
}

export function mountPlot(host,v,groups,select) {
  let current,reflection,zoom=false,model
  function paint() {
    if(!current||!host.isConnected) return
    model=layout(v,groups,current,zoom,Math.max(180,host.clientWidth))
    host.innerHTML=draw(model,current,reflection)
    const g=groups[current-1]
    host.setAttribute('aria-valuenow',current)
    host.setAttribute('aria-valuetext',`第 ${current} 组，${hkl(reflection)}，2θ ${rounded(g.two_theta,10)} 度，${kind[g.status]}`+
      (g.relative==null?'':'，相对权重 '+rounded(g.relative)))
  }
  host.onkeydown=e=>{
    const keys={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1,PageUp:10,PageDown:-10,Home:-groups.length,End:groups.length}
    if(!Object.hasOwn(keys,e.key)) return
    e.preventDefault()
    select(clamp(current+keys[e.key],1,groups.length))
  }
  host.onclick=e=>{
    if(!model) return
    const box=host.getBoundingClientRect()
    host.focus({preventScroll:true})
    const y=e.clientY-box.top
    const id=nearestPeak(model,(e.clientX-box.left)*model.width/box.width,y)
    const r=y>model.base+10&&y<model.cross+12?groups[id-1].rows.find(row=>row.cancelled):null
    select(id,r)
  }
  const observer=new ResizeObserver(paint)
  observer.observe(host)
  return {update(index,r,magnify){current=index;reflection=r;zoom=magnify;paint()},destroy(){observer.disconnect()}}
}
