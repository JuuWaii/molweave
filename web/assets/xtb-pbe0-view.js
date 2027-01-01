import {btn,esc} from './ui.js'
import {evidence} from './xtb-pair-view.js'

const signed=n=>(n>0?'+':'')+(n===0?'0':Math.abs(n)<1e-5?n.toExponential(6):n.toFixed(6))
const delta=(v,key)=>v.rows.find(row=>row.key===key).delta
const heading=s=>`<h3 tabindex="-1">${esc(s)}</h3>`
const scope=`<small>气相闭壳层，固定 GFN2-xTB 末态。PBE0 杂化泛函用于检查电子能差对方法的敏感性。不再优化，不算 DFT 频率，不加溶剂、色散修正或密度拟合。</small>`
const historyLink=()=>btn('xbHistory','重新读取记录','history','outline')

function inputs(v,review) {
  const t=v.a.conditions
  return `<div class="xb-summary">
    <strong>${esc(v.formula)} · ${t.temperature_k} K · 分压 ${t.pressure_kpa} kPa</strong>
    ${['a','b'].map(k=>{
      const side=v[k],label=k.toUpperCase()
      return `<small>${label} · ${review?esc(review['name'+label])+' · ':''}${esc(side.source.run_id)} · σ = ${side.conditions.symmetry_number} · 末态 ${esc(side.source.geometry_sha256.slice(0,12))}</small>`
    }).join('')}
    <small>T、p 和 σ 只用于 xTB 热校正。差值始终取 B − A。</small>
  </div>`
}

function settings(v) {
  const s=v.settings
  return `<div class="xb-settings"><strong>RKS PBE0 / ${esc(s.basis)} · ${v.electrons} 电子 · ${v.basis_functions} 个球基函数</strong>
    <small>PySCF ${esc(s.pyscf_version)} · 积分网格 level ${s.grid_level} · SCF 收敛阈值 ${s.conv_tol} · 每点最多 ${s.max_cycle} 轮</small>
    <small>单线程依次算 A、B 两点，每点限 ${s.max_seconds} 秒，内存软预算 ${s.max_memory_mb} MB。</small></div>`
}

export function setup(review) {
  const {v,nameA,nameB}=review
  return `${heading('用 PBE0 复核电子能差')}
    ${inputs(v,review)}
    ${scope}
    <div class="xb-sources">
      ${evidence(v.a,'A',nameA,'xb')}${evidence(v.b,'B',nameB,'xb')}
    </div>
    <small>仅中性单重态，末态任意两原子至少相距 0.5 Å。限 2–12 个 H、C、N、O、F 原子，最多 60 电子、240 个球基函数。请分别展开核对键连、构型和原子顺序，不能按两侧行号推断对应。</small>
    ${v.identical_geometry?'<strong class="xt-risk">末态原子点集相同，请确认没有重复选取。</strong>':''}
    <label>本次两点共用的基组<select id="xb-basis" aria-describedby="xb-options">
      <option value="">请选择基组</option><option>def2-SVP</option><option>def2-TZVP</option>
    </select></label>
    <small id="xb-options">def2-SVP 双 ζ 加极化，适合先做小体系初筛。def2-TZVP 三 ζ 加极化，价层描述更灵活，通常更耗时。两档各需单独授权，不能证明基组收敛。</small>
    <label class="check"><input type="checkbox" id="xb-comparable">我已核对两份结构、电子态与各自的对称数，确认适合比较。</label>
    <div class="row wrap">${btn('xbPreview','预览两点设置','eye','primary','disabled')}
      <small>仅核对本机条件。运行或下载原对照 ZIP 后，再用另一项需重新核对。</small></div>
    <div id="xb-plan" class="stack"></div>`
}

export function plan(v) {
  return `${heading('运行前核对')}${settings(v)}
    <p class="${v.ready?'':'xt-risk'}">${esc(v.detail)}</p>
    <small>两点都收敛并核对通过，才在 A 项目的独立结果区保存输入、SCF 节选、数值与来源凭证。失败只留诊断。B 只读，复查时须保留两边原件。</small>
    ${v.ready?`<label class="check"><input type="checkbox" id="xb-consent">我同意在本机用 ${esc(v.settings.basis)} 依次运行这两个单点，并在 A 保存本批记录。</label>
      <div class="row wrap">${btn('xbRun','运行两个单点','play','primary','disabled')}
      <small>可取消。关闭窗口不会停止已启动的计算。</small></div>`:
      '<small>可以返回气相热化学，继续查看对照或打开「两点复核记录」。</small>'}`
}

export function history(v,id) {
  return `${heading('两点复核记录')}<small>仅列 A 频率 ${esc(id)} 的记录，按各批保存的 B、温度、分压与 σ 复核。两份项目及原件都需保留，无需再运行 PySCF。</small>
    ${v.history.length?v.history.map(r=>`<div class="xb-record">
      <strong>${esc(r.basis)} · B ${esc(r.other_run_id)} · ${r.status==='success'?'待重核':'未完成'}</strong>
      <small>${r.temperature_k} K · ${r.pressure_kpa} kPa · σ(A) ${r.sigma_a} · σ(B) ${r.sigma_b}</small>
      <small>${esc(r.recorded_at)} · 批次 ${esc(r.batch_id)}</small>
      ${r.status==='success'?btn('xbResult','重核原件','eye','outline',
        `data-batch="${r.batch_id}" aria-label="重核 ${esc(r.basis)} 批次 ${r.batch_id} 的原件"`):`<p class="xt-risk">${esc(r.message)}</p>`}
    </div>`).join(''):'<p>还没有这份频率的复核记录。返回后点「比较另一份」，完成对照再选「用 PBE0 复核」。</p>'}
    <div>${historyLink()}</div>`
}

