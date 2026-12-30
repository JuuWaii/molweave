import { reviewDay } from './reference-day.js'
import { releaseRange, supportedFrom } from './releases.js'
// A single OpenAlex page stays in this dialog. Only a separate DOI lookup can
// add candidates to the project; a demo never crosses that boundary.
import { $, $$, btn, esc, option, warnings } from './ui.js'
import { dateRange, matchesDoiQuery } from './discovery.js'
import { traceDoi } from './trace.js'
import { alexMode, alexPanel, alexConsent, clearAlex, consumeAlex, sendOnce, localRetry } from './openalex.js'

const path='/literature/citing',endpointURL='https://api.openalex.org/works'
const types={article:'文章',review:'综述',all:'不限类型'}
const labels={verified:'可补录',pending:'待核',skipped:'跳过'}
const conditions=['doi','date_from','date_to','page','limit','work_type']
const fields=['kind','schema_version','source','demo','queried_at','software','snapshot_sha256','selected_dois',
  ...conditions,'work_id','total','provided','counts','items','warnings']
const maxBytes=128*1024
const exact=(v,keys)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k))
const text=(v,n)=>typeof v==='string'&&v.length<=2*n&&[...v].length<=n&&!/[\p{Cc}\p{Cs}\u202a-\u202e\u2066-\u2069]/u.test(v)
const notes=v=>Array.isArray(v)&&v.length<=16&&v.every(w=>text(w,500)&&w)
const day=v=>typeof v==='string'&&/^[12]\d{3}-\d\d-\d\d$/.test(v)&&
  Number.isFinite(Date.parse(v))&&new Date(v).toISOString().slice(0,10)===v
const inRange=(n,lo,hi)=>Number.isSafeInteger(n)&&n>=lo&&n<=hi
const validWork=id=>typeof id==='string'&&/^W[1-9]\d{0,17}$/.test(id)
const validDoi=s=>Boolean(s&&traceDoi(s)===s)
const bounded=v=>day(v.date_from)&&day(v.date_to)&&v.date_from<=v.date_to&&
  v.date_from>='1800-01-01'&&v.date_to<='2099-12-31'&&
  inRange(v.page,1,10)&&inRange(v.limit,1,20)&&typeof v.work_type==='string'&&Object.hasOwn(types,v.work_type)
const same=(a,b)=>conditions.every(k=>a[k]===b[k])
const conditionValues=v=>Object.fromEntries(conditions.map(k=>[k,v[k]]))
export function citingConditions(v) {
  const doi=traceDoi(v.doi)
  if(!doi) throw Error('请填写一条公开 DOI 或规范的 doi.org 链接。')
  if(!bounded(v)) throw Error('请核对起止日期（1800–2099）、类型、页码（1–10）和每页条数（1–20）。')
  return {...conditionValues(v),doi}
}

function matchesParams(q,base) {
  if(!exact(q,['source','upstream','endpoint','url','params','query'])||q.source!=='openalex'||q.upstream!=='openalex'||
    typeof q.url!=='string'||q.url.length>2048||q.query!=='GET '+q.url||!q.url.startsWith(base)||
    q.url.includes('#')||q.endpoint!==base||!q.params||typeof q.params!=='object'||Array.isArray(q.params)) return false
  const url=new URL(q.url),entries=[...url.searchParams]
  return url.href===q.url&&url.href.split('?')[0]===base&&entries.length===Object.keys(q.params).length&&
    new Set(entries.map(([key])=>key)).size===entries.length&&
    entries.every(([k,x])=>Object.hasOwn(q.params,k)&&x===String(q.params[k]))
}
export function validCitingPreview(v,wanted,use) {
  try {
    if(!exact(v,['kind','sources',...conditions,'queries','warnings','preview_id','expires_in','use_openalex_key','openalex_sources'])||
      v.kind!=='citing'||!Array.isArray(v.sources)||v.sources.length!==1||v.sources[0]!=='openalex'||
      !alexMode(v,v.sources,use)||!notes(v.warnings)||!bounded(v)||!same(v,wanted)||!validDoi(v.doi)||
      typeof v.preview_id!=='string'||!/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)||v.expires_in!==600||
      !Array.isArray(v.queries)||v.queries.length!==2) return false
    const [a,b]=v.queries
    if(!matchesParams(a,a.endpoint)||!matchesDoiQuery({...a,doi:v.doi},'openalex',v.doi)||
      !matchesParams(b,endpointURL)||!exact(b.params,['filter','sort','page','per_page','select'])) return false
    const t=v.work_type==='all'?'':',type:'+v.work_type
    const filter=`cites:W...,from_publication_date:${v.date_from},to_publication_date:${v.date_to}${t}`
    return b.params.filter===filter&&b.params.sort==='publication_date:desc'&&
      b.params.page===v.page&&b.params.per_page===v.limit&&
      b.params.select==='id,doi,ids,title,publication_year,publication_date,type,is_retracted,primary_location,referenced_works_count,referenced_works'
  } catch {return false}
}

