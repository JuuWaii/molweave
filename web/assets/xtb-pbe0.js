// The pair ticket belongs to the RRHO dialog until submission. A preview
// creates an independent run ticket. History never borrows either one.
import {$,btn} from './ui.js'
import {sha} from './precision.js'
import {validSide} from './xtb-pair.js'
import {pairScenes} from './xtb-pair-view.js'
import {history,plan,progress,result,retry,setup} from './xtb-pbe0-view.js'

const bases=['def2-SVP','def2-TZVP']
const filename='MolWeave-xtb-pbe0.zip'
const mismatch='记录、条件或原件与本次选择不符，请重新核对。'
const expired='本次许可已过期，请重新核对。'
const unknown='无法确认本批状态，计算可能仍在进行。请重新读取记录，不要重复提交。'
const ticket=s=>typeof s==='string'&&/^[\w-]{32}$/.test(s)
const batch=s=>typeof s==='string'&&/^[a-f0-9]{12}$/.test(s)
const text=s=>typeof s==='string'&&s.length>0&&s.length<=2048
const within=(n,max)=>Number.isInteger(n)&&n>0&&n<=max
const finite=Number.isFinite
const pending=j=>j.status==='queued'||j.status==='running'
const hasGrant=v=>ticket(v.preview_id)&&within(v.expires_in,600)
const safe=e=>[400,403,404,409,413,422,429].includes(e.httpStatus)?e.message:
  e.message===mismatch?mismatch:'未完成本机复核。请检查服务和两份项目原件。'

export function validJob(j,pid,prior) {
  return j?.project_id===pid&&typeof j.id==='string'&&/^[0-9a-f]{32}$/.test(j.id)&&
    batch(j.xtb_pbe0_run_id)&&typeof j.message==='string'&&(pending(j)||['success','failed'].includes(j.status))&&
    (!prior||prior.id===j.id&&prior.xtb_pbe0_run_id===j.xtb_pbe0_run_id&&!(prior.status==='running'&&j.status==='queued'))
}
export function validHistory(v,pid,run) {
  return v?.max_runs===16&&Array.isArray(v.history)&&v.history.length<=16&&
    (v.active===null||validJob(v.active,pid)&&pending(v.active))&&
    new Set(v.history.map(r=>r?.batch_id)).size===v.history.length&&v.history.every(r=>
      batch(r?.batch_id)&&r.batch_id!==v.active?.xtb_pbe0_run_id&&batch(r.other_run_id)&&r.other_run_id!==run&&
      bases.includes(r.basis)&&text(r.recorded_at)&&finite(Date.parse(r.recorded_at))&&
      ['success','failed'].includes(r.status)&&typeof r.message==='string'&&
      within(r.sigma_a,120)&&within(r.sigma_b,120)&&finite(r.temperature_k)&&r.temperature_k>=1&&
      r.temperature_k<=5000&&finite(r.pressure_kpa)&&r.pressure_kpa>=.001&&r.pressure_kpa<=10000)
}
function conditions(v,basis) {
  const s=v?.settings
  return bases.includes(basis)&&s?.basis===basis&&s.reference==='RKS'&&s.method==='PBE0'&&
    s.grid_level===3&&s.pyscf_version==='2.15.0'&&s.threads===1&&s.max_seconds===300&&
    s.max_memory_mb===512&&s.max_cycle===80&&s.conv_tol===1e-10&&text(v.formula)&&
    within(v.electrons,60)&&v.electrons%2===0&&within(v.basis_functions,240)
}

