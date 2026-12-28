// Preview, inspect and explicitly apply ONE project-local ranking table.
// The server runs the same evidence rules as the ordinary import path.
import { $, btn, esc, option, warnings } from './ui.js'
import { changed, csvHeader, doiURL, schemes } from './evidence.js'

const groups=['jcr','cas']
const tests=['saved',...groups]
const labels={saved:'已保存条件',jcr:'JCR JIF Q1/Q2',cas:'中科院大类 1/2 区'}
const scopes={common:'共同要求',saved:'已保存条件',...schemes}
const pageSize=10
const attachment='MolWeave-ranking-impact.json'
const count=x=>Number.isSafeInteger(x)&&x>=0
const str=x=>typeof x==='string'
const bool=x=>typeof x==='boolean'
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
function canonical(doi) {
  const value=str(doi)?doi.trim().replace(/^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:\s*)/i,'').toLowerCase():''
  return doiURL(value)?value:''
}
const currentFilter=p=>p.reference_filter||{scheme:'jcr',ranks:['Q1','Q2']}
const filterMatches=(a,b)=>a?.scheme===b.scheme&&same(a.ranks,b.ranks)
const anchor=p=>JSON.stringify([p.id,p.updated_at,p.selected_plan_id,currentFilter(p),p.selected_literature_ids,p.selected_bibliography_ids])
const amount=(p,key)=>p.ranking_counts?.[key]||0
const rankLabel=(k,r)=>k==='cas'?r+' 区':r
const savedName=f=>schemes[f.scheme]+' '+f.ranks.map(r=>rankLabel(f.scheme,r)).join(' / ')
const text=(...parts)=>parts.filter(Boolean).map(esc).join(' · ')
const qualifies=(r,k)=>r.before.eligible[k]!==r.after.eligible[k]
const evidenceOnly=r=>r.changed&&!tests.some(k=>qualifies(r,k))
const tableMatches=(r,scheme)=>r.after.rankings[scheme].some(x=>x.origin==='user')
const criteria={
  all:['全部题录',()=>true],
  selected:['已保存勾选',r=>r.selected],
  blocked:['原勾选不可保留',r=>r.selected&&!r.retainable],
  retained:['原勾选可保留',r=>r.retainable],
  lost:['不再符合保存条件',r=>r.before.eligible.saved&&!r.after.eligible.saved],
  gained:['新增符合保存条件',r=>!r.before.eligible.saved&&r.after.eligible.saved],
  changed:['有变化',r=>r.changed],
  evidence:['仅证据变化',evidenceOnly],
  scie:['SCIE 变化',r=>r.scie_changed],
  jcr:['JCR 资格变化',r=>qualifies(r,'jcr')],
  cas:['中科院资格变化',r=>qualifies(r,'cas')],
  used:['用到新表',tableMatches],
  gap:['仍缺方法或时间',r=>!r.after.method_verified||!r.after.in_window]
}

export function rankRows(v,kind,query='') {
  const needle=query.trim().toLowerCase(),matches=criteria[kind][1]
  return v.rows.filter(r=>matches(r,v.scheme)&&(!needle||
    [r.title,r.journal,r.doi].some(t=>t?.toLowerCase().includes(needle))))
}

function validTable(t) {
  return t&&['count','journals','categories','used','unused','matched_journals','matched_references'].every(k=>count(t[k]))&&
    t.used+t.unused===t.count&&Array.isArray(t.years)&&t.years.every(count)
}
function validState(s) {
  return s&&str(s.scie_evidence)&&['scie','method_verified','metadata_verified','in_window'].every(k=>bool(s[k]))&&
    tests.every(k=>bool(s.eligible?.[k]))&&Array.isArray(s.issues)&&s.issues.every(i=>str(i?.label)&&Object.hasOwn(scopes,i.scope))&&
    groups.every(k=>Array.isArray(s.rankings?.[k])&&s.rankings[k].every(r=>r&&['user','public'].includes(r.origin)&&
      count(r.year)&&[r.category,r.rank,r.jif,r.position,r.index].every(str)&&bool(r.saved_match)))
}

