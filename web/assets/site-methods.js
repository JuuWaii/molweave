// Compare within-method B−A values only. The service replays both reports;
// keep upload order for authorization, but always show PBE then PBE-D3.
import {$,esc,icon,option} from './ui.js'
import {sha} from './precision.js'
import {fields,roles,siteEvidence,measures,triple} from './site-energy.js'
import {candidates,CheckError,plain,replaySites,stamp,validateReplay,validTime} from './site-receive.js'

const plans=['cp2k-pbe','cp2k-pbe-d3'],names=['PBE','PBE-D3'],keys=['pbe','d3']
const max=256*1024*1024
const invalid='本次响应与所选原件、方法或角色不一致。请核对报告并重新确认。'
const expired='比较已过期，请核对当前报告和角色后重新确认。'
const limit='两份完整报告压缩后合计不能超过 256 MiB。请核对上传范围，勿自行删改包内文件。'
const assert=ok=>{if(!ok) throw new CheckError(invalid)}
const caption=(r,i)=>`第 ${i} 份 · ${names[plans.indexOf(r.plan.id)]} · ${esc(r.report_version)} · SHA-256 ${r.sha256.slice(0,12)}… · ${stamp(r)}`
const indices=r=>plans.map(id=>r.findIndex(x=>x.plan.id===id))

export function pairIssue(first,next) {
  if(first.bytes+next.bytes>max) return limit
  if(!candidates(next).length) return '第二份报告需含 0.91.0 起同批至少两份成功的 CP2K PBE 或 PBE-D3 单点原件。请另选完整报告。'
  if(first.sha256===next.sha256||first.plan.id===next.plan.id)
    return `两份报告方法相同。请把第二份换成相同构型的 ${names[1-plans.indexOf(first.plan.id)]} 完整报告。`
  return ''
}

// role choices are indexed by method, never inferred from a system name
export function methodScope(reports,choices) {
  if(reports.length!==2||pairIssue(...reports)||![2,3,5].includes(choices[0]?.systems?.length)) return
  const chosen=[]
  for(const r of reports) {
    const plan_id=r.plan.id,c=choices[plans.indexOf(plan_id)]
    const run=candidates(r).find(x=>x.run_id===c?.run_id)
    if(!run||!Array.isArray(c.systems)||c.systems.length!==choices[0].systems.length||
      new Set(c.systems).size!==c.systems.length||c.systems.some(id=>!run.systems.some(s=>s.system_id===id))) return
    chosen.push({bytes:r.bytes,sha256:r.sha256,expected:r.compared?r.sha256:null,
      plan_id,run_id:c.run_id,systems:c.systems.slice()})
  }
  return {consent:true,reports:chosen}
}

// The service writes these controlled CSV columns without quotes. Reconcile
// every derived value with its exact text copy and units before showing it.
// Never compute differences from JavaScript floats or read a CSV from the user.
function matchTable(v) {
  const rows=v.csv.slice(1).split(/\r?\n/)
  const check=(method,label,value)=>{
    const prefix=`${method},${label},${value.exact_eh},Eh ${value.exact_eh},`
    const matches=rows.filter(line=>line.startsWith(prefix))
    assert(matches.length===1&&v.receipt.includes(value.exact_eh+' Eh'))
    const [ev,kj]=matches[0].slice(prefix.length).split(',')
    assert(ev&&kj&&Number(ev)===value.ev&&Number(kj)===value.kj_mol)
  }
  for(const result of [v.change,...v.reports.map(r=>r.result)]) {
    const method=result===v.change?'PBE-D3 − PBE':result.method
    check(method,'B − A',result.delta)
    const f=result.frozen
    if(f) {
      check(method,'A − S − A′',f.a)
      check(method,'B − S − B′',f.b)
      check(method,'B′ − A′',f.guest_delta)
      check(method,'冻结片段差',f.delta)
    }
  }
}

