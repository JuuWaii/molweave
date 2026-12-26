// Single-hop Crossref lookup. All list controls, selection and export are local.
import { $, $$, btn, esc, option, warnings } from './ui.js'
import { matchesDoiQuery } from './discovery.js'
import { localRetry } from './openalex.js'

const path='/literature/trace'
const statuses={unique:'可补录',missing:'无 DOI',invalid:'条目或 DOI 异常',duplicate:'重复 DOI',self:'指回本篇'}
const noList={unavailable:'Crossref 未提供参考文献列表',empty:'Crossref 返回了空的参考文献列表',invalid:'Crossref 返回的列表格式异常'}
const max=8,pageSize=10
const natural=n=>Number.isSafeInteger(n)&&n>=0
const bounded=(s,n)=>typeof s==='string'&&s.length<=n*2&&[...s].length<=n&&!/[\u0000-\u001f\u007f]/.test(s)
const safeHint=(s,n)=>bounded(s,n)&&!/[<>@\\]|\/\/|(?:https?|mailto|javascript)\s*:/i.test(s.normalize('NFKC'))
const safeNotes=notes=>Array.isArray(notes)&&notes.length<=16&&notes.every(s=>safeHint(s,500))
const keys=(o,list)=>o&&typeof o==='object'&&!Array.isArray(o)&&
  Object.keys(o).length===list.length&&list.every(k=>Object.hasOwn(o,k))

// Verify that the displayed, canonical DOI is the one the reader entered.
// The local service also rejects private paths, embedded URLs and credentials.
export function traceDoi(value) {
  if(typeof value!=='string') return ''
  value=value.trim()
  if(!bounded(value,320)||!/^[\x20-\x7e]+$/.test(value)) return ''
  let s=value.toLowerCase()
  const resolver=/^https?:\/\/(?:dx\.)?doi\.org\//
  if(resolver.test(s)) {
    if(/%(?!2[89bf]|3[ab])/.test(s)) return ''
    s=decodeURIComponent(s.replace(resolver,''))
  } else s=s.replace(/^doi: */,'')
  if(!/^10\.\d{4,9}\/[-._;()/:a-z0-9+]{1,230}$/.test(s)||s.includes('..')||
    s.split('/').some(x=>!x||x==='.')) return ''
  const suffix=s.slice(s.indexOf('/')+1)
  return /[a-z0-9]/.test(suffix)&&!/10\.\d{4,9}\//.test(suffix)?s:''
}
export function validTracePreview(v,doi) {
  const q=v?.query
  return Boolean(doi&&keys(v,['kind','source','doi','query','warnings','preview_id'])&&
    v.kind==='trace'&&v.source==='crossref'&&v.doi===doi&&traceDoi(doi)===doi&&
    typeof v.preview_id==='string'&&/^[A-Za-z0-9_-]{32}$/.test(v.preview_id)&&safeNotes(v.warnings)&&
    keys(q,['source','upstream','endpoint','query','doi','url','params'])&&
    q.upstream==='crossref'&&q.url===q.endpoint&&keys(q.params,[])&&matchesDoiQuery(q,'crossref',doi))
}
function validSoftware(s,version) {
  return keys(s,['name','authors','version','url','license'])&&s.version===version&&
    s.name==='MolWeave 机理谱'&&s.authors==='MolWeave contributors'&&s.url==='https://github.com/JuuWaii/molweave'&&
    s.license==='LicenseRef-MolWeave-NC-Attribution-1.0'
}
const fields=['kind','schema_version','source','queried_at','software','doi','declared','provided',
  'list_status','limit','truncated','counts','references','warnings']
