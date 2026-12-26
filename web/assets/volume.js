// Per-cell volumes, integer meshes and fractions are tied to the project
// geometry. No plotting or fitting from files supplied by the browser.
import { esc } from './ui.js'
import { consistentEnergy } from './kpoints.js'

const ids='abcdefg'
const finite=Number.isFinite
const positive=n=>finite(n)&&n>0
const nonnegative=n=>finite(n)&&n>=0
const triple=row=>Array.isArray(row)&&row.length===3&&row.every(finite)
const cross=([x,y,z],[a,b,c])=>[y*c-z*b,z*a-x*c,x*b-y*a]
const close=(x,y)=>finite(x)&&finite(y)&&Math.abs(x-y)<=1e-12*Math.max(1,Math.abs(y))

export function validVolume(v) {
  if(v?.experiment!=='volume'||!Array.isArray(v.cell)||v.cell.length!==3||!v.cell.every(triple)||
    !Array.isArray(v.points)||v.points.length!==7||!triple(v.k_mesh)||v.comparisons!==undefined) return false
  const dual=v.cell.map((_,i)=>cross(v.cell[(i+1)%3],v.cell[(i+2)%3]))
  const ref=v.cell[0].reduce((s,n,i)=>s+n*dual[0][i],0)
  if(!positive(ref)||!close(ref,v.volume_a3)) return false
  const norms=dual.map(vec=>2*Math.PI*Math.hypot(...vec)/ref)
  const count=v.k_mesh.reduce((a,b)=>a*b,1)
  if(count>512||!v.k_mesh.every((n,i)=>Number.isInteger(n)&&n>0&&
      norms[i]/.32<=n+1e-12&&norms[i]/.32>n-1-1e-12)) return false
  return v.points.every((t,i)=>{
    const pct=94+i*2,scale=Math.cbrt(pct/100)
    return t?.id===ids[i]&&t.volume_percent===pct&&t.target_spacing_inv_a===undefined&&
      close(t.scale,scale)&&positive(t.volume_a3)&&t.volume_a3<=1000&&close(t.volume_a3,ref*pct/100)&&
      t.cutoff_ry===500&&t.rel_cutoff_ry===60&&t.nominal_points===count&&
      triple(t.k_mesh)&&t.k_mesh.every((n,j)=>n===v.k_mesh[j])&&triple(t.spacing_inv_a)&&
      t.spacing_inv_a.every((s,j)=>positive(s)&&Math.abs(s-norms[j]/scale/v.k_mesh[j])<1e-12)
  })
}

// Compare every printed cell and coordinate in original order, accounting for
// .12f formatting. The controller also checks all seven byte-level digests.
export function validVolumeDecks(v,structure) {
  if(!v.decks||Array.isArray(v.decks)||Object.keys(v.decks).length!==7||
    v.fit!==undefined||v.central_fit!==undefined||v.minimum_ids!==undefined||v.status!==undefined) return false
  const vectors=[...structure.cell,...structure.atoms.map(a=>[a.x,a.y,a.z])]
  const names=['A','B','C',...v.elements]
  if(!vectors.every(triple)) return false
  const project='  PROJECT mw_s1_'+(v.d3?'d3':'pbe')
  let fixed
  return v.points.every(t=>{
    const text=v.decks[t.id],tag=project+(t.id==='d'?'':'_v_'+t.id)
    if(typeof text!=='string'||text.length>65536||/[^A-Za-z0-9_+. &\n-]/.test(text)||
      ['relative_mev_per_atom','max_force_ev_a','max_force_atom','energy_eh_printed'].some(k=>k in t)) return false
    const lines=text.split('\n')
    const tokens=lines.map(s=>s.trim())
    if(!['RUN_TYPE ENERGY_FORCE','CUTOFF 500','REL_CUTOFF 60','EPS_SCF 1.0E-7','MAX_SCF 120','CHARGE 0','MULTIPLICITY 1']
      .every(setting=>tokens.includes(setting))) return false
    const row=lines.indexOf('    &CELL'),start=row+2
    if(row<0||lines[row+1]!=='      PERIODIC XYZ'||lines[start+3]!=='    &END CELL'||
      lines[start+4]!=='    &COORD'||lines[start+5]!=='      UNIT angstrom'||
      lines[start+6+v.atom_count]!=='    &END COORD'||!lines.includes(tag)||
      !lines.includes('      SCHEME MONKHORST-PACK '+v.k_mesh.join(' '))||
      lines.includes('          TYPE DFTD3')!==v.d3) return false
    if(!vectors.every((xyz,i)=>{
      const j=start+i+(i<3?0:3)
      const row=lines[j]?.match(/^      ([A-Za-z]+) (-?\d+\.\d{12}) (-?\d+\.\d{12}) (-?\d+\.\d{12})$/)
      if(!row||row[1]!==names[i]) return false
      lines[j]=row[1]
      return xyz.every((x,k)=>Math.abs(Number(row[k+2])-x*t.scale)<=5.1e-13+Math.abs(x)*1e-15)
    })) return false
    const common=lines.join('\n').replace(tag,project)
    fixed??=common
    return fixed===common
  })
}

