// Only the loopback service reads ZIP members. The browser binds the reviewed
// response to the exact file, source text and plan for a single confirmation.
import { $, btn, esc, warnings } from './ui.js'
import { digest, sha } from './precision.js'
import { releaseRange, supportedFrom } from './releases.js'

// Preserve the public false/true flags for the original grid and k-point helpers.
const grid={kind:'grid',collection:'grid_runs',entry:'cg-entry',group:'四点',label:'',count:'四',minutes:20,
  first:'0.19.0',limit:48,title:'CP2K 网格敏感性',importLabel:'核验结果 ZIP'}
const sampling={kind:'kpoints',collection:'kpoint_runs',entry:'kg-entry',group:'三档',label:' k 点',count:'三',minutes:15,
  first:'0.27.0',limit:48,title:'CP2K k 点采样敏感性',importLabel:'核验 k 点 ZIP'}
const volume={kind:'volume',collection:'volume_runs',entry:'vg-entry',group:'七点',label:'体积扫描',count:'七',minutes:35,
  first:'0.36.0',limit:80,title:'CP2K 体积扫描',importLabel:'核验体积 ZIP'}
export const gridSpec=mode=>mode==='volume'?volume:mode===true?sampling:grid

const identifier=s=>typeof s==='string'&&/^[0-9a-f]{32}$/.test(s)
export function validOrigin(o,k=false) {
  const supported=supportedFrom(gridSpec(k).first)
  return o?.kind==='external'&&sha(o.archive_sha256)&&sha(o.source_sha256)&&identifier(o.run_id)&&
    supported.includes(o.run_version)&&supported.indexOf(o.archive_version)>=supported.indexOf(o.run_version)&&
    typeof o.created_at==='string'&&Number.isFinite(Date.parse(o.created_at))&&
    typeof o.cp2k_version==='string'&&o.cp2k_version.length<=24&&/^\d+(?:\.\d+)*$/.test(o.cp2k_version)
}
export function sameGridOrigin(a,b,k=false) {
  return a===undefined&&b===undefined||validOrigin(a,k)&&validOrigin(b,k)&&
    ['archive_sha256','archive_version','run_version','run_id','created_at','cp2k_version','source_sha256'].every(k=>a[k]===b[k])
}
export function originHTML(v,k=false) {
  const o=v.origin
  return `<div class="cg-origin">
    <strong>外部导入 · 一致性复核</strong>
    <div>原包 MolWeave ${esc(o.archive_version)} · 原机记录 ${esc(o.run_version)} · 日志 CP2K ${esc(o.cp2k_version)}</div>
    <details><summary>原批次与摘要 · SHA-256 ${esc(o.archive_sha256.slice(0,12))}…</summary>
      <p>原批次 ${esc(o.run_id)}<br>原机记录时间 ${esc(o.created_at)}</p>
      <p>原包 SHA-256<br><code>${esc(o.archive_sha256)}</code></p>
      <p>原包声明的结构文本 SHA-256<br><code>${esc(o.source_sha256)}</code></p>
    </details>
    ${v.source_sha256!==o.source_sha256?`<p class="cg-different">原结构文本摘要不同，已核对${gridSpec(k).count}份计算输入完全相同。</p>`:''}
    <p>按当前输入和外部日志重建数值，本次未启动 CP2K。复核无法证明外部机器实际运行或来源身份。</p>
  </div>`
}

