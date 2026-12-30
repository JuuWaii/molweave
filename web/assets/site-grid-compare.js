// Both batches stay in their original projects. The service is responsible for
// proving compatibility and for calculating all differences from printed values.
import {$,btn,esc,option} from './ui.js'
import {shortIds} from './frame-energy.js'
import {sha} from './precision.js'
import {currentRelease,supportedFrom} from './releases.js'
import {grids,steps,siteTime,validGridPoint,difference} from './site-grid.js'

const archive='MolWeave-site-grid-compare.zip'
const invalid='返回的批次、原件或同档数值与当前选择不符。请重新读取成功批次。'
const expired='比较许可已过期。请重新核对两批原件。'
const plans={pbe:'cp2k-pbe',d3:'cp2k-pbe-d3'}
const names={pbe:'PBE',d3:'PBE-D3'}
const keys=Object.keys(plans)
const peer=id=>id===plans.pbe?'d3':'pbe'
const run=id=>typeof id==='string'&&/^[0-9a-f]{12}$/.test(id)
const ticket=id=>typeof id==='string'&&/^[\w-]{32}$/.test(id)
const timestamp=s=>typeof s==='string'&&s.length<=48&&Number.isFinite(Date.parse(s))
const plain=s=>typeof s==='string'&&s.length<=1024&&!/[\p{Cc}\p{Cf}]/u.test(s)
const list=(a,n)=>Array.isArray(a)&&a.length===n
const pair=a=>list(a,2)&&a[0]!==a[1]&&a.every(s=>typeof s==='string'&&/^s[1-8]$/.test(s))
const order=systems=>'A '+systems[0]+' → B '+systems[1]
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)

export function comparisonProjects(projects,id,plan) {
  const ids=shortIds([...projects.map(p=>p.id),id])
  const others=new Map()
  for(const p of projects) {
    if(p.id!==id&&ids.has(p.id)&&p.selected_plan_id===plans[peer(plan)]&&timestamp(p.updated_at))
      others.set(p.id,{short:ids.get(p.id),updated:p.updated_at})
  }
  return {short:ids.get(id),others}
}

export function validOptions(v,request) {
  return v?.other_project_id===request.other_project_id&&v.plan_id===plans[peer(request.plan_id)]&&
    sha(v.revision_sha256)&&Array.isArray(v.batches)&&v.batches.length<=8&&
    v.batches.every(b=>run(b?.id)&&timestamp(b.created_at)&&pair(b.systems)&&sha(b.batch_sha256))&&
    new Set(v.batches.map(b=>b.id)).size===v.batches.length
}

function validMethod(m,key,local,other) {
  const s=local.source
  if(m?.plan_id!==plans[key]||!run(m.run_id)||!run(m.site_grid_run_id)||!timestamp(m.created_at)||
    !supportedFrom('0.19.0').includes(m.project_version)||!pair(m.systems)||
    ![m.batch_sha256,m.registration_sha256,m.receipt_sha256,m.evidence_sha256,m.installation_sha256].every(sha)||
    !list(m.points,8)) return false
  if(m.plan_id===s.plan_id) {
    return m.site_grid_run_id===local.local.id&&m.run_id===s.run_id&&m.project_version===s.project_version&&
      m.created_at===local.local.created_at&&same(m.systems,s.records.map(r=>r.system_id))&&
      m.batch_sha256===local.batch_sha256&&m.receipt_sha256===local.receipt_sha256&&
      m.evidence_sha256===local.local.evidence_sha256&&m.installation_sha256===local.local.installation_sha256&&
      m.registration_sha256===s.registration_sha256&&same(m.points,local.points)
  }
  const source={controls:s.controls,records:s.records.map((r,i)=>({...r,system_id:m.systems[i]}))}
  return m.site_grid_run_id===other.id&&m.created_at===other.created_at&&
    m.batch_sha256===other.batch_sha256&&same(m.systems,other.systems)&&
    m.points.every((p,i)=>validGridPoint(p,i,source,true)&&same(p.orbitals,local.points[i].orbitals)&&
      same(p.pw_meshes,local.points[i].pw_meshes))
}

