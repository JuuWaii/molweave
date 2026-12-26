// RDKit → Gaussian 09 / VMD exchange. All routes are local and fixed.
// A plain preview authorizes neither execution nor importing a log.
import { $, $$, btn, esc, warnings } from './ui.js'
import { digest, sha } from './precision.js'
import { draftXYZ, Scene, sceneHTML, legend } from './scene.js'
import { plan, token, batchId, positive, finite, text, date, time, sequence, one, limits, eligible,
  same, matchesSource, caveats, rankControls, markRanks, selectRank, conformerRequest } from './conformer-source.js'

const path='/conformer-g09/',settings='#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D'
const batch=v=>typeof v==='string'&&/^[a-f0-9]{24}$/.test(v)
const list=p=>Array.isArray(p.gaussian_batches)?p.gaussian_batches:[]
const protocol='0.34.0',method='PBE1PBE / 6-31G(d,p)'
const external='仅核对输入与外部日志的一致性，无法证明软件实际运行或日志真实。'
const privacy='日志可能含用户名、路径等信息。核对和确认时，所选原始字节仅提交给本机服务。工作台仅归档核验字段和摘要，不保存原日志或文件名。'
const boundary='本批为气相固定几何单点。PySCF 复算用 def2-SVP，基组不同，能量不能混合比较。'
const invalid='交接信息与本轮来源、几何或固定方法不一致，请重新预览。'
const expired='预览过期或项目已改变。请核对源运行和代表顺序后重新预览。'
const number=(x,n)=>String(Number(x.toPrecision(n)))
const source=(p,id)=>p.results.find(x=>x.run_id===id)
const label=f=>`批内 ${f.position} · 代表 ${f.rank} · RDKit ID ${f.rdkit_id}`

export function checkLogFiles(files,n) {
  if(!positive(n)||n>4||files.length!==n) throw Error(`本批 ${n} 帧，请一次选齐 ${n} 份独立的 .log 或 .out 文件。`)
  for(const [i,file] of files.entries()) {
    if(!/\.(?:log|out)$/i.test(file.name)) throw Error(`文件 ${i+1} 需要 .log 或 .out 扩展名。`)
    if(!positive(file.size)||file.size>2097152) throw Error(`文件 ${i+1} 须非空且不超过 2 MiB。`)
  }
}
export async function readLogs(files,n,current) {
  checkLogFiles(files,n)
  const logs=[],hashes=[]
  for(const file of files) {
    const bytes=new Uint8Array(await file.arrayBuffer())
    if(!current()) return
    if(bytes.length!==file.size) throw Error('文件大小已改变，请重新选择。')
    const hash=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))
    hashes.push(Array.from(hash,x=>x.toString(16).padStart(2,'0')).join(''))
    if(!current()) return
    // Multiple of 3 for independent base64 blocks. No decoding or re-encoding
    // of an unknown local character set; filenames never enter the payload.
    const chunks=[],size=24576
    for(let i=0;i<bytes.length;i+=size)
      chunks.push(btoa(String.fromCharCode(...bytes.subarray(i,i+size))))
    logs.push(chunks.join(''))
  }
  if(new Set(hashes).size!==n) throw Error('所选日志有相同内容，请检查是否重复选择。')
  return {logs,hashes}
}
function title(v,f) {
  return `MW034-${v.batch_id}-${String(f.position).padStart(2,'0')}-${f.xyz_sha256.slice(0,20)}`
}
export async function checkExchange(p,r,q,v) {
  if(!matchesSource(p,r,q,v)||!batch(v.batch_id)||v.protocol!==protocol||v.source_recorded_at!==r.recorded_at||
    v.source_digest!==p.events.find(e=>e.run_id===r.run_id)?.source_digest||v.method!=='PBE1PBE'||
    v.basis!=='6-31G(d,p)'||v.route!==settings||v.expires_in!==600) throw Error(invalid)
  const unique=new Set()
  return Promise.all(v.frames.map(async f=>{
    if(f.source_run_id!==q.source_run_id||!text(f.xyz)||f.xyz.length>4096||!text(f.gjf)||f.gjf.length>8192||
      f.title!==title(v,f)||!f.xyz.split('\n')[1]?.startsWith(`Representative ${f.rank} MMFF94s relative `)) throw Error(invalid)
    const positions=f.xyz.trimEnd().split('\n').slice(2).join('\n')
    const geometry=draftXYZ(f.xyz)
    if(!geometry||geometry.atoms.length!==v.atom_count||geometry.atoms.some((a,i)=>a.element!==p.structures[0].atoms[i].element)||
      unique.has(positions)||f.gjf!==settings+'\n\n'+f.title+'\n\n0 1\n'+positions+'\n\n') throw Error(invalid)
    unique.add(positions)
    if(await digest(f.xyz)!==f.xyz_sha256) throw Error(invalid)
    return geometry
  }))
}

