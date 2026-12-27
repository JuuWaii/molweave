// A successful archived scan is read-only. Only the service can reconstruct
// the requested point and store it as the input of a separate project.
import { $, btn, esc, warnings } from './ui.js'
import { batchId, date, finite, ordered, plan, positive, text, time, token } from './conformer-source.js'
import { focus } from './conformer-job.js'
import { kjMolPerEh, level, refinementSource, sha, validRelaxation } from './precision.js'
import { supportedFrom } from './releases.js'
import { draftXYZ } from './scene.js'

const xtb='xtb-gfn2'
const positions=n=>positive(n)&&n<=12
const strings=a=>Array.isArray(a)&&a.every(text)
const defined=n=>finite(n)&&Math.abs(n)<=180
const periodic=n=>(n+540)%360-180
const angleClose=(a,b)=>defined(a)&&defined(b)&&Math.abs(periodic(a-b))<=1e-5
function degrees(n,places=4) {
  if(n===null) return '不可定角'
  const rounded=Number(n.toFixed(places))
  const value=n!==0&&rounded===0?n.toExponential(2):rounded
  return `<span title="${n}°">${n>0?'+':''}${value}°</span>`
}
const quantity=(value,unit)=>`<span title="${value} ${unit}">${Number(value.toPrecision(8))} ${unit}</span>`
const atomNames=(model,o)=>o.atoms.map(i=>model.atoms[i-1].element+i).join('–')
const kept=['scan_run_id','source_run_id','scan_version','recorded_at','rank','rdkit_id','position','target_deg',
  'actual_deg','energy_eh','relative_kj_mol','xyz_sha256','rdkit_version','source_xyz_sha256','frame_input_sha256','frame_result_sha256','scan_sha256',
  'schema','graph_sha256','partial','atom_count','method','xtb_version','charge','multiplicity']