export function gridFileError(files,mode=false) {
  const {limit}=gridSpec(mode)
  if(files?.length!==1||!files[0]||!/\.zip$/i.test(files[0].name)) return '请选择一个 .zip 原始结果包。'
  if(!Number.isSafeInteger(files[0].size)||files[0].size<=0) return 'ZIP 文件为空，请从原机重新导出成功批次。'
  if(files[0].size>limit*1024*1024) return `单个 ZIP 不能超过 ${limit} MiB。`
  return ''
}
function pickerHTML(p,kind,k) {
  const {first,label,group,limit}=gridSpec(k)
  const plan=p.plans.find(r=>r.id===p.selected_plan_id)
  return `<div class="stack">
    <div><h3>${esc(p.systems[0].name)} · ${esc(plan.method)}</h3>
      <p>请选择原机用 MolWeave ${releaseRange(first)} 导出的${label}${group}成功结果。${k===true?'实空间四点包请用「核验结果 ZIP」。':''}须与当前项目的晶胞、原子顺序、几何及方案一致。</p>
      <small>仅在本机核验，无需 CP2K。输入包、诊断包和派生复核包均不可导入。日志可能包含原机路径与环境信息。</small>
    </div>
    <div class="row wrap cg-picker">
      <label>原始结果 ZIP · 最多 ${limit} MiB
        <input type="file" id="${kind}-import-file" accept=".zip,application/zip" autocomplete="off">
      </label>
      ${btn(kind+'ImportPreview','核验并预览','eye','outline','disabled')}
    </div>
    <div id="${kind}-import-panel"></div>
  </div>`
}
const confirmation=(p,kind,k)=>`<div class="cg-consent">
  <small>保存到　${esc(p.name)} · 项目 ${esc(p.id.slice(0,8))}</small>
  <label class="check"><input type="checkbox" id="${kind}-import-consent" autocomplete="off">
    我已核对来源与${gridSpec(k).label}${gridSpec(k).group}数据，同意将这批外部结果单独保存到当前项目。</label>
  <div class="row wrap between"><small>本次预览 10 分钟内有效，关闭后须重新核验。</small>
    ${btn(kind+'ImportSave','保存外部记录','','primary','disabled')}</div>
</div>`
async function fileDigest(file) {
  try {
    const bytes=await crypto.subtle.digest('SHA-256',await file.arrayBuffer())
    return Array.from(new Uint8Array(bytes),n=>n.toString(16).padStart(2,'0')).join('')
  } catch {throw Error('无法读取所选 ZIP，请确认文件可用并重新选择。')}
}
async function upload(url,token,plan,file,ticket) {
  let response
  try {
    response=await fetch(url,{method:'POST',body:file,mode:'same-origin',credentials:'same-origin',
      redirect:'error',referrerPolicy:'same-origin',cache:'no-store',
      headers:{'Content-Type':'application/zip','X-Grid-Plan':plan,'X-MolWeave-Token':token,
        ...(ticket?{'X-Grid-Preview':ticket,'X-Grid-Consent':'true'}:{})}})
  } catch {throw Error('未收到本机服务回执，请检查服务和原包是否可用。')}
  const data=await response.json().catch(()=>null)
  if(!response.ok||!data) {
    const error=Error(data?.error||`未收到有效的核验结果（HTTP ${response.status}）。`)
    error.refused=[403,409,413,422].includes(response.status)
    throw error
  }
  return data
}

