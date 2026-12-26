import { $, $$, btn, esc } from './ui.js'

// ISSN modulo-11 check digit. A valid checksum alone cannot identify a journal.
export function normalizeISSN(text) {
  if(typeof text!=='string'||!/^\d{4}-?\d{3}[\dxX]$/.test(text)) return null
  const code=text.toUpperCase().replace('-','')
  const sum=[...code].reduce((n,c,i)=>n+(c==='X'?10:Number(c))*(8-i),0)
  return sum&&sum%11===0?code.slice(0,4)+'-'+code.slice(4):null
}
const names={crossref:'Crossref',openalex:'OpenAlex',doaj:'DOAJ'}
const supported=id=>Object.hasOwn(names,id)
const allowed=d=>Array.isArray(d?.sources)&&d.sources.includes('openalex')
export const journalOption=d=>allowed(d)&&d.openalex_journals_only===true?{openalex_journals_only:true}:{}
export const validJournalOption=d=>d.openalex_journals_only===undefined||d.openalex_journals_only===false||
  d.openalex_journals_only===true&&allowed(d)
export function journalScope(d) {
  return allowed(d)&&(d.journal_issn||d.openalex_journals_only===true)?
    '<small class="oa-scope">通用 OpenAlex 仅查期刊论文和综述，核对主来源'+(d.journal_issn?'的期刊类型与实际 ISSN':'的期刊类型')+'。</small>':''
}
export function journalReport(d) {
  if(d.kind!=='online'||!journalScope(d)) return ''
  const item=Array.isArray(d.providers)&&d.providers.find(r=>r?.source==='openalex')
  if(!item||!['ok','empty','partial'].includes(item.status)||!Number.isSafeInteger(item.rejected_journal_type)||item.rejected_journal_type<0) return ''
  const summary=['主来源或文章类型不符 '+item.rejected_journal_type+' 条']
  if(d.journal_issn&&Number.isSafeInteger(item.rejected_issn)&&item.rejected_issn>=0)
    summary.push('主来源 ISSN 缺失或不符 '+item.rejected_issn+' 条')
  return '<small class="oa-scope">OpenAlex 本页筛除 · '+summary.join(' · ')+'</small>'
}
export function issnError(draft) {
  if(!draft.journal_issn) return ''
  if(!normalizeISSN(draft.journal_issn)) return '请核对单个 ISSN 的 8 位字符及校验位。末位可以是 X。'
  if(!draft.sources.length||draft.sources.some(id=>!supported(id)))
    return '单刊检索仅支持通用 Crossref、OpenAlex 和 DOAJ。已保留原来源，请调整后再预览。'
  return ''
}
// Compare the exact primary journal filter with the URL, never substituting ISSN-L.
export function matchesISSN(q,url,expected,journals=false,dates=null) {
  if(q.journal_issn!==expected||q.openalex_journals_only!==undefined&&typeof q.openalex_journals_only!=='boolean'||
    (q.openalex_journals_only===true)!==(journals&&q.source==='openalex')) return false
  if(q.source==='openalex') {
    if(expected!==undefined&&(!expected||normalizeISSN(expected)!==expected)) return false
    const f=q.params.filter
    if(f===undefined&&!expected&&!journals&&!dates) return !url.searchParams.has('filter')
    if(typeof f!=='string'||url.searchParams.getAll('filter').length!==1||url.searchParams.get('filter')!==f) return false
    const span=/^from_publication_date:(\d{4}-\d\d-\d\d),to_publication_date:(\d{4}-\d\d-\d\d),is_retracted:false/.exec(f)
    if(!span||dates&&(span[1]!==dates.date_from||span[2]!==dates.date_to)) return false
    if(dates&&(expected||journals)) {
      const params=q.params,terms=dates.terms.map(t=>'"'+t+'"')
      const search=terms[0]+(terms.length>1?' AND ('+terms.slice(1).join(' OR ')+')':'')
      const keys=['search','filter','per_page','select',...(dates.page>1?['page']:[])]
      if(q.upstream!=='openalex'||params.search!==search||
        params.select!=='id,doi,title,language,publication_year,publication_date,type,primary_location,authorships,biblio,is_retracted'||
        keys.length!==Object.keys(params).length||
        keys.length!==[...url.searchParams].length||!keys.every(k=>Object.hasOwn(params,k)&&
          url.searchParams.getAll(k).length===1&&url.searchParams.get(k)===String(params[k]))) return false
    }
    const types=expected||journals?',primary_location.source.type:journal,type:article|review':''
    return f===span[0]+types+(expected?',primary_location.source.issn:'+expected:'')
  }
  if(expected===undefined) return true
  if(!supported(q.source)||!expected||normalizeISSN(expected)!==expected) return false
  if(q.source==='doaj') return q.params.expression?.startsWith(`bibjson.journal.issns:"${expected}" AND `)
  const filter=q.params.filter
  return typeof filter==='string'&&filter.endsWith(',issn:'+expected)&&filter.split('issn:').length===2&&
    url.searchParams.getAll('filter').length===1&&url.searchParams.get('filter')===filter
}
export function issnPanel(draft) {
  const value=draft.journal_issn||''
  return `<div class="issn-search">
    <div class="row between wrap issn-tools">
      ${btn('journalsOpen','按刊名找 ISSN','search','text','aria-controls="journal-finder" aria-expanded="false"')}
      ${btn('issnOpen','<span>按 ISSN 查单刊</span>','book','text',`aria-controls="issn-fields" aria-expanded="${Boolean(value)}"`)}
    </div>
    <div id="journal-finder" hidden></div>
    <div id="issn-fields" ${value?'':'hidden'}>
      <label for="journal-issn">指定一个 ISSN <span class="optional">国内或国外期刊，含目录外</span></label>
      <div class="row">
        <input id="journal-issn" type="text" spellcheck="false" autocomplete="off" value="${esc(value)}"
          aria-describedby="issn-guide issn-status" placeholder="XXXX-XXXX 或 8 位连续字符">
        ${btn('issnClear','清空','','text')}
      </div>
      <small id="journal-selection" role="status"></small>
      <small id="issn-guide">只匹配该刊号。仍需检索词。刊号不能证明期刊归属、SCIE 收录或分区。</small>
      <div id="issn-status" role="status"></div>
    </div>
    <div id="oa-journals" ${allowed(draft)?'':'hidden'}>
      <label class="check" ${value?'hidden':''}><input type="checkbox" id="openalex-journals-only" ${draft.openalex_journals_only?'checked':''}>
        OpenAlex 只查期刊论文和综述</label>
      <small id="oa-rule"></small>
    </div>
  </div>`
}
export function syncISSN(draft) {
  const value=draft.journal_issn,code=normalizeISSN(value),error=issnError(draft)
  const status=$('#issn-status'),box=$('#journal-issn')
  box.setAttribute('aria-invalid',String(Boolean(value&&!code)))
  $('[data-act=issnClear]').disabled=!value
  $('[data-act=issnOpen] span').textContent=value?'按 ISSN 查单刊 · '+(code||'待核对'):'按 ISSN 查单刊'
  const catalog=$('.catalog')
  if(catalog) {
    catalog.hidden=Boolean(value)
    if(value) catalog.open=false
  }
  const only=$('#openalex-journals-only')
  $('#oa-journals').hidden=!allowed(draft)
  only.closest('label').hidden=Boolean(value)
  only.disabled=!allowed(draft)||Boolean(value)
  if(!allowed(draft)) only.checked=false
  $('#oa-rule').textContent=value?'指定 ISSN 时，通用 OpenAlex 自动限定期刊论文和综述，按主来源的实际刊号复核。':
    only.checked?'按主来源复核。仅影响通用 OpenAlex，其他来源不变。':'默认通用 OpenAlex 可包含预印本、软件等。'
  if(!value) {status.replaceChildren();return}
  const active=draft.sources.filter(supported)
  const label=active.length?'仅保留 '+active.map(id=>names[id]).join('、'):'改选 Crossref'
  status.innerHTML=error?`<div class="pmc-warning"><p>${error}</p>
    ${code?btn('issnCompatible',label,'check','outline'):''}</div>`:
    `<small>已核对格式　${code} · 请确认是目标刊号，检索词和日期将一同发送。</small>`
}
export function chooseCompatible() {
  const controls=$$('[name=provider]')
  const keep=controls.some(el=>el.checked&&supported(el.value))
  for(const el of controls) el.checked=keep?el.checked&&supported(el.value):el.value==='crossref'
}
