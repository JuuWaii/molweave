// Received packages live only in this dialog. In particular there is no
// project, draft, stored selection, export or AI context in this reader.
import {$,btn,esc,icon,option} from './ui.js'
import {checksum,fileHash} from './report-check.js'
import {sha} from './precision.js'
import {supportedFrom} from './releases.js'
import {providers,sourceName} from './discovery.js'
import {states} from './search-returns.js'
import {decisionStates,decisionReasons,allowedDecision} from './screening-decisions.js'
import {byRound,bySource,checkSummaryCounts,historyItem,pager,pageSize,summaryFilter,upstream} from './search-summary.js'

const kinds={summary:supportedFrom('0.80.0'),screening:supportedFrom('0.81.0')}
const maxBytes=32*1024**2
const invalid='未能核实结果与这份 ZIP 一致，请重新选择并核对。'
const check=ok=>{if(!ok) throw Error(invalid)}
const positive=n=>Number.isSafeInteger(n)&&n>0
const plain=s=>typeof s==='string'&&s.length<=4096
const lines=a=>Array.isArray(a)&&a.length<=100&&a.every(plain)

export function receiveFileError(files) {
  const f=files?.[0]
  if(files?.length!==1||!positive(f?.size)||!plain(f.name)||!/\.zip$/i.test(f.name))
    return '请选一份非空的 .zip 原包，无需解压。'
  return f.size>maxBytes?'原包超过 32 MiB，请发件人分批导出。':''
}

// The service replays and checks the archive. Independently reconcile the
// public totals, original order and per-row decisions before rendering.
export function verifiedReceipt(v,{version,hash,bytes,expected,privateAllowed,a}) {
  check(v?.version===version&&typeof v.kind==='string'&&Object.hasOwn(kinds,v.kind)&&kinds[v.kind].includes(v.package_version)&&
    positive(bytes)&&bytes<=maxBytes&&v.bytes===bytes&&sha(hash)&&v.sha256===hash&&sha(v.summary_sha256)&&
    v.compared===Boolean(expected)&&(!expected||expected===hash)&&v.file_count===(v.kind==='screening'?16:14))
  const d=v.summary,s=v.screening
  check(d?.format==='molweave.search-summary.v1'&&d.version===v.package_version&&
    [d.rounds,d.rows,d.sources,d.upstreams].every(Array.isArray)&&lines(d.warnings)&&
    d.rounds.length>=2&&d.rounds.length<=12&&d.sources.length<=7&&d.upstreams.length<=7)
  let previous=0,budget=0
  for(const r of d.rounds) {
    check(positive(r.history_number)&&r.history_number>previous&&lines(r.terms)&&
      [r.time,r.date_from,r.date_to,r.journal_issn].every(plain)&&
      [r.page,r.limit,r.wait_seconds].every(positive)&&r.limit<=50&&
      [r.openalex_journals_only,r.include_partial_dates].every(x=>typeof x==='boolean')&&
      Array.isArray(r.providers)&&r.providers.length>0&&r.providers.length<=7&&
      new Set(r.providers.map(p=>p.source)).size===r.providers.length)
    for(const p of r.providers) {
      check(plain(p.source)&&Object.hasOwn(providers,p.source)&&p.upstream===upstream(p.source)&&
        plain(p.status)&&Object.hasOwn(states,p.status)&&lines(p.topics)&&
        Number.isSafeInteger(p.count)&&p.count>=0&&p.count<=r.limit)
      budget+=p.count
    }
    previous=r.history_number
  }
  check(budget<=4200&&d.rows.length<=budget)
  checkSummaryCounts(d,budget)
  if(v.kind==='summary') {
    check(!a&&s===null)
    return v
  }
  check(privateAllowed===true&&Array.isArray(s?.entries)&&s.entries.length===d.rows.length)
  const counts={unread:0,review:0,keep:0,exclude:0}
  for(const [i,e] of s.entries.entries()) {
    check(e?.row_number===i+1&&Object.keys(e).length===3&&allowedDecision(e.status,e.reason))
    counts[e.status]++
  }
  check(counts.unread<s.entries.length&&Object.keys(s.counts).length===4&&
    Object.keys(counts).every(k=>counts[k]===s.counts[k]))
  if(a) {
    check(a.kind==='screening'&&a.summary_sha256===v.summary_sha256&&a.package_version===v.package_version&&
      d.rows.length===a.summary.rows.length&&JSON.stringify(a.summary.rounds)===JSON.stringify(d.rounds))
    // Compare one row at a time. Never join by normalized title or DOI, even
    // for two records from the same search with the same displayed title.
    check(d.rows.every((r,i)=>JSON.stringify(r)===JSON.stringify(a.summary.rows[i])))
    // Byte-identical ZIPs cannot carry different decisions.
    if(a.sha256===v.sha256) check(a.bytes===v.bytes&&s.entries.every((e,i)=>{
      const first=a.screening.entries[i]
      return e.status===first.status&&e.reason===first.reason
    }))
  }
  return v
}

