// The document uses saved selections only. The local form and preview ticket live for one dialog.
import { $, btn, esc, warnings } from './ui.js'

const limit=200
const selected=p=>p.plans.find(plan=>plan.id===p.selected_plan_id)
const snapshot=p=>JSON.stringify([p.id,p.updated_at,p.selected_plan_id,p.selected_literature_ids,p.selected_bibliography_ids])
const amount=(p,options)=>({
  references:options.include_references?p.selected_literature_ids?.length||0:0,
  bibliography:options.include_bibliography?p.selected_bibliography_ids?.length||0:0
})
const defaults={include_results:true,include_references:true,include_bibliography:false}

export function scopeProblem(p,options) {
  if(Array.from(options.title).length>80||/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(options.title))
    return '请使用最多 80 字的单行标题。'
  const {references,bibliography}=amount(p,options)
  if(references+bibliography>limit)
    return `已选 ${references+bibliography} 条，超过 ${limit} 条。请取消一组或返回精简已保存的选择。`
  return ''
}

const strings=a=>Array.isArray(a)&&a.every(x=>typeof x==='string')
export function previewMatches(v,p,q) {
  const plan=selected(p),n=amount(p,q),c=v?.counts
  if(!plan||q.plan_id!==plan.id||v?.plan_id!==plan.id||v.plan_title!==plan.title||v.ready!==plan.ready||
    v.title!==(q.title||'研究方案')||typeof v.preview_id!=='string'||!/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)||
    !Number.isInteger(v.expires_in)||v.expires_in<1||v.expires_in>600||
    c?.systems!==p.systems.length||c.references!==n.references||c.bibliography!==n.bibliography||
    !Number.isSafeInteger(c.results)||c.results<0||(!q.include_results&&c.results!==0)||
    !Array.isArray(v.sections)||!v.sections.length||!v.sections.every(s=>typeof s?.heading==='string'&&strings(s.paragraphs))||
    !strings(v.warnings)||!strings(v.files)) return false
  const files=new Set(v.files)
  return files.size===v.files.length&&v.files.every(f=>/^[A-Za-z0-9_./-]+$/.test(f)&&!f.split('/').some(x=>!x||x==='..'||x==='.'))&&
    ['research-plan.docx','index.json','manifest.json','SHA256SUMS'].every(f=>files.has(f))&&
    ['references','bibliography'].every(group=>['ris','enw'].every(ext=>files.has(group+'.'+ext)===(n[group]>0)))
}

function check(id,title,hint,checked) {
  return `<label class="rdoc-choice"><input id="rdoc-${id}" type="checkbox" ${checked?'checked':''}>
    <span>${esc(title)}<small>${esc(hint)}</small></span></label>`
}
export function setupHTML(p,dirty) {
  const plan=selected(p),n=amount(p,{...defaults,include_bibliography:true})
  return `<div class="rdoc-context">
      <strong>${esc(plan.title)}</strong><small>${esc([plan.method,plan.basis].filter(Boolean).join(' / '))}${plan.ready?'':' · 仅规划'}</small>
      <p>方案会写明研究问题、方法与基组取舍、操作步骤、局限和待补证据。</p>
    </div>
    <div class="rdoc-field"><div class="row between"><label for="rdoc-title">交付标题 <small>可留空</small></label>
      <small id="rdoc-length"></small></div>
      <input id="rdoc-title" placeholder="研究方案" autocomplete="off" spellcheck="false" aria-describedby="rdoc-length rdoc-privacy"></div>
    <fieldset class="rdoc-choices"><legend>附上哪些内容</legend>
      ${check('results','计算与导入记录摘要','按实际状态列出，可能含量值。没有记录时说明待办。',defaults.include_results)}
      ${check('references',`严格文献 · 已保存 ${n.references} 篇`,'按已保存的筛选复核，用 [R1] 等标记。',defaults.include_references)}
      ${check('bibliography',`普通书目 · 已保存 ${n.bibliography} 篇`,'用 [B1] 等另列，不能据此认定分区或方法依据。',defaults.include_bibliography)}
    </fieldset>
    <small id="rdoc-count"></small>
    ${dirty?warnings(['有尚未保存的修改。本次只读已保存内容，关闭后可继续编辑。']):''}
    <div class="rdoc-privacy" id="rdoc-privacy"><strong>分享前请核对</strong>
      <p>文档包含标题、体系名、研究方向原文、方案条件和勾选内容。请勿在标题中输入路径、链接或密钥。</p>
      <details><summary>查看体系与研究方向</summary>
        <p>${esc(p.systems.map(s=>s.name).join('、'))}</p><p>${esc(p.direction)}</p>${p.solvent?`<p>指定环境　${esc(p.solvent)}</p>`:''}
        <small>不附项目名、原始坐标、日志、检索历史、AI 内容或核对备注。请自行检查正文中有无私人信息。</small>
      </details>
    </div>`
}

