import { $ } from './ui.js'
import { sha } from './precision.js'
import { mountPathMatch } from './path-match.js'
import { mountPathG09 } from './path-g09.js'
import { mountPathPbe0 } from './path-pbe0.js'
import { checksum, fileHash } from './report-check.js'
import { exchangeName, exchangeZip, mountExchange } from './path-exchange.js'
import { plain, replayFileError, validReplay, validEndReplay } from './end-replay.js'
export { replayFileError, staticFigure, validReplay } from './end-replay.js'
import { replayPicker, replayHint, replayView, mountReplay } from './path-replay-view.js'

const invalid='重放结果与所选 ZIP、计算条件或原件不一致。请清除后重新选择原包。'
const changed='文件发生变化或无法读取。请重新选择原包。'
async function checkPackage(file,expected,token,signal,kind) {
  const exporting=kind==='exchange',preparing=kind==='prepare'
  const url=preparing?'/api/path-pbe0/prepare':exporting?'/api/end-replay/exchange':kind==='minima'?'/api/end-replay/check':'/api/path-replay/check'
  let res
  try {
    res=await fetch(url,{method:'POST',signal,body:file,
      mode:'same-origin',credentials:'same-origin',redirect:'error',cache:'no-store',referrerPolicy:'same-origin',
      headers:{'Content-Type':'application/zip','X-MolWeave-Token':token,'X-MolWeave-Check':'confirm',
        ...(preparing?{'X-MolWeave-Prepare':'confirm'}:{}),
        ...(exporting?{'X-MolWeave-Export':'confirm'}:{}),
        ...(expected?{'X-MolWeave-SHA256':expected}:{})}})
  } catch {throw Error('本机核对未完成，请检查服务和文件后重试。')}
  if(res.ok&&exporting) return exchangeZip(res,expected,signal)
  const v=await res.json().catch(()=>null)
  if(!res.ok) {
    if([400,403,409,411,413,415,422].includes(res.status)&&v?.error&&plain(v.error)) throw Error(v.error)
    throw Error(`本机服务未完成重放（HTTP ${res.status}），请稍后重新核对。`)
  }
  return v
}

