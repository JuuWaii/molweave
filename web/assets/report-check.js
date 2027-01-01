// Hold the report and optional site attachment only in this dialog. Never
// attach either ZIP or its checksum to any project or literature form.
import {$,esc,icon} from './ui.js'
import {sha} from './precision.js'
import {formats} from './model.js'
import {supportedFrom} from './releases.js'
import {siteMethods} from './site-methods.js'
import {receiveEntry,siteReceiver} from './site-receive.js'

const mib=1024*1024,maxBytes=256*mib,perPage=15
const versions=supportedFrom('0.76.0')
const kinds={local:'本机计算',imported:'外部导入',trajectory:'轨迹',other:'其他记录'}
const scopes={jcr:'JCR JIF',cas:'中科院大类'}
const books={references:'严格引用',bibliography:'普通书目',candidates:'待核候选'}
const invalid='未收到与所选 ZIP 对应的完整核对结果。请检查原包并重新核对。'
const count=n=>Number.isSafeInteger(n)&&n>=0
const plain=s=>typeof s==='string'&&s.length<=2048&&!/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(s)
const size=n=>n<mib?`${n.toLocaleString('zh-CN')} B`:`${(n/mib).toFixed(2)} MiB`
const safePath=s=>plain(s)&&!/[\\:]/.test(s)&&s.split('/').every(t=>t&&t!=='.'&&t!=='..')
const lines=items=>Array.isArray(items)&&items.every(plain)
const check=value=>{if(!value) throw Error(invalid)}
export const checksum=s=>s.trim().toLowerCase()

export function reportFileError(files) {
  const f=files?.[0]
  if(files?.length!==1||!f||!/\.zip$/i.test(f.name)||!count(f.size)||!f.size)
    return '请选择一份非空的机理谱完整报告 ZIP，保留 .zip 后缀，无需解压。'
  return f.size>maxBytes?'原包超过 256 MiB，请联系发件人核对报告范围。':''
}

// The service verifies the ZIP. Reconcile the reply with this operation and
// only offer paths that the returned inventory actually contains.
export function validateReport(v,{bytes,hash,expected,version}) {
  check(v&&v.version===version&&versions.includes(v.report_version)&&plain(v.created_at)&&
    v.bytes===bytes&&sha(hash)&&v.sha256===hash&&v.compared===Boolean(expected)&&(!expected||hash===expected)&&
    count(v.file_count)&&v.file_count<=8192&&v.checked_count===v.file_count-1&&
    count(v.expanded_bytes)&&v.expanded_bytes<=512*mib&&Array.isArray(v.files)&&v.files.length===v.file_count)
  const {counts:c,plan:p,ranking,results,systems,files}=v
  check(c&&['results','local_success','imported','figures','searches',...Object.keys(books)].every(k=>count(c[k]))&&
    p&&[p.id,p.title,p.method,p.basis].every(plain)&&typeof p.ready==='boolean'&&
    ranking&&Object.hasOwn(scopes,ranking.scheme)&&lines(ranking.ranks)&&
    v.csl_counts&&Object.keys(books).every(k=>count(v.csl_counts[k])&&v.csl_counts[k]<=c[k])&&
    lines(v.notes)&&lines(v.highlights))
  check(Array.isArray(systems)&&systems.length&&systems.every(s=>s&&plain(s.id)&&plain(s.format)&&
    (s.atoms===null||count(s.atoms))&&typeof s.periodic==='boolean')&&
    Array.isArray(results)&&results.length===c.results&&results.every((r,i)=>
      r&&r.index===i+1&&Object.hasOwn(kinds,r.kind)&&[r.system,r.source,r.status].every(plain))&&
    c.local_success<=results.filter(r=>r.kind==='local').length&&c.imported===results.filter(r=>r.kind==='imported').length)
  const paths=new Set()
  let total=0
  for(const f of files) {
    check(f&&safePath(f.path)&&!paths.has(f.path)&&plain(f.purpose)&&count(f.size)&&sha(f.sha256))
    paths.add(f.path)
    total+=f.size
  }
  check(total===v.expanded_bytes&&paths.has('SHA256SUMS')&&paths.has('manifest.json')&&
    Array.isArray(v.suggestions)&&v.suggestions.every(f=>f&&paths.has(f.path)&&plain(f.purpose))&&
    typeof v.receipt==='string'&&v.receipt.length<=65536&&v.receipt.includes(hash))
  return v
}

