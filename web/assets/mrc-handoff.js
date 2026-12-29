// Explicit local handoff. A project source is a registered file id and
// digest, never a path. Uploaded text is opaque; no comments enter the UI.
import { $, btn, esc, icon } from './ui.js'
import { sha } from './precision.js'
import { readField,invalidField } from './mrc-field.js'
import { mountView } from './mrc-view.js'

const prefix='/api/mrc/',archive='MolWeave-PyMOL-MRC.zip'
const limit=16*1024**2
const invalid='未收到与本次选择一致的网格和摘要。请重新选择并预览。'
const expired='预览已失效。请检查文件和项目来源，重新预览后再下载。'
const changed='文件已变化或无法读取，请重新选择原件。'
const binary='含空字节。请提供 UTF-8 或 ASCII 格式的文本 CUBE。'
const normal='set normalize_ccp4_maps, 0'
const quantities={
  difference:['差分电子密度','正值与负值分别表示相对所用参考态的局部密度增加与减少。请核对相减次序和参考片段。'],
  density:['总电子密度','应为非负电子密度。请勿把差分场、自旋密度或电势当作总密度。'],
  orbital:['轨道振幅','正负表示相对相位，整体符号可反转。不能由此判断电子密度增减或电荷正负。']
}
const labels={example:'手工教学网格',file:'外部文件 · 用户指定物理量',imported:'项目导入 · 按原声明',pyscf:'项目实算 · PySCF'}
const known=q=>Object.hasOwn(quantities,q)
const whole=(n,max,min=1)=>Number.isSafeInteger(n)&&n>=min&&n<=max
const text=s=>typeof s==='string'&&s.length>0&&s.length<=1024&&!/[\u0000-\u001f\u007f]/.test(s)
const triple=(a,test=Number.isFinite)=>Array.isArray(a)&&a.length===3&&a.every(test)
const close=(a,b)=>Math.abs(a-b)<=1e-10*Math.max(1,Math.abs(a),Math.abs(b))
const check=ok=>{if(!ok) throw Error(invalid)}
const cube=f=>f?.kind==='cube'&&f.scope==='result'&&/^[a-f0-9]{32}$/.test(f.id)&&sha(f.sha256)
const number=x=>String(+x.toPrecision(7))
const signed=x=>(x>0?'+':'')+number(x)
const bytes=n=>n.toLocaleString('zh-CN')+' 字节'

export function mrcFileButton(f,label='读图 / PyMOL MRC') {
  if(!cube(f)) return ''
  return btn('mrcOpen',label,'layers','text mrc-link',`data-mrc-file="${f.id}" aria-haspopup="dialog"`)
}

export function mrcProjectSources(p) {
  if(!p?.selected_plan_id||!p.id||!p.updated_at) return []
  return (p.files||[]).filter(cube).map(f=>{
    const event=p.events?.find(e=>e.action==='import_cube'&&e.run_id===f.run_id&&
      e.system_id===f.system_id&&e.plan_id===p.selected_plan_id)
    const quantity=event?.quantity??f.quantity
    const source=event?'imported':'pyscf'
    return {source,quantity,size:f.size,hash:f.sha256,
      label:`${event?'导入':'PySCF'} · ${known(quantity)?quantities[quantity][0]:'待核对'} · ${f.system_id} · ${f.run_id}`,
      query:{project_id:p.id,plan_id:p.selected_plan_id,updated_at:p.updated_at,
        file_id:f.id,file_sha256:f.sha256,confirm_local:true}}
  })
}

export function mrcFileError(files) {
  const f=files?.[0]
  if(files?.length!==1||!f||!/\.(?:cube|cub)$/i.test(f.name)||!whole(f.size,Number.MAX_SAFE_INTEGER))
    return '请选择一份非空的 .cube 或 .cub 文件。请先解压单份标量场。'
  return f.size>limit?'原件超过 16 MiB。请从原计算另行导出符合限制的单场网格。':''
}

