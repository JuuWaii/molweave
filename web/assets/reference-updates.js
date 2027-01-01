// Publication notices are directional. The server decides status and groups
// events. This view only checks the request binding and displays its evidence.
import { traceDoi, validDoiPreview } from './discovery.js'
import { validDate } from './domestic-dates.js'
import { list, text, ticket } from './doi-file.js'
import { libraryChanged } from './library.js'
import { esc, icon } from './ui.js'

const filename='MW-reference-updates.zip'
const expired='本次复查已过期。输入仍在，请重新预览后再授权。'
const mismatch='回执与本次复查不符，已清除。请核对输入后重新预览。'
const statuses=['retraction','concern','correction','notice','conflict','unknown','none','unavailable','mismatch','missing']
const sources={publisher:'出版方', 'retraction-watch':'Retraction Watch', unknown:'来源未明'}
const message=s=>text(s)&&!/(?:https?|javascript|file|data):/i.test(s)
const messages=a=>list(a)&&a.every(message)
const canonical=d=>message(d)&&Boolean(d&&traceDoi(d)===d)
const lifetime=v=>Number.isInteger(v?.expires_in)&&v.expires_in>0&&v.expires_in<=600
const dateStamp=s=>text(s)&&validDate(s.slice(0,10))&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(s)&&Number.isFinite(Date.parse(s))
const lines=value=>value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean)

export function addSaved(value,saved) {
  const {dois,total,duplicates,missing}=saved
  if(!Array.isArray(dois)||!dois.every(canonical)||new Set(dois).size!==dois.length||
    !Number.isSafeInteger(total)||!Number.isSafeInteger(duplicates)||duplicates<0||
    !Array.isArray(missing)||!missing.every(i=>Number.isInteger(i)&&i>=1&&i<=total)||
    new Set(missing).size!==missing.length||dois.length+missing.length+duplicates!==total) throw Error(mismatch)
  const existing=new Set(lines(value).map(traceDoi))
  const add=dois.filter(doi=>!existing.has(doi))
  const note=total?`已保存 ${total} 条，新增 ${add.length} 项。${duplicates?'书目内重复 '+duplicates+' 条。':''}${dois.length>add.length?'输入中已有 '+(dois.length-add.length)+' 项。':''}${missing.length?'缺少可用 DOI 的书目序号为 '+missing.join('、')+'。':''}`:
    '还没有保存的普通书目。可直接输入 DOI，或回到一般文库勾选并保存。'
  return {value:value+(add.length&&value&&!value.endsWith('\n')?'\n':'')+add.join('\n'),note}
}

export function validUpdatePreview(v,input) {
  const expected=[...new Set(input.map(traceDoi))]
  return lifetime(v)&&ticket(v.preview_id)&&messages(v.warnings)&&validDoiPreview(v)&&
    input.length<=8&&expected.length===v.dois.length&&expected.every((d,i)=>d&&d===v.dois[i])
}

function validEvent(e) {
  return ['updated-by','update-to'].includes(e?.direction)&&
    ['retraction','withdrawal','concern','correction','other'].includes(e.kind)&&message(e.label)&&
    (e.doi===''||canonical(e.doi))&&Array.isArray(e.evidence)&&e.evidence.length>0&&
    e.evidence.every(x=>Object.hasOwn(sources,x?.source)&&text(x.date)&&(!x.date||
      validDate(x.date+({4:'-01-01',7:'-01',10:''}[x.date.length]))))
}
export function validUpdateResults(v,dois) {
  const r=v?.result
  return lifetime(v)&&ticket(v.result_id)&&dateStamp(r?.checked_at)&&messages(r.warnings)&&
    Array.isArray(r.rows)&&r.rows.length===dois.length&&r.rows.every((row,i)=>
      row?.doi===dois[i]&&statuses.includes(row.status)&&message(row.label)&&message(row.advice)&&
      (dateStamp(row.checked_at)||row.checked_at===''&&row.status==='unavailable')&&messages(row.notes)&&
      Array.isArray(row.events)&&row.events.every(validEvent))
}