function picker() {
  return `<div id="report-check">
    <div id="report-intro">
      <p>先选机理谱完整报告，核对结果和题录。要复核位点或比较 PBE 与 PBE-D3？先核对其中一份含同批 CP2K 单点的完整报告。</p>
      <small>支持 0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 和 0.130.0「文献与导出 → 导出 ZIP」的原包。仅有单项结果、练习册或 Word 方案包时，请索取完整报告。</small>
    </div>
    <div class="row wrap report-pick">
      <label class="outline">${icon('archive')}<span id="report-label">选择报告 ZIP</span>
        <input id="report-zip" type="file" accept=".zip,application/zip" autocomplete="off" aria-describedby="report-source"></label>
      <span id="report-source" role="status">每次 1 份，最多 256 MiB</span>
      <button id="report-edit" type="button" class="text" hidden>修改摘要并重核</button>
      <button id="report-clear" type="button" class="text" hidden>清除</button>
    </div>
    <div id="report-options">
      <label for="report-expected">另行收到的整包 SHA-256 <span class="optional">可选</span></label>
      <input id="report-expected" type="text" autocomplete="off" autocapitalize="off" spellcheck="false"
        placeholder="64 位十六进制字符" aria-describedby="report-checksum-info">
      <small id="report-checksum-info">有独立渠道提供的摘要时可粘贴比对。留空只核对包内一致性。</small>
      <div class="report-confirm">
        <label class="check"><input id="report-consent" type="checkbox" autocomplete="off" disabled>
          我有权使用这份报告，同意本机服务在内存中核对这份 ZIP。</label>
        <small>展开最多 512 MiB、8,192 项。不解压到磁盘，不执行文件，不导入项目，不外发。</small>
        <button type="button" class="primary" id="report-run" disabled>开始核对</button>
        <button type="button" class="outline" id="report-cancel" hidden>取消等待</button>
      </div>
    </div>
    <div id="report-progress" role="status"></div>
    <div id="report-error" role="alert" tabindex="-1"></div>
    <div id="report-result"></div>
  </div>`
}

function coverage(v) {
  const {plan:p,counts:c,systems,results,ranking}=v
  const ranks=ranking.ranks.map(r=>ranking.scheme==='cas'&&/^\d+$/.test(r)?r+' 区':r)
  const methods=[p.method,p.basis].filter(Boolean).map(esc).join(' · ')
  return `<section class="report-block">
    <h3>${esc(p.title)}</h3>
    <p>${methods}${p.ready?'':` <span class="badge neutral">${c.results?'原方案未就绪':'仅规划'}</span>`}</p>
    <p class="report-metric">体系 ${systems.length}　常规结果 ${c.results}　其中本机成功 ${c.local_success}、外部导入 ${c.imported}　登记图 ${c.figures}</p>
    ${!c.results?'<small>常规结果列表为空。独立批次另列，方案和输入本身不能证明已执行计算。</small>':''}
    ${v.highlights.length?`<p class="report-extras">${v.highlights.map(esc).join(' · ')}</p>`:''}
    <details id="report-runs"><summary>核对结构与记录来源</summary>
      <ul>${systems.map(s=>`<li>${esc(s.id)} · ${esc(Object.hasOwn(formats,s.format)?formats[s.format]:s.format)} · ${s.atoms?`${s.atoms} 个原子 · ${s.periodic?'周期':'非周期'}`:'未列原子数'}</li>`).join('')}</ul>
      ${results.length?`<ol>${results.map(r=>`<li>${esc(kinds[r.kind])} · ${esc(r.source)}${r.system?' · '+esc(r.system):''} · ${esc(r.status)}</li>`).join('')}</ol>`:''}
      <small>“本机”指报告中的运行来源。计数按包中记录，单独批次和附图请结合文件清单核对。</small>
    </details>
  </section>
  <section class="report-block">
    <div class="row between wrap"><h3>文献与检索</h3><span>检索与导入记录 ${c.searches} 条</span></div>
    <div class="report-books">${Object.entries(books).map(([key,label])=>`<div>
      <span>${label}</span> <b>${c[key]}</b><small>${v.csl_counts[key]?`CSL-JSON ${v.csl_counts[key]} 条`:'无 CSL 条目'}</small></div>`).join('')}</div>
    <small>导出时筛选 · ${scopes[ranking.scheme]} ${esc(ranks.join(' / ')||'未列分区')}。JCR JIF 与中科院大类分开核对。</small>
    <small>三组可能重叠，不可相加。普通书目与候选不能替代严格引用或原文方法证据。</small>
    ${v.notes.length?`<details id="report-notes"><summary>缺口与复查建议（${v.notes.length}）</summary>
      <ul>${v.notes.map(n=>`<li>${esc(n)}</li>`).join('')}</ul></details>`:''}
  </section>`
}

