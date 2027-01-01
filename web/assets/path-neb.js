import { $, esc } from './ui.js'
import { sha, kjMolPerEh } from './precision.js'
import { matchesPlan } from './path-budget.js'
import { curvatureStage, curvatureEntry } from './path-curvature.js'
import { button, plan, progressLine, resultView, viewer } from './path-neb-view.js'

const base='/api/path-neb/',filename='MolWeave-path-neb.zip'
const ticket=id=>typeof id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(id)
const grant=v=>ticket(v.preview_id)&&Number.isInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600
const count=(x,max)=>Number.isInteger(x)&&x>=0&&x<=max
const positive=x=>Number.isFinite(x)&&x>0
const force=x=>x===0||positive(x)
const texts=xs=>Array.isArray(xs)&&xs.every(x=>typeof x==='string')
const controls=['method','images','atoms_count','engine','spring_ev_angstrom2','endpoint_ev_angstrom',
  'neb_ev_angstrom','ci_ev_angstrom','max_step_angstrom','max_steps','max_evaluations','timeout_s','threads',
  'optimizer','tangent','charge','multiplicity','medium','fixed_endpoints','electronic_temperature_k','accuracy','max_iter']
const active=j=>j?.status==='running'||j?.status==='canceling'
const invalidReply='任务、计算条件或结果与本次路径不一致，请重新核对。'
const stale='许可已过期，请重新核对。'

export function validPlan(v,seed) {
  const c=v?.config
  return seed.ready&&c?.method==='GFN2-xTB'&&c.images===seed.images&&c.atoms_count===seed.atoms_count&&
    c.threads===1&&c.charge===0&&c.multiplicity===1&&c.medium==='gas'&&c.fixed_endpoints===true&&
    c.tangent==='improved'&&c.optimizer==='FIRE'&&positive(c.electronic_temperature_k)&&
    ['max_steps','max_evaluations','timeout_s'].every(k=>Number.isInteger(c[k])&&positive(c[k]))&&
    ['spring_ev_angstrom2','endpoint_ev_angstrom','neb_ev_angstrom','ci_ev_angstrom','max_step_angstrom'].every(k=>positive(c[k]))&&
    matchesPlan(v,seed)&&typeof v.reason==='string'&&(v.runnable===true?grant(v)&&typeof c.engine==='string'&&!!c.engine:
      v.runnable===false&&!!v.reason&&v.preview_id===null&&v.expires_in===0)
}

export function validJob(v,id,c) {
  const p=v?.progress
  return ticket(v?.task_id)&&(!id||id===v.task_id)&&
    (active(v)||['succeeded','failed','canceled'].includes(v.status))&&typeof v.message==='string'&&
    ['endpoints','neb','ci','audit'].includes(p?.phase)&&count(p.step,c.max_steps)&&count(p.evaluations,c.max_evaluations)&&
    (p.max_force_ev_angstrom===null||force(p.max_force_ev_angstrom))
}

// Only present matching server results. Do not reconstruct barriers from the plot.
export function validResult(v,seed,c) {
  return !!v&&grant(v)&&validNebRecord(v.result,seed,c)
}

