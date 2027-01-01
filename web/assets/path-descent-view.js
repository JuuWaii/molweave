import { $, $$, esc, warnings } from './ui.js'
import { fmt, pathButton } from './path-neb-view.js'
import { model } from './path-seed-view.js'
import { sceneHTML } from './scene.js'

export const button=pathButton('pd')
const sideName=s=>s.sign<0?'负侧':'正侧'
const phase={check:'重核峰顶与两个探针',negative:'负侧松弛',positive:'正侧松弛',audit:'复核两侧记录与落点'}
const scope='此松弛报告只检查与参考构象的相似性。未做 IRC，报告本身不含末态频率，不能确认极小值、过渡态、自由能、实验结果或反应机理。'
const signed=(v,d=4)=>(v>0?'+':'')+fmt(v,d)
const angle=v=>v===null?'无读数':signed(v,3)+'°'
const assignment=order=>`负侧 → ${order[0]}，正侧 → ${order[1]}`
const hashes=c=>[['NEB',c.neb_log_sha256],['曲率',c.curvature_log_sha256],['探针',c.probe_log_sha256]]
  .map(([name,digest])=>`<small>${name} 求值 SHA-256　<code>${digest}</code></small>`).join('')

export function plan(v,p) {
  const c=v.config
  return `<div class="ps-band"><strong>从峰顶第 ${c.peak_index} 帧的两个负模位移点出发</strong>
    <small>相对峰顶　${p.sides.map(s=>sideName(s)+' '+signed(s.delta_kj_mol)).join(' · ')} kJ/mol。两侧向外斜率均为负。</small></div>
    <p>沿用 ${c.atoms_count} 个原子的气相中性单重态和 GFN2-xTB。在负侧、正侧依次独立做无约束 L-BFGS 松弛，不指定终点。正负号取决于振型方向，不能预设哪侧对应 A。</p>
    <p>每侧最多 ${c.max_steps_per_side} 步、${c.max_evaluations_per_side} 次梯度求值。最大原子力目标 ${c.max_force_eh_bohr} Eh/Bohr，单原子步长上限 ${c.max_step_angstrom} Å。</p>
    ${v.runnable?`<strong>本机 ${esc(c.engine)} · ${c.threads} 线程 · 两侧共至多 ${c.max_evaluations} 次求值 · 限时 ${c.timeout_s} 秒</strong>`:
      `<p class="ps-risk" role="alert">${esc(v.reason)} 可返回下载曲率报告。</p>`}
    <small>${scope}</small>
    <details><summary>峰顶与起点来源</summary>
      <p>峰顶 ${p.energy_eh} Eh，两侧探针最大单原子位移 ${p.config.displacement_angstrom} Å。起点由原曲率任务重核。</p>${hashes(c)}</details>
    ${v.runnable?`<div class="ps-ack">
      <label class="check"><input id="pd-consent" type="checkbox">我已核对两侧起点、方法和开销，同意在本机单独运行两侧松弛。</label>
      <small>授权 ${v.expires_in} 秒内有效。运行中关闭将请求取消。结果仅在本机临时保留，请在离开前下载。</small>
      ${button('start','开始两侧松弛','play','primary','disabled')}</div>`:''}`
}

export function progressLine(j) {
  const p=j.progress
  return `<strong>${j.status==='canceling'?'正在取消':phase[p.phase]}</strong> · 共求值 ${p.evaluations} 次
    ${['negative','positive'].includes(p.phase)?`<small>本侧第 ${p.step} 步${p.max_force_eh_bohr===null?'':' · 最大原子力 '+fmt(p.max_force_eh_bohr,6)+' Eh/Bohr'}</small>`:''}
    <small>${esc(j.message)}</small>`
}

function pairTable(r,hasAxis) {
  const c=r.config
  return `<section class="ps-read"><strong>末态分别与 A、B 比较</strong>
    <small>${r.pairings.map(a=>assignment(a.assignment)+(a.matched?'　符合':'　未通过')).join('　/　')}</small>
    <div class="pd-pairs">${r.sides.map(s=>s.comparisons.map(m=>`<div>
      <strong>${sideName(s)} 对 ${m.endpoint} · ${m.similar?'相似':m.geometry_similar?'能差超限':'几何未通过'}</strong>
      <small>RMSD ${fmt(m.rmsd_angstrom,5)} Å</small>
      ${hasAxis?`<small>二面角差 ${angle(m.dihedral_difference_deg)}</small>`:''}
      <small>能差 ${signed(m.energy_difference_kj_mol,6)} kJ/mol</small>
    </div>`).join('')).join('')}</div>
    <small>差值为末态减参照。${hasAxis?'二面角按周期比较。':'未指定二面角，不作角度比较。'}同序等权叠合只平移和正旋转，不镜像或交换同元素。图中显示原坐标。</small>
    <small>参照 A、B 间 RMSD ${fmt(r.reference_rmsd_angstrom,5)} Å，两侧落点间 ${fmt(r.landing_rmsd_angstrom,5)} Å。任一不超过 ${c.rmsd_limit_angstrom} Å 时无法可靠区分。</small>
    <small>先看末态与参照几何能否唯一对应（RMSD ≤ ${c.rmsd_limit_angstrom} Å${hasAxis?'、二面角差绝对值 ≤ '+c.angle_limit_deg+'°':''}），再查能差绝对值 ≤ ${c.energy_limit_kj_mol} kJ/mol。这些都是经验阈值。</small>
  </section>`
}

