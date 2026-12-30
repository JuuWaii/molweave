// Read-only handoff from a verified, local two-state result. No run permissions.
import {$,btn,esc,warnings} from './ui.js'
import {kjMolPerEh} from './precision.js'
import {currentRelease,supportedFrom} from './releases.js'

const archive='MolWeave-metal-review.zip'
const members=['README.txt','index.html','comparison.svg','states.csv','gaps.csv','scf.csv','review.json','structure.xyz','SHA256SUMS']
const ticket=x=>typeof x==='string'&&/^[A-Za-z0-9_-]{32}$/.test(x)
const check=ok=>{if(!ok) throw Error('复核数据、原件或选择不一致。请刷新记录后重新选择。')}
const sign=n=>(n>0?'+':'')+n
const short=n=>sign(Number(n.toPrecision(6)))
const other=(base,r)=>r.status==='success'&&r.method!==base.method&&r.source_sha256===base.source_sha256
const fileList=a=>Array.isArray(a)&&a.length===members.length&&members.every(f=>a.includes(f))

export function compareChoice(base,rows) {
  const candidates=rows.filter(r=>other(base,r)),next=base.method==='pbe'?'PBE0':'PBE'
  return `<section class="mc-choice">
    <strong>复核与交付</strong>
    <div class="row wrap">
      ${candidates.length?`<select id="mc-other" aria-label="交付范围，可加选另一种方法">
        <option value="">仅这份 ${base.method.toUpperCase()}</option>
        ${candidates.map(r=>`<option value="${r.run_id}">加选 ${next} · ${r.run_id} · ${esc(r.created_at)}</option>`).join('')}
      </select>`:`<small>没有同一原件的 ${next} 成功记录。可先交付这一份。需要对照时，从准备单另行授权 ${next} 试算。</small>`}
      ${btn('metalCompare','预览单份交付','','outline')}
    </div>
    ${candidates.length?'<small id="mc-scope" role="status">加选另一种方法可比较垂直能差。仅重核已保存的计算，不启动 PySCF。</small>':''}
  </section>`
}

// Check the receiver-facing summary against the chosen history rows AND the
// already opened record. The server verifies the actual SCF artifacts twice.
export function validateReview(c,ids,v,verify) {
  check(ticket(v?.preview_id)&&Number.isInteger(v.expires_in)&&v.expires_in>0&&v.expires_in<=600&&
    v.version===currentRelease&&fileList(v.files)&&Array.isArray(v.warnings)&&v.warnings.every(s=>typeof s==='string')&&
    [1,2].includes(ids.length)&&ids[0]===c.base.run_id&&new Set(ids).size===ids.length&&
    Array.isArray(v.records)&&v.records.length===ids.length)
  for(const [i,r] of v.records.entries()) {
    const row=c.rows.find(t=>t.run_id===r.run_id)
    check(row&&ids.includes(r.run_id)&&supportedFrom('0.108.0').includes(r.producer_version))
    verify(c.s,row,r)
    check((r.run_id!==c.base.run_id||r.record_sha256===c.base.record_sha256)&&
      (ids.length===1||r.method===(i?'pbe0':'pbe'))&&
      Array.isArray(r.occupations)&&r.occupations.length===2&&r.occupations.every((o,j)=>{
        const t=r.states[j]
        return o.multiplicity===t.multiplicity&&o.alpha===t.n_alpha&&o.beta===t.n_beta&&o.orbitals===175
      })&&Number.isSafeInteger(r.observations?.occupation_warnings)&&r.observations.occupation_warnings>=0&&r.observations.occupation_warnings<=10000&&
      typeof r.observations.no_openmp==='boolean')
  }
  const [first,last]=v.records
  if(last) {
    const shift=last.delta_eh-first.delta_eh
    const flip=first.delta_eh<0&&last.delta_eh>0||first.delta_eh>0&&last.delta_eh<0
    check(first.run_id!==last.run_id&&first.record_sha256!==last.record_sha256&&
      first.states.every((t,i)=>t.grid_points===last.states[i].grid_points)&&
      ['pyscf','libxc','numpy','scipy'].every(k=>first.versions[k]===last.versions[k])&&
      v.change_eh===shift&&v.change_kj_mol===shift*kjMolPerEh&&v.sign_changed===flip)
  } else check(v.change_eh===null&&v.change_kj_mol===null&&v.sign_changed===null)
}

