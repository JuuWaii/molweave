// A single, rechecked fixed-geometry result. No solver or project mutations.
import {$,$$,btn,esc,option,tool,warnings} from './ui.js'
import {sha} from './precision.js'
import {mountForces,orientation} from './force-map.js'

const fileName='MolWeave-forces.zip'
const unit='Eₕ/bohr'
const finite=Number.isFinite
const vector=v=>Array.isArray(v)&&v.length===3&&v.every(finite)
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const near=(a,b)=>finite(a)&&finite(b)&&Math.abs(a-b)<=8*Number.EPSILON*Math.max(Math.abs(a),Math.abs(b))
const pageSize=8
const label=a=>a.element+a.index
const name=r=>r.engine==='xtb'?'GFN2-xTB · 气相':r.plan_id==='cp2k-pbe-d3'?'CP2K · PBE-D3':'CP2K · PBE'
const stale='无法核对本次单点、结构或计算文件。请重开项目，检查这次运行的原件。'
const expired='本次核对已过期，请重新核对。'
const number=x=>{
  if(!x) return '0'
  const n=Number(x.toPrecision(6))
  return Math.abs(n)<1e-4||Math.abs(n)>=1e5?n.toExponential():String(n)
}
const short=x=>`<span title="${x}">${number(x)}</span>`
const axes=['X','Y','Z']
const planes={iso:'斜视',XY:'XY',XZ:'XZ',YZ:'YZ'}
const keys={
  XY:'向右 +X，向上 +Y，朝向观察者 +Z',
  XZ:'向右 +X，向上 +Z，朝向观察者 −Y',
  YZ:'向右 +Y，向上 +Z，朝向观察者 +X'
}
const direction={
  zero:'力为零，无方向',
  tiny:'力模小于 10⁻⁸，保留数值，不绘方向',
  short:'投影短于 3 像素，未绘箭头。可调倍率或换视角',
  toward:'⊙ 沿视线朝向观察者',
  away:'⊗ 沿视线远离观察者'
}

export function forceQuery(p,r) {
  if(!r||r.status!=='success'||r.engine!==r.source||r.plan_id!==p.selected_plan_id||
    r.comparison||r.association||!sha(r.input_sha256)||!sha(r.output_sha256)||
    !/^[0-9a-f]{12}$/.test(r.run_id)||!/^s[1-8]$/.test(r.system_id)||
    !p.results.includes(r)||p.results.filter(x=>x.run_id===r.run_id&&x.system_id===r.system_id).length!==1) return
  if(r.engine==='xtb') {
    if(r.plan_id!=='xtb-gfn2'||r.medium!=='gas'||r.converged!==true) return
  } else if(r.engine!=='cp2k'||!['cp2k-pbe','cp2k-pbe-d3'].includes(r.plan_id)||
    r.normal_termination!==true||r.scf_converged!==true||r.method_source!=='generated_input') return
  const st=p.structures.find(x=>x.id===r.system_id)
  if(!st||!!st.periodic!==(r.engine==='cp2k')||!Array.isArray(r.force_vectors_au)||
    !r.force_vectors_au.length||r.force_vectors_au.length>(r.engine==='cp2k'?512:256)||r.force_vectors_au.length!==st.atoms.length||
    !r.force_vectors_au.every(vector)||r.atom_count!==st.atoms.length) return
  return {updated_at:p.updated_at,plan_id:r.plan_id,engine:r.engine,run_id:r.run_id,
    system_id:r.system_id,input_sha256:r.input_sha256,output_sha256:r.output_sha256}
}
export function forceEntry(p,r,i) {
  return forceQuery(p,r)?`<div class="fv-entry row wrap">
    ${btn('forceOpen','受力方向图','orbit','outline',`data-i="${i}" aria-haspopup="dialog"`)}
    <small>运行 #${r.run_id} · 核对方向与分量</small></div>`:''
}

