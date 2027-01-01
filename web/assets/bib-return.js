// Compare one saved export with one local copy. Pairing belongs to the service.
import { esc, option, warnings } from './ui.js'
import { changed, schemes, strictDraftEdited } from './evidence.js'
import { decodeBibliography, formats, libraryChanged } from './library.js'
import { reviewDay } from './reference-day.js'

const groups={bibliography:'普通书目',references:'正式参考文献'}
const statuses={changed:'字段变化',missing:'副本缺失',extra:'副本额外',duplicate:'重复组',unresolved:'无法确定',skipped:'跳过',matched:'核心字段相符'}
const labels={title:'题名',authors:'作者 · 原顺序',journal:'期刊',date:'出版日期',volume:'卷',issue:'期',pages:'页码',article_number:'文章号',doi:'DOI',issn:'ISSN'}
const sides=['baseline','received']
const entriesOf=row=>sides.flatMap(side=>row[side].filter(r=>r.fields).map(item=>[side,item]))
const pageSize=8
const options=(obj,value)=>Object.entries(obj).map(([key,label])=>option(key,label,value)).join('')

export function returnBaseline(p,s,kind) {
  const strict=kind==='references',ids=(strict?p.selected_literature_ids:p.selected_bibliography_ids)||[]
  const draft=strict?strictDraftEdited(p,s):ids.length!==s.library.ids.size||ids.some(id=>!s.library.ids.has(id))
  const filter=strict?p.reference_filter:null,day=reviewDay(p)
  const problem=!day||s.planId!==p.selected_plan_id?'请重新打开当前项目，确认方案与日期。':
    draft?'本组有未保存的选择。请返回核实并保存，或改选另一组。':
    !ids.length?'本组尚未勾选。请先返回勾选题录并保存。':
    ids.length>500?'本组超过 500 条，请先缩小范围再核对。':
    (strict?changed(p,s):libraryChanged(p,s.library))?'保存的选择已有失效项。请返回复核本组条件并重新保存。':''
  return {problem,plan_id:p.selected_plan_id,updated_at:p.updated_at,kind,as_of:day,
    selected_ids:[...ids],reference_filter:filter&&{scheme:filter.scheme,ranks:[...filter.ranks]}}
}

function position(item,side) {
  const line=item.start_line
  return (side==='baseline'?'基准':'副本')+' #'+item.index+(line?' · 第 '+line+(item.end_line>line?'–'+item.end_line:'')+' 行':'')
}
export function filterReturn(rows,category,query,sideOnly) {
  const key=query.trim().toLowerCase()
  return rows.filter(row=>{
    if(category==='issues'?row.status==='matched':category&&category!==row.status) return false
    return !key||(sideOnly?[sideOnly]:sides).some(side=>row[side].some(({index,fields})=>
      key==='#'+index||fields&&[fields.title,fields.doi].some(value=>value.toLowerCase().includes(key))))
  })
}
function fieldValue(key,fields) {
  const v=fields[key]
  if(!v?.length) return '<small>未列出</small>'
  if(key!=='authors') return `<bdi>${esc(v)}</bdi>`
  return `<strong>${v.length} 位</strong><ol>${v.map(a=>`<li><bdi>${esc(a)}</bdi></li>`).join('')}</ol>`
}
function fieldsView(entries,changes) {
  const keys=Object.keys(labels).sort((a,b)=>Number(changes.includes(b))-Number(changes.includes(a)))
  return `<dl class="br-fields">${keys.map(key=>`<div class="${changes.includes(key)?'br-diff':''}">
    <dt>${labels[key]}${changes.includes(key)?' · 有变化':''}</dt>
    ${entries.map(([side,item])=>`<dd><small>${position(item,side)}</small>${fieldValue(key,item.fields)}</dd>`).join('')}
  </div>`).join('')}</dl>`
}
export function returnDetail(row) {
  const entries=entriesOf(row)
  const tips=[]
  if(row.status==='changed'&&row.changes.includes('authors')) {
    const [a,b]=entries.map(([,item])=>item.fields.authors)
    let i=0
    while(i<a.length&&a[i]===b[i]) i++
    if(i<a.length||i<b.length) tips.push('署名从第 '+(i+1)+' 项起出现差异。基准 '+a.length+' 项，副本 '+b.length+' 项。')
  }
  const notes=warnings([...tips,...row.notes])
  if(!entries.length) return notes
  if(row.status!=='duplicate') return notes+fieldsView(entries,row.changes)
  return notes+`<p>展开各条查看字段与原位置。</p>`+
    entries.map(([side,item],i)=>`<details data-entry="${i}"><summary>${position(item,side)} · ${esc(item.fields.title)}</summary></details>`).join('')
}
function card(row,index,query) {
  const title=row.baseline[0]?.fields?.title||row.received[0]?.fields?.title
  const where=sides.map(side=>{
    const items=row[side]
    if(!items.length) return ''
    const located=items.find(item=>query==='#'+item.index)||items[0]
    return position(located,side)+(items.length>1?' 等 '+items.length+' 条':'')
  }).filter(Boolean).join(' ↔ ')
  return `<details class="br-row" data-item="${index}">
    <summary><span><strong>${statuses[row.status]}</strong> · ${where}
      ${title?`<bdi>${esc(title)}</bdi>`:''}
      ${row.doi?`<small>DOI ${esc(row.doi)}</small>`:''}
      ${row.changes.length?`<small>请核对 ${row.changes.map(k=>labels[k]).join('、')}</small>`:''}
    </span></summary></details>`
}

