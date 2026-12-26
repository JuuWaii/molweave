import { $, btn } from './ui.js'
import { atomStyles, cameraStart, checkedStructure, comparisonText, detailAtom, diagram,
  legend, structureImage, structureSVG, viewText } from './neighbor-figure.js'

const launcher=()=>$('[data-act=neighborStructure]')
const orbit=()=>$('#neighbor-orbit')
const focusField=()=>$('#neighbor-focus')
const message='当前结构与原始帧、统计条件或视角无法核对。'
const angle=n=>Math.round(((n%360+540)%360-180)*10)/10
const xyz=point=>point.map(v=>`<span class="near-coordinate">${v}</span>`).join('，')
const userFocus=()=>{
  const value=focusField()?.value.trim()
  return !value?null:/^\d+$/.test(value)?Number(value):NaN
}
function goodFocus(c,id) {
  return id===null||Number.isInteger(id)&&id!==c.data.center&&c.source.st.atoms[id-1]?.element===c.data.element
}

function editor(s) {
  return `<div class="row between wrap">
    <h3>原帧 ${s.frame} · ${s.center_element}${s.center} 周围的 ${s.element} · ≤ ${s.cutoff} Å</h3>
    ${btn('neighborHide','收起结构','close','text')}</div>
    <div id="neighbor-picture"></div>
    <div class="neighbor-focus-row">
      <label for="neighbor-focus">指定 ${s.element} 原子</label>
      <input id="neighbor-focus" inputmode="numeric" autocomplete="off" aria-describedby="neighbor-focus-note"
        placeholder="原子编号" value="${s.focus_atom??''}">
      ${btn('neighborFocus','定位','search','outline')}
      ${btn('neighborNearest','最近候选','','text')}
    </div><small id="neighbor-focus-note" role="status"></small>`
}

function atomDetail(s) {
  const a=detailAtom(s)
  return `<div class="neighbor-facts">
    <strong>${s.count} 个近邻</strong>
    <p>${s.previous_frame?`原帧 ${s.previous_frame} 有 ${s.previous_count} 个近邻<br>进入 ${s.entered}，离开 ${s.left}，仍在内 ${s.retained}`:comparisonText(s)}</p>
    <div class="near-atom-detail">
      <b>${s.focus_atom?'指定':'最近'} ${s.element}${a.atom} · ${atomStyles[a.status].label}</b>
      <small>原帧 ${s.frame} · 到中心距离</small>
      <div>${a.distance} Å</div>
      ${s.previous_frame?`<small>原帧 ${s.previous_frame} · 到中心距离</small><div>${a.previous_distance} Å</div>`:''}
    </div>
    <details><summary>本帧坐标（Å）</summary>
      <small>原始 XYZ · 按 X、Y、Z 顺序</small>
      <p>${s.center_element}${s.center}　${xyz(s.center_xyz)}</p>
      <p>${s.element}${a.atom}　${xyz(a.xyz)}</p>
    </details>
  </div>`
}
function picture(c,s) {
  const change=c.data.summaries[c.k].same_count_changes
  const direction=sign=>btn(sign<0?'neighborStructurePrev':'neighborStructureNext',
    sign<0?'查看上帧':'查看下帧',sign<0?'back':'next','text',
    s.frame+sign<1||s.frame+sign>c.data.frame_count?'disabled':'')
  return `<div class="near-view-tools row between wrap">
      <div class="row wrap">${direction(-1)}${direction(1)}
        ${change?btn('neighborStructureSwap','查看近邻更替','orbit','text','title="读取近邻数相同、原子编号不同的原帧"'):''}
      </div>
      <div class="row wrap">${btn('neighborResetView','复位','reset','text')}
        ${btn('neighborSave','PNG','download','outline','data-format="png" aria-label="导出当前视角 PNG"')}
        ${btn('neighborSave','SVG','download','outline','data-format="svg" aria-label="导出当前视角 SVG"')}</div>
    </div>
    <div class="near-scene">
      <div>
        <div id="neighbor-orbit" role="group" tabindex="0" aria-label="原帧 ${s.frame} 的近邻投影，拖动或用方向键旋转，按 0 复位" aria-describedby="neighbor-view-help"></div>
        <div class="near-key">${legend(s).map(kind=>`<span><i class="${kind}">${atomStyles[kind].symbol}</i>${atomStyles[kind].label}</span>`).join('')}</div>
      </div>
      ${atomDetail(s)}
    </div>
    <details class="near-list">
      <summary>图中候选与三维距离（${s.atoms.length}）</summary>
      <small>按当前距离升序。点编号可定位，导出的图片也包含这些距离。</small>
      <table><thead><tr><th scope="col">候选</th><th scope="col">状态</th><th scope="col">到 ${s.center_element}${s.center} 的距离 · Å</th></tr></thead>
      <tbody>${s.atoms.map(a=>`<tr><th scope="row">${btn('neighborInspect',s.element+a.atom,'','text',
        `data-atom="${a.atom}" aria-label="定位 ${s.element}${a.atom}"`)}</th>
        <td>${atomStyles[a.status].label}</td><td>${a.distance}${s.previous_frame?`<small>前帧 ${a.previous_distance}</small>`:''}</td></tr>`).join('')}
      </tbody></table>
    </details>
    <div class="near-notes">
      <small id="neighbor-view-help">拖动或用方向键旋转，按 0 复位。点候选原子可定位。<span id="neighbor-angle"></span></small>
      <small>绘出 ${s.atoms.length} / ${s.candidate_count} 个候选，<strong>省略 ${s.omitted} 个</strong>。<span id="neighbor-labels"></span>
        ${s.omitted?'保留指定原子和最近者，优先绘出进出范围的原子，再按范围内外、距离选取。全部候选见下方「本帧成员」。':''}</small>
      <small>原帧正交投影可能遮挡。离开的原子仍画在本帧位置。以三维距离为准，虚线仅辅助定位，不表示成键。</small>
    </div>`
}

