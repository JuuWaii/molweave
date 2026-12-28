import { markedSdf, matchingSdfBatch, sdfOrder, sdfPositions } from './sdf-origin.js'
import { btn, esc } from './ui.js'
import { draftXYZ } from './scene.js'
import { digest, sha } from './precision.js'
import { trajectorySystems, parseSelection } from './trajectory.js'
import { checkedSeries } from './geometry-series.js'

const plan='xtb-gfn2'
const run=id=>typeof id==='string'&&/^[0-9a-f]{12}$/.test(id)
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const quantity=max=>max===2?'2':'2–'+max
function artifact(p,id,name,system='s1') {
  const matches=p.files?.filter(f=>f.path===`results/${id}/${name}`)
  const f=matches?.[0]
  if(matches?.length===1&&f.run_id===id&&f.system_id===system&&f.scope==='result'&&sha(f.sha256)&&
     f.id&&f.url===`/api/projects/${p.id}/files/${f.id}`) return f
}

// The local service re-reads the original XYZ. Never use an aligned/representative XYZ or a browser geometry.
export function savedTrajectory(p,r) {
  if(r?.engine!=='trajectory'||r.source!=='trajectory'||r.status!=='success'||!run(r.run_id)||r.comparison||r.association||
     r.plan_id!==p?.selected_plan_id||r.plan_id==='li-pbe0-svp'||!p.results.includes(r)||p.results.filter(x=>x.run_id===r.run_id).length!==1) return
  const st=trajectorySystems(p).find(x=>x.id===r.system_id),n=st?.atoms.length
  if(!st) return
  const raw=artifact(p,r.run_id,'trajectory/trajectory.xyz',r.system_id)
  if(markedSdf(r)&&(!sdfPositions(p,r)||raw?.sha256!==p.sdf_group.xyz_sha256)) return
  if(!Array.isArray(r.values)) return
  const sizes=r.values.filter(v=>v.label==='每帧原子数')
  if(sizes.length!==1||sizes[0].value!==n) return
  const counts=r.values.filter(v=>v.label==='帧数')
  const count=r.frame_count??counts[0]?.value
  if(!raw||raw.kind!=='xyz'||!Number.isInteger(raw.size)||raw.size<1||raw.size>16*1024**2||
     !Number.isInteger(count)||count<2||count>2000||count*n>250000||counts.length!==1||counts[0].value!==count||
     r.trajectory_sha256!==undefined&&r.trajectory_sha256!==raw.sha256||
     r.measurements!==undefined&&(!checkedSeries(p,r)||r.trajectory_sha256!==raw.sha256)) return
  return {raw,count,st}
}

