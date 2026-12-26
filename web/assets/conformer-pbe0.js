// Only one audited RDKit run. Never submit coordinates, scripts, filenames,
// model options or energies. The service replays the originals for each step.
import { $, $$, btn, esc, icon, warnings } from './ui.js'
import { canDrawGeometry } from './geometry-view.js'
import { digest, sha } from './precision.js'
import { Scene, draftXYZ, legend, sceneHTML } from './scene.js'

const plan='rdkit-conformers',route='/conformer-pbe0/'
const count=r=>r.representative_count??r.values?.find(v=>v.label==='代表构象数')?.value
const finite=Number.isFinite
const positive=n=>Number.isInteger(n)&&n>0
const token=v=>typeof v==='string'&&/^[\w-]{32}$/.test(v)
const batchId=v=>typeof v==='string'&&/^[a-f0-9]{12}$/.test(v)
const ordered=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((v,i)=>v===b[i])
const text=t=>typeof t==='string'&&t.length>0
const strings=a=>Array.isArray(a)&&a.every(text)
const date=s=>text(s)&&finite(Date.parse(s))
const time=s=>date(s)?new Date(s).toLocaleString('zh-CN',{hour12:false}):'时间待核'
const sequence=ranks=>ranks.join(' → ')
const statuses={success:'成功',failed:'失败',cancelled:'已取消',skipped:'未计算'}
const one=(rows,f)=>rows.filter(f).length===1
const history=p=>Array.isArray(p.conformer_batches)?p.conformer_batches:[]
const limits='仅限中性单重态、全氢、单一连通的常规有机分子。元素限 H、C、N、O、F，至多 24 个原子、12 个重原子和 80 个电子。'
const context='仅比较本次选择的固定几何。未优化结构，未作热修正。不能据此推断全局最低、平衡布居、能垒或自由能。'

