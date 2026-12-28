import { trajectorySource, trajectoryRequest, trajectoryFields, checkTrajectoryFrames,
  readingTable, linkedSelection, linkedBatch, trajectoryComparison } from './trajectory-batch.js'
import { matchingExample } from './trajectory.js'
import { anchorPair, angstrom, checkDistanceFrames, distanceEntry, distanceModel, readScan,
  scanBudget, scanForm, scanRequest, validDistanceResult } from './distance.js'
import { $, $$, btn, esc, icon, localURL, warnings } from './ui.js'
import { draftXYZ, legend, sceneHTML, Scene } from './scene.js'

const xyzPlan='xtb-gfn2',rdkitPlan='rdkit-conformers'
export const batchName='GFN2-xTB 多帧单点'
const representatives=r=>r?.representative_count??r?.values?.find(v=>v.label==='代表构象数')?.value
export function representativeFile(p,r) {
  if(p.selected_plan_id!==rdkitPlan||r?.engine!=='rdkit'||!['success','partial'].includes(r.status)||!r.run_id||
     r.comparison||r.source!=='rdkit'||r.plan_id!==rdkitPlan||r.system_id!=='s1'||p.systems.length!==1||
     !Number.isInteger(representatives(r))||representatives(r)<2||representatives(r)>24||
     p.results.filter(x=>x.run_id===r.run_id).length!==1) return
  const files=p.files.filter(f=>f.run_id===r.run_id&&f.scope==='result'&&f.system_id===r.system_id&&
    f.path===`results/${r.run_id}/output/s1-conformers.xyz`)
  if(files.length===1) return files[0]
}
export function batchEntry(p,boot) {
  if(p.selected_plan_id!==xyzPlan||p.systems.length!==1) return ''
  return `<div class="batch-entry">
    <div class="row between wrap"><strong>多帧固定构型比较</strong><div class="row wrap">
      ${distanceEntry(p)}${btn('batchOpen','选择多帧 XYZ','layers','outline')}</div></div>
    ${distanceModel(p)?'<small>距离序列使用已划分的两个片段，固定一侧，沿两个锚原子的连线平移另一侧。</small>':''}
    <small>同一体系 2–8 帧 · 单独预览与授权。${matchingExample(p,boot)?'可载入三帧锂配位示例。若想先看 Li–O 距离再选帧，请到「导入本机文件」的多帧 XYZ。':'仅核对几何时，可用「导入本机文件」里的结构统计。'}</small>
  </div>`
}
export function rerunEntry(p,r,index,pbe0='',torsion='') {
  const xtb=representativeFile(p,r)
  if(!xtb&&!pbe0&&!torsion) return ''
  return `<div class="batch-entry">
    <strong>固定几何单点 · ${esc(representatives(r))} 个代表构象</strong>
    <small>复算沿用本次代表坐标，保留 MMFF94s 势能。${torsion?'扭转扫描从一个代表生成 12 个角度。':''}</small>
    <div class="row wrap conf-methods">${pbe0}
      ${xtb?btn('batchOpen','GFN2-xTB 复算','layers','outline',`data-i="${index}" aria-haspopup="dialog"`):''}
      ${torsion}
    </div></div>`
}
// The client-only display parser never supplies numerical data to the solver.
export function displayFrames(text,maximum=8) {
  if(!text?.trim()||text.length>2_000_000) return []
  const lines=text.trim().replaceAll('\r\n','\n').split('\n')
  const result=[]
  for(let i=0;i<lines.length;) {
    if(!lines[i].trim()) {i++;continue}
    const count=Number(lines[i])
    if(!Number.isInteger(count)||count<2||count>256||result.length>=maximum) return []
    const geometry=draftXYZ(lines.slice(i,i+count+2).join('\n'))
    if(!geometry) return []
    result.push(geometry)
    i+=count+2
  }
  return result
}
export function batchRequest(p,r,value) {
  if(r?.engine==='trajectory') return trajectoryRequest(p,r,value)
  const plan_id=p.selected_plan_id
  if(!r&&plan_id===xyzPlan) {
    if(!value.trim()) throw Error('请输入或载入多帧 XYZ。')
    if(value.length>1_000_000) throw Error('批次 XYZ 上限为 100 万字符。')
    return {plan_id,source:'xyz',text:value}
  }
  if(!representativeFile(p,r)) throw Error('请先取得同一方案下成功的 RDKit 代表构象。')
  const base={plan_id,source:'rdkit',source_run_id:r.run_id}
  if(!value.trim()) return base
  const indices=value.trim().split(/[\s,，、]+/)
  if(indices.length<2||indices.length>8||new Set(indices).size!==indices.length||
    indices.some(v=>!/^[1-9]\d*$/.test(v)||Number(v)>representatives(r)))
    throw Error(`请按计算顺序填写 2–8 个不同的代表序号，范围为 1 至 ${representatives(r)}。`)
  return {...base,indices:indices.map(Number)}
}

