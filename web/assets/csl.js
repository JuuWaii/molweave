import {
  journal, journalText, journalInput, syncJournal, copyJournal, locateJournal, selectedDOIs, journalContext
} from './journal.js'
import { prepareReview, reviewHTML, reviewList, reviewCount, matches, indices, sameIndices } from './import-review.js'
import { $, $$, icon } from './ui.js'
import { digest } from './precision.js'
import { collectionTitles, decodeBibliography, importForm } from './library.js'

const csl='csl-json'
// A header hint only. Neither a filename nor an incidental tag in an abstract
// can determine a source. The local parser verifies the complete file.
export const wosHeader=text=>/^FN +(?:Clarivate|Thomson|ISI|Web of Science)\b[^\t\r\n]*\r?\n[\r\n \uFEFF]*VR +1\.0 *(?:\r?\n|$)/i.test(text.trimStart())
export const wosSample=`FN Clarivate Web of Science
VR 1.0
PT J
AU Liu, X
   Müller, A
AF Liu, Xiao
   Müller, Anna
TI 教学虚构样例：氩原子
   与固体材料
SO 虚构材料教学刊
DT Article
LA Chinese
PY 2024
VL 3
IS 2
AR 010301
ER

PT B
DT Book
TI 教学虚构样例：本条为图书，将跳过
ER

PT J
AU Jones, L
TI Fictional teaching example of silica
SO Fictional Materials Journal
DT Review
LA English
PY 2023
VL 5
BP 22
EP 27
ER

EF`
const note='CSL-JSON 统一记为本机导入。预览不会改动项目。'
const isFile=file=>/\.json$/i.test(file?.name||'')

