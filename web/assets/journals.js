// One public journal name or an empty local catalog. No article terms,
// project text or previous credentials enter the journal lookup request.
import { $, btn, esc } from './ui.js'
import { normalizeISSN } from './issn.js'
import { alexMode, alexOption, alexPanel, alexConsent, clearAlex, consumeAlex, sendOnce, localRetry } from './openalex.js'

const endpointName='https://api.openalex.org/sources'
const fields='id,display_name,alternate_titles,abbreviated_title,type,issn,issn_l,host_organization_name,country_code,is_oa'
const mismatch='查刊结果与本次请求不一致，请重新核对。'
const expired='查刊预览已失效，请核对刊名后重新预览。'
const unique=a=>new Set(a).size===a.length
const int=n=>Number.isSafeInteger(n)&&n>=0
const exact=(x,keys)=>x&&typeof x==='object'&&!Array.isArray(x)&&Object.keys(x).length===keys.length&&keys.every(k=>Object.hasOwn(x,k))
const text=(s,max=512)=>typeof s==='string'&&s.length<=max&&!/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(s)
const notes=a=>Array.isArray(a)&&a.length<=64&&a.every(s=>text(s,1024)&&s.trim())
const serial=s=>typeof s==='string'&&normalizeISSN(s)===s
const slice=5,maxCodes=12
const label=s=>text(s)&&[...s].length<=200

