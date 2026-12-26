// This helper only receives public terms. It never sees a project, model messages or search authorization.
import { $, btn, esc, option, tool } from './ui.js'

const inconsistent='本机词表与建议不一致，已保留原词。请重新打开助手。'
const changed='检索词已变化，请重新核对。'
const key=s=>s.normalize('NFKC').trim().replace(/\s+/gu,' ').toLowerCase()
const label=s=>typeof s==='string'&&Boolean(s.trim())&&!/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(s)
const notes=v=>Array.isArray(v)&&v.every(label)
const word=s=>label(s)&&s===s.trim()&&[...s].length<=96&&/[\p{L}\p{N}]/u.test(s)&&!/[<>@\\]|:\/\//.test(s)
const journal=s=>key(s).replace(/^《\s*|\s*》$/g,'')
const secret=/api[ _-]?key|authorization|bearer |access[ _-]?token|password|sk-[a-z0-9]{12}|gh[pousr]_[a-z0-9]{10}|\b(?:e-?mail|orcid|user[ _-]?(?:id|name)|session[ _-]?id|api[ _-]?token)\b/i
const privateText=/[@<>\\]|\/\/|\.\.|%40|(?:^|\s)\/\w+\/|\.(?:xyz|pdb|cif|sdf|mol2?|log|gjf|key|pem|txt|pdf)$|\b\d{4}(?:-\d{4}){2}-\d{3}[\dx]\b/i
const structure=/\b(?:smiles|inchi)\b|\b[a-z]{1,2}(?: [+-]?\d+(?:\.\d*)?){3}/i
const unsafe=s=>[secret,privateText,structure].some(pattern=>pattern.test(key(s)))
const ambiguous=/^(?:co|no|c|c\+\+)$/i
const serial=/^(?:[ep]?issn\s*:?\s*)?\d{4}[-‐‑–— ]?\d{3}[\dx]$/i

// Keep physical line numbers, whitespace and order, including gaps ignored by the suggestion API.
export function publicLines(text,allowEmpty=false) {
  const lines=[]
  let line=0
  for(const m of text.matchAll(/[^\r\n]*(?:\r\n|\r|\n|$)/g)) {
    line++
    const term=m[0].trim()
    if(!term) continue
    if(lines.length>=12||term.length>192||[...term].length>96) throw Error('最多 12 个检索词，每行不超过 96 字。')
    if(!label(term)||unsafe(term)) throw Error('请仅填写公开术语，移除结构、路径、链接、凭据或控制字符。')
    lines.push({term,line,start:m.index+m[0].indexOf(term)})
  }
  if(!allowEmpty&&!lines.length) throw Error('请先填写公开检索词，或在「查词表」中选择要添加的词。')
  return lines
}

export function termCatalog(data) {
  if(data?.version!=='1'||!notes(data.warnings)||!Array.isArray(data.entries)||!data.entries.length) throw Error(inconsistent)
  const entries=new Map()
  for(const x of data.entries) {
    if(typeof x?.id!=='string'||!/^[a-z][a-z0-9_-]{0,63}$/.test(x.id)||entries.has(x.id)||
      !word(x.zh)||!word(x.en)||!label(x.group)||!notes(x.aliases)) throw Error(inconsistent)
    entries.set(x.id,x)
  }
  return entries
}

export function findTerms(entries,text,group) {
  const q=key(text)
  if(ambiguous.test(q)) return []
  return [...entries.values()].filter(x=>(!group||x.group===group)&&
    (!q||[x.zh,x.en,...x.aliases].some(s=>key(s).includes(q))))
}

