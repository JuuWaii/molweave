// Read-only. Never reuse local selections or project names as service input.
import { $, $$, esc, icon } from './ui.js'
import {
  pageSize, projectText, terms, picker, picks, options, emptyFilter, groupInfo,
  matchRows, overview, grid, paginate, details, confirmExport, command, back
} from './matrix-view.js'

const path='/references/compare',attachment='MolWeave-evidence-compare.zip'
const same=(x,y)=>x.id===y.id&&x.plan_id===y.plan_id&&x.updated_at===y.updated_at
const project=p=>({id:p.id,plan_id:p.selected_plan_id,updated_at:p.updated_at})
const invalid='无法核对本次项目、题录位置或统计。请刷新项目列表，重新预览。'
const expired='本次对照已过期。请刷新项目列表并重新核对，旧预览不再用于下载。'
const text=s=>typeof s==='string'&&!!s.trim()
const list=xs=>Array.isArray(xs)&&xs.every(x=>typeof x==='string')
const index=(i,max)=>Number.isSafeInteger(i)&&i>0&&i<=max
const count=(i,max=3000)=>i===0||index(i,max)
const check=ok=>{if(!ok) throw Error(invalid)}

export function compareRequest(items) {
  check(Array.isArray(items)&&items.length>=2&&items.length<=6&&new Set(items.map(p=>p.id)).size===items.length)
  check(items.every(p=>/^[a-f0-9]{32}$/.test(p.id)&&text(p.selected_plan_id)&&text(p.updated_at)))
  return {projects:items.map(project)}
}

// Confirm snapshot identity, per-project positions and totals. Never infer
// methods, merge rows, or transfer evidence between records in the browser.
export function indexPreview(q,v) {
  check(/^[A-Za-z0-9_-]{32}$/.test(v?.preview_id)&&index(v.expires_in,600)&&
    text(v.as_of)&&text(v.window_start)&&list(v.notes)&&Array.isArray(v.projects)&&
    v.projects.length===q.projects.length&&Array.isArray(v.groups)&&count(v.counts?.records)&&
    v.groups.length===v.counts.groups&&v.groups.length<=v.counts.records)
  const totals=v.projects.map((p,i)=>{
    check(p.index===i+1&&same(p,q.projects[i])&&p.plan?.id===p.plan_id&&
      count(p.summary?.total)&&['jcr','cas'].includes(p.saved_filter?.scheme)&&list(p.saved_filter.ranks))
    return {total:0,jcr:0,cas:0,saved:0,selected:0,selected_invalid:0,selected_valid:0}
  })
  const ids=new Set(),places=new Set()
  const groups=v.groups.map((g,i)=>{
    check(g.id===i+1&&typeof g.doi==='string'&&list(g.differences)&&Array.isArray(g.records)&&
      index(g.records.length,v.counts.records)&&!ids.has(g.doi))
    if(g.doi) ids.add(g.doi)
    else check(g.records.length===1)
    let prev=0
    for(const r of g.records) {
      check(index(r.project,v.projects.length)&&index(r.position,v.projects[r.project-1].summary.total)&&
        r.doi===g.doi&&[r.eligible?.jcr,r.eligible?.cas,r.eligible?.saved,r.selected,r.ordinary_only,r.method_verified,
          r.in_window,r.scie,r.metadata_verified].every(x=>typeof x==='boolean')&&
        !(r.ordinary_only&&(r.selected||r.eligible.saved||r.eligible.jcr||r.eligible.cas))&&
        Array.isArray(r.rankings?.jcr)&&Array.isArray(r.rankings?.cas)&&list(r.metadata_missing)&&list(r.sources)&&
        list(r.issns)&&Array.isArray(r.issues)&&r.issues.every(x=>text(x.code)&&text(x.label)))
      const key=r.project*3001+r.position
      check(key>prev&&!places.has(key))
      prev=key
      places.add(key)
      const n=totals[r.project-1]
      n.total++
      for(const k of ['jcr','cas','saved']) if(r.eligible[k]) n[k]++
      if(r.selected) {n.selected++;n[r.eligible.saved?'selected_valid':'selected_invalid']++}
    }
    return groupInfo(g,v.projects.length)
  })
  check(places.size===v.counts.records&&totals.every((n,i)=>Object.keys(n).every(k=>n[k]===v.projects[i].summary[k])))
  for(const k of ['shared','all','partial','conflicts','invalid','no_doi'])
    check(groups.filter(x=>x.matches[k]).length===v.counts[k])
  return groups
}

