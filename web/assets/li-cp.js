// The server checks the chemical scope. Here we verify the two declared
// references against the active project, including the original atom order.
import { btn, esc, warnings } from './ui.js'

export const liCpId='li-cp-pbe0-svp'
export const liCpDirection='气相固定几何相互作用能、BSSE 与差分电子密度'
export const liCpFormula='Δρ = ρ 整簇 − ρ Li⁺ − ρ 其余全部（全簇基组）'
export const liCpCaution='仅表示相对 Li⁺ 和其余全部原子这一对参考片段的局部增减，不能据此判定键级、转移电荷量或迁移路径。'
const limitation='只比较给定几何的电子能。未计形变、热力学和溶剂效应，不能用于判定结合自由能、去溶剂化代价、迁移势垒或离子输运。'
const setup='<p>请将 <code>MOLWEAVE_PYSCF_PYTHON</code> 设为装有 PySCF 2.15.0 的本机解释器绝对路径并重启。当前可以核对分片和下载输入。</p>'
const basis='RKS · PBE0 / def2-SVP · 3 级积分网格'
const budget='5 次 SCF · 1 线程 · 整批最长 600 秒'
const gas=s=>['','气相','真空','无','无溶剂','gas','vacuum','gas phase','none'].includes((s??'').trim().toLowerCase())
const charges={H:1,C:6,O:8,Li:3}
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const digest=s=>typeof s==='string'&&/^[0-9a-f]{64}$/.test(s)
const selected=p=>p.plans.find(plan=>plan.id===p.selected_plan_id)

function geometry(p) {
  if(p.systems?.length!==1||p.structures?.length!==1||!gas(p.solvent)||p.solvent_model) return
  const [s]=p.systems,[st]=p.structures,a=st.atoms
  if(!['primary','complex'].includes(s.role)||[s,st].some(x=>x.id!=='s1'||x.format!=='xyz'||
    x.charge!==1||x.multiplicity!==1||x.fragments?.length||x.periodic||x.cell?.length||x.pbc?.some(Boolean))||
    !Array.isArray(a)||a.length<4||a.length>24||a.filter(x=>x.element==='Li').length!==1||
    !a.some(x=>x.element==='O')||!a.some(x=>x.element==='H')||a.some(x=>!Object.hasOwn(charges,x.element)||
      ![x.x,x.y,x.z].every(Number.isFinite))) return
  const electrons=a.reduce((n,x)=>n+charges[x.element],-1)
  if(electrons>80||electrons%2) return
  const li=a.findIndex(x=>x.element==='Li')+1
  return {electrons,li,rest:a.map((_,i)=>i+1).filter(x=>x!==li)}
}
export function liCpGroups(p,plan=selected(p)) {
  if(plan?.id!==liCpId||plan.task!=='pyscf-li-cp'||!plan.ready||plan.solvent_model||
    plan.method!=='PBE0'||plan.basis!=='def2-SVP'||!same(plan.engines,['pyscf'])) return
  const g=geometry(p)
  if(!g) return
  const groups=[
    {label:'Li⁺',atoms:[g.li],charge:1,multiplicity:1,electrons:2},
    {label:'其余全部',atoms:g.rest,charge:0,multiplicity:1,electrons:g.electrons-2}
  ]
  if(sameReferences(plan.cp_fragments,groups)) return groups
}
export function sameReferences(g,expected) {
  return Boolean(expected&&Array.isArray(g)&&g.length===2&&expected.every((v,i)=>
    g[i]&&same(g[i].atoms,v.atoms)&&['label','charge','multiplicity','electrons'].every(k=>g[i][k]===v[k])))
}
export const liCpDraft=p=>Boolean(['li-pbe0-svp','xtb-gfn2'].includes(p.selected_plan_id)&&
  !p.li_cp_reason&&geometry(p))
export function liCpNext(p) {
  if(!liCpDraft(p)) return ''
  return `<div class="li-next">${btn('liCpFork','另算 Li⁺ 相互作用能与差分密度','plus','text')}
    <small>从原始 XYZ 新建独立草稿，重新检查两片段条件。保留本项目，不继承结果或授权。</small></div>`
}

