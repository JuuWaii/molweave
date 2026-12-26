import { dropStructure, structureActions } from './neighbor-structure.js'
import { $, option } from './ui.js'
import { Scene } from './scene.js'
import { trajectoryExample } from './trajectory.js'
import { savedTrajectory, trajectorySource } from './trajectory-batch.js'
import { controls, framePage, results, showCutoff, showFrame, showTable } from './neighbor-view.js'

const integer=(v,n)=>Number.isInteger(v)&&v>=1&&v<=n
const length=(v,n)=>Array.isArray(v)&&v.length===n
const distance=v=>Number.isFinite(v)&&v>=0
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const validRadii=values=>Array.isArray(values)&&values.length>=1&&values.length<=3&&
  values.every((v,i)=>Number.isFinite(v)&&v>(values[i-1]??0)&&v<=1e6)

export function parseCutoffs(value) {
  if(value.length>256) return
  const parts=value.trim().split(/\s*[,，、]\s*|\s+/)
  if(parts.some(s=>!/^\+?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(s))) return
  const values=parts.map(Number)
  if(validRadii(values)) return values
}
function sourceKey(r,raw) {
  return {plan_id:r.plan_id,run_id:r.run_id,system_id:r.system_id,trajectory_sha256:raw.sha256}
}
export function neighborExample(p,boot,r,raw) {
  const demo=trajectoryExample(p,boot),sample=demo?.neighbors
  if(demo===boot.xtb_trajectory_example&&sample&&r.system_id===demo.system_id&&
    raw.sha256===sample.trajectory_sha256&&validRadii(sample.cutoffs)) return sample
}
function candidates(st,center,element) {
  return st.atoms.flatMap((a,i)=>a.element===element&&i+1!==center?[i+1]:[])
}

// Validate the local service's identity, cutoff order and coverage. Never recompute
// distances from a rendered structure, aligned frame or formatted number.
export function checkedNeighbors(data,request,{st,count}) {
  const {center,element,cutoffs}=request
  if(!data||!Object.keys(request).every(k=>same(data[k],request[k]))||
    typeof data.preview_id!=='string'||!/^[A-Za-z0-9_-]{32}$/.test(data.preview_id)||
    !validRadii(cutoffs)||!integer(center,st.atoms.length)||!/^[A-Z][a-z]?$/.test(element)||
    data.center_element!==st.atoms[center-1].element||data.atom_count!==st.atoms.length||
    data.frame_count!==count||!length(data.frames,count)||!length(data.summaries,cutoffs.length)||
    !Array.isArray(data.warnings)||!data.warnings.every(w=>typeof w==='string')) return false
  const ids=new Set(candidates(st,center,element))
  if(!ids.size||ids.size!==data.candidate_count) return false
  const {frames}=data
  if(!frames.every((f,i)=>f?.frame===i+1&&ids.has(f.nearest_atom)&&distance(f.nearest_distance)&&
    length(f.counts,cutoffs.length)&&length(f.changed,cutoffs.length)&&
    f.counts.every((n,k)=>Number.isInteger(n)&&n>=(f.counts[k-1]??0)&&n<=ids.size&&
      (n>0)===(f.nearest_distance<=cutoffs[k])&&typeof f.changed[k]==='boolean'&&
      (i===0?!f.changed[k]:n!==frames[i-1].counts[k]?f.changed[k]:!f.changed[k]||n>0&&n<ids.size)))) return false
  return data.summaries.every((s,k)=>{
    if(s?.cutoff!==cutoffs[k]) return false
    const hist=new Map()
    let sum=0,changes=0,swaps=0
    for(const [i,f] of frames.entries()) {
      const n=f.counts[k]
      hist.set(n,(hist.get(n)||0)+1)
      sum+=n
      if(f.changed[k]) {
        changes++
        if(n===frames[i-1].counts[k]) swaps++
      }
    }
    const bins=[...hist.keys()].sort((a,b)=>a-b)
    return s.mean_count===sum/count&&s.changes===changes&&s.same_count_changes===swaps&&
      s.min_count===bins[0]&&s.max_count===bins.at(-1)&&s.empty_frames===(hist.get(0)||0)&&
      length(s.histogram,bins.length)&&s.histogram.every((b,i)=>b?.count===bins[i]&&
        b.frames===hist.get(b.count)&&b.fraction===b.frames/count)
  })
}
export function checkedNeighborPage(page,data,st,{section,offset,frame=null}) {
  const {frame_count:n,candidate_count:total,cutoffs}=data
  if(!page||page.preview_id!==data.preview_id||page.run_id!==data.run_id||
    page.section!==section||page.frame!==frame||page.total!==total||page.offset!==offset||
    !Number.isInteger(offset)||offset<0||offset>=total||offset%50||
    !length(page.rows,Math.min(50,total-offset))) return false
  const ids=candidates(st,data.center,data.element)
  if(section==='atoms'&&frame===null) {
    return page.rows.every((r,i)=>r?.atom===ids[i+offset]&&length(r.occurrences,cutoffs.length)&&
      length(r.fractions,cutoffs.length)&&r.occurrences.every((v,k)=>Number.isInteger(v)&&v>=
        (r.occurrences[k-1]??0)&&v<=n&&r.fractions[k]===v/n))
  }
  if(section!=='frame'||!integer(frame,n)) return false
  const f=data.frames[frame-1],seen=new Set(),valid=new Set(ids)
  return page.rows.every((r,i)=>{
    const prev=page.rows[i-1]
    if(!valid.has(r?.atom)||seen.has(r.atom)||!distance(r.distance)||
      (prev&&(r.distance<prev.distance||r.distance===prev.distance&&r.atom<prev.atom))||
      (!i&&!offset&&(r.atom!==f.nearest_atom||r.distance!==f.nearest_distance))) return false
    seen.add(r.atom)
    return length(r.inside,cutoffs.length)&&r.inside.every((inside,k)=>
      inside===(r.distance<=cutoffs[k])&&inside===(offset+i<f.counts[k]))
  })
}