function overview(result,files) {
  const c=result.counts,total=result.rows.length,issues=total-c.matched
  const menu=Object.fromEntries(Object.entries(statuses).map(([key,text])=>[key,text+' '+c[key]]))
  const {paired,changed:reordered}=result.order||{}
  const order=paired<2?'可配对的 DOI 不足 2 个，无法判断顺序。':
    `${paired} 组一一对应的 DOI ${reordered?'相对顺序有变化':'相对顺序未变'}。次序与字段分别核对。`
  return `<div class="br-overview" id="br-summary" tabindex="-1">
    <h3>${issues?'优先复核 '+issues+' 组':'可比核心字段相符'} · ${files?'基准 → 副本':groups[result.kind]}</h3>
    <p>${files?formats[result.baseline_format]+' ':''}基准 ${c.baseline} 条 · ${formats[result.format]} 副本 ${c.received} 条（含跳过）</p>
    ${files?`<p>${order}</p>`:''}
    <p>${Object.entries(menu).filter(([key])=>c[key]).map(([,v])=>v).join('　')}</p>
  </div>
  <small>${files?'缺失与额外只看可配对的 DOI。请先复核跳过和待辨项。':'按副本格式核对。'}# 是两侧原序号，同一 DOI 重复时按组计。展开查看署名、日期精度、页码与文章号。</small>
  ${files?`<details class="bf-limits"><summary>仅核对可比字段 · 查看格式限制和待核说明</summary>${warnings(result.warnings)}</details>`:warnings(result.warnings)}
  <div class="br-filters${files?' bf-filters':''}">
    <label>查看<select id="br-category">${options({'':'全部 '+total,issues:'待复核 '+issues,...menu},issues?'issues':'')}</select></label>
    ${files?`<label>搜索范围<select id="br-side"><option value="">两侧</option><option value="baseline">仅基准</option><option value="received">仅副本</option></select></label>`:''}
    <label>题名、DOI 或 #序号<input type="search" id="br-find" maxlength="256" placeholder="如 #3" autocomplete="off"></label>
    <button class="text" id="br-all">显示全部</button>
  </div>
  <div class="row between wrap">
    <small id="br-count" role="status"></small>
    <div class="row" id="br-pager"><button class="text" id="br-prev">上一页</button><button class="text" id="br-next">下一页</button></div>
  </div>
  <div id="br-list"></div>
  ${files?'':`<div class="br-footer">
    <small>重新核对同一副本后保存全部统计、原序号与差异字段名。筛选仅影响阅读，摘要不含题录原值、DOI 或文件指纹。</small>
    <button id="br-download" class="outline">重核并下载脱敏摘要 JSON</button>
  </div>`}`
}