async function readFile(file,quantity,signal) {
  let raw,digest
  try {
    raw=new Uint8Array(await file.arrayBuffer())
    if(signal.aborted||raw.length!==file.size) throw Error()
    digest=await crypto.subtle.digest('SHA-256',raw)
  } catch {throw Error(changed)}
  if(raw.includes(0)) throw Error(binary)
  const hash=Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('')
  const parts=[]
  // All but the last chunk must end on a full base64 triplet.
  for(let i=0;i<raw.length;i+=12288)
    parts.push(btoa(String.fromCharCode(...raw.subarray(i,i+12288))))
  return {source:'file',quantity,hash,size:raw.length,
    query:{content_base64:parts.join(''),quantity,confirm_local:true}}
}

// Reject stale results and malformed or inconsistent coordinates before
// offering a download. The local service independently verifies source bytes.
export function validateMrc(v,source,version) {
  check(v&&v.version===version&&v.source===source.source&&Object.hasOwn(labels,v.source)&&
    v.quantity===source.quantity&&known(v.quantity)&&v.label===quantities[v.quantity][0]&&
    v.unit===(v.quantity==='orbital'?'bohr^(-3/2)':'e/bohr³')&&
    typeof v.preview_id==='string'&&/^[a-z0-9_-]{32}$/i.test(v.preview_id)&&whole(v.expires_in,3600)&&
    sha(v.source_sha256)&&sha(v.mrc_sha256)&&sha(v.xyz_sha256)&&(!source.hash||source.hash===v.source_sha256)&&
    whole(v.source_bytes,limit)&&(!source.size||source.size===v.source_bytes)&&
    whole(v.atom_count,20000)&&typeof v.has_lithium==='boolean')
  check(triple(v.shape,n=>whole(n,512,2))&&whole(v.points,2000000)&&
    v.points===v.shape.reduce((a,b)=>a*b)&&triple(v.origin_angstrom)&&triple(v.last_angstrom)&&
    triple(v.cell_angstrom)&&triple(v.step_angstrom,x=>Number.isFinite(x)&&x>0)&&
    v.shape.every((n,i)=>close(v.last_angstrom[i],v.origin_angstrom[i]+(n-1)*v.step_angstrom[i])&&
      close(v.cell_angstrom[i],n*v.step_angstrom[i]))&&
    [v.max_position_error_angstrom,v.max_value_error].every(x=>Number.isFinite(x)&&x>=0))
  for(const point of [v.minimum,v.maximum]) {
    check(point&&Number.isFinite(point.value)&&Number.isFinite(point.stored)&&Math.fround(point.value)===point.stored&&
      triple(point.index,(n,i)=>whole(n,v.shape[i]))&&triple(point.position_angstrom)&&
      point.index.every((n,i)=>close(point.position_angstrom[i],v.origin_angstrom[i]+(n-1)*v.step_angstrom[i])))
  }
  check(v.minimum.value<=v.maximum.value&&(v.quantity!=='density'||v.minimum.value>=0)&&
    Array.isArray(v.levels)&&v.levels.length<=2&&v.levels.every(x=>Number.isFinite(x)&&x!==0&&
      Math.fround(x)>v.minimum.stored&&Math.fround(x)<v.maximum.stored)&&
    Array.isArray(v.notes)&&v.notes.every(text)&&Array.isArray(v.files)&&v.files.every(x=>text(x)&&/^[a-z0-9][a-z0-9._-]*$/i.test(x))&&
    ['field.mrc','structure.xyz','field.cube','grid.json','pymol.txt','README.txt'].every(k=>v.files.includes(k)))
  return v
}

