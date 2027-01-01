// Single package review. Hand off this verified original only on explicit A/B request. No project, engine or archive content is opened.
import {$,esc,icon} from './ui.js'
import {checksum,fileHash} from './report-check.js'
import {sha} from './precision.js'
import {supportedFrom} from './releases.js'
import {liCpId,sameReferences} from './li-cp.js'
import {basisComparison,basisRows,verifyBasisNumbers,verifyBasisSettings} from './li-basis.js'
import {liPair} from './li-pair.js'

const url='/api/li-basis/',attachment='MolWeave-li-basis-review.zip'
const versions=supportedFrom('0.84.0')
const members=['job.json','geometry.xyz','done.json','run.txt','output.log','receipt.json','points.csv',
  'comparison.csv','summary.json','manifest.json','README.txt','NOTICE','LICENSE','software/ATTRIBUTION.txt',
  'software/CITATION.cff','software/MolWeave.ris','software/MolWeave.enw','software/MolWeave.bib']
const planes=['xy','xz','yz'],charges={Li:3,O:8,C:6,H:1}
const ticket=id=>typeof id==='string'&&/^[\w-]{32}$/.test(id)
const plain=x=>typeof x==='string'&&x.length<=512&&!/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(x)
const invalid='返回的构型、批次、单点数值或来源与本次核对不符。请清除后重新选取原包。'
const expired='本次核对已过期。请再次确认原包，然后重新选择氧和投影。'
const check=ok=>{if(!ok) throw Error(invalid)}
const metric=(a,b,axes='xyz')=>Math.hypot(...Array.from(axes,k=>a[k]-b[k]))

export function liFileError(files) {
  const f=files?.[0]
  if(files?.length!==1||!f||!/\.zip$/i.test(f.name)||!Number.isSafeInteger(f.size)||f.size<=0)
    return '请只选择一份非空的换基组结果 ZIP。无需解压或改名。'
  return f.size>2*1024**2?'单锂独立结果 ZIP 最大 2 MiB。完整报告请用「核对报告 ZIP」。':''
}

// The service replays the original records. Also check the response against
// the browser's byte digest, the atom numbers, all distances and ten energies.
export function validateLiReceipt(v,{hash,bytes,expected,version}) {
  check(v?.version===version&&versions.includes(version)&&versions.includes(v.package_version)&&v.kind==='li_basis'&&
    (v.commit===null||typeof v.commit==='string'&&/^[a-f0-9]{40}$/.test(v.commit))&&
    ticket(v.preview_id)&&Number.isSafeInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600&&
    sha(hash)&&v.sha256===hash&&v.bytes===bytes&&v.compared===Boolean(expected)&&(!expected||hash===expected)&&
    v.checked_count===members.length&&v.file_count===members.length+1&&v.hashes&&
    Object.keys(v.hashes).length===members.length&&members.every(n=>sha(v.hashes[n]))&&
    Array.isArray(v.warnings)&&v.warnings.length<=12&&v.warnings.every(plain))
  const {atoms,lithium,distances,result:r}=v
  check(r?.schema==='molweave.li-basis.v1'&&r.task==='pyscf-li-basis'&&r.plan_id===liCpId&&r.system_id==='s1'&&
    r.status==='success'&&typeof r.run_id==='string'&&/^[0-9a-f]{12}$/.test(r.run_id)&&
    versions.indexOf(r.producer_version)<=versions.indexOf(v.package_version)&&
    r.input_sha256===v.hashes['job.json']&&r.geometry_sha256===v.hashes['geometry.xyz']&&
    sha(r.parent_input_sha256)&&r.input_sha256!==r.parent_input_sha256&&sha(r.source_sha256)&&
    r.charge===1&&r.multiplicity===1&&Array.isArray(atoms)&&atoms.length===r.atom_count&&
    atoms.length>=4&&atoms.length<=24&&Number.isInteger(lithium)&&atoms[lithium-1]?.element==='Li'&&
    atoms.every((a,i)=>a.index===i+1&&typeof a.element==='string'&&Object.hasOwn(charges,a.element)&&
      [a.x,a.y,a.z].every(Number.isFinite)&&(a.element==='Li')===(a.index===lithium)))
  const electrons=atoms.reduce((n,a)=>n+charges[a.element],-1)
  check(electrons===r.electrons&&electrons<=80&&electrons%2===0&&atoms.some(a=>a.element==='H')&&
    sameReferences(r.cp_fragments,[
      {label:'Li⁺',atoms:[lithium],charge:1,multiplicity:1,electrons:2},
      {label:'其余全部',atoms:atoms.filter(a=>a.index!==lithium).map(a=>a.index),charge:0,multiplicity:1,electrons:electrons-2}
    ]))
  verifyBasisSettings(r)
  verifyBasisNumbers(r)
  const ids=new Set()
  check(Array.isArray(distances)&&distances.length>0&&distances.length===atoms.filter(a=>a.element==='O').length)
  for(const [i,{oxygen,distance_angstrom:d}] of distances.entries()) {
    const o=atoms[oxygen-1],prev=distances[i-1]
    check(Number.isInteger(oxygen)&&o?.element==='O'&&!ids.has(oxygen)&&Number.isFinite(d)&&d>0&&
      Math.abs(d-metric(atoms[lithium-1],o))<1e-10&&(!prev||d>prev.distance_angstrom||
        d===prev.distance_angstrom&&oxygen>prev.oxygen))
    ids.add(oxygen)
  }
  return v
}

