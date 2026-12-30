// Compare immutable hits, not the current library. Only the service resolves
// identity and links to current records. A match never grants citation status.
import { $, $$, btn, esc, option, tool } from './ui.js'
import { accepts, hitFilters, hitEvidence, hitTools, validHits } from './chemical-hits.js'
import { ordinaryRecords } from './library.js'
import { editable } from './curation.js'
import { journalEntry } from './journal-retry.js'
import { savedSearch, resultHistory } from './search-pages.js'
import { providers, sourceName } from './discovery.js'

const limit=8
const sides={a_only:'只在 A',both:'共同',b_only:'只在 B',uncertain:'身份待核'}
const hitTypes={matched:'题名命中',missed:'题名未命中',review:'题名待判断'}
export const states={ok:'返回',partial:'部分可用',empty:'本页无可用记录',timeout:'超时',rate_limited:'限流',
  auth_error:'访问被拒',error:'失败',skipped:'未请求'}
const number=x=>Number.isSafeInteger(x)&&x>=0
const text=s=>typeof s==='string'&&s.length<=4096
const array=a=>Array.isArray(a)&&a.every(text)
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const fail='无法核对本轮返回与当前方案，请重新打开项目。已有选择与草稿保留。'
function check(ok) {if(!ok) throw Error(fail)}

export function returnsQuery(p,ids) {
  const choices=new Set(resultHistory(p,providers).map(e=>e.row.return_id))
  check(p.id&&p.updated_at&&Array.isArray(ids)&&[1,2].includes(ids.length)&&new Set(ids).size===ids.length&&ids.every(id=>choices.has(id)))
  return {plan_id:p.selected_plan_id,updated_at:p.updated_at,return_ids:[...ids]}
}

function occurrence(o,record) {
  return record&&record.sources.includes(o?.source)&&(o.position===null||number(o.position)&&o.position>=1&&o.position<=record.limit)&&text(o.title)&&text(o.journal)&&
    (o.year===null||number(o.year))&&typeof o.metadata_incomplete==='boolean'&&typeof o.metadata_conflict==='boolean'&&
    (o.previous_sources==null||array(o.previous_sources))&&(o.date===undefined||text(o.date))&&
    (o.partial_date===undefined||typeof o.partial_date==='boolean')&&Object.hasOwn(hitTypes,o.status)&&
    validHits(o,record)&&
    (o.status==='matched')===Boolean(o.hits.length)&&text(o.reason)
}

export const returnedDOI=ref=>ref?.doi?.trim().toLowerCase().replace(/^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:\s*)/,'')||''
export function returnLinks(p) {
  const refs=new Map(p.literature.map(r=>[r.id,r])),books=new Map(ordinaryRecords(p).map(r=>[r.id,r]))
  const copies=new Map((p.curated||[]).filter(c=>c.plan_id===p.selected_plan_id).map(c=>[c.id,c]))
  function derivedFrom(book,ref) {
    const id=book.curation.reference_id
    if(id===ref.id) return true
    // An original with no DOI may have one correction, then one DOI completion.
    const prior=copies.get(id)
    return !ref.doi&&Boolean(book.doi)&&!prior?.doi&&prior?.curation?.reference_id===ref.id
  }
  return r=>{
    const ref=refs.get(r.reference_id),book=books.get(r.bibliography_id)
    const normalized=returnedDOI(ref)
    check((r.reference_id===null||ref&&ref.plan_id===p.selected_plan_id&&normalized===r.doi)&&
      (r.bibliography_id===null?!r.curated:book&&ref&&book.plan_id===p.selected_plan_id&&Boolean(book.curation)===r.curated&&
        (r.curated?derivedFrom(book,ref):book===ref))&&
      (!r.exportable||book?.bibliography_exportable===true))
    return {ref,book}
  }
}

