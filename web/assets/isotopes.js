import { $, $$, btn, icon, esc, warnings } from './ui.js'
import { Scene, draftXYZ } from './scene.js'
import { digest, sha } from './precision.js'
import { completeFrequencies, checkMode, checkTrajectory, modeCounts, waveNumber } from './vibrations.js'
import { editShell, editChoices, editFooter, choices, matching, replaceMass, sameSelection, validSelection,
  partitions, extent, nearest, distribution, detail, readShell, motion, largest } from './isotope-view.js'

const path='/xtb/isotopes/'
const sides=['a','b']
const mismatch='无法核对本次频率原件、质量选择或模式数据，请重新打开项目核对来源。'
const check=ok=>{if(!ok) throw Error(mismatch)}
const same=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((n,i)=>n===b[i])
const vector=v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite)
const fields=['index','frequency_cm1','check_frequency_cm1','delta_cm1','uncertain']
// Only typed isotope codes go to the service. This is an independent display guard.
const nuclides={
  H:[1.00782503223,2.01410177812],C:[12,13.00335483507],N:[14.00307400443,15.00010889888],
  O:[15.99491461957,16.9991317565,17.99915961286],Li:[6.0151228874,7.0160034366]
}
export function sourceQuery(p,r) {
  check(completeFrequencies(p,r)&&p.updated_at&&p.id&&/^[a-f0-9]{12}$/.test(r.run_id))
  return {plan_id:p.selected_plan_id,updated_at:p.updated_at,run_id:r.run_id}
}
export function comparisonQuery(q,s,a,b) {
  check(validSelection(s,a)&&validSelection(s,b)&&b.length&&!sameSelection(a,b)&&sha(s.source_sha256))
  const clean=rows=>rows.map(({atom,isotope})=>({atom,isotope}))
  return {...q,source_sha256:s.source_sha256,a:clean(a),b:clean(b)}
}
function checkGroup(s,g,rows) {
  check(g&&validSelection(s,g.substitutions)&&sameSelection(g.substitutions,rows)&&vector(g.center_of_mass_angstrom)&&
    Array.isArray(g.modes)&&g.modes.length===s.mode_count&&g.modes.every(checkMode))
  const masses=s.masses_amu.slice()
  for(const {atom,isotope} of rows)
    masses[atom-1]=s.isotopes[s.elements[atom-1]].find(row=>row.isotope===isotope).mass_amu
  check(same(g.masses_amu,masses))
  const counts=modeCounts(g.modes)
  check(['negative_count','low_count','uncertain_count'].every(k=>counts[k]===g[k]))
  for(const m of g.modes) {
    const d=m.displacements
    check(Array.isArray(d)&&d.length===s.atom_count&&d.every(vector)&&
      Math.abs(Math.max(...d.map(x=>Math.hypot(...x)))-1)<1e-6)
    const near=g.modes.filter(n=>n!==m&&Math.abs(n.frequency_cm1-m.frequency_cm1)<=5)
    check(same(m.nearby,near.map(n=>n.index)))
  }
}
export async function verifySource(p,r,boot,s) {
  const q=sourceQuery(p,r)
  check(s&&Object.entries(q).every(([k,v])=>s[k]===v)&&s.project_id===p.id&&s.version===boot.version&&
    ['source_run_id','atom_count','charge','multiplicity','system_id','linear','rigid_modes','method','basis','geometry_sha256',
      'hessian_sha256','max_force_eh_bohr','mode_count'].every(k=>s[k]===r[k])&&
    sha(s.source_sha256)&&sha(s.geometry_sha256)&&sha(s.hessian_sha256)&&s.tblite_version==='0.8.0'&&
    s.source_precision===(r.source_precision||'standard')&&typeof s.source_version==='string'&&
    ['input_sha256','output_sha256'].every(k=>sha(s[k])&&s[k]===r[k])&&
    same(s.steps_angstrom,r.steps_angstrom)&&same(s.elements,p.structures[0].atoms.map(a=>a.element))&&
    same(s.masses_amu,r.masses_amu)&&s.masses_amu.length===s.atom_count&&s.masses_amu.every(n=>Number.isFinite(n)&&n>0)&&
    s.isotopes&&Array.isArray(s.warnings)&&s.warnings.every(x=>typeof x==='string')&&typeof s.xyz==='string')
  const geometry=draftXYZ(s.xyz)
  check(geometry&&same(s.elements,geometry.atoms.map(a=>a.element))&&await digest(s.xyz)===s.geometry_sha256)
  for(const [element,items] of Object.entries(s.isotopes)) {
    const values=nuclides[element]
    check(Array.isArray(values)&&Array.isArray(items)&&items.length===values.length&&values.every(mass=>
      items.some(x=>x?.isotope===element+'-'+Math.round(mass)&&x.mass_amu===mass)))
  }
  check(choices(s).length&&s.elements.every(el=>!Object.hasOwn(nuclides,el)||s.isotopes[el]))
  checkGroup(s,s.baseline,[])
  check(s.baseline.modes.every((m,i)=>fields.every(k=>m[k]===r.modes[i][k])))
  return geometry
}
export async function verifyComparison(p,r,boot,s,query,v) {
  await verifySource(p,r,boot,v)
  check(v.source_sha256===query.source_sha256&&v.source_sha256===s.source_sha256&&v.source_version===s.source_version&&
    v.updated_at===query.updated_at&&v.run_id===query.run_id&&v.plan_id===query.plan_id&&
    typeof v.preview_id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)&&
    Number.isInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600)
  for(const el of choices(s)) {
    check(v.isotopes[el].every(x=>s.isotopes[el].some(y=>y.isotope===x.isotope&&y.mass_amu===x.mass_amu)))
  }
  comparisonQuery(query,s,query.a,query.b)
  for(const k of sides) checkGroup(v,v[k],query[k])
  if(!query.a.length) check(v.a.modes.every((m,i)=>fields.every(key=>m[key]===s.baseline.modes[i][key])))
}
export function verifyMotion(p,v,request,view) {
  check(sides.includes(request.side)&&Number.isInteger(request.mode_index)&&
    ['run_id','preview_id','side','mode_index','source_sha256'].every(k=>view?.[k]===request[k])&&
    view.xyz===v.xyz&&view.geometry_sha256===v.geometry_sha256&&v.preview_id===request.preview_id&&v.run_id===request.run_id&&
    v.source_sha256===request.source_sha256)
  const m=v[request.side].modes[request.mode_index-1]
  const {center,frames}=checkTrajectory(p,m,view)
  check(frames.length===21)
  for(const [i,frame] of frames.entries()) {
    const expected=motion(center,m,i)
    check(frame.every((atom,j)=>['x','y','z'].every(k=>Math.abs(atom[k]-expected[j][k])<=1e-6)))
  }
  return frames
}