export function bestPlane(v,oxygen) {
  const span=k=>metric(v.atoms[v.lithium-1],v.atoms[oxygen-1],k)
  return planes.reduce((a,b)=>span(b)>span(a)?b:a)
}

// An equal scale on both axes. Two reserved outer gutters keep number
// labels off the projection even in a crowded cluster or a collapsed view.
export function liProjection(v,oxygen,plane,peer=null,side='') {
  check(planes.includes(plane)&&v.distances.some(d=>d.oxygen===oxygen))
  const [u,w]=plane,li=v.lithium
  const span=(k,source=v)=>{
    const values=source.atoms.map(a=>a[k]),min=Math.min(...values),max=Math.max(...values)
    return {mid:(min+max)/2,range:max-min}
  }
  const x=span(u),y=span(w)
  const scale=Math.min(254/(Math.max(x.range,peer?span(u,peer).range:0)||1),
    178/(Math.max(y.range,peer?span(w,peer).range:0)||1))
  const atoms=v.atoms.map(a=>({...a,u:210+(a[u]-x.mid)*scale,w:118-(a[w]-y.mid)*scale}))
  const l=atoms[li-1],o=atoms[oxygen-1]
  const crowded=Math.hypot(l.u-o.u,l.w-o.w)<33
  const label=(a,left)=>{
    const start=left?55:365,end=left?8:412
    return `<g class="lr-${a.element}">
      <path d="M${start} ${a.w} H${a.u}" stroke="currentColor" stroke-width="1.5" opacity=".8"/>
      <text x="${end}" y="${a.w+6}" text-anchor="${left?'start':'end'}">${a.element}${a.index}</text></g>`
  }
  const spot=a=>{
    const selected=a.index===li||a.index===oxygen,oxy=a.element==='O'
    const r=selected?(a.index===li?14:10):({O:8,C:6,H:4})[a.element]
    const name=a.element+a.index
    return `<g class="lr-${a.element}"${oxy?` data-lr-o="${a.index}"`:''}>
      <title>${name}${oxy?' · 选此氧':''}</title>
      ${oxy?`<circle cx="${a.u}" cy="${a.w}" r="16" fill="transparent"/>`:''}
      ${selected?`<circle cx="${a.u}" cy="${a.w}" r="${r+3}" stroke="currentColor" stroke-width="2" fill="none"/>`:''}
      <circle cx="${a.u}" cy="${a.w}" r="${r}" fill="currentColor" stroke="var(--bg)" stroke-width="1.5"/>
    </g>`
  }
  const caption=(side?side+' · ':'')+`Li${li} 与 O${oxygen} · ${plane.toUpperCase()} 正交投影`
  return `<svg viewBox="0 0 420 246" role="img" aria-label="${caption}" class="lr-map" id="${side?(side==='A'?'lp-map-a':'lp-map-b'):'lr-map'}">
    ${label(l,l.u<=o.u)}${label(o,l.u>o.u)}
    <path d="M${l.u} ${l.w} L${o.u} ${o.w}" stroke="var(--body)" stroke-dasharray="5 5" stroke-width="2"/>
    ${atoms.filter(a=>!['Li','O'].includes(a.element)).map(spot).join('')}
    ${atoms.filter(a=>a.element==='O'&&a.index!==oxygen).map(spot).join('')}${spot(l)}${spot(o)}
    <text x="12" y="236" class="lr-axes">${u.toUpperCase()} →　${w.toUpperCase()} ↑</text>
    ${crowded?'<text class="lr-axes" x="408" y="236" text-anchor="end">投影重叠，请换视角</text>':''}
  </svg>`
}