function eligible(p,r) {
  return p.selected_plan_id===plan&&r?.engine==='rdkit'&&canDrawGeometry(p,r)&&
    positive(r.representative_count)&&text(r.parameters?.rdkit_version)&&Array.isArray(p.events)&&
    one(p.events,e=>e.run_id===r.run_id&&e.action==='rdkit'&&sha(e.source_digest))
}
export function conformerRequest(p,r,ranks) {
  if(!eligible(p,r)) throw Error('源记录或构象文件不完整，请检查原运行或重新筛查。')
  if(!Array.isArray(ranks)||!ranks.length||ranks.length>4||new Set(ranks).size!==ranks.length||
    ranks.some(n=>!positive(n)||n>count(r))) throw Error('请选择本次运行中 1–4 个不同的代表序号。')
  return {plan_id:plan,source_run_id:r.run_id,ranks:[...ranks]}
}
function same(v,q) {
  return v?.plan_id===plan&&q.plan_id===plan&&v.source_run_id===q.source_run_id&&ordered(v.ranks,q.ranks)
}
function bound(p,r,q,v) {
  if(!same(v,q)||!same(q,conformerRequest(p,r,q.ranks))||!token(v.preview_id)||v.rdkit_version!==r.parameters.rdkit_version||
    v.partial!==(r.status==='partial')||v.method!=='PBE0'||v.basis!=='def2-SVP'||!strings(v.warnings)||
    !text(v.rationale)||!strings(v.references)||!Array.isArray(v.frames)||v.frames.length!==q.ranks.length) return false
  const atoms=p.structures[0].atoms,charges={H:1,C:6,N:7,O:8,F:9}
  const heavy=atoms.filter(a=>a.element!=='H').length
  const electrons=atoms.reduce((n,a)=>n+(charges[a.element]??NaN),0)
  if(atoms.length>24||heavy>12||atoms.length===heavy||!atoms.some(a=>a.element==='C')||
    !finite(electrons)||electrons>80||electrons%2||v.atom_count!==atoms.length||v.electrons!==electrons||
    v.representative_count!==count(r)||v.heavy_atom_count!==heavy||v.charge!==0||v.multiplicity!==1||
    v.grid_level!==3||v.conv_tol!==1e-10||v.max_cycle!==80||v.seconds_per_frame!==300||
    v.timeout_seconds!==300*q.ranks.length) return false
  const minimum=r.values?.find(t=>t.label==='最低 MMFF94s 势能')?.value
  return finite(minimum)&&new Set(v.frames.map(f=>f.rdkit_id)).size===q.ranks.length&&
    v.frames.every((f,i)=>f.position===i+1&&f.rank===q.ranks[i]&&Number.isInteger(f.rdkit_id)&&f.rdkit_id>=0&&
      sha(f.xyz_sha256)&&finite(f.mmff_kcal_mol)&&f.mmff_kcal_mol>=minimum&&
      (f.rank!==1||f.mmff_kcal_mol===minimum))
}
export async function checkConformerPreview(p,r,q,v) {
  const invalid='预览与原构象、选择顺序或计算条件不符，请检查项目原件后重新预览。'
  if(!bound(p,r,q,v)||v.recorded_at!==r.recorded_at||v.expires_in!==600||typeof v.available!=='boolean'||typeof v.detail!=='string'||
    !v.frames.every(f=>text(f.xyz)&&f.xyz.length<=4096)||
    new Set(v.frames.map(f=>f.xyz.split('\n').slice(2).join('\n'))).size!==v.frames.length) throw Error(invalid)
  const sourceHash=await digest(p.systems[0].text)
  return Promise.all(v.frames.map(async f=>{
    const frame=draftXYZ(f.xyz)
    if(!frame||f.source_run_id!==q.source_run_id||frame.atoms.length!==v.atom_count||
      frame.atoms.some((a,i)=>a.element!==p.structures[0].atoms[i].element)||
      !f.xyz.split('\n')[1]?.startsWith(`Representative ${f.rank} MMFF94s relative `)||
      await digest(f.xyz)!==f.xyz_sha256||!text(f.input_json)||f.input_json.length>128000) throw Error(invalid)
    const input=JSON.parse(f.input_json)
    const fixed={schema:'molweave.conformer-pbe0.v1',plan_id:plan,system_id:'s1',task:'conformer-pbe0',
      pyscf_version:'2.15.0',reference:'RKS',medium:'gas',unit:'Angstrom',threads:1,max_seconds:300,max_memory_mb:512,
      density_fitting:false,dispersion:false,source_status:r.status,source_smiles_sha256:sourceHash,xyz_title:f.xyz.split('\n')[1]}
    if(!input||Object.entries(fixed).some(([k,x])=>input[k]!==x)||
      ['rank','rdkit_id','position','source_run_id','xyz_sha256'].some(k=>input[k]!==f[k])||
      ['method','basis','charge','multiplicity','grid_level','conv_tol','max_cycle','atom_count',
        'heavy_atom_count','electrons','rdkit_version'].some(k=>input[k]!==v[k])||
      !Array.isArray(input.atoms)||input.atoms.length!==frame.atoms.length||frame.atoms.some((a,i)=>{
        const row=input.atoms[i]
        return !Array.isArray(row)||row.length!==2||row[0]!==a.element||!ordered(row[1],[a.x,a.y,a.z])
      })) throw Error(invalid)
    return frame
  }))
}
function recordSource(p,h) {
  if(!h||!batchId(h.run_id)||!one(history(p),x=>x?.run_id===h.run_id)||!history(p).includes(h)||
    !date(h.recorded_at)||!['success','failed','cancelled'].includes(h.status)||h.plan_id!==plan) return
  const r=p.results.find(x=>x.run_id===h.source_run_id)
  try {if(same(h,conformerRequest(p,r,h.ranks))) return r} catch {return}
}
export function validConformerResult(p,h,v) {
  try {
    const r=recordSource(p,h)
    if(!r||!bound(p,r,h,v)||v.run_id!==h.run_id||v.recorded_at!==h.recorded_at||
      v.source_recorded_at!==r.recorded_at||v.status!==h.status||v.summary!==h.summary||
      v.source_digest!==p.events.find(e=>e.run_id===r.run_id).source_digest||
      v.kj_mol_per_eh!==2625.49964||v.kj_mol_per_kcal!==4.184) return false
    const ok=v.status==='success',compare=ok&&v.frames.length>1
    const stop=v.frames.findIndex(f=>f.status!=='success')
    if(ok!==(stop===-1)||!ok&&(v.frames[stop].status!==v.status||v.frames.slice(stop+1).some(f=>f.status!=='skipped'))) return false
    const minFF=Math.min(...v.frames.map(f=>f.mmff_kcal_mol))
    const minQM=compare?Math.min(...v.frames.map(f=>f.energy_eh)):null
    if(compare?v.minima?.mmff_kcal_mol!==minFF||v.minima?.energy_eh!==minQM:v.minima!==null) return false
    return v.frames.every(f=>{
      if(!Object.hasOwn(statuses,f.status)||typeof f.message!=='string') return false
      if(f.status==='success') {
        if(!finite(f.energy_eh)||f.energy_eh>=0||f.energy_eh<=-10000||f.pyscf_version!=='2.15.0'||
          !positive(f.cycles)||f.cycles>80) return false
      } else if(f.energy_eh!==null||f.cycles!==null||f.pyscf_version) return false
      if(!compare) return f.mmff_relative_kj_mol===null&&f.pbe0_relative_kj_mol===null
      return f.mmff_relative_kj_mol===(f.mmff_kcal_mol-minFF)*4.184&&
        f.pbe0_relative_kj_mol===(f.energy_eh-minQM)*2625.49964
    })
  } catch {return false}
}

