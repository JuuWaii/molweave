// An explicit complex + two references. The local service decides chemical
// eligibility. This view checks that the project, preview and five SCFs agree.
import {btn,esc,warnings} from './ui.js'
import {fileHash,sameReferences} from './li-cp.js'
import {sha} from './precision.js'

export const neutralCpId='neutral-cp-pbe0-svp'
export const neutralDirection='双中性片段气相固定几何相互作用能与反平衡校正'
const inputPath='inputs/'+neutralCpId+'/s1-pyscf-job.json'
const ids=['s1','s2','s3'],charges={H:1,C:6,O:8}
const budget='5 次独立 SCF · 1 线程 · 合计最长 600 秒'
const setup='<p>可先查看并下载方案输入。运行需配置 <code>MOLWEAVE_PYSCF_PYTHON</code>，指向装有 PySCF 2.15.0 的本机解释器，重启后重新预览。</p>'
const limits='未优化结构，未加显式色散校正、溶剂或热修正。不能据此判定氢键、解离能、结合自由能、反应势垒或基组极限。'
const equation='未校正 = E(AB) − E(A) − E(B)。反平衡（CP）仍用同一个 AB，改减两个带对方虚基函数的片段能量。'
const invalid='请在「搭建双片段」中核对两份中性单重态单体。组合与原位参照须保持坐标、编号次序和分组一致。'
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const fixed=x=>x?.method==='PBE0'&&x.basis==='def2-SVP'
const neutral=(s,i)=>s?.id===ids[i]&&s.format==='xyz'&&s.charge===0&&s.multiplicity===1&&
  !s.periodic&&!s.cell?.length&&!s.pbc?.some?.(Boolean)

export function neutralGroups(p) {
  const plan=p.plans.find(x=>x.id===p.selected_plan_id)
  if(p.direction!==neutralDirection||plan?.id!==neutralCpId||plan.task!=='pyscf-neutral-cp'||
    !plan.ready||!fixed(plan)||p.solvent||
    !same(plan.engines,['pyscf'])||!same(plan.system_ids,ids)||plan.solvent_model||p.solvent_model||
    p.systems.length!==3||p.structures.length!==3||!p.structures.every(neutral)||
    p.structures.some((s,i)=>s.original!==p.systems[i].text||s.role!==p.systems[i].role)||
    !p.systems.every((s,i)=>neutral(s,i)&&s.role===(i?'fragment':'complex'))) return
  const {atoms,fragments}=p.structures[0]
  if(!Array.isArray(atoms)||atoms.length>24||fragments?.length!==2||p.systems[0].fragments?.length!==2||
    !atoms.every(a=>a&&Object.hasOwn(charges,a.element)&&[a.x,a.y,a.z].every(Number.isFinite))) return
  const groups=[]
  for(const [i,label] of ['A','B'].entries()) {
    const g=fragments[i],ref=p.structures[i+1]
    if(!Array.isArray(g)||g.length<3||!same(p.systems[0].fragments[i],g)||ref.fragments?.length||
      p.systems[i+1].fragments?.length||ref.atoms?.length!==g.length||!g.every((j,k)=>
        Number.isInteger(j)&&atoms[j-1]&&['element','x','y','z'].every(f=>atoms[j-1][f]===ref.atoms[k]?.[f]))) return
    const electrons=g.reduce((n,j)=>n+charges[atoms[j-1].element],0)
    if(electrons%2||!g.some(j=>atoms[j-1].element==='H')) return
    groups.push({label,atoms:g,charge:0,multiplicity:1,electrons})
  }
  const formula=g=>g.atoms.map(j=>atoms[j-1].element).sort().join('')
  if(same(fragments.flat(),atoms.map((_,i)=>i+1))&&formula(groups[0])!==formula(groups[1])&&
    atoms.some(a=>a.element==='O')&&sameReferences(plan.cp_fragments,groups)) return groups
}

