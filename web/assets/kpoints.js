// k-point sampling varies the Brillouin-zone mesh only. Check the displayed
// rounded spacings against the original cell, not against a cubic assumption.
import { esc } from './ui.js'

const targets=[.40,.32,.24]
export const samplingEdges=[['a','b','KPOINTS'],['b','c','KPOINTS'],['a','c','KPOINTS']]
const triple=row=>Array.isArray(row)&&row.length===3&&row.every(Number.isFinite)
const cross=([x,y,z],[a,b,c])=>[y*c-z*b,z*a-x*c,x*b-y*a]
const meshName=t=>t.k_mesh.join(' × ')
const stamp=t=>t.id.toUpperCase()

export function validSampling(v,cell) {
  if(v?.experiment!=='kpoints'||!Array.isArray(cell)||cell.length!==3||!cell.every(triple)||
     !Array.isArray(v.points)||v.points.length!==3||!triple(v.k_mesh)) return false
  const dual=cell.map((_,i)=>cross(cell[(i+1)%3],cell[(i+2)%3]))
  const volume=cell[0].reduce((s,n,i)=>s+n*dual[0][i],0)
  if(!(volume>0&&Number.isFinite(v.volume_a3))||Math.abs(v.volume_a3-volume)>1e-9*Math.max(volume,1)) return false
  const norms=dual.map(row=>2*Math.PI*Math.hypot(...row)/volume)
  const seen=new Set()
  return v.points.every((t,i)=>{
    if(t?.id!=='abc'[i]||t.cutoff_ry!==500||t.rel_cutoff_ry!==60||t.target_spacing_inv_a!==targets[i]||
       !triple(t.k_mesh)||!triple(t.spacing_inv_a)||seen.has(meshName(t))||
       !Number.isInteger(t.nominal_points)||t.nominal_points>512||
       t.nominal_points!==t.k_mesh.reduce((a,b)=>a*b,1)) return false
    seen.add(meshName(t))
    return t.k_mesh.every((n,axis)=>{
      const x=norms[axis]/targets[i],spacing=t.spacing_inv_a[axis]
      // Allow only floating-point noise around integer mesh boundaries.
      return Number.isInteger(n)&&n>0&&n<=512&&(i!==1||n===v.k_mesh[axis])&&
        x<=n+1e-12&&x>n-1-1e-12&&spacing>0&&Math.abs(norms[axis]/n-spacing)<1e-12
    })
  })
}

export function validDecks(v) {
  const decks=v.decks
  if(!decks||Array.isArray(decks)||Object.keys(decks).length!==3) return false
  // The backend constructs the canonical input. Bind all three displayed
  // texts to their point labels and reject any other inter-deck changes.
  let baseline
  return v.points.every(t=>{
    const text=decks[t.id]
    if(typeof text!=='string'||text.length>65536||/[^A-Za-z0-9_+. &\n\t-]/.test(text)) return false
    const name='PROJECT mw_s1_'+(v.plan_id==='cp2k-pbe-d3'?'d3':'pbe')+'_k_'+t.id
    const scheme='SCHEME MONKHORST-PACK '+t.k_mesh.join(' ')
    const lines=text.split('\n').map(s=>s.trim())
    if(lines.filter(s=>s.startsWith('SCHEME ')).length!==1||lines.filter(s=>s.startsWith('PROJECT ')).length!==1||
       ![name,scheme,'CUTOFF 500','REL_CUTOFF 60','RUN_TYPE ENERGY_FORCE','MAX_SCF 120','EPS_SCF 1.0E-7']
         .every(s=>lines.includes(s))||lines.includes('TYPE DFTD3')!==(v.plan_id==='cp2k-pbe-d3')) return false
    const fixed=text.replace(name,'PROJECT').replace(scheme,'SCHEME')
    baseline??=fixed
    return fixed===baseline
  })
}

export const samplingConstraint='仅检查当前晶胞与方法下的 k 点敏感性。三档不足以证实收敛、材料稳定性或机理。实空间截断、轨道基组和 SCF 需分别核验。'

