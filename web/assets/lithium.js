import { btn, esc, warnings } from './ui.js'

export const lithiumPlan='li-pbe0-svp'
const setup='<p>请在独立环境安装 PySCF 2.15.0，将 <code>MOLWEAVE_PYSCF_PYTHON</code> 设为该环境 Python 的绝对路径，再重启工作台。当前仍可预览、下载任务 JSON 和报告。</p>'
const boundary='仅检验同一构型的电子自洽。不能将 xTB 和 PBE0 总能直接相减，也不能据此判定配位数、结构稳定性、结合自由能或动力学。'
const digest=s=>typeof s==='string'&&/^[0-9a-f]{64}$/.test(s)
const evidence=`<section class="pane"><h2>如何复核</h2>
  <p>先核对 Li 周围的氧和配体完整性，再核对 +1 电荷与闭壳层假设。若采用松弛构型，原始 XYZ 摘要应与来源项目的 relaxed.xyz 一致。</p>
  <p>未加额外色散校正或弥散函数。基组与积分格点会影响小能差，SCF 阈值不能代表物理精度。</p>
  <details><summary>方法出处 · 点击 DOI 联网</summary><p>不计作本体系的近两年严格文献。</p>
  <p>PBE0　<a target="_blank" rel="noreferrer noopener" href="https://doi.org/10.1063/1.478522">10.1063/1.478522 ↗</a></p>
  <p>def2 基组　<a target="_blank" rel="noreferrer noopener" href="https://doi.org/10.1039/B508541A">10.1039/B508541A ↗</a></p></details>
  </section>`

// Old projects need no migration. This hint can only open an editable draft.
// Actual eligibility is always recomputed by the server on the new geometry.
export function lithiumDraft(p) {
  if(p.selected_plan_id!=='xtb-gfn2'||p.systems.length!==1) return false
  if(p.plans.some(x=>x.id===lithiumPlan)) return true
  const s=p.systems[0],a=p.structures[0]?.atoms||[]
  return !p.li_pbe0_reason&&s.format==='xyz'&&s.charge===1&&s.multiplicity===1&&!s.fragments?.length&&
    a.length<=24&&a.filter(x=>x.element==='Li').length===1&&a.some(x=>x.element==='O')&&
    a.every(x=>['Li','H','C','O'].includes(x.element))
}
export function lithiumNext(p) {
  if(!lithiumDraft(p)) return ''
  return `<div class="demo">
    <strong>用 PySCF 独立复算</strong>
    <p>可用原始坐标另建项目，或先做 xTB 松弛，在收敛记录下带入新构型。新项目将检查单锂含氧簇的 PBE0/def2-SVP 准入条件，需另行授权。</p>
    <div class="row wrap">${btn('liFork','从原始构型新建草稿','plus','outline')}</div>
  </div>`
}

export function lithiumPanel(boot) {
  const ready=boot.capabilities.pyscf?.available===true
  return `<div class="engine stack">
    <strong>PySCF · ${ready?'已配置本机解释器':'尚未配置'}</strong>
    <p>气相整簇单点 · RKS · 1 线程 · 最长 300 秒。预览不会启动引擎。</p>
    ${ready?'':setup}
    <div class="row wrap">${btn('liPreview','核对构型与计算预算','eye','primary')}</div>
  </div>`
}

export const lithiumEvidence=()=>evidence

export function lithiumPreview(p,v) {
  const sys=p.systems[0]
  const file=path=>p.files.find(f=>f.path===path)?.sha256
  const atoms=p.structures[0]?.atoms||[]
  const electrons=atoms.reduce((n,a)=>n+({Li:3,C:6,H:1,O:8})[a.element],-1)
  if(v.project_id!==p.id||v.plan_id!==lithiumPlan||v.plan_id!==p.selected_plan_id||v.system_id!=='s1'||
    v.name!==sys.name||v.xyz!==sys.text||v.charge!==1||v.multiplicity!==1||v.charge!==sys.charge||
    v.multiplicity!==sys.multiplicity||v.atom_count!==atoms.length||v.electrons!==electrons||
    v.medium!=='gas'||v.density_fitting!==false||v.method!=='PBE0'||v.basis!=='def2-SVP'||v.reference!=='RKS'||v.grid_level!==3||
    v.conv_tol!==1e-10||v.max_cycle!==80||v.threads!==1||v.timeout!==300||
    ![v.geometry_sha256,v.source_sha256,v.input_sha256].every(digest)||
    v.source_sha256!==file('structures/s1/s1-original.xyz')||v.geometry_sha256!==file('structures/s1/s1.xyz')||
    v.input_sha256!==file('inputs/'+lithiumPlan+'/s1-pyscf-job.json')||!v.preview_id) {
    throw Error('当前项目的构型或任务与预览不符，请核对后重新预览。')
  }
  return `<div class="demo">
    <strong>${esc(v.name)} · ${v.atom_count} 原子 · ${electrons} 电子</strong>
    <p>总电荷 +1 · 单重态 · 闭壳层 RKS · 气相 · 无分片</p>
    <p>固定输入坐标 · PBE0/def2-SVP · 积分网格 level 3</p>
    <p>SCF 阈值 10⁻¹⁰ · 最多 80 轮 · 1 线程 · 最长 300 秒</p>
    <details class="li-files"><summary>原始坐标（Å）与 SHA-256</summary>
      <pre>${esc(v.xyz)}</pre><small>原始 XYZ　${v.source_sha256}</small>
      <small>准备结构　${v.geometry_sha256}</small><small>任务 JSON　${v.input_sha256}</small>
    </details>
  </div>
  <p>${boundary}</p>${warnings(v.warnings)}
  ${v.ready===true?'':setup}`
}

export function lithiumReport(p,r,download) {
  if(r.plan_id!==lithiumPlan) return ''
  const files=p.files.filter(f=>f.run_id===r.run_id&&f.path.startsWith('results/'+r.run_id+'/output/'))
  const ok=r.status==='success'
  return `<div class="demo">
    ${ok?`<strong>气相 RKS · 电子自洽收敛</strong>
      <p>PySCF ${esc(r.versions.pyscf)} · ${esc(r.scf_steps)} / 80 轮 · level 3 共 ${esc(r.grid_points)} 个积分点</p>
      <small>${esc(r.steps[0].basis_functions)} 个基函数 · Tr[DS] = ${esc(r.electron_integral.toPrecision(8))} · 预期 ${esc(r.steps[0].electrons)} 个电子</small>
      <p>${boundary}</p>
      <small>本次运行 ${esc(r.run_id)}。如来自轨迹原帧，可从历史项目重新打开原 xTB 批次，进入「原帧与 PBE0 对照」手动匹配。</small>`:'<p>本轮没有可比较的单点能。请检查诊断和电子态后再重新预览。</p>'}
    <details class="li-files"><summary>核对任务与原始输出</summary>
      ${ok?`<small>原始 XYZ　${esc(r.source_sha256)}</small><small>准备结构　${esc(r.geometry_sha256)}</small>`:''}
      <small>任务 JSON　${esc(r.input_sha256)}</small>
      ${files.map(f=>download(f)).join('')}
    </details>
  </div>`
}
