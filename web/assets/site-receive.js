// A second, independent consent inside the report checker. No project state,
// solver, archive viewer or file names are needed to recheck either route.
import {$,esc,icon,option} from './ui.js'
import {sha} from './precision.js'
import {supportedFrom} from './releases.js'
import {siteChoices,siteSelection,swapSites,validSiteData,siteResult} from './site-energy.js'

const reports=supportedFrom('0.91.0'),packages=supportedFrom('0.94.0')
const supported=['cp2k-pbe','cp2k-pbe-d3']
const invalid='未能将本次复核与所选原件、体系或顺序对应。请核对两份附件，重新确认。'
const expired='本次复核已过期。请重新确认，按原件再核对一次。'
export const plain=s=>typeof s==='string'&&s.length<=2048&&!/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(s)
const validRun=s=>typeof s==='string'&&/^[0-9a-f]{12}$/.test(s)
export const validTime=n=>Number.isSafeInteger(n)&&n>0&&n<=600
const matched=(v,item)=>v&&v.bytes===item.bytes&&sha(v.sha256)&&v.sha256===item.sha256&&
  v.compared===Boolean(item.expected)&&(!item.expected||v.sha256===item.expected)
export class CheckError extends Error {}
const assert=ok=>{if(!ok) throw new CheckError(invalid)}
const fields=['source','structure','input','output','result']
const suffix={poscar:'vasp',cif:'cif',xyz:'xyz'}

export function candidates(report) {
  if(!reports.includes(report.report_version)||!supported.includes(report.plan.id)||
    !Array.isArray(report.site_runs)) return []
  const ids=new Set()
  for(const r of report.site_runs) {
    if(!validRun(r?.run_id)||ids.has(r.run_id)||r.plan_id!==report.plan.id||
      !Array.isArray(r.systems)||r.systems.length<2||r.systems.length>8||
      !r.systems.every((s,i)=>/^s[1-8]$/.test(s?.system_id)&&(!i||s.system_id>r.systems[i-1].system_id)&&
        report.systems.some(t=>t.id===s.system_id&&t.periodic&&t.atoms===s.atom_count))) return []
    ids.add(r.run_id)
  }
  return report.site_runs
}

export function receiveEntry(report) {
  if(!candidates(report).length) return supported.includes(report.plan.id)?
    '<small class="site-next">没有可选的同批位点记录。请索取 0.91.0 起包含至少两份同批本机 CP2K 成功单点和完整原件的报告。</small>':''
  return `<div class="row between wrap" id="sr-launch">
    <div><b>已找到同批 CP2K 单点</b><small>复核位点可用本报告或另附的位点包。比较 PBE 与 PBE-D3 需要两份完整报告。</small></div>
    <button class="outline" type="button" id="sr-open">${icon('layers',16)}复核位点能量</button>
    <button class="outline" type="button" id="sm-open">${icon('swap',16)}比较两种方法</button>
  </div>`
}

export function packageError(files) {
  if(files?.length!==1||!Number.isSafeInteger(files[0]?.size)||files[0].size<=0)
    return '请选择一份非空的位点对照 ZIP。'
  return files[0].size>2*1024*1024?'位点对照包上限为 2 MiB。请确认第二份附件来自「位点能量对照」，无需再次选择完整报告。':''
}

// Every displayed location must also be in the separately checked inventory.
// Reject trick paths, duplicate roles, reversed manual selections and old replies.
export function validateReceived(v,report,q) {
  const paired=q.site!==null
  assert(v&&v.version===report.version&&v.mode===(paired?'paired':'manual')&&validTime(v.expires_in)&&
    q.consent===true)
  if(paired) assert(q.selection===null&&matched(v.site,q.site)&&packages.includes(v.site.version)&&
    (v.site.commit===null||typeof v.site.commit==='string'&&/^[a-f0-9]{40}$/.test(v.site.commit)))
  else assert(v.site===null&&q.selection?.run_id===v.result?.run_id&&Array.isArray(q.selection?.systems))
  assert(Array.isArray(v.notes)&&v.notes.every(plain))
  validateReplay(v,report,q.report,q.selection)
  assert(typeof v.receipt==='string'&&v.receipt.length<=65536&&v.receipt.includes(report.sha256)&&
    (!paired||v.receipt.includes(v.site.sha256)))
  return v
}

