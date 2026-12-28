// Same-plan public vocabulary, separate from article lookup and model suggestions.
// No fallbacks derived from names, directions, project text, plan fields or other rows.
import { $, $$, btn, esc } from './ui.js'
import { publicLines } from './terms.js'
import { issns } from './catalog.js'

const plain=s=>typeof s==='string'&&s.trim()===s&&s.length>0&&s.length<1024&&!/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(s)
const word=s=>plain(s)&&[...s].length<=96&&/[\p{L}\p{N}]/u.test(s)&&!/[<>@:`{}|;&?#=\\]|\.\.|\/\//u.test(s.normalize('NFKC'))
const unique=(items,field)=>new Set(items.map(x=>x[field])).size===items.length
const equal=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const mismatch='检索建议与当前项目或方案不符，请重新打开项目核对。'

export function validGuide(g,planId) {
  if(!planId||g?.plan_id!==planId||typeof g.guide_id!=='string'||!/^[a-f0-9]{64}$/.test(g.guide_id)||
    !Array.isArray(g.notes)||!g.notes.every(plain)||!Array.isArray(g.groups)||g.groups.length>4||
    !g.groups.every(r=>['method','basis','goal','topic'].includes(r?.kind)&&plain(r.label)&&plain(r.reason)&&
      Array.isArray(r.terms)&&r.terms.length>0&&r.terms.every(word))||!unique(g.groups,'kind')||
    !Array.isArray(g.focuses)||g.focuses.length>5) return false
  const terms=new Set(g.groups.flatMap(r=>r.terms))
  return g.focuses.every(f=>{
    if(typeof f?.id!=='string'||!/^[a-z][a-z-]{0,23}$/.test(f.id)||!plain(f.label)||!plain(f.reason)||
      !Array.isArray(f.terms)||!f.terms.length||f.terms.length>5||new Set(f.terms).size!==f.terms.length||
      !f.terms.every(t=>terms.has(t))) return false
    try {return publicLines(f.terms.join('\n')).length===f.terms.length} catch {return false}
  })&&unique(g.focuses,'id')
}

export function checkedGuide(data,project,request) {
  if(!project.id||!project.updated_at||data?.project_id!==project.id||data.updated_at!==project.updated_at||
    data.updated_at!==request.updated_at||data.plan_id!==project.selected_plan_id||data.plan_id!==request.plan_id||
    !validGuide(data.guide,request.plan_id)) throw Error(mismatch)
  return data.guide
}

// Only use a transient draft on this exact creation response, before loading the child.
export function checkedDraft(data,child,row,choice) {
  if(!choice) {
    if(data!==undefined) throw Error(mismatch)
    return null
  }
  const g=row.search_guides?.find(x=>x.plan_id===child.selected_plan_id)
  const f=g?.focuses.find(x=>x.id===choice.focus_id)
  if(!f||!validGuide(g,child.selected_plan_id)||!child.updated_at||g.guide_id!==choice.guide_id||
    data?.project_id!==child.id||data.plan_id!==child.selected_plan_id||data.updated_at!==child.updated_at||
    data.question_id!==row.id||data.guide_id!==g.guide_id||data.focus_id!==f.id||!equal(data.terms,f.terms)) throw Error(mismatch)
  return [...f.terms]
}

// Domestic journal selectors share the textarea. Retain only whole catalog
// names, aliases or ISSNs, and show them separately from suggested vocabulary.
export function journalLines(text,catalog) {
  const key=s=>s.normalize('NFKC').toLowerCase().replaceAll('&','and').replace(/[\s.\-‐‑–—]+/g,'')
  const values=new Set(catalog.flatMap(j=>[j.name,j.english_name,j.name_en,...j.aliases||[],...issns(j)]).filter(Boolean).map(key))
  return text.split(/\r?\n/).map(t=>t.trim()).filter(t=>{
    if(!plain(t)||[...t].length>96) return false
    const name=t.normalize('NFKC').replace(/^《(.*)》$/,'$1').trim()
    const code=name.match(/^(?:[ep]?issn\s*:?\s*)?([0-9]{4})-?([0-9]{3}[0-9x])$/i)
    return code?values.has((code[1]+code[2]).toLowerCase()):!name.includes('..')&&values.has(key(name))
  })
}

export function termEdit(before,focus,keep=[]) {
  // Preserve text, case and blank lines. Exclude only exact duplicate entries.
  const current=before.split(/\r?\n/u).map(t=>t.trim()).filter(Boolean)
  const extra=focus.terms.filter(t=>!current.includes(t))
  const replacement=[...keep,...focus.terms.filter(t=>!keep.includes(t))]
  const replace=replacement.length<=12?replacement.join('\n'):null
  const full=current.length+extra.length>12
  const append=current.length&&extra.length&&!full?before+(/\n$/.test(before)?'':'\n')+extra.join('\n'):null
  return {current,extra,replace,append,full}
}

export const guideButton=()=>btn('guideOpen','按方案选词','search','text','aria-expanded="false" aria-controls="search-guide"')
export const guideHost='<div id="search-guide" hidden></div>'
const words=terms=>`<span class="sg-terms">${terms.map(t=>`<span lang="${/\p{Script=Han}/u.test(t)?'zh':'en'}">${esc(t)}</span>`).join('')}</span>`
export const summaryTerms=f=>`<strong>${esc(f.label)}</strong>${words(f.terms)}<small>${esc(f.reason)}</small>`

export function guideHTML(g,plan,editor=false) {
  const title=`${esc(plan.method)}${plan.basis?' / '+esc(plan.basis):''}${plan.ready?'':' · 仅规划'}`
  return `<section class="sg" aria-label="方案检索建议">
    ${editor?`<div class="row wrap between"><strong>${title}</strong>${btn('guideClose','收起','','text')}</div>`:''}
    ${g.focuses.length?`<small>选一个检索重点，核对用词和理由。</small>
      <div class="sg-focus row wrap" role="group" aria-label="检索重点">${g.focuses.map((f,i)=>
        `<button type="button" class="outline" data-sg-focus="${i}" aria-pressed="false" aria-controls="sg-choice">${esc(f.label)}</button>`).join('')}</div>
      <div id="sg-choice" aria-live="polite"></div>`:
      '<small>暂无可带入的组合。请核对方案适用范围，或手填公开检索词。</small>'}
    ${g.groups.length?`<details class="sg-basis"><summary>分组用词与选取理由</summary>
      ${g.groups.map(r=>`<div data-sg-group="${r.kind}"><b>${esc(r.label)}</b>
        ${words(r.terms)}<small>${esc(r.reason)}</small></div>`).join('')}</details>`:''}
    ${g.notes.map(t=>`<small>${esc(t)}</small>`).join('')}
  </section>`
}

function choiceHTML(f,before,keep) {
  if(before===undefined) return `${summaryTerms(f)}
    <div class="row wrap between"><small>先核对新项目，再进入可编辑的检索框。</small>
    ${btn('questionsToSearch','带到文献检索','next','primary')}</div>`
  const {current,extra,replace,append,full}=termEdit(before,f,keep)
  return `<div class="sg-compare">
      ${current.length?`<div><small>当前 · ${current.length} 项</small><div class="sg-old" tabindex="0">${esc(before)}</div></div>`:''}
      <div><small>建议 · ${f.terms.length} 项</small>${words(f.terms)}</div>
    </div>
    <small>${esc(f.reason)}</small>
    ${keep.length?`<small>保留原有目录刊名或刊号　${keep.map(esc).join(' · ')}</small>`:''}
    <small>${replace===null?'保留期刊后已超过 12 项，请先精简。':full?'追加会超过 12 项。':current.length&&!extra.length?'当前已含全部建议。':''}改词可撤销。保留来源、日期和单刊 ISSN，回到第 1 页，需重新预览。</small>
    <div class="row wrap end">
      ${append!==null?btn('guideAppend',`追加 ${extra.length} 个新词`,'plus','outline'):''}
      ${btn('guideReplace',keep.length?'替换主题词':current.length?'替换全部词':'填入检索词','edit','primary',replace===null||replace===before?'disabled':'')}
    </div>`
}

// One instance per rendered plan. Removing the host also removes its selection.
export function bindGuide(host,g,before,keep=[]) {
  const buttons=$$('[data-sg-focus]',host),choice=$('#sg-choice',host)
  let picked=null
  buttons.forEach((button,i)=>{
    button.onclick=()=>{
      if(!host.isConnected) return
      picked=g.focuses[i]
      for(const b of buttons) b.setAttribute('aria-pressed',String(b===button))
      choice.innerHTML=choiceHTML(picked,before,keep)
      const area=host.closest('dialog')
      if(area&&choice.getBoundingClientRect().bottom>area.getBoundingClientRect().bottom)
        choice.scrollIntoView({block:'nearest'})
    }
  })
  return ()=>host.isConnected?picked:null
}

export function guideController({api,state,endpoint,discard,readDraft,apply}) {
  let active
  const button=()=>$('[data-act=guideOpen]')
  const current=c=>c&&c===active&&c.box.isConnected&&state.step===4&&state.project===c.project&&
    c.request.plan_id===c.project.selected_plan_id&&c.request.updated_at===c.project.updated_at&&
    c.snapshot===JSON.stringify(readDraft())
  function destroy() {
    const c=active
    active=null
    if(!c) return
    c.abort.abort()
    if(c.box.isConnected) {
      c.box.hidden=true
      c.box.replaceChildren()
      button()?.setAttribute('aria-expanded','false')
    }
  }
  function close() {
    destroy()
    button()?.focus()
  }
  async function open() {
    if(active) return close()
    const project=state.project,box=$('#search-guide')
    const plan=project?.plans.find(x=>x.id===project.selected_plan_id)
    if(!box||!plan||state.step!==4) return
    discard()
    const request={plan_id:plan.id,updated_at:project.updated_at},draft=readDraft()
    const c=active={project,request,box,before:draft.text,snapshot:JSON.stringify(draft),abort:new AbortController()}
    box.hidden=false
    button().setAttribute('aria-expanded','true')
    box.innerHTML=`<div class="row wrap between"><small role="status">正在本机核对当前方案…</small>${btn('guideClose','取消','','text')}</div>`
    try {
      const data=await api(endpoint('/literature/guide'),request,false,c.abort.signal)
      if(!current(c)) return
      const g=checkedGuide(data,project,request)
      box.innerHTML=guideHTML(g,plan,true)
      c.keep=journalLines(c.before,state.boot.cnjournals||[])
      c.selection=bindGuide(box,g,c.before,c.keep)
    } catch {
      if(!current(c)) return
      box.innerHTML=`<div class="row wrap between"><small role="alert" tabindex="-1">未能按原输入核对当前方案。请重新打开项目或手填公开检索词，原草稿已保留。</small>
        ${btn('guideClose','收起','','text')}</div>`
    }
    if(button()===document.activeElement||box.contains(document.activeElement)||document.activeElement===document.body) {
      ($('[data-sg-focus], [role=alert]',box)||$('[data-act=guideClose]',box))?.focus({preventScroll:true})
      box.scrollIntoView({block:'nearest'})
    }
  }
  function adopt(append) {
    const c=active,f=c?.selection?.()
    if(!current(c)||!f) {
      destroy()
      throw Error('条件已变化，请重新核对建议。')
    }
    const edit=termEdit(c.before,f,c.keep)
    const next=append?edit.append:edit.replace
    if(next!==null&&next!==c.before) apply(next,readDraft())
  }
  return {destroy,actions:{guideOpen:open,guideClose:close,guideReplace:()=>adopt(false),guideAppend:()=>adopt(true)}}
}