function cards(p,groups) {
  return `<div class="cp-groups neutral-groups">${groups.map((g,i)=>`<div>
    <strong>${g.label} · ${esc(p.structures[i+1].formula||p.systems[i+1].name)}</strong>
    <small>电荷 0 · 多重度 1 · ${g.electrons} 电子</small>
    <span>${g.atoms.map(n=>p.structures[0].atoms[n-1].element+n).join('  ')}</span>
  </div>`).join('')}</div>`
}
export function neutralCpPanel(p,boot) {
  if(!neutralGroups(p)) return warnings([invalid])
  const available=boot.capabilities.pyscf?.available===true
  return `<div class="engine stack">
    <strong>PySCF · ${available?'已配置本机解释器':'尚未配置'}</strong>
    <p>${budget}。预览不启动计算。</p>
    <div class="row wrap">${btn('neutralCpPreview','核对分片与计算预算','eye','primary','aria-haspopup="dialog"')}</div>
    ${available?'':setup}
  </div>`
}
export function neutralCpTheory(p) {
  const groups=neutralGroups(p)
  if(!groups) return ''
  return `<section class="pane cp-theory">
    <h2>固定构型，比较两种片段参照</h2>
    <small>按复合物从 1 编号。两片分别取自组合原位，均为中性闭壳层。</small>
    ${cards(p,groups)}
    <p>${equation}</p>
    <p>虚中心（ghost）只保留对方的基函数。校正量 = CP − 未校正，用来估计借用对方基组引起的偏差（BSSE）。</p>
    <details><summary>为什么用 PBE0 与 def2-SVP？</summary>
      <p>用含精确交换的杂化泛函和含极化函数的双 ζ 基组控制五次单点的成本，适合小体系教学对照。缺少弥散函数，弱相互作用对构型与基组很敏感。</p>
      <p>${limits}</p></details>
  </section>`
}

function boundFiles(p,v) {
  return [v.source_sha256,v.geometry_sha256,v.input_sha256].every(sha)&&
    v.source_sha256===fileHash(p,'structures/s1/s1-original.xyz','structure')&&
    v.input_sha256===fileHash(p,inputPath,'plan')&&
    Array.isArray(v.reference_sha256)&&v.reference_sha256.length===2&&
    v.reference_sha256.every((hash,i)=>{
      const id=ids[i+1]
      const matches=p.files.filter(f=>f.scope==='structure'&&f.system_id===id&&!f.run_id&&
        f.path===`structures/${id}/${id}-original.xyz`)
      return sha(hash)&&matches.length===1&&matches[0].sha256===hash
    })
}

export function neutralCpPreview(p,v) {
  const groups=neutralGroups(p),s=p.systems[0]
  if(!v||!groups||!sameReferences(v.cp_fragments,groups)||v.project_id!==p.id||v.plan_id!==neutralCpId||
    v.system_id!=='s1'||v.name!==s.name||v.xyz!==s.text||v.charge!==0||v.multiplicity!==1||
    v.atom_count!==p.structures[0].atoms.length||v.electrons!==groups[0].electrons+groups[1].electrons||
    !fixed(v)||v.medium!=='gas'||v.reference!=='RKS'||v.grid_level!==3||v.scf_count!==5||
    v.conv_tol!==1e-10||v.max_cycle!==80||v.threads!==1||v.timeout!==600||
    typeof v.ready!=='boolean'||!validTicket(v)||
    !boundFiles(p,v)||v.geometry_sha256!==fileHash(p,'structures/s1/s1.xyz','structure')||
    v.max_memory_mb!==512||v.density_fitting!==false||v.unit!=='Angstrom'||v.pyscf_version!=='2.15.0'||!sha(v.calculation_xyz_sha256))
    throw Error('片段、原位参照或计算参数与当前项目不符。请重开项目，再核对输入。')
  return `<div class="stack">
    <div class="cp-overview">
      <strong>${esc(v.name)} · ${v.atom_count} 原子 · ${v.electrons} 电子</strong>
      <small>气相固定几何 · 总电荷 0 · 多重度 1 · 按复合物从 1 编号</small>
      ${cards(p,groups)}
      <details class="li-files"><summary>复合物、两份原位参照（Å）与任务摘要</summary>
        ${p.systems.map(s=>`<small>${esc(s.name)}</small><pre tabindex="0">${esc(s.text)}</pre>`).join('')}
        <small>组合原件　${v.source_sha256}</small>
        <small>片段 A　${v.reference_sha256[0]}</small><small>片段 B　${v.reference_sha256[1]}</small>
        <small>准备结构　${v.geometry_sha256}</small>
        <small>计算 XYZ　${v.calculation_xyz_sha256}</small>
        <small>输入 JSON　${v.input_sha256}</small>
      </details>
    </div>
    <div><strong>${budget}</strong>
      <p>RKS · PBE0 / def2-SVP · 积分网格 3。SCF 阈值 10⁻¹⁰，每点最多 80 轮。PySCF 内存参数 512 MB，较大体系可能超时。</p>
      <p>复合物 AB 算一次，A、B 各算两次，分别用自身基组和含对方虚中心的整簇基组。</p></div>
    ${warnings(v.warnings?.length?v.warnings:[limits])}
    ${v.ready?`${groups.map(g=>`<label class="check"><input type="checkbox" id="neutral-confirm-${g.label.toLowerCase()}" autocomplete="off">我确认 ${g.label} 是独立完整的中性闭壳层分子（电荷 0，多重度 1），原位坐标与编号相符。</label>`).join('')}
      <label class="check"><input type="checkbox" id="consent" autocomplete="off">我同意本次调用本机 PySCF 计算这五个单点，并将结果保存到项目。</label>
      <div class="row end">${btn('close','取消','','outline')}${btn('confirm','运行一次','play','primary','disabled')}</div>`:setup}
  </div>`
}