function validOrigin(o,model) {
  return o&&o.schema==='molweave.torsion-point.v1'&&sha(o.graph_sha256)&&typeof o.partial==='boolean'&&
    batchId(o.scan_run_id)&&batchId(o.source_run_id)&&o.scan_run_id!==o.source_run_id&&
    supportedFrom('0.38.0').includes(o.scan_version)&&date(o.recorded_at)&&positive(o.rank)&&o.rank<=24&&
    Number.isInteger(o.rdkit_id)&&o.rdkit_id>=0&&positions(o.position)&&o.target_deg===30*(o.position-1)-180&&
    angleClose(o.target_deg,o.actual_deg)&&finite(o.energy_eh)&&o.energy_eh<0&&o.energy_eh> -10000&&finite(o.relative_kj_mol)&&o.relative_kj_mol>=0&&
    text(o.rdkit_version)&&[o.xyz_sha256,o.source_xyz_sha256,o.frame_input_sha256,o.frame_result_sha256,o.scan_sha256].every(sha)&&
    o.atom_count===model?.atoms?.length&&o.atom_count<=24&&Array.isArray(o.atoms)&&
    o.atoms.length===4&&new Set(o.atoms).size===4&&o.atoms[1]<o.atoms[2]&&
    o.atoms.every(i=>positive(i)&&['C','N','O','F'].includes(model.atoms[i-1]?.element))&&
    o.method==='GFN2-xTB'&&o.xtb_version==='0.8.0'&&o.charge===0&&o.multiplicity===1
}
function tiedToFrame(parent,o) {
  const base=`torsion/${o.scan_run_id}/frames/${String(o.position).padStart(2,'0')}/`
  const source=(name,key)=>parent.files?.some(f=>f.scope==='torsion'&&f.torsion_batch_id===o.scan_run_id&&
    f.path===base+name&&f.sha256===o[key])
  return parent.events?.some(e=>e.torsion_batch_id===o.scan_run_id&&e.evidence_sha256===o.scan_sha256)&&
    source('geometry.xyz','xyz_sha256')&&source('input.json','frame_input_sha256')&&source('result.json','frame_result_sha256')
}
export function validPoint(parent,v,pos,view) {
  const f=v?.frames?.[pos-1],o=view?.origin
  return Boolean(v?.status==='success'&&v.plan_id===plan&&v.frames?.length===12&&positions(pos)&&
    v.frames.every((x,i)=>x?.position===i+1&&x.status==='success')&&
    view?.plan_id===plan&&view.run_id===v.run_id&&view.position===pos&&token(view.preview_id)&&
    view.preview_id!==v.preview_id&&view.expires_in===600&&text(view.name)&&text(view.direction)&&
    strings(view.warnings)&&text(view.xyz)&&view.xyz===f.xyz&&validOrigin(o,draftXYZ(view.xyz))&&
    o.scan_run_id===v.run_id&&o.scan_version===v.version&&ordered(o.atoms,v.atoms)&&tiedToFrame(parent,o)&&
    ['rank','rdkit_id','rdkit_version','source_xyz_sha256','partial','source_run_id','recorded_at','method','atom_count','charge','multiplicity'].every(k=>o[k]===v[k])&&
    ['position','target_deg','actual_deg','energy_eh','relative_kj_mol','xyz_sha256','xtb_version'].every(k=>o[k]===f[k]))
}
export function pointOrigin(p) {
  const o=p?.torsion_origin,s=p?.systems?.[0],model=p?.structures?.[0]
  if(!o||p.systems?.length!==1||p.structures?.length!==1||s?.id!=='s1'||s.format!=='xyz'||s.charge!==0||
    s.multiplicity!==1||model?.id!=='s1'||model.periodic||model.cell?.length||!validOrigin(o,model)||
    p.solvent||!text(s.text)||model.original!==s.text||
    !p.files?.some(f=>f.path==='structures/s1/s1-original.xyz'&&f.scope==='structure'&&f.sha256===o.xyz_sha256)) return
  return o
}
export function validPointProject(p,parent,view) {
  const o=pointOrigin(p)
  return Boolean(o&&token(p.id)&&p.id!==parent.id&&p.selected_plan_id===null&&p.name===view.name&&
    p.direction===view.direction&&p.systems[0].text===view.xyz&&ordered(o.atoms,view.origin.atoms)&&
    kept.every(k=>o[k]===view.origin[k])&&Array.isArray(p.plans)&&p.plans.some(a=>a.ready&&a.id===xtb)&&
    JSON.stringify(p.structures[0].bonds)===JSON.stringify(parent.structures[0].bonds)&&
    !Object.keys(p.review_originals||{}).length&&!p.rankings?.jcr?.length&&!p.rankings?.cas?.length&&
    ['files','figures'].every(k=>Array.isArray(p[k])&&p[k].every(f=>!f?.run_id&&f?.scope==='structure'))&&
    ['results','literature','curated','search_history','selected_literature_ids','selected_bibliography_ids']
      .every(k=>Array.isArray(p[k])&&!p[k].length)&&
    !['torsion_batches','conformer_batches','gaussian_batches','geometry_views','grid_runs','volume_runs','kpoint_runs']
      .some(k=>p[k]?.length))
}