function picker() {
  return `<div id="lr">
    <div id="lr-intro">
      <p>收到 Li⁺ 换基组复算的独立结果包？核对 10 次 SCF、两档反平衡能量和 Li–O 距离。无需项目或 PySCF。</p>
      <p><strong>想对照两个构型？</strong> 先核对参考包 A，再点「加入 B 对照」。</p>
      <small>支持 0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 和 0.130.0「核对两档结果 → 下载结果 ZIP」的原包 MolWeave-li_basis.zip。输入包没有结果。完整报告请用「核对报告 ZIP」。</small>
    </div>
    <div class="row wrap report-pick">
      <label class="outline">${icon('archive')}<span id="lr-label">选择结果 ZIP</span>
        <input id="lr-zip" type="file" accept=".zip,application/zip" autocomplete="off" aria-describedby="lr-source"></label>
      <span id="lr-source">单份最多 2 MiB</span>
      <button type="button" id="lr-add" class="outline" hidden>${icon('swap')}加入 B 对照</button>
      <button id="lr-edit" type="button" class="text" hidden>修改摘要并重核</button>
      <button id="lr-clear" type="button" class="text" hidden>清除</button>
    </div>
    <div id="lr-options">
      <label for="lr-expected">另行收到的整包 SHA-256 <span class="optional">可选</span></label>
      <input type="text" id="lr-expected" autocomplete="off" spellcheck="false" autocapitalize="off" aria-describedby="lr-hint">
      <small id="lr-hint"></small>
      <div class="report-confirm">
        <label class="check"><input type="checkbox" id="lr-consent" autocomplete="off" disabled>
          我有权使用这份含坐标的 ZIP，同意本机服务在内存中核对本次原件。</label>
        <small>不写入项目，不外发或调用 AI，不执行包内文件。关闭即清除。</small>
        <button type="button" class="primary" id="lr-run" disabled>开始复核</button>
      </div>
    </div>
    <div id="lr-error" role="alert" tabindex="-1"></div>
    <div id="lr-result"></div>
    <div class="row wrap between" id="lr-notice"><span role="status" id="lr-progress"></span>
      <button type="button" class="outline" id="lr-cancel" hidden>取消等待</button></div>
  </div><div id="lp" hidden></div>`
}

function provenance(v) {
  const r=v.result
  return `<details class="lr-provenance">
    <summary>复核范围 · 计算设置与 SHA-256</summary>
    <p>机理谱 ${v.version} 核对 ${v.package_version} 的包。计算版本 ${r.producer_version} · 记录 ${r.run_id} · ${esc(r.created_at)}。</p>
    <p>PySCF ${r.pyscf_version} · 气相 RKS PBE0 · 积分网格 3 级 · 无密度拟合。每个 SCF 最多 80 轮，收敛阈值 10⁻¹⁰ Eh。电荷 +1，多重度 1。</p>
    <p>固定几何，只改变基组。def2-SVP 为双 ζ，def2-TZVP 为三 ζ，两档均含极化函数，未加弥散函数或额外色散修正。差值不能证明基组收敛，不能当作溶液结合自由能。</p>
    <small>整包 SHA-256</small><code id="lr-sha">${v.sha256}</code>
    <small>原项目 XYZ 摘要（未附原文件）</small><code>${r.source_sha256}</code>
    <small>原方案输入摘要（未附原文件）</small><code>${r.parent_input_sha256}</code>
    <details><summary>包内 ${v.checked_count} 项摘要 · SHA256SUMS 不自校验</summary>
      ${members.map(n=>`<small>${n}</small><code>${v.hashes[n]}</code>`).join('')}
    </details>
    ${v.warnings.map(x=>`<small>${esc(x)}</small>`).join('')}
  </details>`
}