export function verifiedRows(p,request,data) {
  const ids=request.return_ids
  const expected=returnsQuery(p,ids)
  check(expected.updated_at===request.updated_at&&expected.plan_id===request.plan_id&&data?.project_id===p.id&&
    data.plan_id===request.plan_id&&data.updated_at===request.updated_at&&same(data.return_ids,ids)&&
    array(data.warnings)&&data.counts&&Array.isArray(data.rows))
  const records=ids.map(id=>p.search_history.find(r=>r.return_id===id))
  const totals={a_only:0,both:0,b_only:0,uncertain:0},seen=new Set()
  const linked=returnLinks(p)
  const rows=data.rows.map((r,i)=>{
    check(Array.isArray(r?.a)&&Array.isArray(r.b)&&(r.a.length||r.b.length)&&
      r.a.every(o=>occurrence(o,records[0]))&&r.b.every(o=>occurrence(o,records[1]))&&
      r.side===(r.a.length?r.b.length?'both':'a_only':'b_only')&&typeof r.exportable==='boolean'&&typeof r.curated==='boolean')
    totals[r.side]++
    if(r.identity==='uncertain') {
      check(r.doi===''&&r.a.length+r.b.length===1)
      totals.uncertain++
    } else {
      check(r.identity==='doi'&&text(r.doi)&&/^10\.\d{4,9}\/[-._;()/:a-z0-9+]+$/.test(r.doi)&&!seen.has(r.doi))
      seen.add(r.doi)
    }
    const {ref,book}=linked(r)
    const all=[...r.a,...r.b]
    return {...r,i,ref,book,all,group:r.identity==='uncertain'?'uncertain':r.side,
      hit:all.some(o=>o.status==='matched')?'matched':all.some(o=>o.status==='review')?'review':'missed'}
  })
  for(const [key,n] of Object.entries(totals)) check(data.counts[key]===n)
  for(const [i,record] of records.entries()) {
    const lists=rows.map(r=>i?r.b:r.a),items=lists.flat()
    check(lists.filter(x=>x.length).length===record.return_count&&items.length===record.return_occurrences&&
      record.sources.every(s=>sourceStatus(record,s).count===items.filter(o=>o.source===s).length))
  }
  return rows
}

export function reuseSettings(record,plan,position) {
  const d=savedSearch(record,plan,providers)
  check(d&&record.plan_id===plan&&Number.isInteger(position)&&position>=0&&position<d.terms.length)
  const terms=d.terms.slice()
  terms.unshift(...terms.splice(position,1))
  return {...d,terms}
}

const time=r=>{
  const t=r.time||r.searched_at
  return Number.isFinite(Date.parse(t))?new Date(t).toLocaleString('zh-CN'):'时间未记'
}
const entryLabel=({index,row:r})=>`#${index+1} · ${r.terms[0]} · ${r.sources.map(sourceName).join('、')} · 第 ${r.page} 页 · ${time(r)}`
function selector(c,letter,other) {
  const first=letter==='a',value=first?c.ids[0]:c.ids[1]||''
  return `<label><b>${letter.toUpperCase()}</b><select id="sr-${letter}" aria-label="检索记录 ${letter.toUpperCase()}">
    ${first?'':option('','不对照 · 只看 A',value)}
    ${c.entries.filter(e=>e.row.return_id!==other).map(e=>option(e.row.return_id,entryLabel(e),value)).join('')}
    </select></label>`
}
const sourceStatus=(r,s)=>r.providers?.find(v=>v.source===s)||{}
export function outcomes(r) {
  return r.sources.map(s=>{
    const v=sourceStatus(r,s),ok=['ok','empty'].includes(v.status)
    const status=Object.hasOwn(states,v.status)?states[v.status]:'状态待查'
    const n=['ok','partial'].includes(v.status)&&number(v.count)?' '+v.count:''
    return `<span${ok?'':' class="sr-issue"'}>${esc(sourceName(s))} · ${status}${n}</span>`
  }).join('')
}
const domestic=s=>s==='cnjournals'||s.startsWith('cn_')
export function termRule(r) {
  const list=r.sources.map(s=>{
    const q=r.queries?.find(q=>q.source===s)
    const primary=domestic(s)?q?.topics?.[0]:r.terms[0]
    const use=!primary?Array.isArray(q?.topics)&&!q.topics.length?'按期刊范围，无主题词':'请回查当时的查询参数':
      s.includes('crossref')?`「${primary}」用于题名查询，不保证原词出现在题名。${q?.title_phrase?'另在本机检查中文题名。':''}`:
      s.includes('doaj')?`「${primary}」查题名，其他词查题名或摘要。`:
      `「${primary}」为首个检索条件，可与后续备选词组合，不限题名。`
    return `<small>${esc(sourceName(s))} · ${esc(use)}</small>`
  })
  return list.join('')
}

