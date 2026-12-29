// Short-lived drill-down from a verified RDF preview. Only one chosen
// centre is requested. No trajectory or selection is stored in the project.
import { $, icon, option } from './ui.js'
import { fmt } from './rdf-view.js'

const endpoint='/api/periodic-rdf/',filename='MolWeave-rdf-neighbors.zip'
const names={shell:'本壳',inner:'内层',outside:'上沿及以外'}
const axes=['X','Y','Z']
const pageSize=8
const integer=(x,min,max=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(x)&&x>=min&&x<=max
const list=(xs,n,fn)=>Array.isArray(xs)&&xs.length===n&&xs.every(fn)
const step=(v,f)=>v.dump?v.dump.steps[f-1]:null
const firstFrame=v=>v.dump?.first??1
const check=ok=>{if(!ok) throw Error('近邻明细与当前轨迹、选点或计数不符。请重新核对。')}
const ticks=x=>BigInt(Math.round(x*1e12))

// All minimum-image components are ≤ 500 Å on the 10⁻¹² Å grid.
// Check the service's classification using exact squared distances, not
// rounded distances, epsilon-inclusive edges or a second pair calculation.
export function checkDetail(d,v,target,knownCenters) {
  const {frame,shell}=target
  const r=v.rows[shell-1],start=firstFrame(v)
  check(r&&integer(frame,start,start+v.frames-1)&&d?.preview_id===v.preview_id&&d.source_sha256===v.source_sha256&&
    typeof d.detail_id==='string'&&/^[\w-]{32}$/.test(d.detail_id)&&integer(d.expires_in,1,600)&&
    d.center===v.center&&d.neighbor===v.neighbor&&d.frame===frame&&d.shell===shell&&d.step===step(v,frame)&&
    d.lo===r.lo&&d.hi===r.hi&&d.mean===r.n)
  const ids=new Map()
  function identity(atom) {
    check(integer(atom?.row,1,v.atoms)&&(v.dump?integer(atom.id,1):atom.id===null))
    if(ids.has(atom.row)) check(ids.get(atom.row)===atom.id)
    ids.set(atom.row,atom.id)
  }
  check(list(d.centers,v.n_a,(a,i)=>{
    identity(a)
    return (!i||d.centers[i-1].row<a.row)&&
      (!knownCenters||(knownCenters[i]?.row===a.row&&knownCenters[i].id===a.id))
  }))
  check(d.center_row===(target.center_row??d.centers[0].row)&&
    d.centers.some(a=>a.row===d.center_row&&a.id===d.center_id))
  let all=0,inside=0
  check(list(d.frames,v.frames,(f,i)=>{
    if(f?.frame!==start+i||f.step!==step(v,start+i)||!integer(f.count,0,v.effective_b)||
        !integer(f.cumulative,f.count,v.effective_b)) return false
    all+=f.count
    inside+=f.cumulative
    return f.frame!==frame||(f.count===d.count&&f.cumulative===d.cumulative)
  }))
  check(all<=r.count&&inside<=r.cumulative&&(v.n_a>1||(all===r.count&&inside===r.cumulative)))
  const seen=new Set(),box=v.box.map(ticks),radius=ticks(v.radius)
  const low=(radius*BigInt(shell-1))**2n,high=(radius*BigInt(shell))**2n
  let prev=-1n,count=0,cumulative=0
  check(list(d.members,v.effective_b,(m,i)=>{
    check((v.center===v.neighbor)===ids.has(m?.row))
    identity(m)
    check(!seen.has(m.row)&&m.row!==d.center_row&&m.symbol===v.neighbor&&
      list(m.shift,3,x=>integer(x,-200001,200001))&&list(m.half,3,x=>typeof x==='boolean')&&
      list(m.delta,3,x=>Number.isFinite(x)&&Math.abs(x)<=500&&Number(ticks(x))/1e12===x)&&Number.isFinite(m.distance)&&m.distance>0)
    seen.add(m.row)
    const squared=m.delta.reduce((sum,value,k)=>{
      const span=ticks(Math.abs(value))*2n
      check(span<=box[k]&&m.half[k]===(span===box[k])&&(!m.half[k]||value*m.shift[k]<=0))
      return sum+ticks(value)**2n
    },0n)
    check(squared>0n&&(squared>prev||(squared===prev&&m.row>d.members[i-1].row))&&
      Math.abs(Math.hypot(...m.delta)-m.distance)<=8*Number.EPSILON*m.distance)
    prev=squared
    const scaled=squared*BigInt(v.bins)**2n
    const region=scaled<low?'inner':scaled<high?'shell':'outside'
    if(region==='shell') count++
    const local=region==='outside'?null:2+cumulative++
    return m.region===region&&m.local_row===local
  }))
  if(v.dump) {
    const ordered=Array.from(ids).sort((a,b)=>a[0]-b[0])
    check(ordered.every((a,i)=>i===0||ordered[i-1][1]<a[1]))
  }
  check(count===d.count&&cumulative===d.cumulative)
  return d
}

const frameText=(frame,t)=>'原帧 '+frame+(t===null?'':' · 步 '+t)
const atomText=(symbol,row,id)=>symbol+(id===null?'　原子行 '+row:'　ID '+id+' · 行 '+row)
const button=(id,text,extras='',style='text')=>
  `<button type="button" class="${style}" data-rn="${id}" ${extras}>${text}</button>`

function controls(v) {
  const first=firstFrame(v),last=first+v.frames-1
  const field=(id,name,min,max)=>`<label>${name}
    <input id="rn-${id}" type="number" step="1" min="${min}" max="${max}" value="${min}" inputmode="numeric" autocomplete="off"></label>`
  return `<div class="rn-tools">
    <label>中心 ${v.center} · ${v.dump?'ID 与行':'原子行'}<select id="rn-center" disabled><option value="">读取中…</option></select></label>
    ${field('shell','壳号 · 共 '+v.bins,1,v.bins)}
    ${field('frame','原帧 · '+first+'–'+last,first,last)}
  </div>
  <input type="range" id="rn-slider" step="1" min="${first}" max="${last}" aria-label="按原帧查看此中心的近邻">
  <div id="rn-status" role="status"></div>
  <div id="rn-progress" hidden>${icon('spinner')}<span></span>${button('stop','取消等待')}</div>
  <div id="rn-recover" hidden>${button('retry','重新读取','','outline')}${button('edit','返回计算条件')}</div>
  <div id="rn-ready" hidden>
    <div id="rn-title" aria-live="polite"></div>
    <div class="rn-scope">
      <div id="rn-read"></div>
      <div>
        <div id="rn-chart"></div>
      </div>
    </div>
    <div class="row between wrap rn-filter">
      <label>筛选目标<select id="rn-kind">${option('all','全部目标')+Object.entries(names).map(([k,s])=>option(k,s)).join('')+option('image','有整盒平移')}</select></label>
      <label class="check"><input type="checkbox" id="rn-precise" autocomplete="off">展开数值精度</label>
    </div>
    <div id="rn-table"></div>
    <small>${v.dump?'行号按原子 ID 升序。':'行号为每帧原子行序。'} 局部 XYZ 的中心为行 1（VMD 索引 0）。横线表示未写入 XYZ。</small>
    <details><summary>怎样看位移与边界？</summary>
      <p>最小镜像位移 Δ = 目标原坐标 − 中心原坐标 + 整盒平移 × 各轴盒长。例如 X −1 表示目标减去一个 X 方向盒长，不代表已知穿越路径。</p>
      <p>恰逢半盒时保留原差符号，选择平移绝对值较小的镜像。按换算后坐标的距离平方判定 [下沿, 上沿)，显示值相同仍可能跨界。计入分子内目标，同元素排除自身且按方向计数。</p>
      <p>图中每个原帧等权，计数未按时间插值。局部几何不能据以推断成键、配位寿命或实验结果。</p>
    </details>
    <div class="rn-delivery">
      <label class="check"><input type="checkbox" id="rn-share" autocomplete="off">
        <span><strong>单帧近邻</strong>　确认导出本帧中心和上沿内近邻的相对坐标、全部目标（含外层）的位移与编号、逐帧计数、映射和摘要。
        <small>局部包不含整条轨迹，请自行保留源文件。筛选只影响屏幕显示。</small></span></label>
      ${button('download',icon('download',16)+'下载近邻 ZIP','disabled','primary')}
    </div>
    <details><summary>用 VMD 查看此帧最近镜像</summary>
      <p>完整解压近邻包并核对校验清单与脚本。在空白 VMD 会话打开 Extensions → Tk Console，切到解压目录，自行执行 <code>source view.tcl</code>。工作台不会运行脚本。</p>
      <p>也可以单独载入 <code>neighbors.xyz</code>。中心置零，目标按最近镜像排放。XYZ 不保留原盒、ID 和完整轨迹。VMD 原子索引为局部行号减 1。定量请查 CSV，查看器猜测的连线不代表化学键。</p>
    </details>
  </div>`
}

const num=(value,precise)=>precise?String(value):fmt(value,8)
export function reading(d) {
  return `<dl>
    <div><dt>本帧此中心 · 本壳</dt><dd>${d.count} 个</dd></div>
    <div><dt>本帧此中心 · 上沿内</dt><dd>${d.cumulative} 个</dd></div>
    <div><dt>选段所有中心 · 上沿内均值</dt><dd title="${d.mean}">${fmt(d.mean,9)} 个 / 中心</dd></div>
  </dl>`
}

// Keep columns individually legible on narrow screens. The slider and
// numeric input still address the entire selection, in source frame numbers.
function chartFrames(d) {
  const n=d.frames.length,pages=Math.ceil(n/50)
  const page=Math.floor((d.frame-d.frames[0].frame)*pages/n)
  return d.frames.slice(Math.ceil(page*n/pages),Math.ceil((page+1)*n/pages))
}
export function frameChart(d) {
  const items=chartFrames(d),n=items.length,i=d.frame-items[0].frame
  const peak=Math.max(...items.map(f=>f.cumulative)),max=peak||1
  const pad=.09
  const path=key=>items.map((f,k)=>f[key]?`M${k+pad} 100v-${100*f[key]/max}h${1-pad*2}V100Z`:'').join('')
  const scope=n<d.frames.length?'本图为 '+d.frames.length+' 帧中的 '+n+' 帧。上方滑杆可浏览整个选段。':''
  return `<div class="row between wrap"><small>此中心计数 · 点图选帧</small><small>图内最高 ${peak} 个</small></div>
    <svg viewBox="0 0 ${n} 100" preserveAspectRatio="none" role="img"
      aria-label="本壳及上沿内个数，原帧 ${items[0].frame} 至 ${items.at(-1).frame}。用上方滑杆读取">
      <path fill="var(--rdf-blue)" fill-opacity=".26" d="${path('cumulative')}"/>
      <path fill="var(--teal)" d="${path('count')}"/>
      <path fill="none" stroke="var(--ink)" stroke-width="2" vector-effect="non-scaling-stroke" d="M${i+.5} 0V100"/>
    </svg>
    <div class="row between"><small>${items[0].frame}</small>
    <small><span class="rdf-g">绿色为本壳</span> · 总高为上沿内</small><small>${items.at(-1).frame}</small></div>
    ${scope?`<small>${scope}</small>`:''}`
}

function shifts(m) {
  const axesText=m.shift.map((x,i)=>x?axes[i]+' '+(x<0?'−':'+')+Math.abs(x):'').filter(Boolean)
  const half=axes.filter((_,i)=>m.half[i])
  return (axesText.join('，')||'无')+(half.length?`<small>半盒 ${half.join('、')} 平局</small>`:'')
}

export function memberTable(d,filter,page,precise=false) {
  const members=d.members.filter(m=>filter==='all'||m.region===filter||(filter==='image'&&m.shift.some(Boolean)))
  const pages=Math.max(1,Math.ceil(members.length/pageSize))
  const rows=members.slice(page*pageSize,(page+1)*pageSize)
  const header=`<div class="row between wrap"><small>显示 ${members.length} / ${d.members.length} 个目标 · 按距离排序${pages>1?' · 本页 '+(page*pageSize+1)+'–'+(page*pageSize+rows.length):''}</small>
    ${pages===1?'':`<div class="row">${button('prev','上一页',page===0?'disabled':'')}
    <span>${page+1} / ${pages}</span>${button('next','下一页',page+1===pages?'disabled':'')}</div>`}</div>`
  if(!rows.length) return header+'<p>此筛选没有目标。切换到「全部目标」可查其他距离。</p>'
  const cell=(label,text)=>`<td data-label="${label}">${text}</td>`
  return header+`<table class="rn-members" aria-label="本帧目标原子和最近镜像">
    <thead><tr><th scope="col">目标${d.step===null?' · 原子行':' · ID 与行'}</th><th scope="col">位置</th>
    <th scope="col">距离 / Å</th><th scope="col">Δx，Δy，Δz / Å</th><th scope="col">平移 / 盒</th><th scope="col">局部行</th></tr></thead>
    <tbody>${rows.map(m=>`<tr data-region="${m.region}">
      <th scope="row">${atomText(m.symbol,m.row,m.id)}</th>${cell('位置',names[m.region])}
      ${cell('距离 / Å',num(m.distance,precise))}
      ${cell('位移 / Å',m.delta.map(x=>num(x,precise)).join('，'))}
      ${cell('平移 / 盒',shifts(m))}${cell('局部行',m.local_row?m.local_row+'<small>VMD '+(m.local_row-1)+'</small>':'—')}
    </tr>`).join('')}</tbody></table>`
}

export function mountNeighbors({root,v,q,api,downloadPath,selectShell,currentShell,valid,back}) {
  const get=k=>$('#rn-'+k,root)
  const action=k=>$('[data-rn="'+k+'"]',root)
  const first=firstFrame(v),last=first+v.frames-1
  let shell=1,centers=null,detail=null,page=0,dead=false
  let version=0,op=null,delay=null,expiry=null,deadline=0,expires=0,reveal=false
  const usable=()=>!dead&&root.open&&root.isConnected&&valid()
  const current=rev=>version===rev&&usable()
  const target=()=>{
    const frame=get('frame').valueAsNumber,number=get('shell').valueAsNumber
    if(!integer(number,1,v.bins)||number!==shell||shell!==currentShell()) throw Error('请输入 1–'+v.bins+' 的整数壳号。')
    if(!integer(frame,first,last)) throw Error('请输入 '+first+'–'+last+' 的整数原帧号。')
    if(!centers) return {frame,shell}
    const row=Number(get('center').value)
    if(!centers.some(a=>a.row===row)) throw Error('请重新选择中心原子。')
    return {frame,shell,center_row:row}
  }
  function message(text='',error=false,retry=false) {
    get('status').textContent=text
    get('status').classList.toggle('rdf-error',error)
    get('recover').hidden=!retry
  }
  function progress(text='') {
    get('progress').hidden=!text
    $('span',get('progress')).textContent=text
    get('panel').setAttribute('aria-busy',String(Boolean(text)))
  }
  function clear() {
    version++
    clearTimeout(delay)
    clearTimeout(expiry)
    delay=expiry=detail=null
    get('share').checked=false
    get('share').disabled=false
    action('download').disabled=true
    get('ready').hidden=true
    for(const id of ['title','chart','read','table']) get(id).replaceChildren()
    progress()
    message()
  }
  function cancel() {
    op?.abort()
    op=null
    clear()
  }
  function expire() {
    if(!detail||Date.now()<expires&&performance.now()<deadline) return false
    cancel()
    message('近邻明细已过期。请重新读取，主图失效时请返回计算条件。',true,true)
    return true
  }
  function table() {
    get('table').innerHTML=memberTable(detail,get('kind').value,page,get('precise').checked)
  }
  function show(d) {
    detail=d
    if(!centers) {
      centers=d.centers
      get('center').innerHTML=centers.map(a=>option(a.row,a.id===null?String(a.row):a.id+' · 行 '+a.row,d.center_row)).join('')
      get('center').disabled=centers.length===1
    }
    const ms=d.expires_in*1000
    expires=Date.now()+ms
    deadline=performance.now()+ms
    expiry=setTimeout(()=>{if(!dead&&detail===d) expire()},ms+5)
    page=0
    get('title').textContent=frameText(d.frame,d.step)+'　'+atomText(d.center,d.center_row,d.center_id)+
      ' → '+d.neighbor+'　· 第 '+d.shell+' 壳 ['+d.lo+', '+d.hi+') Å'
    get('read').innerHTML=reading(d)
    get('chart').innerHTML=frameChart(d)
    table()
    get('ready').hidden=false
    message()
    progress()
    if(reveal&&root.contains(document.activeElement)) root.scrollIntoView({block:'start'})
    reveal=false
  }
  function coordinates() {
    const wanted=target()
    check(detail&&detail.frame===wanted.frame&&detail.shell===wanted.shell&&detail.center_row===wanted.center_row)
    return {...q,preview_id:v.preview_id,detail:wanted,detail_id:detail.detail_id,include_coordinates:true}
  }
  function problem(e) {
    clear()
    if(e.httpStatus===403) return back('本机服务会话已失效，请重新打开工作台并核对输入。')
    const messageText=e.message||'未能读取本帧。'
    message(messageText+(e.httpStatus===409?' 若主图已过期，请返回计算条件并重新确认。':''),true,true)
    action('retry').focus({preventScroll:true})
    get('status').scrollIntoView({block:'nearest'})
  }
  // An editor owns one detail at a time. A new choice immediately drops
  // the old content and permission. Serialize requests and keep only the
  // newest pending choice so a slider drag can't race the service slot.
  async function load(rev) {
    if(!current(rev)) return
    if(op) {delay=setTimeout(()=>load(rev),80);return}
    delay=null
    const handle=op=new AbortController()
    try {
      const t=target()
      const response=await api(endpoint+'view',{...q,preview_id:v.preview_id,detail:t},false,handle.signal)
      if(!current(rev)) return
      check(JSON.stringify(t)===JSON.stringify(target()))
      show(checkDetail(response,v,t,centers))
    } catch(e) {
      if(current(rev)) problem(e)
    } finally {if(op===handle) op=null}
  }
  function queue(ms=160) {
    clear()
    try {
      const t=target()
      get('slider').value=t.frame
      get('slider').setAttribute('aria-valuetext',frameText(t.frame,step(v,t.frame)))
      progress('正在读取第 '+t.shell+' 壳 · '+frameText(t.frame,step(v,t.frame))+'…')
      const rev=version
      delay=setTimeout(()=>load(rev),ms)
    } catch(e) {message(e.message,true)}
  }
  async function download() {
    if(op||!detail||!get('share').checked||expire()) return
    const rev=version,handle=op=new AbortController()
    get('share').checked=false
    get('share').disabled=true
    action('download').disabled=true
    progress('正在复核这一个中心和原帧…')
    try {
      const body=coordinates()
      const blob=await api(endpoint+'download',body,{attachment:filename},handle.signal)
      const magic=blob.size>4&&new DataView(await blob.slice(0,4).arrayBuffer()).getUint32(0)
      if(!current(rev)||expire()) return
      coordinates()
      if(magic!==0x504b0304) throw Error('没有收到有效的近邻 ZIP。请重新读取。')
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,filename)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      progress()
      message('已请求下载此帧近邻包。请另存原文件，以便追溯和复算。')
    } catch(e) {
      if(current(rev)) problem(e)
    } finally {
      if(op===handle) op=null
      if(!dead&&version===rev&&get('share')) {
        get('share').disabled=false
        get('share').focus({preventScroll:true})
      }
    }
  }
  function slide(frame) {
    get('frame').value=frame
    queue()
  }
  function change(node) {
    if(node===get('center')||node===get('frame')) queue()
    if(node===get('slider')) slide(node.valueAsNumber)
    if(node===get('shell')) {
      const n=node.valueAsNumber
      if(integer(n,1,v.bins)&&n!==shell) selectShell(n)
      else queue()
    }
  }
  function clicked(e) {
    if(!usable()||expire()) return
    const button=e.target.closest('button[data-rn]'),id=button?.dataset.rn
    if(id==='stop') {
      cancel()
      message('已取消本次读取或下载。',false,true)
      action('retry').focus()
    }
    if(id==='retry') {get('frame').focus({preventScroll:true});queue(0)}
    if(id==='edit') return back()
    if(!detail) return
    if(id==='download') return download()
    if(id==='prev'||id==='next') {
      page+=id==='prev'?-1:1
      table()
      const b=action(id)
      if(b) (b.disabled?action(id==='next'?'prev':'next'):b).focus()
    }
    const plot=e.target.closest('#rn-chart svg')
    if(plot) {
      const b=plot.getBoundingClientRect()
      const items=chartFrames(detail)
      if(b.width>0) {
        const k=Math.floor((e.clientX-b.left)*items.length/b.width)
        slide(items[Math.min(items.length-1,Math.max(0,k))].frame)
      }
      get('slider').focus({preventScroll:true})
    }
  }
  root.onclick=clicked
  root.oninput=e=>{
    if(!usable()||expire()) return
    const node=e.target
    if(detail&&node===get('share')) action('download').disabled=!node.checked
    else if(detail&&(node===get('kind')||node===get('precise'))) {page=0;table()}
    else change(node)
  }
  root.ontoggle=()=>{
    if(dead) return
    // A rapid collapse and reopen may deliver one coalesced toggle.
    if(get('ready')) cancel()
    centers=null
    get('panel').replaceChildren()
    if(!usable()) return
    reveal=true
    get('panel').innerHTML=controls(v)
    get('shell').value=shell
    queue(0)
  }
  return {
    setShell(n) {
      if(shell===n&&(!root.open||!get('ready')||get('shell').valueAsNumber===n)) return
      shell=n
      get('shell-name').textContent='第 '+shell+' 壳'
      if(root.open&&get('ready')&&usable()) {
        if(get('shell').valueAsNumber!==shell) get('shell').value=shell
        queue()
      }
    },
    busy:()=>Boolean(op||delay),
    destroy() {
      dead=true
      op?.abort()
      clearTimeout(delay)
      clearTimeout(expiry)
      root.ontoggle=root.oninput=root.onclick=null
      centers=detail=op=null
    }
  }
}
