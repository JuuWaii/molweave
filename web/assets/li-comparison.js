import { $, btn, esc, option, warnings } from './ui.js'
import { completeBatch } from './batch.js'
import { lithiumPlan } from './lithium.js'
import { digest, sha } from './precision.js'
import { draftXYZ } from './scene.js'

const plan='xtb-gfn2'
const pid=x=>typeof x==='string'&&/^[a-f0-9]{32}$/.test(x)
const rid=x=>typeof x==='string'&&/^[a-f0-9]{12}$/.test(x)
const text=x=>typeof x==='string'&&Boolean(x.trim())
const notes=v=>Array.isArray(v?.warnings)&&v.warnings.every(x=>typeof x==='string')
const unique=items=>new Set(items).size===items.length
const gas=x=>typeof x==='string'&&['','气相','真空','无','无溶剂','gas','vacuum','gas phase','none'].includes(x.trim().toLowerCase())
const empty=x=>x===undefined||(Array.isArray(x)&&x.length===0)
const fixed=x=>x&&(x.periodic===false||x.periodic===undefined)&&empty(x.cell)&&
  (x.pbc===undefined||(Array.isArray(x.pbc)&&x.pbc.length===3&&x.pbc.every(b=>b===false)))&&
  gas(x.solvent===undefined?'':x.solvent)&&[undefined,null,''].includes(x.solvent_model)
const cluster=x=>fixed(x)&&['complex','primary'].includes(x.role)&&x.format==='xyz'&&x.charge===1&&x.multiplicity===1&&empty(x.fragments)
const original=['input_sha256','raw_sha256','output_sha256']

// A display gate for old projects too. The service must replay the batch and recheck each proposed geometry.
export function canCompareLi(p,r) {
  if(r?.batch_source!=='trajectory'||r.comparison||r.association||!pid(p?.id)||p.selected_plan_id!==plan||
    p.li_pbe0_reason||!fixed(p)||p.systems?.length!==1||p.structures?.length!==1||
    !cluster(p.systems[0])||!cluster(p.structures[0])||p.systems[0].role!==p.structures[0].role||
    !completeBatch(r,p)||!sha(r.origin_sha256)||r.origin_sha256!==p.results.find(x=>x.run_id===r.source_run_id)?.origin_sha256||
    r.frames.some(f=>!text(f.tblite)||!original.every(k=>sha(f[k])))) return false
  const elements=p.structures[0].atoms.map(a=>a.element)
  const count=elements.reduce((n,e)=>n+({H:1,C:6,Li:3,O:8})[e],-1)
  return elements.length<=24&&elements.filter(e=>e==='Li').length===1&&elements.includes('O')&&
    Number.isInteger(count)&&count>=2&&count<=80&&count%2===0
}
const frameLabel=f=>`原帧 ${f.source_index} · 批内 ${f.frame_index}`
const time=stamp=>text(stamp)&&Number.isFinite(Date.parse(stamp))?new Date(stamp).toLocaleString('zh-CN'):'时间未记录'
const number=(v,n=8)=>v===0?'0':String(Number(v.toPrecision(n)))
const sourceError='原帧或批次信息已变化。请关闭窗口，重新打开原项目核对。'

export async function liFrameDraft(p,r,index,v) {
  const f=r.frames.find(x=>x.source_index===index),s=v?.project?.systems?.[0]
  if(!f||v?.plan_id!==lithiumPlan||v.run_id!==r.run_id||v.source_run_id!==r.source_run_id||
    v.source_index!==index||v.frame_index!==f.frame_index||!text(v.xyz)||v.xyz.length>100000||
    !sha(v.sha256)||v.sha256!==f.frame_sha256||!notes(v)||!fixed(v.project)||!cluster(s)||
    Object.keys(v.project).some(k=>!['name','direction','solvent','systems'].includes(k))||
    v.project.systems.length!==1||s.text!==v.xyz||!text(v.project.name)||!text(v.project.direction)||
    v.sha256!==await digest(v.xyz)) throw Error(sourceError)
  const atoms=draftXYZ(v.xyz)?.atoms
  if(!atoms||atoms.length!==p.structures[0].atoms.length||atoms.some((x,i)=>x.element!==p.structures[0].atoms[i].element))
    throw Error(sourceError)
  return v.project
}