function summary(e,plan,side,pair) {
  const r=e.row,letter=side.toUpperCase(),canReuse=savedSearch(r,plan,providers)
  const title=pair?letter+' · ':''
  const times=`${r.date_from==='1000-01-01'?'不限起始年份':esc(r.date_from)} 至 ${esc(r.date_to)}`
  const journals=(r.queries||[]).filter(q=>q.issns?.length)
  const details=r.providers?.filter(v=>v.message&&v.status!=='ok')||[]
  return `<section class="sr-run" data-run="${side}">
    <div class="row between wrap"><strong>${title}记录 #${e.index+1}</strong><small>${esc(time(r))}</small></div>
    <ol>${r.terms.map((t,i)=>`<li><b>${i+1}</b>${esc(t)}</li>`).join('')}</ol>
    <div class="sr-outcomes">${outcomes(r)}</div>
    <small>第 ${esc(r.page)} 页 · 每源最多 ${esc(r.limit)} 条 · ${times}${r.journal_issn?' · ISSN '+esc(r.journal_issn):''}</small>
    <small>保留 ${r.return_occurrences} 条，整理为 ${r.return_count} 行${number(r.added)?' · 入库新增 '+r.added+' 篇':''}</small>
    <details><summary>首词作用与来源条件</summary>
      ${termRule(r)}
      ${journals.map(q=>{
        const name=esc(sourceName(q.source)),codes=q.issns.map(esc).join('、')
        return q.issns.length>4?`<details><summary>${name} · ${q.issns.length} 个目录 ISSN</summary><small>${codes}</small></details>`:
          `<small>${name} · 国内目录 ISSN　${codes}</small>`
      }).join('')}
      ${r.sources.some(domestic)?`<small>国内日期条件 · ${typeof r.include_partial_dates!=='boolean'?'原记录未注明':r.include_partial_dates?'保留可能在范围内的候选':'仅保留日期完全在范围内的题录'}</small>`:''}
      ${r.sources.includes('openalex')?`<small>OpenAlex · ${r.openalex_journals_only||r.journal_issn?'仅期刊论文和综述':'常规类型范围'}</small>`:''}
      ${r.wait_seconds?`<small>本机每路等待上限 ${esc(r.wait_seconds)} 秒</small>`:''}
      ${details.map(v=>`<small>${esc(v.message)}</small>`).join('')}
    </details>
    ${canReuse?`<div class="sr-reuse">
      ${r.terms.length>1?`<select id="sr-first-${side}" aria-label="编辑${pair?' '+letter:''}时移到首行">
        ${option(0,'调整首行 · 保留词序',0)}${r.terms.slice(1).map((t,i)=>option(i+1,'置首 · '+t,0)).join('')}</select>`:''}
      ${btn('returnsReuse',pair?'编辑 '+letter+' 条件':'复用条件再编辑','edit','text',`data-side="${side}"`)}
      ${journalEntry(r,e.index,side)}
    </div>`:'<small>条件不全，请另行填写。</small>'}
  </section>`
}

export function differences(a,b) {
  if(!b) return ''
  const out=[]
  if(!same(a.terms,b.terms)) {
    const order=same([...a.terms].sort(),[...b.terms].sort())
    out.push((order?'词序不同':'检索词不同')+(a.terms[0]!==b.terms[0]?'，首行已变':''))
  }
  if(!same(a.sources,b.sources)) out.push('来源')
  if(a.date_from!==b.date_from||a.date_to!==b.date_to) out.push('日期')
  if(a.page!==b.page) out.push('页码')
  if(a.limit!==b.limit) out.push('每源上限')
  const scope=r=>(r.queries||[]).filter(q=>q.issns?.length).map(q=>q.issns.slice().sort().join('|')).sort()
  if(a.journal_issn!==b.journal_issn||!same(scope(a),scope(b))) out.push('期刊范围')
  if(Boolean(a.include_partial_dates)!==Boolean(b.include_partial_dates)) out.push('国内日期口径')
  if(Boolean(a.openalex_journals_only)!==Boolean(b.openalex_journals_only)) out.push('OpenAlex 期刊限定')
  if(a.wait_seconds!==b.wait_seconds) out.push('本机等待上限')
  return out.length?'对照差异　'+out.join(' · '):'主要检索条件相同，索引与返回顺序可能随时间变化。'
}

