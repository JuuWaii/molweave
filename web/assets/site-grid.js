// The original site receipt fixes the ordered pair. Only the service builds
// decks, checks raw files and supplies publication values. No jobs are run.
import {$,btn,esc} from './ui.js'
import {sha} from './precision.js'

export const grids=[['a',500,60],['b',750,60],['c',500,85],['d',750,85]]
export const steps=[['a','b'],['a','c'],['b','d'],['c','d'],['a','d'],['original','a']]
const command='cp2k -i deck.inp -o run.out'
const filename={inputs:'MolWeave-site-grid-inputs.zip',download:'MolWeave-site-grid-review.zip'}
const max=12*1024*1024
const mismatch='网格回执与本次 A、B、原件或数值不一致。请核对来源并重新预览。'
const expired='本次网格核对已过期，请重新预览并选择原件。'
const validId=id=>typeof id==='string'&&/^[\w-]{32}$/.test(id)
const positive=n=>Number.isSafeInteger(n)&&n>0
const text=s=>typeof s==='string'&&s.length<=1024&&!/[\p{Cc}\p{Cf}]/u.test(s)
const list=(a,n)=>Array.isArray(a)&&a.length===n
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const sign=n=>n>0?'+'+n:String(n)
const eh=x=>(x.eh>0?'+':'')+x.exact_eh+' Eh'
const kj=x=>sign(Number(x.kj_mol.toPrecision(8)))+' kJ/mol'

// Check arithmetic consistency of returned decimal strings, without
// subtracting rounded labels or binary floating-point total energies.
function decimal(s) {
  const m=typeof s==='string'&&s.length<=128&&/^([+-]?\d+)(?:\.(\d+))?(?:[Ee]([+-]?\d{1,3}))?$/.exec(s)
  if(!m||!Number.isFinite(Number(s))) return
  const fraction=m[2]||''
  return {n:BigInt(m[1]+fraction),power:Number(m[3]||0)-fraction.length}
}
export function difference(x,end,start,source) {
  const a=decimal(start),b=decimal(end),d=decimal(x?.exact_eh)
  if(!a||!b||!d||!Number.isFinite(x.eh)||Number(x.exact_eh)!==x.eh||(!x.eh&&d.n!==0n)) return false
  const base=Math.min(a.power,b.power,d.power)
  const value=t=>t.n*10n**BigInt(t.power-base)
  const converts=unit=>{
    const n=x[unit],expected=x.eh*Number(source[unit+'_per_eh'])
    return Number.isFinite(n)&&Number.isFinite(expected)&&Math.abs(n-expected)<=Math.abs(expected)*4*Number.EPSILON
  }
  return value(b)-value(a)===value(d)&&converts('kj_mol')&&converts('ev')
}

export function validGridPoint(p,i,source,stored) {
  const [key,cutoff,rel]=grids[Math.floor(i/2)]
  const r=source.records[i%2]
  if(p?.key!==key||p.cutoff_ry!==cutoff||p.rel_cutoff_ry!==rel||p.role!==r.role||
    p.system_id!==r.system_id||p.folder!=='7'+key+r.system_id||!sha(p.input_sha256)) return false
  if(!stored) return !Object.hasOwn(p,'output_sha256')&&!Object.hasOwn(p,'energy_printed')
  return sha(p.output_sha256)&&
    positive(p.scf_steps)&&p.scf_steps<=source.controls.max_scf&&
    ['energy','scf','forces','cutoff','rel_cutoff','k_mesh','eps_scf','electrons'].every(k=>positive(p.evidence_lines?.[k]))&&
    ['electrons','occupied','molecular','functions','independent'].every(k=>positive(p.orbitals?.[k]))&&sha(p.forces_sha256)&&
    Number.isFinite(p.max_force)&&p.max_force>=0&&Array.isArray(p.max_atoms)&&
    p.max_atoms.length>0&&p.max_atoms.length<=r.atom_count&&new Set(p.max_atoms).size===p.max_atoms.length&&
    p.max_atoms.every(i=>positive(i)&&i<=r.atom_count)
}

