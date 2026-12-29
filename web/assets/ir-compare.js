// Local overlay for the two verified IR readers. Only the reader owns the
// project's ticket or original G09 bytes. No curve state enters that request.
import { $, $$, icon } from './ui.js'
import { intro, preview, conversion, summary, graph, footer, readPoint, marks,
  bounds, zoomed, nearest, visible, position, ordinate, layers, wave, nameOf, number } from './ir-compare-view.js'

const clamp=(x,a,b)=>Math.max(a,Math.min(b,x))
const title=icon('profile')+'对照红外曲线'
const basicLabel='波数输入须在原曲线范围内，原行号必须是采样数据行。'
const at=(e,box)=>clamp((e.clientX-box.left)/box.width,0,1)
const rowIndex=(curve,line)=>curve.descending?curve.count-1-(line-curve.points[0].line):line-curve.points[0].line
const pickLine=(curve,line)=>{
  const index=line-curve.points[0].line
  return Number.isInteger(line)&&curve.points[index]?.line===line?rowIndex(curve,line):null
}
const fileLimit=2*1024*1024
const zipName='MolWeave-IR-compare.zip'

export function attachComparison({root,kind,view,getSide,getMode,select,prepare,verify,invalidate,fresh,downloadPath}) {
  const anchor=kind==='g09'?$('.gm-source',root):$('.ir-header',root)
  const trigger=document.createElement('button')
  trigger.id='ic-open'
  trigger.type='button'
  trigger.className='outline'
  trigger.innerHTML=title
  trigger.setAttribute('aria-expanded','false')
  const parent=$('.ir-layout',root),original=$('.ir-chart',parent)
  const slot=document.createElement('section'),extra=document.createElement('div')
  slot.id='ic-panel'
  extra.id='ic-extra'
  trigger.setAttribute('aria-controls',slot.id)
  slot.hidden=extra.hidden=true
  original.after(slot)
  parent.after(extra)
  if(kind==='g09') anchor.lastElementChild.before(trigger)
  else $('.ir-switch',anchor).before(trigger)

  let s=null
  const by=id=>$('#ic-'+id,root)
  const live=x=>!!x&&x===s&&x.side===getSide()&&fresh()
  function notify(text='',error=false) {
    const n=by('note')
    n.classList.toggle('ir-risk',error)
    n.textContent=text
  }
  function stopExport(x,inform=true) {
    if(!x?.job) return
    x.job.abort()
    x.job=null
    by('download').disabled=false
    by('download').innerHTML=icon('download')+'下载对照 ZIP'
    if(inform) by('report-status').textContent='已取消上次导出，请核对当前选择后重新下载。'
  }
  function reset() {
    if(!s) return
    const prev=s
    s=null
    stopExport(prev,false)
    // Drop references even when a previous file read or module load is pending.
    prev.bytes=prev.curve=prev.preview=prev.items=prev.points=prev.marks=prev.result=prev.source=null
    slot.replaceChildren()
    extra.replaceChildren()
    extra.hidden=true
  }
  function close(focus=false) {
    if(!s) return
    reset()
    slot.hidden=true
    root.classList.remove('ic-on')
    trigger.innerHTML=title
    trigger.setAttribute('aria-expanded','false')
    if(focus) trigger.focus()
  }
  function save(blob,name) {
    const url=URL.createObjectURL(blob)
    try {downloadPath(url,name)}
    finally {setTimeout(()=>URL.revokeObjectURL(url),15000)}
  }
  function start(module) {
    reset()
    const x=s={side:getSide(),module,revision:0,zoom:1,job:null}
    trigger.innerHTML=icon('back')+'返回棒谱'
    trigger.setAttribute('aria-expanded','true')
    root.classList.add('ic-on')
    slot.hidden=false
    slot.innerHTML=`<input type="file" hidden id="ic-upload" accept=".csv,.tsv,.txt">
      <div id="ic-content"></div><div id="ic-note" role="status" aria-live="polite"></div>`
    by('upload').onchange=e=>{
      const file=e.target.files[0]
      e.target.value=''
      if(file&&live(x)) read(x,file)
    }
    return x
  }
  function ready(x) {
    x.source=x.module.makeSource(kind,view,x.side)
    by('content').innerHTML=intro(x.source)
    notify()
    by('file').focus()
  }
  async function open() {
    if(s) return close(true)
    if(!fresh()||!prepare()) return
    const x=start()
    notify('正在打开本机对照工具…')
    try {
      const module=await import('/assets/ir-compare.mjs')
      if(!live(x)) return
      x.module=module
      ready(x)
    } catch {
      if(live(x)) {
        close(true)
        invalidate('无法载入本机曲线组件或核对计算记录，请重新打开工作台。')
      }
    }
  }
  trigger.onclick=open
  function stage(x) {
    x.revision++
    x.preview=null
    by('check').textContent=''
    const y=by('y').value
    by('parse').disabled=!y||!by('x').value
    by('use').disabled=true
    by('convert').textContent=conversion(y)
    notify()
  }
  async function read(x,file) {
    if(x.curve||x.preview) return
    const id=++x.revision
    if(file&&(!/\.(?:csv|tsv|txt)$/i.test(file.name)||file.size<=0||file.size>fileLimit)) {
      notify('请选择单个非空的 CSV、TSV 或 TXT 文件，最大 2 MiB。',true)
      return
    }
    notify('正在本页读取前几行…')
    try {
      if(file) {
        const bytes=new Uint8Array(await file.arrayBuffer())
        if(!live(x)||x.revision!==id) return
        if(bytes.length!==file.size) throw Error()
        x.bytes=bytes
      } else x.bytes=new TextEncoder().encode(x.module.exampleCurve())
    } catch {
      if(live(x)&&x.revision===id) notify('当前文件无法读取，请核对大小和权限。',true)
      return
    }
    try {
      const raw=x.module.inspectCurve(x.bytes)
      by('content').innerHTML=preview(raw,!file)
      for(const id of ['x','y','header']) by(id).onchange=()=>{if(live(x)) stage(x)}
      if(!file) {
        by('x').value='1'
        by('y').value='%T'
        by('header').checked=true
      }
      stage(x)
      if(!file) await parse(x,true)
      else by('x').focus()
    } catch(e) {
      x.bytes=null
      notify(e.message,true)
    }
  }
  const columns=()=>({x_column:Number(by('x').value),y_unit:by('y').value,header:by('header').checked})
  const sameColumns=c=>Object.entries(columns()).every(([key,v])=>c[key]===v)
  async function parse(x,demo=false) {
    stage(x)
    const id=x.revision
    by('parse').disabled=true
    notify('逐行核对单位、数值和波数顺序…')
    try {
      const c=await x.module.parseCurve(x.bytes,columns())
      if(!live(x)||id!==x.revision) return
      if(!sameColumns(c)) return stage(x)
      x.preview=c
      by('check').innerHTML=summary(c)
      by('use').disabled=false
      by('parse').disabled=false
      notify()
      if(demo) by('use').focus()
    } catch(e) {
      if(!live(x)||id!==x.revision) return
      by('parse').disabled=false
      notify(e.message,true)
    }
  }
  function apply(x) {
    if(!x.preview||!sameColumns(x.preview)) return stage(x)
    const c=x.preview,source=x.source
    x.result=x.module.compare(c,source,[])
    x.curve=c
    x.preview=x.bytes=null
    x.marks=[]
    x.points=c.descending?c.points.slice().reverse():c.points
    x.items=source.sticks.filter(b=>b.x>0)
    x.full=bounds(x.points,x.items)
    x.range=x.full
    x.point=rowIndex(c,c.points[0].line)
    x.anchor=x.points[x.point].x
    x.eligible=new Set(x.result.eligible.map(b=>b.index))
    by('content').innerHTML=graph(c,source,x.result.eligible)
    extra.innerHTML=footer(c,source)
    extra.hidden=false
    const line=by('line'),bars=by('bars')
    bind(x,line,true)
    if(x.items.length) bind(x,bars,false)
    by('by').onchange=()=>{
      by('search').value=''
      by('search').placeholder=by('by').value==='wave'?'cm⁻¹':'行号'
    }
    by('search').onkeydown=e=>{
      if(live(x)&&e.key==='Enter'&&!e.isComposing) {
        e.preventDefault()
        locate(x)
      }
    }
    render(x)
    list(x)
    line.focus()
  }
  function render(x) {
    const {line,bars,ticks}=layers(x.curve,x.range,x.points,x.items)
    by('curve').innerHTML=line
    by('sticks').innerHTML=bars
    by('axis').innerHTML=ticks
    by('zoom').textContent=x.zoom+'×'
    by('out').disabled=by('reset').disabled=x.zoom===1
    by('in').disabled=x.zoom===4096
    pins(x)
    update(x)
  }
  function pins(x) {
    by('pins').innerHTML=x.result.rows.map(({point:p,stick},i)=>visible(x.range,p.x)?
      `<span class="ic-pin${stick?' ic-paired':''}" style="left:${position(x.range,p.x)}%" title="${i+1} · 原行 ${p.line}"></span>`:'').join('')
  }
  function aria(node,i,text,length) {
    node.setAttribute('aria-valuemin','1')
    node.setAttribute('aria-valuemax',String(length))
    node.setAttribute('aria-valuenow',String(Math.max(1,i+1)))
    node.setAttribute('aria-valuetext',text)
  }
  const current=x=>x.source.sticks.find(b=>b.mode_indices.includes(getMode().index))
  function update(x) {
    const c=x.curve,a=x.points[x.point],r=x.range,b=current(x)
    const mark=x.result.rows.find(row=>row.point===a||row.point.line===a.line)
    const cursor=by('cursor'),bar=by('current')
    cursor.hidden=!visible(r,a.x)
    if(!cursor.hidden) {
      cursor.style.left=position(r,a.x)+'%'
      cursor.style.top=ordinate(r,a)+'%'
    }
    const i=x.items.indexOf(b)
    bar.hidden=i<0||!visible(r,b.x)
    if(!bar.hidden) bar.style.left=position(r,b.x)+'%'
    const active=b?nameOf(x.source,b)+' · '+wave(x.source,b):'非正波数'
    by('apoint').textContent=(cursor.hidden?'图外 · ':'')+number(a.x)
    by('bpoint').textContent=(i>=0&&bar.hidden?'图外 · ':'')+active
    aria(by('line'),x.point,`原行 ${a.line}，${a.raw_x} cm⁻¹，吸光度 ${number(a.a)}`,c.count)
    if(x.items.length) aria(by('bars'),i,active+' cm⁻¹',x.items.length)
    by('reading').innerHTML=readPoint(c,x.source,a,getMode(),b,mark)
    const pair=by('pair')
    pair.disabled=!x.eligible.has(b?.index)||mark?.stick?.index===b?.index
    pair.textContent=mark?.stick?mark.stick.index===b?.index?'已对照':'改为此棒':'与此棒对照'
    by('pin').textContent=mark?'取消标记':'标记此点'
    by('unpair').hidden=!mark?.stick
    for(const row of $$('.ic-mark',extra)) row.classList.toggle('ic-selected',Number(row.dataset.line)===a.line)
  }
  function list(x) {
    const rows=x.result.rows
    by('count').textContent=`已标记 ${rows.length} / 32 · 手选对照 ${rows.filter(r=>r.stick).length}`
    by('clear').disabled=!rows.length
    by('marks').innerHTML=marks(rows,x.source)
  }
  function setMarks(x,next) {
    const result=x.module.compare(x.curve,x.source,next)
    by('report-status').textContent=''
    stopExport(x)
    x.marks=next
    x.result=result
    list(x)
    pins(x)
    update(x)
    notify()
  }
  function change(x,line,action) {
    const existing=x.marks.find(m=>m.line===line)
    const index=action==='pair'?current(x)?.index:null
    if(existing&&(action==='remove'||action==='pin')) return setMarks(x,x.marks.filter(m=>m!==existing))
    if(existing) return setMarks(x,x.marks.map(m=>m===existing?{line,index}:m))
    if(action==='pin'||action==='pair') setMarks(x,[...x.marks,{line,index}])
  }
  function focusAt(x,wave) {
    x.anchor=wave
    if(!visible(x.range,wave)) {
      x.range=zoomed(x.full,wave,x.zoom)
      render(x)
    } else update(x)
  }
  function point(x,i) {
    by('search').value=''
    if(i!==x.point) stopExport(x)
    x.point=i
    focusAt(x,x.points[i].x)
  }
  function sync() {
    const x=s
    if(!x?.curve||!live(x)) return
    stopExport(x)
    const b=current(x)
    if(b?.x>0) focusAt(x,b.x)
    else update(x)
  }
  function locate(x,example=false) {
    const value=example?'1598':by('search').value.trim()
    const wave=Number(value),c=x.curve
    const i=example||by('by').value==='wave'?
      (/^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(value)&&wave>=c.min&&wave<=c.max?nearest(x.points,wave):null):
      (/^\d+$/.test(value)?pickLine(c,wave):null)
    if(i===null) return notify(basicLabel,true)
    point(x,i)
    if(!example&&by('by').value==='wave'&&x.points[i].x!==wave)
      notify('已定位到最近的实际采样行，未作插值或配对。')
    else notify()
    by('line').focus({preventScroll:true})
  }
  function bind(x,node,curve) {
    const values=curve?x.points:x.items
    node.onkeydown=e=>{
      if(!live(x)) return
      const i=curve?x.point:x.items.indexOf(current(x)),last=values.length-1
      const keys={ArrowLeft:i+1,ArrowRight:i-1,ArrowUp:i+1,ArrowDown:i-1,Home:last,End:0,PageUp:i+10,PageDown:i-10}
      if(!Object.hasOwn(keys,e.key)) return
      e.preventDefault()
      notify()
      const n=clamp(keys[e.key],0,last)
      if(curve) point(x,n)
      else select(values[n].mode_indices[0])
    }
    const pick=e=>{
      const box=node.getBoundingClientRect(),fraction=at(e,box),r=x.range
      const value=r.hi-fraction*(r.hi-r.lo)
      const i=nearest(values,value),p=values[i]
      if(!curve) {
        if(!visible(r,p.x)||Math.abs(position(r,p.x)/100-fraction)*box.width>10)
          return notify('请点计算棒附近，或用方向键选棒。')
        const hits=values.filter(b=>b.x===p.x),j=hits.indexOf(current(x))
        notify()
        return select(hits[(j+1)%hits.length].mode_indices[0])
      }
      if(!visible(r,p.x)) return notify('此窗口没有对应采样行，请回到全图定位。')
      if(x.point!==i) {notify();point(x,i)}
    }
    let drag=null
    node.onpointerdown=e=>{
      if(!live(x)||!e.isPrimary||e.button!==0) return
      node.focus({preventScroll:true})
      if(curve) {
        drag=e.pointerId
        node.setPointerCapture(drag)
      }
      pick(e)
    }
    node.onpointermove=e=>{if(drag===e.pointerId&&live(x)) pick(e)}
    node.onpointerup=node.onlostpointercapture=node.onpointercancel=()=>{drag=null}
  }
  async function report(x) {
    if(x.job) return
    const job=x.job=new AbortController(),button=by('download'),status=by('report-status')
    const valid=()=>x.job===job&&live(x)
    const done=()=>{x.job=null;button.disabled=false;button.innerHTML=icon('download')+'下载对照 ZIP'}
    status.textContent='正在本机复核原计算，曲线和标记不会发送。'
    button.disabled=true
    button.innerHTML=icon('spinner')+'正在复核…'
    let receipt
    try {receipt=await verify(job.signal)}
    catch(e) {
      if(!valid()) return
      if([401,403,409,422].includes(e.httpStatus)) return invalidate('原计算或预览已失效，请重新打开来源。')
      done()
      status.textContent='未能连接本机服务复核，未下载。可检查连接后重试。'
      return
    }
    if(!valid()) return
    if(receipt?.ok!==true||receipt.preview_id!==view.preview_id||receipt.source_sha256!==view.source_sha256)
      return invalidate('本机复核回执与预览不一致，请重新核对来源。')
    try {
      status.textContent='正在本页生成曲线、棒谱与标记…'
      const file=await x.module.report(x.curve,x.source,x.marks)
      if(!valid()) return
      if(!file.size||file.type!=='application/zip') throw Error()
      save(file,zipName)
      done()
      status.textContent='已生成当前整条曲线的对照包，分享前请检查原始数值。'
    } catch {
      if(!valid()) return
      done()
      status.textContent='对照包未生成，请核对数据和标记后重试。'
    }
  }
  function action(e) {
    const b=e.target.closest('[data-ic]'),x=s
    if(!b||!live(x)||b.disabled) return
    const op=b.dataset.ic,i=Number(b.dataset.i)
    try {
      if(op==='file') return by('upload').click()
      if(op==='demo') return read(x)
      if(op==='sample') return save(new Blob([x.module.exampleCurve()],{type:'text/csv;charset=utf-8'}),'MolWeave-synthetic-IR.csv')
      if(op==='change') return ready(start(x.module))
      if(op==='parse') return parse(x)
      if(op==='use') return apply(x)
      if(!x.curve) return
      notify()
      if(['in','out','reset'].includes(op)) {
        x.zoom=op==='reset'?1:clamp(x.zoom*(op==='in'?2:.5),1,4096)
        x.range=zoomed(x.full,x.anchor,x.zoom)
        render(x)
      }
      if(op==='try'||op==='locate') locate(x,op==='try')
      if(op==='clear') setMarks(x,[])
      if(['pin','pair','unpair'].includes(op)) change(x,x.points[x.point].line,op)
      if(['detach','remove','recall'].includes(op)) {
        const {point:p,stick}=x.result.rows[i]
        if(op==='recall') {
          if(stick) select(stick.mode_indices[0])
          point(x,rowIndex(x.curve,p.line))
          by('line').focus()
          by('reading').scrollIntoView({block:'center'})
        } else {
          change(x,p.line,op)
          const next=$$('[data-ic=recall]',extra)
          ;(next[i]||next.at(-1)||by('download')).focus({preventScroll:true})
        }
      }
      if(op==='download') return report(x)
    } catch(e) {notify(e.message,true)}
  }
  slot.onclick=extra.onclick=action
  return {sync,close}
}
