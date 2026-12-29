// A read-only calculation on an explicitly chosen dump. The project draft and
// the RDF editor are independent. Never keep the dump text in the DOM.
import { $ } from './ui.js'
import { frameRange } from './lammps-dump.js'
import { sourceHash } from './periodic-rdf.js'
import { start,setup,conditions,results,unit,axes,fmt,pageSize,layout,chart,nearest,marker,reading,table } from './lammps-msd-view.js'

const base='/api/lammps-msd/',attachment='MolWeave-LAMMPS-MSD.zip'
const invalid='返回内容与轨迹或条件不符，请重新核对。'
const expired='本次核对已过期，请重新读取轨迹并确认条件。'
const changed='文件内容已变，请重新选择完整轨迹。'
const reset=message=>Object.assign(Error(message),{reset:true})
const check=(ok,message=invalid)=>{if(!ok) throw Error(message)}
const integer=(v,lo,hi=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(v)&&v>=lo&&v<=hi
const list=(a,n,f)=>Array.isArray(a)&&a.length===n&&a.every(f)
const same=(x,y)=>list(x,y.length,(v,i)=>v===y[i])
const close=(x,y)=>Number.isFinite(x)&&Number.isFinite(y)&&Math.abs(x-y)<=1e-10*Math.abs(y)
const validTicket=(id,s)=>typeof id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(id)&&integer(s,1,600)
const coords={xu:'xu yu zu',xsu:'xsu ysu zsu','x+image':'x y z ix iy iz','xs+image':'xs ys zs ix iy iz'}

export function verifyInspection(s,q,hash,version) {
  check(s?.editor===q.editor&&s.version===version&&validTicket(s.inspect_id,s.expires_in)&&
    typeof s.example==='boolean'&&typeof s.source_sha256==='string'&&/^[0-9a-f]{64}$/.test(s.source_sha256)&&
    (q.example?q.example==='walk'&&s.example:s.source_sha256===hash))
  check(integer(s.frames,2,2000)&&integer(s.atoms,1,2048)&&s.positions===s.frames*s.atoms&&s.positions<=200000&&
    integer(s.stride,1)&&list(s.steps,s.frames,(v,i)=>integer(v,0)&&(!i||v-s.steps[i-1]===s.stride))&&
    list(s.origin,3,Number.isFinite)&&list(s.box,3,n=>Number.isFinite(n)&&n>=1&&n<=1000)&&
    [null,'real','metal'].includes(s.units)&&Array.isArray(s.notes)&&s.notes.every(t=>typeof t==='string')&&
    Array.isArray(s.types)&&integer(s.types.length,1,64)&&s.types.every((t,i)=>integer(t?.type,1)&&
      integer(t.count,1,s.atoms)&&(!i||t.type>s.types[i-1].type))&&s.types.reduce((n,t)=>n+t.count,0)===s.atoms&&
    integer(s.max_pairs,1,20000000)&&Object.hasOwn(coords,s.coordinates))
  const columns=('id type '+coords[s.coordinates]).split(' ')
  check(list(s.columns,columns.length,c=>columns.includes(c))&&new Set(s.columns).size===columns.length)
}

export function selection(s,f) {
  const {first,last}=frameRange(s,f.first,f.last)
  const units=f.units,timestep=f.dt.trim(),dt=Number(timestep)
  check(['real','metal'].includes(units)&&(!s.units||units===s.units),'请按原计算设置选择 real 或 metal。')
  check(timestep,'请填写每个积分步的时长，单位 '+unit(units)+'。')
  check(timestep.length<=32&&/^\+?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?$/.test(timestep)&&dt>=1e-9&&dt<=1e6,
    '积分步长须为 1e-9 至 1e6 '+unit(units)+' 的正十进制数，最多 32 个字符。')
  const atom_type=f.type===''?null:s.types.find(t=>String(t.type)===f.type)?.type
  check(atom_type!==undefined,'请选择原文件中存在的 type。')
  const selected_atoms=atom_type===null?s.atoms:s.types.find(t=>t.type===atom_type).count
  const selected_frames=last-first+1,pairs=selected_atoms*selected_frames*(selected_frames-1)/2
  check(pairs<=s.max_pairs,'非零滞后样本对有 '+pairs.toLocaleString('zh-CN')+' 个，超过上限 '+s.max_pairs.toLocaleString('zh-CN')+'。请缩短帧范围或单选一种类型。')
  const timestep_ps=dt*(units==='real'?0.001:1)
  return {units,timestep,first,last,atom_type,selected_atoms,selected_frames,pairs,timestep_ps,frame_ps:s.stride*timestep_ps}
}

function verifyVector(a,lag) {
  check(Object.keys(axes).every(key=>Number.isFinite(a?.[key])&&a[key]>=0&&(lag||a[key]===0))&&
    close(a.total,a.x+a.y+a.z))
}

export function verifyView(v,s,p) {
  check(v&&validTicket(v.preview_id,v.expires_in)&&v.declared_units===s.units&&
    ['version','editor','source_sha256','example','frames','atoms','positions','stride','coordinates','max_pairs'].every(k=>v[k]===s[k])&&
    ['origin','box','columns','steps'].every(k=>same(v[k],s[k]))&&Array.isArray(v.notes)&&v.notes.every(t=>typeof t==='string')&&
    list(v.types,s.types.length,(t,i)=>t?.type===s.types[i].type&&t.count===s.types[i].count))
  check(['units','timestep','first','last','atom_type','selected_frames','selected_atoms','pairs'].every(k=>v[k]===p[k])&&
    close(v.frame_ps,p.frame_ps)&&close(v.timestep_ps,p.timestep_ps)&&Array.isArray(v.rows)&&v.rows.length===p.selected_frames)
  for(const [i,r] of v.rows.entries()) {
    check(r?.lag===i&&r.delta_steps===i*v.stride&&r.frame===p.first+i&&r.step===s.steps[r.frame-1]&&
      r.origins===v.rows.length-i&&r.pairs===r.origins*p.selected_atoms&&close(r.time_ps,i*p.frame_ps))
    verifyVector(r.window,i)
    verifyVector(r.single,i)
    if(r.origins===1) check(Object.keys(axes).every(key=>close(r.window[key],r.single[key])))
  }
}

async function source(c) {
  const q={editor:c.editor}
  if(c.example) return {q:{...q,example:c.example}}
  const file=c.file
  check(file?.size,'请选择一个非空的文本 dump。')
  check(file.size<=8*1024*1024,'文件超过 8 MiB，请导出更短的连续采样段。')
  let bytes
  try {bytes=await file.arrayBuffer()} catch {throw reset('无法重读原文件，可能已修改或移走。请重新选择。')}
  let text
  try {text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes)}
  catch {throw reset('文件无法按 UTF-8 读取。请选单个未压缩的 ASCII 或 UTF-8 文本 dump。')}
  const hash=await sourceHash(text)
  if(c.s&&hash!==c.s.source_sha256) throw reset(changed)
  return {q:{...q,text},hash}
}