function form(dirty) {
  return `<section id="reference-updates" class="stack">
    <p>引用前，查一查原文有无撤稿、关切或更正通知。只读复查，不改变勾选、题录或分区。</p>
    <div class="row between wrap">
      <label for="ru-dois">公开 DOI · 每行一项</label>
      <button type="button" id="ru-selected" class="outline">${icon('plus')}带入已保存普通书目</button>
    </div>
    ${dirty?'<small class="ru-note">本页有未保存的勾选，带入时只读已保存的普通书目。手填内容和勾选草稿均保留。</small>':''}
    <textarea id="ru-dois" rows="4" spellcheck="false" autocorrect="off" autocapitalize="none" autocomplete="off"
      placeholder="可粘贴 DOI 或 doi.org 链接" aria-describedby="ru-count ru-saved"></textarea>
    <small id="ru-saved" role="status"></small>
    <div class="row between wrap">
      <small id="ru-count" aria-live="polite"></small>
      <div class="row wrap">
        <button type="button" id="ru-clear" class="text">清空</button>
        <button type="button" id="ru-preview" class="primary">${icon('eye')}本机预览</button>
      </div>
    </div>
    <div class="row wrap" id="ru-feedback">
      <span id="ru-status" role="status" tabindex="-1"></span>
      <button type="button" class="outline" id="ru-stop" hidden>取消等待</button>
    </div>
    <div id="ru-output"></div>
  </section>`
}

function preview(v,count) {
  return `<section class="stack" id="ru-request">
    <h3 tabindex="-1">将向 Crossref 发送 ${v.dois.length} 项${count>v.dois.length?' · 已合并 '+(count-v.dois.length)+' 项重复 DOI':''}</h3>
    <ol>${v.queries.map(q=>`<li><code>${esc(q.query)}</code></li>`).join('')}</ol>
    <p>联网后 Crossref 可获知您的 IP 地址和关注的 DOI。</p>
    ${v.warnings.map(w=>`<small>${esc(w)}</small>`).join('')}
    <label class="check"><input id="ru-consent" type="checkbox" autocomplete="off">我同意逐项将上述公开 DOI 发给 Crossref。</label>
    <div class="row end wrap"><button type="button" class="outline" id="ru-back">返回修改</button>
      <button type="button" id="ru-check" class="primary" disabled>${icon('globe')}联网复查一次</button></div>
  </section>`
}

function eventRow(event) {
  const original=event.direction==='updated-by'
  const evidence=event.evidence.map(e=>{
    const precision={4:'仅年',7:'到月',10:'到日'}[e.date.length]
    return `<li>${sources[e.source]} · ${e.date?esc(e.date)+'（'+precision+'）':'日期未提供'}</li>`
  }).join('')
  return `<div class="ru-event">
    <strong>${original?'原文收到通知':'本条是通知'} · ${esc(event.label)}</strong>
    <small>${original?'通知 DOI':'被更新的原文 DOI'}　${esc(event.doi||'未提供')}</small>
    <ul>${evidence}</ul></div>`
}

