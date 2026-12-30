// Source ids bind a comparison. A title, an equal set of coordinates or a
// matching record number in another trajectory never establish that binding.
import { $, btn, esc, icon, option, warnings } from './ui.js'
import { checkGeometry, clearGeometry, geometryAction, matchesGeometry, metricForm, showGeometry } from './frame-geometry.js'
import { frameSource } from './frame-project.js'
import { sha } from './precision.js'

const pid=x=>typeof x==='string'&&/^[a-f0-9]{32}$/.test(x)
const rid=x=>typeof x==='string'&&/^[a-f0-9]{12}$/.test(x)
const positive=(x,max)=>Number.isSafeInteger(x)&&x>=1&&x<=max
const label=x=>typeof x==='string'&&x.trim().length>0&&x.length<=256&&!/[\p{Cc}\p{Cf}<>]/u.test(x)
const time=value=>Number.isFinite(Date.parse(value))?new Date(value).toLocaleString('zh-CN'):'时间未记录'

// Show enough of each short id to distinguish even identical project names.
// The full id remains searchable. No per-project requests during history search.
export function shortIds(items) {
  const ids=[...new Set(items.filter(pid))].sort()
  return new Map(ids.map((x,i)=>{
    let n=8
    while(n<32&&[ids[i-1],ids[i+1]].some(y=>y?.startsWith(x.slice(0,n)))) n+=2
    return [x,x.slice(0,n)]
  }))
}
const normalized=x=>x.normalize('NFKC').toLowerCase().replace(/\s+/g,'')
export function historyMatches(value,query) {
  const haystack=normalized(value)
  // A search for "原帧 1" must not include frames 10 or 11.
  const words=query.normalize('NFKC').trim().replace(/(原帧|原条)\s+(?=\d)/g,'$1').split(/\s+/)
  return words.every(part=>/^(原帧|原条)\d+$/.test(part)?
    (haystack.match(/(?:原帧|原条)\d+/g)||[]).includes(part):haystack.includes(normalized(part)))
}
export function projectHistory(projects) {
  const ids=shortIds(projects.map(x=>x.id))
  return projects.map((x,n)=>{
    const short=ids.get(x.id)
    const plan=label(x.selected_plan_id)?x.selected_plan_id:'未选方案'
    const method=label(x.method)?' · '+[x.method,x.basis].filter(label).map(esc).join(' / '):''
    const o=x.frame_summary
    const valid=pid(o?.source_project_id)&&/^s[1-8]$/.test(o.system_id)&&o.source_project_id!==x.id&&positive(o.frame,o.position==null?2000:100)&&(o.position==null||positive(o.position,100))&&
      (o.source==='trajectory'&&rid(o.source_run_id)||o.source==='sdf'&&o.source_run_id===null&&positive(o.position,100))
    const mapped=valid&&positive(o.position,100)
    const origin=valid?`<small class="project-origin">${o.source==='sdf'?'构型组':'轨迹'} · 原帧 ${o.frame}${mapped?' · SDF 原条 '+o.position:''} · 来自 ${ids.get(o.source_project_id)||o.source_project_id.slice(0,8)}${o.source==='trajectory'?' / '+o.source_run_id:''}</small>`:''
    return btn('open',`<span>
      <span class="row between wrap"><strong>${esc(x.name)}</strong>${short?`<code>#${short}</code>`:''}</span>
      <small class="project-method">${esc(plan)}${method}</small>${origin}
      <small>${esc(x.direction)} · ${esc(time(x.updated_at))}</small>
    </span>${icon('right')}`,'folder','',`data-i="${n}" data-project="${short?x.id:''}"`)
  }).join('')
}


const methods=['xtb','pbe0']
const names={xtb:'GFN2-xTB',pbe0:'PBE0/def2-SVP'}
const plans={xtb:['xtb-gfn2'],pbe0:['pbe0-svp','li-pbe0-svp']}
const sameJob=(a,b)=>a.project_id===b.project_id&&a.run_id===b.run_id
const slots=row=>[...row.xtb,...row.pbe0]
const cap=64,pageSize=10
const mismatch='无法核对来源、所选运行或能量，请重新查找并检查原项目与单点记录。'
const stale='原件或选择可能已变化，请重新查找。若仍无法核对，请重新打开原项目。'
const expired='对照预览已过期，请重新核对所选记录。'
const requireMatch=ok=>{if(!ok) throw Error(mismatch)}
const safeNotes=v=>Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string'&&w.length<=2048)
function sourceMatches(src,s) {
  const {p,query:q,group,system,st,count,hash}=src
  return s?.source===q.source&&s.source_project_id===p.id&&s.source_version===p.version&&
    s.source_run_id===(q.source_run_id??null)&&s.system_id===q.system_id&&s.plan_id===q.plan_id&&
    s.group_sha256===(group?.group_sha256??null)&&s.source_sha256===hash&&sha(hash)&&
    s.frame_count===count&&s.atom_count===st.atoms.length&&
    s.charge===(system.charge??null)&&s.multiplicity===(system.multiplicity??null)
}
// Keep the original ordinals even for frames with neither kind of result.
export function energyList(src,v) {
  requireMatch(src&&sourceMatches(src,v?.source)&&Array.isArray(v.candidates)&&safeNotes(v))
  const rows=Array.from({length:src.count},(_,i)=>({
    frame:i+1,position:src.group?.frames[i].position??null,xtb:[],pbe0:[]
  }))
  const jobs=new Set(),projects=new Map()
  for(const x of v.candidates) {
    requireMatch(positive(x?.frame,src.count)&&x.position===rows[x.frame-1].position&&
      pid(x.project_id)&&x.project_id!==src.p.id&&rid(x.run_id)&&sha(x.sha256)&&
      methods.includes(x.method)&&plans[x.method].includes(x.plan_id)&&
      typeof x.name==='string'&&Number.isFinite(Date.parse(x.updated_at))&&
      Number.isSafeInteger(x.charge)&&Math.abs(x.charge)<=999&&positive(x.multiplicity,999)&&
      (v.source.charge===null||v.source.charge===x.charge)&&
      (v.source.multiplicity===null||v.source.multiplicity===x.multiplicity))
    const id=x.project_id+':'+x.run_id,known=projects.get(x.project_id)
    requireMatch(!jobs.has(id)&&(!known||known.frame===x.frame&&known.plan_id===x.plan_id&&
      known.charge===x.charge&&known.multiplicity===x.multiplicity))
    jobs.add(id)
    projects.set(x.project_id,x)
    rows[x.frame-1][x.method].push(x)
  }
  return rows
}
const chosen=(row,m,picks)=>row[m].find(x=>picks.has(x))
export function energyChoices(rows,picks) {
  requireMatch(positive(picks.size,cap))
  const selections=[]
  for(const row of rows) for(const m of methods) {
    const x=chosen(row,m,picks)
    if(x) selections.push({project_id:x.project_id,run_id:x.run_id,sha256:x.sha256})
  }
  requireMatch(selections.length===picks.size)
  return selections
}
// A multi-run cell is never auto-resolved. A paired subset includes only
// rows where both sides are singletons or have been explicitly disambiguated.
export function energyBulk(rows,picks,common=false) {
  const next=new Set(common?[]:picks)
  for(const row of rows) {
    const pair=methods.map(m=>row[m].length===1?row[m][0]:chosen(row,m,picks))
    if(!common||pair.every(Boolean)) for(const x of pair) if(x) next.add(x)
  }
  return next
}

const factor=2625.49964
function checkMethod(rows,id,h) {
  const included=rows.filter(row=>row[id])
  if(!included.length) return requireMatch(!h)
  requireMatch(h?.count===included.length&&label(h.label)&&label(h.version)&&plans[id].includes(h.plan_id)&&
    (id==='xtb'?h.method==='GFN2-xTB'&&['xtb','tblite'].includes(h.engine):
      h.method==='PBE0'&&h.basis==='def2-SVP'&&h.engine==='pyscf'))
  const min=Math.min(...included.map(row=>row[id].energy_eh))
  const zeros=included.filter(row=>included.length>1&&row[id].energy_eh===min).map(x=>x.frame)
  requireMatch(Array.isArray(h.zero_frames)&&zeros.length===h.zero_frames.length&&zeros.every((x,i)=>h.zero_frames[i]===x))
  for(const x of included) {
    const e=x[id],d=e.relative_kj_mol
    requireMatch(included.length===1?d===null:Number.isFinite(d)&&d>=0&&
      (d===0)===(e.energy_eh===min)&&Math.abs(d-(e.energy_eh-min)*factor)<1e-8)
  }
}
export function checkEnergies(src,rows,picks,v) {
  const selected=rows.filter(r=>slots(r).some(x=>picks.has(x)))
  requireMatch(sourceMatches(src,v?.source)&&safeNotes(v)&&typeof v.preview_id==='string'&&
    /^[\w-]{32}$/.test(v.preview_id)&&v.expires_in===600&&Array.isArray(v.rows)&&
    v.rows.length===selected.length&&selected.length>0&&Array.isArray(v.methods)&&positive(v.methods.length,2)&&
    v.methods.every(h=>methods.includes(h?.id))&&new Set(v.methods.map(h=>h.id)).size===v.methods.length)
  requireMatch(distinct(picks)===1&&(v.eh_to_kj_mol===undefined||v.eh_to_kj_mol===factor)&&
    (v.graph_sha256===undefined||v.graph_sha256===(src.group?.graph_sha256??null))&&
    (v.file_sha256===undefined||v.file_sha256===(src.group?.file_sha256??null)))
  const headers=Object.fromEntries(v.methods.map(h=>[h.id,h]))
  let n=0
  v.rows.forEach((row,i)=>{
    const r=selected[i]
    requireMatch(row?.frame===r.frame&&row.position===r.position)
    for(const id of methods) {
      const x=chosen(r,id,picks),e=row[id]
      if(!x) {requireMatch(e===null);continue}
      const h=headers[id],frame=src.group?.frames[r.frame-1]
      requireMatch(e&&sameJob(e,x)&&h?.plan_id===x.plan_id&&Number.isFinite(e.energy_eh)&&
        (h.medium===undefined||h.medium==='gas')&&(h.charge===undefined||h.charge===x.charge)&&
        (h.multiplicity===undefined||h.multiplicity===x.multiplicity)&&
        sha(e.xyz_sha256)&&(!frame||frame.xyz_sha256===e.xyz_sha256)&&
        (e.record_sha256===undefined||e.record_sha256===(frame?.record_sha256??null)))
      n++
    }
    if(row.xtb&&row.pbe0) requireMatch(row.xtb.xyz_sha256===row.pbe0.xyz_sha256)
  })
  requireMatch(n===picks.size&&n<=cap)
  for(const id of methods) checkMethod(v.rows,id,headers[id])
  return v
}

const sourceTitle=src=>src.group&&src.query.source==='sdf'?'SDF 构型组':'轨迹 '+src.query.source_run_id
const frameTitle=r=>'原帧 '+r.frame+(r.position?' · SDF 原条 '+r.position:'')
const frameHead=r=>`<th scope="row">原帧 <b>${r.frame}</b>${r.position?' <small><span>SDF </span>原条 '+r.position+'</small>':''}</th>`
const heading=()=>'<thead><tr><th scope="col">帧号</th><th scope="col">GFN2-xTB</th><th scope="col">PBE0/<wbr>def2-SVP</th></tr></thead>'
const precision=(x,k)=>String(Number(x.toPrecision(k)))
const formatState=x=>`电荷 ${x.charge>0?'+':''}${x.charge} · 多重度 ${x.multiplicity}`
const distinct=choices=>new Set([...choices].map(formatState)).size
function resultCell(row,m,entry,max) {
  const e=entry[m]
  if(!e) return `<td class="dim">${row[m].length?'未选择':'未找到'}</td>`
  const d=e.relative_kj_mol
  return `<td data-energy="${m}" title="${d===null?'':d+' kJ/mol · '}${e.energy_eh} Eₕ">
    ${d===null?'<small>仅此一帧</small>':`<strong>${precision(d,7)}</strong>
      <meter aria-hidden="true" min="0" max="${max}" value="${d}"></meter>`}
    <span>${precision(e.energy_eh,11)} <small>Eₕ</small></span></td>`
}
function coverage(rows,m,v) {
  const h=v.methods.find(h=>h.id===m)
  const used=h?.count||0,found=rows.filter(r=>r[m].length).length
  return `<div><strong>${names[m]}</strong>　${used} / ${rows.length} 帧
    <small>${used>1?'零点 · 原帧 '+h.zero_frames.join('、'):used?'单帧只列总能':'本列无选择'}</small>
    <small>有候选未选 ${found-used} · 未找到 ${rows.length-found}</small></div>`
}
export function energyTable(rows,v) {
  const max=Math.max(...v.rows.flatMap(r=>methods.map(m=>r[m]?.relative_kj_mol||0)))||1
  const same=v.methods.length===2&&v.rows.every(r=>r.xtb&&r.pbe0)
  const note=v.methods.length!==2?'':same?'两列原帧相同。':'两列覆盖的帧不同，请分别解读。'
  const relative=v.methods.some(h=>h.count>1)
  return `<div class="energy-coverage">${methods.map(m=>coverage(rows,m,v)).join('')}</div>
    <p>${esc(note)}${relative?'各列按所选帧独立归零。':'单帧不计算相对能。'}仅列所选原帧。</p>
    <table class="energy-table">
      <caption>${relative?'粗体 ΔE（kJ/mol），按表内最大值缩放。':''}总电子能单位为 Eₕ。</caption>
      ${heading()}
      <tbody>${v.rows.map(r=>`<tr data-energy-row="${r.frame}">${frameHead(r)}
        ${methods.map(m=>resultCell(rows[r.frame-1],m,r,max)).join('')}</tr>`).join('')}</tbody>
    </table>
    <small>${relative?'以未舍入总能计算，1 Eₕ = 2625.49964 kJ/mol。':''}不跨方法相减总能。微小能差需谨慎核查，固定几何单点不能确定全局稳定性、自由能或能垒。</small>`
}
function record(c,x) {
  return `<span><strong>${esc(x.name)}</strong>
    <small>项目 ${c.short.get(x.project_id)} · 运行 ${x.run_id}</small>
    <small>${formatState(x)} · 更新于 ${esc(time(x.updated_at))}</small></span>`
}
function cell(c,r,m) {
  const list=r[m],title=frameTitle(r)+' · '+names[m]
  if(!list.length) return '<span class="dim">未找到</span>'
  const multi=list.length>1
  const item=(x,i)=>`<label class="energy-record">
    <input type="${multi?'radio':'checkbox'}" name="${m}-${r.frame}" value="${i}" data-energy-pick="${m}" data-frame="${r.frame}"
      aria-label="${title} · ${esc(x.name)} · 项目 ${c.short.get(x.project_id)} · 运行 ${x.run_id} · ${formatState(x)}"
      ${c.picks.has(x)?'checked':''}>
      ${record(c,x)}</label>`
  if(!multi) return item(list[0],0)
  const x=chosen(r,m,c.picks)
  return `<details class="energy-multiple"><summary>${list.length} 条 · ${x?'已选 '+x.run_id:'请手选'}</summary>
    <div role="group" aria-label="${title} 的运行记录">
      <label class="energy-record"><input type="radio" name="${m}-${r.frame}" value="-1" data-energy-pick="${m}" data-frame="${r.frame}"
        ${x?'':'checked'} aria-label="${title} · 不选">不选</label>${list.map(item).join('')}</div></details>
    <div class="energy-current">${x?record(c,x):''}</div>`
}
const filters=[
  ['available','有候选',r=>r.xtb.length||r.pbe0.length],
  ['both','两法均有',r=>r.xtb.length&&r.pbe0.length],
  ['multi','需手选',r=>r.xtb.length>1||r.pbe0.length>1],
  ['all','全部原帧',()=>true]
]
function filtered(c) {
  return c.rows.filter(filters.find(f=>f[0]===c.filter)[2])
}
const noteList=notes=>notes.length?`<details class="energy-warnings"><summary>核对说明 · ${notes.length}</summary>${warnings(notes)}</details>`:''
const start=()=>btn('energyStart','选帧另建项目','plus','text')
const reload=()=>btn('energyRefresh','<span>重新查找</span>','reset','text')
function editor(c) {
  const candidates=c.list.candidates
  if(!candidates.length) return `<div class="energy-empty stack">
    <h3>未找到适用的单点记录</h3>
    <p>请从这里选一帧另建项目，选择并运行气相 GFN2-xTB 或适用的 PySCF PBE0/def2-SVP 单点。完成后回到这个入口查找。</p>
    <small>只核对从本组或本次轨迹直接建立的项目。同一文件的其他轨迹、单点批次和松弛结果均不合并。</small>
    ${noteList(c.list.warnings)}
    <div class="row wrap">${start()}${reload()}</div></div>`
  const rows=filtered(c),pages=Math.ceil(rows.length/pageSize)
  const frameRows=rows.slice(c.page*pageSize,(c.page+1)*pageSize)
  const options=filters.map(([key,label,test])=>{
    const n=c.rows.filter(test).length
    return n?option(key,label+' · '+n+' 帧',c.filter):''
  }).join('')
  const singles=energyBulk(rows,new Set())
  const pageOnly=singles.size>cap
  const common=energyBulk(c.rows,c.picks,true)
  const possible=c.rows.some(r=>r.xtb.length&&r.pbe0.length)
  return `<div class="stack energy-editor">
    <small>找到 ${candidates.length} 条候选。每帧每种方法最多选一条，勾选后核对原件。未找到仅表示本机没有适用候选。</small>
    ${noteList(c.list.warnings)}
    <div class="row wrap between energy-tools">
      <div class="row wrap">
        <select aria-label="筛选原帧" id="energy-filter">${options}</select>
        ${pages>1?`<select aria-label="翻页" id="energy-page">${Array.from({length:pages},(_,i)=>option(i,'第 '+(i+1)+' / '+pages+' 页',c.page)).join('')}</select>`:''}
      </div>
      <div class="row wrap">
        ${btn('energyBulk',pageOnly?'勾选本页唯一项':'勾选唯一项','plus','text',singles.size?'':'disabled')}
        ${possible?btn('energyCommon','仅选共有帧','layers','text',common.size>cap?'disabled':''):''}
        ${btn('energyClear','清空','','text')}
      </div>
    </div>
    <small>批量勾选${pageOnly?'本页':'筛选内'}的唯一记录，多条需手选。${possible?'「仅选共有帧」替换当前选择，保留两列都能确定的帧。':''}${common.size>cap?'共有帧超过上限，请分批勾选。':''}</small>
    <table class="energy-picker">${heading()}<tbody>${frameRows.map(r=>`<tr data-frame-row="${r.frame}">${frameHead(r)}
      ${methods.map(m=>`<td data-method="${m}"><span class="energy-mobile">${names[m]}</span>${cell(c,r,m)}</td>`).join('')}</tr>`).join('')}</tbody></table>
    <div class="row wrap between energy-footer">
      <span id="energy-selected" role="status"></span>
      ${btn('energyPreview','核对所选单点','check','primary','disabled')}
    </div>
    <div class="row between wrap">${start()}${reload()}</div></div>`
}
function result(c) {
  const v=c.view
  return `<section class="stack energy-results">
    <div class="row between wrap">
      <div><h3>气相固定几何 · 单点电子能</h3><small>${formatState(c.picks.values().next().value)}</small></div>
      <div class="row wrap">${btn('energyEdit','调整选择','edit','text')}${btn('energyMetric','按几何量看能量','ruler','outline')}${btn('energyZip','下载对照 ZIP','download','primary')}</div>
    </div>
    ${energyTable(c.rows,v)}
    <details id="energy-raw"><summary>逐帧核对总能、原件摘要和运行号</summary>
      ${v.methods.map(h=>`<small>${names[h.id]} · ${h.id==='xtb'?'tblite':'PySCF'} ${esc(h.version)} · ${esc(h.plan_id)}</small>`).join('')}
      <small>原项目 ${c.src.p.id} · MolWeave ${esc(c.src.p.version)} · 多帧 SHA-256　${v.source.source_sha256}</small>
      ${v.rows.map(r=>`<section><strong>${frameTitle(r)}</strong>
        <small>所选 XYZ · SHA-256　${(r.xtb||r.pbe0).xyz_sha256}</small>
        ${methods.filter(m=>r[m]).map(m=>{
          const e=r[m],x=chosen(c.rows[r.frame-1],m,c.picks)
          return `<p>${names[m]}　${e.energy_eh} Eₕ${e.relative_kj_mol===null?'':' · '+e.relative_kj_mol+' kJ/mol'}</p>
            <small>${esc(x.name)} · ${formatState(x)} · 项目 ${e.project_id} · 运行 ${e.run_id}</small>`
        }).join('')}</section>`).join('')}
    </details>
    ${noteList(v.warnings)}
    <small>下载前再次复核原件。ZIP 含 CSV、JSON、来源记录与校验清单，不写入项目。</small>
  </section>`
}

// Identify a rejected selection without echoing arbitrary service errors or file paths.
function problemFor(c,e) {
  if(e.message===mismatch) return mismatch
  if(e.httpStatus===422) return '无法对照这组记录。请核对原帧、电子态和计算设置，调整选择或重新查找。'
  if(e.httpStatus!==409) return '本次核对未完成，请检查本机服务后重试。'
  const match=/^原帧 ([1-9]\d{0,3}) 的 (GFN2-xTB|PBE0) 记录未通过核验。/.exec(e.message)
  if(match) {
    const method=match[2]==='PBE0'?'pbe0':'xtb'
    const x=[...c.picks].find(item=>item.frame===Number(match[1])&&item.method===method)
    if(x) return `${frameTitle(x)} 的 ${names[method]} 运行 ${x.run_id} 未通过核验。请检查该项目的输入、日志和归档文件，或调整选择。`
  }
  if(e.message==='同列的引擎、数值库版本、方案或参数不同，请分开核对。')
    return '同一列的引擎、数值库版本、方案或参数不一致。请调整选择，分开核对。'
  return stale
}

const pending={list:'正在本机查找同源项目…',preview:'正在逐项核对来源、输入、日志和电子能…',download:'正在重新核验并准备 ZIP…'}
export function energyController({state,api,endpoint,dialog,closeModal,openFrame,downloadPath}) {
  let active
  const live=c=>Boolean(c&&c===active&&c.work.isConnected&&state.project===c.src.p&&state.step===c.step&&
    state.project.updated_at===c.src.query.updated_at&&state.project.selected_plan_id===c.src.query.plan_id)
  function destroy() {
    if(!active) return
    clearTimeout(active.timer)
    clearGeometry(active)
    active.op?.abort()
    active=null
  }
  function message(c,msg,error=false) {
    c.status.textContent=msg
    c.status.classList.toggle('sdf-alert',error)
  }
  function progress(c,op) {
    c.op=op
    c.work.inert=Boolean(op)
    c.work.setAttribute('aria-busy',String(Boolean(op)))
    // Give each request its own cancel control. Rapidly unhiding a previous
    // button can leave it non-focusable in WebKit after a failed preview.
    c.stop?.remove()
    c.stop=null
    if(op) {
      c.status.insertAdjacentHTML('afterend',btn('energyStop','取消等待','','text'))
      c.stop=c.status.nextElementSibling
    }
  }
  function updateCount(c) {
    const count=$('#energy-selected',c.work)
    if(!count) return
    const n=c.picks.size,xtb=[...c.picks].filter(x=>x.method==='xtb').length
    const conflict=distinct(c.picks)>1
    count.textContent=conflict?'所选电荷或多重度不同，请统一电子态。':
      `已选 ${n} / ${cap} 条 · GFN2-xTB ${xtb} · PBE0 ${n-xtb}${n?' · '+formatState(c.picks.values().next().value):''}`
    count.classList.toggle('sdf-alert',conflict)
    $('[data-act=energyClear]',c.work).disabled=!n
    $('[data-act=energyRefresh] span',c.work).textContent=n?'清空选择并重新查找':'重新查找'
    $('[data-act=energyPreview]',c.work).disabled=!n||conflict
  }
  function edit(c,focus) {
    clearTimeout(c.timer)
    clearGeometry(c)
    c.view=null
    c.work.innerHTML=c.list?editor(c):`<div class="row wrap">${reload()}${start()}</div>`
    updateCount(c)
    if(focus) ($(focus,c.work)||c.work).focus({preventScroll:true})
  }
  function stop(c,text='已取消等待。') {
    c.op?.abort()
    progress(c,null)
    edit(c)
    message(c,text,true)
    c.status.focus()
  }
  function change(c,e) {
    if(!live(c)||c.view||c.op) return
    const el=e.target
    message(c,'')
    if(el.id==='energy-filter'||el.id==='energy-page') {
      if(el.id==='energy-filter') {c.filter=el.value;c.page=0}
      else c.page=Number(el.value)
      return edit(c,'#'+el.id)
    }
    const m=el.dataset.energyPick
    if(!methods.includes(m)) return
    const r=c.rows[Number(el.dataset.frame)-1],x=el.checked?r[m][Number(el.value)]:null
    const old=chosen(r,m,c.picks)
    if(x&&!old&&c.picks.size>=cap) {
      el.checked=false
      if(el.type==='radio') $('input[value="-1"]',el.closest('td')).checked=true
      return message(c,'一次最多选择 64 条。请先移除一些记录。',true)
    }
    c.picks.delete(old)
    if(x) c.picks.add(x)
    const cell=el.closest('td')
    if(r[m].length>1) {
      $('summary',cell).textContent=r[m].length+' 条 · '+(x?'已选 '+x.run_id:'请手选')
      $('.energy-current',cell).innerHTML=x?record(c,x):''
    }
    updateCount(c)
  }
  function pick(c,action) {
    const current=filtered(c)
    const common=action==='energyCommon'
    const scope=energyBulk(current,new Set()).size>cap?current.slice(c.page*pageSize,(c.page+1)*pageSize):current
    const picks=action==='energyClear'?new Set():energyBulk(common?c.rows:scope,c.picks,common)
    if(picks.size>cap) return message(c,'合计超过 64 条，已保留原选择。请清空或手选所需项。',true)
    if(common&&!picks.size) return message(c,'请先为共同帧中的多条记录手选运行。原选择已保留。',true)
    c.picks=picks
    if(common) {c.page=0;c.filter='both'}
    edit(c,'[data-act='+action+']')
    message(c,common?'已选两法均能确定的 '+picks.size/2+' 帧。':'')
  }
  function show(c,v,started) {
    c.view=checkEnergies(c.src,c.rows,c.picks,v)
    c.until=started+v.expires_in*1000
    if(Date.now()>=c.until) return stop(c,expired)
    c.work.innerHTML=result(c)
    c.timer=setTimeout(()=>{if(live(c)&&c.view===v) stop(c,expired)},c.until-Date.now())
    c.work.focus({preventScroll:true})
    $('dialog').scrollTop=0
  }
  async function request(c,kind,metric) {
    if(!live(c)||c.op) return
    const svg=kind==='geometry/svg',zip=kind==='download'||kind==='geometry/download'
    const file=svg||zip
    const name=svg?'MolWeave-frame-geometry.svg':metric?'MolWeave-frame-geometry.zip':'MolWeave-frame-energies.zip'
    if((file||metric)&&(!c.view||Date.now()>=c.until)) return stop(c,expired)
    const op=new AbortController(),started=Date.now(),body={...c.src.query}
    if(kind!=='list') body.selections=energyChoices(c.rows,c.picks)
    if(file||metric) body.preview_id=c.view.preview_id
    if(metric) {
      body.metric=metric
      if(file) body.geometry_id=c.geo.g.geometry_id
      if(svg) body.axis=c.geo.axis
    }
    if(kind==='list') {
      c.list=null
      c.picks.clear()
      c.work.replaceChildren()
    }
    progress(c,op)
    message(c,pending[kind]||(file?'正在核对几何和能量原件并准备下载…':'正在读取原帧，核对几何量与单点记录…'))
    c.stop.focus()
    const current=()=>live(c)&&op===c.op
    try {
      const v=await api(endpoint('/frame/energies/'+kind),body,file?{attachment:name}:false,op.signal)
      if(!current()) return
      if((metric||file)&&Date.now()>=c.until) return stop(c,expired)
      if(zip) {
        const bytes=new Uint8Array(await v.slice(0,4).arrayBuffer())
        if(!current()) return
        requireMatch(bytes.join(',')==='80,75,3,4')
        if(Date.now()>=c.until) return stop(c,expired)
      }
      if(metric) requireMatch(matchesGeometry(c,metric))
      if(svg) requireMatch(v.size>0&&body.axis===c.geo.axis)
      progress(c,null)
      message(c,'')
      if(kind==='list') {
        c.rows=energyList(c.src,v)
        c.short=shortIds(v.candidates.map(x=>x.project_id))
        c.list=v
        c.filter='available'
        c.page=0
        edit(c,'#energy-filter')
      } else if(file) {
        const url=URL.createObjectURL(v)
        downloadPath(url,name)
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        message(c,'已复核本次选择并请求下载。')
        $(svg?'[data-act=energySVG]':metric?'[data-act=energyData]':'[data-act=energyZip]',c.work).focus()
      } else if(metric) showGeometry(c,checkGeometry(c.src.st,c.view,metric,v))
      else show(c,v,started)
    } catch(e) {
      if(!live(c)||op.signal.aborted||c.op&&c.op!==op) return
      if(kind==='geometry'&&e.httpStatus===422) {
        progress(c,null)
        metricForm(c)
        message(c,'请检查原子编号、元素和截断距离，修改后再核对。',true)
        return
      }
      stop(c,metric&&!e.httpStatus?'无法核对原帧、几何量或对应单点，请重新核对所选记录。':problemFor(c,e))
    }
  }
  function open(trigger) {
    if(active||!trigger.isConnected||$('dialog').open) return
    const index=trigger.dataset.source==='sdf'?null:Number(trigger.dataset.i)
    const src=frameSource(state.project,index)
    if(!src||![1,2,3].includes(state.step)||index!==null&&state.step!==3) throw Error(mismatch)
    dialog('核对原帧单点能',`<section id="energy-review" class="stack">
      <div><strong>${esc(sourceTitle(src))} · ${src.count} 帧</strong>　${src.query.system_id} · ${src.st.atoms.length} 个原子 · #${src.p.id.slice(0,8)}
        <small>仅查从此入口另建的本机项目。构型组与轨迹分开核对，不重新计算，不写回项目。</small></div>
      <div class="row between wrap energy-status"><span id="energy-status" role="status" tabindex="-1"></span></div>
      <div id="energy-work" tabindex="-1"></div>
    </section>`,'energy-modal')
    const c=active={trigger,step:state.step,src,work:$('#energy-work'),status:$('#energy-status'),
      stop:null,picks:new Set()}
    c.work.onchange=e=>change(c,e)
    return request(c,'list')
  }
  function act(button) {
    const c=active,action=button.dataset.act
    if(action==='energyOpen') return open(button)
    if(!live(c)||!button.isConnected) return
    if(action==='energyStop'&&button===c.stop) return stop(c)
    if(c.op) return
    if(action==='energyZip') return request(c,'download')
    if(action==='energyEdit') {message(c,'');edit(c,'#energy-filter');$('dialog').scrollTop=0;return}
    if(c.view) {
      if(Date.now()>=c.until) return stop(c,expired)
      message(c,'')
      if(action==='energyTotals') {
        clearGeometry(c)
        c.work.innerHTML=result(c)
        $('dialog').scrollTop=0
        $('[data-act=energyMetric]',c.work).focus({preventScroll:true})
        return
      }
      return geometryAction(c,button,request)
    }
    if(action==='energyStart') {
      const trigger=$('[data-act=frameOpen]',c.trigger.parentElement)
      if(trigger) {closeModal();return openFrame(trigger)}
      return
    }
    if(action==='energyRefresh') return request(c,'list')
    if(action==='energyPreview') return request(c,'preview')
    if(['energyBulk','energyCommon','energyClear'].includes(action)) pick(c,action)
  }
  return {destroy,act,get trigger(){return active?.trigger}}
}