function plotControls(c) {
  const {get,v}=c,plot=get('plot'),slider=get('lag')
  let i=1,axis='total',page=0,L
  function tabulate() {
    if(get('list').open) get('table').innerHTML=table(v,i,page,axis)
  }
  get('list').ontoggle=()=>{if(c.v===v) tabulate()}
  function draw() {
    L=layout(v,plot.clientWidth,axis)
    plot.innerHTML=chart(v,L,axis,i)
    get('overlap').textContent=!L.max?'所选分量在两种口径下均为零。':
      v.rows.every(r=>r.window[axis]===r.single[axis])?'两条曲线完全重合。':''
  }
  function select(j) {
    i=Math.max(0,Math.min(v.rows.length-1,j))
    const r=v.rows[i]
    slider.value=String(i)
    slider.setAttribute('aria-valuetext',i+' 帧，'+fmt(r.time_ps,10)+' 皮秒')
    c.btn('prev').disabled=i===0
    c.btn('next').disabled=i===v.rows.length-1
    get('read').innerHTML=reading(v,r,axis)
    get('marker').innerHTML=marker(r,L,axis)
    page=Math.floor(i/pageSize)
    tabulate()
  }
  function point(e) {
    const box=plot.getBoundingClientRect()
    const j=nearest(L,(e.clientX-box.left)*L.w/box.width)
    if(i!==j) select(j)
  }
  plot.onpointerdown=e=>{
    if(!e.isPrimary||e.button!==0) return
    plot.setPointerCapture(e.pointerId)
    point(e)
  }
  plot.onpointermove=e=>{if(plot.hasPointerCapture(e.pointerId)) point(e)}
  slider.oninput=()=>select(slider.valueAsNumber)
  c.move=(action,b)=>{
    if(action==='axis') {
      axis=b.dataset.axis
      for(const t of c.root.querySelectorAll('[data-axis]')) t.setAttribute('aria-pressed',String(t===b))
      draw()
      select(i)
    } else if(action==='pagePrev'||action==='pageNext') {
      page+=action==='pagePrev'?-1:1
      tabulate()
      const target=c.btn(action)
      if(target.disabled) c.btn('row').focus()
      else target.focus()
    } else if(action==='prev'||action==='next'||action==='row') {
      select(action==='row'?Number(b.dataset.index):i+(action==='prev'?-1:1))
      if(action==='row'||b.disabled) slider.focus()
    }
  }
  draw()
  select(i)
  c.resize=new ResizeObserver(()=>{if(c.v===v&&plot.isConnected&&plot.clientWidth!==L.w) draw()})
  c.resize.observe(plot)
}