function historical(p,h) {
  if(!h||!batchId(h.run_id)||h.status!=='success'||!batch(h.batch_id)||h.origin!=='external-gaussian09'||!date(h.recorded_at)||
    !list(p).includes(h)||!one(list(p),row=>row?.run_id===h.run_id)) return false
  try {return same(h,conformerRequest(p,source(p,h.source_run_id),h.ranks))} catch {return false}
}
export function validReadback(v,initial,hashes,h) {
  if(!v||v.origin!=='external-gaussian09'||v.kj_mol_per_eh!==2625.49964||
    !text(v.summary)||typeof v.gaussian_version!=='string'||!/^Gaussian 09 Rev\. [A-Z]\.\d\d$/.test(v.gaussian_version)||
    !Array.isArray(v.frames)||!v.frames.length||v.frames.length>4||v.frames.some(f=>!f)) return false
  if(h) {
    if(!same(v,h)||v.check_id!==undefined||!['batch_id','run_id','gaussian_version','summary','status','recorded_at']
      .every(k=>h[k]===v[k])) return false
  } else if(!token(v.check_id)||v.check_id===v.preview_id||!initial||!same(v,initial)||v.frames.length!==hashes?.length||
    v.frames.length!==initial.frames?.length||
    !['batch_id','preview_id','source_digest'].every(k=>v[k]===initial[k])||
    !v.frames.every((f,i)=>['position','rank','rdkit_id','source_run_id','title','gjf','xyz','xyz_sha256'].every(k=>f[k]===initial.frames[i][k]))) return false
  const n=v.frames.length,min=Math.min(...v.frames.map(f=>f.energy_eh))
  return new Set(v.frames.map(f=>f.log_index)).size===n&&new Set(v.frames.map(f=>f.log_sha256)).size===n&&
    v.frames.every(f=>positive(f.log_index)&&f.log_index<=n&&sha(f.log_sha256)&&(h||hashes[f.log_index-1]===f.log_sha256)&&
      finite(f.energy_eh)&&f.energy_eh> -10000&&f.energy_eh<0&&positive(f.cycles)&&finite(f.max_error_angstrom)&&
      f.max_error_angstrom>=0&&f.max_error_angstrom<=5.001e-7&&
      (n===1?f.relative_kj_mol===null:f.relative_kj_mol===(f.energy_eh-min)*2625.49964))
}