// Check decimal identities independently of Binary64 display precision.
// The current method can be either side. Never infer the sign from UI order.
export function validComparison(v,local,other) {
  const s=local.source
  if(v?.schema!=='site-grid-compare-v1'||v.version!==currentRelease||v.kj_mol_per_eh!==s.kj_mol_per_eh||
    !ticket(v.preview_id)||v.preview_id===local.preview_id||!Number.isInteger(v.expires_in)||v.expires_in<1||
    v.expires_in>600||!sha(v.receipt_sha256)||!list(v.rows,4)||!list(v.changes,5)||
    !Array.isArray(v.warnings)||v.warnings.length>32||!v.warnings.every(plain)||
    !keys.every(k=>validMethod(v.methods?.[k],k,local,other))) return false
  const points=keys.flatMap(k=>v.methods[k].points)
  if(!points.every(p=>list(p.pw_meshes,4)&&p.pw_meshes.every(m=>list(m,3)&&
    m.every(n=>Number.isSafeInteger(n)&&n>0&&n<10000000)))) return false
  if(['input_sha256','output_sha256'].some(field=>new Set(points.map(p=>p[field])).size!==16)) return false
  const byKey=new Map()
  for(const [i,[key,c,r]] of grids.entries()) {
    const row=v.rows[i]
    if(row?.key!==key||row.cutoff_ry!==c||row.rel_cutoff_ry!==r||!keys.every(k=>{
      const p=v.methods[k].points
      return difference(row[k],p[2*i+1].energy_printed,p[2*i].energy_printed,s)
    })||!difference(row.delta,row.d3.exact_eh,row.pbe.exact_eh,s)) return false
    byKey.set(key,row.delta.exact_eh)
    if(!difference(row.vs_base,byKey.get(key),byKey.get('a'),s)) return false
  }
  return v.changes.every((t,i)=>{
    const [a,b]=steps[i]
    return t?.from===a&&t.to===b&&plain(t.label)&&difference(t.change,byKey.get(b),byKey.get(a),s)
  })
}

const kj=x=>(x.kj_mol>0?'+':'')+Number(x.kj_mol.toPrecision(8))
const eh=x=>(x.eh>0&&!x.exact_eh.startsWith('+')?'+':'')+esc(x.exact_eh)+' Eh'
const measure=x=>`<b>${kj(x)} kJ/mol</b><small>${eh(x)}</small>`
const grid=r=>`${r.key} · ${r.cutoff_ry} / ${r.rel_cutoff_ry}`
function conclusion(rows) {
  const pos=rows.some(r=>r.delta.eh>0),neg=rows.some(r=>r.delta.eh<0)
  if(!pos&&!neg) return '四档的 δ 都为零'
  const sign=pos?'增大':'减小'
  if(pos&&neg) return 'δ 在不同网格下有正有负'
  if(rows.some(r=>!r.delta.eh)) return '部分档位的 δ 为零，其余档位的 Δ '+sign
  return '加入 D3 后，四档的 Δ 均'+sign
}
function evidence(m,key) {
  return `<section class="sg-core">
    <b>${names[key]} · ${order(m.systems)} · 本机批次 ${m.site_grid_run_id}</b>
    <small>项目版本 ${m.project_version} · 原运行 ${m.run_id} · ${esc(siteTime(m.created_at))}</small>
    <div class="site-hashes">登记 ${m.registration_sha256}<br>批次 ${m.batch_sha256}<br>原件 ${m.evidence_sha256}<br>安装 ${m.installation_sha256}<br>单批回执 ${m.receipt_sha256}</div>
    ${m.points.map(p=>`<details class="sgc-point" data-sgc-point="${key}-${p.folder}">
      <summary>${grid(p)} Ry · ${p.role} (${p.system_id}) · ${esc(p.energy_printed)} Eh</summary>
      <small>${p.folder} / run.out · 能量第 ${p.evidence_lines.energy} 行 · SCF 第 ${p.evidence_lines.scf} 行 · 受力第 ${p.evidence_lines.forces} 行</small>
      <small>CUTOFF 第 ${p.evidence_lines.cutoff} 行 · REL_CUTOFF 第 ${p.evidence_lines.rel_cutoff} 行 · k 点第 ${p.evidence_lines.k_mesh} 行 · EPS_SCF 第 ${p.evidence_lines.eps_scf} 行</small>
      <small>四层网格点数　${p.pw_meshes.map(m=>m.join(' × ')).join('，')}</small>
      <small>电子数 ${p.orbitals.electrons}（第 ${p.evidence_lines.electrons} 行） · SCF ${p.scf_steps} 步 · 最大原子力 ${p.max_force} Eh/bohr · 原子 ${p.max_atoms.join('、')}</small>
      <div class="site-hashes">input.inp ${p.input_sha256}<br>run.out ${p.output_sha256}<br>受力 ${p.forces_sha256}</div>
    </details>`).join('')}
  </section>`
}