export function liRuns(target,r,v) {
  if(!target||!pid(target.id)||v?.project_id!==target.id||v.name!==target.name||!text(v.version)||
    v.run_id!==r.run_id||!notes(v)||!Array.isArray(v.runs)||
    v.runs.some(x=>!rid(x?.run_id)||!Number.isFinite(x.energy_eh)||!sha(x.source_sha256))||
    !unique(v.runs.map(x=>x.run_id))) throw Error('项目或运行记录不符，请重新选择本机项目。')
  return v
}

export function liPairs(r,chosen) {
  const frames=r.frames.filter(f=>chosen.has(f.source_index))
  const pairs=frames.map(f=>{
    const source_index=f.source_index,{project_id,run_id}=chosen.get(source_index)
    if(!pid(project_id)||!rid(run_id)) throw Error('请逐帧核对项目并选择运行记录，或清除未完成的行。')
    return {source_index,project_id,run_id}
  })
  if(pairs.length<2||pairs.length!==chosen.size||pairs.length>8) throw Error('请至少匹配两个不同的原帧。')
  if(!unique(pairs.map(x=>x.project_id))||!unique(pairs.map(x=>x.run_id))) throw Error('请为不同原帧选择不同项目与运行记录。')
  return pairs
}

// Bind the response to the exact, explicitly chosen records. Recheck both independent zeros on that subset.
export function liComparison(p,r,chosen,v) {
  const pairs=liPairs(r,chosen)
  const invalid=()=>{throw Error('返回的构型、项目、能量或独立零点与所选记录不符，无法对照。请重新核对。')}
  if(v?.geometry!=='fixed'||v.charge!==1||v.multiplicity!==1||v.atom_count!==r.atom_count||
    v.coordinate_tolerance_angstrom!==5.01e-9||v.kj_mol_per_eh!==2625.49964||
    v.xtb?.project_id!==p.id||v.xtb.version!==p.version||v.xtb.basis!==r.basis||v.xtb.run_id!==r.run_id||v.xtb.source_run_id!==r.source_run_id||
    v.xtb.method!=='GFN2-xTB'||v.xtb.medium!=='gas'||v.xtb.electronic_temperature_k!==300||v.xtb.accuracy!==.1||
    v.xtb.max_iter!==250||!text(v.xtb.tblite)||!text(v.pbe0?.pyscf)||v.pbe0.method!=='PBE0'||
    v.pbe0.basis!=='def2-SVP'||v.pbe0.medium!=='gas'||v.pbe0.reference!=='RKS'||v.pbe0.grid_level!==3||
    v.pbe0.conv_tol!==1e-10||v.pbe0.max_cycle!==80||v.pbe0.density_fitting!==false||v.pbe0.threads!==1) invalid()
  if(!text(v?.preview_id)||v.project_id!==p.id||v.run_id!==r.run_id||v.source_run_id!==r.source_run_id||
    v.frame_count!==r.frame_count||v.matched_count!==pairs.length||!notes(v)||!Array.isArray(v.rows)||
    v.rows.length!==pairs.length||!Array.isArray(v.projects)||v.projects.length!==pairs.length) invalid()
  v.rows.forEach((row,i)=>{
    const pair=pairs[i],choice=chosen.get(pair.source_index)
    const frame=r.frames.find(x=>x.source_index===pair.source_index)
    const project=v.projects.find(x=>x?.source_index===pair.source_index)
    if(!row||!project||Object.keys(pair).some(k=>row[k]!==pair[k]||project[k]!==pair[k])||
      row.xtb_frame_sha256!==frame.frame_sha256||row.pbe0_source_sha256!==choice.source_sha256||
      !sha(row.xtb_frame_sha256)||!sha(row.pbe0_source_sha256)||!sha(row.pbe0_geometry_sha256)||
      row.version!==choice.version||v.xtb.tblite!==frame.tblite||row.project_id===p.id||
      original.some(k=>!sha(row['pbe0_'+k])||row['xtb_'+k]!==frame[k])||
      project.name!==choice.name||project.version!==choice.version||row.frame_index!==frame.frame_index||
      !Number.isFinite(row.pbe0_energy_eh)||row.pbe0_energy_eh!==choice.energy_eh||row.xtb_energy_eh!==frame.energy_eh||
      !Number.isFinite(row.max_delta_angstrom)||row.max_delta_angstrom<0||row.max_delta_angstrom>5.01e-9) invalid()
  })
  for(const method of ['xtb','pbe0']) {
    const energy=method+'_energy_eh',relative=method+'_relative_kj_mol'
    const min=Math.min(...v.rows.map(x=>x[energy]))
    const zero=v.rows.find(x=>x.source_index===v[method+'_zero_source_index'])
    if(!zero||zero[energy]!==min||zero[relative]!==0||v.rows.some(x=>!Number.isFinite(x[relative])||x[relative]<0||
      Math.abs((x[energy]-min)*2625.49964-x[relative])>1e-8)) invalid()
  }
  return v
}

