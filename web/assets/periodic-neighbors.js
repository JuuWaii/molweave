// Read-only inspection of a saved input, independent of CP2K jobs.
import { $, $$, btn, esc, option, tool, warnings } from './ui.js'
import { parseCutoffs } from './neighbors.js'
import { sha } from './precision.js'
import { camera, imageType, mountMap } from './periodic-map.js'

const route='/periodic-neighbors/',archive='MolWeave-periodic-neighbors.zip'
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const three=a=>Array.isArray(a)&&a.length===3
const vector=a=>three(a)&&a.every(x=>Number.isFinite(x)&&Math.abs(x)<=1e6)
const coords=a=>[a.x,a.y,a.z]
const integer=(n,max)=>Number.isInteger(n)&&n>=1&&n<=max
const pageSize=8
const invalid='无法核对当前输入、镜像或预览条件，请重新检查。'
const expired='预览已过期，请重新查找周期近邻。'
const stale='项目、结构或预览可能已变化。请重新核对，必要时重开项目。'
const typeName={self:'中心自身像',shifted:'非零平移',base:'零平移'}
const brief=n=>String(Number(n.toPrecision(8)))
const atom=(st,i)=>st.atoms[i-1].element+i
const join=v=>v.map(brief).join('，')
const shift=x=>'['+x.shift.join(' ')+']'
const sample='2.3 2.5 4'

function problem(error) {
  if(error.httpStatus===409) return stale
  if(error.httpStatus!==422) return '查找或下载未完成，请检查本机服务后重试。'
  // Show a specific next step without copying paths or raw responses.
  const reason=error.message
  if(/超过 (4096|30 万)/.test(reason)) return '镜像或候选格点过多，本次未生成结果。请缩小最大半径或筛选近邻元素。'
  if(reason.includes('重合位置')) return '存在周期重合位置。请检查重复原子与占位。'
  if(reason.includes('平移')) return '平移范围过大。请缩小半径或先将原子移回晶胞。'
  if(reason.includes('退化')) return '晶胞过小或接近退化。请核对晶格向量、夹角与单位。'
  return '无法可靠枚举。请核对晶胞、原子坐标与半径。'
}

export function periodicSystems(p) {
  return (p?.structures||[]).filter(st=>st?.periodic===true&&three(st.pbc)&&st.pbc.every(b=>b===true)&&
    ['poscar','cif','xyz'].includes(st.format)&&st.role!=='macromolecule'&&!st.asymmetric_unit&&
    three(st.cell)&&st.cell.every(vector)&&Array.isArray(st.atoms)&&integer(st.atoms.length,2000)&&
    st.atoms.every(a=>a&&/^[A-Z][a-z]?$/.test(a.element)&&vector(coords(a)))&&
    /^s[1-8]$/.test(st.id)&&p.systems?.some(s=>s.id===st.id&&s.role!=='macromolecule'))
}
export function periodicEntry(p) {
  return periodicSystems(p).length?btn('periodicOpen','周期近邻','orbit','outline','aria-haspopup="dialog"'):''
}
export function periodicQuery(p,st,center,element,radii) {
  if(!periodicSystems(p).includes(st)||!integer(center,st.atoms.length)||
    element!==null&&!st.atoms.some(a=>a.element===element)) throw Error('请核对原体系、中心编号与元素。')
  const cutoffs=parseCutoffs(radii)
  if(!cutoffs||cutoffs.at(-1)>50) throw Error('请填写 1–3 个递增的正数，半径最大 50 Å。')
  return {system_id:st.id,plan_id:p.selected_plan_id??null,updated_at:p.updated_at,center,element,cutoffs}
}