function validFit(f,points,enabled) {
  if(!f||typeof f.valid!=='boolean'||typeof f.reason!=='string'||
    f.rms_mev_per_atom!==null&&!nonnegative(f.rms_mev_per_atom)) return false
  if(!f.valid) return Boolean(f.reason.trim())&&f.volume0_a3===null&&f.bulk_modulus_gpa===null
  const y=points.map(p=>p.relative_mev_per_atom)
  const low=Math.min(...y),i=y.indexOf(low)
  return enabled&&i>0&&i<y.length-1&&y.lastIndexOf(low)===i&&
    positive(f.volume0_a3)&&f.volume0_a3>points[i-1].volume_a3&&f.volume0_a3<points[i+1].volume_a3&&
    positive(f.bulk_modulus_gpa)&&f.bulk_modulus_gpa<=10000&&nonnegative(f.rms_mev_per_atom)&&
    f.rms_mev_per_atom<=(Math.max(...y)-low)*(.03+1e-14)
}

export function validVolumeSummary(v) {
  const pts=v.points,success=v.status==='success'
  if(!Array.isArray(v.minimum_ids)||v.comparisons!==undefined||
    !pts.every(t=>t.status==='success'?
      nonnegative(t.max_force_ev_a)&&Number.isInteger(t.max_force_atom)&&t.max_force_atom>=1&&t.max_force_atom<=v.atom_count:
      t.max_force_atom===null&&t.max_force_ev_a===null)) return false
  if(!success) {
    const stop=pts.findIndex(t=>t.status!=='success')
    return pts[stop]?.status===v.status&&pts.slice(stop+1).every(t=>t.status==='skipped')&&
      !v.minimum_ids.length&&v.fit===null&&v.central_fit===null&&pts.every(t=>t.relative_mev_per_atom===null)
  }
  const lows=pts.filter(t=>t.relative_mev_per_atom===0)
  return lows.length>0&&lows.length===v.minimum_ids.length&&lows.every((p,i)=>p.id===v.minimum_ids[i])&&
    pts.every(t=>t.status==='success'&&nonnegative(t.relative_mev_per_atom)&&
      consistentEnergy(lows[0].energy_eh_printed,t.energy_eh_printed,v.atom_count,t.relative_mev_per_atom))&&
    validFit(v.fit,pts,true)&&validFit(v.central_fit,pts.slice(1,-1),v.fit.valid)&&
    (!v.fit.valid||(v.central_fit.valid?
      Math.abs(v.fit.volume0_a3-v.central_fit.volume0_a3)<=v.volume_a3*.01&&
      Math.abs(v.fit.bulk_modulus_gpa-v.central_fit.bulk_modulus_gpa)<=v.fit.bulk_modulus_gpa*.25:
      ['b','f'].includes(lows[0].id)))
}

const fmt=(x,d=5)=>{
  const n=Number(x.toPrecision(d))
  if(!finite(n)) return x.toExponential(d-1)
  return n!==0&&(Math.abs(n)<1e-4||Math.abs(n)>=1e6)?n.toExponential():String(n)
}
const stamp=t=>t.id.toUpperCase()+' · '+t.volume_percent+'%'
const actualSpacing=t=>t.spacing_inv_a.map(x=>fmt(x,5)).join(' / ')
const limits='各点仅做固定分数坐标的静态单点。未松弛内部坐标，未计温度效应。基组、实空间截断和 k 点均可能影响结果。'