export function groupPair(p,groups) {
  return fragmentCards(p.structures[0].atoms,groups)
}
export function fragmentCards(a,groups) {
  return `<div class="cp-groups">${groups.map((g,i)=>`<div>
    <strong>${i?'B':'A'}　${g.label}</strong>
    <small>电荷 ${i?'0':'+1'} · 多重度 1 · ${g.electrons} 电子</small>
    <span>${g.atoms.map(j=>a[j-1].element+j).join('  ')}</span>
  </div>`).join('')}</div>`
}
export function liCpPanel(p,boot) {
  const available=boot.capabilities.pyscf?.available===true,groups=liCpGroups(p)
  if(!groups) return '<p>请检查单锂簇、电荷、多重度和原子顺序，再生成相互作用能方案。</p>'
  return `<div class="engine stack">
    <strong>PySCF · ${available?'已配置本机解释器':'尚未配置'}</strong>
    <p>${budget}。预览不启动计算。</p>
    ${available?'':setup}
    <div class="row wrap">${btn('liCpPreview','核对两片段与计算预算','eye','primary','aria-haspopup="dialog"')}</div>
  </div>`
}
export function liCpTheory(p) {
  const groups=liCpGroups(p)
  if(!groups) return ''
  return `<section class="pane cp-theory">
    <h2>比较 Li⁺ 与整个配体</h2>
    ${groupPair(p,groups)}
    <p>整簇、两个片段各算一次，再给两个片段补上另一方的虚基函数各算一次。反平衡校正（CP）用于估计基组重叠误差（BSSE）。</p>
    <small>所有配体合为一组，保留组内相互作用。${limitation}</small>
    <details><summary>差分场与方法局限</summary>
      <p>${liCpFormula}。坐标和基组固定，先对密度矩阵作差，再在 65³ 网格上采样。</p>
      <p>${liCpCaution}def2-SVP 缺弥散函数，未额外加入色散校正。CP 不保证基组完备。</p>
    </details>
    <details><summary>方法出处 · 点击 DOI 联网</summary>
      <small>仅供核对方法来源，不计入近两年严格文献。</small>
      ${[['反平衡校正','10.1080/00268977000101561'],['PBE0','10.1063/1.478522'],['def2 基组','10.1039/B508541A']]
        .map(([title,doi])=>`<p>${title}　<a target="_blank" rel="noreferrer noopener" href="https://doi.org/${doi}">${doi} ↗</a></p>`).join('')}
    </details></section>`
}
export function fileHash(p,path,scope) {
  const matches=p.files.filter(f=>f.path===path&&f.scope===scope&&f.system_id==='s1'&&!f.run_id)
  return matches.length===1?matches[0].sha256:null
}
export function liCpPreview(p,v) {
  const groups=liCpGroups(p),s=p.systems[0]
  if(!v||!groups||!sameReferences(v.cp_fragments,groups)||v.project_id!==p.id||v.plan_id!==liCpId||
    v.system_id!=='s1'||v.name!==s.name||v.xyz!==s.text||v.charge!==1||v.multiplicity!==1||
    v.atom_count!==p.structures[0].atoms.length||v.electrons!==groups[1].electrons+2||
    v.method!=='PBE0'||v.basis!=='def2-SVP'||v.medium!=='gas'||v.reference!=='RKS'||v.grid_level!==3||
    v.density_fitting!==false||v.scf_count!==5||v.conv_tol!==1e-10||v.max_cycle!==80||
    v.threads!==1||v.timeout!==600||typeof v.ready!=='boolean'||typeof v.preview_id!=='string'||!v.preview_id||
    ![v.source_sha256,v.geometry_sha256,v.input_sha256].every(digest)||
    v.source_sha256!==fileHash(p,'structures/s1/s1-original.xyz','structure')||
    v.geometry_sha256!==fileHash(p,'structures/s1/s1.xyz','structure')||
    v.input_sha256!==fileHash(p,'inputs/'+liCpId+'/s1-pyscf-job.json','plan'))
    throw Error('分片、构型或任务与当前项目不一致，请核对输入并重新预览。')
  return `<div class="stack">
    <div class="cp-overview">
      <strong>${esc(v.name)} · ${v.atom_count} 原子 · ${v.electrons} 电子</strong>
      <small>气相固定几何 · 总电荷 +1 · 单重态</small>
      ${groupPair(p,groups)}
      <small>编号从 1 起。B 含除锂以外的原子，保留组内相互作用，不分解为逐个配体的解离能。</small>
    </div>
    <div><strong>${budget}</strong>
      <p>${basis}。SCF 阈值 10⁻¹⁰，每步最多 80 轮。</p>
      <p>计算整簇 AB、片段 A 和 B 各自的单点，以及两次带虚基函数的片段单点。输出原始和 CP 校正相互作用能、校正量及全簇基组 65³ 差分密度。</p></div>
    <details class="li-files"><summary>原始坐标（Å）与任务摘要</summary>
      <pre>${esc(v.xyz)}</pre><small>原始 XYZ　${v.source_sha256}</small>
      <small>准备结构　${v.geometry_sha256}</small><small>任务 JSON　${v.input_sha256}</small>
    </details>
    <small>${limitation}</small>
    ${warnings(v.warnings)}
    ${v.ready?`<label class="check"><input type="checkbox" autocomplete="off" id="li-cp-fragments">我已核对坐标和分片。A 为 Li⁺（+1，1），B 为其余全部原子组成的中性闭壳层配体集合（0，1），未切断共价键。</label>
      <label class="check"><input type="checkbox" autocomplete="off" id="consent">我同意本次调用本机 PySCF 使用 CPU 计算上述五个单点和差分场，并保存结果。</label>
      <div class="row end">${btn('close','取消','','outline')}${btn('confirm','运行一次','play','primary','disabled')}</div>`:setup}
  </div>`
}