// CP2K writes a fixed number of decimal places to the deck. Never substitute
// viewer coordinates for those checked against the calculation.
function positions(a,b,periodic) {
  return vector(a)&&vector(b)&&a.every((x,i)=>periodic?Math.abs(x-b[i])<=5.01e-13+Number.EPSILON*Math.abs(b[i]):x===b[i])
}
export function checkedForces(p,r,v) {
  const q=forceQuery(p,r),s=v?.source,periodic=r?.engine==='cp2k'
  if(!q||!s||typeof v.preview_id!=='string'||!/^[\w-]{32}$/.test(v.preview_id)||v.expires_in!==600||
    Object.keys(q).some(k=>k!=='updated_at'&&q[k]!==s[k])||s.method!==r.method||s.basis!==r.basis||
    typeof s.version!=='string'||!s.version||s.version.length>100||s.project_version!==p.version||
    s.charge!==r.charge||s.multiplicity!==r.multiplicity||s.scf_steps!==r.scf_steps||
    !Number.isInteger(s.charge)||s.multiplicity!==1||!Number.isInteger(s.scf_steps)||s.scf_steps<1||
    !periodic&&(!sha(s.raw_sha256)||s.raw_sha256!==r.raw_sha256)||
    v.units?.xyz!=='Å'||v.units.cell!=='Å'||v.units.force!=='Eh/bohr'||v.units.energy_eh!=='Eh'||
    !finite(v.energy_eh)||v.energy_eh!==r.energy_eh||v.periodic!==periodic||
    !Array.isArray(v.atoms)||v.atoms.length!==r.atom_count||s.atom_count!==r.atom_count||
    !Array.isArray(v.cell)||v.cell.length!==(periodic?3:0)||!vector(v.net_force)||
    !Array.isArray(v.warnings)||v.warnings.some(w=>typeof w!=='string'||w.length>2048)) return false
  const st=p.structures.find(x=>x.id===r.system_id)
  const output='results/'+r.run_id+'/output/'
  const has=(scope,hash,test)=>sha(hash)&&p.files.filter(f=>f.scope===scope&&f.system_id===s.system_id&&
    f.sha256===hash&&test(f)).length===1
  if(!has('structure',s.structure_sha256,f=>f.path===`structures/${s.system_id}/${s.system_id}.xyz`)||
    !has('result',s.result_sha256,f=>f.run_id===r.run_id&&f.path.startsWith(output)&&f.path.endsWith('-result.json'))||
    v.cell.some((row,i)=>!positions(row,st.cell?.[i],true))) return false
  const net=[0,0,0],sumAbs=[0,0,0]
  for(const [i,a] of v.atoms.entries()) {
    const site=st.atoms[i]
    if(a?.index!==i+1||a.element!==site.element||!/^[A-Z][a-z]?$/.test(a.element)||
      !positions(a.xyz,[site.x,site.y,site.z],periodic)||!vector(a.force)||!same(a.force,r.force_vectors_au[i])||
      a.norm<0||!near(a.norm,Math.hypot(...a.force))) return false
    if(!periodic&&!a.force.every((x,j)=>-x===r.gradient_eh_bohr?.[i]?.[j])) return false
    a.force.forEach((x,j)=>{net[j]+=x;sumAbs[j]+=Math.abs(x)})
  }
  const max=Math.max(...v.atoms.map(a=>a.norm))
  return max===v.max_force&&same(v.max_atoms,v.atoms.filter(a=>a.norm===max).map(a=>a.index))&&
    net.every((n,i)=>finite(n)&&Math.abs(n-v.net_force[i])<=netTolerance(v.atoms.length,sumAbs[i]))&&
    v.net_norm>=0&&near(v.net_norm,Math.hypot(...v.net_force))
}
// The service uses fsum. This bound accounts for sequential browser addition
// and cancellation only. Raw forces and rankings above must match exactly.
const netTolerance=(n,sum)=>(n+1)*Number.EPSILON*sum

export function sortedForces(atoms,order,element) {
  return atoms.filter(a=>!element||a.element===element).sort((a,b)=>
    order==='number'?a.index-b.index:b.norm-a.norm||a.index-b.index)
}