export function validNebRecord(r,seed,c) {
  const n=seed.images
  const inside=i=>Number.isInteger(i)&&i>1&&i<n
  const row=(f,i,fixed)=>f?.index===i+1&&[f.energy_eh,f.relative_a_kj_mol,f.relative_b_kj_mol].every(Number.isFinite)&&
    force(f.true_max_ev_angstrom)&&(inside(i+1)?force(f.band_max_ev_angstrom):f.band_max_ev_angstrom===null)&&
    (f.dihedral_deg===null||Number.isFinite(f.dihedral_deg))&&Array.isArray(f.atoms)&&f.atoms.length===c.atoms_count&&
    f.atoms.every((a,j)=>{
      const orig=seed.frames[i].atoms[j]
      return a?.index===j+1&&a.element===orig.element&&['x','y','z'].every(k=>Number.isFinite(a[k])&&
        (!(fixed||!inside(i+1))||Math.abs(a[k]-orig[k])<1e-7))
    })
  if(!r||!sha(r.input_sha256)||!sha(r.log_sha256)||!controls.every(k=>c[k]===r.config?.[k])||typeof r.converged!=='boolean'||
    r.reason!==(r.converged?'converged':'step_limit')||
    typeof r.reason!=='string'||!texts(r.warnings)||!texts(r.limits)||!inside(r.peak_index)||
    !Array.isArray(r.peaks)||!r.peaks.every(inside)||(r.climb_index!==null&&!inside(r.climb_index))||
    !count(r.steps,c.max_steps)||!count(r.evaluations,c.max_evaluations)||!force(r.max_force_ev_angstrom)||
    ![r.initial,r.frames].every((xs,k)=>Array.isArray(xs)&&xs.length===n&&xs.every((f,i)=>row(f,i,k===0)))) return false
  for(const rows of [r.initial,r.frames]) {
    const first=rows[0],last=rows[n-1]
    if(first.energy_eh!==r.initial[0].energy_eh||last.energy_eh!==r.initial[n-1].energy_eh||
       first.true_max_ev_angstrom>=c.endpoint_ev_angstrom||last.true_max_ev_angstrom>=c.endpoint_ev_angstrom||
       rows.some(f=>Math.abs((f.energy_eh-first.energy_eh)*kjMolPerEh-f.relative_a_kj_mol)>1e-7||
         Math.abs((f.energy_eh-last.energy_eh)*kjMolPerEh-f.relative_b_kj_mol)>1e-7)) return false
  }
  const peak=r.frames[r.peak_index-1]
  if(r.converged&&(r.climb_index!==r.peak_index||r.max_force_ev_angstrom>=c.ci_ev_angstrom||
     peak.true_max_ev_angstrom>=c.ci_ev_angstrom)) return false
  if(r.frames.some(f=>inside(f.index)&&f.energy_eh>peak.energy_eh)) return false
  if(r.forward_kj_mol===null&&r.reverse_kj_mol===null) return true
  return r.converged&&r.peaks.includes(r.peak_index)&&positive(r.forward_kj_mol)&&positive(r.reverse_kj_mol)&&
    Math.abs(r.forward_kj_mol-peak.relative_a_kj_mol)<1e-7&&Math.abs(r.reverse_kj_mol-peak.relative_b_kj_mol)<1e-7
}

export function pathNeb(ctx) {
  return pathStage(ctx,{
    prefix:'pn',base,filename,button,plan,progressLine,resultView,viewer,validPlan,validJob,validResult,
    next:{id:'curvature',entry:curvatureEntry,create:curvatureStage},
    request:{input:ctx.input},name:'本机能量路径',preparing:'4　核对本机能量路径',running:'5　本机 NEB 计算',
    checking:'5　复核能量路径',title:r=>'5　能量路径 · '+(r.converged?'达到带力阈值':'未收敛')
  })
}