export function validPreview(data,request) {
  const indices=data?.indices
  return Boolean(data?.preview_id&&data.plan_id===request.plan_id&&data.source===request.source&&
    data.system_id==='s1'&&data.method==='GFN2-xTB'&&/^[0-9a-f]{64}$/.test(data.sha256)&&data.multiplicity===1&&Number.isInteger(data.charge)&&
    (!['rdkit','trajectory'].includes(request.source)||data.source_run_id===request.source_run_id)&&
    Number.isInteger(data.available_count)&&data.available_count>=data.frame_count&&
    Number.isInteger(data.atom_count)&&data.atom_count>=2&&data.atom_count<=256&&
    data.frame_count>=2&&data.frame_count<=8&&data.total_atoms===data.frame_count*data.atom_count&&
    data.total_atoms<=1024&&Number.isFinite(data.timeout)&&data.timeout>0&&data.timeout<=600&&
    Array.isArray(indices)&&indices.length===data.frame_count&&new Set(indices).size===indices.length&&
    indices.every(id=>Number.isInteger(id)&&id>0&&id<=data.available_count)&&
    (request.indices?JSON.stringify(request.indices)===JSON.stringify(indices):indices.every((id,i)=>id===i+1)))
}
export const xtbSetup=`<details class="setup-help"><summary>如何启用本机 GFN2-xTB</summary>
    <p>若便携包附带安装助手，请从解压目录手动打开。Windows 用 Setup-xTB.cmd，Linux 用 sh setup-xtb.sh，macOS 可用 Setup-xTB.command。按提示授权下载和启用后，重启同目录工作台。</p>
    <p>也可自行在独立环境安装 tblite，将 MOLWEAVE_XTB_PYTHON 设为该环境的 Python 解释器绝对路径并重启。预览无需安装。</p>
  </details>`
const refresh=()=>`<div class="row between wrap"><small>仅在本机校验，编辑后须重新预览。</small>
  ${btn('batchPreview','预览批次','eye','primary')}</div>`
