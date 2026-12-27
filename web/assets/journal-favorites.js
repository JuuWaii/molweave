// Favorites belong to this installation, not to any project. Only opaque
// result references and identifiers ever enter the add/remove requests.
import { $, $$, esc, btn, icon } from './ui.js'
import { edition } from './journal-crossref.js'
import { normalizeISSN } from './issn.js'
import { supportedFrom } from './releases.js'

const sources={local:'本机目录',openalex:'OpenAlex',crossref:'Crossref'}
const versions=supportedFrom('0.42.0')
const pageSize=4
const token=s=>typeof s==='string'&&/^[a-z0-9_-]{32}$/i.test(s)
const exact=(v,keys)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k))
const plain=s=>typeof s==='string'&&s.trim()===s&&[...s].length<=200&&!/[\p{C}\p{Zl}\p{Zp}<>]/u.test(s)
const day=s=>typeof s==='string'&&!s.startsWith('0000')&&/^\d{4}-\d\d-\d\d$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().startsWith(s)
const same=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i])
const fields=['issn','display_name','source','editions','saved_on','version']
const media=(source,row,code)=>source==='crossref'?row.issn_types[code]:[]
const desc=item=>sources[item.source]+' · '+edition(item.editions)
const sameRow=(a,b)=>fields.every(k=>k==='editions'?same(a[k],b[k]):a[k]===b[k])

export function validFavoriteOptions({rows,favorites:f}) {
  if(!exact(f,['result_id','expires_in','options'])||!token(f.result_id)||f.expires_in!==600||!Array.isArray(f.options)) return false
  let k=0
  for(const row of rows) for(const code of row.issns) {
    const option=f.options[k++]
    if(!exact(option,['row_id','issn','reason'])||option.row_id!==row.id||option.issn!==code||!plain(option.reason)) return false
  }
  return k===f.options.length
}

export function validFavorites(book) {
  return Boolean(exact(book,['revision','limit','items'])&&token(book.revision)&&book.limit===24&&
    Array.isArray(book.items)&&book.items.length<=book.limit&&book.items.every(item=>
      exact(item,fields)&&typeof item.issn==='string'&&normalizeISSN(item.issn)===item.issn&&
      item.display_name&&plain(item.display_name)&&typeof item.source==='string'&&Object.hasOwn(sources,item.source)&&
      Array.isArray(item.editions)&&(!item.editions.length||item.source==='crossref'&&
        [['print'],['electronic'],['print','electronic']].some(values=>same(item.editions,values)))&&
      day(item.saved_on)&&versions.includes(item.version))&&
    new Set(book.items.map(x=>x.issn)).size===book.items.length)
}

// Require all unrelated entries to be preserved, including source and the
// original date. A successful add cannot silently replace a conflicting ISSN.
export function validChange(before,after,code,add) {
  if(!validFavorites(after)||after.revision===before.revision) return false
  const stored=after.items.find(x=>x.issn===code)
  if(add) {
    if(!stored||stored.display_name!==add.display_name||stored.source!==add.source||
      !same(stored.editions,add.editions)||before.items.some(x=>x.issn===code)||after.items.length!==before.items.length+1) return false
  } else if(stored||!before.items.some(x=>x.issn===code)||after.items.length!==before.items.length-1) return false
  return before.items.every(x=>x.issn===code||after.items.some(y=>sameRow(x,y)))
}

export function saveIssue(book,source,row,code,reason) {
  if(reason) return reason
  if(!book) return '请先刷新常用期刊'
  const old=book.items.find(item=>item.issn===code)
  if(old) {
    if(old.display_name!==row.display_name) return '同号已存《'+old.display_name+'》 · '+desc(old)+'。请核对刊名，不会覆盖。'
    if(!same(old.editions,media(source,row,code))) return '同号已存 '+desc(old)+'，版别信息不同。请核对。'
    return '已存常用'
  }
  if(book.items.length===book.limit) return '已满 24 项，请先移除一项'
  return ''
}

