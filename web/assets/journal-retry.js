// Read a single saved domestic query. The service owns journal resolution,
// vocabulary and request equivalence. Only reviewed options reach the editor.
import {$,$$,btn,esc,warnings} from './ui.js'
import {domesticSources} from './domestic-dates.js'
import {resultHistory} from './search-pages.js'
import {sourceRequest} from './search-source.js'
import {publicLines} from './terms.js'

const routes={cn_crossref:'crossref',cnjournals:'openalex',cn_doaj:'doaj'}
const labels={cn_crossref:'国内 · Crossref',cnjournals:'国内 · OpenAlex',cn_doaj:'国内 · DOAJ'}
const allowed=['ok','partial','empty']
const statuses=[...allowed,'timeout','rate_limited','auth_error','error','skipped']
const list=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const count=x=>Number.isSafeInteger(x)&&x>=0
const text=x=>typeof x==='string'&&x.length<=2048
const check=ok=>{if(!ok) throw Error('无法对应原检索记录、期刊或新条件。请重开项目核对，或返回普通检索。')}
const compact=s=>s.trim().replace(/\s+/gu,' ')
const join=a=>a.map(esc).join(' · ')
const dates=d=>`${d.date_from==='1000-01-01'?'不限起始年份':esc(d.date_from)} 至 ${esc(d.date_to)}`
const conditions=d=>`${dates(d)} · ${d.include_partial_dates?'保留日期部分重叠的候选':'只保留日期完全落在范围内的题录'} · 每页最多 ${d.limit} 条`
const focus=node=>{node.focus({preventScroll:true});node.scrollIntoView({block:'nearest'})}

function scope(row) {
  if(row?.kind!=='online'||!Array.isArray(row.sources)||!row.sources.some(s=>domesticSources.includes(s))) return ''
  if(row.sources.length!==1) return '同刊换词限单一国内索引。多来源可按索引单独带入。'
  const q=row.queries?.[0]
  if(row.queries?.length!==1||q?.source!==row.sources[0]||!row.return_id) return '缺原请求或逐次清单，不能同刊换词。'
  if(!Array.isArray(q.issns)||q.issns.length!==1||!Array.isArray(q.topics)||!q.topics.length)
    return '同刊换词需在国内目录中限定一种期刊并填写主题。'
  if(typeof row.include_partial_dates!=='boolean') return '旧记录缺日期待核选项，请回到普通检索中重新选择。'
  return true
}
export function journalCaption(row) {
  return scope(row)===true?`<b class="jr-caption">${join(row.terms)}</b> · `:''
}
export function journalEntry(row,index,side='',usable=true) {
  const available=scope(row)
  if(available!==true) return !side&&available?`<small class="jr-note">${available}</small>`:''
  if(!usable) return '<small class="jr-note">需要当前方案唯一且完整的检索记录才能同刊换词。</small>'
  return btn(side?'returnsRetitle':'journalRetry','同刊换词','swap','text',
    `data-i="${index}" aria-haspopup="dialog" aria-label="同刊换词 · 记录 #${index+1}"${side?` data-side="${side}"`:''}`)
}

export function retryRequest(p,index,providers) {
  const r=p.search_history?.[index]
  check(scope(r)===true&&resultHistory(p,providers).some(e=>e.index===index))
  const {plan_id,updated_at}=sourceRequest(p,index,r.sources[0],providers)
  return {index,return_id:r.return_id,plan_id,updated_at}
}
export function retryTopics(inputs,original) {
  if(inputs.length!==original.length||inputs.some(w=>!w.trim())) throw Error('请填好每个主题，保留原来的主题数和次序。')
  const values=publicLines(inputs.join('\n')).map(({term})=>compact(term))
  if(values.length!==inputs.length||new Set(values).size!==values.length) throw Error('请让各行主题不同，每项只写一行。')
  if(list(values,original)) throw Error('请先修改至少一个主题。')
  return values
}

function verifyOutcome(row,d) {
  const src=row.sources[0],providers=row.providers
  check(d?.source===src&&d.upstream===routes[src]&&row.queries[0].upstream===d.upstream&&
    providers?.length===1&&providers[0].source===src)
  const out=d.outcome,p=providers[0]
  check(statuses.includes(out?.status)&&out.status===p.status&&text(out.summary)&&out.summary&&count(out.count))
  for(const k of ['count','imprecise_dates','incomplete_records'])
    check((out[k]==null||count(out[k]))&&(p[k]==null||p[k]===out[k]))
  const stats=out.date_stats
  check(stats==null?!p.date_stats:['checked','excluded','partial'].every(k=>count(stats[k])&&stats[k]===p.date_stats?.[k]))
}

