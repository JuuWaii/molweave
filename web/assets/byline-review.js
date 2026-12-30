// Presentation only. A diagnostic belongs to the returned record or to one
// specific source snapshot. Never transfer it to the winner of a DOI merge.
import { btn, esc } from './ui.js'

const reasons={
  name_only:'仅有 name，可能是团体或单位，请查原刊',
  missing_family:'缺少结构化姓氏',
  empty:'为空条目',
  invalid:'字段或类型无法识别',
  too_long:'姓名过长',
  unsafe:'含不能保留的内容'
}
const crossref=s=>s==='crossref'||s==='cn_crossref'
const exact=(o,keys)=>o&&typeof o==='object'&&!Array.isArray(o)&&
  Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k))

function validHint(r) {
  const v=r?.byline_review
  if(!v||r.metadata_incomplete!==true||r.curation||
    !exact(v,['status','total','kept','issues'])) return null
  const {status,total,kept,issues}=v
  if(!Number.isSafeInteger(total)||total<0||total>10000||!Number.isSafeInteger(kept)||
    !Array.isArray(r.authors)||kept!==r.authors.length||kept>100||
    !Array.isArray(issues)||issues.length>100) return null
  if(status==='missing'||status==='invalid') return total===0&&!kept&&!issues.length?v:null
  const checked=Math.min(100,total)
  if(status!=='partial'||kept>=total||kept+issues.length!==checked) return null
  let last=0
  for(const issue of issues) {
    if(!exact(issue,['position','reason'])||typeof issue.reason!=='string'||
      !Object.hasOwn(reasons,issue.reason)||!Number.isSafeInteger(issue.position)||
      issue.position<=last||issue.position>checked) return null
    last=issue.position
  }
  return v
}

export function bylineReview(r) {
  const v=validHint(r)
  if(!v) return null
  if(Object.hasOwn(r,'source')) return crossref(r.source)?v:null
  if(!Array.isArray(r.sources)||!Array.isArray(r.source_records)) return null
  const matched=r.source_records.some(row=>{
    if(!crossref(row?.source)||!r.sources.includes(row.source)) return false
    const s=validHint(row)
    return s&&s.status===v.status&&s.total===v.total&&s.kept===v.kept&&
      row.authors.every((name,i)=>name===r.authors[i])&&
      s.issues.every(({position,reason},i)=>position===v.issues[i].position&&reason===v.issues[i].reason)
  })
  return matched?v:null
}

export function bylineNote(record) {
  const v=bylineReview(record)
  if(!v) return ''
  const {status,total,kept,issues}=v
  const lead=status==='missing'?'未提供署名列表或列表为空。':status==='invalid'?'署名列表格式无法识别。':
    `署名记录共 ${total} 条，保留 ${kept} 条。`
  const rest=total>100?`仅检查前 100 条，余 ${total-100} 条未读取。`:''
  const rows=issues.map(i=>`第 ${i.position} 条${reasons[i.reason]}。`)
  const more=rows.length>1?`<details><summary>其余 ${rows.length-1} 处署名问题</summary>
    <ul tabindex="0" aria-label="来源署名问题">${rows.slice(1).map(text=>`<li>${text}</li>`).join('')}</ul></details>`:''
  return `<div class="byline-note"><strong>Crossref ${lead}</strong>${rest}${rows[0]||''}${more}</div>`
}

// Work only with an explicit page string. Preserve leading zeroes. A digit
// sequence is not evidence that a publisher uses it as an article number.
export function canMovePage(pages,article) {
  return typeof pages==='string'&&/^[0-9]{1,128}$/.test(pages)&&article===''
}

// Match fieldRequest's nonempty lines, keeping textarea offsets (UTF-16).
export function authorLines(text) {
  const out=[]
  let start=0
  for(const row of text.split('\n')) {
    const name=row.trim()
    if(name) out.push({name,start,end:start+row.length})
    start+=row.length+1
  }
  return out
}

export function bindByline(form,fields,required) {
  const get=k=>form.elements.namedItem(k)
  const names=get('authors'),pages=get('pages'),article=get('article_number')
  const picker=form.querySelector('#author-index'),order=picker.querySelector('ol')
  const move=form.querySelector('[data-act=bookMovePage]'),undo=form.querySelector('[data-act=bookUndoPage]')
  let moved='',lastText
  function index() {
    const lines=authorLines(names.value)
    picker.querySelector('summary').textContent=`逐行核对署名（${lines.length} 条）`
    picker.hidden=!lines.length
    order.innerHTML=picker.open&&lines.length<=200?lines.map(({name},i)=>
      `<li>${btn('bookName',esc(name),'','text',`data-i="${i}" aria-label="编辑第 ${i+1} 条署名 ${esc(name)}"`)}</li>`).join(''):''
    picker.querySelector('small').textContent=lines.length>200?'超过 200 条上限，请对照原刊核对，不能截取部分署名。':
      '按草稿的非空行编号，点姓名定位编辑。序号可能与来源记录不同。'
    lastText=names.value
  }
  function refresh() {
    if(lastText!==names.value) index()
    const missing=[...required].filter(k=>!get(k).value.trim()).map(k=>fields[k])
    form.querySelector('#book-missing').textContent=missing.length?'请补全'+missing.join('、')+'。':''
    if(pages.value!==''||article.value!==moved) moved=''
    move.hidden=!canMovePage(pages.value,article.value)
    undo.hidden=!moved
    form.querySelector('#page-feedback').textContent=moved?`已将 ${moved} 移到文章号，页码已清空。`:''
  }
  picker.ontoggle=index
  refresh()
  return {
    refresh,
    forgetMove(){moved=''},
    locate(i) {
      const line=authorLines(names.value)[i]
      if(!line) return
      names.focus()
      names.setSelectionRange(line.start,line.end)
      names.scrollIntoView({block:'center'})
    },
    transfer(reverse) {
      if(reverse) {
        if(!moved||pages.value!==''||article.value!==moved) return
        pages.value=moved
        article.value=moved=''
      } else {
        if(!canMovePage(pages.value,article.value)) return
        moved=article.value=pages.value
        pages.value=''
      }
      // Use the same edit path as typing, including preview revocation.
      pages.dispatchEvent(new Event('input',{bubbles:true}))
      const target=reverse?pages:article
      target.focus()
      target.scrollIntoView({block:'center'})
    }
  }
}
