// A separate execution permit, never inferred from a plan, a worksheet or a download.
import {compareChoice,comparison} from './metal-compare.js'
import {$,btn,esc,warnings} from './ui.js'
import {digest,sha,kjMolPerEh} from './precision.js'

const validMethod=m=>m==='pbe'||m==='pbe0'
const id=x=>typeof x==='string'&&/^[a-f0-9]{12}$/.test(x)
const permit=x=>typeof x==='string'&&/^[A-Za-z0-9_-]{32}$/.test(x)
const text=x=>typeof x==='string'&&x.length<=2048
const count=(x,max)=>Number.isInteger(x)&&x>0&&x<=max
const check=ok=>{if(!ok) throw Error('两态试算与原件、条件或所选记录不一致。请重开项目核对，勿使用旧读数。')}
const sameSet=(a,b)=>Array.isArray(a)&&a.length===b.length&&new Set(a).size===b.length&&b.every(n=>a.includes(n))
const close=(a,b)=>Number.isFinite(a)&&Math.abs(a-b)<1e-8
const status={success:'已保存',cancelled:'已取消',failed:'失败',timeout:'超时'}
const method=m=>m.toUpperCase()+' / def2-SVP'
const button=(kind,label,css='outline',attrs='')=>btn('metal'+kind,label,'',css,attrs)
const signed=n=>(n>0?'+':'')+n
const brief=n=>Math.abs(n)<.0005&&n!==0?n.toExponential(3):n.toFixed(3)
const focus=(node,block='nearest')=>{node.focus({preventScroll:true});node.scrollIntoView({block})}

function verifyModel(s,selection,v) {
  const a=s.atoms,oxygen=a.flatMap((atom,i)=>atom.element==='O'?[i+1]:[])
  check(s.charge===2&&a.length===19&&oxygen.length===6&&a[selection.center-1]?.element==='Fe'&&
    a.filter(atom=>atom.element==='H').length===12&&selection.oxidation===2&&selection.closed_shell_ligands===true&&
    sameSet(selection.multiplicities,[1,5])&&sameSet(selection.donors,oxygen)&&
    sha(v.source_sha256)&&sha(v.xyz_sha256)&&v.source_sha256===s.source_sha256&&v.xyz_sha256===s.xyz_sha256&&
    validMethod(v.method)&&Array.isArray(v.warnings)&&v.warnings.every(text)&&Array.isArray(v.waters)&&
    sameSet(v.waters.map(w=>w.oxygen),oxygen)&&
    sameSet(v.waters.flatMap(w=>w.hydrogens),a.flatMap((atom,i)=>atom.element==='H'?[i+1]:[])))
  const settings={xc:v.method==='pbe'?'pbe,pbe':'pbe0',basis:'def2-svp',auxbasis:'def2-universal-jkfit',
    pyscf:'2.15.0',threads:1,memory_mb:1152,timeout_seconds:1800,grid_level:2,max_cycle:90,conv_tol:1e-8,init_guess:'atom'}
  check(Object.entries(settings).every(([key,value])=>v.settings?.[key]===value))
  for(const w of v.waters) {
    const o=a[w.oxygen-1],distance=t=>Math.hypot(o.x-t.x,o.y-t.y,o.z-t.z)
    check(close(w.fe_o,distance(a[selection.center-1]))&&Array.isArray(w.hydrogens)&&w.hydrogens.length===2&&
      Array.isArray(w.oh)&&w.oh.length===2&&w.hydrogens.every((n,i)=>close(w.oh[i],distance(a[n-1])))&&
      Number.isFinite(w.angle)&&w.angle>0&&w.angle<180)
    const [u,t]=w.hydrogens.map(n=>a[n-1])
    const dot=['x','y','z'].reduce((sum,k)=>sum+(u[k]-o[k])*(t[k]-o[k]),0)
    check(close(dot/(distance(u)*distance(t)),Math.cos(w.angle*Math.PI/180)))
  }
}

export function validatePairPreview(s,q,v) {
  check(q.plan_id==='metal-dft'&&permit(q.worksheet_id)&&q.source_sha256===s.source_sha256&&
    q.method===v?.method&&text(v.detail)&&typeof v.ready==='boolean'&&
    (v.ready?permit(v.preview_id)&&v.preview_id!==q.worksheet_id&&count(v.expires_in,600):v.preview_id===null))
  verifyModel(s,q,v)
  return v
}