function readings(v) {
  const rows=[
    ['方法',...v.records.map(r=>r.method.toUpperCase())],
    ['RKS 单重态 E / Eh',...v.records.map(r=>r.states[0].energy_eh)],
    ['UKS 五重态 E / Eh',...v.records.map(r=>r.states[1].energy_eh)],
    ['Δ / Eh',...v.records.map(r=>r.delta_eh)],
    ['Δ / (kJ/mol)',...v.records.map(r=>r.delta_kj_mol)]
  ]
  return rows
}
export function reviewText(v) {
  return ['气相固定结构 · def2-SVP · Δ = E(M=5) − E(M=1)',...readings(v).map(row=>row.join('\t')),
    ...(v.records.length===2?['Δ(PBE0) − Δ(PBE) = '+v.change_eh+' Eh = '+v.change_kj_mol+' kJ/mol']:[]),
    '仅比较垂直电子能，不判定基态、热力学稳定性或实验吻合。'].join('\n')
}

function chart(v) {
  const multiple=v.records.length===2
  const n=multiple?v.change_kj_mol:v.records[0].delta_kj_mol
  const extent=Math.max(...v.records.map(r=>Math.abs(r.delta_kj_mol)))
  const trend=multiple?'换用 PBE0，Δ '+(n>0?'增大':n<0?'减小':'不变')+'。':''
  const meaning=multiple?(v.sign_changed?'两种方法的 Δ 符号相反':v.records.some(r=>r.delta_eh===0)?
    '有 Δ 恰为零，不作正负翻转判断':'两种方法的 Δ 同号'):'本次两态均已收敛'
  return `<section class="mp-callout">
    <strong>${multiple?'Δ(PBE0) − Δ(PBE)':'垂直能差 Δ'}</strong>
    <div id="mc-shift">${short(n)} kJ/mol</div>
    <p>${trend}${meaning}。Δ = E(M=5) − E(M=1)。</p>
    ${v.records.map(r=>{
      const value=r.delta_kj_mol,w=extent?Math.abs(value)/extent*100:0
      return `<div class="mc-bar"><b>${r.method.toUpperCase()}</b>
        <svg aria-hidden="true" viewBox="0 0 202 18" preserveAspectRatio="none">
          <rect x="1" y="3" width="200" height="12" rx="3" opacity=".12" fill="currentColor"/>
          <rect x="${value<0?101-w:101}" y="3" width="${w}" height="12" fill="currentColor"/>
          <path d="M101 0v18" stroke="currentColor"/>
        </svg><b>${short(value)}</b></div>`
    }).join('')}
    <small>Δ / (kJ/mol) · 中线为零。左负，五重态电子能较低。右正，单重态较低。图示取近似值。</small>
  </section>`
}

