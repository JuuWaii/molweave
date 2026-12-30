import { doiFinder } from './doi-finder.js'
import { bindByline, bylineNote } from './byline-review.js'
import { alexMode, alexOption, alexPanel, switchAlex, alexConsent, clearAlex, consumeAlex, sendOnce, compareIssue } from './openalex.js'
import { $, $$, btn, esc, option, warnings } from './ui.js'
import { sourceName, matchesDoiQuery } from './discovery.js'
import { languages, ordinaryRecords } from './library.js'
import { fields, lists, choices, itemText, shown, fieldRequest, storedOrigin, storedEditor, matchesSource } from './stored.js'
export {fieldRequest}
const required=new Set(['title','authors','journal','date'])
const names={manual:'手工录入',corrected:'人工校补',reused:'本机复用'}
const providers=['crossref','openalex']
const sourceStates={ok:'已取回',partial:'题录不完整',unavailable:'未取得题录'}
function sourceStatus(c,k) {
  const value=c.source_status?.[k]
  return Object.hasOwn(sourceStates,value)?' · '+sourceStates[value]:''
}
export function editable(ref) {
  return Boolean(ref?.id&&!ref.curation&&!ref.builtin&&!ref.verified&&!ref.method_verified&&!ref.user_review&&
    !(ref.metadata_verified&&ref.pmcid)&&ref.source!=='builtin'&&!ref.sources?.includes('builtin')&&
    !ref.source_records?.some(r=>r.source==='builtin'))
}
export function canFindDoi(r) {
  return Boolean(r?.id&&!r.doi&&!['book','conference','thesis'].includes(r.document_type)&&
    (r.curation?!r.builtin&&!r.verified&&!r.user_review&&!r.method_verified&&r.bibliography_exportable===true&&
      ['manual','corrected','reused'].includes(r.curation.kind):editable(r)))
}
export function bookFields(r={}) {
  const out={}
  for(const k of Object.keys(fields)) {
    const value=r[k]
    out[k]=lists.has(k)?Array.isArray(value)?value.join('\n'):value||'':String(value??'')
  }
  out.date=out.date||String(r.year||'')
  out.issn=out.issn||r.issns?.[0]||''
  out.pages=out.pages||r.page||''
  out.language=Object.hasOwn(languages,out.language)?out.language:'unknown'
  out.document_type=['journal-article','review','thesis','conference','book','other'].includes(out.document_type)?
    out.document_type:r.title?'other':'journal-article'
  return out
}
function brief(r) {
  return `<strong>${esc(r.title||'题名待补')}</strong>
    <small>${esc([r.authors?.join('、'),r.journal,r.date||r.year,r.doi].filter(Boolean).join(' · '))}</small>`
}
function details(data,original) {
  const rows=Object.entries(fields).map(([k,title])=>{
    const value=itemText(k,data[k])
    const old=original&&itemText(k,original[k])
    const changed=original&&old!==value
    if(!value&&!changed) return ''
    const from=changed?`<small>原题录　${esc(old||'未提供')}</small>`:''
    const count=k==='authors'&&original?`<small>${data.authors.length} 条 · ${changed?'有改动':'顺序及姓名未改'}</small>`:''
    return `<div${changed?' class="book-change"':''}><dt>${title}${count}</dt><dd>${from}${changed?'<b>副本　</b>':''}${esc(value||'已清空')}</dd></div>`
  })
  return `<dl class="book-fields">${rows.join('')}</dl>`
}
export function curatedCard(r,i) {
  const c=r.curation
  return `<div class="row between wrap book-actions">
    <details class="book-details"><summary>${esc(names[c.kind])} · 来源与依据</summary>
      <small>仅供一般文库，不作为方法核实或分区证明。${c.recorded_at?esc(new Date(c.recorded_at).toLocaleString('zh-CN')):''}</small>
      ${c.basis?`<p>核对依据　${esc(c.basis)}</p>`:''}${details(r)}
      ${storedOrigin(c,details)}
      ${c.original?`<details><summary>校补前的原始题录</summary>${details(c.original)}</details>`:''}
      ${c.compared_at?`<small>对照时间　${esc(new Date(c.compared_at).toLocaleString('zh-CN'))}</small>`:''}
      ${(c.options||[]).map(o=>`<details><summary>${esc(sourceName(o.source))}${sourceStatus(c,o.source)} · 对照时的题录</summary>
        ${o.record?details(o.record):'<p>未取得可对照的题录。</p>'}</details>`).join('')}
    </details>
    ${btn('bookRemove','撤回副本','trash','text danger',`data-i="${i}"`)}
  </div>`
}
export function validComparisonPreview(view,doi) {
  return Boolean(view?.preview_id&&view.doi===doi&&Array.isArray(view.sources)&&view.sources.length===2&&
    Array.isArray(view.queries)&&view.queries.length===2&&
    providers.every(k=>view.sources.includes(k)&&view.queries.some(q=>matchesDoiQuery(q,k,doi))))
}
function comparisonTable(c) {
  const columns=[{source:'原题录',record:c.original},...c.options]
  const rows=Object.keys(fields).filter(k=>columns.some(o=>o.record&&itemText(k,o.record[k])))
  const row=k=>`<div class="comparison-field">
    <strong>${fields[k]}${c.differences.includes(k)?' <span class="badge amber">差异</span>':''}</strong>
    <div>${columns.map(({source,record},i)=>`<div><b>${esc(sourceName(source))}</b>
      <span>${shown(k,record?.[k])}</span>
      ${k!=='doi'&&record&&itemText(k,record[k])?btn('bookTake','填入此项','','text',
        `data-i="${i}" data-field="${k}" aria-label="采用${esc(sourceName(source))}的${fields[k]}"`):''}
    </div>`).join('')}</div></div>`
  return `<div class="stack">
    <p>只会改动你主动填入的字段。来源可能漏列作者，请按原文核对全部姓名与署名顺序。</p>
    ${c.source_status?`<small>${providers.map(k=>sourceName(k)+sourceStatus(c,k)).join('　')}</small>`:''}
    ${compareIssue(c.warnings)}${warnings([...(c.warnings||[]),...c.options.map(o=>o.warning)])}
    <div id="compare-list">${rows.filter(k=>c.differences.includes(k)).map(row).join('')}
      <details><summary>一致字段</summary>${rows.filter(k=>!c.differences.includes(k)).map(row).join('')}</details>
    </div>
    <div class="row between wrap">${btn('compareDetach','移除对照，保留表单','close','text')}${btn('compareClose','继续编辑','edit','outline')}</div>
  </div>`
}
function editor(r,d,online) {
  const value=d.values
  const input=(k,hint='')=>{
    const label=`${fields[k]}${hint?` <span class="optional">${hint}</span>`:''}`
    const attr=`name="${k}" ${required.has(k)?'required':''}`
    if(choices[k]) return `<label>${label}<select ${attr}>${Object.entries(choices[k]).filter(([id])=>k!=='document_type'||id!=='unknown')
      .map(([id,text])=>option(id,text,value[k])).join('')}</select></label>`
    if(lists.has(k)) return `<label>${label}<textarea ${attr} rows="${k==='authors'?Math.min(7,Math.max(3,value[k].split('\n').length)):2}">${esc(value[k])}</textarea></label>`
    return `<label>${label}<input ${attr} value="${esc(value[k])}" ${k==='doi'&&r?.doi?'readonly':''}
      ${k==='date'?'placeholder="YYYY、YYYY-MM 或 YYYY-MM-DD"':''}></label>`
  }
  return `<div class="stack" id="book-section">
    <div><strong>仅用于一般文库</strong>
      <small>${r?'另存普通书目副本，原候选和核验信息保留。':'录入你有权使用的公开书目信息。'}关闭后在当前页面保留编辑，预览后需另行确认。</small>
    </div>
    ${bylineNote(r)}
    ${r?`<details><summary>查看校补前的原题录</summary>${details(bookFields(r))}</details>`:''}
    ${online&&!r.metadata_verified?'<div id="stored-root" class="demo"></div>':''}
    ${online?`<details id="dual-source" class="demo">
      <summary>同 DOI 双源对照 · 可选联网</summary><div class="stack" id="compare-panel"></div>
    </details>`:''}
    <div id="book-undo" role="status"></div>
    <form id="book-editor" class="stack" autocomplete="off" spellcheck="false">
      <small id="book-missing" role="status"></small>
      ${input('title')}
      <div>
        ${input('authors','每行一位，按原刊顺序填写，勿将地址当作署名')}
        <details id="author-index"><summary>逐行核对署名</summary><small></small><ol></ol></details>
      </div>
      <div class="line">${input('journal')}${input('date','按已知精度填写')}</div>
      <div>
        ${input('doi',r?.doi?'原 DOI 固定':r?.curation?'补充 DOI 后另存，原副本保留':'选填，仅填编号')}
        ${canFindDoi(r)?`<div class="row between wrap finder-entry">
          ${btn('doiLookup','查找 DOI','search','text','id="finder-open"')}
          <small id="finder-note" role="status"></small>
        </div>`:''}
      </div>
      <div class="book-location">
        <div class="line">${input('pages')}${input('article_number')}</div>
        <small>单个数字可能是单页，也可能是文章号。请按原刊分栏填写，原刊同时列出时可都保留。</small>
        <span id="page-feedback" role="status"></span>
        ${btn('bookMovePage','把页码移到文章号并清空页码','next','text','hidden')}
        ${btn('bookUndoPage','撤销移动','reset','text','hidden')}
      </div>
      <details id="other-fields"><summary>卷期、ISSN、语种与分类</summary>
        <div class="stack">
          <div class="line">${input('volume')}${input('issue')}</div>
          ${input('issn','仅填一项')}<div class="line">${input('document_type')}${input('language')}</div>
          <div class="line">${input('keywords','每行一项')}${input('classifications','每行一项')}</div>
        </div>
      </details>
      <label>核对依据<input name="basis" required aria-describedby="basis-help" value="${esc(d.basis)}" placeholder="例如期刊首页，已核对署名和文章号"></label>
      <small id="basis-help">只写依据或 DOI 编号与核对内容，不要粘贴网址。请勿填写个人资料、路径或密钥。勾选导出后，ZIP 与报告会包含核对依据和对照字段。</small>
      <div class="row between wrap">${btn('bookDiscard','放弃草稿','trash','text danger')}
        <button type="submit" class="primary">本机预览</button></div>
    </form>
    <div id="book-preview" class="stack"></div>
  </div>`
}
// The service collapses whitespace in these fields, keeping the exact name
// order and both locators. Refuse a swapped or stale response before approval.
function matchesEdit(row,body,planId) {
  const text=s=>s.replace(/\s+/gu,' ').trim()
  const draft=body.fields
  return row?.plan_id===planId&&row.verified===false&&row.method_verified===false&&
    row.curation?.kind===(body.reference_id?'corrected':'manual')&&
    row.curation.reference_id===(body.reference_id||null)&&row.curation.basis===text(body.basis)&&
    Array.isArray(row.authors)&&row.authors.length===draft.authors.length&&
    draft.authors.every((name,i)=>text(name)===row.authors[i])&&
    (!/^10\.\d{4,9}\//i.test(draft.doi)||row.doi===draft.doi.toLowerCase())&&
    row.pages===text(draft.pages)&&row.article_number===text(draft.article_number)
}
const editKey=ref=>ref?.id||'__new__'
const raw=()=>Object.fromEntries(new FormData($('#book-editor')))
const toPreview=()=>$('#book-preview').scrollIntoView({block:'nearest'})
const compareStart=()=>`<small>将向 Crossref 和 OpenAlex 各查询一次相同 DOI。只发送 DOI，编辑内容和依据留在本机。</small>
  ${btn('comparePreview','核对发送目标','eye','outline')}`
function confirmPanel(id,action,label,check,disabled=false) {
  return `<label class="check"><input type="checkbox" id="${id}" ${disabled?'disabled':''}>${check}</label>
    <div class="row end">${btn('close','取消','','outline')}${btn(action,label,'check','primary','disabled')}</div>`
}
function reusePage(projects) {
  return `<div class="stack"><p>仅从明确选定的本机项目读取可复用书目。原项目不变，不复制项目标识、私有备注、分区或核验结论。</p>
    ${projects.length?`<label>来源项目<select id="reuse-project"><option value="">请选择本机项目</option>
      ${projects.map((p,i)=>option(String(i),p.name+' · '+new Date(p.updated_at).toLocaleString('zh-CN'))).join('')}</select></label>
      <div class="row end">${btn('reuseList','读取可复用书目','book','outline','disabled')}</div>
      <div id="reuse-list" class="stack"></div><div id="reuse-preview" class="stack"></div>`:
      '<small>尚无其他本机项目。已有题录文件可从「中文与题录导入」合并。</small>'}</div>`
}
function reuseRows(rows) {
  if(!rows.length) return '<p>该项目暂无可用书目，请检查题录完整性或选择其他项目。</p>'
  return `<input aria-label="在可复用书目中搜索" type="search" autocomplete="off" id="reuse-search" placeholder="按题名、作者或 DOI 查找">
    <div class="reuse-rows">${rows.map((r,i)=>`<label class="check"><input type="checkbox" name="reuse" value="${i}">
      <span>${brief(r)}</span></label>`).join('')}</div>
    <div class="row between"><small id="reuse-count" role="status">已选 0 / 50</small>${btn('reusePreview','预览所选','eye','primary','disabled')}</div>`
}
const confirmations={'book-confirmed':'bookSave','reuse-confirmed':'reuseSave','remove-confirmed':'removeSave'}
export function curation({state,dialog,closeModal,busy,api,endpoint,render,toast,keepSelection}) {
  let ref,comparison,ticket,undo,projects,rows,source,stored,trigger,byline,finder
  function destroy() {
    finder?.destroy()
    finder=null
    stored?.destroy()
    ref=comparison=ticket=undo=projects=rows=source=stored=trigger=byline=null
  }
  const plan=()=>({plan_id:state.project.selected_plan_id})
  const call=(path,body)=>api(endpoint('/curation/'+path),{...plan(),...body})
  function updated(p,message,restored=null) {
    keepSelection(p,true)
    state.search.library.restored=restored
    state.search.library.filter={}
    Object.assign(state.search,{view:'library',page:0,source:''})
    render()
    $('.book-tabs').scrollIntoView({block:'start'})
    toast(message)
  }
  function edit(index,origin) {
    const r=Number.isInteger(index)?state.project.literature[index]:null
    if(Number.isInteger(index)&&(!editable(r)||r.plan_id!==plan().plan_id)) throw Error('请核对题录范围。')
    openEditor(r,origin?.isConnected?origin:r?$(`[data-act=bookCorrect][data-i="${index}"]`):$('[data-act=bookManual]'))
  }
  function find(index) {
    const r=ordinaryRecords(state.project)[index]
    if(!canFindDoi(r)||r.plan_id!==plan().plan_id) throw Error('请重新选择当前方案的无 DOI 期刊题录。')
    openEditor(r,$(`[data-act=doiFind][data-i="${index}"]`))
    lookup()
  }
  function lookup() {
    if(!canFindDoi(ref)||finder) return
    const field=$('#book-editor [name=doi]')
    if(field.value) {
      $('#finder-note').textContent='已保留草稿里的 DOI。如需重新查找，请先手动清空该栏。'
      field.focus()
      return
    }
    remember()
    const base=$('#book-section')
    base.hidden=true
    $('#modal-title').textContent='查找可能的 DOI'
    finder=doiFinder({state,ref,api,path:endpoint('/doi-finder/'),section:base,finish(doi){
      finder=null
      base.hidden=false
      $('#modal-title').textContent='校补题录'
      if(!doi) return $('#finder-open').focus()
      if(field.value) return field.focus()
      undo={field,value:''}
      field.value=doi
      remember()
      $('#book-undo').innerHTML=`<div class="row between wrap"><small>仅补入 DOI。请填写核对依据，再预览副本。</small>${btn('bookUndo','撤销填入','reset','text')}</div>`
      field.focus({preventScroll:true})
      field.scrollIntoView({block:'center'})
    }})
  }
  function openEditor(r,origin) {
    const d=state.bookDrafts.get(editKey(r))||{values:bookFields(r||{}),basis:''}
    const online=Boolean(r?.doi&&/^10\.\d{4,9}\/[-._;()/:a-z0-9+]+$/i.test(r.doi))
    if(d.stored&&(!online||r.metadata_verified||d.stored.reference!==r.id||d.stored.project!==state.project.id||
      d.stored.plan!==r.plan_id||d.stored.item.fields.doi!==r.doi.toLowerCase()))
      throw Error('这条草稿与原题录已不匹配。请重新打开项目再核对。')
    dialog(r?'校补题录':'手工录入书目',editor(r,d,online),'discovery curation-modal')
    ref=r
    byline=bindByline($('#book-editor'),fields,required)
    trigger=origin
    if(r?.curation) $('#book-editor [name=doi]').required=true
    comparison=d.comparison||null
    if($('#stored-root')) stored=storedEditor({
      state,ref,initial:d.stored,raw,remember,hasComparison:()=>!!comparison,busy,call,
      resetUndo:()=>{byline.forgetMove();undo=null;$('#book-undo').replaceChildren()}
    })
    if(online) {
      $('#compare-panel').innerHTML=comparison?comparisonTable(comparison):compareStart()
      $('#dual-source').ontoggle=e=>{
        if(!e.currentTarget.open&&e.currentTarget.isConnected&&ticket?.kind==='compare') remember()
      }
    }
    if(comparison) $('#dual-source').open=true
    if(!r) $('#book-editor [name=title]').focus({preventScroll:true})
  }
  function remember() {
    byline.refresh()
    const {basis,...values}=raw()
    // Form layout may group the two locators before optional volume/issue.
    // Merely viewing a record must never create a draft.
    const original=ref&&bookFields(ref)
    const pristine=original&&!basis&&!comparison&&!stored?.draft&&Object.keys(fields).every(k=>values[k]===original[k])
    if(pristine) state.bookDrafts.delete(editKey(ref))
    else state.bookDrafts.set(editKey(ref),{basis,values,comparison,stored:stored?.draft})
    if(ticket?.kind==='compare') {
      clearAlex()
      $('#compare-panel').innerHTML=compareStart()
    }
    ticket=null
    $('#book-preview').replaceChildren()
  }
  function discard() {
    remember()
    $('#book-preview').innerHTML=`<div class="demo stack">
      <p>放弃本条未保存的编辑与对照？不会删除已保存书目。</p>
      <div class="row end">${btn('bookKeep','继续编辑','','outline')}${btn('bookDrop','确认放弃','trash','text danger')}</div></div>`
    toPreview()
  }
  function comparePreview(use=false) {
    if(!editable(ref)||!ref.doi||stored&&!stored.online()) return
    remember()
    return busy('本机正在准备同 DOI 对照…',async()=>{
      const view=await call('compare/preview',{reference_id:ref.id,...alexOption(use)})
      if(!validComparisonPreview(view,ref.doi.toLowerCase())) throw Error('DOI 或双源地址不符合预期，请核对。')
      const mode=alexMode(view,providers,use)
      ticket={kind:'compare',mode,id:view.preview_id}
      $('#compare-panel').innerHTML=`<div class="request-preview">${view.queries.map(q=>`<code>${esc(q.query)}</code>`).join('')}</div>
        ${alexPanel(mode,view.warnings,'compareAlexMode')}
        ${confirmPanel('compare-consent','compareRun','联网对照一次','同意本次将该 DOI 分别发往 api.crossref.org 和 api.openalex.org 获取书目信息。',mode==='key')}`
    })
  }
  function compareRun() {
    if(ticket?.kind!=='compare'||!$('#compare-consent')?.checked) return
    const {id,mode}=ticket
    ticket=null
    let body
    try {body={reference_id:ref.id,preview_id:id,consent:true,...consumeAlex(mode)}}
    finally {$('#compare-panel').innerHTML=compareStart()}
    return busy('正在独立查询两处来源…',async()=>{
      const c=await sendOnce(body,request=>call('compare',request))
      if(!c.comparison_id||!Array.isArray(c.options)||c.options.length!==2||!Array.isArray(c.differences)||
        c.original?.doi!==ref.doi.toLowerCase()||!providers.every(s=>c.options.some(o=>o.source===s))||
        c.options.some(o=>o.record&&o.record.doi!==c.original.doi)) throw Error('同 DOI 来源无法对应，未带入表单。')
      comparison=c
      remember()
      $('#compare-panel').innerHTML=comparisonTable(c)
    })
  }
  function take(i,key) {
    const row=i?comparison?.options[i-1]?.record:comparison?.original
    if(!row||!Object.hasOwn(fields,key)||key==='doi'||!itemText(key,row[key])) return
    const field=$('#book-editor').elements.namedItem(key)
    byline.forgetMove()
    undo={field,value:field.value}
    field.value=Array.isArray(row[key])?row[key].join('\n'):row[key]
    if(field.closest('details')) $('#other-fields').open=true
    remember()
    $('#book-undo').innerHTML=`<div class="row between wrap"><small>已填入${fields[key]}，请核对。</small>${btn('bookUndo','撤销填入','reset','text')}</div>`
    $('#dual-source').open=false
    field.focus()
    field.scrollIntoView({block:'center'})
  }
  function request() {
    const {basis,...values}=raw()
    return {fields:fieldRequest(values),basis:basis.trim(),...(ref?{reference_id:ref.id}:{}),
      ...(comparison?{comparison_id:comparison.comparison_id}:{}),...stored?.request()}
  }
  function selectionNote(id,removing=false) {
    if(!id) return ''
    const saved=state.project.selected_bibliography_ids?.includes(id),chosen=state.search.library.ids.has(id)
    if(!chosen&&!saved) return ''
    return warnings([`${removing?'撤回后这份副本':'保存后原题录'}将从${saved?'已保存的':'当前未保存的'}一般文库选集中移除。${removing?'原题录恢复后不会自动勾选。':'请另行勾选所需副本。'}`])
  }
  async function checkedCall(path,body) {
    const form=$('#book-editor')
    try {return await call(path,body)} catch(error) {
      if(!form?.isConnected) throw error
      if(body.snapshot_id&&stored?.draft?.snapshot_id===body.snapshot_id&&[404,409,410].includes(error.httpStatus)) stored.conflict()
      $('#book-preview').innerHTML=`<small role="status">已保留编辑内容。${path==='save'?'保存未确认，请先核对项目状态，再决定是否重新预览。':'请检查字段和核对依据后重新预览。'}</small>`
      throw error
    }
  }
  async function preview() {
    if(finder) return
    remember()
    stored?.editing()
    const body=request(),form=$('#book-editor'),project=state.project
    await busy('正在本机校验书目…',async()=>{
      const v=await checkedCall('preview',body)
      if(!form.isConnected||project!==state.project) return
      if(!v.preview_id||!v.record?.id||!matchesEdit(v.record,body,project.selected_plan_id)||
        !matchesSource(v.record,stored?.draft)||JSON.stringify(body)!==JSON.stringify(request()))
        throw Error('书目或来源无法对应，请核对后重新预览。')
      ticket={kind:'book',id:v.preview_id,body,record:v.record}
      $('#book-preview').innerHTML=`<div class="demo"><strong tabindex="-1">将另存为普通书目</strong>
        ${ref?'<small>请核对下列字段，改动处标有原题录和副本。即使姓名未改，也要逐一对照原刊。</small>':''}
        ${details(v.record,v.record.curation.original)}<p>核对依据　${esc(v.record.curation.basis)}</p>
        ${storedOrigin(v.record.curation,details)}${selectionNote(ref?.id)}
        <small>${ref?'一般文库将显示校补副本，保留原记录，可随时撤回。校补不核实方法、SCIE 或分区。':''}另行勾选后才加入导出书目，ZIP 与报告会保留核对依据和对照字段。</small>
      </div>${warnings(v.warnings)}${confirmPanel('book-confirmed','bookSave','保存书目副本','我已核对题名、作者姓名、署名顺序及出版信息，了解此记录不获得严格引用资格。')}`
    })
    if(form.isConnected&&ticket?.kind==='book') {
      $('#book-preview').scrollIntoView({block:'start'})
      $('#book-preview strong').focus({preventScroll:true})
    }
  }
  function save() {
    if(ticket?.kind!=='book'||!$('#book-confirmed')?.checked) return
    const data=ticket
    remember()
    if(JSON.stringify(data.body)!==JSON.stringify(request())) throw Error('内容已变化，请重新预览。')
    const form=$('#book-editor'),project=state.project
    return busy('正在保存普通书目…',async()=>{
      const p=await checkedCall('save',{...data.body,preview_id:data.id,confirmed:true})
      if(!form.isConnected||project!==state.project) return
      if(p.id!==project.id||p.selected_plan_id!==project.selected_plan_id||
        !p.curated?.some(r=>r.id===data.record.id&&matchesEdit(r,data.body,project.selected_plan_id)&&
          Object.keys(fields).every(k=>itemText(k,r[k])===itemText(k,data.record[k]))&&matchesSource(r,stored?.draft)))
        throw Error('保存响应无法对应当前来源，请重新打开项目查看。')
      state.bookDrafts.delete(editKey(ref))
      updated(p,ref?'已保留原候选，校补副本仅供普通书目。请另行勾选保存后导出。':'已保存普通书目。需要导出时请勾选副本。')
    })
  }
  function remove(index) {
    const r=ordinaryRecords(state.project)[index]
    if(!r?.curation) return
    dialog('撤回普通书目副本',`<div class="stack"><div>${brief(r)}</div>
      <p>仅删除当前项目中的这条副本和对应勾选，原题录与严格筛选不受影响。撤回后需重新录入或复用。</p>
      ${state.bookDrafts.has(r.id)?'<p>这条书目的未保存校补草稿也会一并放弃。</p>':''}
      ${selectionNote(r.id,true)}
      ${confirmPanel('remove-confirmed','removeSave','撤回副本','确认撤回这条普通书目副本。')}</div>`)
    ref=r
  }
  function removeSave() {
    if(!ref?.curation||!$('#remove-confirmed')?.checked) return
    $('#remove-confirmed').checked=false
    $('[data-act=removeSave]').disabled=true
    return busy('正在撤回本机副本…',async()=>{
      const p=await call('remove',{reference_id:ref.id,confirmed:true})
      state.bookDrafts.delete(ref.id)
      updated(p,'已撤回所选普通书目副本。',ref.curation.reference_id)
    })
  }
  function reuse() {
    return busy('正在读取本机项目目录…',async()=>{
      const boot=await api('/api/bootstrap')
      const sources=(boot.projects||[]).filter(p=>p.id!==state.project.id)
      dialog('复用其他本机项目的书目',reusePage(sources),'discovery curation-modal')
      projects=sources
    })
  }
  function resetReuse() {
    ticket=null
    $('#reuse-preview').replaceChildren()
  }
  function reuseList() {
    resetReuse()
    const value=$('#reuse-project').value
    if(!value||!projects[value]) return
    source=projects[value].id
    return busy('正在读取可复用的公开字段…',async()=>{
      const data=await call('reuse/list',{source_project_id:source})
      rows=data.records
      $('#reuse-list').innerHTML=warnings(data.warnings)+reuseRows(rows)
    })
  }
  const selected=()=>$$('[name=reuse]:checked').map(el=>rows[Number(el.value)].id)
  function reusePreview() {
    resetReuse()
    const ids=selected()
    if(!ids.length||ids.length>50) throw Error('请勾选 1–50 条书目。')
    const body={source_project_id:source,ids}
    return busy('正在本机检查重复书目…',async()=>{
      const data=await call('reuse/preview',body)
      if(!data.preview_id||!data.records?.length||data.records.length>ids.length||
        data.records.some(r=>r.verified||r.curation?.kind!=='reused')) throw Error('未能核对可复用的普通书目。')
      ticket={kind:'reuse',body,id:data.preview_id}
      $('#reuse-preview').innerHTML=`<div class="demo stack"><strong>将复制 ${data.records.length} 条普通书目</strong>
        ${data.records.map(r=>`<details><summary>${esc(r.title)}</summary>${details(r)}</details>`).join('')}</div>
        ${warnings(data.warnings)}${confirmPanel('reuse-confirmed','reuseSave','复制到当前项目','我有权复用上述书目，确认仅复制公开题录字段，所有核验和分区均需重新确认。')}`
      $('#reuse-preview').scrollIntoView({block:'nearest'})
    })
  }
  function reuseSave() {
    if(ticket?.kind!=='reuse'||!$('#reuse-confirmed')?.checked) return
    const data=ticket
    resetReuse()
    if(source!==data.body.source_project_id||JSON.stringify(data.body.ids)!==JSON.stringify(selected()))
      throw Error('所选书目已变化，请重新预览。')
    return busy('正在保存本机书目副本…',async()=>{
      const p=await call('reuse',{...data.body,preview_id:data.id,confirmed:true})
      updated(p,'已复制到一般文库。需要导出时请逐项勾选。')
    })
  }
  function input(el) {
    if(el.id==='stored-source') {
      remember()
      stored?.choose()
    }
    if(el.form?.id==='book-editor') {
      if(el.name==='doi'&&$('#finder-note')) $('#finder-note').textContent=''
      remember()
      stored?.editing()
      undo=null
      $('#book-undo').replaceChildren()
    }
    if(ticket?.kind==='compare') alexConsent(el,ticket.mode,'compare-consent','compareRun')
    if(Object.hasOwn(confirmations,el.id)) $(`[data-act="${confirmations[el.id]}"]`).disabled=!el.checked
    if(el.id==='reuse-project') {
      rows=source=null
      resetReuse()
      $('#reuse-list').replaceChildren()
      $('[data-act=reuseList]').disabled=!el.value
    }
    if(el.name==='reuse') {
      resetReuse()
      const count=selected().length
      $('#reuse-count').textContent=`已选 ${count} / 50`
      $('[data-act=reusePreview]').disabled=!count||count>50
    }
    if(el.id==='reuse-search') {
      const q=el.value.trim().toLowerCase()
      $$('[name=reuse]').forEach(b=>{
        const r=rows[b.value]
        b.closest('label').hidden=![r.title,r.doi,...r.authors].some(t=>(t||'').toLowerCase().includes(q))
      })
    }
  }
  const actions={doiFind:find,doiLookup:lookup,bookManual:()=>edit(),bookCorrect:edit,comparePreview:()=>comparePreview(),compareRun,
    compareAlexMode:()=>switchAlex(ticket?.mode,comparePreview),bookTake:take,bookSave:save,
    bookRemove:remove,removeSave,bookReuse:reuse,reuseList,reusePreview,reuseSave,bookDiscard:discard,
    bookName:i=>byline?.locate(i),bookMovePage:()=>byline?.transfer(false),bookUndoPage:()=>byline?.transfer(true),
    bookKeep:()=>$('#book-preview').replaceChildren(),
    bookDrop:()=>{state.bookDrafts.delete(editKey(ref));closeModal();toast('已放弃本条草稿。')},
    compareClose:()=>{$('#dual-source').open=false;$('#book-editor [name=title]').focus()},
    compareDetach:()=>{comparison=null;remember();$('#compare-panel').innerHTML=compareStart()},
    bookUndo:()=>{
      if(!undo) return
      undo.field.value=undo.value
      undo.field.focus()
      undo=null
      remember()
      $('#book-undo').replaceChildren()
    }
  }
  for(const key of ['storedOpen','storedClose','storedReview','storedBack','storedApply','storedUndo','storedRevert','storedKeep','storedRefresh'])
    actions[key]=()=>stored?.actions[key]()
  return {actions,input,destroy,preview,get trigger(){return trigger}}
}