// A frame, radius, focus or source change invalidates pending views and
// export re-checks. Angles alone can survive navigation in the same preview.
export function dropStructure(c,keepInput=false) {
  c.viewRevision=(c.viewRevision||0)+1
  c.drawing=null
  const area=$('#neighbor-structure')
  if(!area) return
  if(keepInput) {
    $('#neighbor-picture')?.replaceChildren()
    return
  }
  area.hidden=true
  area.replaceChildren()
  launcher().setAttribute('aria-expanded','false')
}

function draw(c) {
  c.camera.compact=orbit().clientWidth<400
  const result=diagram(c.drawing,c.camera,true)
  orbit().innerHTML=result.markup
  $('#neighbor-angle').textContent=viewText(c.camera)
  $('#neighbor-labels').textContent=result.unlabeled?`${result.unlabeled} 个编号未标出，可指定编号查看。`:''
}

function bindRotation(c) {
  const root=orbit(),s=c.drawing
  let drag
  function turn(yaw,pitch) {
    if(c.drawing!==s||!root.isConnected) return
    c.camera={yaw:angle(yaw),pitch:angle(pitch)}
    c.viewRevision++
    draw(c)
  }
  root.onkeydown=e=>{
    if(e.altKey||e.metaKey||e.ctrlKey) return
    const amount=e.shiftKey?30:10
    const offset={ArrowLeft:[-amount,0],ArrowRight:[amount,0],ArrowUp:[0,amount],ArrowDown:[0,-amount]}[e.key]
    if(offset) turn(c.camera.yaw+offset[0],c.camera.pitch+offset[1])
    else if(e.key==='0'||e.key==='Home') turn(cameraStart().yaw,cameraStart().pitch)
    else return
    e.preventDefault()
  }
  root.onpointerdown=e=>{
    if(!e.isPrimary||e.button!==0) return
    root.focus({preventScroll:true})
    root.setPointerCapture(e.pointerId)
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,origin:c.camera,atom:Number(e.target.closest('[data-near-atom]')?.dataset.nearAtom)}
  }
  root.onpointermove=e=>{
    if(drag?.id!==e.pointerId) return
    const x=e.clientX-drag.x,y=e.clientY-drag.y
    if(!drag.moved&&Math.hypot(x,y)<4) return
    drag.moved=true
    turn(drag.origin.yaw+x*.5,drag.origin.pitch-y*.5)
  }
  root.onpointerup=e=>{
    if(drag?.id!==e.pointerId) return
    const {atom,moved}=drag
    drag=null
    if(!moved&&goodFocus(c,atom)) {
      focusField().value=atom
      focusField().oninput()
      $('[data-act=neighborFocus]').click()
    }
  }
  root.onpointercancel=root.onlostpointercapture=()=>{drag=null}
}