export function gridEligible(v) {
  return v?.version==='2025.1'&&v.cutoff_ry===500&&v.rel_cutoff_ry===60&&
    v.controls?.eps_scf===1e-7&&v.controls.max_scf===120
}

export function validGrid(v,original,preview=null) {
  const s=v?.source
  if(!s||!validId(v.preview_id)||!positive(v.expires_in)||v.expires_in>600||
    !sha(v.batch_sha256)||!list(v.points,8)||!Array.isArray(v.warnings)||!v.warnings.every(text)||
    !gridEligible(s)||s.frozen!==null||s.substrate!==null||
    !same(s.records,original.records.slice(0,2))||!sha(s.registration_sha256)||
    original.records.length===2&&s.registration_sha256!==original.registration_sha256||
    !['plan_id','run_id','method','basis','dispersion','k_mesh','controls','cell','delta','units',
      'ev_per_eh','kj_mol_per_eh','project_version','version','cutoff_ry','rel_cutoff_ry'].every(k=>same(s[k],original[k]))||
    !v.points.every((p,i)=>validGridPoint(p,i,s,Boolean(preview))&&
      (!preview||p.input_sha256===preview.points[i]?.input_sha256))||
    new Set(v.points.map(p=>p.input_sha256)).size!==8) return false
  if(v.command!==command) return false
  if(!preview) return !v.rows&&!v.changes
  if(v.batch_sha256!==preview.batch_sha256||!same(s,preview.source)||v.preview_id===preview.preview_id||
    !sha(v.receipt_sha256)||!list(v.rows,4)||!list(v.changes,6)||
    v.archive_sha256!==null&&!sha(v.archive_sha256)||
    new Set(v.points.map(p=>p.output_sha256)).size!==8||!v.points.every(p=>same(p.orbitals,v.points[0].orbitals))||
    !s.records.every((r,i)=>difference(v.baseline_repeat?.[r.role],v.points[i].energy_printed,r.energy_printed,s))) return false
  const byKey=new Map([['original',s.delta.exact_eh]])
  return v.rows.every((r,i)=>{
    const [key,cutoff,rel]=grids[i]
    if(r?.key!==key||r.cutoff_ry!==cutoff||r.rel_cutoff_ry!==rel||
      !difference(r.delta,v.points[2*i+1].energy_printed,v.points[2*i].energy_printed,s)) return false
    byKey.set(key,r.delta.exact_eh)
    return difference(r.vs_base,byKey.get(key),byKey.get('a'),s)
  })&&v.changes.every((t,i)=>{
    const [from,to]=steps[i]
    return t?.from===from&&t.to===to&&text(t.label)&&difference(t.change,byKey.get(to),byKey.get(from),s)
  })
}

// Directory selection is an alternative to a ZIP, never a recursive upload.
// Only exact, direct children of the chosen root can contribute. No outer
// path, unrelated file name or local metadata enters the request.
export function gridFiles(files,folder,points) {
  const fail=message=>{throw Error(message)}
  if(!files?.length) fail('请选择返回的 ZIP 或包含 8 个计算目录的文件夹。')
  if(!folder) {
    if(files.length!==1||!positive(files[0].size)||files[0].size>max)
      fail('请选择一份非空结果 ZIP，压缩包不能超过 12 MiB。')
    return {entries:[['archive',files[0]]],ignored:0}
  }
  if(files.length>4096) fail('目录条目过多，请只选择这批计算的根目录。')
  const expected=points.flatMap(p=>[p.folder+'/deck.inp',p.folder+'/run.out'])
  const mapped=new Map()
  let root,total=0
  for(const file of files) {
    const path=file.webkitRelativePath?.split('/')||[]
    if(path.length!==3) continue
    const key=path.slice(1).join('/')
    if(!expected.includes(key)) continue
    root??=path[0]
    if(!root||path[0]!==root||file.name!==path[2]||mapped.has(key)) fail('返回文件路径重复或含混，请选取同一根目录。')
    const log=file.name==='run.out'
    if(!positive(file.size)||file.size>(log?2097152:65536))
      fail(key+' 为空或超过 '+(log?'2 MiB':'64 KiB')+'。请保留完整原件。')
    total+=file.size
    mapped.set(key,file)
  }
  const missing=expected.filter(key=>!mapped.has(key))
  if(missing.length) fail('缺少 '+missing[0]+' 等 '+missing.length+' 份原件。请选包含 8 个计算子目录的那一层。')
  if(total>max) fail('这 16 份原件合计超过 12 MiB，无法核对。')
  return {entries:expected.map(key=>[key,mapped.get(key)]),ignored:files.length-mapped.size}
}