const labels=['system','fragment_1','ghost_1','fragment_2','ghost_2']
const titles=['AB','A','A','B','B']
const range=['整簇','自身','加 B 虚基','自身','加 A 虚基']
const factor=4.3597447222060e-18*6.02214076e23/1000
const near=(x,y,tolerance)=>Number.isFinite(x)&&Number.isFinite(y)&&Math.abs(x-y)<=tolerance
const count=x=>Number.isSafeInteger(x)&&x>0
function output(p,r,name) {
  const path=`results/${r.run_id}/output/${name}`
  const match=p.files.filter(f=>f.run_id===r.run_id&&f.path===path&&f.system_id==='s1')
  return match.length===1?match[0]:null
}

// Only display a complete, single-run result. Recheck the signs and unit
// conversion on unrounded energies, not the rounded labels in the plot.
export function validNeutralCp(p,r) {
  const groups=neutralGroups(p)
  if(!groups||!sameReferences(r?.cp_fragments,groups)||r.plan_id!==neutralCpId||r.system_id!=='s1'||
    r.engine!=='pyscf'||r.source!=='pyscf'||r.status!=='success'||r.comparison||!fixed(r)||
    r.program_version!=='2.15.0'||r.density_difference||!r.run_id||
    p.results.filter(x=>x.run_id===r.run_id).length!==1||
    !boundFiles(p,r)||r.medium!=='gas'||r.threads!==1||r.grid_level!==3||r.reference!=='RKS'||
    r.geometry_sha256!==output(p,r,'geometry.xyz')?.sha256||!near(r.eh_to_kj_mol,factor,1e-7)||
    r.input_sha256!==output(p,r,'s1-pyscf-job.json')?.sha256||!sha(r.receipt_sha256)||
    r.receipt_sha256!==output(p,r,'done.json')?.sha256||
    !sha(r.output_sha256)||r.output_sha256!==output(p,r,'s1-pyscf.out')?.sha256||
    !Array.isArray(r.steps)||r.steps.length!==5||r.energy_eh!==r.steps[0]?.energy_eh) return false
  const ab={atoms:p.structures[0].atoms.map((_,i)=>i+1),electrons:groups[0].electrons+groups[1].electrons}
  for(const [i,s] of r.steps.entries()) {
    const g=i===0?ab:groups[i<3?0:1],ghost=i===2||i===4
    if(!s||s.basis!==r.basis||s.label!==labels[i]||!Number.isFinite(s.energy_eh)||s.converged!==true||
      s.charge!==0||s.multiplicity!==1||s.reference!=='RKS'||s.electrons!==g.electrons||
      !same(s.active,g.atoms)||!same(s.ghost,ghost?groups[i===2?1:0].atoms:[])||s.ghost_basis!==ghost||
      !count(s.cycles)||s.cycles>80||!count(s.grid_points)||
      !count(s.basis_functions)||ghost&&s.basis_functions!==r.steps[0].basis_functions) return false
  }
  const [whole,a,ag,b,bg]=r.steps.map(x=>x.energy_eh)
  const raw=whole-(a+b),cp=whole-(ag+bg)
  return ['interaction','interaction_cp','bsse'].every((k,i)=>{
    const delta=[raw,cp,cp-raw][i]
    return near(delta,r[k+'_eh'],1e-11)&&near(delta*factor,r[k+'_kj_mol'],1e-7)
  })
}

