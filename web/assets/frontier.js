import { $, $$ } from './ui.js'
import { fieldController, check, verifyInput, history } from './pyscf-task.js'
export { verifyJob } from './pyscf-task.js'
import { signed } from './difference-plot.js'
import { preview, viewer } from './frontier-view.js'
import { createView, choose, strongest, nudge, planeName, symbol, unit, energy, fmt, position, nearestGrid,
  valueAt, range, layer, pointAt, drawPair, legend, sliceCSV, saveImage } from './frontier-plot.js'

const fields=['run_id','created_at','plan_id','system_id','status','method','basis','homo','lumo','gap_ev']
const close=(x,y)=>Number.isFinite(y)&&Math.abs(x-y)<1e-8
export async function verifyFrontier(p,v,run) {
  await verifyInput(p,v,run,4)
  check(v.amplitude_unit==='bohr^(-3/2)')
  const g=v.grid
  for(let i=0;i<3;i++) {
    const values=v.atoms.map(a=>a.xyz_angstrom[i]),margin=4*.52917721092
    check(close(Math.min(...values)-margin,g.origin_angstrom[i])&&
      close(Math.max(...values)+margin,g.origin_angstrom[i]+48*g.step_angstrom[i]))
  }
  if(run) {
    const h=history(p,run,'frontier')
    check(Array.isArray(v.orbitals)&&v.orbitals.length===2+Number(v.homo>1)+Number(v.lumo<v.basis_functions)&&
      fields.every(k=>v[k]===h[k])&&Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string')&&
      v.levels?.length===v.basis_functions&&Number.isFinite(v.total_energy_eh)&&Number.isInteger(v.cycles)&&v.cycles>=1&&v.cycles<=80)
  }
}

function plot(s) {
  const canvases=[$('#fo-plane-a'),$('#fo-plane-b')]
  const {g,omitted,coincident}=drawPair(canvases,s),z='xyz'.indexOf(s.axis)
  const p=position(s),limit=range(s)
  s.g=g
  const output=(target,text)=>{$(target).textContent=text}
  for(const k of ['a','b']) {
    const o=s[k]
    $('#fo-'+k).value=o.index
    output('#fo-energy-'+k,`占据 ${o.occupation}　${energy(o.energy_ev)} eV`)
    $('#fo-energy-'+k).title=o.energy_eh+' Eh'
    output('#fo-val-'+k,`ψ${k.toUpperCase()} = ${signed(valueAt(o,s.point))} ${unit}`)
    $('#fo-plane-'+k).setAttribute('aria-label',`轨道 ${k.toUpperCase()} · ${symbol(o)} · 第 ${o.index} 轨道，${planeName(s.axis)} 面振幅图`)
  }
  const label=`${s.axis.toUpperCase()} = ${fmt(p[z])} Å　${layer(s)+1} / 49`
  output('#fo-layer',label)
  $('#fo-slice').value=layer(s)+1
  $('#fo-slice').setAttribute('aria-valuetext',label)
  $$('.fo-tools [data-axis]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.axis===s.axis))
  legend($('#fo-color').getContext('2d'),401,14,limit)
  output('#fo-neg','−'+limit.toExponential(3))
  output('#fo-pos','+'+limit.toExponential(3))
  output('#fo-omit',(coincident?'斜线分隔重叠的原子投影，圈线按最近者绘制。':'')+
    (omitted?'本视角省略 '+omitted+' 个标签，完整编号见下方。':''))
  $('#fo-readout').innerHTML=`<strong>XYZ（Å）　${p.map(fmt).join(' , ')}</strong>
    <small>格号 ${s.point.map(i=>i+1).join(' , ')}　·　ψA ${signed(valueAt(s.a,s.point))}　·　ψB ${signed(valueAt(s.b,s.point))} ${unit}</small>`
  $('#fo-offsets').innerHTML=s.data.atoms.map(a=>`<div><strong>${a.element}${a.index}</strong>
    <span>XYZ（Å）　${a.xyz_angstrom.map(fmt).join(' , ')}</span>
    <span>${s.axis.toUpperCase()} 层距 ${fmt(a.xyz_angstrom[z]-p[z])} Å</span></div>`).join('')
}
function connect(c,ready) {
  const s=c.view
  const update=(fn,reset=false)=>{
    if(!ready(c)) return
    fn()
    if(reset) $('#fo-atom').value=''
    plot(s)
  }
  $('#fo-slice').oninput=e=>update(()=>{s.point['xyz'.indexOf(s.axis)]=Number(e.target.value)-1},true)
  $('#fo-atom').onchange=e=>update(()=>{
    const a=s.data.atoms[Number(e.target.value)-1]
    if(a) s.point=nearestGrid(s,a.xyz_angstrom)
  })
  $('#fo-atoms').onchange=e=>update(()=>{s.atoms=e.target.checked})
  $('#fo-full').onchange=e=>update(()=>{s.local=!e.target.checked})
  for(const k of ['a','b']) {
    $('#fo-'+k).onchange=e=>update(()=>choose(s,k,Number(e.target.value)))
    const canvas=$('#fo-plane-'+k)
    canvas.onkeydown=e=>{
      if(e.metaKey||e.altKey||e.ctrlKey||!ready(c)||!nudge(s,e.key,e.shiftKey?5:1)) return
      e.preventDefault()
      $('#fo-atom').value=''
      plot(s)
    }
    canvas.onclick=e=>update(()=>{
      const r=canvas.getBoundingClientRect()
      s.point=pointAt(s,s.g,(e.clientX-r.left)*s.g.width/r.width,(e.clientY-r.top)*s.g.height/r.height)
    },true)
  }
  plot(s)
  c.observer=new ResizeObserver(()=>{if(ready(c)) plot(s)})
  c.observer.observe($('#fo-plane-a'))
}

export function frontierController(options) {
  return fieldController(options,{
    task:'frontier',prefix:'fo',title:'前线轨道对照',
    reading:'正核对本批结构、能级与轨道文件…',calculating:'生成同盒轨道文件',
    done:'已保存前线轨道。点「对照轨道」查看本次 HOMO 和 LUMO。',
    verify:verifyFrontier,preview,viewer,createView,connect,plot,
    local:{
      png:{suffix:'-slice.png',make:saveImage},
      csv:{suffix:'-slice.csv',make:s=>new Blob([sliceCSV(s)],{type:'text/csv;charset=utf-8'})}
    },
    controls:{
      Axis:(s,b)=>{if(['x','y','z'].includes(b.dataset.axis)) s.axis=b.dataset.axis},
      Strong:s=>{strongest(s);$('#fo-atom').value=''},
      Swap:s=>choose(s,'a',s.b.index)
    }
  })
}
