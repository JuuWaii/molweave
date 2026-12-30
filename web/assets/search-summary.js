// Read only the selected keyword-search receipts. Library links are for
// navigation, never a replacement for an original title, query or position.
import { $, $$, btn, esc, option } from './ui.js'
import { editable } from './curation.js'
import { providers, sourceName } from './discovery.js'
import { referenceLocation } from './evidence.js'
import { outcomes, returnLinks, states } from './search-returns.js'
import { resultHistory } from './search-pages.js'
import { decisionRow, screeningController, screeningFilter } from './screening-decisions.js'
import { screeningLibrary, updateLibraryEntry } from './screening-library.js'

const pageSize=8, maxRounds=12, filename='MolWeave-Search-Summary.zip'
export {pageSize}
export const upstream=s=>({cn_crossref:'crossref',cnjournals:'openalex',cn_doaj:'doaj'})[s]||s
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((v,i)=>v===b[i])
const text=s=>typeof s==='string'&&s.length<=4096
const fold=s=>s.normalize('NFKC').toLowerCase()
function check(ok) {if(!ok) throw Error('多轮汇总与当前选择不一致，请重新核对。')}

export function summaryQuery(project,ids) {
  const ordered=resultHistory(project,providers).reverse().map(e=>e.row.return_id)
  check(project.id&&project.updated_at&&Array.isArray(ids)&&ids.length>=2&&ids.length<=maxRounds)
  const return_ids=ordered.filter(id=>ids.includes(id))
  check(return_ids.length===ids.length)
  return {plan_id:project.selected_plan_id,updated_at:project.updated_at,return_ids}
}

// Count positions, normalized identifiers and distinct rounds separately.
// A provider can occur twice in one round through two different entry points.
function checkSources(groups,rounds,items,key) {
  const keys=new Set(rounds.flatMap(r=>r.providers.map(v=>v[key])))
  check(groups.length===keys.size)
  for(const g of groups) {
    check(keys.delete(g[key]))
    const matches=v=>v[key]===g[key]
    const entries=rounds.flatMap(r=>r.providers.filter(matches))
    const hits=items.filter(matches)
    const statuses={}
    for(const e of entries) statuses[e.status]=(statuses[e.status]||0)+1
    check(g.round_count===rounds.filter(r=>r.providers.some(matches)).length&&g.occurrences===hits.length&&
      g.doi_count===new Set(hits.map(o=>o.doi).filter(Boolean)).size&&g.uncertain===hits.filter(o=>!o.doi).length&&
      Object.keys(statuses).length===Object.keys(g.statuses).length&&Object.keys(statuses).every(s=>g.statuses[s]===statuses[s]))
    if(key==='source') check(g.upstream===upstream(g.source))
    else check(same([...g.sources].sort(),[...new Set(entries.map(v=>v.source))].sort()))
  }
}

export function verifiedSummary(p,request,d) {
  const ids=request.return_ids,expected=summaryQuery(p,ids)
  check(same(ids,expected.return_ids)&&expected.plan_id===request.plan_id&&expected.updated_at===request.updated_at&&
    d?.project_id===p.id&&d.plan_id===request.plan_id&&d.updated_at===request.updated_at&&same(d.return_ids,ids)&&
    text(d.preview_id)&&/^[\w-]{32}$/.test(d.preview_id)&&text(d.summary_sha256)&&/^[0-9a-f]{64}$/.test(d.summary_sha256)&&
    Number.isSafeInteger(d.expires_in)&&d.expires_in>0&&d.expires_in<=600&&
    [d.rounds,d.rows,d.sources,d.upstreams,d.warnings].every(Array.isArray)&&d.warnings.every(text)&&d.rounds.length===ids.length)
  const originals=resultHistory(p,providers).reverse().filter(e=>ids.includes(e.row.return_id))
  const budget=originals.reduce((n,e)=>n+e.row.return_occurrences,0)
  check(d.rows.length<=budget&&budget<=ids.length*Object.keys(providers).length*50)
  const linked=returnLinks(p)
  for(const [i,r] of d.rounds.entries()) {
    const {row:h,index}=originals[i]
    check(r.history_number===index+1&&r.return_id===h.return_id&&same(r.terms,h.terms)&&
      Number.isSafeInteger(r.page)&&Number.isSafeInteger(r.limit)&&Number.isSafeInteger(r.wait_seconds)&&
      ['time','date_from','date_to','page','limit'].every(k=>r[k]===h[k])&&
      r.journal_issn===(h.journal_issn||'')&&r.include_partial_dates===Boolean(h.include_partial_dates)&&
      r.openalex_journals_only===Boolean(h.openalex_journals_only)&&r.wait_seconds===(h.wait_seconds??10)&&
      r.occurrences===h.return_occurrences&&r.doi_count+r.uncertain===h.return_count&&
      Array.isArray(r.providers)&&same(r.providers.map(v=>v.source),h.sources))
    for(const v of r.providers) {
      const orig=h.providers.find(t=>t.source===v.source)
      check(v.upstream===upstream(v.source)&&Object.hasOwn(states,v.status)&&v.status===orig.status&&v.count===orig.count&&
        same(v.topics,h.queries?.find(t=>t.source===v.source)?.topics??h.terms))
    }
  }
  checkSummaryCounts(d,budget)
  return d.rows.map((r,i)=>{
    check(typeof r.curated==='boolean'&&typeof r.exportable==='boolean')
    return {...r,...linked(r),i}
  })
}