function present(c,s) {
  const area=$('#neighbor-structure')
  c.drawing=s
  area.innerHTML=editor(s)
  $('#neighbor-picture').innerHTML=picture(c,s)
  area.hidden=false
  launcher().setAttribute('aria-expanded','true')
  draw(c)
  bindRotation(c)
  const input=focusField(),locate=$('[data-act=neighborFocus]')
  locate.disabled=!input.value
  input.oninput=()=>{
    dropStructure(c,true)
    const id=userFocus(),valid=goodFocus(c,id)
    locate.disabled=!valid||id===null
    input.setAttribute('aria-invalid',String(!valid))
    $('#neighbor-focus-note').textContent=valid?'点「定位」或「最近候选」重新读取本帧。':
      `请输入 ${s.element} 的原子编号，从 1 起，排除中心 ${s.center_element}${s.center}。`
  }
  input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();locate.click()}}
}

export function structureActions({state,api,endpoint,busy,downloadPath,ensure,invalidate,locate,swap,action}) {
  async function load(c,focus=null,format='') {
    if(!goodFocus(c,focus)) throw Error('请核对所选候选原子编号。')
    const prior=c.drawing
    if(format&&!prior) return
    const q={...c.request,preview_id:c.data.preview_id,frame:c.frame,cutoff_index:c.k+1,focus_atom:focus}
    if(!format) dropStructure(c)
    c.camera??=cameraStart()
    const revision=c.viewRevision,camera=c.camera,trigger=document.activeElement
    const current=()=>revision===c.viewRevision&&ensure(c)&&c.frame===q.frame&&c.k+1===q.cutoff_index&&
      c.data?.preview_id===q.preview_id&&Number($('#neighbor-frame').value)===q.frame&&
      Number($('#neighbor-range').value)===q.frame&&(!format||c.drawing===prior&&userFocus()===focus&&c.camera===camera)
    await busy(format?'正在重新核对原帧与视角…':'正在读取本机原始帧…',async()=>{
      try {
        const data=await api(endpoint('/neighbors/structure'),q)
        if(!current()) return
        if(!checkedStructure(data,q,c.data,c.source.st)) throw Error(message)
        if(!format) return present(c,data)
        if(JSON.stringify(data)!==JSON.stringify(prior)) throw Error(message)
        const image=await structureImage(structureSVG(data,camera,state.boot),format)
        if(!current()) return
        const url=URL.createObjectURL(image)
        downloadPath(url,`MolWeave-frame-${data.frame}-cutoff-${data.cutoff_index}.${format}`)
        setTimeout(()=>URL.revokeObjectURL(url),30000)
      } catch(error) {
        if(revision!==c.viewRevision) return
        invalidate(c,error.message+' 请重新统计后再查看结构。')
        throw error
      }
    })
    if(!current()||!c.drawing) return
    if(format) trigger?.focus({preventScroll:true})
    else {
      orbit().focus({preventScroll:true})
      $('#neighbor-structure').scrollIntoView({block:'nearest'})
    }
  }
  function move(c,target) {
    const focus=c.drawing?.focus_atom
    locate(c,target)
    return load(c,focus)
  }
  return {
    neighborStructure:action(c=>load(c)),
    neighborHide:action(c=>{dropStructure(c);launcher().focus()}),
    neighborInspect:action((c,{atom})=>load(c,Number(atom))),
    neighborFocus:action(c=>load(c,userFocus())),
    neighborNearest:action(c=>load(c)),
    neighborStructurePrev:action(c=>move(c,c.frame-1)),
    neighborStructureNext:action(c=>move(c,c.frame+1)),
    neighborStructureSwap:action(c=>move(c,swap(c))),
    neighborResetView:action(c=>{
      c.viewRevision++
      c.camera=cameraStart()
      draw(c)
      orbit().focus({preventScroll:true})
    }),
    neighborSave:action((c,{format})=>load(c,c.drawing?.focus_atom,format))
  }
}
