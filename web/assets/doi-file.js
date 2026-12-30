// Shared comparison rows for the two sources. The service decides what is
// comparable. The browser checks that each heading, row and choice agree.
import { $, $$, btn, doiURL, esc } from './ui.js'
import { decodeBibliography } from './library.js'
import { digest, sha } from './precision.js'

export const ticket=s=>typeof s==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(s)
export const text=s=>typeof s==='string'&&s.length<=4096&&!/[\p{Cc}\p{Cf}]/u.test(s)
export const list=a=>Array.isArray(a)&&a.length<=64&&a.every(text)
const statuses={same:'一致',different:'有别',missing:'缺项',partial:'仅部分'}
const labels=['题名','刊名','ISSN','出版日期','卷','期','页码','文章号','作者','DOI']
const formats={ris:'RIS',endnote:'EndNote（ENW）',bibtex:'BibTeX'}
const mismatch='回执与原题录、所选文件或位置不符。请重新对照。'
const expired='本次对照已过期，请重新对照并核实。'

// Use the workbench resolver allow-list. Never put a supplied URL in an href.
function resolver(doi) {
  return doiURL(doi)?'https://doi.org/'+doi.replace(/[^a-zA-Z0-9_.\/-]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase()):''
}

export function validCandidate(r,file=false) {
  if(!resolver(r?.doi)||r.url!==resolver(r.doi)||!list(r.issns)||!list(r.warnings)||
    ![r.title,r.journal,r.date,r.volume,r.issue,r.pages,r.article_number,r.blocked_reason].every(text)||
    typeof r.can_apply!=='boolean'||r.can_apply!==!r.blocked_reason) return false
  const printed=[r.title,r.journal,r.issns.join(' / '),r.date,r.volume,r.issue,r.pages,r.article_number]
  if(file) {
    if(Object.hasOwn(r,'reason')||r.doi!==r.doi.toLowerCase()||!Array.isArray(r.authors)||r.authors.length>100||!r.authors.every(text)||
      typeof r.requires_translation!=='boolean'||r.requires_translation&&!r.can_apply||
      r.checks?.[9]?.original!=='') return false
    const authors=r.authors.join(' / ')
    if(!text(authors)) return false
    printed.push(authors,r.doi)
  }
  return Array.isArray(r.checks)&&r.checks.length===printed.length&&r.checks.every((c,i)=>
    c&&text(c.label)&&(!file||c.label===labels[i])&&text(c.note)&&text(c.original)&&
    typeof c.status==='string'&&Object.hasOwn(statuses,c.status)&&c.candidate===printed[i])
}

export function imprint(r) {
  const date=r.date||r.year
  return esc([r.journal||'刊名待核',date?String(date)+(/^\d{4}$/.test(date)?' 年':''):'年份待核',
    r.volume&&'卷 '+r.volume,r.issue&&'期 '+r.issue,r.pages&&'页 '+r.pages,r.article_number&&'文章号 '+r.article_number,
    !r.pages&&!r.article_number&&'页码或文章号待核'].filter(Boolean).join(' · '))
}
export const notes=rows=>rows.map(s=>`<small class="finder-warning">${esc(s)}</small>`).join('')
const lines=r=>'第 '+r.start_line+(r.end_line===r.start_line?'':'–'+r.end_line)+' 行'
function field(c) {
  const status=c.label==='DOI'?'待核':statuses[c.status]
  return `<tr><th scope="row">${esc(c.label)}<small class="${c.status==='same'?'':'finder-warning'}">${status}</small></th>
    <td>${esc(c.original||'未提供')}</td><td>${esc(c.candidate||'未提供')}${c.note&&c.status!=='same'&&c.status!=='missing'?notes([c.note]):''}</td></tr>`
}
export function candidate(r,file=false) {
  const pos=r.position,translation=file&&r.requires_translation
  const warning=file&&r.blocked_reason?r.blocked_reason:r.warnings[0]
  const extra=r.warnings.filter(s=>s!==warning&&s!==r.blocked_reason)
  return `<details class="finder-hit" data-doi-position="${pos}">
    <summary><span><b>第 ${pos} 条 · ${esc(r.title||'题名待核')}</b>
      <small>${file?lines(r)+' · ':''}${imprint(r)} · ISSN ${esc(r.issns.join(' / ')||'待核')}</small>
      <span>${esc(r.doi)}</span>${!r.can_apply?' · 不可带入':translation?' · 需核对两种语言':''}
      ${warning?notes([warning]):''}</span></summary>
    <div class="stack">
      <a href="${esc(resolver(r.doi))}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">经 doi.org 打开原刊${file?'（需联网）':''} ↗</a>
      <table><thead><tr><th scope="col">核对项</th><th scope="col">原题录</th><th scope="col">${file?'对照题录':'Crossref'}</th></tr></thead>
        <tbody>${r.checks.map(field).join('')}</tbody></table>
      ${extra.length?`<div>${notes(extra)}</div>`:''}
      ${r.can_apply?`${translation?`<label class="check"><input type="checkbox" id="df-translation-${pos}"><span>我已对照原刊的两种语言版本，确认题名和署名指向同一篇文章。</span></label>`:''}
      <label class="check"><input type="checkbox" id="finder-reviewed-${pos}"><span>我已对照原刊核实 <b>${esc(r.doi)}</b>，只填入空白 DOI 栏，保留其他草稿字段。</span></label>
      <div class="row end">${btn(file?'doiFileTake':'doiTake','仅带入 DOI 到校补草稿','next','primary',`data-i="${pos}" disabled`)}</div>`:
      warning===r.blocked_reason?'':notes([r.blocked_reason])}
    </div>
  </details>`
}