export function selectedGrid(v,i) {
  const r=v.rows[i]
  const change=['基准档','只提高 CUTOFF','只提高 REL_CUTOFF','两项都提高'][i]
  return `<b>${grid(r)} Ry · ${change}</b>
    <div class="sgc-detail">${keys.map(key=>{
      const p=v.methods[key].points
      return `<div><div>${names[key]} · Δ</div>${measure(r[key])}
        ${p.slice(i*2,i*2+2).map(x=>`<small>${x.role} (${x.system_id})　${esc(x.energy_printed)} Eh</small>`).join('')}</div>`
    }).join('')}</div>
    <div class="sgc-detail"><div>两种方法之差 δ${measure(r.delta)}</div><div>${i?`与 a 档之差 δ${r.key} − δa`:'基准档自身变化'}${measure(r.vs_base)}</div></div>`
}

export function comparisonResult(v) {
  const scale=Math.max(...v.rows.map(r=>Math.abs(r.delta.kj_mol)))
  return `<h3 tabindex="-1" id="sgc-heading">${conclusion(v.rows)}</h3>
    <p>整胞 Δ = E(B) − E(A)。同档 δ = Δ(PBE-D3) − Δ(PBE)，正值表示 Δ 增大。</p>
    <div class="sgc-chart" role="group" aria-label="选择档位查看两种方法和原始电子能，单位 kJ/mol">
      <div class="sgc-columns"><span>截断 / 相对截断</span><span>δ · kJ/mol</span><span>较 a 档变化</span></div>
      ${v.rows.map((r,i)=>{
        const x=r.delta.kj_mol,w=scale?50*(Math.abs(x)/scale):0
        return `<button type="button" class="sgc-columns" data-level="${i}" aria-pressed="${i===0}" aria-controls="sgc-reading"
          aria-label="${grid(r)} Ry，δ ${kj(r.delta)}，较 a 档变化 ${kj(r.vs_base)} kJ/mol">
          <span>${grid(r)} Ry</span>
          <strong>${kj(r.delta)}</strong>
          <span>${kj(r.vs_base)}</span>
          <span class="site-axis" aria-hidden="true"><span style="left:${x<0?50-w:50}%;width:${w}%"></span></span>
        </button>`
      }).join('')}
    </div>
    <small>每摩尔计算胞，单位 kJ/mol。档位按 CUTOFF / REL_CUTOFF 排列。横条表示 δ，中央为零，左负右正，四档共用线性尺度。点选或用方向键查看原始精度。</small>
    <div id="sgc-reading" aria-live="polite" aria-atomic="true">${selectedGrid(v,0)}</div>
    <small>按日志打印值计算，极小差请核对 Eh。仅反映固定晶胞与几何下的电子能差变化，不能单独归因于 D3 项，不能证明网格收敛、位点稳定性或吸附自由能。</small>
    <details id="sgc-steps"><summary>只改一项网格设置时，δ 怎么变？</summary>
      <small>每项按终档 δ 减起档 δ 计算。a → d 同时改变两项，见上表 d 行。</small>
      ${v.changes.slice(0,4).map(t=>`<div class="sg-highlight"><div>${esc(t.label)}<small>δ${t.to} − δ${t.from}</small></div><div>${measure(t.change)}</div></div>`).join('')}
    </details>
    <details id="sgc-proof"><summary>核对 16 个单点、原行与 SHA-256</summary>
      <small>1 Eh 对应 ${esc(v.kj_mol_per_eh)} kJ/mol。目录按原批次、档位和体系编号定位。</small>
      ${keys.map(k=>evidence(v.methods[k],k)).join('')}
      <small>比较回执 ${v.receipt_sha256}</small>
      ${v.warnings.map(t=>`<small>${esc(t)}</small>`).join('')}
    </details>
    <div id="sgc-deliver" class="sgr-authorize">
      <label class="check"><input type="checkbox" id="sgc-consent">我确认导出四档比较、16 点能量、来源摘要和中文矢量图。不含坐标或原日志。</label>
      ${btn('sgcDownload','重核并下载比较 ZIP','download','primary','id="sgc-download" disabled')}
    </div>`
}

