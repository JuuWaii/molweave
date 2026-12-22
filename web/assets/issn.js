import { $, $$, btn, esc } from './ui.js'

// ISSN modulo-11 check digit. A valid checksum alone cannot identify a journal.
export function normalizeISSN(text) {
  if(typeof text!=='string'||!/^\d{4}-?\d{3}[\dxX]$/.test(text)) return null
  const code=text.toUpperCase().replace('-','')
  const sum=[...code].reduce((n,c,i)=>n+(c==='X'?10:Number(c))*(8-i),0)
  return sum&&sum%11===0?code.slice(0,4)+'-'+code.slice(4):null
}
const supported=id=>id==='crossref'||id==='doaj'
export function issnError(draft) {
  if(!draft.journal_issn) return ''
  if(!normalizeISSN(draft.journal_issn)) return '请核对单个 ISSN 的 8 位字符及校验位。末位可以是 X。'
  if(!draft.sources.length||draft.sources.some(id=>!supported(id)))
    return '单刊检索仅支持通用 Crossref 和 DOAJ。已保留原来源，请调整后再预览。'
  return ''
}
export function matchesISSN(q,url,expected) {
  if(q.journal_issn!==expected) return false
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
    ${btn('issnOpen','<span>按 ISSN 查单刊</span>','book','text',`aria-controls="issn-fields" aria-expanded="${Boolean(value)}"`)}
    <div id="issn-fields" ${value?'':'hidden'}>
      <label for="journal-issn">指定一个 ISSN <span class="optional">国内或国外期刊，含目录外</span></label>
      <div class="row">
        <input id="journal-issn" type="text" spellcheck="false" autocomplete="off" value="${esc(value)}"
          aria-describedby="issn-guide issn-status" placeholder="XXXX-XXXX 或 8 位连续字符">
        ${btn('issnClear','清空','','text')}
      </div>
      <small id="issn-guide">只匹配这个刊号，不自动扩展到其他版本。仍需公开检索词。限定刊号不证明期刊归属、SCIE 收录或分区。</small>
      <div id="issn-status" role="status"></div>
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
  if(!value) {status.replaceChildren();return}
  const active=draft.sources.filter(supported)
  const label=active.length?'仅保留 '+active.map(id=>id==='doaj'?'DOAJ':'Crossref').join('、'):'改选 Crossref'
  status.innerHTML=error?`<div class="pmc-warning"><p>${error}</p>
    ${code?btn('issnCompatible',label,'check','outline'):''}</div>`:
    `<small>已核对格式　${code} · 请确认是目标刊号，检索词和日期将一同发送。</small>`
}
export function chooseCompatible() {
  const controls=$$('[name=provider]')
  const keep=controls.some(el=>el.checked&&supported(el.value))
  for(const el of controls) el.checked=keep?el.checked&&supported(el.value):el.value==='crossref'
}