export function updatesView(r) {
  const attention=r.rows.filter(x=>x.status!=='none').length
  const priority=r.rows.flatMap((x,i)=>['retraction','concern','conflict'].includes(x.status)?
    [`第 ${i+1} 项 · ${esc(x.label)}`]:[])
  return `<section id="ru-result" class="stack">
    <h3 tabindex="-1">本批 ${r.rows.length} 项 · ${attention} 项有提示或待核</h3>
    ${priority.length?`<strong class="ru-note">优先核对${priority.join('，')}。</strong>`:''}
    <small>Crossref · 未见更新不保证文献有效。请核回原刊，不据此判断方法采用、SCIE、JCR JIF 或中科院分区。</small>
    <div class="row wrap between">
      <button type="button" class="outline" id="ru-edit">返回修改</button>
      <button type="button" id="ru-download" class="primary">${icon('download')}下载复查清单 ZIP</button>
    </div>
    <small id="ru-export" role="status">含 DOI、时间和更新依据（HTML / JSON）。只在本机生成，可下载一次。</small>
    ${r.rows.map((row,i)=>`<article class="ru-row" data-status="${esc(row.status)}">
      <div class="row between wrap">
        <h3>${i+1}. ${esc(row.doi)}</h3>
        <strong class="badge ${row.status==='none'?'neutral':'amber'}">${esc(row.label)}</strong>
      </div>
      <p>${esc(row.advice)}</p>
      ${row.events.map(eventRow).join('')}
      ${row.notes.map(note=>`<small class="ru-note">${esc(note)}</small>`).join('')}
      <small>${row.checked_at?'查询时间 · '+esc(new Date(row.checked_at).toISOString().slice(0,19).replace('T',' '))+' UTC':'本项未发送'}</small>
    </article>`).join('')}
    ${r.warnings.map(w=>`<small>${esc(w)}</small>`).join('')}
  </section>`
}

export async function checkZip(response) {
  const error='复查清单不完整或摘要不符，请重新复查。'
  const hash=response.headers.get('X-MolWeave-Zip-SHA256')
  const size=Number(response.headers.get('Content-Length'))
  if(!Number.isSafeInteger(size)||size<22||size>2*1024**2||!/^[a-f0-9]{64}$/.test(hash)) throw Error(error)
  const blob=await response.blob()
  if(blob.size!==size||new DataView(await blob.slice(0,4).arrayBuffer()).getUint32(0)!==0x504b0304) throw Error(error)
  const bytes=await crypto.subtle.digest('SHA-256',await blob.arrayBuffer())
  if(Array.from(new Uint8Array(bytes),n=>n.toString(16).padStart(2,'0')).join('')!==hash) throw Error(error)
  return blob
}

