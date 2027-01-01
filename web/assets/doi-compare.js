import { alexMode, alexOption, alexPanel, switchAlex, alexConsent, clearAlex, consumeAlex, sendOnce, compareIssue } from './openalex.js'
import { $, btn, esc, warnings } from './ui.js'
import { sourceName, matchesDoiQuery } from './discovery.js'
import { fields, itemText, shown } from './stored.js'

const sourceStates={ok:'已取回',partial:'题录不完整',unavailable:'未取得题录'}
function sourceStatus(c,k) {
  const value=c.source_status?.[k]
  return Object.hasOwn(sourceStates,value)?' · '+sourceStates[value]:''
}
function comparisonTable(c) {
  const pmc=c.options[1].source==='europe_pmc'
  const notes=warnings([...c.warnings,...c.options.map(o=>o.warning)])
  const compact=pmc&&notes&&c.options.every(o=>c.source_status[o.source]==='ok')
  const columns=[{source:'原题录',record:c.original},...c.options]
  const rows=Object.keys(fields).filter(k=>columns.some(o=>o.record&&itemText(k,o.record[k])))
  const row=k=>`<div class="comparison-field">
    <strong>${fields[k]}${c.differences.includes(k)?' <span class="badge amber">差异</span>':''}</strong>
    <div>${columns.map(({source,record},i)=>`<div><b>${esc(sourceName(source))}</b>
      ${value(k,record?.[k])}
      ${k!=='doi'&&record&&itemText(k,record[k])?btn('bookTake','填入此项','','text',
        `data-i="${i}" data-field="${k}" aria-label="采用${esc(sourceName(source))}的${fields[k]}"`):''}
    </div>`).join('')}</div></div>`
  return `<div class="stack">
    ${comparisonSummary(c)}
    <small>「填入此项」只改一栏。署名可能不全，请对照原刊核对顺序。仅供普通书目，不核实原文、方法或分区。</small>
    ${pmc?'':compareIssue(c.warnings)}${compact?`<details><summary>核对提示与来源说明</summary>${notes}</details>`:notes}
    <div id="compare-list" tabindex="0" role="region" aria-label="原题录与双源字段对照">${rows.filter(k=>c.differences.includes(k)).map(row).join('')}
      <details><summary>一致字段</summary>${rows.filter(k=>!c.differences.includes(k)).map(row).join('')}</details>
    </div>
    <div class="row between wrap">${btn('compareDetach','移除对照，保留表单','close','text')}${btn('compareClose','继续编辑','edit','outline')}</div>
  </div>`
}

function value(k,v) {
  if(k==='authors'&&v?.length) {
    if(v.length<=8) return `<span>${v.length} 位\n${shown(k,v)}</span>`
    return `<details class="byline-list"><summary>${v.length} 位 · 依次核对</summary>
      <ol>${v.map(name=>`<li>${esc(name)}</li>`).join('')}</ol></details>`
  }
  const precision=k==='date'&&v?({4:'年',7:'月',10:'日'})[v.length]:''
  return `<span>${shown(k,v)}${precision?' · 精确到'+precision:''}</span>`
}
export function optionLabel(c,o) {
  return sourceName(o.source)+sourceStatus(c,o.source)+(o.identity?' · '+o.identity:'')
}
export function comparisonSummary(c) {
  if(!c) return ''
  return `<small>${esc(new Date(c.compared_at).toLocaleString('zh-CN'))}　${c.options.map(o=>esc(optionLabel(c,o))).join('　')}</small>
    ${c.options[1].source==='europe_pmc'&&c.options[1].record?.pages?'<small>Europe PMC 的 pageInfo 按页码展示。请区分首页和文章号，保留前导零。</small>':''}`
}
const allowed=s=>s==='openalex'||s==='europe_pmc'
export function validComparisonPreview(view,doi,second='openalex') {
  return Boolean(allowed(second)&&view?.preview_id&&view.doi===doi&&Array.isArray(view.sources)&&view.sources.length===2&&
    Array.isArray(view.queries)&&view.queries.length===2&&
    ['crossref',second].every((k,i)=>view.sources[i]===k&&matchesDoiQuery(view.queries[i],k,doi)))
}
export function validComparison(c,doi,second) {
  if(!allowed(second)||typeof c?.comparison_id!=='string'||!/^[a-zA-Z0-9_-]{32}$/.test(c.comparison_id)||c.original?.doi!==doi||!Number.isFinite(Date.parse(c.compared_at))||
    !Array.isArray(c.differences)||!Array.isArray(c.warnings)||!Array.isArray(c.options)||c.options.length!==2||
    Object.keys(c.source_status||{}).length!==2) return false
  return ['crossref',second].every((source,i)=>{
    const o=c.options[i],status=c.source_status[source]
    if(o?.source!==source||!Object.hasOwn(sourceStates,status)) return false
    if(o.record===null) return status==='unavailable'&&!o.identity
    return status!=='unavailable'&&o.record?.doi===doi&&Array.isArray(o.record.authors)&&
      (source==='europe_pmc'?/^(?:MED:|PMC:PMC)[1-9]\d{0,11}$/.test(o.identity):!o.identity)
  })
}
const sameFields=(a,b)=>!!a===!!b&&Object.keys(fields).every(k=>JSON.stringify(a?.[k])===JSON.stringify(b?.[k]))
export function matchesComparison(saved,c) {
  if(!c) return !saved?.options?.length
  return saved?.compared_at===c.compared_at&&sameFields(saved.original,c.original)&&
    saved.options?.length===2&&c.options.every((o,i)=>{
      const v=saved.options[i]
      return o.source===v?.source&&o.identity===v.identity&&c.source_status[o.source]===saved.source_status?.[o.source]&&
        sameFields(v.record,o.record)
    })
}