export function validateMethods(v,reports,scope) {
  assert(scope?.consent===true&&scope.reports.length===2&&reports.length===2&&
    v?.version===reports[0].version&&v.mode==='methods'&&validTime(v.expires_in)&&
    Array.isArray(v.reports)&&v.reports.length===2&&Array.isArray(v.notes)&&v.notes.every(plain)&&
    typeof v.receipt==='string'&&v.receipt.length<=131072&&typeof v.csv==='string'&&
    v.csv.startsWith('\uFEFF')&&v.csv.length<=524288)
  for(const [i,id] of indices(reports).entries()) {
    const item=v.reports[i],q=scope.reports[id]
    assert(id>=0&&item?.index===id+1&&q.plan_id===plans[i]&&item.result?.plan_id===plans[i]&&
      item.result.method===names[i]&&v.receipt.includes(q.sha256)&&v.csv.includes(q.sha256))
    validateReplay(item,reports[id],q,q)
  }
  const [pbe,d3]=v.reports.map(x=>x.result)
  const f=v.change?.frozen
  assert(pbe.records.length===d3.records.length&&triple(v.change?.delta)&&
    (pbe.frozen?[f?.delta,f?.guest_delta,f?.a,f?.b].every(triple):f===null))
  matchTable(v)
  return v
}

function evidence(item) {
  const {result:d,report:r,locations}=item
  return `<details class="sm-evidence"><summary>${esc(d.method)} · 第 ${item.index} 份 · 单点读数与原件</summary>
    <small>完整报告 ${r.version} · ${stamp(r)} · SHA-256</small><code>${r.sha256}</code>
    <small>登记摘要</small><code>${d.registration_sha256}</code>
    <div class="site-summary">${siteEvidence(null,d,locations)}</div>
  </details>`
}
export function methodReading(v) {
  const [pbe,d3]=v.reports.map(x=>x.result)
  const group=[pbe,d3,v.change],headers=['PBE','PBE-D3','变化 · PBE-D3 − PBE']
  const row=(key,title,formula)=>`<div role="row" data-sm-row="${key}">
    <div role="rowheader"><b>${title}</b><small>${formula}</small></div>
    ${group.map((r,i)=>`<div role="cell"><span class="sm-mini" aria-hidden="true">${i===2?'变化':headers[i]}</span>${measures(key==='cell'?r.delta:r.frozen[key])}</div>`).join('')}</div>`
  const formula=d=>`${esc(d.method)} · ${d.records[1].system_id} − ${d.records[0].system_id}`
  const trend=t=>t.eh>0?'增大':t.eh<0?'减小':'在打印精度下无变化'
  const change=trend(v.change.delta)+(pbe.frozen?' · 冻结片段差'+trend(v.change.frozen.delta):'')
  const head=`<div role="row" class="sm-head"><div role="columnheader">每计算胞</div>${headers.map(h=>`<div role="columnheader">${h}</div>`).join('')}</div>`
  return `<div class="report-verdict">
    <div class="row between wrap"><h3 id="sm-verdict" tabindex="-1">整胞 B − A ${change}</h3>
      <button type="button" id="sm-adjust" class="text">调整角色</button></div>
    <p>${formula(pbe)}　${formula(d3)}</p>
    <small>各方法内先算 B − A，再以 PBE-D3 减 PBE。变化列为正表示差值增大，为负表示减小。请另查网格或 k 点变化是否也能造成相近的差异。</small>
  </div>
  <div class="sm-table" role="table" aria-label="同一角色下的位点差及其变化">
    ${head}
    ${row('cell','整胞差','E(B) − E(A)')}
    ${pbe.frozen?row('guest_delta','客体差','E(B′) − E(A′)')+row('delta','冻结片段差','整胞差 − 客体差'):''}
  </div>
  <small>原日志按打印值相减后再换算。Eh、eV 按每胞计，kJ/mol 按每摩尔计算胞计。${pbe.frozen?
    '已核共有基底和原位客体。冻结参照取同盒单点，包含周期镜像效应。':pbe.substrate?
    '已核共有基底，未扣客体能量。':'只对照整胞，未核对共有基底。'}</small>
  <p>这是所选固定几何和计算设置下的变化。不能据此评定方法精度、位点稳定性或自由能。未消除 BSSE，客体也不能当作孤立气相参照。</p>
  <div class="report-receipt">
    <small>含原件摘要、报告内位置与读数。换包、改选、返回或最长 ${v.expires_in} 秒后需重新比较。</small>
    <div class="row wrap"><button id="sm-csv" class="primary" type="button">${icon('download',16)}下载复核表 CSV</button>
      <button id="sm-txt" class="outline" type="button">下载回执 TXT</button></div>
    <small id="sm-saved" role="status"></small>
  </div>
  ${pbe.frozen?`<details><summary>逐侧冻结参照 · 整胞 − 基底 − 同盒客体</summary>
    <div class="sm-table" role="table" aria-label="逐侧冻结参照">
      ${head}
      ${row('a','A 侧','E(A) − E(S) − E(A′)')+row('b','B 侧','E(B) − E(S) − E(B′)')}
    </div></details>`:''}
  ${v.reports.map(evidence).join('')}
  <details><summary>核对范围与限制</summary>${v.notes.map(t=>`<small>${esc(t)}</small>`).join('')}</details>`
}

