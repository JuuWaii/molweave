import { $, btn, esc, warnings } from './ui.js'
import { draftXYZ, legend, Scene, sceneHTML } from './scene.js'
import { sha } from './precision.js'
import { xtbSetup } from './batch.js'

export const pairEngine='xtb-alpb'
const finite=Number.isFinite
const ids=['gas','alpb']
const title=point=>point==='gas'?'气相':'ALPB'
const solvent=plan=>esc(plan.solvent_zh)+' · '+esc(plan.solvent)
const charge=n=>(n>0?'+':'')+n+' e'
const limits='差值为同一固定构型的模型总能变化，含隐式介质参数化修正。未优化或采样，不能据此确定实验溶剂化自由能、溶解度或结合机理。'
const pairLimits=q=>limits+(q?' 带电体系还需核对电势参考、反离子和显式配位壳层。':'')
const orientation='隐式溶剂模型可能对分子的整体取向有小幅数值依赖。两次计算保留同一输入取向，不应把不同取向间的微小差异或末位变化解释为物理效应。'
function pairWarnings(items) {
  const more=(items||[]).filter(x=>x!==orientation)
  return warnings([orientation])+(more.length?
    `<details class="pair-limits"><summary>方法与适用限制（${more.length}）</summary>${warnings(more)}</details>`:'')
}
const method=p=>p.plans?.find(x=>x.id===p.selected_plan_id)
function validPlan(p,plan) {
  const s=p.systems?.[0],g=p.structures?.[0],n=g?.atoms?.length
  return plan?.id===pairEngine&&plan.ready===true&&plan.engines?.length===1&&plan.engines[0]===pairEngine&&
    plan.method==='GFN2-xTB'&&plan.basis==='内置参数化原子轨道'&&plan.convention==='gsolv'&&
    typeof plan.solvent==='string'&&/^[a-z]+$/.test(plan.solvent)&&Boolean(plan.solvent_zh)&&
    p.systems?.length===1&&s?.id==='s1'&&s.multiplicity===1&&Number.isInteger(s.charge)&&
    p.structures?.length===1&&g?.id==='s1'&&!g.periodic&&!g.cell?.length&&n>=2&&n<=256
}
export function pairRequest(p,boot) {
  const plan=method(p)
  if(!validPlan(p,plan)||!Object.hasOwn(boot?.alpb_solvents||{},plan.solvent)||boot.alpb_solvents[plan.solvent]!==plan.solvent_zh)
    throw Error('请先核对单一溶剂、非周期结构和总单重态，重新生成并选择 ALPB 配对方案。')
  return {plan_id:pairEngine,solvent:plan.solvent}
}
async function digest(text) {
  const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))
  return Array.from(new Uint8Array(bytes),n=>n.toString(16).padStart(2,'0')).join('')
}
export async function checkPairPreview(p,boot,v) {
  const body=pairRequest(p,boot),plan=method(p),s=p.systems[0],g=p.structures[0]
  const xyz=typeof v.xyz==='string'&&draftXYZ(v.xyz)
  if(!v.preview_id||v.plan_id!==body.plan_id||v.solvent!==body.solvent||v.solvent_zh!==plan.solvent_zh||
    v.convention!==plan.convention||v.method!==plan.method||v.basis!==plan.basis||v.point_count!==2||v.timeout!==600||
    JSON.stringify(v.media)!==JSON.stringify(ids)||v.accuracy!==.1||v.max_iter!==250||v.electronic_temperature_k!==300||
    v.system_id!==s.id||v.system_name!==s.name||v.charge!==s.charge||v.multiplicity!==s.multiplicity||
    !ids.every(id=>sha(v.input_sha256?.[id])&&p.files.some(f=>f.scope==='plan'&&
      f.path===`inputs/xtb-alpb/s1-xtb-${id}-job.json`&&f.sha256===v.input_sha256[id]))||
    !xyz||xyz.atoms.length!==g.atoms.length||v.atom_count!==g.atoms.length||v.xyz!==g.xyz||
    xyz.atoms.some((a,i)=>a.element!==g.atoms[i].element)||!sha(v.source_sha256)||!sha(v.sha256)||
    v.source_sha256!==await digest(s.text)||v.sha256!==await digest(v.xyz))
    throw Error('本机返回的两次单点与当前几何、溶剂或预算不一致，请核对项目后重新预览。')
  return xyz
}

