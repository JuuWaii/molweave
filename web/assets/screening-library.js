// A transient, read-only check of the saved keep decisions. All eligibility
// decisions come from the service. Never match a record by its display text.
import { $, $$, btn, esc, option } from './ui.js'
import { sourceName } from './discovery.js'
import { editable } from './curation.js'

const labels={available:'可新增',checked:'已勾选',removed:'已手动取消',incomplete:'需补题录',
  unmatched:'无法匹配',ambiguous:'对应不唯一',conflict:'有冲突',duplicate:'重复书目'}
const pageSize=8
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const ticket=s=>typeof s==='string'&&/^[\w-]{32}$/.test(s)
const fold=s=>s.normalize('NFKC').toLowerCase()
function check(ok) {if(!ok) throw Error('拟保留清单与本次核对不一致。')}
function binding(c,base,d) {
  check(d?.project_id===c.pid&&['plan_id','updated_at','summary_sha256','revision','preview_id'].every(k=>d[k]===base[k])&&
    same(d.return_ids,base.return_ids)&&same(d.draft_ids,base.draft_ids))
}
export function libraryRequest(c,draft) {
  const {plan_id,updated_at,return_ids,summary_sha256,preview_id,revision}=c.screen.view
  return {plan_id,updated_at,return_ids,summary_sha256,preview_id,revision,draft_ids:[...draft]}
}

export function verifiedLibraryPreview(c,base,d) {
  binding(c,base,d)
  const draft=new Set(base.draft_ids),saved=new Set(c.project.selected_bibliography_ids)
  const kept=c.screen.view.entries.filter(e=>e.status==='keep')
  check(ticket(d.library_preview_id)&&![base.preview_id,c.data.preview_id].includes(d.library_preview_id)&&
    Number.isSafeInteger(d.expires_in)&&d.expires_in>0&&d.expires_in<=600&&
    d.limit===5000&&draft.size===base.draft_ids.length&&d.remaining===d.limit-draft.size&&d.remaining>=0&&
    Array.isArray(d.rows)&&d.rows.length===kept.length&&kept.length<=4200)
  const counts=Object.fromEntries(Object.keys(labels).map(k=>[k,0]))
  const available=new Set(),previous=new Map()
  for(const [i,r] of d.rows.entries()) {
    const e=kept[i],original=c.rows[e.row_number-1]
    check(r?.row_number===e.row_number&&r.row_key===e.row_key&&
      r.reference_id===original.reference_id&&r.bibliography_id===original.bibliography_id&&r.curated===original.curated&&
      r.saved===saved.has(r.bibliography_id)&&typeof r.code==='string'&&Object.hasOwn(labels,r.code)&&
      typeof r.detail==='string'&&r.detail.length<=1024)
    if(r.duplicate_of!==null) {
      const earlier=previous.get(r.duplicate_of)
      check(r.code==='duplicate'&&earlier?.code==='available'&&earlier.bibliography_id===r.bibliography_id)
    }
    if(r.code==='available') {
      check(original.exportable&&original.book?.id===r.bibliography_id&&original.book?.bibliography_exportable===true&&
        !r.saved&&!draft.has(r.bibliography_id)&&!available.has(r.bibliography_id))
      available.add(r.bibliography_id)
    }
    if(r.code==='checked') check(draft.has(r.bibliography_id))
    if(r.code==='removed') check(r.saved&&!draft.has(r.bibliography_id))
    counts[r.code]++
    previous.set(r.row_number,r)
  }
  check(d.counts?.keep===kept.length&&Object.keys(counts).every(k=>counts[k]===d.counts[k]))
  return d
}
export function verifiedLibraryAddition(c,base,view,numbers,d) {
  binding(c,base,d)
  check(d.library_preview_id===view.library_preview_id&&same(d.row_numbers,numbers)&&
    numbers.length>0&&numbers.length<=view.remaining&&numbers.length<=4200&&
    numbers.every((n,i)=>Number.isSafeInteger(n)&&n>(numbers[i-1]||0)))
  const available=new Map(view.rows.filter(r=>r.code==='available').map(r=>[r.row_number,r.bibliography_id]))
  const expected=numbers.map(n=>available.get(n)),draft=new Set(base.draft_ids)
  check(expected.every(id=>id&&!draft.has(id))&&new Set(expected).size===numbers.length&&same(d.added_ids,expected))
  return expected
}

