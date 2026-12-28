// Local article search only. No request URLs, credentials or consent are ever
// copied out of history. The service rebuilds the original query before editing.
import { $, btn, esc, option } from './ui.js'
import { savedSearch } from './search-pages.js'
import { domesticSources } from './domestic-dates.js'
import { localRetry } from './openalex.js'

export function validWait(data) {
  return data.wait_seconds===undefined||data.wait_seconds===10||
    data.wait_seconds===30&&Array.isArray(data.sources)&&data.sources.length===1
}
export function waitOption(data) {
  if(!validWait(data)) throw Error('延长至 30 秒仅限本次查询一个来源。')
  return data.wait_seconds===30?{wait_seconds:30}:{}
}
export function articleWait(seconds) {
  return `<div class="article-wait">
    <label for="article-wait">本次查文章</label>
    <select id="article-wait" aria-describedby="article-wait-note">
      ${option(10,'通常 · 10 秒',seconds)}${option(30,'慢连接 · 30 秒',seconds)}
    </select>
    <small id="article-wait-note" role="status"></small>
  </div>`
}
export function syncWait(d,cleared=false) {
  const select=$('#article-wait'),multi=d.sources.length!==1
  select.disabled=multi
  if(multi) select.value='10'
  const message=multi?'每路最多 10 秒。只选一个来源可延长。':
    select.value==='30'?'仅本次延长本机等待，不增加请求，也不解除限流。':'总等待最多 10 秒，单次连接或读取最多 8 秒。'
  $('#article-wait-note').textContent=(cleared?'已取消延长。':'')+message
}
export const waitNotice=v=>v.wait_seconds===30?
  '本次仅请求一次，等待上限 30 秒，包含排队、连接和读取。':
  '每个来源最多等待 10 秒，超时不重试。'

const names={ok:'已返回',partial:'部分可用',empty:'本页无可用记录',timeout:'超时',
  rate_limited:'限流',auth_error:'访问被拒',error:'请求失败',skipped:'未请求'}
const count=n=>Number.isSafeInteger(n)&&n>=0
const rowsOf=row=>Array.isArray(row?.providers)?row.providers:[]
const provider=(row,source)=>{
  const matching=rowsOf(row).filter(p=>p?.source===source)
  return matching.length===1?matching[0]:{}
}
export const paused=row=>row?.kind==='online'&&rowsOf(row).some(p=>['rate_limited','auth_error','skipped'].includes(p?.status))
function note(p) {
  const status=p.status
  if(status==='rate_limited') {
    const time=localRetry(p.retry_at)
    return time?'最早可重试时间 '+time:'请等待上游解除限流。'
  }
  if(status==='auth_error') return '请先核对访问权限。'
  if(status==='skipped') return p.reason==='local_timeout'?'本机排队超时，未发送。':'同一上游已暂停，请先查看来源详情。'
  const details=[]
  for(const [key,label] of [['imprecise_dates','日期不完整'],['incomplete_records','题录不全']])
    if(count(p[key])&&p[key]>0&&p[key]<=p.count) details.push(label+' '+p[key])
  return details.join(' · ')
}
function sourceLabel(p) {
  const label=Object.hasOwn(names,p.status)?names[p.status]:'状态未记录'
  if(p.status==='skipped'||!count(p.count)||!p.count&&p.status!=='ok'&&p.status!=='partial') return label
  return label+' '+p.count+' 条'
}
function nextSteps(rows) {
  if(rows.some(p=>p.status==='rate_limited'||p.status==='auth_error')) return '请先核实限流或访问权限。'
  if(rows.some(p=>p.status==='timeout'||p.reason==='local_timeout')) return '超时可单独带入，按需选 30 秒。'
  if(rows.some(p=>p.status==='empty')) return '本页无结果时，可调整首行通用名或核对日期。'
  if(rows.some(p=>p.status==='error')) return '请先查看来源详情，检查检索条件。'
  return ''
}
function hasQuery(row,source) {
  return Boolean(row.plan_id&&row.page)&&Array.isArray(row.queries)&&row.queries.length===row.sources.length&&
    row.queries.every((q,i)=>q?.source===row.sources[i])&&row.sources.includes(source)
}
export function sourceResults(row,index,labels,settings) {
  if(row?.kind!=='online'||!Array.isArray(row.sources)) return ''
  const sources=[...new Set(row.sources.filter(s=>typeof s==='string'&&Object.hasOwn(labels,s)))]
  if(!sources.length) return ''
  const rows=sources.map(s=>provider(row,s))
  const actionable=settings&&validWait(row)&&hasQuery(row,sources[0])
  const items=sources.map((s,i)=>{
    const p=rows[i],label=labels[s],hint=note(p)
    const issue=['timeout','error','auth_error','rate_limited','skipped'].includes(p.status)
    const attrs=`data-i="${index}" data-source="${s}" aria-haspopup="dialog" aria-label="单独带入 ${esc(label)} 第 ${settings?.page} 页的检索条件"`
    return `<div class="article-source${issue?' article-issue':''}" data-source-result="${s}">
      <div><b>${esc(label)}</b> <span>${esc(sourceLabel(p))}</span>${hint?`<small>${esc(hint)}</small>`:''}</div>
      ${actionable?btn('sourceRestore','单独带入','','text',attrs):''}
    </div>`
  }).join('')
  const timing=row.wait_seconds===30?'本次上限 30 秒':row.wait_seconds===10?'每路上限 10 秒':''
  const foot=actionable?'仅带入同页条件，不联网。已有候选保留。':'原条件或请求记录不全，请手动填写。'
  return `<div class="article-report"><div class="article-sources">${items}</div>
    <small>${timing?timing+' · ':''}${sources.length>1?'各路条数未跨源去重。':''}${foot}${actionable?nextSteps(rows):''}</small>
  </div>`
}