// Validate the local reply against whole public entries before offering a replacement.
// Preserve case in formula aliases. The service alone decides which word pairs are supported.
const spelling=s=>s.replace(/\s+/gu,' ').replace(/[₀-₉⁺‐‑–]/gu,c=>'0123456789+---'['₀₁₂₃₄₅₆₇₈₉⁺‐‑–'.indexOf(c)])
function covers(source,items) {
  const input=spelling(source)
  let starts=new Set([0])
  for(const item of items) {
    const ends=new Set()
    for(const pos of starts) for(const alias of [item.zh,item.en,...item.aliases]) {
      const value=spelling(alias),end=pos+value.length,part=input.slice(pos,end)
      if(end<input.length&&input[end]!==' ') continue
      if(value===part||/^[\x00-\x7f]+$/.test(value)&&/[a-z]{3}/.test(value)&&value.toLowerCase()===part.toLowerCase())
        ends.add(end+1)
    }
    starts=ends
  }
  return starts.has(input.length+1)
}
export function termAdvice(data,entries,lines,journals=[]) {
  if(data?.version!=='1'||!notes(data.warnings)||!Array.isArray(data.rows)||data.rows.length!==lines.length) throw Error(inconsistent)
  const titles=new Set(journals.flatMap(j=>[j.name,j.name_en,j.english_name,...j.aliases||[]]).filter(label).map(journal))
  return data.rows.map((row,i)=>{
    const source=lines[i]
    if(row?.index!==i||typeof row.reason!=='string'||!Array.isArray(row.suggestions)||row.suggestions.length>6||
      !row.suggestions.length&&!label(row.reason)) throw Error(inconsistent)
    const name=journal(source.term)
    if(row.suggestions.length&&(titles.has(name)||source.term.startsWith('《')||serial.test(name)||ambiguous.test(name))) throw Error(inconsistent)
    const suggestions=row.suggestions.map(s=>{
      if(!word(s?.text)||unsafe(s.text)||!['equivalent','related'].includes(s.kind)||
        !Array.isArray(s.ids)||!s.ids.length||s.ids.length>12||!s.ids.every(id=>entries.has(id))) throw Error(inconsistent)
      const items=s.ids.map(id=>entries.get(id))
      if(s.kind==='equivalent'&&!covers(source.term,items)) throw Error(inconsistent)
      if(!['zh','en'].some(lang=>items.map(item=>item[lang]).join(' ')===s.text)) throw Error(inconsistent)
      return {text:s.text,kind:s.kind,items,source}
    })
    return {source,reason:row.reason,suggestions}
  })
}

export function termEdit(before,item,replace) {
  const lines=publicLines(before,true)
  if(!word(item?.text)||unsafe(item.text)) throw Error(inconsistent)
  const source=replace&&lines.find(x=>x.line===item.source?.line)
  if(replace&&(item.kind!=='equivalent'||!source||source.start!==item.source.start||source.term!==item.source.term))
    throw Error(changed)
  if(!replace&&lines.length>=12) throw Error('已有 12 个检索词，请先删除一项再添加。')
  if(lines.some(x=>key(x.term)===key(item.text))) throw Error('检索词中已有该表达，请勿重复加入。')
  const after=source?before.slice(0,source.start)+item.text+before.slice(source.start+source.term.length):
    before+(before&&!/[\r\n]$/.test(before)?before.match(/\r\n|\r|\n/)?.[0]||'\n':'')+item.text
  return {before,after,source,text:item.text,count:lines.length+(source?0:1)}
}

export function termEntry() {
  return `<section class="term-tool" aria-label="中英检索词助手">
    <div class="row between wrap">
      ${btn('termOpen','中英检索词助手','book','text','aria-expanded="false" aria-controls="term-helper"')}
      <small id="term-status" role="status">本机词表 · 无需 AI</small>
    </div>
    <div id="term-helper" hidden></div>
  </section>`
}
const guidance=messages=>messages.length?`<details class="term-guidance"><summary>词表说明与限制</summary>
  ${[...new Set(messages)].map(s=>`<small>${esc(s)}</small>`).join('')}</details>`:''
