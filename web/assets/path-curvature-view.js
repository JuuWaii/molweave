import { $, $$, esc, warnings } from './ui.js'
import { fmt, pathButton } from './path-neb-view.js'
import { peakBudget } from './path-budget.js'
import { model } from './path-seed-view.js'
import { sceneHTML } from './scene.js'

export const button=pathButton('pcr')
const phase={center:'复算峰顶能量和梯度',fine:'中心差分 · 0.005 Å',coarse:'中心差分 · 0.010 Å',
  sides:'检查负模两侧的能量',audit:'重核求值记录'}
const scope='气相 GFN2-xTB 局部检查，未加零点能和热修正。不能确证过渡态、唯一机理、自由能或速率。'
const signed=x=>(x>0?'+':'')+fmt(x,5)
const direction=x=>x<0?'负向':x>0?'正向':'峰顶'
const wave=x=>fmt(x,2)+(x<0?' 虚频':'')
const tile=(title,value)=>`<div><small>${title}</small><b>${value}</b></div>`

export function plan(v,neb,cost) {
  const c=v.config,f=neb.frames[c.peak_index-1]
  return `<div class="ps-band"><strong>复算爬山图像 · 第 ${c.peak_index} / ${c.images} 帧</strong>
    <small>${c.atoms_count} 个原子 · 气相中性单重态 · ${esc(f.energy_eh)} Eh · 最大真实力 ${fmt(f.true_max_ev_angstrom,6)} eV/Å</small></div>
    <p>检查峰顶附近有几个能量下降的方向。分别用 0.005 和 0.010 Å 步长计算曲率。若只有一个可靠的显著负模，再沿它向两侧各移一步，最大单原子位移 ${c.displacement_angstrom} Å。</p>
    ${v.runnable?`<p>本机 ${esc(c.engine)} · ${c.threads} 线程 · 最多 ${c.max_evaluations} 次梯度求值 · 限时 ${c.timeout_s} 秒。可取消。</p>`:
      `<p class="ps-risk" role="alert">${esc(v.reason)}</p>`}
    ${peakBudget(cost)}
    <small>${scope} 返回能量路径可单独保存 NEB 报告。</small>
    <details><summary>核对原路径与计算条件</summary>
      <p>峰顶复算最大真实力须小于 ${c.force_limit_ev_angstrom} eV/Å。使用自然相对质量，对质量加权 Hessian 投影去除整体平移和转动。${esc(c.electronic_temperature_k)} K 只用于电子占据展宽。</p>
      <small>NEB 输入 SHA-256　<code>${c.neb_input_sha256}</code></small>
      <small>NEB 求值 SHA-256　<code>${c.neb_log_sha256}</code></small></details>
    ${v.runnable?`<div class="ps-ack">
      <label class="check"><input id="pcr-consent" type="checkbox">我已核对峰顶与计算开销，了解模型局限，同意在本机单独运行这次曲率计算。</label>
      <small>本次授权 ${v.expires_in} 秒内有效。运行时关闭将请求取消。结果只在本机临时保留，请在离开前下载。</small>
      ${button('start','开始计算峰顶曲率','play','primary','disabled')}</div>`:''}`
}

export function progressLine(j) {
  return `<strong>${j.status==='canceling'?'正在取消':phase[j.progress.phase]}</strong> · 梯度求值 ${j.progress.evaluations} 次
    <small>${esc(j.message)}</small>`
}

function summary(r) {
  const c=r.config
  return `<div class="ps-band"><strong>第 ${c.peak_index} 帧 · ${c.method} · ${esc(c.engine)}</strong>
    <small>${r.candidate?'两个步长都只有一个显著负模，沿该方向两侧能量都下降。':'计算已结束，请先检查以下限制。'}负模表示局部负曲率，数值用带负号的虚频表示。</small></div>
    ${r.reasons.length>3?`${warnings(r.reasons.slice(0,1))}
      <details class="pcr-more"><summary>另有 ${r.reasons.length-1} 条限制，展开逐项核对</summary>
        ${warnings(r.reasons.slice(1))}</details>`:warnings(r.reasons)}
    <div class="ps-values">${r.negative_counts.map((n,i)=>tile(`步长 ${c.steps_angstrom[i].toFixed(3)} Å`,
      `${n} 个负模 · ${r.significant_counts[i]} 个显著`)).join('')}</div>
    <small>虚频绝对值超过 ${c.significant_cm1} cm⁻¹ 才计为显著。两步长还需核对其余模式，低频、近简并或符号变化都可能影响判断。</small>`
}