const button=action=>$('[data-act=neighbor'+action+']')
const centerField=()=>$('#neighbor-center')
const elementField=()=>$('#neighbor-element')
const radiiField=()=>$('#neighbor-cutoffs')
const read=()=>({center:/^\d+$/.test(centerField().value.trim())?Number(centerField().value):0,
  element:elementField().value,cutoffs:parseCutoffs(radiiField().value)})
const note=message=>{$('#neighbor-note').textContent=message}
const invalid='轨迹或参数有变化，请重新打开这条轨迹。'

export function neighborController({state,api,endpoint,busy,dialog,downloadPath,openBatch}) {
  let active
  function destroy() {
    if(active) dropStructure(active)
    active?.scene?.destroy()
    active=null
  }
  function reset(c) {
    dropStructure(c)
    c.camera=null
    c.version++
    c.request=c.data=c.page=null
    c.ids=[]
    c.recentMembers=[]
    $('#neighbor-result').replaceChildren()
    button('Preview').textContent='本机统计'
  }
  function update(c,sample) {
    if(c!==active) return
    reset(c)
    const {atoms}=c.source.st
    const {center,cutoffs,element}=read(),valid=integer(center,atoms.length)
    const symbol=valid?atoms[center-1].element:''
    $('#neighbor-symbol').textContent=symbol?symbol+center:''
    c.scene?.highlight(valid?[center-1]:[])
    if(c.lastCenter!==center||sample) {
      c.lastCenter=center
      const options=[...c.elements].map(([e,n])=>[e,n-Number(e===symbol)]).filter(([,n])=>n)
      elementField().innerHTML=option('','请选择')+options.map(([e,n])=>option(e,e+' · '+n+' 个',sample?.element||element)).join('')
    }
    const wrongCenter=!valid&&!!centerField().value
    const wrongRadii=!cutoffs&&!!radiiField().value.trim()
    const ready=Boolean(valid&&cutoffs&&elementField().value)
    centerField().setAttribute('aria-invalid',String(wrongCenter))
    radiiField().setAttribute('aria-invalid',String(wrongRadii))
    button('Preview').disabled=!ready
    note(wrongCenter?`中心原子编号应为 1 至 ${atoms.length} 的整数。`:
      radiiField().value.length>256?'截断距离输入过长，请缩短至 256 个字符以内。':
      wrongRadii?'请填 1–3 个严格递增的正数，每个不超过 1000000 Å，用空格或逗号分隔。':
      sample?'手工初猜示例，截断仅供演示。请核对条件，再点「本机统计」。':
      '逐原帧统计距离 ≤ 截断的原子，排除中心。非周期几何统计，不判断成键，不写入项目。')
  }
  function current(c) {
    if(!c||active!==c||!$('#neighbor-result')||state.project!==c.p||c.p.id!==c.id||
       c.p.results[c.index]!==c.r) return false
    const source=savedTrajectory(c.p,c.r)
    return source&&source.st===c.source.st&&source.count===c.source.count&&
      same(sourceKey(c.r,source.raw),c.key)&&(!c.request||same(c.request,{...c.key,...read()}))
  }
  function invalidate(c,message) {
    if(active!==c||!$('#neighbor-result')) return
    reset(c)
    note(message)
    if(!current(c)) button('Preview').disabled=true
  }
  function ensure(c) {
    if(current(c)) return true
    invalidate(c,invalid)
    return false
  }
  function open(index) {
    const p=state.project,r=p.results[index],source=savedTrajectory(p,r)
    if(!source) throw Error(invalid)
    const elements=new Map()
    for(const a of source.st.atoms) {
      if(typeof a.element!=='string'||!/^[A-Z][a-z]?$/.test(a.element)) throw Error(invalid)
      elements.set(a.element,(elements.get(a.element)||0)+1)
    }
    const c={p,r,index,id:p.id,source,elements,version:0,key:sourceKey(r,source.raw),
      example:neighborExample(p,state.boot,r,source.raw),limit:trajectorySource(p,r)?.limit}
    dialog('按距离统计近邻',controls(c),'neighbor-modal')
    active=c
    const fields=$('#neighbor-inputs')
    fields.oninput=()=>update(c)
    fields.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing&&e.target.matches('input')) {
        e.preventDefault()
        button('Preview').click()
      }
    }
    update(c)
    centerField().focus({preventScroll:true})
  }
  function pick(c) {
    const area=$('#neighbor-picker')
    area.hidden=!area.hidden
    button('Pick').setAttribute('aria-expanded',String(!area.hidden))
    if(!area.hidden&&!c.scene) {
      c.scene=new Scene($('.scene',area),id=>{
        if(active!==c) return
        centerField().value=read().center===id?'':id
        update(c)
      })
      c.scene.set(c.source.st,'<b>参考结构 · 点选中心</b>','','')
      c.scene.labels=c.source.st.atoms.length<=12
      c.scene.zoomBy(1.2)
      const n=read().center
      c.scene.highlight(integer(n,c.source.st.atoms.length)?[n-1]:[])
    }
  }
  function locate(c,frame) {
    if(active!==c||!c.data||!integer(frame,c.data.frame_count)) return
    if(frame!==c.frame) {dropStructure(c);c.pageRequest=null}
    c.frame=frame
    if(c.section!=='atoms') {
      c.section='frames'
      c.offset=Math.floor((frame-1)/framePage)*framePage
      c.page=null
    }
    showFrame(c)
  }
  function present(c,data) {
    if(!checkedNeighbors(data,c.request,c.source)) throw Error('统计与原始轨迹或条件无法核对。')
    Object.assign(c,{data,frame:1,k:0,offset:0,section:'frames'})
    if(c.scene&&!$('#neighbor-picker').hidden) pick(c)
    button('Preview').textContent='重新统计'
    note('仅统计非周期几何近邻，不推断成键或配位。帧号表示输入顺序，不代表时间。改动条件将清除统计与选帧。')
    $('#neighbor-result').innerHTML=results(c)
    $('#neighbor-graph').onclick=e=>{
      const {left,width}=$('#neighbor-graph svg').getBoundingClientRect()
      if(width>0) locate(c,Math.max(1,Math.min(data.frame_count,Math.floor((e.clientX-left)*data.frame_count/width)+1)))
    }
    $('#neighbor-range').oninput=e=>locate(c,Number(e.target.value))
    const input=$('#neighbor-frame')
    function jump() {
      const frame=input.valueAsNumber
      if(integer(frame,data.frame_count)) locate(c,frame)
      else {
        input.value=c.frame
        $('#neighbor-error').textContent=`请输入 1 至 ${data.frame_count} 的整数。已保留原帧 ${c.frame}。`
      }
    }
    input.oninput=()=>dropStructure(c)
    input.onchange=jump
    input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();jump()}}
    showCutoff(c)
  }
  async function fetchPart(c,kind,params={}) {
    const preview=kind==='preview',zip=kind==='download'
    if(!ensure(c)) return
    if(preview) {
      reset(c)
      c.request={...c.key,...read()}
    } else if(!c.data) return
    const version=c.version
    if(kind==='page') c.pageRequest=params
    const stale=()=>c.version!==version||kind==='page'&&c.pageRequest!==params
    const payload=preview?c.request:{...c.request,preview_id:c.data.preview_id,...params}
    const trigger=document.activeElement
    await busy(preview?'正在核对原始轨迹并统计…':zip?'正在生成近邻摘要…':'正在读取明细…',async()=>{
      try {
        const data=await api(endpoint('/neighbors/'+kind),payload,zip)
        if(zip&&(data.size<22||await data.slice(0,2).text()!=='PK')) throw Error('摘要 ZIP 无效。')
        if(stale()||!ensure(c)) return
        if(preview) present(c,data)
        else if(zip) {
          const url=URL.createObjectURL(data)
          downloadPath(url,'neighbors.zip')
          setTimeout(()=>URL.revokeObjectURL(url),30000)
        } else {
          if(!checkedNeighborPage(data,c.data,c.source.st,params)) throw Error('明细与本次统计无法核对。')
          // Retain only two explicitly viewed first pages. A comparison
          // needs both complete neighborhoods, never another implicit POST.
          if(data.section==='frame'&&!data.offset)
            c.recentMembers=[data,...c.recentMembers.filter(p=>p.frame!==data.frame).slice(0,1)]
          Object.assign(c,{section:params.section,offset:params.offset,page:data})
          showTable(c)
        }
      } catch(error) {
        if(stale()||active!==c) return
        invalidate(c,error.message+' 请核对条件并重新统计。')
        throw error
      }
    })
    if(active===c&&!stale()&&c.data) {
      const target=preview?$('#neighbor-heading'):trigger?.matches('button:enabled')?trigger:
        $('#neighbor-tabs [aria-pressed=true]')
      target.focus({preventScroll:true})
      if(preview) target.scrollIntoView({block:'nearest'})
    }
  }
  function table(c,section,offset=0) {
    if(section==='frames') {
      c.section=section
      c.page=null
      c.offset=offset
      return showTable(c)
    }
    return fetchPart(c,'page',{section,offset,...(section==='frame'?{frame:c.frame}:{})})
  }
  const step=(c,n)=>table(c,c.section,c.offset+n*(c.section==='frames'?framePage:50))
  const action=fn=>button=>{
    const c=active
    if(c?.data&&ensure(c)) return fn(c,button.dataset)
  }
  const swap=c=>{
    const swaps=c.data.frames.filter((f,i)=>f.changed[c.k]&&f.counts[c.k]===c.data.frames[i-1].counts[c.k])
    return (swaps.find(f=>f.frame>c.frame)||swaps[0])?.frame
  }
  return {destroy,actions:{
    ...structureActions({state,api,endpoint,busy,downloadPath,ensure,invalidate,locate,swap,action}),
    neighborOpen:b=>open(Number(b.dataset.i)),
    neighborPick:()=>pick(active),
    neighborExample:()=>{
      const c=active
      if(!c?.example||!ensure(c)) return
      centerField().value=c.example.center
      radiiField().value=c.example.cutoffs.join('  ')
      update(c,c.example)
    },
    neighborPreview:()=>fetchPart(active,'preview'),
    neighborZip:action(c=>fetchPart(c,'download')),
    neighborRadius:action((c,{i})=>{
      if(Number(i)!==c.k) dropStructure(c)
      c.k=Number(i)
      showCutoff(c)
    }),
    neighborPrev:action(c=>locate(c,c.frame-1)),
    neighborNext:action(c=>locate(c,c.frame+1)),
    neighborFrame:action((c,{i})=>{
      locate(c,Number(i))
      $('#neighbor-range').focus()
    }),
    neighborSwap:action(c=>locate(c,swap(c))),
    neighborTable:action((c,{section})=>table(c,section,section==='frames'?Math.floor((c.frame-1)/framePage)*framePage:0)),
    neighborBack:action(c=>step(c,-1)),
    neighborMore:action(c=>step(c,1)),
    neighborToggle:action(c=>{
      const i=c.ids.indexOf(c.frame)
      if(i>=0) c.ids.splice(i,1)
      else if(c.ids.length<c.limit) c.ids.push(c.frame)
      showFrame(c)
    }),
    neighborBatch:action(c=>{
      if(c.ids.length>=2&&c.ids.length<=c.limit&&trajectorySource(c.p,c.r)?.limit===c.limit)
        openBatch(c.index,[...c.ids])
    })
  }}
}