export function descentView(r,seed,expires,next='') {
  return `${landingView(r,seed,next)}
    <div class="ps-ack">
      <label class="check"><input id="pd-share" type="checkbox">确认下载含结构坐标、两侧轨迹、能量表、原始计算日志与来源的 ZIP（含离线报告、JSON 和校验清单）。</label>
      <small>本次核对 ${expires} 秒内可下载一次。返回峰顶曲率可另存上一阶段的报告。</small>
      <div class="row wrap">${button('save','下载两侧松弛 ZIP','download','primary','disabled')}${button('review','重核原件','reset','text')}</div>
    </div>
    <small>重启或换电脑后，可从「文件工具 → 核对两侧松弛 ZIP」重放并保存 SVG 图。</small>
    <button type="button" class="text" id="pd-replay" data-act="pathReplay" hidden>离开本次计算，另选 ZIP 复核</button>`
}

export function landingView(r,seed,next='') {
  const c=r.config
  return `<div class="ps-band"><strong>${esc(r.verdict)}</strong>
    <small>负、正只表示沿同一振型的两个方向。峰顶 ${r.peak_energy_eh} Eh 为能差零点。</small></div>
    ${warnings(r.reasons)}${next}
    <div class="pd-sides" role="group" aria-label="选择松弛侧，显示相对峰顶能差">${r.sides.map((s,i)=>`<button type="button" class="outline" data-pd-side="${i}">
      <b>${sideName(s)} · ${s.converged?'已收敛':'未收敛'} · ${s.steps} 步</b>
      <span>探针 ${signed(s.trajectory[0].delta_kj_mol)} → 末态 ${signed(s.trajectory.at(-1).delta_kj_mol)} kJ/mol</span>
    </button>`).join('')}</div>
    <div class="pn-view pd-view">
      <div class="ps-read">
        <strong id="pd-title"></strong>
        <div id="pd-plot"></div>
        <div class="pn-slide"><label for="pd-frame">接受步</label><input type="range" id="pd-frame" min="0" step="1"></div>
        <div class="ps-track" role="group" aria-label="定位本侧松弛步骤">${['探针','首步','末态'].map((label,i)=>button(['probe','first','last'][i],label)).join('')}</div>
        <small>0 步为原探针。两侧共用能量刻度。点击曲线或用方向键逐步核对，回退试算见 ZIP。</small>
      </div>
      <div class="ps-read">
        ${sceneHTML()}
        <div class="ps-track" role="group" aria-label="查看原始参照">${button('peak','峰顶')}${button('a','参照 A')}${button('b','参照 B')}</div>
        <div id="pd-read" role="status"></div>
      </div>
    </div>
    <details><summary id="pd-coords-title"></summary><div id="pd-coords" class="ps-xyz"></div></details>
    ${pairTable(r,seed.atoms.length===4)}
    <small>${scope}</small>
    <details><summary>收敛条件、求值与原件摘要 · 共 ${r.evaluations} 次</summary>
      <p>${esc(c.engine)} · 气相 GFN2-xTB · 两侧独立无约束 L-BFGS。最大原子力目标 ${c.max_force_eh_bohr} Eh/Bohr。能量未加热修正或零点能。</p>
      ${r.sides.map(s=>`<p>${sideName(s)} · ${s.steps} 步 · 求值 ${s.evaluations} 次 · ${esc(s.reason)}</p>
        <small>输入 SHA-256　<code>${s.input_sha256}</code></small><small>日志 SHA-256　<code>${s.log_sha256}</code></small>`).join('')}
      ${hashes(c)}${r.limits.map(t=>`<p>${esc(t)}</p>`).join('')}</details>`
}

