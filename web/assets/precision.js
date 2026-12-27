import { angstrom } from './distance.js'
// Follow the saved solver configuration. A small residual alone does not imply a tighter run.
const levels={
  standard:{id:'standard',title:'标准松弛',steps:80,max:120,atoms:96,accuracy:.1,force:.0005},
  tight:{id:'tight',title:'精细松弛',steps:200,max:240,atoms:32,accuracy:.0001,force:.00001}
}
export const level=(id='standard')=>typeof id==='string'&&Object.hasOwn(levels,id)?levels[id]:null
export const validSteps=(n,spec)=>Number.isInteger(n)&&n>=1&&n<=spec.max
export const sha=s=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s)
export async function digest(text) {
  const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))
  return Array.from(new Uint8Array(bytes),n=>n.toString(16).padStart(2,'0')).join('')
}
export function configuration(r) {
  const spec=level(r.precision)
  if(!spec||r.force_threshold_eh_bohr!==spec.force||r.atom_count<2||r.atom_count>spec.atoms||!Number.isInteger(r.atom_count)||
    !validSteps(r.max_steps,spec)||r.max_evaluations!==2*r.max_steps+1||r.timeout!==600) return null
  if(r.precision===undefined&&r.accuracy===undefined) return levels.standard
  return r.precision===spec.id&&r.accuracy===spec.accuracy?spec:null
}
const finite=Number.isFinite
export const kjMolPerEh=4.3597447222060e-18*6.02214076e23/1000
export function convergedRelax(r) {
  if(r?.engine!=='xtb-relax'||r.source!=='xtb-relax'||r.status!=='success'||r.termination!=='converged'||
     r.geometry_converged!==true||r.electronic_converged!==true||r.comparison||r.association||
     r.method!=='GFN2-xTB'||r.optimizer!=='L-BFGS'||!configuration(r)||
     !Array.isArray(r.history)||!r.history.length||r.history.length!==r.steps+1||r.steps>r.max_steps||
     !Number.isInteger(r.evaluations)||r.evaluations<r.history.length||r.evaluations>r.max_evaluations) return false
  if(r.start_source==='relaxed'&&(r.precision!=='tight'||!r.source_run_id||r.source_run_id===r.run_id||
     !sha(r.start_sha256)||r.start_sha256!==r.source_sha256||r.frame_index!=null||r.source_index!=null)) return false
  if(r.precision!==undefined&&!['structure','batch','relaxed'].includes(r.start_source)) return false
  if(r.start_source==='structure'&&(r.source_run_id!=null||r.frame_index!=null||r.source_index!=null)) return false
  if(r.start_source==='batch'&&(!r.source_run_id||r.source_run_id===r.run_id||!Number.isInteger(r.frame_index)||
    r.frame_index<1||!Number.isInteger(r.source_index)||r.source_index<1)) return false
  const last=r.history.at(-1),forceLimit=r.force_threshold_eh_bohr
  return r.history.every((h,i)=>h?.step===i&&finite(h.energy_eh)&&finite(h.max_force_eh_bohr)&&
    h.max_force_eh_bohr>=0&&(i===r.steps||h.max_force_eh_bohr>forceLimit)&&
    (i===0||h.energy_eh<r.history[i-1].energy_eh))&&
    r.history[0].energy_eh===r.initial_energy_eh&&last.energy_eh===r.final_energy_eh&&
    r.history[0].max_force_eh_bohr===r.initial_max_force_eh_bohr&&
    last.max_force_eh_bohr===r.max_force_eh_bohr&&last.max_force_eh_bohr<=forceLimit&&
    finite(r.delta_kj_mol)&&Math.abs((r.final_energy_eh-r.initial_energy_eh)*kjMolPerEh-r.delta_kj_mol)<1e-7
}
export function refinementSource(p,r) {
  return Boolean(convergedRelax(r)&&['structure','batch'].includes(r.start_source)&&level(r.precision).id==='standard'&&r.atom_count<=levels.tight.atoms&&
    r.run_id&&p.results.filter(x=>x.run_id===r.run_id).length===1&&p.results.includes(r)&&
    r.calculation_plan_id==='xtb-relax'&&r.plan_id===p.selected_plan_id&&['xtb-gfn2','rdkit-conformers'].includes(r.plan_id)&&
    r.system_id==='s1'&&sha(r.relaxed_sha256)&&p.systems.length===1&&p.systems[0].charge===r.charge&&
    Number.isInteger(r.charge)&&r.multiplicity===1&&p.systems[0].multiplicity===1&&
    p.structures.length===1&&p.structures[0]?.atoms?.length===r.atom_count&&!p.structures[0].periodic&&!p.structures[0].cell?.length&&
    p.files?.some(f=>f.run_id===r.run_id&&f.path===`results/${r.run_id}/xtb-relax/analysis/relaxed.xyz`&&f.sha256===r.relaxed_sha256))
}
export function validRelaxation(p,r) {
  if(!convergedRelax(r)) return false
  if(r.start_source!=='relaxed') return true
  const parent=p.results.find(x=>x.run_id===r.source_run_id)
  return refinementSource(p,parent)&&r.start_sha256===parent.relaxed_sha256&&r.atom_count===parent.atom_count&&
    r.plan_id===parent.plan_id&&r.charge===parent.charge&&r.multiplicity===parent.multiplicity&&r.system_id===parent.system_id
}
const time=r=>r?.recorded_at?new Date(r.recorded_at).toLocaleString('zh-CN'):''
export function startLabel(p,r) {
  if(r.start_source==='batch') {
    const batch=p.results.find(x=>x.run_id===r.source_run_id)
    if(batch?.batch_source==='trajectory') return `批内第 ${r.frame_index} 帧 · 轨迹原帧 ${r.source_index}`
    if(batch?.batch_source==='distance') return `距离序列帧 ${r.frame_index} · 起点 ${angstrom(batch.frames?.[r.frame_index-1]?.distance_angstrom)} · 已解除距离条件`
    return `批次帧 ${r.frame_index} · 来源序号 ${r.source_index}`
  }
  if(r.start_source==='relaxed') {
    const parent=p.results.find(x=>x.run_id===r.source_run_id)
    return `标准松弛末态 · ${time(parent)||'来源待核'}`
  }
  return '项目初始结构'
}
export const relaxationLabel=(p,r)=>[level(r.precision)?.title||'精度待核',time(r),startLabel(p,r)].filter(Boolean).join(' · ')