function entryNotes(c) {
  const records=c.active.map(e=>e.row),pair=records.length===2
  const caveats=[]
  for(const [i,r] of records.entries()) {
    const label=pair?(i?'B':'A'):'本次',states=r.sources.map(s=>sourceStatus(r,s).status)
    const issue=states.some(k=>!['ok','empty'].includes(k))
    if(issue) {
      const completeFailure=!r.return_occurrences&&states.every(k=>!['ok','empty','partial'].includes(k))
      caveats.push((pair?label+' ':label)+(completeFailure?'未取得有效响应，不能判断有无命中。':'有来源未完整返回，请查看各路状态。'))
    } else if(!r.return_occurrences) caveats.push(label+' 本页没有可用题录，不代表没有相关论文。')
  }
  const delta=differences(...records)
  return `<div class="sr-summary${pair?' sr-pair':''}">
      ${c.active.map((e,i)=>summary(e,c.plan,i?'b':'a',pair)).join('')}
    </div>
    ${delta?`<small class="sr-delta">${esc(delta)}</small>`:''}
    ${caveats.length?`<p class="sr-issue">${caveats.join(' ')}</p>`:''}
    <small>${pair?'只比较两次实际保留的页面。同一 DOI 才算共同，':'同一 DOI 合为一行，'}无 DOI 逐条待核。外部返回不保证含原词。这里按本版重读当次题名，旧记录不补摘要。</small>
    <details class="sr-readme"><summary>计数口径与离线复核</summary>
      <p>各路返回可重复，入库新增受原文库和合并规则影响。题名只按当时的主题词核对，国内专查不把限定刊名当作主题。同一行在所选侧有任一位置含原词，即计入该词。题名命中过滤也按整行归组。摘要只列当时核过、题名未命中的额外词。「无直接命中」指各位置都未记录完整词的命中，含仅有短语片段或缺主题词的行，不能排除正文相关。</p>
      <p>同一上游的不同入口可返回相同题录。只在某一页出现无法证明另一来源没有收录。请到「一般文库 → 题名初筛」按当前题名复查。短记号如 CO 与 Co 在这里按原字样区分，初筛会提示待判断。可用「多轮汇总」记录本机筛读决定。</p>
      <p>命中不证明采用方法、收录或分区。原始条件与逐次返回可在项目报告 ZIP 中复查，分享前请检查内容。</p>
      <code>literature/search-returns.json</code>
      ${c.warnings.map(w=>`<small>${esc(w)}</small>`).join('')}
    </details>`
}

const hasIssue=o=>o.metadata_incomplete||o.metadata_conflict||o.partial_date
function occurrenceHTML(o,side,term) {
  const prior=o.previous_sources
  const sources=Array.isArray(prior)?prior.length?
    '此前同 DOI 来源 · '+prior.map(sourceName).join('、'):'检索前文库未见此 DOI':'此前身份无法核实'
  return `<div>
    <b>${side}${esc(sourceName(o.source))}${o.position===null?'':' · 页内位置 '+o.position}</b>
    <p>${esc(o.title||'未提供题名')}</p><small>${esc(o.journal||'刊名待核')} · ${esc(o.date||o.year||'日期待核')}</small>
    <small>${hitEvidence(o,term)}　${esc(o.reason)}</small>
    <small>${esc(sources)}</small>
    ${hasIssue(o)?`<small class="sr-issue">${[o.metadata_incomplete&&'题录不完整',o.metadata_conflict&&'元数据冲突',o.partial_date&&'日期边界待核'].filter(Boolean).join(' · ')}</small>`:''}
  </div>`
}