function chart(r) {
  const rows=[['CP 校正后',r.interaction_cp_kj_mol],['未校正',r.interaction_kj_mol],['校正量（CP − 未校正）',r.bsse_kj_mol]]
  const max=Math.max(...rows.map(([,x])=>Math.abs(x)))||1
  return `<section class="neutral-chart">
    <div class="row between wrap"><strong>固定几何相互作用能</strong><small>kJ/mol</small></div>
    ${rows.map(([title,x])=>{
      const width=Math.abs(x)/max*50
      return `<div class="neutral-reading">
        <div class="row between wrap"><span>${title}</span><b title="${x} kJ/mol">${x>0?'+':''}${Number(x.toPrecision(7))}</b></div>
        <div class="neutral-scale${x>0?' positive':''}" aria-hidden="true"><span style="left:${x<0?50-width:50}%;width:${width}%"></span></div>
      </div>`
    }).join('')}
    <small class="row between"><span>− 负值</span><span>0</span><span>正值 +</span></small>
  </section>`
}

export const neutralRecord=r=>r?.plan_id===neutralCpId&&r.engine==='pyscf'
export function neutralCpReport(p,r,download) {
  if(!neutralRecord(r)) return ''
  if(!validNeutralCp(p,r)) return `<p>本次没有完整可核对的五个收敛单点。请检查运行记录与输入，再回到「计算与导入」重新预览。</p>`
  const link=(name,label)=>download(output(p,r,name),label)
  const caution=Math.abs(r.bsse_eh)>Math.abs(r.interaction_cp_eh)
    ?'校正量的绝对值大于 CP 后的能量差。请复核构型和基组，勿凭正负号判断稳定性。'
    :'校正量只估计基组重叠误差。'
  return `<section class="cp-result neutral-report">
    ${chart(r)}
    <p>${r.interaction_cp_eh===0?'CP 值为零。':`按整簇基组，复合物电子能${r.interaction_cp_eh<0?'低于':'高于'}两份原位片段之和。`}${caution}</p>
    ${r.warnings?.length?'':`<small>${limits}</small>`}
    <div class="row wrap">${link('neutral-cp.svg','图 SVG')}${link('neutral-cp.csv','表 CSV')}${link('s1-pyscf-result.json','结果 JSON')}</div>
    <details class="li-files"><summary>核对 5 次 SCF 与能量差（Eh）</summary>
      <p>${equation}</p>
      <div class="diff-table" tabindex="0" role="region" aria-label="五个单点的电子能">
        <table><thead><tr><th scope="col">单点</th><th scope="col">基组</th><th scope="col">电子数</th><th scope="col">能量（Eh）</th></tr></thead>
        <tbody>${r.steps.map((s,i)=>`<tr><th scope="row">${titles[i]}</th><td>${range[i]}</td><td>${s.electrons}</td><td>${s.energy_eh}</td></tr>`).join('')}</tbody></table>
      </div>
      <p>五次均已收敛。按上表顺序，SCF 轮数 ${r.steps.map(s=>s.cycles).join(' / ')}，基函数数 ${r.steps.map(s=>s.basis_functions).join(' / ')}。</p>
      <p>未校正 ${r.interaction_eh} Eh<br>CP ${r.interaction_cp_eh} Eh<br>校正量 ${r.bsse_eh} Eh</p>
      <small>未舍入值（kJ/mol）　未校正 ${r.interaction_kj_mol}，CP ${r.interaction_cp_kj_mol}，校正量 ${r.bsse_kj_mol}。</small>
      <small>1 Eh ≈ ${factor.toFixed(5)} kJ/mol，按未舍入值换算。图中各条共用零点和比例。</small>
      ${cards(p,neutralGroups(p))}
      <small>本机 PySCF ${r.program_version} · RKS · 气相 · 电荷 0 · 多重度 1</small>
      <small>输入 SHA-256　${r.input_sha256}</small><small>标准输出 SHA-256　${r.output_sha256}</small>
      ${link('s1-pyscf.out','原始计算日志')}${link('done.json','计算回执')}
    </details>
  </section>`
}

