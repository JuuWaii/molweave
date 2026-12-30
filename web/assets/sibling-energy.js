// Siblings belong to a verified saved description. Neither project titles
// nor geometry similarity are used to discover them or choose a calculation.
import {$,$$,btn,esc,warnings} from './ui.js'
import {sha} from './precision.js'
import {shortIds} from './frame-energy.js'
import {atomTable,axisEditor,axisInputs,axisMetric,axisReading,checkAxis,checkAxisAtoms,defaultMetric,
  markPoint,siblingAxis} from './sibling-geometry.js'

const maximum=12,perPage=6,filename='MolWeave-sibling-energy.zip'
const pid=s=>typeof s==='string'&&/^[a-f0-9]{32}$/.test(s)
const rid=s=>typeof s==='string'&&/^[a-f0-9]{12}$/.test(s)
const ticket=s=>typeof s==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(s)
const plain=(s,n=512)=>typeof s==='string'&&s.length<=n&&!/[\p{Cc}\p{Cf}]/u.test(s)
const time=s=>plain(s,64)&&Number.isFinite(Date.parse(s))
const stamp=s=>new Date(s).toLocaleString('zh-CN',{hour12:false})
const keys=(o,names)=>o&&typeof o==='object'&&!Array.isArray(o)&&
  Object.keys(o).length===names.length&&names.every(k=>Object.hasOwn(o,k))
const notes=items=>Array.isArray(items)&&items.every(t=>plain(t,1024))
const check=ok=>{if(!ok) throw Error('本次对照与项目或原件不一致，请重新查找。')}
const available=p=>!!p&&!p.reason&&p.runs.some(r=>!r.reason)
const projectFields=['project_id','created_at','updated_at','source','formula','atom_count','charge','multiplicity','xyz_sha256','plan_id','reason','runs']
const rowFields=['index','project_id','run_id','recorded_at','xyz_sha256','input_sha256','output_sha256','result_sha256','energy_eh','relative_kj_mol']

export function siblingSource(p) {
  const sys=p?.systems?.[0],o=p?.model_origin
  if(!pid(p?.id)||p.systems?.length!==1||sys?.id!=='s1') return null
  if(sys.format==='description'&&!o) return p.id
  return pid(o?.source_project_id)&&o.source_project_id!==p.id&&o.system_id===sys.id&&o.format===sys.format&&
    ['text','example'].includes(o.source)&&sha(o.structure_sha256)?o.source_project_id:null
}

export function siblingList(p,v) {
  const parent=siblingSource(p)
  check(parent&&keys(v,['parent_id','updated_at','projects','warnings'])&&v.parent_id===parent&&
    v.updated_at===p.updated_at&&notes(v.warnings)&&Array.isArray(v.projects))
  check(v.projects.length<=256)
  let count=0
  const seen=new Set([parent])
  for(const model of v.projects) {
    check(keys(model,projectFields)&&pid(model.project_id)&&!seen.has(model.project_id)&&
      time(model.created_at)&&time(model.updated_at)&&['text','example'].includes(model.source)&&
      plain(model.formula,256)&&Number.isSafeInteger(model.atom_count)&&model.atom_count>0&&
      [model.charge,model.multiplicity].every(n=>n===null||Number.isSafeInteger(n))&&
      (model.plan_id===null||plain(model.plan_id,128))&&sha(model.xyz_sha256)&&
      plain(model.reason)&&Array.isArray(model.runs))
    seen.add(model.project_id)
    count+=model.runs.length
    check(count<=1024)
    const runs=new Set()
    for(const r of model.runs) {
      check(keys(r,['run_id','recorded_at','sha256','reason'])&&rid(r.run_id)&&!runs.has(r.run_id)&&
        time(r.recorded_at)&&sha(r.sha256)&&plain(r.reason))
      runs.add(r.run_id)
    }
    if(available(model)) check(model.plan_id==='pbe0-svp'&&model.charge===0&&model.multiplicity===1)
  }
  return v
}