// A DOI can refer to different returned titles. Keep each location's evidence
// with its own title. A matching later location stays visible in the summary.
function hits(r,key,pair,filter) {
  const term=filter?.side===key?filter.term:null
  const list=r[key],side=pair?key.toUpperCase()+' · ':''
  const selected=o=>term&&(o.hits.includes(term)||o.abstract_hits?.includes(term))
  const show=list.slice(0,2)
  if(term&&!show.some(selected)&&list.some(selected)) show[1]=list.find(selected)
  const lines=show.map(o=>{
    const other=o.title!==r.all[0].title
    const label=esc(sourceName(o.source))+(o.position===null?'':' #'+o.position)
    return `<small class="sr-position" data-source="${esc(o.source)}" data-position="${o.position??''}">
      <b>${side}${label}</b>${other?`<span>另一题名 · ${esc(o.title||'未提供')}</span>`:''}
      ${hitEvidence(o,term)}</small>`
  })
  if(list.length>show.length) lines.push(`<small>${side}另 ${list.length-show.length} 个位置见明细</small>`)
  return lines.join('')
}

export function returnRow(r,pair,checked,pending,filter) {
  const {ref,book,i}=r,first=r.all[0],label=r.group==='uncertain'?
    (pair?(r.a.length?'A':'B')+' · ':'')+'身份待核':pair?sides[r.side]:''
  const variant=r.all.some(o=>o.title!==first.title)
  const current=book&&(book.curation||book.title!==first.title)
  const actionable=book&&r.exportable&&!checked.has(book.id)
  const attrs=`data-i="${i}"`
  const bookNote=!book?'无唯一文库对应项':!r.exportable?'当前题录不可导出':'一般文库已勾选'
  return `<article class="sr-item" data-sr-group="${r.group}" data-sr-hit="${r.hit}">
    <div class="sr-title">${label?`<span class="badge ${r.group==='uncertain'?'amber':'neutral'}">${label}</span>`:''}
      <strong id="sr-title-${i}">${esc(first.title||'题名待核')}</strong></div>
    <small>${esc(first.journal||'刊名待核')} · ${esc(first.date||first.year||'日期待核')} · ${r.doi?'DOI '+esc(r.doi):'无 DOI，不能判断是否同一篇'}</small>
    <div class="sr-hits">${hits(r,'a',pair,filter)}${hits(r,'b',pair,filter)}</div>
    ${variant||r.all.some(hasIssue)?`<small class="sr-issue">${[variant&&'来源题名不同',r.all.some(o=>o.metadata_incomplete)&&'有题录不全',r.all.some(o=>o.metadata_conflict)&&'元数据冲突',r.all.some(o=>o.partial_date)&&'日期边界待核'].filter(Boolean).join(' · ')}</small>`:''}
    ${current?`<small class="sr-current">${r.curated?'普通书目将使用校补副本':'当前文库题名不同'}　${esc(book.title)}${book.doi!==r.doi?' · '+esc(book.doi||'无 DOI'):''}</small>`:''}
    <div class="sr-line">
      <details><summary>返回明细与依据（${r.all.length}）</summary>
        ${r.a.map(o=>occurrenceHTML(o,pair?'A · ':'',filter?.side==='a'?filter.term:null)).join('')}${r.b.map(o=>occurrenceHTML(o,'B · ',filter?.side==='b'?filter.term:null)).join('')}
        ${book?`<div><b>当前一般文库${r.curated?' · 校补副本':''}</b><p>${esc(book.title)}</p>
        <small>${esc(book.authors?.join('、')||'作者待核')} · ${esc(book.journal)} · ${esc(book.date||book.year)}</small>
        <small>${esc(book.doi||'无 DOI')} · ${(book.sources||[]).map(sourceName).map(esc).join('、')}</small></div>`:''}
      </details>
      <div class="row wrap">
        ${!r.exportable&&!r.curated&&editable(ref)?btn('returnsCorrect','校补题录','edit','text',attrs):''}
        ${actionable?`<label class="check"><input type="checkbox" data-sr-pick="${i}" aria-describedby="sr-title-${i}" ${pending.get(book.id)===i?'checked':''}><span>选入普通书目</span></label>`:`<small>${bookNote}</small>`}
      </div>
    </div>
  </article>`
}