function validItem(row,index,data) {
  if(!exact(row,['index','status','reason','work_id','doi','title','journal','date','work_type'])||
    row.index!==index+1||typeof row.status!=='string'||!Object.hasOwn(labels,row.status)||
    !text(row.reason,180)||!row.reason||!text(row.title,180)||!text(row.journal,120)||!text(row.work_type,48)||
    row.date!==''&&!day(row.date)) return false
  if(data.demo) return typeof row.work_id==='string'&&/^SAMPLE-[A-Z]+$/.test(row.work_id)&&
    (row.doi===''||typeof row.doi==='string'&&/^DEMO-[A-Z]+$/.test(row.doi))
  if(row.doi!==''&&!validDoi(row.doi)||row.work_id!==''&&!validWork(row.work_id)) return false
  return row.status!=='verified'||Boolean(row.doi&&row.work_id&&row.work_id!==data.work_id&&row.doi!==data.doi&&
    row.title&&row.work_type&&(!['article','review'].includes(row.work_type)||row.journal)&&
    row.date>=data.date_from&&row.date<=data.date_to&&(data.work_type==='all'||row.work_type===data.work_type))
}
export function validCitingReport(v,version,demo=false,wanted=null) {
  if(!exact(v,fields)||v.kind!=='citing-works'||v.schema_version!==1||v.source!=='openalex'||v.demo!==demo||
    typeof demo!=='boolean'||!bounded(v)||wanted&&!same(v,wanted)||!notes(v.warnings)||!localRetry(v.queried_at)||
    typeof v.snapshot_sha256!=='string'||!/^[a-f0-9]{64}$/.test(v.snapshot_sha256)||
    v.total!==null&&!inRange(v.total,0,Number.MAX_SAFE_INTEGER)||!inRange(v.provided,0,v.limit)||
    v.total!==null&&v.provided>0&&(v.page-1)*v.limit+v.provided>v.total||
    !Array.isArray(v.items)||v.items.length!==v.provided||!exact(v.counts,Object.keys(labels))||
    !Array.isArray(v.selected_dois)||v.selected_dois.length>8||new Set(v.selected_dois).size!==v.selected_dois.length) return false
  const s=v.software
  const versions=supportedFrom('0.30.0')
  const legacy=!wanted&&!demo&&versions.includes(s?.version)&&versions.indexOf(version)>versions.indexOf(s.version)
  if(!version||!exact(s,['name','authors','version','url','license'])||(!legacy&&s.version!==version)||s.name!=='MolWeave 机理谱'||
    s.authors!=='MolWeave contributors'||s.url!=='https://github.com/JuuWaii/molweave'||
    s.license!=='LicenseRef-MolWeave-NC-Attribution-1.0') return false
  if(demo?v.doi!=='DEMO-SOURCE'||v.work_id!=='SAMPLE-SOURCE':!validDoi(v.doi)||!validWork(v.work_id)) return false
  if(!v.items.every((row,i)=>validItem(row,i,v))||
    !Object.keys(labels).every(k=>v.counts[k]===v.items.filter(row=>row.status===k).length)) return false
  const offered=v.items.filter(row=>row.status==='verified')
  return offered.every(r=>r.doi&&offered.filter(t=>t.doi===r.doi||t.work_id===r.work_id).length===1)&&
    v.selected_dois.every(d=>offered.some(r=>r.doi===d))
}
export function citingDownload(report,selection,version) {
  const record={...report,selected_dois:[...selection]}
  if(!validCitingReport(record,version,report.demo)) throw Error('未能核对清单或所选条目，请重新打开。')
  const json=JSON.stringify(record,null,2)+'\n'
  if(new TextEncoder().encode(json).length>maxBytes) throw Error('清单超过 128 KiB，请减少每页条数。')
  return json
}
export function citingTransfer(report,selection,version) {
  if(report.demo||!selection.size||!validCitingReport({...report,selected_dois:[...selection]},version))
    throw Error('只能带入本页可补录的真实 DOI，最多 8 条。')
  return [...selection].join('\n')
}
export function citingRows(report,scope,keyword,selection) {
  const term=keyword.trim().toLowerCase()
  return report.items.filter(r=>(!scope||(scope==='selected'?selection.has(r.doi)&&r.status==='verified':r.status===scope))&&
    (!term||[r.doi,r.title,r.journal,r.date,r.work_id,r.work_type,r.reason].some(s=>s.toLowerCase().includes(term))))
}

