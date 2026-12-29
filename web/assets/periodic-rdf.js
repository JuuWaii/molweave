// Independent periodic XYZ and LAMMPS dump analysis. No project identity, trajectory file
// names, original project systems or saved execution grants cross this API.
import { $ } from './ui.js'
import { mountNeighbors } from './rdf-neighbors.js'
import {verifyDump, verifyDumpView, dumpFields, dumpSelection, dumpHint, updateElements} from './lammps-dump.js'
import { start, inputForm, setup, results, shellInfo, shellTable, precision, pageSize, chartLayout, chart, marker, nearestBin, fmt } from './rdf-view.js'

const base='/api/periodic-rdf/',attachment='MolWeave-periodic-rdf.zip'
const maxBytes=8*1024*1024
const oversize='轨迹超过 8 MiB。请按完整帧缩小样本并核对采样间隔。'
const invalid='返回内容与轨迹或参数不符，请重新核对。'
const expired='结果已过期。请重新确认来源与条件后再计算。'
const check=(ok,message=invalid)=>{if(!ok) throw Error(message)}
const integer=(n,lo,hi)=>Number.isSafeInteger(n)&&n>=lo&&n<=hi
const almost=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=1e-8*Math.abs(b)
const sum=(a,key)=>a.reduce((s,x)=>s+x[key],0)

export async function sourceHash(text) {
  check(typeof text==='string'&&text.length>0,'请先选择文件、粘贴多帧 XYZ 或 LAMMPS dump，或载入手工示例。')
  check(text.length<=maxBytes,oversize)
  const bytes=new TextEncoder().encode(text)
  check(bytes.length<=maxBytes,oversize)
  const hash=await crypto.subtle.digest('SHA-256',bytes)
  return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('')
}

function verifySize(s,hash) {
  check(/^[0-9a-f]{64}$/.test(hash)&&s?.source_sha256===hash&&typeof s.example==='boolean'&&
    integer(s.frames,2,2000)&&integer(s.atoms,2,2048)&&s.positions===s.frames*s.atoms&&
    s.positions<=200000&&s.pairs===s.positions*(s.atoms-1)/2&&s.pairs<=12500000)
}
export function verifySource(s,hash,dump=false) {
  verifySize(s,hash)
  if(dump) return verifyDump(s)
  check(s.format===undefined&&s.dump===undefined)
  verifyElements(s)
}
function verifyElements(s) {
  check(Array.isArray(s.elements)&&s.elements.length<=118&&s.elements.every(e=>
      typeof e?.symbol==='string'&&/^[A-Z][a-z]?$/.test(e.symbol)&&integer(e.count,1,s.atoms))&&
    new Set(s.elements.map(e=>e.symbol)).size===s.elements.length&&sum(s.elements,'count')===s.atoms)
}

function decimal(text,min,max,label) {
  const s=text.trim(),n=Number(s)
  check(/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(s)&&n>=min&&n<=max, label)
  check((s.split('.')[1]||'').replace(/0+$/,'').length<=8,'边长和最大半径最多保留 8 位小数，请核对后输入。')
  return n
}
const lengths=f=>['x','y','z'].map(k=>decimal(f[k],1,1000,'请将 '+k.toUpperCase()+' 边长填写为 1–1,000 Å 内的十进制数。'))
const sizeOf=(s,symbol)=>s.elements.find(e=>e.symbol===symbol)?.count
export function params(s,f) {
  check(s.example?f.kind==='example':['md','test'].includes(f.kind),'请先核对并选择采样来源。')
  const d=s.format==='lammps'?dumpSelection(s,f):null
  const counts=d||s
  check(sizeOf(counts,f.a)&&sizeOf(counts,f.b),'请选择本轨迹中实际存在的中心和近邻元素。')
  check(f.a!==f.b||sizeOf(counts,f.a)>1,'同元素统计至少需要两个该元素的原子，自身不计入近邻。')
  const box=d?s.box:lengths(f),max=Math.min(...box)/2
  const radius=decimal(f.radius,.01,max,'最大半径须在 0.01 至 '+fmt(max,12)+' Å 之间，不能超过最短边的一半。')
  check(/^\d+$/.test(f.bins.trim())&&integer(+f.bins,1,500),'分箱数须是 1–500 的整数。')
  return {...d?.request,box,radius,bins:+f.bins,source_type:f.kind,center:f.a,neighbor:f.b}
}