// Shared by project receipts and read-only received archives. This part
// checks the public data without ever looking up a local project record.
export function checkSummaryCounts(d,budget) {
  const rows=d.rows,rounds=new Map(d.rounds.map(r=>[r.history_number,r])),seen=new Set(),items=[]
  check(rounds.size===d.rounds.length)
  for(const r of rows) {
    check(Array.isArray(r.occurrences)&&r.occurrences.length>0&&items.length+r.occurrences.length<=budget&&
      typeof r.title_conflict==='boolean')
    if(r.identity==='doi') {
      check(text(r.doi)&&/^10\.\d{4,9}\/[-._;()/:a-z0-9+]+$/.test(r.doi)&&!seen.has(r.doi))
      seen.add(r.doi)
    } else check(r.identity==='uncertain'&&r.doi===''&&r.occurrences.length===1)
    const numbers=new Set()
    for(const o of r.occurrences) {
      const round=rounds.get(o.history_number)
      check(round?.providers.some(v=>v.source===o.source&&v.upstream===o.upstream)&&
        (o.position===null||Number.isSafeInteger(o.position)&&o.position>=1&&o.position<=round.limit)&&
        text(o.title)&&text(o.journal)&&text(o.date)&&Number.isSafeInteger(o.year)&&
        ['partial_date','metadata_incomplete','metadata_conflict'].every(k=>typeof o[k]==='boolean'))
      numbers.add(o.history_number)
      items.push({...o,doi:r.doi})
    }
    check(r.round_count===numbers.size&&same(r.history_numbers,[...numbers].sort((a,b)=>a-b))&&
      r.title_conflict===(new Set(r.occurrences.map(o=>o.title).filter(Boolean)).size>1))
  }
  const count=fn=>rows.filter(fn).length,unique=count(r=>r.doi&&r.round_count===1)
  const counts={round_count:rounds.size,occurrences:budget,doi_count:seen.size,unique_dois:unique,shared_dois:seen.size-unique,
    all_dois:count(r=>r.round_count===rounds.size),uncertain:rows.length-seen.size,title_conflicts:count(r=>r.title_conflict)}
  check(items.length===budget&&Object.keys(counts).every(k=>counts[k]===d.counts[k]))
  let cumulative=0
  for(const [n,r] of rounds) {
    const hits=items.filter(o=>o.history_number===n)
    const first=count(row=>row.doi&&row.history_numbers[0]===n)
    cumulative+=first
    check(r.occurrences===hits.length&&r.new_dois===first&&r.cumulative_dois===cumulative&&
      r.unique_dois===count(row=>row.doi&&row.round_count===1&&row.history_numbers[0]===n)&&
      r.doi_count===count(row=>row.doi&&row.history_numbers.includes(n))&&r.uncertain===hits.filter(o=>!o.doi).length)
    for(const v of r.providers) {
      const list=hits.filter(o=>o.source===v.source)
      check(v.count===list.length&&v.doi_count===new Set(list.map(o=>o.doi).filter(Boolean)).size&&
        v.uncertain===list.filter(o=>!o.doi).length)
    }
  }
  checkSources(d.sources,d.rounds,items,'source')
  checkSources(d.upstreams,d.rounds,items,'upstream')
}

export function summaryFilter(rows,n,{group='all',source='',round=0,query=''}={}) {
  const q=fold(query.trim()),number=Number(round)
  const matches={all:()=>true,unique:r=>r.doi&&r.round_count===1,shared:r=>r.round_count>1,
    every:r=>r.round_count===n,uncertain:r=>!r.doi,variant:r=>r.title_conflict,
    first:r=>r.doi&&r.history_numbers[0]===number}
  // All three conditions must match the same occurrence, not three title variants.
  return rows.filter(r=>matches[group](r)&&r.occurrences.some(o=>(!number||o.history_number===number)&&
    (!source||o.source===source)&&(!q||r.doi.includes(q)||fold(o.title).includes(q))))
}