export function matchesFiles(result,digests) {
  if(digests.archive) return result.archive_sha256===digests.archive
  return result.archive_sha256===null&&result.points.every(p=>
    p.input_sha256===digests[p.folder+'/deck.inp']&&p.output_sha256===digests[p.folder+'/run.out'])
}

async function payload(selection,signal) {
  const files={},digests={}
  for(const [key,file] of selection.entries) {
    if(signal.aborted) throw Error()
    const raw=await new Promise((resolve,reject)=>{
      const reader=new FileReader()
      const stop=()=>reader.abort()
      signal.addEventListener('abort',stop,{once:true})
      reader.onloadend=()=>{
        signal.removeEventListener('abort',stop)
        if(!reader.result||reader.error) reject(Error('所选文件已变化或无法读取，请重新选择。'))
        else resolve(reader.result)
      }
      reader.readAsArrayBuffer(file)
    })
    if(raw.byteLength!==file.size) throw Error('所选文件读取不完整，请重新选择。')
    const checksum=await crypto.subtle.digest('SHA-256',raw)
    if(signal.aborted) throw Error()
    digests[key]=Array.from(new Uint8Array(checksum),b=>b.toString(16).padStart(2,'0')).join('')
    const bytes=new Uint8Array(raw),parts=[]
    for(let i=0;i<bytes.length;i+=24576) parts.push(btoa(String.fromCharCode(...bytes.subarray(i,i+24576))))
    files[key]=parts.join('')
  }
  return {body:files.archive?files:{files},digests}
}

// Both the project run and local batches are timestamped in UTC by the service.
export const siteTime=iso=>Number.isFinite(Date.parse(iso))?
  new Date(iso).toLocaleString('zh-CN',{hour12:false})+'（本地时间）':'时间待核对'

