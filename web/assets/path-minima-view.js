import { $, $$, esc, warnings } from './ui.js'
import { fmt, pathButton } from './path-neb-view.js'
import { model } from './path-seed-view.js'
import { sceneHTML } from './scene.js'

export const button=pathButton('pm')
const side=s=>s.sign<0?'负侧':'正侧'
const landing=(s,ref)=>side(s)+(ref?' · 接近 '+ref:' · 对应未定')
const status={positive:'可靠正曲率',negative:'显著负模',uncertain:'暂不判定'}
const wave=x=>fmt(x,3)+(x<0?'（虚频）':'')
const label=x=>x<0?'负向':x>0?'正向':'原位'
const scope='仅检查气相 GFN2-xTB 模型下的局部振动曲率。未做 IRC 或热修正，不能确认构象连接、自由能、活化能或速率。'
const phase={check:'重核两侧松弛原件',negative:'负侧末态',positive:'正侧末态',audit:'核对两个步长与全部模式'}
const tile=(title,body)=>`<div><small>${title}</small><b>${body}</b></div>`
const axes=['x','y','z']
const amplitude=.15

export function plan(v,d) {
  const c=v.config
  return `<div class="ps-band"><strong>两侧都已收敛，还要检查末态附近有没有下降方向。</strong>
    <small>${esc(d.verdict.replace(/。$/,''))}。正负侧按峰顶振型区分，和 A、B 没有固定对应。</small></div>
    <div class="ps-values">${d.sides.map((s,i)=>{
      const f=s.trajectory.at(-1)
      return tile(landing(s,d.assignment?.[i]),'接受步 '+s.steps+'<small>'+f.energy_eh+' Eh</small><small>最大原子力 '+fmt(f.max_force_eh_bohr,7)+' Eh/Bohr</small>')
    }).join('')}</div>
    <p>原峰顶第 ${c.peak_index} 帧 · 每侧 ${c.atoms_count} 个原子。沿用同一气相中性单重态与 GFN2-xTB。在两个末态分别复算能量、真力，用 0.005 和 0.010 Å 中心差分求振动频率。</p>
    <strong>每侧 ${c.max_evaluations_per_side} 次梯度求值，合计 ${c.max_evaluations} 次 · ${c.threads} 线程 · 限时 ${c.timeout_s} 秒</strong>
    <small>本机 ${esc(c.engine)}。${scope}</small>
    <details><summary>两侧原件与记录预算</summary>
      <p>每侧求值记录上限 ${c.max_log_bytes_per_side.toLocaleString('zh-CN')} B。先后核对同一条本机路径的两侧末步，不接受报告 ZIP 作为计算输入。</p>
      ${d.sides.map(s=>`<small>${side(s)}松弛日志 SHA-256　<code>${s.log_sha256}</code></small>`).join('')}
    </details>
    ${v.runnable?`<div class="ps-ack">
      <label class="check"><input id="pm-consent" type="checkbox" autocomplete="off">我已核对两个末态和总开销，同意在本机计算这两份频率。</label>
      <small>本次授权 ${v.expires_in} 秒内有效，受原路径期限限制。运行中关闭将请求取消。结果仅临时保留，请及时下载。</small>
      ${button('start','开始核对末态频率','play','primary','disabled')}</div>`:
      `<p class="ps-risk" role="alert">${esc(v.reason)} 请返回两侧松弛，仍可重核和下载原报告。</p>`}`
}

export function progressLine(j) {
  const p=j.progress
  return `<strong>${j.status==='canceling'?'正在取消':phase[p.phase]}</strong> · 已求值 ${p.evaluations} 次${p.side_evaluations?'（本侧 '+p.side_evaluations+' 次）':''}
    <small>${esc(j.message)}</small>`
}