function verifySegment(v,s,frames) {
  check(s.rows?.length===v.bins&&Array.isArray(s.rows))
  let total=0
  for(const [i,r] of s.rows.entries()) {
    check(r?.index===i+1&&almost(r.lo,v.bin_width*i)&&almost(r.hi,v.bin_width*(i+1))&&
      almost(r.mid,(r.lo+r.hi)/2)&&almost(r.shell_volume,4*Math.PI*(r.hi**3-r.lo**3)/3)&&
      integer(r.count,0,frames*v.n_a*v.effective_b))
    total+=r.count
    check(r.cumulative===total&&total<=frames*v.n_a*v.effective_b&&
      almost(r.n,total/(frames*v.n_a))&&almost(r.g,r.count*v.volume/(frames*v.n_a*v.effective_b*r.shell_volume)))
  }
}
export function verifyView(v,q,s) {
  verifySize(v,q.source_sha256)
  verifyElements(v)
  check(s.source_sha256===q.source_sha256&&v.atoms===s.atoms&&v.example===s.example)
  if(s.format==='lammps') verifyDumpView(v,q,s)
  else check(v.format===undefined&&v.dump===undefined&&q.format===undefined&&v.frames===s.frames&&
    v.elements.length===s.elements.length&&v.elements.every((e,i)=>e.symbol===s.elements[i].symbol&&e.count===s.elements[i].count))
  check(['center','neighbor','source_type','radius','bins'].every(k=>q[k]===v[k])&&
    Array.isArray(v.box)&&v.box.length===3&&v.box.every((x,i)=>x===q.box[i])&&
    almost(v.volume,q.box.reduce((a,b)=>a*b))&&almost(v.bin_width,q.radius/q.bins)&&
    v.n_a===sizeOf(v,q.center)&&v.n_b===sizeOf(v,q.neighbor)&&v.effective_b===v.n_b-Number(q.center===q.neighbor)&&
    Array.isArray(v.blocks)&&v.blocks.length===2&&Array.isArray(v.notes)&&v.notes.every(x=>typeof x==='string')&&
    typeof v.preview_id==='string'&&/^[\w-]{32}$/.test(v.preview_id)&&integer(v.expires_in,1,600))
  verifySegment(v,v,v.frames)
  const middle=Math.floor(v.frames/2)
  v.blocks.forEach((b,i)=>{
    check(b?.first===(i?middle+1:1)&&b.last===(i?v.frames:middle)&&b.frames===b.last-b.first+1)
    verifySegment(v,b,b.frames)
  })
  check(v.rows.every((r,i)=>r.count===v.blocks[0].rows[i].count+v.blocks[1].rows[i].count))
}

function initPlot(c) {
  const get=c.get,v=c.v,host=get('plot'),slider=get('shell')
  let L,i=0,page=0,pressed
  function table() {
    get('table').innerHTML=shellTable(v,page,i)
  }
  function select(next,fromTable=false) {
    if(!integer(next,0,v.bins-1)) return
    i=next
    slider.value=String(i+1)
    const r=v.rows[i]
    slider.setAttribute('aria-valuetext',`第 ${r.index} 壳，${fmt(r.lo,10)} 至 ${fmt(r.hi,10)} 埃，计数 ${r.count}，g ${fmt(r.g)}，累计近邻数 ${fmt(r.n)}`)
    $('[data-rdf=left]',c.root).disabled=!i
    $('[data-rdf=right]',c.root).disabled=i===v.bins-1
    get('marker').innerHTML=marker(L,i)
    get('detail').innerHTML=shellInfo(v,i)
    get('precision').innerHTML=precision(v,i)
    page=Math.floor(i/pageSize)
    table()
    c.neighbors?.setShell(i+1)
    if(fromTable) slider.focus()
  }
  function resize() {
    const width=host.clientWidth
    if(c.v!==v||L?.w===Math.max(234,width)) return
    L=chartLayout(width,v)
    host.innerHTML=chart(v,L,i)
  }
  function point(e) {
    const b=host.firstElementChild.getBoundingClientRect()
    if(!b.width||!b.height) return
    const x=(e.clientX-b.left)*L.w/b.width,y=(e.clientY-b.top)*343/b.height
    const next=nearestBin(v,L,x,y)
    if(i!==next||page!==Math.floor(next/pageSize)) select(next)
  }
  host.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary) return
    pressed=e.pointerId
    host.setPointerCapture(pressed)
    point(e)
  }
  host.onpointermove=e=>{if(e.pointerId===pressed) point(e)}
  host.onlostpointercapture=()=>{pressed=undefined}
  slider.oninput=()=>select(Number(slider.value)-1)
  c.resize=new ResizeObserver(resize)
  c.resize.observe(host)
  resize()
  select(0)
  c.selectShell=k=>select(k-1)
  c.control=(id,node)=>{
    if(id==='left'||id==='right') {
      select(i+(id==='right'?1:-1))
      if(node.disabled) slider.focus({preventScroll:true})
    }
    if(id==='select') select(Number(node.dataset.index)-1,true)
    if(id==='prev'||id==='next') {
      page=Math.max(0,Math.min(Math.ceil(v.bins/pageSize)-1,page+(id==='next'?1:-1)))
      table()
      $('[data-rdf=select]',get('table')).focus()
    }
  }
}