export function conformerEntry(p,r,i) {
  if(p.selected_plan_id!==plan||r?.engine!=='rdkit'||r.plan_id!==plan||r.source!=='rdkit'||
    !['success','partial'].includes(r.status)||!positive(count(r))) return ''
  if(!eligible(p,r)) return '<small>本轮缺少 PBE0 复算所需的来源摘要或完整文件。可在「计算与导入」另行授权 RDKit 重新筛查。</small>'
  return btn('conformerOpen','PBE0 复算','lab','outline',`data-i="${i}" aria-haspopup="dialog" aria-label="PBE0 复算 · 运行 ${r.run_id}"`)
}
export function conformerHistory(p) {
  const list=history(p)
  if(p.selected_plan_id!==plan||!list.length) return ''
  return `<details id="conformer-log" class="cf-log" ${list.length<=2?'open':''}>
    <summary>PBE0 复算记录 · ${list.length} 批</summary>
    ${list.slice().reverse().map(h=>{
      if(!recordSource(p,h)) return '<p>无法核对本批来源或序号。请检查原 RDKit 记录和项目文件。</p>'
      return `<div class="row between wrap">
        <div><b>代表 ${sequence(h.ranks)}</b> · ${time(h.recorded_at)}
        <small>批次 ${h.run_id} · RDKit 来源 ${h.source_run_id}</small></div>
        <div class="row wrap"><span class="badge ${h.status==='success'?'neutral':'amber'}">${h.status==='success'?'待复核':statuses[h.status]}</span>
        ${btn('conformerResult',h.status==='success'?'核对结果':'查看诊断','eye','outline',
          `data-run-id="${h.run_id}" aria-label="核对 PBE0 批次 ${h.run_id}" aria-haspopup="dialog"`)}</div>
      </div>`
    }).join('')}</details>`
}

