import { matchesPointStart, pointOrigin, torsionChange } from './torsion-point.js'
import { lithiumDraft, lithiumPlan } from './lithium.js'
import { angstrom } from './distance.js'
import { $, btn, esc, icon, option, warnings } from './ui.js'
import { completeBatch, xtbSetup } from './batch.js'
import { draftXYZ, legend, Scene, sceneHTML } from './scene.js'

import { level, validSteps, configuration, startLabel, relaxationLabel, validRelaxation, refinementSource, sha } from './precision.js'
export { convergedRelax } from './precision.js'

const calc='xtb-relax',sp='xtb-gfn2'
const finite=Number.isFinite
const limits='只在气相沿当前起点寻找局部低能构型。即使达到力阈值，仍需频率分析验证极小值，不能据此推断自由能或反应路径。'
const termination={
  converged:'达到力阈值',step_limit:'已达步数上限',evaluation_limit:'已达评估次数上限',
  electronic_failure:'电子计算未成功',timeout:'达到时限',failed:'计算未完成'
}
export function canRelax(p,batch,precision='standard') {
  const spec=level(precision)
  if(!spec) return false
  if(batch?.engine===calc) return precision==='tight'&&refinementSource(p,batch)
  const atoms=p.structures[0]?.atoms?.length
  if(p.systems.length!==1||p.systems[0].multiplicity!==1||!Number.isInteger(p.systems[0].charge)||
    !atoms||atoms<2||atoms>spec.atoms||p.structures[0].periodic||p.structures[0].cell?.length) return false
  if(!batch) return p.selected_plan_id===sp
  return completeBatch(batch,p)&&batch.source==='xtb-batch'&&batch.system_id==='s1'&&batch.run_id&&
    batch.plan_id===p.selected_plan_id&&[sp,'rdkit-conformers'].includes(batch.plan_id)
}
export function relaxEntry(p,batch,index) {
  if(!canRelax(p,batch)) return ''
  if(batch) return btn('relaxOpen','从本批选一帧松弛','molecule','text relax-launch',`data-i="${index}"`)
  const o=pointOrigin(p)
  if(o) return `<div class="ts-relax row between wrap">
    <div><strong>GFN2-xTB 无约束松弛</strong>
      <small>可选标准或精细档。松弛会移动原子，单点计算保持几何不动。</small></div>
    ${btn('relaxOpen',`从第 ${o.position} 点松弛`,'molecule','primary')}
  </div>`
  return `<div class="batch-entry">
    <div class="row between wrap"><strong>局部几何松弛 <span class="optional">实验性</span></strong>
      ${btn('relaxOpen','以初始结构松弛','molecule','outline')}</div>
    <small>用 GFN2-xTB 计算的力调整几何。默认标准松弛，2–32 个原子可选精修。也可在结果页选已算批次或标准松弛末态。</small>
  </div>`
}
export function relaxRequest(p,origin,steps,frame,precision='standard') {
  if(!canRelax(p,origin,precision)) throw Error('请选择符合该精度的初始结构、完整批次或已收敛标准末态。')
  const spec=level(precision)
  if(!validSteps(steps,spec)) throw Error(`最大步数须为 1–${spec.max} 的整数。`)
  const base={plan_id:p.selected_plan_id,max_steps:steps}
  if(precision==='tight') base.precision=precision
  if(!origin) return {...base,source:'structure'}
  if(origin.engine===calc) return {...base,source:'relaxed',source_run_id:origin.run_id}
  if(!Number.isInteger(frame)||frame<1||frame>origin.frame_count) throw Error('请选择本批次中的一帧。')
  return {...base,source:'batch',source_run_id:origin.run_id,frame_index:frame}
}
export function checkRelaxPreview(p,origin,body,v) {
  const s=p.systems[0],point=origin?.frames?.[body.frame_index-1]
  const geometry=draftXYZ(v.xyz||'')
  if(!matchesPointStart(p,origin,v,geometry)) throw Error('松弛起点与所选扫描点的来源或几何不符，请重新核对项目。')
  if(!v.preview_id||v.plan_id!==body.plan_id||v.source!==body.source||!sha(v.source_sha256)||
     !canRelax(p,origin,body.precision)||configuration(v)!==level(body.precision)||
     (v.source_run_id??null)!==(body.source_run_id??null)||
     (body.source!=='batch'&&(v.frame_index!=null||v.source_index!=null))||
     (body.source==='relaxed'&&(origin?.engine!==calc||v.source_run_id!==origin.run_id||
       v.sha256!==origin.relaxed_sha256||v.source_sha256!==origin.relaxed_sha256))||
     (body.source==='batch'&&(!point||v.sha256!==point.frame_sha256||v.source_sha256!==origin.input_sha256||
       v.source_run_id!==origin.run_id||v.frame_index!==body.frame_index||v.source_index!==point.source_index))||
     v.system_id!=='s1'||v.charge!==s.charge||v.multiplicity!==1||v.method!=='GFN2-xTB'||
     !geometry||geometry.atoms.length!==v.atom_count||v.atom_count!==p.structures[0].atoms.length||
     geometry.atoms.some((a,i)=>a.element!==p.structures[0].atoms[i].element)||!sha(v.sha256)||
     v.max_steps!==body.max_steps) throw Error('本机返回的起点、精度、电子态或计算预算不符，请重新预览。')
  return geometry
}
const frameLabel=(batch,f)=>`帧 ${f.frame_index} · ${batch.batch_source==='distance'?angstrom(f.distance_angstrom):(batch.batch_source==='rdkit'?'代表 ':batch.batch_source==='trajectory'?'原帧 ':'原序 ')+f.source_index} · ΔE ${Number(f.relative_kj_mol.toPrecision(6))} kJ/mol${f.frame_index===batch.lowest_frame?' · 本批最低':''}`
const refresh=()=>`<div class="row between wrap"><small>仅核对起点和预算，不启动引擎。</small>
    ${btn('relaxPreview','预览起点','eye','primary')}</div>`