export function gridScope(s) {
  return `<h3 tabindex="-1">${esc(s.method)} · 整胞 Δ = E(B) − E(A) <span>（${s.records[1].system_id} − ${s.records[0].system_id}）</span></h3>
    <small>CP2K 2025.1 · ${esc(s.basis)} · k 点 ${s.k_mesh.join(' × ')} · EPS_SCF 1e−7 · MAX_SCF 120</small>`
}
const notes=v=>v.warnings.map(s=>`<small>${esc(s)}</small>`).join('')
const pointPair=(v,i)=>v.points.slice(2*i,2*i+2)
export function gridStops(v) {
  return `<div class="sg-stops">${grids.map(([key,c,r],i)=>`<div><b>${key} · ${c} / ${r} Ry</b>
      <small>${['复算原网格','只提高 CUTOFF','只提高 REL_CUTOFF','同时提高'][i]}</small>
      <code>${pointPair(v,i).map(p=>p.folder).join(' · ')}</code></div>`).join('')}</div>`
}
export function gridPlan(v) {
  const s=v.source
  return `<section class="sg-core">
    ${gridScope(s)}
    <p>4 档网格 × A、B 两个计算胞，共 8 个独立单点。固定坐标、晶胞、方法和 k 点，不另算基底与客体。</p>
    ${gridStops(v)}
    <small>前项 CUTOFF 控制最细密度网格，后项 REL_CUTOFF 影响高斯函数乘积在各层的分配。加密通常更费时、更占内存。</small>
    <div class="sg-highlight">
      <div><b>在本机跑同一组网格</b><small>查看条件或找回本机批次。另行授权才启动。</small></div>
      ${btn('sgLocal','本机计算 8 点 / 历史','history','outline','id="sgr-open"')}
    </div>
    <details id="sg-guide"><summary>8 个目录如何运行与回传</summary>
      <p>目录按 A、B 排列，7 代表 EPS_SCF 的指数绝对值。解压后，在安装 CP2K 2025.1 的计算机上检查 BASIS_MOLOPT、GTH_POTENTIALS${s.plan_id==='cp2k-pbe-d3'?' 和 dftd3.dat':''}。确认权限后进入每个目录，各执行一次，a 也须重算。</p>
      <code>${command}</code>
      <p>保持原名。只打包 8 个目录下的 deck.inp 与 run.out，共 16 份。请勿混入原位点 ZIP、脚本或其他文件。若使用 zip 命令，可在只含这一批任务的根目录新建压缩包。</p>
      <code>zip returned.zip 7*/deck.inp 7*/run.out</code>
      <small>原运行 ${esc(s.run_id)} · 批次 SHA-256 ${v.batch_sha256}</small>${notes(v)}
    </details>
    <div class="sg-steps">
      <section id="sg-inputs">
        <b>准备 8 份输入</b>
        <small>在其他机器自行运行。工作台不会启动 CP2K。已有回传文件可跳过。</small>
        <label class="check"><input type="checkbox" id="sg-input-ok">我确认可导出含原子坐标和晶胞的输入。</label>
        ${btn('sgInputs','下载输入 ZIP','download','outline','id="sg-input" disabled')}
      </section>
      <section>
        <b>核对 8 份结果</b>
        <small>选择本批文件，限 12 MiB。只在本机核对，不写入项目。</small>
        <label>返回 ZIP<input type="file" id="sg-file" accept=".zip,application/zip"></label>
        <label id="sg-folder-label">或选 8 个目录所在的文件夹<input type="file" id="sg-folder" webkitdirectory multiple></label>
        <small id="sg-chosen" role="status"></small>
        <label class="check"><input type="checkbox" id="sg-verify-ok" disabled>我同意将所选原件交给本机服务核对。</label>
        ${btn('sgVerify','核对回传结果','check','primary','id="sg-verify" disabled')}
      </section>
    </div>
  </section>`
}

