import { localDate, dateRange, dateSummary, reviewDay } from './reference-day.js'
export { localDate, dateRange }
import { articleWait, checkedRecovery, paused, recoveryError, recoveryNotice, sourceRequest,
  sourceResults, syncWait, validWait, waitNotice, waitOption } from './search-source.js'
import { guideButton, guideHost, guideController } from './search-guide.js'
import { termAssistant, termEntry } from './terms.js'
import { domesticSources, dateEditor, syncDates, dateOption, validDateOption, datePolicy, dateReport } from './domestic-dates.js'
import { alexMode, alexOption, alexPanel, switchAlex, alexConsent, clearAlex, consumeAlex, sendOnce, alexIssue } from './openalex.js'
import { journalCaption, journalEntry, journalRetry, appliedNotice } from './journal-retry.js'
import { journalFinder } from './journals.js'
import { validJournalOption, journalOption, journalScope, journalReport, chooseCompatible, issnError, issnPanel, matchesISSN, normalizeISSN, syncISSN } from './issn.js'
import { validPage, savedSearch, pmcBlocked, pageControls, pageHint, pageMatches, historyActions, pageStats, resultHistory, returnControls } from './search-pages.js'
import { catalogPanel, filterCatalog, issns, journalNote } from './catalog.js'
import { canInterpret, verifyResultPreview, resultSummary, resultTitle } from './result-ai.js'
import { $, $$, btn, esc, option, warnings } from './ui.js'