function ordered(a,b) {
  return a.distance-b.distance||a.atom-b.atom||a.shift[0]-b.shift[0]||a.shift[1]-b.shift[1]||a.shift[2]-b.shift[2]
}
// Roundoff checks only for cross-runtime arithmetic, never for inclusion or sort.
function consistent(x,cell,from,to) {
  if(!vector(x.delta)||!Number.isFinite(x.distance)||x.distance<=0||
    Math.abs(Math.hypot(...x.delta)-x.distance)>8*Number.EPSILON*x.distance) return false
  return x.delta.every((value,k)=>{
    const terms=x.shift.map((h,i)=>h*cell[i][k])
    const expected=terms.reduce((s,v)=>s+v,to[k]-from[k])
    const scale=Math.abs(to[k])+Math.abs(from[k])+terms.reduce((s,v)=>s+Math.abs(v),0)
    return Math.abs(expected-value)<=16*Number.EPSILON*scale
  })
}
export function checkedImages(st,q,v,files) {
  const s=v?.source,base='structures/'+st.id+'/'+st.id
  const matches=(path,hash)=>sha(hash)&&files.some(f=>f.scope==='structure'&&f.system_id===st.id&&
    f.path===base+path&&f.sha256===hash)
  if(!s||s.system_id!==st.id||s.system_id!==q.system_id||s.atom_count!==st.atoms.length||
    s.format!==st.format||!matches('-original.'+st.format,s.source_sha256)||!matches('.xyz',s.structure_sha256)||
    typeof v.preview_id!=='string'||!/^[\w-]{32}$/.test(v.preview_id)||v.expires_in!==600||
    !same(v.cell,st.cell)||!vector(v.origin)||v.center!==q.center||v.element!==q.element||
    !same(v.cutoffs,q.cutoffs)||!Array.isArray(v.shells)||v.shells.length!==q.cutoffs.length||
    !Array.isArray(v.images)||v.images.length>4096||!Array.isArray(v.warnings)||
    !v.warnings.every(w=>typeof w==='string'&&w.length<2048)) return false
  const origin=coords(st.atoms[v.center-1]),keys=new Set()
  for(const [i,x] of v.images.entries()) {
    const a=st.atoms[x?.atom-1]
    if(!x||x.id!==i+1||!integer(x.atom,st.atoms.length)||x.element!==a.element||
      (q.element!==null&&x.element!==q.element)||!three(x.shift)||
      !x.shift.every(n=>Number.isInteger(n)&&Math.abs(n)<=1e6)||
      (x.atom===q.center&&!x.shift.some(Boolean))||!consistent(x,st.cell,origin,coords(a))||
      (i&&ordered(v.images[i-1],x)>=0)) return false
    const key=[x.atom,...x.shift].join('/')
    if(keys.has(key)) return false
    keys.add(key)
  }
  const atoms=new Set()
  let count=0,self=0,shifted=0
  for(const [i,r] of q.cutoffs.entries()) {
    while(count<v.images.length&&v.images[count].distance<=r) {
      const x=v.images[count++]
      atoms.add(x.atom)
      if(x.atom===v.center) self++
      if(x.shift.some(Boolean)) shifted++
    }
    const shell=v.shells[i]
    if(shell?.cutoff!==r||shell.count!==count||shell.atom_count!==atoms.size||
      shell.self_count!==self||shell.shifted_count!==shifted) return false
  }
  return count===v.images.length
}

