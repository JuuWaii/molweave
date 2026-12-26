// Projection of one local source. No project scan, external request or field fallback.
import { $, btn, esc, option, warnings } from './ui.js'
import { providers, sourceName } from './discovery.js'
import { validDate } from './domestic-dates.js'
import { languages, types } from './library.js'

const fields={title:'题名',authors:'作者',journal:'刊名或出版源',date:'出版时间',doi:'DOI',
  volume:'卷',issue:'期',pages:'页码',article_number:'文章号',issn:'ISSN',
  document_type:'文献类型',language:'全文语种',keywords:'关键词',classifications:'主题分类'}
const lists=new Set(['authors','keywords','classifications'])
const choices={document_type:types,language:languages}
const itemText=(k,v)=>Array.isArray(v)?v.join('\n'):Object.hasOwn(choices[k]||{},v)?choices[k][v]:String(v??'')
const shown=(k,v)=>esc(itemText(k,v)||'未提供')
export function fieldRequest(raw) {
  return Object.fromEntries(Object.keys(fields).map(k=>{
    const text=String(raw[k]??'').trim()
    return [k,lists.has(k)?text.split(/\r?\n/).map(s=>s.trim()).filter(Boolean):text]
  }))
}

export {fields,lists,choices,itemText,shown}

const keys=Object.keys(fields)
const precision={year:'仅年',month:'精确到月',day:'精确到日',unknown:'精度未知'}
const modes={doi:'DOI 补录',keyword:'关键词检索',import:'题录导入'}
const strings=v=>Array.isArray(v)&&v.every(s=>typeof s==='string')
const fieldNames=v=>strings(v)&&new Set(v).size===v.length&&v.every(k=>Object.hasOwn(fields,k))
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const sameFields=(a,b)=>keys.every(k=>same(a?.[k],b?.[k]))
const sameSource=(a,b)=>!!a&&!!b&&['index','source','mode','searched_at'].every(k=>a[k]===b[k])&&sameFields(a.fields,b.fields)
const shape=f=>!!f&&Object.keys(f).length===keys.length&&keys.every(k=>lists.has(k)?strings(f[k]):typeof f[k]==='string')
const formValues=f=>Object.fromEntries(keys.map(k=>[k,lists.has(k)?f[k].join('\n'):f[k]]))
const datePrecision=d=>/^\d{4}$/.test(d)?'year':/^\d{4}-\d{2}$/.test(d)?'month':/^\d{4}-\d{2}-\d{2}$/.test(d)?'day':'unknown'
const changed=(from,to)=>keys.filter(k=>!same(from[k],to[k]))
const validPrecision=(date,kind)=>kind===datePrecision(date)&&(
  kind==='year'?/^[12]\d{3}$/.test(date):kind==='month'?/^[12]\d{3}-(0[1-9]|1[0-2])$/.test(date):
  kind==='day'&&validDate(date))