export function receivedRows(a,b) {
  return a.summary.rows.map((r,i)=>{
    const left=a.screening?.entries[i],right=b?.screening.entries[i]
    return {...r,number:i+1,left,right,
      statusChanged:!!right&&left.status!==right.status,
      reasonChanged:!!right&&left.reason!==right.reason,
      pending:left?.status==='unread'||right?.status==='unread'}
  })
}
const differences={
  all:()=>true,changed:r=>r.statusChanged||r.reasonChanged,status:r=>r.statusChanged,
  reason:r=>r.reasonChanged,pending:r=>r.pending,same:r=>!r.statusChanged&&!r.reasonChanged
}
export function filterReceived(rows,n,f) {
  const {side,status,reason,difference='all'}=f
  return summaryFilter(rows,n,f).filter(r=>{
    if(!differences[difference](r)) return false
    if(!status&&!reason) return true
    // When both filters are set they have to describe the same decision.
    const match=e=>e&&(!status||e.status===status)&&(!reason||e.reason===reason)
    return (side!=='b'&&match(r.left))||(side!=='a'&&match(r.right))
  })
}

function chooseControl(id,label,choices) {
  return `<select id="rx-${id}" aria-label="${label}" autocomplete="off">${choices.map(([k,v])=>option(k,v,'')).join('')}</select>`
}
function decisionFilters(a,b,rows) {
  if(!a.screening) return ''
  const pairs=b?[
    ['all','全部对照'],['changed','任一差异'],['status','状态不同'],['reason','理由不同'],
    ['pending','至少一份未处理'],['same','状态与理由相同']
  ].map(([k,label])=>[k,label+' '+rows.filter(differences[k]).length]):null
  return `<div class="row wrap">
    ${b?chooseControl('difference','对照差异',pairs)+chooseControl('side','状态和理由适用于',[['','A 或 B'],['a','只查 A'],['b','只查 B']]):''}
    ${chooseControl('status','人工筛读状态',[['','全部状态'],...Object.entries(decisionStates)])}
    ${chooseControl('reason','人工筛读理由',[['','全部理由'],...Object.entries(decisionReasons).filter(([k])=>k)])}
  </div>`
}
function filters(a,b,rows) {
  const d=a.summary
  return `<div id="rx-filters" class="sr-controls">
    <div class="row wrap">
      <input id="rx-find" type="search" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="300"
        placeholder="原题名或 DOI" aria-label="查各次原题名或 DOI">
      ${chooseControl('group','按汇总分类',[['all','全部题录'],['unique','单轮独有'],['shared','多轮出现'],['every','每轮都有'],['uncertain','无 DOI 待核'],['variant','题名有别'],['first','轮次首见 DOI']])}
      ${chooseControl('round','检索原编号',[['','全部轮次'],...d.rounds.map(r=>[r.history_number,'#'+r.history_number+' '+(r.terms[0]||'')])])}
      ${chooseControl('source','按检索入口',[['','全部入口'],...d.sources.map(g=>[g.source,sourceName(g.source)])])}
    </div>
    ${decisionFilters(a,b,rows)}
    <div class="row between wrap"><small id="rx-count" role="status"></small>
    ${btn('rxReset','重置筛选','reset','text')}<div id="rx-pages"></div></div>
  </div>
  <div id="rx-list"></div><div id="rx-next" class="row end"></div>`
}
function decisionTotals(key,s) {
  return `<div class="row wrap rx-totals"><strong>${key} 的筛读</strong>
    ${Object.entries(decisionStates).map(([k,label])=>`<span>${label} <b>${s.counts[k]}</b></span>`).join('')}</div>`
}
function digest(a,b,rows) {
  if(!a.screening) return '<small>公开汇总只含检索条件和保留的题录位置，无法判断是否已筛读。</small>'
  return `<div class="rx-decisions">${decisionTotals('A',a.screening)}
    ${b?decisionTotals('B',b.screening)+`<div class="row wrap between">
      <strong>${rows.filter(differences.changed).length} 行有差异 · ${rows.filter(differences.pending).length} 行仍有未处理</strong>
      ${btn('rxChanged','只看差异','','outline')+btn('rxPending','查看未处理','','text')}</div>
      <small>${a.sha256===b.sha256?'两份整包完全相同。':''}summary.json 摘要一致，按原行号对照。无法证明由不同人作出，不判定谁对谁错。</small>`:''}
    <small>私人决定只供本次查看。拟保留不代表入选普通书目，排除也不能否定研究结论。</small>
  </div>`
}
function overview(a,b,rows) {
  const d=a.summary,m=d.counts
  const issues=d.rounds.filter(r=>r.providers.some(v=>!['ok','empty'].includes(v.status))).map(r=>'#'+r.history_number)
  const sharedRoutes=d.upstreams.filter(g=>g.sources.length>1)
  const metrics=[[m.doi_count,'不同 DOI'],[m.unique_dois,'单轮独有'],[m.shared_dois,'多轮出现'],[m.all_dois,'每轮都有'],[m.uncertain,'无 DOI 位置']]
  return `<div class="row wrap between"><strong>${m.round_count} 轮检索 · 保留 ${m.occurrences} 个位置</strong>
    <small>包内一致不证明作者身份、真实检索或引用资格。</small></div>
    <div class="ss-metrics">${metrics.map(([n,label])=>`<span><b>${n}</b> ${label}</span>`).join('')}</div>
    ${digest(a,b,rows)}
    ${issues.length?`<small class="sr-issue">${issues.join('、')} 有入口需复查。部分可用、失败或未发送均不等于未命中。</small>`:''}
    <details id="rx-rounds" ${rows.length?'':'open'}><summary>逐轮核对 · 原检索词、日期、页码与首见 DOI</summary>
      <small>首见指所选较早轮次未出现，独有指只在这一轮出现。点 + 数字定位首见条目。保留位置包括同一轮的重复命中。</small>
      <div class="ss-rounds">${d.rounds.map(r=>byRound(r,'rxFirst')).join('')}</div>
    </details>
    <details id="rx-sources"><summary>来源和状态 · ${d.sources.length} 个入口 / ${d.upstreams.length} 个上游</summary>
      <small>国内和通用入口可能共用上游。按入口统计请求状态，轮数和 DOI 不跨入口相加。</small>
      ${sharedRoutes.map(g=>`<small>${g.sources.map(k=>esc(sourceName(k))).join('、')} 共用上游 ${esc(sourceName(g.upstream))}。</small>`).join('')}
      ${d.sources.map(bySource).join('')}<b>按上游去重</b>${d.upstreams.map(bySource).join('')}
      ${d.warnings.map(t=>`<small>${esc(t)}</small>`).join('')}
    </details>
    <small>仅看所选页。无 DOI 的每个位置独立。请另核原文方法、SCIE、JCR JIF 和中科院分区。</small>
    ${rows.length?filters(a,b,rows):'<p>本批没有保留题录。请展开轮次区分空页、失败和未请求。</p>'}`
}
function decision(key,e) {
  return `<div><b>${key}</b> ${decisionStates[e.status]}<span>${e.status==='unread'?'':' · '+decisionReasons[e.reason]}</span></div>`
}
export function receivedCard(r,filter) {
  const q=(filter.query||'').trim().normalize('NFKC').toLowerCase(),n=Number(filter.round)
  const hits=r.occurrences
  const shown=hits.find(o=>(!n||o.history_number===n)&&(!filter.source||o.source===filter.source)&&
    (!q||r.doi.includes(q)||o.title.normalize('NFKC').toLowerCase().includes(q)))||hits[0]
  return `<article class="sr-item" data-rx-row="${r.number}">
    <div class="sr-title"><small>汇总行 ${r.number}</small>
      ${r.title_conflict?'<span class="badge amber">题名有别</span>':''}
      <strong>${esc(shown.title||'题名待核')}</strong></div>
    <small>${r.doi?'DOI '+esc(r.doi):'无 DOI · 独立位置'} · ${r.round_count} 轮出现 · ${hits.length} 个位置</small>
    <small>#${shown.history_number} · ${esc(sourceName(shown.source))} · ${shown.position===null?'未记录页内位置':'页内位置 '+shown.position} · ${esc(shown.journal||'刊名待核')} · ${esc(shown.date||'日期待核')}</small>
    ${r.left?`<div class="rx-labels">${decision('A',r.left)}${r.right?decision('B',r.right):''}
      ${r.statusChanged||r.reasonChanged?`<span class="sr-issue">${[r.statusChanged&&'状态不同',r.reasonChanged&&'理由不同'].filter(Boolean).join('、')}</span>`:''}</div>`:''}
    <div class="sr-line"><details><summary>原题名与位置（${hits.length} 次）</summary>${hits.map(historyItem).join('')}</details></div>
  </article>`
}