// Check binding, identity and the arithmetic of the server's decisions.
// Do not infer eligibility from the rank or recompute it in the browser.
export function validImpact(p,q,v) {
  const s=v?.summary,ids=new Set(p.selected_literature_ids),seen=new Set()
  if(!s||!str(v.preview_id)||!/^[A-Za-z0-9_-]{32}$/.test(v.preview_id)||!Number.isInteger(v.expires_in)||
    v.expires_in<1||v.expires_in>600||!str(v.as_of)||!/^\d{4}-\d{2}-\d{2}$/.test(v.as_of)||
    !groups.includes(v.scheme)||!['clear','replace'].includes(v.action)||v.scheme!==q.scheme||v.action!==q.action||
    v.plan_id!==p.selected_plan_id||v.plan_id!==q.plan_id||v.updated_at!==p.updated_at||v.updated_at!==q.updated_at||
    !filterMatches(v.saved_filter,currentFilter(p))||!validTable(v.before)||!validTable(v.after)||
    v.before.count!==amount(p,v.scheme)||(v.action==='clear')!==(v.after.count===0)||
    !Array.isArray(v.notes)||!v.notes.every(str)||!Array.isArray(v.rows)||v.rows.length!==s.total||
    !Array.isArray(v.unused)||v.unused.length>Math.min(100,v.after.unused)||
    !v.unused.every(u=>count(u?.number)&&u.number>0&&u.number<=v.after.count&&str(u.reason))||
    s.selected!==ids.size||s.bibliography!==(p.selected_bibliography_ids?.length||0)) return false
  const refs=new Map(p.literature.filter(r=>r.plan_id===v.plan_id).map(r=>[r.id,r]))
  for(const r of v.rows) {
    const ref=refs.get(r?.id)
    if(!ref||seen.has(r.id)||r.title!==(ref.title||'')||r.doi!==canonical(ref.doi)||(r.journal||'')!==(ref.journal||'')||
      !validState(r.before)||!validState(r.after)||!bool(r.changed)||!bool(r.scie_changed)||!bool(r.source_changed)||
      r.selected!==ids.has(r.id)||r.retainable!==(r.selected&&r.before.eligible.saved&&r.after.eligible.saved)) return false
    seen.add(r.id)
  }
  const n=fn=>v.rows.filter(fn).length
  return seen.size===refs.size&&n(r=>r.selected)===s.selected&&n(r=>r.retainable)===s.retainable&&
    s.selected_lost===s.selected-s.retainable&&n(r=>r.changed)===s.changed&&n(r=>r.scie_changed)===s.scie_changed&&
    tests.every(k=>s[k]?.before===n(r=>r.before.eligible[k])&&s[k].after===n(r=>r.after.eligible[k])&&
      s[k].gained===n(r=>!r.before.eligible[k]&&r.after.eligible[k])&&s[k].lost===n(r=>r.before.eligible[k]&&!r.after.eligible[k]))
}

export function validSaved(p,v,next,keep) {
  const allowed=new Set(v.rows.filter(r=>r.retainable).map(r=>r.id))
  const papers=new Set(p.literature.map(r=>r.id))
  const ids=keep?p.selected_literature_ids.filter(id=>allowed.has(id)):[]
  return next?.id===p.id&&next.selected_plan_id===p.selected_plan_id&&str(next.updated_at)&&
    Array.isArray(next.plans)&&next.plans.some(r=>r.id===p.selected_plan_id)&&
    Array.isArray(next.systems)&&same(next.systems.map(r=>r.id),p.systems.map(r=>r.id))&&
    filterMatches(currentFilter(next),v.saved_filter)&&same(next.selected_literature_ids,ids)&&
    same(next.selected_bibliography_ids||[],p.selected_bibliography_ids||[])&&
    groups.every(k=>next.ranking_counts?.[k]===(k===v.scheme?v.after.count:amount(p,k)))&&
    Array.isArray(next.literature)&&next.literature.length===papers.size&&next.literature.every(r=>papers.delete(r?.id))
}