function picker(sources) {
  return `<div id="mrc-root">
    <div id="mrc-form" class="stack">
      <div><p>直接在本机旋转等值面、切层读数，也可转成 MRC 交给 PyMOL。无需安装查看器。</p>
        <small>单个 .cube / .cub · UTF-8 或 ASCII · ≤ 16 MiB</small></div>
      <div class="row wrap mrc-actions">
        <input type="file" id="mrc-file" accept=".cube,.cub" autocomplete="off" hidden>
        <button type="button" id="mrc-choose" class="outline">${icon('upload')}选择 CUBE</button>
        <button type="button" id="mrc-example" class="text">${icon('layers')}试用教学差分场</button>
      </div>
      ${sources.length?`<label>或从当前项目选取
        <select id="mrc-project" autocomplete="off"><option value="">按物理量、体系和运行编号选择</option>
          ${sources.map(s=>`<option value="${s.query.file_id}">${esc(s.label)}</option>`).join('')}
        </select></label>`:''}
      <div id="mrc-picked" hidden>
        <div class="row between wrap"><strong id="mrc-source"></strong>
          <button type="button" id="mrc-clear" class="text">清除</button></div>
        <label id="mrc-kind">按原计算核对物理量
          <select id="mrc-quantity" autocomplete="off">
            <option value="">请选择，不从注释或文件名推断</option>
            <option value="density">总电子密度 · e/bohr³</option>
            <option value="difference">差分电子密度 · e/bohr³</option>
            <option value="orbital">轨道振幅 · bohr⁻³ᐟ²</option>
          </select></label>
        <small id="mrc-hint" role="status"></small>
      </div>
      <details id="mrc-limits"><summary>哪些网格能用？</summary>
        <p>限 1–20,000 个原子和一个标量场。原子数和各轴格点数为正，沿 X、Y、Z 正向对齐，每轴 2–512 点，合计最多 200 万点。</p>
        <p>原点、原子坐标和步长均用 bohr。数值按 X 最慢、Z 最快排列。负计数、多轨道、斜轴、静电势和自旋密度不适用。</p>
      </details>
      <label class="check"><input id="mrc-local" type="checkbox" autocomplete="off" disabled>
        <span id="mrc-consent">我有权使用所选数据，同意在本机临时读取和转换。</span></label>
      <small>仅供普通非生物分子和材料。完整原件交给本机服务核对，不写入项目、不联网、不执行其中的内容。</small>
      <button type="button" class="primary" id="mrc-preview" disabled>核对网格并预览</button>
    </div>
    <div id="mrc-status" role="status" tabindex="-1"></div>
    <div id="mrc-error" role="alert" tabindex="-1"></div>
    <button type="button" class="outline" id="mrc-cancel" hidden>取消等待</button>
    <div id="mrc-result"></div>
  </div>`
}

const axes=['X','Y','Z']
function interval(v) {
  const lo=v.minimum.stored,hi=v.maximum.stored
  if(lo===hi||!v.levels.length) return ''
  const at=x=>6+288*((x-lo)/(hi-lo))
  const mark=x=>`<circle cx="${at(x)}" cy="11" r="4.5" fill="currentColor"/>`
  return `<svg viewBox="0 0 300 22" class="mrc-interval" aria-hidden="true">
    <path d="M6 5v12 M6 11h288 M294 5v12" stroke="currentColor" opacity=".55"/>
    ${lo<0&&hi>0?`<path d="M${at(0)} 1v20" stroke="currentColor" stroke-dasharray="2 2"/>`:''}
    ${v.levels.map(mark).join('')}
  </svg>`
}