function summary(v) {
  const peak=v.max_atoms.map(i=>label(v.atoms[i-1]))
  const heads=peak.length<=4?peak.join('、'):peak.slice(0,3).join('、')+' 等 '+peak.length+' 个'
  return `<div class="fv-summary">
    <div><small>最大 |F| · ${unit}</small><strong>${short(v.max_force)}</strong>
    <span>${v.max_force===0?'全部原子力为零':heads+(peak.length>1?' 并列':'')}</span></div>
    <div><small>合力模 |ΣF| · ${unit}</small><strong>${short(v.net_norm)}</strong>
      <span>ΣF (x, y, z)　${v.net_force.map(short).join('，')}</span></div>
  </div>`
}
function panel(v,r) {
  const s=v.source,elements=[...new Set(v.atoms.map(a=>a.element))]
  return `<div class="fv-meta row between wrap"><b>${name(r)} · ${s.system_id} · ${s.atom_count} 个原子</b>
    <small>运行 #${s.run_id} · ${v.periodic?'CP2K':'tblite'} ${esc(s.version)} · 固定几何单点</small></div>
    ${summary(v)}
    ${v.max_force<1e-8?'<small class="fv-note">本次全部受力极小或为零，图中只标位置。请核对下方的原始分量。</small>':''}
    <div class="fv-body">
      <section>
        <div class="fv-views row between wrap">
          <div class="row" role="group" aria-label="选择正交投影视角">${Object.keys(planes).map(k=>
            btn('forcePlane',planes[k],'','text',`data-plane="${k}" aria-pressed="false"`)).join('')}</div>
          ${btn('forceReset','复位','reset','text')}
        </div>
        <div class="fv-mapbox">
          <div id="fv-map" tabindex="0" role="group" aria-label="受力投影，方向键旋转，0 恢复斜视，数据见原子列表"></div>
          <small id="fv-key"></small>
        </div>
        <div class="fv-options row between wrap">
          <label class="row">箭头倍率<input type="range" id="fv-scale" min="0.25" max="2" value="1" step="0.25"><output for="fv-scale">1×</output></label>
          <label class="row"><input id="fv-solo" type="checkbox">仅所选箭头</label>
        </div>
        <small id="fv-scale-key"></small>
        <small id="fv-count"></small>
        <div id="fv-atom" aria-live="polite"></div>
      </section>
      <section>
        <div class="row between fv-filters">
          <label>筛选<select id="fv-element">${option('','全部元素')+elements.map(e=>option(e,e)).join('')}</select></label>
          <label>排序<select id="fv-order">${option('force','按力模 ↓')+option('number','按编号 ↑')}</select></label>
        </div>
        <div id="fv-list"></div>
        ${btn('forceLocate','在图中定位','','text')}
        <small>编号沿用计算输入。点原子或表行互查，按 ↑ ↓ 换行。筛选只改变箭头和列表。最大力和合力始终取全部原子。</small>
        <small class="fv-limit">力是能量的负梯度。单点受力不能预测运动轨迹或振动模式，也不能证明优化收敛。</small>
      </section>
    </div>
    <div class="fv-save row between">
      <small>ZIP 含本次全部原子坐标、受力、计算信息和独立静态图。无原注释、路径、项目名或日志正文。请确认可分享。<br>附可选 VMD 脚本，请先核对再手动加载。工作台不会运行它。</small>
      ${btn('forceDownload','下载受力 ZIP','download','primary')}
    </div>
    <details id="fv-proof"><summary>方向、数值精度和本次计算来源</summary>
      <p>力 F = −∇E，是能量对笛卡尔坐标的负梯度。箭头从原子位置出发，统一比例，只显示投影。若有虚线框，表示周期输入晶胞。旋转可区分重叠位置，也可重复点选。ZIP 的斜视图方向按图内坐标轴固定，不跟随界面旋转。</p>
      <p>⊙ 朝向观察者，⊗ 远离观察者。零力无方向。力模小于 10⁻⁸ ${unit} 或投影短于 3 像素时不画箭头。标尺参考不小于 10⁻⁵ ${unit}，避免放大微小残差。极小差异须谨慎解释。</p>
      <p>此图只反映这次固定几何的受力，不能据此判断运动轨迹、振动模式、优化收敛或材料稳定性。</p>
      <p>${esc(s.method)} / ${esc(s.basis)}　总能 ${v.energy_eh} Eₕ</p>
      <p>项目版本 ${esc(s.project_version)} · 电荷 ${s.charge} · 多重度 ${s.multiplicity} · SCF ${s.scf_steps} 步</p>
      <p>最大 |F|　${v.max_force} ${unit}　${v.max_atoms.map(i=>label(v.atoms[i-1])).join('、')}</p>
      <p>ΣF (x, y, z)　${v.net_force.join('，')} ${unit}　模 ${v.net_norm} ${unit}</p>
      ${v.cell.map((row,i)=>`<p>晶格行 ${'abc'[i]}（Å）　${row.join('，')}</p>`).join('')}
      ${Object.entries({input:'单点输入',output:'程序输出',result:'解析结果',structure:'原结构'}).map(([k,n])=>
        `<small>${n} SHA-256　${s[k+'_sha256']}</small>`).join('')}
      ${v.periodic?'':`<small>原始结果 SHA-256　${s.raw_sha256}</small>`}
      ${warnings(v.warnings)}
    </details>`
}