const numbers=list=>list.map(n=>'#'+n).join('、')
const formatTime=t=>Number.isFinite(Date.parse(t))?new Date(t).toLocaleString('zh-CN'):'时间未记'
const terms=r=>r.terms.map(esc).join(' · ')
const scope=r=>[esc(r.date_from)+' 至 '+esc(r.date_to),'第 '+esc(r.page)+' 页','每路最多 '+esc(r.limit)+' 条',
  r.journal_issn&&'ISSN '+esc(r.journal_issn),r.include_partial_dates&&'含日期待核',r.openalex_journals_only&&'OpenAlex 限期刊'].filter(Boolean).join(' · ')
const focus=el=>{el.focus({preventScroll:true});el.scrollIntoView({block:'start'})}

export function pager(count,page,action='ssPage') {
  const pages=Math.ceil(count/pageSize)
  if(pages<2) return ''
  return `<div class="row">${btn(action,'上一页','back','text',`data-step="-1" ${page?'':'disabled'}`)}
    <small>${page+1} / ${pages}</small>${btn(action,'下一页','next','text',`data-step="1" ${page===pages-1?'disabled':''}`)}</div>`
}
function updateChoice(c) {
  const n=c.picked.size
  const order=c.entries.filter(e=>c.picked.has(e.row.return_id)).reverse().map(e=>e.index+1)
  $('#ss-count').textContent=`已选 ${n} / ${maxRounds} 轮${n?' · '+numbers(order):''}${n===maxRounds?'，要更换请先取消一轮':''}`
  $('[data-act=ssPreview]').disabled=n<2||n>maxRounds
  $('[data-act=ssClearRounds]').disabled=!n
  for(const el of $$('[data-ss-round]',c.root)) {
    el.checked=c.picked.has(c.project.search_history[el.dataset.ssRound].return_id)
    el.disabled=c.entries.length<2||!el.checked&&n>=maxRounds
  }
}
function showChoices(c) {
  const query=fold($('#ss-history').value.trim())
  const list=c.entries.filter(({row:r,index})=>!query||fold(['#'+(index+1),...r.terms,...r.sources.map(sourceName),
    r.journal_issn,r.date_from,r.date_to].join(' ')).includes(query))
  const start=c.page*pageSize
  $('#ss-range').innerHTML=`<small role="status">${list.length} 轮可见 · 最近在前</small>${pager(list.length,c.page)}`
  $('#ss-list').innerHTML=list.slice(start,start+pageSize).map(({index,row:r})=>`
    <label class="ss-entry"><input type="checkbox" data-ss-round="${index}">
      <span><span class="row between wrap"><span><b>#${index+1}</b>　${terms(r)}</span>
      <small>${formatTime(r.time)}</small></span>
      <small>${scope(r)}</small><span class="sr-outcomes">${outcomes(r)}</span></span></label>`).join('')||
      '<small>没有匹配的检索，请清空筛选或检查下方说明。</small>'
  updateChoice(c)
}
function pick(c,message='') {
  const n=c.entries.length,valid=new Set(c.entries.map(e=>e.index))
  const ignored=c.project.search_history.flatMap((r,i)=>valid.has(i)?[]:[`#${i+1} · ${
    r.kind!=='online'?'导入、补录或其他非主题记录':r.plan_id&&r.plan_id!==c.plan?'其他方案':'旧版或没有唯一可核的返回清单'}`])
  c.root.innerHTML=`${message?`<p role="alert" class="sr-issue" tabindex="-1">${esc(message)}</p>`:''}
    <div><strong>哪轮检索带来了新线索？</strong>
    <p>选 2–12 轮。本机按原记录编号从早到晚核对所选页，不联网、不改书目。重选同一组轮次可继续本机筛读。</p>
    ${n<2?`<p class="sr-issue">当前只有 ${n} 轮可核。请返回检索文章，核对公开词后另行授权。不同词序、下一页或单路补查都可单独成轮。</p>`:''}</div>
    <div class="row between wrap ss-select"><input type="search" id="ss-history" autocomplete="off" maxlength="200" aria-label="筛选检索记录" placeholder="原编号、检索词、入口或 ISSN">
      ${n>=2?btn('ssLatest',n>maxRounds?'改选最近 12 轮（不限筛选）':'全选 '+n+' 轮（不限筛选）','','outline','title="按全部可核记录选择，不限当前筛选"'):''}
      ${btn('ssClearRounds','清空选择','','text')}</div>
    <div id="ss-range" class="row between wrap"></div><div id="ss-list"></div>
    ${ignored.length?`<details><summary>另有 ${ignored.length} 条不可选</summary>
      <p>只使用当前方案当时保存的逐次返回。不能从现有文库反推旧清单。</p>${ignored.map(t=>`<small>${t}</small>`).join('')}</details>`:''}
    <div class="ss-dock"><small id="ss-count" role="status"></small>${btn('ssPreview','汇总所选轮次','next','primary')}</div>`
  $('#ss-history').value=c.historyQuery
  c.page=c.historyPage
  showChoices(c)
  const entry=$('[role=alert]',c.root)||$('#ss-history')
  entry.focus({preventScroll:true})
  c.root.closest('dialog').scrollTop=0
}

