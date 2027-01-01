import { $, $$ } from './ui.js'
import { pathNeb } from './path-neb.js'
import { pathBudget, validBudget, sameBudget } from './path-budget.js'
import { sha } from './precision.js'
import { start, setup, review, player, model } from './path-seed-view.js'

const base='/api/path-seed/'
const ticket=id=>typeof id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(id)
const finite=Number.isFinite
const strings=xs=>Array.isArray(xs)&&xs.every(x=>typeof x==='string')
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const validIndex=(i,n)=>Number.isInteger(i)&&i>0&&i<=n
const indices=(xs,n)=>Array.isArray(xs)&&xs.every(i=>validIndex(i,n))&&new Set(xs).size===xs.length
const validAtoms=(xs,n,order)=>Array.isArray(xs)&&xs.length===n&&xs.every((a,i)=>a&&a.index===i+1&&
  ['H','C','N','O','F'].includes(a.element)&&(!order||order[i].element===a.element)&&[a.x,a.y,a.z].every(finite))

// Validate the returned identity, atom numbering and frame metadata before rendering.
// Molecular tests, alignment, interpolation and export authorization live in the service.
export function validEnds(v,source,expected) {
  const n=v?.atoms_count,d=v?.alignment,hint=v?.suggestion
  if(v?.budget!==undefined&&!validBudget(v.budget,n)) return false
  if(hint!==undefined&&(!['example','butane'].includes(source.kind)||hint?.method!=='arc'||
    !['positive','negative'].includes(hint.direction)||![5,7,9].includes(hint.images)||
    !indices(hint.atoms,n)||hint.atoms.length!==4)) return false
  if(source.kind==='butane'&&(!hint||!v?.budget)) return false
  if(source.kind==='xtb'&&!['a','b'].every(side=>
    ['geometry_sha256','relaxation_records_sha256','relaxation_output_sha256','records_sha256'].every(key=>
      sha(expected?.[side]?.[key])&&v?.archive_sha256?.[side]?.[key]===expected[side][key]))) return false
  return v?.kind===source.kind&&Number.isInteger(n)&&n>=4&&n<=32&&typeof v.formula==='string'&&
    Number.isInteger(v.electrons)&&sha(v.source_digest)&&sha(v.a?.geometry_sha256)&&sha(v.b?.geometry_sha256)&&
    validAtoms(v.a.atoms,n)&&validAtoms(v.b.atoms,n,v.a.atoms)&&
    d&&[d.raw_rmsd,d.aligned_rmsd,d.determinant].every(finite)&&Math.abs(d.determinant-1)<1e-6&&
    strings(v.blockers)&&strings(v.warnings)&&Array.isArray(v.bonds)&&
    v.bonds.every(p=>indices(p,n)&&p.length===2)&&Array.isArray(v.axes)&&
    v.axes.every(p=>indices(p?.atoms,n)&&p.atoms.length===4&&same(p.axis,p.atoms.slice(1,3))&&
      indices(p.moving,n)&&p.moving.includes(p.axis[1])&&!p.moving.includes(p.axis[0]))
}
export function validFrames(v,input,ends) {
  const n=ends.atoms_count
  const pair=p=>p===null||p&&indices([p.i,p.j],n)&&finite(p.distance)&&p.distance>=0
  if(!validEnds(v,input.source,ends.archive_sha256)||!sameBudget(ends.budget,v.budget)||v.blockers.length||v.source_digest!==input.source_digest||
    v.a.geometry_sha256!==ends.a.geometry_sha256||v.b.geometry_sha256!==ends.b.geometry_sha256||
    !same(v.atoms,input.atoms)||v.method!==input.method||v.images!==input.images||
    v.direction!==input.direction||!strings(v.limits)||!indices(v.moving,n)||
    (v.method==='arc'?
      (!finite(v.turn_deg)||Math.sign(v.turn_deg)!==(input.direction==='positive'?1:-1)||
       !ends.axes.some(x=>same(x.axis,v.atoms.slice(1,3))&&same(v.moving,x.moving))):
      v.turn_deg!==null||v.moving.length!==0)||
    !Array.isArray(v.frames)||v.frames.length!==v.images||!v.frames.every((f,i)=>f?.index===i+1&&
      finite(f.t)&&Math.abs(f.t-i/(v.images-1))<1e-8&&validAtoms(f.atoms,n,ends.a.atoms)&&
      (finite(f.dihedral_deg)||f.dihedral_deg===null)&&pair(f.closest)&&pair(f.closest_nonbonded)&&
      strings(f.risks)&&strings(f.warnings))) return false
  const risk=v.frames.some(f=>f.risks.length)
  return risk?v.ready===false&&v.preview_id===null&&v.expires_in===0:
    v.ready===true&&ticket(v.preview_id)&&Number.isInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600
}
export async function readXYZ(file,text,side) {
  const error=()=>Error(side+' 需为非空 UTF-8 单帧 XYZ，每份最多 32 KiB。')
  if(file) {
    if(!file.size||file.size>32768) throw error()
    try {text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())}
    catch {throw error()}
  }
  if(!text.trim()||text.includes('\0')||text.length>32768||new TextEncoder().encode(text).length>32768) throw error()
  return text
}