function batchDialog(p,boot,r,value,scan=false) {
  const example=!r&&matchingExample(p,boot)
  const track=r?.engine==='trajectory'
  const fields=track?trajectoryFields(p,r,value):r?`<div>
    ${r.status==='partial'?'<p class="warning">原采样部分完成，仅可使用本轮已校验的代表构象。</p>':''}
    <strong>RDKit · 本轮 ${esc(representatives(r))} 个代表构象</strong>
    <small>${esc(r.recorded_at?new Date(r.recorded_at).toLocaleString('zh-CN'):'')} · 请按原代表序号选择，构象文件由本机服务核对。</small>
  </div>
  <label>按计算顺序填写代表序号<input id="batch-value" value="${esc(value)}" placeholder="例如 2, 1，留空由本机选取前几项" autocomplete="off" maxlength="128"></label>
  <small>留空默认取前 8 项以内，受总原子数限制。原方案和原力场结果保留。</small>`:
  `<div class="row between wrap"><label for="batch-value">多帧 XYZ（Å）</label>
    <div class="row wrap">${example?btn('batchExample','载入锂配位示例','molecule','text'):''}${btn('batchFile','选择文件','upload','text')}</div>
  </div>
  <textarea id="batch-value" spellcheck="false" class="structure" wrap="off" rows="6"
    placeholder="每帧依次为原子数、注释、元素与三列坐标。按文件顺序计算。">${esc(value)}</textarea>
  ${example?'<small>示例含 3 帧人工构建的初猜，均未优化，不代表平衡分布。</small>':''}`
  return `<div class="batch-work">
    <div class="batch-view">
      ${sceneHTML()}
      <div id="frame-tabs" class="tabs"></div>
      <small>${track?'左右键切换批内帧，只改变视图。连线按距离示意。':scan?'旋转模式下虚线标注锚间距。聚焦帧号后可用左右键切换，片内连线仅作示意。':'切换画面只检查坐标，不会更改所选帧。连线按距离示意。'}</small>
    </div>
    <div class="stack">
      ${scan?scanForm(p,boot,value):`<div><h3>${esc(p.systems[0].name)}</h3>
        <p>气相固定几何单点，2–8 帧，每帧 2–256 个原子，合计最多 1024 个原子。请保持同一原子顺序、组成、电荷与单重态。</p>
      </div>
      ${fields}`}
      <div class="stack" id="batch-preview">${refresh()}</div>
    </div>
  </div>`
}
function batchPreview(data,format) {
  const track=data.source==='trajectory'
  const details=[
    ['顺序',`${track?'原帧':data.source==='rdkit'?'代表':'帧'} ${data.indices.join(' → ')}`],
    ...(track&&data.sdf_positions?[['SDF 原条号',data.sdf_positions.join(' → ')]]:[]),
    ['计算规模',`${data.frame_count} × ${data.atom_count} = ${data.total_atoms} 个原子`],
    ['总电荷 / 多重度',`${data.charge>0?'+':''}${data.charge} e / ${data.multiplicity}`],
    ['总时限',`${data.timeout} 秒 · 按帧串行`]
  ]
  const scan=data.source==='distance'
  if(scan) details[0]=['实测锚间距',angstrom(data.distances_angstrom[0])+' → '+angstrom(data.distances_angstrom.at(-1))]
  return `<div class="demo batch-confirm">
    <div class="row between wrap"><strong>${esc(data.method)} · ${data.frame_count} 帧</strong>
      <span class="badge ${data.ready===true?'':'amber'}">${data.ready===true?'本机已配置':'仅预览'}</span></div>
    <dl>${details.map(([k,v])=>`<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>
    ${track?`${readingTable(data,format)}
      <div class="row wrap">${btn('trajectoryDownload','下载所选 XYZ','download','text')}<small>按批内顺序 · Å · 不含原注释</small></div>
      <small>固定几何单点不代表结合自由能。原帧顺序不表示时间。</small>`:''}
    <p>${esc(data.purpose)}</p>
    <details><summary>模型、假设和批次指纹</summary>
      <p>${esc(data.method)} / ${esc(data.basis)}</p>
      ${(data.assumptions||[]).map(t=>`<small>${esc(t)}</small>`).join('')}
      ${scan||track?`<code>原始 XYZ SHA-256　${esc(data.source_sha256)}</code>`:''}
      <code>批次 SHA-256　${esc(data.sha256)}</code>
    </details>
  </div>
  ${warnings(data.warnings)}
  ${data.ready===true?`<label class="check"><input type="checkbox" id="batch-consent">${track?'已核对原帧顺序、原子对应、电子态和预算。':scan?'已确认两个片段间未切断共价键，已核对锚点、电子态与预算。':'已核对原子顺序和同元素原子的对应关系、电子态及预算。'}同意将上述构型交给本机 tblite 计算本批次并保存输出。</label>
    <div class="row end">${btn('close','取消','','outline')}${btn('batchRun','运行本批次','play','primary','disabled')}</div>`:
    '<p>本机未配置 xTB，尚未运行。启用引擎后需重新预览。</p>'+xtbSetup}`
}

export function completeBatch(r,p) {
  return r?.engine==='xtb-batch'&&r.status==='success'&&r.complete===true&&r.success_count===r.frame_count&&
    Array.isArray(r.frames)&&r.frame_count>=2&&r.frame_count<=8&&r.frames.length===r.frame_count&&
    r.frames.every(Boolean)&&validDistanceResult(r)&&linkedBatch(p,r)&&new Set(r.frames.map(f=>f.source_index)).size===r.frame_count&&
    r.frames.every((f,i)=>Number.isInteger(f.source_index)&&f.source_index>=1&&f.frame_index===i+1&&
      f.status==='success'&&Number.isFinite(f.energy_eh)&&
      Number.isFinite(f.relative_kj_mol)&&f.relative_kj_mol>=0&&Number.isFinite(f.max_force_eh_bohr)&&f.max_force_eh_bohr>=0)&&
    Number.isInteger(r.lowest_frame)&&r.lowest_frame>=1&&r.lowest_frame<=r.frame_count&&
    r.frames[r.lowest_frame-1].relative_kj_mol===0&&
    r.frames[r.lowest_frame-1].energy_eh===Math.min(...r.frames.map(f=>f.energy_eh))
}
export function comparisonHTML(r,format,index,p,download) {
  if(r.engine!=='xtb-batch') return ''
  const track=r.batch_source==='trajectory'
  if(!linkedBatch(p,r)) return '<p class="warning">原帧、批次或测量无法核对，已停用排名和后续操作。请检查轨迹原件。</p>'
  const rdkit=r.batch_source==='rdkit',scan=r.batch_source==='distance',done=completeBatch(r,p)
  const readings=track&&r.selected_measurements.length>0
  const trackLabel=r.sdf_positions?'批内 / 原帧 / SDF 条':'批内 / 原帧'
  const cell=(v,ok,label)=>{
    const available=ok&&Number.isFinite(v)
    return `<td data-label="${label}"${available?` title="${v}"`:''}>${available?esc(format(v)):'—'}</td>`
  }
  return `<section class="comparison-table${track?' track-table':scan?' scan-table':''}">
    <div class="row between wrap"><strong>${track?'轨迹选帧':scan?'片段距离序列':rdkit?'RDKit 代表构象':'多帧 XYZ'} · ${esc(r.success_count)} / ${esc(r.frame_count)} 成功</strong>
      ${done?`<span class="badge">本批最低 · 帧 ${r.lowest_frame}${track?' / 原帧 '+r.indices[r.lowest_frame-1]:''}</span>`:'<span class="badge amber">批次不完整</span>'}
    </div>
    ${scan?`<small>锚原子 ${esc(r.scan?.anchor_a)} → ${esc(r.scan?.anchor_b)} 号 · 原始距离 ${angstrom(r.initial_distance_angstrom)}。片段 1 固定，片段 2 刚性平移。${done?'横轴为实际锚间距。':''}</small>`:''}
    ${readings?readingTable(r,format,done)+'<details class="batch-more"'+(done?'':' open')+'><summary>查看各帧总能与最大力</summary>':''}
    <div class="table-scroll" tabindex="0" role="region" aria-label="固定几何逐帧比较">
    <table><thead><tr><th>${track?trackLabel:scan?'帧 / 距离<br>Å':rdkit?'帧 / 代表':'帧 / 原序'}</th><th>总能<br>Eₕ</th>${done?'<th>ΔE<br>kJ/mol</th>':''}<th>最大力<br>Eₕ/bohr</th></tr></thead>
    <tbody>${(r.frames||[]).map(f=>{
      const ok=f.status==='success'
      return `<tr class="${done&&f.frame_index===r.lowest_frame?'minimum':''}">
        <th data-label="${track?trackLabel:'帧 / 锚间距 Å'}" scope="row">${scan&&done&&Number.isInteger(index)?btn('relaxDistance',`${f.frame_index} / ${f.distance_angstrom.toFixed(4)}`,'','text',
          `data-i="${index}" data-frame="${f.frame_index}" aria-label="选择第 ${f.frame_index} 帧 · ${angstrom(f.distance_angstrom)} 松弛"`):
          esc(f.frame_index)+' / '+(scan?angstrom(f.distance_angstrom):esc(f.source_index))+(r.sdf_positions?' / '+r.sdf_positions[f.frame_index-1]:'')}</th>
        ${cell(f.energy_eh,ok,'总能 Eₕ')}${done?cell(f.relative_kj_mol,ok,'ΔE kJ/mol'):''}${cell(f.max_force_eh_bohr,ok,'最大力 Eₕ/bohr')}</tr>
        ${ok?'':`<tr><td colspan="3" class="failure">帧 ${esc(f.frame_index)} 未成功 · ${esc(f.summary||'请查阅本批次记录')}</td></tr>`}`
    }).join('')}</tbody></table></div>${readings?'</details>':''}
    ${track&&r.sdf_positions?`<small>按批内顺序对应 SDF 原条号　${r.sdf_positions.join(' → ')}</small>`:''}
    ${track?trajectoryComparison(p,r,download):''}
    <small>${done?'ΔE 为各帧相对本批最低总能的差值。固定构型初筛，不能据此推断布居、自由能或全局最低点。':'仅保留成功帧的原始结果。缺少完整数据，不能排序或确定最低帧。'}${track?'不能推断成键、动力学或结合自由能。':rdkit?'请勿混用 MMFF94s 与 GFN2-xTB 的能量基准。':''}</small>
    ${scan&&done?`<small>${Number.isInteger(index)?'点击帧号可预览无约束松弛。':''}${r.frames[0].relative_kj_mol===0||r.frames.at(-1).relative_kj_mol===0?'最低采样能出现在区间端点，注意范围限制。':''}最低采样点不能确定平衡距离或势垒。</small>`:''}
  </section>`
}

export function batchController({state,api,endpoint,dialog,closeModal,busy,job,pickFile,readFile,downloadPath,formatValue}) {
  let scene,source,frames=[],ticket,timer,previous,scan=false
  const track=()=>source?.engine==='trajectory'

  function destroy() {
    clearTimeout(timer)
    timer=null
    scene?.destroy()
    scene=source=ticket=previous=null
    frames=[]
    scan=false
  }
  function showFrame(i) {
    const frame=frames[i]
    const sameAtoms=scene.data&&frame&&scene.data.atoms.length===frame.atoms.length&&
      frame.atoms.every((a,j)=>a.element===scene.data.atoms[j].element)
    const preserve=sameAtoms?{rx:scene.rx,ry:scene.ry,rz:scene.rz,tx:scene.tx,ty:scene.ty,zoom:scene.zoom,
      labels:scene.labels,measuring:scene.measuring,pair:scene.pair.slice()}:null
    const title=track()&&frame?`<h2>原帧 ${frame.source_index}</h2><small>批内第 ${i+1} 帧${frame.sdf_position?' · SDF 原条 '+frame.sdf_position:''}</small>`:scan?`<h2>第 ${i+1} 帧</h2><small>${angstrom(frame.distance_angstrom)}</small>`:frame?`<h2>${source?'代表':'帧'} ${i+1}</h2><small>${frame.atoms.length} 个原子</small>`:''
    scene.set(frame,title,legend(frame?.atoms),`${icon('layers',40)}<p>${source?'暂无可预览的构象，请检查本轮文件。':'载入多帧 XYZ 后可逐帧查看构型。'}</p>`,frame?.anchors)
    if(preserve) {
      Object.assign(scene,preserve)
      scene.hint()
    }
    $$('#frame-tabs button').forEach((el,n)=>{
      el.classList.toggle('active',i===n)
      el.setAttribute('aria-pressed',String(i===n))
    })
  }
  function updateFrames(text) {
    frames=displayFrames(text,source?24:8)
    $('#frame-tabs').innerHTML=frames.map((_,i)=>btn('showFrame',`${source?'代表':'帧'} ${i+1}`,'','',`data-i="${i}"`)).join('')
    showFrame(0)
  }
  function invalidate() {
    ticket=null
    if(track()) {
      frames=[]
      $('#frame-tabs').replaceChildren()
      scene.set(null,'','',`${icon('layers',40)}<p>填写原帧号，预览后可逐帧查看坐标。</p>`)
    }
    $('#batch-preview').innerHTML=refresh()
    if(previous!=null) $('#batch-preview').insertAdjacentHTML('beforeend',btn('undoBatch','撤销替换','reset','text'))
  }
  function remember(value) {
    if(track()) return
    if(source) state.batchRep={run:source.run_id,value}
    else state.batchText=value
  }
  function replace(text,undo=false) {
    const field=$('#batch-value')
    if(text.length>1_000_000) throw Error('批次 XYZ 上限为 100 万字符。')
    previous=undo?null:field.value
    field.value=text
    remember(field.value)
    invalidate()
    clearTimeout(timer)
    timer=null
    updateFrames(field.value)
  }
  async function open(index) {
    const p=state.project,r=Number.isInteger(index)?p.results[index]:null
    const file=r?representativeFile(p,r):null
    if(r?!file:p.selected_plan_id!==xyzPlan) throw Error('当前没有可用于复算的结果。')
    const value=r?(state.batchRep?.run===r.run_id?state.batchRep.value:''):state.batchText||''
    dialog(batchName,batchDialog(p,state.boot,r,value),'wide structure-modal batch-modal')
    source=r
    scene=new Scene($('.batch-view .scene'))
    updateFrames(r?'':value)
    if(r) await busy('正在读取本轮代表构象…',async()=>{
      const url=localURL(file.url)
      if(!url||new URL(url).pathname!==endpoint('/files/'+file.id)) throw Error('构象文件缺少本项目的有效地址。')
      const res=await fetch(url,{mode:'same-origin',referrerPolicy:'same-origin',redirect:'error',cache:'no-store'})
      if(!res.ok) throw Error('无法读取本轮代表构象，请检查项目文件。')
      updateFrames(await res.text())
    })
  }
  function updateDistance() {
    const p=state.project,values=readScan(),pair=anchorPair(values)
    state.distanceDraft={...values,start_angstrom:$('#scan-start').value,stop_angstrom:$('#scan-stop').value}
    invalidate()
    frames=[]
    $('#frame-tabs').replaceChildren()
    scanBudget(p,values)
    const g=p.structures[0]
    scene.set({...g,anchors:pair},'<h2>原始结构</h2>',legend(g.atoms),'',pair)
  }
  function distanceOpen() {
    const p=state.project
    if(!distanceModel(p)) throw Error('请先核对 XYZ 和两个完整片段。')
    dialog('刚性片段距离序列',batchDialog(p,state.boot,null,state.distanceDraft,true),'wide structure-modal batch-modal scan-modal')
    scan=true
    setupFrameKeys()
    scene=new Scene($('.batch-view .scene'))
    updateDistance()
  }
  function setupFrameKeys() {
    $('#frame-tabs').onkeydown=e=>{
      if(e.altKey||e.metaKey||e.ctrlKey||!frames.length) return
      const i=Number(e.target.dataset.i)
      const next={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:frames.length-1}[e.key]
      if(!Number.isInteger(next)) return
      e.preventDefault()
      if(frames[next]) {
        showFrame(next)
        $('#frame-tabs').children[next].focus()
      }
    }
  }
  function trajectoryBatch(index,ids=[]) {
    const p=state.project,r=p.results[index]
    if(!trajectorySource(p,r)) throw Error('当前没有可核对的原始轨迹，请重新打开项目。')
    const value=ids.join(', ')
    if(value) trajectoryRequest(p,r,value)
    dialog('原帧单点比较 · GFN2-xTB',batchDialog(p,state.boot,r,value),'wide structure-modal batch-modal scan-modal track-modal')
    source=r
    setupFrameKeys()
    scene=new Scene($('.batch-view .scene'))
    invalidate()
    $('#batch-value').focus()
  }
  function input(el) {
    if(scan&&el.closest('.scan-form')) return updateDistance()
    if(el.id==='batch-consent') $('[data-act=batchRun]').disabled=!el.checked
    if(el.id!=='batch-value') return
    previous=null
    remember(el.value)
    invalidate()
    clearTimeout(timer)
    if(!source) timer=setTimeout(()=>{timer=null;updateFrames(el.value)},180)
  }
  async function preview() {
    const keyboard=(scan||track())&&document.activeElement?.matches('[data-act=batchPreview]:focus-visible')
    const value=scan?JSON.stringify(readScan()):$('#batch-value').value
    invalidate()
    const project=state.project,origin=source,field=$('#batch-value')
    const body=scan?scanRequest(project,readScan()):batchRequest(project,source,value)
    await busy('本机正在核对组成、电子态和帧序…',async()=>{
      const data=await api(endpoint('/xtb/preview'),body)
      const system=state.project.systems[0]
      if(!validPreview(data,body)||data.charge!==system.charge||data.multiplicity!==system.multiplicity||
        (source?.engine==='rdkit'&&data.available_count!==representatives(source))) throw Error('批次预览与当前输入不相符，请重新核对。')
      if(body.source==='trajectory') {
        const checked=await checkTrajectoryFrames(project,origin,body,data)
        if(!field.isConnected||field.value!==value||source!==origin||state.project!==project) return
        frames=checked
        $('#frame-tabs').innerHTML=frames.map((f,i)=>btn('showFrame',`${i+1}<small>原帧 ${f.source_index}${f.sdf_position?' · 原条 '+f.sdf_position:''}</small>`,
          '','',`data-i="${i}" aria-label="批内第 ${i+1} 帧，原帧 ${f.source_index}${f.sdf_position?'，SDF 原条 '+f.sdf_position:''}"`)).join('')
        showFrame(0)
      }
      if(scan) {
        frames=checkDistanceFrames(state.project,body,data)
        $('#frame-tabs').innerHTML=frames.map((f,i)=>btn('showFrame',`${i+1}<small>${f.distance_angstrom.toFixed(3)} Å</small>`,
          '','',`data-i="${i}" aria-label="第 ${i+1} 帧，${angstrom(f.distance_angstrom)}"`)).join('')
        showFrame(0)
      }
      if(!source&&timer) {
        clearTimeout(timer)
        updateFrames(value)
        timer=null
      }
      ticket={body,value,preview_id:data.preview_id,ready:data.ready===true,project,origin,view:data}
      $('#batch-preview').innerHTML=batchPreview(data,formatValue)
      if(source?.engine==='rdkit'&&frames.length) showFrame(data.indices[0]-1)
      $((scan||track())&&matchMedia('(max-width:920px)').matches?'.scan-modal .batch-view':'#batch-preview').scrollIntoView({block:'nearest'})
    })
    if(keyboard) $('#frame-tabs button')?.focus()
  }
  function checkTicket() {
    const {project,origin,body,view,value}=ticket
    if(project!==state.project||origin!==source||body.plan_id!==project.selected_plan_id||
       value!==(scan?JSON.stringify(readScan()):$('#batch-value').value)||
       body.source==='trajectory'&&!linkedSelection(project,source,view)) {
      invalidate()
      throw Error('批次内容已改变，需重新预览。')
    }
  }
  function trajectoryDownload() {
    if(ticket?.body.source!=='trajectory') return
    checkTicket()
    const {view}=ticket
    const url=URL.createObjectURL(new Blob(view.preview_frames,{type:'text/plain;charset=utf-8'}))
    downloadPath(url,`MolWeave-${view.source_run_id}-${view.indices.join('-')}.xyz`)
    setTimeout(()=>URL.revokeObjectURL(url),10000)
  }
  function execute() {
    if(!ticket?.ready||!$('#batch-consent')?.checked) return
    checkTicket()
    const data={...ticket.body,preview_id:ticket.preview_id,consent:true}
    closeModal()
    return job('xtb-batch',data)
  }
  const actions={
    trajectoryBatch,trajectoryDownload,distanceOpen,batchOpen:open,showFrame,batchPreview:preview,batchRun:execute,
    batchExample:()=>replace(state.boot.xtb_batch_example),
    undoBatch:()=>replace(previous,true),
    batchFile:()=>{
      const field=$('#batch-value')
      pickFile('.xyz,.txt',async file=>{
        const text=await readFile(file,4*1024**2)
        if(field.isConnected) replace(text)
      })
    }
  }
  return {actions,destroy,input}
}