export function byRound(r,firstAction='ssFirst') {
  const n=r.history_number
  const issues=[...new Set(r.providers.filter(v=>!['ok','empty'].includes(v.status)).map(v=>states[v.status]))]
  const first=r.new_dois?btn(firstAction,'+'+r.new_dois,'','text',`data-n="${n}" aria-label="筛选第 ${n} 轮首见的 ${r.new_dois} 个 DOI"`):'0'
  const nums=[r.occurrences,r.doi_count,first,r.cumulative_dois,r.unique_dois,r.uncertain]
  return `<div class="ss-round">
    <details><summary><span><b>#${n}</b>　${esc(r.terms[0])} · 第 ${r.page} 页${issues.length?`<span class="sr-issue"> · ${issues.join('、')}</span>`:!r.occurrences?' · 本页空':''}
      <small>${r.providers.map(v=>esc(sourceName(v.source))).join('、')}</small></span></summary>
      <p>${terms(r)}</p><small>${formatTime(r.time)} · ${scope(r)} · 等待 ${r.wait_seconds} 秒</small>
      ${r.providers.map(v=>`<small><b>${esc(sourceName(v.source))}</b> · ${states[v.status]} · 保留 ${v.count} 个位置，${v.doi_count} 个 DOI，${v.uncertain} 次无 DOI<br>${v.topics.map(esc).join(' · ')||'按期刊范围，无主题词'}</small>`).join('')}
    </details>
    ${nums.map((v,i)=>`<span><small>${['保留位置','本轮 DOI','首见','累计','独有','无 DOI'][i]}</small>${v}</span>`).join('')}
  </div>`
}
export function bySource(g) {
  const status=Object.entries(g.statuses).map(([key,n])=>states[key]+' '+n+' 次').join(' · ')
  return `<div class="ss-source"><strong>${esc(sourceName(g.source||g.upstream))}</strong>
    <span>${g.round_count} 轮 · ${g.occurrences} 个位置 · ${g.doi_count} 个 DOI · ${g.uncertain} 次无 DOI</span>
    <small>${status}</small></div>`
}
function resultHeader(d) {
  const m=d.counts,issues=d.rounds.filter(r=>r.providers.some(v=>!['ok','empty'].includes(v.status))).map(r=>r.history_number)
  return `<div class="row between wrap">
    <strong tabindex="-1" id="ss-head">${m.round_count} 轮 · 保留 ${m.occurrences} 个位置</strong>
    <div class="row wrap">${d.rows.length?btn('sdOpen','本机筛读','book','primary','aria-expanded="false" aria-controls="sd-panel"')+btn('ssJump','查看 '+d.rows.length+' 行','down','text'):''}${btn('ssBack','重新选轮次','back','outline')}</div></div>
    <div class="ss-metrics">${[[m.doi_count,'不同 DOI'],[m.unique_dois,'单轮独有'],[m.shared_dois,'多轮出现'],[m.all_dois,'每轮都有'],[m.uncertain,'无 DOI 待核']].map(([n,label])=>`<span><b>${n}</b> ${label}</span>`).join('')}</div>
    ${issues.length?`<small class="sr-issue">${numbers(issues)} 有入口需要复查。请展开原编号查看，超时、失败或未请求均不能当作未命中。</small>`:''}
    <div><small>按原编号阅读。首见相对所选较早轮次，不代表新入库。独有只在该轮出现。点首见的 + 数字可看新增线索。</small></div>
    <div class="ss-rounds">${d.rounds.map(r=>byRound(r)).join('')}</div>
    <details id="ss-sources"><summary>按来源核对 · ${d.sources.length} 个入口 / ${d.upstreams.length} 个上游</summary>
      <p>国内和通用入口可能共用同一上游。状态按入口次数计，轮数和 DOI 在各自范围内去重，不可直接相加。</p>
      ${d.sources.map(bySource).join('')}<b>按上游去重</b>${d.upstreams.map(bySource).join('')}
      <p>只统计所选检索页的保留位置，不能说明全库覆盖。仅按规范 DOI 汇合同一论文，无 DOI 每次独列。题名差异需回原刊核实。</p>
      ${d.warnings.map(t=>`<small>${esc(t)}</small>`).join('')}</details>
    <details id="ss-export"><summary>下载汇总 ZIP · 全部 ${m.round_count} 轮</summary>
      <p>CSV、JSON、说明与校验清单。包含所选 ${m.round_count} 轮的公开查询条件及 ${m.occurrences} 个保留位置，不受列表筛选或书目勾选影响。不含本机筛读决定、项目身份、私注或凭据。分享前请检查检索词。</p>
      <small>这是检索记录。需要 EndNote 请到一般文库保存所选普通书目，再下载 ENW 或 RIS。</small>
      <div class="row between wrap"><label class="check"><input id="ss-consent" type="checkbox">确认导出这些轮次的全部公开词与题录</label>
        ${btn('ssDownload','下载汇总 ZIP','download','primary','disabled')}</div>
      <div id="ss-progress" role="status"></div></details>`
}