export function validTrace(v,doi,version) {
  if(!keys(v,fields)||v.kind!=='reference-trace'||v.schema_version!==1||v.source!=='crossref'||
     !doi||v.doi!==doi||traceDoi(doi)!==doi||!validSoftware(v.software,version)||
     !bounded(v.queried_at,36)||!localRetry(v.queried_at)||
     v.declared!==null&&!natural(v.declared)||!natural(v.provided)||v.limit!==1000||
     v.truncated!==Math.max(0,v.provided-v.limit)||!Array.isArray(v.references)||
     v.references.length!==v.provided-v.truncated||!keys(v.counts,Object.keys(statuses))||
     !safeNotes(v.warnings)) return false
  if(typeof v.list_status!=='string'||(v.provided?v.list_status!=='provided':!Object.hasOwn(noList,v.list_status))) return false
  const seen=new Map(),counts={...v.counts}
  if(!Object.values(counts).every(natural)) return false
  for(const [i,r] of v.references.entries()) {
    if(!keys(r,['index','status','doi','year','title','journal','duplicate_of'])||r.index!==i+1||
       typeof r.status!=='string'||!Object.hasOwn(statuses,r.status)||!safeHint(r.title,180)||!safeHint(r.journal,120)||
       typeof r.year!=='string'||r.year&&!/^\d{4}$/.test(r.year)) return false
    counts[r.status]--
    if(r.status!=='duplicate'&&r.duplicate_of!==null) return false
    if(['invalid','missing'].includes(r.status)) {
      if(r.doi!=='') return false
      continue
    }
    if(!r.doi||traceDoi(r.doi)!==r.doi) return false
    if(r.doi===doi) {
      if(r.status!=='self') return false
    } else if(seen.has(r.doi)) {
      if(r.status!=='duplicate'||r.duplicate_of!==seen.get(r.doi)) return false
    } else {
      if(r.status!=='unique') return false
      seen.set(r.doi,r.index)
    }
  }
  return Object.values(counts).every(n=>n===0)
}
export function selectedTrace(v,ids) {
  const selected=v.references.filter(r=>r.status==='unique'&&ids.has(r.index)).map(({index,doi})=>({index,doi}))
  if(selected.length!==ids.size||selected.length>max) throw Error('请重新核对所选条目。')
  return selected
}
export function traceRows(v,{chosen,ids,scope,keyword}) {
  const needle=keyword.trim().toLowerCase()
  return v.references.filter(r=>chosen?ids.has(r.index):(!scope||r.status===scope)&&
    (!needle||[r.title,r.year,r.journal,r.doi].some(s=>s.toLowerCase().includes(needle))))
}

function editor(value) {
  return `<div class="stack">
    <div><h3>这篇论文引用了谁？</h3>
      <p>输入一篇论文的公开 DOI，查看 Crossref 收到的参考文献列表。仅追溯这一层，不查哪些论文引用了它。</p></div>
    <label>论文 DOI 或 doi.org 链接
      <textarea id="trace-doi" rows="2" maxlength="320" autocomplete="off" spellcheck="false" placeholder="例如 10.1063/5.0007045">${esc(value)}</textarea></label>
    <div class="row between wrap">
      ${btn('traceExample','使用 CP2K 论文示例','book','text',value?'disabled':'')}
      ${btn('tracePreview','本机预览','eye','primary',value?'':'disabled')}
    </div>
    <div id="trace-preview"><small>先核对请求，再决定是否联网。查看列表不会添加题录或改动当前项目。</small></div>
  </div>`
}
function previewHTML(v) {
  return `<div class="stack">
    <div class="demo request-preview" tabindex="-1">
      <div class="row between wrap"><strong>Crossref · 仅 1 个 DOI</strong><span class="badge">本机预览 · 未联网</span></div>
      <b>${esc(v.doi)}</b><code>${esc(v.query.query)}</code>
      <small>题名、检索词、结构和项目资料均留在本机。</small>
    </div>
    ${warnings(v.warnings)}
    <label class="check"><input id="trace-consent" type="checkbox" autocomplete="off">我同意本次向 api.crossref.org 发送上列 DOI，查询参考文献。</label>
    <div class="row end wrap">${btn('close','取消','','outline')}${btn('traceFetch','联网查询一次','globe','primary','disabled')}</div>
  </div>`
}