function list(c) {
  const {rows,page,view}=c,offset=page*pageSize
  return `<table aria-label="受力大小与计算输入编号"><thead><tr>
      <th scope="col">原子</th><th scope="col">|F| · ${unit}</th></tr></thead>
    <tbody>${rows.slice(offset,offset+pageSize).map(a=>`<tr data-fv-id="${a.index}">
      <th scope="row">${btn('forceSelect',label(a),'','text',`data-i="${a.index}" aria-pressed="${a.index===view.selected}" aria-label="${label(a)}，力模 ${a.norm} ${unit}"`)}</th>
      <td>${short(a.norm)}</td></tr>`).join('')}</tbody></table>
    ${rows.length<=pageSize?'':`<div class="row between fv-pages">
      ${tool('forcePrev','上一页','back',page?'':'disabled')}
      <select id="fv-page" aria-label="原子表分页">${Array.from({length:Math.ceil(rows.length/pageSize)},(_,i)=>
        option(i,`${i*pageSize+1}–${Math.min(rows.length,(i+1)*pageSize)} / ${rows.length}`,page)).join('')}</select>
      ${tool('forceNext','下一页','next',offset+pageSize>=rows.length?'disabled':'')}
    </div>`}`
}

function detail(c) {
  const a=c.v.atoms[c.view.selected-1]
  const el=$('#fv-atom',c.root),expanded=$('details',el)?.open
  el.innerHTML=`<div class="row between wrap"><b>${label(a)}　|F| ${short(a.norm)} ${unit}</b>
      <small id="fv-direction"></small></div>
    <div class="fv-components">${a.force.map((f,i)=>`<div><small>F${axes[i].toLowerCase()}</small>${short(f)}</div>`).join('')}</div>
    <details><summary>原始值与坐标</summary>
      <small>F (x, y, z)　${a.force.join('，')} ${unit}</small>
      <small>|F|　${a.norm} ${unit}</small>
      <small>位置 (x, y, z)　${a.xyz.join('，')} Å</small></details>`
  if(expanded) $('details',el).open=true
  $('[data-act=forceLocate]',c.root).textContent='在图中定位 '+label(a)
}
function legend(c,scene) {
  const {view,root}=c,selected=scene.atoms[view.selected-1]
  const all=scene.atoms.filter(a=>a.active)
  for(const b of $$('[data-act=forcePlane]',root)) b.setAttribute('aria-pressed',String(view.plane===b.dataset.plane))
  $('#fv-key',root).textContent=keys[view.plane]||'拖动或按方向键旋转 · 选中原子带圈'
  $('#fv-scale-key',root).textContent=`面内 ${number(scene.reference)} ${unit} 对应 ${number(scene.bar)} 像素 · F = −∇E`
  const n=kind=>all.filter(a=>a.kind===kind).length
  const text=[`${n('arrow')} 个箭头`,n('toward')?`⊙ 朝向你 ${n('toward')}`:'',
    n('away')?`⊗ 背向你 ${n('away')}`:'',n('short')?`短于 3 px ${n('short')}`:'',
    n('tiny')?`极小 ${n('tiny')}`:'',n('zero')?`零力 ${n('zero')}`:'']
  $('#fv-count',root).textContent=text.filter(Boolean).join(' · ')
  $('#fv-direction',root).textContent=direction[selected.kind]||'箭头表示投影'
}
function locate(c,index,focus='') {
  const i=c.rows.findIndex(a=>a.index===index)
  if(i<0) return
  c.view.selected=index
  if(c.page!==Math.floor(i/pageSize)) {
    c.page=Math.floor(i/pageSize)
    $('#fv-list',c.root).innerHTML=list(c)
  }
  for(const b of $$('[data-act=forceSelect]',c.root)) {
    const on=Number(b.dataset.i)===index
    b.setAttribute('aria-pressed',String(on))
    b.closest('tr').classList.toggle('fv-picked',on)
  }
  detail(c)
  c.map?.refresh()
  if(focus) {
    const target=$(focus==='row'?`[data-act=forceSelect][data-i="${index}"]`:focus,c.root)
    target?.focus({preventScroll:true})
    target?.scrollIntoView({block:'nearest'})
  }
}
function reorder(c) {
  c.view.element=$('#fv-element',c.root).value
  c.rows=sortedForces(c.v.atoms,$('#fv-order',c.root).value,c.view.element)
  c.page=-1
  locate(c,c.rows.some(a=>a.index===c.view.selected)?c.view.selected:c.rows[0].index)
}

