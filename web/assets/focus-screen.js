// Evidence and offsets are supplied by the local reader. Do not repeat
// chemical matching, infer DOI links or re-tokenize titles in the browser.
import {esc,option,btn} from './ui.js'
import {sourceName} from './discovery.js'
import {outcomes,returnedDOI} from './search-returns.js'

export const categories={matched:'符合',conflict:'同时命中',separate:'旁列',review:'待判断',missed:'未命中'}
const keys=(o,names)=>o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===names.length&&names.every(k=>Object.hasOwn(o,k))
const text=s=>typeof s==='string'&&s.length<=4096
const terms=a=>Array.isArray(a)&&a.length<=8&&a.every(t=>text(t)&&t.trim()&&[...t].length<=64)&&new Set(a).size===a.length
const check=ok=>{if(!ok) throw Error('无法核对题名、检索轮次或文库对应项，请重开项目。')}

export function focusGroups(f) {
  const {matched,conflict,separate,review,missed}=categories
  return {matched,...(f.separate.length?{conflict}:{}),review,...(f.separate.length?{separate}:{}),missed}
}

function validateGroup(g,active,size) {
  check(keys(g,['hits','doubtful'])&&Array.isArray(g.hits)&&g.hits.length<=active.length&&terms(g.doubtful))
  const seen=new Set()
  for(const hit of g.hits) {
    check(keys(hit,['term','start','end'])&&active.includes(hit.term)&&!seen.has(hit.term)&&
      Number.isSafeInteger(hit.start)&&Number.isSafeInteger(hit.end)&&hit.start>=0&&hit.start<hit.end&&hit.end<=size)
    seen.add(hit.term)
  }
  check(g.doubtful.every(t=>active.includes(t)&&!seen.has(t)))
}

function validatePosition(o,row,ref) {
  check(keys(o,['source','position','doi','journal','date','metadata_incomplete','metadata_conflict','curated','abstract_hits'])&&
    row.sources.includes(o.source)&&(o.position===null||Number.isSafeInteger(o.position)&&o.position>=1&&o.position<=row.limit)&&
    text(o.doi)&&text(o.journal)&&text(o.date)&&typeof o.metadata_incomplete==='boolean'&&typeof o.metadata_conflict==='boolean'&&
    typeof o.curated==='boolean'&&(!ref||o.curated===Boolean(ref.curation))&&
    (o.abstract_hits===null||Array.isArray(o.abstract_hits)&&o.abstract_hits.length<=12&&o.abstract_hits.every(t=>row.terms.includes(t))))
}

// Keep one row per original position, even where several point to the same
// current item. Only an exact current public title can enter the AI picker.
export function focusRows(f,q,base,first,entry) {
  const row=entry?.row
  check(keys(f,['updated_at','return_id','also','separate','rows'])&&f.updated_at===q.updated_at&&
    f.return_id===q.return_id&&(row?.return_id??null)===q.return_id&&Array.isArray(f.rows)&&
    f.rows.length===(row?row.return_occurrences:base.length)&&terms(first))
  for(const k of ['also','separate']) check(terms(f[k])&&f[k].every(t=>q[k].includes(t))&&Boolean(f[k].length)===Boolean(q[k].length))
  check(!q.terms.length||first.length&&first.every(t=>q.terms.includes(t)))
  const byId=new Map(base.map(r=>[r.reference_id,r])),states=focusGroups(f)
  const result=f.rows.map((d,index)=>{
    check(keys(d,['bibliography_id','title','status','first','also','separate','reason','occurrence'])&&
      text(d.title)&&Object.hasOwn(states,d.status)&&text(d.reason)&&d.reason)
    const size=Array.from(d.title).length
    validateGroup(d.first,first,size)
    validateGroup(d.also,f.also,size)
    validateGroup(d.separate,f.separate,size)
    const r=byId.get(d.bibliography_id),ref=r?.ref,o=d.occurrence
    check(d.bibliography_id===null||r)
    if(row) {
      validatePosition(o,row,ref)
      if(ref&&!o.curated) check(returnedDOI(ref)===o.doi)
    } else check(o===null&&r===base[index]&&d.title===(ref.title||''))
    const ai=Boolean(r?.ai_eligible&&d.title&&ref.title===d.title&&!o?.metadata_conflict&&!o?.curated)
    return {...r,reference_id:d.bibliography_id,detail:d,index,status:d.status,reason:d.reason,
      ai_eligible:ai,ai_reason:o?.metadata_conflict?'该位置元数据冲突，不用于 AI。':ref?.title===d.title?r.ai_reason:'无一致的现行题名，不用于 AI。'}
  })
  if(row) for(const source of row.sources) {
    const reported=row.providers?.find(p=>p.source===source)
    check(reported?.count===result.filter(r=>r.detail.occurrence.source===source).length)
  }
  return result
}

const shortRound=e=>`#${e.index+1} · 第 ${e.row.page??1} 页 · ${e.row.return_occurrences} 个位置 · ${e.row.terms[0]}`
export function roundInput(entries,id) {
  if(!entries.length) return '<small>暂无可逐项核对的检索轮次。导入与没有清单的旧记录可按文库筛选。</small>'
  return `<label class="rd-source">筛选对象
    <select id="reading-round">${option('','一般文库 · 当前题名',id)}${entries.map(e=>option(e.row.return_id,
      shortRound(e)+' · '+e.row.sources.map(sourceName).join('、'),id)).join('')}</select></label>
    <small>换轮次保留输入词，只查该页原题名。导入和无清单的旧轮次请从文库查。</small>
    <div id="reading-range-note">${roundNote(entries,id)}</div>`
}