function layout(report) {
  const need=names[1-plans.indexOf(report.plan.id)]
  return `<div class="row between wrap"><h3>比较两种方法</h3>
      <button id="sm-back" type="button" class="text">返回报告</button></div>
    <small>${caption(report,1)}</small>
    <div class="row wrap report-pick">
      <label class="outline">${icon('archive',16)}<span id="sm-label">选择第二份报告</span>
        <input id="sm-zip" type="file" accept=".zip,application/zip" autocomplete="off" aria-describedby="sm-file"></label>
      <span id="sm-file" role="status"></span>
      <button id="sm-edit" type="button" class="text" hidden>改第二份摘要</button>
      <button id="sm-clear" type="button" class="text" hidden>清除第二份</button>
    </div>
    <div id="sm-setup">
      <p>另选一份 <b>${need} 完整报告</b>，比较同一构型加入 D3 后位点差 B − A 的变化。无需位点对照包。</p>
      <small>两份 ZIP 合计最多 256 MiB。限 0.91.0 起的同条件单点，需逐角色核对原位几何。只在本机内存核数，不导入项目、不重跑 CP2K、不外发。</small>
      <label for="sm-expected">另行收到的第二份 SHA-256（可选）</label>
      <input id="sm-expected" autocomplete="off" autocapitalize="off" spellcheck="false" aria-describedby="sm-hint" placeholder="64 位十六进制字符">
      <small id="sm-hint"></small>
      <div class="report-confirm">
        <label class="check"><input id="sm-permit" type="checkbox" disabled autocomplete="off">我有权使用第二份报告，同意交给本机服务核对清单和可选运行。</label>
        <button id="sm-inspect" class="primary" type="button" disabled>核对第二份报告</button>
      </div>
    </div>
    <div id="sm-pick" hidden>
      <div class="row between wrap"><h3 id="sm-title" tabindex="-1">对应两份报告里的同一构型</h3>
        <button id="sm-swap" type="button" class="outline">${icon('swap',16)}两边一起交换 A / B</button></div>
      <small>逐行核实对应关系。两边的体系号可不同，同号也要核对坐标。默认按各自原序列出。</small>
      <div id="sm-grid"></div>
      <small id="sm-help"></small>
      <details><summary>什么条件下可以比较？</summary>
        <small>按 CP2K 输入的 12 位小数 Å 核对每个角色的晶胞、元素和原位坐标。同元素允许行序不同，不做平移、周期折回或近似对齐。两侧还要核对电荷、自旋、基组、势、CP2K 版本、网格、边界、k 点和其他关键设置。</small>
        <small>只比较各自方法内的 B − A。原件不能证明数据文件版本、编译环境或收敛精度相同，清单一致也不能认证来源。</small>
      </details>
      <div id="sm-confirm" class="report-confirm">
        <label class="check"><input id="sm-consent" type="checkbox" disabled autocomplete="off">我已核对两边的角色，同意将两份完整报告再次交给本机服务，仅核算本次选择。</label>
        <button id="sm-check" type="button" class="primary" disabled>按两份原件比较</button>
      </div>
    </div>
    <button id="sm-cancel" type="button" class="outline" hidden>取消等待</button>
    <div id="sm-status" role="status"></div><div id="sm-error" role="alert" tabindex="-1"></div>
    <div id="sm-output"></div>`
}

function grid(reports) {
  const order=indices(reports)
  const both=render=>order.map((index,i)=>render(reports[index],i,index+1)).join('')
  return `<div class="sm-line"><b>选择运行</b>${both((r,i,n)=>`<label>${names[i]} · 第 ${n} 份
    <select id="sm-${keys[i]}-run">${candidates(r).map((t,j)=>option(t.run_id,`运行 ${j+1} · ${t.systems.length} 份`)).join('')}</select>
    <small id="sm-${keys[i]}-id"></small></label>`)}</div>
    <div class="sm-line"><label for="sm-mode">对照范围</label><select id="sm-mode" aria-describedby="sm-help"></select></div>
    ${roles.map((role,j)=>`<div class="sm-line" data-sm-role="${role}"><b>${fields[j]}</b>
      ${both((r,i)=>`<select id="sm-${keys[i]}-${role}" aria-label="${names[i]} · ${fields[j]}"></select>`)}
    </div>`).join('')}`
}