export function mrcSummary(v,selection) {
  const unit=v.quantity==='orbital'?'bohr⁻³ᐟ²':esc(v.unit),source=esc(selection.label||labels[v.source])
  const levels=v.levels.map(n=>(n>0?'+':'')+n).join(' / ')
  const range=interval(v)
  const palette=v.levels.length===2&&v.notes.find(n=>n.includes('蓝')&&n.includes('橙'))?.split('。')[0]
  const reference=v.source==='pyscf'&&v.quantity==='difference'&&v.notes[0]
  return `<div class="row between wrap mrc-heading">
      <div><h3 id="mrc-title" tabindex="-1">${esc(v.label)} · ${unit}</h3>
        <small>${source} · ${v.atom_count} 个原子 · <span class="mrc-shape">${v.shape.join(' × ')} 点</span></small></div>
      <button id="mrc-back" class="text" type="button">${icon('reset',15)}重新选择</button>
    </div>
    ${v.source==='example'?'<p class="mrc-teaching">手工构造的虚构教学样例，仅演示坐标和正负号。</p>':''}
    <div class="row wrap mrc-view-nav">
      <button type="button" id="mrc-view" class="outline" aria-expanded="false" aria-controls="mrc-viewer">查看三维与截面</button>
      <small id="mrc-view-info">仅本机临时显示坐标和场值，可保存 PNG 或 CSV。无需 PyMOL。</small>
    </div>
    <div id="mrc-viewer" hidden></div>
    <div id="mrc-overview">
    <div class="mrc-panels">
      <section>
        <strong>采样范围 · Å</strong>
        <table aria-label="各轴格点与坐标，单位埃">
          <thead><tr><th>轴</th><th>点数</th><th>首点 → 末点</th><th>步长</th></tr></thead>
          <tbody>${axes.map((axis,i)=>`<tr><th scope="row">${axis}</th><td>${v.shape[i]}</td>
            <td><span>${number(v.origin_angstrom[i])} →</span> <span>${number(v.last_angstrom[i])}</span></td><td>${number(v.step_angstrom[i])}</td></tr>`).join('')}</tbody>
        </table>
        <small>首点就是原点。N 个点有 N−1 段间距，无半格平移。MRC 单元长度按 N 段写入。</small>
      </section>
      <section>
        <strong>MRC 值域 · ${unit}</strong>
        <div class="row between mrc-ends"><span>${signed(v.minimum.stored)}</span><span>${signed(v.maximum.stored)}</span></div>
        ${range}
        <p id="mrc-levels">${levels?`示意等值 ${levels} ${unit}`:'没有落在量程内的示意等值。'}</p>
        ${range?`<small>圆点标等值${v.minimum.stored<0&&v.maximum.stored>0?'，虚线标零点':''}。相近的标记可能重叠。</small>`:''}
        ${palette?`<small>本包 PyMOL 配色为${esc(palette)}。跨图对照请看数值正负号。</small>`:''}
        ${reference?`<small>${esc(reference)}</small>`:''}
        <small>${quantities[v.quantity][1]}</small>
      </section>
    </div>
    <details id="mrc-precision">
      <summary>复核格点、精度与来源摘要</summary>
      <p>共 ${v.points.toLocaleString('zh-CN')} 点。CUBE 中 Z 最快，MRC 中 X 最快。只调整存储顺序，场值不归一化，不插值。坐标从 bohr 转为 Å。</p>
      <p>各轴按首点、末点、步长、MRC 单元长度列出，单位 Å。单元长度用于恢复步长，不代表晶胞或周期性。</p>
      ${axes.map((axis,i)=>`<div><b>${axis}</b>　${[v.origin_angstrom,v.last_angstrom,v.step_angstrom,v.cell_angstrom].map(row=>row[i]).join(' · ')}</div>`).join('')}
      <p>最大单轴位置误差 ${v.max_position_error_angstrom} Å，场值最大绝对误差 ${v.max_value_error} ${unit}。格点按 X、Y、Z 顺序，从 1 开始。</p>
      ${[v.minimum,v.maximum].map((p,i)=>`<p><b>${i?'最大':'最小'}值</b>　格点 (${p.index.join(', ')})，坐标 (${p.position_angstrom.join(', ')}) Å<br>
        CUBE ${p.value} → MRC Float32 ${p.stored} ${unit}</p>`).join('')}
      <p>原件 ${bytes(v.source_bytes)} · SHA-256<code id="mrc-hash">${v.source_sha256}</code></p>
      <p>field.mrc · SHA-256<code>${v.mrc_sha256}</code></p>
      ${v.notes.filter(n=>n!==reference).map(n=>`<small>${esc(n)}</small>`).join('')}
    </details>
    <div class="mrc-steps">
      <strong>在 PyMOL 中按原值看图</strong>
      <p>解压后核对 pymol.txt，在空场景中切到解压目录。先关闭归一化，再加载 field.mrc。</p>
      <div class="row wrap"><code id="mrc-normal" tabindex="0">${normal}</code>
        <button id="mrc-copy" type="button" class="text">复制首条命令</button></div>
      <small id="mrc-copied" role="status"></small>
      <small>按文件说明手动加载 structure.xyz。XYZ 不记录键级或片段。${v.has_lithium?'配套命令会移除 Li 的自动连线，不绘制 Li–O 键。':''}工作台不运行命令。</small>
    </div>
    <div class="mrc-package">
      <small>${v.files.map(esc).join(' · ')}，另含校验与署名。CUBE 已去掉原注释。</small>
      <label class="check"><input type="checkbox" id="mrc-confirm" autocomplete="off">
        我确认下载包含原子坐标、完整标量场和来源摘要的 ZIP，分享前会核对范围。</label>
      <button type="button" class="primary" id="mrc-save" disabled>${icon('download')}下载 PyMOL 交接 ZIP</button>
    </div></div>`
}

