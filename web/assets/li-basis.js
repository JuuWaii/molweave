// An independent ten-point job. Keep the parent five-point / density
// analysis intact, and only compare energies verified in this same batch.
import {btn,esc} from './ui.js'
import {check,fieldController,history} from './pyscf-task.js'
import {liCpId,liCpGroups,sameReferences,groupPair,fragmentCards,fileHash} from './li-cp.js'
import {sha,digest,kjMolPerEh} from './precision.js'
import {supportedFrom} from './releases.js'

const task='li_basis'
const bases=['def2-SVP','def2-TZVP']
const versions=supportedFrom('0.84.0')
const points=['AB','A','B','A_ghost_B','B_ghost_A']
const labels=['AB 整簇','A 单独','B 单独','A 借 B 的基函数','B 借 A 的基函数']
const fields=['run_id','created_at','status','system_id','plan_id','method','basis',
  'svp_cp_kj_mol','tzvp_cp_kj_mol','delta_cp_kj_mol']
const sameOrder=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const positive=x=>Number.isSafeInteger(x)&&x>0
const close=(a,b,tolerance)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<tolerance
const metrics=[['cp','CP 校正后'],['raw','未校正'],['bsse','BSSE 校正量']]

function checkEnergies(level,expected) {
  for(const [key] of metrics) {
    const eh=level[key+'_eh']
    check(close(eh,expected[key],1e-11)&&close(level[key+'_kj_mol'],eh*kjMolPerEh,1e-8))
  }
}
function verifyLevel(v,level,i) {
  const list=level?.points
  check(level?.basis===bases[i]&&Array.isArray(list)&&list.length===5)
  const functions=list[0]?.basis_functions
  const all=Array.from({length:v.atom_count},(_,i)=>i+1)
  for(const [n,s] of list.entries()) {
    const ref=n?v.cp_fragments[(n-1)%2]:v
    const ghost=n>=3?v.cp_fragments[n===3?1:0].atoms:[]
    check(s?.key===points[n]&&s.basis===level.basis&&s.charge===ref.charge&&s.multiplicity===1&&s.electrons===ref.electrons&&
      sameOrder(s.active,n?ref.atoms:all)&&sameOrder(s.ghost,ghost)&&
      s.converged===true&&positive(s.cycles)&&s.cycles<=v.max_cycle&&Number.isFinite(s.energy_eh)&&s.energy_eh<0&&s.energy_eh> -100000&&
      positive(s.basis_functions)&&((n===1||n===2)||s.basis_functions===functions))
  }
  check(list[1].basis_functions+list[2].basis_functions===functions)
  const [ab,a,b,ag,bg]=list.map(s=>s.energy_eh)
  const raw=ab-a-b,cp=ab-ag-bg
  const energy={raw,cp,bsse:cp-raw}
  checkEnergies(level,energy)
  return energy
}

export function verifyBasisSettings(v) {
  check(v?.medium==='gas'&&v.unit==='Angstrom'&&v.reference==='RKS'&&v.method==='PBE0'&&
    v.basis===bases.join(' / ')&&sameOrder(v.bases,bases)&&
    v.grid_level===3&&v.scf_count===10&&v.conv_tol===1e-10&&v.max_cycle===80&&
    v.density_fitting===false&&v.pyscf_version==='2.15.0'&&v.threads===1&&v.max_memory_mb===1024&&
    v.timeout_seconds===5400&&close(v.eh_to_kj_mol,kjMolPerEh,1e-9)&&
    Array.isArray(v.limitations)&&v.limitations.every(x=>typeof x==='string'))
}

export function verifyBasisNumbers(v) {
  check(versions.includes(v.producer_version)&&v.versions?.pyscf===v.pyscf_version&&
    typeof v.created_at==='string'&&Number.isFinite(Date.parse(v.created_at))&&
    Array.isArray(v.levels)&&v.levels.length===2&&v.delta)
  const [svp,tzvp]=v.levels.map((l,i)=>verifyLevel(v,l,i))
  check(v.levels[1].points.every((s,i)=>s.basis_functions>v.levels[0].points[i].basis_functions))
  checkEnergies(v.delta,{raw:tzvp.raw-svp.raw,cp:tzvp.cp-svp.cp,bsse:tzvp.bsse-svp.bsse})
  check(v.svp_cp_kj_mol===v.levels[0].cp_kj_mol&&v.tzvp_cp_kj_mol===v.levels[1].cp_kj_mol&&
    v.delta_cp_kj_mol===v.delta.cp_kj_mol)
}

