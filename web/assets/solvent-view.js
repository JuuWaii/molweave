// Shared by the input review and read-only history. The gas point is always first.
import { btn, esc, option, tool, warnings } from './ui.js'
import { sceneHTML } from './scene.js'
import { xtbSetup } from './batch.js'
import { kjMolPerEh } from './precision.js'

const codes=['water','acetonitrile','methanol','ethanol','acetone','dmso','thf','toluene']
const medium=(labels,id)=>id==='gas'?'气相':esc(labels[id])
const symbol=n=>String(n).padStart(2,'0')
const solventName=(labels,id)=>medium(labels,id)+' · '+esc(id)
const signed=n=>n>0?'+'+n:String(n)
const rounded=n=>n===0?'0':Math.abs(n)<.001?n.toExponential(3):String(Number(n.toPrecision(6)))
const value=n=>n>0?'+'+rounded(n):rounded(n)
const allNames=(labels,order)=>order.map(code=>medium(labels,code)).join('、')
const modelLimit='gsolv 采用 1 L 理想气体到 1 L 液体溶液的等体积约定，已含溶剂经验修正，不另加标准态换算。'
const reading='只比较当前固定几何下的模型总能。未做构象采样、松弛、频率或热修正，不能据此判断实验溶剂化自由能、结合强度或最佳溶剂。'

export function validOrder(labels,order,min=2) {
  return Array.isArray(order)&&order.length>=min&&order.length<=8&&new Set(order).size===order.length&&
    order.every(id=>codes.includes(id)&&typeof labels?.[id]==='string'&&labels[id].trim())
}
export function changeOrder(labels,order,id,move) {
  if(!validOrder(labels,order,0)||!validOrder(labels,[id],1)) return
  const result=order.slice(),i=result.indexOf(id)
  if(!move) return i<0?[...result,id]:result.filter(k=>k!==id)
  const j=i+move
  if(![-1,1].includes(move)||i<0||j<0||j>=order.length) return
  result[i]=order[j]
  result[j]=id
  return result
}

export function picker(labels,order) {
  const button=(id,name,icon,move,disabled)=>tool('solventMove',name+medium(labels,id),icon,
    `data-code="${id}" data-move="${move}" ${disabled?'disabled':''}`)
  return `<div class="sv-pick">
    <div>
      <div class="row between wrap"><strong>选择 2–8 种介质</strong>
        ${!order.length&&validOrder(labels,['water','acetonitrile'])?btn('solventExample','试填水与乙腈','plus','text'):''}</div>
      <div class="sv-options" role="group" aria-label="可选介质">
        ${codes.filter(id=>validOrder(labels,[id],1)).map(id=>{
          const i=order.indexOf(id)
          return btn('solventToggle',`<span>${medium(labels,id)}<small>${id}</small></span><b aria-hidden="true">${i<0?'+':'✓'}</b>`,
            '','',`data-code="${id}" aria-pressed="${i>=0}"`)
        }).join('')}
      </div>
    </div>
    <div>
      <div class="row between wrap"><strong>本批运行顺序</strong>
        ${order.length?btn('solventClear','清空选择','','text'):''}</div>
      <ol class="sv-order" aria-label="按此顺序逐点运行">
        <li><b>01</b>气相 <small>共同参照，只算一次</small></li>
        ${order.map((id,i)=>`<li data-medium="${id}"><b>${symbol(i+2)}</b>${medium(labels,id)}
          <div>${button(id,'上移','down',-1,!i)}${button(id,'下移','down',1,i===order.length-1)}${tool('solventToggle','移除'+medium(labels,id),'close',`data-code="${id}"`)}</div>
        </li>`).join('')}
      </ol>
      <small>点击介质可加入或移除。用上下箭头调整顺序。各点独立求解，不混合溶剂。</small>
    </div>
  </div>
  <div class="sv-bottom row between wrap">
    <div role="status">${order.length<2?'还需选 '+(2-order.length)+' 种介质':`共 ${order.length+1} 次单点 · 气相与 ${order.length} 种介质`}</div>
    ${btn('solventPreview','预览整批输入','eye','primary',validOrder(labels,order)?'':'disabled')}
  </div>`
}


// Use the original unrounded energies. No ranking, and no renormalization
// of the gas column when the reading reference changes.
export function energyView(points,ref) {
  if(!Array.isArray(points)||points.length<3||points.length>9||!Number.isInteger(ref)||
     ref<0||ref>=points.length||!points.every(x=>Number.isFinite(x?.energy_eh))) return null
  const rows=points.map(({energy_eh:e},i)=>({
    gas:(e-points[0].energy_eh)*kjMolPerEh,
    delta:(e-points[ref].energy_eh)*kjMolPerEh,
    reference:i===ref
  }))
  if(rows.some(r=>!Number.isFinite(r.delta)||!Number.isFinite(r.gas))) return null
  const scale=Math.max(...rows.map(r=>Math.abs(r.delta)))
  return rows.map(r=>({...r,width:scale?Math.abs(r.delta)/scale*50:0}))
}

