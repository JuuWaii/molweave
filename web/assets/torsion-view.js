// Display only archived representative coordinates or the verified 12-point series.
// Do not use the SMILES preview geometry or infer the bond graph from close contacts.
import { btn, esc, option } from './ui.js'
import { plan, count, ordered, token, batchId, positive, finite, text, date, time, one, limits, eligible, caveats } from './conformer-source.js'
import { digest } from './precision.js'
import { draftXYZ, sceneHTML } from './scene.js'

const status={success:'成功',failed:'失败',cancelled:'已取消',skipped:'未计算'}
export const history=p=>Array.isArray(p.torsion_batches)?p.torsion_batches:[]
const validRank=(r,n)=>positive(n)&&n<=count(r)
const id=n=>Number.isInteger(n)&&n>=0
const quartet=a=>Array.isArray(a)&&a.length===4&&a.every(positive)&&new Set(a).size===4&&a[1]<a[2]
const matches=(q,v)=>v?.plan_id===plan&&q.plan_id===plan&&q.source_run_id===v.source_run_id&&v.rank===q.rank
export const same=(q,v)=>matches(q,v)&&ordered(v.atoms,q.atoms)
const sameAxis=(a,b)=>a.initial_deg===b.initial_deg&&['atoms','fixed_atoms','rotating_atoms'].every(k=>ordered(a[k],b[k]))
const strings=a=>Array.isArray(a)&&a.every(text)
const connectivity=bonds=>bonds.map(([a,b])=>[Math.min(a,b),Math.max(a,b)].join('-')).sort()
const invalid='扭转角、坐标、来源或逐点记录不符。请重新核对所选代表和本机原件。'
function check(ok) {if(!ok) throw Error(invalid)}
export function recordSource(p,h) {
  if(!h||!batchId(h.run_id)||!one(history(p),x=>x?.run_id===h.run_id)||!history(p).includes(h)||
    !date(h.recorded_at)||!['success','failed','cancelled'].includes(h.status)||h.plan_id!==plan||
    !quartet(h.atoms)||!id(h.rdkit_id)||!text(h.summary)||p.results.some(r=>r.run_id===h.run_id)) return
  const r=p.results.find(x=>x.run_id===h.source_run_id)
  if(eligible(p,r)&&validRank(r,h.rank)&&h.atoms.every(i=>p.structures[0].atoms[i-1]?.element?.match(/^[CNOF]$/))) return r
}
export function torsionEntry(p,r,i) {
  return eligible(p,r)?btn('torsionOpen','扭转扫描','orbit','outline',`data-i="${i}" aria-label="扭转扫描 · 运行 ${r.run_id}" aria-haspopup="dialog"`):''
}
export function torsionHistory(p) {
  const list=history(p)
  if(!list.length||p.selected_plan_id!==plan) return ''
  return `<details id="torsion-log" class="cf-log" ${list.length<=2?'open':''}>
    <summary>扭转扫描 · GFN2-xTB　${list.length} 批</summary>
    ${[...list].reverse().map(h=>recordSource(p,h)?`<div class="row between wrap">
      <div><strong>代表 ${h.rank} · ${h.atoms.join('–')} · ${h.status==='success'?'待复核':status[h.status]}</strong>
      <small>${time(h.recorded_at)} · 批次 ${h.run_id}<br>RDKit 来源 ${h.source_run_id} · ID ${h.rdkit_id}</small></div>
      ${btn('torsionResult',h.status==='success'?'核对结果':'查看诊断','layers','outline',`data-run-id="${h.run_id}" aria-label="${h.status==='success'?'核对结果':'查看诊断'} · 扭转扫描批次 ${h.run_id}" aria-haspopup="dialog"`)}
    </div>`:'<div>批次来源不完整，无法核对。请检查项目原件。</div>').join('')}
  </details>`
}

