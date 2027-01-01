import { sha, kjMolPerEh } from './precision.js'
import { supportedFrom } from './releases.js'
import { ticket } from './path-g09-data.js'
import { plain } from './end-replay.js'
import { exchangeFrames } from './path-exchange.js'

const count=(n,max)=>Number.isInteger(n)&&n>0&&n<=max
const list=(a,n)=>Array.isArray(a)&&a.length===n
const textList=a=>Array.isArray(a)&&a.length<=32&&a.every(plain)
const keys=(obj,expected)=>obj&&Object.keys(obj).length===expected.length&&expected.every(k=>Object.hasOwn(obj,k))
const same=(n,expected)=>Number.isFinite(n)&&Math.abs(n-expected)<1e-7
const pairs=[['B','A'],['peak','A'],['peak','B']]
const fields=['frame','role','sign','step','image','energy_eh']
const releases={pyscf:supportedFrom('0.127.0'),g09:supportedFrom('0.128.0')}

export function fileError(files) {
  if(!count(files.length,2)) return '一次选 1 或 2 份结果 ZIP，每种程序至多一份。'
  for(const [i,f] of files.entries()) {
    if(!count(f?.size,2*1024**2)) return `第 ${i+1} 份结果为空或超过 2 MiB。请核对文件类型。`
  }
  return ''
}

function validReports(r,hashes) {
  if(!Array.isArray(hashes)||!count(hashes.length,2)||new Set(hashes).size!==hashes.length||
     !list(r.reports,hashes.length)||typeof r.synthetic!=='boolean') return false
  for(const [i,x] of r.reports.entries()) {
    if(!['pyscf','g09'].includes(x?.method)||!releases[x.method].includes(x.version)||
       Number(x.version.split('.')[1])<Number(r.package_version.split('.')[1])||
       !count(x.index,hashes.length)||!sha(x.sha256)||x.sha256!==hashes[x.index-1]||
       !plain(x.engine)||(x.method==='pyscf'?x.engine!=='PySCF 2.15.0':!/^Gaussian 09 Rev\. (?:A\.0[12]|[B-E]\.01)$/.test(x.engine))||
       typeof x.synthetic!=='boolean') return false
    if(hashes.length===2&&x.method!==['pyscf','g09'][i]) return false
  }
  return r.reports.some(x=>x.synthetic)===r.synthetic&&new Set(r.reports.map(x=>x.index)).size===hashes.length
}

// Only render the reports selected for this particular replay. The server
// reconstructs all inputs and computes the differences at source precision.
// The arithmetic here detects a mixed/stale response; it never supplies data.
export function validPreview(v,source,hashes) {
  const r=v?.result,frames=exchangeFrames(source)
  if(!frames||!r||!ticket(v.preview_id)||!count(v.expires_in,600)||
     r.sha256!==source.sha256||r.descent_zip_sha256!==source.descent.sha256||
     r.package_version!==source.package_version||r.assignment!==source.result.assignment||
     !validReports(r,hashes)||!list(r.frames,3)||!list(r.differences,3)||
     r.near_zero_kj_mol!==1||!textList(r.warnings)||!plain(r.interpretation)||!textList(r.limits)) return false
  const reports=r.reports.map(x=>x.method),all=['xtb',...reports],z={C:6,H:1,N:7,O:8,F:9}
  if(!keys(r.orders,all)||r.atoms_count!==frames[0].atoms.length||
     r.electrons!==frames[0].atoms.reduce((n,a)=>n+z[a.element],0)) return false
  for(const [i,f] of r.frames.entries()) {
    if(!fields.every(k=>f?.[k]===frames[i][k])||!sha(f.xyz_sha256)||
       !keys(f.eh,all)||!keys(f.relative,all)||!keys(f.cycles,reports)||!keys(f.evidence_sha256,reports)||
       !reports.every(k=>count(f.cycles[k],k==='pyscf'?80:128)&&sha(f.evidence_sha256[k]))||
       !all.every(k=>typeof f.eh[k]==='string'&&/^-?\d{1,6}(?:\.\d{1,24})?(?:[Ee][+-]?\d{1,3})?$/.test(f.eh[k])&&
         Number.isFinite(+f.eh[k])&&same(f.relative[k],(+f.eh[k]-r.frames[0].eh[k])*kjMolPerEh))||
       +f.eh.xtb!==f.energy_eh) return false
  }
  const by=new Map(r.frames.map(f=>[f.role,f]))
  for(const k of all) {
    const a=r.orders[k]
    if(!list(a,3)||new Set(a).size!==3||!a.every((x,i)=>by.has(x)&&(!i||
       +by.get(a[i-1]).eh[k]<=+by.get(x).eh[k]))) return false
  }
  if(new Set(r.frames.map(f=>f.xyz_sha256)).size!==3) return false
  return pairs.every(([left,right],i)=>{
    const d=r.differences[i]
    return d?.left===left&&d.right===right&&keys(d.values,all)&&keys(d.shifts,reports)&&
      all.every(k=>same(d.values[k],by.get(left).relative[k]-by.get(right).relative[k]))&&
      reports.every(k=>same(d.shifts[k],d.values[k]-d.values.xtb))&&
      (reports.length===2?same(d.g09_minus_pyscf,d.values.g09-d.values.pyscf):d.g09_minus_pyscf===null)
  })&&r.order_changed===r.differences.some(d=>reports.some(k=>Math.sign(d.values[k])!==Math.sign(d.values.xtb)))
}