export function liTable(v) {
  const max=Math.max(...v.rows.flatMap(x=>[x.xtb_relative_kj_mol,x.pbe0_relative_kj_mol]))||1
  const cell=(x,m)=>{
    const e=x[m+'_energy_eh'],d=x[m+'_relative_kj_mol']
    return `<td class="${m}" title="ΔE ${d} kJ/mol · ${e} Eₕ"><strong>${number(d)}</strong>
      <meter aria-hidden="true" value="${d}" min="0" max="${max}"></meter><small>${number(e,10)}</small></td>`
  }
  return `<div class="row between wrap"><h3>同构型能量对照</h3><span class="badge">覆盖 ${v.matched_count} / ${v.frame_count} 帧</span></div>
    <p>各自在这 ${v.matched_count} 帧内归零。GFN2-xTB 零点为原帧 ${v.xtb_zero_source_index}，PBE0 零点为原帧 ${v.pbe0_zero_source_index}。</p>
    <table class="li-energy"><caption>粗体为 ΔE（kJ/mol），下方为总能（Eₕ）</caption>
      <thead><tr><th>原帧<br><small>批内号</small></th><th>GFN2-xTB</th><th>PBE0<br><small>def2-SVP</small></th></tr></thead>
      <tbody>${v.rows.map(x=>`<tr data-li-result="${x.source_index}"><th scope="row">${x.source_index}<small>批内 ${x.frame_index}</small></th>
        ${cell(x,'xtb')}${cell(x,'pbe0')}</tr>`).join('')}</tbody></table>
    <small>条长按两列相对能的最大值统一缩放。1 Eₕ = 2625.49964 kJ/mol。微小能差可能受数值设置影响。</small>
    <details class="li-raw"><summary>核对所选项目、记录和原始数值</summary>
      <p>气相 · +1 · 单重态 · ${v.atom_count} 原子 · 逐分量容差 5.01 × 10⁻⁹ Å</p>
      <small>源项目 ${esc(v.project_id)} · v${esc(v.xtb.version)} · 批次 ${esc(v.run_id)} · 轨迹 ${esc(v.source_run_id)}</small>
      <small>tblite ${esc(v.xtb.tblite)} · 300 K · accuracy 0.1 · 最多 250 轮</small>
      <small>PySCF ${esc(v.pbe0.pyscf)} · RKS · level 3 · 阈值 10⁻¹⁰ · 最多 80 轮 · 无密度拟合</small>
      ${v.rows.map(x=>{
        const point=v.projects.find(z=>z.source_index===x.source_index)
        return `<section><strong>${frameLabel(x)} · ${esc(point.name)}</strong>
          <small>项目 ${esc(point.project_id)} · v${esc(point.version)} · 记录 ${esc(x.run_id)}</small>
          <small>最大坐标分量差 ${x.max_delta_angstrom} Å</small>
          <p>GFN2-xTB　${x.xtb_energy_eh} Eₕ · ${x.xtb_relative_kj_mol} kJ/mol</p>
          <p>PBE0　${x.pbe0_energy_eh} Eₕ · ${x.pbe0_relative_kj_mol} kJ/mol</p></section>`
      }).join('')}</details>
    ${warnings(v.warnings)}
    <small>确认后复核原件并下载 CSV、JSON、中文说明和校验清单。仅本次有效，不写回任何项目。</small>
    <div class="row wrap end">${btn('liCompareEdit','调整选择','edit','outline')}${btn('liCompareZip','下载本次对照 ZIP','download','primary')}</div>`
}