function diagnostics(r) {
  const c=r.config
  return `<details><summary>怎样判断正曲率、负模与不确定性？</summary>
    <p>先检查末态最大原子力不超过 ${c.max_force_eh_bohr} Eh/Bohr。按自然质量加权，去掉整体平移、转动，只看振动子空间。两档均可靠且振动曲率全为正，才支持接近局部极小值。</p>
    <p>负号表示虚频。任一步长的绝对波数低于 ${c.soft_cm1} cm⁻¹ 视为软模，微小曲率容易受数值误差影响。稳定的显著负模提示仍有下降方向。对照两档符号和频差，允许的差值为 ${c.absolute_tolerance_cm1} cm⁻¹ 与细步长绝对波数的 ${100*c.relative_tolerance}% 中较大者。</p>
    <p>两档合看时，相邻波数区间的间隔小于 ${c.min_separation_cm1} cm⁻¹ 时按组核对，防止模式换序。组内只对照有序波数和质量加权子空间，不强行逐列配对。子空间重合要求至少 ${c.min_overlap}，用于筛查振型混合。阈值按未舍入数值判断。</p>
    ${r.limits.map(t=>`<p>${esc(t)}</p>`).join('')}</details>
    <details><summary>重算中心、原始来源和求值记录 · 共 ${r.evaluations} 次</summary>
      <p>气相 GFN2-xTB · ${esc(c.engine)} · ${c.atoms_count} 个原子 · 原峰顶第 ${c.peak_index} 帧。中心与原末步能量差绝对值上限 ${c.center_energy_tolerance_eh} Eh，梯度分量差上限 ${c.center_gradient_tolerance_eh_bohr} Eh/Bohr。</p>
      ${r.sides.map((s,i)=>`<p><b>${side(s)} · 接受步 ${s.step}</b> · ${s.evaluations} 次求值 · ${s.linear?'线性':'非线性'}，投影去除 ${s.rigid_modes} 个刚体模式。</p>
        <small>原末步 ${s.source_energy_eh} Eh　中心复算 ${s.energy_eh} Eh</small>
        <small>最大原子力 ${s.max_force_eh_bohr} Eh/Bohr · 最大梯度分量差 ${s.gradient_difference_eh_bohr} Eh/Bohr</small>
        <small>松弛日志 SHA-256　<code>${c.descent_log_sha256[i]}</code></small>
        <small>频率输入 SHA-256　<code>${s.input_sha256}</code></small>
        <small>频率日志 SHA-256　<code>${s.log_sha256}</code></small>`).join('')}
    </details>`
}

export function frequencyView(r) {
  return `<div class="${r.both_positive?'ps-band':'ps-risk'}"><strong>${esc(r.verdict)}</strong>
      <small>${r.matched?'A、B 对应沿用松弛时的相似性筛查。':'两侧与 A、B 的配对仍未确定。'}频率不决定配对。${scope}</small></div>
    <div class="pd-sides" role="group" aria-label="选择查看哪一侧末态">
      ${r.sides.map((s,i)=>`<button type="button" class="outline" data-pm-side="${i}">
        <b>${landing(s,s.reference)} · ${status[s.status]}</b>
        <span>最低 ${s.lowest_cm1.map(wave).join(' / ')} cm⁻¹</span>
        <span>残余最大原子力 ${fmt(s.max_force_eh_bohr,7)} Eh/Bohr</span>
        <span>虚频 ${s.negative_counts.join(' / ')} · 软模 ${s.soft_counts.join(' / ')} · 待定 ${s.modes.filter(m=>m.status==='uncertain').length} 模</span>
      </button>`).join('')}
    </div>
    <small>波数与计数按 0.005 / 0.010 Å 步长并列。软模和虚频可重叠，待定按两档合判。选择一侧查看原因和振型，两侧的模式号各自从低到高排序。</small>
    <div id="pm-side-note" aria-live="polite"></div>
    <div class="ps-player pm-view">
      <div class="ps-read">
        <div class="pm-menus"><label>筛选模式<select id="pm-filter"></select></label><label>模式 · cm⁻¹<select id="pm-mode"></select></label></div>
        ${sceneHTML()}
        <div class="ps-track" role="group" aria-label="当前模式的位移方向">
          ${[-1,0,1].map(x=>`<button type="button" data-pm-sign="${x}">${label(x)}</button>`).join('')}
        </div>
        <small>方向键旋转，0 复位。位移仅示意，最大单原子位移 ${amplitude} Å。振型符号可整体翻转，与松弛的正负侧无关。</small>
      </div>
      <div class="ps-read">
        <div id="pm-read" class="ps-read" role="status"></div>
        <label>显示哪档振型<select id="pm-step"><option value="fine">细步长 · 0.005 Å</option><option value="coarse">粗步长 · 0.010 Å</option></select></label>
      </div>
    </div>
    <details><summary id="pm-coords-title"></summary><div class="ps-xyz" id="pm-coords"></div></details>
    ${diagnostics(r)}`
}

export function minimaView(r,seed,expires) {
  return `${frequencyView(r)}
    <div class="ps-ack">
      <label class="check"><input id="pm-share" type="checkbox" autocomplete="off">确认下载两份末态 XYZ、梯度求值、双步长矩阵、完整模式与结论、离线报告和一份原两侧松弛 ZIP。</label>
      <small>含结构和原始记录，内含的两侧松弛 ZIP 最大 32 MiB。分享前请核实权限。${expires} 秒内可下载一次。返回可单独重核并保存两侧松弛报告。</small>
      <div class="row wrap">${button('save','下载末态频率 ZIP','download','primary','disabled')}${button('review','重核原件','reset','text')}</div>
      <button type="button" class="text" id="pm-replay" data-act="pathReplay" hidden>离开本次计算，另选末态频率 ZIP 核对</button>
    </div>`
}

