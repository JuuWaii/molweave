import { dateOption, validDate, validDateOption } from './domestic-dates.js'
import { issnError, normalizeISSN, validJournalOption, journalOption } from './issn.js'
import { btn, esc, option, tool } from './ui.js'

export const lastPage=10
export const validPage=n=>Number.isInteger(n)&&n>=1&&n<=lastPage
export const pmcBlocked=d=>Number(d.page)>1&&d.sources.includes('europe_pmc')
// Never replay saved URLs, identifiers, tokens, or provider-specific request payloads.
export function savedSearch(row,plan,providers) {
  if(row?.kind!=='online'||!validJournalOption(row)||!validDateOption(row)||!plan||row.plan_id!==undefined&&row.plan_id!==plan||
    !validPage(row.page===undefined?1:row.page)||!Number.isInteger(row.limit)||row.limit<1||row.limit>50||
    !validDate(row.date_from)||!validDate(row.date_to)||row.date_from>row.date_to||
    !Array.isArray(row.sources)||!row.sources.length||row.sources.some(id=>typeof id!=='string'||!Object.hasOwn(providers,id))||
    row.sources.length!==new Set(row.sources).size||pmcBlocked(row)||!Array.isArray(row.terms)||
    !row.terms.length||row.terms.length>12||row.terms.some(s=>typeof s!=='string'||!s.trim()||/[\r\n]/.test(s)||[...s].length>96)) return null
  if(row.journal_issn!==undefined&&(!normalizeISSN(row.journal_issn)||issnError(row))) return null
  return {...dateOption(row),...journalOption(row),...(row.journal_issn?{journal_issn:normalizeISSN(row.journal_issn)}:{}),terms:[...row.terms],sources:[...row.sources],date_from:row.date_from,date_to:row.date_to,limit:row.limit,page:row.page??1}
}
export function pageControls(d) {
  return `<div class="online-pager row between wrap">
    <label for="query-page">检索页码</label>
    <div class="row">
      ${tool('queryPrev','上一检索页','back',d.page<=1?'disabled':'')}
      <select id="query-page">${Array.from({length:lastPage},(_,i)=>option(i+1,`第 ${i+1} 页`,d.page)).join('')}</select>
      ${tool('queryNext','下一检索页','next',d.page>=lastPage?'disabled':'')}
    </div>
  </div><div id="query-page-note" role="status"></div>`
}
export function pageHint(d,records=[]) {
  if(issnError(d)) return '<small>请先调整单刊条件，或清空 ISSN 后按普通来源检索。</small>'
  if(pmcBlocked(d)) return `<div class="pmc-warning">
    <strong>Europe PMC 在本工作台只支持第 1 页</strong>
    <p>当前保留全部已选来源。请返回第 1 页${d.sources.length>1?'，或明确移除 Europe PMC 后预览其余来源':'，或改选其他来源'}。</p>
    <div class="row wrap">${btn('queryFirst','回到第 1 页','back','text')}
      ${d.sources.length>1?btn('removePMC','移除 Europe PMC','','outline'):''}</div></div>`
  const same=records.some(r=>r.kind==='online'&&(r.page??1)===d.page&&r.date_from===d.date_from&&r.date_to===d.date_to&&
    validJournalOption(r)&&(r.openalex_journals_only??false)===(d.openalex_journals_only??false)&&
    validDateOption(r)&&(r.include_partial_dates??false)===(d.include_partial_dates??false)&&
    (r.journal_issn||null)===normalizeISSN(d.journal_issn)&&r.limit===Number(d.limit)&&Array.isArray(r.sources)&&r.sources.length===d.sources.length&&d.sources.every(s=>r.sources.includes(s))&&
    Array.isArray(r.terms)&&r.terms.join('\n')===d.text.trim())
  const note=d.sources.includes('europe_pmc')?'本工作台的 Europe PMC 仅支持第 1 页。':
    d.page===lastPage?'第 10 页为本工作台上限。':'只查询所选页，下一页可能为空或与本页重复。'
  return `<small>${note}每页单独预览和授权。</small>${same?
    `<small class="repeat-note">该条件的第 ${d.page} 页已有检索记录。再次授权将重新联网，已有题录会合并。</small>`:''}`
}