const names=['AB 整簇','A　Li⁺','A　Li⁺','B　其余全部','B　其余全部']
const labels=['system','fragment_1','ghost_1','fragment_2','ghost_2']
const unit=4.3597447222060e-18*6.02214076e23/1000
const close=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<1e-7

// Cross-check the five printed energies in addition to the server replay.
export function validLiCp(p,r) {
  const groups=liCpGroups(p)
  if(!groups||!sameReferences(r?.cp_fragments,groups)||r.plan_id!==liCpId||r.system_id!=='s1'||
    r.engine!=='pyscf'||r.source!=='pyscf'||r.status!=='success'||r.comparison||r.method!=='PBE0'||
    r.basis!=='def2-SVP'||r.grid_level!==3||!r.run_id||p.results.filter(x=>x.run_id===r.run_id).length!==1||
    !digest(r.input_sha256)||r.input_sha256!==fileHash(p,'inputs/'+liCpId+'/s1-pyscf-job.json','plan')||
    !r.density_difference||r.density_difference.fragment_count!==2||r.density_difference.grid!==65||
    !Number.isFinite(r.density_difference.trace_delta)||Math.abs(r.density_difference.trace_delta)>=1e-7||
    !Array.isArray(r.steps)||r.steps.length!==5||r.energy_eh!==r.steps[0]?.energy_eh||!close(r.eh_to_kj_mol,unit)) return false
  const all={atoms:p.structures[0].atoms.map((_,i)=>i+1),electrons:groups[1].electrons+2,charge:1}
  for(const [i,s] of r.steps.entries()) {
    const group=i===0?all:groups[i<=2?0:1]
    if(!s||s.label!==labels[i]||!Number.isFinite(s.energy_eh)||s.converged!==true||
      s.charge!==group.charge||s.multiplicity!==1||s.electrons!==group.electrons||
      s.ghost_basis!==(i===2||i===4)||!same(s.active,group.atoms)) return false
  }
  const [ab,a,ag,b,bg]=r.steps.map(x=>x.energy_eh)
  const raw=(ab-(a+b))*r.eh_to_kj_mol,cp=(ab-(ag+bg))*r.eh_to_kj_mol
  return close(raw,r.interaction_kj_mol)&&close(cp,r.interaction_cp_kj_mol)&&close(cp-raw,r.bsse_kj_mol)
}
const signed=x=>x===0?'0':(x>0?'+':'')+Number(x.toPrecision(7))
export function liCpReport(p,r,download) {
  if(r.plan_id!==liCpId) return ''
  if(!validLiCp(p,r)) return '<p>本次没有完整可核对的五个单点和差分场。请检查输入和任务提示，再重新预览。</p>'
  const value=(title,x)=>`<div><span>${title}</span><b title="${x} kJ/mol">${signed(x)}</b></div>`
  const files=p.files.filter(f=>f.run_id===r.run_id&&f.system_id==='s1'&&f.path.startsWith('results/'+r.run_id+'/output/'))
  const link=(suffix,title)=>download(files.find(f=>f.path.endsWith('/s1-pyscf'+suffix)),title)
  return `<div class="cp-result">
    <div class="row wrap between"><strong>Li⁺ 与其余全部 · 固定几何</strong><small>kJ/mol</small></div>
    ${value('CP 校正后',r.interaction_cp_kj_mol)}
    ${value('未校正',r.interaction_kj_mol)}
    ${value('校正量（CP − 未校正）',r.bsse_kj_mol)}
    <small>负值表示同一几何下整簇的电子能低于相应片段之和。${limitation}</small>
    <details class="li-files"><summary>核对 5 次 SCF 与换算</summary>
      <div class="diff-table" tabindex="0" role="region" aria-label="原始单点能">
        <table><thead><tr><th scope="col">单点</th><th scope="col">基组范围</th><th scope="col">电子数</th><th scope="col">能量（Eh）</th></tr></thead>
          <tbody>${r.steps.map((s,i)=>`<tr><th scope="row">${names[i]}</th><td>${i===0?'整簇':s.ghost_basis?'整簇 · 虚基':'自身'}</td><td>${s.electrons}</td><td>${s.energy_eh}</td></tr>`).join('')}</tbody>
        </table>
      </div>
      <p>整簇和 A 的电荷均为 +1，B 为 0，均为单重态。五次 SCF 均已收敛。</p>
      <p>ΔE = E(AB) − E(A) − E(B)。未校正采用各自基组，CP 采用整簇基组，另一方只保留基函数。1 Eh = ${r.eh_to_kj_mol} kJ/mol。</p>
      <small>未舍入值（kJ/mol）　未校正 ${r.interaction_kj_mol}，CP ${r.interaction_cp_kj_mol}，校正量 ${r.bsse_kj_mol}。</small>
      <small>Tr(ΔDS) = ${r.density_difference.trace_delta} e。每步 Tr(DS) 与残差见矩阵记录。</small>
      ${link('-job.json','任务 JSON')}${link('.out','计算日志')}${link('-result.json','结果 JSON')}${link('-difference.json','矩阵记录 JSON')}
    </details>
  </div>`
}