export function gridImporter({state,api,endpoint,busy,show,current,active,load,toast,gridPlan,validate,reviewHTML},k=false) {
  const {kind,collection,entry,count,label,group}=gridSpec(k)
  const consentId='#'+kind+'-import-consent'
  function reset(c,message) {
    c.serial++
    clearTimeout(c.timer)
    c.view=null
    c.preview.disabled=Boolean(gridFileError(c.input.files,k))
    c.panel.innerHTML=message?`<div role="alert" tabindex="-1">${warnings([message])}</div>`:''
  }
  function open(button) {
    const p=state.project
    if(state.step!==2||!gridPlan(p)||!p.systems?.[0]) return
    const c=show('核验外部'+label+group+'结果',pickerHTML(p,kind,k),{trigger:button,serial:0})
    c.input=$('#'+kind+'-import-file',c.root)
    c.preview=$('[data-act='+kind+'ImportPreview]',c.root)
    c.panel=$('#'+kind+'-import-panel',c.root)
    c.input.onchange=()=>{
      if(current(c)) reset(c,gridFileError(c.input.files,k))
    }
    c.input.focus()
  }
  function review(c,file,v) {
    c.view={file,v}
    c.panel.innerHTML=`<div class="stack">${reviewHTML(v,c.p.structures[0],k)}${confirmation(c.p,kind,k)}</div>`
    const consent=$(consentId,c.panel),save=$('[data-act='+kind+'ImportSave]',c.panel)
    consent.checked=false
    consent.onchange=()=>{save.disabled=!(current(c)&&c.view?.v===v&&consent.checked)}
    c.timer=setTimeout(()=>{
      if(current(c)&&c.view?.v===v) reset(c,'本次预览已过期，请重新核验。')
    },600000)
  }
  function submit(button) {
    const c=active(),save=button.dataset.act===kind+'ImportSave'
    if(!current(c)||!c.input||button.disabled||!c.root.contains(button)) return
    const file=c.input.files[0],problem=gridFileError(c.input.files,k),v=c.view?.v
    if(problem) return reset(c,problem)
    if(save&&(!v||file!==c.view.file||!$(consentId,c.panel)?.checked))
      return reset(c,'文件或确认状态已变化，请重新核验。')
    const url=endpoint('/cp2k/'+kind+'/import/'+(save?'save':'preview'))
    // Consume the visible confirmation before any asynchronous work, even on error.
    reset(c)
    const serial=c.serial,live=()=>current(c)&&c.serial===serial&&file===c.input.files[0]
    let saved,submitted=false
    return busy(save?'正在重新核验原包并保存独立记录…':'正在本机核验'+count+'份输入、日志和对照数据…',async()=>{
      try {
        const [archive,source]=await Promise.all([fileDigest(file),digest(c.p.systems[0].text)])
        if(!live()) return
        if(save&&(v.origin.archive_sha256!==archive||source!==v.source_sha256))
          throw Error('文件或当前结构已变化，请重新核验。')
        submitted=true
        const data=await upload(url,state.boot.token,c.plan_id,file,save?v.preview_id:null)
        if(!live()) return
        if(!save) {
          if(data.source_sha256!==source||!validate(c.p,data,archive,k))
            throw Error('未能核对原包摘要、当前结构、方案或'+group+'数据。')
          review(c,file,data)
          return
        }
        const id=data.run_id
        if(!identifier(id)||id===v.origin.run_id||data.plan_id!==c.plan_id||!sameGridOrigin(v.origin,data.origin,k)||
          c.p[collection]?.some(r=>r.id===id)) throw Error('无法核对新记录回执。')
        const p=await api(endpoint())
        if(!live()) return
        const rows=p[collection]?.filter(r=>r.id===id)
        if(p.id!==c.p.id||p.selected_plan_id!==c.plan_id||rows?.length!==1||rows[0].plan_id!==c.plan_id||
          rows[0].status!=='success'||!sameGridOrigin(v.origin,rows[0].origin,k)) throw Error('无法核对本机项目中的新记录。')
        load(p,2,true,true)
        saved=$(`.${entry} [data-${kind}-id="${id}"]`)
        toast('已单独保存外部记录，可点「复核'+label+'批次」查看并下载。')
      } catch(error) {
        if(!live()) return
        const hint=save&&submitted&&!error.refused?'保存状态待核对。请先重新打开项目查看批次，避免重复保存。':
          save?'请重新预览并核对当前项目。':error.refused?'':'请核对当前结构和方案后重新预览。'
        reset(c,error.message+' '+hint)
      }
    }).finally(()=>{
      if(saved?.isConnected) {
        saved.focus({preventScroll:true})
        saved.scrollIntoView({block:'center'})
      } else if(current(c)) {
        const target=$('[tabindex="-1"]',c.panel)||c.input
        target.focus({preventScroll:true})
        target.scrollIntoView({block:'nearest'})
      }
    })
  }
  return {[kind+'Import']:open,[kind+'ImportPreview']:submit,[kind+'ImportSave']:submit}
}