export function pairPlan(p,plan) {
  return `<div class="pair-plan">
    <div class="row between wrap"><strong>配对介质 · ${plan.ready?solvent(plan):'待核对'}</strong>
      ${btn('pairEdit','返回修改溶剂','edit','text')}</div>
    <small>项目输入　${esc(p.solvent||'未指定')}。固定同一结构，先算气相，再算 ALPB。更改溶剂需重新生成方案。</small>
  </div>`
}
export function pairPanels(p,boot,job) {
  const plan=method(p),ready=validPlan(p,plan)&&boot.alpb_solvents?.[plan.solvent]===plan.solvent_zh
  const enabled=boot.capabilities?.[pairEngine]?.available===true
  const capability=enabled?'本机已配置':'仅预览'
  return `<div class="columns pair-panels">
    <section class="pane stack">
      <div class="row between wrap"><h2>同一构型 · 两次单点</h2>
        <span class="badge ${ready&&enabled?'':'neutral'}">${ready?capability:'仅规划'}</span></div>
      ${job?`<p class="job">${esc(job.message)}</p>`:''}
      ${ready?`<div class="pair-points"><div><small>01　参照</small><strong>气相</strong></div>
        <div><small>02　ALPB · gsolv</small><strong>${solvent(plan)}</strong></div></div>
        <small>两次本机 GFN2-xTB 单点串行执行，共用 600 秒。先在本机核对结构和设置，再授权调用 tblite。</small>
        <div class="row between wrap">${btn('structures','核对结构','cube','text')}
          ${btn('pairPreview','预览配对单点','eye','primary')}</div>${enabled?'':xtbSetup}`:
        '<p>请检查溶剂、几何与电子态，满足条件后再生成配对方案。无法直接运行此计划。</p>'}
    </section>
    <section class="pane stack">
      <h2>如何读取对照</h2>
      <strong>ΔE = E(ALPB) − E(气相)</strong>
      <p>两次使用相同坐标、电荷和多重度。仅当两次均通过核验才计算能差，对照原子力与部分电荷。</p>
      <small>${pairLimits(p.systems[0]?.charge)}</small>
      <small>本方案独立执行。如需普通单点、松弛或导入其他结果，请另选相应方案。</small>
    </section>
  </div>`
}
function confirmation(v) {
  return `<div class="batch-work">
    <div class="batch-view">${sceneHTML()}<small>气相与隐式介质共用这份输入几何。连线按距离示意，坐标单位 Å。</small></div>
    <div class="stack">
      <div><h3>${esc(v.method)} · ${esc(v.system_name)}</h3>
        <small>${esc(v.basis)} · ${v.atom_count} 个原子 · 总电荷 ${charge(v.charge)} · 多重度 ${v.multiplicity}</small></div>
      <div class="demo batch-confirm">
        <strong>同一几何，气相 → ALPB</strong>
        <dl>
          <div><dt>隐式介质</dt><dd>${solvent(v)}</dd></div>
          <div><dt>约定</dt><dd>gsolv</dd></div>
          <div><dt>计算预算</dt><dd>2 次单点，共 ${v.timeout} 秒</dd></div>
          <div><dt>电子温度</dt><dd>${v.electronic_temperature_k} K</dd></div>
          <div><dt>精度参数 / 迭代上限</dt><dd>${v.accuracy} / ${v.max_iter}</dd></div>
        </dl>
        <strong>ΔE = E(ALPB) − E(气相)</strong>
        <small>${pairLimits(v.charge)}</small>
        <details><summary>模型、输入坐标与指纹</summary>
          <p>${esc(v.purpose)}</p>${(v.assumptions||[]).map(t=>`<small>${esc(t)}</small>`).join('')}
          <code>原始输入 SHA-256　${v.source_sha256}</code><code>几何 SHA-256　${v.sha256}</code>
          ${ids.map(k=>`<code>${title(k)} 输入 SHA-256　${v.input_sha256[k]}</code>`).join('')}
          <pre>${esc(v.xyz)}</pre>
        </details>
      </div>
      ${pairWarnings(v.warnings)}
      ${v.ready===true?`<label class="check"><input type="checkbox" id="pair-consent">已核对几何、电子态与溶剂，同意本机 tblite 仅执行这两次单点并保存输出。</label>
        <div class="row end wrap">${btn('close','取消','','outline')}${btn('pairRun','运行配对单点','play','primary','disabled')}</div>`:
        '<p>当前仅可预览。本机未配置 xTB，启用后需重新预览。</p>'+xtbSetup}
    </div>
  </div>`
}
export function solvation({state,dialog,busy,closeModal,api,endpoint,job}) {
  let scene,ticket
  function destroy() {
    scene?.destroy()
    scene=ticket=null
  }
  function preview() {
    const p=state.project,body=pairRequest(p,state.boot)
    return busy('正在本机核对气相和 ALPB 输入…',async()=>{
      const v=await api(endpoint('/xtb/alpb/preview'),body)
      const geometry=await checkPairPreview(p,state.boot,v)
      dialog('核对配对单点',confirmation(v),'wide structure-modal batch-modal pair-modal')
      scene=new Scene($('.pair-modal .scene'))
      scene.set(geometry,'<h2>共同起点</h2>',legend(geometry.atoms),'')
      if(v.ready===true) ticket={p,body,preview_id:v.preview_id}
    })
  }
  function input(el) {
    if(el.id==='pair-consent') $('[data-act=pairRun]').disabled=!el.checked
  }
  function run() {
    if(!ticket||!$('#pair-consent')?.checked) return
    if(state.project!==ticket.p||pairRequest(state.project,state.boot).solvent!==ticket.body.solvent)
      throw Error('项目或溶剂已变化，请重新预览。')
    const data={...ticket.body,consent:true,preview_id:ticket.preview_id}
    closeModal()
    return job(pairEngine,data)
  }
  return {actions:{pairPreview:preview,pairRun:run},input,destroy}
}