export function summaryHTML(v,q) {
  const c=v.counts
  const metric=(name,value)=>`<div><dt>${esc(name)}</dt><dd>${esc(value)}</dd></div>`
  const labels=c.references||c.bibliography
    ?`${[c.references?'[R1] 严格文献':'',c.bibliography?'[B1] 普通书目':''].filter(Boolean).join('、')}为静态编号，可按 index.json 查回对应的 ENW / RIS 条目，不含 EndNote 插件域。`
    :'未附题录，不生成空的 ENW 或 RIS 文件。'
  return `<div class="rdoc-context"><strong>${esc(v.plan_title)}</strong>${v.ready?'':' · 仅规划'}
      <dl class="rdoc-metrics">
        ${metric('体系',c.systems)}${metric('记录摘要',q.include_results?c.results:'不附')}
        ${metric('严格文献',q.include_references?c.references:'不附')}${metric('普通书目',q.include_bibliography?c.bibliography:'不附')}
      </dl>
      <small>${labels}</small></div>
    ${warnings(v.warnings)}
    <details class="rdoc-files"><summary>ZIP 内容 · ${v.files.length} 个文件</summary>
      <p>可编辑的 DOCX、题录索引、说明及校验清单。软件署名单独列出。</p>
      <ul>${v.files.map(f=>`<li>${esc(f)}</li>`).join('')}</ul>
    </details>
    <article class="rdoc-paper"><small>正文摘要 · 实际分页以编辑器为准</small>
      <h3 id="rdoc-preview-title" tabindex="-1">${esc(v.title)}</h3>
      <details class="rdoc-jump"><summary>定位章节</summary>
        <div>${v.sections.map((s,i)=>btn('researchJump',esc(s.heading),'','text',`data-i="${i}"`)).join('')}</div>
      </details>
      ${v.sections.map(s=>`<section><h4 tabindex="-1">${esc(s.heading)}</h4>
        ${s.paragraphs.map(t=>`<p>${esc(t)}</p>`).join('')}</section>`).join('')}
    </article>`
}

function body(p,dirty) {
  return `<div id="rdoc-scroll">
      <div id="rdoc-settings">${setupHTML(p,dirty)}</div>
      <div id="rdoc-summary" tabindex="-1" aria-label="方案预览" role="region" hidden></div>
    </div>
    <div class="rdoc-footer">
      <div id="rdoc-status" role="status" aria-live="polite" aria-atomic="true"></div>
      <div class="rdoc-buttons">
        ${btn('close','取消','','outline','id="rdoc-close"')}
        ${btn('researchEdit','调整内容','edit','outline','id="rdoc-edit" hidden')}
        ${btn('researchPreview','本机预览','eye','primary','id="rdoc-preview"')}
        ${btn('researchDownload','下载方案 ZIP','download','primary','id="rdoc-download" hidden')}
      </div>
    </div>`
}