const sameConditions=(a,b)=>a.page===b.page&&a.limit===b.limit&&a.date_from===b.date_from&&a.date_to===b.date_to&&
  a.include_partial_dates===b.include_partial_dates
function expected(d,terms,page) {
  return {terms,sources:[...d.sources],date_from:d.date_from,date_to:d.date_to,
    limit:d.limit,page,include_partial_dates:d.include_partial_dates}
}
function checkOptions(v,want) {
  check(v&&list(v.terms,want.terms)&&list(v.sources,want.sources)&&sameConditions(v,want)&&
    Object.keys(v).every(k=>Object.hasOwn(want,k)))
}
export function checkedRetry(p,q,v,providers,catalog) {
  const request=retryRequest(p,q.index,providers),r=p.search_history[q.index],query=r.queries[0]
  check(v?.project_id===p.id&&Object.entries(request).every(([k,value])=>v[k]===value&&q[k]===value))
  const found=catalog.filter(item=>item.issn===query.issns[0])
  check(found.length===1&&v.journal?.issn===found[0].issn&&v.journal.name===found[0].name&&
    v.journal.english_name===found[0].english_name&&list(v.topics,query.topics)&&v.topics.every(text)&&
    Array.isArray(v.warnings)&&v.warnings.every(text)&&Array.isArray(v.rows)&&v.rows.length===v.topics.length)
  verifyOutcome(r,v)
  check(allowed.includes(v.outcome.status))
  checkOptions(v.original,expected(r,r.terms,r.page))
  for(const [i,row] of v.rows.entries())
    check(row.index===i&&text(row.reason)&&Array.isArray(row.suggestions)&&row.suggestions.every(s=>
      ['equivalent','related'].includes(s.kind)&&text(s.text)&&s.text.trim()&&[...s.text].length<=96&&
      Array.isArray(s.ids)&&s.ids.every(text)))
  check(count(v.omitted)&&Array.isArray(v.previous)&&v.previous.length<=12)
  if(!q.topics) {
    check(v.options===null&&!v.previous.length&&!v.omitted)
    return v
  }
  check(list(q.topics,retryTopics(q.topics,query.topics)))
  // Retain the original journal label or ISSN exactly where it appeared.
  const terms=r.terms.map(t=>{
    const pos=query.topics.indexOf(compact(t))
    return pos<0?t:q.topics[pos]
  })
  check(query.topics.every(t=>r.terms.some(s=>compact(s)===t)))
  checkOptions(v.options,expected(r,terms,1))
  const entries=resultHistory(p,providers),seen=new Set([q.index])
  for(const h of v.previous) {
    const item=entries.find(e=>e.index===h.index)?.row
    check(item&&scope(item)===true&&!seen.has(h.index)&&item.return_id===h.return_id&&
      item.queries[0].issns[0]===v.journal.issn&&list(h.topics,item.queries[0].topics)&&list(h.topics,q.topics)&&
      sameConditions(h,item)&&typeof h.same==='boolean'&&
      Array.isArray(h.differences)&&h.differences.every(text)&&h.same===(h.differences.length===0)&&
      (!h.same||h.source===v.source&&sameConditions(h,v.options)))
    sourceRequest(p,h.index,h.source,providers)
    verifyOutcome(item,h)
    seen.add(h.index)
  }
  return v
}

function outcome(o) {
  return `<p>${esc(o.summary)}</p>`
}
function topicFields(v) {
  return v.rows.map(({index:i,suggestions,reason})=>{
    const choices=kind=>suggestions.map((s,j)=>s.kind===kind?
      btn('jrPick',esc(s.text),'','outline',`data-i="${i}" data-choice="${j}" aria-pressed="false"`):'').join('')
    const exact=choices('equivalent'),related=choices('related')
    return `<section class="jr-field">
      <label for="jr-word-${i}">主题 ${i+1} · 原词「${esc(v.topics[i])}」</label>
      <input id="jr-word-${i}" data-jr-word value="${esc(v.topics[i])}" autocomplete="off" spellcheck="false" autocapitalize="off">
      ${exact?`<div class="row wrap jr-exact"><small>对应译词</small>${exact}</div>`:''}
      ${reason?`<small>${esc(reason)}</small>`:''}
      ${related?`<details><summary>相关查法 · 会改变范围</summary><div class="row wrap">${related}</div></details>`:''}
    </section>`
  }).join('')
}