export function reportSummary(v) {
  return `<div class="report-verdict">
      <div class="row wrap between">
        <h3 id="report-verdict" tabindex="-1" aria-describedby="report-independent report-scope">${icon('check')} 包内清单与校验值一致</h3>
        <strong id="report-independent" class="${v.compared?'match':'unchecked'}">${v.compared?'另行提供的 SHA-256 也一致':'未提供独立摘要'}</strong>
      </div>
      <p>完整报告 ${esc(v.report_version)} · ${v.file_count} 项 · 已核 ${v.checked_count} 项，SHA256SUMS 不自校验</p>
      <small id="report-scope">包内一致性不能证明发件人身份、报告真伪、授权、计算正确或论文符合条件。</small>
    </div>
    <div class="report-hash">
      <strong>整包 SHA-256</strong><code id="report-sha" tabindex="0">${esc(v.sha256)}</code>
      <button type="button" id="report-copy" class="text">复制摘要</button>
    </div>
    <small role="status" id="report-copy-status"></small>
    <small>导出时间 ${esc(v.created_at)} · 展开后 ${size(v.expanded_bytes)}</small>
    ${receiveEntry(v)}
    <div class="report-columns">${coverage(v)}</div>
    <div class="report-receipt">
      <small>回执含本次所读字节的摘要、计数和核对范围，不含原文件、路径或坐标。</small>
      <button type="button" id="report-save" class="outline">${icon('download',16)}下载回执 .txt</button>
      <small id="report-saved" role="status"></small>
    </div>
    ${v.suggestions.length?`<section class="report-first">
      <h3>建议先看</h3>
      <small>按相对路径在原包中查找。这里只定位清单，不打开或运行文件。</small>
      ${v.suggestions.map((s,i)=>`<div><span>${esc(s.purpose)}</span>
        <button data-report-find="${i}" type="button" class="text" title="在文件清单中定位"><bdi>${esc(s.path)}</bdi>${icon('search',15)}</button></div>`).join('')}
    </section>`:''}
    <details id="report-inventory">
      <summary>查看全部 ${v.file_count} 项文件与摘要</summary>
      <label>按文件名、目录或用途查找<input id="report-filter" type="search" autocomplete="off" spellcheck="false" placeholder="输入关键词"></label>
      <div class="row wrap between report-page"><span id="report-matches" role="status"></span>
        <div class="row"><button type="button" class="text" id="report-reset">全部文件</button>
          <button type="button" class="outline" id="report-prev">上一页</button>
          <button type="button" class="outline" id="report-next">下一页</button></div>
      </div>
      <div id="report-files"></div>
    </details>`
}

