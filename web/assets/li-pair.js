// In-memory extension of the single-file receiver. A/B always name ZIPs,
// never the fragment labels used inside each individual counterpoise job.
import {$,esc,icon} from './ui.js'
import {sha} from './precision.js'
import {checksum,fileHash} from './report-check.js'

const attachment='MolWeave-li-basis-pair.zip'
const expired='原包或对照预览已过期。请从 A 开始重新核对两份 ZIP。'
const invalid='返回的原件、差值或原子编号与本次对照不符。请重新核对两份 ZIP。'
const metrics={cp:'CP 校正后',raw:'未校正 raw',bsse:'BSSE 校正量'}
const statuses={same_file:'同一原件 · 重复核对',same_coordinates:'坐标相同 · 核对一致性',
  same_distances:'间距在容差内 · 核对一致性',different:'可按同一口径对照'}
const xyz=['x','y','z']
const check=ok=>{if(!ok) throw Error(invalid)}
const near=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=Math.abs(b)*4*Number.EPSILON
const cell=a=>xyz.map(k=>a[k]).join('，')
const length=(a,b)=>Math.hypot(...xyz.map(k=>a[k]-b[k]))

export function incompatible(a,b) {
  if(a.atoms.length!==b.atoms.length) return '原子数不同'
  if(a.atoms.some((x,i)=>x.element!==b.atoms[i].element)) return '原子元素顺序不同'
  const left=a.result,right=b.result
  const keys=Object.keys(left.versions)
  if(keys.length!==Object.keys(right.versions).length||keys.some(k=>left.versions[k]!==right.versions[k]))
    return '计算环境版本不同'
  if(left.eh_to_kj_mol!==right.eh_to_kj_mol||left.levels.some((l,i)=>l.points.some((p,j)=>
    p.basis_functions!==right.levels[i].points[j].basis_functions))) return '基函数数目或换算条件不同'
  return ''
}

// Accumulate signed SCF terms with a correction for cancellation. Never
// subtract formatted kJ/mol, or even the already rounded single-file totals.
function difference(metric,levels) {
  let sum=0,correction=0
  for(const [level,sign] of levels) {
    const [ab,a,b,ag,bg]=level.points.map(p=>sign*p.energy_eh)
    const terms=metric==='cp'?[ab,-ag,-bg]:metric==='raw'?[ab,-a,-b]:[a,-ag,b,-bg]
    for(const x of terms) {
      const t=sum+x
      correction+=Math.abs(sum)>=Math.abs(x)?(sum-t)+x:(x-t)+sum
      sum=t
    }
  }
  return sum+correction
}

