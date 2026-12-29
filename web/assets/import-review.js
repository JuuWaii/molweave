// All formats share one local review. Import choices are original 1-based
// indices. Neither display order, bibliography numbers nor DOI picks are IDs.
import { $, btn, esc, option, warnings } from './ui.js'
import { origins, formats, types, languages, wosSerials } from './library.js'
import { normalizeISSN } from './issn.js'
import { journal, prepareJournal, locator, journalChoice, journalTools, syncJournal } from './journal.js'

const pageSize=6
const size=(n,max)=>Number.isSafeInteger(n)&&n>=0&&n<=max
const defined=x=>typeof x==='string'&&x.trim().length>0
const lines=xs=>Array.isArray(xs)&&xs.every(defined)
const source=id=>Object.hasOwn(origins,id)&&id!=='auto'
const textFields=['number','source','title','journal','date','doi','volume','issue','pages','article_number','document_type','language']
const fail=()=>{throw Error('条目、来源或统计与本次预览不符。请检查格式和原文，重新核对。')}
export const sameIndices=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((x,i)=>x===b[i])
export const indices=v=>v.rows.filter(r=>r.accepted&&v.picks.has(r.index)).map(r=>r.index)

// Match preview positions to the still-open file. Only the server parses
// the records. No raw text, discarded fields or links enter the result list.
function checkWoS(rows,body,source) {
  if(source!=='import'||!['auto','import'].includes(body.source)) fail()
  const result=[]
  // Keep offsets only, scanning once even with many blank lines. A dropped
  // block or a shifted row may not silently change which entry a pick means.
  const {text}=body
  let start=-1
  for(let offset=0,line=1;offset<text.length;line++) {
    const next=text.indexOf('\n',offset)
    const end=next<0?text.length:next
    const tag=text.slice(offset,end).replace(/^\uFEFF/,'').trimEnd()
    const begin=offset
    offset=end+1
    const r=rows[result.length]
    if(/^PT +[A-Z]$/.test(tag)) {
      if(!r||start!==-1||r.start_line!==line||r.number!==''||r.accepted&&!tag.endsWith('J')) fail()
      start=begin
      continue
    }
    if(tag!=='ER') continue
    if(!r||start<0||r.end_line!==line) fail()
    const codes=[r.print_issn,r.electronic_issn].filter(x=>x!=='')
    if(codes.some(x=>!x||normalizeISSN(x)!==x)||!sameIndices(r.issns,[...new Set(codes)])) fail()
    if(!r.accepted) {
      if(codes.length) fail()
    } else if(r.source!=='import'||!['journal-article','review'].includes(r.document_type)||
      r.date!==String(r.year)) fail()
    result.push({...r,id:result.length,start,end})
    start=-1
  }
  if(start!==-1||result.length!==rows.length) fail()
  return result
}

