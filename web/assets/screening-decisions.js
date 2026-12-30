// Private decisions for one verified summary. A no-DOI occurrence has
// its own row. Never identify an item by page, title or library selection.
import { $, $$, btn, esc, option } from './ui.js'
import { libraryEntry } from './screening-library.js'

const states={unread:'未处理',review:'待核',keep:'拟保留',exclude:'排除'}
const reasons={'':'未选理由',method:'方法或基组相关',system:'体系不同',metadata:'缺题录资料',fulltext:'需原文核对',goal:'目标不符',other:'其他'}
const filename='MolWeave-Screening.zip'
const hash=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x)
function check(ok) {if(!ok) throw Error('无法核对本机筛读结果。')}
const known=(dict,key)=>typeof key==='string'&&Object.hasOwn(dict,key)
function allowed(status,reason) {
  return known(states,status)&&known(reasons,reason)&&
    (status!=='unread'||!reason)&&(status!=='exclude'||!!reason)
}
export {states as decisionStates,reasons as decisionReasons,allowed as allowedDecision}
function base(d) {
  return {plan_id:d.plan_id,updated_at:d.updated_at,return_ids:d.return_ids,summary_sha256:d.summary_sha256}
}
export function verifiedScreening(d,v,previous,change) {
  check(v?.project_id===d.project_id&&v.plan_id===d.plan_id&&v.updated_at===d.updated_at&&
    v.summary_sha256===d.summary_sha256&&Array.isArray(v.return_ids)&&v.return_ids.length===d.return_ids.length&&
    v.return_ids.every((id,i)=>id===d.return_ids[i])&&hash(v.revision)&&
    typeof v.preview_id==='string'&&/^[\w-]{32}$/.test(v.preview_id)&&v.preview_id!==d.preview_id&&
    Number.isSafeInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600&&
    Array.isArray(v.entries)&&v.entries.length===d.rows.length&&v.entries.length>0)
  if(previous) {
    check(v.preview_id!==previous.preview_id&&v.revision!==previous.revision&&
      (change.confirm_clear===true||previous.entries[change.row_number-1]?.row_key===change.row_key))
  }
  const counts={unread:0,review:0,keep:0,exclude:0},keys=new Set()
  for(const [i,e] of v.entries.entries()) {
    check(e?.row_number===i+1&&Object.keys(e).length===4&&hash(e.row_key)&&!keys.has(e.row_key)&&allowed(e.status,e.reason))
    if(previous) {
      const old=previous.entries[i],expected=change.confirm_clear?{status:'unread',reason:''}:
        change.row_number===i+1?change:old
      check(e.row_key===old.row_key&&e.status===expected.status&&e.reason===expected.reason)
    }
    keys.add(e.row_key)
    counts[e.status]++
  }
  check(Object.keys(v.counts).length===4&&Object.keys(counts).every(k=>v.counts[k]===counts[k]))
  return v
}
export function screeningFilter(rows,screen) {
  if(!screen?.view||screen.filter==='all') return rows
  return rows.filter(r=>screen.view.entries[r.i].status===screen.filter)
}
export function nextScreeningRow(rows,screen,after) {
  const pending=screen.filter==='all'?screeningFilter(rows,{...screen,filter:'unread'}):rows
  return pending.find(r=>r.i>after)??pending[0]
}
function focus(el,block='nearest') {
  el.focus({preventScroll:true})
  el.scrollIntoView({block})
}
function statusText({status,reason}) {
  return states[status]+(reason?' · '+reasons[reason]:'')
}
function panel(c,s) {
  const d=c.data,v=s.view,marked=v.entries.length-v.counts.unread
  const plan=c.project.plans.find(p=>p.id===c.plan)
  const numbers=d.rounds.map(r=>'#'+r.history_number).join('、')
  return `<div class="row between wrap"><strong id="sd-head" tabindex="-1">本机筛读 · 剩余 ${v.counts.unread} / ${v.entries.length} 条</strong>
      ${btn('sdClose','收起筛读','','text')}</div>
    <small>${esc([plan?.method,plan?.basis].filter(Boolean).join(' / '))}　${numbers}</small>
    <div class="sr-controls">
      <div class="row wrap" role="group" aria-label="按本机筛读状态筛选">
      ${Object.entries({all:'全部状态',...states}).map(([k,label])=>btn('sdFilter',label+' '+(k==='all'?v.entries.length:v.counts[k]),'','outline',
        `data-status="${k}" aria-pressed="${k===s.filter}"`)).join('')}</div>
      ${btn('sdNext','下一条未处理','next','text',v.counts.unread?'':'disabled')}
    </div>
    <small>只在本机单独保存。重选相同轮次可续读，增减轮次另计。同一 DOI 共用标记，无 DOI 逐次处理。</small>
    <small>标记不改变书目勾选，不证明方法适用、SCIE、JCR JIF 或中科院分区。EndNote 仍需另选普通书目。</small>
    ${libraryEntry(v.counts.keep)}
    ${marked?`<div class="row between wrap sd-manage">
      <details id="sd-export"><summary>单独下载筛读 ZIP · 含我的决定</summary>
        <p>全部 ${v.entries.length} 条（含未处理），不受当前筛选影响。CSV 与 JSON 含公开检索条件、题录、来源位置和本机状态及理由。分享前请核对。</p>
        <div class="row wrap"><label class="check"><input type="checkbox" id="sd-consent">确认导出全部条目和我的筛读决定</label>
        ${btn('sdDownload','下载筛读 ZIP','download','primary','disabled')}</div>
      </details>
      ${btn('sdClear','清空本批','','text')}</div>`:''}
    <div id="sd-progress" role="status" tabindex="-1"></div>`
}
function choices(i,e) {
  return `<span class="sd-status" data-saved="${e.status}" tabindex="-1" aria-describedby="ss-title-${i}">${statusText(e)}</span>
    <div class="row wrap">${['review','keep','exclude'].map(k=>btn('sdSet',states[k],'','outline',
      `data-status="${k}" aria-pressed="${k===e.status}" aria-describedby="ss-title-${i}"`)).join('')}
    ${e.status!=='unread'?btn('sdReset','恢复未处理','','text',`aria-describedby="ss-title-${i}"`):''}</div>`
}
export function decisionRow(s,i) {
  return s?.view?`<div class="sd-row" data-sd-row="${i}" role="group" aria-label="汇总行 ${i+1} 的本机筛读">${choices(i,s.view.entries[i])}</div>`:''
}
function editor(i,e,status) {
  const reset=status==='unread',reason=status===e.status?e.reason:''
  const controls=reset?`<b>恢复为未处理并移除此条理由？</b>${btn('sdConfirmReset','确认恢复','','outline')}`:
    `<label>标记为<select id="sd-status">${['review','keep','exclude'].map(k=>option(k,states[k],status)).join('')}</select></label>
    <label>理由<select id="sd-reason" aria-describedby="sd-hint">${Object.entries(reasons).map(([k,label])=>option(k,label,reason)).join('')}</select></label>
    <small id="sd-hint">排除须选理由</small>
    <div class="row wrap">${btn('sdSave','保存本条','','outline')}${btn('sdContinue','保存并继续','next','primary')}</div>`
  return `<small>汇总行 ${i+1} · 原标记　${statusText(e)}</small>
    <div class="row wrap">${controls}${btn('sdCancel','取消','','text')}</div>
    <small role="status" class="sd-feedback">${reset?'':'保存并继续会在当前筛选内找下一条。选「全部状态」时只找未处理。'}</small>`
}
function failure(e,write) {
  const quota=e.httpStatus===409&&e.message?.includes('最多保存 64 批')
  const hint=quota?'每个项目最多保存 64 批、共 12,000 条决定。请先单独下载备份，再清空不用的批次。':{
    409:'筛读已过期或记录有变化。请重新打开筛读核对，必要时重新汇总或重开项目。',
    413:'超出本机容量限制，请改选较少轮次后再试。',
    422:'无法核对本批筛读。请重新汇总后再试。',
    503:'本机筛读数据暂不可用。请检查本机存储，保留原件后再试。'
  }[e.httpStatus]||'未能核对本机筛读，请重新打开筛读。'
  return (write?'本次保存未确认，重新读取后以本机记录为准。':'')+hint+' 公开汇总仍可查看。'
}

