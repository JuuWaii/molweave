// Only a plan snapshot and an optional reference id may leave this dialog.
// The pasted text, offsets and matches stay in this document. No form or draft.
import { $, esc, option, icon } from './ui.js'
import { ordinaryRecords } from './library.js'
import { canReview, readerAvailable } from './evidence.js'
import { selected } from './pages.js'

const labels={method:'方法',basis:'基组',medium:'介质',dispersion:'色散',parameter:'参数',software:'软件',step:'步骤'}
const relations={same:'同名',different:'有差异',context:'线索'}
const example='结构优化采用 B3LYP/6-31+G(d)。\nSingle-point energies were calculated at PBE0/def2-SVP.\n未采用 HF/STO-3G。'
const pageSize=5
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const text=x=>typeof x==='string'
const notes=a=>Array.isArray(a)&&a.every(text)
const eligible=(p,r)=>!!r&&!r.curation&&p.literature.includes(r)&&canReview(r)

export function readerRequest(p,ref) {
  const {selected_plan_id:plan_id,updated_at}=p
  if(!readerAvailable(p)||!updated_at||ref!==null&&(!ref?.id||ref.plan_id!==plan_id||!ordinaryRecords(p).includes(ref))) return null
  return {plan_id,updated_at,reference_id:ref?.id??null}
}
export function readerContext(ctx,q,version) {
  return !!q&&text(version)&&ctx?.version===version&&ctx.plan_id===q.plan_id&&ctx.updated_at===q.updated_at&&
    ctx.reference_id===q.reference_id&&text(ctx.binding)&&/^[a-f0-9]{64}$/.test(ctx.binding)&&
    text(ctx.citation?.doi)&&text(ctx.citation.year)&&text(ctx.method)&&text(ctx.basis)&&Array.isArray(ctx.targets)&&
    ctx.targets.every(t=>Object.hasOwn(labels,t?.kind)&&text(t.label)&&Object.keys(t).length===2)&&notes(ctx.limitations)
}
export function readerTextError(value) {
  if(value.length>6000) return '超过 6000 个 UTF-16 单位，请分段核对。未自动截断。'
  if(/[\x00-\x08\x0B-\x1F\x7F-\x9F\p{Cs}\p{Cf}]/u.test(value))
    return '请移除控制符、隐藏格式字符或不完整字符，再读一次。'
  return value.trim()?'':'请先粘贴一段方法描述。'
}
// Ranges refer to the textarea's unchanged UTF-16 value (including LF and leading spaces).
export function readerRanges(result,source) {
  if(!Array.isArray(result?.segments)||!text(result.scope)||!notes(result.warnings)) return false
  const inside=(item,start,end)=>Number.isInteger(item?.start)&&Number.isInteger(item.end)&&
    start<=item.start&&item.start<item.end&&item.end<=end&&
    !/[\uDC00-\uDFFF]/.test(source.charAt(item.start))&&!/[\uDC00-\uDFFF]/.test(source.charAt(item.end))
  let id=0,last=0,count=0
  for(const s of result.segments) {
    if(!inside(s,last,source.length)||!Number.isSafeInteger(s.index)||s.index<=id||!text(s.step)||
       typeof s.caution!=='boolean'||!notes(s.reasons)||!Array.isArray(s.hits)||!s.hits.length) return false
    id=s.index
    last=s.start
    for(const h of s.hits) {
      if(!inside(h,last,s.end)||!Object.hasOwn(labels,h.kind)||!Object.hasOwn(relations,h.relation)||
         !text(h.label)||!text(h.reason)) return false
      last=h.end
      count++
    }
    last=s.end
  }
  return count===result.count
}