export function periodicRdf({state,api,dialog,downloadPath}) {
  let active
  const current=c=>active===c&&state.project===c.project&&c.modal?.open&&c.root.isConnected
  const command=(c,id)=>$('[data-rdf="'+id+'"]',c.root)
  function message(c,text='',error=false) {
    const el=c.get('status')
    el.textContent=text
    el.classList.toggle('rdf-error',error)
    if(text) el.scrollIntoView({block:'nearest'})
  }
  function resetResult(c) {
    clearTimeout(c.timer)
    c.resize?.disconnect()
    c.neighbors?.destroy()
    c.neighbors=c.selectShell=null
    c.q=c.v=c.control=c.resize=null
    c.get('results').replaceChildren()
  }
  function destroy() {
    if(!active) return
    const c=active
    active=null
    c.op?.abort()
    resetResult(c)
    c.get('file').value=c.get('text').value=''
    c.text=c.display=c.source=c.drafts=c.visibleMapping=null
  }
  function show(c,stage) {
    c.stage=stage
    c.modal.classList.toggle('rdf-wide',stage==='results')
    for(const id of ['input','setup','results']) c.get(id).hidden=stage!==id
    message(c)
    c.modal.scrollTop=0
    $('h3',c.get(stage)).focus({preventScroll:true})
  }
  function clearConsent(c) {
    if(c.get('consent')) c.get('consent').checked=false
    if(command(c,'run')) command(c,'run').disabled=true
  }
  function release(c) {
    c.op=null
    c.get('wait').hidden=true
    c.get('body').inert=false
    c.get('body').removeAttribute('aria-busy')
  }
  function edit(c,msg) {
    c.op?.abort()
    release(c)
    resetResult(c)
    clearConsent(c)
    if(c.dump) {
      // Controls can change while the results are displayed or a request is in flight.
      if(JSON.stringify(dumpFields(c).mapping)!==c.visibleMapping) updateElements(c)
      hint(c)
    }
    show(c,'setup')
    if(msg) message(c,msg,true)
  }
  function source(c) {
    c.op?.abort()
    release(c)
    resetResult(c)
    clearConsent(c)
    c.source=null
    c.get('setup').replaceChildren()
    c.get('replace').hidden=true
    show(c,'input')
  }
  function invalidate(c) {
    if(!c.v) return false
    if(Date.now()<c.expires&&performance.now()<c.deadline) return false
    edit(c,expired)
    return true
  }
  async function request(c,label,task,render) {
    if(c.op||!current(c)||invalidate(c)) return
    const op=c.op=new AbortController()
    const focus=document.activeElement
    message(c)
    c.get('body').inert=true
    c.get('body').setAttribute('aria-busy','true')
    c.get('wait').hidden=false
    $('span',c.get('wait')).textContent=label
    command(c,'stop').focus()
    try {
      const reply=await task(op.signal)
      if(!current(c)||c.op!==op||invalidate(c)) return
      release(c)
      render(reply)
    } catch(e) {
      if(!current(c)||op.signal.aborted) return
      release(c)
      const msg=e.httpStatus===403?'本机服务已重启。请妥善保存草稿后重新打开工作台。':e.message||'请检查输入并重试。'
      if(c.stage==='results'||c.v) return edit(c,msg)
      clearConsent(c)
      if(focus?.isConnected&&!focus.disabled) focus.focus({preventScroll:true})
      message(c,msg,true)
    }
  }
  function stop(c) {
    if(!c.op) return
    c.op.abort()
    release(c)
    if(c.stage==='results') return edit(c,'已取消下载。请重新核对条件。')
    clearConsent(c)
    $('h3',c.get(c.stage)).focus()
    message(c,'已取消等待，较晚返回的结果不会使用。')
  }
  function setFormat(c,dump) {
    if(c.dump===dump) return
    const display=c.get('text').value
    c.drafts[c.dump]={display,text:sameInput(c)?c.text:null}
    c.dump=dump
    c.replace=null
    const draft=c.drafts[dump]
    c.display=draft?.display||''
    c.text=draft?.text||null
    c.get('setup').classList.toggle('rdf-dump',dump)
    c.get('editor').innerHTML=inputForm(dump)
    c.get('text').value=c.display
    for(const id of ['xyz','dump']) command(c,id).setAttribute('aria-pressed',String((id==='dump')===dump))
    message(c)
  }
  function readFields(c) {
    const keys=['radius','bins','kind','a','b']
    if(!c.dump) keys.push('x','y','z')
    return {...Object.fromEntries(keys.map(k=>[k,c.get(k).value])),...(c.dump?dumpFields(c):{})}
  }
  function verifySelection(c,q) {
    const chosen=params(c.source,readFields(c))
    check(sameInput(c)&&c.text===q.text&&c.source.source_sha256===q.source_sha256&&
      Object.keys(chosen).every(k=>JSON.stringify(chosen[k])===JSON.stringify(q[k])),
      '轨迹或条件已变化，请重新核对。')
  }
  function hint(c) {
    const f=readFields(c)
    if(c.dump) dumpHint(c)
    let text='半径 ≤ 最短边一半。边长与半径最多 8 位小数。'
    try {
      text='半径上限 '+fmt(Math.min(...(c.dump?c.source.box:lengths(f)))/2,12)+' Å'
      const q=params(c.source,f)
      text+=' · 壳宽 '+fmt(q.radius/q.bins,10)+' Å'
      if(q.center===q.neighbor) text+='。排除自身，双向计数。'
    } catch { /* Validation errors are announced on submit. */ }
    c.get('hint').textContent=text
  }
  function sameInput(c) {
    return c.display===c.get('text').value
  }
  function inspect(c,example=false) {
    c.get('replace').hidden=true
    const text=c.text&&sameInput(c)?c.text:c.get('text').value
    return request(c,'正在本机核对轨迹…',async signal=>{
      const hash=example?null:await sourceHash(text)
      signal.throwIfAborted()
      const body={editor:c.editor,...(c.dump?{format:'lammps'}:{}),...(example?{example:true}:{text})}
      const s=await api(base+'inspect',body,false,signal)
      if(example) check(s.example===true)
      verifySource(s,hash||await sourceHash(s.text),c.dump)
      return s
    },s=>{
      c.source=s
      c.text=example?s.text:text
      if(example) c.get('text').value=c.text
      c.display=c.get('text').value
      c.get('setup').innerHTML=setup(s)
      if(c.dump) updateElements(c)
      if(s.example) {
        if(!c.dump) for(const k of ['x','y','z']) c.get(k).value='8'
        c.get('radius').value=c.get('bins').value='4'
      }
      hint(c)
      show(c,'setup')
    })
  }
  function file(c,f) {
    return request(c,'正在本机读取文件…',async()=>{
      if(!c.dump) check(/\.xyz$/i.test(f.name),'请选择 .xyz 文件。')
      check(f.size>0,'文件为空，请重新选择。')
      check(f.size<=maxBytes,oversize)
      try {
        return new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await f.arrayBuffer())
      } catch {throw Error('无法读取 UTF-8 文本。请检查文件与编码。')}
    },text=>{
      c.get('text').value=text
      c.text=text // Keep the original CRLF bytes until the text is edited.
      c.display=c.get('text').value
      c.get('replace').hidden=true
      command(c,'inspect').focus()
      message(c,'已载入本机文本。请检查后核对'+(c.dump?'步号与类型。':'帧与元素。'))
    })
  }
  function run(c) {
    if(!sameInput(c)) return source(c)
    return request(c,'正在本机检查最小镜像距离并统计各壳…',async signal=>{
      const s=c.source
      const q={editor:c.editor,text:c.text,source_sha256:s.source_sha256,...params(s,readFields(c)),confirmed:true}
      check(c.get('consent').checked,'请先核对来源与单位。')
      const v=await api(base+'view',q,false,signal)
      signal.throwIfAborted()
      verifySelection(c,q)
      verifyView(v,q,s)
      return {q,v}
    },({q,v})=>{
      clearConsent(c)
      c.q=q
      c.v=v
      const ms=v.expires_in*1000
      c.expires=Date.now()+ms
      c.deadline=performance.now()+ms
      c.timer=setTimeout(()=>{if(current(c)&&c.v===v) edit(c,expired)},ms)
      c.get('results').innerHTML=results(v)
      show(c,'results')
      initPlot(c)
      c.neighbors=mountNeighbors({
        root:c.get('neighbors'),v,q,api,downloadPath,selectShell:c.selectShell,
        currentShell:()=>c.get('shell').valueAsNumber,
        valid:()=>{
          if(!current(c)||c.v!==v||invalidate(c)||c.op) return false
          try {verifySelection(c,q)} catch(e) {edit(c,e.message);return false}
          return true
        },
        back:msg=>edit(c,msg)
      })
    })
  }
  function download(c) {
    if(!c.get('share').checked||!c.v||!c.q) return
    if(c.neighbors?.busy()) return message(c,'正在读取近邻明细。请等待读取完成或取消后再下载整段。',true)
    if(!sameInput(c)) return source(c)
    c.get('share').checked=false
    command(c,'download').disabled=true
    return request(c,'正在复核原坐标并生成 ZIP…',async signal=>{
      verifySelection(c,c.q)
      const blob=await api(base+'download',{...c.q,preview_id:c.v.preview_id,include_coordinates:true},{attachment},signal)
      check(blob.size>4&&new DataView(await blob.slice(0,4).arrayBuffer()).getUint32(0)===0x504b0304,'未收到有效的复核包，请重新核对条件。')
      return blob
    },blob=>{
      verifySelection(c,c.q)
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,attachment)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      c.get('share').focus({preventScroll:true})
      message(c,'已请求下载'+(c.dump?'选用帧':'全部帧')+'与各壳结果。再次下载前请重新确认坐标范围。')
    })
  }
  function click(c,e) {
    const node=e.target.closest('button[data-rdf]')
    if(!node||node.disabled||!current(c)||invalidate(c)) return
    const id=node.dataset.rdf
    if(id==='stop') return stop(c)
    if(c.op) return
    if(c.stage==='input') {
      if(id==='dump'||id==='xyz') return setFormat(c,id==='dump')
      if(id==='file'&&!c.get('text').value) return c.get('file').click()
      if(id==='keep') {c.get('replace').hidden=true;c.get('text').focus()}
      if((id==='example'||id==='file')&&c.get('text').value) {
        c.replace=id
        c.get('prompt').textContent=(id==='example'?'载入手工示例':'读取新文件')+'将替换此处的 '+(c.dump?'dump':'XYZ')+' 文本。'
        c.get('replace').hidden=false
        command(c,'keep').focus()
      } else if(id==='replace'||id==='example') {
        c.get('replace').hidden=true
        if(id==='replace'&&c.replace==='file') return c.get('file').click()
        return inspect(c,true)
      }
      if(id==='inspect') return inspect(c)
    } else if(c.stage==='setup') {
      if(id==='source') return source(c)
      if(c.dump&&(id==='skip'||id==='all')) {
        c.get('first').value=id==='skip'?'2':'1'
        if(id==='all') c.get('last').value=String(c.source.frames)
        clearConsent(c)
        message(c)
        hint(c)
        if(node.disabled) c.get('first').focus({preventScroll:true})
        return
      }
      if(id==='run') return run(c)
    } else if(c.stage==='results') {
      if(id==='edit') return edit(c)
      if(id==='download') return download(c)
      c.control(id,node)
    }
  }
  function input(c,e) {
    e.stopPropagation()
    if(!current(c)||invalidate(c)) return
    const node=e.target
    if(node.id==='rdf-file') {
      if(e.type!=='change') return
      const f=node.files?.[0]
      node.value=''
      if(f&&c.stage==='input'&&!c.op) file(c,f)
    } else if(node.id==='rdf-text') {
      if(e.type!=='input') return
      c.text=c.display=null
      c.get('replace').hidden=true
      if(c.stage!=='input'||c.op) source(c)
      message(c)
    } else if(c.get('setup').contains(node)) {
      if(c.stage!=='setup'||c.op) return edit(c)
      message(c)
      if(c.dump&&node.hasAttribute('data-rdf-type')) updateElements(c)
      if(node.id==='rdf-consent') command(c,'run').disabled=!node.checked
      else {clearConsent(c);hint(c)}
    } else if(node.id==='rdf-share') command(c,'download').disabled=!node.checked
  }
  function open(trigger) {
    if(active||$('dialog[open]')) return
    dialog('周期径向分布 · RDF',start(),'rdf-modal')
    const root=$('#rdf-root')
    const c=active={root,dump:false,drafts:{},project:state.project,modal:root.closest('dialog'),trigger,editor:crypto.randomUUID().replaceAll('-',''),
      get:id=>$('#rdf-'+id,root)}
    root.addEventListener('click',e=>click(c,e))
    for(const type of ['input','change']) root.addEventListener(type,e=>input(c,e))
    show(c,'input')
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
