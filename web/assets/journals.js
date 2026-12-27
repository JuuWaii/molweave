// One public journal name, one ISSN or the empty local catalog. No article terms,
// project text or previous credentials enter the journal lookup request.
import { $, btn, esc } from './ui.js'
import { catalogEntry, crossrefCode, crossrefRequest, crossrefRows, edition, journalEvidence, validSuggestion } from './journal-crossref.js'
import { favorites, favoritesHTML, validFavoriteOptions } from './journal-favorites.js'
import { normalizeISSN } from './issn.js'
import { alexMode, alexOption, alexPanel, alexConsent, clearAlex, consumeAlex, sendOnce, localRetry } from './openalex.js'

const endpointName='https://api.openalex.org/sources'
const fields='id,display_name,alternate_titles,abbreviated_title,type,issn,issn_l,host_organization_name,country_code,is_oa'
const sources={crossref:'Crossref',openalex:'OpenAlex',local:'本机目录'}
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
  if(!text(raw,512)||[...raw.trim()].length>120) throw Error('请填写不超过 120 个字符的刊名或一个 ISSN。')
  const name=raw.trim()
  if(/[/\\@<>#%={}`|$?*^~]/u.test(name.normalize('NFKC')))
    throw Error('只填公开刊名，请移除网址、路径、检索式或联系方式。')
  if(online&&(!name||/^(?:[ep]?issn\s*:?\s*)?\d{4}[-\s]?\d{3}[\dx]$/i.test(name)))
    throw Error('OpenAlex 查刊需要中英文刊名。可用单个 ISSN 查本机目录或预览 Crossref。')
  return name
}
export function journalPreview(view,name,use,source='openalex',catalog=[],seconds) {
  const cross=source==='crossref'
  const options=cross?['local_suggestion']:['openalex_sources','use_openalex_key']
  if(seconds!==undefined) {
    if(![10,30].includes(seconds)||view?.wait_seconds!==seconds||view.with_favorites!==true) throw Error(mismatch)
    options.push('wait_seconds','with_favorites')
  }
  const q=view?.queries?.[0]
  const params={filter:'type:journal',search:name,per_page:10,select:fields}
  if(!exact(view,['kind','name','sources','queries','warnings','preview_id','expires_in',...options])||
    view.kind!=='journals'||!name||view.name!==name||!notes(view.warnings)||!Array.isArray(view.sources)||
    view.sources.length!==1||view.sources[0]!==source||!Array.isArray(view.queries)||view.queries.length!==1||
    !exact(q,['source','upstream','endpoint','url','params'])||q.source!==source||q.upstream!==source||
    view.expires_in!==600||typeof view.preview_id!=='string'||!/^[a-zA-Z0-9_-]{32}$/.test(view.preview_id)) throw Error(mismatch)
  if(cross) {
    if(use||!crossrefRequest(q,name)||!validSuggestion(view.local_suggestion,name,catalog)) throw Error(mismatch)
    return null
  }
  if(source!=='openalex'||q.endpoint!==endpointName||!exact(q.params,Object.keys(params))||
    q.url!==endpointName+'?'+new URLSearchParams(params).toString()||
    !Object.entries(params).every(([k,v])=>q.params[k]===v)) throw Error(mismatch)
  return alexMode(view,['openalex'],use)
}
function validRow(j,local,cross) {
  const extra=cross?['issn_types','catalog_matches','match']:[]
  return exact(j,['id','display_name','aliases','matched_alias','issns','issn_l','publisher','country_code','is_oa','warnings',...extra])&&
    text(j.id)&&(cross||(local?serial(j.id):/^S[1-9]\d{0,17}$/.test(j.id)))&&label(j.display_name)&&j.display_name.trim()&&
    notes(j.aliases)&&j.aliases.length<=12&&j.aliases.every(label)&&label(j.matched_alias)&&(!j.matched_alias||j.aliases.includes(j.matched_alias))&&
    Array.isArray(j.issns)&&j.issns.length<=maxCodes&&j.issns.every(serial)&&unique(j.issns)&&
    (local?j.issns.includes(j.id)&&j.issn_l==='':j.issn_l===''||serial(j.issn_l))&&
    label(j.publisher)&&text(j.country_code,2)&&/^(?:[A-Z]{2})?$/.test(j.country_code)&&[null,true,false].includes(j.is_oa)&&notes(j.warnings)
}
export function validJournals(data,name,source,catalog=[],withFavorites=false) {
  const local=source==='local',cross=source==='crossref'
  const extra=cross?['local_suggestion']:[]
  if(withFavorites) extra.push('favorites')
  return (local||(cross||source==='openalex')&&Boolean(name))&&
    Boolean(exact(data,['kind','source','name','total','received','skipped','rows','warnings',...extra]))&&
    data.kind==='journals'&&data.source===source&&data.name===name&&notes(data.warnings)&&
    int(data.received)&&data.received<=(local?64:cross?8:10)&&int(data.skipped)&&
    (data.total===null&&!local||int(data.total)&&data.total>=data.received)&&
    Array.isArray(data.rows)&&data.rows.length+data.skipped===data.received&&
    data.rows.every(j=>validRow(j,local,cross))&&unique(data.rows.map(j=>j.id))&&
    (!cross||crossrefRows(data,catalog))&&(!withFavorites||validFavoriteOptions(data))
}

const notesHTML=items=>items.map(note=>`<small>${esc(note)}</small>`).join('')
const form=()=>`${favoritesHTML()}
  <label for="journal-name">中英文刊名、别名或 ISSN</label>
  <input id="journal-name" type="text" spellcheck="false" autocomplete="off" aria-describedby="journals-note"
    placeholder="如 物理学报 或 Acta Physica Sinica">
  <small id="journals-note">回车查本机目录，留空浏览 64 刊。仅填公开信息。Crossref 可查刊名或单个 ISSN，OpenAlex 只查刊名。联网前需确认。</small>
  <div class="jf-controls" role="group" aria-label="选择查刊来源">
    ${btn('journalsLocal','查本机目录','book','outline')}
    ${btn('journalsCrossref','预览 Crossref','eye','outline')}
    ${btn('journalsPreview','预览 OpenAlex','eye','outline')}
  </div>
  <label class="jf-wait">本次联网查刊
    <select id="journal-wait" autocomplete="off" aria-label="本次联网查刊等待时限">
      <option value="10" selected>通常 · 10 秒</option><option value="30">弱网 · 30 秒</option>
    </select>
    <small>预览前选择，不影响查文章</small>
  </label>
  <div id="journals-status" role="status" tabindex="-1"></div>
  ${btn('journalsStop','取消等待','','outline','hidden')}
  <div id="journals-suggestions"></div>
  <div id="journals-content"></div>`
function confirmHTML(v,mode) {
  const source=v.sources[0],cross=source==='crossref',code=cross&&crossrefCode(v.name)
  const what=code?'刊号':'刊名'
  const target=cross?'api.crossref.org/journals · 匿名 · '+(code?'按号核对一刊':'最多 8 条'):'api.openalex.org/sources · 最多 10 条'
  return `<div class="stack">
    <div class="request-preview" tabindex="-1">
      <div class="row between wrap"><strong>${sources[source]} · 仅查${what}</strong><span class="badge">本机预览 · 未联网</span></div>
      <p>${code?'ISSN '+code:esc(v.name)}</p>
      <small>${target} · 本次最多 ${v.wait_seconds} 秒。仅发送此${what}与固定参数，不发送文章检索词或体系。查文章需另行确认。</small>
      <details><summary>完整请求与说明</summary><code>GET ${esc(v.queries[0].url)}</code>
        <small>单次连接或读取最多 ${v.wait_seconds===30?30:8} 秒，受剩余总时限约束。不会自动重试。</small>
        ${notesHTML(v.warnings)}</details>
    </div>
    ${alexPanel(mode,[],'journalsMode')}
    <label class="check"><input id="journals-consent" type="checkbox" autocomplete="off" ${mode==='key'?'disabled':''}>
      同意向 ${sources[source]} 发送上方${what}，仅查一次期刊。</label>
    <div class="row end wrap">${btn('journalsCancel','撤销预览','','outline')}${btn('journalsLookup','联网查刊一次','globe','primary','disabled')}</div>
  </div>`
}
export function journalResults(d,page,original,partial=false,localTools=()=>'') {
  const local=d.source==='local',cross=d.source==='crossref',from=page*slice,last=Math.ceil(d.rows.length/slice)
  const summary=local?'本机目录 · '+d.rows.length+' 刊':
    sources[d.source]+' · '+(d.total===null?'总数未知':'上游共 '+d.total+' 条')+' · 本次收到 '+d.received+' 条'
  const pageRows=d.rows.slice(from,from+slice),canPick=pageRows.some(j=>j.issns.length)
  const rows=pageRows.map((j,i)=>{
    const alias=j.aliases.filter(a=>a!==j.matched_alias)
    const meta=[j.publisher,j.country_code&&'地区代码 '+j.country_code,j.is_oa===null?'':j.is_oa?'开放获取':'未标为开放获取'].filter(Boolean)
    const buttons=j.issns.map((id,n)=>{
      const version=cross?edition(j.issn_types[id]):''
      const pick=btn('journalsPick','带入 '+id+(version?`<small>${version}</small>`:''),'','outline',
        `data-i="${(from+i)*maxCodes+n}" data-issn="${id}" aria-label="带入 ${id} · ${esc(j.display_name)}${version?' · '+version:''} 到文章检索"`)
      return d.favorites?`<div class="jf-issue">${pick}<span class="jf-save" data-i="${(from+i)*maxCodes+n}"></span></div>`:pick
    })
    return `<li>
      ${cross?journalEvidence(j):`<strong>${esc(j.display_name)}</strong>
      ${j.matched_alias?'<small class="jf-alias">命中别名　'+esc(j.matched_alias)+'</small>':''}
      <small>${local?'本机目录 · 主刊号 ':'OpenAlex '}${esc(j.id)}${local?'':' · ISSN-L '+(j.issn_l||'未提供')}</small>
      ${meta.length?'<small>'+esc(meta.join(' · '))+'</small>':''}
      ${alias.length?`<details><summary>其他刊名与简称（${alias.length}）</summary><small>${esc(alias.join(' · '))}</small></details>`:''}`}
      ${j.warnings.length?`<small class="${local?'':'jf-caution'}">${esc(j.warnings.join(' '))}</small>`:''}
      <div class="row wrap${cross?' jf-versions':''}">${buttons.join('')||
        '<small>无有效 ISSN，无法带入。请核对期刊版本。</small>'}</div>
      ${local?localTools(j):''}
    </li>`
  }).join('')
  return `<div class="jf-results" tabindex="-1">
    <div class="row between wrap"><strong>${summary}${d.skipped?' · 跳过 '+d.skipped+' 条':''}</strong>
      ${last>1?`<div class="row jf-pages">
        ${btn('journalsPrev','上一页','back','text',page?'':'disabled')}
        <small>${page+1} / ${last}</small>${btn('journalsNext','下一页','next','text',page+1<last?'':'disabled')}</div>`:''}
    </div>
    ${d.warnings.length?`<details><summary>${d.skipped?'跳过原因与范围':'查刊范围与说明'}</summary>${notesHTML(d.warnings)}</details>`:''}
    ${rows?`<small>${canPick?'核对刊名和版本后，请选择一个 ISSN。':'本页没有可带入的 ISSN。'}${local||cross?'':'ISSN-L 仅供辨认。'}查刊不证明 SCIE 收录或分区。</small>
      ${canPick?`<small>${original?'将替换原刊号 '+esc(original)+'。':''}带入后回到第 1 页，查文章需另行确认。${d.favorites?'存常用仅保存到本机，不改检索条件。':''}${partial?'国内专查的日期待核选项不适用于单刊，带入时会清除。':''}</small>`:''}
      <ul>${rows}</ul>`:
      `<p>本次没有可显示的期刊。${local?'可尝试别名、刊号，或清空后浏览目录。':'不代表无此刊。可调整英文刊名重新预览，或返回本机目录。'} </p>`}
  </div>`
}

function focus(target) {
  if(!target?.isConnected) return
  target.focus({preventScroll:true})
  target.scrollIntoView({block:'nearest'})
}
function problem(e,source) {
  const msg=e?.message||'查刊未完成，请重新预览。'
  const date=msg.match(/最早于 (\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) UTC/)
  const next=date&&localRetry(date[1]+'T'+date[2]+'Z')
  if(!next&&!msg.includes('上游限流')) return msg
  const when=next?'最早可重试时间 '+next:'未提供可靠的重试时间，请稍后重新预览'
  return sources[source]+' 限流（429）。'+when+'。可查本机目录，不会自动重试或换源。'
}

export function journalFinder({api,state,endpoint,discard,readDraft,apply}) {
  let active
  const trigger=()=>$('[data-act=journalsOpen]')
  const live=c=>c&&active===c&&c.box.isConnected&&state.step===4&&state.project===c.project&&
    c.project.selected_plan_id===c.plan
  const unchanged=(c,raw)=>live(c)&&c.name.value===raw&&c.draft===JSON.stringify(readDraft())
  function pending(c,request=null) {
    c.pending=request
    for(const button of c.box.querySelectorAll('.jf-controls button,[data-act=journalsSaved]')) button.disabled=Boolean(request)
    $('[data-act=journalsStop]',c.box).hidden=!request
    c.box.setAttribute('aria-busy',String(Boolean(request)))
  }
  function reset(c,message='',wait=10) {
    clearTimeout(c.timer)
    c.wait.value=String(wait)
    const t=c.ticket
    c.ticket=null
    // A submitted ticket belongs to the server. Only revoke an unused
    // preview, against its original project, without a name or credentials.
    if(t) api(c.url+'cancel',{plan_id:c.plan,preview_id:t.id}).catch(()=>{})
    c.choices=[]
    c.suggestions.replaceChildren()
    const consent=$('#journals-consent',c.box)
    if(consent) consent.checked=false
    c.results=null
    c.pending?.abort()
    pending(c)
    clearAlex()
    c.content.replaceChildren()
    c.shelf.close()
    c.status.textContent=message
  }
  function destroy() {
    if(!active) return
    const c=active
    active=null
    c.shelf.destroy()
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
      url:endpoint('/journals/'),catalog:state.boot.cnjournals||[],suggestions:$('#journals-suggestions'),
      name:$('#journal-name'),wait:$('#journal-wait'),status:$('#journals-status'),content:$('#journals-content'),draft:JSON.stringify(readDraft())}
    c.shelf=favorites(c,{api,live,focus,choice})
    c.shelf.load()
    c.name.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing) {
        e.preventDefault()
        if(!c.pending&&!e.repeat&&live(c)) request('local')
      }
    }
    focus(c.name)
    box.scrollIntoView({block:'nearest'})
  }
  function fillButtons(c,entry) {
    return [entry.english_name,...entry.issns].filter(value=>value&&value!==c.name.value.trim()).map(value=>{
      const i=c.choices.push({value,raw:c.name.value})-1
      return btn('journalsFill','填入 '+esc(value),'','text',`data-i="${i}"`)
    }).join('')
  }
  function suggest(c,name) {
    c.choices=[]
    const entry=catalogEntry(name,c.catalog)
    const buttons=entry&&fillButtons(c,entry)
    c.suggestions.innerHTML=buttons?`<div class="jf-fill">
      <small>本机目录匹配《${esc(entry.name)}》 · 仅填入查刊框，不联网，不改文章检索</small>
      <div class="row wrap">${buttons}</div></div>`:''
    return entry
  }
  function fill(i) {
    const c=active
    if(!live(c)||c.pending) return
    const item=c.choices?.[i]
    if(!item||!unchanged(c,item.raw)) return reset(c,expired)
    reset(c,'已填写查刊框。可查本机目录，或选择来源重新预览。')
    c.name.value=item.value
    focus(c.name)
  }
  function show(c,page) {
    const result=c.results
    if(!result||!unchanged(c,result.raw)) return reset(c,expired)
    if(page<0||page*slice>=Math.max(1,result.data.rows.length)) return
    c.page=page
    const draft=readDraft()
    const exact=suggest(c,result.data.name)
    const localTools=j=>{
      const entry=c.catalog.find(v=>v.issn===j.id)
      if(!entry||entry===exact) return ''
      return `<details class="jf-fill"><summary>换用本机英文名或刊号 · 仅填查刊框</summary>
        <div class="row wrap">${fillButtons(c,entry)}</div></details>`
    }
    c.content.innerHTML=journalResults(result.data,page,draft.journal_issn,draft.include_partial_dates,localTools)
    c.shelf.saveButtons()
    const heading=$('.jf-results',c.box)
    focus(heading)
    const top=exact?c.suggestions:heading
    top.scrollIntoView({block:'start'})
  }
  async function request(kind,source='local',use=false) {
    const c=active
    if(!live(c)||c.pending) return
    const local=kind==='local',cross=source==='crossref',preview=kind==='preview',raw=c.name.value
    if(!local&&!['openalex','crossref'].includes(source)) return
    const started=Date.now()
    const seconds=local||preview&&c.ticket&&c.ticket.source!==source?10:Number(c.wait.value)
    let name,body
    try {
      if(![10,30].includes(seconds)) throw Error(expired)
      if(!unchanged(c,raw)) throw Error(expired)
      name=journalName(raw,source==='openalex')
      if(cross) crossrefCode(name)
      body={plan_id:c.plan,name,with_favorites:true}
      if(!local) body.wait_seconds=seconds
      if(preview&&!cross) Object.assign(body,alexOption(use))
      if(kind==='lookup') {
        const t=c.ticket
        if(!t||t.source!==source||t.seconds!==seconds||t.raw!==raw||t.until<=started||!$('#journals-consent',c.box)?.checked) throw Error(expired)
        if(cross&&($('#openalex-key',c.box)||t.mode!==null)) throw Error(expired)
        Object.assign(body,{preview_id:t.id,consent:true})
        if(!cross) Object.assign(body,consumeAlex(t.mode))
        c.ticket=null
      }
    } catch(e) {
      reset(c,problem(e,source))
      focus(c.name)
      return
    }
    reset(c,local?'正在查本机目录…':preview?'正在本机核对查刊条件…':`正在向 ${sources[source]} 查询期刊，最多等待 ${seconds} 秒…`,seconds)
    const op=new AbortController()
    pending(c,op)
    const current=()=>live(c)&&c.pending===op
    try {
      const send=payload=>api(c.url+(cross?'crossref/':'')+kind,payload,false,op.signal)
      const data=kind==='lookup'&&!cross?await sendOnce(body,send):await send(body)
      if(!current()) return
      if(!unchanged(c,raw)||Number(c.wait.value)!==seconds) return reset(c,expired)
      c.status.textContent=''
      if(preview) {
        const mode=journalPreview(data,name,use,source,c.catalog,seconds)
        const until=started+600000
        const t=c.ticket={id:data.preview_id,until,raw,mode,source,seconds}
        if(until<=Date.now()) return reset(c,expired)
        const entry=suggest(c,name)
        c.content.innerHTML=confirmHTML(data,mode)
        c.timer=setTimeout(()=>{if(live(c)&&c.ticket===t) reset(c,expired)},until-Date.now())
        const target=use?$('#openalex-key'):$('.request-preview',c.box)
        focus(target)
        const top=entry&&!use?c.suggestions:target
        top.scrollIntoView({block:use?'center':'start'})
      } else {
        if(!validJournals(data,name,source,c.catalog,true)) throw Error(mismatch)
        c.wait.value='10'
        const result=c.results={data,raw,until:started+data.favorites.expires_in*1000,used:new Set()}
        show(c,0)
        c.timer=setTimeout(()=>{if(live(c)&&c.results===result) c.shelf.saveButtons()},result.until-Date.now())
      }
    } catch(e) {
      if(current()) {
        reset(c,e instanceof TypeError?mismatch:problem(e,source))
        if(unchanged(c,raw)&&!local) suggest(c,name)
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
  function choice(c,i) {
    if(!live(c)||!c.results||!Number.isInteger(i)) return
    const {data,raw}=c.results
    const index=Math.floor(i/maxCodes),item=data.rows[index],code=item?.issns[i%maxCodes]
    if(unchanged(c,raw)&&Math.floor(index/slice)===c.page&&serial(code)&&
      $(`[data-act=journalsPick][data-i="${i}"]`,c.content)?.dataset.issn===code) return {item,code}
  }
  function pick(i) {
    const c=active,selected=choice(c,i)
    if(!selected) {if(c) reset(c,expired);return}
    const {item,code}=selected,{data}=c.results
    destroy()
    apply(code,item,data.source==='crossref'?'Crossref · '+edition(item.issn_types[code]):'')
  }
  function saved() {
    const c=active
    if(!live(c)||c.pending) return
    if(c.ticket) reset(c,'已撤销查刊预览。')
    c.shelf.toggle()
  }
  function reuse(i,verify=false) {
    const c=active
    if(!live(c)||c.pending||c.draft!==JSON.stringify(readDraft())) return
    const item=c.shelf.item(i)
    if(!item) return
    if(verify) {
      c.name.value=item.issn
      return request('preview','crossref')
    }
    destroy()
    apply(item.issn,item,'本机常用 · '+item.saved_on+' · '+sources[item.source]+' · '+edition(item.editions))
  }
  function input(el) {
    const c=active
    if(!live(c)) return
    if(el===c.name) reset(c,'',c.ticket||c.pending?10:Number(c.wait.value))
    else if(el===c.wait) {
      const note=c.pending?'已取消等待，迟到结果将丢弃。':c.ticket?'已撤销原预览，请按新时限重新预览。':''
      reset(c,note,Number(c.wait.value))
    }
    else if(c.ticket?.source==='crossref') {
      if(el.id==='journals-consent') $('[data-act=journalsLookup]',c.box).disabled=!el.checked
    } else if(c.ticket) alexConsent(el,c.ticket.mode,'journals-consent','journalsLookup')
  }
  return {destroy,input,actions:{
    journalsSaved:saved,journalsRefresh:()=>active?.shelf.load(),
    journalsSave:i=>active?.shelf.save(i),journalsUse:i=>reuse(i),journalsVerify:i=>reuse(i,true),
    journalsRemove:i=>active?.shelf.remove(i,'ask'),journalsKeep:i=>active?.shelf.remove(i,'cancel'),
    journalsDelete:i=>active?.shelf.remove(i,'delete'),journalsEarlier:()=>active?.shelf.turn(-1),journalsLater:()=>active?.shelf.turn(1),
    journalsOpen:open,journalsClose:close,journalsStop:cancel,journalsCancel:cancel,
    journalsLocal:()=>request('local'),journalsPreview:()=>request('preview','openalex'),
    journalsCrossref:()=>request('preview','crossref'),journalsFill:fill,
    journalsMode:()=>active?.ticket?.source==='openalex'&&request('preview','openalex',active.ticket.mode!=='key'),
    journalsLookup:()=>active?.ticket&&request('lookup',active.ticket.source),journalsPick:pick,
    journalsPrev:()=>live(active)&&show(active,active.page-1),journalsNext:()=>live(active)&&show(active,active.page+1)
  }}
}