export function validatePairResult(s,row,v) {
  check(row.status==='success'&&id(row.run_id)&&sha(v?.record_sha256)&&
    ['run_id','method','created_at','source_sha256'].every(k=>row[k]===v[k])&&
    v.versions?.pyscf===v.settings?.pyscf&&['libxc','numpy','scipy'].every(k=>text(v.versions[k])&&v.versions[k])&&
    Array.isArray(v.states)&&v.states.length===2)
  verifyModel(s,v.selection,v)
  for(const [i,t] of v.states.entries()) {
    check(t.converged===true&&t.multiplicity===(i?5:1)&&t.spin===(i?4:0)&&t.formalism===(i?'UKS':'RKS')&&
      t.n_alpha===(i?44:42)&&t.n_beta===(i?40:42)&&t.target_s2===(i?6:0)&&Number.isFinite(t.s2)&&
      t.s2>=t.target_s2-1e-8&&t.s2<=t.target_s2+t.n_beta+1e-8&&(i!==0||t.s2===0)&&
      close(t.s2_deviation,t.s2-t.target_s2)&&count(t.grid_points,2000000)&&Number.isFinite(t.energy_eh)&&
      count(t.cycles,v.settings.max_cycle)&&Array.isArray(t.trace)&&t.trace.length===t.cycles&&
      t.trace.every((r,j)=>r.cycle===j+1&&Number.isFinite(r.energy_eh)))
  }
  // Post-SCF energies are authoritative. The final callback can legitimately differ.
  const diff=v.states[1].energy_eh-v.states[0].energy_eh
  check(v.delta_eh===diff&&v.delta_kj_mol===diff*kjMolPerEh)
  return v
}

function jobCheck(v,p,previous) {
  check(typeof v?.id==='string'&&/^[a-f0-9]{32}$/.test(v.id)&&v.project_id===p.id&&id(v.metal_run_id)&&
    ['running','queued','success','failed'].includes(v.status)&&text(v.message)&&
    (!previous||(previous.id===v.id&&previous.metal_run_id===v.metal_run_id)))
  return v
}

export function pairChoice(q,element,plan=q.plan_id) {
  if(element!=='Fe') return '<small>本机两态试算只支持 Fe(II) 的特定水配位模型。当前中心仍可核对和下载准备单。</small>'
  if(plan==='metal-casscf') return '<small>多参考方案仅供规划。六水合铁(II) 初筛需从金属 DFT 方案的准备单进入。</small>'
  if(q.plan_id!=='metal-dft') return '<p class="mp-callout">六水合铁(II) 试算需先选定金属 DFT 方案，再预览准备单。多参考方案仅供规划。</p>'
  return `<section class="mp-callout">
    <strong>可选 · 本机试算两态</strong>
    <small>只限气相 [Fe(H₂O)₆]²⁺、Fe(II)、六个氧供体、假设配体闭壳层，M = 1 和 5。下载准备包不授权计算。</small>
    <div class="row wrap">
      <select id="mp-method" aria-label="两态试算方法">
        <option value="">选择一种方法</option><option value="pbe">PBE / def2-SVP</option><option value="pbe0">PBE0 / def2-SVP</option>
      </select>
      ${button('RunPreview','核对试算条件','outline','disabled')}
    </div>
    <small>PBE 成本较低，PBE0 含 25% 精确交换。此处固定用较小的基组初筛，不加 D3。</small>
    <div id="mp-feedback" class="ms-error" role="status" tabindex="-1"></div>
  </section>`
}