export const favoritesHTML=()=>`<div class="jf-saved">
    <div class="row between wrap">
      ${btn('journalsSaved','常用期刊','book','text','aria-expanded="false" aria-controls="journals-saved"')}
      ${btn('journalsRefresh','刷新常用','reset','text','hidden')}
      ${btn('journalsClose','收起','close','text')}
    </div>
    <small id="journals-saved-status" role="status" tabindex="-1"></small>
    <div id="journals-saved" hidden></div>
  </div>`

function listHTML(book,page,removing) {
  if(!book?.items.length) return book?'<small>暂无常用期刊。查刊后在具体 ISSN 旁点「存常用」，即可在本机其他项目中使用。仅带入不会保存。</small>':''
  const n=book.items.length,start=page*pageSize
  const rows=book.items.slice(start,start+pageSize).map((item,i)=>{
    const index=start+i,title=esc(item.display_name)
    const action=(name,label,css='text')=>btn('journals'+name,label,'',css,`data-i="${index}" aria-label="${label} ${item.issn} ${title}"`)
    return `<li>
      <div class="jf-snapshot">
        <strong>${title}</strong>
        <div>${item.issn} · ${desc(item)}</div>
        <small>保存于 ${item.saved_on} · MolWeave ${item.version}</small>
      </div>
      <div>${removing===item?`<small class="jf-caution">只从本机常用期刊移除，不改变项目、文献或检索条件。</small>
        <div class="row wrap">${action('Keep','取消移除')}${action('Delete','确认移除','text danger')}</div>`:
        `<div class="row wrap">${action('Use','带入查文','outline')}${action('Verify','按号复核')}${action('Remove','移除','text muted')}</div>`}</div>
    </li>`
  }).join('')
  return `<small>本机保存的历史信息，不能证明当前刊号、收录或分区。按号复核仅预览 Crossref 请求，联网须另行确认。</small>
    <ul>${rows}</ul>
    ${n>pageSize?`<div class="row jf-pages between">
      ${btn('journalsEarlier','上一页','back','text',page?'':'disabled')}
      <small>${page+1} / ${Math.ceil(n/pageSize)}</small>
      ${btn('journalsLater','下一页','next','text',start+pageSize>=n?'disabled':'')}
    </div>`:''}`
}