// Preserve the chosen reference by identity when an item moves.
export function siblingRequest(list,picks,reference) {
  check(picks.length>=2&&picks.length<=maximum&&picks.some(x=>x.project===reference))
  const seen=new Set()
  const selections=picks.map(({project,run})=>{
    const m=list.projects[project],r=m?.runs[run]
    check(available(m)&&r&&!r.reason&&!seen.has(m.xyz_sha256))
    seen.add(m.xyz_sha256)
    return {project_id:m.project_id,run_id:r.run_id,sha256:r.sha256}
  })
  return {updated_at:list.updated_at,selections,reference:1+picks.findIndex(x=>x.project===reference)}
}

// Only validate the readback. Never subtract rounded screen labels, or
// convert the two total energies to binary floats before checking the sign.
function decimal(s) {
  const parts=plain(s,90)&&/^([+-]?)(\d+)(?:\.(\d+))?(?:[Ee]([+-]?\d{1,3}))?$/.exec(s)
  check(parts&&Number.isFinite(Number(s))&&Math.abs(Number(parts[4]||0))<=100)
  const fraction=parts[3]||''
  return {value:BigInt(parts[1]+parts[2]+fraction),places:fraction.length-Number(parts[4]||0)}
}
const scaled=(v,places)=>v.value*10n**BigInt(places-v.places)
function differenceMatches(total,ref,delta) {
  const places=Math.max(total.places,ref.places,delta.places-5)
  return (scaled(total,places)-scaled(ref,places))*262549964n===scaled(delta,places+5)
}
export function siblingPreview(list,picks,reference,v,atoms,metric) {
  const req=siblingRequest(list,picks,reference)
  check(keys(v,['preview_id','expires_in','reference','method','basis','grid_level','charge','multiplicity','formula',
    'atom_count','versions','factor','rows','warnings',...(metric?['geometry']:[])])&&ticket(v.preview_id)&&Number.isSafeInteger(v.expires_in)&&
    v.expires_in>0&&v.expires_in<=600&&req.reference===v.reference&&v.method==='PBE0'&&v.basis==='def2-SVP'&&
    v.grid_level===3&&v.charge===0&&v.multiplicity===1&&v.factor===2625.49964&&notes(v.warnings)&&
    keys(v.versions,['pyscf','numpy','scipy','libxc'])&&Object.values(v.versions).every(s=>plain(s,100)&&s)&&
    Array.isArray(v.rows)&&v.rows.length===picks.length)
  const ref=decimal(v.rows[v.reference-1].energy_eh)
  v.rows.forEach((r,i)=>{
    const {project,run}=picks[i],m=list.projects[project],entry=m.runs[run]
    check(keys(r,rowFields)&&r.index===i+1&&r.project_id===m.project_id&&r.run_id===entry.run_id&&
      r.recorded_at===entry.recorded_at&&r.xyz_sha256===m.xyz_sha256&&m.formula===v.formula&&m.atom_count===v.atom_count&&
      sha(r.input_sha256)&&sha(r.output_sha256)&&sha(r.result_sha256)&&
      differenceMatches(decimal(r.energy_eh),ref,decimal(r.relative_kj_mol)))
  })
  if(metric) checkAxis(checkAxisAtoms(list,picks,atoms),metric,v.geometry)
  return v
}