export function referenceUpdates({state,api,endpoint,dialog,downloadPath}) {
  let trigger,dispose
  function destroy() {dispose?.();dispose=trigger=null}
  function open(button) {
    const p=state.project,s=state.search
    const scope={plan_id:p.selected_plan_id,updated_at:p.updated_at}
    const path=endpoint('/reference-updates/')
    dialog('复查文献更新',form(libraryChanged(p,s.library)),'ru-modal')
    trigger=button
    const root=document.getElementById('reference-updates')
    const get=id=>root.querySelector('#ru-'+id)
    const input=get('dois'),output=get('output'),status=get('status'),saved=get('saved')
    let pending,lease,expiry,timeout
    const current=()=>root.isConnected&&state.project===p&&state.search===s&&
      p.selected_plan_id===scope.plan_id&&p.updated_at===scope.updated_at
    function revoke(id) {
      if(ticket(id)) api(path+'revoke',{preview_id:id}).catch(()=>{})
    }
    function sync() {
      const n=lines(input.value).length
      get('count').textContent=`已填 ${n} 行 · 每次 1–8 行${n>8?'，请分批，未截断':''}`
      get('count').classList.toggle('ru-note',n>8)
      get('preview').disabled=!!pending||!!lease||!n||n>8
      get('selected').disabled=!!pending
      get('stop').hidden=!pending
    }
    function reset(message='') {
      clearTimeout(timeout)
      clearTimeout(expiry)
      if(lease) revoke(lease.id)
      lease=pending=null
      output.replaceChildren()
      status.textContent=message
      sync()
    }
    dispose=()=>{reset();input.value=saved.textContent=''}
    function fail(message) {
      reset(message)
      status.focus()
    }
    function edit() {
      reset()
      input.focus()
    }
    function display(kind,data,task) {
      const local=kind==='preview'
      const until=task.start+1000*data.expires_in
      const active=lease={id:local?data.preview_id:data.result_id,value:task.value,until,dois:data.dois}
      if(Date.now()>=until) return fail(expired)
      expiry=setTimeout(()=>fail(expired),until-Date.now())
      output.innerHTML=local?preview(data,lines(task.value).length):updatesView(data.result)
      if(local) {
        const consent=get('consent'),check=get('check')
        consent.onchange=()=>{check.disabled=!consent.checked}
        get('back').onclick=edit
        check.onclick=()=>{if(lease===active&&consent.checked) request('check')}
      } else {
        get('edit').onclick=edit
        get('download').onclick=()=>{if(lease===active) request('download')}
      }
      const heading=output.querySelector('h3')
      heading.focus({preventScroll:true})
      heading.scrollIntoView({block:'start'})
    }
    async function request(kind) {
      if(pending) return
      const previous=lease,value=input.value,dois=lines(value)
      if(!current()) return fail('方案或项目已变更，请关闭后重新打开。')
      if(kind==='check'||kind==='download') {
        if(!previous?.id||previous.until<=Date.now()||value!==previous.value) return fail(expired)
      } else reset()
      let body=scope
      if(kind==='preview') {
        if(!dois.length||dois.length>8) return
        const bad=dois.findIndex(d=>!traceDoi(d))
        if(bad>=0) return fail(`第 ${bad+1} 项无法识别。请只填 DOI 或 doi.org 链接，每行一项。`)
        body={...scope,dois}
      } else if(kind==='check') {
        body={...scope,dois,preview_id:previous.id,consent:true}
        output.replaceChildren()
      } else if(kind==='download') {
        body={...scope,result_id:previous.id,confirmed:true}
        get('download').disabled=true
      }
      const task=pending={kind,value,start:Date.now()}
      status.textContent={selected:'正在读取本机已保存的普通书目…',preview:'正在本机核对 DOI…',
        check:'正在逐项查询 Crossref。取消等待无法撤回已发出的请求。',download:'正在本机生成清单…'}[kind]
      sync()
      if(kind==='check'||kind==='download') get('stop').focus()
      timeout=setTimeout(()=>fail('等待超时。请检查本机服务，稍后重新预览。'),60000)
      let received
      try {
        // Drain late replies to retire their exact tickets. Cancellation revokes
        // the active permission immediately and detaches the pending request.
        const data=await api(path+kind,body,kind==='download'?{attachment:filename,checkZip}:false)
        received=kind==='preview'?data?.preview_id:kind==='check'?data?.result_id:null
        if(pending!==task) return revoke(received)
        if(!current()||value!==input.value) throw Error(mismatch)
        if((kind==='check'||kind==='download')&&Date.now()>=previous.until) throw Error(expired)
        clearTimeout(timeout)
        status.textContent=''
        if(kind==='selected') {
          const addition=addSaved(value,data)
          input.value=addition.value
          saved.textContent=addition.note
          input.focus()
        } else if(kind==='download') {
          const url=URL.createObjectURL(data)
          lease.id=null
          try {downloadPath(url,filename)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
          get('export').textContent='已生成 '+filename+'。本次下载许可已用完。'
          get('edit').focus()
        } else {
          if(!(kind==='preview'?validUpdatePreview(data,dois):validUpdateResults(data,previous.dois))) throw Error(mismatch)
          clearTimeout(expiry)
          display(kind,data,task)
        }
        pending=null
        sync()
      } catch(error) {
        revoke(received)
        if(pending!==task||!root.isConnected) return
        fail(error.message+(error.httpStatus===409?' 请核对其他窗口的修改，必要时重新打开项目。':''))
      }
    }
    input.oninput=()=>{saved.textContent='';reset()}
    get('selected').onclick=()=>request('selected')
    get('preview').onclick=()=>request('preview')
    get('clear').onclick=()=>{input.value=saved.textContent='';edit()}
    get('stop').onclick=()=>{
      reset(pending?.kind==='check'?'已取消等待。已发出的外部请求无法撤回。':'已取消本机操作。')
      input.focus()
    }
    sync()
    input.focus()
  }
  return {open,destroy,get trigger(){return trigger}}
}