// Cross-check the role sequence and all original parts against exactly one
// independently inspected report, also when comparing different methods.
export function validateReplay(v,report,scope,selection) {
  assert(matched(v.report,scope)&&v.report.version===report.report_version&&
    v.report.compared===report.compared&&scope.sha256===report.sha256&&scope.bytes===report.bytes&&
    (!selection||selection.run_id===v.result?.run_id))
  const d=v.result,run=candidates(report).find(r=>r.run_id===d?.run_id)
  assert(run&&run.plan_id===d.plan_id&&validSiteData(d)&&sha(d.registration_sha256)&&Array.isArray(v.locations)&&
    v.locations.length===d.records.length&&new Set(d.records.map(r=>r.system_id)).size===d.records.length&&
    [d.version,d.project_version,d.method,d.basis,d.controls.algorithm,d.controls.qs].every(s=>plain(s)&&s)&&
    d.warnings.every(plain))
  if(selection) assert(selection.systems.length===d.records.length)
  const inventory=new Map(report.files.map(f=>[f.path,f.sha256]))
  for(const [i,r] of d.records.entries()) {
    const id=r.system_id,item=v.locations[i],stem=`${id}-${run.plan_id}`,output=`results/${run.run_id}/output/${stem}`
    assert(item?.system_id===id&&(!selection||id===selection.systems[i])&&
      run.systems.some(s=>s.system_id===id&&s.atom_count===r.atom_count)&&
      report.systems.some(s=>s.id===id&&s.format===r.source_format)&&Object.hasOwn(suffix,r.source_format)&&
      r.elements&&Object.entries(r.elements).every(([e,n])=>/^[A-Z][a-z]?$/.test(e)&&Number.isSafeInteger(n)&&n>0)&&
      Object.values(r.elements).reduce((a,b)=>a+b,0)===r.atom_count&&
      item.input===`inputs/cp2k/${stem}.inp`&&item.output===output+'.out'&&item.result===output+'-result.json'&&
      item.source===`source/${id}.${suffix[r.source_format]}`&&item.structure===`structures/${id}/${id}.xyz`&&
      fields.every(key=>inventory.get(item[key])===r[key+'_sha256']))
  }
}

export const stamp=item=>item.compared?'独立摘要一致':'未提供独立摘要'
function reading(v) {
  return `<div class="report-verdict">
    <h3 id="sr-verdict" tabindex="-1">${v.site?'位点包与报告原件重算一致':'已按报告原件重算 · 自选体系'}</h3>
    <small>完整报告 ${v.report.version} · ${stamp(v.report)}${v.site?`　位点包 ${v.site.version} · ${stamp(v.site)}`:''}</small>
    <small>${v.site?'按位点包中的角色和顺序核对':'本次未核对位点包'}。仅核对文件与数值的一致性，不证明作者、运行真伪或科学结论。</small>
    ${v.site?.version==='0.94.0'?'<small>0.94 位点包没有项目登记摘要。按运行、体系与原件交叉核对，不能单独证明项目身份。</small>':''}
    <details id="sr-stamps"><summary>${v.site?'两份附件':'完整报告'} · 摘要与核验范围</summary>
      <small>完整报告 ${v.report.version} · ${stamp(v.report)}</small><code>${v.report.sha256}</code>
      ${v.site?`<small>位点包 ${v.site.version} · ${stamp(v.site)}</small><code>${v.site.sha256}</code>
      <small>位点包自报提交号 · ${v.site.commit||'未提供'}。版本与提交号均非身份认证。</small>`:''}
      <small>本次重算的运行登记摘要</small><code>${v.result.registration_sha256}</code>
      ${v.notes.map(t=>`<small>${esc(t)}</small>`).join('')}
    </details>
  </div>
  ${siteResult(null,v.result,v.locations)}
  <div class="report-receipt">
    <small>仅含本次核数、来源摘要与范围，不带坐标或日志原文。换包、离开或 ${v.expires_in} 秒后需重新核对。</small>
    <button id="sr-save" class="primary" type="button">${icon('download',16)}下载位点复核回执 .txt</button>
    <small id="sr-saved" role="status"></small>
  </div>`
}