const measure=x=>`<b>${kj(x)}</b><small>${eh(x)}</small>`
function evidence(v,local) {
  const s=v.source
  return `<details id="sg-proof"><summary>逐点核对打印能量、受力、原行与 SHA-256</summary>
    <small>原运行 ${esc(s.run_id)} · 批次 ${v.batch_sha256}</small>
    ${v.archive_sha256?`<small>回传 ZIP ${v.archive_sha256}</small>`:''}
    <small>回执 ${v.receipt_sha256}</small>
    <p>各点 ${v.points[0].orbitals.electrons} 个电子 · ${v.points[0].orbitals.occupied} 条占据轨道 · ${v.points[0].orbitals.functions} 个轨道基函数</p>
    ${s.records.map(r=>`<p>${r.role} 原能量 ${esc(r.energy_printed)} Eh · ${local?'本机':'回传'} a 减原值 ${eh(v.baseline_repeat[r.role])}</p>`).join('')}
    <small>${local?'各点输入 input.inp，输出 run.out。本机安装摘要 '+esc(v.local.installation_sha256)+'。':'每个目录的输入为 deck.inp，输出为 run.out。'}最大力取单原子力的模，原子从 1 编号。1 Eh 对应 ${esc(s.kj_mol_per_eh)} kJ/mol。</small>
    ${v.points.map(p=>`<div class="site-hashes" data-grid-point="${p.folder}">
      <b>${p.folder} · ${p.role} · ${p.cutoff_ry} / ${p.rel_cutoff_ry} Ry · ${p.energy_printed} Eh</b>
      <p>SCF ${p.scf_steps} 步 · 最大力 ${p.max_force} Eh/bohr · 原子 ${p.max_atoms.join('、')}</p>
      <p>原日志 · SCF 第 ${p.evidence_lines.scf} 行 · 能量第 ${p.evidence_lines.energy} 行 · 力表第 ${p.evidence_lines.forces} 行</p>
      <p>截断第 ${p.evidence_lines.cutoff} 行 · 相对截断第 ${p.evidence_lines.rel_cutoff} 行 · k 点第 ${p.evidence_lines.k_mesh} 行 · EPS_SCF 第 ${p.evidence_lines.eps_scf} 行</p>
      <small>输入 ${p.input_sha256}</small><small>输出 ${p.output_sha256}</small>
    </div>`).join('')}
    ${notes(v)}
  </details>`
}

export function gridResult(v,local=false) {
  const origin=local?'本机':'回传'
  const scale=Math.max(...v.rows.map(r=>Math.abs(r.vs_base.kj_mol)))
  const drift=v.changes[5].change
  return `<section class="sg-core" id="sg-results">
    ${gridScope(v.source)}
    <p>相较${origin}的 500 / 60 Ry 基准，Δ 变化多少？</p>
    <div class="sg-top">${v.rows.slice(1).map((r,i)=>`<div>
      <span>${['只提高 CUTOFF','只提高 REL_CUTOFF','同时提高'][i]} · ${r.key} − a</span>
      <b>${kj(r.vs_base)}</b></div>`).join('')}</div>
    <small>按每摩尔计算胞计。Δ 为正表示 B 的电子能更高，变化为正表示 Δ 增大。读数来自日志打印值，不用显示值相减。</small>
    <div class="sg-deltas">
      <div class="sg-head"><b>截断 / 相对截断</b><b>整胞 Δ</b><b>相对${origin} a 的变化</b></div>
      ${v.rows.map((r,i)=>{
        const x=r.vs_base.kj_mol,w=scale?50*(Math.abs(x)/scale):0
        return `<div data-grid-row="${r.key}">
          <div><b>${r.key} · ${r.cutoff_ry} / ${r.rel_cutoff_ry} Ry</b><small>${[origin+'基准','只改 CUTOFF','只改 REL_CUTOFF','两项都改'][i]}</small></div>
          <div><span class="sg-label">整胞 Δ</span>${measure(r.delta)}</div>
          <div><span class="sg-label">相对 a</span>${measure(r.vs_base)}
            <div class="site-axis" aria-hidden="true"><span style="left:${x<0?50-w:50}%;width:${w}%"></span></div>
          </div>
        </div>`
      }).join('')}
    </div>
    <small>横条只画 Δ 的变化，中央为零，左负右正。${scale?'同一线性尺度，幅度极小时请读数值。':'本组变化均为零。'}</small>
    <div class="sg-repeat"><div>项目原网格 Δ ${measure(v.source.delta)}</div>
      <div>${origin} a 减项目原网格 Δ ${measure(drift)}</div></div>
    <small>先看同档复算偏差，再看网格变化。只反映这两个固定计算胞的敏感性，无法证明真实运行、网格已收敛、精度或位点稳定性，也不能当作吸附自由能。</small>
    <details id="sg-changes"><summary>比较每次只改一个参数</summary>
      ${v.changes.slice(0,4).map(t=>`<div class="sg-highlight" data-grid-change="${t.from}${t.to}"><div>${esc(t.label)}<small>Δ${t.to} − Δ${t.from}</small></div><div>${measure(t.change)}</div></div>`).join('')}
    </details>
    ${evidence(v,local)}
    ${local?'':`<small>下载时本机重新核对所选原件。复核包含读数与摘要，不附原坐标和日志。</small>
    <div class="row between wrap">
      ${btn('sgAgain','换一批结果','reset','outline')}
      ${btn('sgDownload','重核并下载复核 ZIP','download','primary','id="sg-download"')}
    </div>`}
  </section>`
}