function sources(root,changed) {
  const sides=['a','b'].map(key=>{
    const panel=$('#ps-'+key,root),field=$('textarea',panel),picker=$('input',panel),note=$('.ps-file',panel)
    const side=key==='a'?'起点 A':'终点 B'
    let file
    function set(next) {
      file=next
      field.hidden=!!file
      note.hidden=!file
      $('span',note).textContent=file?`已选 ${side} · ${file.size} 字节`:''
      changed()
    }
    $('#ps-pick-'+key,root).onclick=()=>picker.click()
    picker.onchange=()=>{
      const selected=picker.files[0]
      picker.value=''
      if(selected) set(selected)
    }
    $('#ps-paste-'+key,root).onclick=()=>{set(null);field.focus()}
    field.oninput=changed
    return {read:()=>readXYZ(file,field.value,side),clear:()=>{field.value='';set(null)}}
  })
  $('#ps-clear',root).onclick=()=>{
    sides.forEach(s=>s.clear())
    $('textarea',root).focus()
  }
  return async()=>{
    const [a,b]=await Promise.all(sides.map(x=>x.read()))
    return {kind:'xyz',a,b}
  }
}

function settings(root,v,changed) {
  const get=id=>$('#ps-'+id,root)
  const slots=$$('[data-ps-slot]',root)
  const name=i=>v.a.atoms[i-1].element+i
  const axis=get('axis'),method=get('method'),pick=get('pick')
  const ids=()=>slots.map(s=>Number(s.value))
  const numbers=()=>ids().filter(Boolean)
  const set=nums=>slots.forEach((s,n)=>{s.value=String(nums[n]||'')})
  let picking=false,problem=''
  function highlight(values) {
    for(const scene of scenes) scene.highlight(values.map(i=>i-1))
    for(const b of $$('[data-ps-atom]',root))
      b.setAttribute('aria-pressed',String(values.includes(Number(b.dataset.psAtom))))
  }
  function select(i) {
    if(picking) {
      if(numbers().includes(i)) {
        get('pick-note').textContent=name(i)+' 已选，请选不同的原子。'
        return
      }
      set(numbers().concat(i))
      picking=numbers().length<4
      refresh()
    } else {
      highlight([i])
      get('pick-note').textContent=`两端同时标记 ${name(i)} · XYZ 第 ${i+2} 行（含两行头）`
    }
  }
  const scenes=$$('.scene',root).map((el,i)=>model(el,v,i?'b':'a',select))
  for(const b of $$('[data-ps-atom]',root)) b.onclick=()=>select(Number(b.dataset.psAtom))
  function updateBudget() {
    const box=get('budget'),images=get('images')
    const expanded=$('details',box)?.open
    box.innerHTML=pathBudget(v,{images:Number(images.value),method:method.value,direction:get('direction').value,
      confirmed:get('map').checked&&get('state').checked,problem})
    if(expanded) $('details',box).open=true
    const fewer=get('fewer')
    if(fewer) fewer.onclick=()=>{
      images.value=fewer.dataset.images
      refresh()
      images.focus()
    }
  }
  function refresh(notify=true) {
    const nums=numbers(),arc=method.value==='arc'
    const group=v.axes.find(x=>same(x.axis,ids().slice(1,3)))
    const match=v.axes.findIndex(x=>same(x.atoms,nums))
    axis.value=match<0?'':String(match)
    get('turn').hidden=!arc
    pick.setAttribute('aria-pressed',String(picking))
    pick.textContent=picking?'结束点选':'依次点选四个原子'
    highlight(nums)
    get('pick-note').textContent=picking?`请选择第 ${nums.length+1} 个原子。已选 ${nums.map(name).join('–')||'无'}`:''
    problem=picking?'请完成或结束点选。':(arc||nums.length)&&(nums.length!==4||new Set(nums).size!==4)?
      '二面角需四个不同的原子。'+(arc?'':'直线可清空编号。'):arc&&!group?'中间两个原子需要是候选转轴，请检查环或共线情况。':''
    get('axis-note').textContent=problem||(arc?
      `绕 ${name(nums[1])} → ${name(nums[2])} 转动。k 侧包括 ${group.moving.map(name).join('、')}，轴上原子不绕行。请核实为可转动的单键。`:
      '每对同号原子沿直线移动，可能穿过其它原子。可选四编号观察二面角。')
    get('axis-note').classList.toggle('ps-risk',!!problem)
    updateBudget()
    if(notify) changed()
  }
  function payload(source) {
    if(!slots.length||problem||!get('map').checked||!get('state').checked) return null
    return {source,source_digest:v.source_digest,images:Number(get('images').value),atoms:numbers(),
      method:method.value,direction:method.value==='arc'?get('direction').value:null,
      state_confirmed:true,mapping_confirmed:true}
  }
  if(slots.length) {
    if(v.suggestion) {
      const hint=v.suggestion
      method.value=hint.method
      get('images').value=String(hint.images)
      get('direction').value=hint.direction
      set(hint.atoms)
    } else if(v.kind==='example') {method.value='arc';set([4,1,3,5])}
    $('option[value=arc]',method).disabled=!v.axes.length
    axis.onchange=()=>{
      picking=false
      if(axis.value!=='') set(v.axes[Number(axis.value)].atoms)
      else set([])
      refresh()
    }
    for(const s of slots) s.onchange=()=>{picking=false;refresh()}
    pick.onclick=()=>{picking=!picking;if(picking) set([]);refresh();if(picking) $('#ps-ids button',root).focus()}
    get('reset').onclick=()=>{picking=false;set([]);refresh()}
    for(const k of ['method','images','direction']) get(k).onchange=refresh
    for(const k of ['map','state']) get(k).onchange=()=>{updateBudget();changed()}
  }
  return {payload,init:()=>{if(slots.length) refresh(false)},destroy:()=>scenes.forEach(s=>s.destroy())}
}