export function showRows(root,result,download) {
  root.innerHTML=overview(result,!!result.baseline_format)
  const get=id=>root.querySelector('#br-'+id),list=get('list'),category=get('category'),find=get('find')
  const sideFilter=get('side')
  function draw(page=0) {
    const filtered=filterReturn(result.rows,category.value,find.value,sideFilter?.value)
    const n=filtered.length,pages=Math.ceil(n/pageSize)
    get('count').textContent=`显示 ${n} / ${result.rows.length} 组`+(n?' · 第 '+(page+1)+' / '+pages+' 页':'')
    get('pager').hidden=pages<=1
    get('prev').disabled=page===0
    get('next').disabled=page+1>=pages
    const slice=filtered.slice(page*pageSize,(page+1)*pageSize)
    list.innerHTML=slice.map((row,i)=>card(row,i,find.value.trim())).join('')||'<p>当前筛选没有结果，可点「显示全部」。</p>'
    for(const el of list.querySelectorAll('.br-row')) {
      const row=slice[el.dataset.item]
      el.ontoggle=e=>{
        if(e.target!==el||!el.open||el.childElementCount>1) return
        el.insertAdjacentHTML('beforeend',returnDetail(row))
        const duplicates=el.querySelectorAll('[data-entry]')
        if(duplicates.length) {
          const items=entriesOf(row)
          for(const detail of duplicates) detail.ontoggle=()=>{
            if(detail.open&&detail.childElementCount===1)
              detail.insertAdjacentHTML('beforeend',fieldsView([items[detail.dataset.entry]],[]))
          }
        }
      }
    }
    get('prev').onclick=()=>draw(page-1)
    get('next').onclick=()=>draw(page+1)
  }
  category.onchange=find.oninput=()=>draw()
  if(sideFilter) sideFilter.onchange=()=>draw()
  get('all').onclick=()=>{
    find.value=category.value=''
    if(sideFilter) sideFilter.value=''
    draw()
    category.focus()
  }
  if(download) get('download').onclick=download
  draw()
  get('summary').focus()
}

export function validateReturn(result,request) {
  const counts=result?.counts
  const same=(a,b)=>a===b||Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((v,i)=>v===b[i])
  const invalid=()=>{throw Error('核对范围或条目位置与本次选择不符。请重新打开项目并核实勾选。')}
  if(!counts||!['kind','plan_id','updated_at','as_of'].every(k=>result[k]===request[k])||
     !['scheme','ranks'].every(k=>same(result.reference_filter?.[k],request.reference_filter?.[k]))||
     !['ris','endnote','csl-json'].includes(result.format)||request.format!=='auto'&&result.format!==request.format||
     result.baseline_format!==undefined||counts.baseline!==request.selected_ids.length) invalid()
  validatePositions(result,invalid)
}

export function validatePositions(result,invalid) {
  const {counts}=result
  if(!counts||!/^[a-f0-9]{64}$/.test(result.fingerprint)||!Array.isArray(result.rows)||
     sides.some(side=>!Number.isInteger(counts[side])||counts[side]<1||counts[side]>500)) invalid()
  for(const side of sides) {
    const seen=new Set()
    for(const row of result.rows) {
      if(!Object.hasOwn(statuses,row.status)||!row.changes.every(key=>Object.hasOwn(labels,key))) invalid()
      for(const item of row[side]) {
        if(!Number.isInteger(item.index)||item.index<1||item.index>counts[side]||seen.has(item.index)) invalid()
        seen.add(item.index)
      }
    }
    if(seen.size!==counts[side]) invalid()
  }
  for(const status of Object.keys(statuses))
    if(counts[status]!==result.rows.filter(row=>row.status===status).length) invalid()
}

// Check every identifier-free row before handing the service's receipt to a file.
export function validReceipt(receipt,previous) {
  const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
  const keys=previous.baseline_format?['baseline_format','format','counts','warnings','order']:['kind','format','as_of','counts','warnings']
  return /^\d+\.\d+\.\d+$/.test(receipt?.version)&&
    Object.keys(receipt).every(k=>[...keys,'rows','version'].includes(k))&&
    keys.every(k=>same(receipt[k],previous[k]))&&receipt.rows?.length===previous.rows.length&&
    previous.rows.every((row,i)=>{
      const r=receipt.rows[i]
      return r?.status===row.status&&Object.keys(r).length===4&&same(r.changes,row.changes)&&
        sides.every(side=>same(r[side],row[side].map(e=>e.index)))
    })
}