// Geometry is independent of energies. Reuse the validated original order
// for the projection, the keyboard list, and the exported one-based pair.
export function measureLi(root,v,notify) {
  root.innerHTML=`<div class="row between wrap"><strong>Li–O 三维距离 · Å</strong>
        <div class="lr-planes" role="radiogroup" aria-label="投影平面">
        ${planes.map(plane=>`<label><input type="radio" name="lr-plane" value="${plane}"><span>${plane.toUpperCase()}</span></label>`).join('')}
        </div></div>
      <div id="lr-drawing"></div>
      <div class="row between wrap"><span id="lr-measure" role="status"></span>
        <span class="lr-legend">${Object.keys(charges).map(e=>{
          const count=v.atoms.filter(a=>a.element===e).length
          return count?`<span class="lr-${e}">${e} × ${count}</span>`:''
        }).join('')}</span></div>
      <small>点图中的氧或用方向键切换下方原编号。按三维距离排序，默认最近项。</small>
      <div id="lr-oxygen" role="radiogroup" aria-label="按距离选择氧原子">
        ${v.distances.map(d=>`<label><input name="lr-oxygen" type="radio" value="${d.oxygen}"><span>O${d.oxygen}　${d.distance_angstrom.toFixed(4)} Å</span></label>`).join('')}
      </div>
      ${new Set(v.distances.map(d=>d.distance_angstrom.toFixed(4))).size<v.distances.length?
        '<small>显示相同的距离按未舍入值排序，完全相同时按原编号排列。可在坐标区查看完整读数。</small>':''}
      <small>虚线只标距离，投影可能重叠。距离不能判定成键、配位数或最稳定构型。相互作用能属于整簇，不能归给某个氧。</small>
      <details id="lr-coordinates"><summary>两点坐标与 VMD 编号</summary><div></div></details>`
  let oxygen=v.distances[0].oxygen,plane=bestPlane(v,oxygen)
  function draw() {
    const d=v.distances.find(item=>item.oxygen===oxygen)
    for(const el of root.querySelectorAll('input[type=radio]'))
      el.checked=el.value===(el.name==='lr-plane'?plane:String(oxygen))
    $('#lr-drawing',root).innerHTML=liProjection(v,oxygen,plane)
    $('#lr-measure',root).textContent=`Li${v.lithium}–O${oxygen}　${d.distance_angstrom.toFixed(4)} Å · 三维距离`
    $('#lr-coordinates div',root).innerHTML=[v.lithium,oxygen].map(id=>{
      const a=v.atoms[id-1]
      return `<p>${a.element}${id} · VMD index ${id-1}<br>X ${a.x}　Y ${a.y}　Z ${a.z} Å</p>`
    }).join('')+`<small>距离 ${d.distance_angstrom} Å。界面编号从 1 开始，VMD index 从 0 开始。</small>`
    notify(oxygen,plane)
  }
  function chooseO(id) {
    if(id===oxygen||!v.distances.some(item=>item.oxygen===id)) return
    oxygen=id
    draw()
  }
  root.onchange=e=>{
    if(e.target.name==='lr-oxygen') chooseO(Number(e.target.value))
    if(e.target.name==='lr-plane'&&planes.includes(e.target.value)) {
      plane=e.target.value
      draw()
    }
  }
  root.onclick=e=>{
    const mark=e.target.closest('[data-lr-o]')
    if(mark) chooseO(Number(mark.dataset.lrO))
  }
  draw()
}