function controls(c) {
  return `<div id="pn-form" class="stack">
    <div><p>以输入原子为中心，找出半径内的全部周期镜像。无需安装或运行 CP2K。</p>
      <small>使用已保存的输入晶胞，未采用松弛或扫描后的坐标。编号从 1 开始。</small></div>
    <label>输入体系<select id="pn-system">${c.systems.map(st=>option(st.id,
      st.id+' · '+st.name+' · '+st.format.toUpperCase()+' · '+st.atoms.length+' 个原子',c.st.id)).join('')}</select></label>
    <div id="pn-fields" class="stack"></div>
    <small>按三维周期平移，保留中心非零自身像。薄板也会跨真空层重复，请核对边界。仅作空间测量。</small>
    <div class="row between wrap"><span id="pn-check" role="status"></span>${btn('periodicPreview','查找周期近邻','search','primary','disabled')}</div>
  </div>`
}
function inputFields(c) {
  const st=c.st,elements=[...new Set(st.atoms.map(a=>a.element))]
  const isSilicon=st.format==='poscar'&&c.example&&c.example===st.original?.trim()
  $('#pn-fields',c.root).innerHTML=`<div class="line">
    <label>中心原子<select id="pn-center">${st.atoms.map((_,i)=>option(i+1,atom(st,i+1),1)).join('')}</select></label>
    <label>近邻元素<select id="pn-element">${option('','全部元素','')+elements.map(e=>option(e,e)).join('')}</select></label></div>
    <small id="pn-site"></small>
    <div><label>截断半径（Å）<input type="text" id="pn-radii" autocomplete="off" spellcheck="false"
      maxlength="256" aria-describedby="pn-usage" placeholder="用空格或逗号分隔"></label>
      <div class="row between wrap"><small id="pn-usage">1–3 个递增正数，最大 50 Å。等于半径时计入。</small>
      ${isSilicon?btn('periodicExample','填入硅示例参数','edit','text'):''}</div></div>`
}
function read(c) {
  if($('#pn-system',c.root).value!==c.st.id) throw Error(invalid)
  return periodicQuery(c.p,c.st,Number($('#pn-center',c.root).value),
    $('#pn-element',c.root).value||null,$('#pn-radii',c.root).value)
}
function sync(c) {
  const center=Number($('#pn-center',c.root).value),a=c.st.atoms[center-1]
  const hint=$('#pn-check',c.root),button=$('[data-act=periodicPreview]',c.root)
  $('#pn-site',c.root).textContent=a?'中心输入坐标（Å）　'+join(coords(a)):''
  button.disabled=true
  try {
    const q=read(c)
    hint.textContent=q.cutoffs.length+' 档 · 仅本机只读'
    hint.classList.remove('pn-error')
    button.disabled=false
  } catch(e) {
    hint.textContent=$('#pn-radii',c.root).value.trim()?e.message:'请先填写半径。'
    hint.classList.add('pn-error')
  }
}
function panel(c) {
  const {v,st}=c
  return `<header class="row between wrap">
    <div><h3>${atom(st,v.center)} 周围的${v.element?' '+v.element:'全部元素'}</h3>
    <small>三维周期 · 输入晶胞 · ${st.id} · ${esc(st.name)} · ${st.format.toUpperCase()}</small></div>
    ${btn('periodicEdit','调整条件','edit','text')}</header>
    <div class="pn-ranges${v.cutoffs.some(r=>String(r).length>7)?' pn-precise':''}" role="group" aria-label="选择截断半径">
      ${v.shells.map((s,i)=>btn('periodicShell',`<b>≤ ${s.cutoff} Å</b><span>${s.count} 个镜像</span>`,'','outline',`data-i="${i}" aria-pressed="false"`)).join('')}
    </div><div id="pn-summary" aria-live="polite"></div>
    ${warnings(v.warnings.filter(w=>/^(输入含胞外|有镜像距中心)/.test(w)))}
    <div class="pn-main">
      <section>
        <div class="pn-picture">
          <div id="pn-map" tabindex="0" role="group" aria-label="周期镜像空间图，方向键旋转，加减键缩放，0 复位"></div>
          <small id="pn-visibility"></small>
          <div class="pn-tools row between">
            ${btn('periodicFit','完整晶胞','cube','text','aria-pressed="false"')}
            <div class="row">${tool('periodicIn','放大','plus')+tool('periodicOut','缩小','minus')+tool('periodicReset','重置视角','reset')}</div>
          </div>
        </div>
        <small class="pn-key"><span>⊕ 中心</span><span>● 零平移</span><span>■ 非零平移</span><span>◆ 自身像</span></small>
        <small>拖动或按方向键旋转。# 为镜像序号，圈出所选项。虚线仅示位移，不推断成键。</small>
        <div id="pn-detail" aria-live="polite"></div>
      </section>
      <section id="pn-table"></section>
    </div>
    <div class="pn-download"><small>ZIP 含输入晶胞和全部原子坐标、局域 XYZ 与核对图，无原注释。请确认可分享。局域 XYZ 仅供查看。</small>
      ${btn('periodicDownload','下载全部半径 ZIP','download','primary')}</div>
    <details class="pn-evidence"><summary>晶胞、判定规则与来源摘要</summary>
      <p>从输入原子 i 到原子 j 的镜像，位移 D = rⱼ − rᵢ + h·a + k·b + l·c。平移以原坐标为准。若坐标在胞外，非零平移未必在图上跨面。</p>
      <p>中心 ${atom(st,v.center)} 的输入坐标（Å）　${coords(st.atoms[v.center-1]).join('，')}</p>
      ${v.cell.map((row,i)=>`<small>晶格行 ${'abc'[i]}（Å）　${row.join('，')}</small>`).join('')}
      <p>按未舍入的双精度距离 ≤ 半径计入，排除中心 [0 0 0]。按距离、原子编号及 h k l 依次升序。显示相同的距离可能分处截断两侧。</p>
      <p>正交投影可能遮挡，旋转或从表中选取。核对包使用独立的静态视角。不据此判断成键、配位化学或能量。</p>
      <small>原输入 SHA-256　${v.source.source_sha256}</small>
      <small>晶胞结构 SHA-256　${v.source.structure_sha256}</small>
      ${warnings(v.warnings)}
    </details>`
}

