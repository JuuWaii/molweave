// Read-only triage. Local words, the library selection and the temporary AI
// shortlist have separate lifetimes. The only model output used here is an
// exact permutation of the labels from a single, explicitly confirmed preview.
import { $, $$, btn, esc, icon, option, warnings } from './ui.js'
import { ordinaryRecords } from './library.js'
import { editable } from './curation.js'
import { resultHistory } from './search-pages.js'
import { focusRows, focusGroups, categories, focusEvidence, focusPosition, markedTitle, roundInput, roundInfo,
  roundNote, focusAdvice, bookPicker, bookDock } from './focus-screen.js'
import { citationLinks } from './evidence.js'
import { checkTarget, official, providers, sourceName } from './discovery.js'

const statuses={matched:'命中',review:'待判断',missed:'未命中'}
const limit=8
const exact=(v,keys)=>!!v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k))
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const plain=(s,max)=>typeof s==='string'&&s.length<=2*max&&[...s].length<=max&&!/[\p{Cc}\p{Cs}\u202a-\u202e\u2066-\u2069]/u.test(s)
const words=v=>Array.isArray(v)&&v.length<=8&&v.every(w=>plain(w,64)&&w.trim())
const notes=v=>Array.isArray(v)&&v.length<=24&&v.every(s=>plain(s,800))
const ticketId=v=>typeof v==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(v)
const normalize=t=>String(t??'').trim().replace(/\s+/g,' ')
const uniqueTitles=rows=>new Set(rows.map(r=>normalize(r.ref.title).normalize('NFC'))).size===rows.length
const rowFields=['reference_id','status','hits','reason','ai_eligible','ai_reason','source']
const primary=(r,source)=>r.id&&!r.curation&&!r.user_review&&!r.builtin&&!r.import_format&&r.verified===false&&
  r.method_verified===false&&r.metadata_verified===false&&r.coverage==='candidate'&&r.doi&&normalize(r.title)&&
  r.sources?.[0]===source&&Array.isArray(r.source_records)&&r.source_records.length>0&&
  r.source_records.every(o=>Object.hasOwn(providers,o?.source)&&o.doi===r.doi&&!o.import_format&&normalize(o.title)===normalize(r.title))
export function readingTerms(text) {
  const terms=text.split(/\r?\n/).map(s=>s.trim()).filter(Boolean)
  if(!words(terms)) throw Error('最多 8 行，每行 1–64 个字。可输入中英文短语，请移除控制字符。')
  return terms
}
export function validScreen(v,refs) {
  return exact(v,['terms','suggestions','rows','warnings','snapshot_id'])&&typeof v.snapshot_id==='string'&&
    /^[a-f0-9]{64}$/.test(v.snapshot_id)&&words(v.terms)&&words(v.suggestions)&&notes(v.warnings)&&
    Array.isArray(v.rows)&&v.rows.length===refs.length&&new Set(refs.map(r=>r.id)).size===refs.length&&
    v.rows.every((r,i)=>exact(r,rowFields)&&r.reference_id===refs[i].id&&Object.hasOwn(statuses,r.status)&&
      words(r.hits)&&r.hits.every(w=>v.terms.includes(w))&&(r.status==='matched')===Boolean(r.hits.length)&&
      plain(r.reason,800)&&r.reason&&plain(r.source,64)&&typeof r.ai_eligible==='boolean'&&plain(r.ai_reason,800)&&
      (r.ai_eligible?primary(refs[i],r.source)&&Object.hasOwn(providers,r.source):r.ai_reason))
}
function validOptions(o,endpoint) {
  if(o?.stream!==false||o?.max_tokens!==2048) return false
  if(new URL(endpoint).hostname!=='api.deepseek.com') return exact(o,['stream','max_tokens'])
  return exact(o,['stream','max_tokens','thinking','response_format'])&&
    exact(o.thinking,['type'])&&o.thinking.type==='disabled'&&
    exact(o.response_format,['type'])&&o.response_format.type==='json_object'
}
export function validReadingPreview(v,cap,picks) {
  try {
    checkTarget(cap,v)
    if(!exact(v,['preview_id','provider','model','local','endpoint','messages','options','warnings','items'])||
      !ticketId(v.preview_id)||!validOptions(v.options,v.endpoint)||!notes(v.warnings)||
      !Array.isArray(v.items)||v.items.length!==picks.length||picks.length<2||picks.length>6||
      new Set(picks.map(r=>r.reference_id)).size!==picks.length||!uniqueTitles(picks)||
      !Array.isArray(v.messages)||v.messages.length!==2||
      !v.messages.every((m,i)=>exact(m,['role','content'])&&m.role===(i?'user':'system')&&
        typeof m.content==='string'&&m.content.length>0&&m.content.length<12000)) return false
    const payload=JSON.parse(v.messages[1].content)
    // The local encoder writes compact JSON. Reject duplicate keys that a
    // simple JSON.parse + key check would silently replace in the readback.
    if(JSON.stringify(payload)!==v.messages[1].content||!exact(payload,['topic','titles'])||
      !plain(payload.topic,240)||!payload.topic.trim()||!Array.isArray(payload.titles)||
      payload.titles.length!==picks.length) return false
    return v.items.every((item,i)=>{
      const sent=payload.titles[i],row=picks[i]
      return exact(item,['label','title','source','reference_id'])&&exact(sent,['label','title'])&&
        row.ai_eligible&&item.label==='L'+(i+1)&&sent.label===item.label&&row.reference_id===item.reference_id&&
        item.source===row.source&&plain(item.title,400)&&item.title===normalize(row.ref.title)&&item.title===sent.title
    })
  } catch {return false}
}
export function validOrder(v,items) {
  return exact(v,['order'])&&Array.isArray(v.order)&&items.length>=2&&items.length<=6&&
    v.order.length===items.length&&new Set(v.order).size===items.length&&
    items.every((item,i)=>item.label==='L'+(i+1)&&v.order.includes(item.label))
}
export function localRows(rows,scope,status,selected,states=statuses) {
  const pool=rows.filter(r=>{
    switch(scope) {
      case 'library':return r.checked
      case 'recent':return r.recent
      case 'public':return r.ai_eligible
      case 'shortlist':return r.ai_eligible&&selected.has(r.reference_id)
      default:return true
    }
  })
  const groups=Object.keys(states).map(s=>pool.filter(r=>r.status===s))
  const sizes={all:pool.length,...Object.fromEntries(Object.keys(states).map((s,i)=>[s,groups[i].length]))}
  return {sizes,list:status==='all'?groups.flat():pool.filter(r=>r.status===status)}
}

