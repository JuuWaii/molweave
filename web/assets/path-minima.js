import { sha } from './precision.js'
import { button as parentButton } from './path-descent-view.js'
import { button, plan, progressLine, minimaView, viewer } from './path-minima-view.js'

const ticket=x=>typeof x==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(x)
const count=(x,max)=>Number.isSafeInteger(x)&&x>=0&&x<=max
const grant=v=>ticket(v.preview_id)&&count(v.expires_in,600)&&v.expires_in>0
const list=(xs,n,f)=>Array.isArray(xs)&&xs.length===n&&xs.every(f)
const text=x=>typeof x==='string'
const lines=xs=>Array.isArray(xs)&&xs.every(text)
const finite=Number.isFinite
const positive=x=>finite(x)&&x>0
const bounded=(x,max)=>finite(x)&&x>=0&&x<=max
const upstream=['method','engine','medium','charge','multiplicity','threads','atoms_count','images',
  'peak_index','accuracy','electronic_temperature_k','bohr_angstrom','eh_kj_mol','neb_input_sha256',
  'neb_log_sha256','curvature_input_sha256','curvature_log_sha256','probe_input_sha256','probe_log_sha256']
const eligible=d=>list(d?.sides,2,(s,i)=>s?.sign===2*i-1&&s.converged===true&&sha(s.input_sha256)&&sha(s.log_sha256))

export function minimaEntry(d,previous) {
  if(!eligible(d)) return '<small class="ps-risk">两侧都收敛后才可核对末态频率。请查看各侧停止原因，仍可下载两侧松弛报告。</small>'
  return `<div class="row wrap between pcr-entry">
    <div>两个落点都接近局部极小值吗？<small>逐侧检查振动曲率。须另行授权，原松弛报告仍可单独下载。</small></div>
    <div class="row wrap">${previous?parentButton('reopen','重看末态频率','reset'):''}
      ${parentButton('minima',previous?'重新准备末态频率':'核对两侧末态频率','profile',previous?'text':'outline')}</div>
  </div>`
}

// These are checks on the received plan, never client-supplied settings.
function sameSource(c,d) {
  if(!c||!eligible(d)||!upstream.every(k=>c[k]===d.config[k])) return false
  const n=c.atoms_count
  return c.method==='GFN2-xTB'&&c.medium==='gas'&&c.threads===1&&c.charge===0&&c.multiplicity===1&&
    count(n,32)&&n>=4&&c.assignment===d.assignment&&
    list(c.last_steps,2,(step,i)=>step===d.sides[i].steps)&&
    list(c.descent_log_sha256,2,(h,i)=>h===d.sides[i].log_sha256)&&
    list(c.descent_input_sha256,2,(h,i)=>h===d.sides[i].input_sha256)&&
    list(c.steps_angstrom,2,(h,i)=>h===[.005,.01][i])&&c.timeout_s===600&&
    c.max_evaluations_per_side===12*n+1&&c.max_evaluations===2*c.max_evaluations_per_side&&
    Number.isSafeInteger(c.max_log_bytes_per_side)&&c.max_log_bytes_per_side>0&&
    c.max_force_eh_bohr===1e-5&&c.center_energy_tolerance_eh===1e-9&&c.center_gradient_tolerance_eh_bohr===1e-8&&
    c.soft_cm1===100&&c.min_overlap===.95&&c.min_separation_cm1===5&&
    c.absolute_tolerance_cm1===5&&c.relative_tolerance===.01
}

export function validMinimaPlan(v,d) {
  return sameSource(v?.config,d)&&text(v.reason)&&(v.runnable===true?grant(v):
    v.runnable===false&&!!v.reason&&v.preview_id===null&&v.expires_in===0)
}

function validJob(j,id,c) {
  const p=j?.progress
  return ticket(j?.task_id)&&(!id||id===j.task_id)&&text(j.message)&&
    ['running','canceling','succeeded','failed','canceled'].includes(j.status)&&
    ['check','negative','positive','audit'].includes(p?.phase)&&count(p.evaluations,c.max_evaluations)&&
    count(p.side_evaluations,c.max_evaluations_per_side)&&p.side_evaluations<=p.evaluations
}

const normalized=(v,n)=>list(v,n,row=>list(row,3,finite))&&
  Math.abs(Math.max(...v.map(row=>Math.hypot(...row)))-1)<1e-7
const states=['positive','negative','uncertain']
const waves=['frequency_cm1','coarse_cm1']