export function journalName(raw,online=false) {
  if(!text(raw,512)||[...raw.trim()].length>120) throw Error('请填写不超过 120 个字符的刊名。')
  const name=raw.trim()
  if(/[/\\@<>#%={}`|$?*^~]/u.test(name.normalize('NFKC')))
    throw Error('只填公开刊名，请移除网址、路径、检索式或联系方式。')
  if(online&&(!name||/^(?:[ep]?issn\s*:?\s*)?\d{4}[-\s]?\d{3}[\dx]$/i.test(name)))
    throw Error('OpenAlex 查刊需要中英文刊名。已知 ISSN 可在本机查找或直接填入单刊条件。')
  return name
}
export function journalPreview(view,name,use) {
  const q=view?.queries?.[0]
  const params={filter:'type:journal',search:name,per_page:10,select:fields}
  if(!exact(view,['kind','name','sources','queries','warnings','preview_id','expires_in','openalex_sources','use_openalex_key'])||
    view.kind!=='journals'||!name||view.name!==name||!notes(view.warnings)||!Array.isArray(view.sources)||
    view.sources.length!==1||view.sources[0]!=='openalex'||!Array.isArray(view.queries)||view.queries.length!==1||
    !exact(q,['source','upstream','endpoint','url','params'])||q.source!=='openalex'||q.upstream!=='openalex'||
    q.endpoint!==endpointName||!exact(q.params,Object.keys(params))||typeof q.url!=='string'||!q.url.startsWith(endpointName+'?')||
    view.expires_in!==600||typeof view.preview_id!=='string'||!/^[a-zA-Z0-9_-]{32}$/.test(view.preview_id)) throw Error(mismatch)
  if(q.url!==endpointName+'?'+new URLSearchParams(params).toString()||
    !Object.entries(params).every(([k,v])=>q.params[k]===v)) throw Error(mismatch)
  return alexMode(view,['openalex'],use)
}
function validRow(j,local) {
  return exact(j,['id','display_name','aliases','matched_alias','issns','issn_l','publisher','country_code','is_oa','warnings'])&&
    text(j.id)&&(local?serial(j.id):/^S[1-9]\d{0,17}$/.test(j.id))&&label(j.display_name)&&j.display_name.trim()&&
    notes(j.aliases)&&j.aliases.length<=12&&j.aliases.every(label)&&label(j.matched_alias)&&(!j.matched_alias||j.aliases.includes(j.matched_alias))&&
    Array.isArray(j.issns)&&j.issns.length<=maxCodes&&j.issns.every(serial)&&unique(j.issns)&&
    (local?j.issns.includes(j.id)&&j.issn_l==='':j.issn_l===''||serial(j.issn_l))&&
    label(j.publisher)&&text(j.country_code,2)&&/^(?:[A-Z]{2})?$/.test(j.country_code)&&[null,true,false].includes(j.is_oa)&&notes(j.warnings)
}
export function validJournals(data,name,source) {
  const local=source==='local'
  return (local||source==='openalex'&&Boolean(name))&&
    Boolean(exact(data,['kind','source','name','total','received','skipped','rows','warnings']))&&
    data.kind==='journals'&&data.source===source&&data.name===name&&notes(data.warnings)&&
    int(data.received)&&data.received<=(local?64:10)&&int(data.skipped)&&
    (data.total===null&&!local||int(data.total)&&data.total>=data.received)&&
    Array.isArray(data.rows)&&data.rows.length+data.skipped===data.received&&
    data.rows.every(j=>validRow(j,local))&&unique(data.rows.map(j=>j.id))
}

const notesHTML=items=>items.map(note=>`<small>${esc(note)}</small>`).join('')
const form=()=>`<div class="row between wrap">
    <label for="journal-name">中英文刊名、别名或 ISSN</label>
    ${btn('journalsClose','收起','close','text')}
  </div>
  <input id="journal-name" type="text" spellcheck="false" autocomplete="off" aria-describedby="journals-note"
    placeholder="如 物理学报 或 Acta Physica Sinica">
  <small id="journals-note">按回车查本机目录，留空可浏览全部 64 刊。查目录外期刊，可另行授权 OpenAlex。只填公开刊名。</small>
  <div class="row wrap jf-controls">
    ${btn('journalsLocal','查本机目录','book','outline')}
    ${btn('journalsPreview','预览 OpenAlex 查刊','eye','outline')}
    ${btn('journalsStop','取消','','text','hidden')}
  </div>
  <div id="journals-status" role="status" tabindex="-1"></div>
  <div id="journals-content"></div>`
function confirmHTML(v,mode) {
  return `<div class="stack">
    <div class="request-preview" tabindex="-1">
      <div class="row between wrap"><strong>仅查刊名</strong><span class="badge">本机预览 · 未联网</span></div>
      <p>${esc(v.name)}</p>
      <small>api.openalex.org/sources · 期刊 · 最多 10 条。仅发送此刊名与固定参数，不发送文章检索词或体系。查找文章要另行确认。</small>
      <details><summary>完整请求与说明</summary><code>GET ${esc(v.queries[0].url)}</code>${notesHTML(v.warnings)}</details>
    </div>
    ${alexPanel(mode,[],'journalsMode')}
    <label class="check"><input id="journals-consent" type="checkbox" autocomplete="off" ${mode==='key'?'disabled':''}>
      同意本次向 OpenAlex 发送上方刊名，仅查一次期刊。</label>
    <div class="row end wrap">${btn('journalsCancel','撤销预览','','outline')}${btn('journalsLookup','联网查刊一次','globe','primary','disabled')}</div>
  </div>`
}
export function journalResults(d,page,original,partial=false) {
  const local=d.source==='local',from=page*slice,last=Math.ceil(d.rows.length/slice)
  const summary=local?'本机目录 · '+d.rows.length+' 刊':
    'OpenAlex · '+(d.total===null?'总数未知':'共匹配 '+d.total+' 条')+' · 本次收到 '+d.received+' 条'
  const rows=d.rows.slice(from,from+slice).map((j,i)=>{
    const alias=j.aliases.filter(a=>a!==j.matched_alias)
    const meta=[j.publisher,j.country_code&&'地区代码 '+j.country_code,j.is_oa===null?'':j.is_oa?'开放获取':'未标为开放获取'].filter(Boolean)
    return `<li>
      <strong>${esc(j.display_name)}</strong>
      ${j.matched_alias?'<small class="jf-alias">命中别名　'+esc(j.matched_alias)+'</small>':''}
      <small>${local?'本机目录 · 主刊号 ':'OpenAlex '}${esc(j.id)}${local?'':' · ISSN-L '+(j.issn_l||'未提供')}</small>
      ${meta.length?'<small>'+esc(meta.join(' · '))+'</small>':''}
      ${alias.length?`<details><summary>其他刊名与简称（${alias.length}）</summary><small>${esc(alias.join(' · '))}</small></details>`:''}
      ${j.warnings.length?`<small class="${local?'':'jf-caution'}">${esc(j.warnings.join(' '))}</small>`:''}
      <div class="row wrap">${j.issns.map((id,n)=>btn('journalsPick','带入 '+id,'','outline',
        `data-i="${(from+i)*maxCodes+n}" data-issn="${id}" aria-label="带入 ${id} · ${esc(j.display_name)}"`)).join('')||
        '<small>无有效 ISSN，无法带入。请核对期刊版本。</small>'}</div>
    </li>`
  }).join('')
  return `<div class="jf-results" tabindex="-1">
    <div class="row between wrap"><strong>${summary}${d.skipped?' · 跳过 '+d.skipped+' 条':''}</strong>
      ${last>1?`<div class="row jf-pages">
        ${btn('journalsPrev','上一页','back','text',page?'':'disabled')}
        <small>${page+1} / ${last}</small>${btn('journalsNext','下一页','next','text',page+1<last?'':'disabled')}</div>`:''}
    </div>
    ${d.warnings.length?`<details><summary>${d.skipped?'跳过原因与范围':'查刊范围与说明'}</summary>${notesHTML(d.warnings)}</details>`:''}
    ${rows?`<small>${d.rows.length>1?'核对刊名和版本，':''}请选择一个 ISSN。${local?'':'ISSN-L 仅供辨认。'}查刊不证明 SCIE 收录或分区。</small>
      <small>${original?'将替换原刊号 '+esc(original)+'。':''}带入后回到第 1 页，查文章需另行确认。${partial?'国内专查的日期待核选项不适用于单刊，带入时会清除。':''}</small>
      <ul>${rows}</ul>`:
      `<p>本次没有可显示的期刊。${local?'可尝试别名、刊号，或清空后浏览目录。':'可调整英文刊名重新预览，或返回本机目录。'} </p>`}
  </div>`
}

function focus(target) {
  if(!target?.isConnected) return
  target.focus({preventScroll:true})
  target.scrollIntoView({block:'nearest'})
}
function problem(e) {
  const msg=e?.message||'查刊未完成，请重新预览。'
  const date=msg.match(/最早于 (\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) UTC/)
  const next=date&&localRetry(date[1]+'T'+date[2]+'Z')
  return next?'OpenAlex 限流（429）。最早可重试时间 '+next+'。可查本机目录，不会自动重试。':msg
}

export function journalFinder({api,state,endpoint,discard,readDraft,apply}) {
  let active
  const trigger=()=>$('[data-act=journalsOpen]')
  const live=c=>c&&active===c&&c.box.isConnected&&state.step===4&&state.project===c.project&&
    c.project.selected_plan_id===c.plan
  const unchanged=(c,raw)=>live(c)&&c.name.value===raw&&c.draft===JSON.stringify(readDraft())
  function pending(c,request=null) {
    c.pending=request
    $('[data-act=journalsLocal]',c.box).disabled=Boolean(request)
    $('[data-act=journalsPreview]',c.box).disabled=Boolean(request)
    $('[data-act=journalsStop]',c.box).hidden=!request
    c.box.setAttribute('aria-busy',String(Boolean(request)))
  }
  function reset(c,message='') {
    clearTimeout(c.timer)
    c.ticket=null
    c.results=null
    c.pending?.abort()
    pending(c)
    clearAlex()
    c.content.replaceChildren()
    c.status.textContent=message
  }
  function destroy() {
    if(!active) return
    const c=active
    active=null
    reset(c)
    c.box.hidden=true
    c.box.replaceChildren()
    trigger()?.setAttribute('aria-expanded','false')
  }
  function close() {
    destroy()
    focus(trigger())
  }
  function open() {
    if(active) return close()
    discard()
    const box=$('#journal-finder')
    box.hidden=false
    box.innerHTML=form()
    trigger().setAttribute('aria-expanded','true')
    const c=active={project:state.project,plan:state.project.selected_plan_id,box,
      name:$('#journal-name'),status:$('#journals-status'),content:$('#journals-content'),draft:JSON.stringify(readDraft())}
    c.name.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing) {
        e.preventDefault()
        if(!c.pending&&!e.repeat&&live(c)) request('local')
      }
    }
    focus(c.name)
    box.scrollIntoView({block:'nearest'})
  }
  function show(c,page) {
    const result=c.results
    if(!result||!unchanged(c,result.raw)) return reset(c,expired)
    if(page<0||page*slice>=Math.max(1,result.data.rows.length)) return
    c.page=page
    const draft=readDraft()
    c.content.innerHTML=journalResults(result.data,page,draft.journal_issn,draft.include_partial_dates)
    const heading=$('.jf-results',c.box)
    focus(heading)
    heading.scrollIntoView({block:'start'})
  }
  async function request(kind,use=false) {
    const c=active
    if(!live(c)||c.pending) return
    const local=kind==='local',preview=kind==='preview',raw=c.name.value
    const started=Date.now()
    let name,body
    try {
      if(!unchanged(c,raw)) throw Error(expired)
      name=journalName(raw,!local)
      body={plan_id:c.plan,name}
      if(preview) Object.assign(body,alexOption(use))
      if(kind==='lookup') {
        const t=c.ticket
        if(!t||t.raw!==raw||t.until<=started||!$('#journals-consent')?.checked) throw Error(expired)
        Object.assign(body,{preview_id:t.id,consent:true},consumeAlex(t.mode))
      }
    } catch(e) {
      reset(c,problem(e))
      focus(c.name)
      return
    }
    reset(c,local?'正在查本机目录…':preview?'正在本机检查刊名…':'正在向 OpenAlex 查询期刊…')
    const op=new AbortController()
    pending(c,op)
    const current=()=>live(c)&&c.pending===op
    try {
      const send=payload=>api(endpoint('/journals/'+kind),payload,false,op.signal)
      const data=kind==='lookup'?await sendOnce(body,send):await send(body)
      if(!current()) return
      if(!unchanged(c,raw)) return reset(c,expired)
      c.status.textContent=''
      if(preview) {
        const mode=journalPreview(data,name,use)
        const until=started+600000
        if(until<=Date.now()) return reset(c,expired)
        const t=c.ticket={id:data.preview_id,until,raw,mode}
        c.content.innerHTML=confirmHTML(data,mode)
        c.timer=setTimeout(()=>{if(live(c)&&c.ticket===t) reset(c,expired)},until-Date.now())
        const target=use?$('#openalex-key'):$('.request-preview',c.box)
        focus(target)
        target.scrollIntoView({block:use?'center':'start'})
      } else {
        if(!validJournals(data,name,local?'local':'openalex')) throw Error(mismatch)
        c.results={data,raw}
        show(c,0)
      }
    } catch(e) {
      if(current()) {
        reset(c,e instanceof TypeError?mismatch:problem(e))
        focus(c.status)
      }
    } finally {
      if(current()) pending(c)
    }
  }
  function cancel() {
    const c=active
    if(!live(c)) return
    reset(c,c.pending?'已取消等待。已经发出的请求无法撤回，返回结果将丢弃。':'已撤销查刊预览。')
    focus(c.name)
  }
  function pick(i) {
    const c=active
    if(!live(c)||!c.results) return
    const {data,raw}=c.results
    const index=Math.floor(i/maxCodes),item=data.rows[index],code=item?.issns[i%maxCodes]
    if(!unchanged(c,raw)||!Number.isInteger(i)||Math.floor(index/slice)!==c.page||!serial(code)||
      $(`[data-act=journalsPick][data-i="${i}"]`,c.content)?.dataset.issn!==code) return reset(c,expired)
    destroy()
    apply(code,item)
  }
  function input(el) {
    const c=active
    if(!live(c)) return
    if(el===c.name) reset(c)
    else if(c.ticket) alexConsent(el,c.ticket.mode,'journals-consent','journalsLookup')
  }
  return {destroy,input,actions:{
    journalsOpen:open,journalsClose:close,journalsStop:cancel,journalsCancel:cancel,
    journalsLocal:()=>request('local'),journalsPreview:()=>request('preview'),
    journalsMode:()=>active?.ticket&&request('preview',active.ticket.mode!=='key'),
    journalsLookup:()=>request('lookup'),journalsPick:pick,
    journalsPrev:()=>live(active)&&show(active,active.page-1),journalsNext:()=>live(active)&&show(active,active.page+1)
  }}
}