export function pathReplay({state,api,dialog,downloadPath}) {
  let active
  function open(trigger,minima=false) {
    if(active||!trigger?.isConnected||!state.boot) return
    dialog('核对两侧松弛与末态频率 ZIP',replayPicker(),'ps-modal')
    const root=$('.pr-replay'),get=id=>$('#pr-'+id,root)
    const zip=get('zip'),consent=get('consent'),expected=get('expected'),result=get('result')
    const boot=state.boot,session=active={trigger,destroy:()=>{reset();file=null;zip.value='';expected.value=''}}
    let file,op,dispose,figure,exporting
    const live=job=>active===session&&state.boot===boot&&root.isConnected&&op===job&&!job.signal.aborted
    const focus=el=>{el.focus({preventScroll:true});el.scrollIntoView({block:'nearest'})}
    function sync() {
      const shown=!result.hidden,code=checksum(expected.value)
      get('intro').hidden=get('options').hidden=shown
      get('kind-minima').setAttribute('aria-pressed',String(minima))
      get('kind-descent').setAttribute('aria-pressed',String(!minima))
      get('clear').hidden=!file&&!expected.value&&!get('error').textContent
      get('edit').hidden=!shown
      get('label').textContent=file?'换一份 ZIP':'选择原始 ZIP'
      get('source').textContent=file?file.name+' · '+file.size.toLocaleString('zh-CN')+' B':'单份，最多 '+(minima?48:32)+' MiB'
      get('wait').hidden=!op&&!get('status').textContent
      get('cancel').hidden=!op
      consent.disabled=!!op||!file
      get('check').disabled=!!op||!file||!consent.checked||!!code&&!sha(code)
      expected.setAttribute('aria-invalid',String(!!code&&!sha(code)))
      if(shown) {
        get('save').disabled=!!op
        const download=$('#px-save',root)
        if(download) download.disabled=!!op
      }
    }
    function reset(message='') {
      op?.abort()
      op=exporting=null
      dispose?.()
      dispose=null
      figure=null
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
      const error=replayFileError(zip.files,minima)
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
      // Give keyboard users a visible action while the submit button is disabled.
      focus(get('cancel'))
      try {
        const hash=await fileHash(source,job.signal).catch(()=>{throw Error(changed)})
        if(!live(job)) return
        if(code&&code!==hash) return problem('整包 SHA-256 不符，未发送文件。请核实独立摘要或重新选择原包。')
        get('status').textContent=minima?'正在本机复核松弛原件，并用梯度重建两侧振动模式…':'正在本机重放能量路径、曲率和两侧松弛记录…'
        const v=await checkPackage(source,code,boot.token,job.signal,minima?'minima':'descent')
        if(!live(job)) return
        const verify=minima?validEndReplay:validReplay
        if(!verify(v,{hash,expected:code,bytes:source.size,version:boot.version})) throw Error(invalid)
        result.innerHTML=replayView(v)
        result.hidden=false
        const button=get('save')
        const stopReplay=mountReplay(result,v,current=>{
          // Switching the graph invalidates a pending re-read, even if the
          // same tab is immediately reselected.
          if(op!==job) {
            op?.abort()
            op=exporting=null
            get('status').textContent=''
            sync()
          }
          figure=current
        })
        const stopExchange=mountExchange(result,v,()=>save(v,source,button,true),()=>{
          if(exporting) {
            op.abort()
            op=exporting=null
            get('status').textContent='已取消三点导出。'
            sync()
          }
        })
        const bound={root:result,reviewed:v,source,api,downloadPath,token:boot.token,
          current:()=>active===session&&state.boot===boot&&source===file&&!result.hidden,
          invalid:()=>problem(changed)}
        const stopG09=mountPathG09(bound)
        const stopMatch=mountPathMatch(bound)
        const stopPbe0=mountPathPbe0({...bound,prepare:()=>checkPackage(source,v.sha256,boot.token,undefined,'prepare')})
        dispose=()=>{stopMatch?.();stopG09?.();stopPbe0?.();stopExchange?.();stopReplay()}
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
    async function save(v,source,button,exchange=false) {
      if(op||!figure||active!==session||result.hidden||source!==file||button!==get('save')) return
      const job=op=new AbortController(),selected=figure
      const current=()=>live(job)&&selected===figure&&(!exchange||$('#px',result)?.open)
      if(exchange) {
        exporting=job
        $('#px-status',root).textContent=''
      }
      get('status').textContent='正在复查所选文件…'
      sync()
      if(exchange) focus(get('cancel'))
      try {
        const hash=await fileHash(source,job.signal).catch(()=>{throw Error(changed)})
        if(!current()) return
        if(hash!==v.sha256) return problem(changed)
        if(exchange) get('status').textContent='正在本机重放原包，核对三点并生成 '+exchangeName+'…'
        const blob=exchange?await checkPackage(source,v.sha256,boot.token,job.signal,'exchange'):
          new Blob([selected.figure_svg],{type:'image/svg+xml;charset=utf-8'})
        if(!current()) return
        const name=exchange?exchangeName:selected===v&&minima?'MolWeave-end-replay.svg':'MolWeave-path-replay.svg'
        const url=URL.createObjectURL(blob)
        try {downloadPath(url,name)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        op=exporting=null
        get('status').textContent=exchange?'':selected===v&&minima?'已请求保存两侧完整频率对照图。':'已请求另存两侧对照图。'
        sync()
        if(exchange) {
          $('#px-status',root).textContent='已请求下载 '+name+'，可在浏览器下载列表查看。'
          focus($('#px-save',root))
        }
      } catch(e) {
        if(live(job)) problem(exchange?'未导出三点。'+(plain(e.message)&&e.message||changed):changed)
      }
    }
    function selectKind(end) {
      if(minima===end) return
      minima=end
      expected.value=zip.value=''
      file=null
      reset('已切换包类别，请选择对应的原始 ZIP。')
      get('intro').innerHTML=replayHint(minima)
      sync()
      focus(zip)
    }
    get('kind-descent').onclick=()=>selectKind(false)
    get('kind-minima').onclick=()=>selectKind(true)
    get('intro').innerHTML=replayHint(minima)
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
