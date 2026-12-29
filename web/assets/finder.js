// Read-only navigation. The matching module only supplies static destinations.
// A choice may reveal a page and focus one control. It never activates it.
import {$,$$,esc,icon} from './ui.js'

const label={ready:'可直达',prepare:'先准备',busy:'工作中'}
const idName=i=>'tf-item-'+i
const movingKeys=['ArrowDown','ArrowUp','PageDown','PageUp']
const invalid='工作台已变化，请重新查找。'
const present=el=>!el.matches(':disabled,[type=hidden]')&&!el.closest('[hidden],[inert],[aria-hidden=true],[aria-disabled=true]')
const editing='input,textarea,select,[contenteditable]:not([contenteditable=false]),[role=textbox],[role=searchbox],[role=combobox]'
export const finderKey=e=>!e.defaultPrevented&&!e.repeat&&!e.isComposing&&e.keyCode!==229&&
  !!e.ctrlKey!==!!e.metaKey&&!e.shiftKey&&!e.altKey&&e.key?.toLowerCase()==='k'&&
  !e.target?.isContentEditable&&!e.target?.closest?.(editing)

export const finderButton=()=>`<button type="button" class="tf-entry" id="find-tools" data-act="findTools"
  aria-haspopup="dialog" aria-keyshortcuts="Control+k Meta+k" title="找工具（Ctrl / ⌘ K）">${icon('search',17)}找工具</button>`

const same=(a,b)=>a&&b&&a.id===b.id&&a.status===b.status&&a.hint===b.hint&&
  a.target?.label===b.target?.label&&a.target?.step===b.target?.step&&a.target?.selector===b.target?.selector
const snapshot=state=>[state.boot,state.step,state.dirty,state.draft,state.active,state.focus,state.project,
  state.project?.id,state.project?.updated_at,state.project?.selected_plan_id,state.search?.view]
export const stepAvailable=(state,step)=>Number.isInteger(step)&&step>=0&&
  step<=(!state.project||state.dirty?0:state.project.selected_plan_id?4:1)

function markup() {
  return `<header class="row between">
      <h2 id="modal-title">找工具</h2>
      <small>${icon('lock',14)}仅在本页查找</small>
      <button type="button" class="text" data-act="studyGuide" aria-haspopup="dialog">${icon('book')}研究路线</button>
      <button type="button" id="finder-close" class="square" aria-label="关闭找工具">${icon('close')}</button>
    </header>
    <div class="modal-body">
      <div class="tf-search">
        ${icon('search',21)}
        <input type="text" id="finder-search" role="combobox" aria-autocomplete="list" aria-expanded="true"
          aria-controls="finder-results" aria-label="按目标、文件或方法找工具" aria-describedby="finder-keys"
          placeholder="输入想做的事，或文件类型、方法名" maxlength="120"
          autocomplete="off" translate="no" autocapitalize="off" autocorrect="off" spellcheck="false">
        <button type="button" class="text" id="finder-clear" hidden>清空</button>
      </div>
      <div id="finder-groups" role="group" aria-label="按用途浏览"></div>
      <div class="row between tf-count">
        <select id="finder-category" aria-label="按用途浏览" hidden></select>
        <small id="finder-count" role="status"></small>
        <small id="finder-keys"><kbd>↑</kbd><kbd>↓</kbd> 选择 <kbd>↵</kbd> 定位 <kbd>Esc</kbd> 返回</small>
      </div>
      <div id="finder-results" tabindex="0" role="listbox" aria-label="可定位的工具"></div>
      <div id="finder-empty" hidden>
        <strong>没有匹配的工具</strong><p>换个说法，试试文件后缀或下列关键词。</p>
        <div class="row wrap">${['红外','多帧 XYZ','中文期刊','Word'].map(term=>
          `<button type="button" class="outline" data-suggest="${term}">${term}</button>`).join('')}</div>
      </div>
      <div id="finder-error" role="alert"></div>
      <small class="tf-foot">${icon('info',15)}仅定位，运行、联网和下载需另行操作。</small>
    </div><div class="modal-notice" role="status"></div>`
}