// All positions, including skipped records, count toward the source limit.
export function validFilePreview(v,b) {
  if(!v||v.provider!=='local'||v.reference_id!==b.reference_id||
    !sha(v.source_sha256)||v.source_sha256!==b.source_sha256||typeof v.format!=='string'||!Object.hasOwn(formats,v.format)||
    b.format!=='auto'&&b.format!==v.format||!ticket(v.result_id)||
    !Number.isSafeInteger(v.expires_in)||v.expires_in<1||v.expires_in>600||
    !Number.isInteger(v.returned)||v.returned<0||v.returned>500||
    !Array.isArray(v.items)||!Array.isArray(v.skipped)||v.items.length+v.skipped.length!==v.returned||!list(v.notes)) return false
  const seen=new Set()
  function location(r,i,rows) {
    if(!Number.isInteger(r?.position)||r.position<1||r.position>v.returned||seen.has(r.position)||
      i&&r.position<=rows[i-1].position||!Number.isInteger(r.start_line)||!Number.isInteger(r.end_line)||
      r.start_line<1||r.end_line<r.start_line||r.end_line>b.lines) return false
    seen.add(r.position)
    return true
  }
  if(!v.items.every((r,i,a)=>location(r,i,a)&&validCandidate(r,true)&&
    r.checks.every((c,j)=>c.original===a[0].checks[j].original))) return false
  if(!v.skipped.every((r,i,a)=>location(r,i,a)&&!Object.hasOwn(r,'doi')&&
    !Object.hasOwn(r,'can_apply')&&text(r.reason)&&r.reason)) return false
  const rows=sourceOrder(v)
  return rows.every((r,i)=>!i||rows[i-1].end_line<=r.start_line)
}

const sourceOrder=v=>[...v.items,...v.skipped].sort((a,b)=>a.position-b.position)
const pageSize=8
export function filePage(v,only,page) {
  const all=only?v.items.filter(r=>r.can_apply):sourceOrder(v)
  const start=page*pageSize,rows=all.slice(start,start+pageSize)
  const nav=all.length>pageSize?`<div class="row wrap between df-pages">
    ${btn('dfPrev','上一页','back','outline','id="df-prev"'+(page?'':' disabled'))}
    <span>${page+1} / ${Math.ceil(all.length/pageSize)} 页</span>
    ${btn('dfNext','下一页','next','outline','id="df-next"'+(start+pageSize<all.length?'':' disabled'))}
  </div>`:''
  return nav+rows.map(r=>r.doi?candidate(r,true):
    `<div class="df-skipped"><b>第 ${r.position} 条 · ${lines(r)} · 跳过</b><small>${esc(r.reason.replace(/。{2,}/g,'。'))}</small></div>`).join('')
}
function overview(v) {
  const available=v.items.filter(r=>r.can_apply).length
  return `<strong id="df-summary" tabindex="-1">${formats[v.format]} · 共 ${v.returned} 条，${available} 条可核对后带入</strong>
    <small>不可带入 ${v.items.length-available} 条 · 跳过 ${v.skipped.length} 条。按本次文本原序和行号排列。</small>
    <small>${available?'展开逐项对照，核实原刊后只选一条。换页或筛选会清除当前勾选。':'请核对原刊的刊号、年卷期、首页或文章号。也可取消查找，回到校补页手填。'}</small>
    <details id="df-evidence"><summary>文本摘要与对照范围</summary>
      <small>解码后文本的 UTF-8 SHA-256</small><code>${v.source_sha256}</code>
      <small>只核对普通题录。题名相同或刊页相同均不能单独证明身份，也不提供方法、SCIE、JCR JIF 或中科院分区证据。</small>
      ${notes(v.notes)}
    </details>
    ${available&&available<v.returned?`<label class="check"><input type="checkbox" id="df-only">仅看可核对后带入的 ${available} 条</label>`:''}
    <div id="df-list" class="stack"></div>`
}