function evidence(v) {
  const fmt=n=>Number(n.toFixed(5))
  return `<details id="mp-proof"><summary>六个水分子、设置、指纹与限制</summary>
    <small>按 XYZ 原序从 1 编号。距离单位 Å，角度单位 °。下列为近似读数。</small>
    <ul>${v.waters.map(w=>`<li>O${w.oxygen} · Fe–O ${fmt(w.fe_o)}<br>
      ${w.hydrogens.map((n,i)=>`H${n}–O ${fmt(w.oh[i])}`).join('，')} · H–O–H ${fmt(w.angle)}°</li>`).join('')}</ul>
    <p>xc = ${v.settings.xc} · 球谐基，不用赝势、对称性或检查点。两态各自从 atom 初猜开始，网格 2，SCF 阈值 10⁻⁸ Eh，最多各 90 轮。</p>
    <p>原件 SHA-256 <code>${v.source_sha256}</code></p>
    <p>规范 XYZ SHA-256 <code>${v.xyz_sha256}</code></p>
    ${v.versions?`<p>PySCF ${v.versions.pyscf} · Libxc ${esc(v.versions.libxc)} · NumPy ${esc(v.versions.numpy)} · SciPy ${esc(v.versions.scipy)}</p>
      <p>记录 SHA-256 <code>${v.record_sha256}</code></p>`:''}
    ${warnings(v.warnings)}
  </details>`
}

const limit='仅比较同一气相几何的垂直电子能。未做优化、溶剂或热修正，不能判定基态、自由能或稳定性。'
function review(v,q) {
  return `<div class="row wrap between">
      <h3 tabindex="-1">${method(v.method)} · 垂直试算</h3>${button('RunBack','返回准备单','text')}
    </div>
    ${!v.ready?`<p id="mp-engine" class="ms-error">${esc(v.detail)}</p>`:''}
    <p>Fe${q.center} · 形式氧化数 +2 · 总电荷 +2 · 84 电子<br>
      水配体按闭壳层 · 供体 ${q.donors.map(n=>'O'+n).join('、')}。同一原件 <b>${v.source_sha256.slice(0,12)}…</b></p>
    <div class="mp-callout">
      <strong>ΔE = E(M=5) − E(M=1)</strong>
      <p>先算 RKS 单重态（42α / 42β），再算 UKS 五重态（44α / 40β）。PySCF 的 spin = M − 1，分别为 0、4。</p>
      <small>${limit}</small>
    </div>
    <p>用极化双 ζ 基组控制初筛成本，配合 def2-universal-jkfit 密度拟合。自旋差对交换比例和初猜敏感。未加 D3，未执行规划中的大基组或多参考计算。</p>
    <p>需要本机 PySCF ${v.settings.pyscf} · 1 线程 · 1152 MB 软参数（非进程内存上限）· 两态合计限时 ${v.settings.timeout_seconds/60} 分钟。</p>
    ${evidence(v)}
    ${v.ready?`<p id="mp-engine">${esc(v.detail)}</p>`:''}
    ${v.ready?`<p>关窗不停算。到「两态计算记录」查看进度或取消。记录留在本机，不随普通报告导出。</p>
      <label class="check"><input type="checkbox" id="mp-confirm">我已核对原件和设置，同意本次运行两次单点并在本机保存坐标、参数、日志和结果。</label>
      ${button('Run','启动本机两态试算','primary','disabled')}`:
      '<p>目前不能启动。仍可返回下载准备包，或从「两态计算记录」重核已保存的结果。</p>'}`
}