export function samplingTable(v) {
  const n=v.points.reduce((sum,t)=>sum+t.nominal_points,0)
  return `<div class="kg-sampling">
    <table class="kg-mesh"><caption>Monkhorst–Pack · 目标与实际间距</caption>
      <thead><tr><th scope="col">档位<small>目标 / Å⁻¹</small></th>
        <th scope="col">网格<small>名义点数</small></th>
        <th scope="col">实际间距 / Å⁻¹<small>沿倒格矢 b₁、b₂、b₃</small></th></tr></thead>
      <tbody>${v.points.map((t,i)=>`<tr${i===1?' class="kg-default"':''}>
        <th scope="row"><b>${stamp(t)}</b> ${['粗','默认','细'][i]}<small>${t.target_spacing_inv_a.toFixed(2)}</small></th>
        <td>${meshName(t)}<small>${t.nominal_points} 点</small></td>
        <td><div class="kg-spacing">${t.spacing_inv_a.map((x,j)=>`<span title="${x} Å⁻¹"><em>${['b₁','b₂','b₃'][j]}</em> ${x.toFixed(5)}</span>`).join('')}</div></td>
      </tr>`).join('')}</tbody>
    </table>
    <small>三档名义合计 ${n} 点。点数指三个方向网格数的乘积，实际不可约点数可能不同。</small>
    <details class="cg-raw"><summary>间距计算、精度与采样限制</summary>
      <p>实空间晶格矢量按行组成矩阵 L。倒格矢为 2π · (L⁻¹)ᵀ 的各行。每行模长除以目标间距后向上取整，得到该方向的网格数。再用模长除以网格数，得到实际间距。</p>
      ${v.points.map(t=>`<p><strong>${stamp(t)}</strong>　${t.spacing_inv_a.join(' / ')} Å⁻¹</p>`).join('')}
      <p>实际间距最多显示小数点后 12 位。奇偶改变可能影响是否采到 Γ 点。不同网格的点不一定嵌套，能量和力可能不单调，细档也有采样误差。</p>
    </details>
  </div>`
}

export function samplingDecks(v) {
  return `<details class="kg-decks"><summary>查看三份 CP2K 输入</summary>
    <small>只改变 PROJECT 标识与 KPOINTS 网格。下方为只读文本。</small>
    ${v.points.map(t=>`<details><summary>${stamp(t)} · ${meshName(t)}　${t.id}/input.inp</summary>
      <pre tabindex="0" aria-label="${stamp(t)} 档 CP2K 输入">${esc(v.decks[t.id])}</pre></details>`).join('')}
  </details>`
}

export function samplingEnergies(v,status) {
  return `<table class="kg-energies">
    <caption>各档总能量 · Eh</caption>
    <thead><tr><th scope="col">档位</th><th scope="col">网格</th><th scope="col">日志能量 / Eh</th></tr></thead>
    <tbody>${v.points.map(t=>`<tr>
      <th scope="row">${stamp(t)}</th><td>${meshName(t)}</td>
      <td>${t.status==='success'?esc(t.energy_eh_printed):status[t.status]}</td>
    </tr>`).join('')}</tbody>
  </table>`
}

// Subtract the printed decimal values first. Floating point subtraction of
// two large total energies can erase a small but reported difference.
export function consistentEnergy(start,end,atoms,value) {
  const parse=s=>{
    if(typeof s!=='string'||s.length>400) return
    const [,whole,fraction='',exp='0']=s.match(/^(-?\d+)(?:\.(\d+))?(?:E([+-]?\d+))?$/)||[]
    if(!whole||Math.abs(Number(exp))>350) return
    return {digits:BigInt(whole+fraction),power:Number(exp)-fraction.length}
  }
  const a=parse(start),b=parse(end)
  if(!a||!b||!Number.isFinite(value)) return false
  const common=Math.min(a.power,b.power)
  const scale=n=>n.digits*10n**BigInt(n.power-common)
  const delta=Number(`${(scale(b)-scale(a))*27211386245981n}e${common-9}`)/atoms
  return Number.isFinite(delta)&&Math.abs(delta-value)<=Math.abs(delta)*1e-12
}

export function samplingReading(v) {
  const [first,second]=v.comparisons.map(r=>r.delta_mev_per_atom)
  const change=first&&second&&Math.sign(first)!==Math.sign(second)?
    '本批两次加密的 ΔE 符号相反，能量变化不单调。':'应同时检查两段相邻变化与首末差值。'
  return `<p>${change}奇偶变化可能改变 Γ 点是否入网，首末差小也可能源于中间变化抵消。请结合目标性质的容差判断是否继续加密。</p>
    <p>${samplingConstraint}</p>`
}