export function libraryMatches(c,rows,status,query,chosen) {
  const q=fold(query.trim())
  return rows.filter(r=>{
    if(status==='picked'?!chosen.has(r.row_number):status&&r.code!==status) return false
    if(!q) return true
    const {doi,occurrences,book}=c.rows[r.row_number-1]
    return [doi,book?.doi,book?.title].some(t=>t&&fold(t).includes(q))||
      occurrences.some(o=>fold(o.title).includes(q)||fold(sourceName(o.source)).includes(q))
  })
}
export function updateLibraryEntry(c) {
  const trigger=$('[data-act=slOpen]',c.root)
  if(!trigger||!c.screen?.view) return
  const keep=c.screen.view.counts.keep
  trigger.disabled=!keep||!!c.pending.size
  $('#sl-hint',c.root).textContent=!keep?'先在下方保存至少一条「拟保留」。':
    c.pending.size?'汇总中另有暂选。请先加入草稿或取消暂选，再核对拟保留。':'按本批全部拟保留项核对，不限下方筛选。'
}
export function libraryEntry(n) {
  return `<div class="row wrap sl-entry">
    ${btn('slOpen',`核对拟保留书目（${n}）`,'book','outline','aria-describedby="sl-hint" disabled')}
    <small id="sl-hint"></small></div>`
}

function panel(c,t) {
  const v=t.view,m=v.counts,issues=m.keep-m.available-m.checked-m.removed
  const statuses=Object.entries(labels).filter(([k])=>m[k]>0)
  const plan=c.project.plans.find(p=>p.id===c.plan)
  const checked=new Set(v.rows.filter(r=>r.code==='checked').map(r=>r.bibliography_id)).size
  return `<div id="sl-content">
    <div class="row between wrap">
      <strong id="sl-head" tabindex="-1">核对拟保留书目 · ${m.keep} 条</strong>
      ${btn('slBack','返回筛读','back','outline')}</div>
    <small>${esc([plan?.method,plan?.basis].filter(Boolean).join(' / '))}　${c.data.rounds.map(r=>'#'+r.history_number).join('、')} · 本批全部拟保留项，按汇总行统计，不限此前筛选。</small>
    <div class="ss-metrics">${[[m.available,'可新增'],[m.checked,'已勾选'],[m.removed,'已手动取消'],[issues,'需检查']].map(([n,label])=>`<span><b>${n}</b> ${label}</span>`).join('')}</div>
    ${checked<m.checked?`<small>已勾选的 ${m.checked} 行对应 ${checked} 篇普通书目，重复命中只计一篇。这里只按可核实的来源关联，不用题名推断。</small>`:''}
    <small>${m.removed?'已保存后手动取消的条目维持取消，可回一般文库调整。':''}这里只准备普通书目，不改变筛读、严格引用、方法证据、SCIE、JCR JIF 或中科院分区。</small>
    ${!m.available||!v.remaining?`<small class="sr-issue">${!v.remaining?'书目草稿已达 5,000 篇上限，请回一般文库调整。':'当前没有可新增的题录。可展开来源核对，按需校补或回一般文库查看已有勾选。'}</small>`:''}
    <div class="row wrap sl-filters">
      <input id="sl-find" aria-label="查题名、DOI 或入口" type="search" maxlength="300" autocomplete="off" placeholder="查题名、DOI 或入口">
      <select id="sl-filter" aria-label="按书目状态筛选">${option('','全部状态','')}${option('picked','只看本次勾取','')}
        ${statuses.map(([k,label])=>option(k,label+' '+m[k])).join('')}</select>
      ${btn('slReset','重置筛选','reset','text')}
    </div>
    <div class="row wrap sl-select">${btn('slAll','勾取','','outline')}${btn('slClear','取消勾取','','text')}</div>
    <small class="sr-issue" id="sl-limit" role="status"></small>
    <div class="row between wrap" id="sl-range"></div>
    <div id="sl-list"></div>
    <div class="row end" id="sl-pages"></div>
    <div class="ss-dock" id="sl-dock">
      <small id="sl-count" tabindex="-1" role="status"></small>
      <div class="row wrap">
        ${btn('slPicked','查看已勾取','','text')}
        ${btn('slReview','核对添加范围','next','primary','disabled')}
      </div>
    </div>
  </div><div id="sl-prompt" tabindex="-1" hidden></div>`
}
function rowMarkup(c,r,historyItem) {
  const n=r.row_number,origin=c.rows[n-1],{ref,book,occurrences,doi}=origin
  const title=occurrences[0].title||'题名待核',name=`sl-title-${n}`
  const source=occurrences[0],attrs=`data-sl-i="${n}" aria-describedby="${name}"`
  const correction=r.code==='incomplete'&&!r.curated&&!origin.exportable&&editable(ref)
  const badge=r.code==='checked'?(r.saved?'已勾选 · 已保存':'已勾选 · 草稿'):labels[r.code]
  const current=book||ref
  const detail=current&&[current.authors?.join('、'),current.journal,current.date||current.year,current.volume&&'卷 '+current.volume,
    current.issue&&'第 '+current.issue+' 期',current.pages||current.page,current.article_number&&'文章号 '+current.article_number].filter(Boolean).join(' · ')
  return `<article class="sr-item" data-sl-code="${r.code}" data-sl-row="${n}">
    <div class="sr-title">
      <small class="ss-rowno">汇总行 ${n}</small>
      <span class="badge ${['available','checked'].includes(r.code)?'neutral':'amber'}">${badge}</span>
      <strong id="${name}">${esc(title)}</strong>
    </div>
    <small>${doi?'DOI '+esc(doi):'无 DOI · 按原始位置核对'} · #${source.history_number} ${esc(sourceName(source.source))}${source.position===null?'':' 第 '+source.position+' 条'}${origin.title_conflict?' · 各次题名有别':''}</small>
    ${current?`<small class="sr-current"><b>${r.curated?'人工校补副本':'当前题录'}</b>　${current.title!==title?esc(current.title)+' · ':''}${esc(detail||'字段待核')}${current.doi&&current.doi!==doi?' · DOI '+esc(current.doi):''}</small>`:''}
    <small class="${['available','checked'].includes(r.code)?'':'sr-issue'}">${esc(r.detail)}${r.duplicate_of?' · 同汇总行 '+r.duplicate_of:''}</small>
    <div class="sr-line">
      <details><summary>原题名与位置（${occurrences.length} 次）</summary>${occurrences.map(historyItem).join('')}</details>
      <div class="row wrap">
        ${ref?btn('slLocate','查看题录','book','text',attrs):''}
        ${correction?btn('slCorrect','校补题录','edit','text',attrs):''}
        ${r.code==='available'?`<label class="check"><input type="checkbox" data-sl-number="${n}" aria-describedby="${name}">本次勾取</label>`:''}
      </div>
    </div></article>`
}