// The attachment contains the whole comparison, not the visible page. Some
// article text may be withheld and private table fields must stay local.
export function validReport(v,file) {
  if(file?.kind!=='ranking-impact'||file.as_of!==v.as_of||file.action!==v.action||file.scheme!==v.scheme||
    !filterMatches(file.saved_filter,v.saved_filter)||!Array.isArray(file.rows)||file.rows.length!==v.rows.length||
    ['unused','preview_id','text','project_id','updated_at'].some(k=>k in file)) return false
  const matches=(a,b)=>Object.keys(a).every(k=>JSON.stringify(a[k])===JSON.stringify(b?.[k]))
  for(const k of ['before','after']) if(!matches(v[k],file[k])) return false
  for(const [k,value] of Object.entries(v.summary))
    if(count(value)?value!==file.summary?.[k]:!matches(value,file.summary?.[k])) return false
  const article=(raw,shared)=>shared==='仅本机显示'||
    shared===(raw||'').replace(/[\s\u001c-\u001f\u0085]+/gu,' ').replace(/[\p{Cc}\p{Cf}\p{Cs}]/gu,'').trim()
  return file.rows.every((r,i)=>{
    const row=v.rows[i]
    if(r?.number!==i+1||'id' in r||!str(r.doi)||(r.doi&&r.doi!==row.doi)||
      !article(row.title,r.title)||!article(row.journal,r.journal)||
      ['selected','retainable','changed','scie_changed','source_changed'].some(k=>r[k]!==row[k])) return false
    return ['before','after'].every(k=>{
      const state=r[k]
      return state&&matches(row[k].eligible,state.eligible)&&
        ['scie','method_verified','metadata_verified','in_window','scie_evidence'].every(key=>state[key]===row[k][key])&&
        groups.every(s=>{
          const list=state.rankings?.[s],ranks=row[k].rankings[s]
          return Array.isArray(list)&&list.length===ranks.length&&list.every((rank,j)=>
            rank&&['origin','year','rank','index','saved_match'].every(f=>rank[f]===ranks[j][f])&&
            !('source' in rank||'index_source' in rank)&&
            (rank.origin==='user'?!('category' in rank||'jif' in rank||'position' in rank):matches(ranks[j],rank)))
        })
    })
  })
}

function project(p) {
  const plan=p.plans.find(x=>x.id===p.selected_plan_id)
  return `<div class="rp-project"><strong>${esc(p.name)}</strong><small>${esc(plan.title)} · 已保存筛选为 ${esc(savedName(currentFilter(p)))}</small></div>`
}
function form(p,scheme,dirty) {
  return `<section id="rp-form">
    ${project(p)}
    <p>比较替换前后的分区、SCIE 收录依据和严格文献选择。预览只在本机核对，不保存表格。</p>
    ${dirty?warnings(['页面上的严格筛选或勾选尚未保存。预览按已保存条件计算。如需保留修改，请先退出并保存。']):''}
    <label>选择要更新的体系<select id="rank-type">
      ${groups.map(k=>option(k,schemes[k]+' · 现有本地表 '+amount(p,k)+' 行',scheme)).join('')}
    </select></label>
    <small id="rp-rule"></small>
    <div><label>本机表格<input type="file" id="csv" accept=".csv,text/csv" aria-describedby="rp-file-note"></label>
      <small id="rp-file-note">有权使用的 UTF-8 CSV，最多 24 MiB、800 万字、5 万行。仅替换本项目所选体系的整张表。</small>
    </div>
    <div class="row wrap">${btn('template','下载空白模板','download','text')}${btn('templateExtra','含 SCIE 证据的模板','download','text')}</div>
    <details class="rp-help"><summary>填写规则与公开数据范围</summary>
      <code>${csvHeader}</code>
      <p>期刊名和 ISSN 至少填写一项。每行还需年份、学科或大类、区间及出处。扩展表增加 index、index_source、jif。收录索引和索引出处需独立提供。JIF 仅用于 JCR，可留空。</p>
      <p>2026 年 6 月发布的 JIF 数据年度为 2025。2026-12-29 据昆明医科大学机构库复核 Multidisciplinary Sciences 三刊，均为 Q1。Nature Communications（9/141，JIF 18.1）、Scientific Data（17/141，JIF 7.2）、Scientific Reports（21/141，JIF 4.9）。</p>
      <p>该快照不代表完整数据库。分区、SCIE 与原文方法分别核对，ESCI 不能代替 SCIE。中科院大类自 2026 年起停更。</p>
    </details>
  </section>`
}