const label=o=>`#${o.index} ${sourceName(o.source)}`
function timeLabel(o) {
  const t=o.searched_at&&Number.isFinite(Date.parse(o.searched_at))
  return [Object.hasOwn(modes,o.mode)?modes[o.mode]:'',t?'取回于 '+new Date(o.searched_at).toLocaleString('zh-CN')+'（本机时间）':'取回时间未知'].filter(Boolean).join(' · ')
}
// A usable source must round-trip through the actual form without losing author
// order, punctuation, empty fields, precision or a choice the form can't represent.
export function validSnapshot(v,ref) {
  if(!ref?.id||!ref.doi||v?.reference_id!==ref.id||v.doi!==ref.doi.toLowerCase()||
    typeof v.snapshot_id!=='string'||!/^[a-f0-9]{32}$/.test(v.snapshot_id)||v.expires_in!==600||!shape(v.original)||v.original.doi!==v.doi||
    !strings(v.warnings)||!Array.isArray(v.options)||v.options.length>32) return false
  const seen=new Set()
  return v.options.every(o=>{
    if(!Number.isInteger(o?.index)||o.index<1||o.index>32||seen.has(o.index)||!o.source||
      ![o.source,o.mode,o.searched_at].every(s=>typeof s==='string')||!strings(o.warnings)||
      !shape(o.fields)||o.fields.doi!==v.doi||typeof o.usable!=='boolean'||!fieldNames(o.differences)||
      !Object.hasOwn(precision,o.date_precision)||keys.some(k=>o.differences.includes(k)===same(v.original[k],o.fields[k]))) return false
    seen.add(o.index)
    const f=o.fields
    return !o.usable||Boolean(Object.hasOwn(providers,o.source)&&['doi','keyword'].includes(o.mode)&&
      Number.isFinite(Date.parse(o.searched_at))&&f.title&&f.authors.length&&f.journal&&validPrecision(f.date,o.date_precision)&&
      Object.hasOwn(types,f.document_type)&&f.document_type!=='unknown'&&
      Object.hasOwn(languages,f.language)&&!keys.some(k=>!lists.has(k)&&/[\r\n]/.test(f[k]))&&sameFields(f,fieldRequest(formValues(f))))
  })
}
export function matchesSource(record,draft) {
  const c=record?.curation,s=c?.stored_source
  if(!draft) return !s
  if(!c||c.kind!=='corrected'||c.options?.length!==0||c.comparison_id||c.reference_id!==draft.reference||
    record.doi!==draft.item.fields.doi||!sameFields(c.original,draft.original)||!sameSource(s,draft.item)||
    typeof s.source_sha256!=='string'||!/^[a-f0-9]{64}$/.test(s.source_sha256)||!fieldNames(s.changed_fields)) return false
  return keys.every(k=>s.changed_fields.includes(k)!==same(record[k],s.fields[k]))
}
function fieldValue(k,v) {
  return shown(k,v)+(k==='date'&&v?` <small>${precision[datePrecision(v)]}</small>`:'')
}
function comparison(a,b,from,to,review=false) {
  const diff=changed(a,b)
  const row=k=>{
    const empty=lists.has(k)?!b[k].length:!b[k]||b[k]==='unknown'
    const clear=empty&&!!a[k]&&a[k]!=='unknown'
    const status=!diff.includes(k)?'':review?clear?'将清空':'将改动':empty?'来源缺项':'差异'
    return `<div class="stored-row" data-key="${k}">
      <strong>${fields[k]}${status?`<span class="badge ${clear?'amber':''}">${status}</span>`:''}</strong>
      <div><b>${esc(from)}</b><span>${fieldValue(k,a[k])}</span></div>
      <div><b>${esc(to)}</b><span>${fieldValue(k,b[k])}</span></div>
    </div>`
  }
  return `<div class="stored-table" tabindex="0" role="region" aria-label="${esc(from)}与${esc(to)}逐项对照">
    ${diff.length?diff.map(row).join(''):'<p>书目字段一致。</p>'}
    ${diff.length<keys.length?`<details><summary>一致字段 · ${keys.length-diff.length} 项</summary>
      ${keys.filter(k=>!diff.includes(k)).map(row).join('')}</details>`:''}
  </div>`
}
export function storedOrigin(c,details) {
  const o=c.stored_source
  if(!o) return ''
  const edits=o.changed_fields.map(k=>fields[k]).join('、')
  return `<div class="stored-origin"><strong>沿用本机来源　${esc(label(o))}</strong>
    <small>${esc(timeLabel(o))} · 出版时间${precision[datePrecision(o.fields.date)]}</small><p>${edits?'手工调整的字段　'+esc(edits):'题录字段与带入时相同'}</p>
    <details><summary>带入时的来源字段与摘要</summary>${details(o.fields)}
      <small>SHA-256　${esc(o.source_sha256)}</small></details></div>`
}
export function sourcePanel(v,o) {
  if(!o) return ''
  return `<div class="row between wrap"><strong>${esc(label(o))} · ${precision[o.date_precision]}</strong>
      <span class="badge ${o.usable?'':'amber'}">${o.usable?'题录完整 · 待人工核对':'仅供查看'}</span></div>
    <small>${esc(timeLabel(o))} · 与原题录相差 ${o.differences.length} 项</small>
    ${warnings(o.warnings)}
    ${comparison(v.original,o.fields,'原题录',sourceName(o.source))}
    ${o.usable?`<div class="row end">${btn('storedReview','核对草稿改动','next','outline')}</div>`:
      '<small>这份来源的题录或依据不完整，不能整体带入。可按原文手工校补。</small>'}`
}
export function reviewPanel(draft,o) {
  return `<div id="stored-review" tabindex="-1" class="stack">
    <strong>将用 ${esc(label(o))} 整体替换当前草稿</strong>
    ${comparison(fieldRequest(draft),o.fields,'当前草稿','带入后',true)}
    <p>作者按来源顺序整组替换，缺项会清空。${draft.basis?'已有核对依据将清空，请重新填写。':''}带入后仍可编辑或撤销，尚不会保存。</p>
    <div class="row end wrap">${btn('storedBack','返回对照','','text')}${btn('storedApply','确认带入草稿','edit','primary')}</div></div>`
}
function picker(v) {
  return `<div class="stack">
    <div class="row between wrap"><strong>本机已存来源 · ${v.options.length} 份</strong>${btn('storedClose','收起','close','text')}</div>
    <small>${esc(v.doi)}　仅核对本项目同一 DOI，预览有效期 10 分钟。中英文题名或署名有差异时请查原文。</small>
    ${warnings(v.warnings)}
    ${v.options.length?`<label>选择一份来源<select id="stored-source"><option value="">请选择来源</option>
      ${v.options.map(o=>option(String(o.index),label(o)+(o.usable?' · 可带入':' · 仅查看'))).join('')}</select></label>`:
      '<small>暂无同 DOI 来源。可手工校补，或另行授权联网对照。</small>'}
    <div id="stored-detail" class="stack"></div>
  </div>`
}

