// Choices here are temporary and never become a project's saved selection.
import { $, $$, btn, esc } from './ui.js'
import { libraryChanged } from './library.js'
import { controls, fields, originTags, pageSize, picker, projectChoices, results, review, sourceList, tags } from './merged-view.js'

const filename='MolWeave-merged-library.zip',max=2000
const same=(a,b)=>a.id===b.id&&a.plan_id===b.plan_id&&a.updated_at===b.updated_at
const ref=p=>({id:p.id,plan_id:p.selected_plan_id,updated_at:p.updated_at})
const index=(n,limit)=>Number.isSafeInteger(n)&&n>=1&&n<=limit
const strings=list=>Array.isArray(list)&&list.every(x=>typeof x==='string')
const string=x=>typeof x==='string'&&x.trim()!==''
const unique=list=>Array.isArray(list)&&new Set(list).size===list.length
const mismatch='无法核对来源、分组或原位置。请刷新项目列表，再预览一次。'
function check(valid){if(!valid) throw Error(mismatch)}
export function mergeRequest(projects) {
  check(projects.length>=2&&projects.length<=8&&unique(projects.map(x=>x.id)))
  check(projects.every(p=>/^[a-f0-9]{32}$/.test(p.id)&&string(p.updated_at)&&(p.selected_plan_id===null||string(p.selected_plan_id))))
  check(projects[0].selected_plan_id)
  return {projects:projects.map(ref)}
}

// Validate the returned mapping against every selected project and original
// ordinal. The backend alone determines DOI identity, similarity and folding.
export function verifyMerge(q,v) {
  check(/^[A-Za-z0-9_-]{32}$/.test(v?.preview_id)&&index(v.expires_in,600))
  check(Array.isArray(v.projects)&&v.projects.length===q.projects.length&&
    Array.isArray(v.groups)&&v.groups.length<=max&&v.counts?.groups===v.groups.length)
  let total=0,similar=0,conflicts=0
  v.projects.forEach((p,i)=>{
    check(p.index===i+1&&string(p.name)&&same(p,q.projects[i])&&typeof p.reason==='string'&&
      Number.isSafeInteger(p.count)&&p.count>=0)
    total+=p.count
  })
  check(total===v.counts.input&&total<=max)
  const seen=new Set(),ids=new Set()
  v.groups.forEach((g,i)=>{
    check(g.id===i+1&&typeof g.doi==='string'&&unique(g.similar)&&Number.isSafeInteger(g.similar_count)&&
      g.similar_count<v.groups.length&&g.similar.length===Math.min(12,g.similar_count)&&g.similar.every(k=>index(k,v.groups.length)&&k!==g.id)&&
      unique(g.differences)&&g.differences.every(k=>Object.hasOwn(fields,k))&&Array.isArray(g.variants)&&g.variants.length)
    if(g.similar.length) similar++
    if(g.variants.length>1) { conflicts++;check(g.doi&&g.differences.length) }
    for(const r of g.variants) {
      check(index(r.id,total)&&!ids.has(r.id)&&r.record&&string(r.record.title)&&r.record.doi===g.doi&&
        Object.keys(fields).every(k=>k==='authors'?strings(r.record.authors):typeof r.record[k]==='string')&&
        Array.isArray(r.origins)&&r.origins.length)
      ids.add(r.id)
      for(const o of r.origins) {
        const key=o.project+':'+o.position
        check(index(o.project,v.projects.length)&&index(o.position,v.projects[o.project-1].count)&&
          !seen.has(key)&&typeof o.kind==='string'&&strings(o.sources))
        seen.add(key)
      }
    }
    const changed=Object.keys(fields).filter(k=>g.variants.some(r=>JSON.stringify(r.record[k])!==JSON.stringify(g.variants[0].record[k])))
    check(changed.length===g.differences.length&&changed.every(k=>g.differences.includes(k)))
  })
  check(seen.size===total&&v.counts.folded===total-ids.size&&v.counts.conflicts===conflicts&&v.counts.similar===similar)
  return v
}
export const initialChoices=groups=>new Map(groups.filter(g=>g.variants.length===1).map(g=>[g.id,g.variants[0].id]))
export function changeChoices(kept,list,action) {
  for(const g of list) if(g.variants.length===1) {
    if(action==='all'||action==='invert'&&!kept.get(g.id)) kept.set(g.id,g.variants[0].id)
    else if(action==='none'||action==='invert') kept.delete(g.id)
  }
}
export function exportChoices(q,v,kept) {
  const ids=[]
  for(const g of v.groups) if(kept.has(g.id)) {
    const id=kept.get(g.id)
    if(id===0&&g.variants.length>1) continue
    check(g.variants.some(r=>r.id===id))
    ids.push(id)
  }
  check(ids.length&&unique(ids)&&ids.length<=max&&[...kept.keys()].every(i=>index(i,v.groups.length)))
  return {projects:q.projects,preview_id:v.preview_id,variant_ids:ids}
}