function snapshot(o,xyz) {
  return `<details class="ts-source cf-files">
    <summary>扫描记录与原始 XYZ</summary>
    <p>代表 ${o.rank} · RDKit ID ${o.rdkit_id} · 来源 ${o.source_run_id}<br>
      批次 ${o.scan_run_id} · MolWeave ${esc(o.scan_version)} · ${time(o.recorded_at)}</p>
    <p>第 ${o.position} 点 · 目标 ${o.target_deg}° · 实测 ${o.actual_deg}° · 原子编号 ${o.atoms.join('–')}</p>
    <p>GFN2-xTB · tblite ${esc(o.xtb_version)} · 气相单点<br>
      扫描总能 ${o.energy_eh} Eₕ<br>相对该批最低点 ${o.relative_kj_mol} kJ/mol</p>
    <label>原始 XYZ · Å<textarea readonly spellcheck="false" rows="5">${esc(xyz)}</textarea></label>
    <small>SHA-256　${o.xyz_sha256}</small>
  </details>`
}
function confirmation(view,model,dirty) {
  const o=view.origin
  return `<section class="ts-confirm stack">
    <div><h3 tabindex="-1">以第 ${o.position} 点另建项目</h3>
      <small>${esc(view.name)} · ${esc(view.direction)}</small></div>
    <div><strong>${atomNames(model,o)} · 代表 ${o.rank} · ID ${o.rdkit_id}</strong>
      <p>目标 ${o.target_deg}° · 实测 ${degrees(o.actual_deg,6)} · ${o.atom_count} 原子</p>
      <p>扫描单点 ${quantity(o.energy_eh,'Eₕ')}<br>批内相对能 ${quantity(o.relative_kj_mol,'kJ/mol')}</p>
      ${snapshot(o,view.xyz)}</div>
    <div><strong>独立项目 · 气相 · 0 电荷 · 单重态</strong>
      ${view.warnings.map(line=>`<small>${esc(line)}</small>`).join('')}</div>
    ${dirty?'<label class="check"><input id="torsion-point-drafts" type="checkbox" autocomplete="off">本页有未保存的书目选择或草稿。我同意放弃这些修改，也可以先取消并返回保存。</label>':''}
    <label class="check"><input id="torsion-point-consent" type="checkbox" autocomplete="off">已核对第 ${o.position} 点和坐标，仅在本机建新项目，不启动计算。</label>
    <div class="row wrap end">${btn('torsionPointCancel','撤回','','outline')}
      ${btn('torsionPointCreate','创建独立项目','plus','primary','disabled')}</div>
  </section>`
}