function editor(v,row) {
  return `<section class="article-restored" id="jr-original">
    <div class="row between wrap"><strong>#${v.index+1} · ${esc(v.journal.name)}</strong><span class="badge">本机核对</span></div>
    <small>${labels[v.source]} · ISSN ${esc(v.journal.issn)} · 第 ${v.original.page} 页${v.outcome.status==='empty'?' · 保留 0 条':''}</small>
    ${outcome(v.outcome)}
    <small>${conditions(v.original)}</small>
    <details><summary>原词与索引条件</summary>
      <p>${join(v.original.terms)}</p><small>${esc(v.journal.english_name)}</small>
      <small>${v.source==='cn_crossref'?'首个主题查题名。中文首词还要在本机核对题名。':v.source==='cn_doaj'?'首个主题查题名，其余查题名或摘要。':'首个主题不限题名，索引可能扩展备选词。'} 空页不能证明没有相关论文。</small>
      ${warnings(v.warnings)}
    </details>
  </section>
  <div id="jr-fields">${topicFields(v)}</div>
  <small>仅改公开主题，点词即替换，也可手填。勿填凭据、路径或结构。换词回第 1 页，等待上限${row.wait_seconds===30?'从 30 秒恢复为':''} 10 秒。</small>
  <div class="row wrap between jr-actions">
    ${btn('jrReset','还原原词','reset','text','disabled')}
    ${btn('jrCheck','核对改词与历史','','primary','disabled')}
  </div>
  <div id="jr-review"></div>`
}

function prior(h,i) {
  const result=allowed.includes(h.outcome.status)
  return `<article data-jr-round="${h.index}">
    <div class="row wrap between"><strong>#${h.index+1} · ${labels[h.source]}</strong>
      <span class="badge ${h.same?'':'neutral'}">${h.same?'同条件':'条件不同'}</span></div>
    ${outcome(h.outcome)}
    ${h.same?'':`<small>差在${h.differences.map(esc).join('、')}。第 ${h.page} 页 · ${conditions(h)}</small>`}
    ${result?btn('jrCompare','与原轮两次对照','swap','text',`data-i="${i}" aria-label="与原轮两次对照 · 记录 #${h.index+1}"`):''}
  </article>`
}
export function checkedPanel(v,q,shown=[]) {
  const other=v.previous.filter(h=>h.same&&allowed.includes(h.outcome.status)).length
  const note=other?(v.omitted?'所列记录中，':'')+'同条件已查 '+other+' 轮，可先对照。':
    v.previous.length?'有同刊同词记录，请核对条件和来源状态。':'可复盘的记录中尚未找到同刊同词的轮次。'
  return `<section tabindex="-1" id="jr-checked">
    <strong>${esc(v.journal.name)} · ${labels[v.source]}</strong>
    <p>原主题　${join(v.topics)}<br>改为　<b>${join(q.topics)}</b></p>
    <small>第 ${v.original.page} 页 → 第 1 页 · ${conditions(v.options)} · 本次 10 秒</small>
    ${warnings(v.warnings.filter(w=>!shown.includes(w)))}
    <p>${note}</p>
    <div class="row between wrap">
      <small>带入临时草稿会撤销本项目旧检索预览。默认匿名，需重新预览并同意才联网。</small>
      ${btn('jrApply','带入检索','next','primary')}
    </div>
  </section>
  ${v.previous.length?`<div id="jr-history">${v.previous.slice(0,3).map(prior).join('')}
    ${v.previous.length>3?`<details><summary>另有 ${v.previous.length-3} 轮</summary>${v.previous.slice(3).map((h,i)=>prior(h,i+3)).join('')}</details>`:''}
    ${v.omitted?`<small>另有 ${v.omitted} 轮未展开，可在检索记录中查阅。</small>`:''}
  </div>`:''}`
}

export function appliedNotice(v) {
  return `<div id="jr-applied" class="article-restored">
    <div class="row between wrap"><strong>从 #${v.index+1} 换词 · ${esc(v.journal.name)}</strong>
      ${btn('sourceBack','返回原草稿','back','text')}</div>
    <small>带入时为 ${labels[v.source]} 第 1 页。请核对下方实际条件。关闭会放弃临时编辑，原草稿保留。</small>
  </div>`
}