const chips=terms=>terms.map(t=>`<span class="rd-term">${esc(t)}</span>`).join('')
function citation(r) {
  const ref=r.ref
  if(!ref) return ''
  const original=r.detail?.occurrence,other=original&&ref.title!==r.detail.title
  const summary=original?'当前文库'+(ref.curation?' · 校补副本':'')+(other?' · 题名不同':''):'题录与出处'
  return `<details class="rd-cite" ${other?'open':''}><summary>${summary}</summary>
    ${original?`<p>${esc(ref.title)} · ${esc((ref.sources||[]).map(sourceName).join('、'))}</p>`:''}
    <p>${esc(ref.authors?.join('、')||'作者待补')} · ${esc(ref.journal||'刊名待补')} · ${esc(ref.date||ref.year||'日期待补')}</p>
    ${citationLinks(ref)}
    <small>${esc(r.ai_reason)} 请核实作者与出处，再查原文的计算条件和方法。点击外部链接会离开本机。</small></details>`
}
export function readingRow(r,ai,selected,books) {
  const id=r.reference_id,chosen=selected.has(id)
  const tone={matched:'',review:'amber',conflict:'amber',separate:'neutral',missed:'neutral'}[r.status]
  const title=r.detail?markedTitle(r.detail):esc(r.ref.title||'缺少题名')
  const choose=ai&&r.ai_eligible
  return `<article class="rd-row" data-reading-status="${r.status}">
    <div class="row wrap"><span class="badge ${tone}">${r.detail?categories[r.status]:statuses[r.status]}</span>
      ${focusPosition(r.detail?.occurrence)}
      ${r.checked?'<span class="badge neutral">文库已勾选</span>':''}
      ${r.recent?'<small>本次新增或补充来源</small>':''}
      ${r.ai_eligible&&!r.detail?.occurrence?`<small>${esc(sourceName(r.source))} · 待核原题名</small>`:''}
    </div>
    ${choose?`<label class="check"><input type="checkbox" data-reading-id="${esc(id)}" ${chosen?'checked':''}
      ${!chosen&&selected.size>=6?'disabled':''}><span>${title}</span></label>`:`<strong id="rd-title-${r.index}">${title}</strong>`}
    ${r.detail?focusEvidence(r.detail):`<div class="rd-reason">${chips(r.hits)}<span>${esc(r.reason)}</span></div>`}
    ${ai&&!choose?`<small>仅本机 · ${esc(r.ai_reason)}</small>`:''}
    <div class="rd-actions">${citation(r)}${!ai&&books?bookPicker(r,books,editable(r.ref)):''}</div>
  </article>`
}
function shell(c) {
  const plan=c.project.plans.find(p=>p.id===c.plan)
  return `<section id="reading-root" class="stack">
    <div class="rd-about"><strong>${esc(plan?.title)} · ${esc(plan?.method)}</strong>
      <small>本方案一般文库 ${c.refs.length} 篇 · 当前勾选 ${c.checked.size} 篇。初筛不受文库筛选限制，也不改勾选。</small>
      <small>只按题名找阅读线索，不能据此核实方法、分区或引用资格。关闭会清除初筛、待加项和 AI 顺序。</small></div>
    <div id="reading-query"></div>
    <div id="reading-notice" role="status" tabindex="-1"></div>
    <div id="reading-board" class="stack" hidden>
      <div class="rd-toolbar">
        <label><span>显示</span><select id="reading-scope"></select></label>
        ${btn('readingToggle','AI 建议阅读顺序','orbit','text','aria-expanded="false" aria-controls="reading-ai"')}
      </div>
      <div id="reading-ai"></div>
      <div id="reading-groups" class="rd-groups" role="group" aria-label="题名命中状态"></div>
      <div id="reading-list"></div>
      <div id="reading-dock"></div>
    </div>
  </section>`
}
const inputs=()=>({terms:$('#reading-terms').value,also:$('#reading-also').value,separate:$('#reading-separate').value,
  round:$('#reading-round')?.value||''})
