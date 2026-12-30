// A single saved record, one disclosed Crossref request, no project writes.
// No search terms, matches or authorizations survive leaving this view.
import { $, $$, btn, esc, option, doiURL } from './ui.js'
import { issns, journalMatch } from './catalog.js'
import { normalizeISSN } from './issn.js'

const endpoint='https://api.crossref.org/works'
const columns='DOI,type,title,container-title,ISSN,issued,volume,issue,page,article-number'
// Keep the same resolver allow-list as reference cards. The service percent-
// encodes punctuation in the suffix, leaving slashes intact.
function resolver(doi) {
  return doiURL(doi)?'https://doi.org/'+doi.replace(/[^a-zA-Z0-9_.\/-]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase()):''
}
const statuses={same:'一致',different:'有别',missing:'缺项',partial:'仅部分'}
// The collapsed heading and the expanded comparison must describe the
// same candidate. Matching decisions and their reasons belong to the server.
function sameFields(r) {
  const printed=[r.title,r.journal,r.issns.join(' / '),r.date,r.volume,r.issue,r.pages,r.article_number]
  return Array.isArray(r.checks)&&r.checks.length===printed.length&&r.checks.every((c,i)=>
    c&&[c.label,c.original,c.candidate,c.note].every(text)&&Object.hasOwn(statuses,c.status)&&
    c.candidate===printed[i])
}
const ticket=s=>typeof s==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(s)
const text=s=>typeof s==='string'&&s.length<=4096&&!/[\p{Cc}\p{Cf}]/u.test(s)
const list=a=>Array.isArray(a)&&a.length<=64&&a.every(text)
const mismatch='回执与这条题录或本次请求不符，已清除结果。请重新预览。'

export function finderDefaults(r) {
  const pages=r.pages||r.page||''
  const first=/^([a-zA-Z]*[0-9]+)\s*[-–—－−]\s*[a-zA-Z]*[0-9]+$/.exec(pages)?.[1]
  return {title:r.title||'',issn:r.issn||r.issns?.[0]||'',year:String(r.year||r.date?.slice(0,4)||''),
    volume:r.volume||'',locator:r.article_number||first||pages}
}