export function gridController({output,api,path,downloadPath,query,original,current,back,switchMode}) {
  output.innerHTML=`<section id="site-grid">
    <div class="row between wrap">
      <b>位点能量 · 网格对照</b>
      ${btn('sgBack','返回位点选择','back','text')}
    </div>
    <div id="sg-status" role="status" tabindex="-1"></div>
    ${btn('sgStop','取消等待','','outline','hidden')}
    ${btn('sgRetry','重新预览','reset','outline','id="sg-retry" hidden')}
    <div id="sg-content"></div>
  </section>`
  const root=$('#site-grid',output),status=$('#sg-status',root),content=$('#sg-content',root)
  const retry=$('#sg-retry',root),stop=$('[data-act=sgStop]',root)
  let preview,selection,lease,op,timer,until
  const get=id=>$('#sg-'+id,root)
  const revoke=id=>{if(validId(id)) api(path+'revoke',{preview_id:id}).catch(()=>{})}
  const live=task=>root.isConnected&&task===op&&!task.signal.aborted
  function notice(message,error=false) {
    status.textContent=message
    status.classList.toggle('site-error',error)
    status.hidden=!message
  }
  function busy(on) {
    stop.hidden=!on
    content.inert=on
    content.setAttribute('aria-busy',String(on))
    if(on) stop.focus({preventScroll:true})
  }
  function clear() {
    clearTimeout(timer)
    op?.abort()
    revoke(lease?.preview_id)
    lease=op=preview=selection=null
    content.replaceChildren()
  }
  function fail(message) {
    clear()
    busy(false)
    notice(message,true)
    retry.hidden=false
    status.focus()
  }
  function display(v,html,start) {
    const end=start+1000*v.expires_in
    if(end<=Date.now()) return fail(expired)
    clearTimeout(timer)
    lease=v
    until=end
    timer=setTimeout(()=>fail(expired),end-Date.now())
    content.innerHTML=html
    if(get('folder')) get('folder-label').hidden=!('webkitdirectory' in get('folder'))
    busy(false)
    notice('')
    $('h3',content).focus({preventScroll:true})
    root.scrollIntoView({block:'start'})
  }
  function choose(input) {
    if(!preview||lease!==preview) return
    const folder=input===get('folder')
    get(folder?'file':'folder').value=''
    if(get('input-ok')) {
      get('input-ok').checked=false
      get('input').disabled=true
    }
    get('verify-ok').checked=false
    get('verify-ok').disabled=get('verify').disabled=true
    selection=null
    const chosen=get('chosen')
    try {
      selection=gridFiles(input.files,folder,preview.points)
      chosen.textContent=folder?`已选 16 份原件，忽略 ${selection.ignored} 个无关文件。仅发送指定子目录、输入与日志。`:
        '已选 1 份 ZIP。请确认其中只有本批 16 份原件。'
      get('verify-ok').disabled=false
      chosen.classList.remove('site-error')
    } catch(e) {
      chosen.textContent=e.message
      chosen.classList.add('site-error')
      input.value=''
    }
  }
  async function request(action) {
    if(op||!root.isConnected) return
    const preparing=action==='preview',verify=action==='verify',inputs=action==='inputs'
    const start=Date.now()
    if(!current()) return fail(mismatch)
    if(preparing) clear()
    else if(!lease||start>=until) return fail(expired)
    else if(inputs&&(!get('input-ok')?.checked||get('input').disabled)||
      verify&&(!selection||!get('verify-ok')?.checked)||action==='download'&&(!selection||!lease.receipt_sha256)) return
    const task=op=new AbortController()
    retry.hidden=true
    notice({preview:'正在核对原项目并准备 8 份输入…',inputs:'正在核对并打包输入…',
      verify:'正在本机核对 8 个目录中的输入、能量与力…',download:'正在本机复核原件并打包…'}[action])
    busy(true)
    try {
      const body=preparing?query:{...query,preview_id:lease.preview_id,consent:true}
      const upload=!preparing&&!inputs?await payload(selection,task.signal):null
      if(!live(task)) return
      if(upload) {
        if(!verify&&!matchesFiles(lease,upload.digests)) return fail('原件已变化，请重新预览并核对。')
        Object.assign(body,upload.body)
      }
      if(!current()) return fail(mismatch)
      if(!preparing&&Date.now()>=until) return fail(expired)
      if(preparing||verify) {
        // Read late replies solely to revoke their new tickets. A late
        // response must never restore a result or overwrite a newer pair.
        const v=await api(path+action,body)
        if(!live(task)) return revoke(v?.preview_id)
        if(!current()||v?.local!==undefined||!validGrid(v,original,preview)||verify&&(!matchesFiles(v,upload.digests)||Date.now()>=until)) {
          revoke(v?.preview_id)
          return fail(verify&&Date.now()>=until?expired:mismatch)
        }
        if(preparing) preview=v
        display(v,preparing?gridPlan(v):gridResult(v),start)
      } else {
        const file=filename[action],blob=await api(path+action,body,{attachment:file},task.signal)
        if(!live(task)) return
        const signature=new Uint8Array(await blob.slice(0,4).arrayBuffer())
        if(!live(task)) return
        if(Date.now()>=until) return fail(expired)
        if(!current()||signature.join(',')!=='80,75,3,4') return fail(mismatch)
        const url=URL.createObjectURL(blob)
        try {downloadPath(url,file)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        if(inputs) {
          get('inputs').innerHTML=`<b>已请求下载 8 份输入</b><p>核对目录后自行运行。可关闭窗口，之后用同一运行与 A、B 重新预览，再选择结果。</p>`
          get('guide').open=true
          notice('请按以下步骤运行并回传。')
        } else {
          lease=selection=null
          get('download').replaceWith('已请求下载。再次下载需重新核对。')
          notice('已重新核对回传原件并请求下载复核 ZIP。')
        }
        status.focus()
      }
    } catch(e) {
      if(!live(task)) return
      fail([403,409,413,422,429].includes(e.httpStatus)||!e.httpStatus&&e.message?.startsWith('所选文件')?
        e.message:'本机核对或下载未完成。请检查连接和原件，再重新预览。')
    } finally {
      if(live(task)) {
        op=null
        busy(false)
      }
    }
  }
  root.onchange=e=>{
    const el=e.target
    if(op||!preview||lease!==preview) return
    if(el===get('file')||el===get('folder')) choose(el)
    if(el===get('input-ok')) get('input').disabled=!el.checked
    if(el===get('verify-ok')) get('verify').disabled=!el.checked||!selection
  }
  root.onclick=e=>{
    const b=e.target.closest('button')
    if(!b||b.disabled) return
    e.stopPropagation()
    const action=b.dataset.act
    if(action==='sgBack') return back()
    if(action==='sgLocal'&&!op&&preview&&preview===lease) return switchMode(preview)
    if(action==='sgStop') return fail('已取消等待。原项目未改动，请重新预览。')
    const route={sgRetry:'preview',sgAgain:'preview',sgInputs:'inputs',sgVerify:'verify',sgDownload:'download'}[action]
    if(route) request(route)
  }
  return {start:()=>request('preview'),destroy:clear}
}