export function prepareReview(data,body,kind,count) {
  if(!defined(data?.preview_id)||data.review_items!==true||data.plan_id!==body.plan_id||
    !Object.hasOwn(formats,data.format)||data.format==='auto'||body.format!=='auto'&&data.format!==body.format||
    kind&&data.format!==kind||!source(data.source)||data.skipped!==data.total&&body.source!=='auto'&&data.source!==body.source||
    data.format==='csl-json'&&(data.total!==count||data.source!=='import')||
    !size(data.total,500)||!data.total||!size(data.skipped,data.total)||!size(data.accepted,data.total-data.skipped)||
    !size(data.added,data.accepted)||data.merged!==data.accepted-data.added||
    !size(data.exportable,data.accepted)||!lines(data.warnings)||
    data.blocked!==undefined&&typeof data.blocked!=='string'||!Array.isArray(data.items)||data.items.length!==data.total) fail()
  const rows=data.format==='wos'?checkWoS(data.items,body,data.source):data.items,eligible=[]
  for(const [i,r] of rows.entries()) {
    if(r?.index!==i+1||!textFields.every(key=>typeof r[key]==='string')||
      !size(r.start_line,body.text.length+1)||!r.start_line||!size(r.end_line,body.text.length+1)||r.end_line<r.start_line||
      !lines(r.warnings)||!lines(r.authors)||typeof r.accepted!=='boolean'||typeof r.existing!=='boolean'||
      typeof r.metadata_incomplete!=='boolean'||r.duplicate_of!==null&&(!size(r.duplicate_of,i)||!rows[r.duplicate_of-1]?.accepted)) fail()
    if(!r.accepted) {
      if(r.status!=='skip'||!r.warnings.length) fail()
      continue
    }
    if(!['add','merge'].includes(r.status)||!defined(r.title)||!defined(r.journal)||!source(r.source)||
      !Number.isInteger(r.year)||r.year<1000||r.year>9999||!r.metadata_incomplete&&!r.authors.length) fail()
    eligible.push(r.index)
  }
  const selected=body.selected_indices??eligible,picks=new Set(selected)
  if(data.total-eligible.length!==data.skipped||!sameIndices(selected,data.selected_indices)||
    !sameIndices(selected,eligible.filter(i=>picks.has(i)))||selected.length!==data.accepted||
    selected.filter(i=>!rows[i-1].metadata_incomplete).length!==data.exportable) fail()
  // GB citations also have an exact raw line range and a second, separate
  // 8-DOI selection. Its count checks cover every eligible row on each page.
  const gb=data.format===journal?prepareJournal({...data,accepted:eligible.length,
    exportable:eligible.filter(i=>!rows[i-1].metadata_incomplete).length},body.plan_id,body.text):null
  return {data,body,rows:gb?.rows||rows,picks,gb,page:0,mode:'all',query:''}
}

function flagged(row) {
  return row.accepted&&(row.warnings.length||row.metadata_incomplete||row.status==='merge')
}
export function matches(view) {
  const word=view.query.trim().toLowerCase()
  const code=view.data.format==='wos'&&normalizeISSN(word)
  return view.rows.filter(r=>{
    if(word&&!(code&&r.issns.includes(code))&&
      ![r.title,r.journal,r.doi,...r.authors].some(s=>s.toLowerCase().includes(word))) return false
    if(view.mode.startsWith('source:')) return r.accepted&&r.source===view.mode.slice(7)
    if(view.mode.startsWith('type:')) return r.accepted&&r.document_type===view.mode.slice(5)
    switch(view.mode) {
      case 'included': return view.picks.has(r.index)
      case 'excluded': return r.accepted&&!view.picks.has(r.index)
      case 'flagged': return flagged(r)
      case 'existing': return r.existing
      case 'add': case 'merge': return r.status===view.mode
      case 'missing': return r.accepted&&r.metadata_incomplete
      case 'skipped': return !r.accepted
      case 'doi': return r.key
      case 'chosen': return view.gb.ids.has(r.key)
      default: return true
    }
  })
}