export async function verifyLiBasis(p,v,run) {
  const groups=liCpGroups(p),s=p.systems[0],st=p.structures[0]
  verifyBasisSettings(v)
  check(groups&&v?.project_id===p.id&&v.plan_id===liCpId&&v.system_id==='s1'&&
    v.name===s.name&&v.xyz===s.text&&v.atom_count===st.atoms.length&&v.charge===1&&v.multiplicity===1&&
    v.electrons===groups[1].electrons+2&&sameReferences(v.cp_fragments,groups)&&
    typeof v.preview_id==='string'&&/^[\w-]{32}$/.test(v.preview_id)&&positive(v.expires_in)&&v.expires_in<=600&&
    sha(v.parent_input_sha256)&&sha(v.input_sha256)&&v.parent_input_sha256!==v.input_sha256&&
    v.parent_input_sha256===fileHash(p,'inputs/'+liCpId+'/s1-pyscf-job.json','plan')&&
    v.source_sha256===fileHash(p,'structures/s1/s1-original.xyz','structure')&&
    v.geometry_sha256===fileHash(p,'structures/s1/s1.xyz','structure')&&
    v.source_sha256===await digest(v.xyz)&&v.geometry_sha256===await digest(st.xyz))
  if(!run) {
    check(typeof v.available==='boolean'&&typeof v.detail==='string'&&!v.levels&&!v.delta&&!v.run_id)
    return
  }
  const saved=history(p,run,task)
  check(fields.every(k=>v[k]===saved[k]))
  verifyBasisNumbers(v)
}

const why='固定 PBE0 可单独考察基组的影响。def2-SVP 用极化双 ζ 基组，适合先算。def2-TZVP 增至极化三 ζ，描述价电子更灵活，计算也更费时。'
const limits='两档都没有额外弥散函数或色散修正。差值反映此构型对基组的敏感性，不能证明基组已收敛。气相固定几何电子能不含形变、热或溶剂效应，不能当作溶液结合自由能。'
export const liBasisReason=`<small>还可在「计算与导入」单独选「换基组复算」。${why}</small>`

export function liBasisEntry(p) {
  if(!liCpGroups(p)) return ''
  return `<div class="lb-entry">
    <div class="row between wrap"><strong>换基组后，相互作用能差多少？</strong>
      ${btn('li_basisOpen','换基组复算','layers','outline','aria-haspopup="dialog"')}</div>
    <small>def2-SVP 与 def2-TZVP 各算 5 次 SCF，单独授权。无需先跑上面的任务，不生成差分密度。可先下载输入。</small>
  </div>`
}

const date=t=>Number.isFinite(Date.parse(t))?new Date(t).toLocaleString('zh-CN'):'时间待核'
export function liBasisHistory(p) {
  const runs=p.li_basis_runs
  if(!runs?.length||p.selected_plan_id!==liCpId) return ''
  const row=(r,i)=>`<div class="row between wrap lb-record">
    <div><strong>第 ${i+1} 批 · ${esc(p.systems[0].name)}</strong>
      <small>${date(r.created_at)}　·　${esc(r.run_id)}</small></div>
    ${btn('li_basisView','核对两档结果','layers','outline',`data-i="${i}" aria-label="核对第 ${i+1} 批两档结果" aria-haspopup="dialog"`)}
  </div>`
  return `<section class="pane" id="lb-history">
    <h2>Li⁺ 换基组复算</h2>
    <p>同一批 RKS PBE0 的 def2-SVP 与 def2-TZVP。打开时复核原始文件，可下载两档结果与 10 次 SCF 明细。</p>
    ${row(runs.at(-1),runs.length-1)}
    ${runs.length>1?`<details><summary>此前批次（${runs.length-1}）</summary>${runs.slice(0,-1).map(row).reverse().join('')}</details>`:''}
  </section>`
}