function layout(report,runs) {
  return `<div class="row between wrap"><h3>复核位点能量</h3>
      <button type="button" class="text" id="sr-back">返回报告</button></div>
    <small>完整报告 ${report.report_version} · ${esc(report.plan.method)} · SHA-256 ${report.sha256.slice(0,12)}… · ${stamp(report)}</small>
    <div class="row wrap" id="sr-switch" role="group" aria-label="复核方式">
      <button type="button" class="outline" id="sr-paired" aria-pressed="true">核对两份附件</button>
      <button type="button" class="outline" id="sr-manual" aria-pressed="false">只用报告自选</button>
    </div>
    <div id="sr-files">
      <p id="sr-hint">再选发件人从「位点能量对照」下载的 ZIP（0.94.0 至 0.107.0）。系统会从完整报告的计算原件重新核数。</p>
      <div class="row wrap report-pick">
        <label class="outline">${icon('archive',16)}<span id="sr-label">选择位点包</span>
          <input type="file" id="sr-zip" accept=".zip,application/zip" autocomplete="off" aria-describedby="sr-file"></label>
        <span id="sr-file">1 份 · 最多 2 MiB</span>
        <button type="button" id="sr-edit" class="text" hidden>改位点包摘要</button>
        <button type="button" id="sr-clear" class="text" hidden>清除位点包</button>
      </div>
      <div id="sr-hash">
        <label for="sr-expected">另行收到的位点包 SHA-256（可选）</label>
        <input id="sr-expected" autocomplete="off" spellcheck="false" autocapitalize="off" placeholder="64 位十六进制字符" aria-describedby="sr-help">
        <small id="sr-help"></small>
      </div>
    </div>
    <div id="sr-choose" hidden>
      <p>没有第二份附件？从报告中选一次运行，按原体系编号确定 A、B。只重算每胞 B − A 和所选参照，不核对他人发来的对照结果。</p>
      <div class="site-fields">
        <label>报告内运行<select id="sr-run">${runs.map(r=>option(r.run_id,`#${r.run_id} · ${r.systems.length} 份`,'')).join('')}</select></label>
        <label>对照范围<select id="site-mode"></select></label>
      </div>
      <div class="site-fields" id="site-choices"></div><small id="site-help"></small>
      <button type="button" id="sr-swap" class="outline">${icon('swap',16)}交换 A / B</button>
    </div>
    <div class="report-confirm" id="sr-confirm">
      <label class="check"><input id="sr-consent" type="checkbox" autocomplete="off"><span id="sr-action"></span></label>
      <small>仅当前本机回环服务在内存中处理。不导入项目，不执行包内文件，不调用求解器，不外发。</small>
      <button type="button" id="sr-check" class="primary" disabled>按原件复核</button>
      <button type="button" id="sr-cancel" class="outline" hidden>取消等待</button>
    </div>
    <div id="sr-status" role="status"></div><div id="sr-error" role="alert" tabindex="-1"></div>
    <div id="sr-output"></div>`
}

async function post(token,action,body,preview,signal,kind) {
  const binary=action==='check'
  const headers={'X-MolWeave-Token':token,'Content-Type':binary?'application/octet-stream':'application/json'}
  if(binary) {
    headers['X-MolWeave-Check']=kind
    headers['X-MolWeave-Preview']=preview
  }
  const response=await fetch('/api/report/site/'+action,{method:'POST',signal,headers,body:binary?body:JSON.stringify(body),
    mode:'same-origin',credentials:'same-origin',redirect:'error',cache:'no-store',referrerPolicy:'same-origin'})
  const value=await response.json().catch(()=>null)
  if(!response.ok) {
    const error=value?.error
    throw new CheckError(error&&plain(error)&&error.length<=512&&[400,403,409,411,413,415,422,429].includes(response.status)?
      error:`本机未能完成复核（HTTP ${response.status}）。请核对原件与服务状态后再试。`)
  }
  return value
}

// Same one-use gate for a site packet, one report or two complete reports.
// Let a late prepare resolve so we can revoke it without sending any bytes.
export async function replaySites(token,scope,files,signal,current,status,validate) {
  let ticket
  const start=Date.now()
  try {
    const prepared=await post(token,'prepare',scope)
    assert(typeof prepared?.preview_id==='string'&&/^[\w-]{32}$/.test(prepared.preview_id))
    ticket=prepared.preview_id
    if(!current()) return
    if(!validTime(prepared.expires_in)||Date.now()>=start+prepared.expires_in*1000) throw new CheckError(expired)
    status.textContent='正在重读原始输入、能量与力表，核对同批次和参照…'
    const v=await post(token,'check',new Blob(files),ticket,signal,scope.reports?'methods':'site')
    ticket=null
    if(!current()) return
    validate(v)
    const until=start+Math.min(prepared.expires_in,v.expires_in)*1000
    if(Date.now()>=until) throw new CheckError(expired)
    return {v,until}
  } finally {
    if(ticket) post(token,'revoke',{preview_id:ticket}).catch(()=>{})
  }
}

export function siteReceiver({root,report,file,token,hashFile,downloadPath,back}) {
  const runs=candidates(report)
  root.innerHTML=layout(report,runs)
  const get=id=>$('#sr-'+id,root)
  const picker=get('zip'),expected=get('expected'),consent=get('consent'),run=get('run')
  const output=get('output'),status=get('status'),error=get('error')
  let paired=true,site=null,op=null,view=null,binding=null,timer,until
  const independent=()=>expected.value.trim().toLowerCase()
  const selection=()=>paired?null:{run_id:run.value,systems:siteSelection(root)}
  const same=s=>JSON.stringify(s)===JSON.stringify(selection())
  const selected=()=>runs.find(r=>r.run_id===run.value).systems
  const focus=node=>{node.focus({preventScroll:true});node.scrollIntoView({block:'nearest'})}
  function controls() {
    const bad=independent()&&!sha(independent()),busy=!!op
    get('paired').setAttribute('aria-pressed',String(paired))
    get('manual').setAttribute('aria-pressed',String(!paired))
    get('files').hidden=!paired
    get('choose').hidden=paired
    get('hash').hidden=get('hint').hidden=get('confirm').hidden=!!view
    get('label').textContent=site?'换位点包':'选择位点包'
    get('clear').hidden=!site&&!expected.value
    get('edit').hidden=!view
    get('file').textContent=site?`已选 · ${site.size.toLocaleString('zh-CN')} B`:'1 份 · 最多 2 MiB'
    get('action').textContent=paired?'我有权使用这两份附件，同意将完整报告再次连同位点包提交给本机服务核对。':
      '我有权使用此报告，同意再次将它提交给本机服务，按所选顺序核算。'
    get('help').textContent=bad?'请输入 64 位十六进制摘要，只含数字及 A–F。':'留空仅查文件与数值的一致性。'
    expected.setAttribute('aria-invalid',String(!!bad))
    const ids=selection()?.systems
    const duplicate=ids&&new Set(ids).size!==ids.length
    if(duplicate) error.textContent='每个位置需选不同体系，请调整重复项。'
    consent.disabled=busy||!!view||(paired?!site||!!bad:duplicate)
    get('check').disabled=consent.disabled||!consent.checked
    get('check').hidden=busy
    get('cancel').hidden=!busy
    get('check').textContent=paired?'复核两份附件':'按所选体系重算'
  }
  function clear(remove=false) {
    clearTimeout(timer)
    op?.abort()
    op=view=binding=null
    until=0
    output.replaceChildren()
    consent.checked=false
    error.textContent=status.textContent=''
    if(remove) {
      site=null
      picker.value=expected.value=''
    }
  }
  function reset(message='',remove=false) {
    clear(remove)
    status.textContent=message
    controls()
  }
  function fail(message) {
    clear()
    error.textContent=message
    controls()
    focus(error)
  }
  function choose() {
    const next=picker.files[0],problem=packageError(picker.files)
    const prior=site?'':expected.value
    clear(true)
    if(problem) return fail(problem)
    site=next
    expected.value=prior
    controls()
  }
  function switchTo(useFiles) {
    if(paired===useFiles) return
    clear(true)
    paired=useFiles
    if(!paired) {
      run.selectedIndex=0
      siteChoices(root,selected())
    }
    controls()
    focus(paired?picker:run)
  }
  async function verify() {
    if(op||view||!consent.checked||consent.disabled||get('check').disabled) return
    const operation=op=new AbortController(),second=site,s=selection(),provided=independent()
    const live=()=>op===operation&&root.isConnected
    const current=()=>live()&&second===site&&same(s)&&provided===independent()&&consent.checked
    controls()
    error.textContent=''
    status.textContent=paired?'正在核对位点包摘要…':'正在准备本次复核…'
    get('cancel').focus({preventScroll:true})
    try {
      // Archive bytes follow only after the service has accepted this exact scope.
      const hash=second?await hashFile(second,operation.signal):null
      if(!current()) return
      const q={consent:true,report:{bytes:file.size,sha256:report.sha256,expected:report.compared?report.sha256:null},
        site:second?{bytes:second.size,sha256:hash,expected:provided||null}:null,selection:s}
      const reply=await replaySites(token,q,second?[file,second]:[file],operation.signal,current,status,
        v=>validateReceived(v,report,q))
      if(!current()) return
      const {v}=reply
      until=reply.until
      output.innerHTML=reading(v)
      binding={second,s,provided}
      view=v
      op=null
      consent.checked=false
      status.textContent=''
      controls()
      timer=setTimeout(()=>{if(view===v) fail(expired)},until-Date.now())
      get('verdict').focus({preventScroll:true})
      get('verdict').parentElement.scrollIntoView({block:'start'})
    } catch(e) {
      if(live()) fail(!(e instanceof CheckError)?'未能读取原件或连接本机服务。请重新选择文件并核对。':e.message)
    } finally {
      if(live()) fail(invalid)
    }
  }
  function save() {
    if(!view||Date.now()>=until) return fail(expired)
    if(binding.second!==site||binding.provided!==independent()||!same(binding.s)) return fail(invalid)
    let url
    try {
      url=URL.createObjectURL(new Blob([view.receipt],{type:'text/plain;charset=utf-8'}))
      downloadPath(url,'MolWeave-site-check.txt')
      get('saved').textContent='已请求下载位点复核回执。'
    } catch {get('saved').textContent='请检查浏览器下载设置后重试。'}
    finally {if(url) setTimeout(()=>URL.revokeObjectURL(url),30000)}
  }
  picker.oncancel=()=>reset('已取消选择，位点包和先前读数已清除。',true)
  root.oninput=e=>{
    e.stopPropagation()
    if(e.target===expected) reset()
  }
  root.onchange=e=>{
    e.stopPropagation()
    if(e.target===picker) choose()
    else if(e.target===consent) controls()
    else if(e.target.matches('select')) {
      siteChoices(root,e.target===run?selected():null)
      reset(view||op?'选择已变，先前读数已清除。':'')
    }
  }
  root.onclick=e=>{
    e.stopPropagation()
    const b=e.target.closest('button')
    if(!b||b.disabled) return
    switch(b.id) {
      case 'sr-back':return back()
      case 'sr-paired':return switchTo(true)
      case 'sr-manual':return switchTo(false)
      case 'sr-edit':reset();return focus(expected)
      case 'sr-clear':reset('已清除本次位点包与读数。',true);return focus(picker)
      case 'sr-swap':swapSites(root);siteChoices(root);reset('已交换两侧，请核对顺序并重新确认。');return
      case 'sr-cancel':reset('已取消等待。若文件已提交，本机可能仍在核对，迟到的响应将被丢弃。');return focus(consent)
      case 'sr-check':return verify()
      case 'sr-save':return save()
    }
  }
  controls()
  focus(picker)
  return ()=>{
    clear(true)
    root.onclick=root.oninput=root.onchange=picker.oncancel=null
    root.replaceChildren()
  }
}