export function validPlan(v,basis,view) {
  return conditions(v,basis)&&v.formula===view.formula&&v.direction==='B-A'&&text(v.detail)&&
    (v.ready===true?hasGrant(v)&&v.preview_id!==view.preview_id:
      v.ready===false&&v.preview_id===null&&v.expires_in===0)&&['a','b'].every(k=>{
      const side=v[k],original=view[k]
      return side?.ready===true&&side.source?.charge===0&&side.source.multiplicity===1&&
        side.source.source_sha256===original.source.source_sha256&&
        side.source.run_id===original.source.run_id&&side.source.geometry_sha256===original.source.geometry_sha256&&
        side.source.energy_eh===original.source.energy_eh&&
        ['temperature_k','pressure_kpa','symmetry_number'].every(f=>side.conditions?.[f]===original.conditions[f])&&
        Array.isArray(side.atoms)&&side.atoms.length===original.atoms.length&&side.atoms.every((a,i)=>{
          const ref=original.atoms[i]
          return a?.index===ref.index&&a.element===ref.element&&a.mass_amu===ref.mass_amu&&
            Array.isArray(a.xyz_angstrom)&&a.xyz_angstrom.length===3&&a.xyz_angstrom.every((x,j)=>x===ref.xyz_angstrom[j])
        })
    })
}
function validPoint(p,i,v) {
  return p?.side===['A','B'][i]&&p.converged===true&&finite(p.energy_eh)&&within(p.cycles,80)&&
    Array.isArray(p.scf_history_eh)&&p.scf_history_eh.length===p.cycles&&p.scf_history_eh.every(finite)&&
    within(p.grid_points,Number.MAX_SAFE_INTEGER)&&finite(p.trace_ds)&&Math.abs(p.trace_ds-v.electrons)<1e-7&&
    p.versions?.pyscf===v.settings.pyscf_version&&['libxc','scipy','numpy'].every(k=>text(p.versions[k]))&&
    sha(p.input_sha256)&&sha(p.output_sha256)&&sha(p.result_sha256)&&sha(p.scf_log_sha256)
}
const keys=['xtb_eh','pbe0_eh','xtb','pbe0','shift','zpe','pbe0_zpe','g','pbe0_g']
export function validResult(v,left,record,batchRow) {
  if(!conditions(v,batchRow.basis)||!hasGrant(v)||v.direction!=='B-A'||!text(v.version)||
    batchRow.status!=='success'||v.batch_id!==batchRow.batch_id||v.recorded_at!==batchRow.recorded_at||
    !Array.isArray(v.points)||v.points.length!==2||!v.points.every((p,i)=>validPoint(p,i,v))||
    !sha(v.record_sha256)||!finite(v.eh_to_kj_mol)||v.eh_to_kj_mol<=0||
    ['pyscf','numpy','scipy','libxc'].some(k=>v.points[0].versions[k]!==v.points[1].versions[k])||
    !Array.isArray(v.rows)||v.rows.length!==keys.length||
    (v.warnings!==undefined&&(!Array.isArray(v.warnings)||!v.warnings.every(text)))) return false
  if(!['a','b'].every(k=>{
    const side=v[k],s=side?.source,t=side?.conditions
    const q={...k==='a'?left:{plan_id:s?.plan_id,run_id:batchRow.other_run_id},symmetry_number:batchRow['sigma_'+k]}
    return s&&text(s.plan_id)&&sha(s.geometry_sha256)&&s.charge===0&&side.ready===true&&!side.blockers?.length&&
      within(side.atom_count,12)&&side.atom_count>=2&&typeof side.linear==='boolean'&&
      t?.temperature_k===batchRow.temperature_k&&t.pressure_kpa===batchRow.pressure_kpa&&
      validSide(side,q,k==='a'?record:{...s,atom_count:side.atom_count,linear:side.linear})
  })) return false
  return v.a.source.energy_eh===record.energy_eh&&v.a.source.source_run_id===record.source_run_id&&
    ['records','hessian','input','output'].every(k=>v.a.source[k+'_sha256']===record[k+'_sha256'])&&
    v.a.atom_count===v.b.atom_count&&v.rows.every((r,i)=>r?.key===keys[i]&&text(r.label)&&
      r.unit===(i<2?'Eh':'kJ/mol')&&finite(r.delta)&&(r.key==='shift'?r.a===null&&r.b===null:finite(r.a)&&finite(r.b)))&&
    v.rows[0].a===v.a.source.energy_eh&&v.rows[0].b===v.b.source.energy_eh&&
    v.rows[1].a===v.points[0].energy_eh&&v.rows[1].b===v.points[1].energy_eh
}