export function finderItem(item,i,stepNames) {
  const {title,group,need,outcome,hint,status,target}=item
  const destination=target?`第 ${target.step+1} 步 · ${stepNames[target.step]}`:'请稍候'
  return `<div id="${idName(i)}" role="option" aria-selected="false" aria-disabled="${!target}"
    data-tool="${esc(item.id)}" data-status="${esc(status)}">
    <div class="tf-title"><strong>${esc(title)}</strong><span class="tf-state">${esc(label[status])}</span>
      <small>${esc(group)}</small></div>
    <div class="tf-description">
      <span><span>需要</span>${esc(need)}</span>
      <span><span>得到</span>${esc(outcome)}</span>
    </div>
    <p>${esc(hint)}</p>
    <div class="tf-destination"><small>${esc(destination)}</small>${target?`<b>${esc(target.label)} ${icon('right',15)}</b>`:''}</div>
  </div>`
}

// Query inert templates, never live elements inserted just for matching.
// Do not load another page's image sources or re-render the current editor.
function destinations(state,root,views) {
  const pages=new Map([[state.step,root]]),answers=new Map()
  function page(step) {
    if(!pages.has(step)) {
      const t=document.createElement('template')
      // Large input text cannot affect the set of controls on the first page.
      const model=step?state:{...state,draft:{...state.draft,systems:state.draft.systems.map(s=>({...s,text:''}))}}
      t.innerHTML=views[step](model)
      pages.set(step,t.content)
    }
    return pages.get(step)
  }
  return (step,selector)=>{
    if(!stepAvailable(state,step)||!selector) return false
    const key=step+' '+selector
    if(!answers.has(key)) {
      const host=page(step)
      answers.set(key,$$(selector,host).some(present))
    }
    return answers.get(key)
  }
}

// Main project drafts and literature selections already live in state. These
// import fields, by contrast, only exist in the rendered "计算与导入" page.
function pendingForm(root) {
  if($$('input[type=file]',root).some(i=>i.files?.length)) return true
  return $$('.imports input,.imports select,.imports textarea',root).some(el=>{
    if(el.tagName==='SELECT') {
      const initial=[...el.options].find(o=>o.defaultSelected)||el.options[0]
      return initial&&el.value!==initial.value
    }
    return el.value!==el.defaultValue
  })
}

function reveal(root,target) {
  // The structure viewer also has an import button in its hidden empty state.
  for(const node of $$(target.selector,root).filter(present)) {
    for(let parent=node.parentElement;parent&&parent!==root;parent=parent.parentElement)
      if(parent.tagName==='DETAILS'&&parent.querySelector('summary')!==node) parent.open=true
    if(node.getClientRects().length&&getComputedStyle(node).visibility!=='hidden') return node
  }
  return null
}

