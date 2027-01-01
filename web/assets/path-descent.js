import { minimaEntry, minimaStage } from './path-minima.js'
import { kjMolPerEh, sha } from './precision.js'
import { button as peakButton } from './path-curvature-view.js'
import { button, plan, progressLine, descentView, viewer } from './path-descent-view.js'

const ticket=x=>typeof x==='string'&&/^[A-Za-z0-9_-]{32}$/.test(x)
const grant=v=>ticket(v?.preview_id)&&Number.isInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600
const list=(a,n,f)=>Array.isArray(a)&&a.length===n&&a.every(f)
const strings=a=>Array.isArray(a)&&a.every(x=>typeof x==='string')
const finite=Number.isFinite
const count=(x,max)=>Number.isInteger(x)&&x>=0&&x<=max
const nonnegative=x=>finite(x)&&x>=0
const angle=x=>x===null||finite(x)&&Math.abs(x)<=180.000001
const controls=['method','engine','medium','charge','multiplicity','threads','atoms_count','images','peak_index',
  'algorithm','accuracy','max_steps_per_side','max_evaluations_per_side','max_evaluations','timeout_s',
  'max_force_eh_bohr','max_step_angstrom','rmsd_limit_angstrom','angle_limit_deg','energy_limit_kj_mol',
  'neb_log_sha256','curvature_log_sha256','probe_log_sha256','neb_input_sha256','curvature_input_sha256',
  'probe_input_sha256','max_log_bytes_per_side','armijo','max_backtracks','history_size']

function eligible(p) {
  return p?.candidate===true&&p.mode_index===1&&sha(p.probe_log_sha256)&&sha(p.log_sha256)&&
    list(p.sides,2,(s,i)=>s.sign===(i?1:-1)&&s.outward_slope_eh_angstrom<0&&s.energy_eh<p.energy_eh&&s.delta_kj_mol<0)
}

export function descentEntry(p,previous) {
  if(!eligible(p)) return '<small class="ps-risk">暂不能松弛两侧。需要满足一阶鞍点候选判据，且两个位移点都已降能、向外斜率为负。请核对上方原因，仍可下载曲率报告。</small>'
  return `<div class="row wrap between pcr-entry">
    <div>沿负模两侧分别松弛，会靠近哪一端？<small>两次局部降能还不能回答这个问题。可另行授权本机计算。</small></div>
    <div class="row wrap">${previous?peakButton('reopen','重看两侧结果','reset'):''}
    ${peakButton('descent',previous?'重新准备两侧松弛':'核对两侧落点','profile',previous?'text':'outline')}</div>
  </div>`
}

function samePeak(c,p) {
  return eligible(p)&&c?.method==='GFN2-xTB'&&c.engine===p.config.engine&&c.medium==='gas'&&
    c.charge===0&&c.multiplicity===1&&c.threads===1&&c.algorithm==='L-BFGS'&&c.accuracy===.0001&&
    c.atoms_count===p.atoms.length&&c.images===p.config.images&&c.peak_index===p.config.peak_index&&
    Array.isArray(c.dihedral_atoms)&&[0,4].includes(c.dihedral_atoms.length)&&
    c.neb_input_sha256===p.config.neb_input_sha256&&c.curvature_input_sha256===p.input_sha256&&
    c.probe_input_sha256===p.probe_input_sha256&&c.neb_log_sha256===p.config.neb_log_sha256&&c.curvature_log_sha256===p.log_sha256&&c.probe_log_sha256===p.probe_log_sha256&&
    c.max_steps_per_side===240&&c.max_evaluations_per_side===2*c.max_steps_per_side+1&&
    c.max_evaluations===2*c.max_evaluations_per_side&&c.timeout_s===600&&c.max_force_eh_bohr===1e-5&&c.max_step_angstrom===.20&&
    c.rmsd_limit_angstrom===.10&&c.angle_limit_deg===15&&c.energy_limit_kj_mol===1
}

const sameAxis=(c,s)=>list(c?.dihedral_atoms,s.atoms.length,(a,i)=>a===s.atoms[i])

export function validDescentPlan(v,p) {
  return samePeak(v?.config,p)&&typeof v.reason==='string'&&(v.runnable===true?grant(v):
    v.runnable===false&&!!v.reason&&v.preview_id===null&&v.expires_in===0)
}

function validJob(j,id,c) {
  const p=j?.progress
  return ticket(j?.task_id)&&(!id||id===j.task_id)&&['running','canceling','succeeded','failed','canceled'].includes(j.status)&&
    typeof j.message==='string'&&['check','negative','positive','audit'].includes(p?.phase)&&
    count(p.evaluations,c.max_evaluations)&&count(p.step,c.max_steps_per_side)&&
    (p.max_force_eh_bohr===null||nonnegative(p.max_force_eh_bohr))
}

// Never derive a pairing from the graph. Bind the service's reviewed
// trajectories to both original probes and the NEB endpoints before display.
export function validDescent(v,neb,p,config) {
  return !!v&&grant(v)&&validLandingRecord(v.result,neb,p,config)
}