export function forceController({state,api,endpoint,dialog,downloadPath}) {
  let active
  const live=c=>!!c&&active===c&&c.root.isConnected&&state.step===3&&c.p===state.project&&
    c.p.results[c.i]===c.r&&same(c.q,forceQuery(c.p,c.r))
  function drop(c) {
    clearTimeout(c.timer)
    c.op?.abort()
    c.map?.destroy()
    c.op=c.v=c.map=null
  }
  function destroy() {
    if(active) drop(active)
    active=null
  }
  function status(c,message,error=false) {
    // Toggling hidden directly avoids WebKit leaving a :has(:empty) row
    // without layout when a pending operation fails in a collapsed dialog.
    c.status.parentElement.hidden=!message
    c.status.textContent=message
    c.status.classList.toggle('fv-error',error)
  }
  function busy(c,op) {
    c.op=op
    c.work.inert=Boolean(op)
    c.work.setAttribute('aria-busy',String(Boolean(op)))
    c.stop.hidden=!op
    c.retry.hidden=true
    if(op) c.stop.focus()
  }
  function clear(c,message) {
    drop(c)
    busy(c,null)
    c.work.replaceChildren()
    status(c,message,true)
    c.retry.hidden=false
    c.retry.focus()
  }
  function show(c,v,started) {
    c.until=started+v.expires_in*1000
    if(Date.now()>=c.until) return clear(c,expired)
    c.timer=setTimeout(()=>{if(live(c)&&c.v===v) clear(c,expired)},c.until-Date.now())
    c.v=v
    c.view={selected:v.max_atoms[0],basis:orientation('iso'),plane:'iso',scale:1,solo:false}
    c.work.innerHTML=panel(v,c.r)
    reorder(c)
    c.map=mountForces($('#fv-map',c.root),v,c.view,index=>{
      if(live(c)&&c.v===v&&!c.op) locate(c,index)
    },scene=>legend(c,scene))
    c.root.closest('dialog').scrollTop=0
    $('#fv-map',c.root).focus({preventScroll:true})
  }
  async function request(c,save=false) {
    if(save&&(!c.v||Date.now()>=c.until||!checkedForces(c.p,c.r,c.v))) return clear(c,expired)
    const started=Date.now(),op=new AbortController()
    const current=()=>live(c)&&op===c.op
    status(c,save?'正在重新核对计算原件并整理全部数据…':'正在核对该次单点输入、结构和程序输出…')
    busy(c,op)
    try {
      const v=await api(endpoint('/forces/'+(save?'download':'preview')),save?{...c.q,preview_id:c.v.preview_id}:c.q,
        save?{attachment:fileName}:false,op.signal)
      if(!current()) return
      if(!save) {
        if(!checkedForces(c.p,c.r,v)) return clear(c,stale)
        busy(c,null)
        status(c,'')
        show(c,v,started)
        return
      }
      const magic=new Uint8Array(await v.slice(0,4).arrayBuffer())
      if(!current()) return
      if(magic.join(',')!=='80,75,3,4'||!checkedForces(c.p,c.r,c.v)) return clear(c,stale)
      if(Date.now()>=c.until) return clear(c,expired)
      const url=URL.createObjectURL(v)
      downloadPath(url,fileName)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      busy(c,null)
      status(c,'已核对并请求下载全部原子数据。')
      $('[data-act=forceDownload]',c.root).focus()
    } catch(e) {
      if(!live(c)||op.signal.aborted||c.op&&c.op!==op) return
      clear(c,[409,422].includes(e.httpStatus)?stale:'本次核对或下载未完成。请检查本机工作台后重试。')
    }
  }
  function open(trigger) {
    if(active||!trigger.isConnected||$('dialog').open||state.step!==3) return
    const i=Number(trigger.dataset.i),p=state.project,r=p.results[i],q=forceQuery(p,r)
    if(!q) return
    dialog('受力方向图',`<div id="fv-root">
      <div class="row between wrap fv-progress"><span id="fv-status" role="status"></span>
        ${btn('forceStop','取消等待','','text','hidden tabindex="0"')}${btn('forceRetry','重新核对','reset','outline','hidden tabindex="0"')}</div>
      <div id="fv-work" aria-busy="false"></div>
    </div>`,'fv-modal')
    const root=$('#fv-root')
    const c={p,r,q,i,trigger,root,work:$('#fv-work',root),status:$('#fv-status',root),
      stop:$('[data-act=forceStop]',root),retry:$('[data-act=forceRetry]',root)}
    active=c
    c.work.oninput=e=>{
      if(!live(c)||!c.v||c.op||e.target.id!=='fv-scale') return
      c.view.scale=Number(e.target.value)
      $('output',root).textContent=c.view.scale+'×'
      c.map.refresh()
    }
    c.work.onchange=e=>{
      if(!live(c)||!c.v||c.op) return
      if(e.target.id==='fv-solo') {
        c.view.solo=e.target.checked
        c.map.refresh()
      }
      if(['fv-element','fv-order'].includes(e.target.id)) reorder(c)
      if(e.target.id==='fv-page') locate(c,c.rows[Number(e.target.value)*pageSize]?.index,'#fv-page')
    }
    c.work.onkeydown=e=>{
      if(!live(c)||!c.v||c.op||!e.target.matches('[data-act=forceSelect]')) return
      const i=c.rows.findIndex(a=>a.index===Number(e.target.dataset.i))
      const keys={ArrowUp:i-1,ArrowDown:i+1,Home:0,End:c.rows.length-1}
      if(!Object.hasOwn(keys,e.key)) return
      e.preventDefault()
      locate(c,c.rows[keys[e.key]]?.index,'row')
    }
    c.work.onclick=e=>{
      const row=e.target.closest('[data-fv-id]')
      if(row&&!e.target.closest('button')&&live(c)&&c.v&&!c.op) $('button',row).click()
    }
    return request(c)
  }
  function act(button) {
    const action=button.dataset.act,c=active
    if(action==='forceOpen') return open(button)
    if(!live(c)||!button.isConnected||!c.root.contains(button)) return
    if(action==='forceStop'&&c.op) return clear(c,'已取消等待。未更改项目。')
    if(c.op) return
    if(!c.v) {
      if(action==='forceRetry') return request(c)
      return
    }
    if(Date.now()>=c.until) return clear(c,expired)
    if(action==='forceDownload') return request(c,true)
    if(action==='forceSelect') return locate(c,Number(button.dataset.i),'row')
    if(action==='forcePlane'&&Object.hasOwn(planes,button.dataset.plane)) return c.map.plane(button.dataset.plane)
    if(action==='forceReset') {
      $('#fv-scale',c.root).value=c.view.scale=1
      $('output',c.root).textContent='1×'
      return c.map.plane('iso')
    }
    if(action==='forceLocate') {
      const el=$('#fv-map',c.root)
      el.focus({preventScroll:true})
      el.scrollIntoView({block:'center'})
    }
    if(action==='forcePrev'||action==='forceNext') {
      const page=c.page+(action==='forceNext'?1:-1)
      locate(c,c.rows[page*pageSize]?.index,'#fv-page')
    }
  }
  return {destroy,act,get trigger(){return active?.trigger}}
}
