// One read-only viewer, one authenticated loopback request per plane. This
// controller never submits a calculation or puts slice data into the project.
import { mrcFileButton } from './mrc-handoff.js'
import { liCpId, liCpGroups, liCpFormula, liCpCaution, validLiCp } from './li-cp.js'
import { lineController, lineControls } from './difference-line.js'
import { $, $$, btn, esc, icon, tool, warnings } from './ui.js'
import {
  axes, correctSlice, decimal, differenceDownload, differenceFiles, drawDifference,
  liCpSites, locationAt, movePoint, nearestAtom, pointAt, sample, signed
} from './difference-plot.js'

const route='/pyscf/difference'
const method={'hf-sto3g':['HF','STO-3G',2],'pbe0-svp':['PBE0','def2-SVP',8]}
const unit='e/bohr³'
const names='xyz'
const label=i=>names[i].toUpperCase()
const axisIndex=axis=>names.indexOf(axis)
const chosen=p=>p?.plans?.find(v=>v.id===p.selected_plan_id)
const caution='只表示相对所选片段参考态的局部电子密度变化，不能据此判定电子迁移路径、成键、强度、能垒或机理。'
const context='气相 · 固定几何 · 中性单重态水片段'
const formula='Δρ = ρ 整簇 − Σρ 片段（全簇基组）'

export function differencePlan(p,plan=chosen(p)) {
  if(plan?.id===liCpId) return Boolean(liCpGroups(p,plan))
  if(!plan?.ready||!Object.hasOwn(method,plan.id)||!plan.engines?.includes('pyscf')||plan.solvent_model||
    p.systems?.length!==1||p.structures?.length!==1) return false
  const [m,b,max]=method[plan.id],s=p.systems[0],st=p.structures[0],groups=s.fragments
  if(!['','气相','真空','无','无溶剂','gas','vacuum','gas phase','none'].includes((p.solvent||'').trim().toLowerCase())||
    plan.method!==m||plan.basis!==b||st.id!==s.id||st.cell?.length||st.periodic||st.pbc?.some?.(Boolean)||s.charge!==0||s.multiplicity!==1||
    st.charge!==0||st.multiplicity!==1||JSON.stringify(st.fragments)!==JSON.stringify(groups)||
    !Array.isArray(groups)||groups.length<2||groups.length>max||groups.length*3!==st.atoms?.length) return false
  return groups.every(g=>Array.isArray(g)&&g.length===3&&g.every(Number.isInteger)&&
    g.map(i=>st.atoms[i-1]?.element).sort().join('')==='HHO')&&new Set(groups.flat()).size===st.atoms.length
}

export function differenceNotice(p,confirm=false,configured=true) {
  if(p.selected_plan_id===liCpId||!differencePlan(p)) return ''
  const n=p.systems[0].fragments.length
  const cost=`本次含整簇和 ${n} 个水片段各自的普通、虚基函数单点，共 ${1+2*n} 次 SCF，整批最长 300 秒。`
  return `<div class="diff-intro">
    <strong>${confirm?'同批采样差分电子密度':'结合后，哪些区域的电子密度增减？'}</strong>
    <p>${confirm?cost:'运行本机 PySCF，收敛并通过核验后可在「结果图谱」查看差分电子密度。'}</p>
    <small>${context}。在同一全簇基组下，用整簇密度减去 ${n} 份水片段密度之和。其他水分子的位置只保留基函数。</small>
    ${confirm?`<small>复用本次收敛的密度矩阵，在 65³ 网格采样，不另跑 SCF。${caution}</small>`:
      `<small>${cost}${configured?'':'请将 MOLWEAVE_PYSCF_PYTHON 设为装有 PySCF 2.15.0 的本机解释器绝对路径并重启。'}</small>`}
  </div>`
}