function slot(key) {
  const second=key==='b',name=key.toUpperCase(),id='rx-'+key+'-'
  return `<section id="rx-${key}" aria-label="核对 ${name}">
    <div id="${id}view"></div>
    <div class="row wrap report-pick">
      <label class="outline">${icon('archive')}<span id="${id}label"></span>
        <input id="${id}zip" type="file" accept=".zip,application/zip" autocomplete="off" aria-describedby="${id}source"></label>
      <small id="${id}source" role="status"></small>
      <button id="${id}clear" type="button" class="text">${second?'退出对照，保留 A':'清除全部'}</button>
    </div>
    <div id="${id}options">
      ${second?'<small>仅接受同一份 summary.json 的私人筛读包。核对 B 时会附上 A 的公开汇总摘要。退出对照只保留 A。</small>':''}
      <label for="${id}expected">${name} · 另行收到的整包 SHA-256 <span class="optional">可选</span></label>
      <input id="${id}expected" type="text" autocomplete="off" autocapitalize="off" spellcheck="false"
        placeholder="64 位十六进制字符" aria-describedby="${id}tip">
      <small id="${id}tip"></small>
      <div class="report-confirm">
        <label class="check"><input id="${id}private" type="checkbox" autocomplete="off" disabled>
          已获准在本机查看 ${name} 中的私人决定与理由${second?'（对照必选）':'（仅私人筛读包需选）'}</label>
        <label class="check"><input id="${id}consent" type="checkbox" autocomplete="off" disabled>
          我有权使用这份 ZIP，同意本机服务只在内存中核对 ${name}。</label>
        <button type="button" class="primary" id="${id}run" disabled>${second?'核对 B 并对照':'开始核对 A'}</button>
      </div>
    </div>
    <div id="${id}progress" role="status"></div>
    <button type="button" class="outline" id="${id}cancel" hidden>取消等待</button>
    <div id="${id}error" role="alert" tabindex="-1"></div>
  </section>`
}
function picker() {
  return `<div id="rx">
    <div id="rx-intro">
      <p>收到多轮汇总或私人筛读 ZIP？先核对原包，再按原编号查看检索页和题录。</p>
      <small>支持 0.80.0 起的公开汇总、0.81.0 起的私人筛读，至当前版本。完整项目报告请用「核对报告 ZIP」。</small>
      <small>每份最多 32 MiB，展开最多 64 MiB。无需原项目。不写入文库、不外发、不执行文件。关闭即清除。</small>
    </div>
    ${slot('a')}
    <div id="rx-offer" hidden>${btn('rxCompare','对照另一份私人筛读包','swap','outline')}</div>
    <div id="rx-second" hidden></div>
    <div id="rx-result"></div></div>`
}
function verdict(key,v) {
  return `<div class="report-verdict">
    <div class="row wrap between"><strong id="rx-${key}-verdict" tabindex="-1">${icon(v.screening?'lock':'check',16)}
      ${key.toUpperCase()} · ${v.screening?'私人筛读':'公开汇总'} · ${esc(v.package_version)}</strong>
      <strong class="${v.compared?'match':'unchecked'}">${v.compared?'独立提供的 SHA-256 一致':'未提供独立摘要'}</strong></div>
    <details><summary>原包 ${v.file_count} 项 · 包内校验一致 · 查看摘要</summary>
      <small>整包 SHA-256</small><code>${v.sha256}</code>
      <small>summary.json SHA-256</small><code>${v.summary_sha256}</code>
    </details></div>`
}

