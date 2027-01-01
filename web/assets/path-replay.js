import { $ } from './ui.js'
import { sha } from './precision.js'
import { checksum, fileHash } from './report-check.js'
import { currentRelease } from './releases.js'
import { validNebRecord } from './path-neb.js'
import { validPeakRecord } from './path-curvature.js'
import { validLandingRecord } from './path-descent.js'
import { replayPicker, replayView, mountReplay } from './path-replay-view.js'

const maxBytes=32*1024**2
const invalid='重放结果与所选 ZIP、计算条件或原件不一致。请清除后重新选择原包。'
const changed='文件发生变化或无法读取。请重新选择两侧松弛原包。'
const plain=x=>typeof x==='string'&&x.length<=1024&&!/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(x)
const list=(a,n,f)=>Array.isArray(a)&&a.length===n&&a.every(f)

export function replayFileError(files) {
  const f=files?.[0]
  if(files?.length!==1||!Number.isSafeInteger(f?.size)||f.size<=0||!plain(f.name)||!f.name||/[\\/]/.test(f.name))
    return '请只选择一份非空的两侧松弛原始 ZIP。'
  return f.size>maxBytes?'单份 ZIP 不能超过 32 MiB，请核对文件类型。':''
}

function geometry(s) {
  const n=s?.atoms_count
  const atom=i=>Number.isInteger(i)&&i>0&&i<=n
  const group=(a,size)=>list(a,size,atom)&&new Set(a).size===size
  return Number.isInteger(n)&&n>=4&&n<=32&&[5,7,9].includes(s.images)&&
    ['example','butane','xyz','xtb'].includes(s.kind)&&['linear','arc'].includes(s.method)&&
    (s.method==='linear'||['positive','negative'].includes(s.direction))&&plain(s.formula)&&sha(s.source_digest)&&
    (group(s.atoms,4)||s.method==='linear'&&list(s.atoms,0,atom))&&
    Array.isArray(s.bonds)&&s.bonds.length<=n*(n-1)/2&&s.bonds.every(b=>group(b,2))&&
    list(s.frames,s.images,(f,i,frames)=>list(f?.atoms,n,(a,j)=>a?.index===j+1&&
      ['H','C','N','O','F'].includes(a.element)&&a.element===frames[0].atoms[j].element&&
      [a.x,a.y,a.z].every(Number.isFinite)))
}