function diagnostics(r,s) {
  const c=r.config
  const angle=r.dihedral_deg===null?'未指定二面角':s.atoms.map(i=>r.atoms[i-1].element+i).join('–')+' 二面角 '+fmt(r.dihedral_deg)+'°'
  return `<details><summary>步长判据、峰顶能量与原件摘要</summary>
    <p>两个步长按带符号波数从小到大逐项比较。重叠取质量加权方向的绝对点积，要求 ≥ ${c.min_overlap}。负模与路径切向比较用未质量加权的笛卡尔方向，取绝对余弦，要求 ≥ ${c.min_tangent_overlap}。</p>
    <p>任一步长的相邻模式间隔小于 ${c.min_separation_cm1} cm⁻¹ 时，方向可能混合。两次波数差不得超过 5 cm⁻¹ 与细步长波数绝对值 1% 中的较大者。</p>
    <p>读数已舍入，完整精度见 ZIP 中的 JSON。原始 Hessian 与转置之差的最大绝对值除以最大绝对矩阵元（无量纲），0.005 和 0.010 Å 分别为 ${r.asymmetry.map(x=>fmt(x,6)).join('、')}。投影已去除刚体平移和转动。</p>
    <p>峰顶${esc(angle)}。复算峰顶 ${r.energy_eh} Eh，最大真实力 ${fmt(r.true_max_ev_angstrom,7)} eV/Å，限值 ${c.force_limit_ev_angstrom} eV/Å。梯度求值 ${r.evaluations} 次。</p>
    ${r.sides.map(s=>`<p>${direction(s.sign)} ${s.energy_eh} Eh，最大真实力 ${fmt(s.true_max_ev_angstrom,6)} eV/Å，沿向外方向的能量斜率 ${fmt(s.outward_slope_eh_angstrom,7)} Eh/Å。</p>`).join('')}
    ${r.sides.length?`<p>位移后能量须降低超过 ${c.energy_margin_eh} Eh，向外斜率须为负。</p>`:''}
    ${r.limits.map(t=>`<p>${esc(t)}</p>`).join('')}
    <small>NEB 求值 SHA-256　<code>${c.neb_log_sha256}</code></small>
    <small>曲率输入 SHA-256　<code>${r.input_sha256}</code></small>
    <small>曲率求值 SHA-256　<code>${r.log_sha256}</code></small>
    ${r.sides.length?`<small>位移求值 SHA-256　<code>${r.probe_log_sha256}</code></small>`:''}</details>`
}

export function curvatureView(r,s,expires,next='') {
  return `${peakView(r,s,next)}
    <div class="ps-ack">
      <label class="check"><input id="pcr-share" type="checkbox">确认下载含完整 NEB 路径坐标和原始梯度、峰顶坐标、两步长振型、位移与能量的 ZIP（离线报告、JSON、CSV、多帧 XYZ、原始证据和校验清单）。</label>
      <small>${expires} 秒内一次。分享前请确认坐标权限。可返回能量路径另存 NEB 报告。</small>
      <div class="row wrap">${button('save','下载峰顶曲率 ZIP','download','primary','disabled')}${button('review','重新核对结果','reset','text')}</div>
    </div>`
}

export function peakView(r,s,next='') {
  return `${summary(r)}${next}
    <div class="ps-player pcr-view">
      <div class="ps-read">
        <label>看模式 · 0.005 Å 步长<select id="pcr-mode">${r.modes.map(m=>
          `<option value="${m.index}">${m.index} · ${wave(m.frequency_cm1)} cm⁻¹${m.stable?'':' · 待核'}</option>`).join('')}</select></label>
        ${sceneHTML()}
        <div class="ps-track" role="group" aria-label="查看位移方向">
          ${[-1,0,1].map(n=>`<button type="button" data-pcr-sign="${n}">${direction(n)}</button>`).join('')}
        </div>
        <small>可拖动或用方向键旋转。按 0 复位。正负号可整体反转，与 A、B 端无固定对应。</small>
      </div>
      <div class="ps-read" id="pcr-read" aria-live="polite" aria-atomic="true"></div>
    </div>
    <details><summary id="pcr-coords-title"></summary><div id="pcr-coords" class="ps-xyz"></div></details>
    <details><summary id="pcr-all">逐项核对全部 ${r.modes.length} 个模式 · cm⁻¹</summary>
      <div class="pcr-list">${r.modes.map(m=>`<button type="button" class="outline" data-pcr-mode="${m.index}">
        <b>模式 ${m.index}</b><span>0.005 Å · ${wave(m.frequency_cm1)}</span><span>0.010 Å · ${wave(m.coarse_cm1)}</span>
        <span>重叠 ${fmt(m.overlap,5)} · ${m.stable?'一致':'待核'}</span></button>`).join('')}</div></details>
    ${diagnostics(r,s)}
    <small>两侧只检查局部变化，没有做 IRC，也未验证能回到 A 或 B。${scope}</small>`
}