function isRun(p,r) {
  const plan=chosen(p)
  return (plan?.id===liCpId?validLiCp(p,r):differencePlan(p,plan))&&r?.engine==='pyscf'&&r.source==='pyscf'&&r.status==='success'&&
    r.system_id===p.systems[0].id&&r.plan_id===plan.id&&r.method===plan.method&&r.basis===plan.basis&&
    typeof r.run_id==='string'&&/^[a-z0-9_-]{1,64}$/i.test(r.run_id)&&
    p.results.filter(x=>x.run_id===r.run_id&&x.system_id===r.system_id).length===1
}

export function differenceEntry(p,r,i) {
  if(!isRun(p,r)) return ''
  if(!r.density_difference) return `<small class="diff-missing">本次没有可用的差分场。总密度与 HOMO 不能替代。请核对运行提示，在「计算与导入」重新确认并运行 PySCF。</small>`
  return `<div class="diff-entry">
    <div class="row wrap">
      ${btn('differenceOpen','查看差分电子密度','layers','outline',`data-i="${i}" aria-haspopup="dialog"`)}
      ${btn('differenceLineOpen','原子间曲线','profile','outline',`data-i="${i}" aria-haspopup="dialog"`)}
      ${mrcFileButton(p.files?.find(f=>f.quantity==='difference'&&f.run_id===r.run_id&&
        f.system_id===r.system_id&&f.sha256===r.density_difference.cube_sha256),'差分场三维图 / MRC')}
    </div>
    <small>固定几何 · 65³ 截面与两原子间 201 点直接求值 · 只读原件，无需重算</small>
  </div>`
}
export function differenceFigure(p,r) {
  return isRun(p,r)&&r.density_difference?p.figures.findIndex(f=>f.run_id===r.run_id&&
    f.system_id===r.system_id&&f.path===`results/${r.run_id}/fields/${r.system_id}-difference/difference.png`):-1
}

function controls(r) {
  const cp=r.plan_id===liCpId
  return `<div id="diff-root">
    <div class="row wrap between diff-top">
      <div><strong>${esc(r.method)} / ${esc(r.basis)}</strong>　${cp?'Li⁺ 与其余全部':r.density_difference.fragment_count+' 个水片段'}</div>
      <div role="group" class="row dl-switch" aria-label="差分电子密度视图">
        ${btn('differencePlane','网格截面','layers','','aria-pressed="true" aria-controls="diff-sheet"')}
        ${btn('differenceLine','原子间曲线','profile','','aria-pressed="false" aria-controls="diff-line" disabled')}
      </div>
    </div>
    <div id="diff-status" role="status"></div>
    ${lineControls(cp?liCpFormula:formula)}
    <div id="diff-sheet">
    <div class="diff-controls">
      <div class="row wrap between">
        <div role="group" class="row" aria-label="截面法向">
          <b>法向</b>${names.split('').map((a,i)=>btn('differenceAxis',label(i),'','',
            `data-axis="${a}" aria-pressed="false" title="过取样点的 ${axes[a].join('').toUpperCase()} 截面" disabled`)).join('')}
        </div>
        ${btn('differenceReset','推荐截面','reset','text')}
      </div>
      <div class="diff-range">
        ${tool('differencePrev','上一层','back','disabled')}
        <input id="diff-index" type="range" min="1" max="65" step="1" value="33" disabled aria-label="截面层号">
        ${tool('differenceNext','下一层','next','disabled')}
        <output for="diff-index" id="diff-number">— / 65</output>
      </div>
    </div>
    <div id="diff-content" hidden>
      <div id="diff-link" hidden></div>
      <div class="diff-columns">
        <section class="diff-plot">
          <div class="row wrap between"><h3 id="diff-plane"></h3>
            <div class="row wrap">
              <label class="check"><input type="checkbox" id="diff-atoms" checked autocomplete="off">原子投影</label>
              ${cp?'<label class="check"><input type="checkbox" id="diff-sitesOnly" checked autocomplete="off">仅 Li、O</label>':''}
            </div></div>
          <canvas id="diff-canvas" tabindex="0" aria-label="差分电子密度截面，可用方向键移动取样点" aria-describedby="diff-nav diff-sample"></canvas>
          <div id="diff-sample" role="status"></div>
          <small id="diff-nav">点击图中格点或用方向键取样。Shift 加方向键移动 5 格。圆圈为投影，原子可能位于截面外。</small>
          <small id="diff-omitted"></small>
        </section>
        <section class="diff-side">
          <div class="row between wrap"><h3>本层范围</h3><small>${unit}</small></div>
          <div id="diff-limits"></div>
          <label class="check"><input type="checkbox" id="diff-local" autocomplete="off">按本层范围调色</label>
          <small>默认全场共用色标，白色为零。本层调色仅增强对比，切层后颜色深浅不宜直接比较。</small>
          <h3>定位全场极值</h3>
          <div class="diff-peaks">
            ${btn('differenceMax','最大值','','outline','id="diff-max"')}
            ${btn('differenceMin','最小值','','outline','id="diff-min"')}
          </div>
          <small>极值来自整个 65³ 网格。切换法向会经过当前取样点。</small>
          ${cp?`<div class="diff-sites">
            <select id="diff-site" aria-label="Li 或 O 原子及两者的中点"></select>
            ${btn('differenceSite','定位','','outline')}
          </div><small>取最近格点。距离为三维 Li–O 间距，不代表成键。</small>`:''}
          <div class="diff-save row wrap">
            ${btn('differencePNG','截面 PNG','download','primary')}
            ${btn('differenceCSV','截面 CSV','download','outline')}
          </div>
          <div id="diff-files" class="row wrap"></div>
          <small>下载前重新核对本层。CSV 保留 4,225 个网格点的坐标和有符号原值。</small>
        </section>
      </div>
      <p class="diff-note">${cp?liCpFormula:formula}。${cp?liCpCaution:caution}</p>
      <details><summary>原子位置与离面距离（Å）</summary><div id="diff-positions"></div></details>
      <details><summary>参考态、电子数核对与网格来源</summary><div id="diff-info"></div></details>
    </div>
    </div>
  </div>`
}