function layout(plan,refs,ref) {
  const chosen=refs.indexOf(ref)
  return `<div id="method-reader" class="notranslate" translate="no">
    <div class="mr-input">
      <div class="mr-plan"><b>对照方案</b> ${[plan.method,plan.basis].filter(Boolean).map(esc).join(' / ')||esc(plan.title)}</div>
      <label for="mr-ref">题录语境<span class="dim"> · 选填</span></label>
      <select id="mr-ref" autocomplete="off" aria-describedby="mr-source mr-policy">
        ${option('','只对照当前方案，不关联题录',ref?null:'')}
        ${refs.map((r,i)=>option(i,`${i+1}. ${r.curation?'[普通副本] ':''}${r.year||''} ${r.title||r.doi||'题名待补'}`,chosen)).join('')}
      </select>
      <small id="mr-source"></small>
      <div class="row between wrap"><label for="mr-text">方法段原文</label>
        <button type="button" class="text" id="mr-example">试用中英示例</button></div>
      <textarea id="mr-text" rows="6" spellcheck="false" autocomplete="off" autocorrect="off" autocapitalize="off"
        translate="no" writingsuggestions="false" aria-describedby="mr-policy mr-length" aria-keyshortcuts="Control+Enter Meta+Enter"
        placeholder="粘贴你有权使用的中英文方法描述，保留原换行和标点。"></textarea>
      <div class="row between wrap"><small id="mr-length"></small>
        <button type="button" id="mr-clear" class="text">清空原文</button></div>
      <small id="mr-policy">原文只在本页处理，不上传、不写项目、不交给 AI。切换题录或关闭即清空。</small>
      <div class="row wrap">
        <button type="button" id="mr-analyze" class="primary" aria-controls="mr-results">${icon('search')}分句找线索</button>
        <small>Ctrl / ⌘ + Enter</small>
      </div>
      <div class="row wrap"><p id="mr-status" role="status" aria-live="polite"></p>
        <button type="button" class="text" id="mr-back" hidden>回到线索</button></div>
      <div id="mr-tools" hidden>
        <div class="row wrap">
          <button type="button" class="outline" id="mr-save">${icon('download')}下载核对笔记</button>
          <button type="button" class="text" id="mr-review" aria-haspopup="dialog">清空并转人工核对</button>
        </div>
        <small id="mr-privacy">JSON 含可用的 DOI、发表年、方案术语和位置，不附题名或原句。术语和位置仍可能敏感，分享前请检查。</small>
        <small id="mr-next"></small>
      </div>
    </div>
    <aside id="mr-guide">
      <h3>先分清计算步骤</h3>
      <p>优化和单点可能用了不同的基组。先找每一步的动词，再看同一分句里的方法、基组和参数。</p>
      <div class="mr-sample"><span>优化</span> B3LYP / 6-31+G(d)<br><span>单点</span> PBE0 / def2-SVP</div>
      <small>自写示例。两行不能拼成 B3LYP / def2-SVP。</small>
      <details><summary>能读哪些线索？</summary>
        <p>常见 HF、DFT、xTB 与基组写法，部分溶剂、色散和 CP2K 截断参数。未收录的别名、跨句省略和复杂否定可能漏判或误判。</p>
        <p>同名只指词项。论文是否实际采用、用于哪一步，以及分区和收录，仍需分别核实。</p>
      </details>
    </aside>
    <section id="mr-results" aria-label="分句线索" hidden></section>
  </div>`
}

function passage(s,source,locate) {
  const article=document.createElement('article')
  article.className='mr-clause'
  const line=source.slice(0,s.start).split('\n').length
  article.innerHTML=`<div class="row wrap"><h4>${esc(s.step)}</h4>
    <small>分句 ${s.index} · 第 ${line} 行</small>
    ${s.caution?'<span class="badge amber">需看上下文</span>':''}</div>
    <p class="mr-quote"></p>
    ${s.reasons.map(reason=>`<p class="mr-reason">${esc(reason)}</p>`).join('')}
    <ul></ul>`
  const quote=$('.mr-quote',article)
  let offset=s.start
  for(const h of s.hits) {
    quote.append(source.slice(offset,h.start))
    const mark=document.createElement('button')
    mark.type='button'
    mark.dataset.relation=h.relation
    mark.textContent=source.slice(h.start,h.end)
    mark.title=`定位${labels[h.kind]} · 笔记位置 [${h.start}, ${h.end})，UTF-16 从 0 起`
    mark.onclick=()=>locate(h,mark)
    quote.append(mark)
    offset=h.end
    const li=document.createElement('li')
    li.innerHTML=`<span class="badge ${h.relation==='context'?'neutral':h.relation==='different'?'amber':''}">${relations[h.relation]}</span>
      <div><b>${labels[h.kind]} · ${esc(h.label)}</b><span>${esc(h.reason)}</span></div>`
    $('ul',article).append(li)
  }
  quote.append(source.slice(offset,s.end))
  return article
}