export const providers={crossref:'Crossref',europe_pmc:'Europe PMC',openalex:'OpenAlex',cnjournals:'国内 · OpenAlex',cn_crossref:'国内 · Crossref',doaj:'DOAJ',cn_doaj:'国内 · DOAJ'}
const names={...providers,builtin:'内置库',manual:'人工书目',reuse:'本机复用',cnki:'中国知网',wanfang:'万方',vip:'维普',import:'本机导入'}
export const sourceName=id=>Object.hasOwn(names,id)?names[id]:id
export const periods={all:'全部时间','1y':'近 1 年','2y':'近 2 年','5y':'近 5 年','10y':'近 10 年',custom:'自定义'}
export const periodPicker=(period,attr)=>`<label>时间范围<select ${attr}>${Object.entries(periods).map(([id,name])=>option(id,name,period)).join('')}</select></label>`
const providerList=ids=>(Array.isArray(ids)?ids:[]).map(sourceName).map(esc).join('、')
export function queryDraft(data={},today=localDate()) {
  const period=Object.keys(periods).find(key=>{
    const r=dateRange(key,today)
    return r.date_from===data.date_from&&r.date_to===data.date_to
  })||'custom'
  return {...dateOption(data),...journalOption(data),journal_issn:data.journal_issn||'',page:data.page??1,period:!data.date_from?'2y':period,text:(data.terms||[]).join('\n'),sources:data.sources||['crossref','europe_pmc'],
    date_from:data.date_from||dateRange('2y',today).date_from,date_to:data.date_to||today,limit:String(data.limit??15)}
}
export function searchOptions(draft) {
  const {text,sources,date_from,date_to,page=1}=draft
  if(!validPage(page)) throw Error('检索页码须为 1–10 的整数。')
  if(!validJournalOption(draft)) throw Error('仅通用 OpenAlex 可限定期刊论文和综述。')
  if(issnError(draft)) throw Error(issnError(draft))
  if(pmcBlocked(draft)) throw Error('Europe PMC 只支持第 1 页，请先调整页码或来源。')
  if(draft.period==='custom'&&(!date_from||!date_to)) throw Error('自定义时间需填写起止日期。')
  const terms=text.split(/\r?\n/).map(t=>t.trim()).filter(Boolean)
  if(!terms.length||terms.length>12||terms.some(t=>[...t].length>96))
    throw Error('请填写 1–12 个检索词，每行一项，单项不超过 96 字。')
  if(!sources.length) throw Error('请选择至少一个文献来源。')
  if(date_from&&date_to&&date_from>date_to) throw Error('起始日期不能晚于结束日期。')
  const limit=Number(draft.limit)
  if(!Number.isInteger(limit)||limit<1||limit>50) throw Error('每个来源的条数应为 1–50 的整数。')
  return {terms,sources,...waitOption(draft),...dateOption(draft),...journalOption(draft),...(draft.journal_issn?{journal_issn:normalizeISSN(draft.journal_issn)}:{}),...(page>1?{page}:{}),...(date_from?{date_from}:{}),...(date_to?{date_to}:{}),limit}
}
const sharedHint='国内专查按目录 ISSN 限定，分别与通用 OpenAlex、Crossref 或 DOAJ 共用上游。共用数据不构成独立证据，失败时不自动切源。'
export function journalTerms(text,item) {
  const values=text.split(/\r?\n/).map(v=>v.trim()).filter(Boolean)
  const selected=values.includes(item.name)
  if(!selected&&values.length>=12) throw Error('最多 12 个检索词，请先删除一项。')
  return (selected?values.filter(v=>v!==item.name):[...values,item.name]).join('\n')
}
const undoControl=undo=>undo?btn('undoQuery',Object.hasOwn(undo,'termText')?'撤销改词':'撤销替换','reset','text'):''
function queryEditor(d,undo,catalog,seconds) {
  return `<div class="stack" id="query-editor">
    <div class="row between wrap"><label for="terms">检索词 <span class="optional">一行一项，最多 12 项</span></label>
      <div class="row wrap"><span id="query-undo">${undoControl(undo)}</span>${guideButton()}${btn('defaultQuery','生成默认词','molecule','text')}</div></div>
    <textarea rows="4" id="terms" aria-describedby="guide-tip term-tip" spellcheck="false" autocomplete="off" placeholder="可编辑或删除系统建议词">${esc(d.text)}</textarea>
    <small id="guide-tip" role="status"></small>${guideHost}
    <small id="term-tip">分子式不能唯一确定物质。首行建议填公开通用名，或从下方助手查词表。短记号有歧义时可手填全名再预览。勿填项目代号、文件名和坐标。</small>
    ${termEntry()}
    <div class="row wrap"><strong>来源</strong>${Object.entries(providers).map(([id,title])=>
      `<label class="check"><input name="provider" type="checkbox" value="${id}" ${d.sources.includes(id)?'checked':''}>${title}</label>`).join('')}</div>
    <small class="shared-source" ${domesticSources.some(id=>d.sources.includes(id))?'':'hidden'}>${sharedHint}</small>
    <small class="doaj-note" ${d.sources.some(s=>['doaj','cn_doaj'].includes(s))?'':'hidden'}>DOAJ 检索开放获取文章。检索命中只作候选，不证明原文方法、SCIE 收录或分区。</small>
    ${issnPanel(d)}
    ${catalogPanel(catalog,d.text)}
    <div class="query-options">
      ${periodPicker(d.period,'id="query-period"')}
      <label>每源每页上限<input id="limit" type="number" min="1" max="50" value="${esc(d.limit)}"></label>
    </div>
    <small id="query-fixed-dates" ${d.period==='custom'?'hidden':''}>本次检索 · ${dateSummary(d)}</small>
    <div class="query-options" id="query-dates" ${d.period==='custom'?'':'hidden'}>
      <label>开始日期<input id="date-from" type="date" value="${esc(d.date_from)}"></label>
      <label>结束日期<input id="date-to" type="date" value="${esc(d.date_to)}"></label>
    </div>
    ${dateEditor(d)}
    ${articleWait(seconds)}
    ${pageControls(d)}
    <small>请删除敏感词。检索期不限制一般文库导出，严格筛选仍按近两年核验。</small>
  </div>`
}
function readDraft(withWait=true) {
  const draft={journal_issn:$('#journal-issn').value.trim(),page:Number($('#query-page').value),period:$('#query-period').value,text:$('#terms').value,sources:$$('[name=provider]:checked').map(el=>el.value),
    date_from:$('#date-from').value,date_to:$('#date-to').value,limit:$('#limit').value}
  if(withWait&&$('#article-wait').value!=='10') draft.wait_seconds=Number($('#article-wait').value)
  return {...draft,...journalOption({...draft,openalex_journals_only:$('#openalex-journals-only').checked}),...dateOption({...draft,include_partial_dates:$('#include-partial-dates').checked})}
}
const noPreview=()=>`<div class="row between wrap"><small>编辑后需重新预览，此步仅在本机处理。</small>${btn('previewQuery','预览查询','eye','primary')}</div>`
const publicEndpoints={
  crossref:'https://api.crossref.org/works',
  europe_pmc:'https://www.ebi.ac.uk/europepmc/webservices/rest/search',
  openalex:'https://api.openalex.org/works',
  cnjournals:'https://api.openalex.org/works',
  cn_crossref:'https://api.crossref.org/works',
  doaj:'https://doaj.org/api/search/articles/',cn_doaj:'https://doaj.org/api/search/articles/'
}
export function matchesProvider(q,page=q.page??1,limit=q.limit??q.params?.pageSize??q.params?.rows??q.params?.per_page,issn=q.journal_issn,journals=q.openalex_journals_only===true,dates=null) {
  const target=publicEndpoints[q.source]
  if(!Object.hasOwn(publicEndpoints,q.source)||q.endpoint!==target) return false
  try {
    const url=new URL(q.url)
    if(!pageMatches(q,page,limit,url)||!matchesISSN(q,url,issn,journals,dates)||url.href!==q.url||url.hash||url.username||url.password) return false
    if(q.source==='doaj'||q.source==='cn_doaj') {
      const expression=q.params.expression
      return Boolean(expression&&url.origin==='https://doaj.org'&&url.pathname.startsWith('/api/search/articles/')&&
        decodeURIComponent(url.pathname.slice('/api/search/articles/'.length))===expression&&
        url.search==='?pageSize='+limit+(page>1?'&page='+page:''))
    }
    return url.origin+url.pathname===target
  } catch {return false}
}
export function queryPreview(data,catalog=[],mode=null) {
  const domestic=data.queries.filter(q=>domesticSources.includes(q.source))
  const scopes=domestic.map(q=>{
    const ids=q.issns||[]
    const titles=catalog.filter(c=>issns(c).some(id=>ids.includes(id)))
    const names=titles.length&&titles.length<catalog.length?titles.map(c=>c.name+' ('+issns(c).filter(id=>ids.includes(id)).join(' / ')+')').join('、'):''
    const words=q.topics?.join(' · ')||q.params?.search||q.params?.['query.bibliographic']||q.params?.['query.title']
    return `<small>${esc(sourceName(q.source))} · ${esc(names||(titles.length||'目录所列')+' 刊')}${words?' · '+esc(words):''}</small>`
  }).join('')
  const wait=data.wait_seconds===30&&data.warnings?.find(w=>typeof w==='string'&&w.startsWith('仅本次查文在本机等待最多 30 秒，'))
  return `<div class="demo request-preview">
    <div class="row between wrap"><strong>将发送的查询</strong><span class="badge">本机预览 · 未联网</span></div>
    <p>${esc(data.terms.join(' · '))}</p>
    ${data.journal_issn?`<strong>仅查 ISSN ${esc(data.journal_issn)}</strong>`:''}
    <small>${dateSummary(data)} · 第 ${esc(data.page??1)} 页 · 每来源最多 ${esc(data.limit)} 条</small>
    <small class="article-wait-preview">${esc(wait||waitNotice(data))}</small>
    <div class="destinations">${data.queries.map(q=>`<div><b>${esc(sourceName(q.source))}</b> <code>${esc(new URL(q.endpoint||publicEndpoints[q.source]).hostname)}</code></div>`).join('')}</div>
    ${scopes}
    ${journalScope(data)}${datePolicy(data,true)}
    <details class="full-query"><summary>展开全部请求与参数</summary>
      ${data.queries.map(q=>`<div><b>${esc(sourceName(q.source))}</b>
        <code>GET ${esc(q.url||q.endpoint||publicEndpoints[q.source])}</code><code>${esc(q.query)}</code>
        ${q.params?`<pre>${esc(JSON.stringify(q.params,null,2))}</pre>`:''}</div>`).join('')}
    </details>
    ${data.rationale?`<details><summary>检索词生成依据</summary><p>${esc(Array.isArray(data.rationale)?data.rationale.join(' '):data.rationale)}</p></details>`:''}
  </div>${alexPanel(mode,wait?data.warnings.filter(w=>w!==wait):data.warnings)}
  <label class="check"><input type="checkbox" id="search-consent" ${mode==='key'?'disabled':''}>我同意将上方查询发送至 ${providerList(data.sources)}，仅检索第 ${esc(data.page??1)} 页一次，并在本项目保存检索记录与候选题录。</label>
  <div class="row end">${btn('close','取消','','outline')}${btn('searchOnce','联网检索一次','globe','primary','disabled')}</div>`
}
const doiRefresh=()=>`<div class="row between wrap"><small>每次修改后需重新预览。</small>${btn('previewDoi','本机预览','eye','primary')}</div>`
// Verify that the displayed, canonical DOI is the one the reader entered.
// The local service also rejects private paths, embedded URLs and credentials.
export function traceDoi(value) {
  if(typeof value!=='string') return ''
  value=value.trim()
  if(value.length>320||!/^[\x20-\x7e]+$/.test(value)) return ''
  let s=value.toLowerCase()
  const resolver=/^https?:\/\/(?:dx\.)?doi\.org\//
  if(resolver.test(s)) {
    if(/%(?!2[89bf]|3[ab])/.test(s)) return ''
    s=decodeURIComponent(s.replace(resolver,''))
  } else s=s.replace(/^doi: */,'')
  if(!/^10\.\d{4,9}\/[-._;()/:a-z0-9+]{1,230}$/.test(s)||s.includes('..')||
    s.split('/').some(x=>!x||x==='.')) return ''
  const suffix=s.slice(s.indexOf('/')+1)
  return /[a-z0-9]/.test(suffix)&&!/10\.\d{4,9}\//.test(suffix)?s:''
}
const doiEndpoints={crossref:'https://api.crossref.org/works/',openalex:'https://api.openalex.org/works/doi:',europe_pmc:publicEndpoints.europe_pmc}
export function matchesDoiQuery(q,source,doi) {
  try {
    if(!Object.hasOwn(doiEndpoints,source)||q.source!==source||q.doi!==doi||
       !/^10\.[0-9]{4,9}\/[-._;()/:a-z0-9+]+$/i.test(doi)) return false
    if(source==='europe_pmc') {
      if(traceDoi(doi)!==doi||q.upstream!==source||!q.params||Object.keys(q.params).length) return false
      const encoded=encodeURIComponent(doi).replace(/[()]/g,c=>c==='('? '%28':'%29')
      const target=doiEndpoints[source]+'?query=DOI%3A%22'+encoded+'%22&format=json&pageSize=4&resultType=core'
      return q.url===target&&q.endpoint===target&&q.query==='GET '+target
    }
    if(q.upstream!==undefined&&q.upstream!==source||q.params&&Object.keys(q.params).length) return false
    const url=new URL(q.endpoint)
    return !url.username&&!url.password&&!url.hash&&!url.search&&url.href===q.endpoint&&
      decodeURIComponent(url.href)===doiEndpoints[source]+doi&&q.query==='GET '+q.endpoint&&
      (!q.url||q.url===q.endpoint)
  } catch {return false}
}
export function validDoiPreview(data,source='crossref') {
  if(!data?.preview_id||!Array.isArray(data.dois)||!data.dois.length||data.dois.length>8||
    source==='europe_pmc'&&(!Array.isArray(data.sources)||data.terms?.length||
      data.upstreams&&(data.upstreams.length!==1||data.upstreams[0]!==source))||
    data.sources&&(data.sources.length!==1||data.sources[0]!==source)||
    !Array.isArray(data.queries)||data.queries.length!==data.dois.length) return false
  return data.queries.every((q,i)=>matchesDoiQuery(q,source,data.dois[i]))
}
function historyStatus(r) {
  const rows=Array.isArray(r.providers)?r.providers:[]
  const messages=new Set(rows.map(x=>x.message))
  const notes=(Array.isArray(r.warnings)?r.warnings:[]).filter(w=>!messages.has(w))
  if(!rows.length&&!notes.length) return ''
  const details=rows.map(x=>`<small>${esc(x.message||sourceName(x.source)+' · '+(x.status||'状态待核'))}
    ${x.doi&&!x.message?.includes(x.doi)?esc(x.doi):''}</small>`).join('')
  return `<details class="query-messages"><summary>来源详情与限制</summary>${details}${warnings(notes)}</details>`
}
function historyTime(r) {
  const raw=r.time||r.searched_at
  return raw&&Number.isFinite(Date.parse(raw))?new Date(raw).toLocaleString('zh-CN'):raw
}
export function historyPanel(p) {
  const records=p.search_history||[]
  if(!records.length) return ''
  const last=records.at(-1),saved=r=>savedSearch(r,p.selected_plan_id,providers)
  const latest=saved(last),issue=alexIssue(last)
  const entries=resultHistory(p,providers),available=new Set(entries.map(e=>e.index))
  return `${returnControls(entries,last)}${latest?`<div class="row between wrap last-query">
    <small>${journalCaption(last)}${pageStats(last)}${last.warnings?.length?' · 详见来源提示':''}</small>
    ${paused(last)?btn('repeatQuery','调整检索条件','edit','text',`data-i="${records.length-1}"`):historyActions(records.length-1,latest,true)}
    ${journalEntry(last,records.length-1,'',available.has(records.length-1))}${sourceResults(last,records.length-1,providers,latest)}
    ${journalReport(last)}${dateReport(last,sourceName)}</div>`:''}
    ${issue}<details class="search-history">
    <summary>检索与导入记录（${records.length}）${latest?' · 恢复条件与来源提示':' · 最近一次新增 '+esc(last.added??'—')+' 篇'}</summary>
    ${records.map((r,i)=>{
      const settings=saved(r)
      return `<article>
        <div class="row between wrap"><strong>#${i+1}　${providerList(r.sources)}</strong>
        ${r.kind==='import'?`<span class="badge neutral">导入 · ${r.format==='wos'?'WoS 纯文本':r.format==='csl-json'?'CSL-JSON':r.format==='gb-journal'?'期刊引用文本':esc(r.format)}</span>`:
          r.kind==='doi'&&Array.isArray(r.dois)&&r.dois.length?btn('repeatQuery','带入 DOI 补录','edit','text',`data-i="${i}"`):
          settings&&paused(r)?btn('repeatQuery','恢复条件','edit','text',`data-i="${i}"`):historyActions(i,settings)}</div>
        <small>${esc(historyTime(r))} · ${r.kind==='online'?pageStats(r):`新增 ${esc(r.added??'—')} 篇`}</small>
        ${r.kind==='import'&&r.review_items===true?`<small>已选导入 ${esc(r.returned)} 条 · 重复或合并 ${esc(r.merged)} 条</small>`:
          r.kind==='import'&&r.format==='gb-journal'?`<small>收到 ${esc(r.received)} 条 · 跳过 ${esc(r.skipped)} 条 · 合并时按已有记录去重</small>`:''}
        ${r.kind==='import'?'':r.kind==='doi'?`<p>DOI 精确补录　${esc((Array.isArray(r.dois)?r.dois:[]).join(' · '))}</p>`:`<p>${esc((Array.isArray(r.terms)?r.terms:[]).join(' · '))}</p>
        ${settings?`<small>${dateSummary(r)} · 每源每页最多 ${r.limit} 条</small>`:'<small>缺少完整检索条件，仅供查阅。</small>'}`}
        ${journalEntry(r,i,'',settings&&available.has(i))}${available.has(i)?btn('returnsOpen','查看返回 · '+r.return_count+' 行','book','text',`data-i="${i}" aria-haspopup="dialog"`):
          r.kind==='online'?'<small>无可核对的逐次记录，不能从当前文库推断当时返回。</small>':''}
        ${sourceResults(r,i,providers,settings)}${i===records.length-1?'':alexIssue(r)}${journalScope(r)}${journalReport(r)}${dateReport(r,sourceName)}${historyStatus(r)}</article>`
    }).reverse().join('')}
  </details>${latest||issue?'':warnings(last.warnings)}`
}