// Both receipts have already passed validateLiReceipt, including the original
// atom/fragment numbering, SCF settings, all ten points and their units.
export function validateLiPair(p,a,b) {
  check(p?.kind==='li_basis_pair'&&p.version===a.version&&p.version===b.version&&
    p.mapping_confirmed===true&&p.a_sha256===a.sha256&&p.b_sha256===b.sha256&&
    typeof p.preview_id==='string'&&/^[\w-]{32}$/.test(p.preview_id)&&
    new Set([a.preview_id,b.preview_id,p.preview_id]).size===3&&
    Number.isInteger(p.expires_in)&&p.expires_in>0&&p.expires_in<=600&&
    !incompatible(a,b)&&p.lithium===a.lithium&&p.lithium===b.lithium&&
    Array.isArray(p.warnings)&&p.warnings.length>0&&p.warnings.length<=12&&
    p.warnings.every(s=>typeof s==='string'&&s.length<=512&&!/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(s)))
  const same=a.atoms.every((x,i)=>xyz.every(k=>x[k]===b.atoms[i][k]))
  let max=0
  for(let i=1;i<a.atoms.length;i++) for(let j=0;j<i;j++) {
    max=Math.max(max,Math.abs(length(b.atoms[i],b.atoms[j])-length(a.atoms[i],a.atoms[j])))
  }
  const change=p.max_pair_distance_change_angstrom
  check(Number.isFinite(change)&&change>=0&&Math.abs(max-change)<1e-12&&
    (a.sha256!==b.sha256||same)&&(!same||change===0)&&
    p.geometry_status===(a.sha256===b.sha256?'same_file':same?'same_coordinates':change<=1e-10?'same_distances':'different'))
  const oxy=a.atoms.filter(x=>x.element==='O')
  check(Array.isArray(p.distances)&&p.distances.length===oxy.length)
  for(const [i,d] of p.distances.entries()) {
    const byId=v=>v.distances.find(x=>x.oxygen===d.oxygen).distance_angstrom
    check(d.oxygen===oxy[i].index&&d.a_angstrom===byId(a)&&d.b_angstrom===byId(b)&&
      d.delta_angstrom===d.b_angstrom-d.a_angstrom)
  }
  const [sa,ta]=a.result.levels,[sb,tb]=b.result.levels
  const groups={svp:[[sb,1],[sa,-1]],tzvp:[[tb,1],[ta,-1]],a_delta:[[ta,1],[sa,-1]],
    b_delta:[[tb,1],[sb,-1]],contrast:[[tb,1],[ta,-1],[sb,-1],[sa,1]]}
  for(const [key,levels] of Object.entries(groups)) for(const m of Object.keys(metrics)) {
    const eh=difference(m,levels)
    check(near(p[key]?.[m+'_eh'],eh)&&near(p[key]?.[m+'_kj_mol'],eh*a.result.eh_to_kj_mol))
  }
  return p
}

export const readNumber=(value,full=false,signed=true)=>
  (signed&&value>0?'+':'')+String(full?value:Number(value.toPrecision(6)))

export function energyGrid(pair,a,b,metric,unit,full) {
  const key=metric+'_'+unit
  const rows=[['A',...a.result.levels,pair.a_delta],['B',...b.result.levels,pair.b_delta],
    ['B−A',pair.svp,pair.tzvp,pair.contrast]]
  return `<table class="${full?'lp-full':'lp-data'}" aria-label="${metrics[metric]}，${unit==='eh'?'Eh':'kJ/mol'}">
    <thead><tr><th>结果包</th><th>SVP</th><th>TZVP</th><th>TZVP−SVP</th></tr></thead>
    <tbody>${rows.map(([label,...values],i)=>`<tr><th scope="row">${label}</th>${values.map((v,j)=>
      `<td data-label="${['SVP','TZVP','TZVP−SVP'][j]}" title="${v[key]}">${readNumber(v[key],full,i===2||j===2)}</td>`).join('')}</tr>`).join('')}</tbody></table>`
}

function controls() {
  return `<div class="row between wrap" id="lp-tools">
    <button type="button" class="text" id="lp-back">返回单包 A</button>
    <div class="row wrap">
      <button type="button" class="outline" id="lp-swap" hidden>${icon('swap')}交换 A / B</button>
      <button type="button" class="outline" id="lp-clear" hidden>移除 B</button>
      <button type="button" class="text" id="lp-reset">清除两份</button>
    </div>
  </div>
  <div class="lp-sides" id="lp-identities"></div>
  <div id="lp-alert" role="alert" tabindex="-1"></div>
  <div id="lp-pick">
    <div class="row wrap report-pick">
      <label class="outline">${icon('archive')}<span id="lp-label">选择 B 的结果 ZIP</span>
        <input id="lp-zip" type="file" accept=".zip,application/zip" autocomplete="off" aria-describedby="lp-source"></label>
      <small id="lp-source"></small>
    </div>
    <label for="lp-expected">另行收到的 B 包 SHA-256 <span class="optional">可选</span></label>
    <input type="text" id="lp-expected" autocomplete="off" spellcheck="false" autocapitalize="off" aria-describedby="lp-hint">
    <small id="lp-hint"></small>
    <div class="report-confirm">
      <label class="check"><input type="checkbox" id="lp-consent" autocomplete="off" disabled>
        我有权使用 B 包内的坐标和结果，同意本机服务在内存中核对这份原件。</label>
      <small>不写项目、不外发、不执行包内文件。离开对照时清除 B。</small>
      <button type="button" class="primary" id="lp-run" disabled>核对 B</button>
    </div>
  </div>
  <div id="lp-stage" hidden>
    <div id="lp-inspect"></div>
    <div id="lp-authorize">
      <p>先展开上方坐标，核对配体、取代位置和原子顺序。即使元素顺序相同，多个氧也可能换了编号。这里按原号对应，不按远近配对。不确定时请分别单看。</p>
      <label class="check"><input type="checkbox" id="lp-mapping" autocomplete="off">
        我已核对配体相同、同号原子逐一对应，同意本机重读两份原包作对照。</label>
      <button type="button" class="primary" id="lp-compare" disabled>对照 B−A</button>
    </div>
  </div>
  <div class="row wrap between" id="lp-notice">
    <span role="status" id="lp-progress"></span>
    <button type="button" class="outline" id="lp-cancel" hidden>取消等待</button>
  </div>
  <div id="lp-result"></div>`
}