// Match the signed orientation around B → C. ±180° describe the same direction.
const vector=(a,b)=>[a.x-b.x,a.y-b.y,a.z-b.z]
const dot=(a,b)=>a.reduce((n,v,i)=>n+v*b[i],0)
const cross=([x,y,z],[u,v,w])=>[y*w-z*v,z*u-x*w,x*v-y*u]
const angleEq=(a,b)=>finite(a)&&finite(b)&&Math.abs(a)<=180&&Math.abs(b)<=180&&
  Math.abs((a-b+540)%360-180)<1e-5
function angle(points,indices) {
  const [a,b,c,d]=indices.map(i=>points[i-1]),axis=vector(c,b)
  const unit=axis.map(v=>v/Math.hypot(...axis))
  const left=cross(unit,vector(a,b)),right=cross(unit,vector(d,c))
  check(Math.hypot(...left)>1e-6&&Math.hypot(...right)>1e-6)
  return Math.atan2(dot(unit,cross(left,right)),dot(left,right))*180/Math.PI
}
function validateAxis({atoms,bonds},axis) {
  check(quartet(axis?.atoms)&&axis.atoms.every(i=>atoms[i-1]&&atoms[i-1].element!=='H'))
  const [a,b,c,d]=axis.atoms
  const bond=(i,j)=>bonds.find(([m,n])=>m===i&&n===j||m===j&&n===i)
  check(bond(a,b)&&bond(b,c)?.[2]===1&&bond(c,d)&&angleEq(axis.initial_deg,angle(atoms,axis.atoms)))
  const side=start=>{
    const ids=new Set([start])
    for(const x of ids) for(const [m,n] of bonds) {
      if(m===b&&n===c||n===b&&m===c) continue
      if(x===m) ids.add(n)
      if(x===n) ids.add(m)
    }
    return [...ids].sort((i,j)=>i-j)
  }
  check(ordered(side(b),axis.fixed_atoms)&&ordered(side(c),axis.rotating_atoms)&&
    ordered([...axis.fixed_atoms,...axis.rotating_atoms].sort((i,j)=>i-j),atoms.map((_,i)=>i+1)))
}
async function geometry(p,xyz,hash) {
  check(text(xyz)&&xyz.length<=8192&&await digest(xyz)===hash)
  const view=draftXYZ(xyz),{atoms,bonds}=p.structures[0]
  check(view&&ordered(view.atoms.map(a=>a.element),atoms.map(a=>a.element))&&Array.isArray(bonds))
  return {...view,bonds}
}
async function source(p,r,q,v,stamp) {
  check(eligible(p,r)&&matches(q,v)&&q.source_run_id===r.run_id&&validRank(r,q.rank)&&
    stamp===r.recorded_at&&v.rdkit_version===r.parameters.rdkit_version&&id(v.rdkit_id)&&
    v.partial===(r.status==='partial')&&v.representative_count===count(r)&&strings(v.warnings))
  const atoms=p.structures[0].atoms,charges={H:1,C:6,N:7,O:8,F:9}
  const heavy=atoms.filter(a=>a.element!=='H').length,electrons=atoms.reduce((n,a)=>n+(charges[a.element]??NaN),0)
  check(v.atom_count===atoms.length&&atoms.length<=24&&heavy<atoms.length&&heavy<=12&&v.heavy_atom_count===heavy&&
    atoms.some(a=>a.element==='C')&&electrons<=80&&electrons%2===0&&electrons===v.electrons&&
    text(v.source_xyz)&&v.source_xyz.split('\n')[1]?.startsWith(`Representative ${q.rank} MMFF94s relative `))
  return geometry(p,v.source_xyz,v.source_xyz_sha256)
}
export async function checkOptions(p,r,q,v) {
  const model=await source(p,r,q,v,v?.recorded_at)
  check(Array.isArray(v.axes))
  for(const axis of v.axes) validateAxis(model,axis)
  check(new Set(v.axes.map(a=>a.atoms.join('-'))).size===v.axes.length)
  return model
}

