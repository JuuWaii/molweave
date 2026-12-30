// Read-only comparison of one CP2K batch. Only the service rereads the
// outputs, checks the partition and computes differences at full precision.
import {$,btn,esc,option,warnings} from './ui.js'
import {gridController,gridEligible,siteTime} from './site-grid.js'
import {localGridController} from './site-grid-run.js'
import {forceQuery} from './force-view.js'
import {digest,sha} from './precision.js'

export const siteExample='MgO(001) 与水的双面位点对照'
export const roles=['A','B','S','GA','GB']
const labels={A:'A',B:'B',S:'S',GA:'A′',GB:'B′'}
export const fields=['A · 参照计算胞','B · 对照计算胞','S · 共有基底','A′ · A 中的客体','B′ · B 中的客体']
const file='MolWeave-site-energy.zip'
const stale='本次选择与项目原件不再一致。请核对体系，必要时重新打开项目。'
const expired='核对已过期。请按当前选择重新核对，再下载。'
const validID=id=>typeof id==='string'&&/^[\w-]{32}$/.test(id)
const decimal=(text,value)=>typeof text==='string'&&/^[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(text)&&Number(text)===value
export const triple=x=>x&&[x.eh,x.ev,x.kj_mol].every(Number.isFinite)&&decimal(x.exact_eh,x.eh)
// CP2K input lattice vectors are written to 12 places.
const cellMatches=(cell,st)=>cell.every((row,i)=>row.every((x,j)=>Math.abs(x-st.cell[i][j])<=5.01e-13+Number.EPSILON*Math.abs(x)))
const name=(p,id)=>p.systems.find(s=>s.id===id)?.name||id
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
function composition(item,st) {
  if(!item.elements||typeof item.elements!=='object'||Array.isArray(item.elements)) return false
  const counts=new Map()
  for(const {element} of st.atoms) counts.set(element,(counts.get(element)||0)+1)
  return counts.size===Object.keys(item.elements).length&&[...counts].every(([e,n])=>item.elements[e]===n)
}
function forcesMatch(item,r) {
  const lengths=r.force_vectors_au.map(row=>Math.hypot(...row))
  const near=x=>Number.isFinite(x)&&Math.abs(x-item.max_force)<=8*Number.EPSILON*Math.max(x,item.max_force)
  return near(Math.max(...lengths))&&item.max_atoms.every(n=>near(lengths[n-1]))
}
export async function sourceMatch(p,v) {
  const checks=await Promise.all(v.records.map(async r=>{
    const original=p.structures.find(s=>s.id===r.system_id)?.original
    return typeof original==='string'&&await digest(original)===r.source_sha256
  }))
  return checks.every(Boolean)
}
const target=p=>['cp2k-pbe','cp2k-pbe-d3'].includes(p.selected_plan_id)

export function siteRuns(p) {
  const runs=new Map()
  if(!target(p)) return runs
  for(const r of p.results.slice().reverse()) {
    if(r.engine!=='cp2k'||r.run_type!=='ENERGY_FORCE'||!Number.isFinite(r.energy_eh)||!forceQuery(p,r)) continue
    if(!runs.has(r.run_id)) runs.set(r.run_id,[])
    runs.get(r.run_id).push(r)
  }
  for(const [id,list] of runs) {
    if(list.length<2) runs.delete(id)
    else list.sort((a,b)=>a.system_id.localeCompare(b.system_id))
  }
  return runs
}

export function siteEntry(p) {
  if(!target(p)||p.systems.length<2) return ''
  return siteRuns(p).size?`<div class="cg-shortcut row between wrap">
    <span>同批 CP2K 固定晶胞单点 · 核对每胞 E(B) − E(A)，可对照冻结片段、计算网格或复查本机批次。</span>
    ${btn('siteOpen','位点能量对照','layers','outline','aria-haspopup="dialog"')}</div>`:
    '<small class="site-next">位点对照需要同一批至少两份成功的本机 CP2K 单点。请到「计算与导入」核对方案与运行记录，导入日志不能参加。</small>'
}

export function siteQuery(p,run,ids) {
  const rows=siteRuns(p).get(run)
  if(!rows||![2,3,5].includes(ids.length)||new Set(ids).size!==ids.length) return
  const selected=ids.map(id=>rows.find(r=>r.system_id===id))
  if(selected.every(Boolean)) return {updated_at:p.updated_at,plan_id:p.selected_plan_id,run_id:run,
    records:selected.map(({system_id,input_sha256,output_sha256})=>({system_id,input_sha256,output_sha256}))}
}

// Both project and report views consume the same service-side reconstruction.
// Only the enclosing transaction knows the selected run and the five file bindings.
export function validSiteData(v) {
  if(!v||!Array.isArray(v.records)||![2,3,5].includes(v.records.length)||!triple(v.delta)||
    v.units?.energy!=='Eh'||v.units.cell!=='Å'||v.units.force!=='Eh/bohr'||!same(v.units.delta,['Eh','eV','kJ/mol'])||
    !Array.isArray(v.warnings)||v.warnings.some(s=>typeof s!=='string')||
    ![v.ev_per_eh,v.kj_mol_per_eh].every(s=>decimal(s,Number(s))&&Number(s)>0&&Number.isFinite(Number(s)))||
    !(v.dispersion===null||typeof v.dispersion==='string')||
    !Array.isArray(v.k_mesh)||v.k_mesh.length!==3||!v.k_mesh.every(n=>Number.isSafeInteger(n)&&n>0)||
    ![v.cutoff_ry,v.rel_cutoff_ry].every(x=>Number.isFinite(x)&&x>0)||
    !Array.isArray(v.cell)||v.cell.length!==3||!v.cell.every(t=>Array.isArray(t)&&t.length===3&&t.every(Number.isFinite))) return false
  const controls=v.controls
  if(controls?.run_type!=='ENERGY_FORCE'||controls.periodic!=='XYZ'||controls.scheme!=='MONKHORST-PACK'||
    !controls.qs||!controls.algorithm||!Number.isFinite(controls.eps_scf)||controls.eps_scf<=0||
    !Number.isInteger(controls.max_scf)||controls.max_scf<1) return false
  if(!v.records.every((item,i)=>item?.role===roles[i]&&/^s[1-8]$/.test(item.system_id)&&
    Number.isInteger(item.atom_count)&&item.atom_count>0&&item.atom_count<=512&&
    item.charge===0&&item.multiplicity===1&&Number.isInteger(item.scf_steps)&&item.scf_steps>0&&
    Number.isFinite(item.energy_eh)&&decimal(item.energy_printed,item.energy_eh)&&
    Number.isFinite(item.max_force)&&item.max_force>=0&&
    ['energy','forces'].every(k=>Number.isSafeInteger(item.evidence_lines?.[k])&&item.evidence_lines[k]>0)&&
    Array.isArray(item.max_atoms)&&item.max_atoms.length>0&&new Set(item.max_atoms).size===item.max_atoms.length&&
    item.max_atoms.every(n=>Number.isInteger(n)&&n>0&&n<=item.atom_count)&&
    ['source','structure','input','output','result'].every(k=>sha(item[k+'_sha256'])))) return false
  const [a,b,s,ga,gb]=v.records,f=v.frozen
  if(a.atom_count!==b.atom_count) return false
  if(!s) return v.substrate===null&&f===null
  if(v.substrate?.atom_count!==s.atom_count||v.substrate.guest_count!==a.atom_count-s.atom_count) return false
  for(const side of [v.substrate.a,v.substrate.b]) {
    if(!Array.isArray(side?.substrate_indices)||side.substrate_indices.length!==s.atom_count||
      !Array.isArray(side.guest_indices)||side.guest_indices.length!==v.substrate.guest_count) return false
    const indices=[...side.substrate_indices,...side.guest_indices]
    if(new Set(indices).size!==a.atom_count||indices.some(n=>!Number.isInteger(n)||n<1||n>a.atom_count)) return false
  }
  if(!ga) return f===null
  return ga.atom_count===gb.atom_count&&ga.atom_count===v.substrate.guest_count&&
    [f?.a,f?.b,f?.guest_delta,f?.delta].every(triple)
}

// Reject a response for a different selection, including a reversed pair.
export function validSite(p,q,v) {
  if(!q||!Array.isArray(q.records)||!same(q,siteQuery(p,q.run_id,q.records.map(r=>r.system_id)))||
    !validID(v?.preview_id)||!Number.isInteger(v.expires_in)||v.expires_in<=0||v.expires_in>600||
    v.plan_id!==q.plan_id||v.run_id!==q.run_id||v.project_version!==p.version||
    !validSiteData(v)||v.records.length!==q.records.length) return false
  return v.records.every((item,i)=>{
    const selected=q.records[i],id=selected.system_id
    const r=p.results.find(row=>row.run_id===q.run_id&&row.system_id===id)
    const st=p.structures.find(x=>x.id===id)
    const bound=(scope,hash,path)=>sha(hash)&&p.files.some(x=>x.scope===scope&&x.system_id===id&&
      x.sha256===hash&&x.path===path&&(scope!=='result'||x.run_id===q.run_id))
    return item?.role===roles[i]&&Object.keys(selected).every(key=>item[key]===selected[key])&&
      v.method===r.method&&v.basis===r.basis&&v.version===r.version&&
      ['atom_count','charge','multiplicity','scf_steps','energy_eh'].every(key=>item[key]===r[key])&&
      ['energy','forces'].every(k=>item.evidence_lines[k]===r.evidence_lines?.[k])&&
      composition(item,st)&&item.source_format===st.format&&forcesMatch(item,r)&&
      cellMatches(v.cell,st)&&bound('structure',item.structure_sha256,`structures/${id}/${id}.xyz`)&&
      bound('result',item.result_sha256,`results/${q.run_id}/output/${id}-${q.plan_id}-result.json`)
  })
}

function number(x) {
  if(x===0) return '0'
  return (x>0?'+':'')+String(x)
}
function short(x) {
  if(x===0) return '0'
  return (x>0?'+':'')+(Math.abs(x)<.0001?x.toExponential(5):Number(x.toPrecision(7)))
}
export function measures(t) {
  return `<strong>${short(t.kj_mol)} kJ/mol</strong><small>${t.eh>0?'+':''}${esc(t.exact_eh)} Eh · ${number(t.ev)} eV</small>`
}
function difference(v) {
  const f=v.frozen
  const series=[['cell','整胞差','E(B) − E(A)',v.delta]]
  if(f) series.push(['guest','客体差','E(B′) − E(A′)',f.guest_delta],['frozen','冻结片段差','整胞差 − 客体差',f.delta])
  const scale=Math.max(1,...series.map(row=>Math.abs(row[3].kj_mol)))
  return `<div class="site-deltas">${series.map(([key,label,formula,t])=>{
    const w=50*(Math.abs(t.kj_mol)/scale)
    return `<div data-site-delta="${key}">
      <div><b>${label}</b><small>${formula}</small></div>
      ${f?`<div class="site-axis" aria-hidden="true"><span style="left:${t.kj_mol<0?50-w:50}%;width:${w}%"></span></div>`:''}
      <div>${measures(t)}</div></div>`
  }).join('')}</div>
    <small>${f?`同一线性刻度，中央为 0，向左为负、向右为正，范围 ±${short(scale).slice(1)} kJ/mol。`:''}正号表示 B 侧数值更高。按每个计算胞比较，kJ/mol 按每摩尔计算胞计。微小差值请核实数值精度，不据此判稳。</small>
    ${f?`<div class="site-parts">
      <div>E(A) − E(S) − E(A′)${measures(f.a)}</div>
      <div>E(B) − E(S) − E(B′)${measures(f.b)}</div>
    </div>`:''}`
}
export function siteResult(p,v,locations=null) {
  const f=v.frozen,s=v.substrate
  const proof=s?`已逐原子核对共有基底 S（${s.atom_count} 个原子），两侧各余 ${s.guest_count} 个原子。${f?'同盒客体分别对应各侧余下的冻结坐标，其电子能之差可能不为零。':'尚未扣除客体能量。'}`:
    '已核对组成与计算条件，未核对共有基底。不能只凭体系名认定差值来自吸附位点。'
  return `<section class="site-summary" tabindex="-1" aria-labelledby="site-caption">
    <h3 id="site-caption">${esc(v.method)} · ${f?'整胞与冻结片段对照':'整胞电子能差'} · B − A（${v.records[1].system_id} − ${v.records[0].system_id}）</h3>
    ${difference(v)}
    <p>${proof}</p>
    ${v.warnings.length>3?warnings(v.warnings.slice(0,-3)):''}
    ${!p?'':gridEligible(v)?`<div class="sg-entry row between wrap">
      <span>网格加密后，整胞差值会变多少？可复查本机历史。</span>
      ${btn('siteGrid','预览网格对照','layers','outline')}</div>`:
      '<small>网格对照需原项目的 CP2K 2025.1 标准单点，500 / 60 Ry，EPS_SCF 1e−7，MAX_SCF 120。</small>'}
    ${siteEvidence(p,v,locations)}
  </section>`
}

export function siteEvidence(p,v,locations) {
  const s=v.substrate,f=v.frozen
  return `<div class="site-records">${v.records.map(item=>{
      const id=item.system_id,atoms=p?.structures.find(x=>x.id===id).atoms
      return `<div data-site-row="${item.role}">
        <span><b>${labels[item.role]} · ${id}</b>${p?`「${esc(name(p,id))}」`:` · ${item.atom_count} 原子`}</span>
        <span>${esc(item.energy_printed)} Eh</span>
        <small>最大力 ${item.max_force} Eh/bohr · ${item.max_atoms.map(i=>(atoms?esc(atoms[i-1].element):'#')+i).join('、')}</small></div>`
    }).join('')}</div>
    <small>能量沿用 FORCE_EVAL 打印精度。最大力按单原子力的模，原子从 1 编号，并列全列。固定三维周期单点不等同于孤立气相参照、几何优化或吸附自由能，未消除周期镜像或 BSSE。</small>
    ${p?`<div class="row between wrap">
      <small>含数值、体系编号、运行与文件摘要，不含坐标、名称或原日志。</small>
      ${btn('siteDownload','复核并下载 ZIP','download','primary')}</div>`:''}
    <details><summary>晶胞、计算参数与原件${locations?'位置及':''} SHA-256</summary>
      <p>项目版本 ${esc(v.project_version)} · 运行 #${v.run_id} · CP2K ${esc(v.version)} · ${esc(v.method)} / ${esc(v.basis)}</p>
      <p>ENERGY_FORCE · ${esc(v.controls.qs)} · ${esc(v.controls.algorithm)} · EPS_SCF ${v.controls.eps_scf} · 最多 ${v.controls.max_scf} 步</p>
      <p>XYZ 周期 · Monkhorst–Pack k 点 ${v.k_mesh.join(' × ')} · 截断 / 相对截断 ${v.cutoff_ry} / ${v.rel_cutoff_ry} Ry</p>
      ${v.dispersion?`<p>色散 · ${esc(v.dispersion)}</p>`:''}
      <p>能量换算 · 1 Eh = ${esc(v.ev_per_eh)} eV，对应 ${esc(v.kj_mol_per_eh)} kJ/mol。</p>
      <p>晶格向量（Å） ${v.cell.map(row=>'('+row.join(', ')+')').join('　')}</p>
      ${s?['a','b'].map(k=>`<p>${k.toUpperCase()} 中的原子编号 · 按 S 的顺序为 ${s[k].substrate_indices.join('、')}，${f?'按对应客体的顺序为':'其余原子为'} ${s[k].guest_indices.join('、')}</p>`).join(''):''}
      ${v.records.map((t,i)=>`<div class="site-hashes"><b>${labels[t.role]} · ${t.system_id} · ${t.atom_count} 原子 · 电荷 ${t.charge} · 多重度 ${t.multiplicity} · SCF ${t.scf_steps} 步</b>
        <small>元素计数 · ${Object.entries(t.elements).map(([e,n])=>esc(e)+' × '+n).join('、')}</small>
        <small>原日志 · 能量第 ${esc(t.evidence_lines.energy)} 行 · 力表第 ${esc(t.evidence_lines.forces)} 行</small>
        ${['source','structure','input','output','result'].map((key,j)=>{
          const title=[`原结构（${esc(t.source_format)} · UTF-8）`,'生成 XYZ','CP2K 输入','输出','解析'][j]
          return `<small>${title}　${locations?`<bdi>${esc(locations[i][key])}</bdi><br>`:''}${t[key+'_sha256']}</small>`
        }).join('')}</div>`).join('')}
      ${warnings(v.warnings.slice(-3))}
    </details>`
}

const siteField=(root,i)=>$('#site-'+roles[i],root)
export function siteSelection(root) {
  return roles.slice(0,Number($('#site-mode',root).value)).map((_,i)=>siteField(root,i).value)
}
export function siteChoices(root,list,project=null) {
  const mode=$('#site-mode',root)
  if(list) {
    mode.innerHTML=option(2,'2 份 · 整胞差',2)+
      (list.length>=3?option(3,'3 份 · 加核共有基底',2):'')+
      (list.length>=5?option(5,'5 份 · 再扣同盒客体',2):'')
    const choices=list.map(r=>option(r.system_id,`${r.system_id} · ${r.atom_count} 原子${project?` · ${name(project,r.system_id)}`:''}`,'')).join('')
    $('#site-choices',root).innerHTML=fields.slice(0,5).map((title,i)=>
      `<label>${title}<select id="site-${roles[i]}">${choices}</select></label>`).join('')
    list.slice(0,5).forEach((r,i)=>siteField(root,i).value=r.system_id)
  }
  const size=Number(mode.value)
  roles.forEach((_,i)=>siteField(root,i).parentElement.hidden=i>=size)
  $('#site-help',root).textContent=size===5?'A′、B′ 分别取两侧去掉 S 后的原位客体，保持同盒与原坐标。交换时客体一同换向。':
    size===3?'S 需按原位元素和坐标同时嵌入 A、B。此处仍比较整胞，未扣除客体。':
    '仅核对组成、同一晶胞和计算设置。要核对共同基底，需同批另有该基底的单点。'
  for(let i=0;i<size;i++) siteField(root,i).title=siteField(root,i).selectedOptions[0].textContent
}
export function swapSites(root) {
  for(const i of siteSelection(root).length===5?[0,3]:[0]) {
    const a=siteField(root,i),b=siteField(root,i+1)
    const before=a.value
    a.value=b.value
    b.value=before
  }
}

function chooser(runs) {
  const entries=[...runs].map(([id,rows])=>option(id,
    `#${id} · ${rows.length} 份`,''))
  return `<div id="site-root">
    <p>以 A 为参照，核对同一批 CP2K 单点的 E(B) − E(A)。默认按体系编号排，请先确认各自角色。</p>
    <div class="site-fields">
      <label>本机运行 <span id="site-run-time"></span><select id="site-run">${entries.join('')}</select></label>
      <label>对照范围<select id="site-mode"></select></label>
    </div>
    <div id="site-choices" class="site-fields"></div>
    <small id="site-help"></small>
    <div class="row wrap between">
      ${btn('siteSwap','交换 A / B','swap','outline')}
      ${btn('siteCheck','核对原件并比较','check','primary')}
      ${btn('siteStop','取消等待','','outline','hidden')}
    </div>
    <div id="site-status" role="status" tabindex="-1" hidden></div>
    <div id="site-output"></div>
  </div>`
}

export function siteController({state,api,endpoint,dialog,downloadPath}) {
  let active
  const live=c=>active===c&&c.root.isConnected&&state.project===c.p&&state.step===3
  const query=c=>siteQuery(c.p,c.run.value,siteSelection(c.root))
  function note(c,text,error=false) {
    c.status.hidden=!text
    c.status.textContent=text
    c.status.classList.toggle('site-error',error)
  }
  function revoke(c,v) {
    if(validID(v?.preview_id)) api(c.path+'revoke',{preview_id:v.preview_id}).catch(()=>{})
  }
  function clear(c) {
    clearTimeout(c.timer)
    c.grid?.destroy()
    c.grid=c.original=null
    c.op?.abort()
    revoke(c,c.v)
    c.v=c.op=c.q=null
    c.stop.hidden=true
    c.check.hidden=false
    c.output.replaceChildren()
    c.output.removeAttribute('aria-busy')
  }
  function destroy() {
    if(active) clear(active)
    active=null
  }
  function fail(c,message) {
    clear(c)
    note(c,message,true)
    c.status.focus()
  }
  function changed(c,resetRun=false) {
    const prior=Boolean(c.output.childElementCount||c.op)
    clear(c)
    const list=c.runs.get(c.run.value)
    if(resetRun) {
      const run=list[0]
      $('#site-run-time',c.root).textContent=run.method+' · '+siteTime(run.recorded_at)
    }
    siteChoices(c.root,resetRun?list:null,c.p)
    c.check.disabled=!query(c)
    note(c,c.check.disabled?'每个位置需选不同体系，请调整重复项。':prior?'选择已变，旧对照已清除。请重新核对。':'',c.check.disabled)
  }
  async function request(c,save) {
    if(c.op) return
    const q=query(c),start=Date.now()
    if(!q) return fail(c,stale)
    if(save) {
      if(!c.v||start>=c.until) return fail(c,expired)
      if(!same(q,c.q)||!validSite(c.p,q,c.v)) return fail(c,stale)
    } else clear(c)
    const op=c.op=new AbortController()
    const current=()=>live(c)&&op===c.op
    c.stop.hidden=false
    c.check.hidden=true
    c.output.setAttribute('aria-busy','true')
    c.stop.focus({preventScroll:true})
    note(c,save?'正在重核本次选择与原件…':'正在本机核对晶胞、输入和逐份输出…')
    try {
      if(save) {
        const blob=await api(c.path+'download',{...q,preview_id:c.v.preview_id},{attachment:file},op.signal)
        if(!current()) return
        const head=new Uint8Array(await blob.slice(0,4).arrayBuffer())
        if(!current()) return
        if(Date.now()>=c.until) return fail(c,expired)
        if(head.join(',')!=='80,75,3,4'||!same(q,query(c))||!validSite(c.p,q,c.v)) return fail(c,stale)
        const url=URL.createObjectURL(blob)
        try {downloadPath(url,file)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        c.v=null
        clearTimeout(c.timer)
        $('[data-act=siteDownload]',c.root).replaceWith('已请求下载 · 再次下载请重新核对')
        c.check.hidden=false
        c.check.focus({preventScroll:true})
        note(c,'已重核并请求下载本次对照。')
      } else {
        // Allow late previews to finish so their individual tickets can be
        // revoked even if the user has since changed projects or closed us.
        const v=await api(c.path+'preview',q)
        if(!current()) return revoke(c,v)
        c.v=v
        c.q=q
        if(!same(q,query(c))||!validSite(c.p,q,v)) return fail(c,stale)
        const matched=await sourceMatch(c.p,v)
        if(!current()) return
        if(!matched) return fail(c,stale)
        c.until=start+v.expires_in*1000
        if(Date.now()>=c.until) return fail(c,expired)
        c.timer=setTimeout(()=>{if(live(c)&&c.v===v) fail(c,expired)},c.until-Date.now())
        note(c,'')
        c.original=v
        c.output.innerHTML=siteResult(c.p,v)
        const top=$('.site-summary',c.output)
        top.focus({preventScroll:true})
        top.scrollIntoView({block:'start'})
      }
    } catch(e) {
      if(!current()) return
      const message=[409,422].includes(e.httpStatus)?e.message:'本机核对或下载未完成，请检查连接并重试。'
      fail(c,message)
    } finally {
      if(current()) {
        c.op=null
        c.stop.hidden=true
        c.check.hidden=false
        c.output.removeAttribute('aria-busy')
      }
    }
  }
  function openGrid(c) {
    if(c.op||c.grid||!c.original) return
    const q=c.q,original=c.original
    if(!same(q,query(c))||!validSite(c.p,q,original)||Date.now()>=c.until) return fail(c,expired)
    clear(c)
    note(c,'')
    c.check.hidden=true
    const options={output:c.output,api,path:endpoint('/site-grid/'),downloadPath,projectId:c.p.id,
      query:{...q,records:q.records.slice(0,2)},original,projects:state.boot.projects,
      current:()=>live(c)&&same(q,query(c)),
      back:()=>{changed(c);c.check.focus()}}
    function enter(local,portable=null) {
      if(!options.current()) return fail(c,stale)
      c.grid?.destroy()
      const create=local?localGridController:gridController
      c.grid=create({...options,portable,switchMode:v=>enter(!local,v)})
      c.grid.start()
    }
    enter(false)
  }
  function open(trigger) {
    const p=state.project
    if(active||!p||state.step!==3||!trigger.isConnected||$('dialog').open) return
    const runs=siteRuns(p)
    if(!runs.size) return
    dialog('位点能量对照',chooser(runs),'site-modal')
    const root=$('#site-root')
    const c=active={trigger,root,p,runs,path:endpoint('/site-energy/'),run:$('#site-run',root),mode:$('#site-mode',root),
      check:$('[data-act=siteCheck]',root),stop:$('[data-act=siteStop]',root),status:$('#site-status',root),output:$('#site-output',root)}
    changed(c,true)
    root.onchange=e=>{if(live(c)&&e.target.matches('select')) changed(c,e.target===c.run)}
    const first=runs.size>1?c.run:c.mode
    first.focus({preventScroll:true})
  }
  function act(b) {
    const c=active,action=b.dataset.act
    if(action==='siteOpen') return open(b)
    if(!c||!live(c)||!c.root.contains(b)) return
    if(action==='siteStop'&&c.op) {
      clear(c)
      note(c,'已取消等待，未更改项目。')
      c.check.focus()
    }
    if(action==='siteGrid') return openGrid(c)
    if(action==='siteSwap') {swapSites(c.root);changed(c)}
    if(action==='siteCheck'||action==='siteDownload') return request(c,action==='siteDownload')
  }
  return {act,destroy,get trigger(){return active?.trigger},get running(){return Boolean(active?.grid?.running)}}
}