export function modeRead(m) {
  const [a,b]=m.group
  return `<strong>模式 ${m.index} · ${status[m.status]}</strong>
    <div class="ps-values">${tile('0.005 Å · cm⁻¹',wave(m.frequency_cm1))}${tile('0.010 Å · cm⁻¹',wave(m.coarse_cm1))}</div>
    <small>两档波数差绝对值 ${fmt(m.delta_cm1,4)} cm⁻¹ · ${m.stable?'步长核对通过':'步长稳定性待核'}</small>
    ${a===b?`<small>质量加权振型绝对重合 ${fmt(m.overlap,5)}</small>`:
      `<small>近简并组 ${a}–${b} · 子空间重合（最大主角的余弦） ${fmt(m.overlap,5)}。同一序号只表示组内排序，不认定两档是同一个振型。</small>`}
    ${warnings(m.reasons)}`
}

// Keep the original ordinal in every view, including mixed-sign spectra.
export function modeFilters(modes) {
  const filters=new Map([['',{label:'全部',rows:modes}]])
  for(const [key,label] of Object.entries(status)) {
    const rows=modes.filter(m=>m.status===key)
    if(rows.length&&rows.length<modes.length) filters.set(key,{label,rows})
  }
  if(modes.length>12) for(let start=0;start<modes.length;start+=12) {
    const rows=modes.slice(start,start+12)
    filters.set('from-'+rows[0].index,{label:'序号 '+rows[0].index+'–'+rows.at(-1).index,rows})
  }
  return filters
}

export function viewer(root,r,seed) {
  const get=id=>$('#pm-'+id,root),sides=$$('[data-pm-side]',root),signs=$$('[data-pm-sign]',root)
  const mode=get('mode'),filter=get('filter'),step=get('step')
  const scene=model($('.scene',root),{frames:r.sides,bonds:seed.bonds})
  let s,filters
  function draw(sign=0) {
    const m=s.modes[Number(mode.value)-1],fine=step.value==='fine'
    const vector=fine?m.vector:m.coarse_vector
    const atoms=s.atoms.map((a,i)=>{
      const atom={...a}
      axes.forEach((k,j)=>{atom[k]+=sign*amplitude*vector[i][j]})
      return atom
    })
    const marked=s.atoms.filter((a,i)=>Math.hypot(...vector[i])>=1-1e-7)
    scene.data.atoms=atoms
    scene.highlight(marked.map(a=>a.index-1))
    const title=side(s)+' · 模式 '+m.index+' · '+(fine?'细':'粗')+'步长 · '+label(sign)
    scene.canvas.setAttribute('aria-label',title+'，方向键旋转，加减键缩放，0 复位')
    get('read').innerHTML=modeRead(m)+`<small>${title}。振幅最大的是 ${marked.map(a=>esc(a.element)+a.index).join('、')}。</small>`
    get('coords-title').textContent=title+' · 示意坐标（Å）、质量和振型分量'
    get('coords').innerHTML=atoms.map((a,i)=>`<div><b>${esc(a.element)}${a.index}</b>
      <span><span>${r.masses_amu[i]} u</span>${axes.map(k=>`<span>${k}　${a[k]}</span>`).join('')}
      <span>归一振型（x, y, z）　${vector[i].join('，')}</span></span></div>`).join('')
    for(const b of signs) b.setAttribute('aria-pressed',String(+b.dataset.pmSign===sign))
  }
  function populate() {
    const {rows}=filters.get(filter.value)
    mode.innerHTML=rows.map(m=>`<option value="${m.index}">${m.index} · ${wave(m.frequency_cm1)}</option>`).join('')
    draw()
  }
  function select(i) {
    s=r.sides[i]
    for(const b of sides) b.setAttribute('aria-pressed',String(+b.dataset.pmSide===i))
    get('side-note').innerHTML=`<strong>${side(s)} · ${esc(s.verdict)}</strong>
      <small>虚频 ${s.negative_counts.join(' / ')} 个 · 软模 ${s.soft_counts.join(' / ')} 个 · ${s.modes.length} 个振动模式</small>
      ${warnings(s.reasons.slice(0,2))}${s.reasons.length>2?`<details><summary>其余 ${s.reasons.length-2} 条原因</summary>${warnings(s.reasons.slice(2))}</details>`:''}`
    filters=modeFilters(s.modes)
    filter.innerHTML=Array.from(filters,([key,{label,rows}])=>
      `<option value="${key}">${label}（${rows.length}）</option>`).join('')
    filter.disabled=filters.size===1
    populate()
  }
  sides.forEach((b,i)=>b.onclick=()=>select(i))
  signs.forEach(b=>b.onclick=()=>draw(+b.dataset.pmSign))
  mode.onchange=step.onchange=()=>draw()
  filter.onchange=populate
  select(r.sides[0].status==='positive'&&r.sides[1].status!=='positive'?1:0)
  return ()=>scene.destroy()
}