const chooseElement=(c,element)=>{
  check(choices(c.s).includes(element))
  c.element=element
  c.code=c.s.isotopes[element].at(-1).isotope
  c.fragment=0
}
const focus=el=>{if(el?.isConnected){el.focus({preventScroll:true});el.scrollIntoView({block:'nearest'})}}
const key=k=>`[data-side="${k}"]`
const atomChip=n=>`.iso-chips [data-atom="${n}"]`
const visibleNames={H:'氢',C:'碳',O:'氧',N:'氮',Li:'锂'}
export function isotopes({state,api,endpoint,dialog,downloadPath}) {
  let active
  const live=c=>active===c&&c?.root.isConnected&&state.project===c.p&&state.step===3&&
    c.p.id===c.id&&c.p.selected_plan_id===c.q.plan_id&&c.p.updated_at===c.q.updated_at&&
    c.p.results[c.index]===c.r&&c.q.run_id===c.r.run_id
  const note=(c,text='',bad=false)=>{
    if(!live(c)) return
    const el=$('#iso-status')
    el.classList.toggle('iso-error',bad)
    el.textContent=text
  }
  const abort=c=>{
    c.op?.abort()
    c.op=null
    note(c)
  }
  function stop(c) {
    if(!c.frame) return
    cancelAnimationFrame(c.frame)
    c.frame=null
    const button=$('[data-act=isotopePlay]',c.root)
    if(button) {
      button.innerHTML=icon('play')+'播放'
      button.setAttribute('aria-pressed','false')
    }
  }
  function reset(c) {
    stop(c)
    abort(c)
    clearTimeout(c.timer)
    c.scene?.destroy()
    c.scene=c.ticket=null
  }
  function destroy() {
    if(active) reset(active)
    active=null
  }
  document.addEventListener('visibilitychange',()=>{if(active&&document.hidden) stop(active)})
  const run=async(c,action,body,message,fn)=>{
    if(!live(c)||c.op) return
    const op=c.op=new AbortController()
    const download=action==='download'
    note(c,message)
    try {
      const reply=await api(endpoint(path+action),body,download?{attachment:'MolWeave-isotopes.zip'}:false,op.signal)
      if(!live(c)||op!==c.op) return
      // The checks can yield while hashing the exact relaxed XYZ.
      if(action==='source') {
        const g=await verifySource(c.p,c.r,state.boot,reply)
        if(!live(c)||op!==c.op) return
        c.geometry=g
      }
      if(action==='compare') await verifyComparison(c.p,c.r,state.boot,c.s,body,reply)
      if(!live(c)||op!==c.op) return
      c.op=null
      note(c)
      fn(reply)
    } catch(e) {
      if(!live(c)||op.signal.aborted) return
      c.op=null
      if(action==='source') {
        c.root.innerHTML=`<div class="stack">${warnings([e.message])}<p>请确认原松弛、双步长频率和力常数文件完整。可重新打开项目或从合格松弛记录另行授权频率核验。</p>
          ${btn('isotopeRetry','重新核对来源','reset','outline')}</div>`
        focus($('[data-act=isotopeRetry]'))
      } else {
        edit(c)
        note(c,e.message+' 选择已保留，请核对后再重算。',true)
      }
    }
  }
  function source(c) {
    if(c.op) return
    c.root.replaceChildren()
    return run(c,'source',c.q,'正在核对原松弛、力常数和频率记录…',s=>{
      c.s=s
      c.fragments=partitions(c.p.systems[0].fragments,s.atom_count)
      chooseElement(c,choices(s)[0])
      edit(c)
    })
  }
  function open(trigger) {
    if(active||$('dialog').open||state.step!==3||!trigger.isConnected) return
    const p=state.project,index=Number(trigger.dataset.i),r=p.results[index],q=sourceQuery(p,r)
    dialog('同位素重算','<div id="iso-body"></div><div id="iso-status" role="status"></div>','wide batch-modal structure-modal iso-modal')
    const c=active={trigger,p,q,r,index,id:p.id,a:[],b:[],edit:'b',undo:[],root:$('#iso-body')}
    return source(c)
  }
  function controls(c,selector) {
    abort(c)
    const expanded=$('.iso-masses',c.root)?.open
    $('#iso-pick').innerHTML=editChoices(c)
    $('#iso-apply').innerHTML=editFooter(c)
    $('.iso-masses').open=!!expanded
    c.scene.highlight(c[c.edit].map(r=>r.atom-1))
    $('#iso-element').onchange=e=>{
      chooseElement(c,e.target.value)
      controls(c,'#iso-element')
    }
    $('#iso-mass').onchange=e=>{
      if(c.s.isotopes[c.element].some(x=>x.isotope===e.target.value)) c.code=e.target.value
      controls(c,'#iso-mass')
    }
    const filter=$('#iso-fragment')
    if(filter) filter.onchange=()=>{
      c.fragment=filter.selectedIndex
      controls(c,'#iso-fragment')
    }
    if(selector) focus($(selector))
  }
  function edit(c) {
    reset(c)
    $('#modal-title').textContent='同位素重算'
    c.root.innerHTML=editShell(c.s)
    c.scene=new Scene($('#iso-structure .scene'),n=>{
      if(!live(c)||c.ticket) return
      const element=c.s.elements[n-1]
      if(!choices(c.s).includes(element)) return note(c,'当前不支持替换该元素。')
      if(c.element!==element) chooseElement(c,element)
      if(!matching(c).includes(n)) c.fragment=0
      controls(c,atomChip(n))
      note(c,`已定位 ${element}${n}（${visibleNames[element]}），点击对应编号可替换。`)
    })
    c.scene.set(c.geometry,'<h2>原始编号</h2>','','')
    if(c.s.atom_count>8) c.scene.zoom=.88
    c.scene.root.querySelector('.scene-help').textContent='点击原子定位编号 · 拖动旋转'
    c.scene.labels=c.s.atom_count<=8
    controls(c,'#iso-element')
    $('dialog').scrollTop=0
  }
  function apply(c,indices,selector) {
    const prev=c[c.edit]
    const remove=indices.every(n=>prev.some(r=>r.atom===n&&r.isotope===c.code))
    const next=replaceMass(c.s,prev,indices,remove?'':c.code)
    if(!next||sameSelection(prev,next)) return
    c.undo.push({edit:c.edit,prev,element:c.element,code:c.code,fragment:c.fragment})
    if(c.undo.length>64) c.undo.shift()
    c[c.edit]=next
    controls(c,selector)
  }
  function compare(c) {
    if(c.op||c.ticket) return
    const query=comparisonQuery(c.q,c.s,c.a,c.b),start=Date.now()
    $('[data-act=isotopeCompare]').disabled=true
    return run(c,'compare',query,'正在按两组质量重新投影并求解双步长振型…',v=>{
      c.ticket={v,query,expires:start+v.expires_in*1000}
      if(!fresh(c)) return
      c.timer=setTimeout(()=>{if(live(c)&&c.ticket?.v===v) expired(c)},c.ticket.expires-Date.now())
      present(c)
    })
  }
  function expired(c) {
    edit(c)
    note(c,'本次对照已过期，质量选择已保留。请重新对照。',true)
  }
  function fresh(c) {
    if(!live(c)||!c.ticket) return false
    if(Date.now()>=c.ticket.expires) {expired(c);return false}
    return true
  }
  function frame(c,i,quick=false) {
    if(!c.ticket||!Number.isInteger(i)||i<0||i>20) return
    const input=$('#iso-frame')
    const message=(i===10?'中心':i<10?'负向':'正向')+` · ${i+1}/21`
    input.value=i
    input.setAttribute('aria-valuetext',message)
    $('#iso-step').textContent=message
    c.scene.data.atoms=c.frames[i]
    if(c.scene.measuring) c.scene.hint()
    c.scene.request(quick)
  }
  function play(c,button) {
    if(!fresh(c)) return
    if(c.frame) {stop(c);frame(c,Number($('#iso-frame').value));return}
    button.innerHTML=icon('pause')+'暂停'
    button.setAttribute('aria-pressed','true')
    let last=0,i=Number($('#iso-frame').value),step=1
    const advance=time=>{
      if(!live(c)||!c.ticket) return
      if(time-last>=70) {
        if(i===20) step=-1
        if(i===0) step=1
        i+=step
        frame(c,i,true)
        last=time
      }
      c.frame=requestAnimationFrame(advance)
    }
    c.frame=requestAnimationFrame(advance)
  }
  function highlight(c,indices) {
    c.scene.highlight(indices)
    for(const el of $$('[data-act=isotopeMark]',c.root)) {
      const marked=indices.includes(Number(el.dataset.atom)-1)
      el.setAttribute('aria-pressed',String(marked))
      el.closest('tr').classList.toggle('iso-sel',marked)
    }
  }
  function show(c,k,index,focusTrack=false) {
    if(!fresh(c)||!sides.includes(k)||!Number.isInteger(index)) return
    const {v}=c.ticket,m=v[k].modes[index-1]
    if(!m) return
    stop(c)
    abort(c)
    const expanded=$('.iso-vectors')?.open
    c.side=k
    c.mode=m
    $('#iso-mode').value=k+index
    $('[data-act=isotopePrev]').disabled=index===1
    $('[data-act=isotopeNext]').disabled=index===v.mode_count
    $('[data-act=isotopeDownload]').disabled=false
    $('[data-act=isotopeDownload]').innerHTML=icon('download')+`下载 ${k.toUpperCase()}${index} 核对 ZIP`
    $('#iso-verify').replaceChildren()
    $('#iso-detail').innerHTML=detail(v,k,m)
    $('.iso-vectors').open=!!expanded
    $('#iso-plot').innerHTML=distribution(v,k,index)
    $('#iso-live').textContent=`组成 ${k.toUpperCase()} 振型 ${index}，主波数 ${waveNumber(m.frequency_cm1)} cm⁻¹${m.uncertain?'，待复核':''}`
    for(const el of $$('[data-act=isotopeRow]',c.root)) {
      const selected=el.dataset.side===k&&Number(el.dataset.index)===index
      el.setAttribute('aria-pressed',String(selected))
      el.closest('tr').classList.toggle('iso-sel',selected)
    }
    c.frames=Array.from({length:21},(_,i)=>motion(c.geometry,m,i))
    c.scene.frameBounds=[...c.frames[0],...c.frames.at(-1)]
    highlight(c,largest(m))
    c.scene.root.querySelector('.scene-title').innerHTML=`<h2>${k.toUpperCase()}${index}</h2>`
    frame(c,10)
    const track=$('.iso-track'+key(k))
    if(focusTrack) focus(track)
  }
  function present(c) {
    c.scene.destroy()
    $('#modal-title').textContent='同位素对照'
    c.root.innerHTML=readShell(c.ticket.v)+'<span id="iso-live" role="status"></span>'
    c.scene=new Scene($('#iso-structure .scene'))
    c.scene.set({...c.geometry},'','','')
    c.scene.zoom=.84
    c.scene.labels=c.s.atom_count<=8
    $('#iso-frame').oninput=e=>{stop(c);frame(c,e.target.valueAsNumber)}
    $('#iso-mode').onchange=e=>{
      const value=e.target.value
      show(c,value[0],Number(value.slice(1)))
    }
    $('#iso-plot').onclick=e=>{
      const track=e.target.closest('.iso-track')
      if(!track||!fresh(c)) return
      const k=track.dataset.side,{lo,hi}=extent(c.ticket.v)
      const {left,width}=track.getBoundingClientRect()
      const x=lo+(hi-lo)*(e.clientX-left)/width
      show(c,k,nearest(c.ticket.v[k].modes,x,k===c.side?c.mode.index:0),true)
    }
    $('#iso-plot').onkeydown=e=>{
      const k=e.target.dataset.side
      if(!sides.includes(k)) return
      const i=c.side===k?c.mode.index:1
      const next={ArrowRight:i+1,ArrowUp:i+1,ArrowLeft:i-1,ArrowDown:i-1,Home:1,End:c.s.mode_count}[e.key]
      if(!Number.isInteger(next)) return
      e.preventDefault()
      show(c,k,Math.min(c.s.mode_count,Math.max(1,next)),true)
    }
    show(c,'b',c.s.mode_count)
    focus($('.iso-track[data-side=b]'))
    $('dialog').scrollTop=0
  }
  function verify(c,download) {
    if(!fresh(c)||c.op||$('#iso-mode').value!==c.side+c.mode.index) return
    stop(c)
    const {query,v}=c.ticket
    const body={...query,preview_id:v.preview_id,side:c.side,mode_index:c.mode.index}
    return run(c,download?'download':'mode',body,'正在重新核对本机原件与当前振型…',reply=>{
      if(!fresh(c)) return
      if(download) {
        const url=URL.createObjectURL(reply)
        downloadPath(url,'MolWeave-isotopes.zip')
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        note(c,'当前模式核对包已准备。解压后可手动打开 mode.xyz 和 mode.vmd。')
        return
      }
      c.frames=verifyMotion(c.p,v,body,reply)
      frame(c,Number($('#iso-frame').value))
      const panel=$('#iso-verify')
      panel.innerHTML=`<img alt="${c.side.toUpperCase()}${c.mode.index} 振型方向图" src="data:image/png;base64,${reply.image_base64}">
        <small>已核对 21 帧与该振型的原子方向。${esc(reply.caption)}</small>${warnings(reply.warnings)}`
      panel.scrollIntoView({block:'nearest'})
    })
  }
  const guard=fn=>button=>{
    const c=active
    if(!live(c)||!button.isConnected||!c.root.contains(button)) return
    return fn(c,button)
  }
  const actions={
    isotopeOpen:open,isotopeRetry:guard(source),isotopeCompare:guard(compare),
    isotopeSide:guard((c,b)=>{
      const k=b.dataset.side
      if(!sides.includes(k)) return
      c.edit=k
      controls(c,'.iso-sides '+key(k))
    }),
    isotopeAtom:guard((c,b)=>{
      const n=Number(b.dataset.atom)
      if(matching(c).includes(n)) apply(c,[n],atomChip(n))
    }),
    isotopeAll:guard(c=>apply(c,matching(c),'[data-act=isotopeAll]')),
    isotopeClear:guard(c=>{
      if(!c[c.edit].length) return
      c.undo.push({edit:c.edit,prev:c[c.edit],element:c.element,code:c.code,fragment:c.fragment})
      if(c.undo.length>64) c.undo.shift()
      c[c.edit]=[]
      controls(c,'#iso-element')
    }),
    isotopeUndo:guard(c=>{
      const last=c.undo.pop()
      if(!last) return
      Object.assign(c,{edit:last.edit,[last.edit]:last.prev,element:last.element,code:last.code,fragment:last.fragment})
      controls(c,c.undo.length?'[data-act=isotopeUndo]':'#iso-element')
    }),
    isotopeEdit:guard(c=>edit(c)),
    isotopePlay:guard(play),
    isotopeCenter:guard(c=>{stop(c);frame(c,10)}),
    isotopePrev:guard(c=>show(c,c.side,c.mode.index-1)),
    isotopeNext:guard(c=>show(c,c.side,c.mode.index+1)),
    isotopeRow:guard((c,b)=>{
      show(c,b.dataset.side,Number(b.dataset.index))
      focus($('#iso-mode'))
    }),
    isotopeMark:guard((c,b)=>{
      const i=Number(b.dataset.atom)-1
      if(!Number.isInteger(i)||!c.geometry.atoms[i]) return
      highlight(c,c.scene.marked.length===1&&c.scene.marked[0]===i?[]:[i])
    }),
    isotopeVerify:guard(c=>verify(c,false)),
    isotopeDownload:guard(c=>verify(c,true)),
  }
  return {actions,destroy,get trigger(){return active?.trigger}}
}
