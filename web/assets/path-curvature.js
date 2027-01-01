import { descentEntry, descentStage } from './path-descent.js'
import { kjMolPerEh, sha } from './precision.js'
import { button as nebButton } from './path-neb-view.js'
import { button, plan, progressLine, curvatureView, viewer } from './path-curvature-view.js'

const ticket=x=>typeof x==='string'&&/^[A-Za-z0-9_-]{32}$/.test(x)
const grant=v=>ticket(v?.preview_id)&&Number.isInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600
const finite=Number.isFinite
const positive=x=>finite(x)&&x>0
const force=x=>x===0||positive(x)
const ratio=x=>force(x)&&x<=1+1e-9
const list=(a,n,f)=>Array.isArray(a)&&a.length===n&&a.every(f)
const strings=a=>Array.isArray(a)&&a.every(x=>typeof x==='string')
const vector=(a,n)=>list(a,n,v=>list(v,3,finite))
const normalized=(a,n)=>vector(a,n)&&Math.abs(Math.max(...a.map(v=>Math.hypot(...v)))-1)<1e-7
const keys=['method','engine','medium','charge','multiplicity','images','atoms_count','peak_index',
  'neb_input_sha256','neb_log_sha256','displacement_angstrom','max_evaluations','threads','timeout_s',
  'force_limit_ev_angstrom','significant_cm1','min_overlap','min_tangent_overlap','energy_margin_eh',
  'center_energy_tolerance_eh','electronic_temperature_k','accuracy','max_iter','bohr_angstrom','ev_per_eh',
  'center_gradient_tolerance_eh_bohr','min_separation_cm1','eh_kj_mol']

export function restriction(r) {
  if(!r.converged) return '本次路径未收敛，请调整初值再试。'
  if(r.peaks.length>1) return '有多个内峰，请先分段核对，不能只取其中最高的一个。'
  if(r.peaks.length!==1||r.peaks[0]!==r.peak_index||!positive(r.forward_kj_mol)||!positive(r.reverse_kj_mol))
    return '没有分辨出唯一且高于两端的内峰，请核对端点、旋向和帧数。'
  if(r.climb_index!==r.peak_index) return '最高内点与爬山图像不一致，请重新检查路径。'
  return ''
}

export function curvatureEntry(r,previous) {
  const reason=restriction(r)
  return reason?`<small class="ps-risk">暂不能复核曲率。${reason} 仍可下载本次 NEB 报告。</small>`:
    `<div class="row wrap between pcr-entry">
      <div>峰顶是否只有一个负模？<small>只检查第 ${r.peak_index} 帧，需单独授权。NEB 报告仍可在下方下载。</small></div>
      <div class="row wrap">${previous?nebButton('reopen','重看曲率结果','reset'):''}
      ${nebButton('curvature',previous?'重新准备曲率计算':'核对峰顶曲率','profile',previous?'text':'outline')}</div>
    </div>`
}

function samePath(c,neb) {
  return !restriction(neb)&&c?.method==='GFN2-xTB'&&c.engine===neb.config.engine&&
    c.medium==='gas'&&c.charge===0&&c.multiplicity===1&&c.threads===1&&
    c.images===neb.frames.length&&c.atoms_count===neb.config.atoms_count&&c.peak_index===neb.peak_index&&
    c.neb_input_sha256===neb.input_sha256&&c.neb_log_sha256===neb.log_sha256&&
    list(c.steps_angstrom,2,(h,i)=>h===[.005,.010][i])&&c.displacement_angstrom===.05&&
    c.max_evaluations===12*c.atoms_count+3&&positive(c.timeout_s)&&c.force_limit_ev_angstrom===neb.config.ci_ev_angstrom&&
    ['accuracy','max_iter','bohr_angstrom','ev_per_eh','electronic_temperature_k'].every(k=>c[k]===neb.config[k])&&
    positive(c.center_energy_tolerance_eh)&&
    positive(c.energy_margin_eh)&&positive(c.significant_cm1)&&positive(c.min_separation_cm1)&&
    ratio(c.min_overlap)&&ratio(c.min_tangent_overlap)
}

export function validCurvaturePlan(v,neb) {
  return samePath(v?.config,neb)&&typeof v.reason==='string'&&(v.runnable===true?grant(v):
    v.runnable===false&&!!v.reason&&v.preview_id===null&&v.expires_in===0)
}

function validJob(j,id,c) {
  const p=j?.progress
  return ticket(j?.task_id)&&(!id||id===j.task_id)&&['running','canceling','succeeded','failed','canceled'].includes(j.status)&&
    typeof j.message==='string'&&['center','fine','coarse','sides','audit'].includes(p?.phase)&&
    Number.isInteger(p.evaluations)&&p.evaluations>=0&&p.evaluations<=c.max_evaluations
}

// The service decides the verdict from its replay, including cases with no
// unique mode to probe. Refuse incomplete, contradictory or unrelated displays.
export function validCurvature(v,neb,config) {
  return !!v&&grant(v)&&validPeakRecord(v.result,neb,config)
}