const name=v=>v.action==='clear'?'清除':'替换'
function table(v) {
  const fields=[['表内年份',t=>t.years.join('、')||'无'],['期刊',t=>t.journals],['学科或大类',t=>t.categories],
    ['采用行数',t=>t.used],['未采用行数',t=>t.unused],['匹配期刊',t=>t.matched_journals],['匹配题录',t=>t.matched_references]]
  const line=(title,read)=>`<div><span>${title}</span><span>${esc(read(v.before))}</span><span>${esc(read(v.after))}</span></div>`
  return `<details class="rp-table">
    <summary>对照表格 · ${v.before.count} → ${v.after.count} 行${v.after.unused?'，未采用 '+v.after.unused+' 行':''}</summary>
    <div class="rp-figures"><div><strong>表格概况</strong><strong>当前</strong><strong>预览</strong></div>
      ${fields.map(args=>line(...args)).join('')}</div>
    <small>仅统计本地表。一个表行可用于多篇题录。清除后按现有规则核对公开依据，缺项仍待核。</small>
    ${v.after.matched_references?btn('rankMatches','查看用到新表的全部题录','next','text'):''}
    ${v.after.unused?`<h4>未采用的行 · 仅本机显示</h4>
      <small>从首条非空数据行起编号，表头不计。${v.after.unused>v.unused.length?'共 '+v.after.unused+' 行，仅列出前 '+v.unused.length+' 行。':''}</small>
      <ol>${v.unused.map(r=>`<li>${text('第 '+r.number+' 条',r.journal,r.issn,r.year,r.category,rankLabel(v.scheme,r.rank))}<small>${esc(r.reason)}</small></li>`).join('')}</ol>`:''}
  </details>`
}

const decision=(r,k)=>r.eligible[k]?'符合':'不符合'
const policy=r=>r.selected?(r.retainable?'原勾选 · 可保留':'原勾选 · 不可保留'):'未勾选'
function stateHTML(s,label) {
  const scheme=k=>`<div class="rp-evidence">
      <strong>${schemes[k]} · 严格资格${decision(s,k)}</strong>
      ${s.rankings[k].map(r=>`<p>${text(r.year,r.category,rankLabel(k,r.rank),r.position,
        r.jif&&'JIF '+r.jif,r.index,r.origin==='user'?'本地表':'公开核验',r.saved_match?'在保存区间':'')}</p>`).join('')||'<p>分区待核实</p>'}
    </div>`
  return `<div class="rp-phase"><h4>${label} · ${decision(s,'saved')}保存条件</h4>
    <p>SCIE ${s.scie?'已核实':'待核实'}${s.scie_evidence?' · '+esc(s.scie_evidence):''}</p>
    <p>${text(s.method_verified?'方法已核':'方法待核',s.metadata_verified?'题录已核':'题录待核',s.in_window?'日期符合':'日期未通过')}</p>
    ${groups.map(scheme).join('')}
    ${s.issues.length?`<div class="rp-issues">${s.issues.map(i=>`<p>${text(scopes[i.scope],i.label)}</p>`).join('')}</div>`:''}
  </div>`
}