export function chart(labels,media,points,ref,index) {
  const rows=energyView(points,ref)
  if(!rows||media.length!==rows.length||!rows[index]) return ''
  return `<div class="row between wrap sv-chart-legend">
      <strong>相对${medium(labels,media[ref])}的 ΔE</strong><small>kJ/mol · 负值在左，正值在右</small>
    </div>
    <div class="sv-bars" role="group" aria-label="按运行顺序列出，选择一行核对原值">
      ${rows.map(({delta,reference,width},i)=>btn('solventPoint',`<span><b>${symbol(i+1)}</b>${medium(labels,media[i])}</span>
        <span class="sv-scale" aria-hidden="true"><i class="${delta>0?'sv-positive':''}" style="width:${width}%"></i></span>
        <strong title="${delta} kJ/mol">${reference?'参照 · 0':value(delta)}</strong>`,'','',
        `data-i="${i}" aria-pressed="${i===index}" aria-label="第 ${i+1} 点 ${medium(labels,media[i])}${reference?'，参照点':''}，相对${medium(labels,media[ref])} ${value(delta)} kJ/mol"`)).join('')}
    </div>
    <small>中线为零，条长按同一比例显示。点选一行核对原值。切换参照只重算本批差值，图的量程随之更新。</small>`
}

function energyTable(labels,media,points,ref,index) {
  const rows=energyView(points,ref)
  if(!rows) return ''
  return `<small class="sv-scroll-tip">可左右滚动表格查看各列。</small>
    <div class="sv-table" role="region" aria-label="本批各点总能与差值" tabindex="0"><table>
    <thead><tr><th scope="col">点号 · 介质</th><th scope="col">总能<br>Eₕ</th><th scope="col">相对气相<br>kJ/mol</th>
    ${ref?`<th scope="col">相对${medium(labels,media[ref])}<br>kJ/mol</th>`:''}</tr></thead>
    <tbody>${rows.map(({gas,delta},i)=>`<tr ${i===index?'class="sv-sel"':''}>
      <th scope="row">${btn('solventPoint',symbol(i+1)+' · '+medium(labels,media[i]),'','text',`data-i="${i}" aria-pressed="${i===index}"`)}</th>
      <td>${points[i].energy_eh}</td><td>${gas}</td>${ref?`<td>${delta}</td>`:''}</tr>`).join('')}</tbody></table></div>
    <small>按原始 Eₕ 相减后换算，1 Eₕ ≈ ${kjMolPerEh.toFixed(6)} kJ/mol。原值便于复核，末位不代表模型精度。</small>`
}


export function solventEntry(p,boot) {
  const plan=p.plans?.find(x=>x.id===p.selected_plan_id)
  if(plan?.id!=='xtb-alpb'||!plan.ready||!validOrder(boot?.alpb_solvents,[plan.solvent],1)) return ''
  const n=p.media_runs?.length
  return `<div class="pane sv-entry row between wrap">
    <div><h3>多介质对照</h3>
    <small>选 2–8 种介质，共用一个气相参照。固定输入构型，独立于原配对。可只下载输入。</small></div>
    <div class="row wrap">${n?btn('go','查看 '+n+' 批','history','text','data-i="3"'):''}
      ${btn('solventOpen','选择介质','layers','outline','aria-haspopup="dialog"')}</div>
  </div>`
}

const status={success:'完成',failed:'失败',cancelled:'已取消',skipped:'未执行'}
export function solventHistory(p,boot) {
  const runs=p.media_runs,labels=boot?.alpb_solvents
  if(p.selected_plan_id!=='xtb-alpb'||!Array.isArray(runs)||!runs.length) return ''
  const counts=new Map()
  for(const h of runs) counts.set(h?.run_id,1+(counts.get(h?.run_id)||0))
  const rows=runs.map((h,i)=>{
    const available=validOrder(labels,h?.solvents)&&typeof h.run_id==='string'&&/^[0-9a-f]{32}$/.test(h.run_id)&&
      counts.get(h.run_id)===1&&['success','failed','cancelled'].includes(h.status)&&h.complete===(h.status==='success')
    if(!available) return `<p>第 ${i+1} 批记录不完整，请核对项目原件。</p>`
    const date=new Date(h.started_at)
    return `<div class="row between wrap sv-batch">
      <div><strong>第 ${i+1} 批 · 气相与${allNames(labels,h.solvents)}</strong>
        <small>${Number.isFinite(date.getTime())?esc(date.toLocaleString('zh-CN')):''}　${esc(h.run_id.slice(0,8))} · ${status[h.status]} ${esc(h.completed)} / ${esc(h.point_count)} 点</small></div>
      ${btn('solventView',h.complete?'核对结果':'查看诊断',h.complete?'profile':'warn','outline',
       `data-i="${i}" aria-haspopup="dialog" aria-label="第 ${i+1} 批${h.complete?'核对结果':'查看诊断'}"`)}
    </div>`
  }).reverse()
  return `<section class="pane sv-history"><div class="row between wrap">
    <h2>多介质对照 · GFN2-xTB</h2>${btn('solventOpen','新建对照','plus','text','aria-haspopup="dialog"')}</div>
    ${rows[0]}${rows.length>1?`<details><summary>较早批次（${rows.length-1}）</summary>${rows.slice(1).join('')}</details>`:''}
    </section>`
}