function result(v,rows) {
  const delta=v.delta_kj_mol
  const direction=delta===0?'两态读数相同':delta<0?'五重态电子能较低':'单重态电子能较低'
  return `<article id="mp-result">
    <div class="row wrap between">
      <h3 tabindex="-1">${method(v.method)} · 两态均已收敛</h3>
      ${button('Refresh','返回记录','text')}
    </div>
    <div class="mp-callout">
      <strong>ΔE = E(M=5) − E(M=1)</strong>
      <div id="mp-delta">${delta>0?'+':''}${brief(delta)} kJ/mol</div>
      <p>本次固定结构上，${direction}。${limit}</p>
      <small>原值 ${signed(v.delta_eh)} Eh · ${signed(delta)} kJ/mol</small>
    </div>
    ${compareChoice(v,rows)}
    <small>已重核原件、占据和能量 · ${v.run_id} · ${esc(v.created_at)}</small>
    <p>Fe${v.selection.center} · 形式氧化数 +2 · 总电荷 +2 · 84 电子 · 供体 ${v.selection.donors.map(n=>'O'+n).join('、')}</p>
    <div class="mp-states">${v.states.map(t=>`<section>
      <h3>${t.formalism} · M = ${t.multiplicity}${t.multiplicity===1?' 单重态':' 五重态'}</h3>
      <strong>${t.energy_eh} Eh</strong>
      <p>Nα / Nβ = ${t.n_alpha} / ${t.n_beta} · spin = ${t.spin}</p>
      <p>⟨S²⟩ ≈ ${Number(t.s2.toPrecision(7))} ℏ²<br>目标 ${t.target_s2} · 偏差 ≈ ${signed(Number(t.s2_deviation.toPrecision(5)))}</p>
      <details><summary>${t.cycles} 轮 SCF · ${t.grid_points} 个网格点</summary>
        <small>原值 ⟨S²⟩ = ${t.s2} ℏ²，偏差 ${signed(t.s2_deviation)} ℏ²。</small>
        <small>初猜 atom。收敛后额外计算，最终能量可与末轮回调不同。</small>
        <div class="ms-scroll" role="region" aria-label="${t.formalism} 收敛过程" tabindex="0"><table>
          <thead><tr><th>轮次</th><th>回调能量 / Eh</th></tr></thead><tbody>
          ${t.trace.map(r=>`<tr><td>${r.cycle}</td><td>${r.energy_eh}</td></tr>`).join('')}</tbody></table></div>
      </details>
    </section>`).join('')}</div>
    ${Math.abs(v.states[1].s2_deviation)>1e-8?warnings(['五重态 ⟨S²⟩ 偏离目标 6，提示自旋污染。偏差不能直接换算成能量误差。']):''}
    <p>请结合 ⟨S²⟩ 和占据复核。SCF 收敛不能排除其他解。</p>
    <small>密度拟合 def2-universal-jkfit，未加 D3。仅作有限基组初筛，对泛函、初猜和结构敏感。</small>
    ${evidence(v)}
  </article>`
}

// Both the worksheet and the short-lived run permit must still be current.
export function trialActions({api,live,ready,start,fail,readForm,records}) {
  const revoke=(c,id)=>{
    if(permit(id)) api(c.url+'run-revoke',{preview_id:id}).catch(()=>{})
  }
  function discard(c) {
    clearTimeout(c.runTimer)
    revoke(c,c.trial?.preview_id)
    c.trial=null
  }
  function feedback(c,message) {
    const node=$('#mp-feedback',c.root)
    node.textContent=message
    if(message) focus(node)
  }
  function back(c,message='') {
    discard(c)
    $('#mp-panel',c.root).replaceChildren()
    $('#ms-summary',c.root).hidden=false
    if(message) feedback(c,message)
    else focus($('#mp-method',c.root))
  }
  function change(c,el) {
    if(el.id==='mp-method') {
      if(c.trial) back(c)
      feedback(c,'')
      $('[data-act=metalRunPreview]',c.root).disabled=!validMethod(el.value)
    }
    if(el.id==='mp-confirm'&&c.trial)
      $('[data-act=metalRun]',c.root).disabled=!el.checked
  }
  function request(c) {
    const q=readForm(c),m=$('#mp-method',c.root).value
    check(Date.now()<c.expires&&JSON.stringify(q)===JSON.stringify(c.body)&&
      c.plan==='metal-dft'&&q.plan_id==='metal-dft'&&validMethod(m))
    return {...q,method:m,worksheet_id:c.view.preview_id}
  }
  async function preview(c) {
    const op=start(c,'trial'),issued=Date.now()
    let v
    try {
      const q=request(c)
      v=await api(c.url+'run-preview',q)
      if(!live(c)||c.op!==op) return revoke(c,v.preview_id)
      validatePairPreview(c.s,q,v)
      check(JSON.stringify(request(c))===JSON.stringify(q))
      const expires=v.ready?Math.min(c.expires,issued+1000*v.expires_in):c.expires
      check(expires>Date.now())
      c.trial={...v,q,expires}
      c.runTimer=setTimeout(()=>{
        if(live(c)&&c.trial?.q===q) back(c,'试算许可已过期，请重新核对条件。')
      },expires-Date.now())
      $('#ms-confirm',c.root).checked=false
      $('[data-act=metalExport]',c.root).disabled=true
      $('#ms-summary',c.root).hidden=true
      $('#mp-panel',c.root).innerHTML=review(v,q)
      ready(c)
      focus($('#mp-panel h3',c.root),'start')
    } catch(e) {
      revoke(c,v?.preview_id)
      if(!live(c)||op!==c.op) return
      if([403,409].includes(e.httpStatus)) return fail(c,e)
      ready(c)
      feedback(c,e.message+' 仍可修改选择或只下载准备包。')
    }
  }
  async function run(c) {
    const v=c.trial
    if(!v?.ready||!$('#mp-confirm',c.root)?.checked) return
    const op=start(c,'run')
    c.stop.hidden=true
    try {
      check(Date.now()<v.expires&&JSON.stringify(request(c))===JSON.stringify(v.q))
      clearTimeout(c.timer)
      clearTimeout(c.runTimer)
      const job=await api(c.url+'run',{...v.q,preview_id:v.preview_id,confirmed:true})
      if(!live(c)||c.op!==op) return
      c.trial=c.view=null
      jobCheck(job,c.p)
      return records.open(c.trigger,job)
    } catch(e) {
      if(live(c)&&c.op===op) {
        if(!e.httpStatus) e.message+=' 若已提交，请先到「两态计算记录」确认任务状态。'
        fail(c,e)
      }
    }
  }
  return {discard,change,back,preview,run}
}