const axes=['x','y','z']
export function displacement(r,m,sign) {
  if(!sign) return r.atoms
  if(m.index===r.mode_index) return r.sides.find(s=>s.sign===sign).atoms
  // Other modes are illustrations only. Never attach an energy to these positions.
  return r.atoms.map((a,i)=>{
    const p={...a}
    axes.forEach((k,j)=>{p[k]+=sign*r.config.displacement_angstrom*m.vector[i][j]})
    return p
  })
}

function modeRead(r,m,sign,marked,atoms) {
  const d=r.config.displacement_angstrom
  const a=marked[0],p=atoms[a.index-1]
  const highlight=marked.map(x=>x.element+x.index).join('、')
  const vector=axes.map(k=>signed(p[k]-a[k])).join('，')
  return `<strong>模式 ${m.index} · ${m.stable?'两步长一致':'步长或频率待核'}</strong>
    <div class="ps-values">${tile('0.005 Å · cm⁻¹',wave(m.frequency_cm1))}${tile('0.010 Å · cm⁻¹',wave(m.coarse_cm1))}</div>
    <small>方向重叠 ${fmt(m.overlap,5)}（质量加权）。与 NEB 切向的绝对余弦 ${fmt(m.tangent_overlap,5)}（不加权，取较小夹角 ${fmt(m.tangent_angle_deg,2)}°）。</small>
    ${m.index===r.mode_index?`<strong>相对峰顶能量 · kJ/mol</strong>
      <div class="ps-values">${r.sides.map(s=>tile(direction(s.sign),signed(s.delta_kj_mol))).join('')}</div>
      <small>负值表示低于峰顶。两侧都应下降，还要检查向外的能量斜率。</small>`:
    `<p class="ps-risk">本模式仅示意方向，未计算两侧能量。</p>`}
    <div><b>${direction(sign)} · ${esc(highlight)} 的振幅最大</b>
      <small>${sign?`按最大位移 ${d} Å 归一。${esc(a.element)}${a.index} 相对峰顶的 Δx、Δy、Δz（Å）为 ${vector}。`:
        `选负向或正向，查看最大单原子位移 ${d} Å 时的结构。`}</small></div>`
}

export function viewer(root,r,s) {
  const get=id=>$('#pcr-'+id,root),mode=get('mode')
  const scene=model($('.scene',root),{frames:[{atoms:r.atoms},...r.sides],bonds:s.bonds})
  const signs=$$('[data-pcr-sign]',root),list=$$('[data-pcr-mode]',root)
  function show(sign) {
    const m=r.modes[Number(mode.value)-1],atoms=displacement(r,m,sign)
    const relative=m.vector.map(v=>Math.hypot(...v))
    const marked=r.atoms.filter((a,i)=>relative[i]>=1-1e-7)
    scene.data.atoms=atoms
    scene.highlight(marked.map(a=>a.index-1))
    const title=`模式 ${m.index} · ${direction(sign)}${sign&&m.index!==r.mode_index?'示意':''}`
    scene.canvas.setAttribute('aria-label',title+'，方向键旋转，加减键缩放，0 复位')
    get('read').innerHTML=modeRead(r,m,sign,marked,atoms)
    get('coords-title').textContent=title+' · 坐标与位移（Å）、质量（u）'
    get('coords').innerHTML=atoms.map((a,i)=>`<div><b>${esc(a.element)}${a.index}</b>
      <span>${axes.map(k=>`<span>${k}　${a[k]}</span>`).join('')}
      <span>位移 ${fmt(Math.abs(sign)*relative[i]*r.config.displacement_angstrom,6)} Å</span>
      <span>${r.masses_amu[i]} u</span></span></div>`).join('')
    for(const b of signs) b.setAttribute('aria-pressed',String(Number(b.dataset.pcrSign)===sign))
    for(const b of list) b.setAttribute('aria-pressed',String(Number(b.dataset.pcrMode)===m.index))
  }
  for(const b of signs) b.onclick=()=>show(Number(b.dataset.pcrSign))
  for(const b of list) b.onclick=()=>{
    mode.value=b.dataset.pcrMode
    show(0)
    mode.focus()
    mode.scrollIntoView({block:'center'})
  }
  mode.onchange=()=>show(0)
  show(0)
  return ()=>scene.destroy()
}