function cost(spec,steps) {
  return `最大原子力 ≤ ${spec.force} Eₕ/bohr，tblite 电子精度参数 ${spec.accuracy}。${validSteps(steps,spec)?
    '最多 '+(2*steps+1)+' 次评估，限时 600 秒。':'请输入范围内的整数步数。'}${spec.id==='tight'?
    '精修收紧力阈值和电子收敛设置，可能更慢，步数也可能更多。':''}`
}
function form(p,origin) {
  const refine=origin?.engine===calc,batch=refine?null:origin
  const spec=level(refine?'tight':'standard')
  const o=pointOrigin(p)
  const large=p.structures[0].atoms.length>level('tight').atoms
  return `<div class="batch-work">
    <div class="batch-view">${sceneHTML()}
      <small>${o&&!origin?'起点沿用原 RDKit 键图，后续几何需另行检查。':'预览本轮起点，连线按距离示意。'}运行会单独保存轨迹，原输入和历史结果保持不变。</small>
    </div>
    <div class="stack">
      <div><h3>${esc(p.systems[0].name)} · 气相单重态</h3><p>${limits}</p></div>
      ${refine?`<div class="refine-parent"><strong>起点 · ${esc(relaxationLabel(p,origin))}</strong>
        <small>使用这一条标准松弛的收敛末态，保留原结果。起点力为 ${Number(origin.max_force_eh_bohr.toPrecision(6))} Eₕ/bohr。</small></div>`:
        batch?`<label>本批次起点<select id="relax-frame">
        <option value="">请选择一帧</option>${batch.frames.map(f=>option(f.frame_index,frameLabel(batch,f))).join('')}</select></label>
        ${batch.batch_source==='distance'?'<small>起点来自刚性片段距离序列。松弛时解除距离条件，片段间距和内部几何均可变化。</small>':''}`:
        '<strong>起点 · 本项目已准备的初始结构</strong>'}
      ${o&&(!origin||refine&&origin.start_source==='structure')?`<small>原扫描第 ${o.position} 点 · ${o.atoms.join('–')} · 目标 ${o.target_deg}°。本轮不锁定二面角，能量差按所选精度重新计算。</small>`:''}
      <div class="relax-options">
        <label>精度<select id="relax-precision" ${refine||large?'disabled':''}>
          ${option('standard','标准 · 默认',spec.id)}${option('tight','精细松弛（精修）',spec.id)}
        </select></label>
        <label>最大步数 <span id="relax-range" class="optional">1–${spec.max} 步</span>
          <input id="relax-steps" type="number" min="1" max="${spec.max}" step="1" required value="${spec.steps}"></label>
      </div>
      ${large?'<small>精修只适用于 2–32 个原子，当前仅可使用标准松弛。</small>':''}
      <small id="relax-cost" role="status">${cost(spec,spec.steps)}</small>
      <div class="stack" id="relax-preview">${refresh()}</div>
    </div>
  </div>`
}
function confirmation(v,origin) {
  return `<section class="demo batch-confirm">
    <div class="row between wrap"><strong>${esc(v.method)} · ${level(v.precision).title} · ${v.atom_count} 个原子</strong>
      <span class="badge ${v.ready===true?'':'amber'}">${v.ready===true?'本机已配置':'仅预览'}</span></div>
    <dl>
      <div><dt>起点</dt><dd>${v.source==='relaxed'?'标准松弛末态':v.source==='batch'?`本批帧 ${v.frame_index} · ${origin?.batch_source==='distance'?angstrom(origin.frames[v.frame_index-1].distance_angstrom)+'，后续无约束':(origin?.batch_source==='trajectory'?'原帧 ':'来源序号 ')+v.source_index}`:'项目初始结构'}</dd></div>
      <div><dt>电荷 / 多重度</dt><dd>${v.charge} e / 1</dd></div>
      <div><dt>上限</dt><dd>${v.max_steps} 步 · ${v.max_evaluations} 次评估 · ${v.timeout} 秒</dd></div>
      <div><dt>最大原子力</dt><dd>≤ ${v.force_threshold_eh_bohr} Eₕ/bohr</dd></div>
    </dl>
    <small>初始计算和试探步均计入评估次数，轨迹只保留已接受点。未达到收敛条件会明确标注。</small>
    <details><summary>起点 XYZ、方法与假设</summary>
      <p>${esc(v.purpose)} · ${esc(v.basis)}</p>${(v.assumptions||[]).map(x=>`<small>${esc(x)}</small>`).join('')}
      <code>SHA-256　${esc(v.sha256)}</code><pre>${esc(v.xyz)}</pre>
    </details>
  </section>
  ${warnings(v.warnings)}
  ${v.ready===true?`<label class="check"><input type="checkbox" id="relax-consent">已核对起点、电子态和预算，同意本机 tblite 仅运行本次${level(v.precision).title}并保存输出。</label>
    <div class="row end">${btn('close','取消','','outline')}${btn('relaxRun','运行松弛','play','primary','disabled')}</div>`:xtbSetup}`
}
export function relaxReport(p,r,i,format,download,active) {
  if(r.engine!==calc) return ''
  const ok=validRelaxation(p,r),hasPoints=Boolean(r.history?.length)
  const change=torsionChange(p,r)
  const file=path=>p.files.find(f=>f.run_id===r.run_id&&f.path===`results/${r.run_id}/xtb-relax/analysis/${path}`)
  const action=ok&&sha(r.relaxed_sha256)&&file('relaxed.xyz')?.sha256===r.relaxed_sha256?btn('relaxUse','用此构型新建项目','plus','outline',`data-i="${i}"`):''
  const quantity=n=>finite(n)?`<span title="${n}">${esc(format(n))}</span>`:'—'
  const closeEnergy=finite(r.initial_energy_eh)&&finite(r.final_energy_eh)&&r.initial_energy_eh!==r.final_energy_eh&&
    format(r.initial_energy_eh)===format(r.final_energy_eh)
  const figs=p.figures.map((f,index)=>f.run_id!==r.run_id?'':btn('viewRunFigure',esc(f.title),'','',
    `data-i="${index}" aria-pressed="${index===active}"`)).join('')
  return `<section class="relax-report">
    <div class="row between wrap"><strong>${level(r.precision)?.title||'精度待核'} · ${esc(startLabel(p,r))}</strong>
      <span class="badge ${ok?'':'amber'}">${ok?'已达到力阈值':r.termination==='converged'?'按未收敛处理 · 来源或数值待核':'未收敛 · '+esc(termination[r.termination]||'待核查')}</span></div>
    ${r.start_source==='relaxed'?`<small>与原结果分别保存。能量差按本轮精细设置重新评估起点后计算。</small>`:''}
    <small>接受 ${esc(r.steps)} / ${esc(r.max_steps)} 步 · 评估 ${esc(r.evaluations)} / ${esc(r.max_evaluations)} 次</small>
    ${hasPoints?`<div class="comparison-table table-scroll" tabindex="0" role="region" aria-label="松弛前后比较">
      <table><thead><tr><th>物理量</th><th>初始</th><th>${ok?'收敛点':'最后可用点'}</th></tr></thead>
      <tbody><tr><th>总能 Eₕ</th><td>${quantity(r.initial_energy_eh)}</td><td>${quantity(r.final_energy_eh)}</td></tr>
      <tr><th>最大力 Eₕ/bohr</th><td>${quantity(r.initial_max_force_eh_bohr)}</td><td>${quantity(r.max_force_eh_bohr)}</td></tr></tbody></table></div>
      ${closeEnergy?'<small>两端总能四舍五入后相同。能量差使用未舍入数值，完整数据见下方详情。</small>':''}
      <p>${ok&&change?'':`${ok?'收敛点':'最后可用点'}减初始点的能量差为 ${quantity(r.delta_kj_mol)} kJ/mol。`}最大原子力阈值为 ${esc(r.force_threshold_eh_bohr)} Eₕ/bohr。</p>`:
      '<small>没有可用的计算点，请检查终止原因与日志。</small>'}
    ${ok&&change?'':`<small>${ok?limits:'该记录未通过收敛检查。已有数据只供诊断，不能作为优化完成的结构。核对热化学需先完成精细松弛，再从末态核验双步长频率。'}</small>`}
    ${change}
    ${figs?`<div class="row wrap batch-figures">${figs}</div>`:''}
    <div class="row wrap relax-files">${download(file(ok?'relaxed.xyz':'last.xyz'),ok?'收敛结构 XYZ':'未收敛末点 XYZ','text')}
      ${download(file('trajectory.xyz'),'轨迹 XYZ','text')}${action}
      ${action&&lithiumDraft(p)?btn('relaxLi','用收敛构型复算 PBE0 · 新建草稿','plus','outline',`data-i="${i}"`):''}</div>
    ${refinementSource(p,r)?btn('refineRelax','从此末态精修','molecule','outline frequency-launch',`data-i="${i}"`):''}
  </section>`
}