function editor(c) {
  const active=c.screen?.terms||[],f=c.focus
  const values=c.inputs||{terms:active.join('\n'),also:'',separate:'',round:''}
  const field=(key,title,placeholder)=>`<label>${title}
    <textarea id="reading-${key}" rows="4" spellcheck="false" autocorrect="off" autocapitalize="off" autocomplete="off" placeholder="${placeholder}">\n${esc(values[key])}</textarea></label>`
  const chipsFor=(name,a)=>a?.length?`<div class="rd-chips"><small>${name}</small>${chips(a)}</div>`:''
  return `<div class="rd-query">
    <div class="row between wrap"><strong>${!c.screen||f?'题名分组':c.custom?'自定主题词':'方案建议词'}</strong>
      <span class="badge">仅本机初筛</span></div>
    ${!c.screen?'':chipsFor(f?'首组':'',active)||'<small>暂无可用建议词，可自行输入。</small>'}
    ${chipsFor('还要包含',f?.also)}${chipsFor('单独列出',f?.separate)}
    <details id="reading-edit" ${active.length?'':'open'}><summary>调整主题词与分组${c.entries.length?' · 可选检索轮次':''}</summary>
      ${roundInput(c.entries,values.round)}
      ${c.fromRound&&!c.screen?c.inputs.terms?
        '<small>请核对预填的公开词。可将它们拆为两组再点「本机初筛」。不会再次检索。</small>':
        '<small>原检索词超出初筛限制，未预填。请从原条件中挑选关键词。</small>':''}
      <div class="rd-fields">
        ${field('terms','包含任一项','氨&#10;ammonia&#10;NH3')}
        ${field('also','还要包含一项（可选）','umbrella&#10;tunneling&#10;伞式')}
        ${field('separate','单独列出干扰词（可选）','emissions&#10;排放')}
      </div>
      <small>一行一个词或短语，每组最多 8 项，每项至多 64 字。组内任选，前两组须同时满足。首组留空用方案词。符号按原词输入。</small>
      <small>含干扰词的题名会旁列，符合所需条件的另归「同时命中」。重筛会清除 AI 选择和确认，筛选词不交给 AI。</small>
      <div class="row wrap">${btn('readingScreen','本机初筛','search','primary')}
        ${btn('readingEmpty','清空输入','','text')}
        ${btn('readingDefault','恢复建议词','reset','text')}
        ${c.screen?btn('readingRevert','放弃改动','','text'):''}</div>
    </details>
    ${c.screen?warnings(c.screen.warnings):''}
  </div>${roundInfo(c.entry)}`
}