export function validLandingRecord(r,neb,p,config) {
  const c=r?.config
  if(!samePeak(c,p)||!controls.every(k=>c[k]===config[k])||
    r.peak_energy_eh!==p.energy_eh||!nonnegative(r.reference_rmsd_angstrom)||!nonnegative(r.landing_rmsd_angstrom)||
    typeof r.matched!=='boolean'||typeof r.verdict!=='string'||!r.verdict||!strings(r.limits)||!strings(r.reasons)||
    !list(r.pairings,2,(a,i)=>a?.assignment===(i?'BA':'AB')&&typeof a.matched==='boolean')) return false
  const matches=r.pairings.filter(a=>a.matched)
  if(r.matched) {
    if(r.reasons.length||matches.length!==1||r.assignment!==matches[0].assignment||
      Math.min(r.reference_rmsd_angstrom,r.landing_rmsd_angstrom)<=c.rmsd_limit_angstrom) return false
  } else if(matches.length||r.assignment!==null||!r.reasons.length) return false
  const atoms=(rows,original)=>list(rows,c.atoms_count,(a,i)=>a?.index===i+1&&a.element===p.atoms[i].element&&
    ['x','y','z'].every(k=>finite(a[k])&&(!original||Math.abs(a[k]-original[i][k])<1e-8)))
  if(!list(r.references,2,(ref,i)=>{
    const original=neb.frames[i?c.images-1:0]
    return ref?.endpoint===(i?'B':'A')&&atoms(ref.atoms,original.atoms)&&angle(ref.dihedral_deg)&&
      ref.dihedral_deg===original.dihedral_deg&&ref.energy_eh===original.energy_eh
  })) return false
  return list(r.sides,2,(s,i)=>{
    const probe=p.sides[i]
    if(s?.sign!==probe.sign||typeof s.converged!=='boolean'||typeof s.reason!=='string'||
      !sha(s.input_sha256)||!sha(s.log_sha256)||!count(s.steps,c.max_steps_per_side)||
      !count(s.evaluations,c.max_evaluations_per_side)||s.evaluations<s.steps+1||
      !list(s.trajectory,s.steps+1,(f,j,a)=>f?.step===j&&count(f.evaluation,s.evaluations)&&
        (j?f.evaluation>a[j-1].evaluation:f.evaluation===1&&Math.abs(f.energy_eh-probe.energy_eh)<=p.config.center_energy_tolerance_eh)&&
        atoms(f.atoms,j?null:probe.atoms)&&finite(f.energy_eh)&&finite(f.delta_kj_mol)&&
        Math.abs((f.energy_eh-r.peak_energy_eh)*kjMolPerEh-f.delta_kj_mol)<1e-7&&
        nonnegative(f.max_force_eh_bohr)&&angle(f.dihedral_deg))) return false
    const end=s.trajectory.at(-1)
    if((s.converged&&end.max_force_eh_bohr>c.max_force_eh_bohr)||(r.matched&&(!s.converged||!s.steps))) return false
    return list(s.comparisons,2,(m,j)=>m?.endpoint===r.references[j].endpoint&&
      nonnegative(m.rmsd_angstrom)&&angle(m.dihedral_difference_deg)&&finite(m.energy_difference_kj_mol)&&
      Math.abs((end.energy_eh-r.references[j].energy_eh)*kjMolPerEh-m.energy_difference_kj_mol)<1e-7&&
      typeof m.similar==='boolean'&&typeof m.geometry_similar==='boolean'&&(!m.similar||m.geometry_similar)&&
      (!r.matched||m.geometry_similar===(r.assignment[i]===m.endpoint)&&m.similar===m.geometry_similar&&
        (!c.dihedral_atoms.length||m.dihedral_difference_deg!==null)))
  })&&r.evaluations===r.sides[0].evaluations+r.sides[1].evaluations
}

export function descentStage(input,nebID,peakID,neb,peak,remember) {
  return {
    prefix:'pd',base:'/api/path-descent/',filename:'MolWeave-path-descent.zip',button,remember,
    name:'两侧松弛',backLabel:'返回峰顶曲率',preparing:'8　核对两侧松弛条件',running:'9　独立松弛两侧',
    checking:'9　重核两侧轨迹与原端点',title:r=>'9　两侧落点 · '+(r.matched?'得到唯一相似配对':'未确定唯一对应'),
    request:{input,neb_task_id:nebID,curvature_task_id:peakID},plan:v=>plan(v,peak),progressLine,
    next:{id:'minima',entry:minimaEntry,create:(q,taskID,r,save)=>minimaStage(q,nebID,peakID,taskID,r,save)},
    resultView:descentView,viewer:(root,r,seed)=>viewer(root,r,seed,peak),validJob,
    validPlan:(v,seed)=>validDescentPlan(v,peak)&&sameAxis(v.config,seed),
    validResult:(v,seed,c)=>validDescent(v,neb,peak,c)&&sameAxis(v.result.config,seed)
  }
}