function filters(d) {
  const m=d.counts,groups={all:'全部 '+d.rows.length,unique:'单轮独有 '+m.unique_dois,shared:'多轮出现 '+m.shared_dois,
    every:'每轮都有 '+m.all_dois,uncertain:'无 DOI '+m.uncertain,variant:'题名有别 '+m.title_conflicts}
  return `<section id="sd-panel" aria-label="本机筛读" hidden></section>
    <div id="ss-controls" class="sr-controls">
    <div class="row wrap" role="group" aria-label="按完整选集分类">
      ${Object.entries(groups).map(([key,label])=>btn('ssGroup',label,'','outline',`data-group="${key}" aria-pressed="${key==='all'}"`)).join('')}</div>
    <div class="row wrap">
      <input id="ss-find" aria-label="查原题名或 DOI" type="search" maxlength="300" autocomplete="off" placeholder="查原题名或 DOI">
      <select id="ss-round" aria-label="按原编号筛选">${option('','全部轮次','')}${d.rounds.map(r=>option(String(r.history_number),'#'+r.history_number+' '+r.terms[0])).join('')}</select>
      <select id="ss-source" aria-label="按检索入口筛选">${option('','全部入口','')}${d.sources.map(v=>option(v.source,sourceName(v.source))).join('')}</select>
      ${btn('ssReset','重置筛选','reset','text')}
    </div></div>
    <div id="ss-range" class="row between wrap"></div><div id="ss-list"></div>
    <div id="ss-next" class="row end"></div>
    <div id="ss-dock" class="ss-dock" hidden>
      <small role="status"></small><div class="row wrap">${btn('ssDiscard','取消暂选','','text')}${btn('ssAdd','加入书目草稿','plus','primary')}</div>
    </div>`
}

const issues=o=>[o.metadata_incomplete&&'题录不全',o.metadata_conflict&&'元数据冲突',o.partial_date&&'日期边界待核'].filter(Boolean)
export function historyItem(o) {
  const warning=issues(o)
  return `<div><b>#${o.history_number} · ${esc(sourceName(o.source))} · ${o.position===null?'未记录页内位置':'页内位置 '+o.position}</b>
    <p>${esc(o.title||'未提供题名')}</p>
    <small>${esc(o.journal||'刊名待核')} · ${esc(o.date||'日期待核')}</small>
    ${warning.length?`<small class="sr-issue">${warning.join(' · ')}</small>`:''}</div>`
}
export function summaryRow(r,checked,filter,screen) {
  const {ref,book,i,occurrences:list}=r
  const q=fold(filter.query.trim())
  const sample=list.find(o=>(!filter.round||o.history_number===filter.round)&&(!filter.source||o.source===filter.source)&&
    (!q||r.doi.includes(q)||fold(o.title).includes(q)))||list[0]
  const note=!book?'无唯一文库对应项':!r.exportable?'当前不可导出':checked.has(book.id)?'一般文库已勾选':''
  const warning=[r.title_conflict&&'题名有别',...new Set(list.flatMap(issues))].filter(Boolean)
  const attrs=`data-i="${i}"`
  const bookText=book&&(r.curated||book.title!==sample.title)
  return `<article class="sr-item" data-ss-i="${i}">
    <div class="sr-title"><small class="ss-rowno">汇总行 ${i+1}</small><span class="badge ${r.doi?'neutral':'amber'}">${r.doi?r.round_count===1?'单轮独有':r.round_count+' 轮出现':'无 DOI 待核'}</span>
      <strong id="ss-title-${i}">${esc(sample.title||'题名待核')}</strong></div>
    <small>${esc(sample.journal||'刊名待核')} · ${esc(sample.date||'日期待核')} · ${r.doi?'DOI '+esc(r.doi):'单独计一次，不凭题名合并'}</small>
    <small><b>${numbers(r.history_numbers)}</b>　${[...new Set(list.map(o=>sourceName(o.source)))].map(esc).join('、')}
      ${warning.length?`<span class="sr-issue"> · ${warning.join(' · ')}</span>`:''}</small>
    ${bookText?`<small class="sr-current">${r.curated?'普通书目采用校补副本':'当前文库题名'}　${esc(book.title)} · ${esc(book.doi||'无 DOI')}</small>`:''}
    ${decisionRow(screen,i)}
    <div class="sr-line">
      <details><summary>命中历史（${list.length} 个位置）</summary>${list.map(historyItem).join('')}
       ${book?`<div><b>当前一般文库${r.curated?' · 校补副本':''}</b><p>${esc(book.title)}</p>
         <small>${esc(book.authors?.join('、')||'作者待核')} · ${esc(book.journal)} · ${esc(book.date||book.year)}</small></div>`:''}
      </details>
      <div class="row wrap">
        ${ref?btn('ssLocate','查看题录','book','text',attrs):''}
        ${!r.exportable&&!r.curated&&editable(ref)?btn('ssCorrect','校补题录','edit','text',attrs):''}
        ${note?`<small>${note}</small>`:`<label class="check"><input type="checkbox" data-ss-book="${i}" aria-describedby="ss-title-${i}"><span>选入普通书目</span></label>`}
      </div>
    </div></article>`
}