export function volumeTable(v) {
  return `<div class="vg-sampling">
    <table class="vg-table"><caption>均匀压缩与拉伸 · 保持形状和分数坐标</caption>
      <thead><tr><th scope="col">体积比</th><th scope="col">体积<small>Å³ / 胞</small></th>
        <th scope="col">长度倍率</th><th scope="col">实际 k 点间距 / Å⁻¹<small>沿 b₁、b₂、b₃</small></th></tr></thead>
      <tbody>${v.points.map(t=>`<tr${t.id==='d'?' class="vg-ref"':''}>
        <th scope="row">${stamp(t)}</th><td title="${t.volume_a3}">${fmt(t.volume_a3,6)}</td>
        <td title="${t.scale}">${fmt(t.scale,6)}</td><td>${actualSpacing(t)}</td>
      </tr>`).join('')}</tbody>
    </table>
    <small>百分比指体积。晶格矢量与笛卡尔坐标均乘体积比的立方根。D 点复用原单点输入。固定参考晶胞的整数网格，实际间距随体积变化。</small>
    <details class="kg-decks vg-decks"><summary>核对七份 CP2K 输入与间距</summary>
      <small>原胞体积按晶格矩阵行列式计算。以 0.32 Å⁻¹ 为目标取参考网格，名义 ${v.points[3].nominal_points} 点，实际不可约点数可能较少。</small>
      ${v.points.map(t=>`<details><summary>${stamp(t)}　${t.id}/input.inp</summary>
        <small>沿倒格矢 b₁、b₂、b₃ 的间距　${t.spacing_inv_a.join(' / ')} Å⁻¹</small>
        <pre tabindex="0" aria-label="${stamp(t)} CP2K 输入">${esc(v.decks[t.id])}</pre></details>`).join('')}
    </details>
  </div>`
}

function curve(v) {
  const points=v.points,low=points.filter(t=>v.minimum_ids.includes(t.id))
  const peak=Math.max(...points.map(t=>t.relative_mev_per_atom))
  const x=i=>64+i*49
  const y=t=>124-(peak?t.relative_mev_per_atom/peak:0)*109
  const ticks=peak?[0,.5,1]:[0]
  const desc=points.map(t=>t.volume_percent+'% '+fmt(t.relative_mev_per_atom)).join('，')
  return `<figure class="vg-curve">
    <figcaption><strong>${low.length>1?'并列最低采样点':'最低采样点'}　${low.map(t=>t.volume_percent+'%').join('、')}</strong>
      ${low.length===1?'　'+fmt(low[0].volume_a3,6)+' Å³ / 胞':''}</figcaption>
    <div class="vg-axis-label">ΔE / (meV · 原子⁻¹)</div>
    <svg viewBox="0 0 384 154" role="img" aria-label="体积比对应本批相对能量，单位 meV 每原子。${desc}">
      ${ticks.map(f=>`<path class="vg-axis" d="M59 ${124-f*109}H364"/>
        <text x="53" y="${128-f*109}" text-anchor="end">${fmt(peak*f,3)}</text>`).join('')}
      <path class="vg-center" d="M${x(3)} 10V130"/>
      <polyline points="${points.map((t,i)=>x(i)+','+y(t)).join(' ')}"/>
      ${points.map((t,i)=>`<g><title>${stamp(t)}　${fmt(t.volume_a3,7)} Å³ / 胞　${fmt(t.relative_mev_per_atom,7)} meV / 原子</title>
        ${low.includes(t)?`<path class="vg-low" d="M${x(i)} ${y(t)-6}l6 6 -6 6 -6 -6Z"/>`:
          `<circle cx="${x(i)}" cy="${y(t)}" r="3.5"/>`}
        <text x="${x(i)}" y="146" text-anchor="middle">${t.volume_percent}%</text></g>`).join('')}
    </svg>
    <small>体积 / 参考体积　·　虚线为输入晶胞，菱形为七点中的最低值。折线仅连接采样点。</small>
  </figure>`
}
function fits(v) {
  const values=(key,d)=>[v.fit,v.central_fit].map(f=>`<td>${f.valid?fmt(f[key],d):'—'}</td>`).join('')
  const reasons=[v.fit,v.central_fit].map((f,i)=>f.valid?'':`<p class="vg-warning">${i?'中央五点':'全部七点'}未给出估计　${esc(f.reason)}</p>`).join('')
  return `<section class="vg-fits">
    <h3>区间内估计 · 三阶 Birch–Murnaghan</h3>
    ${v.fit.valid?`<table class="vg-table">
      <thead><tr><th scope="col">拟合窗口</th><th scope="col">全部七点<small>94% – 106%</small></th>
        <th scope="col">中央五点<small>96% – 104%</small></th></tr></thead>
      <tbody><tr><th scope="row">V₀ <small>Å³ / 胞</small></th>${values('volume0_a3',5)}</tr>
        <tr><th scope="row">B₀ <small>GPa</small></th>${values('bulk_modulus_gpa',4)}</tr>
        <tr><th scope="row">残差 RMS <small>meV / 原子</small></th>${values('rms_mev_per_atom',3)}</tr></tbody>
    </table>`:''}
    ${reasons}
    <small>${v.fit.valid?'V₀ 为拟合极小处的体积，B₀ 由该处曲率估算，反映未松弛结构的体积响应，不能替代实验体积模量。'+(v.central_fit.valid?'对照两个窗口，差异越大越需检查取样范围。':''):''}仅在采样范围内估计，不外推。</small>
    <details class="cg-raw"><summary>估计方法与适用边界</summary>
      <p>以 x = (V参考 / V)^(2/3) − 1 为变量，对相对参考胞的每胞能量作三次最小二乘。只接受窗口内唯一且曲率为正的可信极小点。残差是本窗口能量拟合偏差的均方根。</p>
      <p>${limits}体积模量估计不能替代实验测量或弹性张量，也不能据此推断相变、热力学稳定性或机理。</p>
    </details>
  </section>`
}