export function impactItem(r) {
  const change=!r.changed?'无变化':evidenceOnly(r)?'证据变动 · 资格不变':
    tests.filter(k=>qualifies(r,k)).map(k=>(r.after.eligible[k]?'新增符合':'不再符合')+(schemes[k]||'保存条件')).join('、')
  return `<details class="rp-item">
    <summary><span class="rp-name"><strong>${esc(r.title||'题名待补')}</strong>
      <small>${text(r.journal,r.doi||'无 DOI')}</small>
      <span class="rp-label">${text(change,r.scie_changed?'SCIE 变化':'',r.source_changed?'出处变化':'')}</span>
    </span>
    <span class="rp-result ${r.selected&&!r.retainable?'rp-risk':''}"><b>${policy(r)}</b>
      <small>${decision(r.before,'saved')} → ${decision(r.after,'saved')}</small></span></summary>
    <div class="rp-compare">${stateHTML(r.before,'当前')}${stateHTML(r.after,'预览')}</div>
    ${r.source_changed?'<small>分区或收录的核查出处有变动，具体来源标签只保留在本机。</small>':''}
  </details>`
}

function changes(v) {
  const s=v.summary
  const row=k=>`<tr><th scope="row">${labels[k]}</th><td>${s[k].before}</td><td>${s[k].after}</td>
      <td>${s[k].gained}</td><td>${s[k].lost}</td></tr>`
  return `<table class="rp-stats"><caption>符合严格要求的题录 · 各行独立计数，不能相加</caption>
    <thead><tr><th scope="col">筛选范围</th><th scope="col">当前</th><th scope="col">预览</th><th scope="col">新增</th><th scope="col">失去</th></tr></thead>
    <tbody>${tests.map(row).join('')}</tbody></table>`
}

export function impactHTML(p,v,dirty) {
  const s=v.summary
  const affected=v.action==='clear'?'清除本地表后重新核对公开依据':
    `新表用于 ${v.after.matched_journals} 种期刊、${v.after.matched_references} 篇题录`
  const initial=s.selected_lost?'blocked':s.changed?'changed':'all'
  return `<div class="rp-intro">
      <small>只读预览 · ${esc(v.as_of)} · ${name(v)} ${schemes[v.scheme]} 表</small>
      <h3>${s.selected?`原勾选 ${s.selected} 篇，可保留 ${s.retainable} 篇${s.selected_lost?` <span class="rp-risk">不可保留 ${s.selected_lost} 篇</span>`:''}`:'尚无已保存的严格勾选'}</h3>
      <p>${text(p.name,p.plans.find(x=>x.id===v.plan_id).title)} · 已保存条件为 ${esc(savedName(v.saved_filter))}。${affected}。</p>
      <small>默认清空严格勾选${s.retainable?'，确认时可改为保留前后均符合者':''}。已保存普通书目 ${s.bibliography} 篇不变。</small>
    </div>
    ${changes(v)}
    <p class="rp-facts">${s.total} 篇中 ${s.changed} 篇有变化，SCIE 变化 ${s.scie_changed} 篇。两套分区独立，SCIE 依据可能同时影响两者。</p>
    ${table(v)}
    ${v.notes.length?`<details class="rp-help"><summary>年度、匹配与保留规则</summary>${v.notes.map(n=>`<p>${esc(n)}</p>`).join('')}</details>`:''}
    ${dirty?warnings(['本页严格筛选或勾选尚未保存，以上按已保存条件预演。']):''}
    <div class="rp-tools">
      <label>查看范围<select id="rp-filter">${Object.entries(criteria).map(([key,[label,fn]])=>
        option(key,`${label} · ${v.rows.filter(r=>fn(r,v.scheme)).length}`,initial)).join('')}</select></label>
      <label>查找题录<input type="search" id="rp-find" placeholder="题名、刊名或 DOI" autocomplete="off" spellcheck="false"></label>
      ${btn('rankDownload','下载全部核对单','download','text','id="rp-download"')}
    </div>
    <small>JSON 包含全部题录的题名、刊名、DOI 和资格对照，不随筛选改变。不附用户表学科名、JIF 或来源标签。</small>
    <div id="rp-count" role="status" tabindex="-1"></div>
    <div id="rp-items"></div><div id="rp-pages"></div>`
}