function localPanel(c) {
  const states=c.focus?focusGroups(c.focus):statuses
  const {list,sizes}=localRows(c.rows,c.scope,c.group,c.selected,states)
  const scopes={
    all:c.entry?'本轮全部位置':'全部题名',library:'文库已勾选 · '+c.rows.filter(r=>r.checked).length,
    ...(c.recent.size?{recent:'本次新增或补充 · '+c.rows.filter(r=>r.recent).length}:{}),
    ...(c.ai?{public:'可用于 AI · '+c.available,shortlist:'AI 已选 · '+c.selected.size}:{})
  }
  $('#reading-scope').innerHTML=Object.entries(scopes).map(([key,label])=>option(key,label,c.scope)).join('')
  $('#reading-groups').innerHTML=Object.entries({all:'全部',...states}).map(([s,t])=>
    btn('readingGroup',t+' '+sizes[s],'',s===c.group?'current':'',`data-group="${s}" aria-pressed="${s===c.group}"`)).join('')
  const pages=Math.ceil(list.length/limit)
  c.page=Math.max(0,Math.min(pages-1,c.page))
  const pager=pages>1?`<div class="row between rd-pages">
    ${btn('readingPage','上一页','back','text','data-move="-1" '+(c.page?'':'disabled'))}
    <small>${c.page+1} / ${pages}</small>
    ${btn('readingPage','下一页','next','text','data-move="1" '+(c.page+1<pages?'':'disabled'))}</div>`:''
  const empty=c.entry&&!c.rows.length?'本轮没有保留题名。':c.refs.length||c.rows.length?'当前条件下没有题录，可换一组词或返回全部。':'暂无题录。可先导入书目，或另行确认后检索。'
  const order=c.entry?'清单':'文库'
  const show=c.group==='all'?(c.focus?'按命中状态分组':'按命中、待判断、未命中分组')+'，组内保留'+order+'原序':'按'+order+'原序'
  const hint=c.focus?focusAdvice(sizes,c.focus,c.entry):''
  $('#reading-list').innerHTML=`<div role="status" class="rd-count">${list.length} ${c.entry?'个位置':'篇'} · ${show}
    ${hint?`<small class="rd-risk">${hint}</small>`:''}</div>
    ${pager}${list.slice(c.page*limit,c.page*limit+limit).map(row=>readingRow(row,c.ai,c.selected,c.books)).join('')||
      `<p class="rd-empty">${empty} ${c.rows.length?btn('readingReset','显示全部','','text'):''}</p>`}${pager}`
}
function aiBar(c) {
  const toggle=$('[data-act=readingToggle]',c.root)
  toggle.setAttribute('aria-expanded',String(c.ai))
  toggle.innerHTML=c.ai?icon('back')+'退出 AI 选题':icon('orbit')+'AI 建议阅读顺序'
  const root=$('#reading-ai'),dock=$('#reading-dock')
  dock.replaceChildren()
  if(!c.ai) {
    dock.innerHTML=bookDock(c.books)
    return root.replaceChildren()
  }
  const n=c.selected.size,cap=c.cap
  const hint=!cap?.available?'当前未配置可用 AI 服务。仍可按题名在本机初筛。':
    c.available<2?'可用原题名不足 2 条。已核实、导入、校补或来源不明的记录仅供本机阅读。':
    '请逐条选择 2–6 篇公开原题名。选择与文库勾选分开，预览后再决定是否发送。'
  root.innerHTML=`<div class="rd-ai-note"><strong>可选 AI · 已选 ${n} / 6</strong>
    <p>${hint}</p>
    ${n?`<details><summary>核对已选题名</summary><ol>${Array.from(c.selected.values(),(r,i)=>`<li><b>L${i+1}</b> ${esc(r.ref.title)}</li>`).join('')}</ol></details>`:''}</div>`
  if(c.available>=2&&cap?.available) dock.innerHTML=`<div class="row between wrap"><strong role="status">AI 已选 ${n} / 6</strong>
      ${btn('readingClear','清空 AI 选择','','text',n?'':'disabled')}
      ${btn('readingPreview','本机预览发送内容','eye','outline',n<2||!cap?.available?'disabled':'')}
    </div>`
}
const bodyText=v=>JSON.stringify({model:v.model,messages:v.messages,...v.options},null,2)
export function previewHTML(v,cap) {
  const raw=bodyText(v)
  const service=official(cap)?'DeepSeek 官方服务':cap.local?'本机回环服务':'已配置的自定义服务'
  const notice=cap.local?'题名会交给回环服务，请先核实该服务是否转发数据。':'题名将离开本机，服务商可能保留数据或收取费用。'
  const label=official(cap)?'DeepSeek 官方密钥':cap.has_key||cap.local?'本次服务专用密钥（选填）':'本次自定义服务专用密钥'
  return `<section id="reading-preview" tabindex="-1" class="stack">
    <div class="row between wrap"><strong>核对本次发送内容</strong>${btn('readingCancel','撤销预览','close','text')}</div>
    <div class="rd-destination"><b>${service} · ${esc(cap.model)}</b><code>${esc(cap.endpoint)}</code></div>
    <strong class="rd-risk">${notice} 原题名未经人工核实，请确认有权发送。</strong>
    <div class="rd-readback"><b>方案预设主题 · ${esc(JSON.parse(v.messages[1].content).topic)}</b>
      ${v.items.map(t=>`<p>${esc(t.label)}　${esc(t.title)}</p>`).join('')}</div>
    <small>完整请求正文 · 不附带自填词、题录标识、作者、体系或研究方向。</small>
    <pre id="reading-body" tabindex="0" aria-label="发送给模型的完整请求正文">${esc(raw)}</pre>
    <details><summary>服务提示与使用限制</summary>${warnings(v.warnings)}</details>
    <label>${label}
      <input id="reading-key" type="password" maxlength="4096" autocomplete="off" spellcheck="false" autocapitalize="off"
        placeholder="${cap.has_key?'留空使用服务端配置':'发送或撤销时清空'}" ${cap.local||cap.has_key?'':'required'}></label>
    <small>仅本次转交给所示服务。${official(cap)?'仅可使用官方专用密钥。':'请勿填入其他服务的密钥。'}预览有效期 10 分钟。</small>
    <label class="check"><input id="reading-consent" type="checkbox">我已核对每个题名、模型与地址，同意本次发送并了解费用与隐私风险。</label>
    <div class="row end wrap">${btn('readingCancel','取消','','outline')}
      ${btn('readingOrder','请求一次阅读顺序','orbit','primary','disabled')}</div>
  </section>`
}
function orderHTML(c,order) {
  const rows=Array.from(c.selected.values())
  return `<section id="reading-result" tabindex="-1">
    <strong>AI 建议阅读顺序 · ${esc(c.cap.model)}</strong>
    <p>仅根据题名安排阅读，未核实方法或分区，也不评价论文质量。关闭即清除。</p>
    <ol>${order.map((label,i)=>{
      const row=rows[Number(label.slice(1))-1]
      return `<li><b>${i+1}</b><div><strong>${esc(row.ref.title)}</strong>
        <small>${label} · ${esc(sourceName(row.source))}</small>${citation(row)}</div></li>`
    }).join('')}</ol>
    ${btn('readingToggle','回到本机初筛','back','outline')}
  </section>`
}
const scopeKey=c=>({scope:c.scope,group:c.group,page:c.page})
function focus(el) {
  if(!el?.isConnected) return
  el.focus({preventScroll:true})
  el.scrollIntoView({block:'nearest'})
}
function message(c,text,error=false) {
  const el=$('#reading-notice',c.root)
  el.classList.toggle('rd-risk',error)
  el.textContent=text
}

