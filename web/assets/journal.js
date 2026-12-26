// The local server parses the bibliography. The browser only chooses the
// preview route and locates the exact lines in the still-editable input.
import { $, $$, btn, esc } from './ui.js'
import { canonical } from './trace-compare.js'

export const journal='gb-journal'
const types=new Set(['J','M','C','D','N','R','S','P','A','Z','DB','CP','EB','DS'])
const mark=/[\[［【]\s*([A-Za-zＡ-Ｚａ-ｚ]{1,2})(?:\s*[/／]\s*[A-Za-zＡ-Ｚａ-ｚ]{2})?\s*[\]］】]/g
const numbered=/^[\[［【]\s*([0-9０-９]{1,6})\s*[\]］】]/
const tagged=/^(?:TY[ \t]*-|%|@|RT[ \t]+|\{|"|(?:题名|标题|作者|Title|Author|Reference Type|文献类型|篇名)\s*[:：\t])/i
export function journalText(text) {
  const value=text.trimStart(),end=value.indexOf('\n')
  const first=end<0?value:value.slice(0,end)
  const token=first.match(numbered)
  if(token) {
    const rest=first.slice(token[0].length).trimStart()
    return Boolean(rest&&!'"{}[],:\\'.includes(rest[0]))
  }
  // Damaged arrays and existing tagged exports are never a fallback.
  if(first.startsWith('[')||tagged.test(first)) return false
  for(const m of first.matchAll(mark)) if(types.has(m[1].normalize('NFKC').toUpperCase())) return true
  return false
}

const count=(n,max)=>Number.isSafeInteger(n)&&n>=0&&n<=max
const lines=xs=>Array.isArray(xs)&&xs.every(x=>typeof x==='string'&&x.trim())
const valid=x=>typeof x==='string'&&x.trim().length>0
const fail=()=>{throw Error('预览与本次题录、条号或接纳数量不符，请核对原文后重新预览。')}
const extent=r=>r.start_line===r.end_line?`第 ${r.start_line} 行`:`第 ${r.start_line}–${r.end_line} 行`
export const locator=r=>(r.number?'['+r.number+'] · ':'')+extent(r)
const excerpt=text=>text.length>1600?text.slice(0,1600)+'…（显示前 1,600 字符，完整内容请定位到文本框）':text
const max=8

function localDOI(text,doi) {
  if(!canonical(doi)) return ''
  // Require a complete, delimited DOI at the end. Decode only the six
  // punctuation escapes supported by the server for DOI resolver links.
  const raw=text.normalize('NFKC').toLowerCase().trimEnd().replace(/[.。]$/,'').trimEnd()
  const literal=raw.endsWith(doi)
  const tail=literal?raw:raw.replace(/%(?:2[89bf]|3[ab])/g,s=>decodeURIComponent(s))
  if(!tail.endsWith(doi)) return ''
  const lead=tail.slice(0,-doi.length)
  if(!literal&&!/https?:\/\/(?:dx\.)?doi\.org\/$/.test(lead)) return ''
  return /(?:^|[\s.,;。])(?:doi\s*:\s*)?(?:https?:\/\/(?:dx\.)?doi\.org\/)?$/.test(lead)?doi:''
}

export function prepareJournal(v,plan,text) {
  if(!v||v.format!==journal||v.source!=='import'||v.plan_id!==plan||!valid(v.preview_id)||
    !count(v.total,500)||!v.total||!count(v.accepted,v.total)||!count(v.skipped,v.total)||
    v.accepted+v.skipped!==v.total||!count(v.exportable,v.accepted)||!count(v.added,v.accepted)||
    !Array.isArray(v.items)||v.items.length!==v.total||!lines(v.warnings)) fail()
  const rows=[],unique=new Map()
  let line=1,pos=0,accepted=0,complete=0
  // Scan forward just once, including blank lines. Do not allocate a second
  // string or an array for every newline in a large paste.
  function advance(to) {
    if(!Number.isInteger(to)||to<line||to>text.length+2) fail()
    while(line<to) {
      if(pos>text.length) fail()
      const next=text.indexOf('\n',pos)
      pos=next<0?text.length+1:next+1
      line++
    }
  }
  for(const x of v.items) {
    if(!x||typeof x.number!=='string'||!/^[0-9]*$/.test(x.number)||typeof x.accepted!=='boolean'||
      !lines(x.warnings)||!lines(x.authors)||typeof x.metadata_incomplete!=='boolean'||
      !['title','journal','doi','volume','issue','pages','article_number'].every(k=>typeof x[k]==='string')||
      x.year!==null&&(!Number.isInteger(x.year)||x.year<1000||x.year>9999)||
      !Number.isInteger(x.end_line)||x.end_line<x.start_line) fail()
    advance(x.start_line)
    const start=pos
    advance(x.end_line+1)
    const end=pos-1,raw=text.slice(start,end)
    if(!raw.trim()) fail()
    const n=raw.trimStart().match(numbered)?.[1].normalize('NFKC')||''
    if(x.number!==n) fail()
    if(x.accepted) {
      if(!valid(x.title)||!valid(x.journal)||!x.metadata_incomplete&&!x.authors.length) fail()
      accepted++
      if(!x.metadata_incomplete) complete++
    } else if(!x.warnings.length||x.doi||x.title||x.journal||x.authors.length||x.year!==null) fail()
    const doi=x.accepted?localDOI(raw,x.doi.toLowerCase()):''
    const row={...x,id:rows.length,start,end,raw:excerpt(raw),key:doi,first:doi?unique.get(doi):undefined}
    rows.push(row)
    if(doi&&!row.first) unique.set(doi,row)
  }
  if(accepted!==v.accepted||complete!==v.exportable) fail()
  return {rows,unique,ids:new Set(),mode:'all',page:0}
}

export function journalChoice(row,selected) {
  return row.key?`<label class="check jr-check">
    <input type="checkbox" autocomplete="off" data-journal-doi="${row.id}" ${selected?'checked':''}>
    <span>选作 DOI 补录 · ${esc(row.key)}${row.first?` · 与${locator(row.first)}重复，联动选择`:''}</span></label>`:
    `<small>DOI ${esc(row.doi)} · 待人工核对，不能直接带入</small>`
}

export function journalTools(view) {
  const n=view.unique.size
  return n?`<section class="jr-transfer">
      <strong>核对 DOI <span class="optional">可选</span></strong>
      <small>可选 ${n} 个不同 DOI，每批至多 8 个。单独勾选「选作 DOI 补录」，不改变题录导入范围。联网前另行确认。</small>
      <div class="row wrap between"><span id="jr-count" role="status"></span>
        <div class="row wrap">${btn('journalClear','清空 DOI','','text','disabled')}
          ${btn('journalCopy','复制 DOI','','outline','disabled')}
          ${btn('journalTransfer','带入 DOI 补录','next','outline','disabled')}</div></div>
      <textarea id="jr-copy" rows="3" aria-label="已选 DOI，手动复制" readonly hidden></textarea>
      <small id="jr-message" role="status"></small>
    </section>`:''
}

export function selectedDOIs(view) {
  if(!view.ids.size||view.ids.size>max) return []
  const rows=Array.from(view.ids,key=>view.unique.get(key))
  return rows.every(row=>row&&canonical(row.key)&&row.accepted)?rows:[]
}

export function syncJournal(view) {
  if(!view.unique.size) return
  const n=view.ids.size
  $('#jr-count').textContent=`已选 ${n} / ${max} 个 DOI`
  $('#jr-message').textContent=n===max?'本批已满。取消一项后可改选，或分批处理。':''
  for(const el of $$('[data-journal-doi]')) {
    el.checked=view.ids.has(view.rows[Number(el.dataset.journalDoi)].key)
    el.disabled=!el.checked&&n>=max
  }
  for(const action of ['journalClear','journalTransfer','journalCopy']) $('[data-act='+action+']').disabled=!n
  const copy=$('#jr-copy')
  copy.hidden=true
  copy.value=''
}

export function journalInput(view,el) {
  if(el.dataset.journalDoi===undefined) return
  const key=view.rows[Number(el.dataset.journalDoi)]?.key
  if(!key||!view.unique.has(key)) return
  if(!el.checked) view.ids.delete(key)
  else if(view.ids.size<max) view.ids.add(key)
  syncJournal(view)
}
export function locateJournal(view,field,id) {
  const x=view.rows[id]
  if(!x) return
  field.focus({preventScroll:true})
  field.setSelectionRange(x.start,x.end)
  field.scrollIntoView({block:'center'})
  // Textareas do not consistently scroll when the selection is changed
  // programmatically. Measure the wrapped text up to this row at its real width.
  const copy=field.cloneNode(false)
  copy.removeAttribute('id')
  copy.removeAttribute('name')
  copy.tabIndex=-1
  copy.className='jr-measure'
  copy.setAttribute('aria-hidden','true')
  copy.value=field.value.slice(0,x.start)+'x'
  field.after(copy)
  const height=copy.scrollHeight
  copy.remove()
  field.scrollTop=Math.max(0,height-field.clientHeight*.42)
}

export async function copyJournal(view) {
  const content=selectedDOIs(view).map(x=>x.key).join('\n')
  if(!content) return
  const field=$('#jr-copy'),status=$('#jr-message')
  const current=()=>field.isConnected&&content===selectedDOIs(view).map(x=>x.key).join('\n')
  try {
    await navigator.clipboard.writeText(content)
    if(current()) status.textContent=`已复制 ${view.ids.size} 个 DOI。`
  } catch {
    if(!current()) return
    field.hidden=false
    field.value=content
    field.focus()
    field.select()
    status.textContent='无法自动复制，已选中文本，请手动复制。'
  }
}

export function journalContext(chosen,rows=[]) {
  return `<details><summary>对照带入前的 ${chosen.length} 条原文（仅本机）</summary>
    ${chosen.some(x=>rows.some(r=>r.first===x))?'<small>同一 DOI 仅列首条，返回导入文本可核对重复项。</small>':''}
    ${chosen.map(x=>`<p>${locator(x)}　${esc(x.key)}</p><pre dir="auto">${esc(x.raw)}</pre>`).join('')}
  </details>`
}
