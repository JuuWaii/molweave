import { currentRelease } from './releases.js'
import { validNebRecord } from './path-neb.js'
import { validPeakRecord } from './path-curvature.js'
import { validLandingRecord } from './path-descent.js'
import { validMinimaRecord } from './path-minima.js'
import { sha } from './precision.js'

export const plain=x=>typeof x==='string'&&x.length<=1024&&!/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(x)
const list=(a,n,f)=>Array.isArray(a)&&a.length===n&&a.every(f)

export function replayFileError(files,minima=false) {
  const f=files?.[0]
  if(files?.length!==1||!Number.isSafeInteger(f?.size)||f.size<=0||!plain(f.name)||!f.name||/[\\/]/.test(f.name))
    return '请只选择一份非空的机理谱原始 ZIP。'
  const max=minima?48:32
  return f.size>max*1024**2?'单份 ZIP 不能超过 '+max+' MiB，请核对文件类型。':''
}

function geometry(s) {
  const n=s?.atoms_count
  const atom=i=>Number.isInteger(i)&&i>0&&i<=n
  const group=(a,size)=>list(a,size,atom)&&new Set(a).size===size
  return Number.isInteger(n)&&n>=4&&n<=32&&[5,7,9].includes(s.images)&&
    ['example','butane','xyz','xtb'].includes(s.kind)&&['linear','arc'].includes(s.method)&&
    (s.method==='linear'||['positive','negative'].includes(s.direction))&&plain(s.formula)&&sha(s.source_digest)&&
    (group(s.atoms,4)||s.method==='linear'&&list(s.atoms,0,atom))&&
    Array.isArray(s.bonds)&&s.bonds.length<=n*(n-1)/2&&s.bonds.every(b=>group(b,2))&&
    list(s.frames,s.images,(f,i,frames)=>list(f?.atoms,n,(a,j)=>a?.index===j+1&&
      ['H','C','N','O','F'].includes(a.element)&&a.element===frames[0].atoms[j].element&&
      [a.x,a.y,a.z].every(Number.isFinite)))
}

// The only downloadable image comes from the local renderer. Never insert
// this text into the page or accept any active/linked content.
export function staticFigure(svg) {
  if(typeof svg!=='string'||svg.length>1024*1024) return false
  const body=svg.trim()
  return /^<svg\b/.test(body)&&body.endsWith('</svg>')&&body.includes('xmlns="http://www.w3.org/2000/svg"')&&
    !/<(?!\/?(?:svg|g|text|title|desc|circle|rect|line|polyline)(?:\s|\/?>))|\bon[\w:-]*\s*=|(?:href|style|xml:base)\s*=|url\s*\(|@import|javascript:|data:|\\|&#/i.test(body)
}

const unprivileged=v=>!!v&&!['preview_id','expires_in','task_id','confirmed'].some(k=>Object.hasOwn(v,k))
const fits=(bytes,max)=>Number.isSafeInteger(bytes)&&bytes>0&&bytes<=max*1024**2

// Reuse the three live data checks without issuing or faking a live grant.
export function validReplay(v,{hash,bytes,expected,version}) {
  try {
    const {seed:s,neb:n,peak:p,result:r}=v,c=n.config
    return version===currentRelease&&v.version===version&&['0.122.0','0.123.0','0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0','0.130.0'].includes(v.package_version)&&
      unprivileged(v)&&unprivileged(r)&&fits(bytes,32)&&v.kind==='path-descent'&&v.file_count===25&&v.bytes===bytes&&sha(hash)&&v.sha256===hash&&
      v.compared===!!expected&&(!expected||hash===expected)&&Array.isArray(v.limits)&&v.limits.every(plain)&&
      geometry(s)&&c.atoms_count===s.atoms_count&&c.images===s.images&&c.method==='GFN2-xTB'&&
      c.threads===1&&c.fixed_endpoints===true&&c.optimizer==='FIRE'&&c.tangent==='improved'&&
      c.engine===p.config.engine&&plain(c.engine)&&c.medium==='gas'&&c.charge===0&&c.multiplicity===1&&
      ['spring_ev_angstrom2','endpoint_ev_angstrom','neb_ev_angstrom','ci_ev_angstrom','max_step_angstrom',
        'electronic_temperature_k'].every(k=>Number.isFinite(c[k])&&c[k]>0)&&
      validNebRecord(n,s,c)&&validPeakRecord(p,n,p.config)&&validLandingRecord(r,n,p,r.config)&&
      list(r.config.dihedral_atoms,s.atoms.length,(a,i)=>a===s.atoms[i])&&
      staticFigure(v.figure_svg)&&v.figure_svg.includes(hash)
  } catch { return false }
}

// The nested digest belongs to the reconstructed parent, never to the
// selected outer file. Only the latter may match a user-supplied digest.
export function validEndReplay(v,{hash,bytes,expected,version}) {
  try {
    const {descent:d,result:r}=v
    return version===currentRelease&&v.version===version&&['0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0','0.130.0'].includes(v.package_version)&&
      unprivileged(v)&&unprivileged(r)&&v.kind==='path-minima'&&v.file_count===22&&
      fits(bytes,48)&&v.bytes===bytes&&sha(hash)&&v.sha256===hash&&v.compared===!!expected&&(!expected||expected===hash)&&
      Array.isArray(v.limits)&&v.limits.every(plain)&&d.package_version===v.package_version&&d.sha256!==hash&&
      validReplay(d,{hash:d.sha256,bytes:d.bytes,expected:null,version})&&
      validMinimaRecord(r,d.result,r.config)&&staticFigure(v.figure_svg)&&v.figure_svg.includes(hash)
  } catch { return false }
}