function focus(el,block='nearest') {
  el.focus({preventScroll:true})
  el.scrollIntoView({block})
}
function refreshSelection(t) {
  const n=t.chosen.size,old=t.base.draft_ids.length
  const visible=t.matching.filter(r=>t.chosen.has(r.row_number)).length
  const missing=t.matching.filter(r=>r.code==='available'&&!t.chosen.has(r.row_number)).length
  const exceeding=n+missing>t.view.remaining
  $('#sl-count').textContent=`原草稿 ${old} 篇 · 本次勾取 ${n} 篇（筛选外 ${n-visible} 篇）· 合计 ${old+n} 篇${old+n===t.view.limit?'，已达上限':''}`
  $('[data-act=slReview]').disabled=!n
  $('[data-act=slPicked]').disabled=!n
  const add=$('[data-act=slAll]'),clear=$('[data-act=slClear]')
  add.disabled=!missing||exceeding
  add.textContent=`跨页勾取筛选内可新增项（${missing}）`
  clear.textContent=`取消筛选内勾取（${visible}）`
  clear.disabled=!visible
  $('#sl-limit').textContent=exceeding?`还可加 ${t.view.remaining-n} 篇，无法整批勾取。请缩小筛选或逐条选择。`:''
  for(const box of $$('[data-sl-number]',t.root)) {
    box.checked=t.chosen.has(Number(box.dataset.slNumber))
    box.disabled=!box.checked&&n>=t.view.remaining
  }
}
function failure(e) {
  const why={
    409:'筛读、项目或可用题录已变化，或预览已过期。请重新打开筛读，必要时重开项目。',
    413:'核对范围过大。请核对原草稿和本批数量后再试。',
    422:'条目或勾选范围不符合要求。请重新汇总核对。',
    503:'本机筛读数据暂不可用。请保留原件，检查本机存储后再试。'
  }[e.httpStatus]||'无法确认这次书目核对结果。请重新打开筛读。'
  return '未添加题录，原书目草稿未变。'+why
}