export function favorites(c,{api,live,focus,choice}) {
  const link=$('[data-act=journalsSaved]',c.box),reload=$('[data-act=journalsRefresh]',c.box)
  const panel=$('#journals-saved',c.box),notice=$('#journals-saved-status',c.box)
  let book,op,removing,page=0,problem=''
  function saveButtons() {
    for(const slot of $$('.jf-save',c.content)) {
      const i=Number(slot.dataset.i),found=choice(c,i)
      if(!found) {slot.replaceChildren();continue}
      const {item,code}=found,{data,until,used}=c.results
      const option=data.favorites.options.find(o=>o.row_id===item.id&&o.issn===code)
      const reason=saveIssue(book,data.source,item,code,option.reason)
      const issue=reason||(Date.now()>=until||used.has(code)?'请重新查刊后再存':'')
      if(issue) slot.innerHTML=`<small class="${issue==='已存常用'?'jf-alias':'jf-caution'}">${esc(issue)}</small>`
      else slot.innerHTML=btn('journalsSave',op?.issn===code?'保存中…':'存常用','','text',
        `data-i="${i}" data-code="${code}" aria-label="存常用 ${code} ${esc(item.display_name)}" ${op?'disabled':''}`)
    }
  }
  function paint(message='') {
    link.innerHTML=icon(panel.hidden?'right':'down',15)+'常用期刊'+(book?`（${book.items.length} / ${book.limit}）`:'')
    link.setAttribute('aria-expanded',String(!panel.hidden))
    reload.hidden=panel.hidden&&!problem
    reload.disabled=Boolean(op)
    notice.textContent=problem||message
    notice.classList.toggle('jf-caution',Boolean(problem))
    panel.innerHTML=panel.hidden?'':listHTML(book,page,removing)
    if(op||removing) for(const b of $$('button',panel)) {
      if(op||!['journalsKeep','journalsDelete'].includes(b.dataset.act)) b.disabled=true
    }
    saveButtons()
  }
  function close() {
    if(op?.issn) {
      op.abort()
      op=null
      book=null
      problem='已停止等待，操作可能已生效。请刷新常用期刊核对。'
    }
    removing=null
    panel.hidden=true
    paint()
  }
  function toggle() {
    if(!panel.hidden) {close();return}
    panel.hidden=false
    page=0
    paint()
    focus(link)
  }
  async function change(action='list',params={},entry=null) {
    if(op||!live(c)) return
    const before=book,issn=params.issn
    const controller=op=new AbortController()
    controller.issn=issn
    problem=''
    removing=null
    paint(issn?'正在更新本机常用期刊…':'')
    try {
      const body={plan_id:c.plan,...(issn?{revision:before.revision}:{}),...params}
      const result=await api(c.url+'favorites/'+action,body,false,controller.signal)
      if(op!==controller||!live(c)) return
      if(!(issn?validChange(before,result,issn,entry):validFavorites(result))) throw Error()
      book=result
      page=0
      if(entry) c.results.used.add(issn)
    } catch(error) {
      if(op!==controller||!live(c)) return
      book=null
      problem=error.httpStatus===409?'常用列表或查刊结果已变化、重复或失效。请刷新常用期刊，必要时重新查刊。':
        '无法核对本机常用期刊。请刷新或检查本机文件，仍可继续查刊和查文。'
    }
    if(op!==controller||!live(c)) return
    op=null
    paint(!issn?'':entry?`已存常用 ${issn}，检索条件未改。`:`已移除 ${issn}，项目未改。`)
    if(problem) {if(issn||!panel.hidden) focus(notice)}
    else if(entry) focus($(`[data-act=journalsPick][data-issn="${issn}"]`,c.content))
    else if(issn) focus(link)
  }
  function save(i) {
    if(!live(c)||op||!book) return
    const found=choice(c,i)
    if(!found) return
    const {item,code}=found,{data,until,used}=c.results
    const option=data.favorites.options.find(o=>o.row_id===item.id&&o.issn===code)
    if(!option||saveIssue(book,data.source,item,code,option.reason)||used.has(code)||Date.now()>=until||
      $(`[data-act=journalsSave][data-i="${i}"]`,c.content)?.dataset.code!==code) return saveButtons()
    return change('add',{issn:code,result_id:data.favorites.result_id,row_id:item.id},
      {source:data.source,display_name:item.display_name,editions:media(data.source,item,code)})
  }
  function itemAt(i) {
    if(live(c)&&!op&&book&&!panel.hidden&&Number.isInteger(i)&&Math.floor(i/pageSize)===page) return book.items[i]
  }
  function remove(i,action) {
    const item=itemAt(i)
    if(!item) return
    if(action==='delete') {
      if(removing===item) return change('remove',{issn:item.issn})
      return
    }
    removing=action==='ask'?item:null
    paint()
    focus($(`[data-act=journals${removing?'Keep':'Remove'}][data-i="${i}"]`,panel))
  }
  function turn(delta) {
    if(!live(c)||op||!book||panel.hidden||page+delta<0||(page+delta)*pageSize>=book.items.length) return
    page+=delta
    removing=null
    paint()
    focus($('[data-act=journalsUse]',panel))
  }
  return {load:()=>change(),save,saveButtons,toggle,close,turn,remove,
    item:i=>!removing&&itemAt(i),destroy:()=>{op?.abort();op=book=removing=null}}
}