export function traceSummary(v) {
  const has=v.references.length>0,c=v.counts,notes=[...v.warnings]
  if(has&&!c.unique) notes.push('已处理条目中没有可补录的 DOI。可根据题名或刊名另行检索。')
  if(!has&&!notes.some(w=>w.includes('不能据此')))
    notes.push(notes.length?'不能据此判断论文没有引用文献。':noList[v.list_status]+'，不能据此判断论文没有引用文献。')
  return `<section class="trace-summary" tabindex="-1">
    <div class="row between wrap"><strong>${esc(v.doi)}</strong>
      ${btn('traceEdit','换一篇','edit','text')}</div>
    <small>Crossref · ${esc(new Date(v.queried_at).toLocaleString('zh-CN',{hour12:false}))}（本机时间）</small>
    <dl><div><dt>上游声明</dt><dd>${v.declared??'未知'}</dd></div>
      <div><dt>实际列出</dt><dd>${has?v.provided:v.list_status==='empty'?'空列表':v.list_status==='invalid'?'异常':'未提供'}</dd></div>
      <div><dt>去重可查 DOI</dt><dd>${has?c.unique:'—'}</dd></div></dl>
    ${has?`<div class="trace-counts"><span>无 DOI ${c.missing}</span><span>异常 ${c.invalid}</span>
      <span>重复 ${c.duplicate}</span><span>指回本篇 ${c.self}</span></div>`:''}
    ${warnings(notes)}
    <small>${has?'保留 Crossref 原编号，只可选首次出现的其他 DOI。':''}引用关系无法证明方法适用、基组选择或期刊分区。</small>
  </section>`
}
function resultsHTML(c) {
  const v=c.data,has=v.references.length>0
  return `${traceSummary(v)}
    ${has?`<div class="trace-search">
      <label>本机查找<input id="trace-filter" type="search" value="${esc(c.keyword)}" maxlength="240" placeholder="题名、刊名、年份或 DOI" autocomplete="off" spellcheck="false"></label>
      <label>条目状态<select id="trace-scope">${option('','全部',c.scope)}
        ${Object.entries(statuses).map(([id,title])=>option(id,`${title}（${v.counts[id]}）`,c.scope)).join('')}</select></label>
    </div>
    <div id="trace-pages" class="row between wrap"></div>
    <ol id="trace-list" aria-label="参考文献，按原列表顺序"></ol>`:''}
    <div class="trace-actions">
      ${v.counts.unique?`<div class="row wrap">
        <b id="trace-count" role="status"></b>
        ${btn('traceChosen','只看已选','','text','aria-pressed="false"')}
        ${btn('traceClear','清空','','text')}
      </div>`:''}
      <div class="row wrap">
        ${btn('traceDownload','下载清单 JSON','download','outline')}
        ${v.counts.unique?btn('traceTransfer','带入 DOI 补录','plus','primary','disabled'):''}
      </div>
      <small>清单含全部已处理条目与选择。${v.counts.unique?'补录需另行预览确认。':''}关闭或换篇后清单不保留。</small>
    </div>`
}
function rowHTML(r,c) {
  const selectable=r.status==='unique',checked=c.ids.has(r.index)
  const meta=[r.year,r.journal].filter(Boolean).map(esc).join(' · ')
  const tag=selectable?'label':'div'
  const badge=r.status==='duplicate'?'与第 '+r.duplicate_of+' 条重复':statuses[r.status]
  return `<li value="${r.index}"><${tag} class="trace-row">
    ${selectable?`<input type="checkbox" data-trace-index="${r.index}" autocomplete="off" ${checked?'checked':''}>`:''}
    <span class="trace-index">#${r.index}</span>
    <span class="trace-item">
      ${r.title?`<strong>${esc(r.title)}</strong>`:''}
      ${meta?`<small>${meta}</small>`:''}
      ${r.doi?`<span class="trace-code">${esc(r.doi)}</span>`:''}
      ${selectable?'':`<span class="trace-tag">${badge}</span>`}
    </span>
  </${tag}></li>`
}
function list(c,move=false) {
  const results=traceRows(c.data,c),n=results.length,pages=Math.ceil(n/pageSize)
  c.page=Math.max(1,Math.min(c.page,pages))
  const panel=$('#trace-pages',c.root)
  $('.trace-search',c.root).hidden=c.chosen
  panel.innerHTML=`<small tabindex="-1" role="status">${c.chosen?'已选':'匹配'} ${n} 条</small>
    ${pages>1?`<div class="row">
      ${btn('tracePrev','上一页','','text',c.page===1?'disabled':'')}
      <select id="trace-page" aria-label="结果页">${Array.from({length:pages},(_,i)=>option(i+1,`${i+1} / ${pages}`,c.page)).join('')}</select>
      ${btn('traceNext','下一页','','text',c.page===pages?'disabled':'')}
    </div>`:''}`
  $('#trace-list',c.root).innerHTML=n?
    results.slice((c.page-1)*pageSize,c.page*pageSize).map(row=>rowHTML(row,c)).join(''):
    '<li class="dim">当前条件没有匹配条目。请调整查找词或条目状态。</li>'
  syncSelection(c)
  if(move) focus($('small',panel))
}
function syncSelection(c) {
  if(!c.data.counts.unique) return
  const n=c.ids.size,chosen=$('[data-act=traceChosen]',c.root)
  $('#trace-count',c.root).textContent=`已选 ${n} / ${max}${n===max?'（已满）':''}`
  chosen.textContent=c.chosen?'返回列表':'只看已选'
  chosen.setAttribute('aria-pressed',String(c.chosen))
  for(const el of $$('[data-act=traceChosen],[data-act=traceClear],[data-act=traceTransfer]',c.root)) el.disabled=!n
  for(const box of $$('[data-trace-index]',c.root)) box.disabled=!box.checked&&n>=max
}
function focus(el) {
  el?.focus({preventScroll:true})
  el?.scrollIntoView({block:'nearest'})
}