// The stages have separate jobs and single-use grants. Only one stage
// may own the dialog, polling timer, scene and pending download at a time.
function pathStage(ctx,stage) {
  const {root,seed,api,downloadPath,live,unchanged,back,invalid}=ctx
  const {prefix,base,filename,button,plan,progressLine,resultView,viewer,validPlan,validJob,validResult,request}=stage
  const next=stage.next
  let child,previous
  let serial=0,closed=false,permit,expires,timer,job,config,starting=false,cancelRequested=false,stop,transfer
  const get=id=>$('#'+prefix+'-'+id,root)
  const revoke=id=>{if(ticket(id)) api(base+'revoke',{preview_id:id}).catch(()=>{})}
  const cancel=id=>api(base+'cancel',{task_id:id})
  const current=n=>n===serial&&!closed&&live()&&root.isConnected
  async function check(n) {
    if(!current(n)) return false
    const ok=await unchanged()
    if(!current(n)) return false
    if(!ok) invalid()
    return ok
  }
  function drop() {
    serial++
    child?.destroy()
    child=null
    clearTimeout(timer)
    revoke(permit)
    permit=null
    transfer?.abort()
    transfer=null
    stop?.()
    stop=null
    return serial
  }
  function destroy() {
    closed=true
    drop()
    if(job?.status==='running'&&!cancelRequested) cancel(job.task_id).catch(()=>{})
  }
  function show(title,html,running=false) {
    const returnLabel=stage.backLabel||(job?.status==='succeeded'?'清除结果并返回设置':'返回路径设置')
    root.innerHTML=`<div class="row wrap between"><h3 tabindex="-1">${title}</h3>
      ${running?'':button('back',returnLabel,'back','text')}</div>${html}`
    if(!running) get('back').onclick=back
    $('h3',root).focus({preventScroll:true})
    root.scrollIntoView({block:'start'})
  }
  function problem(message,retry=prepare) {
    drop()
    show(stage.name,`<p id="${prefix}-error" class="ps-risk" role="alert">${esc(message)}</p>
      ${retry?`<div>${button('retry',retry===review?'重新核对结果':'重新核对计算条件','reset')}</div>`:''}`)
    if(retry) get('retry').onclick=retry
  }
  function lease(v,start,retry) {
    permit=v.preview_id
    expires=start+v.expires_in*1000
    if(Date.now()>=expires) {problem(stale,retry);return false}
    timer=setTimeout(()=>problem(stale,retry),expires-Date.now())
    return true
  }
  async function prepare() {
    const n=drop()
    job=null
    starting=false
    show(stage.preparing,'<p role="status">正在重核原件和本机环境…</p>')
    if(!await check(n)) return
    const started=Date.now()
    let v
    try {
      v=await api(base+'prepare',request)
      if(!await check(n)) return revoke(v?.preview_id)
      if(!validPlan(v,seed)) throw Error(invalidReply)
      config=v.config
      if(v.runnable&&!lease(v,started,prepare)) return
      show(stage.preparing,plan(v,seed))
      if(!v.runnable) return
      get('consent').onchange=()=>{get('start').disabled=!get('consent').checked}
      get('start').onclick=()=>start(n)
    } catch(e) {
      if(permit!==v?.preview_id) revoke(v?.preview_id)
      if(current(n)) problem(e.message)
    }
  }
  async function start(n) {
    if(!current(n)||!permit||starting||!get('consent').checked) return
    starting=true
    get('start').disabled=get('consent').disabled=true
    if(!await check(n)) return
    if(!get('consent').checked||Date.now()>=expires) {starting=false;return problem(stale)}
    const id=permit
    permit=null
    clearTimeout(timer)
    cancelRequested=false
    previous=null
    stage.remember?.(null)
    job=null
    show(stage.running,`<div class="ps-band" id="${prefix}-progress" role="status">正在提交本次任务…</div>
      <p>正在使用本机计算资源。关闭对话框将请求取消。请在此等待，或先取消再离开，刷新可能无法通知服务。</p>
      <div class="row wrap">${button('cancel','取消计算','close')}${button('poll','重新读取进度','reset','outline','hidden')}</div>`,true)
    get('cancel').onclick=stopJob
    get('poll').onclick=()=>poll(false)
    try {
      const v=await api(base+'start',{...request,preview_id:id,confirmed:true})
      starting=false
      if(!validJob(v,null,config)) throw Error(invalidReply)
      // A start already sent cannot be unsent. If its view has closed, only
      // cancel the task acknowledged by this exact response.
      if(!current(n)) {
        if(v.status==='running') cancel(v.task_id).catch(()=>{})
        return
      }
      job=v
      if(cancelRequested&&v.status==='running') return poll(true)
      update(v)
    } catch(e) {
      starting=false
      revoke(id)
      if(current(n)) {
        const known=[403,409,422,429].includes(e.httpStatus)
        problem(known?e.message:'未能确认是否已启动，请勿重复提交。'+e.message,known?prepare:null)
      }
    }
  }
  function stopJob() {
    cancelRequested=true
    get('cancel').disabled=true
    get('progress').textContent='正在请求取消，请等待本机确认。'
    if(!starting) poll(true)
  }
  function update(v) {
    job=v
    if(!active(job)) {
      if(v.status==='succeeded'&&!cancelRequested) return review()
      const message=v.status==='succeeded'?'任务已在取消前结束，本次不显示结果。':v.message
      job=null
      return problem(message||'计算已停止。')
    }
    get('progress').innerHTML=progressLine(v)
    get('cancel').disabled=cancelRequested||v.status==='canceling'
    timer=setTimeout(()=>poll(false),500)
  }
  async function poll(stopping) {
    const n=++serial
    clearTimeout(timer)
    get('poll').hidden=true
    try {
      const id=job.task_id
      const v=await (stopping?cancel(id):api(base+'status',{task_id:id}))
      if(!current(n)) return
      if(!validJob(v,id,config)) throw Error(invalidReply)
      update(v)
    } catch(e) {
      if(!current(n)) return
      if([403,404,409].includes(e.httpStatus)) {job=null;return problem(e.message)}
      if(stopping) cancelRequested=false
      get('progress').textContent='暂未确认任务状态，请重新读取或取消，不要重复启动。'+e.message
      get('poll').hidden=false
      get('cancel').disabled=cancelRequested
    }
  }
  async function review() {
    const n=drop()
    show(stage.checking,'<p role="status">正在复核来源、坐标和计算结果…</p>')
    if(!await check(n)) return
    const started=Date.now()
    let v
    try {
      v=await api(base+'review',{...request,task_id:job.task_id})
      if(!await check(n)) return revoke(v?.preview_id)
      if(!validResult(v,seed,config)) throw Error(invalidReply)
      if(!lease(v,started,review)) return
      const r=v.result
      show(stage.title(r),resultView(r,seed,v.expires_in,next?.entry(r,!!previous)))
      if(next) {
        if(get(next.id)) get(next.id).onclick=()=>advance(n,r,false)
        if(get('reopen')) get('reopen').onclick=()=>advance(n,r,true)
      }
      remember()
      stop=viewer(root,r,seed)
      get('review').onclick=review
      get('share').onchange=()=>{get('save').disabled=!get('share').checked}
      get('save').onclick=()=>save(n)
    } catch(e) {
      if(permit!==v?.preview_id) revoke(v?.preview_id)
      if(current(n)) problem(e.message,review)
    }
  }
  // Keep only task handles and the controls to recheck. Returning across
  // multiple levels always goes through review, never a cached result/grant.
  function remember() {
    stage.remember?.({id:job.task_id,config,previous})
  }
  function advance(n,r,resume) {
    if(!current(n)||transfer||!next||resume&&!previous) return
    if(Date.now()>=expires) return problem(stale,review)
    drop()
    const following=next.create(ctx.input,job.task_id,r,record=>{previous=record;remember()})
    child=pathStage({...ctx,back:review},following)
    if(resume) child.restore(previous)
    else child.prepare()
  }
  function restore(record) {
    previous=record.previous
    config=record.config
    job={task_id:record.id,status:'succeeded'}
    review()
  }
  async function save(n) {
    if(!current(n)||!permit||transfer||!get('share').checked) return
    transfer=new AbortController()
    get('save').disabled=get('share').disabled=get('review').disabled=true
    if(next) for(const id of [next.id,'reopen']) if(get(id)) get(id).disabled=true
    try {
      if(!await check(n)) return
      if(!get('share').checked||Date.now()>=expires) return problem(stale,review)
      const file=await api(base+'download',{...request,task_id:job.task_id,preview_id:permit,confirmed:true},{attachment:filename},transfer.signal)
      if(!await check(n)) return
      if(!file.size||Date.now()>=expires) return problem(stale,review)
      const url=URL.createObjectURL(file)
      try {downloadPath(url,filename)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      permit=null
      transfer=null
      get('share').checked=false
      get('review').disabled=false
      if(next) for(const id of [next.id,'reopen']) if(get(id)) get(id).disabled=false
      get('review').focus()
      get('save').textContent='已请求下载'
      if(get('replay')) get('replay').hidden=false
    } catch(e) {
      if(current(n)) problem(e.message,review)
    }
  }
  return {prepare,destroy,restore}
}