function dock(c) {
  updateLibraryEntry(c)
  const n=c.pending.size
  for(const b of $$('[data-act=ssLocate],[data-act=ssCorrect],[data-act=ssBack]',c.root)) b.disabled=!!n
  $('#ss-dock').hidden=!n
  $('#ss-dock small').textContent=`跨页暂选 ${n} 篇，按当前书目去重。关闭、过期或预览失效即取消暂选，加入后请核对并保存。`
  for(const el of $$('[data-ss-book]',c.root)) {
    const row=c.rows[el.dataset.ssBook],index=c.pending.get(row.book.id)
    el.checked=index===row.i
    el.disabled=index!==undefined&&!el.checked
    el.nextElementSibling.textContent=el.disabled?'同一书目已从汇总行 '+(index+1)+' 暂选':'选入普通书目'
  }
}
const filtersInUse=c=>({group:c.group,source:$('#ss-source').value,round:Number($('#ss-round').value),query:$('#ss-find').value})
function visible(c,f=filtersInUse(c)) {
  return screeningFilter(summaryFilter(c.rows,c.data.rounds.length,f),c.screen)
}
function draw(c,jump=false) {
  const f=filtersInUse(c),rows=visible(c,f)
  c.page=Math.max(0,Math.min(c.page,Math.ceil(rows.length/pageSize)-1))
  const start=c.page*pageSize
  const buttons=pager(rows.length,c.page)
  for(const b of $$('[data-act=ssGroup]',c.root)) b.setAttribute('aria-pressed',String(b.dataset.group===f.group))
  $('#ss-range').innerHTML=`<small role="status">${f.group==='first'?'#'+f.round+' 首见 · ':''}当前筛选 ${rows.length} 行 / 全部 ${c.rows.length} 行 · 命中历史含所选各轮</small>${buttons}`
  $('#ss-next').innerHTML=buttons
  const expanded=c.screen?.view&&new Set($$('#ss-list .sr-item details[open]').map(el=>el.closest('.sr-item').dataset.ssI))
  $('#ss-list').innerHTML=rows.slice(start,start+pageSize).map(r=>summaryRow(r,c.checked,f,c.screen)).join('')||
    '<p>没有同时满足条件的位置。请调整或重置筛选。</p>'
  if(expanded?.size) for(const el of $$('#ss-list .sr-item',c.root)) if(expanded.has(el.dataset.ssI)) $('details',el).open=true
  dock(c)
  if(jump) focus($('#ss-find'))
}
function results(c) {
  c.page=0
  c.group='all'
  c.root.innerHTML=`${resultHeader(c.data)}
    <small>本机预览有效 ${Math.floor(c.data.expires_in/60)} 分钟。命中不证明方法适用、SCIE 或分区。严格引用与普通书目须分别核实。</small>
    ${c.rows.length?filters(c.data):'<p>所选轮次没有保留题录。请查看各入口状态后重新选轮次，或返回检索记录调整条件。</p>'}`
  if(c.rows.length) draw(c)
  focus($('#ss-head'))
}
function failure(error) {
  if(error.httpStatus===413) return '汇总超出上限，请减少轮次后重试。'
  if(error.httpStatus===422) return '无法核对所选记录。请改选有清单的轮次，重新汇总。'
  if(error.httpStatus===409&&error.message.includes('超过')) return '汇总超出本机容量限制，请减少轮次后重试。'
  if(error.httpStatus===409) return '预览已失效或清单无法安全分享。请重新汇总或改选轮次。若项目已变，请保存草稿后重开项目。'
  return '未取得与本次选择一致的汇总。请确认本机工作台可用后重试，必要时重开项目。'
}