// The snapshot refers to the selection at creation. No lookup of a parent project.
export function originPanel(p,step,selected) {
  if(!p?.torsion_origin) return ''
  const o=pointOrigin(p)
  if(!o) return '<p class="cf-diagnostic">扫描点来源不完整，请核对本项目原件。</p>'
  const i=p.plans.findIndex(a=>a.id===xtb&&a.ready)
  const choose=p.selected_plan_id===xtb?'继续当前方案':'选择此方案'
  const guide=i<0?'请检查当前体系的方案限制。':step===1?
    (selected===xtb?`核对后点「${choose}」，再从该点无约束松弛。`:'要松弛此点，请先查看并选择 GFN2-xTB 方案。'):
    step===2&&selected===xtb?'从这一帧重新评估起点，允许二面角自由变化。精度与预算另行确认。':''
  const jump=step===1&&selected!==xtb&&i>=0?btn('compareFocus','查看 GFN2-xTB','eye','outline',`data-i="${i}"`):''
  return `<section class="ts-origin">
    <div class="row between wrap">
      <div><strong>刚性扫描 · 第 ${o.position} 点 · ${atomNames(p.structures[0],o)} · 目标 ${o.target_deg}°</strong>
        <small>代表 ${o.rank} · 实测 ${degrees(o.actual_deg)}　${guide}</small>
      </div>${jump}
    </div>
    <small>仅显示建项时核验的来源快照，未重新读取原项目。</small>
    ${snapshot(o,p.systems[0].text)}
  </section>`
}
export function matchesPointStart(p,origin,v,geometry) {
  const linked=p.torsion_origin&&(!origin||origin.torsion_change)
  if(!linked) return v.torsion_origin_sha256==null
  const o=pointOrigin(p)
  if(!o||!sha(v.torsion_origin_sha256)||!p.events?.some(e=>e.torsion_origin_sha256===v.torsion_origin_sha256)) return false
  if(origin) return changeMatches(p,origin)
  // The solver normalizes decimal formatting and replaces the XYZ comment.
  // Preserve the source digest, but compare the three coordinates numerically.
  const source=draftXYZ(p.systems[0].text)
  return v.source_sha256===o.xyz_sha256&&source?.atoms.length===o.atom_count&&geometry?.atoms.length===o.atom_count&&
    source.atoms.every((a,i)=>['element','x','y','z'].every(k=>a[k]===geometry.atoms[i][k]))
}
export function changeMatches(p,r) {
  const o=pointOrigin(p),v=r?.torsion_change
  if(!o||!v||!validRelaxation(p,r)||!p.results.includes(r)||!batchId(r.run_id)||
    p.results.filter(x=>x.run_id===r.run_id).length!==1||r.source!=='xtb-relax'||r.system_id!=='s1'||
    r.association||r.comparison||p.selected_plan_id!==xtb||r.plan_id!==xtb||r.calculation_plan_id!=='xtb-relax'||
    r.charge!==0||r.multiplicity!==1||r.atom_count!==o.atom_count||v.scan_run_id!==o.scan_run_id||
    v.position!==o.position||!ordered(v.atoms,o.atoms)||v.precision!==r.precision||
    v.source!==r.start_source||v.source_run_id!==r.source_run_id||v.method!==o.method||v.medium!=='gas'||
    v.accuracy!==r.accuracy||v.force_threshold_eh_bohr!==r.force_threshold_eh_bohr||
    !sha(v.start_sha256)||v.start_sha256!==r.start_sha256||!sha(v.relaxed_sha256)||v.relaxed_sha256!==r.relaxed_sha256||
    !sha(v.origin_sha256)||!p.events?.some(e=>e.torsion_origin_sha256===v.origin_sha256)||
    v.xtb_version!==o.xtb_version||v.start_energy_eh!==r.initial_energy_eh||v.end_energy_eh!==r.final_energy_eh||
    v.kj_mol_per_eh!==kjMolPerEh||v.delta_kj_mol!==r.delta_kj_mol||
    !strings(v.warnings)||![v.start_deg,v.end_deg].every(n=>n===null||defined(n))) return false
  if(r.start_source==='relaxed') {
    const parent=p.results.find(x=>x.run_id===r.source_run_id)
    if(!refinementSource(p,parent)||parent.start_source!=='structure'||!changeMatches(p,parent)) return false
  } else if(r.start_source!=='structure'||r.source_sha256!==o.xyz_sha256||!angleClose(o.actual_deg,v.start_deg)) return false
  if(v.start_deg===null||v.end_deg===null) return v.delta_deg===null
  return defined(v.delta_deg)&&v.delta_deg<180&&angleClose(v.delta_deg,periodic(v.end_deg-v.start_deg))
}
export function torsionChange(p,r) {
  if(!r?.torsion_change) return ''
  if(!changeMatches(p,r)) return '<small class="cf-diagnostic">角度或松弛来源不符，无法对照本次扭转变化。</small>'
  const v=r.torsion_change,refine=r.start_source==='relaxed'
  return `<section class="ts-change">
    <strong>${atomNames(p.structures[0],v)} · 本轮无约束松弛</strong>
    <div class="ts-turn">${[['起始',v.start_deg],['末态',v.end_deg],['最短变化',v.delta_deg]]
      .map(([label,angle])=>`<div><small>${label}</small><b>${degrees(angle)}</b></div>`).join('')}</div>
    <small>${refine?'从标准松弛末态起算。':`从刚性扫描第 ${v.position} 点起算。`}${v.delta_deg===null?'几何不足以确定二面角，不推算变化。':'末减初，折算到 [−180°, 180°)。符号不代表实际转动路径。'}</small>
    <small>本轮 ${level(r.precision).title} · tblite ${esc(v.xtb_version)} · ΔE ${quantity(v.delta_kj_mol,'kJ/mol')}，取同参数末态减本轮起点，不与扫描单点能量相减。</small>
    ${warnings(v.warnings)}
    <small>二面角未固定。可另行核验谐振频率，仍不能证明全局最低、过渡态或机理，也不提供自由能或势垒。</small>
  </section>`
}