const hartree=4.3597447222060e-18*6.02214076e23/1000
const near=(a,b)=>finite(a)&&finite(b)&&Math.abs(a-b)<=1e-10*Math.max(1,Math.abs(b))
function validPoint(point,n,charge) {
  const forces=point?.force_vectors_au,q=point?.atomic_charges_e
  if(point?.status!=='success'||point.converged===false||!finite(point.energy_eh)||
    !Number.isInteger(point.max_force_atom)||point.max_force_atom<1||point.max_force_atom>n||
    !Array.isArray(q)||q.length!==n||!q.every(finite)||Math.abs(q.reduce((a,b)=>a+b,0)-charge)>1e-5||
    !Array.isArray(forces)||forces.length!==n||!forces.every(v=>Array.isArray(v)&&v.length===3&&v.every(finite))) return false
  const norms=forces.map(v=>Math.hypot(...v))
  return near(Math.max(...norms),point.max_force_eh_bohr)&&near(norms[point.max_force_atom-1],point.max_force_eh_bohr)
}
export function completePair(p,r) {
  const plan=method(p)
  if(!validPlan(p,plan)||r?.engine!==pairEngine||r.source!==pairEngine||r.plan_id!==pairEngine||
    !r.run_id||r.system_id!=='s1'||r.status!=='success'||r.complete!==true||r.comparison||
    !sha(r.geometry_sha256)||!sha(r.source_sha256)||r.atom_count!==p.structures[0].atoms.length||
    r.charge!==p.systems[0].charge||r.multiplicity!==1||
    ['solvent','solvent_zh','method','basis','convention'].some(k=>r[k]!==plan[k])||
    !ids.every(id=>validPoint(r[id],r.atom_count,r.charge))) return false
  const delta=r.alpb.energy_eh-r.gas.energy_eh
  return near(r.delta_eh,delta)&&near(r.delta_kj_mol,delta*hartree)
}