function chooser(r) {
  return `<div class="stack" id="li-work">
    <small>GFN2-xTB · ${r.frame_count} 帧 · 气相固定几何<br>批次 ${esc(r.run_id)} · 轨迹 ${esc(r.source_run_id)}</small>
    <section class="li-prepare">
      <h3>按原帧新建 PBE0 草稿</h3>
      <p>每次选一个原帧。仅带入未经松弛或对齐的原始构型。另建项目后需重新选择方案并授权。</p>
      <div class="row wrap"><label for="li-source-index">原始帧号</label>
        <select id="li-source-index">${option('','请选择原帧','')}${r.frames.map(f=>option(f.source_index,frameLabel(f))).join('')}</select>
        ${btn('liFrameDraft','带入独立草稿','plus','outline','disabled')}</div>
    </section>
    <section class="li-existing">
      <h3>对照已有 PBE0 结果</h3>
      <p>给至少两个原帧分别指定已完成的单锂项目和运行记录。仅在本机核对原子顺序、坐标、电荷、自旋和气相设置，不运行引擎。</p>
      <div id="li-list">${btn('liPickProjects','选择本机项目','folder','primary')}</div>
    </section>
    <div id="li-output" class="stack" tabindex="-1"></div>
  </div>`
}

function projectForm(r,projects) {
  if(!projects.length) return '<p class="warning">未找到已选单锂 PBE0 方案的其他项目。请先按原帧建立独立项目并完成单点计算。</p>'
  const options=projects.map(x=>option(x.id,`${x.name} · ${x.id.slice(0,8)} · ${time(x.updated_at)}`)).join('')
  return `<small>仅核对你点选的项目。批内号表示提交顺序，留空的行不参与对照。</small>
    ${r.frames.map(f=>`<section class="li-pick" data-li-source="${f.source_index}">
      <div class="li-pick-line"><strong>原帧 ${f.source_index}<small>批内 ${f.frame_index}</small></strong>
        <select aria-label="${frameLabel(f)} 的 PBE0 项目" aria-describedby="li-target-${f.source_index}" data-li-project>
          ${option('','不参与 · 请选择项目','')}${options}</select>
        ${btn('liReadRuns','核对记录','search','outline',`disabled aria-label="核对原帧 ${f.source_index} 所选项目的记录"`)}
      </div>
      <small class="li-target" id="li-target-${f.source_index}"></small>
      <div class="li-runs"></div>
    </section>`).join('')}
    <small id="li-guidance"></small>
    <div class="row between wrap li-review"><small id="li-note" role="status"></small>
      ${btn('liComparePreview','核对并对照','layers','primary','disabled')}</div>`
}

function runForm(f,v) {
  if(!v.runs.length) return '<p>没有通过原件复核的成功单点。请更换项目，或清空本行。</p>'
  return `<label>选择原帧 ${f.source_index} 的 PBE0 记录
      <select aria-describedby="li-point-${f.source_index}" data-li-run>${option('','请选择已复核的运行记录','')}${v.runs.map(x=>option(x.run_id,
        `${x.run_id} · ${time(x.recorded_at)} · ${number(x.energy_eh,10)} Eₕ`)).join('')}</select></label>
      <small class="li-point" id="li-point-${f.source_index}"></small>`
}