export function roundNote(entries,id) {
  const record=entries.find(e=>e.row.return_id===id)?.row
  if(!record) return ''
  return `<small>原检索条件 · ${esc(record.terms.join(' · '))}
    ${record.journal_issn?' · ISSN '+esc(record.journal_issn):''}
    ${record.date_from&&record.date_to?' · '+esc(record.date_from)+' 至 '+esc(record.date_to):''}</small>`
}

export function roundInfo(entry) {
  if(!entry) return ''
  const r=entry.row
  return `<div class="rd-round"><b>${esc(shortRound(entry))}</b>
    <div class="row wrap">${outcomes(r)}</div>
    <details><summary>原检索条件与计数说明</summary>${roundNote([entry],r.return_id)}
    <p>同篇可在不同来源重复出现，各位置分开核对。摘要只列原检索留下的命中词，不参与本次分组。没有记录不能排除相关性。</p></details></div>`
}

const label={first:'首组',also:'第二组',separate:'旁列'}
export function markedTitle(d) {
  const chars=Array.from(d.title)
  const marks=new Uint8Array(chars.length)
  for(const [i,key] of Object.keys(label).entries())
    for(const {start,end} of d[key].hits)
      for(let j=start;j<end;j++) marks[j]|=1<<i
  let html=''
  for(let i=0,j;i<chars.length;i=j) {
    j=i+1
    while(j<chars.length&&marks[j]===marks[i]) j++
    const part=esc(chars.slice(i,j).join(''))
    const tag=({1:'first',2:'also',4:'separate'})[marks[i]]||'mixed'
    html+=marks[i]?`<mark class="rd-${tag}">${part}</mark>`:part
  }
  return html||'缺少题名'
}

export function focusEvidence(d) {
  const o=d.occurrence
  const tags=Object.entries(label).map(([key,name])=>{
    const {hits,doubtful}=d[key]
    return (hits.length?`<span class="rd-tag rd-${key}">${name} · ${hits.map(h=>esc(h.term)).join('、')}</span>`:'')+
      (doubtful.length?`<span class="rd-risk">${name}待核 · ${esc(doubtful.join('、'))}</span>`:'')
  }).join('')
  const info=o?[o.journal||'刊名待核',o.date||'日期待核',o.doi?'DOI '+o.doi:'无 DOI',
    o.metadata_incomplete&&'原题录不全',o.metadata_conflict&&'元数据冲突'].filter(Boolean).map(esc).join(' · '):''
  return `<div class="rd-reason">${tags}<span>${esc(d.reason)}</span></div>
    ${o?`<small>${info}</small>
      <small>原检索摘要命中 · ${o.abstract_hits===null?'未记录':o.abstract_hits.length?esc(o.abstract_hits.join('、')):'未记下命中词'}</small>`:''}`
}

export function focusPosition(o) {
  return o?`<small>${esc(sourceName(o.source))} · ${o.position===null?'页内位置未知':'页内位置 '+o.position}</small>`:''
}

export function focusAdvice(sizes,f,entry) {
  if(!sizes.all) return entry?.row.return_occurrences===0?'这轮没有保留题名。请先核对各来源状态，或改选一般文库。':''
  if(!sizes.matched&&sizes.conflict) return '符合条件的题名也含旁列词，已放入「同时命中」。请逐项判断，或减少旁列词。'
  if(!sizes.matched) return f.also.length?'没有同时满足两组的题名。核对缺项，或删去第二组再筛。':'暂无符合项。请核对待判断和旁列，或在首组增加同义词。'
  return ''
}

export function bookPicker(r,books,canEdit) {
  const ref=r.ref
  if(!ref) return '<small>无法唯一对应当前文库，请按原位置核对。</small>'
  if(r.checked) return ''
  if(!ref.bibliography_exportable) return `<div class="row wrap"><small>题录暂不可导出</small>
    ${canEdit?btn('readingCorrect','去校补题录','edit','text',`data-index="${r.index}" ${books.size?'disabled':''}`):''}</div>`
  const copy=r.detail?.occurrence&&r.detail.title!==ref.title
  return `<label class="check rd-pick"><input type="checkbox" data-reading-book="${r.index}" aria-describedby="rd-title-${r.index}"
    ${books.has(ref.id)?'checked':''}>${copy?'暂选题名不同的当前文库项':'暂选普通书目'}</label>`
}

export function bookDock(books) {
  if(!books.size) return ''
  return `<div class="rd-books">
    <details><summary>待加入 ${books.size} 篇 · 含其他页和筛选范围</summary>
      <ol>${[...books.values()].map(ref=>`<li>${esc(ref.title)} · ${esc(ref.doi||'无 DOI')}</li>`).join('')}</ol>
      <small>同一文库条目只加一次。已有勾选保留，返回文库后再保存。校补前请先处理本次待加项。</small></details>
    <div class="row wrap">${btn('readingDiscard','清空待加项','','text')}
    ${btn('readingAdd','加入草稿并回文库','next','primary')}</div></div>`
}