export function trajectorySource(p,r) {
  if(p?.selected_plan_id!==plan||!p.plans?.find(x=>x.id===plan)?.ready||r?.system_id!=='s1'||
     p.systems.length!==1||p.structures.length!==1) return
  const source=savedTrajectory(p,r)
  if(!source) return
  const {st:g,raw,count}=source,n=g.atoms.length,s=p.systems[0]
  if(s.id!==g.id||n>256||!Number.isInteger(s.charge)||s.multiplicity!==1||
    g.charge!==s.charge||g.multiplicity!==1) return
  const stamp=artifact(p,r.run_id,'trajectory/source.json')
  if((r.origin_sha256!==undefined||stamp)&&(!sha(r.origin_sha256)||stamp?.sha256!==r.origin_sha256)) return
  return {raw,count,limit:Math.min(8,count,Math.floor(1024/n))}
}
export function trajectoryBatchEntry(p,r,index) {
  if(r.engine!=='trajectory'||r.status!=='success') return ''
  const source=savedTrajectory(p,r),batch=trajectorySource(p,r)
  const warning=!batch&&p.selected_plan_id===plan&&p.plans.find(x=>x.id===plan)?.ready?
    '<small class="warning">无法关联原始 XYZ 与当前单点方案。请核对来源、体系与电子态后重新导入。</small>':''
  if(!source) return warning||'<small>无法核对原始 XYZ 与当前体系。请核对后重新导入，再按距离统计近邻。</small>'
  const attrs=`data-i="${index}" aria-haspopup="dialog"`
  return `<div class="batch-entry trajectory-launch">
    <div class="row between wrap"><strong>原始轨迹 · ${source.count} 帧</strong>
      <div class="row wrap origin-actions">${btn('frameOpen','选帧另建项目','plus','outline',attrs)}
        ${btn('energyOpen','核对原帧单点能','layers','text',attrs)}
        ${btn('neighborOpen','按距离统计近邻','orbit','outline',attrs)}
        ${batch?btn('trajectoryBatch','选帧比较单点能','layers','outline',attrs):''}</div></div>
    ${sdfOrder(sdfPositions(p,r))}
    <small>${batch?(r.measurements?.length?'也可点开测量项，按顺序勾选原帧。':'')+'GFN2-xTB · 先预览再授权。':'近邻统计在本机完成，无需计算引擎。'}轨迹 ${r.run_id}</small>
    ${warning}
  </div>`
}
export function trajectoryFields(p,r,value) {
  const {count,limit}=trajectorySource(p,r)
  return `<div class="trajectory-origin"><strong>原始 XYZ · ${count} 帧</strong>
      <small>轨迹 ${r.run_id} · 取未对齐的输入坐标，保留原件。</small></div>
    ${sdfOrder(sdfPositions(p,r))}
    <label>按计算顺序填写原帧号${markedSdf(r)?'（请勿填 SDF 条号）':''}
      <input id="batch-value" autocomplete="off" maxlength="80" value="${esc(value)}" aria-describedby="frame-range"
        placeholder="${limit>=3?'例如 3, 1, 2':'例如 2, 1'}"></label>
    <small id="frame-range">编号 1 至 ${count}，用逗号或空格分隔，选 ${quantity(limit)} 个不同原帧。${limit>=3?'例如 3, 1, 2 让批内第 1 帧对应原帧 3。':''}</small>`
}
function validIndices(origin,ids) {
  return Array.isArray(ids)&&ids.length>=2&&ids.length<=origin.limit&&new Set(ids).size===ids.length&&
    ids.every(id=>Number.isInteger(id)&&id>=1&&id<=origin.count)
}
export function trajectoryRequest(p,r,value) {
  const origin=trajectorySource(p,r)
  if(!origin) throw Error('原始轨迹与当前项目或方案不符，请重新打开项目并核对来源。')
  const indices=parseSelection(value)
  if(!validIndices(origin,indices)) throw Error(`请按顺序填写 ${quantity(origin.limit)} 个不同的原帧号，范围 1 至 ${origin.count}。`)
  return {plan_id:plan,source:'trajectory',source_run_id:r.run_id,indices}
}
export function linkedSelection(p,r,v) {
  const origin=trajectorySource(p,r),ms=r?.measurements||[],selected=v?.selected_measurements
  return origin&&matchingSdfBatch(p,r,v)&&v.system_id==='s1'&&v.plan_id===plan&&v.method==='GFN2-xTB'&&v.source_run_id===r.run_id&&
    v.atom_count===p.structures[0].atoms.length&&v.charge===p.systems[0].charge&&v.multiplicity===1&&
    v.source_sha256===origin.raw.sha256&&v.available_count===origin.count&&validIndices(origin,v.indices)&&
    v.indices.length===v.frame_count&&Array.isArray(selected)&&selected.length===ms.length&&ms.every((m,i)=>{
      const item=selected[i]
      return item&&['kind','label','unit','atoms','elements'].every(k=>same(item[k],m[k]))&&
        same(item.series,v.indices.map(id=>m.series[id-1]))
    })
}
export async function checkTrajectoryFrames(p,r,body,v) {
  const invalid='选帧预览与轨迹原件、坐标或读数不符，请检查本机项目。'
  if(v?.source!=='trajectory'||!linkedSelection(p,r,v)||body.source_run_id!==r.run_id||!same(body.indices,v.indices)||
     !Array.isArray(v.preview_frames)||v.preview_frames.length!==v.frame_count||
     !v.preview_frames.every(x=>typeof x==='string'&&x.length<100000&&x.endsWith('\n'))||
     v.sha256!==await digest(v.preview_frames.join(''))) throw Error(invalid)
  const atoms=p.structures[0].atoms
  const header=`${atoms.length}\nMolWeave GFN2-xTB Angstrom charge=${v.charge} multiplicity=1\n`
  return v.preview_frames.map((xyz,i)=>{
    if(!xyz.startsWith(header)) throw Error(invalid)
    const frame=draftXYZ(xyz)
    if(!frame||frame.atoms.length!==atoms.length||frame.atoms.some((a,j)=>
      a.element!==atoms[j].element||Math.max(Math.abs(a.x),Math.abs(a.y),Math.abs(a.z))>=100000)) throw Error(invalid)
    return {...frame,source_index:v.indices[i],...(markedSdf(v)?{sdf_position:v.sdf_positions[i]}:{})}
  })
}
export function linkedBatch(p,r) {
  if(r.batch_source!=='trajectory') return r.selected_measurements===undefined&&!markedSdf(r)
  const source=p?.results?.find(x=>x.run_id===r.source_run_id)
  return Boolean(r.engine==='xtb-batch'&&r.source===r.engine&&r.calculation_plan_id===plan&&
    run(r.run_id)&&p?.results.includes(r)&&p.results.filter(x=>x.run_id===r.run_id).length===1&&
    linkedSelection(p,source,r)&&sha(r.input_sha256)&&artifact(p,r.run_id,'xtb-batch/input/frames.xyz')?.sha256===r.input_sha256&&
    Array.isArray(r.frames)&&r.frames.length===r.frame_count&&r.frames.every((f,i)=>
      f?.frame_index===i+1&&f.source_index===r.indices[i]&&sha(f.frame_sha256)))
}