function controls(p,kind) {
  return `<section id="bib-return" class="stack">
    <div class="br-pair">
      <label>基准 · 当前方案已保存<select id="br-group">
        ${option('bibliography','普通书目 · '+(p.selected_bibliography_ids?.length||0)+' 条',kind)}
        ${option('references','正式参考文献 · '+p.selected_literature_ids.length+' 条',kind)}
      </select></label>
      <label>副本格式<select id="br-format">${['auto','ris','endnote','csl-json'].map(k=>option(k,formats[k],'auto')).join('')}</select></label>
    </div>
    <small id="br-base" role="status"></small>
    <div class="row wrap">
      <button class="text" id="br-files">有原交付文件？核对两份书目</button>
      <div id="br-switch" hidden>
        <p>切换会清除本次副本和核对结果，项目勾选保留。</p>
        <button class="outline" id="br-leave">清除并切换</button>
        <button class="text" id="br-stay">留在这里</button>
      </div>
    </div>
    <div class="stack" id="br-input">
      <div class="row wrap">
        <input type="file" id="br-file" accept=".ris,.enw,.json,.txt" hidden>
        <button id="br-pick" class="outline">选择本机文件</button>
        <label class="row"><span>编码</span><select id="br-encoding">
          <option value="auto">自动识别</option><option value="utf-8">UTF-8</option>
          <option value="gb18030">GB18030</option><option value="utf-16">UTF-16 (BOM)</option>
        </select></label>
        <button id="br-mode" class="text">改用粘贴</button>
      </div>
      <label id="br-paste" hidden>粘贴副本内容<textarea id="br-text" rows="4" spellcheck="false" autocomplete="off" autocapitalize="off"></textarea></label>
      <small id="br-source" role="status"></small>
      <small>支持 RIS、EndNote Tagged（ENW）和 CSL-JSON。每次一份，最多 500 条、200 万字符，文件不超过 8 MB。请先移除私注、附件和敏感信息。</small>
      <label class="check"><input type="checkbox" id="br-consent">我有权使用这份副本，同意交给本机服务只读核对。不导入或修改项目，不联网，不发给 AI。</label>
    </div>
    <div class="row wrap">
      <button class="primary" id="br-check">开始核对</button>
      <button class="outline" id="br-reset">清除</button>
      <button class="text" id="br-stop" hidden>取消核对</button>
    </div>
    <div id="br-status" role="status"></div>
    <div class="stack" id="br-output"></div>
  </section>`
}