export function readingController({state,api,endpoint,dialog,review,correct}) {
  let active
  const live=c=>c&&active===c&&c.root.isConnected&&state.step===4&&state.project===c.project&&
    c.project.selected_plan_id===c.plan&&c.project.id===c.pid
  const revoke=(c,id)=>{
    if(ticketId(id)) api(c.url+'/cancel',{plan_id:c.plan,preview_id:id}).catch(()=>{})
  }
  function invalidate(c) {
    const key=$('#reading-key',c.root),box=$('#reading-consent',c.root)
    if(key) key.value=''
    if(box) box.checked=false
    clearTimeout(c.timer)
    c.pending?.abort()
    c.pending=null
    c.sending=false
    if(c.ticket||c.inflight) revoke(c,c.ticket?.v.preview_id||c.inflight)
    c.ticket=c.inflight=null
  }
  function destroy() {
    if(active) invalidate(active)
    active=null
  }
  function redraw(c) {
    aiBar(c)
    localPanel(c)
  }
  function reset(c,ai=false) {
    invalidate(c)
    c.selected.clear()
    c.ai=ai
    c.group='all'
    c.scope=ai&&c.available?'public':'all'
    c.page=0
    message(c,'')
  }
  function edit(c) {
    if(!live(c)) return
    if(c.screen&&!$('#reading-board').hidden) c.previous=c.ai?c.prior:scopeKey(c)
    reset(c)
    $('#reading-query').classList.add('rd-editing')
    $('#reading-board').hidden=true
    $('#reading-ai').replaceChildren()
    $('#reading-dock').replaceChildren()
    message(c,c.screen?'仅在本机修改。请重新初筛，或放弃改动返回原列表。':'')
  }
  function restore(c,previous) {
    reset(c)
    if(previous) Object.assign(c,previous)
    c.previous=null
    $('#reading-query').classList.remove('rd-editing')
    $('#reading-query').innerHTML=editor(c)
    $('#reading-board').hidden=false
    redraw(c)
  }
  async function screen(c,suggest=false) {
    const form=suggest?{terms:'',also:'',separate:'',round:''}:inputs()
    const entry=c.entries.find(e=>e.row.return_id===form.round)
    const grouped=Boolean(form.also.trim()||form.separate.trim()||form.round)
    let body
    try {
      if(form.round&&!entry) throw Error('请选择当前方案保留了清单的检索轮次。')
      body={plan_id:c.plan,terms:readingTerms(form.terms)}
      if(grouped) Object.assign(body,{updated_at:c.project.updated_at,return_id:form.round||null,
        also:readingTerms(form.also),separate:readingTerms(form.separate)})
    } catch(error) {
      edit(c)
      message(c,error.message,true)
      return focus($('#reading-notice'))
    }
    edit(c)
    const controller=c.pending=new AbortController()
    message(c,'正在本机核对题名…')
    try {
      const response=await api(c.url+(grouped?'/focus':''),body,false,controller.signal)
      if(!live(c)||c.pending!==controller) return
      const {focus:detail,...v}=response
      if(grouped!==Boolean(detail)||!validScreen(v,c.refs)) throw Error()
      const base=v.rows.map((r,index)=>({...r,index,ref:c.refs[index],checked:c.checked.has(r.reference_id),recent:c.recent.has(r.reference_id)}))
      c.rows=grouped?focusRows(detail,body,base,v.terms,entry):base
      c.available=new Set(c.rows.filter(r=>r.ai_eligible).map(r=>r.reference_id)).size
      c.custom=!!body.terms.length
      c.focus=detail
      c.inputs=grouped?form:null
      c.entry=entry
      c.screen=v
      c.pending=null
      restore(c)
      if(!suggest) focus($('#reading-edit summary'))
    } catch(error) {
      if(!live(c)||c.pending!==controller) return
      c.pending=null
      const reasons={422:'请检查各组主题词，每行一项，每组最多 8 项，每项须含文字或数字。',413:'输入过长，请减少词数或缩短短语。',409:'项目、方案或清单已变化，请重开项目核对本轮。'}
      message(c,reasons[error.httpStatus]||'未能核对当前题录。可重新初筛，如项目已变化，请重开项目。',true)
      $('#reading-edit').open=true
      focus($('#reading-notice'))
    }
  }
  function pickBook(c,input) {
    const row=c.rows[Number(input.dataset.readingBook)],ref=row?.ref
    if(c.ai||!ref?.bibliography_exportable||row.checked) return
    if(input.checked) c.books.set(ref.id,ref)
    else c.books.delete(ref.id)
    for(const box of $$('[data-reading-book]',c.root)) box.checked=c.books.has(c.rows[Number(box.dataset.readingBook)].reference_id)
    for(const b of $$('[data-act=readingCorrect]',c.root)) b.disabled=Boolean(c.books.size)
    aiBar(c)
    input.scrollIntoView({block:'nearest'})
  }
  function add(c) {
    if(c.ai||!c.books.size||$('#reading-board').hidden) return
    const ids=[...c.books.keys()]
    const current=ordinaryRecords(c.project).filter(r=>r.plan_id===c.plan&&r.bibliography_exportable)
    if(!ids.every(id=>current.includes(c.books.get(id))&&!c.checked.has(id))) return message(c,'题录已变化，请重开文库核对。',true)
    review(ids)
  }
  function changed(c) {
    const note=c.sending?'已停止等待，发出的请求无法撤回。':c.ticket?'已清除旧预览和确认，请按新选择重新预览。':''
    invalidate(c)
    message(c,note)
  }
  function select(c,el) {
    const id=el.dataset.readingId,row=c.rows.find(r=>r.reference_id===id&&r.ai_eligible)
    if(!c.ai||!row?.ai_eligible||el.checked&&c.selected.size>=6) {
      el.checked=c.selected.has(id)
      return
    }
    changed(c)
    if(el.checked) c.selected.set(id,row)
    else c.selected.delete(id)
    aiBar(c)
    if(c.scope==='shortlist'&&!el.checked) {
      localPanel(c)
      focus($('#reading-scope'))
      return
    }
    for(const input of $$('[data-reading-id]',c.root)) {
      input.checked=c.selected.has(input.dataset.readingId)
      input.disabled=!input.checked&&c.selected.size>=6
    }
    $('#reading-scope option[value=shortlist]').textContent='AI 已选 · '+c.selected.size
    el.scrollIntoView({block:'nearest'})
  }
  function filters(c,fields) {
    changed(c)
    Object.assign(c,{page:0},fields)
    redraw(c)
  }
  function open(trigger) {
    const p=state.project,plan=p?.selected_plan_id,s=state.search
    if(!plan||!s||state.step!==4||active) return
    const fromRound=trigger.dataset.act==='readingRound',entries=resultHistory(p,providers)
    if(fromRound?entries[0]?.index!==Number(trigger.dataset.i):s.view!=='library') return
    const refs=ordinaryRecords(p).filter(r=>r.plan_id===plan)
    const c={project:p,plan,pid:p.id,trigger,refs,cap:state.boot.assistant,url:endpoint('/reading'),selected:new Map(),
      entries,fromRound,books:new Map(),
      checked:new Set(refs.filter(r=>s.library.ids.has(r.id)).map(r=>r.id)),
      recent:new Set(refs.filter(r=>s.library.recent?.has(r.id)||s.library.newSources?.has(r.id)).map(r=>r.id))}
    if(fromRound) {
      const {terms,return_id}=entries[0].row
      c.inputs={terms:words(terms)?terms.join('\n'):'',also:'',separate:'',round:return_id}
    }
    dialog('题名初筛',shell(c),'reading-modal')
    active=c
    c.root=$('#reading-root')
    $('#reading-query').innerHTML=editor(c)
    c.root.oninput=e=>{
      if(!live(c)) return
      const el=e.target
      if(el.id==='reading-round') $('#reading-range-note').innerHTML=roundNote(c.entries,el.value)
      if(['reading-terms','reading-also','reading-separate','reading-round'].includes(el.id)) return edit(c)
      if(el.hasAttribute('data-reading-book')) return pickBook(c,el)
      if(el.id==='reading-scope') filters(c,{scope:el.value})
      if(el.hasAttribute('data-reading-id')) select(c,el)
      if(c.ticket&&['reading-key','reading-consent'].includes(el.id)) {
        if(el.id==='reading-key') $('#reading-consent').checked=false
        $('[data-act=readingOrder]').disabled=!$('#reading-consent').checked
      }
    }
    if(fromRound) return focus($('#reading-terms'))
    return screen(c,true)
  }
  function toggle(c) {
    if(!c.ai) {
      c.prior=scopeKey(c)
      reset(c,true)
      if(c.focus) c.group=c.prior.group
    } else {
      reset(c)
      Object.assign(c,c.prior)
    }
    redraw(c)
    focus($('[data-act=readingToggle]'))
  }
  function cancel(c,text,error=false) {
    const waiting=c.sending
    invalidate(c)
    c.sending=false
    aiBar(c)
    message(c,text||(waiting?'已停止等待。已经发送的请求无法撤回。':'已撤销本次预览。'),error)
    focus($('#reading-notice'))
  }
  const ids=c=>Array.from(c.selected.keys())
  function selected(c) {
    return {plan_id:c.plan,snapshot_id:c.screen.snapshot_id,reference_ids:ids(c)}
  }
  function pending(c,text) {
    $('#reading-dock').replaceChildren()
    $('#reading-ai').innerHTML=`<div class="row between wrap"><span role="status">${text}</span>
      ${btn('readingCancel','停止等待','close','outline')}</div>`
    focus($('[data-act=readingCancel]'))
  }
  async function preview(c) {
    if(!c.ai||!c.cap?.available||c.selected.size<2||c.selected.size>6||c.pending||c.ticket) return
    if(!uniqueTitles([...c.selected.values()])) {
      message(c,'已选题名有重复，请在「AI 已选」中核对各篇出处，每个题名只保留一项。',true)
      return focus($('#reading-notice'))
    }
    message(c,'')
    const controller=c.pending=new AbortController(),body=selected(c),start=Date.now()
    pending(c,'正在本机核对原题名和发送目标…')
    let v
    try {
      // A late preview may already own a server ticket. Read only its id to
      // revoke it if the user closed or changed the selection while waiting.
      v=await api(c.url+'/preview',body)
      if(!live(c)||controller!==c.pending) return revoke(c,v?.preview_id)
      const expiry=start+600000
      if(Date.now()>=expiry||!equal(body,selected(c))||!validReadingPreview(v,c.cap,[...c.selected.values()])) throw Error()
      c.pending=null
      c.ticket={v,body,expiry}
      c.timer=setTimeout(()=>{
        if(live(c)&&c.ticket?.v===v) cancel(c,'预览已过期，请重新预览后再确认。',true)
      },expiry-Date.now())
      $('#reading-ai').innerHTML=previewHTML(v,c.cap)
      focus($('#reading-preview'))
    } catch(error) {
      if(!live(c)||c.pending!==controller) return
      revoke(c,v?.preview_id)
      cancel(c,error.httpStatus===409?'题录或项目有变化，请重开项目后重新初筛。':
        '无法核对原题名、模型或目的地。未请求 AI，可返回本机初筛。',true)
    }
  }
  async function order(c) {
    const ticket=c.ticket,key=$('#reading-key')
    if(!c.ai||c.pending||!ticket||!$('#reading-consent')?.checked||!key) return
    const {v,body,expiry}=ticket
    if(Date.now()>=expiry||!equal(body,selected(c))||!validReadingPreview(v,state.boot.assistant,[...c.selected.values()])||
      (c.focus?!equal(c.inputs,inputs()):$('#reading-terms').value!==c.screen.terms.join('\n'))||$('#reading-body').textContent!==bodyText(v)||
      $$('[data-reading-id]',c.root).some(el=>el.checked!==c.selected.has(el.dataset.readingId)))
      return cancel(c,'本次选择、有效期或目标已变，请重新预览。',true)
    if(!key.reportValidity()) return
    const request={...body,preview_id:v.preview_id,consent:true}
    if(key.value.trim()) request.api_key=key.value.trim()
    if(key.required&&!request.api_key) return cancel(c,'密钥为空，请核对配置后重新预览。',true)
    key.value=''
    $('#reading-consent').checked=false
    clearTimeout(c.timer)
    c.ticket=null
    c.inflight=v.preview_id
    c.sending=true
    const controller=c.pending=new AbortController()
    pending(c,'正在等待阅读顺序，已发送请求无法撤回。')
    try {
      const sent=api(c.url+'/order',request,false,controller.signal)
      delete request.api_key
      const result=await sent
      if(!live(c)||controller!==c.pending) return
      if(!equal(body,selected(c))||!validOrder(result,v.items)) throw Error()
      c.sending=false
      c.inflight=null
      c.pending=null
      $('#reading-ai').innerHTML=orderHTML(c,result.order)
      focus($('#reading-result'))
    } catch(error) {
      if(!live(c)||controller!==c.pending) return
      cancel(c,error.httpStatus===409?'预览过期或题录已变，请重新初筛。':
        '未收到可核对的完整顺序。已丢弃返回内容，仍可阅读本机结果。',true)
    } finally {delete request.api_key}
  }
  const action=fn=>button=>{if(live(active)) return fn(active,button)}
  return {destroy,get trigger(){return active?.trigger},actions:{
    readingOpen:open,readingRound:open,readingScreen:action(c=>screen(c)),readingDefault:action(c=>screen(c,true)),
    readingEmpty:action(c=>{
      edit(c)
      for(const el of $$('#reading-edit textarea,#reading-round',c.root)) el.value=''
      focus($('#reading-terms'))
    }),
    readingAdd:action(add),
    readingCorrect:action((c,b)=>{
      const ref=c.rows[Number(b.dataset.index)]?.ref
      if(!c.books.size&&!c.ai&&editable(ref)&&c.project.literature.includes(ref)) correct(c.project.literature.indexOf(ref),c.trigger)
    }),
    readingDiscard:action(c=>{
      c.books.clear()
      redraw(c)
      focus($('#reading-scope'))
    }),
    readingRevert:action(c=>{restore(c,c.previous);focus($('#reading-edit summary'))}),
    readingGroup:action((c,b)=>{filters(c,{group:b.dataset.group});focus($('#reading-groups .current'))}),
    readingPage:action((c,b)=>{filters(c,{page:c.page+Number(b.dataset.move)});focus($('#reading-groups .current'))}),
    readingReset:action(c=>{filters(c,{scope:'all',group:'all'});focus($('#reading-scope'))}),
    readingToggle:action(toggle),readingPreview:action(preview),readingOrder:action(order),
    readingCancel:action(c=>cancel(c)),readingClear:action(c=>{
      c.selected.clear()
      filters(c,{scope:c.scope==='shortlist'?'public':c.scope})
      focus($('#reading-scope'))
    })
  }}
}