function pickHTML(r) {
  return `<div id="conformer-work" class="stack">
    <div><div class="row wrap between"><strong>RDKit · ${time(r.recorded_at)}</strong>
      <small>来源 ${r.run_id}</small></div>
      <small>气相 RKS PBE0 / def2-SVP。在本轮已保存的构型上计算单点电子能，不重新采样。</small></div>
    ${r.status==='partial'?warnings(['本轮仅部分样本成功。只能复算通过校验的代表。']):''}
    <div>
      <div class="row between wrap"><strong id="cf-pick">依次选 1–4 个代表序号</strong>
        ${btn('conformerClear','清空','reset','text','disabled')}</div>
      <div class="cf-ranks" role="group" aria-labelledby="cf-pick">
        ${Array.from({length:count(r)},(_,i)=>btn('conformerPick',i+1,'','',
          `data-rank="${i+1}" aria-label="代表序号 ${i+1}" aria-pressed="false"`)).join('')}
      </div>
      <small>按点选顺序提交。再次点选可移除。这里的序号来自代表表，与 RDKit 构象 ID 不同。</small>
    </div>
    <div class="cf-selection row between wrap">
      <div id="cf-order" role="status"></div>
      ${btn('conformerPreview','核对构型与预算','eye','primary','disabled')}
    </div>
    <details id="cf-limits"><summary>适用范围与计算开销</summary><p>${limits}</p>
      <small>气相固定几何，单线程串行，最多 5 分钟 / 帧。未配置 PySCF 也可预览并下载输入。</small></details>
    <div id="cf-error" role="alert" tabindex="-1"></div>
    <div id="cf-preview"></div>
  </div>`
}
function caveats(v) {
  return `<details class="cf-caveats"><summary>方法与基组选择、限制和原始参考</summary>
    <p>${esc(v.rationale)}</p>
    ${warnings(v.warnings)}
    <ul>${v.references.map(t=>`<li>${esc(t)}</li>`).join('')}</ul>
  </details>`
}
const qty=(x,digits=8)=>finite(x)?`<span title="原始值 ${x}">${Number(x.toPrecision(digits))}</span>`:'—'
function frameDetails(f) {
  return `<div class="row between wrap"><b>批内 ${f.position} · 代表 ${f.rank}</b><small>RDKit ID ${f.rdkit_id}</small></div>
    <div>MMFF94s 势能　${qty(f.mmff_kcal_mol)} kcal/mol</div>
    <details class="cf-files">
      <summary>本帧 XYZ 和完整 JSON 输入</summary>
      <label>原代表 XYZ · 坐标 Å<textarea rows="5" readonly spellcheck="false">${esc(f.xyz)}</textarea></label>
      <small>XYZ SHA-256　${f.xyz_sha256}</small>
      <label>固定单点输入 · JSON<textarea rows="7" readonly spellcheck="false">${esc(f.input_json)}</textarea></label>
    </details>`
}
function previewHTML(v) {
  return `<div class="batch-work">
    <div class="batch-view">
      <div class="row wrap cf-tabs" role="group" aria-label="检查所选代表构象">
        ${v.frames.map((f,i)=>btn('conformerFrame','代表 '+f.rank,'','',`data-frame="${i}" aria-pressed="${!i}"`)).join('')}
      </div>${sceneHTML()}
      <small>按原代表坐标绘制，可旋转、测距。连线按距离示意。切换视图不改变复算顺序。</small>
    </div>
    <div class="stack">
      <div class="cf-info" tabindex="-1"><strong>${v.frames.length} 帧串行 · 最多 ${v.timeout_seconds/60} 分钟</strong>
        <small>单线程，每帧上限 300 秒。任一帧失败即停止。</small>
        <p>${v.atom_count} 原子（${v.heavy_atom_count} 重原子） · ${v.electrons} 电子 · 0 电荷 · 单重态</p>
        <small>气相 RKS PBE0 / def2-SVP · 积分网格 3 级<br>SCF 容差 10⁻¹⁰ · 最多 80 步 · RDKit ${esc(v.rdkit_version)}</small>
      </div>
      <div class="cf-current" aria-live="polite"></div>
      <div><small>无弥散函数和额外色散修正。${v.frames.length===1?'单帧只给原始值。':'各方法独立归零，小能差需复核。'}</small>${caveats(v)}</div>
      ${btn('conformerInputs','下载输入 ZIP · 全部所选帧','download','outline')}
      <div class="cf-run stack">
        <strong>${v.available?'本机 PySCF · 预览 10 分钟有效':'本机未配置 PySCF'}</strong>
        <small>${esc(v.detail)}</small>
        ${v.available?`<label class="check"><input type="checkbox" id="conformer-consent" autocomplete="off">
          同意本机调用 PySCF 2.15.0，按代表 ${sequence(v.ranks)} 计算并保存本批结果。</label>
          ${btn('conformerRun','启动本批单点','play','primary','disabled')}`:''}
      </div>
    </div>
  </div>`
}
function relativeChart(frames) {
  const maximum=Math.max(1,...frames.flatMap(f=>[f.mmff_relative_kj_mol,f.pbe0_relative_kj_mol]))
  function cell(f,kind) {
    const x=f[kind+'_relative_kj_mol']
    const width=100*(x/maximum)
    const method=kind==='mmff'?'MMFF94s 势能':'PBE0 电子能'
    return `<div class="cf-energy" role="group" aria-label="代表 ${f.rank} · ${method}差 · kJ/mol"><strong>${qty(x,6)}</strong>
      <svg width="100%" height="9" aria-hidden="true"><rect width="100%" height="9" rx="3"/><rect class="${kind}" width="${width}%" height="9" rx="3"/></svg></div>`
  }
  return `<section class="cf-chart">
    <div class="row between wrap"><h3>选集内相对能</h3><span>ΔE · kJ/mol</span></div>
    <div class="cf-line"><small>批内</small><b>MMFF94s 势能</b><b>PBE0 电子能</b></div>
    ${frames.map(f=>`<div class="cf-line" data-position="${f.position}"><div><small>${f.position}</small>
      <b>代表 ${f.rank}</b></div>${cell(f,'mmff')}${cell(f,'pbe0')}</div>`).join('')}
    <small>两列共用刻度，各自以所选帧中的最低值归零。刻度上限至少为 1 kJ/mol，仅用于显示，避免放大微小差异。MMFF94s 的差值乘 4.184，PBE0 乘 2625.49964。仅在各列内比较，不跨方法相减。</small>
    <small>无弥散函数或额外色散修正。小能差可能随方法、基组或网格改变，近简并时请复核。</small>
  </section>`
}
export function conformerReport(v) {
  const ok=v.status==='success',compare=ok&&v.frames.length>=2
  return `<div class="stack cf-report">
    <div>
      <div class="row between wrap"><b>${time(v.recorded_at)} · 代表 ${sequence(v.ranks)}</b>
        <span class="badge ${ok?'':'amber'}">${ok?'本批复核通过':statuses[v.status]}</span></div>
      <small>批次 ${v.run_id} · RDKit ${esc(v.rdkit_version)} 来源 ${v.source_run_id}（${time(v.source_recorded_at)}）</small>
      <p>气相固定几何 · RKS PBE0 / def2-SVP · ${v.atom_count} 原子 · ${v.electrons} 电子</p>
      <small>0 电荷 · 单重态 · 积分网格 3 级 · SCF 容差 10⁻¹⁰</small>
      ${v.partial?warnings(['原 RDKit 采样部分成功。只采用通过核验的代表。']):''}
    </div>
    ${compare?relativeChart(v.frames):ok?'<p>仅复算一个代表。下列为原始值，不作排序。</p>':
      warnings(['批次未完整成功。仅核对已有原始值和诊断，不计算相对能或排序。'])}
    <section><h3>逐帧原始值</h3>
      <div class="cf-raw"><b>代表 / <small>RDKit ID</small></b><b>MMFF94s<small>kcal/mol</small></b><b>PBE0<small>Eₕ</small></b></div>
      ${v.frames.map(f=>`<div class="cf-raw">
        <div><b>${f.rank} / ${f.rdkit_id}</b><small>批内 ${f.position}</small></div>
        <span>${qty(f.mmff_kcal_mol)}</span>
        <div>${qty(f.energy_eh,12)}<small>${f.status==='success'?'SCF '+f.cycles+' 步':statuses[f.status]}</small></div>
      </div>${f.status!=='success'&&f.message?`<small class="cf-diagnostic">${esc(f.message)}</small>`:''}`).join('')}
    </section>
    <div><p>${context}</p>
      <details><summary>原始精度与坐标摘要</summary>
        ${v.frames.map(f=>`<div class="cf-exact">
          <b>批内 ${f.position} · 代表 ${f.rank} · RDKit ID ${f.rdkit_id}</b>
          <p>MMFF94s　${f.mmff_kcal_mol} kcal/mol</p>
          <p>PBE0　${finite(f.energy_eh)?f.energy_eh+' Eₕ · PySCF '+esc(f.pyscf_version):statuses[f.status]}</p>
          ${compare?`<p>各列 ΔE　${f.mmff_relative_kj_mol} / ${f.pbe0_relative_kj_mol} kJ/mol</p>`:''}
          <small>XYZ SHA-256　${f.xyz_sha256}</small></div>`).join('')}
      </details>
      ${caveats(v)}
    </div>
    <div class="cf-selection row between wrap">
      <small>${compare?'含对照图、CSV、原始输入和日志。':'含逐帧 CSV、输入和已有输出。'}<br>也可在「文献与导出」下载完整报告。</small>
      ${btn('conformerDownload',ok?'下载结果 ZIP':'下载诊断 ZIP','download','primary')}</div>
    <div id="cf-error" role="alert" tabindex="-1"></div>
  </div>`
}