export function lammpsMsd({state,api,dialog,downloadPath}) {
  let active
  const current=c=>active===c&&state.project===c.project&&c.modal.open&&c.root.isConnected
  const fields=c=>Object.fromEntries(['units','dt','type','first','last'].map(k=>[k,c.get(k).value]))
  const signature=c=>JSON.stringify(fields(c))
  function message(c,text='',error=false) {
    const el=c.get('status')
    el.textContent=text
    el.classList.toggle('rdf-error',error)
    if(text) el.scrollIntoView({block:'nearest'})
  }
  function release(c) {
    c.op?.abort()
    c.op=null
    c.get('wait').hidden=true
    c.get('body').inert=false
    c.get('body').removeAttribute('aria-busy')
  }
  function discard(c) {
    release(c)
    c.resize?.disconnect()
    c.v=c.move=c.resize=c.confirmed=null
    c.get('result').replaceChildren()
  }
  function clear(c) {
    discard(c)
    clearTimeout(c.timer)
    c.s=c.file=c.example=null
    c.get('file').value=''
    c.get('setup').replaceChildren()
  }
  function destroy() {
    if(!active) return
    clear(active)
    active=null
  }
  function show(c,stage,msg='',error=false) {
    c.stage=stage
    c.modal.classList.toggle('rdf-wide',stage==='result')
    for(const id of ['input','setup','result']) c.get(id).hidden=id!==stage
    $('.modal-body',c.modal).scrollTop=0
    message(c,msg,error)
    const focus=msg?c.get('status'):stage==='input'?c.btn('file'):$('h3',c.get(stage))
    focus.focus({preventScroll:true})
  }
  function back(c,msg,error=true) {
    clear(c)
    show(c,'input',msg,error)
  }
  function update(c) {
    const el=c.get('hint')
    c.confirmed=null
    c.get('consent').checked=false
    c.btn('run').disabled=true
    c.get('unit').textContent=unit(c.get('units').value)
    try {
      el.textContent=conditions(c.s,selection(c.s,fields(c)))
      c.get('consent').disabled=false
      el.classList.remove('rdf-error')
    } catch(e) {
      el.textContent=e.message
      c.get('consent').disabled=true
      el.classList.add('rdf-error')
    }
  }
  function edit(c,msg,error=true) {
    discard(c)
    update(c)
    show(c,'setup',msg,error)
  }
  function stale(c) {
    if(!c.s||Date.now()<c.expires&&performance.now()<c.deadline) return false
    back(c,expired)
    return true
  }
  function expire(c,seconds) {
    clearTimeout(c.timer)
    c.expires=Date.now()+seconds*1000
    c.deadline=performance.now()+seconds*1000
    c.timer=setTimeout(()=>{if(current(c)) back(c,expired)},seconds*1000)
  }
  async function request(c,label,task,render) {
    if(!current(c)||c.op||stale(c)) return
    const op=c.op=new AbortController()
    const valid=()=>current(c)&&c.op===op&&!stale(c)
    message(c)
    c.get('body').inert=true
    c.get('body').setAttribute('aria-busy','true')
    $('span',c.get('wait')).textContent=label
    c.get('wait').hidden=false
    c.btn('stop').focus()
    try {
      const {q,hash}=await source(c)
      if(!valid()) return
      const reply=await task(q,op.signal)
      if(!valid()) return
      c.op=null
      release(c)
      render(reply,q,hash)
    } catch(e) {
      if(!current(c)||op.signal.aborted||stale(c)) return
      const msg=e.httpStatus===403?'本机服务已重启或授权失效。请妥善保存草稿，重新打开工作台。':e.message||'请重新选择并核对 dump。'
      if(!c.s||e.reset||[403,409,413].includes(e.httpStatus)) back(c,msg)
      else edit(c,msg)
    }
  }
  function inspect(c,file,example) {
    c.file=file
    c.example=example
    return request(c,'正在核对全文件、原子 ID 与镜像…',
      (q,signal)=>api(base+'inspect',q,false,signal),
      (s,q,hash)=>{
        verifyInspection(s,q,hash,state.boot.version)
        c.get('setup').innerHTML=setup(s)
        c.s=s
        expire(c,s.expires_in)
        edit(c)
      })
  }
  function verifyConsent(c) {
    check(c.get('consent').checked&&signature(c)===c.confirmed,'条件已改变，请重新核对单位、积分步长和帧范围。')
  }
  function query(c,q,p) {
    verifyConsent(c)
    const {units,timestep,first,last,atom_type}=p
    return {...q,inspect_id:c.s.inspect_id,source_sha256:c.s.source_sha256,units,timestep,first,last,atom_type,confirmed:true}
  }
  function calculate(c) {
    let p
    return request(c,'正在本机计算各滞后的两组位移…',(q,signal)=>{
      p=selection(c.s,fields(c))
      return api(base+'view',query(c,q,p),false,signal)
    },v=>{
      verifyConsent(c)
      verifyView(v,c.s,p)
      c.get('result').innerHTML=results(v)
      c.v=v
      expire(c,v.expires_in)
      show(c,'result')
      plotControls(c)
    })
  }
  function download(c) {
    const v=c.v
    if(!v||!c.get('share').checked) return
    c.get('share').checked=false
    c.btn('download').disabled=true
    return request(c,'正在重读原文件，复核条件并打包…',async(q,signal)=>{
      const body={...query(c,q,v),preview_id:v.preview_id,confirm_export:true}
      const blob=await api(base+'download',body,{attachment},signal)
      check(blob.size>4&&new DataView(await blob.slice(0,4).arrayBuffer()).getUint32(0)===0x504b0304,'未收到有效 ZIP，请重新核对。')
      return blob
    },blob=>{
      verifyConsent(c)
      check(v===c.v)
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,attachment)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      c.get('share').focus()
    })
  }
  function stop(c) {
    if(!c.op) return
    const msg='已取消等待。迟到的结果不会显示或下载。'
    if(c.s) edit(c,msg,false)
    else back(c,msg,false)
  }
  function input(c,e) {
    e.stopPropagation()
    if(!current(c)||stale(c)) return
    const t=e.target
    if(t===c.get('file')&&e.type==='change') {
      if(c.stage!=='input'||c.op) return back(c,changed)
      const file=t.files[0]
      t.value=''
      if(file) inspect(c,file,null)
    } else if(c.s&&c.get('setup').contains(t)) {
      if(c.op||c.v) return edit(c,'条件已改变，请重新确认。')
      message(c)
      if(t===c.get('consent')) {
        c.confirmed=t.checked?signature(c):null
        c.btn('run').disabled=!t.checked
      } else {
        if(t===c.get('units')) c.get('dt').value=''
        update(c)
      }
    } else if(t===c.get('share')&&!c.op) c.btn('download').disabled=!t.checked
  }
  function click(c,e) {
    const b=e.target.closest('[data-msd]')
    if(!b||b.disabled||!current(c)||stale(c)) return
    const key=b.dataset.msd
    if(c.op) {
      if(key==='stop') stop(c)
      return
    }
    if(c.stage==='input') {
      if(key==='file') c.get('file').click()
      if(key==='walk'||key==='wrapped') inspect(c,null,key)
    } else if(c.stage==='setup') {
      if(key==='change') back(c)
      if(key==='skip'||key==='all') {
        c.get('first').value=key==='skip'?'2':'1'
        c.get('last').value=String(c.s.frames)
        update(c)
      }
      if(key==='run') calculate(c)
    } else if(c.stage==='result') {
      if(key==='edit') edit(c)
      else if(key==='export') c.get('share').focus()
      else if(key==='download') download(c)
      else c.move(key,b)
    }
  }
  function open(trigger) {
    if(active||$('dialog[open]')) return
    dialog('LAMMPS 均方位移 · MSD',start(),'rdf-modal msd-modal')
    const root=$('#msd-root')
    const c=active={trigger,root,modal:root.closest('dialog'),project:state.project,editor:crypto.randomUUID().replaceAll('-',''),
      get:id=>$('#msd-'+id,root),btn:key=>$('[data-msd="'+key+'"]',root)}
    root.addEventListener('click',e=>click(c,e))
    for(const type of ['input','change']) root.addEventListener(type,e=>input(c,e))
    show(c,'input')
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