function describe(c) {
  const {count}=c.v.shells[c.shell],x=c.v.images[c.index-1]
  if(!x||!count) return '<p>范围内没有镜像。可切换到更大半径或调整元素条件。</p>'
  const tied=[x.id-2,x.id].some(i=>i>=0&&i<count&&c.v.images[i].distance===x.distance)
  return `<div class="row between wrap"><strong>#${x.id} · ${x.element}${x.atom}　${shift(x)}</strong>
      <span>${typeName[imageType(x,c.v.center)]}${tied?' · 等距':''}</span></div>
    <div>距中心　<b>${x.distance} Å</b></div>
    <div title="${x.delta.join(', ')}">Δx, Δy, Δz（Å）　${join(x.delta)}</div>
    <details><summary>原坐标与位移全值</summary>
      <small>输入原子 ${x.element}${x.atom}（Å）　${coords(c.st.atoms[x.atom-1]).join('，')}</small>
      <small>h k l　${shift(x)}</small>
      <small>位移 D（Å）　${x.delta.join('，')}</small></details>`
}
function table(c) {
  const start=c.page*pageSize,count=c.ids.length
  return `<table aria-label="按三维距离排序的周期镜像">
    <thead><tr><th scope="col">镜像</th><th scope="col">原子</th><th scope="col">h k l</th><th scope="col">距离 Å</th></tr></thead>
    <tbody>${c.ids.slice(start,start+pageSize).map(id=>{
      const x=c.v.images[id-1]
      return `<tr data-pn-id="${id}"><th scope="row">${btn('periodicSelect','#'+id,'','text',
        `data-i="${id}" aria-pressed="${c.index===id}" aria-label="镜像 ${id}，${x.element}${x.atom}，平移 ${shift(x)}，距离 ${x.distance} 埃"`)}</th>
        <td>${x.element}${x.atom}</td><td>${shift(x)}</td><td title="${x.distance}">${brief(x.distance)}</td></tr>`
    }).join('')}</tbody></table>
    ${count>pageSize?`<div class="pn-pager row between">
      ${tool('periodicPrev','上一页','back',c.page?'':'disabled')}
      <select id="pn-page" aria-label="镜像表分页">${Array.from({length:Math.ceil(count/pageSize)},(_,i)=>
        option(i,`${i*pageSize+1}–${Math.min(count,(i+1)*pageSize)} / ${count} 项`,c.page)).join('')}</select>
      ${tool('periodicNext','下一页','next',start+pageSize<count?'':'disabled')}</div>`:''}`
}
function filtered(c) {
  return c.v.images.slice(0,c.v.shells[c.shell].count).filter(x=>
    !c.filter||(c.filter==='shift'?x.shift.some(Boolean):c.filter==='self'?x.atom===c.v.center:x.atom===Number(c.filter))
  ).map(x=>x.id)
}
function locate(c,id,focus='') {
  let i=c.ids.indexOf(id)
  if(i<0) {
    c.filter=''
    c.ids=filtered(c)
    $('#pn-filter',c.root).value=''
    i=c.ids.indexOf(id)
  }
  if(i<0) return
  c.index=id
  $('[data-act=periodicLocate]',c.root).textContent='在图中查看 #'+id
  const page=Math.floor(i/pageSize)
  if(c.page!==page) {
    c.page=page
    $('#pn-list',c.root).innerHTML=table(c)
  }
  for(const el of $$('[data-act=periodicSelect]',c.root)) {
    el.setAttribute('aria-pressed',String(Number(el.dataset.i)===id))
    el.closest('tr').classList.toggle('pn-active',Number(el.dataset.i)===id)
  }
  const expanded=$('#pn-detail details',c.root)?.open
  $('#pn-detail',c.root).innerHTML=describe(c)
  if(expanded) $('#pn-detail details',c.root).open=true
  c.map?.refresh()
  if(focus) {
    const target=$(focus==='row'?`[data-act=periodicSelect][data-i="${id}"]`:focus,c.root)
    target?.focus({preventScroll:true})
    target?.scrollIntoView({block:'nearest'})
  }
}
function shell(c,i) {
  c.shell=i
  c.filter=''
  c.page=-1
  const {v}=c,s=v.shells[i]
  for(const b of $$('[data-act=periodicShell]',c.root)) b.setAttribute('aria-pressed',String(Number(b.dataset.i)===i))
  $('#pn-summary',c.root).innerHTML=`<strong>${s.count} 个镜像 · ${s.atom_count} 个不同原子编号</strong>
    <span>非零平移 ${s.shifted_count} 个，其中中心自身像 ${s.self_count} 个</span>`
  c.ids=filtered(c)
  const area=$('#pn-table',c.root)
  if(s.count) {
    const atoms=[...new Set(v.images.slice(0,s.count).map(x=>x.atom))].sort((a,b)=>a-b)
    const n=v.images.slice(0,s.count).filter(x=>x.distance===v.images[0].distance).length
    area.innerHTML=`<div class="row between wrap pn-filter">
      <b>镜像表</b>
      <select id="pn-filter" aria-label="仅筛选列表">${option('','全部镜像','')}
        ${s.shifted_count?option('shift','非零平移'):''}${s.self_count?option('self','中心自身像'):''}
        ${atoms.map(n=>option(n,'原子 '+atom(c.st,n))).join('')}</select></div>
      <div id="pn-list"></div>
      ${btn('periodicLocate','在图中查看','','text')}
      <small>${n>1?`全表有 ${n} 个并列最近。`:''}h k l 是沿 a、b、c 的平移数。按 ↑ ↓ 逐项查阅，筛选只影响列表。</small>`
    locate(c,c.index&&c.index<=s.count?c.index:1)
  } else {
    c.index=0
    area.innerHTML='<p class="pn-empty">本档没有符合条件的镜像。未查找范围外的最近原子。</p>'
    $('#pn-detail',c.root).replaceChildren()
    c.map?.refresh()
  }
  $('[data-act=periodicFit]',c.root).disabled=!s.count
}

