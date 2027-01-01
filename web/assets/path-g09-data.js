import { sha, kjMolPerEh } from './precision.js'
import { plain } from './end-replay.js'
import { exchangeFrames } from './path-exchange.js'

export const route='#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D'
export const ticket=id=>typeof id==='string'&&/^[A-Za-z0-9_-]{32}$/.test(id)
const count=(x,max)=>Number.isInteger(x)&&x>0&&x<=max
const finite=Number.isFinite
const within=(x,max)=>finite(x)&&x>=0&&x<=max
const close=(x,y)=>finite(x)&&Math.abs(x-y)<1e-7
const three=a=>Array.isArray(a)&&a.length===3
const reference=['frame','role','sign','step','image','energy_eh']
const pairs=[['B','A'],['peak','A'],['peak','B']]

export function fileError(files) {
  if(files.length!==3) return '请一次选齐 3 份完整日志，A、峰帧、B 各一份。'
  for(const [i,f] of files.entries()) {
    if(!plain(f?.name)||!/^.+\.(?:log|out)$/i.test(f.name)||/[\\/]/.test(f.name))
      return `第 ${i+1} 份请选择 .log 或 .out 单作业标准输出。`
    if(!count(f.size,2*1024**2)) return `第 ${i+1} 份日志为空或超过 2 MiB，请核对原文件。`
  }
  return ''
}

function point(f,original,source,hashes) {
  if(!reference.every(k=>f?.[k]===original[k])||!count(f.log_index,3)||
     !sha(f.log_sha256)||hashes[f.log_index-1]!==f.log_sha256||!sha(f.gjf_sha256)||!sha(f.xyz_sha256)||
     f.title!==`MW126-${f.frame}-${f.role}-${source.slice(0,24)}-${f.xyz_sha256.slice(0,20)}`) return false
  const lines=[f.title_line,f.orientation_line,f.scf_line,f.archive_line]
  if(!lines.every((x,i)=>count(x,50001)&&(!i||x>lines[i-1]))||
     !count(f.cycles,128)||!Array.isArray(f.iterations)||f.iterations.length!==f.cycles||
     !f.iterations.every((a,i)=>Array.isArray(a)&&a.length===4&&a[0]===i+1&&a.every(finite)&&a[2]>=0&&a[3]>=a[2])) return false
  const last=f.iterations.at(-1)
  return typeof f.energy_printed_eh==='string'&&/^-\d{1,5}\.\d{8,16}$/.test(f.energy_printed_eh)&&
    Number(f.energy_printed_eh)===f.g09_eh&&f.g09_eh<0&&f.g09_eh>-10000&&
    Math.abs(last[1]-f.g09_eh)<=5.01e-9&&last[2]<=1e-8&&last[3]<=1e-6&&
    finite(f.archive_energy_eh)&&Math.abs(f.archive_energy_eh-f.g09_eh)<=5.1e-8&&
    within(f.archive_rmsd,1e-8)&&within(f.conv,1e-8)&&within(f.max_error_angstrom,5.00001e-7)
}

// Match the review to the four files actually selected. Keep the server's
// differences from the unrounded printed values, including near-ties.
export function validPreview(v,source,hashes) {
  const r=v?.result,frames=exchangeFrames(source)
  if(!frames||!r||!ticket(v.preview_id)||!count(v.expires_in,600)||!three(hashes)||new Set(hashes).size!==3||
     r.sha256!==source.sha256||r.descent_zip_sha256!==source.descent.sha256||
     r.assignment!==source.result.assignment||r.package_version!==source.package_version||
     r.route!==route||typeof r.revision!=='string'||!/^(?:A\.0[12]|[B-E]\.01)$/.test(r.revision)||
     typeof r.synthetic!=='boolean'||r.near_zero_kj_mol!==1||!plain(r.interpretation)||
     !Array.isArray(r.warnings)||!r.warnings.every(plain)||!three(r.differences)||!three(r.frames)) return false
  const s=r.source,c=source.result.config
  if(s?.minima_zip_sha256!==r.sha256||s.descent_zip_sha256!==r.descent_zip_sha256||
     s.assignment!==r.assignment||s.package_version!==r.package_version||
     !['method','engine','medium','images','peak_index','electronic_temperature_k',
       'neb_input_sha256','neb_log_sha256','curvature_input_sha256','curvature_log_sha256',
       'probe_input_sha256','probe_log_sha256'].every(k=>s[k]===c[k])||
     JSON.stringify(s.steps_angstrom)!==JSON.stringify(c.steps_angstrom)||
     JSON.stringify(s.dihedral_atoms)!==JSON.stringify(source.descent.result.config.dihedral_atoms)) return false
  const atoms=frames[0].atoms,z={H:1,C:6,N:7,O:8,F:9}
  if(r.atoms_count!==atoms.length||r.electrons!==atoms.reduce((n,a)=>n+z[a.element],0)||
     r.basis_functions!==atoms.reduce((n,a)=>n+(a.element==='H'?5:14),0)||
     !r.frames.every((f,i)=>point(f,frames[i],source.sha256,hashes))||
     !['log_index','xyz_sha256','gjf_sha256'].every(key=>new Set(r.frames.map(f=>f[key])).size===3)) return false
  const by=new Map(r.frames.map(f=>[f.role,f]))
  for(const [k,key] of [['xtb_order','energy_eh'],['g09_order','g09_eh']]) {
    const a=r[k]
    if(!three(a)||new Set(a).size!==3||!a.every((x,i)=>by.has(x)&&(!i||by.get(a[i-1])[key]<=by.get(x)[key]))) return false
  }
  const consistent=(row,l,h)=>close(row.xtb_kj_mol,(l.energy_eh-h.energy_eh)*kjMolPerEh)&&
    close(row.g09_kj_mol,(l.g09_eh-h.g09_eh)*kjMolPerEh)&&close(row.shift_kj_mol,row.g09_kj_mol-row.xtb_kj_mol)
  return r.frames.every(f=>consistent(f,f,by.get('A')))&&pairs.every(([left,right],i)=>{
    const d=r.differences[i]
    return d?.left===left&&d.right===right&&consistent(d,by.get(left),by.get(right))
  })&&r.order_changed===r.differences.some(d=>Math.sign(d.xtb_kj_mol)!==Math.sign(d.g09_kj_mol))
}