function peak(s,name) {
  const pt=s[name],high=name==='maximum',near=nearestAtom(s,pt.indices)
  return `<span>${high?'增加最多':'减少最多'}<b>${signed(pt.value)}</b></span>
    <small>${pt.indices.join(' · ')}　距 ${near.atom} ${near.distance.toFixed(3)} Å</small>`
}
function positions(s) {
  const k=axisIndex(s.axis)
  return `<p>最后一列为原子沿 ${label(k)} 轴的坐标减去截面坐标。投影重叠时以表中坐标为准。</p>
    <div class="diff-table" tabindex="0" role="region" aria-label="各片段原子坐标和离面距离">
    <table><thead><tr><th>原子</th><th>片段</th><th>X</th><th>Y</th><th>Z</th><th>Δ${label(k)}</th></tr></thead>
    <tbody>${s.atoms.map(a=>`<tr><th>${a.element}${a.index}</th><td>${s.plan_id===liCpId?(a.fragment===1?'A · Li⁺':'B · 其余全部'):a.fragment}</td>
      ${[...a.xyz_angstrom,a.xyz_angstrom[k]-s.coordinate_angstrom].map(x=>`<td title="${x}">${decimal(x)}</td>`).join('')}</tr>`).join('')}</tbody>
    </table></div>`
}
function scfSteps(r) {
  if(!Array.isArray(r.steps)) return ''
  const rows=r.steps.map(step=>{
    const group=String(step.label).match(/^(fragment|ghost)_([1-8])$/)
    const part=group&&(r.plan_id===liCpId?(group[2]==='1'?'A · Li⁺':'B · 其余全部'):'片段 '+group[2])
    const name=step.label==='system'?'整簇':group?`${part}${step.ghost_basis?' <span>虚基函数</span>':''}`:'其他'
    const role=step.label==='system'?'＋':step.ghost_basis?'−':'仅能量'
    return `<tr><th scope="row">${name}</th><td>${step.converged===true?'已收敛':'待核对'}</td>
      <td>${esc(step.electrons)}</td><td>${esc(step.basis_functions)}</td><td>${role}</td></tr>`
  })
  return `<div class="diff-table" tabindex="0" role="region" aria-label="各次单点的 SCF 与差分来源">
    <table><thead><tr><th>单点</th><th>SCF</th><th>电子数</th><th>基函数数</th><th>用于 Δρ</th></tr></thead>
    <tbody>${rows.join('')}</tbody></table></div>`
}
function audit(s,r,files,download) {
  const reference=s.plan_id===liCpId?'气相 · 固定几何 · A 为 Li⁺，B 为其余全部中性配体，均为单重态。另一片段的位置只保留虚基函数。':
    context+'。片段保持原子位置，其余水分子的原子中心仅保留虚基函数。'
  return `<p>${reference}
    先对同一原子轨道基组下的密度矩阵作差，再采样。各片段的自有基组单点只用于能量对照。</p>
    ${scfSteps(r)}
    <p>Tr(ΔDS) = ${s.trace_delta} e，S 为重叠矩阵。各单点的 Tr(DS) 与残差见矩阵核对记录。有限网格积分不能代替电子数核对。
    ${s.method==='HF'?'HF 最小基组仅供教学，缺少动态相关和极化自由度。':'PBE0 用 3 级积分网格，def2-SVP 缺弥散函数。积分网格与展示网格不同。'}</p>
    <p>原点 XYZ（Å）　${s.origin_angstrom.map(decimal).join('，')}<br>
    步长 XYZ（Å）　${s.step_angstrom.map(decimal).join('，')}。各轴从第 1 层起，右和上为正向。</p>
    <p>如需在 VMD 查看成对正负等值面，请下载并完整解压项目 ZIP，在 VMD 中手动载入本次目录下的 difference.vmd。脚本依赖相对路径，单独下载不能直接运行。请先核对脚本与 CUBE。</p>
    <small>运行 ${esc(r.run_id)} · 输入 SHA-256　${s.input_sha256}</small>
    <small>差分 CUBE SHA-256　${s.cube_sha256}</small>
    <div class="row wrap">${download(files.input,'本次输入 JSON')}${download(files.evidence,'矩阵与核对记录 JSON')}</div>`
}

