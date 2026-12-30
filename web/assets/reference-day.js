import { validDate } from './domestic-dates.js'
import { btn, esc } from './ui.js'

export function localDate(now=new Date()) {
  const two=n=>String(n).padStart(2,'0')
  return `${now.getFullYear()}-${two(now.getMonth()+1)}-${two(now.getDate())}`
}
export function dateRange(period,today=localDate()) {
  if(period==='all') return {date_from:'1000-01-01',date_to:today}
  if(!['1y','2y','5y','10y'].includes(period)) return {}
  const yr=Number(today.slice(0,4))-parseInt(period)
  // A non-leap February 29 string normalizes in Chromium but throws in WebKit.
  const anniversary=today.slice(4)
  const date_from=String(yr)+(anniversary==='-02-29'&&!validDate(yr+anniversary)?'-02-28':anniversary)
  return {date_from,date_to:today}
}

export function reviewDay(project) {
  const {as_of,window_start}=project?.reference_window||{}
  if(validDate(as_of)&&validDate(window_start)&&as_of>='1002-01-01'&&dateRange('2y',as_of).date_from===window_start) return as_of
}

export function dateSummary({date_from:start,date_to:end}) {
  if(!validDate(start)||!validDate(end)||start>end) return '起止日期不全或有误，范围待核'
  return start==='1000-01-01'?`不限起始年份，至 ${end}`:`${start} 至 ${end}`
}

// Send only the day that was displayed, never a client-selected evaluation date.
export function referenceHeaders(url,p) {
  if(!p?.literature?.length) return {}
  const prefix=`/api/projects/${encodeURIComponent(p.id)}/`
  if(!['references','references.csl.json','export'].some(key=>url===prefix+key)) return {}
  const day=reviewDay(p)
  if(!day) throw Error('缺少文献核对日期，请在“文献与导出”按今天核对。')
  return {'X-MolWeave-Reference-Day':day}
}

export function validateRefresh(p,next) {
  if(next?.id!==p.id||!p.updated_at||next.updated_at!==p.updated_at||next.selected_plan_id!==p.selected_plan_id)
    throw Error('项目或方案已变化。已保留本页草稿，请先核对其他窗口的修改，再重新打开项目。')
  const ids=new Set(p.literature.map(r=>r.id))
  if(!reviewDay(next)||!Array.isArray(next.literature)||next.literature.length!==p.literature.length||
    next.literature.some(ref=>!ids.delete(ref.id))||ids.size)
    throw Error('文献或日期无法核对，已保留原页。请重新打开项目核实。')
}

export function refreshNote(p,next) {
  const date=reviewDay(next),previous=reviewDay(p)
  let note=`已按 ${date} 核对。`
  if(previous&&previous!==date) {
    const prior=new Map(p.literature.map(r=>[r.id,r.in_window]))
    let entered=0,left=0
    for(const ref of next.literature) {
      if(ref.in_window===true&&prior.get(ref.id)===false) entered++
      if(ref.in_window===false&&prior.get(ref.id)===true) left++
    }
    note+=`相比 ${previous}，${entered} 条进入日期范围，${left} 条移出。`
  }
  return note+'保留勾选和检索草稿，未联网或保存。'
}

export function referencePanel(p,excluded) {
  if(!p.literature?.length) return ''
  const stamp=reviewDay(p)
  const history=p.search_history||[]
  const i=history.findLastIndex(r=>r.kind==='online')
  const previous=i<0?'暂无主题检索的日期记录。':`最近一次主题检索（记录 ${i+1}）· ${dateSummary(history[i])}。其他轮次见“检索与导入记录”。`
  return `<div class="reference-day">
    <div class="row between wrap">
      <details id="reference-day">
        <summary>${stamp?`核对日 ${stamp} · 近两年 ${p.reference_window.window_start} 至 ${stamp}`:'文献核对日期待确认'}</summary>
        <p>${esc(previous).replace(/\d{4}-\d{2}-\d{2}/g,'<time>$&</time>')} 草稿中的截止日不变。</p>
        <p>严格筛选按本机服务的日历日向前推两年，含首尾。2 月 29 日回推至 2 月 28 日。跨日或更换时区后重开，条目可能进出范围，原题录和检索记录不变。</p>
        <p>发表日期要精确到日。仅有年月或年份、日期未知或晚于核对日，都不能据此通过。日期在范围内仍需核对方法、SCIE 和所用分区，JCR JIF 与中科院大类分别判断。</p>
      </details>
      ${btn('refreshReferences','按今天核对','reset','text','aria-describedby="reference-note"')}
    </div>
    <small id="reference-note" role="status">仅在本机更新判断，不重新检索或保存。</small>
    ${excluded?`<p class="warn">有 ${excluded} 条已选文献不符合当前严格筛选。请在“其他与候选”核对。保存严格选择时仅保留仍符合的条目。</p>`:''}
  </div>`
}