function chooser(local,projects) {
  const s=local.source,name=names[peer(s.plan_id)]
  return `<div class="row between wrap">
      <h3 tabindex="-1" id="sgc-title">同档比较 · 加入 D3 后，B − A 怎么变？</h3>
      ${btn('sgcBack','返回单批读数','back','text','id="sgc-back"')}
    </div>
    <p>本批 ${esc(s.method)} · #${projects.short} · ${order(s.records.map(r=>r.system_id))}。只读原项目，不启动计算。</p>
    ${projects.others.size?`<div class="sgc-choose">
      <label>另一份原项目 · ${name}
        <select id="sgc-project">${option('','按历史项目短号、更新时间选择','')}
          ${Array.from(projects.others,([id,p])=>option(id,`#${p.short} · ${siteTime(p.updated)}`)).join('')}
        </select>
      </label>
      ${btn('sgcLoad','列出成功批次','history','outline','id="sgc-load" disabled')}
    </div>
    <div class="sgc-choose" id="sgc-choose" hidden>
      <label>本机批次 · 原顺序
        <select id="sgc-batch"></select>
      </label>
      ${btn('sgcCheck','核对两批并比较','check','primary','id="sgc-check" disabled')}
    </div>
    <small id="sgc-hint">请选相同 A、B 几何及顺序。仅列本机成功批次，仍需核对 16 份输入、日志和计算设置。不会自动交换方向。</small>
    <div id="sgc-status" role="status" hidden tabindex="-1"></div>
    <div id="sgc-result" class="sg-core" hidden></div>`:
    `<div class="sg-entry">还缺另一份 ${name} 原项目。需在同一台电脑保留两种方法的本机八点成功批次。可先返回查看本批，准备好另一项目后从历史重新打开。完整报告和外部回传不能替代本机批次。</div>`}`
}