// Keep a single-use permission local to this editor. Never apply a late reply to a new source.
export function doiCompare({state,ref,initial,api,path,update,canUse}) {
  const p=state.project,plan_id=p.selected_plan_id,revision=p.updated_at,doi=ref.doi.toLowerCase()
  const host=$('#dual-source'),panel=$('#compare-panel'),select=$('#compare-source')
  let current=initial,pending,permit
  if(current) select.value=current.options[1].source
  const live=t=>pending===t&&p===state.project&&plan_id===p.selected_plan_id&&revision===p.updated_at&&
    select.value===t.second&&host.isConnected&&host.open&&!host.hidden
  const revoke=id=>api(path+'/revoke',{plan_id,...id}).catch(()=>{})
  function start(note='') {
    panel.innerHTML=`${note?`<small role="status">${esc(note)}</small>`:''}
      <small>仅查询公开 DOI ${esc(doi)}。Crossref 和 ${esc(sourceName(select.value))} 各一次，编辑内容和依据留在本机。更换来源会移除对照，保留表单。</small>
      ${btn('comparePreview','核对发送目标','eye','outline')}`
  }
  function invalidate(note) {
    if(!pending&&!permit) return
    const id=permit?.id||pending?.id
    if(id) revoke({preview_id:id})
    if(panel.querySelector('#openalex-key')) clearAlex()
    pending=permit=null
    start(note)
  }
  function detach() {
    invalidate()
    const removed=!!current
    if(current) revoke({comparison_id:current.comparison_id})
    current=null
    update(null)
    start(removed?'已移除先前对照。请重新核对表单中的改动及依据。':'')
  }
  function waiting(text) {
    panel.innerHTML=`<small role="status">${text}</small>${btn('compareStop','停止等待','','outline')}`
  }
  async function preview(use=false) {
    if(pending||current||!allowed(select.value)||!canUse()||use&&select.value!=='openalex') return
    invalidate()
    update(null)
    const second=select.value
    const params={plan_id,reference_id:ref.id,...(second==='europe_pmc'?{secondary_source:second}:{})}
    const t=pending={second,params}
    waiting('正在本机核对发送目标…')
    let view
    try {
      view=await api(path+'/preview',{...params,...alexOption(use)})
      if(!live(t)) {
        if(pending===t) invalidate('已取消或来源已变更，请重新预览。')
        return
      }
      if(view.reference_id!==ref.id||!validComparisonPreview(view,doi,second)) throw Error('DOI 或双源地址不符合预期，请核对。')
      const mode=alexMode(view,view.sources,use)
      const domain=second==='europe_pmc'?'www.ebi.ac.uk':'api.openalex.org'
      panel.innerHTML=`<div class="request-preview">${view.queries.map(q=>`<code>${esc(q.query)}</code>`).join('')}</div>
        ${alexPanel(mode,view.warnings,'compareAlexMode')}
        <label class="check"><input type="checkbox" id="compare-consent" ${mode==='key'?'disabled':''}>同意本次将此 DOI 分别发往 api.crossref.org 和 ${domain} 获取题录。不会自动改查其他来源。</label>
        <div class="row end wrap">${btn('compareStop','取消','','outline')}${btn('compareRun','联网对照一次','check','primary','disabled')}</div>`
      permit={...t,mode,id:view.preview_id}
      pending=null
      panel.querySelector('#alex-mode,#compare-consent')?.focus()
    } catch(e) {
      if(pending===t) invalidate(e.message)
    } finally {
      if(view?.preview_id&&view.preview_id!==permit?.id) revoke({preview_id:view.preview_id})
    }
  }
  async function run() {
    if(!permit||!$('#compare-consent')?.checked) return
    const t=pending=permit
    let c
    try {
      if(!live(t)) return invalidate('项目或来源已改变，请重新预览。')
      const body={...t.params,preview_id:t.id,consent:true,...consumeAlex(t.mode)}
      permit=null
      waiting('正在分别取回两处题录。停止等待会丢弃结果，已发出的查询无法撤回。')
      c=await sendOnce(body,request=>api(path,request))
      if(!live(t)) {
        if(pending===t) invalidate('已取消或来源已变更，请重新预览。')
        return
      }
      if(!validComparison(c,doi,t.second)) throw Error('同 DOI 来源无法对应，未带入表单。')
      panel.innerHTML=comparisonTable(c)
      pending=null
      current=c
      update(c)
      const result=panel.firstElementChild
      result.tabIndex=-1
      result.focus({preventScroll:true})
      result.scrollIntoView({block:'start'})
    } catch(e) {
      if(pending===t) invalidate(e.message)
    } finally {
      if(c?.comparison_id&&c!==current) revoke({comparison_id:c.comparison_id})
    }
  }
  if(current) panel.innerHTML=comparisonTable(current)
  else start()
  host.ontoggle=()=>{if(!host.open) invalidate()}
  return {preview,run,invalidate,detach,toggle:()=>switchAlex(permit?.mode,preview),
    input(el) {
      if(el===select) detach()
      else if(permit) alexConsent(el,permit.mode,'compare-consent','compareRun')
    },
    stop(){invalidate('本次对照已取消。');select.focus()},
    destroy(){host.ontoggle=null;invalidate()}
  }
}