function identity(v,label) {
  const title=label==='A'?'A · 参考':'B · 对照'
  return v?`<section>
    <strong>${title}</strong><span>${v.atoms.length} 原子 · ${v.result.electrons} 电子</span>
    <small>记录 ${v.result.run_id} · 包 v${v.package_version}</small>
    <small>SHA-256 ${v.sha256.slice(0,12)}… <span>${v.compared?'独立摘要相符':'未附独立摘要'}</span></small>
  </section>`:`<section><strong>${title}</strong><p>选同一配体、原子编号对应的另一份换基组结果包。</p></section>`
}

function inspection(a,b) {
  return `<details>
    <summary>核对原编号、全部坐标与两份 SHA-256</summary>
    <p>气相 RKS PBE0 · def2-SVP / def2-TZVP · 网格 3 级 · 每包 10 次 SCF。分片为 Li⁺ 与其余全部原子，总电荷 +1，单重态。</p>
    <div class="lp-sides lr-provenance">${[a,b].map((v,i)=>`<div>
      <strong>${i?'B':'A'} · Li${v.lithium} · ${v.atoms.filter(x=>x.element==='O').map(x=>'O'+x.index).join('、')}</strong>
      <small>整包</small><code>${v.sha256}</code><small>几何</small><code>${v.result.geometry_sha256}</code>
    </div>`).join('')}</div>
    <table><caption>原号从 1 起 · X，Y，Z（Å）</caption><thead><tr><th>原号</th><th>A</th><th>B</th></tr></thead>
      <tbody>${Array.from({length:Math.max(a.atoms.length,b.atoms.length)},(_,i)=>`<tr><th scope="row">${i+1}</th>
        ${[a,b].map((v,j)=>`<td data-label="${j?'B':'A'}">${v.atoms[i]?v.atoms[i].element+'　'+cell(v.atoms[i]):'—'}</td>`).join('')}
      </tr>`).join('')}</tbody>
    </table>
  </details>`
}

function radios(name,options) {
  return `<div class="lr-planes" role="radiogroup" aria-label="${name==='plane'?'两图投影平面':'相互作用能口径'}">
    ${Object.entries(options).map(([value,label],i)=>`<label><input type="radio" name="lp-${name}" value="${value}" ${i?'':'checked'}>${label}</label>`).join('')}
  </div>`
}

