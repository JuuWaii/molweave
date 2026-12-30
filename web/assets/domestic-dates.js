import { $, esc } from './ui.js'

export const domesticSources=['cnjournals','cn_crossref','cn_doaj']
const domestic=id=>domesticSources.includes(id)
export const dateScope=d=>!d?.journal_issn&&Array.isArray(d?.sources)&&d.sources.some(domestic)
export function validDateOption(d) {
  const flag=d?.include_partial_dates
  return flag===undefined||flag===false||flag===true&&dateScope(d)
}
// Omit the default from both steps so older previews still work unchanged.
export function dateOption(d) {
  return dateScope(d)&&d.include_partial_dates===true?{include_partial_dates:true}:{}
}
export function dateEditor(d) {
  const available=dateScope(d)
  return `<div class="domestic-dates" ${available?'':'hidden'}>
    <label class="check"><input type="checkbox" id="include-partial-dates" aria-describedby="partial-dates-note"
      ${available?'':'disabled'} ${dateOption(d).include_partial_dates?'checked':''}>国内专查也保留可能落在检索期内的候选</label>
    <small id="partial-dates-note">仅标年或年月时，默认要求全年或整月都在范围内。勾选后也保留部分重叠的候选。只筛本页，不扩查、不补日期。</small>
  </div>`
}
export function syncDates(d) {
  const available=dateScope(d),control=$('#include-partial-dates')
  control.disabled=!available
  if(!available) control.checked=false
  $('.domestic-dates').hidden=!available
}
export function datePolicy(d,preview=false) {
  if(!dateScope(d)||!validDateOption(d)) return ''
  const extra=d.include_partial_dates===true
  const note=extra?'部分重叠也保留，日期待核':'只保留日期完全落在检索期内的记录'
  const mixed=d.sources.some(id=>!domestic(id))
  return `<small class="date-policy${extra?' inclusive':''}">国内专查 · ${preview?'本机筛选本页，':''}${note}。${mixed?'通用来源规则不变。':''}</small>`
}

const problems={timeout:'来源超时',error:'来源返回异常',rate_limited:'来源限流',auth_error:'授权失败',skipped:'未请求'}
function reportRow(row,record) {
  const error=Object.hasOwn(problems,row.status)?problems[row.status]:''
  if(error) return error
  const {checked,excluded,partial}=row.date_stats||{}
  const valid=[checked,excluded,partial].every(n=>Number.isSafeInteger(n)&&n>=0)&&
    excluded+partial<=checked&&(!partial||record.include_partial_dates===true)
  if(!valid) return row.status==='empty'?'本页无可用结果':'未提供日期统计'
  if(!checked&&row.status==='empty') {
    if(row.page_stats?.received===0) return '本页未命中 · 上游本页为空'
    const n=row.page_stats?.title_misses
    if(Number.isSafeInteger(n)&&n>0&&n<=row.page_stats.received)
      return '本页未命中 · '+n+' 条题名未含首个中文主题'
    return '本页未保留题录，无法区分空页与本机筛除'
  }
  return `核对 ${checked} 条 · 日期筛除 ${excluded} 条${record.include_partial_dates?' · 边界保留 '+partial+' 条':''}${row.status==='empty'?' · 本页未保留题录':''}`
}
export function dateReport(record,sourceName) {
  if(record?.kind!=='online'||!dateScope(record)||!validDateOption(record)) return ''
  const rows=(Array.isArray(record.providers)?record.providers:[]).filter(row=>domestic(row?.source)&&record.sources.includes(row.source))
  const queries=Array.isArray(record.queries)?record.queries:[]
  const title=queries.find(q=>q?.source==='cn_crossref')
  const suggest=rows.some(row=>row.source==='cn_crossref'&&row.status==='empty'&&row.date_stats?.excluded===0)&&
    /\p{Script=Han}/u.test(title?.title_phrase||title?.topics?.[0]||title?.params?.['query.title']||'')
  const policy=record.include_partial_dates===undefined?
    '<small>原记录未注明国内日期待核选项，请重新核对。</small>':datePolicy(record)
  return `<div class="date-report">${policy}
    ${rows.map(row=>`<small><b>${esc(sourceName(row.source))}</b> · ${reportRow(row,record)}</small>`).join('')}
    ${rows.some(r=>r.date_stats?.checked)?'<small>按来源列出去重前的条数，可能与新增数不同。</small>':''}
    ${suggest?'<small>中文题名未命中时，可在「中英检索词助手」查英文主题词，或按 DOI 补录。不会自动翻译或重试。</small>':''}
  </div>`
}

export const validDate=s=>typeof s==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&
  new Date(s).toISOString().slice(0,10)===s

// A partial interval belongs to one source and one search, never to an entire merged DOI.
function boundary(row) {
  const m=row?.date_match
  if(!domestic(row?.source)||m?.partial!==true||!['year','month'].includes(m.precision)) return false
  const {date_from:from,date_to:to,start,end}=m
  if(![start,end,from,to].every(validDate)||!/^[12]/.test(start)||from>to||start>to||end<from||start>=from&&end<=to) return false
  const year=m.precision==='year',raw=start.slice(0,year?4:7)
  const last=year?'-12-31':'-'+new Date(Date.UTC(Number(start.slice(0,4)),Number(start.slice(5,7)),0)).getUTCDate()
  return row.date===raw&&start===raw+(year?'-01-01':'-01')&&end===raw+last
}
export const hasOverlap=ref=>Array.isArray(ref.source_records)&&ref.source_records.some(boundary)
export function dateOverlap(ref,sourceName) {
  if(!Array.isArray(ref.source_records)) return ''
  const rows=ref.source_records.filter(boundary)
  if(!rows.length) return ''
  const describe=r=>`${esc(sourceName(r.source))} · ${r.date_match.precision==='year'?'仅到年':'仅到月'} ${esc(r.date)}`
  return `<details class="date-overlap"><summary>日期待核 · ${describe(rows[0])}${rows.length>1?' 等 '+rows.length+' 次命中':''}</summary>
    ${rows.map(r=>{
      const {start,end,date_from,date_to}=r.date_match
      return `<p>${describe(r)}。可能区间 ${start} 至 ${end} 与检索期 ${date_from} 至 ${date_to} 仅部分重叠。</p>`
    }).join('')}
    <small>以上区间仅用于筛选。该来源没有给出确切发表日，不能据此核定严格引用资格。</small>
  </details>`
}