function validModes(s,c) {
  const n=c.atoms_count,size=3*n-s.rigid_modes
  if(!list(s.modes,size,(m,i,all)=>{
    if(!m||m.index!==i+1||!states.includes(m.status)||typeof m.stable!=='boolean'||!lines(m.reasons)||
      !waves.every(k=>finite(m[k])&&(!i||m[k]>=all[i-1][k]))||!bounded(m.overlap,1+1e-9)||
      !finite(m.delta_cm1)||Math.abs(Math.abs(m.frequency_cm1-m.coarse_cm1)-m.delta_cm1)>1e-7||
      !normalized(m.vector,n)||!normalized(m.coarse_vector,n)||!list(m.group,2,k=>count(k,size)&&k>=1)) return false
    const [a,b]=m.group
    if(a>m.index||b<m.index||!all.slice(a-1,b).every(row=>row?.group?.[0]===a&&row.group[1]===b&&row.status===m.status&&row.overlap===m.overlap)) return false
    if(m.status==='uncertain') return !m.stable&&!!m.reasons.length
    return m.stable&&!m.reasons.length&&m.delta_cm1<=Math.max(c.absolute_tolerance_cm1,Math.abs(m.frequency_cm1)*c.relative_tolerance)&&
      m.overlap>=c.min_overlap&&waves.every(k=>m.status==='positive'?m[k]>=c.soft_cm1:m[k]<=-c.soft_cm1)
  })) return false
  const countAt=(i,pred)=>s.modes.filter(m=>pred(m[waves[i]])).length
  return list(s.lowest_cm1,2,(x,i)=>x===s.modes[0][waves[i]])&&
    list(s.negative_counts,2,(x,i)=>x===countAt(i,w=>w<0))&&
    list(s.soft_counts,2,(x,i)=>x===countAt(i,w=>Math.abs(w)<c.soft_cm1))&&
    (s.status==='positive')===s.modes.every(m=>m.status==='positive')&&
    (s.status==='negative')===s.modes.some(m=>m.status==='negative')
}

// Check both centers against the last accepted steps, even if neither side
// can be assigned to A/B. Assignment is never inferred from a frequency.
export function validMinima(v,d,planConfig) {
  return !!v&&grant(v)&&validMinimaRecord(v.result,d,planConfig)
}

// Recipients check the same data without ever obtaining a run or save ticket.
export function validMinimaRecord(r,d,planConfig) {
  const c=r?.config
  if(!r||!sameSource(c,d)||c.max_log_bytes_per_side!==planConfig?.max_log_bytes_per_side||
    r.assignment!==d.assignment||r.matched!==d.matched||r.evaluations!==c.max_evaluations||
    !text(r.verdict)||!r.verdict||!lines(r.limits)||!list(r.masses_amu,c.atoms_count,positive)||
    !['python','numpy','tblite'].every(k=>text(r.versions?.[k])&&r.versions[k]===d.versions?.[k])) return false
  return list(r.sides,2,(s,i)=>{
    const end=d.sides[i].trajectory.at(-1)
    return s?.sign===d.sides[i].sign&&s.step===end.step&&s.reference===(d.assignment?.[i]??null)&&
      s.source_energy_eh===end.energy_eh&&finite(s.energy_eh)&&Math.abs(s.energy_eh-end.energy_eh)<=c.center_energy_tolerance_eh&&
      bounded(s.max_force_eh_bohr,c.max_force_eh_bohr)&&bounded(s.gradient_difference_eh_bohr,c.center_gradient_tolerance_eh_bohr)&&
      s.evaluations===c.max_evaluations_per_side&&sha(s.input_sha256)&&sha(s.log_sha256)&&
      list(s.atoms,c.atoms_count,(a,j)=>a&&['index','element','x','y','z'].every(k=>a[k]===end.atoms[j][k]))&&
      typeof s.linear==='boolean'&&s.rigid_modes===(s.linear?5:6)&&states.includes(s.status)&&
      text(s.verdict)&&!!s.verdict&&lines(s.reasons)&&validModes(s,c)
  })&&r.both_positive===r.sides.every(s=>s.status==='positive')
}

export function minimaStage(input,nebID,peakID,descentID,d,remember) {
  return {
    prefix:'pm',base:'/api/path-minima/',filename:'MolWeave-path-minima.zip',button,remember,
    request:{input,neb_task_id:nebID,curvature_task_id:peakID,descent_task_id:descentID},
    name:'两侧末态频率',backLabel:'返回两侧松弛',preparing:'10　核对两侧末态频率',running:'11　计算两侧末态频率',
    checking:'11　重核末态、梯度和双步长频率',title:()=> '11　两侧末态频率',
    plan:v=>plan(v,d),validJob,progressLine,resultView:minimaView,viewer,
    validPlan:v=>validMinimaPlan(v,d),validResult:(v,seed,c)=>validMinima(v,d,c)
  }
}