async function readPackage(file,ctx,token,signal) {
  let response
  try {
    response=await fetch('/api/screening/check',{method:'POST',signal,body:file,
      mode:'same-origin',credentials:'same-origin',redirect:'error',cache:'no-store',referrerPolicy:'same-origin',
      headers:{'Content-Type':'application/zip','X-MolWeave-Token':token,'X-MolWeave-Check':'confirm',
        ...(ctx.privateAllowed?{'X-MolWeave-Private':'confirm'}:{}),
        ...(ctx.expected?{'X-MolWeave-SHA256':ctx.expected}:{}),
        ...(ctx.a?{'X-MolWeave-Summary':ctx.a.summary_sha256}:{})}})
  } catch {throw Error('本机核对未完成。请检查文件和服务后重新核对。')}
  const data=await response.json().catch(()=>null)
  if(!response.ok) {
    const message=data?.error
    if([400,403,409,411,413,415,422].includes(response.status)&&plain(message)&&message&&message.length<=512)
      throw Error(message)
    throw Error(`本机服务暂未完成核对（HTTP ${response.status}），请稍后重试。`)
  }
  try {return verifiedReceipt(data,ctx)} catch {throw Error(invalid)}
}

const get=(s,k)=>$('#rx-'+s.key+'-'+k,s.root)
const field=(c,k)=>$('#rx-'+k,c.root)
function focus(el,block='nearest') {
  el.focus({preventScroll:true})
  el.scrollIntoView({block})
}
function results(c) {
  const d=c.a.view.summary,read=k=>field(c,k)?.value
  const filter=Object.fromEntries(['group','source','round','status','reason','side','difference'].map(k=>[k,read(k)]))
  filter.query=read('find')
  const rows=filterReceived(c.rows,d.rounds.length,filter)
  c.page=Math.max(0,Math.min(Math.ceil(rows.length/pageSize)-1,c.page))
  const nav=pager(rows.length,c.page,'rxPage')
  field(c,'count').textContent=`本次筛选 ${rows.length} / ${c.rows.length} 行`
  field(c,'pages').innerHTML=field(c,'next').innerHTML=nav
  const start=c.page*pageSize
  field(c,'list').innerHTML=rows.slice(start,start+pageSize).map(r=>receivedCard(r,filter)).join('')||
    '<p>未找到符合全部条件的条目，请重置筛选或换一个关键词。</p>'
}
function show(c) {
  const a=c.a.view,b=c.b?.view
  c.modal.classList.toggle('report-wide',!!a)
  field(c,'intro').hidden=!!a
  field(c,'offer').hidden=!a?.screening||!!c.b
  field(c,'second').hidden=!c.b
  c.page=0
  c.rows=a?receivedRows(a,b):[]
  const panel=field(c,'result')
  panel.innerHTML=a?overview(a,b,c.rows):''
  if(c.rows.length) results(c)
}
function controls(s) {
  const expected=checksum(s.expected.value),bad=!!expected&&!sha(expected)
  const idle=!s.op,chosen=!!s.file,ready=!!s.view
  s.expected.setAttribute('aria-invalid',String(bad))
  get(s,'tip').textContent=bad?'请输入 64 位十六进制摘要，只含数字和 A–F。':'留空只核对包内一致性。请用独立渠道取得摘要。'
  s.private.disabled=s.consent.disabled=!chosen||bad||!idle
  s.run.disabled=s.consent.disabled||!s.consent.checked||s.key==='b'&&!s.private.checked
  s.run.hidden=!idle
  s.cancel.hidden=idle
  get(s,'clear').hidden=s.key==='a'&&!chosen&&!ready&&!s.error.textContent&&!s.expected.value
  get(s,'options').hidden=!idle||ready
  get(s,'label').textContent=ready||chosen?'换一份 '+s.key.toUpperCase():'选择 ZIP '+s.key.toUpperCase()
  get(s,'source').textContent=chosen?'已选 1 份 · '+s.file.size.toLocaleString('zh-CN')+' B':
    ready?s.key==='a'?'更换将清除全部结果':'更换只清除 B 和筛选':'请选择原包，无需解压'
}
function clear(s,remove=true) {
  s.op?.abort()
  s.op=s.view=null
  s.private.checked=s.consent.checked=false
  s.progress.textContent=s.error.textContent=''
  get(s,'view').replaceChildren()
  if(remove) {
    s.file=null
    s.zip.value=s.expected.value=''
  }
}
function dropSecond(c) {
  if(c.b) clear(c.b)
  c.b=null
  field(c,'second').replaceChildren()
}