// A provider name alone never authorizes use of the official credential field.
export function official(cap) {
  if(cap?.provider!=='deepseek'||cap.local!==false||cap.has_key!==false||!cap.model) return false
  try {
    const u=new URL(cap.endpoint)
    return u.origin==='https://api.deepseek.com'&&!u.search&&!u.hash&&!u.username&&!u.password
  } catch {return false}
}
export function checkTarget(cap,preview) {
  if(!cap?.available||!['custom','deepseek'].includes(cap.provider)||!cap.model||!cap.endpoint||
    cap.provider==='deepseek'&&!official(cap)||
    ['provider','local','endpoint','model'].some(k=>cap[k]!==preview?.[k])||
    !preview.preview_id||!preview.messages?.length)
    throw Error('AI 目标或模型未确认。请检查本机配置并刷新工作台。')
}
export function aiButton(cap,answer) {
  const label=answer?'查看 AI 建议':official(cap)?'AI 解读 · DeepSeek':'AI 解读'
  return btn('assistant',label,'orbit','outline ai-entry')
}
function assistantShell(cap,r=null) {
  const aggregate=['distance','trajectory'].includes(r?.batch_source)
  const pair=r?.engine==='xtb-alpb'
  const isolated=aggregate||pair||['xtb-relax','xtb-frequencies'].includes(r?.engine)
  const title=official(cap)?'DeepSeek 官方接口':cap?.available?(cap.local?'已配置回环接口':'已配置自定义接口'):'未配置可用接口'
  return `<div class="stack">
    <div class="demo ai-status"><div class="row between wrap"><strong>${title}</strong><span class="badge neutral">按次授权</span></div>
      ${cap?.available?`<p>${esc(cap.model)} · <code>${esc(cap.endpoint)}</code></p>`:''}
      <small>${esc(cap?.detail||'当前工作台未提供 AI 接口，离线分析仍可使用。')}</small>
    </div>
    ${r?`<div><strong>当前实算　${esc(resultTitle(r))}</strong>
      <p>本次包含下方列出的数值、计算方法与受控说明。${r.batch_source==='rdkit'?'解读对象为 GFN2-xTB 复算结果，原 MMFF94s 仅供说明构象来源。':''}</p></div>`:
      '<p>可选的方案与证据解读。默认仅提供方法和匹配的内置证据，不发送实算结果、坐标、分区表或用户核对记录。</p>'}
    <details class="setup-help"><summary>接口设置与隐私</summary>
      <p>未自定义接口时，可使用 DeepSeek 官方接口，预览后输入本次专用密钥。请勿在项目或检索词中填写密钥。</p>
      <p>要改用其他服务，请在启动前设置 MOLWEAVE_AI_BASE_URL 和 MOLWEAVE_AI_MODEL，再重启工作台。可选 MOLWEAVE_AI_API_KEY 仅供对应自定义服务使用。使用回环接口也请核实服务是否转发数据。</p>
    </details>
    ${cap?.available?`${pair?'<small>仅发送方法与状态、溶剂规范名、模型约定、ALPB 减气相的差值和限制。排除体系名、总能、坐标、逐原子数据和文献。</small>':aggregate?'<small>只发送下列批次汇总和限制，排除体系信息、文献、片段、编号、坐标、测量与逐帧数据。</small>':isolated?'<small>只发送下列核验摘要和限制，不附加体系名称、方向、文献、频率列表或位移向量。</small>':''}
    <label class="check" ${isolated?'hidden':''}><input ${isolated?'disabled':''} id="include-system" type="checkbox">附带体系名称和研究方向简述，可能包含敏感信息</label>
    <div id="ai-preview" class="stack">${aiRefresh()}</div>`:''}
  </div>`
}
const aiRefresh=()=>`<div class="row between wrap"><small>仅在本机生成消息，可先核对再发送。</small>${btn('previewAi','预览完整消息','eye','primary')}</div>`
function aiPreview(cap,data) {
  const password=official(cap)?'DeepSeek 官方 API 密钥':`仅用于此自定义服务的密钥${cap.local||cap.has_key?'（可选）':''}`
  return `${resultSummary(data.result_summary)}<details class="message-preview"><summary>展开完整消息（${data.messages.length} 条）和请求参数</summary>
    ${data.messages.map(m=>`<strong>${esc(m.role)}</strong><pre>${esc(m.content)}</pre>`).join('')}
    ${data.options?`<pre>${esc(JSON.stringify(data.options,null,2))}</pre>`:''}
  </details>
  ${warnings(data.warnings)}
  <label>${password}
    <input id="single-key" type="password" maxlength="4096" autocomplete="off" autocapitalize="off" spellcheck="false"
      placeholder="${cap.has_key?'留空使用服务端设置':'使用后清空'}" ${cap.has_key||cap.local?'':'required'}></label>
  <small>仅本次通过本机服务转交。工作台不保存密钥。${official(cap)?'请确认使用官方密钥。':'请核对目标地址，不要填入其他服务的密钥。'}</small>
  <label class="check"><input id="ai-consent" type="checkbox">我已核对消息和目标，同意本次发送至 ${esc(data.endpoint)}，知晓可能产生费用及数据留存。</label>
  <div class="row end">${btn('close','取消','','outline')}${btn('advise','请求一次解读','orbit','primary','disabled')}</div>`
}
function aiAnswer(answer,p) {
  const ids=new Set(answer.evidence_ids||[])
  const papers=p.literature.filter(r=>ids.has(r.id)&&r.metadata_verified&&r.method_verified&&!r.user_review)
  return `<div class="stack">
    <div class="row between wrap"><strong>${esc(answer.model)}</strong><span class="badge amber">AI 建议 · 未核实</span></div>
    ${answer.context?`<strong>${esc(answer.context)}</strong>`:''}
    <small>${esc(answer.endpoint)} · 仅保留在当前页面，不写入项目、报告或文献证据。请对照原文判断。</small>
    <p class="ai-text">${esc(answer.explanation)}</p>
    ${papers.length?`<details open><summary>本次涉及的内置证据</summary>${papers.map(r=>`<p>${esc(r.title)} · ${esc(r.year)}</p><small>${esc(r.relevance)}</small>`).join('')}</details>`:
      '<small>没有可对应的内置证据。建议不能作为引用。</small>'}
    ${warnings(answer.warnings)}
    ${answer.terms?.length?`<div class="demo suggested">
      <strong>建议检索词</strong><small>请核对后逐项勾选，带入后可编辑、撤销。联网检索仍需单独预览与授权。</small>
      ${answer.terms.map((t,i)=>`<label class="check"><input type="checkbox" name="suggestion" value="${i}">${esc(t)}</label>`).join('')}
      <div class="row end">${btn('useTerms','替换检索词','edit','primary','disabled')}</div></div>`:''}
    <div class="row between">${btn('forgetAi','清除此建议','trash','text danger')}${btn('newAdvice','重新预览','reset','outline')}</div>
  </div>`
}