const kindName=kind=>kind==='equivalent'?'等义表达':kind==='related'?'相关扩展':'词表'
const termButton=(action,name,index,description)=>btn(action,name,'','outline',`data-i="${index}" aria-label="${esc(description)}"`)
const pagesize=6
function rowView(row,choices) {
  const {source,suggestions,reason}=row
  return `<li class="term-line" data-term-line="${source.line}">
    <div class="row wrap"><small>第 ${source.line} 行</small><strong>${esc(source.term)}</strong></div>
    ${reason?`<small>${esc(reason)}</small>`:''}
    ${suggestions.map(item=>{
      const i=choices.push(item)-1,replace=item.kind==='equivalent'
      return `<div class="term-pair"><div>
        <span class="badge${replace?'':' amber'}">${kindName(item.kind)}</span> <b>${esc(item.text)}</b>
        <small>${esc([...new Set(item.items.map(x=>x.group))].join(' · '))}</small></div>
        <div class="row wrap">
          ${replace?termButton('termReplace','替换此行',i,`替换第 ${source.line} 行为 ${item.text}`):''}
          ${termButton('termAdd','另加一行',i,`另加一行 ${item.text}（${kindName(item.kind)}）`)}
        </div></div>`
    }).join('')}</li>`
}
function dictionary(entries) {
  const groups=[...new Set([...entries.values()].map(x=>x.group))]
  return `<div class="term-filter">
    <label>查中英文或别名<input id="term-find" type="search" spellcheck="false" autocomplete="off" maxlength="96" placeholder="如 氢键 或 diglyme"></label>
    <label>适用分组<select id="term-group">${option('','全部分组','')}${groups.map(x=>option(x,x)).join('')}</select></label>
  </div><div class="row between wrap term-pages">
    <small role="status" id="term-count"></small>
    <div class="row">${tool('termPrev','词表上一页','back')}${tool('termNext','词表下一页','next')}</div>
  </div><ul id="term-matches"></ul>`
}
function entryView(item,choices) {
  const add=(text,name)=>termButton('termAdd',name,choices.push({text,kind:'entry',items:[item]})-1,`另加一行 ${text}`)
  return `<li class="term-pair"><div>
    <b>${esc(item.zh)}</b>　<span lang="en">${esc(item.en)}</span>
    <small>${esc(item.group)}${item.aliases.length?' · 别名 '+esc(item.aliases.join('、')):''}</small></div>
    <div class="row wrap">${add(item.zh,'加中文')}${add(item.en,'加英文')}</div></li>`
}
function review(item,edit) {
  const {source,count,text}=edit
  const original=source?source.term:item.source?item.source.term+'（保留）':'保留全部原词'
  return `<div class="row between wrap"><strong>${source?'替换第 '+source.line+' 行':'末尾另加一行'}</strong>
      <span class="badge${item.kind==='related'?' amber':''}">${kindName(item.kind)}</span></div>
    <div class="term-diff"><small>原词</small><span>${esc(original)}</span>
      <small>${source?'改为':'新增'}</small><strong>${esc(text)}</strong></div>
    ${item.items.map(x=>`<small>${esc(x.zh)} · ${esc(x.en)} · ${esc(x.group)}</small>`).join('')}
    <small>${item.kind==='related'?'相关扩展与原词含义不同。':''}采用后共 ${count} 项，保留其他条件。请另行预览并确认检索。</small>
    <div class="row end wrap">${btn('termBack','返回','','outline')}${btn('termApply','确认改词','check','primary')}</div>`
}

