// The position of an original SDF record is never a trajectory frame number.
// Files uploaded independently do not inherit a project group's identity.
import { btn, esc } from './ui.js'
import { sha } from './precision.js'
import { supportedFrom } from './releases.js'

const versions=supportedFrom('0.43.0')
const integer=(v,min,max)=>Number.isSafeInteger(v)&&v>=min&&v<=max
const note=s=>typeof s==='string'&&s.trim()&&s.length<=1024&&!/[\p{Cc}\p{Cf}<>]/u.test(s)
const text=s=>typeof s==='string'&&/^[\w.+-]{1,64}$/.test(s)
const sameOrder=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
export const markedSdf=r=>r?.sdf_group_sha256!=null||r?.sdf_positions!=null

export function sdfReceipt(g) {
  return Boolean(g&&g.kind==='sdf'&&g.method==='molweave-sdf-group-v1'&&g.units==='angstrom'&&
    g.software==='MolWeave'&&versions.includes(g.version)&&g.source==='https://github.com/JuuWaii/molweave'&&
    text(g.rdkit_version)&&sha(g.file_sha256)&&sha(g.graph_sha256)&&sha(g.xyz_sha256)&&
    integer(g.file_bytes,1,4194304)&&integer(g.record_count,2,100)&&integer(g.frame_count,2,g.record_count)&&
    integer(g.atom_count,2,512)&&integer(g.fragment_count,1,g.atom_count)&&
    integer(g.bond_count,g.atom_count-g.fragment_count,Math.min(1024,g.atom_count*(g.atom_count-1)/2))&&
    typeof g.formula==='string'&&g.formula.length<=1024&&/^(?:[A-Z][a-z]?[0-9]*)+$/.test(g.formula)&&
    integer(g.formal_charge,-15*g.atom_count,15*g.atom_count)&&
    Array.isArray(g.warnings)&&g.warnings.length<=100&&g.warnings.every(note)&&
    Array.isArray(g.frames)&&g.frames.length===g.frame_count&&g.frames.every((f,i)=>
      f?.frame===i+1&&integer(f.position,1,g.record_count)&&['V2000','V3000'].includes(f.version)&&
      sha(f.record_sha256)&&sha(f.xyz_sha256))&&new Set(g.frames.map(f=>f.position)).size===g.frame_count)
}

export function projectSdf(p) {
  const g=p?.sdf_group,s=p?.systems?.[0]
  if(!sdfReceipt(g)||!sha(g.group_sha256)||p.systems?.length!==1||s?.format!=='xyz'||s.id!=='s1'||
     s.role!=='primary'||!integer(s.charge,-999,999)||!integer(s.multiplicity,1,999)) return
  return g
}
export function sdfPositions(p,r) {
  const g=projectSdf(p)
  if(!g||!markedSdf(r)||r.sdf_group_sha256!==g.group_sha256||
    (r.frame_count??r.values?.find(v=>v.label==='帧数')?.value)!==g.frame_count||
    r.trajectory_sha256!==undefined&&r.trajectory_sha256!==g.xyz_sha256||
    r.system_id!=='s1'||r.engine!=='trajectory'||r.source!=='trajectory'||r.status!=='success'||
    r.plan_id!==p.selected_plan_id||!sameOrder(r.sdf_positions,g.frames.map(f=>f.position))) return
  return r.sdf_positions
}
export function matchingSdfBatch(p,source,batch) {
  if(!markedSdf(source)) return !markedSdf(batch)
  const ids=sdfPositions(p,source)
  return Boolean(ids&&batch?.sdf_group_sha256===source.sdf_group_sha256&&
    Array.isArray(batch.indices)&&integer(batch.indices.length,2,8)&&
    new Set(batch.indices).size===batch.indices.length&&batch.indices.every(n=>integer(n,1,ids.length))&&
    sameOrder(batch.sdf_positions,batch.indices.map(n=>ids[n-1])))
}
export function sdfOrder(ids) {
  if(!ids) return ''
  const label='帧 1–'+ids.length+' 对应 SDF 原条号'
  if(ids.length<=8) return `<small class="sdf-map">${label}　${ids.join(' → ')}</small>`
  return `<details class="sdf-map"><summary>${label}</summary>
    <ol>${ids.map((id,i)=>`<li>帧 ${i+1} · 原条 ${id}</li>`).join('')}</ol></details>`
}

export function sdfBanner(p,step,canMeasure,download) {
  if(!p.sdf_group) return ''
  const g=projectSdf(p)
  if(!g) return '<p class="warning">无法确认 SDF 构型组与当前项目的对应关系。请重新打开项目并检查来源。</p>'
  const files=[['frames.xyz','多帧 XYZ'],['mapping.json','核对单 JSON'],['frames.csv','条号 CSV']]
  const links=files.map(([file,label])=>{
    const item=p.files?.find(f=>f.scope==='structure'&&f.path==='structures/sdf/'+file&&
      f.url==='/api/projects/'+p.id+'/files/'+f.id&&sha(f.sha256))
    return item?download(item,label,'text'):''
  }).join('')
  const hint=step===1?'单点等常规任务只使用首帧。选择方案后可单独导入构型组。':
    step===2&&!canMeasure?'此方案下无法导入这组构型，仍可下载核对。':'帧序按选择排列，不表示时间或平衡布居。'
  return `<div class="sdf-origin row between wrap">
    <div><strong>SDF 构型组 · ${g.frame_count} 帧</strong>　参考结构取原第 ${g.frames[0].position} 条
      <small>${hint}</small>
      <details><summary>对应关系与文件</summary>
        ${sdfOrder(g.frames.map(f=>f.position))}
        <div class="row wrap">${links}</div>
        <small>原文件 SHA-256　${esc(g.file_sha256)}</small>
      </details>
    </div>
    <div class="row wrap origin-actions">
      ${step===2&&canMeasure?btn('sdfTrajectory','用构型组统计与测量','ruler','outline','aria-haspopup="dialog"'):''}
      ${btn('frameOpen','选帧另建项目','plus','outline','data-source="sdf" aria-haspopup="dialog"')}
      ${btn('energyOpen','核对原帧单点能','layers','text','data-source="sdf" aria-haspopup="dialog"')}
    </div>
  </div>`
}