export function reportPage(files,query,page=0) {
  const term=query.trim(),q=term.toLowerCase()
  const rows=q?files.filter(f=>f.path.toLowerCase().includes(q)||f.purpose.toLowerCase().includes(q)):files
  // A recommendation can share a suffix with nested entries. Keep an exact
  // path at the front even if there are several pages of substring matches.
  if(q) {
    const exact=rows.findIndex(f=>f.path===term)
    if(exact>0) rows.unshift(...rows.splice(exact,1))
  }
  const pages=Math.ceil(rows.length/perPage),at=Math.max(0,Math.min(page,pages-1))
  return {
    count:rows.length,at,pages,
    html:rows.slice(at*perPage,(at+1)*perPage).map(f=>`<div>
      <bdi>${esc(f.path)}</bdi><small>${esc(f.purpose)} · ${f.size.toLocaleString('zh-CN')} B</small>
      <code>${esc(f.sha256)}</code>
    </div>`).join('')
  }
}

// Bind a successful reply to the actual selected bytes, not just a file name
// or size. Release the digest buffer before sending the File as a binary body.
export async function fileHash(file,signal) {
  const bytes=await new Promise((resolve,reject)=>{
    const reader=new FileReader()
    const abort=()=>reader.abort()
    signal.addEventListener('abort',abort,{once:true})
    reader.onloadend=()=>{
      signal.removeEventListener('abort',abort)
      if(!reader.result||reader.error) reject(Error())
      else resolve(reader.result)
    }
    reader.readAsArrayBuffer(file)
  })
  if(signal.aborted||file.size!==bytes.byteLength) throw Error()
  const hash=await crypto.subtle.digest('SHA-256',bytes)
  return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('')
}

async function request(file,expected,token,signal) {
  let response
  try {
    response=await fetch('/api/report/check',{method:'POST',signal,body:file,
      mode:'same-origin',credentials:'same-origin',redirect:'error',cache:'no-store',referrerPolicy:'same-origin',
      headers:{'Content-Type':'application/zip','X-MolWeave-Token':token,'X-MolWeave-Check':'confirm',
        ...(expected?{'X-MolWeave-SHA256':expected}:{})}})
  } catch {throw Error('未收到本机服务回应。请检查文件和服务后重新核对。')}
  const data=await response.json().catch(()=>null)
  if(!response.ok) {
    const message=data?.detail||data?.error
    if(plain(message)&&message&&message.length<=512&&[400,403,409,411,413,415,422].includes(response.status))
      throw Error(message)
    throw Error(`本机服务未能完成核对（HTTP ${response.status}）。请稍后重新核对。`)
  }
  return data
}