export function summaryController({state,api,endpoint,dialog,downloadPath,render,review,correct}) {
  let active
  const screening=screeningController({current:()=>active,valid,api,endpoint,downloadPath,draw,visible,pageSize})
  const library=screeningLibrary({current:()=>active,valid,draft:()=>state.search.library.ids,api,review,locate,pager,historyItem,
    fail(c,note){library.reset(c);screening.finish(c,note,true)}})
  const current=c=>c===active&&c?.root.isConnected&&state.step===4&&state.project===c.project&&
    c.project.id===c.pid&&c.project.updated_at===c.revision&&c.project.selected_plan_id===c.plan
  function reset(c) {
    library.reset(c)
    screening.reset(c)
    clearTimeout(c.timer)
    c.op?.abort()
    c.op=null
    if(c.data&&!c.used) api(c.path+'/revoke',{preview_id:c.data.preview_id}).catch(()=>{})
    c.data=c.rows=null
    c.pending.clear()
  }
  function destroy() {
    if(active) reset(active)
    active=null
  }
  function back(c,msg) {
    const note=c.pending.size?' 暂选已取消，原书目草稿未变。':''
    const save=c.screen?.op&&c.screen.write?' 本次保存未确认，请重新汇总并打开筛读核对。':
      c.screen?.edit?' 本次编辑未保存，重选同一批轮次可查看已保存的决定。':''
    reset(c)
    pick(c,(msg||'')+note+save)
  }
  function valid(c) {
    if(!current(c)) {
      if(active===c&&c?.root.isConnected) {
        reset(c)
        c.root.innerHTML='<p role="alert">项目或方案已变，请关闭后重新打开多轮汇总。</p>'
      }
      return false
    }
    if(c.data&&(Date.now()>=c.due||performance.now()>=c.until)) {
      back(c,'预览已过期，请重新汇总。')
      return false
    }
    return true
  }
  async function preview(c) {
    const request=summaryQuery(c.project,[...c.picked]),op=c.op=new AbortController()
    c.historyPage=c.page
    c.root.innerHTML=`<p role="status">正在本机核对 ${c.picked.size} 轮返回…</p>${btn('ssCancel','取消等待','','outline')}`
    focus($('[data-act=ssCancel]'))
    try {
      const data=await api(c.path+'/preview',request,false,op.signal)
      if(c.op!==op||!valid(c)) return
      c.rows=verifiedSummary(c.project,request,data)
      c.request=request
      c.data=data
      c.used=false
      const ttl=data.expires_in*1000
      c.due=Date.now()+ttl
      c.until=performance.now()+ttl
      c.timer=setTimeout(()=>{if(c.data===data&&current(c)) back(c,'预览已过期，请重新汇总。')},ttl)
      results(c)
      c.op=null
    } catch(e) {
      if(c.op===op&&current(c)) back(c,failure(e))
    }
  }
  async function download(c) {
    const consent=$('#ss-consent')
    if(!consent.checked||c.used) return
    const data=c.data,op=c.op=new AbortController()
    const held=$$('button:enabled,input:enabled,select:enabled',c.root)
    for(const el of held) el.disabled=true
    $('#ss-progress').innerHTML=`正在复核完整选集… ${btn('ssCancel','取消等待','','text')}`
    focus($('[data-act=ssCancel]'))
    try {
      check(same(summaryQuery(c.project,[...c.picked]).return_ids,c.request.return_ids))
      const body={...c.request,preview_id:data.preview_id,summary_sha256:data.summary_sha256,confirm_public:true}
      const file=await api(c.path+'/download',body,{attachment:filename},op.signal)
      if(c.op!==op||!valid(c)) return
      check(file instanceof Blob&&file.size>22&&await file.slice(0,4).text()==='PK\u0003\u0004')
      if(c.op!==op||!valid(c)) return
      const url=URL.createObjectURL(file)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      downloadPath(url,filename)
      c.used=true
      c.op=null
      for(const el of held) el.disabled=false
      if(c.rows.length) draw(c)
      $('#ss-export').innerHTML='<summary>已请求下载完整汇总 · 如需再次下载，请重新选轮次并汇总</summary>'
      focus($('#ss-export summary'))
    } catch(e) {
      if(c.op===op&&current(c)) back(c,failure(e))
    }
  }
  function input(c,el) {
    if(!valid(c)||c.op||!el.isConnected||library.input(c,el)||screening.input(c,el)) return
    if(!c.data) {
      if(el.id==='ss-history') {
        c.historyQuery=el.value
        c.page=0
        showChoices(c)
      } else if(el.dataset.ssRound!==undefined) {
        const id=c.project.search_history[el.dataset.ssRound].return_id
        if(el.checked&&c.picked.size<maxRounds) c.picked.add(id)
        else c.picked.delete(id)
        updateChoice(c)
      }
      return
    }
    if(el.id==='ss-consent') {
      $('[data-act=ssDownload]').disabled=!el.checked||c.used
    } else if(el.dataset.ssBook!==undefined) {
      const r=c.rows[el.dataset.ssBook]
      if(!r?.exportable||c.checked.has(r.book.id)) return
      if(el.checked) c.pending.set(r.book.id,r.i)
      else c.pending.delete(r.book.id)
      dock(c)
    } else if(['ss-source','ss-round','ss-find'].includes(el.id)) {
      screening.setFilter(c)
      if(el.id==='ss-round'&&c.group==='first') c.group='all'
      c.page=0
      draw(c)
    }
  }
  function open(trigger) {
    if(active||state.step!==4||!trigger.isConnected||$('dialog').open||!state.project?.selected_plan_id) return
    const project=state.project,entries=resultHistory(project,providers)
    dialog('多轮汇总','<div id="ss-root"></div>','returns-modal summary-modal')
    const c=active={project,trigger,entries,pid:project.id,plan:project.selected_plan_id,revision:project.updated_at,
      path:endpoint('/literature/summary'),root:$('#ss-root'),historyQuery:'',historyPage:0,picked:new Set(),
      checked:new Set(state.search.library.ids),pending:new Map()}
    c.root.oninput=e=>{if(e.target.type==='search'&&!e.isComposing) input(c,e.target)}
    c.root.oncompositionend=e=>input(c,e.target)
    c.root.onchange=e=>{if(e.target.type!=='search') input(c,e.target)}
    pick(c)
  }
  const action=(when,fn)=>b=>{
    const c=active
    if(!c?.root.contains(b)||!valid(c)||c.transfer||screening.blocked(c)) return
    if((c.op?'busy':c.data?'rows':'pick')!==when&&!(when==='page'&&!c.op)) return
    return fn(c,b)
  }
  function select(c,n) {
    c.picked=new Set(c.entries.slice(0,n).map(e=>e.row.return_id))
    c.historyQuery=$('#ss-history').value=''
    c.page=0
    showChoices(c)
  }
  function locate(c,index,correction) {
    const row=c.rows[index],ref=row?.ref
    if(c.pending.size||!ref) return
    if(correction) {
      if(!row.curated&&!row.exportable&&editable(ref)) correct(c.project.literature.indexOf(ref),c.trigger)
      return
    }
    const target=referenceLocation(c.project,state.search,ref)
    check(target)
    Object.assign(state.search,target)
    render(true)
    const card=$(`[data-reference="${c.project.literature.indexOf(ref)}"]`)
    if(card) {
      card.tabIndex=-1
      focus(card)
    }
  }
  const actions={
    ...screening.actions,...library.actions,
    summaryOpen:open,
    ssLatest:action('pick',c=>select(c,maxRounds)),
    ssClearRounds:action('pick',c=>select(c,0)),
    ssPreview:action('pick',preview),
    ssCancel:action('busy',c=>back(c,'已停止等待。原轮次选择保留，请重新汇总。')),
    ssBack:action('rows',c=>{if(!c.pending.size) back(c)}),
    ssPage:action('page',(c,b)=>{
      c.page+=Number(b.dataset.step)
      if(c.data) {screening.setFilter(c);draw(c,true)}
      else {showChoices(c);focus($('#ss-history'))}
    }),
    ssDownload:action('rows',download),
    ssGroup:action('rows',(c,b)=>{screening.setFilter(c);c.group=b.dataset.group;c.page=0;draw(c)}),
    ssReset:action('rows',c=>{
      screening.setFilter(c,'all')
      c.group='all'
      c.page=0
      $('#ss-find').value=$('#ss-source').value=$('#ss-round').value=''
      draw(c,true)
    }),
    ssJump:action('rows',()=>focus($('#ss-find'))),
    ssFirst:action('rows',(c,b)=>{
      screening.setFilter(c,'all')
      c.group='first'
      c.page=0
      $('#ss-find').value=$('#ss-source').value=''
      $('#ss-round').value=b.dataset.n
      draw(c,true)
    }),
    ssDiscard:action('rows',c=>{c.pending.clear();dock(c);focus($('#ss-find'))}),
    ssAdd:action('rows',c=>{
      if(!c.pending.size) return
      const eligible=new Set(c.rows.filter(r=>r.exportable).map(r=>r.book.id))
      const ids=[...c.pending.keys()]
      check(ids.every(id=>eligible.has(id)&&!c.checked.has(id)))
      review(ids)
    }),
    ssCorrect:action('rows',(c,b)=>locate(c,b.dataset.i,true)),
    ssLocate:action('rows',(c,b)=>locate(c,b.dataset.i,false))
  }
  return {actions,destroy,back:()=>active?.transfer?library.back(active):screening.back(active),get trigger(){return active?.trigger}}
}