export function differenceController({state,dialog,api,endpoint,download,downloadPath}) {
  let active
  const live=c=>active===c&&c.root.isConnected&&state.project===c.p&&state.step===3&&
    c.p.selected_plan_id===c.r.plan_id&&c.p.results[c.i]===c.r
  const current=(c,id)=>live(c)&&c.serial===id
  function destroy() {
    clearTimeout(active?.timer)
    active?.observer?.disconnect()
    active?.line?.destroy()
    if(active?.paintFrame) cancelAnimationFrame(active.paintFrame)
    active=null
  }
  function busy(c,text) {
    c.el('status').innerHTML=`${icon('spinner',16)} ${text}`
    c.el('root').setAttribute('aria-busy','true')
  }
  function ready(c) {
    c.el('status').replaceChildren()
    c.el('root').removeAttribute('aria-busy')
  }
  function resume(c,button) {
    // Hiding the readout or marking it inert may move focus to the document.
    // Never steal it from a user who has moved to another control.
    if(c.s&&button&&document.activeElement===document.body) button.focus({preventScroll:true})
  }
  function fail(c,e) {
    c.s=null
    c.anchor=null
    c.el('content').hidden=true
    c.el('files').replaceChildren()
    c.el('info').replaceChildren()
    c.el('canvas').width=c.el('canvas').height=1
    c.el('index').disabled=true
    $$('[data-axis],.diff-range button',c.root).forEach(b=>b.disabled=true)
    c.el('number').textContent='— / 65'
    ready(c)
    c.el('status').innerHTML=`<div role="alert">${warnings([e.message||'无法核对差分场。','已停止显示和导出。请核对本次原件，或点「推荐截面」重新读取。'])}</div>`
    c.el('status').scrollIntoView({block:'nearest'})
  }
  function paint(c) {
    const s=c.s,view=c.view
    if(!s) return
    const match=c.link?.point.nearest.indices.every((v,k)=>view.indices[k]===v)
    c.el('link').hidden=!match
    const {geometry,omitted}=drawDifference(c.el('canvas'),s,view)
    c.geometry=geometry
    const value=sample(s,view.indices),xyz=locationAt(s,view.indices)
    const near=nearestAtom(s,view.indices)
    c.el('sample').innerHTML=`<div class="row wrap between">
        <b class="${value<0?'diff-blue':value>0?'diff-orange':''}" title="${value} ${unit}">Δρ ${signed(value)} ${unit}</b>
        <span>格点 ${view.indices.join(' · ')}</span></div>
      <small>XYZ（Å）　${xyz.map(decimal).join('，')}　最近原子 ${near.atom}，三维距离 ${decimal(near.distance)} Å</small>`
    c.el('omitted').textContent=omitted?`拥挤处省略了 ${omitted} 个标签，可在下方查看原子表。`:''
  }
  function plot(c,s,indices) {
    c.s=s
    c.anchor??=s
    c.axis=s.axis
    if(s.plan_id===liCpId&&(!c.sites||!indices)) {
      c.sites=liCpSites(s)
      c.el('site').replaceChildren(...c.sites.map((item,i)=>new Option(item.title,String(i))))
    }
    c.view.indices=indices?.slice()||c.sites?.[0].indices.slice()||[33,33,33]
    c.view.indices[axisIndex(s.axis)]=s.index
    const files=differenceFiles(c.p,c.r)
    for(const b of $$('[data-axis]',c.root)) {
      b.setAttribute('aria-pressed',String(b.dataset.axis===s.axis))
      b.disabled=false
    }
    c.el('index').value=s.index
    c.el('index').disabled=false
    position(c,s.index)
    c.el('plane').textContent=`${s.axes.join('').toUpperCase()} 截面 · ${s.axis.toUpperCase()} = ${decimal(s.coordinate_angstrom)} Å`
    const range=value=>`<span class="${value<0?'diff-blue':value>0?'diff-orange':''}">${signed(value)}</span>`
    c.el('limits').innerHTML=`${range(s.slice_min)} 至 ${range(s.slice_max)}`
    c.el('min').innerHTML=peak(s,'minimum')
    c.el('max').innerHTML=peak(s,'maximum')
    const vmd=c.p.files.find(f=>f.run_id===c.r.run_id&&f.system_id===c.r.system_id&&f.kind==='vmd'&&
      f.path===`results/${s.run_id}/fields/${s.system_id}-difference/difference.vmd`&&f.url===`/api/projects/${c.p.id}/files/${f.id}`)
    c.el('files').innerHTML=download(files.cube,'差分 CUBE')+download(vmd,'VMD 脚本')
    c.el('positions').innerHTML=positions(s)
    c.el('info').innerHTML=audit(s,c.r,files,download)
    c.el('content').hidden=false
    ready(c)
    $('[data-act=differenceLine]',c.root).disabled=false
    paint(c)
  }
  function position(c,index) {
    c.el('number').textContent=`${index} / 65`
    c.el('index').setAttribute('aria-valuetext',`${c.axis.toUpperCase()} 轴第 ${index} 层，共 65 层`)
    $('[data-act=differencePrev]',c.root).disabled=index<=1
    $('[data-act=differenceNext]',c.root).disabled=index>=65
  }
  function request(c,params={},indices=null,delay=0,link=null) {
    $('[data-act=differenceLine]',c.root).disabled=true
    c.link=link
    c.el('link').replaceChildren()
    clearTimeout(c.timer)
    const id=++c.serial
    const focus=c.el('content').contains(document.activeElement)?document.activeElement:null
    c.s=null
    c.el('content').hidden=true
    c.el('files').replaceChildren()
    c.el('info').replaceChildren()
    c.el('content').inert=false
    c.el('canvas').width=c.el('canvas').height=1
    if(params.axis) {
      c.axis=params.axis
      for(const b of $$('[data-axis]',c.root)) b.setAttribute('aria-pressed',String(b.dataset.axis===c.axis))
      c.el('index').value=params.index
      position(c,params.index)
    }
    busy(c,'正在本机核对输入、差分场和截面…')
    c.timer=setTimeout(async()=>{
      if(!current(c,id)) return
      const q={...c.query,...params}
      try {
        const data=await api(endpoint(route),q)
        if(!current(c,id)) return
        if(!correctSlice(data,q,c.p,c.r,state.boot,c.anchor))
          throw Error('截面与本次运行、网格或原始数值不符。')
        if(link) {
          const point=link.point,n=point.nearest
          if(n.value!==sample(data,indices)) throw Error('截面读数与曲线最近格点不符，请核对差分场。')
          c.el('link').textContent=`${link.pair}　第 ${point.index} 点直接值 ${signed(point.value)} ${unit}。已定位到最近格点，三维偏移 ${decimal(n.offset_angstrom)} Å。`
        }
        plot(c,data,indices)
        resume(c,focus)
        if(c.openLine) {c.openLine=false;toLine(c)}
        else if(link) c.el('canvas').focus({preventScroll:true})
      } catch(e) {if(current(c,id)) fail(c,e)}
    },delay)
  }
  function layer(c,i,delay=0) {
    if(c.el('index').disabled||!Number.isInteger(i)||i<1||i>65) return
    request(c,{axis:c.axis,index:i},c.view.indices,delay)
  }
  function jump(c,target) {
    if(!c.s) return
    const indices=c.s[target].indices
    request(c,{axis:c.axis,index:indices[axisIndex(c.axis)]},indices)
  }
  async function save(c,type) {
    if(!c.s||c.el('content').inert) return
    const id=++c.serial,s=c.s,q={...c.query,axis:s.axis,index:s.index}
    const view={...c.view,indices:c.view.indices.slice()}
    const focus=document.activeElement
    c.el('content').inert=true
    busy(c,'正在复核本层与原始差分场…')
    try {
      const fresh=await api(endpoint(route),q)
      if(!current(c,id)) return
      if(!correctSlice(fresh,q,c.p,c.r,state.boot,c.anchor)||JSON.stringify(fresh)!==JSON.stringify(s))
        throw Error('重新读取的截面与当前显示不一致，已取消下载。')
      const blob=await differenceDownload(fresh,view,type)
      if(!current(c,id)) return
      const url=URL.createObjectURL(blob)
      downloadPath(url,`MolWeave-difference-${s.axis}${s.index}.${type}`)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      ready(c)
    } catch(e) {if(current(c,id)) fail(c,e)}
    finally {
      if(current(c,id)) {
        c.el('content').inert=false
        resume(c,focus)
      }
    }
  }
  function toLine(c) {
    if(!c.s||c.el('content').inert||!c.el('line').hidden) return
    c.el('sheet').hidden=true
    $('[data-act=differenceLine]',c.root).setAttribute('aria-pressed','true')
    $('[data-act=differencePlane]',c.root).setAttribute('aria-pressed','false')
    return c.line.open()
  }
  function toPlane(c,link) {
    if(c.el('line').hidden) return
    c.line.close()
    c.el('sheet').hidden=false
    $('[data-act=differenceLine]',c.root).setAttribute('aria-pressed','false')
    $('[data-act=differencePlane]',c.root).setAttribute('aria-pressed','true')
    const indices=link?.point.nearest.indices||c.view.indices
    request(c,{axis:c.axis,index:indices[axisIndex(c.axis)]},indices,0,link)
    if(link) c.root.scrollIntoView({block:'start'})
  }
  function open(button) {
    const p=state.project,i=Number(button.dataset.i),r=p?.results?.[i]
    if(state.step!==3||!button.isConnected||!isRun(p,r)||!r.density_difference) return
    dialog('差分电子密度',controls(r),'diff-modal')
    const root=$('#diff-root')
    const c=active={root,p,r,i,trigger:button,serial:0,el:id=>$('#diff-'+id,root.parentElement),
      view:{atoms:true,sitesOnly:r.plan_id===liCpId,local:false,indices:[33,33,33]},
      query:{plan_id:r.plan_id,run_id:r.run_id,system_id:r.system_id}}
    c.openLine=button.dataset.act==='differenceLineOpen'
    c.line=lineController(c,{api,endpoint,downloadPath,busy,ready,current,back:link=>toPlane(c,link)})
    c.el('index').oninput=e=>{if(live(c)) layer(c,e.target.valueAsNumber,180)}
    const options=r.plan_id===liCpId?['atoms','sitesOnly','local']:['atoms','local']
    for(const k of options) c.el(k).onchange=e=>{
      if(!live(c)||!c.s) return
      c.view[k]=e.target.checked
      if(k==='atoms'&&c.el('sitesOnly')) c.el('sitesOnly').disabled=!c.view.atoms
      paint(c)
    }
    const canvas=c.el('canvas')
    canvas.onclick=e=>{
      if(!live(c)||!c.s||!c.geometry) return
      const rect=canvas.getBoundingClientRect(),g=c.geometry
      const indices=pointAt(c.s,g,(e.clientX-rect.left)*g.width/rect.width,(e.clientY-rect.top)*g.height/rect.height)
      if(indices) {c.view.indices=indices;paint(c)}
    }
    canvas.onkeydown=e=>{
      if(!live(c)||!c.s||e.ctrlKey||e.altKey||e.metaKey) return
      const next=movePoint(c.s,c.view.indices,e.key,e.shiftKey?5:1)
      if(next) {e.preventDefault();c.view.indices=next;paint(c)}
    }
    c.observer=new ResizeObserver(()=>{
      // A compact redraw changes the intrinsic canvas height. Redraw outside
      // this resize notification to avoid a same-frame resize loop in WebKit.
      if(c.paintFrame) return
      c.paintFrame=requestAnimationFrame(()=>{
        c.paintFrame=null
        if(live(c)&&c.s&&canvas.clientWidth>0&&(canvas.clientWidth<440)!==(c.geometry?.width===356)) paint(c)
      })
    })
    c.observer.observe(canvas)
    request(c)
  }
  const action=fn=>button=>{
    const c=active
    if(c&&live(c)&&c.root.contains(button)&&!button.closest('[hidden],[inert]')) return fn(c,button)
  }
  const lineActions=['Retry','Swap','Window','Grid','Prev','Next','CSV','PNG'].map(k=>'differenceLine'+k)
  const lineMap=Object.fromEntries(lineActions.map(k=>[k,action((c,b)=>c.line.actions[k](b))]))
  return {destroy,get trigger(){return active?.trigger},actions:{
    differenceOpen:open,differenceJump:open,differenceLineOpen:open,
    differenceLine:action(toLine),differencePlane:action(c=>toPlane(c)),...lineMap,
    differenceAxis:action((c,b)=>{
      const axis=b.dataset.axis
      if(!Object.hasOwn(axes,axis)||axis===c.axis) return
      const indices=c.view.indices
      request(c,{axis,index:indices[axisIndex(axis)]},indices)
    }),
    differenceSite:action(c=>{
      const target=c.s&&c.sites?.[c.el('site').selectedIndex]
      if(target) request(c,{axis:c.axis,index:target.indices[axisIndex(c.axis)]},target.indices)
    }),
    differencePrev:action(c=>layer(c,c.el('index').valueAsNumber-1)),
    differenceNext:action(c=>layer(c,c.el('index').valueAsNumber+1)),
    differenceReset:action(c=>request(c)),
    differenceMax:action(c=>jump(c,'maximum')),differenceMin:action(c=>jump(c,'minimum')),
    differenceCSV:action(c=>save(c,'csv')),differencePNG:action(c=>save(c,'png'))
  }}
}
