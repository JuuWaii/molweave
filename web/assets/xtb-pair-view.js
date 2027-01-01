import { $, $$, btn, esc } from './ui.js'
import { Scene, sceneHTML } from './scene.js'
import { modeRows } from './xtb-thermo-view.js'

const number=n=>n===0?'0':Math.abs(n)<.00001||Math.abs(n)>=1e6?n.toExponential(6):n.toFixed(6)
const signed=n=>(n>0?'+':'')+number(n)
const warnings=items=>items.length?`<ul class="xt-risk">${items.map(text=>`<li>${esc(text)}</li>`).join('')}</ul>`:''
const delta=(v,key)=>v.rows.find(row=>row.key===key).delta

function breakdown(v) {
  const parts=[['模型能量',delta(v,'model')],['焓校正（含 ZPE）',delta(v,'h')],['熵项 −TΔS',delta(v,'minus_ts')]]
  const max=Math.max(...parts.map(([,n])=>Math.abs(n)))
  const total=delta(v,'model_g')
  return `<div class="xp-overview">
    <div class="row between wrap"><b>模型 + G 校正 · B − A</b>
      <strong id="xp-g">${signed(total)} kJ/mol</strong></div>
    <small>三项相加得到上面的差值，左负右正，单位 kJ/mol。</small>
    ${parts.map(([name,value])=>{
      const width=max?Math.abs(value)/max*99:0
      return `<div class="xp-contribution"><span>${name}</span>
        <svg viewBox="0 0 200 16" preserveAspectRatio="none" aria-hidden="true">
          <rect x="${value<0?100-width:100}" y="3" width="${width}" height="10" rx="2" class="${value<0?'xp-minus':'xp-plus'}"/>
          <path d="M100 0v16" stroke="currentColor"/>
        </svg><b>${signed(value)}</b></div>`
    }).join('')}
    <small>正值表示 B 较高，负值表示 B 较低。比较的是给定气相模型；同计量、同温同分压时，共同的分压贡献抵消。</small>
  </div>`
}
function values(v) {
  return `<details id="xp-values"><summary>逐项核数 · A、B 与 B − A</summary>
    <small>U、H、G 校正已含一次 ZPE。模型 + G 的差 = 模型能量差 + H 校正差 − TΔS。熵用 J/(mol·K)，换成能量时除以 1000。差值由原始数值计算，请勿用屏幕舍入值相减。</small>
    <div class="comparison-table table-scroll" role="region" tabindex="0" aria-label="两份模型能量、校正与差值">
      <table><thead><tr><th scope="col">量与单位</th><th scope="col">A</th><th scope="col">B</th><th scope="col">B − A</th></tr></thead>
        <tbody>${v.rows.map(r=>`<tr data-xp-value="${r.key}"><th scope="row">${esc(r.label)}<small>${esc(r.unit)}</small></th>
          <td data-name="A" title="${r.a}">${r.key==='model_eh'?r.a:number(r.a)}</td>
          <td data-name="B" title="${r.b}">${r.key==='model_eh'?r.b:number(r.b)}</td>
          <td data-name="B − A" title="${r.delta}">${r.key==='model_eh'?(r.delta>0?'+':'')+r.delta:signed(r.delta)}</td></tr>`).join('')}</tbody>
      </table></div>
    <small>本次 1 Eh = ${v.eh_to_kj_mol} kJ/mol。完整精度见报告的 comparison.json。</small>
  </details>`
}
export function evidence(v,side,name,prefix='xp') {
  const s=v.source
  return `<details id="${prefix}-${side}" class="xp-evidence" ${v.ready?'':'open'}>
    <summary>${side} · ${esc(name)} · ${esc(s.run_id)}</summary>
    <small>${v.atom_count} 原子 · ${v.linear?'线性':'非线性'} · 电荷 ${s.charge} · 多重度 ${s.multiplicity} · σ = ${v.conditions.symmetry_number}
      <br>精细松弛 ${esc(s.source_run_id)} · 频率 ${esc(s.recorded_at)}
      <br>原版本 ${esc(s.source_version)} · tblite ${esc(s.tblite_version)} · 电子占据展宽 ${esc(s.electronic_temperature_k)} K
      <br>末态 SHA-256 <code>${s.geometry_sha256}</code><br>原件联合摘要 <code>${s.source_sha256}</code></small>
    ${warnings([...v.blockers,...v.warnings])}
    ${!v.ready?modeRows(v,prefix+'-modes-'+side):''}
    ${sceneHTML()}
    <small>${side} 的原始编号和末态坐标（Å），方向键旋转，选表中两个编号测距。图中不推断化学键。两个视图独立居中，比例和取向可能不同。</small>
    <div class="comparison-table table-scroll" role="region" tabindex="0" aria-label="${side} 原子、质量和坐标">
      <table><thead><tr>${['编号','元素','质量 u','X / Å','Y / Å','Z / Å'].map(text=>`<th scope="col">${text}</th>`).join('')}</tr></thead>
        <tbody>${v.atoms.map(a=>`<tr><th scope="row">
            <button type="button" data-xp-atom="${a.index}" aria-label="${side} 测距，选第 ${a.index} 号 ${esc(a.element)}">${a.index}</button>
          </th><td>${esc(a.element)}</td><td>${a.mass_amu}</td>
          ${a.xyz_angstrom.map(n=>`<td>${n}</td>`).join('')}</tr>`).join('')}</tbody>
      </table>
    </div>
    ${v.ready?modeRows(v,prefix+'-modes-'+side):''}
  </details>`
}
export function pairReport(v,nameA,nameB) {
  const t=v.a.conditions
  return `<h3 tabindex="-1">${v.ready?'构型对照 · B − A':'仅显示诊断 · 不给差值'} · ${esc(v.formula)}</h3>
    <div id="xp-basis">
      <strong>${t.temperature_k} K · ${t.pressure_kpa} kPa · GFN2-xTB</strong>
      ${[['A',nameA,v.a],['B',nameB,v.b]].map(([side,name,data])=>`<small>${side} · ${esc(name)} · ${esc(data.source.run_id)} · σ = ${data.conditions.symmetry_number}</small>`).join('')}
    </div>
    ${v.identical_geometry?'<p class="xt-risk">两份末态原子点集相同，不能视为发现了新构型。</p>':''}
    ${warnings([...v.blockers,...v.warnings])}
    ${v.ready?breakdown(v)+values(v):''}
    <p>请分别展开 A 和 B 核对结构、键连和角度。组成相同不能证明是同一分子，也不能证明构型不同。两侧编号各自独立，不按行号配对等价原子。</p>
    ${evidence(v.a,'A',nameA)}${evidence(v.b,'B',nameB)}
    <div class="row wrap">
      ${btn('xtbPathOpen','用两份末态准备路径','orbit','outline','aria-haspopup="dialog"')}
      <small>关闭本次对照，重新核对两份几何。限同序同键连的中性单重态，4–32 个 H、C、N、O、F 原子。</small>
    </div>
    <small>基准是归档模型能量，不能替代零温从头算电子能或实验标准生成量。气相 RRHO 初筛不能确定势垒、丰度、稳定性、溶液或实验结果。</small>
    ${v.ready?`<div id="xb-entry" class="row wrap">
      ${btn('xtbRefineOpen','用 PBE0 复核','profile','outline')}
      <small>保留两份 xTB 末态，只换电子能。先看设置，再决定是否运行。</small>
    </div>
    <div id="xt-save" class="stack">
      <label class="check"><input id="xt-confirm" type="checkbox">我已核实两份结构适合比较，确认保存含两份坐标、质量、振型、运行号和来源摘要的报告。</label>
      <div class="row wrap">${btn('xtbPairDownload','下载对照 ZIP','download','outline','disabled')}
        <small>离线 HTML、JSON、CSV 和校验 · 10 分钟内限一次</small></div>
    </div>`:''}`
}