// NoteExpress starts with tags like {Reference Type}:, not a quoted JSON property.
export function isCSL(format,text) {
  return format===csl||/^\s*(?:\[|\{\s*["}])/.test(text)&&!journalText(text)
}
export function cslCount(text) {
  if(text.length>2_000_000) throw Error('超过 200 万字符，请分批导入。')
  let items
  try {items=JSON.parse(text.trim())}
  catch {throw Error('JSON 无法解析。请检查双引号、逗号和末尾方括号，或使用中英示例。')}
  if(!Array.isArray(items)) throw Error('CSL-JSON 须为题录数组。单条记录也要放在 [ ] 内。')
  if(!items.length||items.length>500) throw Error('CSL-JSON 一次需提供 1–500 条题录。')
  if(items.some(x=>!x||typeof x!=='object'||Array.isArray(x))) throw Error('数组中每一项都需要是题录对象。')
  return items.length
}
export function referenceImporter({state,api,endpoint,busy,dialog,finish,openDoi}) {
  let form,project,plan,ticket,beforeFile,timer,view,parked,restore,pending
  let revision=0
  function destroy() {
    revision++
    clearTimeout(timer)
    form=project=plan=ticket=beforeFile=view=restore=pending=null
  }
  function forget() {parked=null}
  const current=()=>form?.isConnected&&state.project===project&&project.selected_plan_id===plan
  const fields=()=>form.elements
  const preview=()=>$('[data-act=cslPreview]',form)
  const submit=()=>$('button[type=submit]',form)
  function mode() {
    const {format,text}=fields()
    if(isFile($('#ref-file').files[0])||isCSL(format.value,text.value)) return csl
    if(format.value==='wos'||format.value==='auto'&&wosHeader(text.value)) return 'wos'
    return format.value===journal||format.value==='auto'&&journalText(text.value)?journal:''
  }
  function revoke() {
    fields().authorized.checked=false
    submit().disabled=true
  }
  function reset() {
    revision++
    clearTimeout(timer)
    ticket=view=restore=pending=null
    $('#ref-replace').hidden=true
    const {authorized,format,source,text}=fields()
    const active=mode(),empty=!text.value.trim()
    revoke()
    authorized.disabled=true
    $('#ref-permission').hidden=true
    $('#ref-permission span').textContent=''
    submit().hidden=true
    preview().hidden=false
    preview().textContent='本机预览'
    preview().disabled=empty
    $('#csl-preview').replaceChildren()
    if(active&&!source.disabled) {
      source.dataset.previous=source.value
      source.value='import'
    }
    if(!active&&source.disabled) source.value=source.dataset.previous||'auto'
    source.disabled=Boolean(active)
    $('#csl-status').textContent=active===csl?note:active===journal?'期刊引用文本 · 仅在本机解析。预览不会导入或访问链接。':
      active==='wos'?'WoS 纯文本 · 只在本机解析。引文 CR、地址、邮箱、摘要和被引次数不入库。':'可在本机预览后逐条选择，确认后才合并。'
    const overview=empty&&format.value==='auto'
    for(const [id,kind] of [['csl',csl],['journal',journal],['wos','wos']])
      $('#'+id+'-guide').hidden=!overview&&active!==kind
    $('.ref-format',form).hidden=!overview&&!active
    for(const sample of $$('.ref-examples button',form)) sample.disabled=!empty
    if(active===csl&&format.value!==csl&&format.value!=='auto') {
      preview().disabled=true
      $('#csl-status').textContent='当前文本像 JSON，请将题录格式切换到 CSL-JSON 或自动识别。'
    }
  }
  function invalidate(message='已改选。条目标记仍按上次预览显示，请核对所选。') {
    revision++
    clearTimeout(timer)
    view.checked=false
    ticket=null
    revoke()
    fields().authorized.disabled=true
    $('#ref-permission').hidden=true
    $('#ref-permission span').textContent=''
    submit().hidden=true
    preview().textContent='核对所选'
    preview().hidden=!view.picks.size
    $('#ref-impact').textContent=view.picks.size?message:'请先选择要导入的题录。'
    reviewCount(view,false)
  }
  function list(focus=false) {
    reviewList(view,view.checked,focus)
  }
  function input(el) {
    if(!current()||el.form!==form) return
    if(el.name==='authorized') {
      submit().disabled=!el.checked||!ticket
      return
    }
    if(view&&el.closest('#csl-preview')) {
      if(el.id==='ref-find'||el.id==='jr-mode') {
        view.query=$('#ref-find').value
        view.mode=$('#jr-mode').value
        view.page=0
        list()
      } else if(el.id==='ref-page') {
        view.page=Number(el.value)
        list(true)
      } else if(el.dataset.refIndex!==undefined) {
        const i=Number(el.dataset.refIndex)
        if(!view.rows[i-1]?.accepted) return
        if(el.checked) view.picks.add(i)
        else view.picks.delete(i)
        invalidate()
        if(['included','excluded'].includes(view.mode)) list(true)
      } else if(view.gb&&el.dataset.journalDoi!==undefined) {
        revoke()
        journalInput(view.gb,el)
        if(view.mode==='chosen') list(true)
      }
      return
    }
    if(el.name==='format') {
      beforeFile=null
      $('#wos-guide').open=el.value==='wos'
    }
    if(el.name==='text') $('#ref-file').value=''
    if(el.name==='text'||el.id==='ref-file') $('#ref-decoded').textContent=''
    reset()
  }
  function open() {
    dialog('导入题录',importForm(Boolean(state.boot.csl_example),Boolean(state.boot.journal_example)),'discovery ref-import')
    project=state.project
    plan=project.selected_plan_id
    form=$('#import-refs')
    // A native maxlength silently clips pastes before the input event. Refuse
    // an oversized paste as a whole, keeping any existing citation intact.
    fields().text.onpaste=event=>{
      const field=event.currentTarget,content=event.clipboardData?.getData('text/plain')
      if(!current()||!content) return
      const length=field.value.length-field.selectionEnd+field.selectionStart
      const normalized=content.replace(/\r\n?/g,'\n')
      if(length+normalized.length>field.maxLength) {
        event.preventDefault()
        reset()
        $('#ref-decoded').textContent='粘贴会超出 200 万字符，已保留原文。请分批粘贴。'
      } else if(!field.value&&normalized.length>=32768&&normalized.includes('\n')&&event.cancelable) {
        // Bulk native insertion into an empty textarea can take many seconds
        // for thousands of lines. Assign once, preserving native edits otherwise.
        event.preventDefault()
        field.value=normalized
        field.dispatchEvent(new Event('input',{bubbles:true}))
        field.scrollTop=0
        $('#ref-decoded').textContent=`已粘贴 ${normalized.length} 字符。请在本机预览并选择。`
      }
    }
    const draft=parked?.pid===project.id&&parked.body.plan_id===plan?parked:null
    if(draft) {
      fields().format.value=draft.body.format
      fields().source.value=draft.source
      fields().text.value=draft.body.text
      $('#ref-decoded').textContent='已恢复带入 DOI 前的文本。原授权已清除，合并前请重新预览。'
    }
    forget()
    reset()
    restore=draft?.indices
  }
  function example(kind) {
    if(!current()||fields().text.value.trim()) return
    const text=kind==='wos'?wosSample:kind===csl?state.boot.csl_example:state.boot.journal_example
    if(typeof text!=='string'||kind===csl&&cslCount(text)!==2||kind===journal&&!journalText(text))
      throw Error('本机示例不可用，请粘贴题录。')
    if(fields().format.value!==kind) beforeFile=fields().format.value
    fields().format.value=kind
    fields().text.value=text
    $('#ref-file').value=''
    $('#ref-decoded').textContent='已填入虚构示例，仅供练习，请勿引用。'
    reset()
    fields().text.focus()
    fields().text.scrollTop=0
  }
  async function read(file) {
    if(!file||!current()) return
    const target=form
    reset()
    if(file.size>8_000_000) throw Error('题录文件过大，请分批导入。')
    const {text,encoding}=decodeBibliography(new Uint8Array(await file.arrayBuffer()))
    if(!current()||target!==form||$('#ref-file').files[0]!==file) return
    const draft=fields().text.value
    if(draft.trim()&&(wosHeader(text)||wosHeader(draft)||fields().format.value==='wos')) {
      $('#ref-file').value=''
      pending={text,encoding,json:isFile(file),draft}
      $('#ref-replace').hidden=false
      preview().disabled=true
      // busy() keeps the dialog inert until decoding completes.
      const choice=pending
      setTimeout(()=>{if(current()&&pending===choice) $('[data-act=keepRefs]',form).focus()},0)
      return
    }
    useFile(text,encoding,isFile(file))
  }
  function decide(replace) {
    if(!current()||!pending) return
    const {text,encoding,json,draft}=pending
    reset()
    if(replace&&fields().text.value===draft) useFile(text,encoding,json)
    else $('#ref-decoded').textContent='已保留文本框内容，请重新预览。'
    fields().text.focus()
  }
  function useFile(text,encoding,json) {
    const {format}=fields()
    if(json||isCSL('auto',text)) {
      if(encoding!=='utf-8') throw Error('请选择 UTF-8 编码的 CSL-JSON 文件。')
      if(format.value!==csl) beforeFile=format.value
      format.value=csl
    } else if(beforeFile) {
      format.value=wosHeader(text)?'auto':beforeFile
      beforeFile=null
    }
    fields().text.value=text
    fields().text.scrollTop=0
    reset()
    $('#ref-decoded').textContent=`已按 ${encoding.toUpperCase()} 解码，共 ${text.length} 字符。以文本框里的内容为准。`
  }
  function readError(el) {
    if(!current()||el.form!==form) return
    el.value=''
    reset()
    $('#ref-decoded').textContent='未读入新文件，文本框内容保持原样。'
  }
  function request() {
    const {source,format,text}=fields()
    return {plan_id:plan,review_items:true,source:source.value,format:mode()===csl?csl:format.value,text:text.value}
  }
  function unchanged() {
    if(!sameRequest(view.body,request())) {
      reset()
      throw Error('题录内容已改变，请重新预览并确认。')
    }
  }
  async function look() {
    if(!current()||pending||preview().disabled) return
    const target=form,body=request(),kind=mode(),old=view
    if(old) {
      unchanged()
      if(!old.picks.size||ticket) return
      body.selected_indices=indices(old)
      invalidate()
    }
    const turn=++revision
    const count=kind===csl?cslCount(body.text):0
    if(body.text.length>2_000_000) throw Error('超过 200 万字符，请分批导入。')
    const active=()=>current()&&target===form&&turn===revision&&sameRequest(body,request())&&mode()===kind
    await busy('正在本机核对题录…',async()=>{
      const data=await api(endpoint('/literature/import/preview'),body)
      if(!active()) return
      const hash=await digest(JSON.stringify([body.source,body.format,body.text],null,2))
      if(!active()) return
      if(data?.request_sha256!==hash) throw Error('预览对应的题录文本不符，请重新预览。')
      const next=prepareReview(data,body,kind,count)
      if(!Array.isArray(data.unavailable_ids)||!data.unavailable_ids.every(id=>typeof id==='string'&&id))
        throw Error('缺少合并后的勾选检查，请重新预览。')
      if(!data.blocked&&data.unavailable_ids.some(id=>state.search.library.ids.has(id)))
        data.blocked='合并会影响尚未保存的普通书目勾选。请取消冲突条目，再核对所选。'
      if(old) {
        if(next.data.format!==old.data.format||next.rows.length!==old.rows.length)
          throw Error('题录格式或条数有变化，请重新预览。')
        Object.assign(next,{mode:old.mode,page:old.page,query:old.query})
        if(next.gb) next.gb.ids=new Set([...old.gb.ids].filter(key=>next.gb.unique.has(key)))
      }
      view=next
      const box=$('#csl-preview')
      box.innerHTML=reviewHTML(view)
      $('#ref-find').value=view.query
      // The search box is local. Enter must never submit this form.
      $('#ref-find').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing) e.preventDefault()}
      $('#csl-status').textContent=''
      for(const warning of $$('.warning',box)) warning.tabIndex=0
      preview().hidden=true
      // Returning from DOI lookup may have changed the project's duplicates.
      // Never turn an earlier subset into an implicit all-items selection.
      const saved=restore
      restore=null
      if(saved&&!sameIndices(saved,data.selected_indices)) {
        view.picks=new Set(saved.filter(i=>view.rows[i-1]?.accepted))
        invalidate('已恢复此前仍可导入的选择，请核对所选。')
        list()
        return
      }
      view.checked=true
      list()
      if(!data.accepted||data.blocked) return
      ticket=data.preview_id
      $('#ref-permission').hidden=false
      $('#ref-permission span').textContent=`我有权使用这些题录，已核对所选 ${data.accepted} 条（预计新增 ${data.added} 条，重复或合并 ${data.merged} 条），同意在本机合并到当前方案。`
      fields().authorized.disabled=false
      submit().hidden=false
      timer=setTimeout(()=>{
        if(active()&&ticket===data.preview_id) invalidate('本次预览已过期。原文与选择已保留，请重新核对所选。')
      },600000)
    })
    if(active()&&view) {
      $('#csl-preview').focus({preventScroll:true})
      $('#csl-preview').scrollIntoView({block:'start'})
    }
  }
  async function save(target) {
    if(!current()||target!==form||!form.reportValidity()||!fields().authorized.checked||!view||!ticket) return
    unchanged()
    const selected_indices=indices(view)
    if(!sameIndices(view.data.selected_indices,selected_indices)||view.data.blocked) {
      invalidate()
      throw Error('选集已改变，请重新核对。')
    }
    const body={...request(),preview_id:ticket,selected_indices,consent:true}
    invalidate('确认仅本次有效。如需重试，请核对所选。')
    await busy('正在本机合并所选题录…',async()=>{
      const next=await api(endpoint('/literature/import'),body)
      if(current()&&target===form) finish(next)
    })
  }
  const action=fn=>button=>{
    if(!current()||!view||!$('#csl-preview',form)?.contains(button)) return
    unchanged()
    return fn(view,button)
  }
  const gbAction=fn=>action((v,b)=>{if(v.gb) return fn(v.gb,b)})
  function transfer(v) {
    const selected=selectedDOIs(v)
    if(!selected.length||selected.length!==v.ids.size) return
    // No import ticket, file, import choices or credentials enter DOI lookup.
    parked={pid:project.id,body:request(),indices:indices(view),source:fields().source.dataset.previous||'auto'}
    openDoi(selected.map(r=>r.key).join('\n'))
    $('#journal-context').innerHTML=journalContext(selected,v.rows)
    $('#doi-input').focus()
  }
  const turn=delta=>action(v=>{v.page+=delta;list(true)})
  const bulk=mode=>action(v=>{
    const rows=mode==='only'?matches(v):mode==='all'?v.rows:[]
    const chosen=rows.filter(r=>r.accepted).map(r=>r.index)
    if(sameIndices(chosen,indices(v))) return
    v.picks=new Set(chosen)
    if(mode==='only'&&v.mode==='excluded') v.mode=$('#jr-mode').value='included'
    invalidate()
    list()
  })
  return {destroy,forget,input,read,readError,save,actions:{
    keepRefs:()=>decide(false),replaceRefs:()=>decide(true),wosExample:()=>example('wos'),
    importRefs:open,cslExample:()=>example(csl),journalExample:()=>example(journal),cslPreview:look,
    reviewOnly:bulk('only'),reviewAll:bulk('all'),reviewNone:bulk('none'),reviewCheck:action(look),
    reviewEnd:action(()=>{if(ticket) fields().authorized.focus()}),
    reviewReset:action(v=>{
      v.mode=$('#jr-mode').value='all'
      v.query=$('#ref-find').value=''
      v.page=0
      list()
      $('#ref-find').focus()
    }),
    journalPrev:turn(-1),journalNext:turn(1),journalCopy:gbAction(copyJournal),journalTransfer:gbAction(transfer),
    journalClear:gbAction(v=>{
      revoke()
      v.ids.clear()
      if(view.mode==='chosen') {
        view.mode=$('#jr-mode').value='doi'
        view.page=0
        list()
      } else syncJournal(v)
    }),
    journalLocate:action((v,b)=>{
      if(v.gb||v.data.format==='wos') locateJournal(v,fields().text,Number(b.dataset.row))
    }),
    journalBack:()=>{if(parked&&$('#doi-from-journal')) open()}
  }}
}
const sameRequest=(a,b)=>a.plan_id===b.plan_id&&a.format===b.format&&a.source===b.source&&a.text===b.text

// Each link must name the exact class and the current project's ZIP snapshot.
export function cslArchive(archive,p) {
  const base=archive?.url
  if(!Array.isArray(archive?.csl_files)||typeof base!=='string'||
    !/^\/api\/projects\/[a-f0-9]{32}\/exports\/[a-f0-9]{32}$/.test(base)||!base.startsWith('/api/projects/'+p.id+'/')) return ''
  const links=Object.entries(collectionTitles).map(([kind,label])=>{
    const files=archive.csl_files.filter(f=>f?.kind===kind),name=kind+'.csl.json'
    if(files.length!==1||files[0].path!==kind+'/'+name||files[0].url!==base+'/'+name) return ''
    return `<a class="text" data-kind="${kind}" href="${base}/${name}" download="${name}">${icon('download',15)}${label}</a>`
  }).join('')
  return links?`<section id="csl-snapshot"><strong>此 ZIP 内的 CSL-JSON</strong>
    <div class="row wrap">${links}</div></section>`:''
}
export async function cslFile(response,expected) {
  const error='下载内容与题录选择不符，请重新打开项目，核对有效题录后保存。'
  if(response.headers.get('content-type')?.split(';')[0].trim()!=='application/vnd.citationstyles.csl+json') throw Error(error)
  const blob=await response.blob()
  let rows
  try {rows=JSON.parse(await blob.text())} catch {throw Error(error)}
  if(!Array.isArray(rows)||!rows.length||rows.length!==expected||
    rows.some(r=>[r?.id,r?.type,r?.title].some(x=>typeof x!=='string'||!x.trim()))||
    new Set(rows.map(r=>r.id)).size!==rows.length) throw Error(error)
  return blob
}