export function liCompareController({state,api,endpoint,busy,dialog,replaceDraft,fresh,toast,downloadPath}) {
  let active
  const destroy=()=>{active=null}
  const current=c=>c&&active===c&&state.project===c.p&&c.box.isConnected&&c.p.selected_plan_id===plan
  const row=(c,f)=>$('[data-li-source="'+f.source_index+'"]',c.box)
  const common=c=>({plan_id:plan,run_id:c.r.run_id})
  const call=(path,body,zip=false)=>api(endpoint('/xtb/li/'+path),body,zip)
  function start() {
    const p=state.project,items=p.results.filter(r=>canCompareLi(p,r))
    if(items.length===1) return open(p.results.indexOf(items[0]))
    if(!items.length) throw Error(sourceError)
    dialog('选择完整轨迹批次',`<div class="choices">${items.map(r=>btn('liCompareOpen',
      `<span>批次 ${r.run_id} · ${time(r.recorded_at)}<small>原帧 ${r.indices.join('、')}</small></span>`,
      'layers','',`data-i="${p.results.indexOf(r)}"`)).join('')}</div>`)
  }
  function open(index) {
    const p=state.project,r=p.results[index]
    if(!canCompareLi(p,r)) throw Error(sourceError)
    dialog('原帧复算与 PBE0 对照',chooser(r),'li-modal')
    active={p,r,box:$('#li-work'),records:new Map(),projects:[],ticket:null}
    $('#li-source-index').focus({preventScroll:true})
  }
  function draft() {
    const c=active
    if(!current(c)) return
    const source=Number($('#li-source-index').value)
    const f=c.r.frames.find(x=>x.source_index===source)
    if(!f) throw Error('请先按原始帧号选取构型。')
    return replaceDraft(()=>busy('正在复核原帧与单锂簇条件…',async()=>{
      if(state.project!==c.p||!canCompareLi(c.p,c.r)) throw Error(sourceError)
      const view=await call('draft',{...common(c),source_index:source})
      const item=await liFrameDraft(c.p,c.r,source,view)
      if(state.project!==c.p) throw Error(sourceError)
      fresh(item,true,{planId:lithiumPlan,label:frameLabel(f)+' · 拟复算 PBE0'})
      toast(`${frameLabel(f)} 已带入独立草稿。原项目保留，尚未计算。${view.warnings.join(' ')}`)
    }))
  }
  function pick() {
    const c=active
    if(!current(c)) return
    return busy('正在获取本机项目摘要…',async()=>{
      const boot=await api('/api/bootstrap')
      if(!current(c)) return
      if(!Array.isArray(boot.projects)) throw Error('未取得本机项目摘要，请重试。')
      c.projects=boot.projects.filter(x=>x?.selected_plan_id===lithiumPlan&&pid(x.id)&&x.id!==c.p.id&&text(x.name))
      if(!unique(c.projects.map(x=>x.id))) throw Error('项目编号重复，请检查本机项目。')
      $('#li-list').innerHTML=projectForm(c.r,c.projects)
      if(c.projects.length) reset(c)
    }).then(()=>{if(current(c)) $('[data-li-project]')?.focus()})
  }
  function selection(c) {
    const choices=new Map()
    for(const f of c.r.frames) {
      const scope=row(c,f),id=$('[data-li-project]',scope).value
      if(!id) continue
      const records=c.records.get(f.source_index),run=$('[data-li-run]',scope)?.value
      const item=records?.runs.find(x=>x.run_id===run)
      if(records?.project_id!==id||!item) throw Error(`请为原帧 ${f.source_index} 核对并选择记录，或清空该行。`)
      choices.set(f.source_index,{...item,project_id:id,name:records.name,version:records.version})
    }
    return {choices,pairs:liPairs(c.r,choices)}
  }
  function reset(c) {
    c.ticket=null
    $('#li-output').replaceChildren()
    const button=$('[data-act=liComparePreview]'),note=$('#li-note')
    if(!button) return
    button.disabled=true
    $('#li-guidance').textContent=[...new Set([...c.records.values()].flatMap(v=>v.warnings))].join(' ')
    try {
      const {pairs}=selection(c)
      button.disabled=false
      note.textContent=`已指定 ${pairs.length} / ${c.r.frame_count} 帧 · 待核对构型`
    } catch(error) {note.textContent=error.message}
  }
  function input(el) {
    const c=active
    if(!current(c)||!c.box.contains(el)) return
    if(el.id==='li-source-index') $('[data-act=liFrameDraft]').disabled=!el.value
    const scope=el.closest('[data-li-source]')
    if(el.matches('[data-li-project]')) {
      const target=c.projects.find(x=>x.id===el.value)
      $('.li-target',scope).textContent=target?`${target.name} · ${target.id}`:''
      c.records.delete(Number(scope.dataset.liSource))
      $('.li-runs',scope).replaceChildren()
      $('[data-act=liReadRuns]',scope).disabled=!el.value
    }
    if(el.matches('[data-li-run]')) {
      const item=c.records.get(Number(scope.dataset.liSource))?.runs.find(x=>x.run_id===el.value)
      $('.li-point',scope).textContent=item?`${item.run_id} · ${time(item.recorded_at)} · ${item.energy_eh} Eₕ`:''
    }
    reset(c)
  }
  async function read(button) {
    const c=active,scope=button.closest('[data-li-source]')
    if(!current(c)||!scope) return
    const f=c.r.frames.find(x=>x.source_index===Number(scope.dataset.liSource))
    const project=$('[data-li-project]',scope),target=c.projects.find(x=>x.id===project.value)
    if(!target||!f) throw Error('请先选择本机项目。')
    const box=$('.li-runs',scope)
    c.records.delete(f.source_index)
    box.replaceChildren()
    reset(c)
    await busy('正在复核所选项目的本地原件…',async()=>{
      const view=liRuns(target,c.r,await call('runs',{...common(c),project_id:target.id}))
      if(!current(c)||project.value!==target.id) return
      c.records.set(f.source_index,view)
      $('.li-target',scope).textContent=`${view.name} · v${view.version} · ${view.project_id}`
      box.innerHTML=runForm(f,view)
      reset(c)
    }).catch(error=>{
      if(current(c)&&project.value===target.id) {
        box.innerHTML=warnings([error.message])
        project.focus()
      }
      throw error
    })
    if(current(c)) ($('[data-li-run]',scope)||project).focus()
  }
  async function preview() {
    const c=active
    if(!current(c)) return
    reset(c)
    const {choices,pairs}=selection(c)
    $('#li-note').textContent='正在核对构型与两侧原件…'
    await busy('正在核对所选原帧与两侧原件…',async()=>{
      const result=await call('preview',{...common(c),pairs})
      if(!current(c)||JSON.stringify(selection(c).pairs)!==JSON.stringify(pairs)) return
      const table=liComparison(c.p,c.r,choices,result)
      $('#li-output').innerHTML=liTable(table)
      c.ticket={preview_id:table.preview_id,pairs}
      $('#li-note').textContent=`已核对 ${pairs.length} / ${c.r.frame_count} 帧 · 可下载本次对照`
    }).catch(error=>{
      if(current(c)) $('#li-note').textContent='核对未通过。'+error.message
      throw error
    })
    if(current(c)&&c.ticket) {
      $('#li-output').focus({preventScroll:true})
      $('#li-output').scrollIntoView({block:'start'})
    }
  }
  function edit() {
    if(!current(active)) return
    reset(active)
    $('[data-li-project]').focus()
  }
  async function download() {
    const c=active
    if(!current(c)||!c.ticket) return
    const ticket=c.ticket
    c.ticket=null
    $('[data-act=liCompareZip]').disabled=true
    $('#li-note').textContent='正在复核并生成对照 ZIP…'
    try {
      if(JSON.stringify(ticket.pairs)!==JSON.stringify(selection(c).pairs)) throw Error(sourceError)
      await busy('正在重新核对并生成 ZIP…',async()=>{
        const blob=await call('download',{...common(c),...ticket,confirmed:true},true)
        if(!current(c)) return
        if(blob.size<22||await blob.slice(0,2).text()!=='PK') throw Error('未收到有效的对照 ZIP，请重新核对。')
        const url=URL.createObjectURL(blob)
        downloadPath(url,'MolWeave-Li-comparison-'+c.r.run_id+'.zip')
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        $('#li-note').textContent='已生成 ZIP · 再次下载请重新核对'
        toast('已生成对照 ZIP。再次下载请重新核对。')
      })
    } catch(error) {
      if(current(c)) {
        reset(c)
        $('#li-note').textContent='下载未完成，请重新核对。'
      }
      throw error
    }
  }
  return {destroy,input,actions:{liCompareStart:start,liCompareOpen:button=>open(Number(button.dataset.i)),
    liFrameDraft:draft,liPickProjects:pick,liReadRuns:read,liComparePreview:preview,liCompareEdit:edit,liCompareZip:download}}
}