export function periodicController({state,api,endpoint,dialog,downloadPath}) {
  let active
  const live=c=>Boolean(c&&active===c&&c.root.isConnected&&c.p===state.project&&
    state.step===c.step&&c.p.updated_at===c.updated&&(c.p.selected_plan_id??null)===c.plan)
  function drop(c) {
    clearTimeout(c.timer)
    c.op?.abort()
    c.map?.destroy()
    c.map=c.v=c.op=null
    c.index=0
  }
  function destroy() {
    if(active) drop(active)
    active=null
  }
  function message(c,text='',error=false) {
    c.status.textContent=text
    c.status.classList.toggle('pn-error',error)
  }
  function busy(c,op) {
    c.op=op
    c.work.inert=Boolean(op)
    c.work.setAttribute('aria-busy',String(Boolean(op)))
    c.stop?.remove()
    c.stop=null
    if(op) {
      c.status.insertAdjacentHTML('afterend',btn('periodicStop','取消等待','','text'))
      c.stop=c.status.nextElementSibling
      c.stop.focus()
    }
  }
  function edit(c,problem='') {
    drop(c)
    busy(c,null)
    message(c,problem,Boolean(problem))
    const form=$('#pn-form',c.root)
    form.hidden=false
    $('#pn-view',c.root).replaceChildren()
    c.root.closest('dialog').classList.remove('pn-results')
    sync(c)
    c.root.closest('dialog').scrollTop=0
    const focus=problem?c.status:$('#pn-radii',c.root)
    focus.focus({preventScroll:true})
  }
  function open(trigger) {
    if(active||!trigger.isConnected||$('dialog').open) return
    const p=state.project,systems=periodicSystems(p)
    if(!systems.length||![1,2,3].includes(state.step)) return
    const c={trigger,p,systems,st:systems[0],step:state.step,updated:p.updated_at,plan:p.selected_plan_id??null,
      example:state.boot.examples?.find(x=>x.name==='晶体硅')?.systems?.[0]?.text?.trim()}
    dialog('周期近邻',`<div id="pn-root">
      <div class="row between wrap pn-progress"><span id="pn-status" tabindex="-1" role="status"></span></div>
      <div id="pn-work" aria-busy="false">${controls(c)}<div id="pn-view"></div></div>
    </div>`,'pn-modal')
    active=c
    c.root=$('#pn-root')
    c.work=$('#pn-work',c.root)
    c.status=$('#pn-status',c.root)
    inputFields(c)
    sync(c)
    $('#pn-form',c.root).oninput=e=>{
      if(!live(c)) return
      if(e.target.id==='pn-system') {
        const st=c.systems.find(s=>s.id===e.target.value)
        if(!st) return edit(c,invalid)
        c.st=st
        inputFields(c)
      }
      if(c.op||c.v) return edit(c,'条件已改变，请重新查找。')
      message(c)
      sync(c)
    }
    c.work.onchange=e=>{
      if(!live(c)||!c.v||c.op) return
      if(e.target.id==='pn-filter') {
        c.filter=e.target.value
        c.ids=filtered(c)
        c.page=-1
        locate(c,c.ids[0])
      }
      if(e.target.id==='pn-page') locate(c,c.ids[Number(e.target.value)*pageSize],'#pn-page')
    }
    c.work.onkeydown=e=>{
      if(!live(c)||c.op) return
      if(e.target.id==='pn-radii'&&e.key==='Enter') {
        e.preventDefault()
        $('[data-act=periodicPreview]',c.root).click()
      }
      if(!c.v||!e.target.matches('[data-act=periodicSelect]')) return
      const i=c.ids.indexOf(Number(e.target.dataset.i))
      const keys={ArrowUp:i-1,ArrowDown:i+1,Home:0,End:c.ids.length-1}
      if(!Object.hasOwn(keys,e.key)) return
      e.preventDefault()
      const id=c.ids[keys[e.key]]
      if(id) locate(c,id,'row')
    }
    c.work.onclick=e=>{
      const row=e.target.closest('[data-pn-id]')
      if(row&&!e.target.closest('button')&&live(c)&&c.v&&!c.op) $('button',row).click()
    }
    $('#pn-radii',c.root).focus({preventScroll:true})
  }
  function show(c,v,started) {
    c.until=started+v.expires_in*1000
    if(c.until<=Date.now()) return edit(c,expired)
    c.timer=setTimeout(()=>{if(live(c)&&c.v===v) edit(c,expired)},c.until-Date.now())
    c.v=v
    c.view=camera()
    $('#pn-form',c.root).hidden=true
    c.root.closest('dialog').classList.add('pn-results')
    $('#pn-view',c.root).innerHTML=panel(c)
    shell(c,Math.max(0,v.shells.findIndex(s=>s.count)))
    const name=id=>id?'#'+id+' '+atom(c.st,v.images[id-1].atom):'中心 '+atom(c.st,v.center)
    c.map=mountMap($('#pn-map',c.root),{
      current:v,data:()=>({count:v.shells[c.shell].count,focus:c.index,view:c.view,name}),
      select:id=>{if(live(c)&&c.v===v&&!c.op&&Date.now()<c.until) locate(c,id)}
    })
    c.root.closest('dialog').scrollTop=0
    $('[data-act=periodicShell][aria-pressed=true]',c.root).focus({preventScroll:true})
  }

  async function request(c,save) {
    let q
    try {q=read(c)} catch {return edit(c,invalid)}
    if(save&&(!c.v||Date.now()>=c.until||!same(q,c.query))) return edit(c,expired)
    const started=Date.now(),op=new AbortController()
    const current=()=>live(c)&&c.op===op
    message(c,save?'正在核对原件并整理全部半径…':'正在本机核对输入，查找周期镜像…')
    busy(c,op)
    try {
      const v=await api(endpoint(route+(save?'download':'preview')),save?{...q,preview_id:c.v.preview_id}:q,
        save?{attachment:archive}:false,op.signal)
      if(!current()) return
      if(!same(q,read(c))) return edit(c,invalid)
      if(save) {
        const magic=new Uint8Array(await v.slice(0,4).arrayBuffer())
        if(!current()) return
        if(Date.now()>=c.until) return edit(c,expired)
        if(magic.join(',')!=='80,75,3,4') return edit(c,invalid)
        const url=URL.createObjectURL(v)
        downloadPath(url,archive)
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        busy(c,null)
        message(c,'已重核原件并请求下载。')
        $('[data-act=periodicDownload]',c.root).focus()
      } else {
        if(!checkedImages(c.st,q,v,c.p.files)) return edit(c,invalid)
        c.query=q
        message(c)
        busy(c,null)
        show(c,v,started)
      }
    } catch(e) {
      if(!live(c)||op.signal.aborted||c.op&&c.op!==op) return
      edit(c,problem(e))
    }
  }
  function act(button) {
    const action=button.dataset.act,c=active
    if(action==='periodicOpen') return open(button)
    if(!live(c)||!button.isConnected||!c.root.contains(button)) return
    if(action==='periodicStop'&&c.stop===button) return edit(c,'已取消等待，未写入项目。')
    if(c.op) return
    if(!c.v) {
      if(action==='periodicPreview') return request(c,false)
      if(action==='periodicExample') {
        $('#pn-center',c.root).value='1'
        $('#pn-element',c.root).value=''
        $('#pn-radii',c.root).value=sample
        sync(c)
        message(c)
        $('#pn-radii',c.root).focus()
      }
      return
    }
    if(Date.now()>=c.until) return edit(c,expired)
    const i=Number(button.dataset.i)
    if(action==='periodicEdit') return edit(c)
    if(action==='periodicDownload') return request(c,true)
    if(action==='periodicLocate') {
      $('#pn-map',c.root).focus({preventScroll:true})
      $('.pn-picture',c.root).scrollIntoView({block:'center'})
      return
    }
    if(action==='periodicSelect') return locate(c,i,'row')
    if(action==='periodicShell') return shell(c,i)
    if(action==='periodicPrev'||action==='periodicNext') {
      const page=c.page+(action==='periodicPrev'?-1:1)
      return locate(c,c.ids[page*pageSize],'#pn-page')
    }
    const keys={periodicFit:'fit',periodicReset:'0',periodicIn:'+',periodicOut:'-'}
    if(Object.hasOwn(keys,action)) c.map.command(keys[action])
  }
  return {destroy,act,get trigger(){return active?.trigger}}
}