export function pathSeed({state,api,dialog,downloadPath}) {
  let active
  const revoke=id=>{if(ticket(id)) api(base+'revoke',{preview_id:id}).catch(()=>{})}
  function open(trigger,xtb,evidence) {
    dialog('准备构型路径',start(xtb),'ps-modal')
    const root=$('#ps'),get=id=>$('#ps-'+id,root),status=get('status')
    const p=state.project,step=state.step,plan=p?.selected_plan_id,revision=p?.updated_at
    const live=()=>active===c&&root.isConnected&&state.project===p&&state.step===step&&
      p?.updated_at===revision&&p?.selected_plan_id===plan
    const c=active={trigger,destroy(){invalidate();form?.destroy()}}
    let op,source,ends,form,result,timer,stop,expires,neb
    function sync() {
      get('cancel').hidden=!op
      for(const id of ['inspect','example','butane','reload']) if(get(id)) get(id).disabled=!!op
      if(get('preview')) get('preview').disabled=!!op||!form?.payload(source)
      if(get('download')) get('download').disabled=!!op||!result?.preview_id||!get('confirm').checked
      if(get('confirm')) get('confirm').disabled=!!op||!result?.preview_id
      if(get('neb-open')) get('neb-open').disabled=!!op
    }
    function note(text='',bad=false) {
      status.textContent=text
      status.classList.toggle('ps-risk',bad)
      sync()
      if(bad) status.focus()
    }
    function begin(text) {
      op={start:Date.now(),controller:new AbortController()}
      note(text)
      return op
    }
    function current(job) {
      if(op!==job) return false
      if(live()) return true
      invalidate()
      if(root.isConnected) note('项目或选择已变化，请重新打开。',true)
      return false
    }
    function show(page) {
      for(const id of ['start','setup','review','neb']) get(id).hidden=page!==id
      const heading=$('h3',get(page))
      heading.focus({preventScroll:true})
      heading.scrollIntoView({block:'start'})
    }
    function invalidate() {
      neb?.destroy()
      neb=null
      get('neb').replaceChildren()
      clearTimeout(timer)
      op?.controller.abort()
      op=null
      revoke(result?.preview_id)
      result=null
      stop?.()
      stop=null
      get('review').replaceChildren()
    }
    function adjust(message='',bad=false) {
      invalidate()
      show('setup')
      note(message,bad)
      if(!bad) get('method')?.focus()
    }
    function reset(message='',bad=false) {
      invalidate()
      form?.destroy()
      source=ends=form=null
      get('setup').replaceChildren()
      show('start')
      note(message,bad)
    }
    function change() {
      if(stop||neb) return adjust('条件已更改，请重新预览。')
      const pending=!!op
      invalidate()
      note(pending?'已放弃上次请求，请按新条件重新核对。':'')
    }
    const read=xtb?null:sources(root,()=>form?reset('端点已变化，请重新核对。'):change())
    async function inspect(initial) {
      if(!live()||op) return
      const job=begin('在本机核对端点与编号…')
      try {
        const s=initial||await read()
        if(!current(job)) return
        const v=await api(base+'inspect',{source:s},false,job.controller.signal)
        if(!current(job)) return
        if(!validEnds(v,s,evidence)) throw Error('没有收到完整的端点和编号，请重新核对。')
        source=s
        ends=v
        const panel=get('setup')
        panel.innerHTML=setup(v)
        form=settings(panel,v,change)
        form.init()
        get('back').onclick=()=>reset()
        if(get('preview')) get('preview').onclick=preview
        op=null
        show('setup')
        note()
      } catch(e) {
        if(current(job)) reset(e.message,true)
      }
    }
    const matches=input=>JSON.stringify(form?.payload(source))===JSON.stringify(input)
    // Re-read the browser's selected File, not a client path. Some browsers expose
    // a snapshot, so a changed file on disk still needs to be explicitly reselected.
    async function unchanged(input) {
      let fresh=input.source
      if(fresh.kind==='xyz') {
        try {fresh=await read()} catch {fresh=null}
      }
      return matches(input)&&fresh?.a===source?.a&&fresh?.b===source?.b
    }
    async function currentInput(job,input) {
      if(!current(job)) return false
      const same=await unchanged(input)
      if(!current(job)) return false
      if(!same) {
        reset('端点已改变或无法读取，请重新选择并核对。',true)
        return false
      }
      return true
    }
    async function preview() {
      const input=form?.payload(source)
      if(!live()||op||!input) return
      const job=begin('正在逐帧检查近接和变形…')
      let v
      try {
        if(!await currentInput(job,input)) return
        // Let stale preview replies arrive so we can revoke their exact tickets.
        v=await api(base+'preview',input)
        if(!await currentInput(job,input)) return revoke(v.preview_id)
        if(!validFrames(v,input,ends)) throw Error('预览与本次端点、设置或帧号不一致，请重新核对。')
        expires=job.start+1000*v.expires_in
        if(v.ready&&Date.now()>=expires) throw Error('预览已过期，请重试。')
        const panel=get('review')
        panel.innerHTML=review(v)
        stop=player(panel,v)
        result=v
        op=null
        get('adjust').onclick=()=>adjust()
        if(v.ready) {
          timer=setTimeout(()=>adjust('预览已过期，请重新核对。',true),expires-Date.now())
          if(get('neb-open')) get('neb-open').onclick=()=>{
            if(op||neb||!live()) return
            if(Date.now()>=expires||!matches(input)) return adjust('请重新核对初值。',true)
            // The solver receives the complete input, never the geometry ZIP permit.
            invalidate()
            note()
            get('review').hidden=true
            get('neb').hidden=false
            neb=pathNeb({root:get('neb'),input,seed:v,api,downloadPath,live,
              unchanged:()=>unchanged(input),back:()=>adjust(),invalid:()=>reset('端点已改变，请重新核对。',true)})
            neb.prepare()
          }
          get('confirm').onchange=sync
          get('download').onclick=()=>save(input)
        } else get('fix').onclick=()=>adjust()
        show('review')
        note()
      } catch(e) {
        revoke(v?.preview_id)
        if(!current(job)) return
        if(e.httpStatus===409) reset(e.message,true)
        else {invalidate();note(e.message,true)}
      }
    }
    async function save(input) {
      const id=result?.preview_id
      if(!id||op||!get('confirm').checked) return
      if(!live()||Date.now()>=expires||!matches(input)) return adjust('预览已失效，请重新核对。',true)
      const job=begin('正在重核来源和每一帧…'),filename='MolWeave-path-seed.zip'
      try {
        if(!await currentInput(job,input)) return
        const file=await api(base+'download',{input,preview_id:id,confirmed:true},{attachment:filename},job.controller.signal)
        if(!await currentInput(job,input)) return
        if(Date.now()>=expires||!file.size) return adjust('未保存，请重新预览。',true)
        const url=URL.createObjectURL(file)
        try {downloadPath(url,filename)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        op=null
        result=null
        clearTimeout(timer)
        get('confirm').checked=false
        note('已请求下载。再次保存请先调整设置并重新预览。')
        status.focus()
      } catch(e) {
        if(current(job)) reset(e.message+' 请重新核对端点。',true)
      }
    }
    get('cancel').onclick=()=>{
      if(result) return adjust('已取消下载，请重新预览。')
      invalidate()
      note('已取消本次核对。')
      get(form?'preview':xtb?'reload':'inspect')?.focus()
    }
    if(xtb) {
      get('reload').onclick=()=>inspect(xtb)
      inspect(xtb)
    } else {
      get('inspect').onclick=()=>inspect()
      for(const kind of ['example','butane']) get(kind).onclick=()=>inspect({kind})
      get('example').focus()
    }
  }
  return {open,destroy(){active?.destroy();active=null},get trigger(){return active?.trigger}}
}