export function pairScenes(root,v,prefix='xp') {
  const scenes=[]
  for(const side of ['A','B']) {
    const node=$('#'+prefix+'-'+side,root)
    const setup=()=>{
      if(!node.open||!root.contains(node)) return
      node.removeEventListener('toggle',setup)
      const place=$('.scene',node)
      place.setAttribute('aria-label',side+' 末态结构')
      // No separate image download or inferred bonds. Only the checked report is shared.
      for(const el of $$('.scene-view,[data-act=saveImage]',place)) el.hidden=true
      const scene=new Scene(place)
      scenes.push(scene)
      const atoms=v[side.toLowerCase()].atoms.map(({element,xyz_angstrom:[x,y,z]})=>({element,x,y,z}))
      scene.set({atoms},side+' · 末态','','')
      scene.labels=atoms.length<=12
      node.addEventListener('click',e=>{
        const button=e.target.closest('[data-xp-atom]')
        if(!button) return
        scene.measuring=true
        scene.pickIndex(Number(button.dataset.xpAtom)-1)
        scene.request()
        button.focus({preventScroll:true})
      })
      scene.zoom=.9
      scene.request()
    }
    node.addEventListener('toggle',setup)
    setup()
  }
  return ()=>scenes.forEach(scene=>scene.destroy())
}