export function fileForm() {
  return `<section id="df-source" class="stack">
    <div class="line">
      <label>题录格式<select id="df-format">
        <option value="auto">自动识别</option><option value="ris">RIS</option>
        <option value="endnote">EndNote（ENW）</option><option value="bibtex">BibTeX</option>
      </select></label>
      <label>文件编码<select id="df-encoding"><option value="auto">自动识别</option>
        <option value="utf-8">UTF-8</option><option value="gb18030">GB18030</option>
        <option value="utf-16">UTF-16（带 BOM）</option>
      </select></label>
    </div>
    <input hidden type="file" id="df-file" accept=".ris,.enw,.bib,.txt,text/plain">
    <div class="row between wrap">
      ${btn('dfPick','选择题录文件','file','outline','id="df-pick"')}
      ${btn('dfClear','清空本次题录','reset','text','id="df-clear" disabled')}
    </div>
    <small id="df-info" role="status"></small>
    <label id="df-paste">或粘贴题录文本<textarea id="df-text" spellcheck="false" autocomplete="off" autocapitalize="off" rows="4" placeholder="保留原换行，可含多条题录。"></textarea></label>
    <small>仅选有权使用的公开题录，限 8 MB、200 万字符、500 条。点「本机对照」仅将文本交给当前本机服务，不传文件名、不联网、不保存。切换方式或离开时清除。</small>
  </section>`
}