export function reportChecker({state,dialog,downloadPath}) {
  let active
  const live=c=>active===c&&c.root.isConnected&&c.modal.open&&state.boot===c.boot
  const get=(c,id)=>$('#report-'+id,c.root)
  function destroy() {
    if(!active) return
    active.site?.()
    active.op?.abort()
    active.file=active.view=null
    active.input.value=active.expected.value=''
    active.root.replaceChildren()
    active=null
  }
  function controls(c) {
    const loading=!!c.op,file=!!c.file,expected=checksum(c.expected.value)
    const failed=expected&&!sha(expected)
    c.expected.setAttribute('aria-invalid',String(!!failed))
    get(c,'checksum-info').textContent=failed?'请输入完整的 64 位十六进制摘要，只含数字和 A–F。':
      '有独立渠道提供的摘要时可粘贴比对。留空只核对包内一致性。'
    c.consent.disabled=loading||!file||!!failed
    c.run.disabled=c.consent.disabled||!c.consent.checked
    c.run.hidden=loading
    c.cancel.hidden=!loading
    get(c,'clear').hidden=!file&&!c.error.textContent&&!c.expected.value
    get(c,'edit').hidden=!c.view
    get(c,'options').hidden=get(c,'intro').hidden=!!c.view
    c.modal.classList.toggle('report-wide',!!c.view)
    get(c,'clear').textContent=c.site?'清除全部':'清除'
    get(c,'edit').textContent=c.site?'改报告摘要':'修改摘要并重核'
    get(c,'label').textContent=c.site?(c.panel.querySelector('#sm-zip')?'换第一份报告':'换完整报告'):file?'换一份 ZIP':'选择报告 ZIP'
    get(c,'source').textContent=file?'已选 1 份 · '+size(c.file.size):'每次 1 份，最多 256 MiB'
  }
  function reset(c,{remove=false,message='',error=''}={}) {
    c.site?.()
    c.site=null
    c.op?.abort()
    c.view=c.op=null
    c.panel.replaceChildren()
    c.consent.checked=false
    c.progress.textContent=message
    c.error.textContent=error
    if(remove) {
      c.file=null
      c.expected.value=c.input.value=''
    }
    c.modal.scrollTop=0
    controls(c)
  }
  function choose(c) {
    const file=c.input.files[0],error=reportFileError(c.input.files)
    const prior=c.file?'':c.expected.value
    // Clear the browser's file list as well, so reselecting the same path
    // dispatches a new change. The File lives only inside this dialog.
    reset(c,{remove:true,error})
    if(error) return
    c.file=file
    c.expected.value=prior
    controls(c)
  }
  async function verify(c) {
    if(c.op||c.view||!c.file||c.run.disabled||!c.consent.checked) return
    const file=c.file,input=c.expected.value,expected=checksum(input)
    if(expected&&!sha(expected)) return
    const op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op&&c.file===file&&c.expected.value===input
    c.progress.textContent='正在计算整包 SHA-256…'
    c.error.textContent=''
    controls(c)
    c.cancel.focus({preventScroll:true})
    let hash
    try {hash=await fileHash(file,op.signal)}
    catch {
      if(current()) reset(c,{remove:true,error:'不能读取所选 ZIP。请确认文件仍在原处、未更改，再重新选择。'})
      return
    }
    if(!current()) return
    c.progress.textContent='正在本机核对包内清单、逐项摘要和记录…'
    let data
    try {data=await request(file,expected,c.boot.token,op.signal)}
    catch(e) {
      if(current()) {
        reset(c,{error:e.message})
        c.error.focus({preventScroll:true})
      }
      return
    }
    if(!current()) return
    try {
      c.view=validateReport(data,{bytes:file.size,hash,expected,version:c.boot.version})
      c.panel.innerHTML=`<div id="report-overview">${reportSummary(c.view)}</div><section id="sr-work" hidden></section>`
      list(c,0)
    } catch {
      reset(c,{error:invalid})
      c.error.focus({preventScroll:true})
      return
    }
    c.op=null
    c.progress.textContent=''
    c.consent.checked=false
    controls(c)
    c.modal.scrollTop=0
    get(c,'verdict').focus({preventScroll:true})
  }
  function list(c,page) {
    const {at,pages,count,html}=reportPage(c.view.files,get(c,'filter').value,page)
    get(c,'files').innerHTML=html
    get(c,'matches').textContent=count?`${count} 项 · 第 ${at+1} / ${pages} 页`:'无匹配文件，请换关键词或查看全部文件。'
    get(c,'prev').disabled=!at
    get(c,'next').disabled=at+1>=pages
    c.page=at
  }
  function find(c,path) {
    get(c,'inventory').open=true
    const field=get(c,'filter')
    field.value=path
    list(c,0)
    field.focus({preventScroll:true})
    field.scrollIntoView({block:'center'})
  }
  async function copy(c) {
    const view=c.view,output=get(c,'copy-status')
    try {
      await navigator.clipboard.writeText(view.sha256)
      if(live(c)&&c.view===view) output.textContent='已复制整包 SHA-256。'
    } catch {
      if(!live(c)||c.view!==view) return
      const field=get(c,'sha'),range=document.createRange(),selection=window.getSelection()
      field.focus()
      range.selectNodeContents(field)
      selection.removeAllRanges()
      selection.addRange(range)
      output.textContent='浏览器未允许复制。已选中摘要，请按 Ctrl C 或 ⌘ C 复制。'
    }
  }
  function save(c) {
    let url
    try {
      url=URL.createObjectURL(new Blob([c.view.receipt],{type:'text/plain;charset=utf-8'}))
      downloadPath(url,'MolWeave-report-check.txt')
      get(c,'saved').textContent='已请求下载核对回执。'
    } catch {get(c,'saved').textContent='无法创建回执，请检查浏览器下载设置后重试。'}
    finally {if(url) setTimeout(()=>URL.revokeObjectURL(url),30000)}
  }
  function inspectSite(c,trigger) {
    if(c.site) return
    const methods=trigger.id==='sm-open'
    const root=$('#sr-work',c.panel),summary=get(c,'overview')
    summary.hidden=true
    root.hidden=false
    c.modal.scrollTop=0
    const back=()=>{
      c.site()
      c.site=null
      root.hidden=true
      summary.hidden=false
      controls(c)
      trigger.focus()
    }
    const ctx={root,report:c.view,file:c.file,token:c.boot.token,hashFile:fileHash,downloadPath,back}
    c.site=methods?siteMethods({...ctx,request,reportFileError,validateReport}):siteReceiver(ctx)
    controls(c)
  }
  function listen(c) {
    c.input.addEventListener('cancel',()=>{
      if(live(c)&&c.file) reset(c,{remove:true,message:'已取消选择，原核对结果已清除。'})
    })
    c.root.oninput=e=>{
      e.stopPropagation()
      if(!live(c)) return
      if(e.target===c.expected) reset(c)
      else if(c.view&&e.target.id==='report-filter') list(c,0)
    }
    c.root.onchange=e=>{
      e.stopPropagation()
      if(!live(c)) return
      if(e.target===c.input) choose(c)
      if(e.target===c.consent) {
        if(c.consent.checked) controls(c)
        else reset(c)
      }
    }
    c.root.onclick=e=>{
      const b=e.target.closest('button')
      if(!b||b.disabled||!live(c)) return
      e.stopPropagation()
      if(b===c.run) return verify(c)
      if(b===c.cancel) {
        reset(c,{message:'已取消等待，本机可能仍在处理。后续回复将被忽略，重新核对需再次确认。'})
        return c.consent.focus()
      }
      if(b.id==='report-clear') {
        reset(c,{remove:true,message:'已清除本次选择与核对结果。'})
        return c.input.focus()
      }
      if(!c.view) return
      if(b.id==='sr-open'||b.id==='sm-open') return inspectSite(c,b)
      if(b.id==='report-edit') {
        reset(c)
        return c.expected.focus()
      }
      if(b.dataset.reportFind!==undefined) return find(c,c.view.suggestions[Number(b.dataset.reportFind)].path)
      if(b.id==='report-reset') return find(c,'')
      if(b.id==='report-copy') return copy(c)
      if(b.id==='report-save') return save(c)
      if(b.id==='report-prev'||b.id==='report-next') {
        list(c,c.page+(b.id==='report-next'?1:-1))
        if(b.disabled) get(c,c.page?'prev':'next').focus()
      }
    }
  }
  function open(trigger) {
    if(!trigger?.isConnected||!state.boot||active||document.querySelector('dialog[open]')) return
    dialog('核对报告 ZIP',picker(),'report-check-modal')
    const root=$('#report-check'),c=active={root,modal:root.closest('dialog'),boot:state.boot,trigger}
    c.input=get(c,'zip')
    for(const id of ['expected','progress','consent','run','cancel','error']) c[id]=get(c,id)
    c.panel=get(c,'result')
    listen(c)
    controls(c)
    c.input.focus({preventScroll:true})
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