const problem='无法核对这条历史检索的原始请求。请重新打开项目或手动填写，已有草稿与候选保留。'
const match=ok=>{if(!ok) throw Error(problem)}
const listEqual=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const exactFields=(actual,expected)=>actual&&typeof actual==='object'&&
  Object.keys(actual).length===Object.keys(expected).length&&Object.entries(expected).every(([k,v])=>
    Object.hasOwn(actual,k)&&(Array.isArray(v)?listEqual(actual[k],v):actual[k]===v))

export function sourceRequest(p,index,source,providers) {
  const row=p.search_history?.[index]
  const settings=savedSearch(row,p.selected_plan_id,providers)
  match(settings&&Number.isSafeInteger(index)&&index>=0&&validWait(row)&&hasQuery(row,source)&&
    settings.sources.includes(source)&&typeof p.updated_at==='string'&&p.updated_at)
  return {index,source,plan_id:p.selected_plan_id,updated_at:p.updated_at}
}
const omitted={include_partial_dates:'国内专查的日期不确定候选',openalex_journals_only:'通用 OpenAlex 的期刊类型限制'}
export function checkedRecovery(p,request,data,providers) {
  const {index,source}=request,row=p.search_history?.[index]
  match(exactFields(sourceRequest(p,index,source,providers),request))
  const expected={...savedSearch(row,p.selected_plan_id,providers),sources:[source]}
  const removed=[]
  if(!domesticSources.includes(source)&&expected.include_partial_dates) removed.push('include_partial_dates')
  if(source!=='openalex'&&expected.openalex_journals_only) removed.push('openalex_journals_only')
  for(const k of removed) delete expected[k]
  match(data&&Object.entries(request).every(([k,v])=>data[k]===v)&&exactFields(data.options,expected)&&
    Array.isArray(data.removed_options)&&listEqual([...data.removed_options].sort(),removed.slice().sort())&&
    Array.isArray(data.warnings)&&data.warnings.every(w=>typeof w==='string'&&w.length<=2048))
  return expected
}

export function recoveryNotice(row,data,labels) {
  const p=provider(row,data.source)
  const remedy=p.status==='timeout'||p.reason==='local_timeout'?'可在下方选「慢连接 · 30 秒」。':p.status==='empty'?
    '可将首行改为公开通用名，或在本机查中英文词表。':note(p)
  const omittedText=data.removed_options.map(k=>omitted[k]).join('、')
  return `<div class="article-restored" id="article-restored">
    <div class="row between wrap"><strong>原记录 · ${esc(labels[data.source])} 第 ${data.options.page} 页</strong>
      ${btn('sourceBack','返回原草稿','back','text')}</div>
    <small>独立编辑，关闭后保留原草稿。预览并确认后才联网。${esc(remedy)}</small>
    ${omittedText?`<small>本来源不适用，已移除${esc(omittedText)}。</small>`:''}
    ${data.warnings.length?`<details><summary>条件核对说明</summary>${data.warnings.map(w=>`<small>${esc(w)}</small>`).join('')}</details>`:''}
  </div>`
}
export const recoveryError=problem