// Disable only controls that were enabled. This preserves manual book
// selections and the separate confirmations on the two download buttons.
function lock(c,except) {
  const held=$$('button:enabled,input:enabled,select:enabled',c.root).filter(el=>!except?.contains(el))
  for(const el of held) el.disabled=true
  return ()=>{for(const el of held) el.disabled=false}
}

export function screeningController({current,valid,api,endpoint,downloadPath,draw,visible,pageSize}) {
  const getRow=i=>$(`[data-sd-row="${i}"]`)
  const blocked=c=>!!(c?.screen?.op||c?.screen?.edit)
  function reset(c) {
    const s=c.screen
    if(!s) return
    c.screen=null
    s.op?.abort()
    s.unlock?.()
    if(s.view) api(s.path+'/revoke',{preview_id:s.view.preview_id}).catch(()=>{})
  }
  function finish(c,note='',error=false) {
    reset(c)
    const box=$('#sd-panel'),open=$('[data-act=sdOpen]')
    open.textContent='继续筛读'
    open.setAttribute('aria-expanded','false')
    box.hidden=!note
    box.innerHTML=note?`<p role="${error?'alert':'status'}" tabindex="-1">${esc(note)}</p>${btn('sdOpen','重新打开筛读','','outline')}`:''
    draw(c)
    focus(note?$('p',box):open)
  }
  function show(c,s) {
    $('[data-act=sdOpen]').textContent='回到筛读'
    $('#sd-panel').innerHTML=panel(c,s)
    draw(c)
  }
  function findNext(c,s,after) {
    const rows=visible(c),start=after??((rows[c.page*pageSize]?.i??0)-1)
    const target=nextScreeningRow(rows,s,start)
    if(!target) return false
    c.page=Math.floor(rows.indexOf(target)/pageSize)
    draw(c)
    s.cursor=target.i
    focus($('.sd-status',getRow(target.i)),'center')
    return true
  }
  function renderSaved(c,s,task,edit) {
    show(c,s)
    const msg=$('#sd-progress')
    if(task==='open'||task==='clear') {
      if(task==='clear') msg.textContent='本批已恢复为未处理。'
      focus($('#sd-head'),'start')
      return
    }
    const index=edit.i,note=`汇总行 ${index+1} 已保存为${states[s.view.entries[index].status]}。`
    msg.textContent=note
    s.cursor=index
    if(!edit.advance&&getRow(index)) {
      focus($('.sd-status',getRow(index)))
    } else if(!findNext(c,s,index)) {
      msg.textContent+=s.filter==='all'?'当前筛选没有未处理项。':'当前筛选已无匹配项。'
      focus(msg)
    }
  }
  function cancel(c,s) {
    const {i,status}=s.edit
    s.unlock()
    s.unlock=s.edit=null
    if(i===undefined) {
      $('#sd-progress').replaceChildren()
      focus($('[data-act=sdClear]'))
    } else {
      const row=getRow(i)
      $('[data-act=sdOpen]').textContent='回到筛读'
      row.innerHTML=choices(i,s.view.entries[i])
      focus($(status==='unread'?'[data-act=sdReset]':`[data-status="${status}"]`,row))
    }
  }
  function back(c) {
    const s=c?.screen
    if(!s||!valid(c)) return false
    if(s.op) {
      finish(c,s.write?'已停止等待，写入可能已生效。请重新打开筛读核对本机记录。':
        '已停止等待。继续筛读时将重新核对本机记录。')
      return true
    }
    if(!s.edit) return false
    cancel(c,s)
    return true
  }
  function canSave(s) {
    const {status,reason}=s.view.entries[s.edit.i]
    const next=$('#sd-status').value,why=$('#sd-reason').value
    return next!=='unread'&&allowed(next,why)&&(next!==status||why!==reason)
  }
  function enableSave(s) {
    $('[data-act=sdSave]').disabled=$('[data-act=sdContinue]').disabled=!canSave(s)
    const e=s.view.entries[s.edit.i],status=$('#sd-status').value,reason=$('#sd-reason')
    reason.required=status==='exclude'
    $('#sd-hint').textContent=status===e.status&&reason.value===e.reason?'尚未更改':
      reason.required?'排除须选理由':'理由可选'
  }
  function input(c,el) {
    const s=c.screen
    if(!s) return false
    if(s.op) return true
    if(s.edit) {
      if(el.id==='sd-status') {
        const old=s.view.entries[s.edit.i]
        $('#sd-reason').value=el.value===old.status?old.reason:''
      }
      if(el.id==='sd-status'||el.id==='sd-reason') enableSave(s)
      return true
    }
    if(el.id!=='sd-consent') return false
    $('[data-act=sdDownload]').disabled=!el.checked
    return true
  }
  function edit(c,s,b) {
    const row=b.closest('[data-sd-row]'),i=Number(row.dataset.sdRow)
    const status=b.dataset.act==='sdReset'?'unread':b.dataset.status
    if(!s.view.entries[i]||!known(states,status)) return
    s.edit={i,status}
    s.unlock=lock(c,row)
    const trigger=$('[data-act=sdOpen]')
    trigger.disabled=false
    trigger.textContent='回到编辑 · 行 '+(i+1)
    row.innerHTML=editor(i,s.view.entries[i],status)
    if(status!=='unread') enableSave(s)
    focus($('#sd-reason')||$('[data-act=sdCancel]',row))
  }
  function confirmClear(c,s) {
    const el=$('#sd-progress'),n=s.view.entries.length-s.view.counts.unread
    if(!n) return
    s.edit={}
    s.unlock=lock(c,el)
    el.innerHTML=`<div class="row wrap"><strong>移除本批全部 ${n} 条决定和理由？</strong>不受筛选限制，无法撤销，不改书目或其他批次。
      ${btn('sdConfirmClear','确认清空本批','','outline')}${btn('sdCancel','取消','','text')}</div>`
    focus($('[data-act=sdCancel]',el))
  }
  async function request(c,s,task,change={}) {
    const v=s.view,body=base(c.data),op=s.op=new AbortController()
    const alive=()=>c.screen===s&&s.op===op&&valid(c)
    s.write=task==='save'||task==='clear'
    if(v) Object.assign(body,{preview_id:v.preview_id,revision:v.revision},change)
    if(task==='open') {
      const start=$('[data-act=sdOpen]')
      start.textContent='回到筛读'
      start.setAttribute('aria-expanded','true')
      $('#sd-panel').hidden=false
      $('#sd-panel').innerHTML='<div id="sd-progress" role="status" tabindex="-1"></div>'
    }
    const release=s.unlock,restore=lock(c)
    s.unlock=()=>{restore();release?.()}
    const progress=$('.sd-feedback')||$('#sd-progress')
    if(s.write) {
      progress.innerHTML=`正在本机保存，停止等待不会撤销写入。 ${btn('sdStop','停止等待','','text')}`
      progress.tabIndex=-1
      focus(progress)
    } else {
      progress.innerHTML=`正在本机核对筛读记录… ${btn('sdStop','取消等待','','text')}`
      focus($('[data-act=sdStop]'))
    }
    try {
      const data=await api(s.path+'/'+task,body,task==='download'?{attachment:filename}:false,op.signal)
      if(!alive()) return
      if(task==='download') {
        check(data instanceof Blob&&data.size>22&&await data.slice(0,4).text()==='PK\u0003\u0004')
        if(!alive()) return
        const url=URL.createObjectURL(data)
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        downloadPath(url,filename)
        s.view=null
        finish(c,'已请求下载本批完整筛读包，含私人决定。请妥善保管，分享前检查内容。')
        return
      }
      s.view=verifiedScreening(c.data,data,v,change)
      const editing=s.edit
      s.unlock()
      s.edit=s.op=s.unlock=null
      renderSaved(c,s,task,editing)
    } catch(e) {
      if(alive()) finish(c,failure(e,s.write),true)
    }
  }
  function save(c,s,b) {
    const {i,status}=s.edit,reset=status==='unread'
    if(reset!==(b.dataset.act==='sdConfirmReset')||!reset&&!canSave(s)) return
    const {row_number,row_key}=s.view.entries[i]
    s.edit.advance=b.dataset.act==='sdContinue'
    return request(c,s,'save',{row_number,row_key,status:reset?'unread':$('#sd-status').value,
      reason:reset?'':$('#sd-reason').value,confirm_reset:reset})
  }
  function setFilter(c,status=c.screen?.filter) {
    if(!c.screen?.view) return
    c.screen.filter=status
    c.screen.cursor=null
    for(const b of $$('[data-act=sdFilter]',c.root)) b.setAttribute('aria-pressed',String(b.dataset.status===status))
    $('#sd-progress').replaceChildren()
  }
  const handle=(when,fn)=>b=>{
    const c=current()
    if(!c?.root.contains(b)||b.disabled||!valid(c)||c.op||c.transfer||!c.rows?.length) return
    const s=c.screen
    const phase=!s?'closed':s.op?'busy':s.edit?s.edit.i===undefined?'clear':'edit':'ready'
    if(phase!==when&&!(when==='open'&&['closed','ready','edit'].includes(phase))) return
    return fn(c,s,b)
  }
  const actions={
    sdOpen:handle('open',(c,s)=>{
      if(s?.edit) return focus($('#sd-reason')||$('[data-act=sdCancel]'),'center')
      if(s) return focus($('#sd-head'),'start')
      c.screen={path:endpoint('/literature/screening'),cursor:null,filter:'all'}
      return request(c,c.screen,'open')
    }),
    sdStop:handle('busy',c=>back(c)),
    sdClose:handle('ready',c=>finish(c)),
    sdFilter:handle('ready',(c,s,b)=>{
      const status=b.dataset.status
      if(status!=='all'&&!known(states,status)) return
      setFilter(c,status)
      c.page=0
      draw(c)
    }),
    sdNext:handle('ready',(c,s)=>{
      if(s.filter!=='unread'&&s.filter!=='all') setFilter(c,'unread')
      if(!findNext(c,s,s.cursor)) {
        draw(c)
        const msg=$('#sd-progress')
        msg.textContent='当前筛选没有未处理项。可重置筛选再查。'
        focus(msg)
      }
    }),
    sdSet:handle('ready',edit),
    sdReset:handle('ready',edit),
    sdCancel:b=>{
      const c=current()
      if(c?.root.contains(b)&&c.screen?.edit&&!c.screen.op&&valid(c)) cancel(c,c.screen)
    },
    sdSave:handle('edit',save),
    sdContinue:handle('edit',save),
    sdConfirmReset:handle('edit',save),
    sdClear:handle('ready',confirmClear),
    sdConfirmClear:handle('clear',(c,s)=>request(c,s,'clear',{confirm_clear:true})),
    sdDownload:handle('ready',(c,s)=>{
      if(!$('#sd-consent')?.checked||s.view.counts.unread===s.view.entries.length) return
      return request(c,s,'download',{confirm_private:true})
    })
  }
  return {actions,back,input,blocked,reset,setFilter,finish}
}