export function readingTable(v,format,ranked=false) {
  if(!v.selected_measurements.length) return ''
  const cols=v.selected_measurements
  const label=v.sdf_positions?'批内 / 原帧 / SDF 条':'批内 / 原帧'
  return `<div class="comparison-table trajectory-readings">
    <div class="table-scroll" tabindex="0" role="region" aria-label="按批内顺序对照原帧测量">
    <table><thead><tr><th>${label}</th>${ranked?'<th>ΔE<br>kJ/mol</th>':''}
      ${cols.map(m=>`<th>${esc(m.label)}<br>${esc(m.unit)}</th>`).join('')}</tr></thead>
      <tbody>${v.indices.map((id,i)=>`<tr class="${ranked&&v.lowest_frame===i+1?'minimum':''}">
        <th scope="row" data-label="${label}">${i+1} / ${id}${v.sdf_positions?' / '+esc(v.sdf_positions[i]):''}</th>
        ${ranked?`<td data-label="ΔE kJ/mol" title="${v.frames[i].relative_kj_mol}">${format(v.frames[i].relative_kj_mol)}</td>`:''}
        ${cols.map(m=>`<td data-label="${esc(m.label)} ${m.unit}" ${m.series[i]===null?'class="missing">未定义':
          `title="${m.series[i]} ${m.unit}">${format(m.series[i])}`}</td>`).join('')}</tr>`).join('')}</tbody></table>
    </div></div>`
}
export function trajectoryComparison(p,r,download) {
  const file=artifact(p,r.run_id,'xtb-batch/records/trajectory-comparison.csv')
  return `<small>原始轨迹 ${esc(r.source_run_id)} · 共 ${r.available_count} 帧。图中 T 表示原帧号，批内顺序不代表时间。</small>
    <div class="row wrap">${file?download(file,'原帧对照 CSV','text'):''}${btn('trajectoryPackage','报告与 ZIP','archive','text')}</div>`
}