const origin=(id,options,other)=>Object.hasOwn(options,id)?options[id]:other
const badge=x=>`<span class="badge neutral">${esc(x)}</span>`
function item(row,view) {
  const gb=Boolean(view.gb)
  const label=view.data.format==='csl-json'?'':locator(row)
  const details=gb?`<details><summary>对照粘贴文本</summary><pre dir="auto">${esc(row.raw)}</pre></details>`:''
  const hints=row.warnings.filter(w=>!row.accepted||w!=='无 DOI').map(w=>`<small class="journal-hint">${esc(w)}</small>`).join('')
  const position=`#${row.index}${label?' · '+esc(label):''}`
  const locate=gb||view.data.format==='wos'?btn('journalLocate','定位原文','edit','text',`data-row="${row.id}" aria-label="定位到${esc(label)}"`):''
  if(!row.accepted) return `<li class="jr-skip"><div class="row wrap between"><b>${position} · 已跳过</b>${locate}</div>${hints}${details}</li>`
  const key=row.index
  const status=row.existing?'已在项目':row.status==='merge'?'可能合并':'新增候选'
  const extra=row.duplicate_of?` · 同标识 #${row.duplicate_of}`:''
  const imprint=[row.journal,row.date||String(row.year),row.volume?'卷 '+row.volume:'',row.issue?'期 '+row.issue:'',
    row.pages?'页 '+row.pages:'',row.article_number?'文章号 '+row.article_number:'',row.pages||row.article_number?'':'页码或文章号待核']
  if(view.data.format==='wos') imprint.push(...wosSerials(row))
  const classification=[origin(row.source,origins,'来源待核'),origin(row.document_type,types,'类型未知'),
    origin(row.language,languages,'语种未知')]
  const names=row.authors.join('、')||'未列作者'
  const byline=names.length>180?`<details><summary>展开全部署名（${row.authors.length} 项）</summary>
      <small>${esc(names)}</small></details>`:`<small>${esc(names)}</small>`
  return `<li><div class="row wrap between"><label class="check ref-pick">
    <input type="checkbox" data-ref-index="${key}" ${view.picks.has(key)?'checked':''} aria-describedby="ref-title-${key}">
    <span>导入 ${position}</span></label>
    <div class="row wrap">${badge(status+extra)}${locate}</div></div>
    <b dir="auto" id="ref-title-${key}">${esc(row.title)}</b>
    ${byline}${row.metadata_incomplete?'<small class="journal-hint">作者待补，暂不可导出</small>':''}
    <small>${esc(imprint.filter(Boolean).join(' · '))}</small>
    <small>${esc(classification.join(' · '))}${!row.doi?' · 无 DOI':gb?'':' · DOI '+esc(row.doi)}</small>
    ${gb&&row.doi?journalChoice(row,view.gb.ids.has(row.key)):''}${hints}${details}</li>`
}

export function reviewRows(view) {
  const rows=matches(view),pages=Math.ceil(rows.length/pageSize),page=Math.max(0,Math.min(pages-1,view.page))
  const visible=rows.slice(page*pageSize,(page+1)*pageSize)
  const html=visible.map(row=>item(row,view)).join('')||'<li>没有匹配条目。可清除筛选，已选范围不变。</li>'
  return {page,pages,html,total:rows.length,eligible:rows.filter(x=>x.accepted).length,rows}
}

export function impact(data) {
  if(!data.accepted) return '<small>没有可合并的题录。请按下方提示检查原文后重新预览。</small>'
  return `<dl>${[['已选导入',data.accepted],['预计新增',data.added],['重复或合并',data.merged],['字段待补',data.accepted-data.exportable]]
    .map(([k,n])=>`<div><dt>${k}</dt><dd>${n}</dd></div>`).join('')}</dl>
    ${data.blocked?warnings([data.blocked]):''}
    <small>按已选条目去重。请核对署名顺序与页码或文章号，无提示也需检查。</small>
    ${data.warnings.length?`<details><summary>所选提示（${data.warnings.length}）</summary>${warnings(data.warnings)}</details>`:''}`
}

