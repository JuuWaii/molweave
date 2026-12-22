import { $, btn, esc, option } from './ui.js'
import { draftXYZ } from './scene.js'

const integer=Number.isInteger
const finite=Number.isFinite
const ids=['anchor_a','anchor_b','start_angstrom','stop_angstrom','count']
const axis=['x','y','z']
const near=(a,b)=>finite(a)&&finite(b)&&Math.abs(a-b)<1e-6
const length=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y,a.z-b.z)
const spacing=s=>(s.stop_angstrom-s.start_angstrom)/(s.count-1)
const measured=(atoms,s)=>length(atoms[s.anchor_a-1],atoms[s.anchor_b-1])
export const angstrom=v=>finite(v)?v.toFixed(4)+' Å':'—'

export function distanceModel(p) {
  const s=p.systems?.[0],g=p.structures?.[0],n=g?.atoms?.length
  if(p.selected_plan_id!=='xtb-gfn2'||p.systems.length!==1||s.format!=='xyz'||s.multiplicity!==1||!integer(s.charge)||
    p.structures?.length!==1||!n||n<2||n>256||g.periodic||g.cell?.length||
    !Array.isArray(s.fragments)||s.fragments.length!==2||s.fragments.some(group=>!Array.isArray(group)||!group.length)) return null
  const all=s.fragments.flat()
  if(all.length!==n||new Set(all).size!==n||!all.every(i=>integer(i)&&i>=1&&i<=n)) return null
  return {groups:s.fragments,atoms:g.atoms,max:Math.min(8,Math.floor(1024/n))}
}
export function distanceEntry(p) {
  if(distanceModel(p)) return btn('distanceOpen','片段距离序列','ruler','outline')
  if(p.systems[0].format!=='xyz'||p.systems[0].multiplicity!==1) return ''
  return btn('distanceGroups','设置两个片段','ruler','text')
}
function validScan(s,n) {
  return s&&Object.keys(s).length===ids.length&&integer(s.count)&&s.count>=3&&s.count<=8&&
    integer(n)&&n>=2&&n<=256&&s.count*n<=1024&&integer(s.anchor_a)&&integer(s.anchor_b)&&s.anchor_a!==s.anchor_b&&
    s.anchor_a>=1&&s.anchor_a<=n&&s.anchor_b>=1&&s.anchor_b<=n&&
    finite(s.start_angstrom)&&finite(s.stop_angstrom)&&s.start_angstrom>=1&&s.stop_angstrom<=20&&spacing(s)>=.01-1e-12
}
export function scanRequest(p,scan) {
  const model=distanceModel(p)
  if(!model||!model.groups[0].includes(scan?.anchor_a)||!model.groups[1].includes(scan?.anchor_b))
    throw Error('请为片段 1 和片段 2 各选一个锚原子，原子从 1 编号。')
  if(!validScan(scan,model.atoms.length))
    throw Error(`请在 1–20 Å 内递增取 3–${model.max} 帧，间隔至少 0.01 Å。`)
  return {plan_id:p.selected_plan_id,source:'distance',scan}
}
export function readScan() {
  return {anchor_a:Number($('#scan-a').value),anchor_b:Number($('#scan-b').value),
    start_angstrom:$('#scan-start').valueAsNumber,stop_angstrom:$('#scan-stop').valueAsNumber,count:Number($('#scan-count').value)}
}
export const anchorPair=s=>[s.anchor_a-1,s.anchor_b-1]
function atomName(atoms,i) {return atoms[i-1].element+i}
export function scanForm(p,boot,previous) {
  const {groups,atoms,max}=distanceModel(p)
  const example=boot.examples.find(x=>x.name==='水二聚体距离序列')?.systems[0]
  const water=example&&example.text.trim()===p.systems[0].text.trim()&&JSON.stringify(groups)===JSON.stringify(example.fragments)
  const a=groups[0][0],b=groups[1][0]
  const start=Math.min(19,Math.max(1,Number(length(atoms[a-1],atoms[b-1]).toFixed(4))))
  const v=previous||{anchor_a:a,anchor_b:b,start_angstrom:water?2.6:start,stop_angstrom:water?3.8:Number((start+1).toFixed(4)),count:Math.min(7,max)}
  return `<div class="stack scan-form">
    <div><h3>${esc(p.systems[0].name)}</h3>
      <small>片段 1 固定，片段 2 沿初始 A → B 方向整体平移。朝向和片段内部几何不变。</small>
    </div>
    <div class="scan-groups">${groups.map((group,i)=>{
      const id=i?'b':'a',label=i?'B':'A',current=i?v.anchor_b:v.anchor_a
      const names=group.map(n=>atomName(atoms,n))
      return `<div>
        <strong>片段 ${i+1} · ${i?'平移':'固定'}</strong>
        ${group.length>9?`<details><summary>${group.length} 个原子</summary><small>${esc(names.join('、'))}</small></details>`:`<small>${esc(names.join('、'))}</small>`}
        <label>锚点 ${label}<select id="scan-${id}">${group.map(n=>option(n,atomName(atoms,n),current)).join('')}</select></label>
      </div>`
    }).join('')}</div>
    <div class="scan-params">
      <label>起点 Å<input id="scan-start" type="number" min="1" max="20" step="any" required value="${esc(v.start_angstrom)}"></label>
      <label>终点 Å<input id="scan-stop" type="number" min="1" max="20" step="any" required value="${esc(v.stop_angstrom)}"></label>
      <label>帧数<select id="scan-count">${Array.from({length:max-2},(_,i)=>option(i+3,i+3,v.count)).join('')}</select></label>
    </div>
    <small>含两端，1–20 Å 内等距递增，间隔至少 0.01 Å。${max<8?'受总原子数限制，最多 '+max+' 帧。':''}</small>
    <div class="scan-budget" role="status" id="scan-budget"></div>
    <small>仅限气相非共价复合物。逐帧计算固定几何总能与力，不能直接得到结合能、平衡距离或反应路径。</small>
  </div>`
}
export function scanBudget(p,s) {
  const model=distanceModel(p),n=model.atoms.length
  $('#scan-budget').textContent='原始锚间距 '+angstrom(measured(model.atoms,s))+' · '+
    (validScan(s,n)?`间隔 ${angstrom(spacing(s))} · ${s.count} 次单点，共 ${n*s.count} 个原子，限时 600 秒`:'请检查距离与帧数')
}
function series(r) {
  const {scan:s,distances_angstrom:d}=r
  return validScan(s,r.atom_count)&&s.count===r.frame_count&&finite(r.initial_distance_angstrom)&&r.initial_distance_angstrom>0&&
    Array.isArray(d)&&d.length===s.count&&d.every((v,i)=>near(v,s.start_angstrom+i*spacing(s)))
}
export function checkDistanceFrames(p,body,v) {
  const model=distanceModel(p),s=body.scan
  if(!model||v.source!=='distance'||v.plan_id!==p.selected_plan_id||v.source_run_id!=null||
    v.timeout!==600||v.available_count!==s.count||v.atom_count!==model.atoms.length||!series(v)||
    ids.some(k=>s[k]!==v.scan[k])||JSON.stringify(v.fragments)!==JSON.stringify(model.groups)||
    !/^[0-9a-f]{64}$/.test(v.source_sha256)||!Array.isArray(v.preview_frames)||v.preview_frames.length!==s.count)
    throw Error('本机返回的分片、锚点、间距或预算与所选条件不一致。')
  scanRequest(p,s)
  const {atoms,groups}=model,d=measured(atoms,s),[a,b]=anchorPair(s)
  if(!near(d,v.initial_distance_angstrom)||!d) throw Error('原始锚点距离不符，请检查输入结构。')
  const moving=new Set(groups[1])
  const frames=v.preview_frames.map((xyz,i)=>{
    const f=typeof xyz==='string'&&draftXYZ(xyz)
    const distance=v.distances_angstrom[i]
    if(!f||f.atoms.length!==atoms.length||!near(measured(f.atoms,s),distance)||f.atoms.some((atom,j)=>
      atom.element!==atoms[j].element||axis.some(k=>!near(atom[k],atoms[j][k]+
        (moving.has(j+1)?(distance-d)*(atoms[b][k]-atoms[a][k])/d:0)))))
      throw Error(`第 ${i+1} 帧的原子顺序、刚性平移或锚点距离不符，请重新预览。`)
    return f
  })
  // Keep camera, scale and intrafragment bonds fixed across all poses.
  const bounds=frames.flatMap(f=>f.atoms)
  const bonds=(p.structures[0].bonds||[]).filter(([i,j])=>moving.has(i)===moving.has(j))
  return frames.map((f,i)=>({...f,bonds,frameBounds:bounds,distance_angstrom:v.distances_angstrom[i],anchors:anchorPair(s)}))
}
export function validDistanceResult(r) {
  if(!Array.isArray(r.frames)||r.frames.length!==r.frame_count) return false
  if(r.batch_source!=='distance') return r.scan==null&&r.distances_angstrom==null&&r.frames.every(f=>f.distance_angstrom==null)
  return Boolean(series(r)&&/^[a-f0-9]{64}$/.test(r.source_sha256)&&r.frames.every((f,i)=>
    f.source_index===i+1&&near(f.distance_angstrom,r.distances_angstrom[i])))
}