export function bibReturn({state,api,endpoint,dialog,downloadPath,openFiles}) {
  let trigger,dispose
  function destroy() {dispose?.();dispose=trigger=null}
  function open(button) {
    const p=state.project,s=state.search
    const kind=s.view==='verified'||s.view==='pending'&&!p.selected_bibliography_ids?.length?'references':'bibliography'
    dialog('核对交付书目',controls(p,kind),'br-modal')
    trigger=button
    const root=document.getElementById('bib-return'),get=id=>root.querySelector('#br-'+id)
    const group=get('group'),format=get('format'),source=get('source'),encoding=get('encoding')
    const consent=get('consent'),file=get('file'),paste=get('text'),status=get('status'),output=get('output')
    const check=get('check'),pick=get('pick'),mode=get('mode'),reset=get('reset'),stop=get('stop')
    let generation=0,controller,content='',pasting=false,baseline,completed=false
    function ready(){
      consent.disabled=!content.trim()
      check.disabled=!!baseline.problem||!consent.checked||consent.disabled||!!controller
    }
    function refresh() {
      baseline=returnBaseline(p,s,group.value)
      const f=baseline.reference_filter
      get('base').textContent=baseline.problem||(f?schemes[f.scheme]+' · '+f.ranks.join(' / ')+' · 核对日 '+baseline.as_of:
        '按当前已保存的普通书目核对，不改变严格文献资格。')
      get('input').hidden=completed||!!baseline.problem
      check.hidden=completed||!!baseline.problem
      stop.hidden=!controller
      reset.textContent=completed?'清除并换副本':'清除'
      ready()
    }
    function invalidate(clear=false) {
      ++generation
      controller?.abort()
      controller=null
      completed=false
      output.replaceChildren()
      status.textContent=''
      consent.checked=false
      if(clear) {
        content=paste.value=file.value=''
        source.textContent=''
      }
    }
    function current(token) {
      return token===generation&&root.isConnected&&state.project===p&&state.search===s
    }
    function switchMode(next) {
      invalidate(true)
      pasting=next
      mode.textContent=pasting?'改用文件':'改用粘贴'
      pick.hidden=encoding.closest('label').hidden=pasting
      get('paste').hidden=!pasting
      refresh()
    }
    function failure(message) {
      invalidate()
      refresh()
      status.textContent=message
    }
    async function readFile(){
      const selected=file.files[0]
      invalidate()
      const token=generation
      content=''
      source.textContent=''
      ready()
      if(!selected) return
      if(!selected.size||selected.size>8_000_000) return failure('请选择非空文件，最多 8 MB。')
      source.textContent='正在读取…'
      try {
        const bytes=await selected.arrayBuffer()
        if(!current(token)) return
        const decoded=decodeBibliography(new Uint8Array(bytes),encoding.value)
        content=decoded.text
        source.textContent=`已读取 ${decoded.encoding.toUpperCase()} · ${content.length} 字符，尚未核对。`
        ready()
      } catch(error) {
        if(current(token)) {
          source.textContent=''
          failure(error instanceof DOMException?'无法读取文件，请重新选择。':error.message)
        }
      }
    }
    async function submit(previous) {
      if(controller||(!previous&&check.disabled)) return
      const before=returnBaseline(p,s,group.value)
      if(!current(generation)||before.problem||JSON.stringify(before)!==JSON.stringify(baseline)) return failure('勾选或基准已变更，请重新核对。')
      const {problem,...scope}=before
      const request={...scope,format:format.value,text:content,confirmed:true}
      const token=++generation
      controller=new AbortController()
      if(previous) {
        request.fingerprint=previous.fingerprint
        get('download').disabled=true
      }
      status.textContent=previous?'正在重新核对完整副本…':'正在本机核对…'
      refresh()
      try {
        const response=await api(endpoint('/bibliography/return'+(previous?'/summary':'')),request,false,controller.signal)
        if(!current(token)) return
        if(JSON.stringify(returnBaseline(p,s,group.value))!==JSON.stringify(before)) return failure('勾选已变更，请重新核对。')
        controller=null
        if(previous) {
          if(!validReceipt(response,previous)) return failure('核对范围已变化，请重新核对。')
          const url=URL.createObjectURL(new Blob([JSON.stringify(response,null,2)+'\n'],{type:'application/json'}))
          downloadPath(url,'MolWeave-bibliography-check.json')
          setTimeout(()=>URL.revokeObjectURL(url),30000)
          status.textContent='已重核并生成全部对照摘要。'
          get('download').disabled=false
          refresh()
        } else {
          validateReturn(response,request)
          status.textContent=''
          completed=true
          consent.checked=false
          refresh()
          showRows(output,response,()=>submit(response))
        }
      } catch(error) {
        if(current(token)) failure(error.message+(error.httpStatus===409?' 请关闭窗口，刷新日期或重新打开项目，确认保存的勾选。':''))
      }
    }
    get('files').onclick=()=>{
      if(!content&&!file.files.length&&!paste.value) return openFiles(button)
      get('switch').hidden=false
      get('stay').focus()
    }
    get('leave').onclick=()=>openFiles(button)
    get('stay').onclick=()=>{get('switch').hidden=true;get('files').focus()}
    group.onchange=format.onchange=()=>switchMode(pasting)
    reset.onclick=()=>{switchMode(pasting);(baseline.problem?group:pasting?paste:pick).focus()}
    mode.onclick=()=>{switchMode(!pasting);(pasting?paste:pick).focus()}
    pick.onclick=()=>file.click()
    file.onchange=encoding.onchange=readFile
    paste.oninput=()=>{
      invalidate()
      content=paste.value
      if(content.length>2_000_000) {content='';status.textContent='超过 200 万字符，请缩短后重试。'}
      ready()
    }
    consent.onchange=()=>{
      if(!consent.checked&&controller) failure('已取消核对。')
      else ready()
    }
    check.onclick=()=>submit()
    stop.onclick=()=>{failure('已取消，本次未导入或保存。');consent.focus()}
    dispose=()=>invalidate(true)
    refresh()
    group.focus()
  }
  return {open,destroy,get trigger(){return trigger}}
}
