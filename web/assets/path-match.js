import { $ } from './ui.js'
import { fileHash } from './report-check.js'
import { plain } from './end-replay.js'
import { exchangeZip } from './path-exchange.js'
import { ticket } from './path-g09-data.js'
import { fileError, validPreview } from './path-match-data.js'
import { result } from './path-match-view.js'

export function mountPathMatch(ctx) {
  return mountReview(ctx,{kind:'match',prefix:'pmt',input:'files',label:'结果 ZIP',
    hint:'选 1 或 2 份，每份 ≤ 2 MiB',fileError,validPreview,result})
}
const retry='本机核对未完成，请检查服务和文件后重试。'
async function send(base,files,digest,token,id,signal) {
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

// Both return workflows use the same transport and linear ticket lifetime.
// Each mounted panel owns its selected files, pending response and receipt.
export function mountReview({root,source,reviewed,token,current,api,invalid,downloadPath},spec) {
  const {kind,prefix,input,label,hint,fileError,validPreview,result}=spec
  const base=kind==='match'?'/api/path-match/':'/api/path-g09/'
  const name=kind==='match'?'MW-path-match.zip':'MW-path-G09.zip'
  const changed=label+'内容已变化或无法读取，请重新选择。'
  const expired='下载许可已过期，请重新核对'+label+'。'
  const get=id=>$('#'+prefix+'-'+id,root)
  const panel=get('panel')
  if(!panel) return
  const picker=get(input),consent=get('consent'),output=get('output'),error=get('error')
  let files=[],active
  const live=t=>active===t&&panel.open&&panel.isConnected&&current()
  const revoke=id=>{
    if(ticket(id)) api(base+'revoke',{preview_id:id}).catch(()=>{})
  }
  const focus=el=>{el.focus({preventScroll:true});el.scrollIntoView({block:'nearest'})}
  function sync() {
    const busy=!!active?.busy
    get('clear').hidden=!files.length&&!error.textContent
    get('options').hidden=busy||!!active?.id
    consent.disabled=busy||!files.length
    get('check').disabled=consent.disabled||!consent.checked
    get('wait').hidden=!busy
    get('label').textContent=(files.length?'重选':'选择')+label
    get('info').textContent=files.length?files.map((f,i)=>`第 ${i+1} 份 ${f.size.toLocaleString('zh-CN')} B`).join(' · '):hint
  }
  function reset(message='',clear=false) {
    const t=active
    active=null
    if(t) {
      clearTimeout(t.timer)
      t.abort.abort()
      revoke(t.id)
    }
    if(clear) files=[]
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
    for(const f of files) {
      const h=await fileHash(f,signal).catch(()=>null)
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
    if(!consent.checked||active?.busy||active?.id||fileError(files)||!current()||!panel.open) return
    reset()
    const t=active={abort:new AbortController()}
    pending(t,'正在核对原包和'+label+'…')
    if(!await verify(t)) return
    const before=Date.now()
    try {
      // A posted preview may issue a ticket after a replacement. Let it
      // resolve so we can revoke exactly that ticket without touching a new one.
      const v=await send(base,[source,...files],reviewed.sha256,token)
      if(!live(t)) return revoke(v?.preview_id)
      t.id=v?.preview_id
      if(!validPreview(v,reviewed,t.hashes)) return reset('三点、摘要或核对数值与所选文件不符。请重选原件。',true)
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
    pending(t,'正在重读所选原件并核对下载…')
    if(!await verify(t)) return
    if(Date.now()>=t.until) return reset(expired)
    try {
      const res=await send(base,[source,...files],reviewed.sha256,token,t.id,t.abort.signal)
      if(!live(t)) return
      const blob=await exchangeZip(res,reviewed.sha256,t.abort.signal,kind)
      if(!live(t)||!await verify(t)) return
      if(Date.now()>=t.until) return reset(expired)
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,name)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      clearTimeout(t.timer)
      t.id=null
      t.busy=false
      get('export').remove()
      get('saved').textContent='已请求保存 '+name+'。再次保存请重新勾选并核对'+label+'。'
      sync()
      focus(get('saved'))
    } catch(e) {if(live(t)) reset('未保存。'+(e.name==='Error'&&e.message||retry))}
  }
  picker.onchange=()=>{
    const selected=Array.from(picker.files)
    const problem=fileError(selected)
    reset(problem,true)
    if(problem) return
    files=selected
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