const left=88,width=290
function plot(s,step,lo,hi) {
  const x=i=>left+width*i/Math.max(1,s.steps)
  const y=v=>14+122*(hi-v)/(hi-lo||1)
  const xy=f=>x(f.step)+','+y(f.delta_kj_mol)
  const active=s.trajectory[step]
  return `<svg class="pn-plot" viewBox="0 0 396 168" role="img" aria-label="${sideName(s)}相对峰顶能差随接受步数的变化，滑块可逐步读数">
    ${[hi,lo].map(v=>`<line x1="${left}" x2="${left+width}" y1="${y(v)}" y2="${y(v)}" stroke="var(--edge)"/>
      <text text-anchor="end" x="81" y="${y(v)+5}">${fmt(v,2)}</text>`).join('')}
    <text x="${left}" y="161">0</text>${s.steps?`<text x="${left+width}" text-anchor="end" y="161">${s.steps} 步</text>`:''}
    <polyline fill="none" stroke="var(--active)" stroke-width="2.5" points="${s.trajectory.map(xy).join(' ')}"/>
    <circle fill="var(--active)" cx="${left}" cy="${y(s.trajectory[0].delta_kj_mol)}" r="3"/>
    ${active?`<circle cx="${x(step)}" cy="${y(active.delta_kj_mol)}" r="6" fill="var(--active)" stroke="var(--bg)" stroke-width="2"/>`:''}
  </svg>`
}

export function viewer(root,r,seed,peak) {
  const get=id=>$('#pd-'+id,root),slider=get('frame'),sides=$$('[data-pd-side]',root)
  const frames=r.sides.flatMap(s=>s.trajectory),values=frames.map(f=>f.delta_kj_mol)
  const lo=Math.min(0,...values),hi=Math.max(0,...values)
  const scene=model($('.scene',root),{frames:[peak,...frames,...r.references],bonds:seed.bonds})
  const four=seed.atoms.map(i=>peak.atoms[i-1].element+i).join('–')
  let side
  function show(step,ref) {
    const f=ref||side.trajectory[step]
    const label=ref?(f===peak?'峰顶':'参照 '+f.endpoint):sideName(side)+' · '+(step?'第 '+step+' 步'+(step===side.steps?'（末态）':''):'探针原位')
    scene.data.atoms=f.atoms
    scene.highlight(seed.atoms.slice(1,3).map(i=>i-1))
    scene.canvas.setAttribute('aria-label',label+'，方向键旋转，加减键缩放，0 复位')
    get('title').textContent=sideName(side)+' · 相对峰顶能差（kJ/mol）'
    get('plot').innerHTML=plot(side,ref?-1:step,lo,hi)
    get('read').innerHTML=`<b>${label} · ${f.energy_eh} Eh</b>
      ${ref?'':`<small>相对峰顶 ${signed(f.delta_kj_mol,6)} kJ/mol · 试算 ${f.evaluation}</small>
      <small>最大原子力 ${fmt(f.max_force_eh_bohr,6)} Eh/Bohr</small>`}
      <small>${four?esc(four)+' 二面角 '+angle(f.dihedral_deg):'未指定二面角'}</small>`
    get('coords-title').textContent=label+' · 原子坐标（Å）'
    get('coords').innerHTML=f.atoms.map(a=>`<div><b>${esc(a.element)}${a.index}</b>
      <span>${['x','y','z'].map(k=>`<span>${k}　${a[k]}</span>`).join('')}</span></div>`).join('')
    if(ref) {
      slider.setAttribute('aria-valuetext',sideName(side)+'轨迹停在第 '+slider.value+' 步，当前查看'+label)
    } else {
      slider.value=step
      slider.setAttribute('aria-valuetext',label+'，相对峰顶 '+signed(f.delta_kj_mol,6)+' kJ/mol')
    }
    for(const [key,active] of Object.entries({probe:!ref&&!step,first:!ref&&step===1,last:!ref&&step===side.steps,
      peak:ref===peak,a:ref===r.references[0],b:ref===r.references[1]})) get(key).setAttribute('aria-pressed',String(active))
  }
  function select(i) {
    side=r.sides[i]
    slider.max=side.steps
    slider.disabled=get('first').disabled=!side.steps
    sides.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)))
    show(side.steps)
  }
  sides.forEach((b,i)=>b.onclick=()=>select(i))
  slider.oninput=()=>show(Number(slider.value))
  get('plot').onclick=e=>{
    const box=$('svg',get('plot')).getBoundingClientRect()
    const fraction=((e.clientX-box.left)/box.width*396-left)/width
    show(Math.round(Math.max(0,Math.min(1,fraction))*side.steps))
  }
  get('probe').onclick=()=>show(0)
  get('first').onclick=()=>show(1)
  get('last').onclick=()=>show(side.steps)
  get('peak').onclick=()=>show(null,peak)
  get('a').onclick=()=>show(null,r.references[0])
  get('b').onclick=()=>show(null,r.references[1])
  select(0)
  return ()=>scene.destroy()
}