function reading(p) {
  return `<section id="lp-verdict" tabindex="-1">
    <h3>${statuses[p.geometry_status]}</h3>
    <p>${esc(p.warnings[0])} 全部原子对的最大距离变化量为 ${readNumber(p.max_pair_distance_change_angstrom,false,false)} Å（绝对值）。</p>
  </section>
  <div class="lp-grid">
    <section class="stack" aria-label="比较相互作用能">
      <h3>相互作用能与校正量</h3>
      ${radios('metric',metrics)}
      <div class="row between wrap">
        <label class="row">单位 <select id="lp-unit"><option value="kj_mol">kJ/mol</option><option value="eh">Eh</option></select></label>
        <label class="check"><input type="checkbox" id="lp-full">完整精度</label>
      </div>
      <div id="lp-energy" aria-live="polite"></div>
      <div class="lb-brief">
        <strong>换基组后，CP 的 B−A 变了多少？</strong>
        <p>(B−A)<sub>TZVP</sub> − (B−A)<sub>SVP</sub> = <b id="lp-contrast"></b></p>
        <small>正值表示换到 TZVP 后 B−A 更大，负值表示更小。<span id="lp-fixed"></span></small>
      </div>
      <div>
        <p>最后一行取 B−A，正值表示 B 较高。最右列取 TZVP−SVP，正值表示大基组的数值较高。右下角是两种差值的差。</p>
        <small>CP = raw + BSSE。差值直接用未舍入的单点能（Eh）复算，再换算单位。极小差异应先核对数值精度。</small>
      </div>
      <details><summary>复算口径与解读边界</summary>
        <p>这里的 A、B 是两个结果包。各包各基组都用整簇能减去 Li⁺ 和配体两个片段的能量。raw 用片段自己的基组，CP 允许每个片段借用对方的基函数。</p>
        <ul>${p.warnings.slice(1).map(s=>`<li>${esc(s)}</li>`).join('')}</ul>
      </details>
      <small>气相固定几何，不比较两份整簇总能。不能判断构型稳定性、基组收敛或溶液结合自由能。核对一致不证明实际跑过。</small>
    </section>
    <section class="stack" aria-label="按同一氧编号核对两侧距离">
      <div class="row wrap between">
        <h3>Li${p.lithium} 与氧的距离</h3>
        ${radios('plane',{xy:'XY',xz:'XZ',yz:'YZ'})}
      </div>
      <div class="lp-sides" id="lp-drawing"></div>
      <small>点任一图的氧或用方向键切换表中原号。同尺度正交投影，各自居中，保留原取向，未叠合。</small>
      <strong id="lp-measure" role="status"></strong>
      <table class="lp-data" id="lp-distance">
        <caption>三维距离（Å） · 按原号一一对应</caption>
        <thead><tr><th>原号</th><th>A</th><th>B</th><th>B−A</th></tr></thead>
        <tbody>${p.distances.map((d,i)=>`<tr>
          <th scope="row"><label><input type="radio" name="lp-oxygen" value="${d.oxygen}" ${i?'':'checked'}>O${d.oxygen}</label></th>
          ${[d.a_angstrom,d.b_angstrom,d.delta_angstrom].map((n,k)=>`<td title="${n}">${readNumber(n,false,k===2)}</td>`).join('')}
        </tr>`).join('')}</tbody>
      </table>
      <details><summary id="lp-geometry-summary">这对原子的坐标与完整距离</summary><div id="lp-coords"></div></details>
      <small>正值表示 B 的三维距离更长。虚线只作读图标记，不代表成键或配位数。整簇相互作用能不能归给某个氧。</small>
    </section>
  </div>
  <div class="lb-footer">
    <div class="row between wrap">
      <label class="check"><input type="checkbox" id="lp-export-consent" autocomplete="off"><span id="lp-permit"></span></label>
      <button type="button" class="primary" id="lp-download" disabled>${icon('download')}下载双图与复核 ZIP</button>
    </div>
    <small>本机再次核对两份原件。含 A、B 整簇 XYZ、标注图 pair.svg、全部能量和距离表、来源摘要与说明。请先核对坐标分享权限。任一原包预览到期即失效。</small>
  </div>`
}