export function screeningReceiver({state,dialog}) {
  let active
  const live=(c,s)=>active===c&&c.modal.open&&c.root.isConnected&&state.boot===c.boot&&c[s.key]===s
  function destroy() {
    const c=active
    if(!c) return
    active=null
    clear(c.a)
    dropSecond(c)
    c.rows=[]
    c.root.replaceChildren()
  }
  function reset(c,s,{remove=true,error='',message=''}={}) {
    if(s===c.a) dropSecond(c)
    clear(s,remove)
    s.progress.textContent=message
    s.error.textContent=error
    controls(s)
    show(c)
  }
  function choose(c,s) {
    const file=s.zip.files[0],error=receiveFileError(s.zip.files)
    const prior=s.file||s.view?'':s.expected.value
    reset(c,s,{error})
    if(error) return focus(s.error)
    s.file=file
    s.expected.value=prior
    controls(s)
  }
  async function verify(c,s) {
    if(s.op||s.view||!s.file||s.run.disabled||!s.consent.checked) return
    const file=s.file,a=s===c.b?c.a.view:null
    const expected=checksum(s.expected.value),privateAllowed=s.private.checked
    if((expected&&!sha(expected))||(s===c.b&&(!a?.screening||!privateAllowed))) return
    const op=s.op=new AbortController()
    const current=()=>live(c,s)&&s.op===op&&s.file===file&&s.consent.checked&&
      s.private.checked===privateAllowed&&checksum(s.expected.value)===expected&&(!a||a===c.a.view)
    s.error.textContent=''
    s.progress.textContent='正在计算整包 SHA-256…'
    controls(s)
    focus(s.cancel)
    let hash
    try {hash=await fileHash(file,op.signal)}
    catch {
      if(current()) {
        reset(c,s,{error:'无法读取这份 ZIP，请确认文件未移动或修改后重新选择。'})
        focus(s.error)
      }
      return
    }
    if(!current()) return
    s.progress.textContent='正在本机核对清单、检索轮次和题录位置…'
    const ctx={version:c.boot.version,hash,expected,bytes:file.size,privateAllowed,a}
    let data
    try {data=await readPackage(file,ctx,c.boot.token,op.signal)}
    catch(e) {
      if(current()) {
        reset(c,s,{remove:false,error:e.message})
        focus(s.error)
      }
      return
    }
    if(!current()) return
    clear(s)
    s.view=data
    get(s,'view').innerHTML=verdict(s.key,data)
    controls(s)
    show(c)
    focus(get(s,'verdict'),'start')
  }
  function bind(c,key) {
    const s=c[key]={key,root:field(c,key)}
    for(const k of ['zip','expected','private','consent','run','cancel','progress','error']) s[k]=get(s,k)
    s.zip.oncancel=()=>{
      if(!live(c,s)) return
      reset(c,s,{message:'已取消选择，已清除本次核对内容。'})
      s.zip.focus()
    }
    s.root.oninput=e=>{
      e.stopPropagation()
      if(!live(c,s)||e.target!==s.expected) return
      if(s.op||s.view) return reset(c,s,{remove:false})
      // A checksum edit revokes both choices. Keep the other package's
      // visible rows intact rather than rebuilding them for each keystroke.
      s.consent.checked=s.private.checked=false
      s.progress.textContent=s.error.textContent=''
      controls(s)
    }
    s.root.onchange=e=>{
      e.stopPropagation()
      if(!live(c,s)) return
      if(e.target===s.zip) choose(c,s)
      else if(e.target===s.private||e.target===s.consent) controls(s)
    }
    s.root.onclick=e=>{
      e.stopPropagation()
      const b=e.target.closest('button')
      if(!live(c,s)||!b||b.disabled) return
      if(b===s.run) return verify(c,s)
      if(b===s.cancel) {
        reset(c,s,{remove:false,message:'已停止等待，后续回复将忽略。重新核对须另行确认。'})
        return focus(s===c.a?s.consent:s.private)
      }
      if(b===get(s,'clear')) {
        if(s===c.b) {
          dropSecond(c)
          show(c)
          return focus($('[data-act=rxCompare]',c.root))
        }
        reset(c,s)
        focus(s.zip)
      }
    }
    controls(s)
    s.zip.focus({preventScroll:true})
  }
  function filter(c,target) {
    if(!live(c,c.a)||!c.rows.length||!field(c,'filters')?.contains(target)) return
    const group=field(c,'group'),round=field(c,'round')
    if(group.value==='first'&&!round.value) {
      if(target===group) round.selectedIndex=1
      else group.value='all'
    }
    c.page=0
    results(c)
  }
  function action(c,e) {
    const b=e.target.closest('button')
    if(!b||b.disabled||!live(c,c.a)||!c.a.view||!c.root.contains(b)) return
    const act=b.dataset.act
    if(act==='rxCompare'&&!c.b&&c.a.view.screening) {
      const slotB=field(c,'second')
      slotB.hidden=false
      slotB.innerHTML=slot('b')
      bind(c,'b')
      field(c,'offer').hidden=true
      return focus(c.b.zip,'start')
    }
    if(!c.rows.length) return
    if(act==='rxPage') {
      c.page+=Number(b.dataset.step)
    } else {
      const filters=field(c,'filters')
      if(!['rxFirst','rxReset','rxChanged','rxPending'].includes(act)) return
      for(const input of filters.querySelectorAll('select')) input.selectedIndex=0
      field(c,'find').value=''
      if(act==='rxFirst') {
        field(c,'round').value=b.dataset.n
        field(c,'group').value='first'
      } else if(act!=='rxReset'&&c.b?.view) field(c,'difference').value=act==='rxChanged'?'changed':'pending'
      c.page=0
    }
    results(c)
    focus(field(c,'find'),'start')
  }
  function open(trigger) {
    if(!trigger?.isConnected||active||!state.boot||$('dialog[open]')) return
    dialog('核对检索与筛读',picker(),'report-check-modal rx-modal')
    const root=$('#rx'),c=active={root,trigger,boot:state.boot,modal:root.closest('dialog'),rows:[]}
    bind(c,'a')
    root.onclick=e=>{e.stopPropagation();action(c,e)}
    root.oninput=e=>{
      e.stopPropagation()
      if(e.target.type==='search'&&!e.isComposing) filter(c,e.target)
    }
    root.oncompositionend=e=>filter(c,e.target)
    root.onchange=e=>{e.stopPropagation();if(e.target.tagName==='SELECT') filter(c,e.target)}
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