// WebKit can select text without scrolling the textarea's own viewport.
// Measure the wrapped prefix with the same typography and available width.
function locateText(field,start,end) {
  field.focus({preventScroll:true})
  field.setSelectionRange(start,end)
  if(field.scrollHeight>field.clientHeight) {
    const mirror=field.cloneNode(false),style=getComputedStyle(field)
    mirror.removeAttribute('id')
    mirror.tabIndex=-1
    mirror.setAttribute('aria-hidden','true')
    Object.assign(mirror.style,{position:'fixed',visibility:'hidden',top:'0',left:'0',height:'1px',
      minHeight:'0',maxHeight:'none',resize:'none',overflow:'hidden',fontSize:style.fontSize,
      lineHeight:style.lineHeight,tabSize:style.tabSize,overflowWrap:style.overflowWrap,
      border:'0',width:field.clientWidth+'px'})
    mirror.value=field.value.slice(0,start)+'\u200b'
    field.after(mirror)
    field.scrollTop=Math.max(0,mirror.scrollHeight-parseFloat(style.lineHeight)-field.clientHeight/2)
    mirror.value=''
    mirror.remove()
  }
  field.scrollIntoView({block:'nearest'})
}

function showResults(c,page=0) {
  const {segments,count,warnings,scope}=c.result
  const {limitations,targets}=c.ctx
  const total=Math.ceil(segments.length/pageSize)
  const {panel}=c
  c.back.hidden=true
  c.back.onclick=null
  c.status.textContent=''
  panel.hidden=false
  $('#mr-guide',c.root).hidden=true
  panel.innerHTML=`<h3 tabindex="-1">${count?`${segments.length} 个分句 · ${count} 处线索`:'未找到可定位的术语'}</h3>
    <small>${count?'仅列有线索的分句。点带下划线的词定位原文，逐步核对，不跨句组合。':'试试包含步骤和方法全称的段落。未识别不能说明论文没有使用该方法。'}</small>
    <details class="mr-scope" ${limitations.length?'open':''}><summary>对照项与识别范围</summary>
      <p>${targets.map(t=>esc(t.label)).join(' · ')||'方案暂无可直接对照的术语，仅列线索。'}</p>
      <p>${esc(scope)}</p>${limitations.map(t=>`<p>${esc(t)}</p>`).join('')}
    </details>
    ${warnings.map(t=>`<p class="mr-reason">${esc(t)}</p>`).join('')}`
  for(const s of segments.slice(page*pageSize,(page+1)*pageSize)) {
    panel.append(passage(s,c.raw,(h,mark)=>{
      if(!c.result||c.field.value!==c.raw) return
      c.back.hidden=false
      c.back.onclick=()=>{mark.focus();mark.scrollIntoView({block:'nearest'})}
      locateText(c.field,h.start,h.end)
      c.status.textContent=`分句 ${s.index} · 笔记位置 [${h.start}, ${h.end})，从 0 起，不含终点。`
    }))
  }
  if(total>1) {
    const nav=document.createElement('div')
    nav.className='row wrap between'
    nav.innerHTML=`<button type="button" class="text" ${page?'':'disabled'}>上一页</button>
      <small>${page+1} / ${total}</small>
      <button type="button" class="text" ${page+1===total?'disabled':''}>下一页</button>`
    nav.firstElementChild.onclick=()=>showResults(c,page-1)
    nav.lastElementChild.onclick=()=>showResults(c,page+1)
    panel.append(nav)
  }
  const tools=$('#mr-tools',c.root)
  tools.hidden=false
  c.save.hidden=!count
  $('#mr-privacy',tools).hidden=!count
  c.review.hidden=!eligible(c.p,c.ref)
  $('#mr-next',tools).textContent=!c.ref?'请回原文核实每一步。此处未关联题录。':
    !c.review.hidden?'核实原文后可单独填写记录，当前原文和线索不会带入。':
      c.ref.curation?'普通副本仅供书目使用。请核实原文，不能在此提交严格核对。':
        '此条未开放新的人工核对。请回题录查看已有依据或待补项。'
  const heading=$('h3',panel)
  heading.focus({preventScroll:true})
  heading.scrollIntoView({block:'nearest'})
}