export function gaussianHistory(p) {
  const rows=list(p)
  if(p.selected_plan_id!==plan||!rows.length) return ''
  return `<details id="g09-history" class="cf-log" ${rows.length===1?'open':''}>
    <summary>Gaussian 09 外部回读 · ${rows.length} 批</summary>
    ${rows.slice().reverse().map(h=>historical(p,h)?`<div class="row between wrap">
      <div><b>代表 ${sequence(h.ranks)}</b> · ${time(h.recorded_at)}
        <small>RDKit 来源 ${h.source_run_id} · 组号 ${h.batch_id}</small></div>
      ${btn('g09Result','复核外部记录','eye','outline',
        `data-run-id="${h.run_id}" aria-label="复核 Gaussian 09 外部回读 ${h.run_id}" aria-haspopup="dialog"`)}</div>`:
      '<p>本批来源缺失或冲突。请检查原记录。</p>').join('')}
  </details>`
}
function form(r) {
  return `<div id="g09-work" class="stack">
    <div><div class="row wrap between"><strong>RDKit · ${time(r.recorded_at)}</strong>
      <small>来源 ${r.run_id}</small></div>
      <p>按原构型生成 Gaussian 09 单点输入与 VMD 多帧文件。这里不启动外部程序。</p>
      <small>回读日志时，请选回交接包 index.csv 中的源运行及代表顺序。</small></div>
    ${r.status==='partial'?warnings(['本轮只有部分样本成功。仅使用已核对的代表。']):''}
    ${rankControls(r,'g09')}
    <div class="cf-selection row between wrap">
      <div id="g09-order" role="status"></div>
      ${btn('g09Preview','预览交接与回读','eye','primary','disabled')}
    </div>
    <details id="g09-limits"><summary>方法与适用范围</summary><p>${method} · ${boundary}</p><small>${limits}</small></details>
    <div id="g09-error" role="alert" tabindex="-1"></div>
    <div id="g09-preview"></div>
  </div>`
}
function frameHTML(f) {
  return `<b>${label(f)}</b> · VMD 帧 ${f.position-1}
    <details class="cf-files"><summary>核对本帧题行、GJF 和 XYZ</summary>
      <code>${esc(f.title)}</code>
      <label>single.gjf<textarea rows="8" readonly spellcheck="false">${esc(f.gjf)}</textarea></label>
      <label>geometry.xyz · 坐标 Å<textarea rows="5" readonly spellcheck="false">${esc(f.xyz)}</textarea></label>
      <small>XYZ SHA-256　${f.xyz_sha256}</small>
    </details>`
}
function exchangeHTML(v) {
  return `<div class="batch-work">
    <div class="batch-view">
      <div class="row wrap cf-tabs" role="group" aria-label="检查交接构型">
        ${v.frames.map((f,i)=>btn('g09Frame','代表 '+f.rank,'','',`data-frame="${i}" aria-pressed="${!i}"`)).join('')}
      </div>${sceneHTML()}
      <small>XYZ 没有显式键，画面和 VMD 推断的连接需核对。交接包含分子坐标，分享前请检查。</small>
    </div>
    <div class="stack">
      <div class="cf-info" tabindex="-1"><strong>${method} · ${v.frames.length} 个单点</strong>
        <small>${v.atom_count} 原子 · ${v.electrons} 电子 · 0 电荷 · 单重态 · 5D</small>
        <code>${settings}</code>
        <small>组号 ${v.batch_id}<br>协议 ${protocol} · RDKit ${esc(v.rdkit_version)}</small></div>
      <div class="g09-current" aria-live="polite"></div>
      <div><small>${boundary}</small>${caveats(v)}</div>
      ${btn('g09Inputs','下载交接 ZIP','download','primary')}
      <div class="g09-steps"><strong>解压后如何使用</strong>
        <p>在有授权的环境分别运行每个 single.gjf。保留题行、坐标和固定设置，每帧生成一份 .log 或 .out。</p>
        <p>VMD 打开 representatives.xyz，按 index.csv 核对从 0 开始的帧号。view.tcl 是可选的本机查看脚本。</p>
      </div>
      ${btn('g09Import','已有本批日志，开始核对','upload','outline','aria-expanded="false" aria-controls="g09-import"')}
    </div>
  </div>
  <section id="g09-import" class="stack" hidden>
    <div><h3>回读外部日志 · 代表 ${sequence(v.ranks)}</h3>
      <p>一次选齐 ${v.frames.length} 份，每份最多 2 MiB。顺序不限，按唯一题行和几何匹配。通用单点日志请走「计算与导入」。</p>
      <small>${privacy}</small></div>
    <label>选择本批日志<input type="file" id="g09-logs" accept=".log,.out" multiple autocomplete="off"></label>
    <div class="row between wrap"><small id="g09-count" role="status">尚未选择日志</small>
      <div class="row wrap">${btn('g09Discard','清除文件','reset','text','disabled')}
      ${btn('g09Check','仅在本机核对','check','outline','disabled')}</div></div>
    <div id="g09-issue" role="alert" tabindex="-1"></div>
    <div id="g09-review"></div>
  </section>`
}