export function liReading(v) {
  const r=v.result
  return `<section class="report-verdict">
    <h3 tabindex="-1" id="lr-verdict">${icon('check')} 包内记录与重算结果一致</h3>
    <p>${v.compared?'另行提供的 SHA-256 也一致。':'未提供独立摘要。'}已核对 ${v.checked_count} 项及 10 次 SCF 记录，未重跑。不能据此证明作者、实际执行或科学正确性。</p>
  </section>
  <div class="lr-grid">
    <section class="stack" aria-label="按十个单点复算">
      <strong>气相 RKS PBE0 · ${v.atoms.length} 原子 · ${r.electrons} 电子</strong>
      ${basisComparison(r,v.atoms)}
      <small>两档都以 Li⁺ 和中性配体整体为参照。两档对照不能证明基组收敛，差值也不能当作溶液结合自由能。</small>
      ${provenance(v)}
    </section>
    <section id="lr-geometry" aria-label="选择原编号并核对空间距离"></section>
  </div>
  <div class="lb-footer">
    <div class="row between wrap">
      <label class="check"><input type="checkbox" id="lr-export-consent" autocomplete="off"><span id="lr-permit"></span></label>
      <button type="button" class="primary" id="lr-download" disabled>${icon('download')} 下载图与复核 ZIP</button>
    </div>
    <small>含标注 SVG、距离与能量 CSV、复核 JSON、整簇原坐标和 VMD 脚本。再次向本机提交原包复核，不运行 VMD。请先核对坐标分享权限。预览有效期 10 分钟。</small>
  </div>`
}

async function request(file,expected,token,signal,selection) {
  const headers={'Content-Type':'application/zip','X-MolWeave-Token':token,'X-MolWeave-Check':'confirm'}
  if(expected) headers['X-MolWeave-SHA256']=expected
  if(selection) Object.assign(headers,{'X-MolWeave-Preview':selection.id,'X-MolWeave-Export':'confirm',
    'X-MolWeave-Oxygen':String(selection.oxygen),'X-MolWeave-View':selection.plane})
  return send(file,selection?'download':'check',signal,headers,selection?attachment:null)
}

async function send(body,action,signal,headers,name) {
  let response
  try {
    response=await fetch(url+action,{method:'POST',signal,body,headers,
      mode:'same-origin',credentials:'same-origin',redirect:'error',cache:'no-store',referrerPolicy:'same-origin'})
  } catch {throw Error('无法读取原包或连接本机服务。请确认文件没有移动或改变，再重新核对。')}
  if(!response.ok) {
    const data=await response.json().catch(()=>null),message=data?.detail||data?.error
    if([400,401,403,409,411,413,415,422].includes(response.status)&&message&&plain(message)) throw Error(message)
    throw Error(`本机服务未能完成核对（HTTP ${response.status}）。请重新核对。`)
  }
  if(!name) return response.json().catch(()=>null)
  if(response.headers.get('content-type')!=='application/zip'||
    response.headers.get('content-disposition')!==`attachment; filename="${name}"`)
    throw Error('未收到预期的复核 ZIP，请重新核对。')
  const blob=await response.blob().catch(()=>null)
  if(!blob?.size) throw Error('未收到完整的复核 ZIP，请重新核对。')
  return blob
}