export function liPair({root,first,boot,request,send,downloadPath,validateLiReceipt,liFileError,
  liProjection,discard,alive,exit}) {
  root.innerHTML=controls()
  const get=id=>$('#lp-'+id,root),modal=root.closest('dialog')
  const file=get('zip'),expected=get('expected'),consent=get('consent'),mapping=get('mapping')
  const result=get('result'),progress=get('progress'),error=get('alert')
  let a=first,b,pair,pending,timer,op,oxygen,plane
  const live=()=>!!a&&alive()
  const until=()=>Math.min(a.until,b?.until??Infinity,pair?.until??Infinity)
  const valid=()=>live()&&Date.now()<until()
  function focus(el) {
    modal.scrollTop=0
    el.focus({preventScroll:true})
    if(el.getBoundingClientRect().bottom>modal.getBoundingClientRect().bottom) el.scrollIntoView({block:'center'})
  }
  function abort() {
    op?.abort()
    op=null
    progress.textContent=error.textContent=''
    consent.checked=mapping.checked=false
  }
  function releasePair() {
    abort()
    if(pair) discard(pair.data.preview_id)
    pair=null
    result.replaceChildren()
  }
  function resetB() {
    releasePair()
    if(b) discard(b.view.preview_id)
    b=pending=null
    file.value=expected.value=''
  }
  function destroy(keep=false) {
    clearTimeout(timer)
    resetB()
    if(a&&!keep) discard(a.view.preview_id)
    a=null
    root.onclick=root.oninput=root.onchange=file.oncancel=null
    root.replaceChildren()
  }
  function leave(keep,message='') {
    const ref=keep?a:null
    destroy(keep)
    exit(ref,message)
  }
  function sync() {
    const busy=!!op,ready=!!b,digest=checksum(expected.value),bad=!!digest&&!sha(digest)
    get('swap').hidden=!ready
    get('clear').hidden=!pending&&!ready&&!expected.value
    get('cancel').hidden=!busy
    get('pick').hidden=ready
    get('stage').hidden=!ready
    get('authorize').hidden=!ready||!!pair||!!incompatible(a.view,b.view)
    get('source').textContent=pending?'已选 B · '+pending.size.toLocaleString('zh-CN')+' B':'单份最多 2 MiB'
    get('label').textContent=pending?'换一份 B':'选择 B 的结果 ZIP'
    expected.setAttribute('aria-invalid',String(bad))
    get('hint').textContent=bad?'请输入 64 位十六进制摘要。':'仅与 B 核对。没有独立摘要时可留空。'
    consent.disabled=busy||!pending||bad||ready
    get('run').disabled=consent.disabled||!consent.checked
    mapping.disabled=busy||get('authorize').hidden
    get('compare').disabled=mapping.disabled||!mapping.checked
    result.inert=busy
    if(pair) get('download').disabled=busy||!get('export-consent').checked
  }
  function refresh() {
    clearTimeout(timer)
    timer=setTimeout(()=>{if(live()) leave(false,expired)},Math.max(0,until()-Date.now()))
    get('identities').innerHTML=identity(a.view,'A')+identity(b?.view,'B')
    get('inspect').innerHTML=b?inspection(a.view,b.view):''
    if(b) {
      const reason=incompatible(a.view,b.view)
      if(reason) error.textContent=reason+'，无法对照。请移除 B 后另选，或交换 A / B 后单独查看。'
      else if(!pair&&a.view.sha256===b.view.sha256) progress.textContent='两份 SHA-256 相同，只能核对重复原件。'
    }
    sync()
    focus(error.textContent?error:pair?get('verdict'):b?mapping:file)
  }
  function energy() {
    const unit=get('unit').value,metric=$('[name=lp-metric]:checked',root).value
    const p=pair.data,full=get('full').checked
    get('fixed').textContent=metric==='cp'?'':'此处仍显示 CP，上表已切换到'+metrics[metric]+'。'
    get('energy').innerHTML=energyGrid(p,a.view,b.view,metric,unit,full)
    get('contrast').textContent=readNumber(p.contrast['cp_'+unit],full)+(unit==='eh'?' Eh':' kJ/mol')
  }
  function draw() {
    const p=pair.data,d=p.distances.find(row=>row.oxygen===oxygen)
    get('drawing').innerHTML=[a.view,b.view].map((v,i)=>{
      const side=i?'B':'A'
      return `<div><strong>${side} · ${readNumber(i?d.b_angstrom:d.a_angstrom,false,false)} Å</strong>
        ${liProjection(v,oxygen,plane,i?a.view:b.view,side)}</div>`
    }).join('')
    const label=`Li${p.lithium}–O${oxygen}`
    get('measure').textContent=`${label} · B−A = ${readNumber(d.delta_angstrom)} Å`
    get('coords').innerHTML=[a.view,b.view].map((v,i)=>`<p>${i?'B':'A'} · X，Y，Z（Å）<br>
      Li${v.lithium}　${cell(v.atoms[v.lithium-1])}<br>O${oxygen}　${cell(v.atoms[oxygen-1])}<br>
      距离 ${i?d.b_angstrom:d.a_angstrom} Å</p>`).join('')+`<p>B−A = ${readNumber(d.delta_angstrom,true)} Å</p>`
    get('permit').textContent=`确认导出两份整簇坐标和 ${label} 的 ${plane.toUpperCase()} 双图`
    get('export-consent').checked=false
    progress.textContent=''
    sync()
  }
  function choose() {
    const chosen=file.files[0],message=liFileError(file.files),prior=pending?'':expected.value
    resetB()
    if(message) error.textContent=message
    else {pending=chosen;expected.value=prior}
    refresh()
  }
  function begin(message) {
    abort()
    op=new AbortController()
    progress.textContent=message
    sync()
    get('cancel').focus()
    return op
  }
  async function verify() {
    if(op||b||!pending||!consent.checked||get('run').disabled) return
    const raw=expected.value,digest=checksum(raw),source=pending
    if(digest&&!sha(digest)) return
    const task=begin('正在本机核对 B 的原件和十个单点…')
    const current=()=>live()&&op===task
    let data,hash
    try {
      hash=await fileHash(source,task.signal)
      if(!current()) return
      const start=Date.now()
      data=await request(source,digest,boot.token,task.signal)
      if(!current()) {
        if(data?.sha256===hash) discard(data.preview_id)
        return
      }
      check(expected.value===raw&&data?.preview_id!==a.view.preview_id)
      const view=validateLiReceipt(data,{hash,bytes:source.size,expected:digest,version:boot.version})
      b={file:source,expected:digest,view,until:start+1000*view.expires_in}
      pending=null
      file.value=expected.value=''
      abort()
      if(!valid()) return leave(false,expired)
    } catch(e) {
      if(!current()) return
      if(data?.sha256===hash&&data?.preview_id!==a.view.preview_id) discard(data?.preview_id)
      abort()
      error.textContent=!hash?'无法读取 B，请重新选择原包。':data!==undefined?invalid:e.message
    }
    refresh()
  }

  async function compare(save) {
    if(op||!b||!!pair!==save||incompatible(a.view,b.view)) return
    if(save?get('download').disabled||!get('export-consent').checked:get('compare').disabled||!mapping.checked) return
    const [left,right]=[a,b],selection={oxygen,plane}
    const headers={'Content-Type':'application/octet-stream','X-MolWeave-Token':boot.token,
      'X-MolWeave-Check':'confirm','X-MolWeave-Mapping':'confirm','X-MolWeave-A-Bytes':String(a.file.size),
      'X-MolWeave-A-Preview':a.view.preview_id,'X-MolWeave-B-Preview':b.view.preview_id}
    if(a.expected) headers['X-MolWeave-A-SHA256']=a.expected
    if(b.expected) headers['X-MolWeave-B-SHA256']=b.expected
    if(save) {
      get('export-consent').checked=false
      Object.assign(headers,{'X-MolWeave-Export':'confirm','X-MolWeave-Preview':pair.data.preview_id,
        'X-MolWeave-Oxygen':String(oxygen),'X-MolWeave-View':plane})
    }
    const task=begin(save?'正在复核两份原件和所选标注…':'正在复核设置、原编号和两组单点能…')
    const current=()=>live()&&op===task
    let data,sending=false
    try {
      const hashes=await Promise.all([left,right].map(x=>fileHash(x.file,task.signal)))
      if(!current()) return
      if(hashes[0]!==a.view.sha256||hashes[1]!==b.view.sha256) return leave(false,invalid)
      const start=Date.now()
      if(start>=until()) return leave(false,expired)
      sending=true
      data=await send(new Blob([a.file,b.file]),save?'pair-download':'pair',task.signal,headers,save?attachment:null)
      if(!current()) {
        if(!save&&data?.a_sha256===hashes[0]&&data.b_sha256===hashes[1]) discard(data.preview_id)
        return
      }
      if(!valid()) return leave(false,expired)
      if(!save) {
        const view=validateLiPair(data,a.view,b.view)
        pair={data:view,until:start+1000*view.expires_in}
        if(!valid()) return leave(false,expired)
        oxygen=view.distances[0].oxygen
        plane='xy'
        result.innerHTML=reading(view)
        energy()
        draw()
        abort()
        refresh()
        return
      }
      if(selection.oxygen!==oxygen||selection.plane!==plane||
        Number($('[name=lp-oxygen]:checked',root)?.value)!==oxygen||$('[name=lp-plane]:checked',root)?.value!==plane)
        return leave(false,invalid)
      const link=URL.createObjectURL(data)
      try {downloadPath(link,attachment)}
      finally {setTimeout(()=>URL.revokeObjectURL(link),30000)}
      abort()
      progress.textContent='已请求下载。解压后请查看 pair.svg 与 comparison.csv。'
      sync()
      get('export-consent').focus()
    } catch(e) {
      if(!current()) return
      if(!save&&data?.preview_id&&![left.view.preview_id,right.view.preview_id].includes(data.preview_id)) discard(data.preview_id)
      leave(false,data!==undefined?invalid:sending?e.message:'无法读取两份原件，请检查文件后重新选择。')
    }
  }
  function cancel() {
    releasePair()
    progress.textContent='已取消等待。请重新确认后再核对。'
    refresh()
  }
  file.oncancel=()=>{if(live()&&!b&&(pending||expected.value)) {resetB();refresh()}}
  root.oninput=e=>{
    e.stopPropagation()
    if(live()&&e.target===expected&&!b) {abort();sync()}
  }
  root.onchange=e=>{
    e.stopPropagation()
    if(!live()) return
    if(!valid()) return leave(false,expired)
    const el=e.target
    if(el===file&&!b) return choose()
    if(el===expected&&!b) {abort();sync();return}
    if(op) return cancel()
    if(pair) {
      if(el.name==='lp-oxygen'||el.name==='lp-plane') {
        oxygen=Number($('[name=lp-oxygen]:checked',root).value)
        plane=$('[name=lp-plane]:checked',root).value
        return draw()
      }
      if(el.name==='lp-metric'||el.id==='lp-full'||el.id==='lp-unit') energy()
    }
    sync()
  }
  root.onclick=e=>{
    if(!live()) return
    if(!valid()) return leave(false,expired)
    const mark=e.target.closest('[data-lr-o]')
    if(mark&&pair&&!op) {
      const radio=$('[name=lp-oxygen][value="'+mark.dataset.lrO+'"]',root)
      radio.click()
      radio.focus({preventScroll:true})
      radio.closest('tr').scrollIntoView({block:'nearest'})
      return
    }
    switch(e.target.closest('button')?.id) {
      case 'lp-back': return leave(true)
      case 'lp-reset': return leave(false)
      case 'lp-clear': resetB();return refresh()
      case 'lp-run': return verify()
      case 'lp-cancel': return cancel()
      case 'lp-compare': return compare(false)
      case 'lp-download': return compare(true)
      case 'lp-swap':
        if(!b) return
        releasePair()
        const oldA=a
        a=b
        b=oldA
        progress.textContent='已交换。请按新的 A、B 顺序重新核对。'
        return refresh()
    }
  }
  refresh()
  return {destroy}
}