const summary=v=>`${esc(v.system_name)} · ${v.atom_count} 个原子 · 总电荷 ${signed(v.charge)} e · 多重度 ${v.multiplicity}`
function limitations(v) {
  const ion=v.charge?'带电体系需另核电势参考、反离子和显式配位壳层。':''
  return `<details><summary>标准态、模型边界与下一步</summary>
    <p>${modelLimit}</p><p>隐式模型没有显式溶剂的取向、局域氢键或配体交换信息。${ion}整体取向也可能带来细小数值差异。</p>
    <p>可用其他合理构象重复同一组介质，检查变化方向是否一致。差异很小时，先核对收敛和输入取向，避免解读末位。</p>
    ${warnings(v.warnings)}
  </details>`
}

function provenance(labels,v) {
  const versions=v.versions
  return `<details class="sv-provenance"><summary>原始 XYZ、计算设置与来源</summary>
    <small>${summary(v)} · 坐标单位 Å</small>
    <small>气相 GFN2-xTB 与 ALPB · ${esc(v.basis)} · gsolv　${modelLimit}</small>
    <small>每点独立自洽 · accuracy ${v.accuracy} · 最多 ${v.max_iter} 轮 · 电子占据温度 ${v.electronic_temperature_k} K · ${v.threads} 线程 · 整批上限 ${v.timeout} 秒</small>
    <small>MolWeave ${esc(v.version)} · ${versions?`tblite ${esc(versions.tblite)} · Python ${esc(versions.python)} · NumPy ${esc(versions.numpy)}`:'要求 tblite '+esc(v.tblite_version)}</small>
    <small>原配对介质 ${solventName(labels,v.project_solvent)} · 多介质批次 ${esc(v.run_id)}</small>
    <pre tabindex="0" aria-label="本批共同 XYZ">${esc(v.xyz)}</pre>
    <small>以下指纹均为 SHA-256</small>
    <code>原输入　${esc(v.source_sha256)}</code><code>XYZ　${esc(v.sha256)}</code>
    ${v.media.map((id,i)=>`<code>${symbol(i+1)} ${esc(id)}　${esc(v.input_sha256[id])}</code>`).join('')}
  </details>`
}

export function previewHTML(labels,v) {
  return `<div class="sv-review">
    <div class="sv-geometry">${sceneHTML()}<small>所有点使用同一几何和取向。坐标以 Å 计，连线按距离示意。</small></div>
    <div class="stack">
      <div class="row between wrap"><h3>${v.point_count} 次独立单点</h3>${btn('solventEdit','返回调整','edit','text')}</div>
      <small>${summary(v)}</small>
      <div class="sv-itinerary">${v.media.map((id,i)=>`<span><b>${symbol(i+1)}</b>${solventName(labels,id)}</span>`).join('')}</div>
      <div><strong>气相 → 各介质 · 串行上限 ${v.timeout} 秒</strong>
        <small>GFN2-xTB · tblite ${esc(v.tblite_version)} · ALPB / gsolv · 精度参数 0.1，最多 250 轮，电子温度 300 K。任一点失败即停止，不给整批差值。</small></div>
      <small>${reading}</small>
      ${warnings(v.warnings.filter(w=>w.includes('配额')))}
      ${limitations(v)}
      ${provenance(labels,v)}
      <div>${btn('solventInputs','下载输入 ZIP','download','outline')}
        <small>含结构坐标、电荷与每点输入。可在相同环境核对复算。</small></div>
      ${v.ready?`<label class="check"><input type="checkbox" id="sv-consent">已核对本批介质、结构及电子态，同意本机 tblite 仅执行这 ${v.point_count} 次单点，并保存结果。</label>
        <div class="row end wrap">${btn('close','取消','','outline')}${btn('solventRun','运行本批','play','primary','disabled')}</div>`:
        '<p>当前仅供预览和下载。请核对本机 tblite 0.8.0 设置与项目剩余配额，再重新预览。</p>'+xtbSetup}
    </div>
  </div>`
}