// The result ticket lives in the read-only viewer. The shorter-lived point
// proposal belongs to exactly one choice and is never reused for a solver.
export function pointTool(c,{api,endpoint,busy,load,toast,live,valid,hasChanges}) {
  const t=c.ticket,v=t.v,base=endpoint('/torsion/point/')
  const box=$('#torsion-point-panel',c.root),entry=$('#torsion-point',c.root)
  let current=null,position=0,invalidated=false
  const audit=()=>!invalidated&&live(c)&&valid(c,t)&&v.status==='success'
  const samePoint=item=>item&&current===item&&live(c)&&c.ticket===t&&c.pos===item.position&&
    Number($('#torsion-slider',c.root)?.value)===item.position
  const request=item=>({plan_id:plan,run_id:v.run_id,position:item.position})
  const receipt=item=>({...request(item),preview_id:item.view.preview_id})
  const button=()=> $('[data-act=torsionPointPreview]',entry)
  function release(item) {
    if(item.view&&!item.submitted) api(base+'cancel',receipt(item)).catch(()=>{})
  }
  function clear() {
    const item=current
    current=null
    if(item) {
      clearTimeout(item.timer)
      item.pending?.abort()
      release(item)
    }
    const checkbox=$('#torsion-point-consent',box)
    if(checkbox) checkbox.checked=false
    box.onchange=null
    box.replaceChildren()
    entry.replaceChildren()
  }
  function select(pos) {
    if(pos===position) return
    clear()
    position=pos
    if(positions(pos)&&audit()) entry.innerHTML=btn('torsionPointPreview',
      `选第 ${pos} 点 · 预览松弛起点`,'molecule','outline','aria-controls="torsion-point-panel"')
  }
  function note(message,disable=false) {
    clear()
    if(disable) invalidated=true
    if(audit()) {
      position=0
      select(c.pos)
    }
    box.innerHTML=`<p role="alert" class="cf-diagnostic" tabindex="-1">${esc(message)}</p>`
    focus($('p',box))
  }
  function cancel() {
    if(current?.submitted) return
    position=0
    select(c.pos)
    focus(button())
  }
  const expired=()=>note('结果复核已过期。请关闭并重新核对本批，再选择要松弛的点。',true)
  const failed=err=>[403,404,409,410].includes(err.httpStatus)
  const approved=item=>samePoint(item)&&item.view&&!item.submitted&&$('#torsion-point-consent',box)?.checked&&
    (!hasChanges()||$('#torsion-point-drafts',box)?.checked)
  async function preview() {
    if(current||!positions(c.pos)||position!==c.pos) return
    if(!audit()) return expired()
    const item=current={position,expiry:Math.min(t.expiry,Date.now()+600000),pending:new AbortController()}
    button().disabled=true
    box.innerHTML=`<div class="row wrap between"><span role="status">正在复核扫描原件与第 ${position} 点…</span>
      ${btn('torsionPointCancel','取消核对','','outline')}</div>`
    try {
      const body={...request(item),result_preview_id:v.preview_id}
      const view=await api(base+'preview',body,false,item.pending.signal)
      item.pending=null
      if(!samePoint(item)) return
      if(!validPoint(c.p,v,item.position,view)) return note('返回的扫描点与本批构型或数值不符。请重新打开本批核对。',true)
      item.view=view
      if(!audit()||Date.now()>=item.expiry) return expired()
      box.innerHTML=confirmation(view,t.model,hasChanges())
      box.onchange=()=>{
        if(current===item) $('[data-act=torsionPointCreate]',box).disabled=!approved(item)
      }
      item.timer=setTimeout(()=>{if(current===item&&!item.submitted) expired()},item.expiry-Date.now())
      focus($('h3',box))
      box.scrollIntoView({block:'nearest'})
    } catch(err) {
      if(current!==item||!live(c)) return
      note(failed(err)?err.message+' 请关闭后重新核对本批。':err.message,failed(err))
    }
  }
  function create() {
    const item=current
    if(!approved(item)) return
    if(!audit()||Date.now()>=item.expiry||!validPoint(c.p,v,item.position,item.view)) return expired()
    item.submitted=true
    clearTimeout(item.timer)
    $('[data-act=torsionPointCreate]',box).disabled=true
    return busy('正在复核原帧并在本机另建项目…',async()=>{
      try {
        const p=await api(base+'create',{...receipt(item),confirmed:true})
        if(!samePoint(item)) return
        if(!validPointProject(p,c.p,item.view)) return note('无法核对新项目与所选原帧。请从历史项目检查是否已创建，避免重复建项。',true)
        load(p,1)
        toast('已创建独立项目。请核对并选择 GFN2-xTB 方案，尚未启动计算。')
      } catch(err) {
        if(!samePoint(item)) return
        note(err.message+(failed(err)?' 请重新打开本批核对。':' 请先检查历史项目，避免重复创建。'),true)
      }
    })
  }
  return {select,preview,cancel,create,clear,get submitting(){return Boolean(current?.submitted)}}
}