export function journalRetry({state,api,endpoint,providers,dialog,edit,compare}) {
  let active
  function destroy() {
    active?.op?.abort()
    active=null
  }
  const live=c=>active===c&&c.root.isConnected&&state.step===4&&state.project===c.project&&
    c.project.updated_at===c.revision&&c.plan===c.project.selected_plan_id
  const fields=c=>$$('[data-jr-word]',c.root)
  const values=c=>fields(c).map(el=>el.value)
  function update(c) {
    if(!live(c)||!c.initial) return
    c.op?.abort()
    c.op=null
    c.checked=null
    c.root.setAttribute('aria-busy','false')
    $('#jr-review',c.root).replaceChildren()
    const unchanged=list(values(c),c.initial.topics)
    $('[data-act=jrCheck]',c.root).disabled=unchanged
    $('[data-act=jrReset]',c.root).disabled=unchanged
    for(const button of $$('[data-act=jrPick]',c.root)) {
      const {i,choice}=button.dataset
      const next=c.initial.rows[i].suggestions[choice].text
      button.setAttribute('aria-pressed',String($('#jr-word-'+i,c.root).value===next))
    }
  }
  function message(c,reason) {
    const area=$('#jr-review',c.root)
    area.innerHTML=`<p role="alert" tabindex="-1">${esc(reason)}</p>`
    focus(area.firstElementChild)
  }
  async function request(c,stage) {
    if(!live(c)||c.op) return
    const initial=stage==='open',apply=stage==='apply',area=$('#jr-review',c.root)
    const op=c.op=new AbortController()
    const current=()=>live(c)&&op===c.op
    const prior=c.checked
    c.checked=null
    c.root.setAttribute('aria-busy','true')
    area.innerHTML='<small role="status">正在本机核对期刊、主题和历史记录…</small>'
    const button=$('[data-act=jrCheck]',c.root)
    if(button) button.disabled=true
    try {
      const q=retryRequest(c.project,c.index,providers)
      if(!initial) {
        q.topics=retryTopics(values(c),c.initial.topics)
        if(apply) {
          check(prior&&list(q.topics,prior.topics))
          q.apply=true
        }
      }
      const reply=await api(endpoint('/literature/journal-retry'),q,false,op.signal)
      if(!current()) return
      const v=checkedRetry(c.project,q,reply,providers,state.boot.cnjournals)
      if(initial) {
        c.initial=v
        $('#jr-form',c.root).innerHTML=editor(v,c.project.search_history[c.index])
        focus(fields(c)[0])
        return
      }
      check(list(q.topics,retryTopics(values(c),v.topics)))
      if(apply) {
        checkOptions(v.options,prior.options)
        return edit(v,c.trigger)
      }
      c.checked={...v,topics:q.topics}
      area.innerHTML=checkedPanel(v,q,c.initial.warnings)
      focus($('#jr-checked',area))
    } catch(e) {
      if(!current()) return
      const reason=e.httpStatus===409?'这条记录无法按当前项目复用。'+e.message:e.message
      message(c,reason+' 原检索草稿保留。')
    } finally {
      if(current()) {
        c.op=null
        c.root.setAttribute('aria-busy','false')
        if(button) button.disabled=list(values(c),c.initial.topics)
      }
    }
  }
  function open(index,trigger) {
    const project=state.project
    if(active||!trigger?.isConnected||state.step!==4||!project?.selected_plan_id) return
    dialog('同刊换词',`<div class="stack" id="jr-root">
      <div id="jr-form"><div id="jr-review"></div></div>
      <div class="row between wrap">
        ${btn('sourceBack','返回原草稿','back','text')}
        ${btn('close','放弃换词','','outline')}
      </div>
    </div>`,'discovery jr-modal')
    const c=active={trigger,index,project,revision:project.updated_at,plan:project.selected_plan_id,root:$('#jr-root')}
    c.root.oninput=({target})=>{if(target.matches('[data-jr-word]')) update(c)}
    c.root.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing&&e.keyCode!==229&&e.target.matches('[data-jr-word]')) {
        e.preventDefault()
        const button=$('[data-act=jrCheck]',c.root)
        if(!button.disabled) button.click()
      }
    }
    return request(c,'open')
  }
  function act(button) {
    const {act:action,i,choice}=button.dataset,index=Number(i)
    if(action==='journalRetry'&&!$('dialog').open) return open(index,button)
    const c=active
    if(!c||!live(c)||!c.root.contains(button)||!c.initial) return
    if(action==='jrReset') {
      fields(c).forEach((el,n)=>el.value=c.initial.topics[n])
      update(c)
      return focus(fields(c)[0])
    }
    if(action==='jrPick') {
      const pick=c.initial.rows[index]?.suggestions[Number(choice)]
      if(!pick) return
      const target=fields(c)[index]
      target.value=pick.text
      update(c)
      focus(target)
      return
    }
    if(action==='jrCheck') return request(c,'check')
    if(!c.checked||!list(c.checked.topics,values(c).map(compact))) return
    if(action==='jrApply') return request(c,'apply')
    if(action==='jrCompare') {
      const h=c.checked.previous[index]
      if(h&&allowed.includes(h.outcome.status)) return compare([c.initial.return_id,h.return_id],c.trigger)
    }
  }
  return {open,act,destroy,get trigger(){return active?.trigger}}
}
