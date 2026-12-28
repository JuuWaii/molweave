import {$,$$} from './ui.js'
import {check,history,verifyInput,fieldController} from './pyscf-task.js'
import {sha} from './precision.js'
import {supportedFrom} from './releases.js'
import {preview,viewer,summary} from './esp-view.js'
import {createView,palette,closestAtom,paintSurface,pick,saveImage,locate,orient,rotate,fixed,potential,unit,axisLabels} from './esp-plot.js'

const keys=['run_id','status','created_at','system_id','plan_id','method','basis','minimum_au','maximum_au','point_count']
const integer=Number.isSafeInteger,finite=Number.isFinite
const inside=(i,n)=>integer(i)&&i>=0&&i<n

// The server reconstructs the scientific fields. Verify the displayed point
// numbering, grid geometry, extrema and clipping counts against that record.
export function verifyPoints(v) {
  const n=v.point_count,g=v.grid
  check(integer(n)&&n>=6&&n<=3*48*49**2&&inside(v.minimum_index,n)&&inside(v.maximum_index,n)&&
    Array.isArray(v.points)&&v.points.length===n&&Array.isArray(v.edges)&&v.edges.length===n)
  let below=0,above=0,lo=Infinity,hi=-Infinity,previous=-1
  for(let i=0;i<n;i++) {
    const p=v.points[i],edge=v.edges[i]
    check(Array.isArray(p)&&p.length===4&&p.every(finite)&&Array.isArray(edge)&&edge.length===5)
    const [a,x,y,z,t]=edge
    check(inside(a,3)&&finite(t)&&t>=0&&t<=1)
    for(let k=0;k<3;k++) {
      const index=edge[k+1]
      check(inside(index,k===a?48:49)&&
        Math.abs(g.origin_angstrom[k]+(index+(k===a?t:0))*g.step_angstrom[k]-p[k])<1e-8)
    }
    const key=((a*49+x)*49+y)*49+z
    check(key>previous) // X/Y/Z followed by i,j,k, as in surface.csv.
    previous=key
    lo=Math.min(lo,p[3])
    hi=Math.max(hi,p[3])
    if(p[3]<-v.color_limit) below++
    if(p[3]>v.color_limit) above++
  }
  check(lo===v.minimum_au&&hi===v.maximum_au&&v.points[v.minimum_index][3]===lo&&
    v.points[v.maximum_index][3]===hi&&below===v.below_scale&&above===v.above_scale)
}
export async function verifyESP(p,v,run) {
  await verifyInput(p,v,run,5.5)
  check(v.schema==='molweave.esp.v1'&&v.task==='esp'&&v.unit==='Angstrom'&&
    integer(v.basis_functions)&&v.basis_functions>=v.electrons/2&&v.size===49&&v.margin_bohr===5.5&&
    v.isovalue===.001&&v.color_limit===.05&&v.density_unit==='e/bohr^3'&&v.potential_unit===unit&&
    finite(v.bohr_angstrom)&&Math.abs(v.bohr_angstrom-.52917721092)<1e-8)
  const g=v.grid
  for(let k=0;k<3;k++) {
    const start=g.origin_angstrom[k],step=g.step_angstrom[k],coords=v.atoms.map(a=>a.xyz_angstrom[k])
    // The non-singular origin belongs to the calculation. Do not re-center it.
    check(Math.abs(48*step-(Math.max(...coords)-Math.min(...coords)+11*v.bohr_angstrom))<1e-7&&
      Math.abs(Math.min(...coords)-start-5.5*v.bohr_angstrom)<step)
  }
  // The server offsets the X lattice explicitly to keep all nuclei off-grid.
  for(const a of v.atoms) {
    const x=a.xyz_angstrom[0]-g.origin_angstrom[0]
    check(Math.abs(x-Math.round(x/g.step_angstrom[0])*g.step_angstrom[0])>.003*v.bohr_angstrom-1e-10)
  }
  if(!run) return
  const h=history(p,run,'esp')
  check(keys.every(k=>v[k]===h[k])&&supportedFrom('0.58.0').includes(v.producer_version)&&
    sha(v.cube_sha256?.['density.cube'])&&sha(v.cube_sha256?.['potential.cube'])&&
    v.cube_sha256['density.cube']!==v.cube_sha256['potential.cube']&&
    v.versions?.pyscf===v.pyscf_version&&finite(v.energy_hartree)&&finite(v.trace_ds)&&
    Math.abs(v.trace_ds-v.electrons)<1e-5&&integer(v.iterations)&&v.iterations>=1&&v.iterations<=v.max_cycle&&
    finite(v.boundary_max_density)&&v.boundary_max_density>=0&&v.boundary_max_density<v.isovalue&&
    Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string'))
  verifyPoints(v)
}

function plot(s) {
  const frame=paintSurface($('#esp-map'),s)
  if(!frame) return
  s.frame=frame
  const v=s.data,i=s.selected,p=v.points[i],edge=v.edges[i],{atom,distance}=closestAtom(s)
  const name=atom.element+atom.index,pos=p.slice(0,3)
  const selected=p[3]===v.minimum_au&&p[3]===v.maximum_au?'最小与最大值':
    p[3]===v.minimum_au?'采样最小值':p[3]===v.maximum_au?'采样最大值':'选中点'
  const saturated=Math.abs(p[3])>s.limit?' · 颜色饱和':''
  $('#esp-index').value=i+1
  $('[data-act=espPrev]').disabled=i===0
  $('[data-act=espNext]').disabled=i===v.point_count-1
  for(const b of $$('[data-act=espPlane]')) b.setAttribute('aria-pressed',String(s.plane===b.dataset.view))
  for(const b of $$('[data-act=espPeak]')) b.setAttribute('aria-pressed',String(i===Number(b.dataset.point)))
  const reading=$('#esp-reading')
  if(reading.dataset.index!==String(i)) {
    $('.esp-mobile-value').textContent=`圈选 #${i+1}　${potential(p[3])} ${unit}`
    reading.dataset.index=i
    reading.innerHTML=`<small>${selected} #${i+1} / ${v.point_count}${saturated}</small>
      <strong>${potential(p[3])} ${unit}</strong>
      <span>XYZ（Å）　${pos.map(fixed).join(' , ')}</span>
      <span>最近原子核 ${name}　${fixed(distance)} Å</span>`
  }
  $('#esp-overlap').textContent=(frame.hidden?'圈选点被遮挡，试试「朝前」或拖动旋转。':'圆圈标出所选点。')+
    (frame.skipped?'为免重叠，已隐去 '+frame.skipped+' 个原子标签。':'')
  $('#esp-exact').innerHTML=`<p>#${i+1} · V = ${p[3]} ${unit} · XYZ（Å）　${pos.join(' , ')}</p>
    <p>${axisLabels[edge[0]]} 方向格边 · 起点格号（0 起）${edge.slice(1,4).join(' , ')} · 交点比例 ${edge[4]}</p>
    <p>当前投影朝向观察者的单位向量　${s.basis[2].map(fixed).join(' , ')}</p>`
}
function connect(c,ready) {
  const s=c.view,canvas=$('#esp-map'),index=$('#esp-index')
  let pointer,request=0
  const paint=()=>{
    if(!request) request=requestAnimationFrame(()=>{request=0;if(ready(c)) plot(s)})
  }
  const point=i=>{s.selected=Math.min(s.points.length-1,Math.max(0,i))}
  index.onchange=()=>{
    if(!ready(c)) return
    if(index.validity.valid&&inside(index.valueAsNumber-1,s.points.length)) point(index.valueAsNumber-1)
    else {index.value=s.selected+1;$('#esp-overlap').textContent='请输入 1 至 '+s.points.length+' 的点号。';return}
    plot(s)
  }
  index.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();index.onchange()}}
  if(s.data.charge) $('#esp-wide-scale').onchange=e=>{
    if(!ready(c)) return
    palette(s,e.target.checked)
    $('#esp-low').textContent='−'+s.limit.toFixed(2)+'　负势'
    $('#esp-high').textContent='正势　+'+s.limit.toFixed(2)
    $('#esp-summary').textContent=summary(s.data,s.below,s.above)
    delete $('#esp-reading').dataset.index
    plot(s)
  }
  $('#esp-labels').onchange=e=>{if(ready(c)){s.labels=e.target.checked;plot(s)}}
  $('#esp-fine').onchange=e=>{if(ready(c)){s.fine=e.target.checked;plot(s)}}
  canvas.onkeydown=e=>{
    if(e.ctrlKey||e.metaKey||e.altKey||!ready(c)) return
    const d=e.shiftKey?2:12
    switch(e.key) {
      case 'ArrowLeft': rotate(s,-d,0);break
      case 'ArrowRight': rotate(s,d,0);break
      case 'ArrowUp': rotate(s,0,d);break
      case 'ArrowDown': rotate(s,0,-d);break
      case 'PageUp': point(s.selected-1);break
      case 'PageDown': point(s.selected+1);break
      case 'Home': orient(s,'iso');break
      default:return
    }
    e.preventDefault()
    paint()
  }
  canvas.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary||!ready(c)) return
    canvas.setPointerCapture(e.pointerId)
    pointer={id:e.pointerId,x:e.clientX,y:e.clientY,moved:false}
  }
  canvas.onpointermove=e=>{
    if(!pointer||pointer.id!==e.pointerId||!ready(c)) return
    const dx=e.clientX-pointer.x,dy=e.clientY-pointer.y
    if(!pointer.moved&&Math.hypot(dx,dy)<4) return
    pointer={id:e.pointerId,x:e.clientX,y:e.clientY,moved:true}
    rotate(s,dx*.55,-dy*.55)
    paint()
  }
  canvas.onpointerup=e=>{
    if(!pointer||pointer.id!==e.pointerId) return
    const tap=!pointer.moved
    pointer=null
    if(!tap||!ready(c)||!s.frame) return
    const r=canvas.getBoundingClientRect()
    const id=pick(s.frame,(e.clientX-r.left)*s.frame.width/r.width,(e.clientY-r.top)*s.frame.height/r.height)
    if(id<0) {$('#esp-overlap').textContent='这里没有采样点，试试彩色点或输入点号。';return}
    point(id)
    plot(s)
  }
  canvas.onlostpointercapture=canvas.onpointercancel=()=>{pointer=null}
  c.observer=new ResizeObserver(paint)
  c.observer.observe(canvas)
  const theme=matchMedia('(prefers-color-scheme: dark)')
  theme.addEventListener('change',paint)
  plot(s)
  return ()=>{theme.removeEventListener('change',paint);cancelAnimationFrame(request)}
}

export function espController(options) {
  return fieldController(options,{
    task:'esp',prefix:'esp',title:'分子表面静电势',reading:'正核对本次结构、双场 CUBE 和采样点…',
    calculating:'计算同盒密度和静电势',done:'已保存本次结果。点「查看静电势图」核对采样点与 CUBE。',
    verify:verifyESP,preview,viewer,createView,connect,plot,
    local:{png:{suffix:'.png',make:saveImage}},
    controls:{
      Plane:(s,b)=>orient(s,b.dataset.view),
      Peak:(s,b)=>locate(s,Number(b.dataset.point)),
      Face:s=>locate(s,s.selected),
      Prev:s=>{if(s.selected>0) s.selected--},
      Next:s=>{if(s.selected<s.points.length-1) s.selected++}
    }
  })
}