export function pbe0Review({root,api,downloadPath,path,pid,left,record,review,current,submitted,invalid,back}) {
  let op,lease,timer,until,scenes,records,closed=false
  const find=id=>$('#xb-'+id,root)
  const button=act=>$('[data-act="xb'+act+'"]',root)
  const live=t=>!closed&&op===t&&current()
  const revoke=id=>{if(ticket(id)) api(path+'revoke',{preview_id:id}).catch(()=>{})}
  function drop() {
    clearTimeout(timer)
    op?.controller?.abort()
    op=null
    revoke(lease?.preview_id)
    lease=null
  }
  function notice(msg='',bad=false) {
    const status=find('status')
    status.textContent=msg
    status.classList.toggle('xt-risk',bad)
    find('body').setAttribute('aria-busy',String(!!op))
  }
  function show(html,v=null) {
    scenes?.()
    const body=find('body')
    body.innerHTML=html
    scenes=v?pairScenes(body,v,'xb'):null
    const h=$('h3',body)||find('status')
    h.focus({preventScroll:true})
    root.scrollIntoView({block:'start'})
  }
  function fail(message) {
    drop()
    records=null
    show(retry())
    notice(message,true)
    find('status').focus()
  }
  function grant(v,started,timeout) {
    lease=v
    until=started+1000*v.expires_in
    if(until<=Date.now()) {timeout();return false}
    timer=setTimeout(timeout,until-Date.now())
    return true
  }
  function open() {
    root.hidden=false
    root.innerHTML=`<div>${btn('xbBack','返回气相热化学','','text')}</div>
      <div id="xb-status" tabindex="-1" role="status"></div><div id="xb-body" class="stack"></div>`
    if(review) {
      show(setup(review),review.v)
      notice()
    } else inspect()
  }
  function resetPlan(msg='') {
    drop()
    find('plan').replaceChildren()
    button('Preview').disabled=!bases.includes(find('basis').value)||!find('comparable').checked
    notice(msg,!!msg)
    if(msg) find('status').focus()
  }
  async function preview() {
    const basis=find('basis').value
    if(op||!review||!current()||!bases.includes(basis)||!find('comparable').checked) return
    if(Date.now()>=review.expires) return invalid(expired)
    resetPlan()
    button('Preview').disabled=true
    const started=Date.now(),t=op={q:{...review.q,pair_id:review.v.preview_id,basis,comparable:true}}
    notice('正在重核两份末态与本机条件…')
    let v
    try {
      v=await api(path+'preview',t.q)
      if(!live(t)) return revoke(v?.preview_id)
      if(!validPlan(v,basis,review.v)||find('basis').value!==basis||!find('comparable').checked) throw Error(mismatch)
      if(v.ready&&!grant(v,started,()=>resetPlan(expired))) return
      find('plan').innerHTML=plan(v)
      op=null
      notice()
      const h=$('h3',find('plan'))
      h.focus()
      h.scrollIntoView({block:'center'})
      if(!v.ready) button('Preview').disabled=false
    } catch(e) {
      if(lease!==v) revoke(v?.preview_id)
      if(!live(t)) return
      if([403,409].includes(e.httpStatus)||e.message===mismatch) return invalid(safe(e))
      resetPlan(safe(e))
    }
  }
  async function inspect(row=null,diagnosis='') {
    if(!current()) return
    drop()
    const started=Date.now(),t=op={}
    show('')
    notice(row?'正在重核两侧归档与两个单点的原件…':'正在读取本机记录…')
    let v
    try {
      v=row?await api(path+'result',{...left,batch_id:row.batch_id}):await api(path+'history',left)
      if(!live(t)) return revoke(v?.preview_id)
      if(row?!validResult(v,left,record,row):!validHistory(v,pid,left.run_id)) throw Error(mismatch)
      records=row?null:v.history
      if(!row&&v.active) {
        op=null
        return monitor(v.active)
      }
      if(row&&!grant(v,started,()=>fail(expired))) return
      show(row?result(v):history(v,left.run_id),row?v:null)
      op=null
      notice(diagnosis,!!diagnosis)
      if(diagnosis) find('status').focus()
    } catch(e) {
      if(lease!==v) revoke(v?.preview_id)
      if(live(t)) fail(safe(e))
    }
  }
  async function monitor(active=null) {
    if(op||!current()) return
    let payload
    if(!active) {
      if(!review||!lease?.ready||!find('consent').checked||!find('comparable').checked||
        find('basis').value!==lease.settings.basis) return
      if(Date.now()>=review.expires) return invalid(expired)
      if(Date.now()>=until) return resetPlan(expired)
      payload={...review.q,basis:lease.settings.basis,comparable:true,pair_id:review.v.preview_id,
        preview_id:lease.preview_id,confirmed:true}
      clearTimeout(timer)
      lease=null
      submitted()
    }
    const t=op={controller:new AbortController()}
    records=null
    show(progress())
    notice()
    try {
      let job=active||await api(path+'run',payload)
      if(!live(t)) return
      if(!validJob(job,pid)) return fail(unknown)
      button('Cancel').disabled=false
      while(pending(job)) {
        t.job=job
        const status=find('job')
        const message=`${job.status==='queued'?'等待执行':'正在计算'} · ${job.xtb_pbe0_run_id} · ${job.message}`
        if(status.textContent!==message) status.textContent=message
        await new Promise(resolve=>setTimeout(resolve,850))
        if(!live(t)) return
        const timeout=setTimeout(()=>t.controller.abort(),15000)
        try {job=await api('/api/jobs/'+job.id,undefined,false,t.controller.signal)}
        finally {clearTimeout(timeout)}
        if(!live(t)) return
        if(!validJob(job,pid,t.job)) return fail(unknown)
      }
      if(job.status==='success') {
        op=null
        return inspectBatch(job.xtb_pbe0_run_id,payload)
      }
      return inspect(null,(job.message||'本批未完成。')+' 不展示部分差值。')
    } catch(e) {
      if(live(t)) fail(!t.job&&[403,409,422,429].includes(e.httpStatus)?safe(e):unknown)
    }
  }
  async function inspectBatch(id,request) {
    const t=op={}
    notice('正在核对本批登记…')
    try {
      const v=await api(path+'history',left)
      if(!live(t)) return
      if(!validHistory(v,pid,left.run_id)) throw Error(mismatch)
      const row=v.history.find(r=>r.batch_id===id&&r.status==='success')
      if(!row||request&&(row.basis!==request.basis||row.temperature_k!==request.temperature_k||
        row.pressure_kpa!==request.pressure_kpa||row.other_run_id!==request.other.run_id||
        row.sigma_a!==request.symmetry_number||row.sigma_b!==request.other.symmetry_number)) return fail(mismatch)
      return inspect(row)
    } catch(e) {if(live(t)) fail(safe(e))}
  }
  async function cancel() {
    const t=op,j=t?.job
    if(!j||!pending(j)||!current()) return
    const stop=find('stop')
    button('Cancel').disabled=true
    stop.textContent='正在请求取消…'
    try {
      const v=await api(path+'cancel',{...left,batch_id:j.xtb_pbe0_run_id,job_id:j.id})
      if(!live(t)||!stop.isConnected) return
      if(v.cancelled!==true) throw Error()
      stop.textContent='已请求取消，正在等候最终状态。'
    } catch {
      if(!live(t)||!stop.isConnected) return
      stop.textContent='尚未确认取消，继续查询原任务。'
      button('Cancel').disabled=false
    }
  }
  async function download() {
    if(op||!lease?.batch_id||!current()||!find('share').checked) return
    if(Date.now()>=until) return fail(expired)
    const t=op={controller:new AbortController()},query={...left,batch_id:lease.batch_id,preview_id:lease.preview_id,confirmed:true}
    button('Download').disabled=find('share').disabled=true
    notice('正在重读两侧原件与计算证据…')
    try {
      const blob=await api(path+'download',query,{attachment:filename},t.controller.signal)
      if(!live(t)) return
      const sig=new Uint8Array(await blob.slice(0,4).arrayBuffer())
      if(!live(t)) return
      if(Date.now()>=until||sig.join(',')!=='80,75,3,4') return fail(mismatch)
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,filename)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      op=lease=null
      notice()
      const end=find('save')
      end.textContent='已请求下载。再次保存请从记录重核原件。'
      end.tabIndex=-1
      end.focus()
    } catch(e) {if(live(t)) fail(safe(e))}
  }
  root.onchange=e=>{
    switch(e.target.id) {
      case 'xb-basis':case 'xb-comparable':resetPlan();break
      case 'xb-consent':button('Run').disabled=!e.target.checked||!lease?.ready;break
      case 'xb-share':button('Download').disabled=!e.target.checked||!lease?.batch_id;break
    }
  }
  root.onclick=e=>{
    const b=e.target.closest('button')
    if(!b||b.disabled||!b.dataset.act?.startsWith('xb')) return
    e.stopPropagation()
    switch(b.dataset.act) {
      case 'xbBack':return back()
      case 'xbPreview':return preview()
      case 'xbRun':return monitor()
      case 'xbCancel':return cancel()
      case 'xbHistory':return inspect()
      case 'xbDownload':return download()
      case 'xbResult':{
        const r=records?.find(row=>row.batch_id===b.dataset.batch)
        if(r?.status==='success') return inspect(r)
      }
    }
  }
  return {open,destroy(){
    closed=true
    drop()
    scenes?.()
    root.onclick=root.onchange=null
    root.replaceChildren()
    root.hidden=true
  }}
}