export function siteMethods({root,file,report,token,hashFile,request,validateReport,reportFileError,downloadPath,back}) {
  root.innerHTML=layout(report)
  const get=id=>$('#sm-'+id,root),picker=get('zip'),expected=get('expected'),permit=get('permit')
  const consent=get('consent'),status=get('status'),error=get('error'),output=get('output')
  const field=(key,role)=>get(key+'-'+role)
  const independent=()=>expected.value.trim().toLowerCase()
  const focus=(node,block='nearest')=>{node.focus({preventScroll:true});node.scrollIntoView({block})}
  let second=null,other=null,op=null,view=null,timer
  const reports=()=>[report,other]
  function scope() {
    const size=Number(get('mode').value)
    return methodScope(reports(),keys.map(k=>({
      run_id:field(k,'run').value,systems:roles.slice(0,size).map(r=>field(k,r).value)
    })))
  }
  function setRuns(changed) {
    const initial=get('mode').value
    const ids=indices(reports())
    const counts=keys.map((key,i)=>{
      const run=candidates(reports()[ids[i]]).find(r=>r.run_id===field(key,'run').value)
      field(key,'id').textContent='#'+run.run_id
      if(!changed||changed===field(key,'run')) {
        const options=run.systems.map(t=>option(t.system_id,`${t.system_id} · ${t.atom_count} 原子`)).join('')
        roles.forEach((role,n)=>{
          const select=field(key,role)
          select.innerHTML=options
          select.selectedIndex=n
        })
      }
      return run.systems.length
    })
    const scopes=[[2,'整胞差'],[3,'加核共有基底'],[5,'再扣同盒客体']]
    get('mode').innerHTML=scopes.filter(([n])=>n<=Math.min(...counts))
      .map(([n,label])=>option(n,`${n} 份 · ${label}`,Number(initial))).join('')
  }
  function controls() {
    const bad=independent()&&!sha(independent()),busy=!!op
    get('setup').hidden=!!other
    get('pick').hidden=!other
    get('edit').hidden=!other
    get('label').textContent=second?'换第二份报告':'选择第二份报告'
    get('file').textContent=other?caption(other,2):second?`已选 · ${second.size.toLocaleString('zh-CN')} B`:'另选 1 份完整报告'
    get('clear').hidden=!second&&!expected.value
    get('hint').textContent=bad?'请输入 64 位十六进制摘要，仅含数字和 A–F。':'留空只核对包内一致性。'
    expected.setAttribute('aria-invalid',String(!!bad))
    permit.disabled=busy||!second||!!other||!!bad
    get('inspect').disabled=permit.disabled||!permit.checked
    get('inspect').hidden=get('check').hidden=busy
    get('cancel').hidden=!busy
    if(!other) return
    const count=Number(get('mode').value)
    roles.forEach((role,i)=>{$(`[data-sm-role="${role}"]`,root).hidden=i>=count})
    get('help').textContent=count===5?'S 是共有基底，A′、B′ 是各侧扣除 S 后的原位客体。交换时客体一起换向。':
      count===3?'核对共同基底 S，仍比较整胞差，不扣除客体能量。':'只比较整胞差，未核对共有基底。若两侧反向，请单独调整选错的一列。'
    const duplicate=!scope()
    if(duplicate) error.textContent='同一方法中每个角色须选不同体系，请调整重复项。'
    consent.disabled=busy||!!view||duplicate
    get('confirm').hidden=!!view
    get('check').disabled=consent.disabled||!consent.checked
  }
  function clear(level='result') {
    op?.abort()
    op=view=null
    clearTimeout(timer)
    permit.checked=consent.checked=false
    error.textContent=status.textContent=''
    output.replaceChildren()
    if(level!=='result') {
      other=null
      get('grid').replaceChildren()
    }
    if(level==='file') {
      second=null
      picker.value=expected.value=''
    }
  }
  function reset(message='',level='result') {
    clear(level)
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
    const next=picker.files[0],err=reportFileError(picker.files),prior=second?'':expected.value
    clear('file')
    if(err||file.size+next.size>max) return fail(err||limit)
    second=next
    expected.value=prior
    controls()
  }
  function swap() {
    for(const k of keys) for(const [a,b] of [['A','B'],['GA','GB']]) {
      const x=field(k,a),y=field(k,b)
      if(x.selectedIndex<0||y.selectedIndex<0) continue
      const old=x.value
      x.value=y.value
      y.value=old
    }
    reset('两边均已换向，须重新确认。')
  }
  async function start(compare) {
    const approved=compare?consent:permit
    if(op||view||!second||compare!==!!other||!approved.checked||approved.disabled) return
    const operation=op=new AbortController(),{signal}=operation
    const src=second,digest=independent(),q=compare?scope():null
    const live=()=>op===operation&&root.isConnected
    const current=()=>live()&&second===src&&approved.checked&&digest===independent()&&
      (compare?other&&JSON.stringify(scope())===JSON.stringify(q):!other)
    controls()
    error.textContent=''
    status.textContent=compare?'正在确认两份报告与选择…':'正在核对第二份报告…'
    focus(get('cancel'))
    try {
      if(!compare) {
        const hash=await hashFile(src,signal)
        if(!current()) return
        let data
        try {data=await request(src,digest,token,signal)} catch(e) {throw new CheckError(e.message)}
        if(!current()) return
        try {validateReport(data,{bytes:src.size,hash,expected:digest,version:report.version})}
        catch {throw new CheckError('第二份核对结果与原包不符。请重新选择完整报告。')}
        const issue=pairIssue(report,data)
        if(issue) throw new CheckError(issue)
        other=data
        get('grid').innerHTML=grid(reports())
        setRuns()
        permit.checked=false
      } else {
        assert(q)
        const result=await replaySites(token,q,[file,src],signal,current,status,
          v=>validateMethods(v,reports(),q))
        if(!current()) return
        output.innerHTML=methodReading(result.v)
        view={...result,q,src,digest}
        consent.checked=false
        timer=setTimeout(()=>{if(view?.v===result.v) fail(expired)},result.until-Date.now())
      }
      op=null
      status.textContent=''
      controls()
      const target=get(compare?'verdict':'title')
      target.focus({preventScroll:true})
      target.closest(compare?'.report-verdict':'#sm-pick').scrollIntoView({block:'start'})
    } catch(e) {
      if(live()) fail(e instanceof CheckError?e.message:'无法读取报告或连接本机服务。请核实原件后重试。')
    } finally {
      if(live()) fail(invalid)
    }
  }
  function save(csv) {
    if(!view||Date.now()>=view.until) return fail(expired)
    if(view.src!==second||view.digest!==independent()||JSON.stringify(view.q)!==JSON.stringify(scope())) return fail(invalid)
    let url
    try {
      const type=csv?'text/csv;charset=utf-8':'text/plain;charset=utf-8'
      url=URL.createObjectURL(new Blob([csv?view.v.csv:view.v.receipt],{type}))
      downloadPath(url,'MolWeave-site-methods.'+(csv?'csv':'txt'))
      get('saved').textContent=csv?'已请求下载复核表。':'已请求下载复核回执。'
    } catch {get('saved').textContent='请检查浏览器下载设置后重试。'}
    finally {if(url) setTimeout(()=>URL.revokeObjectURL(url),30000)}
  }
  picker.oncancel=()=>reset('已取消选取，第二份报告与比较已清除。','file')
  root.oninput=e=>{
    e.stopPropagation()
    if(e.target===expected) reset('','report')
  }
  root.onchange=e=>{
    e.stopPropagation()
    if(e.target===picker) choose()
    else if(e.target===consent||e.target===permit) controls()
    else if(e.target.matches('select')) {
      if(e.target.id.endsWith('-run')) setRuns(e.target)
      reset(op||view?'选择已变，请重新确认比较。':'')
    }
  }
  root.onclick=e=>{
    e.stopPropagation()
    const b=e.target.closest('button')
    if(!b||b.disabled) return
    switch(b.id) {
      case 'sm-back':return back()
      case 'sm-clear':reset('已清除第二份报告。','file');return focus(picker)
      case 'sm-edit':reset('','report');return focus(expected)
      case 'sm-inspect':return start(false)
      case 'sm-check':return start(true)
      case 'sm-cancel':reset('已取消等待。本机可能仍在核对，迟到的结果将被丢弃。');return focus(other?consent:permit)
      case 'sm-adjust':reset();return focus(get('mode'),'center')
      case 'sm-swap':return swap()
      case 'sm-csv':return save(true)
      case 'sm-txt':return save(false)
    }
  }
  controls()
  focus(picker)
  return ()=>{
    clear('file')
    root.onclick=root.oninput=root.onchange=picker.oncancel=null
    root.replaceChildren()
  }
}