// The only downloadable image comes from the local renderer. Never insert
// this text into the page or accept any active/linked content.
export function staticFigure(svg) {
  if(typeof svg!=='string'||svg.length>1024*1024) return false
  const body=svg.trim()
  return /^<svg\b/.test(body)&&body.endsWith('</svg>')&&body.includes('xmlns="http://www.w3.org/2000/svg"')&&
    !/<(?!\/?(?:svg|g|text|title|desc|circle|rect|line|polyline)(?:\s|\/?>))|\bon[\w:-]*\s*=|(?:href|style|xml:base)\s*=|url\s*\(|@import|javascript:|data:|\\|&#/i.test(body)
}

// Reuse the three live data checks without issuing or faking a live grant.
export function validReplay(v,{hash,bytes,expected,version}) {
  try {
    const {seed:s,neb:n,peak:p,result:r}=v,c=n.config
    return version===currentRelease&&v.version===version&&['0.122.0','0.123.0','0.124.0'].includes(v.package_version)&&
      v.kind==='path-descent'&&v.file_count===25&&v.bytes===bytes&&sha(hash)&&v.sha256===hash&&
      v.compared===!!expected&&(!expected||hash===expected)&&Array.isArray(v.limits)&&v.limits.every(plain)&&
      geometry(s)&&c.atoms_count===s.atoms_count&&c.images===s.images&&c.method==='GFN2-xTB'&&
      c.threads===1&&c.fixed_endpoints===true&&c.optimizer==='FIRE'&&c.tangent==='improved'&&
      c.engine===p.config.engine&&plain(c.engine)&&c.medium==='gas'&&c.charge===0&&c.multiplicity===1&&
      ['spring_ev_angstrom2','endpoint_ev_angstrom','neb_ev_angstrom','ci_ev_angstrom','max_step_angstrom',
        'electronic_temperature_k'].every(k=>Number.isFinite(c[k])&&c[k]>0)&&
      validNebRecord(n,s,c)&&validPeakRecord(p,n,p.config)&&validLandingRecord(r,n,p,r.config)&&
      list(r.config.dihedral_atoms,s.atoms.length,(a,i)=>a===s.atoms[i])&&
      staticFigure(v.figure_svg)&&v.figure_svg.includes(hash)
  } catch { return false }
}

async function checkPackage(file,expected,token,signal) {
  let res
  try {
    res=await fetch('/api/path-replay/check',{method:'POST',signal,body:file,
      mode:'same-origin',credentials:'same-origin',redirect:'error',cache:'no-store',referrerPolicy:'same-origin',
      headers:{'Content-Type':'application/zip','X-MolWeave-Token':token,'X-MolWeave-Check':'confirm',
        ...(expected?{'X-MolWeave-SHA256':expected}:{})}})
  } catch {throw Error('本机核对未完成，请检查服务和文件后重试。')}
  const v=await res.json().catch(()=>null)
  if(!res.ok) {
    if([400,403,409,411,413,415,422].includes(res.status)&&v?.error&&plain(v.error)) throw Error(v.error)
    throw Error(`本机服务未完成重放（HTTP ${res.status}），请稍后重新核对。`)
  }
  return v
}

export function pathReplay({state,dialog,downloadPath}) {
  let active
  function open(trigger) {
    if(active||!trigger?.isConnected||!state.boot) return
    dialog('核对两侧松弛 ZIP',replayPicker(),'ps-modal')
    const root=$('.pr-replay'),get=id=>$('#pr-'+id,root)
    const zip=get('zip'),consent=get('consent'),expected=get('expected'),result=get('result')
    const boot=state.boot,session=active={trigger,destroy:()=>{reset();file=null;zip.value='';expected.value=''}}
    let file,op,dispose
    const live=job=>active===session&&state.boot===boot&&root.isConnected&&op===job&&!job.signal.aborted
    const focus=el=>{el.focus({preventScroll:true});el.scrollIntoView({block:'nearest'})}
    function sync() {
      const shown=!result.hidden,code=checksum(expected.value)
      get('intro').hidden=get('options').hidden=shown
      get('clear').hidden=!file&&!expected.value&&!get('error').textContent
      get('edit').hidden=!shown
      get('label').textContent=file?'换一份 ZIP':'选择原始 ZIP'
      get('source').textContent=file?file.name+' · '+file.size.toLocaleString('zh-CN')+' B':'单份，最多 32 MiB'
      get('cancel').hidden=!op
      consent.disabled=!!op||!file
      get('check').disabled=!!op||!file||!consent.checked||!!code&&!sha(code)
      expected.setAttribute('aria-invalid',String(!!code&&!sha(code)))
      if(shown) get('save').disabled=!!op
    }
    function reset(message='') {
      op?.abort()
      op=null
      dispose?.()
      dispose=null
      result.hidden=true
      result.replaceChildren()
      consent.checked=false
      get('status').textContent=message
      get('error').textContent=''
    }
    function problem(message) {
      reset()
      get('error').textContent=message
      sync()
      focus(get('error'))
    }
    function choose() {
      const error=replayFileError(zip.files)
      file=error?null:zip.files[0]
      zip.value=''
      expected.value=''
      reset()
      if(error) return problem(error)
      sync()
    }
    async function run() {
      if(op||!result.hidden||!file||!consent.checked) return
      const code=checksum(expected.value)
      if(code&&!sha(code)) return
      const source=file,job=op=new AbortController()
      get('error').textContent=''
      get('status').textContent='正在核对所选文件的字节摘要…'
      sync()
      try {
        const hash=await fileHash(source,job.signal).catch(()=>{throw Error(changed)})
        if(!live(job)) return
        if(code&&code!==hash) return problem('整包 SHA-256 不符，未发送文件。请核实独立摘要或重新选择原包。')
        get('status').textContent='正在本机重放能量路径、曲率和两侧松弛记录…'
        const v=await checkPackage(source,code,boot.token,job.signal)
        if(!live(job)) return
        if(!validReplay(v,{hash,expected:code,bytes:source.size,version:boot.version})) throw Error(invalid)
        result.innerHTML=replayView(v)
        result.hidden=false
        dispose=mountReplay(result,v)
        const button=get('save')
        button.onclick=()=>save(v,source,button)
        get('status').textContent=''
        op=null
        consent.checked=false
        sync()
        focus(get('title'))
        get('title').scrollIntoView({block:'start'})
      } catch(e) {
        if(live(job)) problem(result.hidden&&e.message||invalid)
      }
    }
    async function save(v,source,button) {
      if(op||active!==session||result.hidden||source!==file||button!==get('save')) return
      const job=op=new AbortController()
      sync()
      try {
        const hash=await fileHash(source,job.signal)
        if(!live(job)) return
        if(hash!==v.sha256) return problem(changed)
        const url=URL.createObjectURL(new Blob([v.figure_svg],{type:'image/svg+xml;charset=utf-8'}))
        try {downloadPath(url,'MolWeave-path-replay.svg')} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        op=null
        sync()
        get('status').textContent='已请求另存两侧对照图。'
      } catch {if(live(job)) problem(changed)}
    }
    zip.onchange=choose
    zip.oncancel=()=>{file=null;expected.value='';reset('已取消选取。');sync()}
    consent.onchange=sync
    expected.oninput=()=>{
      reset()
      const code=checksum(expected.value)
      if(code&&!sha(code)) get('error').textContent='请填完整的 64 位十六进制摘要，或留空。'
      sync()
    }
    get('edit').onclick=()=>{reset();sync();focus(expected)}
    get('clear').onclick=()=>{file=null;expected.value='';reset('已清除文件和结果。');sync();focus(zip)}
    get('cancel').onclick=()=>{reset('已取消等待，未保留结果。');sync();focus(consent)}
    get('check').onclick=run
    sync()
    focus(zip)
  }
  return {open,destroy(){active?.destroy();active=null},get trigger(){return active?.trigger}}
}