export function termAssistant({api,discard,apply,journals}) {
  // Cache only the public table, and only while the same editor is alive.
  const catalogs=new WeakMap()
  let active
  const current=c=>c&&active===c&&c.box.isConnected
  const toggle=()=>$('[data-act=termOpen]')
  const focus=el=>{
    el.focus({preventScroll:true})
    el.scrollIntoView({block:'nearest'})
  }
  function destroy() {
    const c=active
    active=null
    if(c?.box.isConnected) {
      c.box.hidden=true
      c.box.replaceChildren()
      toggle()?.setAttribute('aria-expanded','false')
      $('#term-status').textContent='本机词表 · 无需 AI'
    }
  }
  async function open() {
    if(active) {
      destroy()
      toggle().focus()
      return
    }
    discard()
    const c=active={box:$('#term-helper'),field:$('#terms'),choices:[]}
    toggle().setAttribute('aria-expanded','true')
    $('#term-status').textContent='离线 · 不调用 AI'
    c.box.hidden=false
    c.box.innerHTML='<small role="status">正在读取本机词表…</small>'
    try {
      if(!catalogs.has(c.field)) {
        const view=await api('/api/terms')
        if(!current(c)) return
        catalogs.set(c.field,{entries:termCatalog(view),warnings:view.warnings})
      }
      Object.assign(c,catalogs.get(c.field))
      c.box.innerHTML=`<div id="term-choices">
        <div class="row wrap term-tools">
          ${btn('termSuggest','逐行建议','layers','outline','aria-pressed="false"')}
          ${btn('termBrowse','查词表','search','outline','aria-pressed="false"')}
        </div>
        <small>只核对公开检索词。请勿填写结构或私密内容。建议供检索参考，不保证命中。</small>
        <small id="term-message" role="status"></small>
        <div id="term-results"></div>
        <div id="term-notes">${guidance(c.warnings)}</div>
      </div><div id="term-review" tabindex="-1" hidden></div>`
      $('[data-act=termSuggest]').focus()
    } catch {
      if(current(c)) c.box.innerHTML='<small role="alert">未能读取本机词表。可收起后重试，或继续手动编辑。</small>'
    }
  }
  function mode(browse) {
    const c=active
    c.request=null
    c.pending=null
    c.choices=[]
    $('#term-results').replaceChildren()
    $('#term-message').textContent=''
    $('#term-notes').innerHTML=guidance(c.warnings)
    $('[data-act=termSuggest]').disabled=false
    $('[data-act=termSuggest]').setAttribute('aria-pressed',String(!browse))
    $('[data-act=termBrowse]').setAttribute('aria-pressed',String(browse))
  }
  async function suggest() {
    const c=active
    if(!current(c)||!c.entries||c.request||c.pending) return
    mode(false)
    const request=c.request={},before=c.field.value
    const message=$('#term-message'),button=$('[data-act=termSuggest]')
    button.disabled=true
    message.textContent='正在本机核对检索词…'
    try {
      const lines=publicLines(before)
      const view=await api('/api/terms/suggest',{terms:lines.map(x=>x.term)})
      if(!current(c)||c.request!==request) return
      if(c.field.value!==before) throw Error(changed)
      const rows=termAdvice(view,c.entries,lines,journals())
      c.before=before
      const total=rows.filter(x=>x.suggestions.length).length
      message.textContent=total?`${total} / ${rows.length} 行有建议。等义表达可替换，相关扩展只能另加。`:
        '没有可安全替换的整行表达，已保留原词。可尝试查词表。'
      $('#term-results').innerHTML=`<ul>${rows.map(x=>rowView(x,c.choices)).join('')}</ul>`
      $('#term-notes').innerHTML=guidance([...c.warnings,...view.warnings])
    } catch(error) {
      if(current(c)&&c.request===request) {
        if(error.message===inconsistent) catalogs.delete(c.field)
        message.textContent=error.message||'本机核对失败，已保留原词。'
      }
    } finally {
      if(current(c)&&c.request===request) {
        c.request=null
        button.disabled=false
        if(document.activeElement===document.body) button.focus()
      }
    }
  }
  function filter(page=0) {
    const c=active
    if(!current(c)||!$('#term-find')||c.pending) return
    const found=findTerms(c.entries,$('#term-find').value,$('#term-group').value)
    c.page=Math.min(Math.max(0,page),Math.max(0,Math.ceil(found.length/pagesize)-1))
    c.choices=[]
    const start=c.page*pagesize,visible=found.slice(start,start+pagesize)
    $('#term-count').textContent=found.length?`${start+1}–${start+visible.length} / ${found.length} 条`:
      ambiguous.test(key($('#term-find').value))?'短词有歧义，请改用全称。':'未找到词条，请调整词或分组。'
    $('[data-act=termPrev]').disabled=!start
    $('[data-act=termNext]').disabled=start+visible.length>=found.length
    $('#term-matches').innerHTML=visible.map(x=>entryView(x,c.choices)).join('')
  }
  function browse() {
    if(!current(active)||!active.entries||active.pending) return
    mode(true)
    $('#term-results').innerHTML=dictionary(active.entries)
    filter()
    $('#term-find').focus()
  }
  function stage(i,replace) {
    const c=active,item=c?.choices[i]
    if(!current(c)||!item||c.pending) return
    const before=c.field.value
    if(item.source&&c.before!==before) throw Error(changed)
    const edit=termEdit(before,item,replace)
    c.pending={edit,item,replace,button:$(`[data-act=${replace?'termReplace':'termAdd'}][data-i="${i}"]`)}
    const panel=$('#term-review')
    panel.innerHTML=review(item,edit)
    panel.hidden=false
    $('#term-choices').hidden=true
    focus(panel)
  }
  function back() {
    const c=active
    if(!current(c)||!c.pending) return
    $('#term-review').hidden=true
    $('#term-review').replaceChildren()
    $('#term-choices').hidden=false
    focus(c.pending.button)
    c.pending=null
  }
  function commit() {
    const c=active
    if(!current(c)||!c.pending) return
    const {edit,item,replace}=c.pending
    if(c.field.value!==edit.before||termEdit(c.field.value,item,replace).after!==edit.after) {
      destroy()
      throw Error(changed)
    }
    apply(edit)
  }
  return {destroy,input:el=>{if(el.id==='term-find'||el.id==='term-group') filter()},
    actions:{termOpen:open,termSuggest:suggest,termBrowse:browse,termPrev:()=>filter(active.page-1),
      termNext:()=>filter(active.page+1),termReplace:i=>stage(i,true),termAdd:i=>stage(i,false),termBack:back,termApply:commit}}
}