export function reviewHTML(view) {
  const {data:d,gb}=view,eligible=d.total-d.skipped
  const choices={all:'全部条目',included:'已选导入',excluded:'可选未选',flagged:'需留意',add:'新增候选',merge:'重复或合并',
    existing:'已在项目',missing:'作者待补',skipped:'已跳过',...(gb?.unique.size?{doi:'可核对 DOI',chosen:'已选 DOI'}:{})}
  const format=gb?'期刊引用文本':formats[d.format]
  const search=d.format==='wos'?'题名、作者、刊名、DOI 或 ISSN':'查找题名、作者、刊名或 DOI'
  const accepted=view.rows.filter(x=>x.accepted)
  const sources=new Set(accepted.map(x=>x.source)),kinds=new Set(accepted.map(x=>x.document_type))
  const group=(label,prefix,ids,names)=>ids.size>1?`<optgroup label="${label}">${Array.from(ids,id=>
    option(prefix+id,origin(id,names,'未知'),view.mode)).join('')}</optgroup>`:''
  return `<section class="ref-review" ${gb?'id="journal-preview"':''} aria-label="本机逐条预览">
    <div class="ref-summary">
      <div class="row wrap between"><strong>${esc(format)} · ${sources.size>1?'多个来源':esc(origins[d.source])}</strong>
        <span>共 ${d.total} 条 · 可选 ${eligible} · 跳过 ${d.skipped}</span></div>
      ${d.format==='wos'?'<small>按原条号核对。日期仅取出版年 PY，早期上线日期不补作出版日。引文 CR 不导入，WoS 来源与刊号不能证明 SCIE 或分区。</small>':''}
      <div id="ref-impact" role="status">${impact(d)}</div>
    </div>
    ${gb?journalTools(gb):''}
    <div class="jr-filter">
      <input id="ref-find" type="search" maxlength="200" aria-label="${search}" placeholder="${search}">
      <select id="jr-mode" aria-label="筛选题录">${Object.entries(choices).map(([id,name])=>option(id,name,view.mode)).join('')}
        ${group('来源','source:',sources,origins)}${group('成果类型','type:',kinds,types)}</select>
      ${btn('reviewReset','重置筛选','','text')}
    </div>
    <div class="row wrap between ref-bulk">
      <span id="jr-page" role="status"></span>
      <div class="row wrap">${btn('reviewOnly','只选筛选结果','','text','title="覆盖当前选择，仅保留匹配的可选项，含其他页"')}
        ${btn('reviewAll','全选可导入','','text')}${btn('reviewNone','清空选择','','text')}</div>
    </div>
    <div class="row between wrap ref-picked">
      <strong id="ref-count" role="status"></strong>
      ${btn('reviewCheck','核对所选','eye','outline','hidden')}
      ${btn('reviewEnd','前往确认','down','text','hidden')}
    </div>
    <ol id="jr-rows" tabindex="-1" aria-label="预览条目"></ol>
    <div class="row wrap between jr-pages">${btn('journalPrev','上一页','back','outline')}
      <select id="ref-page" aria-label="跳转页码"></select>${btn('journalNext','下一页','next','outline')}</div>
    <small>仅在本机预览。导入后需另选普通书目。原文、方法、SCIE、JCR JIF 与中科院分区仍需分别核实。</small>
  </section>`
}

export function reviewCount(view,verified,rows=matches(view)) {
  const n=view.picks.size,hidden=n-rows.filter(x=>view.picks.has(x.index)).length
  $('#ref-count').textContent=`已选 ${n} 条${hidden?' · 筛选外 '+hidden+' 条':''}`
  $('[data-act=reviewNone]').disabled=!n
  $('[data-act=reviewAll]').disabled=n===view.data.total-view.data.skipped
  $('[data-act=reviewCheck]').hidden=verified||!n
  $('[data-act=reviewEnd]').hidden=!verified||!n||Boolean(view.data.blocked)
}
export function reviewList(view,verified,focus=false) {
  const rows=$('#jr-rows'),r=reviewRows(view)
  view.page=r.page
  rows.innerHTML=r.html
  $('#jr-page').textContent=`匹配 ${r.total} 条${r.pages>1?' · '+(r.page+1)+' / '+r.pages+' 页':''}`
  $('.jr-pages').hidden=r.pages<=1
  $('[data-act=journalPrev]').disabled=!r.page
  $('[data-act=journalNext]').disabled=r.page+1>=r.pages
  $('#ref-page').innerHTML=Array.from({length:r.pages},(_,i)=>option(i,'第 '+(i+1)+' 页',r.page)).join('')
  $('[data-act=reviewOnly]').disabled=!r.eligible
  if(view.gb) syncJournal(view.gb)
  reviewCount(view,verified,r.rows)
  if(focus) { rows.focus({preventScroll:true});$('.ref-picked').scrollIntoView({block:'start'}) }
}