export function checkHTML(v,saved=false) {
  const multi=v.frames.length>1,top=multi?Math.max(...v.frames.map(f=>f.relative_kj_mol)):0
  return `<div class="g09-verified stack" tabindex="-1">
    <div><div class="row wrap between"><strong>${esc(v.gaussian_version)} · 外部回读</strong>
      <span class="badge ${saved?'neutral':'amber'}">${saved?'已保存 · 数据复核通过':'待确认 · 尚未保存'}</span></div>
      <p>${method} · 代表 ${sequence(v.ranks)} · ${v.atom_count} 原子 · 0 电荷 · 单重态</p>
      <small>组号 ${v.batch_id} · RDKit 来源 ${v.source_run_id}（${time(v.source_recorded_at)}）</small>
      ${saved?`<small>回读记录 ${v.run_id} · ${time(v.recorded_at)}</small>`:''}
      ${v.partial?warnings(['原始构象筛查只取得部分结果，仅使用通过校验的代表。']):''}
    </div>
    <div class="cf-chart">
      <h3>题行与原几何匹配 · ${v.frames.length} / ${v.frames.length} 帧</h3>
      <small>文件编号按选择时的顺序，行序按交接包内的批内号。</small>
      ${v.frames.map(f=>`<div class="g09-row" data-position="${f.position}">
        <div class="row between wrap"><b>${label(f)}</b><span class="badge neutral">文件 ${f.log_index}</span></div>
        <div class="g09-energy"><span>${number(f.energy_eh,12)} Eₕ</span>
        ${multi?`<div class="cf-energy"><b>ΔE　${number(f.relative_kj_mol,6)} kJ/mol</b>
          <svg width="100%" height="7" aria-hidden="true"><rect width="100%" height="7" rx="3"/><rect class="pbe0" width="${top?100*f.relative_kj_mol/top:0}%" height="7" rx="3"/></svg></div>`:''}</div>
        <small>SCF ${f.cycles} 步 · 坐标分量最大偏差 ${number(f.max_error_angstrom,5)} Å</small>
      </div>`).join('')}
      <small>${multi?'仅以本批最低电子能为零点，差值乘 2625.49964 换算为 kJ/mol。细小能差请复核。':'只有一帧，仅给出电子能，不计算相对值和排名。'}</small>
    </div>
    <div><p>${external}</p>
      <small>${boundary} 固定几何结果不能说明全局最低构型、热布居、能垒或自由能。</small>
      <details><summary>核对题行、原始精度和文件摘要</summary>
        <code>${settings}</code>
        ${v.frames.map(f=>`<div class="cf-exact" data-log-index="${f.log_index}">
          <b>${label(f)} · 文件 ${f.log_index}</b>
          <code>${esc(f.title)}</code>
          <p>${f.energy_eh} Eₕ${multi?' · ΔE '+f.relative_kj_mol+' kJ/mol':''}</p>
          <small>坐标分量最大偏差　${f.max_error_angstrom} Å</small>
          <small>日志 SHA-256　${f.log_sha256}</small><small>XYZ SHA-256　${f.xyz_sha256}</small></div>`).join('')}
      </details>
      ${saved?caveats(v):''}
    </div>
    <div class="cf-run stack">${saved?
      `<small>结果包及项目报告含分子坐标、原输入、核验字段和摘要。分享前请检查，日志原件请自行保管。</small>
      ${btn('g09Download','下载外部回读 ZIP','download','primary')}`:
      `<label class="check"><input type="checkbox" id="g09-consent" autocomplete="off">
        我已核对文件与构象，确认将本批日志再次交给本机服务复核，并将精简数据和摘要存入本项目及报告。</label>
      <div class="row wrap end">${btn('g09Cancel','撤销本次核对','','outline')}
        ${btn('g09Save','保存外部回读','check','primary','disabled')}</div>`}
    </div>
  </div>`
}

function focus(el) {
  if(!el?.isConnected) return
  el.focus({preventScroll:true})
  el.scrollIntoView({block:'nearest'})
}
const identical=(a,b)=>a.length===b.length&&a.every((v,i)=>b[i]===v)