export function methodReader({state,api,endpoint,dialog,downloadPath,review}) {
  let active=null
  const live=c=>active===c&&c.root.isConnected&&state.project===c.p&&c.p.id===c.pid&&
    state.step===4&&c.p.selected_plan_id===c.plan&&c.p.updated_at===c.update
  function discard(c) {
    c.pending?.abort()
    c.pending=null
    c.raw=c.result=c.ctx=null
    c.back.onclick=null
    c.back.hidden=true
    c.panel.replaceChildren()
    c.panel.hidden=true
    $('#mr-tools',c.root).hidden=true
    $('#mr-guide',c.root).hidden=false
    c.status.textContent=''
    c.status.classList.remove('mr-reason')
  }
  function refresh(c) {
    const size=c.field.value.length
    const issue=readerTextError(c.field.value)
    const over=size>6000
    const length=$('#mr-length',c.root)
    length.textContent=`${size} / 6000 UTF-16 单位`
    length.classList.toggle('mr-reason',over)
    c.field.setAttribute('aria-invalid',String(Boolean(issue&&size)))
    c.analyze.disabled=Boolean(issue||c.composing||c.pending||c.stale)
    c.save.disabled=c.review.disabled=Boolean(!c.result||c.pending||c.stale)
    $('#mr-clear',c.root).disabled=!size
    c.example.hidden=Boolean(c.ref||size)
    if(size&&issue) {
      c.status.classList.add('mr-reason')
      c.status.textContent=issue
    }
    c.root.setAttribute('aria-busy',String(Boolean(c.pending)))
  }
  function clear(c) {
    discard(c)
    // Replacing the control drops the browser's undo history across references.
    c.field.value=''
    const blank=c.field.cloneNode(false)
    c.field.replaceWith(blank)
    c.field=blank
    c.composing=false
    refresh(c)
  }
  function source(c) {
    const r=c.ref
    $('#mr-source',c.root).textContent=r?[r.curation?'普通副本':'',r.title,r.journal,r.date||r.year,r.doi].filter(Boolean).join(' · '):''
  }
  function invalid(c) {
    c.stale=true
    clear(c)
    c.field.disabled=c.selector.disabled=c.example.disabled=true
    c.status.classList.add('mr-reason')
    c.status.textContent='方案、题录或本机会话已变化。已清空原文，请关闭并重新打开项目。'
  }
  async function run(c,task) {
    if(!live(c)||c.pending||c.composing||c.stale) return
    if(c.selector.value!==c.refIndex||!same(readerRequest(c.p,c.ref),c.q)) return invalid(c)
    const read=task==='read'
    if(read) {
      discard(c)
      refresh(c)
      if(c.analyze.disabled) return
      c.raw=c.field.value
    } else if(!c.result||c.raw!==c.field.value) {
      discard(c)
      refresh(c)
      c.status.textContent='原文已变化，请重新找线索。'
      return
    }
    const pending=new AbortController()
    c.pending=pending
    refresh(c)
    c.back.hidden=true
    c.status.textContent='正在核对本机方案与题录…'
    const here=()=>c.pending===pending&&active===c
    try {
      const [ctx,module]=await Promise.all([
        api(endpoint('/method-reader/context'),c.q,false,pending.signal),
        import('/assets/method-clues.mjs')
      ])
      if(!here()) return
      if(!live(c)||c.selector.value!==c.refIndex||c.raw!==c.field.value||!same(readerRequest(c.p,c.ref),c.q)||
        !readerContext(ctx,c.q,state.boot.version)||(!read&&!same(ctx,c.ctx))) return invalid(c)
      c.status.textContent=''
      if(read) {
        let result
        try {result=module.analyze(c.raw,ctx)}
        catch(e) {
          discard(c)
          refresh(c)
          c.status.classList.add('mr-reason')
          c.status.textContent=/^线索过多/.test(e?.message)?'线索过多，请分段核对。最多 64 个有线索的分句、160 个词项。':'请分段并检查控制字符，再试一次。'
          return
        }
        if(!readerRanges(result,c.raw)) throw Error()
        c.ctx=ctx
        c.result=result
        showResults(c)
      } else if(task==='save'&&c.result.count) {
        const json=module.note(c.result,ctx)
        if(!text(json)||!JSON.parse(json)) throw Error()
        const url=URL.createObjectURL(new Blob([json],{type:'application/json;charset=utf-8'}))
        try {downloadPath(url,'MolWeave-method-clues.json')}
        finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        c.status.textContent='已生成核对笔记。请在分享前检查术语和位置。'
      } else if(task==='review'&&eligible(c.p,c.ref)) review(c.ref)
    } catch(e) {
      if(!here()) return
      if(!live(c)||[401,403,404,409,410].includes(e?.httpStatus)) return invalid(c)
      discard(c)
      refresh(c)
      c.status.classList.add('mr-reason')
      c.status.textContent='本次未完成。请将方法描述分成短段，并确认本机服务正常后重试。'
    } finally {
      if(here()) {
        c.pending=null
        refresh(c)
      }
    }
  }
  function open(trigger) {
    const p=state.project,plan=selected(p)
    if(!plan||active||state.step!==4||!readerAvailable(p)) return
    const books=ordinaryRecords(p)
    const refs=books.filter(r=>r.plan_id===plan.id&&r.id)
    const ref=trigger.dataset.bookIndex===undefined?null:books[Number(trigger.dataset.bookIndex)]
    const q=readerRequest(p,ref)
    if(!q) throw Error('当前题录已变更，请重新打开项目。')
    dialog('读方法段',layout(plan,refs,ref),'method-modal')
    const root=$('#method-reader')
    const get=id=>$('#mr-'+id,root)
    const c=active={root,trigger,p,plan:plan.id,pid:p.id,update:p.updated_at,q,ref,
      selector:get('ref'),field:get('text'),save:get('save'),panel:get('results'),review:get('review'),
      status:get('status'),back:get('back'),example:get('example'),analyze:get('analyze')}
    c.refIndex=c.selector.value
    source(c)
    refresh(c)
    c.selector.onchange=()=>{
      if(!live(c)||c.stale||c.selector.value===c.refIndex) return
      const had=Boolean(c.field.value)
      c.refIndex=c.selector.value
      c.ref=c.refIndex===''?null:refs[Number(c.refIndex)]
      c.q=readerRequest(p,c.ref)
      if(!c.q) return invalid(c)
      clear(c)
      source(c)
      if(had) c.status.textContent='题录已切换，原文和线索已清空。'
    }
    const edit=e=>{
      if(e.target!==c.field||!live(c)||c.stale) return
      const had=Boolean(c.pending||c.result)
      discard(c)
      if(had) c.status.textContent='原文已更改，请重新找线索。'
      refresh(c)
    }
    root.oninput=e=>{e.stopPropagation();edit(e)}
    root.onchange=e=>e.stopPropagation()
    root.addEventListener('compositionstart',e=>{if(e.target===c.field){c.composing=true;edit(e)}})
    root.addEventListener('compositionend',e=>{if(e.target===c.field){c.composing=false;edit(e)}})
    root.onkeydown=e=>{
      if(e.target===c.field&&(e.ctrlKey||e.metaKey)&&e.key==='Enter'&&!e.isComposing&&!c.composing) {
        e.preventDefault()
        if(!e.repeat) c.analyze.click()
      }
    }
    c.example.onclick=()=>{
      if(c.ref||c.field.value||c.stale) return
      c.field.value=example
      refresh(c)
      c.status.textContent='自写教学示例，未关联论文。'
      c.analyze.focus()
    }
    get('clear').onclick=()=>{clear(c);c.field.focus()}
    c.analyze.onclick=()=>run(c,'read')
    c.save.onclick=()=>run(c,'save')
    c.review.onclick=()=>run(c,'review')
    if(ref) c.field.focus({preventScroll:true})
    else c.selector.focus({preventScroll:true})
  }
  return {open,get trigger(){return active?.trigger},destroy(){
    if(!active) return
    discard(active)
    active.field.value=''
    active=null
  }}
}