// Keep the source batch and the comparison independently authorized. Changing
// project or batch forgets the comparison immediately, even mid-download.
export function gridComparison({root,local,query,projectId,projects,api,path,downloadPath,current,back}) {
  const choices=comparisonProjects(projects,projectId,query.plan_id)
  root.innerHTML=chooser(local,choices)
  const get=id=>$('#sgc-'+id,root)
  const project=get('project'),batch=get('batch'),status=get('status'),result=get('result')
  const revoke=id=>{if(ticket(id)) api(path+'compare-revoke',{preview_id:id}).catch(()=>{})}
  let options,lease,timer,op
  const live=t=>op===t&&root.isConnected
  const selected=()=>options?.batches.find(b=>b.id===batch.value)
  function request(withBatch) {
    if(!current()||!choices.others.has(project.value)) return
    const b={...query,site_grid_run_id:local.local.id,receipt_sha256:local.receipt_sha256,other_project_id:project.value}
    if(!withBatch) return b
    if(!selected()||!validOptions(options,b)) return
    return {...b,revision_sha256:options.revision_sha256,other_grid_run_id:batch.value}
  }
  function notice(message='',error=false) {
    status.hidden=!message
    status.textContent=message
    status.classList.toggle('site-error',error)
  }
  function controls() {
    get('load').disabled=Boolean(op)||!project.value
    get('check').disabled=Boolean(op)||!selected()
    if(get('download')) get('download').disabled=Boolean(op)||!lease||!get('consent').checked
  }
  function clear(all=false) {
    clearTimeout(timer)
    op?.abort()
    revoke(lease?.data.preview_id)
    op=lease=null
    if(!project) return
    if(all) {
      options=null
      batch.replaceChildren()
      get('choose').hidden=true
    }
    result.hidden=true
    result.replaceChildren()
    get('hint').hidden=false
    notice()
    controls()
  }
  function fail(message,all=false) {
    clear(all)
    notice(message,true)
    status.focus()
  }
  function start(message) {
    op=new AbortController()
    controls()
    notice(message)
    return op
  }
  function error(e) {
    return [403,404,409,413,422,429].includes(e.httpStatus)?e.message:
      '未能完成本机核对。请检查项目和服务，重新列出成功批次。'
  }
  async function inspect(compare) {
    if(op) return
    const body=request(compare)
    if(!body) return fail(invalid,true)
    clear(!compare)
    const begin=Date.now()
    const t=start(compare?'正在核对两份原项目的 16 个单点…':'正在读取所选项目的本机批次…')
    let received
    try {
      // A late comparison can already carry a server ticket. Read its ID
      // for revocation only. A late list contains no authorization.
      const v=await api(path+(compare?'compare':'compare-options'),body,false,compare?undefined:t.signal)
      received=compare?v?.preview_id:null
      if(!live(t)) return revoke(received)
      if(!same(body,request(compare))||!(compare?validComparison(v,local,selected()):validOptions(v,body))) {
        revoke(received)
        return fail(invalid,true)
      }
      notice()
      if(!compare) {
        options=v
        if(!v.batches.length) return notice('这个项目还没有完整的本机八点成功批次。可改选其他项目，或先在该项目完成本机计算。')
        batch.innerHTML=option('','选择一批重核','')+v.batches.map(b=>
          option(b.id,`${order(b.systems)} · ${b.id} · ${siteTime(b.created_at)}`)).join('')
        get('choose').hidden=false
        batch.focus()
        return
      }
      lease={data:v,body,until:begin+1000*v.expires_in}
      received=null
      const left=lease.until-Date.now()
      if(left<=0) return fail(expired)
      timer=setTimeout(()=>fail(expired),left)
      result.innerHTML=comparisonResult(v)
      result.hidden=false
      get('hint').hidden=true
      get('heading').focus({preventScroll:true})
      const top=root.clientWidth<=680?result:root
      top.scrollIntoView({block:'start'})
    } catch(e) {
      if(live(t)) {
        revoke(received)
        fail(error(e),!compare||e.httpStatus===409)
      }
    } finally {
      if(live(t)) {op=null;controls()}
    }
  }
  async function save() {
    if(!lease||op||!get('consent')?.checked||get('download').disabled) return
    const {data,body,until}=lease
    if(!same(body,request(true))) return fail(invalid,true)
    if(Date.now()>=until) return fail(expired)
    const t=start('正在重新核对两批原件与导出范围…')
    try {
      const payload={...body,preview_id:data.preview_id,consent:true}
      const blob=await api(path+'compare-download',payload,{attachment:archive},t.signal)
      if(!live(t)) return
      const sig=new Uint8Array(await blob.slice(0,4).arrayBuffer())
      if(!live(t)) return
      if(Date.now()>=until) return fail(expired)
      if(!same(body,request(true))||!get('consent')?.checked||sig.join(',')!=='80,75,3,4') return fail(invalid,true)
      const href=URL.createObjectURL(blob)
      try {downloadPath(href,archive)} finally {setTimeout(()=>URL.revokeObjectURL(href),30000)}
      op=null
      clear()
      notice('已请求下载。再次查看或下载请重新核对两批。')
      status.focus()
    } catch(e) {
      if(live(t)) fail(error(e),e.httpStatus===409)
    }
  }
  function select(button) {
    if(!lease) return
    if(Date.now()>=lease.until) return fail(expired)
    const i=Number(button.dataset.level)
    for(const item of result.querySelectorAll('[data-level]')) item.setAttribute('aria-pressed',String(item===button))
    get('reading').innerHTML=selectedGrid(lease.data,i)
  }
  root.onchange=e=>{
    e.stopPropagation() // Parent selectors change the original run and A/B.
    if(e.target===project||e.target===batch) clear(e.target===project)
    if(e.target===get('consent')) controls()
  }
  root.onkeydown=e=>{
    const b=e.target.closest('[data-level]')
    if(!b||e.altKey||e.metaKey||e.ctrlKey) return
    const i=Number(b.dataset.level)
    const j={ArrowUp:i-1,ArrowDown:i+1,ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:3}[e.key]
    if(!Number.isInteger(j)) return
    e.preventDefault()
    const next=$('[data-level="'+Math.min(3,Math.max(0,j))+'"]',result)
    next.focus()
    select(next)
  }
  root.onclick=e=>{
    const b=e.target.closest('button')
    if(!b||b.disabled) return
    e.stopPropagation()
    if(b===get('back')) return back()
    if(b===get('load')) return inspect(false)
    if(b===get('check')) return inspect(true)
    if(b===get('download')) return save()
    if(b.hasAttribute('data-level')) select(b)
  }
  get('title').focus({preventScroll:true})
  root.scrollIntoView({block:'start'})
  return {destroy(){
    clear(true)
    root.onchange=root.onkeydown=root.onclick=null
    root.replaceChildren()
  }}
}