// The draft owns at most one origin and a single reversible edit. The event
// handlers below never cache a preview, a confirmation or an online credential.
export function storedEditor({state,ref,initial,raw,remember,hasComparison,resetUndo,busy,call}) {
  const host=$('#stored-root'),form=$('#book-editor'),online=$('#dual-source')
  const project=state.project,plan=project.selected_plan_id
  const active=()=>host.isConnected&&host===$('#stored-root')&&state.project===project&&
    project.selected_plan_id===plan&&project.literature.includes(ref)&&ref.plan_id===plan
  let draft=initial,view=null,review=null,deadline=0,undoText='',timer
  const oldSource=()=>draft&&(draft.project!==project.id||draft.plan!==plan||draft.reference!==ref.id||
    draft.item.fields.doi!==ref.doi.toLowerCase()||draft.updated!==project.updated_at||draft.expires<=Date.now())
  function focus(sel) {
    const el=$(sel,host)
    if(!active()||!el) return
    el.focus({preventScroll:true})
    el.scrollIntoView({block:'nearest'})
  }
  function reset() {
    clearTimeout(timer)
    view=review=null
    undoText=''
    online.hidden=!!draft
    if(!draft) {
      host.innerHTML=btn('storedOpen','查看同 DOI 已存来源','book','text')+'<span class="badge neutral">本机</span>'
      return
    }
    const o=draft.item,expired=oldSource()
    host.innerHTML=`<div class="stack"><strong>草稿来源　${esc(label(o))}</strong>
      <small>${esc(timeLabel(o))} · ${precision[o.date_precision]}。请按原文核对，手工修改会随副本记录。</small>
      <details><summary>回看原题录与带入版本</summary>
        ${warnings(o.warnings)}${comparison(draft.original,o.fields,'原题录',sourceName(o.source))}</details>
      ${expired?warnings(['来源已过期或项目有变化。请重新核对同一来源，当前编辑会保留。']):''}
      <div class="row between wrap">${btn('storedUndo','撤销带入','reset','text')}
        ${btn('storedRefresh','重新核对来源','eye',expired?'outline':'text')}</div>
      <div id="stored-revert" role="status"></div></div>`
    if(!expired) expireAt(draft.expires)
  }
  function expireAt(t) {
    clearTimeout(timer)
    timer=setTimeout(()=>{
      if(!active()) return
      if(t>Date.now()) return expireAt(t)
      remember()
      if(draft) reset()
      else {
        reset()
        host.insertAdjacentHTML('beforeend','<small role="status">来源预览已过期，请重新打开。</small>')
      }
    },Math.max(0,t-Date.now()))
  }
  function store(values) {
    resetUndo()
    for(const k of [...keys,'basis']) form.elements.namedItem(k).value=values[k]
    remember()
    reset()
  }
  function conflict() {
    if(!active()) return
    if(draft) draft.expires=0
    reset()
    remember()
    focus(draft?'[data-act=storedRefresh]':'[data-act=storedOpen]')
  }
  async function open(refresh=false) {
    if(!active()||!!draft!==refresh) return
    remember()
    reset()
    online.open=false
    const from=Date.now()
    await busy('正在本机核对已存来源…',async()=>{
      const v=await call('stored',{reference_id:ref.id})
      if(!active()) return
      if(!validSnapshot(v,ref)||from+v.expires_in*1000<=Date.now())
        throw Error('来源版本、字段或有效期无法核对，草稿未更改。请重新打开。')
      deadline=from+v.expires_in*1000
      if(refresh) {
        const item=v.options.find(o=>o.usable&&sameSource(o,draft.item))
        if(!item||!sameFields(v.original,draft.original)) {
          conflict()
          throw Error('原件或所选来源已有变化。保留当前编辑，请先核对或撤销带入后重选。')
        }
        Object.assign(draft,{item,expires:deadline,snapshot_id:v.snapshot_id,updated:project.updated_at})
        remember()
        reset()
        host.insertAdjacentHTML('beforeend','<small role="status">同一来源核对一致，已保留编辑。请重新预览。</small>')
      } else {
        view=v
        host.innerHTML=picker(v)
        expireAt(deadline)
      }
    })
    focus(refresh?'[data-act=storedRefresh]':view?.options.length?'#stored-source':'[data-act=storedClose]')
  }
  function optionNow() {
    if(!view||!active()||draft||deadline<=Date.now()) return
    return view.options.find(o=>String(o.index)===$('#stored-source')?.value)
  }
  function choose() {
    review=null
    const o=optionNow()
    $('#stored-detail',host).innerHTML=sourcePanel(view,o)
  }
  function check() {
    const o=optionNow()
    if(!o?.usable) return
    if(hasComparison()) throw Error('草稿已附在线对照。请先在双源对照中移除对照，再带入本机来源。')
    remember()
    review={item:o,values:raw()}
    $('#stored-detail',host).innerHTML=reviewPanel(review.values,o)
    focus('#stored-review')
  }
  function apply() {
    if(!active()||!review||draft) return
    if(hasComparison()||optionNow()!==review.item||!same(raw(),review.values)) {
      choose()
      throw Error('来源或表单已变化，请重新核对草稿。')
    }
    const {item,values}=review
    draft={item,original:view.original,previous:values,snapshot_id:view.snapshot_id,expires:deadline,
      updated:project.updated_at,project:project.id,plan,reference:ref.id}
    store({...formValues(item.fields),basis:''})
    focus('[data-act=storedUndo]')
  }
  function revert(confirm=false) {
    if(!active()||!draft) return
    remember()
    const now=raw()
    if(!sameFields(now,formValues(draft.item.fields))||now.basis) {
      const text=JSON.stringify(now)
      if(!confirm||text!==undoText) {
        undoText=text
        $('#stored-revert',host).innerHTML=`<p>撤销将放弃带入后的修改和新依据，恢复带入前的草稿。</p>
          <div class="row end wrap">${btn('storedKeep','保留编辑','','outline')}${btn('storedRevert','确认恢复旧草稿','reset','text danger')}</div>`
        focus('[data-act=storedKeep]')
        return
      }
    }
    const old=draft.previous
    draft=null
    store(old)
    focus('[data-act=storedOpen]')
  }
  reset()
  return {
    get draft(){return draft},
    request() {
      if(!draft) return {}
      if(!active()||oldSource()||hasComparison()) {
        conflict()
        throw Error('请重新核对本机来源，草稿已保留。')
      }
      return {snapshot_id:draft.snapshot_id,source_index:draft.item.index}
    },
    conflict,
    editing() {
      if(review) choose()
      if(undoText) reset()
    },
    online() {
      if(view) reset()
      return !draft
    },
    destroy(){clearTimeout(timer)},
    actions:{
      storedOpen:()=>open(),storedRefresh:()=>open(true),
      storedClose:()=>{reset();focus('[data-act=storedOpen]')},
      storedReview:check,storedApply:apply,
      storedBack:()=>{choose();focus('[data-act=storedReview]')},
      storedUndo:()=>revert(),storedRevert:()=>revert(true),
      storedKeep:()=>{reset();focus('[data-act=storedUndo]')}
    },
    choose
  }
}