export function toolFinder({state,root,modal,steps,views,isBusy,go,toast}) {
  let active=null,tip=null
  function dismissHint(restore=false) {
    if(!tip) return
    const {target,node,initial,described}=tip
    tip=null
    node.remove()
    target.removeAttribute('data-tool-focus')
    if(described===null) target.removeAttribute('aria-describedby')
    else target.setAttribute('aria-describedby',described)
    if(restore&&target.isConnected) target.focus({preventScroll:true})
    if(initial) target.removeAttribute('tabindex')
  }
  function guide(target,route) {
    const node=document.createElement('div')
    node.id='finder-tip'
    const initial=!target.matches('input,select,textarea,button,a[href],summary,[tabindex]')
    const described=target.getAttribute('aria-describedby')
    if(initial) target.tabIndex=-1
    node.innerHTML=`<div id="finder-next"><strong>${esc(route.title)} · ${esc(route.target.label)}</strong>
      <span>${esc(route.hint)}</span></div>
      <button class="square" aria-label="关闭定位提示" type="button">${icon('close')}</button>`
    node.querySelector('button').onclick=()=>dismissHint(true)
    target.setAttribute('aria-describedby',[described,'finder-next'].filter(Boolean).join(' '))
    target.dataset.toolFocus=''
    tip={node,target,initial,described}
    document.body.append(node)
    target.focus({preventScroll:true})
    target.scrollIntoView({block:'center',inline:'nearest'})
    if(document.activeElement!==target) {
      dismissHint()
      toast(invalid,true)
      return
    }
    const box=target.getBoundingClientRect()
    node.classList.toggle('tf-top',box.bottom+node.offsetHeight+32>window.innerHeight&&box.top>node.offsetHeight+32)
  }
  function close(restore) {
    if(!active) return
    const {input,origin}=active
    active=null
    input.value=''
    modal.close()
    modal.replaceChildren()
    modal.className=''
    if(restore&&origin?.isConnected) origin.focus({preventScroll:true})
  }
  function reset() {
    dismissHint()
    close(false)
  }
  // The finder and the study guide share the same last-moment availability
  // check. Only the selected control receives focus. Never activate it.
  const context=()=>({stamp:snapshot(state),available:destinations(state,root,views),pending:pendingForm(root)})
  function resolve(module,item) {
    const available=destinations(state,root,views)
    const route=module.toolRoute(item.id,state,{busy:isBusy(),available})
    if(!same(route,item)||!route?.target||!available(route.target.step,route.target.selector))
      return {available,error:'当前可用入口已变化，请核对后重新选择。'}
    if(route.target.step!==state.step&&pendingForm(root))
      return {error:'当前页有尚未处理的文件或导入设置。请先返回处理，或恢复原值后再跨步骤定位。'}
    return {route}
  }
  function locate(route) {
    if(route.target.step!==state.step) go(route.target.step)
    const target=reveal(root,route.target)
    if(target) guide(target,route)
    else toast('此入口当前不可用，请重新查找。',true)
  }
  function choose(c,i) {
    if(c!==active||c.composing||!c.module) return
    const item=c.matches[i]
    if(!item?.target) return
    if(isBusy()||!unchanged(c)) {close(true);toast(invalid,true);return}
    let result
    try {result=resolve(c.module,item)}
    catch {return failed(c)}
    if(result.error) {
      if(result.available) {c.available=result.available;search(c)}
      c.error.textContent=result.error
      return
    }
    close(false)
    locate(result.route)
  }
  const unchanged=c=>snapshot(state).every((v,i)=>v===c.stamp[i])
  function highlight(c,i,scroll=true) {
    const prev=c.list.children[c.selected],row=c.list.children[i]
    prev?.setAttribute('aria-selected','false')
    c.selected=i
    row?.setAttribute('aria-selected','true')
    for(const el of [c.input,c.list]) {
      if(row) el.setAttribute('aria-activedescendant',row.id)
      else el.removeAttribute('aria-activedescendant')
    }
    if(row&&scroll) row.scrollIntoView({block:'nearest',inline:'nearest'})
  }
  function search(c) {
    if(c!==active||!c.module||c.composing) return
    const value=c.input.value
    c.clear.hidden=!value
    c.error.textContent=''
    try {
      const results=c.module.findTools(value,state,{busy:isBusy(),available:c.available})
      const query=!!value.trim()
      c.groups.hidden=c.category.hidden=query
      if(!query&&!c.groups.childElementCount) {
        c.categories=['全部',...new Set(results.map(t=>t.group))]
        c.groups.innerHTML=c.categories.map((name,i)=>`<button type="button" data-group="${i}">${esc(name)}</button>`).join('')
      }
      if(query) c.group=0
      if(!query) {
        if(!c.category.length) c.categories.forEach((name,i)=>c.category.add(new Option(i?name:'全部用途',String(i))))
        c.category.value=String(c.group)
      }
      for(const b of c.groups.children) b.setAttribute('aria-pressed',String(Number(b.dataset.group)===c.group))
      c.matches=c.group?results.filter(r=>r.group===c.categories[c.group]):results
      c.count.textContent=`${query?'匹配':c.group?'分组':'全部'} ${c.matches.length} 项`
      c.list.innerHTML=c.matches.map((item,i)=>finderItem(item,i,steps)).join('')
      c.list.scrollTop=0
      c.list.hidden=!c.matches.length
      c.input.setAttribute('aria-expanded',String(!!c.matches.length))
      c.empty.hidden=!!c.matches.length
      highlight(c,c.matches.length?0:-1,false)
    } catch {failed(c)}
  }
  function failed(c) {
    c.error.textContent='未能载入本机工具列表。请保留草稿，检查本机服务后重新打开工作台。也可从原五步入口继续。'
    c.list.replaceChildren()
    c.matches=[]
    c.count.textContent=''
    c.category.hidden=c.groups.hidden=c.empty.hidden=c.list.hidden=true
    c.input.setAttribute('aria-expanded','false')
    c.input.removeAttribute('aria-activedescendant')
  }
  function listen(c) {
    const body=$('.modal-body',modal)
    c.input.addEventListener('compositionstart',()=>{c.composing=true})
    c.input.addEventListener('compositionend',()=>{
      c.composing=false
      c.justComposed=c.input.value
      c.completed=performance.now()
      search(c)
    })
    c.input.oninput=e=>{e.stopPropagation();if(!e.isComposing) search(c)}
    c.input.onchange=e=>e.stopPropagation()
    c.category.oninput=e=>e.stopPropagation()
    c.category.onchange=e=>{
      e.stopPropagation()
      c.group=Number(c.category.value)
      search(c)
    }
    body.onkeydown=e=>{
      if(e.isComposing||c.composing||e.keyCode===229||e.ctrlKey||e.metaKey||e.altKey) return
      if(e.target!==c.input&&e.target!==c.list) return
      if(e.key==='Enter') {
        e.stopPropagation()
        e.preventDefault()
        // Some IMEs deliver the completing Enter immediately after compositionend.
        const completing=c.justComposed===c.input.value&&performance.now()-c.completed<70
        if(!e.repeat&&!completing) choose(c,c.selected)
      } else if(c.matches.length&&movingKeys.includes(e.key)) {
        e.preventDefault()
        const offset=(e.key.includes('Up')?-1:1)*(e.key.startsWith('Page')?4:1)
        highlight(c,Math.min(c.matches.length-1,Math.max(0,c.selected+offset)))
      }
    }
    body.onclick=e=>{
      const row=e.target.closest('[data-tool]')
      if(row) return choose(c,[...c.list.children].indexOf(row))
      const b=e.target.closest('button')
      if(!b) return
      if(b===c.clear||b.dataset.suggest||b.hasAttribute('data-group')) {
        c.group=Number(b.dataset.group||0)
        c.input.value=b.dataset.suggest||''
        search(c)
        c.input.focus({preventScroll:true})
      }
    }
    $('#finder-close',modal).onclick=()=>close(true)
  }
  async function open(trigger,origin=trigger) {
    if(!trigger||!state.boot||modal.open||active||isBusy()||root.inert||$('.scene.expanded',root)) return
    dismissHint()
    modal.className='tf-modal'
    modal.innerHTML=markup()
    const c=active={origin,...context(),selected:-1,
      composing:false,group:0,matches:[]}
    for(const id of ['search','results','count','clear','groups','category','empty','error'])
      c[id==='search'?'input':id==='results'?'list':id]=$('#finder-'+id,modal)
    listen(c)
    c.count.textContent='正在载入本机工具列表…'
    modal.showModal()
    c.input.focus({preventScroll:true})
    try {
      const mod=await import('/assets/task-finder.mjs')
      if(active!==c) return
      if(!unchanged(c)||isBusy()) {close(true);toast(invalid,true);return}
      c.module=mod
      search(c)
    } catch {if(active===c) failed(c)}
  }
  document.addEventListener('keydown',e=>{
    if(e.isComposing||e.keyCode===229||active?.composing) return
    if(tip&&e.repeat&&e.key==='Enter') {e.preventDefault();return}
    if(e.key==='Escape'&&tip) {e.preventDefault();dismissHint(true);return}
    if(tip&&e.key!=='Shift') dismissHint()
    const trigger=$('#find-tools',root)
    if(!active&&trigger&&!modal.open&&!isBusy()&&!$('.scene.expanded',root)&&finderKey(e)) {
      e.preventDefault()
      open(trigger,root.contains(e.target)?e.target:trigger)
    }
  })
  document.addEventListener('pointerdown',e=>{if(tip&&!tip.node.contains(e.target)) dismissHint()},true)
  document.addEventListener('focusin',e=>{if(tip&&tip.target!==e.target&&!tip.node.contains(e.target)) dismissHint()})
  modal.addEventListener('cancel',e=>{
    if(!active||e.target!==modal) return
    e.preventDefault()
    e.stopImmediatePropagation()
    if(!active.composing) close(true)
  },true)
  window.addEventListener('pagehide',reset)
  return {open,reset,context,resolve,locate,unchanged,isBusy}
}