function diagnostics(v) {
  const first=v.records[0],s=first.selection
  const common=first.warnings.filter(w=>v.records.every(r=>r.warnings.includes(w)))
  return `<details id="mc-proof"><summary>逐态核对占据、自旋、SCF 与来源</summary>
    <p>Fe${s.center} · Fe(II) · 总电荷 +2 · 84 电子。闭壳层水配体，供体 ${s.donors.map(n=>'O'+n).join('、')}。</p>
    <p>PySCF ${first.versions.pyscf} · Libxc ${esc(first.versions.libxc)} · NumPy ${esc(first.versions.numpy)} · SciPy ${esc(first.versions.scipy)}</p>
    <p>def2-universal-jkfit 密度拟合，atom 初猜，网格 2，SCF 阈值 10⁻⁸ Eh，最多各 90 轮。PBE0 含 25% 精确交换。占据按原件核对，迭代警告不能用来判断最终轨道顺序。</p>
    <small>原件 SHA-256 <code>${first.source_sha256}</code>规范 XYZ SHA-256 <code>${first.xyz_sha256}</code></small>
    ${v.records.map(r=>`<section class="mp-record">
      <strong>${r.method.toUpperCase()} · 机理谱 ${r.producer_version} · ${r.run_id}</strong>
      <small>${esc(r.created_at)} · 两态合计 ${r.observations.occupation_warnings} 次迭代占据警告</small>
      ${r.states.map((t,i)=>`<p>${t.formalism} · M = ${t.multiplicity} · ${t.cycles} 轮 SCF，已收敛 · ${t.grid_points} 个网格点<br>
        占据 α / β = ${r.occupations[i].alpha} / ${r.occupations[i].beta} · ${r.occupations[i].orbitals} 个轨道 · spin = ${t.spin}<br>
        ⟨S²⟩ = ${t.s2} ℏ² · 目标 ${t.target_s2} · 偏差 ${sign(t.s2_deviation)} ℏ²</p>`).join('')}
      <small>记录 SHA-256 <code>${r.record_sha256}</code></small>
      ${warnings(r.warnings.filter(w=>!common.includes(w)))}
    </section>`).join('')}
    <details><summary>共同提示与使用限制</summary>${warnings([...common,...v.warnings])}</details>
  </details>`
}

export function reviewPanel(v,base) {
  const rows=readings(v),multiple=v.records.length===2
  const notices=v.records.flatMap(r=>{
    const items=[]
    if(Math.abs(r.states[1].s2_deviation)>1e-8) items.push('五重态 ⟨S²⟩ 偏离目标 6，提示自旋污染')
    if(r.observations.occupation_warnings) items.push('迭代中有占据警告')
    return items.length?[r.method.toUpperCase()+' · '+items.join('，')+'。']:[]
  })
  return `<article id="mc-review">
    <div class="row wrap between">
      <h3 tabindex="-1">${multiple?'方法敏感性':'单份复核 · '+v.records[0].method.toUpperCase()} / def2-SVP</h3>
      ${btn('metalRead','返回重选','','text',`data-run="${base.run_id}"`)}
    </div>
    ${chart(v)}
    <p>气相固定几何，未加 D3、溶剂或热修正。不能判断基态、热力学稳定性或实验吻合。</p>
    <div class="row wrap between"><strong>原值与差值</strong>${btn('metalCopy','复制表格','','outline')}</div>
    <div id="mc-copy" role="status"></div>
    <table aria-label="两态电子能和垂直能差"><thead><tr>${rows[0].map(h=>`<th scope="col">${h}</th>`).join('')}</tr></thead>
      <tbody>${rows.slice(1).map(([label,...values])=>`<tr><th scope="row">${label}</th>${values.map((x,i)=>`<td><span>${rows[0][i+1]} </span>${x}</td>`).join('')}</tr>`).join('')}</tbody>
    </table>
    ${multiple?`<p id="mc-change">Δ(PBE0) − Δ(PBE) = ${sign(v.change_eh)} Eh<br>即 ${sign(v.change_kj_mol)} kJ/mol</p>`:''}
    ${warnings(notices)}
    ${diagnostics(v)}
    <section class="mc-choice">
      <strong>离线复核包 · ZIP</strong>
      <small>双击 index.html 阅读图表。另含模型坐标、计算设置、逐轮 SCF 读数、记录指纹与校验。不含原始日志，回查请保留本机项目。</small>
      <small>${v.files.map(esc).join(' · ')}</small>
      <label class="check"><input id="mc-confirm" type="checkbox">我同意本次下载含实际坐标和计算记录的复核包，分享前会检查范围。</label>
      ${btn('metalDownload','重核原件并下载 ZIP','download','primary','disabled')}
    </section>
  </article>`
}