export function gaussianController({state,api,endpoint,dialog,busy,load,toast,downloadPath}) {
  let active=null
  const live=c=>c&&active===c&&state.step===3&&state.project===c.p&&c.p.selected_plan_id===plan&&c.root.isConnected
  function notice(c,message,part='error') {
    const el=$('#g09-'+part,c.root)
    el.textContent=message
    if(message) focus(el)
  }
  function revoke(c) {
    c.pending?.abort()
    c.pending=null
    c.review=null
    const consent=$('#g09-consent',c.root)
    if(consent) consent.checked=false
    $('#g09-review',c.root)?.replaceChildren()
  }
  function clear(c) {
    revoke(c)
    clearTimeout(c.timer)
    c.ticket=null
    c.scene?.destroy()
    c.scene=null
    const chooser=$('#g09-logs',c.root)
    if(chooser) chooser.value=''
    $('#g09-preview',c.root)?.replaceChildren()
    c.root.closest('dialog')?.classList.remove('wide')
  }
  function destroy() {
    if(active) clear(active)
    active=null
  }
  function update(c) {
    const n=c.ranks.length
    $('#g09-order').innerHTML=n?`<b>代表 ${sequence(c.ranks)}</b><small>${n} 份 GJF · ${n} 帧 XYZ</small>`:'请选择本轮代表序号'
    markRanks(c)
    $('[data-act=g09Clear]').disabled=!n
    $('[data-act=g09Preview]').disabled=!n||Boolean(c.pending)
  }
  function expire(c,reason) {
    clear(c)
    if(c.h) $('.g09-verified',c.root)?.remove()
    else update(c)
    notice(c,reason||(c.h?'请关闭并重新复核本批记录后下载。':expired))
  }
  function valid(c) {
    const t=c.ticket
    return t&&Date.now()<t.until&&token(t.v.preview_id)&&(c.h?historical(c.p,c.h):
      eligible(c.p,c.r)&&same(t.v,conformerRequest(c.p,c.r,c.ranks))&&
      $$('[data-act=g09Pick]',c.root).every(b=>(b.getAttribute('aria-pressed')==='true')===c.ranks.includes(Number(b.dataset.rank))))
  }
  function open(trigger) {
    const p=state.project,r=p.results[Number(trigger.dataset.i)]
    if(state.step!==3||!eligible(p,r)) throw Error('所选 RDKit 记录缺少可核对的来源。')
    dialog('Gaussian 09 / VMD 文件交接',form(r),'cf-modal g09-modal structure-modal batch-modal')
    const c=active={p,r,trigger,root:$('#g09-work'),ranks:[]}
    update(c)
    focus($('[data-act=g09Pick]'))
  }
  function pick(c,b) {
    if(!c.r||!selectRank(c,b)) return
    const prior=c.pending||c.ticket
    clear(c)
    update(c)
    notice(c,prior?'选择已变，原文件和确认已清除，请重新预览。':'')
    if(!c.ranks.length) focus($('[data-act=g09Pick]'))
  }
  function display(c,i) {
    const {v,geometry}=c.ticket,f=v.frames[i]
    if(!f||!geometry) return
    for(const b of $$('[data-act=g09Frame]',c.root)) b.setAttribute('aria-pressed',String(Number(b.dataset.frame)===i))
    $('.g09-current').innerHTML=frameHTML(f)
    c.scene.set(geometry[i],`<h2>代表 ${f.rank}</h2><small>VMD 帧 ${i}</small>`,legend(geometry[i].atoms),'')
  }
  function files(c,discard=false) {
    const el=$('#g09-logs',c.root)
    if(!el) return
    revoke(c)
    update(c)
    $('[data-act=g09Inputs]').disabled=false
    if(discard) el.value=''
    const n=el.files.length
    $('#g09-count').textContent=n?'已选择 '+n+' 份日志':'尚未选择日志'
    $('[data-act=g09Discard]').disabled=!n
    const button=$('[data-act=g09Check]')
    button.disabled=true
    notice(c,'','issue')
    if(!n) return
    try {
      checkLogFiles(Array.from(el.files),c.ranks.length)
      button.disabled=false
    } catch(e) {notice(c,e.message,'issue')}
  }
  function showImport(c,b) {
    if(!valid(c)) return expire(c)
    const el=$('#g09-import')
    const close=!el.hidden
    if(close) files(c,true)
    el.hidden=close
    b.setAttribute('aria-expanded',String(!close))
    b.textContent=close?'已有本批日志，开始核对':'收起回读并清除文件'
    if(!close) {
      focus($('#g09-logs'))
      el.scrollIntoView({block:'start'})
    }
  }
  async function preview(c) {
    if(c.pending||!c.r) return
    const q=conformerRequest(c.p,c.r,c.ranks),until=Date.now()+600000
    clear(c)
    const pending=c.pending=new AbortController()
    update(c)
    $('#g09-error').textContent='正在核对本机代表构象…'
    try {
      const v=await api(endpoint(path+'preview'),q,false,pending.signal)
      if(!live(c)||c.pending!==pending) return
      const geometry=await checkExchange(c.p,c.r,q,v)
      if(!live(c)||c.pending!==pending) return
      if(!same(q,conformerRequest(c.p,c.r,c.ranks))||Date.now()>=until) return expire(c)
      c.pending=null
      c.ticket={q,v,geometry,until}
      c.root.closest('dialog').classList.add('wide')
      $('#g09-limits').open=false
      $('#g09-preview').innerHTML=exchangeHTML(v)
      $('#g09-logs').onchange=()=>{if(live(c)&&c.ticket?.v===v) files(c)}
      c.scene=new Scene($('#g09-preview .scene'))
      display(c,0)
      c.timer=setTimeout(()=>{if(live(c)&&c.ticket?.v===v) expire(c)},until-Date.now())
      update(c)
      notice(c,'')
      focus($('.cf-info'))
      $('#g09-preview').scrollIntoView({block:'start'})
    } catch(e) {
      if(live(c)&&(c.pending===pending||c.ticket?.q===q)) expire(c,e.httpStatus?e.message:invalid)
    }
  }
  function checking(c,msg) {
    $('#g09-count').textContent=msg
    $('[data-act=g09Check]').disabled=true
    $('[data-act=g09Inputs]').disabled=true
    $('[data-act=g09Preview]').disabled=true
  }
  async function check(c) {
    if(c.h||c.pending) return
    if(!valid(c)) return expire(c)
    const selected=Array.from($('#g09-logs').files)
    if(!selected.length) return
    revoke(c)
    notice(c,'','issue')
    const pending=c.pending=new AbortController(),{v,q}=c.ticket
    const current=()=>live(c)&&pending===c.pending
    checking(c,'正在读取所选文件…')
    try {
      const bytes=await readLogs(selected,q.ranks.length,current)
      if(!current()) return
      if(!valid(c)) return expire(c)
      if(!identical(selected,$('#g09-logs').files)) return files(c)
      checking(c,'正在本机核对题行、几何和收敛信息…')
      const checked=await api(endpoint(path+'check'),{...q,preview_id:v.preview_id,logs:bytes.logs},false,pending.signal)
      if(!current()) return
      await checkExchange(c.p,c.r,q,checked)
      if(!current()) return
      if(!identical(selected,$('#g09-logs').files)) return files(c)
      if(!valid(c)) return expire(c)
      if(!validReadback(checked,v,bytes.hashes)) throw Error('文件摘要、编号或批内结果不匹配，未保存。')
      c.review={checked,selected,hashes:bytes.hashes}
      $('#g09-review').innerHTML=checkHTML(checked)
      $('#g09-count').textContent='本机核对完成 · 尚未保存'
      const consent=$('#g09-consent')
      consent.onchange=()=>{$('[data-act=g09Save]').disabled=!consent.checked}
      focus($('.g09-verified'))
      $('#g09-review').scrollIntoView({block:'start'})
    } catch(e) {
      if(!current()) return
      if(e.httpStatus===409) return expire(c,expired)
      files(c)
      notice(c,e instanceof DOMException?'无法读取文件，请重新选择日志。':e.message,'issue')
    } finally {
      if(current()) {c.pending=null;update(c)}
      if(live(c)&&c.ticket?.v===v) $('[data-act=g09Inputs]').disabled=false
    }
  }

  function save(c) {
    const review=c.review,t=c.ticket,consent=$('#g09-consent')
    if(!review||!t||!consent?.checked||c.pending) return
    const {checked,selected,hashes}=review
    if(!valid(c)||!identical(selected,$('#g09-logs').files)) return expire(c)
    consent.checked=false
    $('[data-act=g09Save]').disabled=true
    return busy('正在本机重验文件并保存精简记录…',async()=>{
      const current=()=>live(c)&&c.ticket===t&&c.review===review
      try {
        const bytes=await readLogs(selected,t.q.ranks.length,current)
        if(!current()) return
        if(!valid(c)||!identical(selected,$('#g09-logs').files)||!identical(bytes.hashes,hashes)||
          !validReadback(checked,t.v,hashes)) return expire(c,'所选文件或确认已改变，请重新预览。')
        const p=await api(endpoint(path+'save'),{...t.q,preview_id:t.v.preview_id,logs:bytes.logs,
          check_id:checked.check_id,consent:true})
        if(!live(c)) return
        const h=list(p).at(-1)
        if(p.id!==c.p.id||p.selected_plan_id!==plan||list(p).length!==list(c.p).length+1||
          !historical(p,h)||!same(h,t.q)||h.batch_id!==t.v.batch_id||h.gaussian_version!==checked.gaussian_version||
          h.summary!==checked.summary||list(c.p).some(row=>row.run_id===h.run_id))
          throw Error('未能核实保存回执，请重开项目查看历史，避免重复提交。')
        load(p,3,true,true,state.figure)
        $('#g09-history').open=true
        const link=$(`[data-act=g09Result][data-run-id="${h.run_id}"]`)
        link.scrollIntoView({block:'center'})
        setTimeout(()=>{if(link.isConnected&&state.project===p&&!$('dialog').open) link.focus({preventScroll:true})},0)
        toast('已保存本批外部回读记录。可单独复核并下载。')
      } catch(err) {
        if(live(c)) expire(c,err instanceof DOMException?'文件已改变，请重新选择。':err.message)
      }
    })
  }
  function result(trigger) {
    const p=state.project,h=list(p).find(x=>x.run_id===trigger.dataset.runId)
    if(state.step!==3||!historical(p,h)) throw Error('未找到本项目可复核的外部回读记录。')
    return busy('正在核对交接输入和精简日志证据…',async()=>{
      const q={plan_id:plan,run_id:h.run_id},until=Date.now()+600000
      const v=await api(endpoint(path+'result'),q)
      await checkExchange(p,source(p,h.source_run_id),h,v)
      if(p!==state.project||state.step!==3||!historical(p,h)||!validReadback(v,null,null,h)||Date.now()>=until)
        throw Error('外部记录与存档或本项目不匹配，请检查项目原件。')
      dialog('Gaussian 09 · 外部记录复核',`<div id="g09-work">${checkHTML(v,true)}
        <div id="g09-error" role="alert" tabindex="-1"></div></div>`,'cf-modal g09-modal')
      const c=active={p,h,trigger,root:$('#g09-work'),ticket:{q,v,until}}
      c.timer=setTimeout(()=>{if(live(c)) expire(c)},until-Date.now())
    })
  }
  function download(c,b) {
    const t=c.ticket,saved=Boolean(c.h)
    if(!t||c.pending||saved!==(b.dataset.act==='g09Download')) return
    if(!valid(c)) return expire(c)
    return busy('正在本机核对并生成 ZIP…',async()=>{
      try {
        const attachment=`MolWeave-conformer-g09-${saved?c.h.run_id:t.v.batch_id}-${saved?'review':'inputs'}.zip`
        const blob=await api(endpoint(path+(saved?'download':'inputs')),{...t.q,preview_id:t.v.preview_id},{attachment})
        const magic=new DataView(await blob.slice(0,4).arrayBuffer())
        if(magic.byteLength!==4||magic.getUint32(0)!==0x504b0304) throw Error('下载包损坏，请核对本机服务。')
        if(!live(c)||c.ticket!==t) return
        if(!valid(c)) return expire(c)
        const url=URL.createObjectURL(blob)
        downloadPath(url,attachment)
        setTimeout(()=>URL.revokeObjectURL(url),60000)
        toast(saved?'已生成精简回读包。':'已生成交接包。请在有授权的环境中自行运行。')
      } catch(e) {if(live(c)&&c.ticket===t) expire(c,e.message)}
    })
  }
  const action=fn=>b=>{if(live(active)&&active.root.contains(b)) return fn(active,b)}
  return {destroy,get trigger(){return active?.trigger},actions:{
    g09Open:open,g09Result:result,g09Preview:action(preview),g09Pick:action(pick),g09Clear:action(pick),
    g09Frame:action((c,b)=>{if(c.ticket?.geometry) display(c,Number(b.dataset.frame))}),
    g09Inputs:action(download),g09Download:action(download),g09Import:action(showImport),g09Check:action(check),
    g09Save:action(save),g09Discard:action(c=>files(c,true)),g09Cancel:action(c=>{
      files(c,true)
      notice(c,'已撤销本次核对并清除所选文件。','issue')
    })
  }}
}
