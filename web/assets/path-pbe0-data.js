import { sha, kjMolPerEh } from './precision.js'
import { plain } from './end-replay.js'
import { exchangeFrames } from './path-exchange.js'

export const token=s=>typeof s==='string'&&/^[A-Za-z0-9_-]{32}$/.test(s)
const count=(n,max)=>Number.isInteger(n)&&n>0&&n<=max
const three=(arr,check)=>Array.isArray(arr)&&arr.length===3&&arr.every(check)
const ticket=x=>token(x.preview_id)&&x.preview_id!==x.task_id&&count(x.expires_in,600)
const fixed={
  method:'PBE0',reference:'RKS',basis:'6-31G(d,p)',pyscf_version:'2.15.0',unit:'Angstrom',medium:'gas',
  charge:0,multiplicity:1,cart:false,symmetry:false,density_fitting:false,dispersion:false,
  grid_level:3,threads:1,conv_tol:1e-10,max_cycle:80,max_seconds:300,total_seconds:900,max_memory_mb:512
}
const frameKeys=['frame','role','sign','step','image','energy_eh']
const settings=c=>Object.keys(fixed).every(key=>c?.[key]===fixed[key])

// The source must already have passed the complete read-only replay checks.
// A plan or download must match that specific offer, including reversed sides.
export function validPlan(p,v) {
  const frames=exchangeFrames(v),c=p?.config
  if(!frames||p?.sha256!==v.sha256||p.descent_zip_sha256!==v.descent.sha256||p.package_version!==v.package_version||p.assignment!==v.result.assignment||
     !three(p.frames,(f,i)=>frameKeys.every(k=>f?.[k]===frames[i][k]))||!plain(p.reason)||
     !settings(c)||c.atoms_count!==v.result.config.atoms_count||
     !count(c.electrons,32*9)||c.electrons%2||!count(c.basis_functions,32*14)) return false
  if(p.runnable===false) return !!p.reason.trim()&&p.task_id===null&&p.preview_id===null&&p.expires_in===0
  return p.runnable===true&&token(p.task_id)&&ticket(p)&&c.atoms_count<=12&&c.electrons<=60&&c.basis_functions<=144
}

const matches=(v,p)=>!!v&&v.task_id===p.task_id&&v.sha256===p.sha256
export function validJob(j,p) {
  const progress=j?.progress
  return matches(j,p)&&['running','canceling','canceled','failed','succeeded'].includes(j.status)&&plain(j.message)&&
    ['check','A','peak','B','audit'].includes(progress?.phase)&&Number.isInteger(progress.completed)&&
    progress.completed>=0&&progress.completed<=3&&(j.status!=='succeeded'||progress.completed===3)
}

function validOrder(r,method,key) {
  const order=r[method+'_order']
  const energies=new Map(r.frames.map(f=>[f.role,f[key]]))
  return three(order,(role,i)=>energies.has(role)&&(!i||energies.get(order[i-1])<=energies.get(role)))&&new Set(order).size===3
}

const finite=Number.isFinite
const close=(a,b)=>finite(a)&&Math.abs(a-b)<1e-7
export function validReview(v,p) {
  const r=v?.result,c=p.config
  if(!matches(v,p)||!ticket(v)||v.preview_id===p.preview_id||!r||r.assignment!==p.assignment||
     r.sha256!==p.sha256||r.descent_zip_sha256!==p.descent_zip_sha256||r.package_version!==p.package_version||r.near_zero_kj_mol!==1||
     !Object.keys(c).every(k=>r.config?.[k]===c[k])||r.versions?.pyscf!==c.pyscf_version||
     !['numpy','scipy','libxc'].every(k=>plain(r.versions[k])&&r.versions[k])||
     !Array.isArray(r.warnings)||!r.warnings.every(plain)) return false
  if(!three(r.frames,(f,i)=>{
    if(!frameKeys.every(k=>f?.[k]===p.frames[i][k])) return false
    const a=r.frames[0]
    return f.converged===true&&finite(f.pbe0_eh)&&count(f.cycles,c.max_cycle)&&
      count(f.grid_points,Number.MAX_SAFE_INTEGER)&&close(f.trace_ds,c.electrons)&&
      Array.isArray(f.scf_history_eh)&&f.scf_history_eh.length===f.cycles&&f.scf_history_eh.every(finite)&&
      ['xyz','input','result','output'].every(k=>sha(f[k+'_sha256']))&&
      close(f.xtb_kj_mol,(f.energy_eh-a.energy_eh)*kjMolPerEh)&&
      close(f.pbe0_kj_mol,(f.pbe0_eh-a.pbe0_eh)*kjMolPerEh)&&
      close(f.shift_kj_mol,f.pbe0_kj_mol-f.xtb_kj_mol)
  })) return false
  return validOrder(r,'xtb','energy_eh')&&validOrder(r,'pbe0','pbe0_eh')
}