function system(v) {
  return `<div class="lb-name"><strong>${esc(v.name)}</strong><small>气相 · ${v.atom_count} 原子 · ${v.electrons} 电子 · 总电荷 +1 · 单重态</small></div>`
}
function source(v) {
  return `<details class="li-files">
    <summary>原始 XYZ（Å）、计算设置与来源摘要</summary>
    <pre tabindex="0" aria-label="输入 XYZ 坐标">${esc(v.xyz)}</pre>
    <p>RKS PBE0 · 积分网格 3 级 · 不做密度拟合。每次 SCF 最多 80 轮，能量收敛阈值 10⁻¹⁰ Eh。</p>
    <small>原始坐标 SHA-256　${v.source_sha256}</small><small>准备结构 SHA-256　${v.geometry_sha256}</small>
    <small>原方案输入 SHA-256　${v.parent_input_sha256}</small><small>本批输入 SHA-256　${v.input_sha256}</small>
  </details>`
}
function caveats(v) {
  return `<details><summary>为何换基组 · 适用范围与方法出处</summary>
    <p>闭壳层单重态采用限制性 Kohn–Sham（RKS）。PBE0 含 25% 精确交换，可减轻电子过度离域。反平衡法（CP）让两片段都用整簇基组，减少互借基函数产生的基组重叠误差（BSSE）。</p>
    ${v.limitations.length?`<ul>${v.limitations.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:`<p>${why}</p><p>${limits}</p>`}
    <small>def2 基组 DOI 10.1039/B508541A · 反平衡法 DOI 10.1080/00268977000101561。仅供核对方法，不作为本体系的近期文献证据。</small>
  </details>`
}
export function basisPreview(v,p) {
  const setup=v.available?'已指定本机程序，授权后核对版本和输入。':'当前不能运行，仍可下载输入。请核对本机 PySCF 环境与项目配额。'
  return `<div class="stack" id="lb-preview">
    ${system(v)}
    <div>${groupPair(p,v.cp_fragments)}
      <small>编号从 1 起。保持原坐标、电子态、分片与积分网格不变。B 作为一个整体。</small></div>
    <section class="lb-brief"><strong>RKS PBE0 · def2-SVP（双 ζ）与 def2-TZVP（三 ζ）</strong>
      <p>两档各 5 次 SCF。分别算整簇、A、B，再让 A 和 B 各借用另一方的基函数算一次。10 次独立重算，不复用旧能量或生成差分场。</p>
      <small>三 ζ 给价电子更多描述空间，计算成本更高。两档只比较此几何下的基组敏感性，不能据此认定基组收敛或推断溶液结合自由能。</small>
    </section>
    <div><strong>PySCF 2.15.0 · 1 线程 · 整批最长 90 分钟</strong>
      <p>工作内存设置 1024 MB。小簇可能需数秒至数分钟，大簇可能需数十分钟或超时。运行中可请求取消。只有全部收敛并核验通过才保存对照。</p>
      <small>${setup}</small>
      ${v.detail?`<details class="lb-engine"><summary>${v.available?'本机环境说明':'查看原因与配置'}</summary><small>${esc(v.detail)}</small></details>`:''}</div>
    ${source(v)}${caveats(v)}
    ${v.available?`<label class="check"><input type="checkbox" id="lb-fragments" autocomplete="off">
      我已核实原子编号和分片。A 为 Li⁺，B 为中性闭壳层配体整体，两者均为单重态，未切断共价键。</label>
    <label class="check"><input type="checkbox" id="lb-consent" autocomplete="off">
      同意本机 PySCF 使用 CPU 顺序执行本次 10 个单点并保存结果。</label>`:''}
    <div class="lb-footer"><small>输入包含坐标和计算参数，分享前请核对权限。</small>
      <div class="row wrap between">${btn('li_basisSave','下载输入 ZIP','download','outline','data-format="inputs"')}
      ${v.available?btn('li_basisRun','运行两档复算','play','primary','disabled'):btn('close','关闭','','outline')}</div>
    </div>
  </div>`
}

const signed=(x,full=false)=>x===0?'0':(x>0?'+':'')+(full?String(x):Number(x.toPrecision(6)).toString())
const columns=[...bases,'TZVP − SVP']
export function basisRows(v,full=false) {
  return metrics.map(([k,label])=>`<tr data-metric="${k}"><th scope="row">${label}</th>
    ${[...v.levels,v.delta].map((l,i)=>`<td data-label="${columns[i]}">${signed(l[k+'_kj_mol'],full)}</td>`).join('')}</tr>`).join('')
}
function pointTable(l) {
  return `<table class="lb-points"><caption>${l.basis} · 5 次 SCF 均收敛</caption>
    <thead><tr><th scope="col">单点</th><th scope="col">电子数</th><th scope="col">基函数数</th>
      <th scope="col">迭代轮数</th><th scope="col">电子能（Eh）</th></tr></thead>
    <tbody>${l.points.map((s,i)=>`<tr><th scope="row">${labels[i]}</th><td data-label="电子数">${s.electrons}</td>
      <td data-label="基函数数">${s.basis_functions}</td><td data-label="迭代轮数">${s.cycles}</td>
      <td data-label="电子能（Eh）">${s.energy_eh}</td></tr>`).join('')}</tbody>
  </table>`
}
export function basisComparison(v,atoms) {
  const delta=v.delta.cp_kj_mol
  const [small,large]=v.levels.map(l=>l.points[0].basis_functions)
  const comparison=delta===0?'两档 CP 值相同':`def2-TZVP 的 CP 值${delta<0?'更低':'更高'}`
  return `<section class="lb-brief">
      <div class="row between wrap"><strong>反平衡（CP）相互作用能变化</strong><b id="lb-delta">${signed(delta)} kJ/mol</b></div>
      <p>${comparison}。差值取 def2-TZVP 减 def2-SVP。固定几何与 PBE0，整簇基函数从 ${small} 个增加到 ${large} 个。</p>
    </section>
    <div><div class="row wrap between">
      <strong id="lb-unit">相互作用能与校正量 · kJ/mol</strong>
      <label class="check"><input id="lb-full" type="checkbox" autocomplete="off">显示未舍入值</label>
    </div>
    <table aria-labelledby="lb-unit" id="lb-table">
      <thead><tr><th scope="col">读数</th>${columns.map(name=>`<th scope="col">${name}</th>`).join('')}</tr></thead>
      <tbody>${basisRows(v)}</tbody></table>
    <small>CP = 未校正 + BSSE 校正量。按未舍入电子能换算，默认显示至多 6 位有效数字。负相互作用能表示整簇能量低于相应片段之和。</small></div>
    <details id="lb-scf"><summary>核对 10 次 SCF · 电子数、基函数、收敛与电子能</summary>
      ${fragmentCards(atoms,v.cp_fragments)}
      <p>AB 与 A 的电荷为 +1，B 为 0。两次虚中心计算只借用对方的基函数，不增加电子或核电荷。</p>
      <p>每档独立计算。未校正 = E(AB) − E(A) − E(B)。CP = E(AB) − E(A 借 B) − E(B 借 A)。BSSE 校正量 = CP − 未校正。</p>
      ${v.levels.map(l=>`${pointTable(l)}
        <small>${l.basis} · 未校正 ${l.raw_eh} Eh · CP ${l.cp_eh} Eh · BSSE 校正量 ${l.bsse_eh} Eh</small>`).join('')}
      <p>CP 差值为 ${signed(v.delta.cp_eh,true)} Eh。用 1 Eh = ${v.eh_to_kj_mol} kJ/mol 换算，得到 ${signed(delta,true)} kJ/mol。</p>
      <small>只比较同一批的相互作用能和校正量。不跨基组相减整簇总能来求结合能。</small>
    </details>`
}

export function basisViewer(v,p) {
  return `<div class="stack" id="lb-view">
    ${system(v)}
    ${basisComparison(v,p.structures[0].atoms)}
    ${source(v)}${caveats(v)}
    <small>${limits}</small>
    <div class="lb-footer"><small>MolWeave ${esc(v.producer_version)} · PySCF ${esc(v.pyscf_version)} · ${date(v.created_at)} · ${esc(v.run_id)}</small>
      <div class="row wrap between"><small>含坐标、参数及反平衡数值表，请先核对分享权限。<br>收件人可在「体系与机理 → 复核换基组结果」查看 Li–O 距离并导图。</small>
        ${btn('li_basisSave','下载结果 ZIP','download','primary','data-format="download"')}</div>
    </div>
  </div>`
}

export function liBasisController(options) {
  return fieldController(options,{
    task,prefix:'lb',title:'Li⁺ 换基组复算',example:'单水合锂',
    reading:'正在核对本批两档基组与原始记录…',
    progress:'气相 RKS PBE0',calculating:'两档基组顺序执行共 10 次 SCF',
    budget:'整批最长 90 分钟',confirmFragments:true,
    done:'两档结果已独立保存，点「核对两档结果」查看 CP 校正和差值。',
    verify:verifyLiBasis,preview:basisPreview,viewer:basisViewer,
    connect(c,ready) {
      c.root.querySelector('#lb-full').onchange=e=>{
        if(ready(c)) c.root.querySelector('#lb-table tbody').innerHTML=basisRows(c.view,e.target.checked)
      }
    }
  })
}