function forceData(atoms,p) {
  const i=p.max_force_atom
  return `<small>最大 |F|　${rounded(p.max_force_eh_bohr)} Eₕ/bohr · ${esc(atoms[i-1].element)}${i}</small>
    <details class="sv-atoms"><summary>逐原子力与部分电荷</summary>
    <small>按输入原子序号。力为能量负梯度（Eₕ/bohr），q 为部分电荷（e）。部分电荷依赖模型，不能直接当作形式电荷。</small>
    <small class="sv-scroll-tip">可左右滚动表格查看各列。</small>
    <div class="sv-table" role="region" aria-label="逐原子力与部分电荷" tabindex="0"><table>
      <thead><tr><th scope="col">原子</th><th scope="col">|F|</th><th scope="col">q</th><th scope="col">Fx</th><th scope="col">Fy</th><th scope="col">Fz</th></tr></thead>
      <tbody>${atoms.map((a,j)=>{
       const f=p.force_vectors_au[j],q=p.atomic_charges_e[j]
       return `<tr ${j===i-1?'class="sv-sel"':''}><th scope="row">${esc(a.element)}${j+1}</th>${[Math.hypot(...f),q,...f].map(n=>`<td title="${n}">${rounded(n)}</td>`).join('')}</tr>`
      }).join('')}</tbody>
    </table></div></details>`
}

export function pointHTML(labels,v,ref,index,atoms) {
  const p=v.points[index],gas=p.delta_kj_mol
  const delta=(p.energy_eh-v.points[ref].energy_eh)*kjMolPerEh
  return `<div class="sv-readout">
      <small>${symbol(index+1)}　${solventName(labels,p.medium)}</small>
      <div><strong id="sv-number">${value(delta)}</strong> kJ/mol</div>
      <b>${medium(labels,p.medium)} − ${medium(labels,v.media[ref])}</b>
      <small>${index===ref?'当前点作为零参照。':delta===0?'两点原始总能相同。':`本点模型总能比参照${delta>0?'高':'低'}。`}</small>
    </div>
    <small>本点总能　${p.energy_eh} Eₕ</small>
    <small>参照总能　${v.points[ref].energy_eh} Eₕ</small>
    <small>相对气相　${value(gas)} kJ/mol</small>
    ${Number.isInteger(p.scf_steps)?`<small>电子自洽　${p.scf_steps} 轮</small>`:''}
    ${forceData(atoms,p)}`
}

function diagnostics(v,labels) {
  return `<section>
    <h3>${status[v.status]} · 已完成 ${v.completed} / ${v.point_count} 点</h3>
    ${warnings([v.message||'本批未完成，已保留诊断。'])}
    <p>本批只供排查，不作介质间比较。请检查输入、电子态和引擎设置，再重新预览完整批次。</p>
    ${v.points.map((p,i)=>`<div class="sv-diagnosis"><strong>${symbol(i+1)} · ${solventName(labels,p.medium)}　${status[p.status]}</strong>
      <small>${p.status==='success'?p.energy_eh+' Eₕ · ':''}${esc(p.message)}</small></div>`).join('')}
  </section>`
}

export function resultsHTML(labels,v) {
  return `<div class="stack">
    <div><h3>${summary(v)}</h3><small>GFN2-xTB · ALPB / gsolv · tblite ${esc(v.tblite_version)} · 批次 ${esc(v.run_id.slice(0,8))}</small></div>
    ${warnings(v.warnings.filter(w=>w.includes('分数占据')))}
    ${v.complete?`<div class="sv-reader">
      <div>
        <label class="sv-ref">参照点<select id="sv-reference">${v.media.map((id,i)=>option(id,symbol(i+1)+'　'+(id==='gas'?'气相':labels[id]),v.media[0])).join('')}</select></label>
        <div id="sv-chart"></div><span id="sv-live" role="status"></span>
      </div>
      <section class="sv-detail" id="sv-point"></section>
    </div>
    <div><small>ΔE = 本点模型总能 − 参照点模型总能。默认取 ALPB 减气相。${reading}</small></div>
    <details id="sv-energies"><summary>各点原始总能与差值</summary><div id="sv-values"></div></details>`:diagnostics(v,labels)}
    ${provenance(labels,v)}
    ${limitations(v)}
    <div class="row between wrap sv-export">
      <small id="sv-scope"></small>
      ${btn('solventDownload',v.complete?'下载本批 ZIP':'下载诊断 ZIP','download','primary')}
    </div>
  </div>`
}

export function valuesHTML(labels,v,ref,index) {
  return energyTable(labels,v.media,v.points,ref,index)
}