export function discovery({state,dialog,closeModal,busy,api,endpoint,render,toast,keepSelection,compare}) {
  const projectDraft=data=>queryDraft(data,reviewDay(state.project))
  let ticket=null,activeRun=null,restoring=null,trigger=null
  // A single-source editor has its own scratchpad and undo track. Closing it
  // (including normal completion) leaves the main search draft intact.
  let drafts=state
  const plan=()=>({plan_id:state.project.selected_plan_id})
  function discard() {
    invalidate()
    $('#query-preview').innerHTML=noPreview()
    syncPage(readDraft())
  }
  const finder=journalFinder({
    api,state,endpoint,discard,readDraft,
    apply(code,item,version) {
      const box=$('#journal-issn')
      $('#issn-fields').hidden=false
      $('[data-act=issnOpen]').setAttribute('aria-expanded','true')
      $('#query-page').value='1'
      box.value=code
      input(box)
      $('#journal-selection').textContent=[item.display_name,version,'已回到第 1 页'].filter(Boolean).join(' · ')
      box.focus({preventScroll:true})
      $('#issn-fields').scrollIntoView({block:'center'})
    }
  })
  const helper=termAssistant({
    api,journals:()=>state.boot.cnjournals||[],discard,
    apply(edit) {
      const el=$('#terms')
      el.value=edit.after
      input(el)
      drafts.undoQuery={termText:edit.before}
      $('#query-undo').innerHTML=undoControl(drafts.undoQuery)
      $('#term-status').textContent=(edit.source?'已替换第 '+edit.source.line+' 行':'已另加一行')+' · 请重新预览'
      const start=edit.source?edit.source.start:edit.after.length-edit.text.length
      el.focus()
      el.setSelectionRange(start,start+edit.text.length)
    }
  })
  const guide=guideController({
    api,state,endpoint,discard,readDraft,
    apply(next,original) {
      const el=$('#terms')
      const undo={termText:original.text,guidePage:original.page,previous:drafts.undoQuery,guided:drafts.guided,queryEdited:drafts.queryEdited}
      // One undo for a guide edit. Do not retain an unbounded history of past query texts.
      if(undo.previous?.guidePage) undo.previous=null
      el.value=next
      $('#query-page').value='1'
      if(original.page!==1) $('#article-wait').value='10'
      input(el)
      drafts.guided=true
      drafts.undoQuery=undo
      $('#query-undo').innerHTML=undoControl(undo)
      $('#guide-tip').textContent='已按方案改词 · 第 1 页 · 请预览后另行确认'
      el.focus()
    }
  })
  const retry=journalRetry({
    state,api,endpoint,providers,dialog,compare,
    edit(v) {
      const query={...projectDraft(v.options),period:'custom'}
      editQuery(10,{query,undoQuery:null,notice:appliedNotice(v),title:'同刊换词 · 临时检索'})
      $('#terms').focus({preventScroll:true})
    }
  })
  function revokeDoi({path,plan,id}) {
    if(id) api(path+'/revoke',{plan_id:plan,preview_id:id}).catch(()=>{})
  }
  function invalidate() {
    if(ticket?.kind==='doi') revokeDoi(ticket)
    guide.destroy()
    finder.destroy()
    helper.destroy()
    ticket=null
    clearAlex()
    const key=$('#single-key')
    if(key) key.value=''
  }
  function dismiss() {
    retry.destroy()
    invalidate()
    restoring?.abort()
    restoring=null
    trigger=null
    drafts=state
  }
  function syncPage(d,cleared=false) {
    const range=$('#query-fixed-dates')
    range.hidden=d.period==='custom'
    range.textContent=`本次检索 · ${dateSummary(d)}`
    syncWait(d,cleared)
    $('#query-page-note').innerHTML=pageHint(d,state.project.search_history)
    $('[data-act=queryPrev]').disabled=d.page<=1
    $('[data-act=queryNext]').disabled=d.page>=10
    syncISSN(d)
    syncDates(d)
    const blocked=pmcBlocked(d)||Boolean(issnError(d))
    $('[data-act=defaultQuery]').disabled=blocked
    const preview=$('[data-act=previewQuery]')
    if(preview) preview.disabled=blocked
  }
  function changePage(n) {
    if(!validPage(n)) return
    const el=$('#query-page')
    el.value=n
    input(el)
    el.focus()
  }
  function restore(i,delta=0) {
    const row=state.project.search_history[i]
    if(!delta&&row.kind==='doi') return openDoi(row.dois.join('\n'),row.sources?.[0]||'crossref')
    const saved=savedSearch(row,state.project.selected_plan_id,providers)
    if(!saved||!validPage(saved.page+delta)) throw Error('历史检索条件不完整，无法恢复。')
    replaceQuery(projectDraft({...saved,page:saved.page+delta}))
    if(delta) $('#query-page').focus()
  }
  function editQuery(seconds=10,owner=drafts) {
    const previousTrigger=trigger||retry.trigger
    dialog(owner.title||(owner===state?'扩展候选文献':'按来源补查'),`<div class="stack">${owner.notice||''}
      ${queryEditor(owner.query||projectDraft(),owner.undoQuery,state.boot.cnjournals,seconds)}
      <div id="query-preview" class="stack">${noPreview()}</div></div>`,'discovery')
    trigger=previousTrigger
    drafts=owner
    syncPage(readDraft())
  }
  async function restoreOne(button) {
    if(restoring||!button.isConnected||$('dialog').open||state.step!==4) return
    const p=state.project,index=Number(button.dataset.i),source=button.dataset.source
    const request=sourceRequest(p,index,source,providers)
    dialog('按来源补查',`<div class="stack" id="restore-progress"><p role="status">正在本机核对原始条件…</p>
      <div class="row end">${btn('close','取消','','outline')}</div></div>`,'discovery')
    trigger=button
    const panel=$('#restore-progress'),op=restoring=new AbortController()
    const current=()=>op===restoring&&panel.isConnected&&state.project===p&&state.step===4&&
      p.updated_at===request.updated_at&&p.selected_plan_id===request.plan_id
    try {
      const data=await api(endpoint('/literature/restore'),request,false,op.signal)
      if(!current()) return
      const options=checkedRecovery(p,request,data,providers)
      const query={...projectDraft(options),period:'custom'}
      editQuery(10,{query,undoQuery:null,notice:recoveryNotice(p.search_history[index],data,providers)})
      $('#terms').focus({preventScroll:true})
    } catch {
      if(!current()) return
      panel.innerHTML=`<p role="alert">${esc(recoveryError)}</p>
        <div class="row wrap end">${btn('close','关闭','','outline')}${btn('sourceBack','手动编辑草稿','edit','primary')}</div>`
      $('[data-act=sourceBack]',panel).focus()
    } finally {
      if(op===restoring) restoring=null
    }
  }
  function reuseReturns(options,index,first,button) {
    const query={...projectDraft(options),period:'custom'}
    const notice=`<div class="article-restored" id="sr-restored">
      <div class="row between wrap"><strong>来自记录 #${index+1} · 第 ${options.page} 页</strong>
        ${btn('sourceBack','返回原草稿','back','text')}</div>
      <small>${first?'已将原第 '+(first+1)+' 行移至首行，其他词顺序不变。':'按记录中的词序填入。'}仅在此窗口编辑，关闭后原草稿保留。预览后另行确认才联网。</small>
    </div>`
    editQuery(10,{query,undoQuery:null,notice,title:'复用检索条件'})
    trigger=button
    $('#terms').focus({preventScroll:true})
  }
  function replaceQuery(next) {
    drafts.undoQuery=drafts.query||projectDraft()
    drafts.query=next
    editQuery()
  }
  async function previewQuery(reset=false,use=false) {
    invalidate()
    const previous=readDraft(),project=state.project,revision=project.updated_at,planId=project.selected_plan_id,editor=$('#query-editor')
    const options=reset&&!drafts.query?{}:searchOptions(reset?{...previous,text:'auto'}:previous)
    if(reset) delete options.terms
    $('#query-preview').innerHTML=noPreview()
    return busy('正在本机生成检索预览…',async()=>{
      const data=await api(endpoint('/literature/preview'),{plan_id:planId,updated_at:revision,...options,...alexOption(use)})
      if(!editor.isConnected||project!==state.project||state.step!==4) return
      if(revision!==project.updated_at||planId!==project.selected_plan_id||!validWait(data)||(data.wait_seconds??10)!==(options.wait_seconds??10)||
        JSON.stringify(previous)!==JSON.stringify(readDraft())||!data.preview_id||!data.queries?.length||!data.date_from||!data.date_to||!data.terms?.length||
        !data.sources?.length||(data.page??1)!==(options.page??1)||!validPage(data.page??1)||
        !validDateOption(data)||(data.include_partial_dates??false)!==(options.include_partial_dates??false)||
        !validJournalOption(data)||(data.openalex_journals_only??false)!==(options.openalex_journals_only??false)||
        data.journal_issn!==options.journal_issn||options.limit&&data.limit!==options.limit||
        options.date_from&&data.date_from!==options.date_from||options.date_to&&data.date_to!==options.date_to||
        options.sources&&(data.sources.length!==options.sources.length||
          !options.sources.every(k=>data.sources.includes(k)))||data.queries.length!==data.sources.length||
        data.queries.some(q=>q.journal_issn!==options.journal_issn||!data.sources.includes(q.source)||!matchesProvider(q,data.page??1,data.limit,options.journal_issn,options.openalex_journals_only===true,data))||
        !data.sources?.every(s=>Object.hasOwn(providers,s)&&data.queries.some(q=>q.source===s)))
        throw Error('本机返回的查询预览不完整，请重新预览。')
      const mode=alexMode(data,data.sources,use)
      if(reset&&drafts.query) drafts.undoQuery=drafts.query
      drafts.query=projectDraft(data)
      if(options.date_from) drafts.query.period=previous.period
      editQuery(data.wait_seconds??10)
      $('#query-preview').innerHTML=queryPreview(data,state.boot.cnjournals,mode)
      ticket={kind:'search',mode,id:data.preview_id,project,revision,plan:planId,values:JSON.stringify(readDraft()),
        options:{terms:data.terms,sources:data.sources,...waitOption(data),...dateOption(data),...journalOption(data),date_from:data.date_from,date_to:data.date_to,limit:data.limit,...(data.journal_issn?{journal_issn:data.journal_issn}:{}),...(data.page>1?{page:data.page}:{})}}
    })
  }
  function openSearch(project,terms,index) {
    if(project!==state.project||state.step!==4||state.query) return
    state.query=projectDraft({terms})
    state.guided=true
    trigger=$('[data-act=lookup]')
    editQuery(10,state)
    $('#guide-tip').textContent=`来自第 ${index+1} 问 · 仅填入草稿，尚未联网`
    $('#terms').focus({preventScroll:true})
  }
  function openQuery() {
    trigger=$('[data-act=lookup]')
    editQuery()
    if(drafts.guided) {
      $('#guide-tip').textContent='检索草稿 · 请预览后另行确认'
      $('#terms').focus({preventScroll:true})
      return
    }
    if(!drafts.query||!pmcBlocked(drafts.query)&&!issnError(drafts.query)) return previewQuery(!drafts.query)
  }
  async function searchOnce() {
    if(ticket?.kind!=='search'||!$('#search-consent')?.checked) return
    const draft=readDraft()
    const body=consumePreview('query',noPreview,ticket.project===state.project&&ticket.revision===state.project.updated_at&&
      ticket.plan===state.project.selected_plan_id&&ticket.values===JSON.stringify(draft),
      {...plan(),...ticket.options,online:true})
    return collect('/literature',body)
  }
  function consumePreview(kind,reset,unchanged,body) {
    try {
      if(!unchanged) throw Error('条件已改变，请重新预览。')
      const request={...body,consent:true,preview_id:ticket.id,...consumeAlex(ticket.mode)}
      if(kind==='doi') ticket=null
      return request
    } finally {
      invalidate()
      $('#'+kind+'-preview').innerHTML=reset()
      if(kind==='query') {
        $('#article-wait').value='10'
        syncWait(readDraft())
      }
    }
  }
  function collect(path,body) {
    const previous=state.project,editor=$('#query-editor')
    return busy(body.wait_seconds===30?'慢连接 · 正在检索并合并候选文献…':'正在检索并合并候选文献…',async()=>{
      const p=await sendOnce(body,request=>api(endpoint(path),request))
      if(editor&&(!editor.isConnected||state.project!==previous||state.step!==4)) return
      if(p.id!==previous.id||p.selected_plan_id!==previous.selected_plan_id)
        throw Error('检索结果与当前项目不符，请重新打开项目核对。')
      if(editor) Object.assign(drafts,{guided:false,queryEdited:false})
      keepSelection(p,true)
      const record=p.search_history?.at(-1)
      const s=state.search
      s.view='library'
      s.library.filter={}
      s.page=0
      s.source=''
      state.step=4
      render()
      const msg=record?.kind==='online'?`${pageStats(record)}。`:record?`新增 ${record.added??0} 篇，当前共 ${p.literature.length} 篇。`:'已更新本机题录。'
      const issues=record?.providers?.filter(r=>!['ok','empty','partial'].includes(r.status))||[]
      const unit=record?.kind==='doi'?'项 DOI':'个来源'
      const prompt=issues.length?`有 ${issues.length} ${unit}未成功，请查看检索记录。`:record?.warnings?.length?'请查看检索记录中的来源提示。':''
      toast(msg+prompt,issues.length>0&&issues.length===record.providers.length)
    })
  }
  function openDoi(value=state.doiDraft||'',source=state.doiSource||'crossref',origin='') {
    if(!origin) {
      state.doiSource=source
      state.doiDraft=value
    }
    dialog('按 DOI 精确补录',`<div class="stack">
      ${origin==='journal'?`<div id="doi-from-journal">
        <div class="row wrap between"><strong>期刊引用文本 · 尚未合并</strong>
          ${btn('journalBack','返回导入文本','back','text')}</div>
        <small>仅带入勾选的 DOI。原补录草稿保留，返回时放弃本次编辑。原文可在本项目重新打开「导入题录」时恢复。</small>
        <div id="journal-context"></div></div>`:''}
      ${origin==='citing'?`<div class="row wrap between" id="doi-from-citing">
        <small>来自「谁引用了它」。请逐条核对下列 DOI 后再预览。原补录草稿保留，返回时放弃本次编辑。</small>
        ${btn('citingBack','返回被引查询','back','text')}</div>`:''}
      ${origin==='trace'?`<div class="row wrap between" id="doi-from-trace">
        <small>本次来自参考文献追溯。原补录草稿保留，返回时放弃本次编辑。</small>
        ${btn('traceBack','返回参考列表','back','text')}</div>`:''}
      <label>补录来源<select id="doi-source">${Object.keys(doiEndpoints).map(s=>option(s,sourceName(s),source)).join('')}</select></label>
      <small>一次只向所选来源查询输入的 DOI。找不到时不会改搜标题或切换来源。需核对同一 DOI 的差异时，可在一般文库打开候选的「校补题录」。</small>
      <label>DOI 或规范 DOI 链接 <span class="optional">每行一个，最多 8 项</span>
        <textarea id="doi-input" rows="5" maxlength="4096" autocomplete="off" spellcheck="false" placeholder="可直接粘贴 doi.org 链接">${esc(value)}</textarea></label>
      <small>补录只生成候选，保留已有证据。完整题录可选入一般文库，严格引用需另行核验。</small>
      <div class="stack" id="doi-preview">${doiRefresh()}</div></div>`,'discovery')
  }
  function previewDoi(use=false) {
    invalidate()
    const field=$('#doi-input'),text=field.value,source=$('#doi-source').value,p=state.project,selected=p.selected_plan_id
    const dois=text.split(/\r?\n/).map(v=>v.trim()).filter(Boolean)
    if(!dois.length||dois.length>8) throw Error('请每行填写一个 DOI，共 1–8 项。')
    $('#doi-preview').innerHTML=doiRefresh()
    return busy('正在本机校验 DOI…',async()=>{
      const path=endpoint('/literature/doi'),revision=p.updated_at
      const data=await api(path+'/preview',{...plan(),dois,source,...alexOption(use)})
      const token={path,plan:selected,id:data.preview_id}
      let mode
      try {
        if(!field.isConnected||field.value!==text||$('#doi-source').value!==source||p!==state.project||selected!==p.selected_plan_id||revision!==p.updated_at) return
        if(!validDoiPreview(data,source)||data.dois.join('\n')!==[...new Set(dois.map(traceDoi))].join('\n')||
          $('#doi-from-trace,#doi-from-journal,#doi-from-citing')&&text===field.defaultValue&&data.dois.join('\n')!==text)
          throw Error('DOI 请求目标或内容不完整，请重新核对。')
        mode=alexMode(data,[source],use)
        ticket={kind:'doi',mode,source,...token,text,dois:data.dois,project:p,revision}
      } finally {
        if(!ticket||ticket.id!==token.id) revokeDoi(token)
      }
      $('#doi-preview').innerHTML=`<div class="demo request-preview">
        <div class="row between wrap"><strong>${esc(sourceName(source))} · ${data.dois.length} 项</strong><span class="badge">本机预览 · 未联网</span></div>
        ${data.queries.map(q=>`<div><b>${esc(q.doi)}</b><code>${esc(q.query)}</code></div>`).join('')}
      </div>${alexPanel(mode,data.warnings)}
      <label class="check"><input id="doi-consent" type="checkbox" ${mode==='key'?'disabled':''}>我同意本次将上列 DOI 发送至 ${esc(new URL(doiEndpoints[source]).hostname)}，并保存查询记录和所得题录。</label>
      <div class="row end">${btn('close','取消','','outline')}${btn('submitDoi','联网补录一次','globe','primary','disabled')}</div>`
    })
  }
  function submitDoi() {
    if(ticket?.kind!=='doi'||!$('#doi-consent')?.checked) return
    const body=consumePreview('doi',doiRefresh,ticket.project===state.project&&ticket.plan===state.project.selected_plan_id&&
      ticket.revision===state.project.updated_at&&ticket.text===$('#doi-input').value&&ticket.source===$('#doi-source').value,
      {...plan(),source:ticket.source,dois:ticket.dois})
    return collect('/literature/doi',body)
  }
  const activeResult=()=>activeRun?state.project?.results.find(r=>r.run_id===activeRun):null
  const answer=()=>activeRun?state.resultAdvice.get(activeRun):state.advice
  function selectAssistant(index) {
    const r=Number.isInteger(index)?state.project.results[index]:null
    if(Number.isInteger(index)&&!canInterpret(state.project,r)) throw Error('请选择完整、可核对的本机计算。')
    activeRun=r?.run_id||null
    return answer()?displayAnswer():newAdvice()
  }
  function displayAnswer() {
    dialog(activeRun?'本次实算解读':'方案与证据解读',aiAnswer(answer(),state.project),'discovery')
  }
  function newAdvice() {
    const cap=state.boot.assistant
    dialog(activeRun?'AI 解读本次实算':'AI 解读方案与证据',assistantShell(cap,activeResult()),'discovery')
    if(cap?.available) return previewAi()
  }
  function previewAi() {
    invalidate()
    const include_system=$('#include-system').checked
    $('#ai-preview').innerHTML=aiRefresh()
    return busy('正在本机生成消息预览…',async()=>{
      const scope=activeRun?{run_id:activeRun}:{}
      const data=await api(endpoint('/assistant/preview'),{...plan(),include_system,...scope})
      const cap=state.boot.assistant
      checkTarget(cap,data)
      verifyResultPreview(state.project,activeResult(),data)
      $('#ai-preview').innerHTML=aiPreview(cap,data)
      ticket={kind:'ai',id:data.preview_id,scope,include_system,endpoint:data.endpoint,model:data.model,
        allowed:new Set(data.evidence_ids||[])}
    })
  }
  async function advise() {
    const current=ticket,key=$('#single-key')
    if(current?.kind!=='ai'||!$('#ai-consent')?.checked||!key?.reportValidity()||
      current.include_system!==$('#include-system').checked) return
    const body={...plan(),...current.scope,preview_id:current.id,include_system:current.include_system,consent:true}
    if(key.value.trim()) body.api_key=key.value.trim()
    if(key.required&&!body.api_key) throw Error('请输入本次密钥。')
    invalidate()
    $('#ai-preview').innerHTML=aiRefresh()
    return busy('已提交本次解读请求，正在等待响应…',async()=>{
      try {
        const data=await api(endpoint('/assistant'),body)
        if(body.api_key&&JSON.stringify(data).includes(body.api_key)) throw Error('响应中含有敏感信息，已丢弃。')
        const reply={endpoint:current.endpoint,model:current.model,explanation:data.explanation,
          terms:data.terms,warnings:data.warnings,evidence_ids:(data.evidence_ids||[]).filter(id=>current.allowed.has(id))}
        if(activeRun) state.resultAdvice.set(activeRun,{...reply,context:resultTitle(activeResult())})
        else state.advice=reply
        displayAnswer()
      } catch(error) {
        if(body.api_key&&error.message.includes(body.api_key)) throw Error('本次解读失败，请检查配置后重新预览。')
        throw error
      } finally {delete body.api_key}
    })
  }
  function input(el) {
    if(el.id==='doi-input'||el.id==='doi-source') {
      invalidate()
      if(!$('#doi-from-trace,#doi-from-journal,#doi-from-citing')) {
        state.doiDraft=$('#doi-input').value
        state.doiSource=$('#doi-source').value
      }
      $('#doi-preview').innerHTML=doiRefresh()
    }
    if(ticket?.kind==='doi') alexConsent(el,ticket.mode,'doi-consent','submitDoi')
    if(['journal-text','journal-language'].includes(el.id)) return filterCatalog(state.boot.cnjournals)
    if(el.closest('#journal-finder')) return finder.input(el)
    if(el.closest('#term-helper')) return helper.input(el)
    if(el.closest('#query-editor')) {
      $('#guide-tip').textContent=''
      if(el.id==='journal-issn') $('#journal-selection').textContent=''
      if(el.id==='terms') {
        drafts.queryEdited=true
        $('#term-status').textContent='本机词表 · 无需 AI'
        if(drafts.undoQuery&&Object.hasOwn(drafts.undoQuery,'termText')) {
          drafts.undoQuery=null
          $('#query-undo').replaceChildren()
        }
      }
      if(el.id==='query-period') {
        $('#query-dates').hidden=el.value!=='custom'
        if(el.value==='custom'&&$('#date-from').value==='1000-01-01') $('#date-from').value=''
      }
      if(el.id==='query-period'&&el.value!=='custom') {
        const range=dateRange(el.value,reviewDay(state.project))
        $('#date-from').value=range.date_from
        $('#date-to').value=range.date_to
      }
      if(el.id==='date-from'||el.id==='date-to') $('#query-period').value='custom'
      invalidate()
      const wait=$('#article-wait')
      const cleared=wait.value==='30'&&(el.name==='provider'||el.id==='query-page'||$$('[name=provider]:checked').length!==1)
      if(cleared) wait.value='10'
      drafts.query=readDraft(false)
      $('.shared-source').hidden=!domesticSources.some(id=>drafts.query.sources.includes(id))
      $('.doaj-note').hidden=!drafts.query.sources.some(s=>s==='doaj'||s==='cn_doaj')
      const terms=drafts.query.text.split('\n').map(t=>t.trim())
      $$('[data-act=journal]').forEach(b=>b.setAttribute('aria-pressed',String(terms.includes(state.boot.cnjournals[b.dataset.i].name))))
      $('#query-preview').innerHTML=noPreview()
      syncPage(drafts.query,cleared)
    }
    if(ticket?.kind==='search') alexConsent(el,ticket.mode,'search-consent','searchOnce')
    if(el.id==='include-system') {
      invalidate()
      $('#ai-preview').innerHTML=aiRefresh()
    }
    if(el.id==='single-key'||el.id==='ai-consent') {
      if(el.id==='single-key') $('#ai-consent').checked=false
      const key=$('#single-key')
      $('[data-act=advise]').disabled=!$('#ai-consent').checked||(key.required&&!key.value.trim())
    }
    if(el.name==='suggestion') $('[data-act=useTerms]').disabled=!$('[name=suggestion]:checked')
  }
  const actions={
    ...helper.actions,...finder.actions,...guide.actions,
    lookup:openQuery,previewQuery:async()=>{
      await previewQuery()
      const panel=$('#query-preview .request-preview')
      if(panel) {
        panel.tabIndex=-1
        panel.focus({preventScroll:true})
        panel.scrollIntoView({block:'start'})
      }
    },defaultQuery:()=>previewQuery(true),searchOnce,
    issnOpen:()=>{
      finder.destroy()
      const fields=$('#issn-fields')
      fields.hidden=!fields.hidden
      $('[data-act=issnOpen]').setAttribute('aria-expanded',String(!fields.hidden))
      if(!fields.hidden) $('#journal-issn').focus()
    },
    issnClear:()=>{
      const box=$('#journal-issn')
      box.value=''
      input(box)
      box.focus()
    },
    issnCompatible:()=>{
      chooseCompatible()
      input($('#journal-issn'))
      $('#journal-issn').focus()
    },
    journal:i=>{
      const item=state.boot.cnjournals[i]
      const value=journalTerms($('#terms').value,item)
      if(!domesticSources.some(id=>$(`[name=provider][value="${id}"]`).checked)) $('[name=provider][value=cnjournals]').checked=true
      $('#terms').value=value
      journalNote(item)
      input($('#terms'))
    },
    sourceBack:()=>{editQuery(10,state);$('#terms').focus({preventScroll:true})},
    repeatQuery:i=>restore(i),nextQuery:i=>restore(i,1),previousQuery:i=>restore(i,-1),
    queryPrev:()=>changePage(readDraft().page-1),queryNext:()=>changePage(readDraft().page+1),queryFirst:()=>changePage(1),
    removePMC:()=>{
      const box=$('[name=provider][value=europe_pmc]')
      box.checked=false
      input(box)
      $('#query-page').focus()
    },
    doiOpen:()=>openDoi(),previewDoi:()=>previewDoi(),submitDoi,
    alexMode:()=>switchAlex(ticket?.mode,ticket?.kind==='doi'?previewDoi:use=>previewQuery(false,use)),
    undoQuery:()=>{
      if(drafts.undoQuery&&Object.hasOwn(drafts.undoQuery,'termText')) {
        const el=$('#terms')
        const undo=drafts.undoQuery
        el.value=undo.termText
        if(undo.guidePage) $('#query-page').value=String(undo.guidePage)
        input(el)
        if(undo.guidePage) {
          drafts.undoQuery=undo.previous
          drafts.guided=undo.guided
          drafts.queryEdited=undo.queryEdited
          $('#query-undo').innerHTML=undoControl(undo.previous)
        }
        $('#term-status').textContent='已撤销改词 · 请重新预览'
        el.focus()
        return
      }
      drafts.query=drafts.undoQuery
      drafts.undoQuery=null
      editQuery()
    },
    assistant:()=>selectAssistant(),interpret:selectAssistant,newAdvice,previewAi,advise,
    useTerms:()=>{
      const chosen=$$('[name=suggestion]:checked').map(el=>answer().terms[Number(el.value)])
      if(chosen.length) {
        drafts.queryEdited=true
        replaceQuery({...drafts.query||projectDraft(),text:chosen.join('\n')})
      }
    },
    forgetAi:()=>{
      if(activeRun) state.resultAdvice.delete(activeRun)
      else state.advice=null
      closeModal()
      render(true)
    }
  }
  return {actions,input,dismiss,restoreOne,openSearch,reuseReturns,retry,get trigger(){return trigger||retry.trigger},openCitingDoi:value=>openDoi(value,'crossref','citing'),
    openTracedDoi:value=>openDoi(value,'crossref','trace'),
    openImportedDoi:value=>openDoi(value,'crossref','journal')}
}