const focus=el=>{
  el?.focus({preventScroll:true})
  el?.scrollIntoView({block:'nearest'})
}
const typesHTML=(value)=>Object.entries(types).map(([k,v])=>option(k,v,value)).join('')
const dateHTML=(key,title,value)=>`<label>${title}<input id="citing-${key}" type="date" min="1800-01-01" max="2099-12-31" value="${esc(value)}" required></label>`
const describe=v=>`${v.date_from} 至 ${v.date_to} · ${types[v.work_type]} · 第 ${v.page} 页 · 每页 ${v.limit} 条`
function editor(v) {
  return `<fieldset id="citing-editor" class="stack">
    <div class="row between wrap">
      <strong>OpenAlex · 找引用这篇论文的后续研究</strong>
      ${btn('citingDemo','试用离线示例','layers','text')}
    </div>
    <label>源论文 DOI<input id="citing-doi" type="text" value="${esc(v.doi)}" autocomplete="off" spellcheck="false"
      autocapitalize="off" placeholder="公开 DOI 或 doi.org 链接"></label>
    <div class="citing-dates">${dateHTML('from','发表起日',v.date_from)}${dateHTML('to','发表止日',v.date_to)}
      <label>文献类型<select id="citing-type">${typesHTML(v.work_type)}</select></label>
      <label>页码<input id="citing-page" type="number" min="1" max="10" value="${v.page}" inputmode="numeric"></label>
      <label>每页条数<input id="citing-limit" type="number" min="1" max="20" value="${v.limit}" inputmode="numeric"></label>
    </div>
    <small>按发表日期从新到旧，含起止日。可查第 1–10 页，每页 1–20 条。索引可能漏收中英文文献，缺少日期时无法确认是否在范围内。</small>
    <div class="row between wrap">
      ${btn('citingChoose','重开被引清单','folder','text')}
      ${btn('citingPreview','本机预览请求','eye','primary')}
    </div>
    <input type="file" id="citing-file" accept=".json,application/json" hidden autocomplete="off">
    <small>可重开 ${releaseRange('0.30.0')} 下载的单页 JSON（≤128 KiB）。仅交本机服务校验，无法认证出处。关闭后不保存到项目。</small>
  </fieldset><div id="citing-panel"></div>`
}
function previewHTML(v) {
  return `<section class="stack" aria-label="两步请求预览">
    <div class="citing-request" tabindex="-1">
      <div class="row between wrap"><strong>api.openalex.org</strong><span class="badge">本机预览 · 未联网</span></div>
      <ol><li>发送源 DOI <b>${esc(v.doi)}</b>，核对并取得对应的工作 ID。</li>
        <li>用该 ID 查询引用它的文献，按发表日期倒序取一页。<small>${describe(v)}</small></li></ol>
      <small>两步均只到上方主机。第一步失败即停止，不发送体系、检索词或其他题录。</small>
      <details><summary>查看两条完整请求</summary><small>第二条中的 W... 将替换为第一步核实的 ID。</small>
        ${v.queries.map(q=>`<code>${esc(q.query)}</code>`).join('')}</details>
    </div>
    <details class="citing-notes"><summary>索引与引用关系的限制</summary>${warnings(v.warnings.slice(0,-1))}</details>
    ${alexPanel(v.use_openalex_key?'key':'anonymous',v.warnings.slice(-1),'citingMode')}
    <label class="check"><input id="citing-consent" type="checkbox" autocomplete="off" ${v.use_openalex_key?'disabled':''}>我同意按上列条件访问 OpenAlex，最多两次请求，仅查这一页。</label>
    <div class="row end wrap">${btn('close','取消','','outline')}${btn('citingFetch','联网查询本页','globe','primary','disabled')}</div>
  </section>`
}
function results(c) {
  const v=c.report,source=v.demo?'离线合成示例':c.restored?'本机重开 · OpenAlex':'OpenAlex'
  const next=v.page<10&&(v.total===null?v.provided>0:v.page*v.limit<v.total)
  const gap=v.total!=null&&v.provided>0&&v.provided<Math.min(v.limit,v.total-(v.page-1)*v.limit)
  const badges=[['上游匹配总数',v.total??'未知'],['本页返回',v.provided],[v.demo?'可练习选择':'本页可补录',v.counts.verified]]
  return `<section class="trace-summary" tabindex="-1">
    <div class="row between wrap">
      <strong>${esc(v.doi)}</strong>
      <span class="badge ${v.demo||c.restored?'amber':''}">${source}</span>
    </div>
    <small>${esc(v.work_id)} · ${v.demo?'生成':'查询'}于 ${esc(localRetry(v.queried_at))}</small>
    <small>${describe(v)} · 请求按发表日期倒序</small>
    <dl>${badges.map(([title,n])=>`<div><dt>${title}</dt><dd>${n}</dd></div>`).join('')}</dl>
    <p>${v.demo?'题名、编号和数量均为虚构。仅练习筛选、选择与下载，不能补录、重开或引用。':
      '总数仅对应当前条件，页间可能重复或漏收。索引中的引用关系不能证明实际采用方法、论文质量、SCIE 收录或分区。'}</p>
    ${gap?warnings(['本页返回量低于上游总数和页码所示的预期，可能只收到部分结果。']):''}
    ${c.restored?warnings(['本机仅核对文件结构和摘要，无法确认外部来源真实。补录前请核对原始 DOI。']):''}
    ${!v.demo&&v.warnings.length?`<details class="citing-notes"><summary>本页说明与数据限制（${v.warnings.length}）</summary>${warnings(v.warnings)}</details>`:''}
  </section>
  <div class="row wrap between citing-nav">
    ${btn('citingEdit',v.demo?'返回查询':'修改条件','back','text')}
    ${v.demo?'':`<div class="row wrap">
      ${btn('citingPrev','上一页','','text',v.page<=1?'disabled':'')}
      <b>第 ${v.page} 页</b>${btn('citingNext','下一页','next','text',next?'':'disabled')}
    </div>`}
  </div>
  ${v.demo?'':`<small>翻页只带入查询条件，需重新预览和确认。${v.page===10?'已达本次页码上限，可缩小日期范围。':''}</small>`}
  <div id="citing-change"></div>
  ${v.provided?`<div class="trace-search">
    <label>在本页查找<input id="citing-filter" type="search" autocomplete="off" value="${esc(c.keyword)}" placeholder="题名、刊名、年份、DOI 或 ID"></label>
    <label>查看<select id="citing-scope">${[['','全部 '+v.provided],...Object.keys(labels).map(k=>[k,(k==='verified'&&v.demo?'可练习选择':labels[k])+' '+v.counts[k]]),['selected','只看已选']].map(([k,t])=>option(k,t,c.scope)).join('')}</select></label>
  </div>
  <small id="citing-stats" role="status"></small>
  <ol id="citing-list"></ol>`:'<p class="citing-empty">本页未返回文献。不能据此判断没有人引用，试试修改日期、类型或页码。</p>'}
  <div class="trace-actions">
    <div class="row"><b id="citing-count" role="status"></b>${btn('citingClear','清空','','text')}</div>
    <div class="row wrap">
      ${btn('citingDownload',v.demo?'下载示例 JSON':'下载清单 JSON','download','outline')}
      ${v.demo?'':btn('citingTransfer','带入 DOI 补录','plus','primary','disabled')}
    </div>
    <small>下载含本页全部条目、来源、条件与选择，请核对后分享。${v.demo?'仅限离线练习。':'补录需另行预览并确认。关闭后清单不保留。'}</small>
  </div>`
}
function rowHTML(r,c) {
  const ok=r.status==='verified',tag=ok?'label':'div'
  const status=ok&&c.report.demo?'可练习选择':labels[r.status]
  const meta=[r.date||'日期缺失',r.journal,types[r.work_type]||r.work_type,r.work_id].filter(Boolean).map(esc).join(' · ')
  return `<li><${tag} class="trace-row">
    ${ok?`<input type="checkbox" data-citing-index="${r.index}" autocomplete="off" ${c.ids.has(r.doi)?'checked':''}>`:''}
    <span class="trace-index">#${r.index}</span>
    <span class="trace-item">
      <strong>${esc(r.title)||'未提供可显示的题名'}</strong>
      <small>${meta}</small>
      ${r.doi?`<span class="trace-code">${esc(r.doi)}</span>`:''}
      <small class="${ok?'':'trace-tag'}">${status} · ${esc(r.reason)}</small>
    </span>
  </${tag}></li>`
}
function sync(c) {
  const n=c.ids.size
  $('#citing-count').textContent=`已选 ${n} / 8${n===8?'（已满）':''}`
  for(const b of $$('[data-act=citingClear],[data-act=citingTransfer]',c.root)) b.disabled=!n
  for(const box of $$('[data-citing-index]',c.root)) box.disabled=!box.checked&&n>=8
}
function list(c) {
  if(c.report.provided) {
    const rows=citingRows(c.report,c.scope,c.keyword,c.ids)
    $('#citing-stats').textContent=`筛出 ${rows.length} 条 · 原页序号不变 · 待核 ${c.report.counts.pending} · 跳过 ${c.report.counts.skipped}`
    $('#citing-list').innerHTML=rows.map(r=>rowHTML(r,c)).join('')||'<li class="dim">未匹配到条目，请调整本页筛选。</li>'
  }
  sync(c)
}