export function mrcHandoff({state,api,dialog,downloadPath}) {
  let active
  const el=(c,id)=>$('#mrc-'+id,c.root)
  const live=c=>active===c&&c.root.isConnected&&c.modal.open&&state.boot===c.boot&&
    state.step===c.step&&state.project===c.p&&state.project?.selected_plan_id===c.plan&&
    state.project?.updated_at===c.updated&&state.dirty===c.dirty
  const fresh=c=>Date.now()<c.until&&performance.now()<c.deadline
  function dispose(c) {
    c.viewer?.destroy()
    c.viewer=null
    c.modal.classList.remove('mv-open')
  }
  function revoke(c) {
    if(c.view&&c.reading)api(prefix+'revoke',{preview_id:c.view.preview_id}).catch(()=>{})
    c.reading=false
    dispose(c)
    c.op?.abort()
    clearTimeout(c.timer)
    c.op=c.view=null
    c.result.replaceChildren()
    c.modal.classList.remove('mrc-wide')
    c.local.checked=false
    c.status.textContent=c.error.textContent=''
    c.cancel.hidden=true
    c.form.hidden=false
  }
  function destroy() {
    if(!active) return
    revoke(active)
    active.input.value=''
    active.source=null
    active.root.replaceChildren()
    active=null
  }
  function controls(c) {
    const s=c.source,file=s?.source==='file',q=s?.quantity
    el(c,'picked').hidden=!s
    el(c,'kind').hidden=!file
    el(c,'source').textContent=!s?'':file?'已选 CUBE · '+bytes(s.size):s.label||'教学示例 · 差分电子密度'
    el(c,'hint').textContent=!s?'':s.source==='example'?'手工非立方网格，含正负值。仅演示格式和读数。':
      (file?'':s.source==='imported'?'按导入时声明的物理量核对。':'从这次 PySCF 计算读取。')+
      (known(q)?quantities[q][1]:'仅支持总电子密度、差分电子密度和轨道振幅。')
    el(c,'consent').textContent=file||s?.source==='imported'?
      '我有权使用并确认物理量，原点、原子坐标与步长均用 bohr，X 最慢、Z 最快。同意仅在本机核对。':
      '我有权使用所选数据，同意在本机临时读取和转换。'
    c.local.disabled=!!c.op||!s||!known(q)
    c.preview.disabled=c.local.disabled||!c.local.checked
  }
  function select(c,s,message='') {
    revoke(c)
    c.source=s
    c.input.value=''
    c.quantity.value=s?.source==='file'?s.quantity:''
    if(c.project) c.project.value=s?.query?.file_id||''
    controls(c)
    c.modal.scrollTop=0
    if(message) {
      c.error.textContent=message
      c.error.focus()
    } else if(s?.source==='file') c.quantity.focus()
    else if(s) c.local.focus()
    else c.choose.focus()
  }
  function checkContext(c) {
    if(live(c)) return true
    if(active===c) {
      revoke(c)
      c.source=null
      c.form.hidden=true
      c.error.textContent='当前项目或页面已变化。请关闭后重新打开工具。'
      c.error.focus()
    }
    return false
  }
  function current(c,op) {
    if(c.op!==op||!checkContext(c)) return false
    if(!c.view||fresh(c)) return true
    select(c,c.source,expired)
    return false
  }
  function failure(c,e) {
    const message=e.httpStatus===403?'本机服务会话已失效。请先保留草稿，刷新后再试。':
      [400,404,409,413,422].includes(e.httpStatus)&&text(e.message)?e.message:
      [invalid,invalidField,expired,changed,binary].includes(e.message)?e.message:'本机核对失败，请检查文件与工作台后重试。'
    select(c,e.message===changed?null:c.source,message)
  }
  function allowed(c,v) {
    if(!checkContext(c)||v!==c.view||c.op||!c.reading)return false
    if(fresh(c))return true
    select(c,c.source,expired)
    return false
  }
  function toggle(c) {
    if(!c.viewer)return request(c,'view')
    if(!allowed(c,c.view))return
    const mount=el(c,'viewer'),show=mount.hidden
    mount.hidden=!show
    el(c,'overview').hidden=show
    el(c,'view').textContent=show?'返回预览与 ZIP':'查看三维与截面'
    el(c,'view').setAttribute('aria-expanded',String(show))
    el(c,'view-info').hidden=show
    c.modal.classList.toggle('mv-open',show)
    if(show)c.viewer.show()
    else {
      c.viewer.hide()
      el(c,'view').focus({preventScroll:true})
    }
    c.modal.scrollTop=0
  }
  async function request(c,mode) {
    const save=mode==='download',show=mode==='view'
    const s=c.source,v=c.view
    if(c.op||!s||!checkContext(c)) return
    if(show&&(!v||c.reading||el(c,'view').disabled))return
    if(save&&(!v||!el(c,'confirm')?.checked||el(c,'confirm').disabled))return
    if(!show&&!save&&(v||!c.local.checked||c.preview.disabled))return
    if(v&&!fresh(c)) return select(c,s,expired)
    const op=c.op=new AbortController()
    const started=Date.now(),clock=performance.now()
    c.error.textContent=''
    c.local.checked=false
    controls(c)
    if(v) {
      if(show)c.reading=true
      el(c,'view').disabled=true
      el(c,'confirm').checked=false
      el(c,'confirm').disabled=el(c,'save').disabled=true
    }
    c.status.textContent=show?'正在核对体数据与原子坐标…':save?'正在重核原件与本次预览…':'正在本机核对原件与 MRC 格点…'
    c.cancel.hidden=false
    c.cancel.focus()
    try {
      const source=s.file?await readFile(s.file,s.quantity,op.signal):s
      if(!current(c,op)) return
      if(v&&source.hash&&source.hash!==v.source_sha256) throw Error(changed)
      if(show) {
        const reply=await api(prefix+'view',{...source.query,preview_id:v.preview_id,
          source_sha256:v.source_sha256,confirm_view:true},false,op.signal)
        if(!current(c,op))return
        const grid=await readField(reply,v,op.signal)
        if(!current(c,op))return
        c.viewer=mountView(el(c,'viewer'),grid,()=>allowed(c,v),downloadPath)
        c.cancel.hidden=true
        c.status.textContent=''
        el(c,'confirm').disabled=el(c,'view').disabled=false
        c.op=null
        toggle(c)
        return
      }
      if(save) {
        const blob=await api(prefix+'download',{...source.query,preview_id:v.preview_id,
          source_sha256:v.source_sha256,confirm_coordinates:true},{attachment:archive},op.signal)
        check(blob instanceof Blob&&blob.size>22&&await blob.slice(0,4).text()==='PK\u0003\u0004')
        if(!current(c,op)) return
        const url=URL.createObjectURL(blob)
        try {downloadPath(url,archive)}
        finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        c.op=null
        c.cancel.hidden=true
        c.reading=false
        dispose(c)
        el(c,'view').hidden=el(c,'view-info').hidden=true
        c.status.textContent='已请求下载。再次下载请重新选择并预览。'
        c.status.focus()
        c.modal.scrollTop=0
        return
      }
      const data=await api(prefix+'preview',source.query,false,op.signal)
      if(!current(c,op)) return
      c.view=validateMrc(data,source,c.boot.version)
      c.until=started+data.expires_in*1000
      c.deadline=clock+data.expires_in*1000
      if(!fresh(c)) return select(c,s,expired)
      c.result.innerHTML=mrcSummary(data,s)
      c.form.hidden=true
      c.cancel.hidden=true
      c.status.textContent=''
      c.op=null
      c.modal.classList.add('mrc-wide')
      el(c,'title').focus({preventScroll:true})
      c.modal.scrollTop=0
      c.timer=setTimeout(()=>{if(active===c&&c.view===data) select(c,s,expired)},c.deadline-performance.now())
    } catch(e) {
      if(current(c,op)) failure(c,e)
    }
  }
  async function copy(c) {
    // Copy only this fixed setting. No user or server text becomes a command.
    const v=c.view
    try {
      await navigator.clipboard.writeText(normal)
      if(live(c)&&c.view===v) el(c,'copied').textContent='已复制关闭归一化的命令。'
    } catch {
      if(!live(c)||c.view!==v) return
      const node=el(c,'normal'),range=document.createRange(),selection=window.getSelection()
      node.focus()
      range.selectNodeContents(node)
      selection.removeAllRanges()
      selection.addRange(range)
      el(c,'copied').textContent='已选中命令，请按 Ctrl C 或 ⌘ C 复制。'
    }
  }
  function listen(c) {
    c.input.addEventListener('cancel',()=>{if(checkContext(c)) select(c,null)})
    c.root.onchange=e=>{
      e.stopPropagation()
      if(!checkContext(c)) return
      const node=e.target
      if(node===c.input) {
        const file=node.files[0],error=mrcFileError(node.files)
        return select(c,error?null:{source:'file',file,size:file.size,quantity:''},error)
      }
      if(node===c.project) return select(c,c.sources.find(s=>s.query.file_id===node.value))
      if(node===c.quantity&&c.source?.file) {
        revoke(c)
        c.source.quantity=node.value
        return controls(c)
      }
      if(node===c.local) controls(c)
      if(c.view&&node===el(c,'confirm')) el(c,'save').disabled=!node.checked||node.disabled
    }
    c.root.onclick=e=>{
      const b=e.target.closest('button')
      if(!b||b.disabled||!checkContext(c)) return
      e.stopPropagation()
      switch(b.id) {
        case 'mrc-choose': return c.input.click()
        case 'mrc-example': return select(c,{source:'example',quantity:'difference',query:{example:'signed',confirm_local:true}})
        case 'mrc-clear': case 'mrc-back': return select(c,null)
        case 'mrc-cancel':
          select(c,c.source)
          c.status.textContent='已取消等待，迟到的结果将被忽略。请重新确认。'
          return
        case 'mrc-preview': return request(c,'preview')
        case 'mrc-view': return toggle(c)
        case 'mrc-save': return request(c,'download')
        case 'mrc-copy': return copy(c)
      }
    }
  }
  function open(trigger) {
    if(active||!state.boot||!trigger?.isConnected||document.querySelector('dialog[open]')) return
    const p=state.project,sources=state.dirty?[]:mrcProjectSources(p)
    dialog('CUBE 读图与 MRC 交接',picker(sources),'mrc-modal')
    const root=$('#mrc-root')
    const c=active={root,trigger,sources,modal:root.closest('dialog'),p,plan:p?.selected_plan_id,
      updated:p?.updated_at,dirty:state.dirty,step:state.step,boot:state.boot,input:$('#mrc-file',root)}
    for(const id of ['form','choose','project','quantity','local','preview','status','error','cancel','result']) c[id]=el(c,id)
    listen(c)
    const id=trigger.dataset.mrcFile,s=sources.find(x=>x.query.file_id===id)
    select(c,s,id&&!s?'未找到这份登记文件。请重新打开项目并检查记录。':'')
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
