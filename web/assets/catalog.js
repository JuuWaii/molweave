import { $, $$, btn, esc, icon, option } from './ui.js'

const languageLabels={zh:'中文',en:'英文',unknown:'语种待核'}
const normalized=s=>String(s||'').toLowerCase().replace(/[\s-]+/g,'')
const languages=j=>j.languages?.length?j.languages:['unknown']
export const issns=j=>j.issns?.length?j.issns:[j.issn]
export function journalMatch(j,text='',language='') {
  if(language&&!languages(j).includes(language)) return false
  const q=normalized(text)
  return !q||[j.name,j.english_name,j.name_en,j.category,...j.aliases||[],...issns(j)].some(s=>normalized(s).includes(q))
}
export function catalogPanel(catalog,text) {
  if(!catalog.length) return ''
  const terms=text.split('\n').map(t=>t.trim())
  const codes=[...new Set(catalog.flatMap(languages))].sort()
  return `<details class="catalog"><summary>点选国内期刊（${catalog.length}）</summary>
    <small>点选刊名会写入检索词，未选国内来源时勾选「国内 · OpenAlex」。通用来源也会收到这些词。</small>
    <div class="journal-filter">
      <label>本机筛刊<input id="journal-text" type="search" spellcheck="false" autocomplete="off" placeholder="中英文刊名、ISSN、学科"></label>
      <label>期刊语种<select id="journal-language"><option value="">不限</option>
        ${codes.map(code=>option(code,languageLabels[code]||code)).join('')}</select></label>
    </div>
    <div class="journal-list">${catalog.map((c,i)=>btn('journal',`<span>${esc(c.name)}
      <small>${esc(c.issn)} · ${esc(languages(c).map(k=>languageLabels[k]||k).join('/'))}</small></span>${icon('check',15)}`,'','',
      `data-i="${i}" title="${esc([c.english_name||c.name_en,c.detail,...issns(c)].filter(Boolean).join(' · '))}" aria-pressed="${terms.includes(c.name)}"`)).join('')}</div>
    <small><span id="journal-count" role="status">显示 ${catalog.length} 刊</span> · 仅筛选目录，不发送筛选内容。期刊语种不能代替文章语种，目录不证明 SCIE 收录或分区。</small>
    <div id="journal-note"></div>
  </details>`
}
export function filterCatalog(catalog) {
  const q=$('#journal-text').value,lang=$('#journal-language').value
  let count=0
  $$('[data-act=journal]').forEach(b=>{
    b.hidden=!journalMatch(catalog[b.dataset.i],q,lang)
    if(!b.hidden) count++
  })
  $('.journal-list').scrollTop=0
  $('#journal-count').textContent=count?`显示 ${count} / ${catalog.length} 刊`:'未找到期刊，请调整条件'
}
export function journalNote(j) {
  $('#journal-note').textContent=[j.name,j.english_name||j.name_en,issns(j).join(' / '),j.detail].filter(Boolean).join(' · ')
}

export const doajRows=ref=>(ref.source_records||[]).filter(row=>row.upstream==='doaj'&&['doaj','cn_doaj'].includes(row.source))
export function journalLanguages(ref) {
  const codes=doajRows(ref).flatMap(r=>r.journal_languages||[])
  return codes.length?[...new Set(codes)]:['unknown']
}
export function doajInfo(ref) {
  const rows=doajRows(ref)
  if(!rows.length) return ''
  return `<details class="book-details doaj-info">
    <summary>DOAJ 期刊信息 · ${esc(journalLanguages(ref).map(k=>languageLabels[k]||k).join(' / '))}</summary>
    ${rows.map(row=>`<div>
      <strong>${row.source==='cn_doaj'?'国内 · DOAJ':'DOAJ'} · ${esc(row.journal||'刊名待核')}</strong>
      <small>ISSN　${esc(row.issns?.join(' / ')||'未知')}　地区代码　${esc(row.country||'未知')}</small>
      <small>期刊语种　${esc(languages({languages:row.journal_languages}).map(k=>languageLabels[k]||k).join(' / '))}　
        文章语种　${esc(languageLabels[row.language]||row.language||'未知')}</small>
      ${row.metadata_url?`<small>来源记录　${esc(row.metadata_url)}</small>`:''}
    </div>`).join('')}
    <small>仅反映该来源中的期刊与文章字段，不据此认定全文语种、SCIE 收录、分区或原文方法。</small>
  </details>`
}
