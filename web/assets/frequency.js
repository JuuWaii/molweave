import { relaxationLabel } from './precision.js'
import { $, btn, esc, icon, warnings } from './ui.js'
import { Scene, sceneHTML, legend } from './scene.js'
import { xtbSetup } from './batch.js'
import { frequencySource, frequencyEngine, completeFrequencies, checkFrequencyPreview, checkTrajectory,
  checkDisplacement, modeTitle, waveNumber } from './vibrations.js'

const scenePanel=content=>`<div class="batch-view">${sceneHTML()}${content}</div>`
const dialogClass='wide batch-modal structure-modal frequency-modal'

function previewHtml(p,v,r) {
  return `<div class="batch-work">${scenePanel('<small>所选松弛末点 · 坐标单位 Å，连线按距离示意</small>')}
    <div class="stack">
      <div><h3>${esc(v.system_name)} · ${v.atom_count} 个原子</h3><small>松弛记录　${esc(relaxationLabel(p,r))}</small></div>
      <p>力收敛描述这个点的残余力。频率核验用两组微位移检查局部曲率，对低频和步长敏感的振型需另行复核。</p>
      <section class="demo batch-confirm">
        <div class="row between wrap"><strong>GFN2-xTB · 气相谐振</strong><span class="badge ${v.ready===true?'':'amber'}">${v.ready===true?'本机已配置':'仅预览'}</span></div>
        <dl>
          <div><dt>电荷 / 多重度</dt><dd>${v.charge} e / 1</dd></div>
          <div><dt>末点最大原子力</dt><dd>${Number(v.max_force_eh_bohr.toPrecision(6))} Eₕ/bohr</dd></div>
          ${r.precision==='tight'?'<div><dt>精修收敛阈值</dt><dd>0.00001 Eₕ/bohr</dd></div>':''}
          <div><dt>中心差分步长</dt><dd>±0.005、±0.010 Å</dd></div>
          <div><dt>本次上限</dt><dd>${v.max_evaluations} 次评估 · ${v.timeout} 秒</dd></div>
        </dl>
        <small>中心点 1 次，每个原子 3 个方向、正负两侧、两种步长，共 12 × ${v.atom_count} + 1 次。频率核验独立复查中心力。超过 0.0005 Eₕ/bohr 或电子不收敛会停止。</small>
        <details><summary>输入 XYZ、方法与边界</summary>
          <p>${esc(v.purpose)} · ${esc(v.basis)}</p>${(v.assumptions||[]).map(x=>`<small>${esc(x)}</small>`).join('')}
          <code>SHA-256　${esc(v.sha256)}</code><pre>${esc(v.xyz)}</pre>
        </details>
      </section>
      <p class="ir-preview"><b>同时采集分子总偶极</b> · 复用中心与每次微位移的求值，不增加电子结构计算次数。用两套中心差分求局部谐振红外相对棒谱。没有可靠信号时不归一化。</p>
      <small>频率计数不能单独确认极小值或过渡态。此处不提供实验认峰、拉曼强度、反应路径或自由能。</small>
      ${v.warnings?.length?`<details><summary>核验范围与限制（${v.warnings.length}）</summary>${warnings(v.warnings)}</details>`:''}
      ${v.ready===true?`<label class="check"><input type="checkbox" id="frequency-consent">已核对松弛末点和计算预算，同意本机 tblite 运行本次频率核验，同时采集总偶极并保存红外数据。</label>
        <div class="row end">${btn('close','取消','','outline')}${btn('frequencyRun','运行核验','play','primary','disabled')}</div>`:xtbSetup}
    </div>
  </div>`
}
function playerHtml(m,v,frames) {
  const mid=(frames.length-1)/2
  return `<div class="batch-work">
    ${scenePanel(`<div class="mode-transport">
      ${btn('modePlay','播放','play','outline','aria-pressed="false"')}
      <label class="mode-slider"><input type="range" min="0" max="${2*mid}" step="1" value="${mid}" id="mode-frame" aria-label="微位移轨迹帧">
        <span class="row between"><span>负向</span><span id="frame-position">中心</span><span>正向</span></span></label>
      ${btn('modeCenter','复位','','text')}
      </div><small>使用本轮 XYZ 的 ${frames.length} 帧往返示意。播放速度与实际频率无关，连线沿用中心几何。</small>`)}
    <div class="stack">
      <div><h3>${modeTitle(m)}</h3>
        <p>同序对照波数 ${waveNumber(m.check_frequency_cm1)} cm⁻¹，绝对差 ${waveNumber(m.delta_cm1)} cm⁻¹。</p>
        <small>两步长独立排序，同序不保证同一振型。正向与负向沿同一振型，两端最大单原子位移均为 0.1 Å。方向符号是相位约定，与波数正负无关，不代表反应物或产物。</small></div>
      <div class="mode-choices row wrap">${btn('modeMinus','预览负向草稿','minus','outline')}${btn('modePlus','预览正向草稿','plus','outline')}</div>
      <div id="mode-draft" class="stack"></div>
      <div class="mode-links row wrap">${btn('modeXyz','轨迹 XYZ','download','text')}${btn('modeZip','VMD 脚本与图文 ZIP','archive','text')}</div>
      <small>解压后保留 mode.vmd 和 mode.xyz 的相对位置。可在已配置的 VMD 中手动载入脚本，本机工作台不会启动 VMD。</small>
      <details class="mode-image"><summary>方向图与解读</summary>
        <img alt="振型 ${m.index} 的方向示意" src="data:image/png;base64,${v.image_base64}"><p>${esc(v.caption)}</p>
        ${v.analysis?`<small>${esc(v.analysis)}</small>`:''}${warnings(v.warnings)}
      </details>
    </div>
  </div>`
}
const side=sign=>sign===1?'正向':'负向'
function draftHtml(v) {
  return `<div class="demo">
      <strong>振型 ${v.mode_index} · ${side(v.sign)}微位移</strong>
      <p>最大单原子位移 0.1 Å，电荷 ${v.charge} e，多重度 1。</p>
      <details><summary>核对位移后的 XYZ</summary><code>SHA-256　${esc(v.sha256)}</code><pre>${esc(v.xyz)}</pre></details>
    </div>
    ${warnings(v.warnings)}
    <label class="check"><input type="checkbox" id="displacement-consent">已核对方向。用这个未经优化的几何填写独立草稿，保留原项目，不自动运行。</label>
    <div class="row end">${btn('modeCancel','取消','','outline')}${btn('modeApply','填写新草稿','plus','primary','disabled')}</div>`
}
export function frequencies({state,api,endpoint,busy,dialog,closeModal,job,replaceDraft,fresh,toast,downloadPath}) {
  let ticket,scene,current,animation=0
  const call=(suffix,body,zip=false)=>api(endpoint('/xtb/frequencies/'+suffix),body,zip)
  function stop() {
    if(!animation) return
    cancelAnimationFrame(animation)
    animation=0
    const b=$('[data-act=modePlay]')
    if(b) {b.innerHTML=icon('play')+'播放';b.setAttribute('aria-pressed','false')}
  }
  function destroy() {
    stop()
    scene?.destroy()
    scene=ticket=current=null
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden) stop()})
  function preview(index) {
    const p=state.project,r=p.results[index]
    if(!frequencySource(p,r)) throw Error('请选择当前方案已收敛且符合频率核验范围的结构。')
    const body={plan_id:p.selected_plan_id,source_run_id:r.run_id}
    return busy('正在核验来源和评估预算…',async()=>{
      const v=await call('preview',body)
      const g=checkFrequencyPreview(p,r,v)
      if(v.infrared!==true) throw Error('当前服务未确认采集总偶极。请刷新工作台，核对版本与频率预览。')
      dialog('谐振频率核验',previewHtml(p,v,r),dialogClass)
      scene=new Scene($('.batch-view .scene'))
      scene.set(g,'<h2>松弛末点</h2>',legend(g.atoms),'')
      if(v.ready===true) ticket={kind:'run',body:{...body,preview_id:v.preview_id}}
    })
  }
  function run() {
    if(ticket?.kind!=='run'||!$('#frequency-consent')?.checked) return
    const data={...ticket.body,consent:true}
    closeModal()
    return job(frequencyEngine,data)
  }
  function mode(index,modeIndex) {
    const p=state.project,r=p.results[index]
    const code=modeIndex||Number($('select[data-mode-list="'+index+'"]')?.value)
    if(!completeFrequencies(p,r)||!Number.isInteger(code)||code<1||code>r.mode_count)
      throw Error('请选择完整核验记录中的振型。')
    const m=r.modes[code-1],body={plan_id:r.plan_id,run_id:r.run_id,mode_index:code}
    return busy('正在本机核对并绘制振型…',async()=>{
      const view=await call('mode',body)
      const {center,frames}=checkTrajectory(p,m,view)
      dialog('振型微位移',playerHtml(m,view,frames),dialogClass+' mode-modal')
      current={r,m,view,body,frames,mid:(frames.length-1)/2}
      scene=new Scene($('.batch-view .scene'))
      scene.set({...center,frameBounds:frames.flat()},`<h2>振型 ${m.index}</h2>`,legend(center.atoms),'')
      frame(current.mid)
    })
  }
  function frame(i,quick=false) {
    if(!current?.frames[i]) return
    const text=i===current.mid?'中心':i<current.mid?'负向':'正向'
    const label=`${text} · ${i+1}/${current.frames.length}`
    $('#mode-frame').value=i
    $('#mode-frame').setAttribute('aria-valuetext',label)
    $('#frame-position').textContent=label
    scene.data.atoms=current.frames[i]
    if(scene.measuring) scene.hint()
    scene.request(quick)
  }
  function clearDraft() {
    ticket=null
    $('#mode-draft').replaceChildren()
    $('.mode-choices').hidden=false
  }
  function play() {
    if(!current) return
    clearDraft()
    if(animation) {stop();frame(+$('#mode-frame').value);return}
    const btn=$('[data-act=modePlay]')
    btn.innerHTML=icon('pause')+'暂停'
    btn.setAttribute('aria-pressed','true')
    let last=0,step=1,i=+$('#mode-frame').value
    const advance=time=>{
      if(!current) return
      if(time-last>=70) {
        if(i===current.frames.length-1) step=-1
        if(i===0) step=1
        frame(i+=step,true)
        last=time
      }
      animation=requestAnimationFrame(advance)
    }
    animation=requestAnimationFrame(advance)
  }
  function displace(sign) {
    stop()
    clearDraft()
    const {body,r,m,frames}=current
    const request={...body,sign}
    return busy('正在检查位移后的几何…',async()=>{
      const v=await call('displace/preview',request)
      checkDisplacement(state.project,r,m,frames,sign,v)
      frame(sign===1?frames.length-1:0)
      ticket={kind:'draft',body:{...request,preview_id:v.preview_id},sign,xyz:v.xyz,sha:v.sha256}
      $('.mode-choices').hidden=true
      $('#mode-draft').innerHTML=draftHtml(v)
      $('#mode-draft').scrollIntoView({block:'nearest'})
    })
  }
  function apply() {
    if(ticket?.kind!=='draft'||!$('#displacement-consent')?.checked) return
    const {body,sha,xyz,sign}=ticket,{m,r}=current
    clearDraft()
    return replaceDraft(()=>busy('正在复核振型与位移…',async()=>{
      const data=await call('displace',{...body,confirmed:true})
      const s=data.project?.systems?.[0]
      if(data.sign!==sign||data.run_id!==r.run_id||data.mode_index!==m.index||data.geometry_sha256!==r.geometry_sha256||
        data.sha256!==sha||data.xyz!==xyz||data.project?.systems?.length!==1||s?.format!=='xyz'||
        s.text?.trim()!==xyz.trim()||s.charge!==r.charge||s.multiplicity!==1) throw Error('返回的草稿与所选位移不符。')
      fresh(data.project,true,{label:`振型 ${m.index} · ${side(sign)}位移 · 未优化。新建后可在 GFN2-xTB 松弛中选择精修`})
      toast('已填写独立草稿。请复核几何、电子态与研究方向。')
    }))
  }
  function download(blob,ext) {
    const url=URL.createObjectURL(blob)
    downloadPath(url,`MolWeave-mode-${current.m.index}.${ext}`)
    setTimeout(()=>URL.revokeObjectURL(url),30000)
  }
  function zip() {
    stop()
    return busy('正在本机生成振型压缩包…',async()=>download(await call('download',current.body,true),'zip'))
  }
  function input(el) {
    if(el.id==='frequency-consent') $('[data-act=frequencyRun]').disabled=!el.checked
    if(el.id==='displacement-consent') $('[data-act=modeApply]').disabled=!el.checked
    if(el.id==='mode-frame') {stop();clearDraft();frame(el.valueAsNumber)}
    if(el.hasAttribute('data-mode-list')) {
      const select=el.closest('.mode-choice')
      $('[data-act=frequencyMode]',select).disabled=!el.value
    }
  }
  return {destroy,input,actions:{frequencyPreview:preview,frequencyRun:run,frequencyMode:mode,
    modePlay:play,modeCenter:()=>{stop();clearDraft();frame(current.mid)},modeMinus:()=>displace(-1),
    modePlus:()=>displace(1),modeApply:apply,modeCancel:clearDraft,modeZip:zip,
    modeXyz:()=>download(new Blob([current.view.trajectory_xyz],{type:'chemical/x-xyz'}),'xyz')}}
}