export function citingWorks({state,api,endpoint,dialog,downloadPath,openDoi}) {
  let active
  const live=c=>c&&active===c&&state.step===4&&c.p===state.project&&c.plan===c.p.selected_plan_id&&c.root.isConnected
  const version=()=>state.boot.version
  const panel=()=>$('#citing-panel')
  const values=()=>({doi:$('#citing-doi').value,date_from:$('#citing-from').value,date_to:$('#citing-to').value,
    page:$('#citing-page').valueAsNumber,limit:$('#citing-limit').valueAsNumber,work_type:$('#citing-type').value})
  function invalidate(c) {
    clearTimeout(c.timer)
    c.abort?.abort()
    c.abort=null
    c.ticket=null
    clearAlex()
  }
  function destroy() {
    if(active) invalidate(active)
    active=null
  }
  function modal(p,plan,trigger) {
    dialog('谁引用了它？','<div id="citing-root"></div>','discovery trace-modal citing-modal')
    const c=active={p,plan,trigger,root:$('#citing-root')}
    c.root.oninput=e=>input(c,e.target)
    c.root.onchange=e=>{
      if(live(c)&&c.ticket&&e.target.closest('#citing-editor')&&!same(values(),c.ticket.draft)) reset(c)
      if(live(c)&&e.target.id==='citing-file'&&e.target.files?.length) {
        const file=e.target.files[0]
        e.target.value=''
        request(c,'restore',false,file)
      }
    }
    return c
  }
  function edit(c,v) {
    invalidate(c)
    Object.assign(c,{ids:new Set(),report:null,scope:'',keyword:'',restored:false,change:null})
    c.root.innerHTML=editor(v)
    c.root.closest('dialog').scrollTop=0
    focus($('#citing-doi'))
  }
  function open(button) {
    const p=state.project,plan=p?.selected_plan_id,doi=button.dataset.doi||''
    if(!button.isConnected||!plan||state.step!==4) return
    if(button.dataset.act==='citingPaper'&&(!doi||![...(p.literature||[]),...(p.curated||[])]
      .some(r=>r.doi===doi&&(!r.plan_id||r.plan_id===plan)))) return
    edit(modal(p,plan,button),{doi,...dateRange('2y',reviewDay(p)),page:1,limit:10,work_type:'article'})
  }
  function show(c) {
    c.root.innerHTML=results(c)
    list(c)
    c.root.closest('dialog').scrollTop=0
    focus($('.trace-summary',c.root))
  }
  function reset(c,error='') {
    invalidate(c)
    $('#citing-editor').disabled=false
    panel().innerHTML=error?`<div tabindex="-1" role="alert">${warnings([error])}</div>`:''
    if(error) focus(panel().firstElementChild)
  }
  function input(c,el) {
    if(!live(c)||c.returning) return
    if(!c.report) {
      if(el.matches('#citing-editor input:not([type=file]),#citing-editor select')) reset(c)
      if(c.ticket) alexConsent(el,c.ticket.mode,'citing-consent','citingFetch')
      return
    }
    if(el.id==='citing-filter'||el.id==='citing-scope') {
      c.keyword=$('#citing-filter').value
      c.scope=$('#citing-scope').value
      return list(c)
    }
    if(el.dataset.citingIndex) {
      discardChange(c)
      const r=c.report.items[Number(el.dataset.citingIndex)-1]
      if(r?.status!=='verified'||el.checked&&c.ids.size>=8) return list(c)
      if(el.checked) c.ids.add(r.doi)
      else c.ids.delete(r.doi)
      if(c.scope!=='selected') return sync(c)
      list(c)
      focus($('[data-citing-index]',c.root)||$('#citing-scope'))
    }
  }
  function preview(c,view,draft,until) {
    if(Date.now()>=until) return reset(c,'预览已过期，请重新预览。')
    const mode=view.use_openalex_key?'key':'anonymous'
    c.ticket={mode,id:view.preview_id,draft,until}
    panel().innerHTML=previewHTML(view)
    c.timer=setTimeout(()=>{if(live(c)&&c.ticket?.id===view.preview_id) reset(c,'预览已过期，请重新预览。')},until-Date.now())
    focus(mode==='key'?$('#openalex-key'):$('.citing-request'))
  }
  async function request(c,kind,use=false,file=null) {
    if(!live(c)||c.returning||c.report||c.abort) return
    const ticket=c.ticket,draft=values(),start=Date.now(),sending=kind==='send',query=sending||kind==='preview'
    if(sending&&(!ticket||!$('#citing-consent')?.checked)) return
    if(sending&&(!same(ticket.draft,draft)||start>=ticket.until)) return reset(c,'预览已过期或条件已变更，请重新预览。')
    let wanted,body={plan_id:c.plan}
    try {
      if(query) {
        wanted=citingConditions(draft)
        Object.assign(body,wanted,{doi:draft.doi.trim(),use_openalex_key:sending?ticket.mode==='key':use})
      }
      if(sending) Object.assign(body,{preview_id:ticket.id,consent:true},consumeAlex(ticket.mode))
    } catch(error) {return reset(c,error.message)}
    reset(c)
    const abort=c.abort=new AbortController()
    const current=()=>live(c)&&abort===c.abort
    const send=payload=>api(endpoint(path+(sending?'':'/'+kind)),payload,false,abort.signal)
    $('#citing-editor').disabled=true
    const pending=sending?'正在查询 OpenAlex。关闭可停止等待，已发出的请求无法撤回。':
      kind==='restore'?'正在本机核对单页清单…':kind==='example'?'正在载入离线示例…':'正在本机核对条件和目标…'
    panel().innerHTML=`<p role="status" tabindex="-1">${pending}</p>`
    focus(panel().firstElementChild)
    try {
      if(kind==='restore') {
        if(!file?.size||file.size>maxBytes||!/\.json$/i.test(file.name))
          throw Error('请选择一份非空的 JSON 清单，文件不超过 128 KiB。')
        try {body.text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())}
        catch {throw Error('无法读取 UTF-8 清单，请核对文件后重试。')}
        if(!current()) return
        if(new TextEncoder().encode(JSON.stringify(body)).length>256*1024)
          throw Error('清单内容过长，请使用工作台下载的原始 JSON。')
      }
      const v=sending?await sendOnce(body,send):await send(body)
      if(!current()) return
      if(query&&!same(draft,values())) return reset(c,'条件已变更，请重新预览。')
      c.abort=null
      $('#citing-editor').disabled=false
      if(kind==='preview') {
        if(!validCitingPreview(v,wanted,use)) throw Error('无法核对 DOI、检索条件或两步请求目标，请重新预览。')
        return preview(c,v,draft,start+v.expires_in*1000)
      }
      if(!validCitingReport(v,version(),kind==='example',wanted||null)||kind!=='restore'&&v.selected_dois.length)
        throw Error('无法核对源论文、查询条件或当页条目，已丢弃本次结果。')
      Object.assign(c,{report:v,ids:new Set(v.selected_dois),restored:kind==='restore',draft})
      show(c)
    } catch(error) {
      if(!live(c)||abort.signal.aborted) return
      const message=error.message.replace(/最早于 (\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) UTC/,(all,d,t)=>{
        const value=localRetry(d+'T'+t+'Z')
        return value?'最早于 '+value:all
      })
      reset(c,message)
    } finally {delete body.openalex_api_key}
  }
  function discardChange(c) {
    c.change=null
    $('#citing-change').replaceChildren()
  }
  function change(c,step) {
    const v=c.report
    if(step&&(v.demo||!inRange(v.page+step,1,10))) return
    const next=v.demo?c.draft:{...conditionValues(v),page:v.page+step}
    if(!c.ids.size) return edit(c,next)
    c.change=next
    $('#citing-change').innerHTML=`<div class="demo">
      <p>离开本页会清除所选条目。如需保留，可先下载清单。</p>
      <div class="row end wrap">${btn('citingStay','留在本页','','text')}
        ${btn('citingLeave','清除选择并返回条件','','outline')}</div></div>`
    focus($('[data-act=citingStay]'))
  }
  function download(c) {
    const text=citingDownload(c.report,c.ids,version())
    const url=URL.createObjectURL(new Blob([text],{type:'application/json'}))
    downloadPath(url,'MolWeave-citing-works.json')
    setTimeout(()=>URL.revokeObjectURL(url),30000)
  }
  function transfer(c) {
    const dois=citingTransfer(c.report,c.ids,version())
    openDoi(dois)
    active={...c,returning:true,root:$('#doi-from-citing')}
    focus($('#doi-input'))
  }
  const action=(report,fn)=>button=>{
    const c=active
    if(live(c)&&!c.returning&&!c.abort&&Boolean(c.report)===report&&c.root.contains(button)) return fn(c)
  }
  return {destroy,get trigger(){return active?.trigger},actions:{
    citingOpen:open,citingPaper:open,
    citingDemo:action(false,c=>request(c,'example')),
    citingChoose:action(false,c=>{reset(c);$('#citing-file').click()}),
    citingPreview:action(false,c=>request(c,'preview')),
    citingMode:action(false,c=>c.ticket&&request(c,'preview',c.ticket.mode!=='key')),
    citingFetch:action(false,c=>request(c,'send')),
    citingEdit:action(true,c=>change(c,0)),citingPrev:action(true,c=>change(c,-1)),citingNext:action(true,c=>change(c,1)),
    citingStay:action(true,c=>{discardChange(c);focus($('[data-act=citingEdit]'))}),
    citingLeave:action(true,c=>{if(c.change) edit(c,c.change)}),
    citingClear:action(true,c=>{discardChange(c);c.ids.clear();list(c);focus($('#citing-filter'))}),
    citingDownload:action(true,download),citingTransfer:action(true,transfer),
    citingBack:()=>{
      const c=active
      if(!live(c)||!c.returning) return
      const restored=modal(c.p,c.plan,c.trigger)
      Object.assign(restored,{report:c.report,ids:c.ids,scope:c.scope,keyword:c.keyword,restored:c.restored,draft:c.draft})
      show(restored)
    }
  }}
}