function checkPoint(v,f,i,model,frame,sourceDigest) {
  check(f.position===i+1&&f.target_deg===i*30-180&&angleEq(f.actual_deg,f.target_deg)&&
    angleEq(f.actual_deg,angle(frame.atoms,v.atoms))&&text(f.input_json)&&f.input_json.length<=128000)
  const input=JSON.parse(f.input_json)
  const fixed={schema:'molweave.xtb-torsion.v1',method:'GFN2-xTB',task:'singlepoint',medium:'gas',tblite:'0.8.0',
    plan_id:plan,system_id:'s1',charge:0,multiplicity:1,uhf:0,threads:1,max_seconds:60,batch_max_seconds:300,
    accuracy:.1,max_iter:250,electronic_temperature_k:300,angle_unit:'degree',batch_source:'torsion',source_digest:sourceDigest,
    source_status:v.partial?'partial':'success',torsion_position:f.position}
  check(input&&Object.entries(fixed).every(([k,x])=>input[k]===x)&&sameAxis(input,v)&&
    ['rank','rdkit_id','rdkit_version','source_run_id','source_xyz_sha256'].every(k=>input[k]===v[k])&&
    ['target_deg','actual_deg','xyz_sha256'].every(k=>input[k]===f[k])&&
    ordered(input.fragments,[])&&Array.isArray(input.bonds)&&ordered(connectivity(input.bonds),connectivity(model.bonds))&&
    ordered(input.elements,frame.atoms.map(a=>a.element))&&input.positions_angstrom?.length===frame.atoms.length)
  const distance=(a,b)=>Math.hypot(...vector(a,b))
  frame.atoms.forEach((a,j)=>{
    check(ordered(input.positions_angstrom[j],[a.x,a.y,a.z]))
    if(v.fixed_atoms.includes(j+1)||v.atoms[2]===j+1) check(distance(a,model.atoms[j])<1e-7)
    else for(const k of [...v.rotating_atoms,v.atoms[1]]) {
      check(Math.abs(distance(a,frame.atoms[k-1])-distance(model.atoms[j],model.atoms[k-1]))<1e-7)
    }
  })
}
function checkEnergies(h,v) {
  check(['run_id','rdkit_id','recorded_at','status','summary'].every(k=>v[k]===h[k])&&v.kj_mol_per_eh===2625.49964)
  const stop=v.frames.findIndex(f=>f.status!=='success'),ok=h.status==='success'
  check(ok?stop===-1:stop>=0&&v.frames[stop].status===h.status&&v.frames.slice(stop+1).every(f=>f.status==='skipped'))
  const min=ok?Math.min(...v.frames.map(f=>f.energy_eh)):null
  for(const f of v.frames) {
    check(text(f.message)&&(f.status==='success'?finite(f.energy_eh)&&f.xtb_version==='0.8.0':f.energy_eh===null))
    check(ok?finite(f.relative_kj_mol)&&f.relative_kj_mol===(f.energy_eh-min)*v.kj_mol_per_eh:f.relative_kj_mol===null)
  }
  check(ordered(v.minimum_positions,ok?v.frames.filter(f=>f.energy_eh===min).map(f=>f.position):[]))
}
export async function checkScan(p,r,q,v,{options,h}={}) {
  const model=await source(p,r,q,v,h?v.source_recorded_at:v.recorded_at)
  check(token(v.preview_id)&&same(q,v)&&v.method==='GFN2-xTB'&&v.charge===0&&v.multiplicity===1&&
    v.seconds_per_frame===60&&v.timeout_seconds===300&&text(v.rationale)&&strings(v.references)&&
    Array.isArray(v.frames)&&v.frames.length===12)
  validateAxis(model,v)
  const hash=p.events.find(e=>e.run_id===r.run_id&&e.action==='rdkit').source_digest
  if(h) {
    check(recordSource(p,h)===r&&same(h,v)&&v.source_digest===hash)
    checkEnergies(h,v)
  } else {
    check(options&&matches(q,options)&&options.source_xyz_sha256===v.source_xyz_sha256&&options.rdkit_id===v.rdkit_id&&
      options.axes.some(a=>sameAxis(a,v))&&typeof v.available==='boolean'&&text(v.detail)&&
      v.status===undefined&&v.frames.every(f=>f.status===undefined&&f.energy_eh===undefined&&f.relative_kj_mol===undefined))
  }
  const frames=await Promise.all(v.frames.map(async(f,i)=>{
    const frame=await geometry(p,f.xyz,f.xyz_sha256)
    checkPoint(v,f,i,model,frame,hash)
    return frame
  }))
  return {model,frames}
}