export function comparison({api,live,loading,error,focus,verify,downloadPath}) {
  function revoke(c,id) {
    if(ticket(id)) api(c.url+'compare-revoke',{preview_id:id}).catch(()=>{})
  }
  function discard(c) {
    clearTimeout(c.reviewTimer)
    revoke(c,c.review?.v.preview_id)
    c.review=null
  }
  function change(c,el) {
    if(!live(c)||c.op) return
    if(el.id==='mc-other') {
      $('[data-act=metalCompare]',c.root).textContent=el.value?'核对两种方法':'预览单份交付'
      $('#mc-scope',c.root).textContent=el.value?el.selectedOptions[0].textContent:'仅复核当前记录，不启动 PySCF。'
    }
    if(el.id==='mc-confirm'&&c.review) $('[data-act=metalDownload]',c.root).disabled=!el.checked
  }
  function fail(c,e) {
    discard(c)
    error(c,e)
  }
  function valid(c) {
    if(!c.review) return false
    if(c.review.expires>Date.now()) return true
    fail(c,Error('复核预览已过期，请重新选择记录。'))
    return false
  }
  async function preview(c) {
    const extra=$('#mc-other',c.root)?.value
    const op=loading(c,'正在重核两态记录、占据和设置…'),issued=Date.now()
    let v
    try {
      const base=c.base
      check(base&&(!extra||c.rows.some(r=>r.run_id===extra&&other(base,r))))
      const q={...c.q,run_ids:extra?[base.run_id,extra]:[base.run_id]}
      // A late response also needs revocation when its dialog has gone away.
      v=await api(c.url+'compare',q)
      if(!live(c)||op!==c.op) return revoke(c,v.preview_id)
      validateReview(c,q.run_ids,v,verify)
      const expires=issued+1000*v.expires_in
      check(expires>Date.now())
      c.root.innerHTML=reviewPanel(v,base)
      c.op=null
      c.review={q,v,expires}
      c.reviewTimer=setTimeout(()=>{
        if(live(c)&&c.review?.v===v) {
          c.op?.abort()
          fail(c,Error('复核预览已过期，请重新选择记录。'))
        }
      },expires-Date.now())
      focus($('#mc-review h3',c.root),'start')
    } catch(e) {
      revoke(c,v?.preview_id)
      if(live(c)&&op===c.op) error(c,e)
    }
  }
  async function copy(c) {
    if(!valid(c)) return
    const area=$('#mc-copy',c.root),tsv=reviewText(c.review.v)
    try {
      await navigator.clipboard.writeText(tsv)
      if(area.isConnected) area.textContent='已复制能量表和读法。'
    } catch {
      if(!area.isConnected) return
      area.innerHTML='<label>无法自动复制。请用系统复制命令保存已选表格。<textarea readonly rows="4"></textarea></label>'
      const field=$('textarea',area)
      field.value=tsv
      field.focus()
      field.select()
    }
  }
  async function download(c) {
    if(!valid(c)||!$('#mc-confirm',c.root)?.checked) return
    const {q,v}=c.review,op=loading(c,'正在重新读取原件并生成离线复核包…')
    try {
      const data=await api(c.url+'compare-export',{...q,preview_id:v.preview_id,confirmed:true},{attachment:archive},op.signal)
      if(!live(c)||op!==c.op||!valid(c)) return
      const url=URL.createObjectURL(data)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      downloadPath(url,archive)
      clearTimeout(c.reviewTimer)
      c.review=c.op=null
      c.root.innerHTML=`<p tabindex="-1" role="status">已请求下载 ${archive}。解压后双击 index.html 查看。再次下载需重新核对。</p>
        ${btn('metalRefresh','返回记录','','outline')}`
      focus(c.root.firstElementChild)
    } catch(e) {if(live(c)&&op===c.op) fail(c,e)}
  }
  return {change,discard,preview,copy,download}
}