function draw(c,start=0,focus=false) {
  const v=c.view,list=rankRows(v,$('#rp-filter',c.root).value,$('#rp-find',c.root).value),n=list.length
  const page=Math.min(Math.max(0,start),Math.max(0,Math.ceil(n/pageSize)-1))
  const first=page*pageSize
  const count=$('#rp-count',c.root)
  count.textContent=n?`显示 ${first+1}–${Math.min(first+pageSize,n)} / ${n} 篇 · 展开查看前后依据`:
    v.rows.length?'没有匹配的题录。可改为全部题录或清除搜索词。':'当前方案暂无题录。后续加入题录时再核对分区和方法。'
  $('#rp-items',c.root).innerHTML=list.slice(first,first+pageSize).map(impactItem).join('')
  const next=(label,i)=>btn('rankPage',label,'','outline',`data-i="${i}" ${i<0||i*pageSize>=n?'disabled':''}`)
  $('#rp-pages',c.root).innerHTML=n>pageSize?next('上一页',page-1)+next('下一页',page+1):''
  if(focus){count.focus({preventScroll:true});count.scrollIntoView({block:'start'})}
}

function confirmation(p,v,dirty) {
  const s=v.summary
  return `<h3>确认${name(v)} ${schemes[v.scheme]} 本地表</h3>
    ${project(p)}
    <p>本地表 ${v.before.count} 行 → ${v.after.count} 行。按已保存条件，符合要求的题录从 ${s.saved.before} 篇变为 ${s.saved.after} 篇。保存会作用于整个项目，不限预览筛选范围。</p>
    <div class="rp-choice">
      ${s.retainable?`<label class="check"><input type="checkbox" id="rp-keep">仅保留仍符合原条件的 ${s.retainable} 篇</label>`:''}
      <p id="rp-impact" aria-live="polite"></p>
      <small>不自动勾选新增符合的文献。普通书目、计算记录与其他项目保持不变。</small>
    </div>
    ${dirty?warnings(['保存将放弃尚未保存的严格筛选和文献勾选。如需保留，请取消并先保存修改。']):''}
    <label class="check"><input type="checkbox" id="rp-consent">${v.action==='clear'?'我已核对影响，确认清除本项目这套本地表。':'我有权使用此表，已核对来源、年份和影响，确认替换。'}</label>`
}