// Only this instance owns the decoded text and local grant. Keep reads
// observable after navigation so a late preview can still be revoked.
export function fileFinder({root,results,status,api,path,binding,current,finish,revoke}) {
  const get=k=>$('#df-'+k,root)
  const source=get('source'),pick=get('pick'),clear=get('clear'),chooser=get('file')
  const paste=get('text'),info=get('info'),format=get('format'),encoding=get('encoding'),compare=get('compare')
  let chosen=null,decoded='',reading=false,epoch=0,lease,timer,page=0
  const value=()=>chosen?decoded:paste.value
  const live=n=>n===epoch&&source.isConnected
  const focus=el=>{el.focus({preventScroll:true});el.scrollIntoView({block:'nearest'})}
  function controls() {
    const typed=Boolean(paste.value)
    get('paste').hidden=Boolean(chosen)
    pick.disabled=encoding.disabled=typed
    clear.disabled=!chosen&&!typed&&!reading
    compare.disabled=reading||results.hasAttribute('aria-busy')||!value().trim()||value().length>2_000_000
  }
  function reset(message='') {
    ++epoch
    clearTimeout(timer)
    if(lease) revoke(lease.v.result_id)
    lease=null
    status.textContent=message
    results.removeAttribute('aria-busy')
    results.replaceChildren()
    controls()
  }
  function wipe() {
    paste.value=chooser.value=decoded=info.textContent=''
    chosen=null
    reading=false
    reset()
  }
  async function read(file) {
    reset()
    const n=epoch
    chosen=file
    decoded=''
    reading=true
    info.textContent='正在本机读取…'
    controls()
    try {
      if(!file.size||file.size>8_000_000) throw Error('请选择非空题录文件，最多 8 MB。')
      const bytes=new Uint8Array(await file.arrayBuffer())
      if(!live(n)) return
      const result=decodeBibliography(bytes,encoding.value)
      decoded=result.text
      info.textContent=`已选一份文件 · ${result.encoding.toUpperCase()} · ${decoded.length} 字符。可换文件，或清空后粘贴。`
    } catch(e) {
      if(!live(n)) return
      info.textContent=''
      status.textContent=e instanceof DOMException?'文件读取失败，请重新选择。':e.message
    } finally {
      if(live(n)) {
        reading=false
        controls()
        if(!decoded) focus(status)
      }
    }
  }
  function changed() {
    reset(lease||results.hasAttribute('aria-busy')?'本机题录已改变，请重新对照。':'')
    if(!chosen) info.textContent=paste.value.length>2_000_000?'超过 200 万字符，请分批对照。':
      paste.value?`已输入 ${paste.value.length} 字符。清空后可选文件。`:''
  }
  function showPage(index) {
    const v=lease.v
    page=index
    get('list').innerHTML=filePage(v,Boolean(get('only')?.checked),index)
    get('summary').focus({preventScroll:true})
    get('summary').scrollIntoView({block:'start'})
  }
  function fail(message) {
    reset(message)
    focus(status)
  }
  function busy(label) {
    status.textContent=label
    results.setAttribute('aria-busy','true')
    controls()
  }
  async function preview() {
    if(compare.disabled) return
    reset()
    const n=epoch,started=Date.now(),input=value(),kind=format.value
    if(!current()||!input.trim()||input.length>2_000_000) return fail(mismatch)
    busy('正在本机对照题录…')
    let v
    try {
      const sum=await digest(input)
      if(!live(n)) return
      if(!current()||value()!==input||format.value!==kind) return fail(mismatch)
      v=await api(path+'file-preview',{...binding,format:kind,text:input})
      if(!live(n)) return revoke(v?.result_id)
      let lines=1
      for(const _ of input.matchAll(/\r\n?|\n/g)) lines++
      const check={reference_id:binding.reference_id,source_sha256:sum,format:kind,lines}
      if(!current()||value()!==input||format.value!==kind||!validFilePreview(v,check)) throw Error(mismatch)
      const until=started+1000*v.expires_in
      if(until<=Date.now()) throw Error(expired)
      lease={v,until,kind,input}
      timer=setTimeout(()=>fail(expired),until-Date.now())
      results.removeAttribute('aria-busy')
      results.innerHTML=overview(v)
      status.textContent=''
      controls()
      showPage(0)
    } catch(e) {
      if(!live(n)) return
      revoke(v?.result_id)
      fail(e.message)
    }
  }
  const checked=item=>getReviewed(item.position)?.checked&&
    (!item.requires_translation||get('translation-'+item.position)?.checked)
  const getReviewed=pos=>$('#finder-reviewed-'+pos,results)
  async function take(button) {
    if(!lease||button.disabled) return
    const {v,until,input,kind}=lease
    const r=v.items.find(x=>x.position===Number(button.dataset.i))
    if(Date.now()>=until) return fail(expired)
    if(!current()||value()!==input||format.value!==kind||!r?.can_apply||!checked(r)) return fail(mismatch)
    const n=epoch
    busy('正在核对当前原题录、位置和 DOI…')
    results.replaceChildren()
    try {
      const ack=await api(path+'file-apply',{...binding,format:v.format,source_sha256:v.source_sha256,
        result_id:v.result_id,position:r.position,doi:r.doi,reviewed:true,translation_reviewed:r.requires_translation})
      if(!live(n)) return
      if(Date.now()>=until) return fail(expired)
      if(!current()||value()!==input||format.value!==kind||ack?.reference_id!==binding.reference_id||
        ack.position!==r.position||ack.doi!==r.doi) return fail(mismatch)
      lease=null
      finish(r.doi)
    } catch(e) {
      if(live(n)) fail(e.message)
    }
  }
  chooser.onchange=()=>{
    const file=chooser.files[0]
    chooser.value=''
    if(file&&!paste.value) read(file)
  }
  encoding.onchange=()=>chosen?read(chosen):changed()
  format.onchange=()=>reading&&chosen?read(chosen):changed()
  paste.oninput=changed
  function select(box) {
    if(!lease) return
    if(box===get('only')) return showPage(0)
    const hit=box.closest('.finder-hit')
    if(!hit) return
    for(const row of $$('.finder-hit',results)) {
      const action=$('[data-act=doiFileTake]',row)
      if(!action) continue
      if(row!==hit) for(const other of $$('input',row)) other.checked=false
      const item=lease.v.items.find(r=>r.position===Number(action.dataset.i))
      action.disabled=row!==hit||!item?.can_apply||!checked(item)
    }
  }
  function click(b) {
    if(b===pick) return chooser.click()
    if(b===clear) {wipe();pick.focus();return}
    if(b===compare) return preview()
    if(!lease) return
    if(b===get('prev')) return showPage(page-1)
    if(b===get('next')) return showPage(page+1)
    if(b.dataset.act==='doiFileTake') return take(b)
  }
  controls()
  return {select,click,destroy(){wipe();source.remove()}}
}