export function relaxation({state,api,endpoint,busy,dialog,closeModal,job,replaceDraft,fresh,toast}) {
  let origin,ticket,scene,steps,precision
  function destroy() {
    scene?.destroy()
    scene=origin=ticket=steps=precision=null
  }
  function invalidate() {
    ticket=null
    const spec=level(precision)
    $('#relax-cost').textContent=cost(spec,$('#relax-steps').valueAsNumber)
    $('#relax-preview').innerHTML=refresh()
    scene.set(null,'','',`${icon('molecule',38)}<p>预览后可核对本轮起点。</p>`)
  }
  function open(index,refine=false,frame) {
    const p=state.project,row=Number.isInteger(index)?p.results[index]:null
    const id=refine?'tight':'standard'
    if(refine!==(row?.engine===calc)||!canRelax(p,row,id)) throw Error('当前起点不适合本机松弛。')
    if(frame!==undefined&&(row?.batch_source!=='distance'||!Number.isInteger(frame)||row.frames[frame-1]?.frame_index!==frame))
      throw Error('所选距离帧待核对，请重新打开计算记录。')
    dialog(refine?'从标准松弛末态精修':'GFN2-xTB 松弛 · 实验性',form(p,row),'wide batch-modal structure-modal relax-modal')
    origin=row
    precision=id
    steps={standard:level().steps,tight:level('tight').steps}
    if(frame!==undefined) $('#relax-frame').value=frame
    scene=new Scene($('.batch-view .scene'))
    invalidate()
  }
  function input(el) {
    if(!scene) return
    if(el.id==='relax-precision') {
      const field=$('#relax-steps')
      steps[precision]=field.value
      precision=el.value
      field.max=level(precision).max
      field.value=steps[precision]
      $('#relax-range').textContent=`1–${field.max} 步`
      invalidate()
    }
    if(['relax-frame','relax-steps'].includes(el.id)) invalidate()
    if(el.id==='relax-consent') $('[data-act=relaxRun]').disabled=!el.checked
  }
  const request=()=>relaxRequest(state.project,origin,$('#relax-steps').valueAsNumber,Number($('#relax-frame')?.value),$('#relax-precision').value)
  function preview() {
    invalidate()
    const body=request()
    return busy('本机正在核验起点和预算…',async()=>{
      const view=await api(endpoint('/xtb/relax/preview'),body)
      const geometry=checkRelaxPreview(state.project,origin,body,view)
      if(!origin&&pointOrigin(state.project)) geometry.bonds=state.project.structures[0].bonds
      scene.set(geometry,`<h2>${view.source==='relaxed'?'标准松弛末态':origin?'帧 '+view.frame_index:'初始结构'}</h2><small>${view.atom_count} 个原子</small>`,legend(geometry.atoms),'')
      $('#relax-preview').innerHTML=confirmation(view,origin)
      ticket={body,id:view.preview_id,ready:view.ready===true}
      $('#relax-preview').scrollIntoView({block:'nearest'})
    })
  }
  function run() {
    if(!ticket?.ready||!$('#relax-consent')?.checked) return
    if(JSON.stringify(ticket.body)!==JSON.stringify(request())) {
      invalidate()
      throw Error('起点、精度或步数已变化，请重新预览。')
    }
    const data={...ticket.body,preview_id:ticket.id,consent:true}
    closeModal()
    return job(calc,data)
  }
  function use(index,li=false) {
    const p=state.project,r=p.results[index]
    if(!validRelaxation(p,r)||r.plan_id!==p.selected_plan_id) throw Error('请选择本方案通过收敛检查的构型。')
    return replaceDraft(()=>busy('本机正在核对收敛点…',async()=>{
      const data=await api(endpoint('/xtb/relax/structure'),{plan_id:r.plan_id,run_id:r.run_id})
      const s=data.project?.systems?.[0]
      if(!s||s.format!=='xyz'||s.text.trim()!==data.xyz.trim()||s.charge!==r.charge||s.multiplicity!==r.multiplicity||
        !sha(data.sha256)||data.sha256!==r.relaxed_sha256||draftXYZ(s.text)?.atoms.length!==r.atom_count) throw Error('新建草稿与收敛构型不符。')
      if(li) data.project.direction='气相固定几何单点复算'
      const origin={label:relaxationLabel(p,r)+' · 收敛构型'}
      if(li) {
        origin.label+=' · 拟复算 PBE0 · XYZ 摘要 '+data.sha256.slice(0,12)
        origin.planId=lithiumPlan
      }
      fresh(data.project,true,origin)
      toast('已填入新草稿，原项目保留。请核对研究方向、电子态和片段。'+(data.warnings||[]).join(' '),Boolean(data.warnings?.length))
    }))
  }
  return {actions:{relaxOpen:open,relaxDistance:(i,frame)=>open(i,false,frame),refineRelax:i=>open(i,true),relaxPreview:preview,relaxRun:run,relaxUse:i=>use(i),relaxLi:i=>use(i,true)},input,destroy}
}