const refocus=node=>{
  node?.focus({preventScroll:true})
  node?.scrollIntoView({block:'nearest'})
}
const focusTop=(c,el)=>{
  c.main.scrollTop=0
  $(el,c.main)?.focus({preventScroll:true})
}
function status(c,s='',error=false) {
  c.status.classList.toggle('em-warn',error)
  c.status.textContent=s
}
function clearPreview(c) {
  clearTimeout(c.timer)
  c.q=c.v=c.groups=c.visible=null
}
const limitPage=(n,page)=>Math.max(0,Math.min(Math.ceil(n/pageSize)-1,page))

export function evidenceMatrix({state,api,endpoint,dialog,downloadPath,unsaved}) {
  let active
  const live=c=>active===c&&c.modal.isConnected&&c.modal.open&&state.project===c.p&&same(c.anchor,project(state.project))
  function destroy() {
    if(!active) return
    const c=active
    active=null
    clearPreview(c)
    c.op?.abort()
  }
  function release(c) {
    c.main.inert=c.foot.inert=false
    c.main.removeAttribute('aria-busy')
    c.op=null
  }
  function stale(c,msg=expired) {
    if(!live(c)) return
    c.op?.abort()
    release(c)
    clearPreview(c)
    c.stage='stale'
    c.main.innerHTML=`<div class="em-empty" role="alert"><strong>${esc(msg)}</strong>
      <p>若当前项目已在别处更新，请处理本页草稿后从历史项目重新打开。关闭对照不改变任何项目。</p></div>`
    c.foot.innerHTML=command('refresh','刷新项目列表','outline')
    status(c)
    refocus($('button',c.foot))
  }
  function current(c) {
    if(!live(c)) return false
    if(c.v&&(Date.now()>=c.expires||performance.now()>=c.deadline)) {stale(c);return false}
    return true
  }
  async function request(c,prompt,operation,done) {
    if(!current(c)||c.op) return
    const op=c.op=new AbortController()
    const focus=document.activeElement
    c.main.inert=c.foot.inert=true
    c.main.setAttribute('aria-busy','true')
    status(c,prompt)
    try {
      const data=await operation(op.signal)
      if(c.op!==op||!current(c)) return
      release(c)
      status(c)
      done(data)
    } catch(e) {
      if(!live(c)||(c.op&&c.op!==op)) return
      if(op.signal.aborted) return
      release(c)
      const restart=e.httpStatus===403
      if(c.stage==='loading'||c.stage==='export'||[403,404,409,410].includes(e.httpStatus)||!e.httpStatus)
        return stale(c,restart?'本机服务已重启，请保留草稿后重新打开工作台。':e.httpStatus?e.message:
          e.message===invalid?invalid:'未能核对本机响应。请检查服务并重新预览。')
      status(c,e.message||'请调整选择后重试。',true)
      if(focus?.isConnected) refocus(focus)
    }
  }
  function refresh(c) {
    clearPreview(c)
    c.stage='loading'
    c.main.replaceChildren()
    c.foot.replaceChildren()
    return request(c,'正在本机读取项目列表…',signal=>api('/api/bootstrap',null,false,signal),data=>{
      if(data.token!==state.boot.token) return stale(c,'本机服务已重启，请保留草稿后重新打开工作台。')
      const first=data.projects.find(p=>p.id===c.anchor.id)
      if(!first||!same(project(first),c.anchor)) return stale(c,'当前项目或所选方案已变化。')
      const ids=new Set(),shorts=new Set(),dups=new Set()
      for(const {id} of data.projects) {
        check(typeof id==='string'&&!ids.has(id))
        ids.add(id)
        const s=id.slice(0,8)
        if(shorts.has(s)) dups.add(s)
        shorts.add(s)
      }
      c.items=[first,...data.projects.filter(p=>p!==first)].map((p,idx)=>{
        const s=p.id.slice(0,8)
        return {...p,idx,short:dups.has(s)?p.id:s}
      })
      c.chosen=[c.items[0]]
      c.search=''
      c.pickerPage=0
      pick(c)
    })
  }
  function pick(c) {
    clearPreview(c)
    c.stage='pick'
    c.modal.classList.remove('em-wide')
    c.main.innerHTML=picker(c)
    c.foot.innerHTML=`<strong role="status" id="em-total"></strong>${command('preview','预览对照','primary')}`
    const field=$('#em-project-search',c.main)
    if(field) field.value=c.search
    drawProjects(c)
    focusTop(c,field?'#em-project-search':'summary')
  }
  function drawProjects(c) {
    $('#em-picked',c.main).innerHTML=picks(c)
    const n=c.chosen.length
    $('#em-total',c.foot).textContent=`已选 ${n} / 6${n===1?' · 至少再选 1 个':n===6?' · 已达上限':''}`
    $('button',c.foot).disabled=n<2
    const host=$('#em-options',c.main)
    if(!host) return
    const words=terms(c.search)
    const items=c.items.slice(1).filter(p=>words.every(t=>projectText(p).includes(t)))
    c.pickerPage=limitPage(items.length,c.pickerPage)
    host.innerHTML=options(c,items)
  }
  function preview(c) {
    if(c.chosen.length<2) return
    return request(c,'正在逐项目核对每条记录的原始依据…',signal=>{
      c.q=compareRequest(c.chosen)
      return api(endpoint(path),c.q,false,signal)
    },data=>{
      c.groups=indexPreview(c.q,data)
      c.v=data
      const ms=data.expires_in*1000
      c.expires=Date.now()+ms
      c.deadline=performance.now()+ms
      c.timer=setTimeout(()=>{if(live(c)&&c.v===data) stale(c)},ms)
      c.filter=emptyFilter()
      c.page=0
      show(c)
    })
  }
  function show(c,restore=false) {
    c.stage='grid'
    c.modal.classList.add('em-wide')
    c.main.innerHTML=overview(c)
    c.foot.innerHTML=back('edit','重选项目')+`<small>仅核对 · 不改勾选</small>`+
      (c.groups.length?command('review',icon('download',16)+'下载整份核查包','primary'):'')
    for(const k of ['query','project','kind','issue']) {
      const input=$('#em-'+k,c.main)
      if(input) input.value=c.filter[k]
    }
    if(c.groups.length) draw(c)
    if(restore) {
      c.main.scrollTop=c.scroll
      refocus($(restore,c.modal))
    } else focusTop(c,'#em-heading')
  }
  function draw(c) {
    c.visible=matchRows(c.groups,c.filter)
    c.page=limitPage(c.visible.length,c.page)
    for(const button of $$('[data-metric]',c.main))
      button.setAttribute('aria-pressed',String(button.dataset.metric===c.filter.metric))
    $('#em-count',c.main).textContent=`显示 ${c.visible.length} / ${c.groups.length} 组`
    $('#em-grid',c.main).innerHTML=grid(c)
    $('#em-pages',c.main).innerHTML=paginate(c.visible,c.page)
  }
  function detail(c) {
    const i=c.index
    if(!count(i,c.visible.length-1)) return
    c.stage='detail'
    c.page=Math.floor(i/pageSize)
    c.main.innerHTML=details(c)
    c.foot.innerHTML=back('return','返回对照表')+`<small>只核对本组 · 不合并依据</small>`
    focusTop(c,'#em-heading')
  }
  function review(c) {
    if(!c.groups.length) return
    c.stage='export'
    c.scroll=c.main.scrollTop
    c.main.innerHTML=confirmExport(c)
    c.foot.innerHTML=back('cancel','返回核对')+command('download','确认下载完整 ZIP','primary')
    focusTop(c,'#em-heading')
  }
  function download(c) {
    return request(c,'正在重新核对全部项目并生成 ZIP…',async signal=>{
      const blob=await api(endpoint(path+'/download'),{...c.q,preview_id:c.v.preview_id,confirmed:true},{attachment},signal)
      const header=new Uint8Array(await blob.slice(0,4).arrayBuffer())
      check(header.join(',')==='80,75,3,4')
      return blob
    },blob=>{
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,attachment)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      show(c,'[data-em=review]')
      status(c,'已请求下载全部记录。筛选条件仅影响本页。')
    })
  }

  function click(c,e) {
    const b=e.target.closest('button[data-em]')
    if(!b||b.disabled||!c.modal.contains(b)||c.op||!current(c)) return
    const {em:a,index:k,metric}=b.dataset,i=Number(k)
    status(c)
    if(c.stage==='stale'&&a==='refresh') return refresh(c)
    if(c.stage==='pick') {
      if(a==='preview') return preview(c)
      if(a==='remove'&&index(i,c.chosen.length-1)) {
        c.chosen.splice(i,1)
        drawProjects(c)
        refocus($('#em-project-search',c.main))
      }
      if(a==='pickPage'&&count(i,c.items.length)) {
        c.pickerPage=i
        drawProjects(c)
        refocus($('#em-options input:enabled',c.main)||$('#em-project-search',c.main))
      }
    } else if(c.stage==='grid') {
      if(a==='edit') return pick(c)
      if(a==='review') return review(c)
      if(a==='detail'&&count(i,c.visible.length-1)) {
        c.index=i
        c.detailPage=0
        c.scroll=c.main.scrollTop
        return detail(c)
      }
      if(a==='reset') {
        c.filter=emptyFilter()
        c.page=0
        show(c)
        refocus($('#em-query',c.main))
      }
      if(a==='metric') {
        c.filter.metric=metric
        c.page=0
        draw(c)
      }
      if(a==='page'&&count(i,c.visible.length)) {
        c.page=i
        draw(c)
        refocus($('#em-count',c.main))
      }
    } else if(c.stage==='detail') {
      if(a==='return') return show(c,`[data-em=detail][data-index="${c.index}"]`)
      if(a==='detailPage'&&count(i,3000)) {
        c.detailPage=i
        detail(c)
      }
      if((a==='prev'&&c.index>0)||(a==='next'&&c.index<c.visible.length-1)) {
        c.index+=a==='next'?1:-1
        c.detailPage=0
        detail(c)
      }
    } else if(c.stage==='export') {
      if(a==='cancel') show(c,'[data-em=review]')
      if(a==='download') download(c)
    }
  }
  function edit(c,e) {
    const node=e.target
    e.stopPropagation()
    if(e.isComposing||c.op||!current(c)) return
    const input=e.type==='input'
    status(c)
    if(c.stage==='pick') {
      if(node.id==='em-project-search'&&input) {
        c.search=node.value
        c.pickerPage=0
        drawProjects(c)
      }
      if(node.hasAttribute('data-em-project')&&!input) {
        const i=Number(node.dataset.emProject)
        if(!index(i,c.items.length-1)) return
        const item=c.items[i]
        if(node.checked&&item.selected_plan_id&&c.chosen.length<6&&!c.chosen.includes(item)) c.chosen.push(item)
        if(!node.checked) c.chosen=c.chosen.filter(p=>p!==item)
        drawProjects(c)
        refocus($(`[data-em-project="${i}"]`,c.main))
      }
    } else if(c.stage==='grid') {
      const key=node.id.slice(3)
      if(!(input?key==='query':['project','kind','issue'].includes(key))) return
      c.filter[key]=node.value
      c.page=0
      draw(c)
    }
  }
  function open(trigger) {
    const p=state.project
    if(!p?.selected_plan_id||active||$('dialog[open]')) return
    dialog('跨项目证据对照',`<div id="em-main" tabindex="-1"></div>
      <div id="em-status" role="status" aria-live="polite"></div>
      <div id="em-foot" class="em-line"></div>`,'em-modal')
    const c=active={p,anchor:project(p),trigger,modal:$('dialog.em-modal'),main:$('#em-main'),
      foot:$('#em-foot'),status:$('#em-status'),dirty:unsaved()}
    c.main.addEventListener('input',e=>edit(c,e))
    c.main.addEventListener('change',e=>edit(c,e))
    c.main.addEventListener('click',e=>click(c,e))
    c.foot.addEventListener('click',e=>click(c,e))
    return refresh(c)
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