const unit='kJ/mol'
const degrees=n=>(n>0?'+':'')+Number(n.toFixed(5))+'°'
const label=(model,n)=>model.atoms[n-1].element+n
const quartetLabel=(model,axis)=>axis.atoms.map(i=>label(model,i)).join('–')
const budget='串行 12 点 · 每点至多 60 秒 · 整批至多 5 分钟'
const limitsNote='刚性单点保留片内几何，近接触可能抬高能量。未做约束松弛，不用于判定势垒、过渡态、平衡构象、自由能或机理。'
export function picker(r) {
  return `<div class="stack">
    <div><strong id="torsion-pick">选一个代表构象</strong>
      <small>RDKit ${esc(r.parameters.rdkit_version)} · ${time(r.recorded_at)} · ${r.run_id}</small>
      <div class="cf-ranks" role="group" aria-labelledby="torsion-pick">${Array.from({length:count(r)},(_,i)=>
        btn('torsionPick',i+1,'','',`data-rank="${i+1}" aria-label="代表序号 ${i+1}" aria-pressed="false"`)).join('')}</div>
      <small>${r.status==='partial'?'原筛查部分成功，仅从已收敛的代表中选取。':''}按代表表序号选择，与 RDKit ID 区分。切换代表会清除本次预览与授权。</small>
    </div>
    <details id="torsion-limits" open><summary>GFN2-xTB 气相刚性单点</summary>
      <p>选定四个连续重原子，围绕中间的键每 30° 取一个构型。先核对结构，未配置 xTB 也能下载输入。</p>
      <small>${budget}。${limits}${limitsNote}</small>
    </details>
    <div id="torsion-options"></div><div id="cf-error" role="alert" tabindex="-1"></div>
    <div id="cf-preview"></div>
  </div>`
}
export function selectors(v,model) {
  const only=v.axes.length===1
  return `<div class="ts-choice">
    <label for="torsion-axis">代表 ${v.rank} · ID ${v.rdkit_id}　选择 A–B–C–D</label>
    ${v.axes.length?`<div class="row wrap">
      <select id="torsion-axis" aria-describedby="torsion-rule">
        ${only?'':option('','请选择旋转轴和端点','')}
        ${v.axes.map((a,i)=>option(String(i),quartetLabel(model,a)+'　'+degrees(a.initial_deg),only?'0':'')).join('')}
      </select>
      ${btn('torsionPreview','预览 12 点','layers','primary',only?'':'disabled')}
    </div>
    <small id="torsion-rule">${only?'只有这一组。':''}元素后的数字是原子编号。B → C 定轴，A 与 D 定义有符号角，右侧为原角度。</small>`:
    '<p role="status">此代表没有可用的旋转轴。需要四个连续重原子，中间为非环、非共轭单键，两端不能接近共线。可换代表或用丁烷示例。</p>'}
  </div>`
}
function axisInfo(v,model) {
  const [,b,c]=v.atoms
  return `<div class="ts-axis">
    <strong>${quartetLabel(model,v)}　原角 ${degrees(v.initial_deg)}</strong>
    <div class="row wrap"><span>固定 B 侧 · ${label(model,b)}</span>
      <span>转动 C 侧 · ${label(model,c)}</span></div>
    <small>从原构象独立出发，绕 ${label(model,b)} → ${label(model,c)} 转动 C 侧全部原子（含氢）。轴上 B、C 位置不动。</small>
    <details><summary>查看两侧编号与角度定义</summary>
      <small>沿 B → C 取轴，BA 和 CD 在垂直轴的平面上投影。从 BA 转到 CD，按右手规则确定正负。每个点均保持轴与两侧各自的内部几何。</small>
      ${[v.fixed_atoms,v.rotating_atoms].map((group,i)=>`<p>${i?'C':'B'} 侧　${group.map(n=>label(model,n)).join(' · ')}</p>`).join('')}
    </details>
  </div>`
}
function readout(f) {
  if(!f.status) return ''
  if(!finite(f.energy_eh)) return `<span class="cf-diagnostic">${esc(f.message)}</span>`
  return `${Number(f.energy_eh.toPrecision(10))} Eₕ${finite(f.relative_kj_mol)?' · ΔE '+Number(f.relative_kj_mol.toPrecision(6))+' '+unit:''}`
}
export function currentPoint(v,f) {
  if(!f) return `<strong>原代表 ${v.rank} · ${degrees(v.initial_deg)}</strong><small>本批 12 点按目标角采样。原代表不另做单点。</small>`
  return `<strong>第 ${f.position} 点 · 目标 ${degrees(f.target_deg)}</strong>
    <span>实测 ${degrees(f.actual_deg)}</span><small>${readout(f)}</small>`
}
function curve(v) {
  const max=Math.max(1,...v.frames.map(f=>f.relative_kj_mol))
  const x=i=>52+i*26,y=f=>133-(max?f.relative_kj_mol/max:0)*114
  const points=v.frames.map((f,i)=>`${x(i)},${y(f)}`)
  return `<div class="cf-chart">
    <strong>相对电子能 ΔE · ${unit}</strong>
    <svg class="ts-curve" viewBox="0 0 366 166" role="img" aria-label="本批 12 个目标角的相对电子能，数值见下方逐点表">
      ${(max?[0,.5,1]:[0]).map(a=>`<line x1="52" x2="338" y1="${133-a*114}" y2="${133-a*114}"/>
        <text x="45" y="${137-a*114}" text-anchor="end">${Number((max*a).toPrecision(3))}</text>`).join('')}
      <polyline points="${points.join(' ')}"/>
      ${v.frames.map((f,i)=>`<circle cx="${x(i)}" cy="${y(f)}" r="4" data-point="${f.position}">
        <title>${degrees(f.target_deg)} · ${f.relative_kj_mol} ${unit}</title></circle>
        ${[0,3,6,9,11].includes(i)?`<text text-anchor="middle" x="${x(i)}" y="156">${degrees(f.target_deg)}</text>`:''}`).join('')}
    </svg>
    <b>${v.minimum_positions.length>1?'并列':''}最低采样点　${v.minimum_positions.map(i=>degrees(v.frames[i-1].target_deg)).join('、')}</b>
    <small>横轴为目标角，选点查看构型。按本批未舍入最低总电子能归零，1 Eₕ = 2625.49964 kJ/mol。折线只连接采样点，微小能差需复核。</small>
  </div>`
}
function table(v) {
  const ok=v.status==='success'
  return `<details class="ts-points" ${v.status?'open':''}>
    <summary>12 点明细 · 选角度查看构型</summary>
    <table><thead><tr><th>目标</th><th>实测</th>${ok?'<th>能量 / Eₕ</th>':v.status?'<th>能量 / Eₕ 与状态</th>':''}${ok?'<th>ΔE<br>kJ/mol</th>':''}</tr></thead>
      <tbody>${v.frames.map(f=>`<tr>
        <td>${btn('torsionFrame',degrees(f.target_deg),'','',`data-point="${f.position}" aria-pressed="false" aria-label="查看第 ${f.position} 点，目标 ${degrees(f.target_deg)}"`)}</td>
        <td title="${f.actual_deg}°">${degrees(f.actual_deg)}</td>
        ${v.status?`<td title="${esc(f.energy_eh??f.message)}">${finite(f.energy_eh)?f.energy_eh.toFixed(8):status[f.status]}${ok?'':`<small>${esc(f.message)}</small>`}</td>`:''}
        ${ok?`<td title="${f.relative_kj_mol}">${Number(f.relative_kj_mol.toPrecision(5))}</td>`:''}
      </tr>`).join('')}</tbody>
    </table>
  </details>`
}
export function workspace(v,model) {
  const result=Boolean(v.status),ok=v.status==='success',scan=Boolean(v.frames)
  return `<div class="batch-work ts-work">
    <div class="batch-view">
      ${sceneHTML()}
      ${scan?`<div class="ts-control">
        <div id="torsion-current" aria-live="polite" aria-atomic="true"></div>
        <input type="range" min="1" max="12" value="1" id="torsion-slider" aria-label="目标角，左右键逐点查看">
        <div class="row between"><small>−180°</small>${btn('torsionFrame','看原代表','reset','text','data-point="0" aria-pressed="false"')}<small>+150°</small></div>
      </div>`:''}
      ${ok?'<div id="torsion-point"></div>':''}
    </div>
    <div class="stack">
      ${ok?'<div id="torsion-point-panel"></div>':''}
      ${axisInfo(v,model)}
      ${!scan?'<small>目标角从 −180° 至 +150°，每点相隔 30°。点击「预览 12 点」逐点核对位置并查看计算预算。</small>':`
        ${ok?curve(v):result?'':`
          <div class="cf-info">
            <strong>GFN2-xTB · 气相 · 0 电荷 · 单重态</strong>
            <p>${v.atom_count} 原子 · ${v.electrons} 电子 · ${budget}</p>
            <small>${esc(v.detail)}</small>
            ${btn('torsionInputs','下载输入 ZIP','download','outline')}
          </div>
          ${v.available?`<div class="stack cf-run">
            <label class="check"><input type="checkbox" id="torsion-consent" autocomplete="off">
            <span>已核对代表 ${v.rank} 和 ${quartetLabel(model,v)}，仅授权本次在本机启动 12 个 GFN2-xTB 固定几何单点并保存记录。</span></label>
            ${btn('torsionRun','运行扭转扫描','play','primary','disabled')}
          </div>`:''}`}
        <small>−180° 与 +180° 等价，仅计一次。${limitsNote}</small>
        ${table(v)}
        <details class="cf-files"><summary>当前构型 · 原值、XYZ 与输入</summary>
          <p id="torsion-exact"></p>
          <label>XYZ · Å<textarea id="torsion-xyz" readonly rows="5" spellcheck="false"></textarea></label>
          <label>固定输入 JSON<textarea id="torsion-json" readonly rows="6" spellcheck="false"></textarea></label>
          <small>原代表 XYZ SHA-256　${v.source_xyz_sha256}</small>
        </details>
        ${caveats(v)}
        ${result?'<small>也可到「文献与导出」下载完整报告。</small>':''}`}
    </div>
  </div>`
}
export function report(v) {
  return `<div class="stack">
    <div class="row between wrap cf-selection">
      <div><b>代表 ${v.rank} · ID ${v.rdkit_id} · ${status[v.status]}</b>
        <small>RDKit ${esc(v.rdkit_version)} · 来源 ${v.source_run_id} · ${time(v.source_recorded_at)}<br>
        GFN2-xTB · 气相单点 · 批次 ${v.run_id} · ${time(v.recorded_at)}</small></div>
      ${btn('torsionDownload',v.status==='success'?'下载结果 ZIP':'下载诊断 ZIP','download','primary')}
    </div>
    ${v.status==='success'?'':`<div class="cf-info cf-diagnostic">${esc(v.summary)}</div>`}
    <div id="cf-error" role="alert" tabindex="-1"></div>
    <div id="cf-preview"></div>
  </div>`
}
