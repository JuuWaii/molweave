import { $ } from './ui.js'
import { fileHash } from './report-check.js'
import { plain } from './end-replay.js'
import { exchangeZip } from './path-exchange.js'
import { fileError, validPreview, ticket } from './path-g09-data.js'
import { result } from './path-g09-view.js'

const base='/api/path-g09/'
const retry='本机核对未完成，请检查服务和文件后重试。'
const changed='日志内容已变化或无法读取，请重选三份原件。'
const expired='下载许可已过期，请重新核对三份日志。'

async function send(files,digest,token,id,signal) {
  const body=new Blob(files,{type:'application/octet-stream'})
  const headers={'Content-Type':body.type,'X-MolWeave-Token':token,'X-MolWeave-Check':'confirm',
    'X-MolWeave-Sizes':files.map(f=>f.size).join(','),'X-MolWeave-SHA256':digest}
  if(id) Object.assign(headers,{'X-MolWeave-Preview':id,'X-MolWeave-Export':'confirm'})
  const res=await fetch(base+(id?'download':'preview'),{method:'POST',body,headers,signal,
    credentials:'same-origin',mode:'same-origin',redirect:'error',cache:'no-store',referrerPolicy:'same-origin'})
  if(res.ok&&id) return res
  const v=await res.json().catch(()=>null)
  if(!res.ok) {
    if([400,403,408,409,411,413,415,422].includes(res.status)&&plain(v?.error)&&v.error) throw Error(v.error)
    throw Error(retry)
  }
  return v
}

export function mountPathG09({root,source,reviewed,token,current,api,invalid,downloadPath}) {
  const get=id=>$('#pg-'+id,root)
  const panel=get('panel')
  if(!panel) return
  const picker=get('logs'),consent=get('consent'),output=get('output'),error=get('error')
  let logs=[],active
  const live=t=>active===t&&panel.open&&panel.isConnected&&current()
  const revoke=id=>{
    if(ticket(id)) api(base+'revoke',{preview_id:id}).catch(()=>{})
  }
  const focus=el=>{el.focus({preventScroll:true});el.scrollIntoView({block:'nearest'})}
  function sync() {
    const busy=!!active?.busy
    get('clear').hidden=!logs.length&&!error.textContent
    get('options').hidden=busy||!!active?.id
    consent.disabled=busy||!logs.length
    get('check').disabled=consent.disabled||!consent.checked
    get('wait').hidden=!busy
    get('label').textContent=logs.length?'重选三份日志':'选择三份日志'
    get('info').textContent=logs.length?logs.map((f,i)=>`第 ${i+1} 份 ${f.size.toLocaleString('zh-CN')} B`).join(' · '):'每份 .log 或 .out ≤ 2 MiB'
  }
  function reset(message='',clear=false) {
    const t=active
    active=null
    if(t) {
      clearTimeout(t.timer)
      t.abort.abort()
      revoke(t.id)
    }
    if(clear) logs=[]
    picker.value=''
    consent.checked=false
    output.replaceChildren()
    error.textContent=message
    sync()
    if(message) focus(error)
  }
  async function verify(t) {
    const signal=t.abort.signal
    const digest=await fileHash(source,signal).catch(()=>null)
    if(!live(t)) return false
    if(digest!==reviewed.sha256) {invalid();return false}
    const hashes=[]
    for(const log of logs) {
      const h=await fileHash(log,signal).catch(()=>null)
      if(!live(t)) return false
      if(!h||t.hashes&&h!==t.hashes[hashes.length]) {reset(changed,true);return false}
      hashes.push(h)
    }
    t.hashes=hashes
    return true
  }
  function pending(t,message) {
    t.busy=true
    get('status').textContent=message
    sync()
    focus(get('cancel'))
  }
  async function check() {
    if(!consent.checked||active?.busy||active?.id||logs.length!==3||!current()||!panel.open) return
    reset()
    const t=active={abort:new AbortController()}
    pending(t,'正在核对原包和三份日志…')
    if(!await verify(t)) return
    const before=Date.now()
    try {
      // A posted preview may issue a ticket after a replacement. Let it
      // resolve so we can revoke exactly that ticket without touching a new one.
      const v=await send([source,...logs],reviewed.sha256,token)
      if(!live(t)) return revoke(v?.preview_id)
      t.id=v?.preview_id
      if(!validPreview(v,reviewed,t.hashes)) return reset('三点、日志摘要或核对数值与所选文件不符。请重选原件。',true)
      t.until=before+v.expires_in*1000
      if(Date.now()>=t.until) return reset(expired)
      t.timer=setTimeout(()=>{if(live(t)) reset(expired)},t.until-Date.now())
      t.busy=false
      output.innerHTML=result(v)
      get('share').onchange=()=>{get('save').disabled=!get('share').checked}
      get('save').onclick=()=>save(t)
      sync()
      focus(get('title'))
    } catch(e) {if(live(t)) reset(e.name==='Error'&&e.message||retry)}
  }
  async function save(t) {
    if(!live(t)||!t.id||t.busy||!get('share')?.checked) return
    get('save').disabled=get('share').disabled=true
    pending(t,'正在重读四份原件并核对下载…')
    if(!await verify(t)) return
    if(Date.now()>=t.until) return reset(expired)
    try {
      const res=await send([source,...logs],reviewed.sha256,token,t.id,t.abort.signal)
      if(!live(t)) return
      const blob=await exchangeZip(res,reviewed.sha256,t.abort.signal,'g09')
      if(!await verify(t)) return
      if(Date.now()>=t.until) return reset(expired)
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,'MW-path-G09.zip')} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      clearTimeout(t.timer)
      t.id=null
      t.busy=false
      get('export').remove()
      get('saved').textContent='已请求保存 MW-path-G09.zip。再次保存请重新勾选并核对三份日志。'
      sync()
      focus(get('saved'))
    } catch(e) {if(live(t)) reset('未保存。'+(e.name==='Error'&&e.message||retry))}
  }
  picker.onchange=()=>{
    const selected=Array.from(picker.files)
    const problem=fileError(selected)
    reset(problem,true)
    if(problem) return
    logs=selected
    sync()
    focus(consent)
  }
  picker.oncancel=()=>{reset('',true);focus(picker)}
  consent.onchange=sync
  get('check').onclick=check
  get('cancel').onclick=()=>reset('已取消等待。请重新确认后再核对。')
  get('clear').onclick=()=>{reset('',true);focus(picker)}
  panel.ontoggle=()=>{if(!panel.open) reset('',true)}
  return ()=>{panel.ontoggle=null;reset('',true)}
}