export function pairRecords({state,api,dialog,endpoint,downloadPath}) {
  let current
  const live=c=>current===c&&c.root.isConnected&&c.p===state.project&&c.step===state.step&&
    c.q.updated_at===c.p.updated_at&&c.p.selected_plan_id==='metal-dft'
  const review=comparison({api,live,loading,error,focus,verify:validatePairResult,downloadPath})
  function destroy() {
    if(!current) return
    review.discard(current)
    clearTimeout(current.timer)
    current.op?.abort()
    current=null
  }
  function loading(c,message) {
    const op=c.op=new AbortController()
    c.root.innerHTML='<p tabindex="-1" role="status">'+esc(message)+'</p>'
    focus(c.root.firstElementChild)
    return op
  }
  function error(c,e) {
    c.op=null
    clearTimeout(c.timer)
    c.root.innerHTML=`<p tabindex="-1" class="ms-error" role="alert">${esc(e.message)}</p>
      <p>请检查本机服务和保存的原件，再刷新记录。若已更新项目，请从历史项目重开。不要重复提交。</p>
      ${button('Refresh','刷新记录')}`
    focus(c.root.firstElementChild)
  }
  async function read(c,row) {
    review.discard(c)
    const op=loading(c,'正在重核原始结构与两态记录…')
    try {
      const data=await api(c.url+'result',{...c.q,run_id:row.run_id},false,op.signal)
      if(!live(c)||op!==c.op) return
      validatePairResult(c.s,row,data)
      c.op=null
      c.base=data
      c.root.innerHTML=result(data,c.rows)
      focus($('#mp-result h3',c.root))
    } catch(e) {if(live(c)&&op===c.op) error(c,e)}
  }
  async function list(c,completed) {
    review.discard(c)
    c.base=null
    const op=loading(c,'正在读取本机两态计算记录…')
    try {
      const v=await api(c.url+'history',c.q,false,op.signal)
      if(!live(c)||op!==c.op) return
      if(v.active) {
        check(['queued','running'].includes(v.active.status))
        return monitor(c,jobCheck(v.active,c.p))
      }
      const s=c.p.structures[0]
      const source=await digest(c.p.systems[0].text),xyz=await digest(s.xyz)
      if(!live(c)||op!==c.op) return
      c.s={atoms:s.atoms,charge:s.charge,source_sha256:source,xyz_sha256:xyz}
      check(Array.isArray(v.history)&&v.max_runs===16&&v.history.length<=v.max_runs&&
        new Set(v.history.map(r=>r.run_id)).size===v.history.length&&v.history.every(r=>
          id(r.run_id)&&validMethod(r.method)&&typeof r.status==='string'&&Object.hasOwn(status,r.status)&&text(r.message)&&
          text(r.created_at)&&sha(r.source_sha256)))
      c.rows=v.history
      c.op=null
      const row=c.rows.find(r=>r.run_id===completed?.metal_run_id)
      if(completed?.status==='success'&&row?.status==='success'&&row.source_sha256===source) return read(c,row)
      c.root.innerHTML=`<div class="row wrap between"><h3 tabindex="-1">本机留存 ${c.rows.length} / ${v.max_runs} 次</h3>
        ${button('Refresh','刷新记录','text')}</div>
        <p>只在本机重读，不运行 PySCF。在成功项点「重核原件」，可看能差、比较 PBE 和 PBE0 或下载复核包。普通报告不含这些记录。</p>
        ${completed?`<p role="status">${esc(completed.message)}</p>`:''}
        ${!c.rows.length?'<p>暂无记录。可在准备单中预览两态，核对条件后另行授权试算。</p>':''}
        ${c.rows.map(r=>`<article class="mp-record">
          <div class="row wrap between"><strong>${method(r.method)} · ${status[r.status]}</strong>
            ${r.status==='success'&&r.source_sha256===source?button('Read','重核原件','outline',`data-run="${r.run_id}"`):''}</div>
          <small>${esc(r.created_at)} · ${r.run_id}</small>
          ${r.source_sha256!==source?'<p class="ms-error">原件指纹不一致，请检查本机备份。</p>':''}
          ${r.status!=='success'?`<p>${esc(r.message)} · 无可比较的两态结果。</p>`:''}
        </article>`).join('')}`
      focus($('h3',c.root))
    } catch(e) {if(live(c)&&op===c.op) error(c,e)}
  }
  function monitor(c,job) {
    c.op=null
    c.job=job
    if(['success','failed'].includes(job.status)) return list(c,job)
    if(!$('#mp-progress',c.root)) {
      c.root.innerHTML=`<h3 tabindex="-1">本机两态试算 · ${job.metal_run_id}</h3>
        <p id="mp-progress" class="mp-callout" role="status"></p>
        <p>两态串行，均收敛并通过核对后才显示能差。关闭窗口不停止计算，可从「两态计算记录」找回。</p>
        ${button('Cancel','取消本次计算')}`
      focus($('h3',c.root))
    }
    const progress=$('#mp-progress',c.root)
    if(progress.textContent!==job.message) progress.textContent=job.message
    c.timer=setTimeout(()=>update(c,false),900)
  }
  async function update(c,cancel) {
    clearTimeout(c.timer)
    c.op?.abort()
    const op=c.op=new AbortController(),j=c.job
    if(cancel) {
      $('[data-act=metalCancel]',c.root).disabled=true
      $('#mp-progress',c.root).textContent='正在申请取消，等待本机确认…'
    }
    try {
      const next=cancel?await api(c.url+'cancel',{...c.q,job_id:j.id,run_id:j.metal_run_id}):
        await api('/api/jobs/'+j.id,undefined,false,op.signal)
      if(live(c)&&op===c.op) return monitor(c,jobCheck(next,c.p,j))
    } catch(e) {if(live(c)&&op===c.op) error(c,e)}
  }
  function open(trigger,job) {
    const p=state.project
    if(p?.selected_plan_id!=='metal-dft') return
    dialog('两态计算记录','<div id="mp-history"></div>','ms-modal mp-modal')
    const c=current={trigger,p,step:state.step,root:$('#mp-history'),q:{updated_at:p.updated_at,plan_id:p.selected_plan_id},url:endpoint('/metal-spin/')}
    c.root.oninput=e=>review.change(c,e.target)
    return job?monitor(c,job):list(c)
  }
  function act(el) {
    const c=current
    if(!c||!live(c)||!c.root.contains(el)) return
    if(el.dataset.act==='metalCancel') return update(c,true)
    if(c.op) return
    if(el.dataset.act==='metalCompare') return review.preview(c)
    if(el.dataset.act==='metalCopy') return review.copy(c)
    if(el.dataset.act==='metalDownload') return review.download(c)
    if(el.dataset.act==='metalRefresh') return list(c)
    const row=c.rows?.find(r=>r.run_id===el.dataset.run)
    if(el.dataset.act==='metalRead'&&row?.status==='success'&&row.source_sha256===c.s.source_sha256) return read(c,row)
  }
  return {act,open,destroy,get trigger(){return current?.trigger}}
}