export function volumeReading(v,status) {
  const ok=v.status==='success'
  const row=t=>`<tr${v.minimum_ids.includes(t.id)?' class="vg-ref"':''}>
    <th scope="row">${t.volume_percent}%<small>${fmt(t.volume_a3,6)}</small></th>
    ${t.status==='success'?`<td title="${esc(t.energy_eh_printed)} Eh"><span class="cg-wide">${fmt(t.energy_eh,10)}</span><span class="cg-narrow">${fmt(t.energy_eh,6)}</span></td>
      ${ok?`<td title="${t.relative_mev_per_atom} meV / 原子">${fmt(t.relative_mev_per_atom,5)}</td>`:''}
      <td title="${t.max_force_ev_a} eV/Å">${fmt(t.max_force_ev_a,4)}<small>${esc(v.elements[t.max_force_atom-1])}${t.max_force_atom}</small></td>`:
      `<td colspan="2">${status[t.status]}</td>`}
  </tr>`
  return `${ok?curve(v):''}
    <div class="vg-data">
      <table class="vg-table"><caption>${ok?'七点单点结果':'逐点状态 · 仅供排查'}</caption>
        <thead><tr><th scope="col">体积比<small>Å³ / 胞</small></th>
          <th scope="col">总能量<small>Eh / 胞</small></th>
          ${ok?'<th scope="col">ΔE<small>meV / 原子</small></th>':''}
          <th scope="col">最大力<small>eV / Å</small></th></tr></thead>
        <tbody>${v.points.map(row).join('')}</tbody>
      </table>
      <small>${ok?'ΔE 以本批最低点为零。':''}最大力取单个原子力向量的最大范数，原子从 1 编号。</small>
      <details class="cg-raw"><summary>逐点日志精度、间距与 SCF 步数</summary>
        ${v.points.map(t=>`<p><strong>${stamp(t)}　${status[t.status]}</strong>　${t.volume_a3} Å³ / 胞
          ${t.status==='success'?`<br>${esc(t.energy_eh_printed)} Eh / 胞　SCF ${t.scf_steps} 步
            <br>最大力　${t.max_force_ev_a} eV / Å${ok?'　ΔE '+t.relative_mev_per_atom+' meV / 原子':''}`:''}
          <small>k 点间距　${t.spacing_inv_a.join(' / ')} Å⁻¹</small>
          <small>${esc(t.message)}</small></p>`).join('')}
        ${ok?'<p>按日志能量减本批最低能量，乘 27211.386245981，再除以晶胞原子数。各点的原始力分量（Eh/bohr）和日志见独立 ZIP 的 forces.csv 和 output.out。</p>':''}
      </details>
    </div>${ok?fits(v):''}`
}