export function screeningLibrary({current,valid,draft,api,review,locate,pager,historyItem,fail}) {
  function reset(c) {
    const t=c.transfer
    if(!t) return
    c.transfer=null
    t.op?.abort()
    if(t.view) api(t.path+'/revoke',{preview_id:t.view.library_preview_id}).catch(()=>{})
    t.root.remove()
    c.root.classList.remove('sl-active')
  }
  function leave(c,t) {
    reset(c)
    focus(t.trigger,'center')
  }
  function draw(c,t,fromTop=false) {
    t.matching=libraryMatches(c,t.view.rows,$('#sl-filter').value,$('#sl-find').value,t.chosen)
    const n=t.matching.length
    t.page=Math.max(0,Math.min(t.page,Math.ceil(n/pageSize)-1))
    const controls=pager(n,t.page,'slPage')
    $('#sl-range').innerHTML=`<small role="status">筛选内 ${n} / 拟保留 ${t.view.rows.length} 条</small>${controls}`
    $('#sl-pages').innerHTML=controls
    const start=t.page*pageSize
    $('#sl-list').innerHTML=t.matching.slice(start,start+pageSize).map(r=>rowMarkup(c,r,historyItem)).join('')||
      '<p>当前筛选没有匹配项。请重置筛选或换一个关键词。</p>'
    refreshSelection(t)
    if(fromTop) focus($('#sl-find'),'start')
  }
  function resetFilters(c,t,filter='') {
    $('#sl-find').value=''
    $('#sl-filter').value=filter
    t.page=0
    draw(c,t,true)
  }
  function prompt(c,t,b) {
    const n=t.chosen.size,add=b.dataset.act==='slReview'
    if(add&&(!n||n>t.view.remaining)) return
    t.prompt=b
    const old=t.base.draft_ids.length
    const away=n-t.matching.filter(r=>t.chosen.has(r.row_number)).length
    $('#sl-content').hidden=true
    const message=$('#sl-prompt')
    message.hidden=false
    message.innerHTML=add?`<strong>将勾取的 ${n} 篇加入普通书目草稿？</strong>
      <p>包含所有页，当前筛选内 ${n-away} 篇、筛选外 ${away} 篇。保留原草稿 ${old} 篇，加入后共 ${old+n} 篇。已手动取消的原书目不会重新勾选。</p>
      <p>仅更新本页勾选。下一步仍需在一般文库核对并点「保存书目选择」，再自行下载 EndNote 文件。筛读状态和理由不会随书目导出。</p>
      <div class="row wrap">${btn('slResume','继续核对','back','outline')}${btn('slAdd','确认加入普通书目草稿','plus','primary')}</div>`:
      `<strong>放弃本次勾取的 ${n} 篇？</strong>
       <p>离开只会取消这次核对中的勾取。已保存的筛读和原书目草稿保留。</p>
       <div class="row wrap">${btn('slResume','继续核对','back','outline')}${btn('slDiscard','放弃本次勾取并离开','','text')}</div>`
    focus($('[data-act=slResume]'))
  }
  function resume(t) {
    const b=t.prompt
    t.prompt=null
    $('#sl-prompt').hidden=true
    $('#sl-prompt').replaceChildren()
    $('#sl-content').hidden=false
    focus(b,'center')
  }
  function exit(c,t,b) {
    const act=b.dataset.act,number=Number(b.dataset.slI)
    if(act==='slBack') return leave(c,t)
    if(act==='slLocate'||act==='slCorrect') {
      if(!t.view.rows.some(r=>r.row_number===number)) return
      reset(c)
      locate(c,number-1,act==='slCorrect')
    }
  }
  function back(c) {
    const t=c.transfer
    if(!t) return false
    if(!valid(c)) return true
    if(t.prompt&&!t.op) resume(t)
    else if(t.chosen.size&&!t.op) prompt(c,t,$('[data-act=slBack]'))
    else leave(c,t)
    return true
  }
  function stillHere(c,t,op) {
    if(c.transfer!==t||t.op!==op||!valid(c)) return false
    if(c.screen?.view!==t.original||c.pending.size||!same(t.base.draft_ids,[...draft()])) {
      fail(c,'草稿或筛读已变化，未加入题录。请重新核对。',true)
      return false
    }
    return true
  }
  async function request(c,t,adding=false) {
    const op=t.op=new AbortController()
    const numbers=adding?[...t.chosen].sort((a,b)=>a-b):[]
    const body=adding?{...t.base,library_preview_id:t.view.library_preview_id,row_numbers:numbers,confirm_add:true}:t.base
    t.root.innerHTML=`<p role="status">正在本机核对${adding?'草稿与新增条目':'本批拟保留项'}…</p>
      <div>${btn('slStop','取消核对并返回','back','outline')}</div>`
    focus($('[data-act=slStop]'))
    try {
      const d=await api(t.path+'/library/'+(adding?'add':'preview'),body,false,op.signal)
      if(!stillHere(c,t,op)) return
      if(adding) {
        const ids=verifiedLibraryAddition(c,t.base,t.view,numbers,d)
        t.view=null
        t.op=null
        reset(c)
        return review(ids)
      }
      t.view=verifiedLibraryPreview(c,t.base,d)
      t.root.innerHTML=panel(c,t)
      draw(c,t)
      t.op=null
      focus($('#sl-head'),'start')
    } catch(e) {
      if(stillHere(c,t,op)) fail(c,failure(e),true)
    }
  }
  function open(c,b) {
    if(!c.screen?.view?.counts.keep||c.screen.op||c.screen.edit||c.pending.size) return
    const root=document.createElement('section')
    root.id='sl-root'
    root.setAttribute('aria-label','核对拟保留书目')
    const t=c.transfer={root,path:c.screen.path,trigger:b,base:libraryRequest(c,draft()),original:c.screen.view,
      page:0,chosen:new Set()}
    c.root.classList.add('sl-active')
    c.root.appendChild(root)
    return request(c,t)
  }
  function input(c,el) {
    const t=c.transfer
    if(!t) return false
    if(t.op||t.prompt||!t.root.contains(el)) return true
    if(el.id==='sl-filter'||el.id==='sl-find') {
      t.page=0
      draw(c,t)
    } else if(el.dataset.slNumber) {
      const n=Number(el.dataset.slNumber)
      if(!t.matching.some(r=>r.row_number===n&&r.code==='available')) return true
      if(el.checked&&t.chosen.size<t.view.remaining) t.chosen.add(n)
      if(!el.checked) t.chosen.delete(n)
      if($('#sl-filter').value==='picked') {
        const position=t.matching.findIndex(r=>r.row_number===n)
        draw(c,t)
        const boxes=$$('[data-sl-number]',t.root)
        focus(boxes[position-t.page*pageSize]||boxes.at(-1)||$('#sl-filter'))
      } else refreshSelection(t)
    }
    return true
  }
  const handle=(phase,fn)=>b=>{
    const c=current(),t=c?.transfer
    if(!c?.root.contains(b)||b.disabled||!valid(c)||c.op) return
    if(!t) {
      if(phase==='open') return open(c,b)
      return
    }
    if(!t.root.contains(b)||(t.op?'busy':t.prompt?'prompt':'list')!==phase) return
    return fn(c,t,b)
  }
  const jump=handle('list',(c,t,b)=>t.chosen.size?prompt(c,t,b):exit(c,t,b))
  const actions={
    slOpen:handle('open'),
    slStop:handle('busy',leave),
    slBack:jump,slCorrect:jump,slLocate:jump,
    slResume:handle('prompt',(c,t)=>resume(t)),
    slDiscard:handle('prompt',(c,t)=>exit(c,t,t.prompt)),
    slReview:handle('list',prompt),
    slAdd:handle('prompt',(c,t)=>{
      if(t.prompt.dataset.act==='slReview'&&stillHere(c,t,null)) return request(c,t,true)
    }),
    slPage:handle('list',(c,t,b)=>{t.page+=Number(b.dataset.step);draw(c,t,true)}),
    slReset:handle('list',(c,t)=>resetFilters(c,t)),
    slPicked:handle('list',(c,t)=>resetFilters(c,t,'picked')),
    slAll:handle('list',(c,t)=>{
      const can=t.matching.filter(r=>r.code==='available'&&!t.chosen.has(r.row_number))
      if(t.chosen.size+can.length>t.view.remaining) return
      for(const r of can) t.chosen.add(r.row_number)
      refreshSelection(t)
      focus($('#sl-count'))
    }),
    slClear:handle('list',(c,t)=>{
      for(const r of t.matching) t.chosen.delete(r.row_number)
      draw(c,t)
      focus($('#sl-count'))
    })
  }
  return {actions,reset,input,back}
}