const path='/pyscf/neutral-cp/'
const validTicket=v=>typeof v?.preview_id==='string'&&/^[\w-]{32}$/.test(v.preview_id)

export function neutralCpController({state,api,endpoint,busy,dialog,closeModal,job,modal,toast}) {
  let current
  const approved=()=>['neutral-confirm-a','neutral-confirm-b','consent'].every(id=>modal.querySelector('#'+id)?.checked)
  function destroy() {
    if(!current) return
    clearTimeout(current.timer)
    current.discard()
    current=null
  }
  function open(trigger) {
    const p=state.project,version=p?.updated_at
    const active=()=>p===state.project&&p?.selected_plan_id===neutralCpId&&version===p.updated_at&&state.step===2&&trigger.isConnected
    if(!active()) return
    const url=endpoint(path),start=Date.now(),until=performance.now()+600000
    const fresh=()=>active()&&Date.now()<start+600000&&performance.now()<until
    return busy('正在本机核对组合构型与原位参照…',async()=>{
      const v=await api(url+'preview',{plan_id:neutralCpId})
      const discard=()=>{
        if(validTicket(v)) api(url+'discard',{preview_id:v.preview_id}).catch(()=>{})
      }
      try {
        if(!fresh()||!validTicket(v)) throw Error('当前方案或预览已变化，请重新核对。')
        const html=neutralCpPreview(p,v)
        dialog(v.ready?'核对 A、B 与本次计算':'核对 A、B · 未启动计算',html,'neutral-cp-modal')
        const c=current={trigger,v,fresh,discard}
        c.timer=setTimeout(()=>{
          if(current!==c) return
          closeModal()
          toast('本次反平衡预览已过期，请重新核对两个片段。',true)
        },Math.max(0,until-performance.now()))
        if(v.ready) {
          const button=modal.querySelector('[data-act=confirm]')
          modal.querySelector('.modal-body').onchange=e=>{
            e.stopPropagation()
            if(current===c) button.disabled=!approved()
          }
        }
      } catch(e) {
        discard()
        throw e
      }
    })
  }
  function submit() {
    const c=current
    if(!c?.v.ready||!approved()) return
    try {
      if(!c.fresh()) throw Error('本次反平衡预览已失效，请重新核对。')
      neutralCpPreview(state.project,c.v)
      c.discard=()=>{} // consume on /run and still restore keyboard focus on close
    } finally {closeModal()}
    return job('pyscf',{plan_id:neutralCpId,preview_id:c.v.preview_id,confirm_a:true,confirm_b:true,consent:true})
  }
  // The application stays locked during job polling. The only enabled
  // operation here is a request to cancel *this* job, never a second run.
  function progress(task) {
    const url=endpoint(path+'cancel')
    dialog('双中性片段 · 本机 PySCF',`<div class="stack">
      <p>${budget}。任务结束前请保持工作台打开。</p>
      <small id="neutral-status" role="status">只有五个单点全部收敛并通过核对才会给出能量差。</small>
      <div class="row end"><button class="outline" type="button" id="neutral-cancel">取消计算</button></div>
    </div>`,'neutral-progress')
    modal.querySelector('header button').hidden=true
    const button=modal.querySelector('#neutral-cancel'),status=modal.querySelector('#neutral-status')
    button.focus()
    button.onclick=async()=>{
      if(button.disabled||!button.isConnected) return
      button.disabled=true
      status.textContent='正在请求取消…'
      try {
        const response=await api(url,{plan_id:neutralCpId,job_id:task.id})
        if(response.cancelled!==true) throw Error()
        status.textContent='已请求取消，请等候任务停止。'
      } catch(e) {
        status.textContent=e.httpStatus===409?'未能取消，请以本机任务的最终状态为准。':'未确认取消，请重试或等待本机任务结束。'
        button.disabled=e.httpStatus===409
      }
    }
  }
  return {open,submit,destroy,progress,get trigger(){return current?.trigger}}
}