export function referenceTrace({state,api,endpoint,busy,dialog,downloadPath,openDoi}) {
  let active
  const live=c=>c&&c===active&&state.step===4&&state.project===c.p&&c.plan===c.p.selected_plan_id&&c.root.isConnected
  function destroy() {
    clearTimeout(active?.timer)
    active=null
  }
  function modal(context) {
    dialog('追溯参考文献','<div id="trace-root"></div>','discovery trace-modal')
    const c=active={...context,root:$('#trace-root')}
    c.root.oninput=e=>changed(c,e.target)
    return c
  }
  function edit(c,value) {
    clearTimeout(c.timer)
    Object.assign(c,{serial:0,data:null,ticket:null,ids:new Set(),page:1,scope:'',keyword:'',chosen:false})
    $('#modal-title').textContent='追溯参考文献'
    c.root.innerHTML=editor(value)
    c.field=$('#trace-doi',c.root)
    focus(c.field)
  }
  function open(button) {
    const p=state.project,plan=p?.selected_plan_id
    if(!plan||state.step!==4||!button.isConnected) return
    const doi=button.dataset.doi||''
    if(button.dataset.act==='tracePaper'&&(!doi||![...(p.literature||[]),...(p.curated||[])]
      .some(r=>r.doi===doi&&(!r.plan_id||r.plan_id===plan)))) return
    edit(modal({p,plan,trigger:button}),doi)
  }
  function reset(c,error='') {
    clearTimeout(c.timer)
    c.serial++
    c.ticket=null
    $('[data-act=traceExample]',c.root).disabled=Boolean(c.field.value)
    $('[data-act=tracePreview]',c.root).disabled=!c.field.value.trim()
    $('#trace-preview',c.root).innerHTML=error?`<div role="alert" tabindex="-1">${warnings([error])}</div>`:
      '<small>修改后须重新预览。此时未联网。</small>'
  }
  function changed(c,el) {
    if(!live(c)) return
    if(el===c.field) return reset(c)
    if(el.id==='trace-consent') {
      $('[data-act=traceFetch]',c.root).disabled=!el.checked||!c.ticket
      return
    }
    if(!c.data) return
    if(el.dataset.traceIndex) {
      const i=Number(el.dataset.traceIndex)
      if(c.data.references[i-1]?.status!=='unique') return
      if(el.checked&&c.ids.size<max) c.ids.add(i)
      else {el.checked=false;c.ids.delete(i)}
      if(!c.chosen) return syncSelection(c)
      c.chosen=Boolean(c.ids.size)
      list(c)
      focus($('[data-trace-index]:checked',c.root)||$('#trace-filter',c.root))
      return
    }
    if(el.id==='trace-page') {c.page=Number(el.value);return list(c,true)}
    if(el.id==='trace-filter'||el.id==='trace-scope') {
      c.keyword=$('#trace-filter',c.root).value
      c.scope=$('#trace-scope',c.root).value
      c.page=1
      list(c)
    }
  }
  function showList(c) {
    c.field=null
    $('#modal-title').textContent='这篇论文引用了谁？'
    c.root.innerHTML=resultsHTML(c)
    if(c.data.references.length) list(c)
    focus($('.trace-summary',c.root))
  }
  function request(c,send) {
    const value=c.field.value,doi=traceDoi(value),ticket=c.ticket
    if(send&&(!ticket||!$('#trace-consent',c.root)?.checked)) return
    if(!doi||send&&(value!==ticket.value||doi!==ticket.doi)) {
      reset(c,'请填写单个公开 DOI 或规范 doi.org 链接，然后重新预览。')
      return focus(c.field)
    }
    const body={plan_id:c.plan,doi:send?doi:value.trim(),...(send?{preview_id:ticket.id,consent:true}:{})}
    reset(c)
    const serial=c.serial,current=()=>live(c)&&serial===c.serial
    return busy(send?'正在向 Crossref 查询这篇论文的参考文献…':'正在本机核对 DOI…',async()=>{
      try {
        const data=await api(endpoint(path+(send?'':'/preview')),body)
        if(!current()) return
        if(c.field.value!==value) return reset(c,'DOI 已修改，请重新预览。')
        if(send) {
          if(!validTrace(data,doi,state.boot.version)) throw Error('无法核对返回的论文、原编号或条数。已丢弃这份列表。')
          c.data=data
          return
        }
        if(!validTracePreview(data,doi)) throw Error('未能核对本次 DOI 与 Crossref 请求目标。')
        c.ticket={id:data.preview_id,doi,value}
        $('#trace-preview',c.root).innerHTML=previewHTML(data)
        c.timer=setTimeout(()=>{if(current()) reset(c,'本次预览已过期，请重新预览。')},600000)
      } catch(error) {
        if(!current()) return
        const issue=error.message.replace(/最早于 (\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) UTC/,(all,date,time)=>{
          const local=localRetry(date+'T'+time+'Z')
          return local?'最早于 '+local:all
        })
        reset(c,issue)
      }
    }).finally(()=>{
      if(!live(c)) return
      if(c.data) showList(c)
      else focus($('#trace-preview [tabindex]',c.root)||c.field)
    })
  }
  function transfer(c) {
    const selected=selectedTrace(c.data,c.ids)
    if(!selected.length) return
    // openDoi creates a separate editor. Preserve only this in-memory list until
    // the reader explicitly returns, closes the editor or loads another project.
    openDoi(selected.map(r=>r.doi).join('\n'))
    active={...c,root:$('#doi-from-trace'),returning:true}
    focus($('#doi-input'))
  }
  function download(c) {
    if(!validTrace(c.data,c.data.doi,state.boot.version)) throw Error('清单已失效，请重新核验。')
    const record={...c.data,selected:selectedTrace(c.data,c.ids)}
    const url=URL.createObjectURL(new Blob([JSON.stringify(record,null,2)+'\n'],{type:'application/json'}))
    downloadPath(url,'MolWeave-reference-trace.json')
    setTimeout(()=>URL.revokeObjectURL(url),30000)
  }
  const editAction=fn=>()=>{const c=active;if(live(c)&&c.field) return fn(c)}
  const resultAction=fn=>()=>{const c=active;if(live(c)&&c.data&&!c.returning) return fn(c)}
  return {destroy,get trigger(){return active?.trigger},actions:{
    traceOpen:open,tracePaper:open,
    traceExample:editAction(c=>{if(!c.field.value) edit(c,'10.1063/5.0007045')}),
    tracePreview:editAction(c=>request(c,false)),traceFetch:editAction(c=>request(c,true)),
    traceEdit:resultAction(c=>edit(c,'')),
    tracePrev:resultAction(c=>{c.page--;list(c,true)}),
    traceNext:resultAction(c=>{c.page++;list(c,true)}),
    traceChosen:resultAction(c=>{c.page=1;c.chosen=!c.chosen;list(c,true)}),
    traceClear:resultAction(c=>{c.ids.clear();c.chosen=false;list(c,true)}),
    traceDownload:resultAction(download),traceTransfer:resultAction(transfer),
    traceBack:()=>{
      const c=active
      if(live(c)&&c.returning) showList(modal({...c,returning:false}))
    }
  }}
}