export function researchDoc({state,api,endpoint,dialog,downloadPath,dirty}) {
  let active
  const here=c=>c===active&&c.root.open&&c.root.isConnected
  const current=c=>here(c)&&state.step===4&&state.project===c.p&&snapshot(c.p)===c.anchor
  const options=c=>({
    plan_id:c.p.selected_plan_id,
    title:c.title.value.trim(),
    include_results:$('#rdoc-results',c.root).checked,
    include_references:$('#rdoc-references',c.root).checked,
    include_bibliography:$('#rdoc-bibliography',c.root).checked
  })
  const tell=(c,message,error=false)=>{
    c.status.classList.toggle('rdoc-error',error)
    c.status.textContent=message
  }
  function cancel(c) {
    clearTimeout(c.timer)
    c.pending?.abort()
    c.pending=null
    c.view=null
  }
  function controls(c) {
    const waiting=!!c.pending,review=!!c.view,q=options(c),n=amount(c.p,q)
    const issue=scopeProblem(c.p,q)
    c.settings.hidden=review
    c.summary.hidden=!review
    c.edit.hidden=c.download.hidden=!review
    c.preview.hidden=review
    c.preview.disabled=waiting||!!issue||!current(c)
    c.download.disabled=waiting||!review||!current(c)
    c.root.setAttribute('aria-busy',String(waiting))
    $('#rdoc-close',c.root).hidden=review
    $('#rdoc-length',c.root).textContent=Array.from(q.title).length+' / 80 字'
    $('#rdoc-count',c.root).textContent=`题录 ${n.references+n.bibliography} / ${limit} 条 · 只读已保存选集，不附未选候选。`
    return issue
  }
  function reset(c,message='',focus=false) {
    if(!here(c)) return
    cancel(c)
    c.summary.replaceChildren()
    const issue=controls(c)
    tell(c,message||issue||'仅在本机生成，不更改项目。',!!(message||issue))
    if(focus) {
      c.scroll.scrollTop=0
      c.title.focus({preventScroll:true})
    }
  }
  function open(trigger) {
    const p=state.project
    if(active||state.step!==4||!p||!selected(p)) return
    dialog('中文研究方案 · Word',body(p,dirty()),'rdoc-modal')
    const c=active={trigger,p,anchor:snapshot(p),root:$('dialog.rdoc-modal'),settings:$('#rdoc-settings'),
      summary:$('#rdoc-summary'),status:$('#rdoc-status'),scroll:$('#rdoc-scroll'),title:$('#rdoc-title'),
      edit:$('#rdoc-edit'),download:$('#rdoc-download'),preview:$('#rdoc-preview')}
    c.settings.oninput=()=>reset(c)
    // A very fast preview can replace the preview button under a double click.
    c.download.onclick=e=>{if(e.detail>1) e.stopPropagation()}
    c.title.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing&&!e.repeat&&!c.preview.disabled) {
        e.preventDefault()
        c.preview.click()
      }
    }
    reset(c)
  }
  function jump(button) {
    const c=active
    if(!c||!current(c)||!c.view||!c.summary.contains(button)) return
    const heading=c.summary.querySelectorAll('h4')[button.dataset.i]
    if(!heading) return
    $('.rdoc-jump',c.root).open=false
    heading.focus({preventScroll:true})
    heading.scrollIntoView({block:'start'})
  }
  function expired(c) {
    return c.view&&Date.now()>=c.view.until
  }
  async function send(button,download) {
    const c=active
    if(!c||!here(c)||c.pending||button!==(download?c.download:c.preview)||download!==!!c.view) return
    const q=options(c),start=Date.now()
    if(!current(c)) return reset(c,'当前项目或方案已变动，请关闭后重新打开。')
    if(scopeProblem(c.p,q)) return reset(c)
    if(download&&(expired(c)||JSON.stringify(q)!==c.view.key))
      return reset(c,'设置已改动或预览已过期，请重新预览。',true)
    const op=c.pending=new AbortController()
    controls(c)
    tell(c,download?'正在复核项目并生成 ZIP…':'正在核对方案与已保存的选择…')
    try {
      const response=download
        ?await api(endpoint('/research-doc/download'),{...q,preview_id:c.view.id},{attachment:'MolWeave-research-doc.zip'},op.signal)
        :await api(endpoint('/research-doc/preview'),q,false,op.signal)
      if(!here(c)||op!==c.pending) return
      if(!current(c)||JSON.stringify(options(c))!==JSON.stringify(q))
        return reset(c,'项目、方案或设置已变动，请重新打开核对。')
      if(download) {
        if(expired(c)||!response?.size) throw Error('未取得有效的方案文件。')
        const url=URL.createObjectURL(response)
        try {downloadPath(url,'MolWeave-research-doc.zip')}
        finally {setTimeout(()=>URL.revokeObjectURL(url),60000)}
        tell(c,'下载已发起。分享前请核对正文与题录。')
      } else {
        if(!previewMatches(response,c.p,q)) throw Error('预览与本页内容不符，请重新打开项目检查保存状态。')
        const until=start+response.expires_in*1000
        if(until<=Date.now()) throw Error('预览已过期。')
        c.view={key:JSON.stringify(q),id:response.preview_id,until}
        c.summary.innerHTML=summaryHTML(response,q)
        c.timer=setTimeout(()=>reset(c,'预览已过期，请重新预览。',true),until-Date.now())
        tell(c,'请核对分享范围。预览限时 '+response.expires_in/60+' 分钟，下载时重新检查。')
      }
      c.pending=null
      controls(c)
      if(!download) {
        c.scroll.scrollTop=0
        c.summary.focus({preventScroll:true})
      } else c.download.focus({preventScroll:true})
    } catch(e) {
      if(!here(c)||op!==c.pending) return
      const hint=e.httpStatus===403?'请重新打开本机工作台。':
        e.httpStatus===409?'请核对项目是否已变动，再重新预览。':
        e.httpStatus===422?'请检查标题长度，移除链接、路径和敏感内容。':
        download?'请重新预览后再试。':'请检查后重试。'
      reset(c,(e.message||'本次操作未完成。')+' '+hint,true)
    }
  }
  return {
    get trigger() {return active?.trigger},
    destroy() {if(active) cancel(active);active=null},
    actions:{researchOpen:open,researchJump:jump,researchEdit:button=>{if(active?.edit===button) reset(active,'',true)},
      researchPreview:b=>send(b,false),researchDownload:b=>send(b,true)}
  }
}