function pairAtoms(atoms,r,number) {
  return `<details class="pair-atoms atom-data">
    <summary>逐原子对照 · ${atoms.length} 个原子</summary>
    <small>每格上行为力的模长 |F|（Eₕ/bohr），下行为部分电荷 q（e）。序号按输入排列，力的三个分量见 CSV。</small>
    <div class="atom-table" role="region" tabindex="0" aria-label="逐原子力与部分电荷">
      <table><thead><tr><th>原子</th><th>气相</th><th>ALPB</th></tr></thead><tbody>
        ${atoms.map((a,i)=>`<tr><th scope="row">${i+1} ${esc(a.element)}</th>${ids.map(k=>`<td>
          <div>${number(Math.hypot(...r[k].force_vectors_au[i]))}</div>
          <div class="pair-charge">${number(r[k].atomic_charges_e[i])}</div></td>`).join('')}</tr>`).join('')}
      </tbody></table>
    </div><small>力是能量的负梯度。部分电荷依赖方法与介质，不能直接当作形式电荷。</small>
  </details>`
}

export function pairReport(p,r,format,download,current) {
  if(r.engine!==pairEngine) return ''
  const ok=completePair(p,r)
  const number=(value,digits=5)=>`<span title="${value}">${esc(format(Number(value.toPrecision(digits))))}</span>`
  const point=(id,row)=>{
    const value=r[id]
    if(!validPoint(value,r.atom_count,r.charge)) return '—'
    if(row==='atom') {
      const n=value.max_force_atom
      return n+' '+esc(p.structures[0]?.atoms?.[n-1]?.element)
    }
    return number(value[row],row==='energy_eh'?7:5)
  }
  const figures=ok?p.figures.map((f,i)=>{
    if(f.run_id!==r.run_id) return ''
    return btn('viewRunFigure',f.path?.includes('-atoms.')?'原子力与电荷':'能量与最大力','','',
      `data-i="${i}" aria-pressed="${i===current}" title="${esc(f.title)}"`)
  }).join(''):''
  const records=['comparison','atoms'].map(key=>{
    const f=p.files.find(f=>f.run_id===r.run_id&&f.path===`results/${r.run_id}/xtb-alpb/comparison/s1-xtb-alpb-${key}.csv`)
    return f?download(f,key==='atoms'?'逐原子 CSV':'单点 CSV','text'):''
  }).join('')
  return `<section class="pair-report">
    <h3>气相与${solvent(r)} · ${esc(r.convention)}</h3>
    ${ok?`<div class="pair-delta"><div class="row between wrap"><b>ΔE　ALPB − 气相</b>
      <strong>${number(r.delta_kj_mol)} kJ/mol</strong></div><small>${number(r.delta_eh)} Eₕ · 同一固定几何</small></div>`:
      `<p class="warning">配对未通过完整性检查。仅列可核对的单点，不计算差值。</p>
        <p>${esc(r.summary)}</p>${warnings(r.warnings)}${ids.map(id=>`<small>${title(id)} · ${esc(r[id]?.summary||'无可核对记录')}</small>`).join('')}`}
    <div class="comparison-table table-scroll" tabindex="0" role="region" aria-label="气相与隐式溶剂配对记录">
      <table><thead><tr><th>物理量</th><th>气相</th><th>ALPB</th></tr></thead><tbody>
        ${[['energy_eh','总能','Eₕ'],['max_force_eh_bohr','最大力','Eₕ/bohr'],['atom','对应原子','']].map(([key,label,unit])=>
          `<tr><th scope="row">${label}${unit?'<br>'+unit:''}</th>${ids.map(id=>`<td>${point(id,key)}</td>`).join('')}</tr>`).join('')}
      </tbody></table>
    </div>
    ${ok?`<small>${pairLimits(r.charge)}</small>
      ${pairWarnings(r.warnings)}
      <div class="row wrap batch-figures">${figures}</div>
      ${pairAtoms(p.structures[0].atoms,r,number)}
      <details class="pair-raw"><summary>核对原始总能与差值</summary>
        <small>气相　${r.gas.energy_eh} Eₕ</small><small>ALPB　${r.alpb.energy_eh} Eₕ</small>
        <small>差值　${r.delta_eh} Eₕ · ${r.delta_kj_mol} kJ/mol</small>
        <code>共同几何 SHA-256　${esc(r.geometry_sha256)}</code></details>`:''}
    <div class="row wrap pair-files">${records}${btn('pairPackage','报告与 ZIP','archive','text')}</div>
  </section>`
}