function panel(p,scheme,dirty) {
  return `<div id="rp-scroll">${form(p,scheme,dirty)}
      <section id="rp-preview" tabindex="-1" aria-label="分区表影响" hidden></section>
      <section id="rp-confirm" tabindex="-1" aria-label="保存选择" hidden></section></div>
    <div class="rp-footer">
      <div id="rp-status" role="status" aria-live="polite"></div>
      <div id="rp-buttons"></div>
    </div>`
}
function template(key,extra,downloadPath) {
  const blob=new Blob(['\uFEFF'+csvHeader+(extra?',index,index_source,jif':'')+'\r\n'],{type:'text/csv;charset=utf-8'})
  const url=URL.createObjectURL(blob)
  try {downloadPath(url,`MolWeave-${key}.csv`)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
}
const rule={
  jcr:'JCR 请填 JIF 数据年度和 Q1–Q4。以 2026 年 6 月发布的数据为例，填写 2025。',
  cas:'中科院大类请填历史版本年（2019–2023 或 2025）和 1–4。自 2026 年起停更。'
}

export function rankPreview({state,api,endpoint,dialog,busy,readFile,downloadPath,updated}) {
  let active
  const here=c=>c===active&&c.root.isConnected&&c.root.open
  const current=c=>here(c)&&state.step===4&&state.project===c.p&&c.anchor===anchor(c.p)&&
    c.file===c.input.files[0]&&c.scheme===c.schemeField.value
  function revoke(c) {
    clearTimeout(c.timer)
    c.pending?.abort()
    c.pending=null
    c.view=null
    c.query=null
    c.confirm.replaceChildren()
    c.preview.replaceChildren()
  }
  function status(c,message,error=false) {
    c.status.classList.toggle('rp-risk',error)
    c.status.textContent=message
  }
  function controls(c) {
    const waiting=!!c.pending
    c.root.setAttribute('aria-busy',String(waiting))
    for(const el of c.actions.querySelectorAll('button')) {
      el.disabled=waiting||!current(c)||
        (el.dataset.act==='clearTable'&&!amount(c.p,c.scheme))||
        (el.dataset.act==='trust'&&!$('#rp-consent',c.root)?.checked)
    }
    const download=$('#rp-download',c.root)
    if(download) download.disabled=waiting
  }
  function setup(c,message='',focus=false) {
    revoke(c)
    c.scheme=c.schemeField.value
    c.file=c.input.files[0]
    c.form.hidden=false
    c.preview.hidden=c.confirm.hidden=true
    c.root.classList.remove('rp-wide')
    $('#rp-rule',c.root).textContent=rule[c.scheme]
    c.actions.innerHTML=btn('clearTable','预览清除','','text danger')+btn('rankPreview','预览替换','eye','primary')
    controls(c)
    status(c,message||'选择文件后预览，确认保存才会生效。',!!message)
    if(focus) {
      c.scroll.scrollTop=0
      c.schemeField.focus({preventScroll:true})
    }
  }
  function open(trigger) {
    const p=state.project
    if(active||state.step!==4||!p?.selected_plan_id) return
    const dirty=changed(p,state.search)
    dialog('本地分区表',panel(p,state.search.scheme,dirty),'rp-modal')
    const c=active={p,anchor:anchor(p),dirty,trigger,root:$('dialog.rp-modal'),form:$('#rp-form'),
      scroll:$('#rp-scroll'),schemeField:$('#rank-type'),input:$('#csv'),preview:$('#rp-preview'),confirm:$('#rp-confirm'),
      actions:$('#rp-buttons'),status:$('#rp-status')}
    c.input.onchange=c.schemeField.onchange=()=>{if(!c.saving) setup(c)}
    setup(c)
  }
  function check(c) {
    if(current(c)&&(!c.view||Date.now()<c.until)) return true
    if(here(c)) setup(c,current(c)?'预览已过期，请重新预览。':'项目或条件已变化，请重新打开核对。',true)
    return false
  }
  function show(c,back=false) {
    c.confirm.replaceChildren()
    c.confirm.hidden=c.form.hidden=true
    c.preview.hidden=false
    c.root.classList.add('rp-wide')
    c.actions.innerHTML=btn('rankEdit','调整表格','back','outline')+btn('rankDecide','核对保存','next','primary')
    if(!back) {
      c.preview.innerHTML=impactHTML(c.p,c.view,c.dirty)
      $('#rp-filter',c.root).onchange=$('#rp-find',c.root).oninput=()=>draw(c)
      draw(c)
    }
    controls(c)
    status(c,'尚未保存。清单与保存均按整个项目处理。')
    c.scroll.scrollTop=back?c.offset:0
    c.preview.focus({preventScroll:true})
  }
  function decide(c) {
    if(!check(c)) return
    c.offset=c.scroll.scrollTop
    c.root.classList.remove('rp-wide')
    c.preview.hidden=true
    c.confirm.hidden=false
    c.confirm.innerHTML=confirmation(c.p,c.view,c.dirty)
    c.actions.innerHTML=btn('rankReturn','返回对照','back','outline')+btn('trust','确认'+name(c.view),'check','primary','disabled')
    const allow=$('#rp-consent',c.root),keep=$('#rp-keep',c.root)
    function choose() {
      allow.checked=false
      const n=c.view.summary.selected,count=keep?.checked?c.view.summary.retainable:0
      $('#rp-impact',c.root).textContent=n?`原勾选 ${n} 篇，将保留 ${count} 篇、移除 ${n-count} 篇勾选。`:'原来未勾选严格文献。'
      controls(c)
    }
    allow.onchange=()=>controls(c)
    if(keep) keep.onchange=choose
    choose()
    status(c,'关闭或返回会撤销本次确认。')
    c.scroll.scrollTop=0
    c.confirm.focus({preventScroll:true})
  }
  async function preview(c,action,op) {
    const start=Date.now()
    const text=action==='clear'?'':await readFile(c.file,24*1024**2)
    if(op!==c.pending||!check(c)) return
    const q={plan_id:c.p.selected_plan_id,updated_at:c.p.updated_at,scheme:c.scheme,action,text}
    const v=await api(endpoint('/rankings/preview'),q,false,op.signal)
    if(op!==c.pending||!check(c)) return
    if(!validImpact(c.p,q,v)) throw Error('对照结果与当前项目或表格不符，请重新打开项目核对。')
    c.query=q
    c.view=v
    c.pending=null
    c.until=start+v.expires_in*1000
    if(!check(c)) return
    c.timer=setTimeout(()=>{if(here(c)&&!c.saving) setup(c,'预览已过期，请重新预览。',true)},c.until-Date.now())
    show(c)
  }
  async function download(c,op) {
    const file=await api(endpoint('/rankings/download'),{...c.query,preview_id:c.view.preview_id},{attachment},op.signal)
    if(op!==c.pending||!check(c)) return
    let report
    try {report=JSON.parse(await file.text())} catch {throw Error('未取得有效的 JSON 核对清单。')}
    if(op!==c.pending||!check(c)) return
    if(!validReport(c.view,report)) throw Error('核对单与预览不符，已停止下载。')
    const url=URL.createObjectURL(file)
    try {downloadPath(url,attachment)} finally {setTimeout(()=>URL.revokeObjectURL(url),60000)}
    c.pending=null
    controls(c)
    status(c,'已发起全部核对单下载，尚未保存分区表。')
    $('#rp-download',c.root).focus({preventScroll:true})
  }
  async function apply(c,op) {
    const keep=$('#rp-keep',c.root)?.checked===true
    const body={...c.query,preview_id:c.view.preview_id,trusted:true,keep_selected:keep}
    c.saving=true
    clearTimeout(c.timer)
    await busy('正在核对并保存本地表…',async()=>{
      const p=await api(endpoint('/rankings/apply'),body,false,op.signal)
      if(op!==c.pending||!here(c)) return
      if(!current(c)||!validSaved(c.p,c.view,p,keep)) throw Error('无法核对保存结果。')
      updated(p,c.scheme)
    })
  }
  async function send(c,action) {
    if(c.pending||!check(c)) return
    const op=c.pending=new AbortController()
    controls(c)
    status(c,action==='download'?'正在复核清单…':action==='apply'?'正在保存…':'正在本机核对表格与题录…')
    try {
      if(action==='download') await download(c,op)
      else if(action==='apply') await apply(c,op)
      else await preview(c,action,op)
    } catch(e) {
      if(op!==c.pending||!here(c)) return
      c.saving=false
      const hint=action==='apply'?'请重新打开项目确认保存状态，勿重复提交。':
        e.httpStatus===409?'请核对项目是否已变化，再重新预览。':''
      setup(c,(e.message||'操作未完成。')+hint,true)
    }
  }
  const dispatch=(action,fn)=>button=>{
    const c=active
    if(!c||c.pending||!here(c)||!c.root.contains(button)||button.disabled||button.closest('[hidden]')||
       button.dataset.act!==action||!check(c)) return
    return fn(c,button)
  }
  const map={
    template:c=>template(c.scheme,false,downloadPath),
    templateExtra:c=>template(c.scheme,true,downloadPath),
    rankPreview:c=>send(c,'replace'),
    clearTable:c=>send(c,'clear'),
    rankPage:(c,b)=>draw(c,Number(b.dataset.i),true),
    rankMatches:c=>{
      $('#rp-filter',c.root).value='used'
      $('#rp-find',c.root).value=''
      draw(c,0,true)
    },
    rankDownload:c=>send(c,'download'),
    rankEdit:c=>setup(c,'',true),
    rankDecide:decide,
    rankReturn:c=>show(c,true),
    trust:c=>{if($('#rp-consent',c.root)?.checked) return send(c,'apply')}
  }
  return {
    get trigger(){return active?.trigger},
    destroy(){if(active) revoke(active);active=null},
    actions:{rankings:open,...Object.fromEntries(Object.entries(map).map(([action,fn])=>[action,dispatch(action,fn)]))}
  }
}
