import { completePair, pairEngine } from './alpb.js'
import { completeFrequencies, frequencyEngine, modeCounts } from './vibrations.js'
import { validRelaxation } from './precision.js'
import { btn, engineName, esc } from './ui.js'
import { completeBatch } from './batch.js'

// The backend verifies every scalar against the source calculation on preview and submit.
export function canInterpret(p,r) {
  if(!r||r.status!=='success'||r.engine!==r.source||r.comparison||r.association||r.converged===false||
     r.plan_id!==p.selected_plan_id||!r.run_id||r.system_id!=='s1'||p.systems.length!==1||
     p.results.filter(x=>x.run_id===r.run_id).length!==1) return false
  if(r.engine===pairEngine) return completePair(p,r)
  if(r.engine===frequencyEngine) return completeFrequencies(p,r)
  if(r.engine==='xtb-relax') return validRelaxation(p,r)&&r.calculation_plan_id==='xtb-relax'&&
    ['xtb-gfn2','rdkit-conformers'].includes(r.plan_id)
  if(r.engine==='xtb-batch') return completeBatch(r,p)&&['xtb-gfn2','rdkit-conformers'].includes(r.plan_id)&&
    r.calculation_plan_id==='xtb-gfn2'&&Number.isFinite(r.spread_kj_mol)
  if(!Number.isFinite(r.energy_eh)) return false
  if(r.engine==='xtb') return r.plan_id==='xtb-gfn2'&&r.converged===true
  return r.engine==='pyscf'&&['hf-sto3g','pbe0-svp'].includes(r.plan_id)
}
const labels={
  precision:'松弛档位',accuracy:'电子精度参数',source_precision:'来源松弛档位',source_force_threshold_eh_bohr:'来源松弛力阈值',
  solvent:'规范溶剂名',convention:'溶剂模型约定',engine:'计算引擎',method:'方法',basis:'基组或表示',medium:'环境',geometry:'几何',status:'状态',
  atom_count:'原子数',charge:'总电荷',multiplicity:'自旋多重度',converged:'收敛',reference:'参考态',
  energy_eh:'总能',electronic_temperature_k:'电子温度',max_force_atom:'最大力原子序号',
  max_force_eh_bohr:'最大力',rms_gradient_eh_bohr:'梯度均方根',homo_eh:'HOMO 能量',lumo_eh:'LUMO 能量',
  s2:'自旋平方期望值',interaction_kj_mol:'相互作用能',interaction_cp_kj_mol:'校正相互作用能',
  bsse_kj_mol:'基组重叠误差',batch_source:'构型来源',frame_count:'总帧数',success_count:'成功帧数',
  lowest_at_boundary:'最低采样能是否出现于端点',complete:'完整性',lowest_frame:'本批最低帧号',spread_kj_mol:'能量跨度',
  primary_step_angstrom:'主差分步长',check_step_angstrom:'对照步长',mode_count:'振型总数',negative_count:'主波数为负',
  low_count:'主波数绝对值小于 100 cm⁻¹',low_negative_count:'低频与负频重叠',uncertain_count:'待复核振型',
  minimum_verified:'已验证极小值',electronic_converged:'电子收敛',geometry_converged:'几何收敛',
  steps:'已接受步数',evaluations:'评估次数',initial_energy_eh:'起点总能',final_energy_eh:'收敛点总能',
  delta_kj_mol:'总能变化',initial_max_force_eh_bohr:'初始最大力',force_threshold_eh_bohr:'力阈值',
  source_index:'来源序号',frame_index:'帧号',relative_kj_mol:'相对能'
}
export const resultTitle=r=>[engineName(r.engine),r.method,r.recorded_at&&new Date(r.recorded_at).toLocaleString('zh-CN')].filter(Boolean).join(' · ')
export function resultAction(p,r,i,answers) {
  if(!canInterpret(p,r)) return ''
  return btn('interpret',answers?.has(r.run_id)?'查看本次结果解读':'AI 解读本次实算','orbit','text interpret',`data-i="${i}"`)
}
function checkFields(data) {
  if(!data||typeof data!=='object'||Array.isArray(data)) return false
  return Object.entries(data).every(([k,v])=>Object.hasOwn(labels,k)&&
    (typeof v==='string'||typeof v==='boolean'||Number.isFinite(v)))
}
export function verifyResultPreview(p,r,view) {
  const s=view.result_summary
  if(!r) {
    if(view.mode==='result'||s||view.run_id) throw Error('方案预览中出现了非预期结果，请重新选择。')
    return
  }
  if(!canInterpret(p,r)||view.mode!=='result'||view.run_id!==r.run_id||!s||
     s.engine!==r.engine||s.method!==r.method||s.basis!==r.basis||s.status!=='success'||
     view.messages.some(m=>m.content.includes(r.run_id))) throw Error('未确认本轮实算的来源或状态。')
  let payload
  try {payload=JSON.parse(view.messages.find(m=>m.role==='user').content)}
  catch {throw Error('无法核对结果消息，请重新预览。')}
  if(JSON.stringify(payload.result_summary)!==JSON.stringify(s)||
    Object.keys(payload).some(k=>!['result_summary','evidence','system'].includes(k)))
    throw Error('结果摘要与待发送的完整消息不一致。')
  function checkAggregate(expected,units) {
    const exact=(obj,spec)=>obj&&Object.keys(obj).length===Object.keys(spec).length&&
      Object.keys(spec).every(k=>obj[k]===spec[k])
    const {limitations,units:actual,...values}=s
    if(!exact(values,expected)||!exact(actual,units)||!Array.isArray(limitations)||!limitations.length||
       limitations.some(t=>typeof t!=='string')||'system' in payload||!Array.isArray(payload.evidence)||payload.evidence.length||
       !Array.isArray(view.evidence_ids)||view.evidence_ids.length)
      throw Error('核验摘要与本机核验结果不一致或包含额外内容。')
  }
  if(r.engine===pairEngine) {
    const expected={engine:r.engine,method:r.method,basis:r.basis,status:'success',complete:true,
      geometry:'fixed',solvent:r.solvent,convention:'gsolv',delta_kj_mol:r.delta_kj_mol}
    return checkAggregate(expected,{delta_kj_mol:'kJ/mol'})
  }
  if(r.engine==='xtb-batch'&&['trajectory','distance'].includes(r.batch_source)) {
    const expected={engine:r.engine,batch_source:r.batch_source,method:r.method,basis:r.basis,status:r.status,
      medium:'gas',geometry:'fixed',complete:true,frame_count:r.frame_count,spread_kj_mol:r.spread_kj_mol,
      max_force_eh_bohr:Math.max(...r.frames.map(f=>f.max_force_eh_bohr))}
    if(r.batch_source==='distance') expected.lowest_at_boundary=r.frames[0].relative_kj_mol===0||r.frames.at(-1).relative_kj_mol===0
    return checkAggregate(expected,{spread_kj_mol:'kJ/mol',max_force_eh_bohr:'Eh/bohr'})
  }
  if(r.engine===frequencyEngine) {
    const expected={engine:r.engine,method:r.method,basis:r.basis,status:r.status,electronic_converged:true,
      max_force_eh_bohr:r.max_force_eh_bohr,force_threshold_eh_bohr:.0005,
      primary_step_angstrom:.005,check_step_angstrom:.01,...modeCounts(r.modes)}
    const units={max_force_eh_bohr:'Eh/bohr',force_threshold_eh_bohr:'Eh/bohr',primary_step_angstrom:'Å',check_step_angstrom:'Å'}
    if(r.source_precision==='tight') {
      expected.source_precision='tight'
      expected.source_force_threshold_eh_bohr=r.source_force_threshold_eh_bohr
      units.source_force_threshold_eh_bohr='Eh/bohr'
    }
    return checkAggregate(expected,units)
  }
  const source=p.systems[0]
  const relax=r.engine==='xtb-relax'
  if(s.medium!=='gas'||s.geometry!==(relax?'relaxed':'fixed')||s.charge!==source.charge||s.multiplicity!==source.multiplicity||
    !Number.isInteger(s.atom_count)||s.atom_count<=0||r.atom_count&&r.atom_count!==s.atom_count)
    throw Error('结果摘要和当前体系的组成或电子态不同。')
  const {units,limitations,frames,...values}=s
  if(!checkFields(values)||!checkFields(units)||units.charge!=='e'||
     !Array.isArray(limitations)||!limitations.every(t=>typeof t==='string'))
    throw Error('结果摘要缺少可核验字段，已停止本次请求。')
  if(relax) {
    if(r.precision==='tight'?s.precision!=='tight'||s.accuracy!==r.accuracy:'precision' in s||'accuracy' in s)
      throw Error('松弛摘要的数值设置与本机档位不符。')
    if('source_precision' in s||'source_force_threshold_eh_bohr' in s) throw Error('松弛摘要含非预期字段。')
    const exact=['steps','evaluations','initial_energy_eh','final_energy_eh','delta_kj_mol','initial_max_force_eh_bohr',
      'max_force_eh_bohr','force_threshold_eh_bohr','electronic_converged','geometry_converged']
    const allowed=['engine','method','basis','status','atom_count','charge','multiplicity','medium','geometry',
      'minimum_verified',...exact,...(r.precision==='tight'?['precision','accuracy']:[])]
    if(Object.keys(values).length!==allowed.length||allowed.some(k=>!Object.hasOwn(values,k))||Object.keys(units).length!==7||
       'system' in payload||!Array.isArray(payload.evidence)||payload.evidence.length||
       !Array.isArray(view.evidence_ids)||view.evidence_ids.length||s.minimum_verified!==false||frames!==undefined||
       exact.some(k=>s[k]!==r[k])||units.initial_energy_eh!=='Eh'||units.final_energy_eh!=='Eh'||
       units.delta_kj_mol!=='kJ/mol'||units.max_force_eh_bohr!=='Eh/bohr'||
       units.initial_max_force_eh_bohr!=='Eh/bohr'||units.force_threshold_eh_bohr!=='Eh/bohr') throw Error('松弛摘要与本机记录不符。')
    return
  }
  if(units.energy_eh!=='Eh'||
    (r.engine==='xtb-batch'?(!completeBatch(s)||!frames.every(checkFields)||s.frame_count!==r.frame_count||
     frames.some((row,i)=>row.energy_eh!==r.frames[i].energy_eh||row.source_index!==r.frames[i].source_index||
       row.relative_kj_mol!==r.frames[i].relative_kj_mol||row.max_force_eh_bohr!==r.frames[i].max_force_eh_bohr)||
     units.relative_kj_mol!=='kJ/mol'||units.max_force_eh_bohr!=='Eh/bohr'||
     s.lowest_frame!==r.lowest_frame||s.batch_source!==r.batch_source||s.spread_kj_mol!==r.spread_kj_mol):
     (frames!==undefined||s.converged!==true||s.energy_eh!==r.energy_eh))) throw Error('结果摘要缺少可核验字段，已停止本次请求。')
}
export function resultSummary(data) {
  if(!data) return ''
  const {units,frames,limitations,...scalars}=data
  const fields=entries=>`<dl>${Object.entries(entries).map(([k,v])=>`<div>
    <dt title="${esc(k)}">${esc(labels[k]||k)}</dt><dd>${esc(v)} ${esc(units[k])}</dd>
  </div>`).join('')}</dl>`
  return `<section class="ai-summary">
    <h3>本次将发送的实算摘要</h3>
    <small>下列数值按发送精度显示。项目标识、任务编号、坐标、原始日志和文件不会随摘要发送。</small>
    ${fields(scalars)}
    ${frames?`<div class="frame-fields">${frames.map(f=>`<div>${fields(f)}</div>`).join('')}</div>`:''}
    <strong>随附的解读限制</strong>${limitations.map(t=>`<small>${esc(t)}</small>`).join('')}
  </section>`
}