export function returnFilter(rows,group,hit,text) {
  const q=text.trim().toLowerCase()
  return rows.filter(r=>(group==='all'||r.group===group)&&(!hit||r.hit===hit)&&
    (!q||r.doi.includes(q)||r.all.some(o=>[o.title,o.journal,o.date,o.year].some(field=>String(field??'').toLowerCase().includes(q)))))
}
function filters(c) {
  const counts={all:c.rows.length}
  for(const row of c.rows) counts[row.group]=(counts[row.group]||0)+1
  const groups=c.ids.length>1?{all:'全部',...sides}:{all:'本次返回',uncertain:'身份待核'}
  if(!counts.uncertain) delete groups.uncertain
  return `<div class="sr-controls">
    <div role="group" class="row wrap" aria-label="按返回范围筛选">${Object.entries(groups).map(([k,label])=>
      btn('returnsGroup',label+' '+(counts[k]||0),'','outline',`data-group="${k}" aria-pressed="${k==='all'}"`)).join('')}</div>
    <input id="sr-find" type="search" aria-label="查找返回记录中的文字片段，不区分大小写" placeholder="文字包含（忽略大小写）" title="搜题名、刊名、年份或 DOI 的文字片段。核对原词请用下方按钮。" autocomplete="off" maxlength="180">
    <select id="sr-hit" aria-label="按题名命中筛选">${option('','所有题名','')}${Object.entries(hitTypes).map(([k,v])=>option(k,v,'')).join('')}</select>
    ${hitTools(c.facets)}
  </div>`
}

function dock(c) {
  const n=c.pending.size
  $('#sr-dock').innerHTML=`<small role="status">${n?'待加入 '+n+' 篇 · 关闭将放弃暂选。':'加入草稿后另行保存，才可下载 RIS / ENW。'}${c.checked.size?'保留一般文库原选择 '+c.checked.size+' 篇。':''}</small>
    <div class="row wrap">${n?btn('returnsClear','取消暂选','','text'):''}
    ${btn('returnsAdd','加入书目草稿'+(n?' · '+n:''),'plus','primary',n?'':'disabled')}</div>`
  for(const input of $$('[data-sr-pick]',c.root)) {
    const r=c.rows[Number(input.dataset.srPick)],index=c.pending.get(r.book.id)
    input.checked=index===r.i
    input.disabled=index!==undefined&&!input.checked
    input.nextElementSibling.textContent=input.disabled?'同一文库项已暂选':'选入普通书目'
  }
  for(const el of $$('#sr-a,#sr-b,.sr-reuse select,[data-act=returnsSwap],[data-act=returnsReuse],[data-act=returnsRetitle],[data-act=returnsCorrect]',c.root)) el.disabled=!!n
}
function draw(c,scroll=false) {
  const group=$('[data-act=returnsGroup][aria-pressed=true]',c.root)
  const pool=returnFilter(c.rows,group.dataset.group,$('#sr-hit').value,$('#sr-find').value)
  const rows=pool.filter(row=>accepts(row,c.filter))
  for(const button of $$('[data-act=returnsHit]',c.root)) {
    const facet=c.facets[button.dataset.i],count=pool.filter(r=>accepts(r,facet)).length
    button.setAttribute('aria-pressed',String(facet===c.filter))
    $('b',button).textContent=count+' 行'
    if(facet.kind==='none') $('#sr-tally').textContent=`范围内直接命中 ${pool.length-count} / ${pool.length} 行`
  }
  const pages=Math.ceil(rows.length/limit)
  c.page=Math.max(0,Math.min(c.page,pages-1))
  const pager=pages<2?'':`<div class="row wrap">
    ${btn('returnsPage','上一页','back','text',`data-delta="-1" ${!c.page?'disabled':''}`)}
    <small>${c.page+1} / ${pages}</small>${btn('returnsPage','下一页','next','text',`data-delta="1" ${c.page+1===pages?'disabled':''}`)}
  </div>`
  $('#sr-range').innerHTML=`<div class="row wrap"><small>${c.filter?esc(c.filter.label)+' · ':''}当前显示 ${rows.length} 行 / 全部 ${c.rows.length} 行</small>
    ${btn('returnsReset','清空筛选','reset','text')}</div>${pager}`
  $('#sr-rows').innerHTML=rows.slice(c.page*limit,c.page*limit+limit).map(r=>returnRow(r,c.ids.length===2,c.checked,c.pending,c.filter)).join('')||
    '<p>此范围没有条目。可切换到全部或调整本机筛选。</p>'
  $('#sr-next').innerHTML=pager
  dock(c)
  if(scroll) {
    group.focus({preventScroll:true})
    $('.sr-controls').scrollIntoView({block:'start'})
  }
}
function render(c) {
  const body=$('#sr-results',c.root)
  c.filter=null
  c.facets=hitFilters(c.active.map(e=>e.row),c.rows)
  const both=c.rows.filter(r=>r.group==='both').length
  const jump=c.rows.length?btn('returnsJump','查看 '+c.rows.length+' 行'+(c.ids.length>1?' · 共同 DOI '+both+' 个':''),'down','text sr-jump'):''
  body.innerHTML=jump+entryNotes(c)+(c.rows.length?`${filters(c)}
    <div id="sr-range" class="row between wrap" aria-live="polite"></div><div id="sr-rows"></div>
    <div id="sr-next"></div><div id="sr-dock"></div>`:'')
  if(!c.rows.length) return
  c.page=0
  $('#sr-find').oninput=$('#sr-hit').onchange=()=>{c.page=0;draw(c)}
  $('#sr-rows').onchange=event=>{
    const el=event.target,r=c.rows[Number(el.dataset.srPick)]
    if(!el.isConnected||!r?.exportable||c.checked.has(r.book.id)) return
    if(el.checked) c.pending.set(r.book.id,r.i)
    else c.pending.delete(r.book.id)
    dock(c)
  }
  draw(c)
}