export function validPeakRecord(r,neb,config) {
  const c=r?.config
  if(!samePath(c,neb)||!keys.every(k=>c[k]===config[k])||!sha(r.input_sha256)||!sha(r.log_sha256)||
    typeof r.candidate!=='boolean'||typeof r.verdict!=='string'||!r.verdict||!strings(r.reasons)||!strings(r.limits)||
    (!r.candidate&&!r.reasons.length)) return false
  const n=c.atoms_count,peak=neb.frames[c.peak_index-1]
  const atoms=(rows,sign=0)=>list(rows,n,(a,i)=>a?.index===i+1&&a.element===peak.atoms[i].element&&
    ['x','y','z'].every((k,j)=>finite(a[k])&&
      Math.abs(a[k]-peak.atoms[i][k]-(sign?sign*c.displacement_angstrom*r.modes[0].vector[i][j]:0))<1e-7))
  if(r.dihedral_deg!==peak.dihedral_deg||r.neb_energy_eh!==peak.energy_eh||
    r.neb_true_max_ev_angstrom!==peak.true_max_ev_angstrom||r.neb_band_max_ev_angstrom!==neb.max_force_ev_angstrom||
    !atoms(r.atoms)||!list(r.masses_amu,n,positive)||!vector(r.gradient_eh_bohr,n)||!list(r.asymmetry,2,force)||
    !finite(r.energy_eh)||Math.abs(r.energy_eh-peak.energy_eh)>c.center_energy_tolerance_eh||!force(r.true_max_ev_angstrom)||
    r.true_max_ev_angstrom>=c.force_limit_ev_angstrom||!list(r.modes,3*n-6,(m,i)=>
      m?.index===i+1&&finite(m.frequency_cm1)&&finite(m.coarse_cm1)&&ratio(m.overlap)&&ratio(m.tangent_overlap)&&
      force(m.tangent_angle_deg)&&m.tangent_angle_deg<=90&&typeof m.stable==='boolean'&&normalized(m.vector,n)&&normalized(m.coarse_vector,n))) return false
  const count=(j,check)=>r.modes.filter(m=>check(j?m.coarse_cm1:m.frequency_cm1)).length
  if(!list(r.negative_counts,2,(x,j)=>x===count(j,f=>f<0))||
    !list(r.significant_counts,2,(x,j)=>x===count(j,f=>f < -c.significant_cm1))) return false
  if(r.mode_index===null) return !r.candidate&&r.probe_input_sha256===null&&r.probe_log_sha256===null&&
    Array.isArray(r.sides)&&!r.sides.length&&r.evaluations===c.max_evaluations-2
  const first=r.modes[0]
  if(!sha(r.probe_input_sha256)||!sha(r.probe_log_sha256)||r.mode_index!==1||!first.stable||
    !r.negative_counts.every(x=>x===1)||!r.significant_counts.every(x=>x===1)||
    r.evaluations!==c.max_evaluations||!list(r.sides,2,(s,i)=>s?.sign===(i?1:-1)&&atoms(s.atoms,s.sign)&&
      vector(s.gradient_eh_bohr,n)&&finite(s.energy_eh)&&finite(s.outward_slope_eh_angstrom)&&
      finite(s.delta_kj_mol)&&force(s.true_max_ev_angstrom)&&
      Math.abs((s.energy_eh-r.energy_eh)*kjMolPerEh-s.delta_kj_mol)<1e-7)) return false
  return !r.candidate||(!r.reasons.length&&r.modes.every(m=>m.stable&&m.overlap>=c.min_overlap)&&
    r.sides.every(s=>s.energy_eh-r.energy_eh < -c.energy_margin_eh&&s.outward_slope_eh_angstrom<0)&&
    first.tangent_overlap>=c.min_tangent_overlap)
}

export function curvatureStage(input,id,neb,remember) {
  return {
    prefix:'pcr',base:'/api/path-curvature/',filename:'MolWeave-path-curvature.zip',button,remember,
    backLabel:'返回能量路径',name:'核对峰顶曲率',preparing:'6　核对峰顶曲率',running:'7　计算曲率与负模',checking:'7　重核峰顶与两步长证据',
    title:r=>'7　'+(r.candidate?'一阶鞍点候选':'峰顶曲率 · 证据不足'),
    next:{id:'descent',entry:descentEntry,create:(q,peakID,r,save)=>descentStage(q,id,peakID,neb,r,save)},
    request:{input,neb_task_id:id},plan:(v,seed)=>plan(v,neb,seed?.budget?.curvature),progressLine,
    resultView:curvatureView,viewer,validJob,
    validPlan:(v,seed)=>validCurvaturePlan(v,neb)&&(!seed?.budget||
      ['max_evaluations','timeout_s'].every(k=>seed.budget.curvature[k]===v.config[k])),
    validResult:(v,seed,c)=>validCurvature(v,neb,c)
  }
}