export function pageMatches(q,page,limit,url) {
  if(!validPage(page)||!Number.isInteger(limit)||limit<1||limit>50||!q.params||
    (q.page??1)!==page||q.limit!==undefined&&q.limit!==limit) return false
  const crossref=['crossref','cn_crossref'].includes(q.source)
  const alex=['openalex','cnjournals'].includes(q.source)
  if(q.source==='europe_pmc'&&page!==1) return false
  const keys={rows:crossref?limit:null,per_page:alex?limit:null,pageSize:crossref||alex?null:limit,
    offset:crossref&&page>1?(page-1)*limit:null,page:!crossref&&page>1?page:null}
  return Object.entries(keys).every(([key,value])=>{
    const params=url.searchParams.getAll(key)
    return value===null?!(key in q.params)&&!params.length:
      q.params[key]===value&&params.length===1&&params[0]===String(value)
  })
}
export function historyActions(i,settings,latest=false) {
  if(!settings) return ''
  const attrs=`data-i="${i}"`
  return `<div class="row wrap search-actions">
    ${latest?'':btn('repeatQuery','恢复条件','edit','text',attrs)}
    ${settings.page>1&&!latest?btn('previousQuery','上一检索页','back','text',attrs):''}
    ${settings.page<lastPage&&settings.sources.some(k=>k!=='europe_pmc')?
      btn('nextQuery',`尝试检索第 ${settings.page+1} 页`,'next','text',attrs):''}
  </div>`
}
export function pageStats(row) {
  const returned=row.return_id&&Number.isInteger(row.return_occurrences)?`保留 ${row.return_occurrences} 条 · `:Number.isInteger(row.returned)?`返回 ${row.returned} 条 · `:''
  return `${row.journal_issn?'ISSN '+esc(row.journal_issn)+' · ':''}${row.openalex_journals_only===true?'OpenAlex 期刊论文与综述 · ':''}检索第 ${esc(row.page??1)} 页 · ${returned}新增 ${esc(row.added??'—')} 篇`
}

export function resultHistory(p,providers) {
  const ids=new Set(),repeated=new Set(),list=[]
  for(const [index,r] of (p.search_history||[]).entries()) {
    if(typeof r?.return_id!=='string'||!/^[0-9a-f]{32}$/.test(r.return_id)) continue
    if(ids.has(r.return_id)) repeated.add(r.return_id)
    ids.add(r.return_id)
    if(!p.selected_plan_id||r.plan_id!==p.selected_plan_id||r.kind!=='online'||
      !Number.isSafeInteger(r.return_count)||r.return_count<0||!Number.isSafeInteger(r.return_occurrences)||r.return_count>r.return_occurrences||
      !Array.isArray(r.terms)||!r.terms.length||r.terms.some(t=>typeof t!=='string')||!Array.isArray(r.sources)||!r.sources.length||
      !r.sources.every(s=>Object.hasOwn(providers,s))) continue
    list.push({index,row:r})
  }
  return list.filter(x=>!repeated.has(x.row.return_id)).reverse()
}

export function returnControls(list,last) {
  const summary=btn('summaryOpen','多轮汇总','history','outline','aria-haspopup="dialog" title="查看新增与重合，逐条筛读或继续上次的决定"')
  if(!list.length) return last?`<div class="row wrap sr-launch">${summary}</div>`:''
  const top=list[0],attrs=`data-i="${top.index}" aria-haspopup="dialog"`
  return `<div class="row wrap sr-launch">
    ${btn('returnsOpen',top.row===last?'本次返回':'最近主题检索返回','book','outline',attrs)}
    ${btn('readingRound',top.row===last?'本轮题名分组':'最近一轮题名分组','','outline',attrs)}
    ${list.length>1?btn('returnsCompare','两次对照','swap','outline',attrs):'<small>再检索一次后，可对照两次返回。</small>'}
    ${summary}
    <small>返回记录按原词核对，题名分组可另填同义词。逐条筛读可用「多轮汇总」。</small>
  </div>`
}