export function sameJob(p,j,prior) {
  return j?.project_id===p.id&&typeof j.id==='string'&&/^[a-f0-9]{32}$/.test(j.id)&&
    batchId(j.conformer_batch_id)&&!history(p).some(h=>h.run_id===j.conformer_batch_id)&&
    !p.results.some(r=>r.run_id===j.conformer_batch_id)&&(!prior||prior.id===j.id&&prior.conformer_batch_id===j.conformer_batch_id)&&
    ['queued','running','success','failed','cancelled'].includes(j.status)
}
function focus(el) {
  if(!el?.isConnected) return
  el.focus({preventScroll:true})
  el.scrollIntoView({block:'nearest'})
}

export function conformerController({state,dialog,busy,api,endpoint,load,toast,downloadPath}) {
  let active=null
  const live=c=>c&&c===active&&c.root.isConnected&&state.project===c.p&&state.step===3&&c.p.selected_plan_id===plan
  function clear(c) {
    clearTimeout(c.timer)
    c.pending?.abort()
    c.pending=null
    c.ticket=null
    c.scene?.destroy()
    c.scene=null
    const consent=$('#conformer-consent',c.root)
    if(consent) consent.checked=false
    $('#cf-preview',c.root)?.replaceChildren()
    c.root.closest('dialog')?.classList.remove('wide')
  }
  function destroy() {
    if(active) clear(active)
    active=null
  }
  function show(trigger,title,html,extra={}) {
    dialog(title,html,'cf-modal structure-modal batch-modal')
    return active={p:state.project,trigger,root:$('.cf-modal .modal-body'),...extra}
  }
  function message(c,text,jump=false) {
    const el=$('#cf-error',c.root)
    el.textContent=text
    if(jump) focus(el)
  }
  function update(c) {
    const n=c.ranks.length
    $('#cf-order').innerHTML=n?`<b>代表 ${sequence(c.ranks)}</b><small>${n} 帧 · 最多 ${5*n} 分钟${n<2?' · 仅原始值':''}</small>`:'请选择本轮代表序号'
    for(const el of $$('[data-act=conformerPick]',c.root)) {
      const rank=Number(el.dataset.rank),pos=c.ranks.indexOf(rank)
      el.setAttribute('aria-pressed',String(pos>=0))
      el.setAttribute('aria-label','代表序号 '+rank+(pos<0?'':'，批内第 '+(pos+1)+' 帧'))
      el.disabled=n>=4&&pos<0
    }
    $('[data-act=conformerPreview]').disabled=!n||Boolean(c.pending)
    $('[data-act=conformerClear]').disabled=!n
  }
  function open(trigger) {
    const p=state.project,r=p.results[Number(trigger.dataset.i)]
    if(state.step!==3||!eligible(p,r)) throw Error('无法核对所选的 RDKit 记录，请重新打开项目。')
    const c=show(trigger,'PBE0 复算 · 代表构象',pickHTML(r),{r,ranks:[]})
    update(c)
    focus($('[data-act=conformerPick]'))
  }
  function pick(c,button) {
    if(!c.r) return
    const rank=Number(button.dataset.rank),i=c.ranks.indexOf(rank)
    if(button.dataset.act==='conformerClear') c.ranks=[]
    else if(i>=0) c.ranks.splice(i,1)
    else if(c.ranks.length<4&&positive(rank)&&rank<=count(c.r)) c.ranks.push(rank)
    else return
    const had=!!(c.ticket||c.pending)
    clear(c)
    update(c)
    message(c,had?'顺序或选集已改变，请重新核对。':'')
    if(!c.ranks.length) focus($('[data-act=conformerPick]'))
  }
  function display(c,index) {
    const {v,xyz}=c.ticket,f=v.frames[index]
    if(!f) return
    for(const b of $$('[data-act=conformerFrame]',c.root))
      b.setAttribute('aria-pressed',String(Number(b.dataset.frame)===index))
    $('.cf-current').innerHTML=frameDetails(f)
    c.scene.set(xyz[index],`<h2>代表 ${f.rank}</h2><small>批内 ${f.position} / ${v.frames.length}</small>`,legend(xyz[index].atoms),'')
  }
  function expire(c,reason) {
    clear(c)
    if(c.r) update(c)
    else $('[data-act=conformerDownload]',c.root).disabled=true
    message(c,reason||(c.r?'预览已过期，请重新核对构型与预算。':'下载确认已过期，请关闭后重新核对本批结果。'),true)
  }
  async function preview(c) {
    if(!c.r||c.pending) return
    clear(c)
    const q=conformerRequest(c.p,c.r,c.ranks),expiry=Date.now()+600000
    const controller=c.pending=new AbortController()
    update(c)
    message(c,'正在核对本机原代表坐标、SDF 和计算条件…')
    try {
      const v=await api(endpoint(route+'preview'),q,false,controller.signal)
      if(!live(c)||c.pending!==controller) return
      const xyz=await checkConformerPreview(c.p,c.r,q,v)
      if(!live(c)||c.pending!==controller) return
      if(!ordered(q.ranks,c.ranks)||Date.now()>=expiry) return expire(c)
      c.ticket={q,v,xyz,expiry}
      c.root.closest('dialog').classList.add('wide')
      $('#cf-limits').open=false
      $('#cf-preview').innerHTML=previewHTML(v)
      c.scene=new Scene($('#cf-preview .scene'))
      display(c,0)
      const consent=$('#conformer-consent')
      if(consent) consent.onchange=()=>{$('[data-act=conformerRun]').disabled=!consent.checked}
      message(c,'')
      c.timer=setTimeout(()=>{if(live(c)&&c.ticket?.v===v) expire(c)},expiry-Date.now())
      c.pending=null
      update(c)
      focus($('.cf-info'))
      $('#cf-preview').scrollIntoView({block:'start'})
    } catch(err) {
      if(!live(c)||c.pending!==controller) return
      expire(c,err instanceof SyntaxError?'固定输入格式无效，请检查原文件。':err.message)
    }
  }
  function review(trigger) {
    const p=state.project,h=history(p).find(x=>x.run_id===trigger.dataset.runId)
    if(state.step!==3||!recordSource(p,h)) throw Error('本批记录与来源不符。请重新打开项目。')
    return busy('正在复核本批输入、日志和逐帧结果…',async()=>{
      const q={plan_id:plan,run_id:h.run_id},expiry=Date.now()+600000
      const v=await api(endpoint(route+'result'),q)
      if(state.project!==p||state.step!==3||!validConformerResult(p,h,v)||Date.now()>=expiry)
        throw Error('批次与原运行、计算设置或逐帧结果不符。请检查项目原件。')
      const c=show(trigger,'PBE0 复算 · 批次复核',conformerReport(v),{h,ticket:{v,q,expiry}})
      c.timer=setTimeout(()=>{if(live(c)) expire(c)},expiry-Date.now())
    })
  }
  function valid(c,t) {
    if(!t||Date.now()>=t.expiry||!token(t.v.preview_id)) return false
    if(c.h) return validConformerResult(c.p,c.h,t.v)
    return eligible(c.p,c.r)&&same(t.q,conformerRequest(c.p,c.r,c.ranks))&&same(t.v,t.q)&&
      $$('[data-act=conformerPick]',c.root).every(b=>(b.getAttribute('aria-pressed')==='true')===c.ranks.includes(Number(b.dataset.rank)))
  }
  function download(c,button) {
    const t=c.ticket,result=Boolean(c.h)
    if(!t||result!==(button.dataset.act==='conformerDownload')) return
    if(!valid(c,t)) return expire(c)
    return busy(result?'正在复核本批归档…':'正在核对固定输入…',async()=>{
      try {
        const blob=await api(endpoint(route+(result?'download':'inputs')),{...t.q,preview_id:t.v.preview_id},true)
        if(!live(c)||c.ticket!==t) return
        if(!valid(c,t)) return expire(c)
        const url=URL.createObjectURL(blob)
        downloadPath(url,`MolWeave-PBE0-${result?c.h.run_id:c.r.run_id+'-inputs'}.zip`)
        setTimeout(()=>URL.revokeObjectURL(url),60000)
        toast('已生成本批 ZIP。')
      } catch(err) {
        if(live(c)&&c.ticket===t) expire(c,err.message)
      }
    })
  }
  async function cancel(c,button) {
    if(!live(c)||!c.task||c.cancelled||button.disabled) return
    const note=$('#cf-cancel-note')
    button.disabled=true
    note.textContent='正在请求取消…'
    try {
      const reply=await api(endpoint(route+'cancel'),{plan_id:plan,job_id:c.task.id})
      if(!live(c)) return
      if(!sameJob(c.p,reply,c.task)) throw Error('任务标识不一致。')
      c.cancelled=true
      note.textContent='已收到回执，等待当前任务结束。最终状态以批次记录为准。'
    } catch(err) {
      if(!live(c)) return
      note.textContent='尚未确认取消。'+err.message
      button.disabled=false
    }
  }
  function run(previous,button) {
    const resume=button.dataset.act==='conformerResume'
    let request
    if(resume) {
      if(!previous.task||previous.running) return
    } else {
      const t=previous.ticket
      if(!previous.r||!t?.v.available||!$('#conformer-consent')?.checked) return
      if(!valid(previous,t)) return expire(previous)
      request={...t.q,preview_id:t.v.preview_id,consent:true}
    }
    const q=resume?previous.q:previous.ticket.q
    return busy('正在核对本机任务…',async()=>{
      const c=show(previous.trigger,'PBE0 复算 · 本机任务',`<div class="stack">
        <h3 class="row">${icon('spinner')} 代表 ${sequence(q.ranks)} · PBE0 / def2-SVP</h3>
        <small>RDKit 来源 ${q.source_run_id} · 串行 ${q.ranks.length} 帧 · 最多 ${q.ranks.length*5} 分钟</small>
        <p id="cf-progress" tabindex="-1"><span role="status" id="cf-state">${resume?'正在查询原任务…':'正在提交已授权的任务…'}</span>
          <span id="cf-elapsed"></span></p>
        <small>请保留本机服务。中途取消或任何帧失败均不比较相对能。</small>
        <div id="cf-cancel-note" role="status"></div>
        <div class="row end"><button id="cf-cancel" class="outline danger" type="button" disabled>请求取消本批</button></div>
      </div>`,{running:true,q,task:previous.task,start:previous.start||Date.now(),cancelled:previous.cancelled})
      $('.cf-modal header [data-act=close]').disabled=true
      const stop=$('#cf-cancel')
      stop.onclick=()=>cancel(c,stop)
      focus($('#cf-progress'))
      const poll=()=>api('/api/jobs/'+c.task.id)
      try {
        let j=resume?await poll():await api(endpoint(route+'run'),request)
        while(live(c)) {
          if(!sameJob(c.p,j,c.task)) throw Error('无法核对任务归属。')
          c.task=j
          if(!['queued','running'].includes(j.status)) break
          if(!c.cancelled&&!$('#cf-cancel-note').textContent) stop.disabled=false
          $('#cf-state').textContent=j.message||'正在处理'
          $('#cf-elapsed').textContent=' · '+Math.floor((Date.now()-c.start)/1000)+' 秒'
          await new Promise(resolve=>setTimeout(resolve,1000))
          if(!live(c)) return
          j=await poll()
        }
        if(!live(c)) return
        stop.disabled=true
        const p=await api(endpoint())
        if(!live(c)) return
        if(p.id!==c.p.id||p.selected_plan_id!==plan) throw Error('项目或方案已改变。')
        const row=history(p).find(h=>h.run_id===j.conformer_batch_id)
        const matched=row&&recordSource(p,row)&&same(row,q)&&(row.status==='success')===(j.status==='success')
        load(p,3,true,true,state.figure)
        if(!matched) return toast('未能核对本批归档。请检查本机项目记录。'+(j.status==='success'?'':j.message||''),true)
        $('#conformer-log').open=true
        const link=$(`[data-act=conformerResult][data-run-id="${row.run_id}"]`)
        link.scrollIntoView({block:'center'})
        setTimeout(()=>{if(link.isConnected&&state.project===p&&!$('dialog').open) link.focus({preventScroll:true})},0)
        toast(row.status==='success'?'计算已结束。点击「核对结果」复核本批数据。':'本批'+statuses[row.status]+'，请查看诊断。',row.status!=='success')
      } catch(err) {
        if(!live(c)) return
        const rejected=!c.task&&[403,409,422].includes(err.httpStatus)
        show(c.trigger,rejected?'本次未启动':'任务状态待核对',`<div class="stack">${warnings([err.message])}
          <p>${rejected?'请核对项目和选集后重新预览。':c.task?'可继续查询原任务，不会重新提交计算。':'未收到有效任务回执。请重新打开历史项目核对记录，避免重复提交。'}</p>
          <div class="row wrap end">${btn('close','关闭','','outline')}${c.task?btn('conformerResume','继续查询原任务','reset','primary'):''}</div>
        </div>`,{task:c.task,start:c.start,cancelled:c.cancelled,q})
      }
    })
  }
  const action=fn=>b=>{if(live(active)&&!active.running&&active.root.contains(b)) return fn(active,b)}
  return {destroy,get trigger(){return active?.trigger},get running(){return Boolean(active?.running)},actions:{
    conformerOpen:open,conformerResult:review,conformerPick:action(pick),conformerClear:action(pick),
    conformerPreview:action(preview),conformerInputs:action(download),conformerDownload:action(download),
    conformerFrame:action((c,b)=>{if(c.ticket?.xyz) display(c,Number(b.dataset.frame))}),
    conformerRun:action(run),conformerResume:action(run)
  }}
}
