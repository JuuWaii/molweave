// The local server parses the bibliography. The browser only chooses the
// preview route and locates the exact lines in the still-editable input.
import { $, $$, btn, esc, warnings } from './ui.js'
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
const locator=r=>(r.number?'['+r.number+'] · ':'')+extent(r)
const excerpt=text=>text.length>1600?text.slice(0,1600)+'…（显示前 1,600 字符，完整内容请定位到文本框）':text
const max=8
const size=6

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

function rowHTML(row,selected) {
  const spot=`<div class="row wrap between"><span>${locator(row)}${row.accepted?' · 接纳':''}</span>
    ${btn('journalLocate','定位原文','edit','text',`data-row="${row.id}" aria-label="定位到${locator(row)}"`)}</div>`
  const original=`<details><summary>对照粘贴文本</summary><pre dir="auto">${esc(row.raw)}</pre></details>`
  const hints=row.warnings.filter(w=>!row.accepted||w!=='无 DOI').map(w=>`<small class="journal-hint">${esc(w)}</small>`).join('')
  if(!row.accepted) return `<li class="jr-skip">${spot}<b>已跳过</b>${hints}${original}</li>`
  const imprint=[row.journal,row.year||'年份待补',row.volume?'卷 '+row.volume:'卷待核',row.issue?'期 '+row.issue:'期号待核',
    row.pages?'页 '+row.pages:'',row.article_number?'文章号 '+row.article_number:'',row.pages||row.article_number?'':'页码或文章号待核']
  const doi=row.key?`<label class="check jr-check">
    <input type="checkbox" autocomplete="off" data-journal-doi="${row.id}" ${selected?'checked':''}>
    <span>DOI ${esc(row.key)}${row.first?` · 与${locator(row.first)}重复，联动选择`:''}</span></label>`:
    `<small>DOI ${esc(row.doi)} · 待人工核对，不能直接带入</small>`
  return `<li>${spot}
    <b>${esc(row.title)}</b>
    <small>${esc(row.authors.join('、')||'未列作者')}${row.metadata_incomplete?' · 作者待补，暂不可导出':''}</small>
    <small>${esc(imprint.filter(Boolean).join(' · '))}${row.doi?'':' · 无 DOI'}</small>${row.doi?doi:''}${hints}${original}</li>`
}

export function journalHTML(v,view) {
  const n=view.unique.size
  const missing=v.accepted-v.exportable
  return `<section id="journal-preview" aria-label="期刊引用文本预览">
    <div class="ref-summary">
      <div class="row wrap between"><strong>期刊引用文本 · 本机预览</strong><span>共 ${v.total} 条</span></div>
      <dl>${[['接纳',v.accepted],['跳过',v.skipped],['作者待补',missing],['预计新增',v.added]]
        .map(([name,num])=>`<div><dt>${name}</dt><dd>${num}</dd></div>`).join('')}</dl>
      <small>${v.accepted?`接纳项中 ${v.exportable} 条未发现作者缺项，请核对姓名、署名顺序与题名分界。确认后合并全部接纳项，已有或重复题录可能不新增。需剔除某条时请编辑原文后重新预览。`:'没有可合并的期刊题录。请根据下方原因定位修改。'}</small>
    </div>
    ${v.warnings.length?`<details class="jr-notes"><summary>整批提示（${v.warnings.length}）</summary>${warnings(v.warnings)}</details>`:''}
    ${n?`<section class="jr-transfer">
      <strong>核对 DOI <span class="optional">可选</span></strong>
      <small>可选 ${n} 个不同 DOI，每批至多 8 个。下方勾选只用于复制或补录，不改变合并范围。联网前须另行预览并确认。</small>
      <div class="row wrap between"><span id="jr-count" role="status"></span>
        <div class="row wrap">${btn('journalClear','清空','','text','disabled')}
          ${btn('journalCopy','复制 DOI','','outline','disabled')}
          ${btn('journalTransfer','带入 DOI 补录','next','outline','disabled')}</div></div>
      <textarea id="jr-copy" rows="3" aria-label="已选 DOI，手动复制" readonly hidden></textarea>
      <small id="jr-message" role="status"></small>
    </section>`:''}
    <div class="row between wrap jr-filter">
      <label>查看<select id="jr-mode" autocomplete="off">
        <option value="all">全部条目</option>
        ${missing?'<option value="missing">作者待补</option>':''}
        ${v.skipped?'<option value="skipped">已跳过</option>':''}
        ${n?'<option value="doi">可核对 DOI</option><option value="chosen">已选 DOI</option>':''}
      </select></label><span id="jr-page" role="status"></span>
    </div>
    <ol id="jr-rows" tabindex="-1" aria-label="原条号与题录明细"></ol>
    <div class="row wrap between jr-pages">${btn('journalPrev','上一页','back','outline')}
      ${btn('journalNext','下一页','next','outline')}</div>
    <small>预览不会改动项目。导入后仍需核对原文、方法与 SCIE，JCR JIF 和中科院分区分别核查。</small>
  </section>`
}

export function journalRows(view) {
  const all=view.rows.filter(x=>{
    switch(view.mode) {
      case 'doi': return x.key
      case 'chosen': return view.ids.has(x.key)
      case 'missing': return x.accepted&&x.metadata_incomplete
      case 'skipped': return !x.accepted
      default: return true
    }
  })
  const pages=Math.ceil(all.length/size)
  const page=Math.max(0,Math.min(pages-1,view.page))
  const rows=all.slice(page*size,(page+1)*size)
  const html=rows.map(x=>rowHTML(x,view.ids.has(x.key))).join('')||'<li>还未勾选 DOI，请切回全部条目。</li>'
  return {page,pages,html,total:all.length}
}

export function journalList(view,focus=false) {
  const rows=$('#jr-rows'),r=journalRows(view)
  view.page=r.page
  rows.innerHTML=r.html
  $('#jr-page').textContent=r.total?`${r.total} 条 · ${r.page+1} / ${r.pages} 页`:'0 条'
  $('.jr-pages').hidden=r.pages<=1
  $('[data-act=journalPrev]').disabled=r.page===0
  $('[data-act=journalNext]').disabled=r.page+1>=r.pages
  sync(view)
  if(focus) {rows.focus({preventScroll:true});$('.jr-filter').scrollIntoView({block:'start'})}
}

export function selectedDOIs(view) {
  if(!view.ids.size||view.ids.size>max) return []
  const rows=Array.from(view.ids,key=>view.unique.get(key))
  return rows.every(row=>row&&canonical(row.key)&&row.accepted)?rows:[]
}

function sync(view) {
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
  if(el.id==='jr-mode') {
    view.mode=el.value
    view.page=0
    journalList(view)
    return
  }
  if(el.dataset.journalDoi===undefined) return
  const key=view.rows[Number(el.dataset.journalDoi)]?.key
  if(!key||!view.unique.has(key)) return
  if(!el.checked) view.ids.delete(key)
  else if(view.ids.size<max) view.ids.add(key)
  if(view.mode==='chosen') journalList(view,true)
  else sync(view)
}
export function clearJournal(view) {
  view.ids.clear()
  if(view.mode==='chosen') {
    $('#jr-mode').value=view.mode='doi'
    view.page=0
    journalList(view)
  } else sync(view)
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