export const progress=()=>`${heading('本机两点计算')}
  <p id="xb-job" role="status">正在提交授权…</p>
  <small>两点都收敛才显示差值。离开后可从 A 的「气相热化学 → 两点复核记录」继续查看。</small>
  <div class="row wrap">${btn('xbCancel','取消本批','','outline','disabled')}<small id="xb-stop" role="status"></small></div>`

export const retry=()=>`<div>${historyLink()}</div>`

function summary(v) {
  const rows=[['xtb','GFN2-xTB'],['pbe0','PBE0 单点']]
  const max=Math.max(...rows.map(([key])=>Math.abs(delta(v,key))))
  return `<div class="xp-overview">
    <div class="row between wrap"><b>PBE0 电子能差 · B − A</b>
      <strong id="xb-delta">${signed(delta(v,'pbe0'))} kJ/mol</strong></div>
    ${rows.map(([key,label])=>{
      const d=delta(v,key),w=max?99*Math.abs(d)/max:0
      return `<div class="xp-contribution"><span>${label}</span>
        <svg viewBox="0 0 200 16" preserveAspectRatio="none" aria-hidden="true">
        <rect x="${d<0?100-w:100}" y="3" width="${w}" height="10" rx="2" class="${d<0?'xp-minus':'xp-plus'}"/>
        <path d="M100 0v16" stroke="currentColor"/></svg><b>${signed(d)}</b></div>`
    }).join('')}
    <small>同一对几何，左负右正（kJ/mol）。换用 PBE0 后，差值改变 <b>${signed(delta(v,'shift'))} kJ/mol</b>。正差表示 B 较高。</small>
  </div>
  <div class="xb-alternatives">
    <div><small>ΔE(PBE0) + xTB ΔZPE</small><strong>${signed(delta(v,'pbe0_zpe'))} kJ/mol</strong></div>
    <div><small>ΔE(PBE0) + xTB ΔG 校正</small><strong>${signed(delta(v,'pbe0_g'))} kJ/mol</strong></div>
  </div>
  <small>两项分别以 PBE0 电子能差为起点。xTB 的 G 校正已经含一次 ZPE，不能再加。组合量仅供气相初筛，不能判定稳定性、势垒、丰度或实验结果。</small>`
}

function readings(v) {
  return `<details id="xb-values"><summary>逐项核数 · A、B 与 B − A</summary>
    <small>1 Eh = ${v.eh_to_kj_mol} kJ/mol。改变幅度为 PBE0 的差减去 xTB 的差。复算时请用 ZIP 内完整精度的原值。</small>
    <div class="comparison-table table-scroll" role="region" tabindex="0" aria-label="两层方法的原值与差量">
    <table><thead><tr><th scope="col">量与单位</th><th scope="col">A</th><th scope="col">B</th><th scope="col">B − A</th></tr></thead>
    <tbody>${v.rows.map(r=>`<tr data-xb-value="${r.key}"><th scope="row">${esc(r.label)}<small>${esc(r.unit)}</small></th>
      ${['a','b','delta'].map((k,i)=>`<td data-name="${['A','B','B − A'][i]}" title="${r[k]??''}">${r[k]===null?'—':
        r.unit==='Eh'?(i===2&&r[k]>0?'+':'')+r[k]:i===2?signed(r[k]):r[k].toFixed(6)}</td>`).join('')}</tr>`).join('')}
    </tbody></table></div></details>`
}

function diagnostics(v) {
  return `<details><summary>两点均已收敛 · SCF 轨迹、输入与输出摘要</summary>
    ${settings(v)}
    <small>批次记录 SHA-256 <code>${v.record_sha256}</code></small>
    ${v.points.map(p=>`<div class="xb-record">
      <strong>${p.side} · ${p.energy_eh} Eh · ${p.cycles} 轮</strong>
      <small>网格 ${p.grid_points} 点 · Tr(DS) ${p.trace_ds}<br>PySCF ${esc(p.versions.pyscf)} · NumPy ${esc(p.versions.numpy)} · SciPy ${esc(p.versions.scipy)} · Libxc ${esc(p.versions.libxc)}</small>
      <small>输入 SHA-256 <code>${p.input_sha256}</code><br>输出节选 SHA-256 <code>${p.output_sha256}</code><br>数值记录 SHA-256 <code>${p.result_sha256}</code></small>
      <details><summary>各轮能量（Eh）</summary><ol tabindex="0">${p.scf_history_eh.map(e=>`<li>${e}</li>`).join('')}</ol></details>
    </div>`).join('')}
  </details>`
}

export function result(v) {
  return `${heading('RKS PBE0 / '+v.settings.basis+' // GFN2-xTB')}
    ${inputs(v)}${summary(v)}
    ${readings(v)}${diagnostics(v)}${scope}
    ${v.warnings?.length?`<ul class="xt-risk">${v.warnings.map(w=>`<li>${esc(w)}</li>`).join('')}</ul>`:''}
    ${evidence(v.a,'A','归档末态','xb')}${evidence(v.b,'B','归档末态','xb')}
    <small>机理谱 ${esc(v.version)} · ${esc(v.recorded_at)} · 批次 ${esc(v.batch_id)}。两边编号各自独立，请另核键连与构型身份。</small>
    <div id="xb-save" class="stack">
      <label class="check"><input type="checkbox" id="xb-share">我同意保存两份坐标、运行号、计算输入输出证据、热校正和来源摘要。</label>
      <div class="row wrap">${btn('xbDownload','下载复核 ZIP','download','primary','disabled')}
        <small>离线 HTML、CSV、JSON 与校验 · 10 分钟内限一次</small></div>
    </div>
    <div>${historyLink()}</div>`
}