export function finderQuery(mode,d) {
  if(mode==='title') {
    const title=d.title.trim().replace(/\s+/gu,' ')
    if(title.length>1000||[...title].length<2||[...title].length>500) throw Error('请填写 2–500 字的单个公开题名。')
    return {mode,title}
  }
  const issn=normalizeISSN(d.issn.trim()),year=d.year.trim(),volume=d.volume.trim(),locator=d.locator.trim()
  if(mode!=='index'||!issn) throw Error('请填写单个有效 ISSN，或从本机目录选刊号。')
  if(!/^[12]\d{3}$/.test(year)) throw Error('请核对四位出版年。')
  const value=/^[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*$/
  if(![volume,locator].every(s=>s.length<=32&&value.test(s))||/^\d+-\d+$/.test(locator))
    throw Error('请核对卷和首页或文章号，各限 32 位字母或数字，可含内部点或连字符。起止页只填首页。')
  return {mode,issn,year,volume,locator}
}

function bound(v,{query:q,reference_id}) {
  const p=v?.params
  const single=q.mode==='index'
  return v?.reference_id===reference_id&&v.provider==='Crossref'&&v.endpoint===endpoint&&
    Number.isSafeInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600&&
    p&&Object.keys(p).length===(single?4:3)&&p.rows==='5'&&p.select===columns&&
    p['query.bibliographic']===(single?[q.year,q.volume,q.locator].join(' '):q.title)&&
    (!single||p.filter==='issn:'+q.issn)
}
export const validFinderPreview=(v,b)=>Boolean(bound(v,b)&&ticket(v.preview_id))

export function validFinderResults(v,b) {
  if(!bound(v,b)||!ticket(v.result_id)||!Number.isInteger(v.returned)||v.returned<0||v.returned>5||
    !list(v.notes)||!Array.isArray(v.items)||!Array.isArray(v.skipped)||v.items.length+v.skipped.length!==v.returned) return false
  const seen=new Set()
  function position(row) {
    const pos=row?.position
    if(!Number.isInteger(pos)||pos<1||pos>v.returned||seen.has(pos)) return false
    seen.add(pos)
    return true
  }
  return v.skipped.every(r=>position(r)&&text(r.reason)&&r.reason)&&
    v.items.every((r,i)=>position(r)&&(!i||r.position>v.items[i-1].position)&&
      resolver(r.doi)&&r.url===resolver(r.doi)&&list(r.issns)&&
      (b.query.mode!=='index'||r.issns.includes(b.query.issn))&&
      [r.title,r.journal,r.date,r.volume,r.issue,r.pages,r.article_number,r.blocked_reason].every(text)&&
      typeof r.can_apply==='boolean'&&r.can_apply===!r.blocked_reason&&list(r.warnings)&&sameFields(r))
}

export function validFinderChoice(v,b) {
  return Boolean(v&&v.reference_id===b.reference_id&&v.position===b.position&&v.doi===b.doi&&doiURL(v.doi))
}

function imprint(r) {
  const date=r.date||r.year
  return esc([r.journal||'刊名待核',date?String(date)+(/^\d{4}$/.test(date)?' 年':''):'年份待核',
    r.volume&&'卷 '+r.volume,r.issue&&'期 '+r.issue,r.pages&&'页 '+r.pages,r.article_number&&'文章号 '+r.article_number,
    !r.pages&&!r.article_number&&'页码或文章号待核'].filter(Boolean).join(' · '))
}
function form(r) {
  const d=finderDefaults(r)
  const input=(k,label,attr='')=>`<label>${label}<input id="finder-${k}" value="${esc(d[k])}" autocomplete="off"
      spellcheck="false" ${attr}></label>`
  return `<div class="finder-source">
    <small>本机原题录 · DOI 为空</small><strong>${esc(r.title||'题名待补')}</strong>
    <small>${imprint(r)}${d.issn?' · ISSN '+esc(d.issn):''}</small>
  </div>
  <label>用哪些公开信息查找？<select id="finder-mode">
    <option value="title">题名 · 原文或另一语种</option>
    <option value="index">单刊 · ISSN 和年卷页或文章号</option>
  </select></label>
  <div id="finder-by-title">${input('title','公开题名')}
    <small>中文题名找不到时，可填原刊给出的外文题名，或改用单刊卷页。不会自动翻译。</small></div>
  <div id="finder-by-index" hidden>
    <div class="finder-fields">
      ${input('issn','单个 ISSN','placeholder="NNNN-NNNX"')}
      ${input('year','出版年','inputmode="numeric"')}
      ${input('volume','卷')}
      ${input('locator','首页或文章号')}
    </div>
    <small>请按原刊核对。页段只查起始页，原题录的完整页码保留。</small>
    <details id="finder-directory"><summary>从本机期刊目录选 ISSN</summary>
      <div class="line"><label>筛选目录<input id="finder-filter" autocomplete="off" placeholder="中英文刊名、刊号"></label>
      <label>点选刊号<select id="finder-catalog"></select></label></div>
      <small>仅填入检索栏，刊名和目录筛选词不外发。</small>
    </details>
  </div>
  <div class="row between wrap">
    <button class="text" type="button" id="finder-cancel">取消查找，返回校补</button>
    ${btn('finderPreview','本机预览','eye','outline','id="finder-preview"')}
  </div>
  <small id="finder-status" role="status" tabindex="-1"></small>
  <div id="finder-results" class="stack"></div>`
}

function permission(v) {
  const p=v.params
  return `<div class="request-preview">
    <strong tabindex="-1">仅发往 Crossref · 最多 5 条</strong>
    <code>GET ${endpoint}</code>
    <code>query.bibliographic = ${esc(p['query.bibliographic'])}</code>
    ${p.filter?`<code>filter = ${esc(p.filter)}</code>`:''}
    <code>rows = 5</code><code>select = ${esc(columns)}</code>
    <small>请先确认上述信息均可公开。不会发送作者、校补依据或项目资料。</small>
  </div>
  <label class="check"><input id="finder-consent" type="checkbox">我同意仅按以上字段向 Crossref 查询一次。</label>
  <div class="row end">${btn('finderRun','联网查找一次','globe','primary','id="finder-run" disabled')}</div>`
}

const notes=rows=>rows.map(s=>`<small class="finder-warning">${esc(s)}</small>`).join('')
export function finderResults(v) {
  const field=c=>`<tr><th scope="row">${esc(c.label)}<small class="${c.status==='same'?'':'finder-warning'}">${statuses[c.status]}</small></th>
      <td>${esc(c.original||'未提供')}</td><td>${esc(c.candidate||'未提供')}${c.note&&c.status!=='same'&&c.status!=='missing'?notes([c.note]):''}</td></tr>`
  const item=r=>`<details class="finder-hit" data-doi-position="${r.position}">
    <summary><span><b>第 ${r.position} 条 · ${esc(r.title||'题名待核')}</b>
      <small>${imprint(r)} · ISSN ${esc(r.issns.join(' / ')||'待核')}</small>
      <span>${esc(r.doi)}</span>${!r.can_apply?' · 不可带入':''}
      ${r.warnings.length?notes(r.warnings.slice(0,1)):''}</span></summary>
    <div class="stack">
      <a href="${esc(resolver(r.doi))}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">经 doi.org 打开原刊 ↗</a>
      <table><thead><tr><th scope="col">核对项</th><th scope="col">原题录</th><th scope="col">Crossref</th></tr></thead>
        <tbody>${r.checks.map(field).join('')}</tbody></table>
      ${r.warnings.length>1?`<div>${notes(r.warnings.slice(1))}</div>`:''}
      ${r.can_apply?`<label class="check"><input type="checkbox" id="finder-reviewed-${r.position}"><span>我已对照原刊核实 <b>${esc(r.doi)}</b>，只填入空白 DOI 栏，保留其他草稿字段。</span></label>
      <div class="row end">${btn('doiTake','仅带入 DOI 到校补草稿','next','primary',`data-i="${r.position}" disabled`)}</div>`:notes([r.blocked_reason])}
    </div>
  </details>`
  return `<div>
    <strong tabindex="-1">Crossref 返回 ${v.returned} 条 · 可能的 DOI ${v.items.length} 条</strong>
    <small>${v.items.length?'展开任一条与已保存题录对照。请回原刊核实同题论文、语言差异与缺项，不能凭排名或卷页认定。':'未找到可核对的 DOI。请改用原刊另一语种题名或核对 ISSN 和卷页后重新预览。'}</small>
    ${v.notes.length?`<details><summary>来源与判断范围</summary>${notes(v.notes)}</details>`:''}
    ${v.skipped.length?`<details><summary>未列为候选的 ${v.skipped.length} 条</summary>${v.skipped.map(s=>notes([`第 ${s.position} 条 · ${s.reason}`])).join('')}</details>`:''}
  </div>
  ${v.items.map(item).join('')}
  <small>核对仅用于普通书目。不会授予方法、SCIE、JCR JIF 或中科院分区资格。</small>`
}

export function doiFinder({state,ref,api,path,section,finish}) {
  const project=state.project
  const binding={plan_id:project.selected_plan_id,updated_at:project.updated_at,reference_id:ref.id}
  const root=document.createElement('section')
  root.id='doi-finder'
  root.className='stack'
  root.innerHTML=form(ref)
  section.before(root)
  const get=k=>$('#finder-'+k,root)
  const results=get('results'),status=get('status'),preview=get('preview'),mode=get('mode')
  const catalog=state.boot.cnjournals||[]
  let lease,controller,timer
  function localCatalog() {
    const rows=catalog.filter(j=>journalMatch(j,get('filter').value)).flatMap(j=>
      issns(j).filter(normalizeISSN).map(code=>option(code,j.name+' · '+code)))
    get('catalog').innerHTML=option('',rows.length?'选择刊号':'没有匹配的刊号','')+rows.join('')
  }
  get('directory').hidden=!catalog.length
  localCatalog()
  function query() {
    return finderQuery(mode.value,Object.fromEntries(['title','issn','year','volume','locator'].map(k=>[k,get(k).value])))
  }
  function sameTarget(body) {
    return root.isConnected&&project===state.project&&project.updated_at===binding.updated_at&&
      project.selected_plan_id===binding.plan_id&&ref.id===binding.reference_id&&!ref.doi&&
      !$('#book-editor [name=doi]',section).value&&JSON.stringify(query())===JSON.stringify(body.query)
  }
  function revoke(id) {
    if(ticket(id)) api(path+'revoke',{preview_id:id}).catch(()=>{})
  }
  function reset(message='',consume=false) {
    clearTimeout(timer)
    controller?.abort()
    controller=null
    if(!consume&&lease) revoke(lease.id)
    lease=null
    status.textContent=message
    results.replaceChildren()
    results.removeAttribute('aria-busy')
    preview.disabled=false
  }
  function destroy() {
    reset()
    root.remove()
  }
  function leave(doi) {
    destroy()
    finish(doi)
  }
  const expired='本次核对已过期。请重新预览后再授权。'
  async function request(kind,extra={}) {
    if(controller) return
    const prev=lease
    const local=kind==='preview'
    let task,received
    try {
      if(!local&&(!prev||prev.until<=Date.now()||!sameTarget(prev.body))) return reset(expired)
      reset('',!local)
      const body=local?{...binding,query:query()}:prev.body
      if(!sameTarget(body)) throw Error(mismatch)
      task=controller=new AbortController()
      // Leaving while Crossref is still answering must also revoke the server
      // ticket. Aborting fetch alone cannot retract an already sent request.
      if(!local) task.signal.addEventListener('abort',()=>revoke(prev.id),{once:true})
      status.textContent=local?'正在本机准备请求…':kind==='search'?'正在查询 Crossref，取消等待无法撤回已发出的请求。':'正在本机复核所选 DOI…'
      results.setAttribute('aria-busy','true')
      preview.disabled=true
      const started=Date.now()
      const v=await api(path+kind,{...body,...extra},false,task.signal)
      received=local?v?.preview_id:v?.result_id
      if(task.signal.aborted||!root.isConnected) return revoke(received)
      if(!sameTarget(body)) throw Error(mismatch)
      if(kind==='apply') {
        if(!validFinderChoice(v,{...body,...extra})) throw Error(mismatch)
        controller=null
        return leave(v.doi)
      }
      if(!(local?validFinderPreview(v,body):validFinderResults(v,body))) throw Error(mismatch)
      const until=started+1000*v.expires_in
      if(until<=Date.now()) throw Error(expired)
      lease={v,body,id:received,until}
      timer=setTimeout(()=>reset(expired),until-Date.now())
      status.textContent=''
      results.innerHTML=local?permission(v):finderResults(v)
      const focus=$('strong',results)
      focus.focus({preventScroll:true})
      focus.scrollIntoView({block:'start'})
    } catch(error) {
      if(task?.signal.aborted||!root.isConnected) return
      revoke(received)
      reset(error.message+(error.httpStatus?' 请核对后重新预览。':''))
      status.focus()
    } finally {
      if(task&&controller===task) {
        controller=null
        results.removeAttribute('aria-busy')
        preview.disabled=false
      }
    }
  }
  root.oninput=e=>{
    const el=e.target
    if(el===get('consent')) {
      get('run').disabled=!el.checked
      return
    }
    if(el.closest('.finder-hit')) {
      for(const box of $$('input',results)) {
        if(box!==el) box.checked=false
        $('[data-act=doiTake]',box.closest('.finder-hit')).disabled=!box.checked
      }
      return
    }
    if(el===get('filter')) {
      localCatalog()
      reset()
      return
    }
    if(el===get('catalog')) {
      if(!el.value) return reset()
      get('issn').value=el.value
      get('directory').open=false
      get('issn').focus()
    } else if(el===get('issn')) get('catalog').value=''
    reset(lease||controller?'查询已更改，请重新预览。':'')
    get('by-title').hidden=mode.value!=='title'
    get('by-index').hidden=mode.value!=='index'
  }
  root.onkeydown=e=>{
    if(e.key==='Enter'&&!e.isComposing&&e.target.matches('input:not([type=checkbox])')&&e.target!==get('filter')) {
      e.preventDefault()
      request('preview')
    }
  }
  root.onclick=e=>{
    const b=e.target.closest('button')
    if(!b||b.disabled) return
    e.stopPropagation()
    if(b===get('cancel')) return leave()
    if(b===preview) return request('preview')
    if(b===get('run')&&lease?.v.preview_id&&get('consent')?.checked)
      return request('search',{preview_id:lease.id,consent:true})
    const position=Number(b.dataset.i)
    const item=lease?.v.items?.find(row=>row.position===position)
    if(item?.can_apply&&b.dataset.act==='doiTake'&&get('reviewed-'+position)?.checked)
      return request('apply',{result_id:lease.id,position,doi:item.doi,reviewed:true})
  }
  mode.focus({preventScroll:true})
  root.closest('dialog').scrollTop=0
  return {destroy}
}
