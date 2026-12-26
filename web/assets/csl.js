import { $, esc, icon, warnings } from './ui.js'
import { digest } from './precision.js'
import { collectionTitles, decodeBibliography, importForm } from './library.js'

const csl='csl-json'
const note='CSL-JSON 统一记为本机导入。预览不会合并或勾选题录。'
const permission='我有权使用这些题录，同意在本机合并到当前方案。导入不会自动勾选或核实文献。'
const isFile=file=>/\.json$/i.test(file?.name||'')

// NoteExpress starts with tags like {Reference Type}:, not a quoted JSON property.
export function isCSL(format,text) {
  return format===csl||/^\s*(?:\[|\{\s*["}])/.test(text)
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
export function cslPreviewHTML(v,plan,count) {
  const validString=x=>typeof x==='string'&&Boolean(x.trim())
  const size=(x,max)=>Number.isInteger(x)&&x>=0&&x<=max
  if(!validString(v?.preview_id)||v.plan_id!==plan||v.format!==csl||v.source!=='import'||v.total!==count||
     !size(count,500)||!size(v.accepted,count)||!v.accepted||!size(v.skipped,count)||v.accepted+v.skipped!==count||
     !size(v.added,v.accepted)||!size(v.exportable,v.accepted)||!Array.isArray(v.items)||v.items.length!==Math.min(v.accepted,5)||
     v.items.some(x=>!validString(x?.title)||!validString(x.journal)||!/^\d{4}$/.test(String(x.year))||
       !Array.isArray(x.authors)||!x.authors.every(validString)||x.doi!=null&&typeof x.doi!=='string')||
     !Array.isArray(v.warnings)||!v.warnings.every(x=>typeof x==='string'))
    throw Error('返回的题录来源、数量或样例与本次预览不符，请重新核对。')
  return `<section class="ref-summary">
    <div class="row between wrap"><strong>本机导入 · CSL-JSON</strong><span class="badge neutral">共 ${count} 条</span></div>
    <dl>${[['接纳',v.accepted],['跳过',v.skipped],['预计新增',v.added],['可入普通书目',v.exportable]]
      .map(([name,n])=>`<div><dt>${name}</dt><dd>${n}</dd></div>`).join('')}</dl>
    <small>可入普通书目的数量按接纳项统计。合并时会去重，已有题录可能更新。${v.accepted>5?'下方仅列前 5 条。':''}</small>
    <ol aria-label="接纳的题录预览">${v.items.map(x=>`<li>
      <b>${esc(x.title)}</b><small>${esc(x.authors.join('、')||'作者待补')} · ${esc(x.journal)} · ${esc(x.year)}</small>
      <small>${x.doi?'DOI '+esc(x.doi):'无 DOI'}</small></li>`).join('')}</ol>
    <small>不保留原 ID、外部链接、审核或分区结论。预览仅列年份，请核对作者顺序，合并后可在一般文库查看已保存的日期与卷期。</small>
  </section>${warnings(v.warnings)}`
}

export function referenceImporter({state,api,endpoint,busy,dialog,finish}) {
  let form,project,plan,ticket,beforeFile
  function destroy() {
    form=project=plan=ticket=beforeFile=null
  }
  const current=()=>form?.isConnected&&state.project===project&&project.selected_plan_id===plan
  const fields=()=>form.elements
  const preview=()=>$('[data-act=cslPreview]',form)
  const submit=()=>$('button[type=submit]',form)
  const json=()=>isFile($('#ref-file').files[0])||isCSL(fields().format.value,fields().text.value)
  function reset() {
    ticket=null
    const {authorized,format,source,text}=fields()
    const active=json()
    authorized.checked=false
    authorized.disabled=active
    $('#ref-permission').hidden=active
    $('#ref-permission span').textContent=permission
    submit().disabled=true
    submit().hidden=active
    preview().hidden=!active
    preview().disabled=!text.value.trim()
    $('#csl-preview').replaceChildren()
    if(active&&!source.disabled) {
      source.dataset.previous=source.value
      source.value='import'
    }
    if(!active&&source.disabled) source.value=source.dataset.previous||'auto'
    source.disabled=active
    $('#csl-status').textContent=active?note:''
    const sample=$('[data-act=cslExample]',form)
    if(sample) sample.disabled=Boolean(text.value.trim())
    if(active&&format.value!==csl&&format.value!=='auto') {
      preview().disabled=true
      $('#csl-status').textContent='当前文本像 JSON，请将导出格式切换到 CSL-JSON 或自动识别。'
    }
  }
  function input(el) {
    if(!form||el.form!==form) return
    if(el.name==='authorized') {
      submit().disabled=!el.checked||json()&&!ticket
      return
    }
    if(el.name==='format') beforeFile=null
    if(el.name==='text') $('#ref-file').value=''
    if(el.name==='text'||el.id==='ref-file') $('#ref-decoded').textContent=''
    reset()
  }
  function open() {
    dialog('题录导入 · CSL-JSON 等',importForm(Boolean(state.boot.csl_example)),'discovery ref-import')
    project=state.project
    plan=project.selected_plan_id
    form=$('#import-refs')
    reset()
  }
  function example() {
    if(!current()||fields().text.value.trim()) return
    const text=state.boot.csl_example
    if(typeof text!=='string'||cslCount(text)!==2) throw Error('本机示例不可用，请粘贴 CSL-JSON 题录数组。')
    if(fields().format.value!==csl) beforeFile=fields().format.value
    fields().format.value=csl
    fields().text.value=text
    $('#ref-file').value=''
    $('#ref-decoded').textContent='已填入两条虚构示例，仅供练习，请勿引用。'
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
    const {format}=fields()
    if(isFile(file)||isCSL('auto',text)) {
      if(encoding!=='utf-8') throw Error('请选择 UTF-8 编码的 CSL-JSON 文件。')
      if(format.value!==csl) beforeFile=format.value
      format.value=csl
    } else if(beforeFile) {
      format.value=beforeFile
      beforeFile=null
    }
    fields().text.value=text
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
    return {plan_id:plan,source:source.value,format:json()?csl:format.value,text:text.value}
  }
  async function look() {
    if(!current()||!json()||preview().disabled) return
    reset()
    const target=form,body=request(),count=cslCount(body.text)
    await busy('正在本机预览题录…',async()=>{
      const data=await api(endpoint('/literature/import/preview'),body)
      if(data?.request_sha256!==undefined&&data.request_sha256!==await digest(JSON.stringify([body.source,body.format,body.text],null,2)))
        throw Error('预览对应的题录文本不符，请重新预览。')
      if(!current()||target!==form||!sameRequest(body,request())) return
      const box=$('#csl-preview')
      box.innerHTML=cslPreviewHTML(data,plan,count)
      $('#csl-status').textContent=''
      const warning=$('.warning',box)
      if(warning&&warning.scrollHeight>warning.clientHeight) warning.tabIndex=0
      ticket={body,preview_id:data.preview_id}
      $('#ref-permission').hidden=false
      $('#ref-permission span').textContent='我有权使用这些题录，已核对预览和限制，同意在本机合并到当前方案。'
      fields().authorized.disabled=false
      preview().hidden=true
      submit().hidden=false
    })
    if(ticket) {
      $('#csl-preview').focus({preventScroll:true})
      $('#csl-preview').scrollIntoView({block:'start'})
    }
  }
  async function save(target) {
    if(!current()||target!==form||!form.reportValidity()||!fields().authorized.checked) return
    const body=request()
    if(json()||ticket) {
      if(!ticket||!json()||!sameRequest(ticket.body,body)) {
        reset()
        throw Error('题录内容已改变，请重新预览并确认。')
      }
      Object.assign(body,{preview_id:ticket.preview_id,consent:true})
    }
    reset()
    await busy('正在本机解析并合并题录…',async()=>{
      const next=await api(endpoint('/literature/import'),body)
      if(current()&&target===form) finish(next)
    })
  }
  return {destroy,input,read,readError,save,actions:{importRefs:open,cslExample:example,cslPreview:look}}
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
