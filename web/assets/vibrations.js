import { draftXYZ } from './scene.js'
import { validRelaxation, relaxationLabel } from './precision.js'
import { esc, btn, option } from './ui.js'

export const frequencyEngine='xtb-frequencies'
const finite=Number.isFinite
const validHash=s=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s)
const sameSteps=steps=>Array.isArray(steps)&&steps.length===2&&steps[0]===.005&&steps[1]===.01
const byRun=(p,id)=>id&&p.results.filter(r=>r.run_id===id).length===1?p.results.find(r=>r.run_id===id):null
export function frequencySource(p,r) {
  return Boolean(r&&byRun(p,r.run_id)===r&&validRelaxation(p,r)&&r.calculation_plan_id==='xtb-relax'&&
    !r.comparison&&!r.association&&r.plan_id===p.selected_plan_id&&['xtb-gfn2','rdkit-conformers'].includes(r.plan_id)&&validHash(r.relaxed_sha256)&&
    r.system_id==='s1'&&p.systems.length===1&&p.structures.length===1&&p.structures[0].atoms?.length===r.atom_count&&
    !p.structures[0].periodic&&!p.structures[0].cell?.length&&r.atom_count>=2&&r.atom_count<=32&&
    r.multiplicity===1&&p.systems[0].multiplicity===1&&Number.isInteger(r.charge)&&p.systems[0].charge===r.charge)
}
function geometry(p,xyz) {
  const g=draftXYZ(xyz||'')
  const atoms=p.structures[0].atoms
  if(!g||g.atoms.length!==atoms.length||g.atoms.some((a,i)=>a.element!==atoms[i].element))
    throw Error('坐标与项目中的原子数或顺序不符。')
  return g
}
function sameRelaxationSettings(r,view) {
  if(view.source_precision===undefined&&view.source_force_threshold_eh_bohr===undefined)
    return r.precision===undefined
  return view.source_precision===(r.precision??'standard')&&view.source_force_threshold_eh_bohr===r.force_threshold_eh_bohr
}
export function checkFrequencyPreview(p,r,v) {
  if(!frequencySource(p,r)||!v?.preview_id||!sameRelaxationSettings(r,v)||v.plan_id!==r.plan_id||v.source_run_id!==r.run_id||
     v.charge!==r.charge||v.multiplicity!==1||v.atom_count!==r.atom_count||v.system_id!=='s1'||
     v.method!=='GFN2-xTB'||v.sha256!==r.relaxed_sha256||!sameSteps(v.steps_angstrom)||
     v.max_evaluations!==12*v.atom_count+1||v.timeout!==600||v.max_force_eh_bohr!==r.max_force_eh_bohr||
     v.force_threshold_eh_bohr!==.0005) throw Error('频率核验的结构、来源、电子态或计算预算不符，请重试。')
  return geometry(p,v.xyz)
}
const low=m=>Math.abs(m.frequency_cm1)<100
const negative=m=>m.frequency_cm1<0
export function modeCounts(modes) {
  return {mode_count:modes.length,negative_count:modes.filter(negative).length,low_count:modes.filter(low).length,
    low_negative_count:modes.filter(m=>low(m)&&negative(m)).length,uncertain_count:modes.filter(m=>m.uncertain).length}
}
export function checkMode(m,i,modes) {
  if(!m||m.index!==i+1) return false
  const {frequency_cm1:f,check_frequency_cm1:g,delta_cm1:d}=m
  if(![f,g,d].every(finite)||d<0||Math.abs(Math.abs(f-g)-d)>1e-6) return false
  if(i&&(f<modes[i-1].frequency_cm1||g<modes[i-1].check_frequency_cm1)) return false
  return m.uncertain===(Math.min(Math.abs(f),Math.abs(g))<100||f*g<=0||d>Math.max(5,.01*Math.abs(f)))
}
export function completeFrequencies(p,r) {
  if(!r||r.engine!==frequencyEngine||r.source!==frequencyEngine||r.calculation_plan_id!==frequencyEngine||
    r.status!=='success'||r.termination!=='completed'||r.electronic_converged!==true||r.comparison||r.association||
    byRun(p,r.run_id)!==r||r.system_id!=='s1'||r.method!=='GFN2-xTB'||r.plan_id!==p.selected_plan_id) return false
  const origin=byRun(p,r.source_run_id)
  if(!frequencySource(p,origin)||!sameRelaxationSettings(origin,r)||r.geometry_sha256!==origin.relaxed_sha256||
    r.charge!==origin.charge||r.multiplicity!==1||r.atom_count!==origin.atom_count||r.timeout!==600||
    r.evaluations!==r.max_evaluations||r.max_evaluations!==12*r.atom_count+1||!sameSteps(r.steps_angstrom)||
    !finite(r.energy_eh)||r.source_max_force_eh_bohr!==origin.max_force_eh_bohr||r.force_threshold_eh_bohr!==.0005||
    !finite(r.max_force_eh_bohr)||r.max_force_eh_bohr<0||r.max_force_eh_bohr>r.force_threshold_eh_bohr||
    typeof r.linear!=='boolean'||r.rigid_modes!==(r.linear?5:6)||r.mode_count!==3*r.atom_count-r.rigid_modes||
    !Array.isArray(r.modes)||!r.modes.length||r.modes.length!==r.mode_count||!r.modes.every(checkMode)) return false
  const counts=modeCounts(r.modes)
  return ['negative_count','low_count','uncertain_count'].every(k=>counts[k]===r[k])
}
const diff=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y,a.z-b.z)
const sameAtoms=(a,b)=>a.every((x,i)=>diff(x,b[i])<1e-6)
export function checkTrajectory(p,m,view) {
  if(!view||view.mode_index!==m.index||view.frequency_cm1!==m.frequency_cm1||
    view.check_frequency_cm1!==m.check_frequency_cm1||view.delta_cm1!==m.delta_cm1||view.uncertain!==m.uncertain||
    typeof view.trajectory_xyz!=='string'||!/^iVBORw0KGgo[A-Za-z0-9+/]+={0,2}$/.test(view.image_base64))
    throw Error('未能确认该振型的轨迹、图像和波数。')
  const center=geometry(p,view.xyz),n=center.atoms.length+2
  const lines=view.trajectory_xyz.trim().split(/\r?\n/)
  const count=lines.length/n
  if(!Number.isInteger(count)||count<3||count>101||count%2!==1) throw Error('该振型的轨迹帧数异常。')
  const frames=Array.from({length:count},(_,i)=>geometry(p,lines.slice(i*n,(i+1)*n).join('\n')).atoms)
  if(!sameAtoms(center.atoms,frames[(count-1)/2])||frames.some(row=>row.some((a,i)=>diff(a,center.atoms[i])>.100001)))
    throw Error('该轨迹与参考结构或 0.1 Å 位移上限不符。')
  const first=frames[0],last=frames.at(-1)
  if(Math.abs(Math.max(...first.map((a,i)=>diff(a,last[i])))-.2)>2e-6||
    first.some((a,i)=>['x','y','z'].some(k=>Math.abs((a[k]+last[i][k])/2-center.atoms[i][k])>1e-6)))
    throw Error('未能核对轨迹两端的正负位移。')
  if(frames.some((row,k)=>row.some((a,i)=>['x','y','z'].some(axis=>
    Math.abs(a[axis]-first[i][axis]-(last[i][axis]-first[i][axis])*k/(count-1))>1e-6))))
    throw Error('轨迹中间帧与该振型的线性微位移不符。')
  return {center,frames}
}
export function checkDisplacement(p,r,m,frames,sign,v) {
  if(![-1,1].includes(sign)||!v?.preview_id||v.sign!==sign||v.mode_index!==m.index||
    v.run_id!==r.run_id||v.plan_id!==r.plan_id||v.geometry_sha256!==r.geometry_sha256||v.uncertain!==m.uncertain||
    v.frequency_cm1!==m.frequency_cm1||v.charge!==r.charge||v.multiplicity!==1||!validHash(v.sha256)||
    v.max_displacement_angstrom!==.1||!sameAtoms(geometry(p,v.xyz).atoms,sign===1?frames.at(-1):frames[0]))
    throw Error('位移预览与所选振型、方向或电子态不符，请重新核对。')
}
export function waveNumber(v) {
  if(!finite(v)) return '—'
  return v!==0&&Math.abs(v)<.01?v.toExponential(2):v.toFixed(2)
}
const tags=m=>[negative(m)&&'负频',low(m)&&'低频',m.uncertain&&'待复核'].filter(Boolean).join(' · ')
export const modeTitle=m=>`振型 ${m.index} · ${waveNumber(m.frequency_cm1)} cm⁻¹${tags(m)?' · '+tags(m):''}`
export function frequencyEntry(p,r,i) {
  if(!frequencySource(p,r)) return ''
  return btn('frequencyPreview','核验谐振频率','orbit','outline frequency-launch',`data-i="${i}"`)+
    `<small>完成后可读红外棒谱，也可换同位素质量对照波数。${r.precision==='tight'?'可用原始质量核对气相热化学。':'热化学需先用精细松弛，再核验双步长频率。'}</small>`
}
export function frequencyReport(p,r,i,download,active) {
  if(r.engine!==frequencyEngine) return ''
  if(!completeFrequencies(p,r)) return '<small>未获得可核对的完整频率数据，请检查终止原因与原始记录。不能由此判断负频数。</small>'
  const origin=byRun(p,r.source_run_id)
  const file=name=>p.files.find(f=>f.run_id===r.run_id&&f.path===`results/${r.run_id}/xtb-frequencies/analysis/${name}`)
  const figure=p.figures.findIndex(f=>f.run_id===r.run_id)
  const cell=v=>`<td title="${v} cm⁻¹">${waveNumber(v)}</td>`
  return `<section class="frequency-report stack">
    <small>松弛来源　${esc(relaxationLabel(p,origin))}</small>
    <div class="chips"><span class="badge neutral">${r.linear?'线性':'非线性'} · ${r.mode_count} 个振型</span>
      <span class="badge ${r.negative_count?'amber':'neutral'}">负频 ${r.negative_count}</span>
      <span class="badge neutral">低频 ${r.low_count}</span><span class="badge ${r.uncertain_count?'amber':'neutral'}">待复核 ${r.uncertain_count}</span></div>
    <small>最低主波数 ${waveNumber(r.modes[0].frequency_cm1)} cm⁻¹。负值表示虚频，绝对值小于 100 cm⁻¹ 计为低频，两者重叠 ${modeCounts(r.modes).low_negative_count} 个。计数不能单独确认极小值或过渡态，也不代表光谱强度。</small>
    <div class="row mode-choice">
      <select aria-label="选择振型" data-mode-list="${i}"><option value="">选择振型 · 主波数</option>
        ${r.modes.map(m=>option(m.index,modeTitle(m))).join('')}</select>
      ${btn('frequencyMode','查看振型','cube','outline',`data-i="${i}" disabled`)}
    </div>
    ${r.infrared===true?`<div class="row wrap iso-entry">
      ${btn('infraredOpen','红外棒谱','profile','outline',`data-i="${i}" aria-haspopup="dialog"`)}
      <small>按总偶极变化读峰组，查看两套步长的振型位移。</small>
    </div>`:`<small>这次记录未提供可核对的总偶极，无法生成红外棒谱。可回到上方标明的松弛来源，重新预览并授权频率核验。</small>`}
    <div class="row wrap iso-entry">
      ${btn('isotopeOpen','同位素重算','swap','outline',`data-i="${i}" aria-haspopup="dialog"`)}
      <small>沿用本次力常数，只改质量。无需再运行 xTB。</small>
    </div>
    ${origin.precision==='tight'?`<div class="row wrap iso-entry">
      ${btn('xtbThermoOpen','气相热化学','profile','outline',`data-i="${i}" aria-haspopup="dialog"`)}
      <small>原始质量 · 严格 RRHO。${r.negative_count||r.uncertain_count?'有负频或待复核项，可查看阻断原因。':'填转动对称数，核对热校正与熵。'}</small>
    </div>`:'<small>核对气相热化学需先完成精细松弛，再用其末态核验双步长频率。</small>'}
    <details><summary>对照全部波数和数值敏感性</summary>
      <small>单位 cm⁻¹。主步长 0.005 Å，对照 0.010 Å。两组分别排序，同序不保证同一物理振型，尤其在简并或交叉附近。差值只反映步长敏感性。</small>
      <div class="table-scroll comparison-table" tabindex="0" role="region" aria-label="振型波数表">
        <table><thead><tr><th>振型</th><th>主波数</th><th>对照</th><th>绝对差</th><th>提示</th></tr></thead>
        <tbody>${r.modes.map(m=>`<tr><th>${btn('frequencyMode',String(m.index),'','text',
          `data-i="${i}" data-mode="${m.index}" aria-label="查看振型 ${m.index}"`)}</th>
          ${cell(m.frequency_cm1)}${cell(m.check_frequency_cm1)}${cell(m.delta_cm1)}<td>${tags(m)||'—'}</td></tr>`).join('')}</tbody></table>
      </div>
      <small>两组任一波数绝对值小于 100 cm⁻¹、符号不同或含零，或差值大于 5 cm⁻¹ 与主波数绝对值 1% 中较大者，均标为待复核。</small>
    </details>
    <div class="row wrap">
      ${figure>=0&&active!==figure?btn('viewRunFigure','查看概览图','eye','text',`data-i="${figure}"`):''}
      ${download(file('modes.csv'),'波数 CSV','text')}${download(file('mode-vectors.csv'),'方向 CSV','text')}
    </div>
  </section>`
}