const normalize=s=>s.normalize('NFKC').toLowerCase()
const words=q=>normalize(q.trim()).split(/\s+/).filter(Boolean)
const noFilter=()=>({q:'',project:'',source:'',status:'all'})
export function matchingGroups(groups,filter,kept) {
  const {q,project,source,status}=filter,terms=words(q)
  return groups.filter(g=>{
    const multi=g.variants.length>1
    if(status==='conflicts'&&!multi||status==='pending'&&(!multi||kept.has(g.id))||
      status==='similar'&&!g.similar.length||status==='missing'&&g.doi||
      status==='folded'&&!g.variants.some(x=>x.origins.length>1)||
      status==='kept'&&!kept.get(g.id)||status==='excluded'&&kept.get(g.id)) return false
    // All conditions must apply to the same version and the same origin.
    return g.variants.some(({record:r,origins})=>{
      if(!origins.some(o=>(!project||String(o.project)===project)&&(!source||originTags(o).includes(source)))) return false
      if(!terms.length) return true
      const text=normalize([r.title,...r.authors,r.author_details,r.journal,r.date,r.year,r.doi].join('\n'))
      return terms.every(term=>text.includes(term))
    })
  })
}
const label=p=>[p.name,'#'+p.id,p.selected_plan_id,p.method,p.basis].join(' ')
const picked=c=>[c.items[0],...[...c.picks].map(i=>c.items[i])]
const cut=(c,list)=>{c.page=Math.min(c.page,Math.max(0,Math.ceil(list.length/pageSize)-1))}
const visible=c=>c.related?[c.v.groups[c.related.target-1]]:matchingGroups(c.v.groups,c.filter,c.kept)
const selected=c=>c.v.groups.filter(g=>c.kept.get(g.id))
const find=(c,s)=>$(s,c.main)
const focus=(el,scroll=true)=>{
  el?.focus({preventScroll:true})
  if(scroll) el?.scrollIntoView({block:'nearest'})
}
const action=(c,key)=>$('[data-act=merge'+key+']',c.root)
const refreshButton=()=>btn('mergeRefresh','刷新项目列表','reset','outline')
const stale='预览已过期。请刷新项目列表，重新选择和核对，旧预览不会下载。'
export function mergedLibrary({state,api,endpoint,dialog,downloadPath}) {
  let active
  const live=c=>active===c&&c.root.isConnected&&state.project===c.p&&same(ref(state.project),c.anchor)
  function destroy() {
    if(!active) return
    clearTimeout(active.timer)
    active.op?.abort()
    active=null
  }
  function status(c,message,error=false) {
    c.status.classList.toggle('ml-error',error)
    c.status.textContent=message
  }
  function top(c,sel) {
    c.main.scrollTop=0
    focus(find(c,sel),false)
  }
  function expire(c,message=stale) {
    if(!live(c)) return
    c.op?.abort()
    clearTimeout(c.timer)
    c.op=null
    const list=c.stage==='loading'?'':sourceList(picked(c))
    c.stage='stale'
    c.v=c.q=c.kept=null
    c.main.inert=c.footer.inert=false
    c.main.removeAttribute('aria-busy')
    c.main.innerHTML=`<p role="alert" class="ml-note">${esc(message)}</p>
      ${list}
      <p>本次合并未改写项目或书目。若当前项目已在其他窗口保存，请先处理本页草稿，再从历史项目重新打开。</p>`
    c.footer.innerHTML=refreshButton()
    status(c,'')
    focus(action(c,'Refresh'))
  }
  function valid(c) {
    if(!live(c)||c.op||!c.v) return false
    if(Date.now()>=c.deadline) {expire(c);return false}
    return true
  }
  async function task(c,prompt,operation,onSuccess) {
    if(!live(c)||c.op) return
    const op=c.op=new AbortController()
    c.main.inert=c.footer.inert=true
    c.main.setAttribute('aria-busy','true')
    status(c,prompt)
    try {
      const data=await operation(op.signal)
      if(!live(c)||c.op!==op) return
      if(c.v&&Date.now()>=c.deadline) return expire(c)
      c.main.inert=c.footer.inert=false
      status(c,'')
      onSuccess(data)
    } catch(e) {
      if(!live(c)||c.op!==op) return
      c.main.inert=c.footer.inert=false
      if(c.stage==='loading'||e.httpStatus===409||e.httpStatus===403||e.message===mismatch)
        expire(c,(e.httpStatus===403?'本机服务已重启，请保留草稿后重新打开工作台。':e.message))
      else status(c,e.message||'未能完成操作，请核对后重试。',true)
    } finally {
      if(c.op===op) {
        c.op=null
        c.main.removeAttribute('aria-busy')
        c.main.inert=c.footer.inert=false
      }
    }
  }
  function open(trigger) {
    const p=state.project
    if(active||!p?.selected_plan_id) return
    dialog('跨项目合并书目',`<div id="ml-body" tabindex="-1"></div>
      <div id="ml-notice" role="status" aria-live="polite"></div>
      <div id="ml-footer" class="row wrap between"></div>`,'merge-modal')
    const c=active={p,anchor:ref(p),trigger,root:$('dialog.merge-modal'),main:$('#ml-body'),footer:$('#ml-footer'),status:$('#ml-notice'),
      dirty:libraryChanged(p,state.search.library)||Boolean(state.bookDrafts?.size)}
    c.main.addEventListener('input',e=>input(c,e.target))
    c.main.addEventListener('change',e=>change(c,e.target))
    return refresh(c)
  }
  function refresh(c) {
    c.stage='loading'
    c.main.replaceChildren()
    c.footer.replaceChildren()
    return task(c,'正在本机读取项目列表…',signal=>api('/api/bootstrap',null,false,signal),data=>{
      if(data.token!==state.boot.token) throw Error('本机服务已重启，请保留草稿后重新打开工作台。')
      const current=data.projects.find(x=>x.id===c.p.id)
      if(!current||!same(ref(current),c.anchor)) throw Error('当前项目已变化，无法沿用旧的方案或书目。')
      const list=[current,...data.projects.filter(x=>x.id!==c.p.id)]
      const common=new Set(),seen=new Set()
      for(const {id} of list) {
        const prefix=id.slice(0,8)
        if(seen.has(prefix)) common.add(prefix)
        seen.add(prefix)
      }
      c.items=list.map((p,idx)=>({...p,idx,short:common.has(p.id.slice(0,8))?p.id:p.id.slice(0,8)}))
      c.picks=new Set()
      c.projectQuery=''
      projects(c)
    })
  }
  function projects(c) {
    if(c.v) {
      remember(c)
      c.previous={picks:new Set(c.picks),page:c.page}
    }
    c.stage='pick'
    c.page=0
    c.main.innerHTML=picker(c)
    c.footer.innerHTML=`<span id="ml-project-count" role="status"></span>${c.v?btn('mergeResume','返回原预览','back','text'):''}${btn('mergePreview',c.v?'重新预览':'预览合并','eye','primary')}`
    const search=find(c,'#ml-project-search')
    if(search) search.value=c.projectQuery
    projectList(c)
    status(c,'')
    top(c,search?'#ml-project-search':'summary')
  }
  function projectList(c) {
    find(c,'#ml-tags').innerHTML=tags(c)
    const terms=words(c.projectQuery)
    const list=c.items.slice(1).filter(p=>terms.every(t=>normalize(label(p)).includes(t)))
    cut(c,list)
    c.pages=Math.ceil(list.length/pageSize)
    if(find(c,'#ml-options')) find(c,'#ml-options').innerHTML=projectChoices(c,list)
    $('#ml-project-count',c.footer).textContent=`已选 ${c.picks.size+1} / 8 个项目${c.picks.size?'':' · 再选至少 1 个'}`
    action(c,'Preview').disabled=!c.picks.size
  }
  function preview(c) {
    const q=mergeRequest(picked(c))
    if(c.v) {
      clearTimeout(c.timer)
      c.v=c.kept=c.q=null
      action(c,'Resume').remove()
    }
    return task(c,'正在本机核对已保存的普通书目…',
      signal=>api(endpoint('/merged-library/preview'),q,false,signal),reply=>{
        c.v=verifyMerge(q,reply)
        c.q=q
        c.deadline=Date.now()+c.v.expires_in*1000
        c.timer=setTimeout(()=>expire(c),c.v.expires_in*1000)
        c.kept=initialChoices(c.v.groups)
        c.filter=noFilter()
        c.open=new Set()
        c.related=null
        c.page=0
        edit(c)
      })
  }
  function edit(c) {
    c.stage='edit'
    c.main.innerHTML=controls(c)
    c.footer.innerHTML=`<span id="ml-count" role="status"></span>${btn('mergeReview','核对下载','next','primary')}`
    display(c)
    top(c,c.v.groups.length?'#ml-query':'[data-act=mergeProjects]')
  }
  function display(c) {
    const list=visible(c),n=selected(c).length
    cut(c,list)
    c.pages=Math.ceil(list.length/pageSize)
    c.outside=n-list.filter(g=>c.kept.get(g.id)).length
    const todo=c.v.groups.filter(g=>g.variants.length>1&&!c.kept.has(g.id)).length
    $('#ml-count',c.footer).textContent=`全局已选 ${n} 条 · 筛选外 ${c.outside} 条${todo?' · 待取舍 '+todo+' 组':''}`
    action(c,'Review').disabled=!n
    const block=find(c,'#ml-list')
    if(block) block.innerHTML=results(c,list)
  }
  function reviewList(c) {
    const list=selected(c)
    cut(c,list)
    c.pages=Math.ceil(list.length/pageSize)
    c.main.innerHTML=review(c,list)
    c.footer.innerHTML=btn('mergeEdit','返回取舍','back','text')+btn('mergeDownload',`下载 ZIP · ${list.length} 条`,'download','primary')
    c.main.scrollTop=0
    focus(find(c,'#ml-download-title'),false)
  }
  async function download(c) {
    const q=exportChoices(c.q,c.v,c.kept)
    await task(c,'正在重新核对所有来源并生成 ZIP…',async signal=>{
      const blob=await api(endpoint('/merged-library/download'),q,{attachment:filename},signal)
      const head=new Uint8Array(await blob.slice(0,4).arrayBuffer())
      check(head.join(',')==='80,75,3,4')
      return blob
    },blob=>{
      const url=URL.createObjectURL(blob)
      downloadPath(url,filename)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      status(c,'ZIP 已生成。解压后请只导入其中一种格式，避免重复。')
      focus(action(c,'Download'),false)
    })
  }

  function remember(c) {
    for(const el of $$('.ml-alternatives',c.main)) {
      const id=Number(el.closest('[data-ml-group]').dataset.mlGroup)
      if(el.open) c.open.add(id)
      else c.open.delete(id)
    }
  }
  function input(c,el) {
    if(!live(c)||c.op) return
    if(c.stage==='pick'&&el.id==='ml-project-search') {
      c.projectQuery=el.value
      c.page=0
      projectList(c)
    }
    if(el.id==='ml-query') filter(c)
  }
  function filter(c) {
    if(!valid(c)||c.stage!=='edit') return
    remember(c)
    c.related=null
    c.page=0
    c.filter={q:find(c,'#ml-query').value,project:find(c,'#ml-project').value,
      source:find(c,'#ml-source').value,status:find(c,'#ml-status').value}
    display(c)
  }
  function change(c,el) {
    if(!live(c)||c.op) return
    const data=el.dataset
    if(c.stage==='pick'&&data.mlProject) {
      const i=Number(data.mlProject)
      if(!index(i,c.items.length-1)) return
      if(!el.checked) c.picks.delete(i)
      else if(c.picks.size<7) c.picks.add(i)
      projectList(c)
      return focus(find(c,`[data-ml-project="${i}"]`))
    }
    if(c.stage!=='edit'||!valid(c)) return
    if(['ml-project','ml-source','ml-status'].includes(el.id)) return filter(c)
    const id=Number(data.mlKeep||data.mlChoose)
    const g=c.v.groups[id-1]
    if(!g) return
    remember(c)
    let target
    if(data.mlKeep&&g.variants.length===1) {
      if(el.checked) c.kept.set(id,g.variants[0].id)
      else c.kept.delete(id)
      target=`[data-ml-keep="${id}"]`
    } else if(data.mlChoose&&g.variants.length>1&&el.checked) {
      const num=Number(el.value)
      if(num!==0&&!g.variants.some(x=>x.id===num)) return
      c.kept.set(id,num)
      target=`[data-ml-choose="${id}"][value="${num}"]`
    } else return
    const prior=el.getBoundingClientRect().top
    display(c)
    const next=find(c,target)
    if(next) c.main.scrollTop+=next.getBoundingClientRect().top-prior
    focus(next||find(c,'#ml-status'))
  }
  const guard=(stage,fn)=>button=>{
    const c=active
    if(!c||!live(c)||c.op||!c.root.contains(button)||c.stage!==stage) return
    if((stage==='edit'||stage==='review')&&!valid(c)) return
    status(c,'')
    return fn(c,button)
  }
  function page(offset) {
    return button=>{
      const c=active
      if(!c) return
      return guard(c.stage,x=>{
        if(x.page+offset<0||x.page+offset>=x.pages) return
        x.page+=offset
        if(x.stage==='pick') projectList(x)
        if(x.stage==='edit') {remember(x);display(x)}
        if(x.stage==='review') reviewList(x)
        const next=action(x,offset>0?'Next':'Prev')
        const target=next?.disabled?action(x,offset>0?'Prev':'Next'):next
        focus(target)
        target?.scrollIntoView({block:'start'})
      })(button)
    }
  }
  function bulk(kind) {
    return guard('edit',(c,b)=>{
      remember(c)
      changeChoices(c.kept,visible(c),kind)
      display(c)
      const next=action(c,b.dataset.act.slice(5))
      focus(next&&!next.disabled?next:find(c,'#ml-status'))
    })
  }
  const actions={
    mergeOpen:open,mergeRefresh:guard('stale',refresh),mergePreview:guard('pick',preview),
    mergeRemove:guard('pick',(c,b)=>{
      c.picks.delete(Number(b.dataset.i))
      projectList(c)
      focus(find(c,'#ml-project-search'))
    }),
    mergeProjects:guard('edit',projects),
    mergeResume:guard('pick',c=>{
      if(!valid(c)||!c.previous) return
      c.picks=c.previous.picks
      c.page=c.previous.page
      edit(c)
    }),
    mergeConflicts:guard('edit',c=>{
      remember(c)
      c.related=null
      c.page=0
      c.filter={...noFilter(),status:'conflicts'}
      c.open.add(c.v.groups.find(g=>g.variants.length>1).id)
      edit(c)
      focus(find(c,'.ml-alternatives summary'))
    }),
    mergePrev:page(-1),mergeNext:page(1),
    mergeReset:guard('edit',c=>{
      c.filter=noFilter()
      c.related=null
      c.page=0
      edit(c)
    }),
    mergeAll:bulk('all'),mergeNone:bulk('none'),mergeInvert:bulk('invert'),
    mergeSimilar:guard('edit',(c,b)=>{
      const target=Number(b.dataset.group)
      if(!c.v.groups[target-1]) return
      remember(c)
      if(c.related) c.related.target=target
      else c.related={target,page:c.page,filter:c.filter,from:Number(b.closest('[data-ml-group]').dataset.mlGroup)}
      c.filter=noFilter()
      c.page=0
      edit(c)
      focus(find(c,`[data-ml-group="${target}"]`))
    }),
    mergeBack:guard('edit',c=>{
      if(!c.related) return
      const {page,filter,from}=c.related
      c.page=page
      c.filter=filter
      c.related=null
      edit(c)
      focus(find(c,`[data-ml-group="${from}"]`)||find(c,'#ml-query'))
    }),
    mergeReview:guard('edit',c=>{
      if(!selected(c).length) return
      remember(c)
      c.stage='review'
      c.editPage=c.page
      c.page=0
      reviewList(c)
    }),
    mergeEdit:guard('review',c=>{c.page=c.editPage;edit(c)}),
    mergeDownload:guard('review',download)
  }
  return {actions,destroy,get trigger(){return active?.trigger}}
}