const action=(id,title,style='outline',attrs='',icon='')=>btn('sibling'+id,title,icon,style,attrs)
const locate=(c,i)=>{
  const model=c.list.projects[i],id=model?.project_id||c.list.parent_id
  if(id===c.p.id) return '<small class="se-here">当前项目</small>'
  return action('Project',model?'打开':'打开原问题','text',`data-project="${i}" aria-label="打开${model?'项目':'原问题'} #${c.ids.get(id)}"`)
}
const shortHash=h=>h.slice(0,10)
const origin=m=>m.source==='example'?'示例':'自备'
function editor(c) {
  const list=c.list.projects,total=list.filter(available).length
  return `<div class="row between wrap se-head">
    <div><b>原问题 #${c.ids.get(c.list.parent_id)}</b> · 已补结构 ${list.length} 个 · 有候选运行 ${total} 个</div>
    <div class="row">${locate(c,-1)}${action('Refresh','清空并重新查找','text','','reset')}</div>
  </div>
  <p class="se-hint">选择 2–12 个项目，各选一次运行。仅比较同一原问题下的气相中性单重态、固定几何 PySCF 单点，PBE0/def2-SVP · RKS · 网格 3。</p>
  ${warnings(c.list.warnings)}
  ${total<2?' <p class="se-alert">还需至少两份不同坐标的合格结果。请回原问题补充结构，或打开未算项目，核对方案后另行授权单点。</p>':''}
  ${!list.length?'':`<div class="se-grid">
    <div class="se-candidates">
      <div class="row wrap se-filter">
        <input id="se-find" type="search" spellcheck="false" autocomplete="off" maxlength="96"
          value="${esc(c.find)}" placeholder="查短号、XYZ 摘要、时间或分子式" aria-label="查找同源项目或运行">
        <label class="check"><input id="se-only" type="checkbox" ${c.only?'checked':''}>仅看可选</label>
      </div>
      <div id="se-models"></div>
    </div>
    <section id="se-sequence" tabindex="-1" aria-label="对照顺序与参照"></section>
  </div>
  <div id="se-footer"></div>`}`
}
function runLine(c,m,i,r,j) {
  const item=c.picks.find(x=>x.project===i),picked=item?.run===j
  let reason=r.reason
  if(!reason&&!picked) {
    if(item) reason='先取消本项目的已选运行'
    else if(c.picks.some(x=>c.list.projects[x.project].xyz_sha256===m.xyz_sha256)) reason='相同坐标已选'
    else if(c.picks.length>=maximum) reason='最多选 12 个项目'
  }
  const info=`<span>运行 ${r.run_id} · ${esc(stamp(r.recorded_at))}${reason?' · '+esc(reason):''}</span>`
  return r.reason?`<small>${info}</small>`:
    `<label class="check se-run"><input type="checkbox" data-se-project="${i}" data-se-run="${j}" aria-describedby="se-m-${i}"
      ${picked?'checked':''} ${reason?'disabled':''}>${info}</label>`
}
function modelRows(c) {
  const words=c.find.trim().toLowerCase().replace(/^#/,'')
  const ids=c.list.projects.flatMap((m,i)=>{
    if(c.only&&!available(m)) return []
    const values=[m.project_id,m.xyz_sha256,m.formula,stamp(m.created_at),m.created_at,
      ...m.runs.flatMap(r=>[r.run_id,stamp(r.recorded_at),r.recorded_at])]
    return !words||values.some(v=>v.toLowerCase().includes(words))?[i]:[]
  })
  const pages=Math.ceil(ids.length/perPage)
  c.page=Math.max(0,Math.min(c.page,pages-1))
  const pager=pages>1?`<div class="row">${action('Page','上一页','text','data-step="-1" '+(!c.page?'disabled':''))}
    ${c.page+1} / ${pages}${action('Page','下一页','text','data-step="1" '+(c.page+1===pages?'disabled':''))}</div>`:''
  const models=ids.slice(c.page*perPage,(c.page+1)*perPage).map(i=>{
    const m=c.list.projects[i]
    return `<article class="se-model" data-se-model="${i}">
      <div class="row between wrap">
        <b id="se-m-${i}">${esc(m.formula)} · #${c.ids.get(m.project_id)} · ${origin(m)}</b>${locate(c,i)}
      </div>
      <small>XYZ ${shortHash(m.xyz_sha256)} · ${m.atom_count} 原子 · 创建 ${esc(stamp(m.created_at))}</small>
      ${m.reason?`<div class="se-reason">${esc(m.reason)}</div>`:m.runs.map((r,j)=>runLine(c,m,i,r,j)).join('')||
        '<small>没有可核对的成功单点，请打开项目检查。</small>'}
    </article>`
  }).join('')
  return `<div id="se-pages" tabindex="-1" class="row between wrap"><span role="status">${ids.length} 个项目 · 创建时间升序</span>${pager}</div>
    ${models||action('Reset','没有符合项，恢复全部','text')}${pager}`
}
function sequence(c) {
  const n=c.picks.length
  return `<div class="row between"><strong>对照顺序 · ${n} / ${maximum}</strong>${action('Clear','清空','text',n?'':'disabled')}</div>
    <p>按勾选顺序从左到右画点。选一个零点，移动后仍以该项目为参照。短号只用于本机定位。</p>
    ${n?c.picks.map(({project,run},i)=>{
      const m=c.list.projects[project],checked=project===c.reference
      const move=(title,symbol,step,disabled=false)=>action('Move',symbol,'outline',
        `data-slot="${i}" data-step="${step}" aria-label="第 ${i+1} 项${title}" title="${title}" ${disabled?'disabled':''}`)
      return `<div class="se-choice ${checked?'se-ref':''}">
        <label class="check"><input type="radio" name="se-reference" data-slot="${i}" ${checked?'checked':''}
          aria-label="以第 ${i+1} 项为参照"><span><b>${i+1} · #${c.ids.get(m.project_id)}</b>${checked?' · 参照':''}
          <small>运行 ${m.runs[run].run_id}</small></span></label>
        <div class="row">${move('前移','↑',-1,!i)}${move('后移','↓',1,i===n-1)}${move('移除','×',0)}</div>
      </div>`
    }).join(''):'<small>暂未选择。每条运行都需要手动勾选。</small>'}`
}
function footer(c) {
  return `<div class="row between wrap"><span role="status">${c.picks.length<2?'还需选 '+(2-c.picks.length)+' 个项目':'已选 '+c.picks.length+' 项'}${c.picks.length?' · 第 '+(1+c.picks.findIndex(x=>x.project===c.reference))+' 项为零点':''}</span>
    <div class="row wrap">${action('Sequence','调整顺序与参照','text',c.picks.length?'':'disabled')}
    ${action('Preview','核对并比较','primary',c.picks.length<2?'disabled':'')}</div></div>`
}

const signed=s=>Number(s)>0&&!s.startsWith('+')?'+'+s:s
function tick(n) {
  if(!n) return '0'
  const abs=Math.abs(n)
  return abs>=10000||abs<.001?n.toExponential(1):Number(n.toPrecision(3)).toString()
}

// Scale the display only. Exact values and ordinal controls remain in the
// adjacent table including for equal energies and deltas smaller than a pixel.
export function siblingPlot(v,compact=false) {
  const values=v.rows.map(r=>Number(r.relative_kj_mol))
  const width=compact?278:780,left=compact?63:96,right=width-15,mid=compact?86:106
  const span=Math.max(...values.map(Math.abs))
  const x=i=>left+i*(right-left)/(values.length-1)
  const y=n=>span?mid-n/span*(mid-24):mid
  const ticks=(span?[span,0,-span]:[0]).map(n=>`<line x1="${left-7}" y1="${y(n)}" x2="${right+7}" y2="${y(n)}"
      stroke="${n?'var(--edge)':'var(--dim)'}" ${n?'stroke-dasharray="4 3"':''}/>
    <text x="${left-12}" y="${y(n)+4}" text-anchor="end">${tick(n)}</text>`).join('')
  const dots=v.rows.map((r,i)=>{
    const cx=x(i),cy=y(values[i]),ref=r.index===v.reference
    return `<g data-se-dot="${i}" class="${ref?'se-zero':''}">
      <title>第 ${r.index} 项 · ${signed(r.relative_kj_mol)} kJ/mol${ref?' · 参照':''}</title>
      <line x1="${cx}" x2="${cx}" y1="${mid}" y2="${cy}" stroke="currentColor" stroke-width="2"/>
      ${ref?`<path d="M${cx} ${cy-7}l7 7 -7 7 -7 -7Z" fill="currentColor"/>`:
        `<circle cx="${cx}" cy="${cy}" r="4.5" fill="currentColor"/>`}
      <text x="${cx}" y="${mid*2}" text-anchor="middle">${r.index}</text>
      <rect x="${cx-9}" y="8" width="18" height="${mid*2}" fill="transparent"/>
    </g>`
  }).join('')
  return `<svg class="se-chart ${compact?'se-narrow':'se-wide'}" viewBox="0 0 ${width} ${mid*2+9}"
    aria-hidden="true" focusable="false">${ticks}${dots}</svg>`
}

function handPlot(v) {
  const same=v.rows.every(r=>Number(r.relative_kj_mol)===0)
  return `<figure class="se-figure">
      <div class="row between wrap"><b>相对电子能 ΔE · kJ/mol</b><span>◆ 第 ${v.reference} 项为参照</span></div>
      ${siblingPlot(v)}${siblingPlot(v,true)}
      <figcaption>横轴按所选顺序编号。${same?'各项打印能量相同。':''}点选图中序号或展开下表核对原件。横轴不代表反应路径。</figcaption>
    </figure>`
}

function output(c) {
  const v=c.view,versions=v.versions,g=v.geometry
  return `<div id="se-result" tabindex="-1">
    <div class="row between wrap"><strong>${esc(v.formula)} · ${v.rows.length} 个固定构型</strong>
      <div class="row wrap">
        ${g?action('Hand','重新核对手选顺序','text'):''}
        ${v.atom_count>=2?action('Axis',g?'修改几何横轴':'按几何量看能量','outline'):''}
        ${action('Edit','返回调整','text','','back')}</div></div>
    <p class="se-hint">气相 RKS PBE0 / def2-SVP · 积分网格 3 · 电荷 0 · 单重态 · 每项 ${v.atom_count} 个原子</p>
    ${g?siblingAxis(v):handPlot(v)}
    <p class="se-hint">ΔE =（本项电子能 − 第 ${v.reference} 项电子能）× ${v.factor}。正值高于参照，负值低于参照。请核对同编号原子。不能据此判定构型等价、稳定性、过渡态、势垒或速率。</p>
    <div class="se-table${g?' sa-results':''}">
      <div class="se-headings"><b>顺序 · 项目</b>${g?`<b>横坐标 / ${g.unit}</b>`:''}<b>电子能 / Eh</b><b>ΔE / kJ mol⁻¹</b></div>
      ${v.rows.map((r,i)=>`<details class="se-point ${r.index===v.reference?'se-ref':''}">
        <summary><span><b>${r.index}${r.index===v.reference?' · 参照':''}</b> #${c.ids.get(r.project_id)}</span>
          ${g?`<span class="sa-value"><small>横坐标</small>${axisReading(g,i)}</span>`:''}
          <span><small>电子能 / Eh</small>${r.energy_eh}</span>
          <strong><small>ΔE / kJ mol⁻¹</small>${signed(r.relative_kj_mol)}</strong></summary>
        <div class="se-evidence">
          <div class="row between wrap"><b>运行 ${r.run_id} · ${esc(stamp(r.recorded_at))}</b>${locate(c,c.picks[i].project)}</div>
          ${g?atomTable(c.atoms,g.metric,i,true)+action('Locate',g.values[i].value===null?'定位读数':'在图中定位','text',`data-slot="${i}"`):''}
          <small>在该项目的「结果图谱」按运行核对。下列摘要均为 SHA-256。</small>
          ${[['XYZ',r.xyz_sha256],['输入',r.input_sha256],['输出',r.output_sha256],['结果',r.result_sha256]].map(([key,value])=>
            `<div>${key} <code>${value}</code></div>`).join('')}
        </div></details>`).join('')}
    </div>
    <small>PySCF ${esc(versions.pyscf)} · NumPy ${esc(versions.numpy)} · SciPy ${esc(versions.scipy)} · Libxc ${esc(versions.libxc)}</small>
    ${warnings(v.warnings)}
    <div class="se-delivery row between wrap"><span>确认后重核原件，下载数表、矢量图、说明与校验。含能量和摘要，不含项目名、坐标或日志。</span>
      ${action('Export','下载对照 ZIP','primary','','download')}</div>
  </div>`
}
const focus=(el,block='nearest')=>{
  el?.focus({preventScroll:true})
  el?.scrollIntoView({block})
}
const waiting={atoms:'正在按所选顺序核对本机 XYZ 原件…',list:'正在查找同一原问题的补充项目…',preview:'正在核对模型、计算设置与单点原件…',export:'正在重核原件并准备 ZIP…'}
const problem={403:'授权无效。请刷新工作台，重新打开原问题。',409:'项目、记录或预览已变化。请重新查找并核对原件。',
  422:'请核对不同坐标、元素顺序、电子态、方法设置和软件版本。',413:'超过本次对照的规模限制，请减少选项。'}

export function siblingEnergy({state,api,endpoint,dialog,downloadPath,openProject}) {
  let current
  const live=c=>c&&c===current&&c.root.isConnected&&state.project===c.p&&c.step===state.step&&
    c.p.updated_at===c.revision&&c.p.selected_plan_id===c.plan
  const revoke=(c,key)=>{
    if(ticket(key)) api(c.url+'revoke',{preview_id:key}).catch(()=>{})
  }
  function drop(c) {
    clearTimeout(c.timer)
    revoke(c,c.view?.preview_id)
    c.view=null
    c.op?.abort()
    c.op=null
  }
  function destroy(){
    if(current) drop(current)
    current=null
  }
  function note(c,text='',error=false) {
    c.notice.textContent=text
    c.notice.classList.toggle('se-alert',error)
    if(text) focus(c.notice)
  }
  function draw(c,target) {
    if(!c.list?.projects.length) return
    $('#se-models',c.root).innerHTML=modelRows(c)
    $('#se-sequence',c.root).innerHTML=sequence(c)
    $('#se-footer',c.root).innerHTML=footer(c)
    if(target) focus($(target,c.work)||$('#se-sequence',c.work))
  }
  function edit(c,text='',error=false) {
    drop(c)
    c.atoms=c.metric=c.body=null
    c.work.inert=false
    c.work.setAttribute('aria-busy','false')
    c.stop.hidden=true
    c.work.innerHTML=c.list?editor(c):action('Refresh','重新查找','outline','','reset')
    draw(c)
    note(c,text,error)
    if(!text) focus(c.work,'start')
  }
  function start(c,kind) {
    drop(c)
    const op=c.op=new AbortController()
    c.work.inert=true
    c.work.setAttribute('aria-busy','true')
    c.stop.hidden=false
    note(c,waiting[kind])
    return op
  }
  function fail(c,e) {
    const code=e.httpStatus
    if(code===409||code===403) c.list=null
    const detail=(code===409||code===422)&&plain(e.message)&&e.message
    edit(c,detail||problem[code]||e.message||'未能完成核对，请重新查找。',true)
  }
  async function list(c) {
    c.picks=[]
    c.list=c.reference=null
    c.find=''
    c.only=false
    c.page=0
    c.work.replaceChildren()
    const op=start(c,'list')
    try {
      const v=await api(c.url+'list',{updated_at:c.revision},false,op.signal)
      if(!live(c)||op!==c.op) return
      c.list=siblingList(c.p,v)
      c.ids=shortIds([v.parent_id,...v.projects.map(m=>m.project_id)])
      edit(c)
    } catch(e) {
      if(live(c)&&op===c.op) fail(c,e)
    }
  }
  function point(c,i) {
    if(!c.view?.geometry||!c.view.rows[i]||c.op) return
    c.active=i
    markPoint(c.root,c.view,i,c.ids)
  }
  function coordinateTable(c) {
    const index=Number($('#sa-model',c.work).value)
    $('#sa-table',c.work).innerHTML=atomTable(c.atoms,c.metric,index)
  }
  function axisChange(c,el) {
    if(el.id==='sa-kind') {
      c.metric=defaultMetric(c.atoms.elements.length,el.value)
      $('#sa-inputs',c.work).innerHTML=axisInputs(c.atoms,c.metric)
    } else if(el.hasAttribute('data-sa-slot')) c.metric.atoms[Number(el.dataset.saSlot)]=Number(el.value)
    else if(el.id!=='sa-model') return
    note(c)
    coordinateTable(c)
  }
  async function axis(c) {
    const v=c.view,initial=v.geometry?.metric||defaultMetric(v.atom_count)
    c.atoms=null
    c.work.replaceChildren()
    const op=start(c,'atoms')
    try {
      const body=siblingRequest(c.list,c.picks,c.reference)
      const atoms=await api(c.url+'atoms',body,false,op.signal)
      if(!live(c)||op!==c.op) return
      c.atoms=checkAxisAtoms(c.list,c.picks,atoms)
      c.metric=axisMetric(initial.kind,initial.atoms,c.atoms.elements.length)
      c.work.innerHTML=axisEditor(c.atoms,c.metric,c.ids,body.reference)
      c.op=null
      c.work.inert=false
      c.work.setAttribute('aria-busy','false')
      c.stop.hidden=true
      note(c)
      focus($('#sa-kind',c.work))
    } catch(e) {
      if(live(c)&&op===c.op) fail(c,e)
    }
  }
  function measure(c) {
    try {
      const metric=axisMetric(c.metric.kind,c.metric.atoms,c.atoms.elements.length)
      return preview(c,metric)
    } catch(e) {note(c,e.message,true)}
  }
  async function preview(c,metric) {
    if(!metric) {
      c.atoms=c.metric=null
      c.work.replaceChildren()
    }
    const op=start(c,'preview'),issued=Date.now()
    let v
    try {
      const body=siblingRequest(c.list,c.picks,c.reference)
      if(metric) body.metric=metric
      // Even a cancelled preview can receive a ticket. Read and revoke it.
      v=await api(c.url+'preview',body)
      if(!live(c)||op!==c.op) return revoke(c,v?.preview_id)
      siblingPreview(c.list,c.picks,c.reference,v,c.atoms,metric)
      const expires=issued+1000*v.expires_in
      if(Date.now()>=expires) throw Error('核对已过期，请重新预览。')
      c.view=v
      const html=output(c)
      c.body=body
      c.expires=expires
      c.timer=setTimeout(()=>{
        if(live(c)&&c.view===v) edit(c,'核对已过期，请重新预览。',true)
      },expires-Date.now())
      c.op=null
      c.work.inert=false
      c.work.setAttribute('aria-busy','false')
      c.stop.hidden=true
      note(c)
      c.work.innerHTML=html
      if(metric) point(c,v.reference-1)
      focus($('#se-result',c.root),'start')
    } catch(e) {
      revoke(c,v?.preview_id)
      if(live(c)&&op===c.op) fail(c,e)
    }
  }
  async function download(c) {
    const v=c.view
    if(!v) return
    const req=siblingRequest(c.list,c.picks,c.reference)
    if(v.geometry) req.metric=axisMetric(c.metric.kind,c.metric.atoms,c.atoms.elements.length)
    if(Date.now()>=c.expires||JSON.stringify(req)!==JSON.stringify(c.body)) return edit(c,'预览已变化或过期，请重新核对。',true)
    // Keep the timer and revocation active while the server checks the files.
    const op=c.op=new AbortController()
    c.work.inert=true
    c.work.setAttribute('aria-busy','true')
    c.stop.hidden=false
    note(c,waiting.export)
    try {
      const blob=await api(c.url+'export',{...req,preview_id:v.preview_id,confirmed:true},{attachment:filename},op.signal)
      if(!live(c)||op!==c.op||c.view!==v) return
      if(Date.now()>=c.expires) throw Error('预览已过期，请重新核对。')
      const url=URL.createObjectURL(blob)
      downloadPath(url,filename)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      c.view=null
      edit(c,'已下载对照 ZIP。选择和参照已保留，再下载需重新核对。')
    } catch(e) {
      if(live(c)&&op===c.op) fail(c,e)
    }
  }
  function change(c,el) {
    if(!live(c)||c.view||c.op||!c.list) return
    if(c.atoms) return axisChange(c,el)
    const d=el.dataset
    if(el.id==='se-find'||el.id==='se-only') {
      c.find=$('#se-find',c.work).value
      c.only=$('#se-only',c.work).checked
      c.page=0
      return draw(c)
    }
    if(el.name==='se-reference') {
      c.reference=c.picks[Number(d.slot)].project
      return draw(c,`[name=se-reference][data-slot="${d.slot}"]`)
    }
    if(!el.hasAttribute('data-se-run')) return
    const project=Number(d.seProject),run=Number(d.seRun)
    if(el.checked) c.picks.push({project,run})
    else c.picks=c.picks.filter(x=>x.project!==project)
    if(!c.picks.some(x=>x.project===c.reference)) c.reference=c.picks[0]?.project
    note(c)
    draw(c,`[data-se-project="${project}"][data-se-run="${run}"]`)
  }
  function open(trigger) {
    const p=state.project
    if(!siblingSource(p)||current) return
    dialog('同源单点对照',`<section id="se-root">
      <div class="row wrap se-state"><div id="se-note" role="status" tabindex="-1"></div>
        ${action('Stop','取消等待','text','hidden')}</div>
      <div id="se-work" tabindex="-1"></div></section>`,'se-modal')
    const root=$('#se-root')
    const c=current={p,trigger,root,step:state.step,revision:p.updated_at,plan:p.selected_plan_id,url:endpoint('/sibling-energy/'),
      work:$('#se-work',root),notice:$('#se-note',root),stop:$('[data-act=siblingStop]',root)}
    root.oninput=e=>change(c,e.target)
    root.onfocusin=e=>{
      if(!live(c)||!c.view?.geometry||!e.target.matches('.se-point>summary')) return
      point(c,$$('.se-point',c.work).indexOf(e.target.parentElement))
    }
    root.onclick=e=>{
      const summary=e.target.closest('.se-point>summary')
      if(summary&&live(c)&&c.view?.geometry) point(c,$$('.se-point',c.work).indexOf(summary.parentElement))
      const hit=e.target.closest('[data-sa-dot]')
      if(hit&&live(c)&&c.view?.geometry&&!c.op) {
        const nearby=hit.dataset.near.split(',').map(Number)
        const selected=nearby.indexOf(c.active)
        return point(c,selected<0?Number(hit.dataset.saDot):nearby[(selected+1)%nearby.length])
      }
      const dot=e.target.closest('[data-se-dot]')
      if(!dot||!live(c)||!c.view||c.op) return
      const row=$$('.se-point',c.work)[Number(dot.dataset.seDot)]
      if(row) {row.open=true;focus($('summary',row))}
    }
    return list(c)
  }
  function act(button) {
    const {act:action,project,slot,step}=button.dataset
    if(action==='siblingOpen') return open(button)
    const c=current
    if(!live(c)||!c.root.contains(button)) return
    if(action==='siblingStop'&&c.op) return edit(c,'已取消等待。可重新核对。')
    if(c.op) return
    if(action==='siblingProject') {
      const id=project==='-1'?c.list.parent_id:c.list.projects[Number(project)]?.project_id
      if(pid(id)&&id!==c.p.id) return openProject(id)
      return
    }
    if(action==='siblingRefresh') return list(c)
    if(action==='siblingEdit') return edit(c)
    if(action==='siblingExport') return download(c)
    if(action==='siblingAxis'&&c.view) return axis(c)
    if(action==='siblingHand'&&c.atoms) return preview(c)
    if(action==='siblingMeasure'&&c.atoms&&!c.view) return measure(c)
    if(c.view?.geometry) {
      const n=c.view.rows.length
      if(action==='siblingStep') return point(c,(c.active+Number(step)+n)%n)
      if(action==='siblingLocate') {
        point(c,Number(slot))
        return focus($('#sa-figure',c.work),'start')
      }
      if(action==='siblingPoint') {
        const row=$$('.se-point',c.work)[c.active]
        row.open=true
        return focus($('summary',row),'start')
      }
    }
    if(c.view||!c.list) return
    if(action==='siblingPreview') return preview(c)
    if(action==='siblingPage') {
      c.page+=Number(step)
      return draw(c,'#se-pages')
    }
    if(action==='siblingReset') {
      c.find=''
      c.only=false
      c.page=0
      return edit(c)
    }
    if(action==='siblingSequence') return focus($('#se-sequence',c.work))
    if(action==='siblingClear') {
      c.picks=[]
      c.reference=null
      return draw(c,'#se-pages')
    }
    if(action==='siblingMove') {
      const i=Number(slot),target=i+Number(step)
      if(!c.picks[i]||!c.picks[target]) return
      const [moved]=c.picks.splice(i,1)
      if(step!=='0') c.picks.splice(target,0,moved)
      if(!c.picks.some(x=>x.project===c.reference)) c.reference=c.picks[0]?.project
      return draw(c,`[name=se-reference][data-slot="${Math.min(target,c.picks.length-1)}"]`)
    }
  }
  return {act,destroy,get trigger(){return current?.trigger}}
}
