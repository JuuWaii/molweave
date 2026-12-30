// Match decisions belong to the service. The client only indexes and displays
// its literal query labels, preserving source, return side and original position.
import {btn,esc} from './ui.js'

export function topics(record,source) {
  return record.queries?.find(q=>q.source===source)?.topics??record.terms
}
export function validHits(o,record) {
  const allowed=topics(record,o.source)
  const words=values=>Array.isArray(values)&&values.length<=allowed.length&&values.every(t=>typeof t==='string'&&t&&allowed.includes(t))
  if(!Array.isArray(allowed)||!words(o.hits)) return false
  // Older return receipts have no abstract or phrase evidence.
  if(!Object.hasOwn(o,'abstract_hits')&&!Object.hasOwn(o,'partial_title_hits')) return true
  const partial=o.partial_title_hits
  return (o.abstract_hits===null||words(o.abstract_hits)&&o.abstract_hits.every(t=>!o.hits.includes(t)))&&
    Array.isArray(partial)&&partial.every(t=>typeof t==='string'&&t.trim()&&t.length<=192)
}

const direct=o=>o.hits.length||o.abstract_hits?.length
export function accepts(row,filter) {
  if(!filter) return true
  switch(filter.kind) {
    case 'term':return row[filter.side].some(o=>o.hits.includes(filter.term)||o.abstract_hits?.includes(filter.term))
    case 'none':return !row.all.some(direct)
    case 'fragment':return !row.all.some(direct)&&row.all.some(o=>o.partial_title_hits?.length)
    case 'abstract':return !row.all.some(o=>o.hits.length)&&row.all.some(o=>o.abstract_hits?.length)
    default:return false
  }
}

export function hitFilters(records,rows) {
  const terms=records.flatMap((r,i)=>{
    const side=i?'b':'a'
    const words=new Set(r.sources.flatMap(s=>topics(r,s)))
    return [...words].map(term=>({kind:'term',term,side,label:(records.length===2?side.toUpperCase()+' · ':'')+term}))
  })
  if(!terms.length) return []
  return [...terms,{kind:'abstract',label:'仅摘要命中'},{kind:'fragment',label:'仅短语片段'},{kind:'none',label:'无直接命中'}]
    .map(f=>({...f,count:rows.filter(r=>accepts(r,f)).length}))
    .filter(f=>f.count||f.kind==='term'||f.kind==='none')
}

export function hitTools(filters) {
  if(!filters.length) return ''
  const buttons=filters.map(({label,count,kind},i)=>btn('returnsHit',esc(label)+` <b>${count} 行</b>`,'','outline',
    `data-i="${i}" data-kind="${kind}" aria-pressed="false"`)).join('')
  const title='按原词筛选 · 题名或可核摘要'
  const group=`<div class="sr-word-list" role="group" aria-label="${title}">${buttons}</div>`
  return `<div id="sr-words"><strong id="sr-tally"></strong>${filters.length>9||filters.some(f=>f.label.length>40)?
    `<details><summary>${title}</summary>${group}</details>`:`<small>${title}</small>${group}`}</div>`
}

export function hitEvidence(o,selected) {
  const names=words=>words.map(t=>t===selected?`<mark>${esc(t)}</mark>`:esc(t)).join('、')
  const title=o.hits.length?'题名命中 '+names(o.hits):o.status==='review'?'题名待判断':'题名未直接命中'
  const abstract=o.abstract_hits==null?'摘要未核':o.abstract_hits.length?'摘要另命中 '+names(o.abstract_hits):'摘要无额外命中'
  const part=o.partial_title_hits?.length?' · 题名片段 '+names(o.partial_title_hits):''
  return `${title} · ${abstract}${part}`
}