export function returnsController({state,api,endpoint,dialog,reuse,correct,review,retitle}) {
  let active
  function destroy() {
    active?.abort?.abort()
    active=null
  }
  const current=c=>c&&c===active&&c.root.isConnected&&state.step===4&&state.project===c.project&&
    c.project.updated_at===c.revision&&c.project.selected_plan_id===c.plan&&c.project.id===c.pid
  async function load(c,ids,focus) {
    if(!current(c)||c.pending.size) return
    c.abort?.abort()
    c.ids=ids
    c.rows=null
    c.active=ids.map(id=>c.entries.find(e=>e.row.return_id===id))
    const op=c.abort=new AbortController()
    const pair=ids.length===2
    $('#modal-title').textContent=pair?'两次对照':'本次返回'
    c.root.innerHTML=`<div class="sr-select">
      ${selector(c,'a',ids[1])}
      ${pair?tool('returnsSwap','交换 A 与 B','swap'):''}
      ${c.entries.length>1?selector(c,'b',ids[0]):'<small>仅本次有逐条记录。再检索一次后可对照。</small>'}
    </div><div id="sr-results"><p role="status">正在本机核对逐次返回…</p></div>`
    const a=$('#sr-a'),b=$('#sr-b')
    a.onchange=()=>a.isConnected&&load(c,[a.value,...ids.slice(1)],'#sr-a')
    if(b) b.onchange=()=>b.isConnected&&load(c,b.value?[ids[0],b.value]:[ids[0]],'#sr-b')
    $(focus||'#sr-a',c.root)?.focus({preventScroll:true})
    try {
      const request=returnsQuery(c.project,ids)
      const data=await api(endpoint('/literature/returns'),request,false,op.signal)
      if(!current(c)||op!==c.abort) return
      c.rows=verifiedRows(c.project,request,data)
      c.warnings=data.warnings
      render(c)
    } catch {
      if(!current(c)||op!==c.abort) return
      c.rows=null
      $('#sr-results').innerHTML=`<p role="alert">${fail}</p>${btn('returnsRetry','在本机重新核对','reset','outline')}`
    }
  }
  function open(button) {
    if(active||state.step!==4||!button.isConnected||$('dialog').open) return
    const project=state.project,entries=resultHistory(project,providers)
    const e=entries.find(e=>e.index===Number(button.dataset.i)),pair=button.dataset.act==='returnsCompare'
    check(e&&(!pair||entries.length>1))
    const ids=pair?[entries.find(x=>x!==e).row.return_id,e.row.return_id]:[e.row.return_id]
    return view(ids,button,entries)
  }
  function view(ids,button,entries=resultHistory(state.project,providers)) {
    if(active||state.step!==4||!button?.isConnected) return
    const project=state.project,pair=ids.length===2
    check((pair||ids.length===1)&&new Set(ids).size===ids.length&&ids.every(id=>entries.some(e=>e.row.return_id===id)))
    dialog(pair?'两次对照':'本次返回','<div id="sr-root"></div>','returns-modal')
    const c=active={project,entries,trigger:button,plan:project.selected_plan_id,revision:project.updated_at,pid:project.id,
      root:$('#sr-root'),pending:new Map(),checked:new Set(state.search.library.ids)}
    return load(c,ids)
  }
  const action=fn=>b=>{
    const c=active
    if(!current(c)||!b.isConnected||!c.root.contains(b)) return
    if(!c.rows&&!['returnsRetry','returnsSwap'].includes(b.dataset.act)) return
    if(c.pending.size&&['returnsSwap','returnsReuse','returnsRetitle','returnsCorrect'].includes(b.dataset.act)) return
    return fn(c,b)
  }
  const actions={
    returnsOpen:open,returnsCompare:open,returnsRetry:action(c=>load(c,c.ids)),
    returnsSwap:action(c=>load(c,[...c.ids].reverse(),'[data-act=returnsSwap]')),
    returnsJump:action(()=>{
      $('[data-act=returnsGroup][aria-pressed=true]').focus({preventScroll:true})
      $('.sr-controls').scrollIntoView({block:'start'})
    }),
    returnsGroup:action((c,b)=>{
      for(const el of $$('[data-act=returnsGroup]',c.root)) el.setAttribute('aria-pressed',String(el===b))
      c.page=0
      draw(c)
    }),
    returnsHit:action((c,b)=>{
      const next=c.facets[b.dataset.i]
      if(!next) return
      c.filter=c.filter===next?null:next
      c.page=0
      draw(c)
    }),
    returnsReset:action(c=>{
      $('#sr-find').value=$('#sr-hit').value=''
      for(const b of $$('[data-act=returnsGroup]',c.root)) b.setAttribute('aria-pressed',String(b.dataset.group==='all'))
      c.filter=null
      c.page=0
      draw(c,true)
    }),
    returnsPage:action((c,b)=>{c.page+=Number(b.dataset.delta);draw(c,true)}),
    returnsClear:action(c=>{c.pending.clear();draw(c,true)}),
    returnsCorrect:action((c,b)=>{
      const r=c.rows[Number(b.dataset.i)]
      if(!c.pending.size&&r&&!r.curated&&editable(r.ref)) correct(c.project.literature.indexOf(r.ref),c.trigger)
    }),
    returnsRetitle:action((c,b)=>{
      const entry=c.active.find(e=>e.index===Number(b.dataset.i))
      if(entry) return retitle(entry.index,c.trigger)
    }),
    returnsReuse:action((c,b)=>{
      if(c.pending.size) return
      const side=b.dataset.side,entry=c.active[side==='a'?0:1]
      const first=Number($('#sr-first-'+side)?.value||0)
      const options=reuseSettings(entry.row,c.plan,first)
      reuse(options,entry.index,first,c.trigger)
    }),
    returnsAdd:action(c=>{
      if(!c.pending.size) return
      const books=new Set(c.rows.filter(r=>r.exportable).map(r=>r.book.id))
      const ids=[...c.pending.keys()]
      check(ids.every(id=>books.has(id)))
      review(ids)
    })
  }
  return {actions,view,destroy,get trigger(){return active?.trigger}}
}