export function liReceiver({state,dialog,api,downloadPath}) {
  let active
  const live=c=>active===c&&c.root.isConnected&&c.modal.open&&state.boot===c.boot
  const get=(c,id)=>$('#lr-'+id,c.root)
  function discard(c,id) {
    if(c.boot===state.boot&&ticket(id)) api(url+'discard',{preview_id:id}).catch(()=>{})
  }
  function release(c) {
    clearTimeout(c.timer)
    c.op?.abort()
    const id=c.view?.preview_id
    c.op=c.view=c.oxygen=c.plane=c.until=null
    c.panel.replaceChildren()
    c.consent.checked=false
    discard(c,id)
  }
  function destroy() {
    if(!active) return
    const c=active
    active=null
    c.pair?.destroy()
    release(c)
    c.file=null
    c.input.value=c.expected.value=''
    c.root.replaceChildren()
  }
  function controls(c) {
    const busy=!!c.op,file=!!c.file,ready=!!c.view,expected=checksum(c.expected.value)
    const failed=expected&&!sha(expected)
    c.expected.setAttribute('aria-invalid',String(!!failed))
    get(c,'hint').textContent=failed?'请输入完整的 64 位十六进制摘要，只含数字和 A–F。':
      '有独立渠道提供的摘要时可粘贴比对。留空只核对包内一致性。'
    c.consent.disabled=busy||!file||!!failed||ready
    c.run.disabled=c.consent.disabled||!c.consent.checked
    c.run.hidden=busy
    c.cancel.hidden=!busy
    get(c,'clear').hidden=!file&&!c.error.textContent&&!c.expected.value
    get(c,'add').hidden=get(c,'edit').hidden=!ready
    get(c,'options').hidden=get(c,'intro').hidden=ready
    c.modal.classList.toggle('lr-wide',ready)
    get(c,'label').textContent=file?'换一份 ZIP':'选择结果 ZIP'
    get(c,'source').textContent=file?'已选 1 份 · '+c.file.size.toLocaleString('zh-CN')+' B':'单份最多 2 MiB'
    c.panel.inert=busy
    if(ready) get(c,'download').disabled=busy||!get(c,'export-consent').checked
  }
  function reset(c,{remove=false,message='',error=''}={}) {
    release(c)
    if(remove) {
      c.file=null
      c.expected.value=c.input.value=''
    }
    c.progress.textContent=message
    c.error.textContent=error
    c.modal.scrollTop=0
    controls(c)
    if(error) c.error.focus({preventScroll:true})
  }
  function choose(c) {
    const file=c.input.files[0],error=liFileError(c.input.files),prior=c.file?'':c.expected.value
    reset(c,{remove:true,error})
    if(error) return
    c.file=file
    c.expected.value=prior
    controls(c)
  }
  async function submit(c,save) {
    if(c.op||!c.file||!!c.view!==save) return
    const file=c.file,input=c.expected.value,expected=checksum(input)
    if(save) {
      if(!get(c,'export-consent').checked||get(c,'download').disabled) return
      if(Date.now()>=c.until) return reset(c,{error:expired})
      if(c.view.compared!==!!expected||expected&&expected!==c.view.sha256) return reset(c,{error:invalid})
    } else if(c.run.disabled||!c.consent.checked||expected&&!sha(expected)) return
    const selection=save?{id:c.view.preview_id,oxygen:c.oxygen,plane:c.plane}:null
    const op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op&&c.file===file
    if(save) get(c,'export-consent').checked=false
    else c.consent.checked=false
    c.progress.textContent=save?'正在重新核对原件、编号与投影…':'正在本机核对整包、坐标和两档 SCF 记录…'
    c.error.textContent=''
    controls(c)
    c.cancel.focus()
    let hash
    try {hash=await fileHash(file,op.signal)}
    catch {
      if(current()) reset(c,{remove:true,error:'不能读取原包，请检查文件是否有变，再重新选择。'})
      return
    }
    if(!current()) return
    if(input!==c.expected.value||save&&hash!==c.view.sha256) return reset(c,{error:invalid})
    const start=Date.now()
    let data
    try {data=await request(file,expected,c.boot.token,op.signal,selection)}
    catch(e) {
      if(current()) reset(c,{error:e.message})
      return
    }
    if(!current()||input!==c.expected.value) {
      if(!save&&data?.sha256===hash) discard(c,data.preview_id)
      if(current()) reset(c,{error:invalid})
      return
    }
    c.op=null
    if(save) {
      if(Date.now()>=c.until) return reset(c,{error:expired})
      if(c.oxygen!==selection.oxygen||c.plane!==selection.plane||c.view.preview_id!==selection.id)
        return reset(c,{error:invalid})
      let link
      try {
        link=URL.createObjectURL(data)
        downloadPath(link,attachment)
        c.progress.textContent='已请求下载。解压后打开 projection.svg 查看所选标注图。'
      } catch {return reset(c,{error:'无法启动下载，请检查浏览器设置，再重新核对。'})}
      finally {if(link) setTimeout(()=>URL.revokeObjectURL(link),30000)}
      controls(c)
      get(c,'export-consent').focus({preventScroll:true})
      return
    }
    try {
      c.view=validateLiReceipt(data,{hash,bytes:file.size,expected,version:c.boot.version})
      c.until=start+1000*c.view.expires_in
      if(Date.now()>=c.until) return reset(c,{error:expired})
      display(c,data)
    } catch {
      if(!c.view&&data?.sha256===hash) discard(c,data.preview_id)
      reset(c,{error:invalid})
    }
  }
  function display(c,data) {
    c.timer=setTimeout(()=>{if(live(c)&&c.view===data) reset(c,{error:expired})},c.until-Date.now())
    c.panel.innerHTML=liReading(data)
    measureLi(get(c,'geometry'),data,(oxygen,plane)=>{
      if(!live(c)||c.view!==data||c.op) return
      c.oxygen=oxygen
      c.plane=plane
      get(c,'permit').textContent=`确认导出整簇坐标与 Li${data.lithium}–O${oxygen} 的 ${plane.toUpperCase()} 投影图`
      get(c,'export-consent').checked=false
      c.progress.textContent=''
      controls(c)
    })
    c.modal.scrollTop=0
    get(c,'verdict').focus({preventScroll:true})
  }
  function enterPair(c) {
    if(c.pair||c.op||!c.view||!c.file) return
    if(Date.now()>=c.until) return reset(c,{error:expired})
    // Transfer ownership of A to this dialog's pair view, including its
    // original deadline. The hidden single view holds no file or consent.
    const first={file:c.file,expected:checksum(c.expected.value),view:c.view,until:c.until}
    const root=$('#lp',c.modal),title=$('#modal-title',c.modal)
    clearTimeout(c.timer)
    c.view=c.file=c.until=null
    c.input.value=c.expected.value=''
    c.panel.replaceChildren()
    c.root.hidden=true
    root.hidden=false
    title.textContent='两份换基组结果对照'
    c.pair=liPair({root,first,boot:c.boot,request,send,downloadPath,validateLiReceipt,liFileError,liProjection,
      discard:id=>discard(c,id),alive:()=>live(c)&&!root.hidden,
      exit(a,error){
        c.pair=null
        root.hidden=true
        c.root.hidden=false
        title.textContent='复核换基组结果'
        if(!a) {
          reset(c,{remove:true,error})
          if(!error) c.input.focus({preventScroll:true})
          return
        }
        c.file=a.file
        c.expected.value=a.expected
        c.view=a.view
        c.until=a.until
        if(Date.now()>=c.until) return reset(c,{error:expired})
        display(c,c.view)
        get(c,'add').focus({preventScroll:true})
      }})
  }
  function listen(c) {
    c.input.addEventListener('cancel',()=>{
      if(live(c)&&c.file) reset(c,{remove:true,message:'已取消选择，原核对结果已清除。'})
    })
    c.root.oninput=e=>{
      e.stopPropagation()
      if(live(c)&&!c.pair&&e.target===c.expected) reset(c)
    }
    c.root.onchange=e=>{
      e.stopPropagation()
      if(!live(c)||c.pair) return
      const el=e.target
      if(el===c.input) return choose(c)
      if(el===c.expected) return reset(c)
      if(c.op) return reset(c,{message:'条件已变动，请重新核对。'})
      if(c.view&&el.id==='lb-full') $('#lb-table tbody',c.root).innerHTML=basisRows(c.view.result,el.checked)
      else controls(c)
    }
    c.root.onclick=e=>{
      if(!live(c)||c.pair) return
      switch(e.target.closest('button')?.id) {
        case 'lr-clear': reset(c,{remove:true});c.input.focus();break
        case 'lr-add': return enterPair(c)
        case 'lr-edit': reset(c);c.expected.focus();break
        case 'lr-cancel': reset(c,{message:'已取消等待，请重新确认。'});c.consent.focus();break
        case 'lr-run': return submit(c,false)
        case 'lr-download': return submit(c,true)
      }
    }
  }
  function open(trigger) {
    if(!trigger?.isConnected||!state.boot||active||document.querySelector('dialog[open]')) return
    dialog('复核换基组结果',picker(),'lb-modal lr-modal')
    const root=$('#lr'),c=active={root,modal:root.closest('dialog'),boot:state.boot,trigger}
    c.input=get(c,'zip')
    c.panel=get(c,'result')
    for(const id of ['expected','progress','consent','run','cancel','error']) c[id]=get(c,id)
    listen(c)
    controls(c)
    c.input.focus({preventScroll:true})
  }
  return {open,destroy,get trigger(){return active?.trigger}}
}
