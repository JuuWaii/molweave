import { $, $$, esc, icon, warnings } from './ui.js'
import { planBudget } from './path-budget.js'
import { model } from './path-seed-view.js'
import { sceneHTML } from './scene.js'

export const pathButton=prefix=>(key,label,glyph='',cls='outline',attrs='')=>
  `<button type="button" id="${prefix}-${key}" class="${cls}" ${attrs}>${glyph?icon(glyph):''}${label}</button>`
export const button=pathButton('pn')
export const fmt=(x,d=3)=>x===0?'0':Math.abs(x)<10**-d?x.toExponential(3):x.toFixed(d)
const delta=x=>(x>0?'+':'')+fmt(x,4)
const value=(title,text)=>`<div><small>${title}</small><b>${text}</b></div>`
const origin=v=>`${{xyz:'本机 XYZ',example:'甲酸示例',butane:'正丁烷示例',xtb:'精细 xTB 松弛末态'}[v.kind]} · ${esc(v.formula)} · ${v.images} 帧 · ${v.method==='linear'?'直线':'弧线 '+(v.direction==='positive'?'正向':'负向')}`
const details=(c,s)=>`<details><summary>端点、力与计算设置</summary>
  <p>${origin(s)}，${s.atoms_count} 个原子。固定 A 和对齐后的 B，先检查两端最大原子力（阈值 ${c.endpoint_ev_angstrom} eV/Å）。梯度小不能证明极小值。</p>
  <p>FIRE 优化。改进切线 NEB 用垂直于带的真实力和沿带的弹簧力（${c.spring_ev_angstrom2} eV/Å²）。爬山图像不受弹簧力，沿切线的真实力反向。最大原子带力阈值依次为 ${c.neb_ev_angstrom} 和 ${c.ci_ev_angstrom} eV/Å，爬山图像的最大真实力也须低于 ${c.ci_ev_angstrom} eV/Å。单步限幅 ${c.max_step_angstrom} Å。</p>
  <small>${esc(c.engine)} · ${c.electronic_temperature_k} K 仅用于电子占据展宽，未加入气相热校正。来源 SHA-256　<code>${s.source_digest}</code></small>
</details>`
const limit='气相 GFN2-xTB 模型能，不含零点能、热修正或溶剂。不能据此确认过渡态、唯一机理、自由能或速率。'

export function plan(v,s) {
  const c=v.config
  return `<div class="ps-band"><strong>${origin(s)}</strong>
    <small>中性闭壳层单重态 · 固定 A、B · ${s.images-2} 个内点。先检查端点梯度，再松弛路径，最后让一个内点沿路径爬升。</small></div>
    ${v.runnable?`<p>本机 ${esc(c.engine)} · ${c.threads} 线程 · 最多 ${c.max_steps} 步、${c.max_evaluations} 次梯度求值，限时 ${c.timeout_s} 秒。运行中可取消。</p>`:
    `<p class="ps-risk">${esc(v.reason)}</p>`}
    ${planBudget(v)}
    <p>${limit}</p>
    ${details(c,s)}
    ${v.runnable?`<div class="ps-ack">
      <label class="check"><input id="pn-consent" type="checkbox">我已核实原子对应、键连和电子态，了解计算开销与局限，同意在本机运行本次 NEB。</label>
      <small>本次授权 ${v.expires_in} 秒内有效。运行中关闭将请求取消。结果只暂存于本机服务内存，离开前请下载。</small>
      ${button('start','开始本机计算','play','primary','disabled')}</div>`:''}`
}

export function progressLine(j) {
  const p=j.progress
  const phase={endpoints:'检查端点梯度',neb:'普通 NEB',ci:'爬山 CI-NEB',audit:'复核路径与能量'}[p.phase]
  return `<strong>${j.status==='canceling'?'正在取消':phase}</strong> · 第 ${p.step} 步 · 梯度求值 ${p.evaluations} 次
    ${p.max_force_ev_angstrom===null?'':`<small>当前最大力 ${fmt(p.max_force_ev_angstrom,6)} eV/Å</small>`}
    <small>${esc(j.message)}</small>`
}

const label=(i,n)=>i===1?'A':i===n?'B':i
// One horizontal slot per image. The traces compare samples, not a fitted energy profile.
export function curve(r) {
  const n=r.frames.length,values=[...r.initial,...r.frames].map(f=>f.relative_a_kj_mol)
  let lo=Math.min(0,...values),hi=Math.max(0,...values)
  if(lo===hi) {lo=-1;hi=1}
  const slot=340/n,x=i=>60+(i-.5)*slot,y=v=>22+144*((hi-v)/(hi-lo))
  const series=(rows,cls)=>`<g class="${cls}"><polyline fill="none" stroke="currentColor" stroke-width="2.5"
    points="${rows.map(f=>x(f.index)+','+y(f.relative_a_kj_mol)).join(' ')}"/>
    ${rows.map(f=>`<circle cx="${x(f.index)}" cy="${y(f.relative_a_kj_mol)}" r="4" fill="currentColor"/>`).join('')}</g>`
  const tick=t=>t===0?'0':Math.abs(t)<.01||Math.abs(t)>=10000?t.toExponential(0):Number(t.toPrecision(3))
  const ticks=[lo,lo+(hi-lo)/2,hi]
  return `<svg viewBox="0 0 400 180" aria-hidden="true" class="pn-plot">
    ${ticks.map(t=>`<path d="M68 ${y(t)}H396" stroke="var(--edge)"/>
      <text x="61" y="${y(t)+5}" text-anchor="end">${tick(t)}</text>`).join('')}
    <path d="M68 ${y(0)}H396" stroke="var(--dim)"/>
    <rect id="pn-cursor" width="30" height="170" rx="6" y="8" fill="var(--aqua)"/>
    ${series(r.initial,'pn-before')}${series(r.frames,'pn-after')}
    ${r.frames.map(f=>`<rect data-pn-slot="${f.index}" x="${x(f.index)-slot/2}" width="${slot}" height="180" fill="transparent"/>`).join('')}
  </svg>`
}

function summary(r,s) {
  const barriers=r.forward_kj_mol!==null
  const note=!r.converged?'未收敛，仅供诊断。':barriers?'':'本次不给出势垒候选。'
  return `<div class="ps-band"><strong>第 ${r.peak_index} 帧为末轮最高内点</strong> · ${r.steps} 步 · 全带最大原子带力 ${fmt(r.max_force_ev_angstrom,6)} eV/Å
    <small>${origin(s)} · 气相 GFN2-xTB · ${r.peaks.length>1?`多峰，局部峰在第 ${r.peaks.join('、')} 帧。`:''}${r.climb_index===null?'':`爬山图像为第 ${r.climb_index} 帧。`}${r.converged?'':'已到优化步数上限。'}</small>
    ${note?`<p class="ps-risk">${note}</p>`:''}</div>
    ${barriers?`<div class="ps-values">
      ${value('A → B · 势垒候选',fmt(r.forward_kj_mol,4)+' kJ/mol')}
      ${value('B → A · 势垒候选',fmt(r.reverse_kj_mol,4)+' kJ/mol')}</div>`:''}
    ${warnings(r.warnings)}`
}

export function resultView(r,s,expires,next='') {
  return `${nebView(r,s,next)}
    <div class="ps-ack">
      <label class="check"><input id="pn-share" type="checkbox">确认保存含两端与逐帧坐标、能量、梯度和求值记录的 ZIP（离线 HTML、JSON、CSV、XYZ 和校验清单）。</label>
      <small>${expires} 秒内一次。服务仅在内存暂存最近 4 次任务，最长 30 分钟，关闭前请保存，分享前请核实坐标权限。</small>
      <div class="row wrap">${button('save','下载能量路径 ZIP','download','primary','disabled')}${button('review','重新核对结果','reset','text')}</div>
    </div>`
}

export function nebView(r,s,next='') {
  return `${summary(r,s)}${next}
    <div class="pn-view">
      <div class="ps-read">
        <div class="row wrap between"><strong>相对 A · kJ/mol</strong><div class="row wrap"><span class="pn-before">┄ 初值</span><span class="pn-after">━ 末轮</span></div></div>
        <div id="pn-chart">${curve(r)}</div>
        <div class="ps-track"><span>帧</span>${r.frames.map(f=>`<button type="button" data-pn-frame="${f.index}"
          aria-label="第 ${f.index} 帧，初值 ${delta(r.initial[f.index-1].relative_a_kj_mol)}，末轮 ${delta(f.relative_a_kj_mol)} 千焦每摩尔">${label(f.index,r.frames.length)}</button>`).join('')}</div>
        <small>点曲线或按帧号换帧。切换初始与末轮结构，拖动或用方向键旋转。同号内点位置可能移动，连线仅引导读图，不表示时间或连续轨迹。</small>
      </div>
      <div class="ps-read">
        <div class="row between wrap"><strong id="pn-frame-title"></strong>
          <select aria-label="查看坐标" id="pn-source"><option value="frames">末轮结构</option><option value="initial">初始结构</option></select></div>
        ${sceneHTML()}
        <label class="pn-slide">换帧<input type="range" id="pn-frame" min="1" max="${r.frames.length}" step="1"></label>
      </div>
    </div>
    <div id="pn-values" aria-live="polite" aria-atomic="true"></div>
    <details><summary id="pn-coords-title"></summary><div class="ps-xyz" id="pn-coords"></div></details>
    <small>最大真实力取各原子负梯度的最大模。最大带力用于判断路径迭代，固定端点没有带力。${limit}</small>
    ${details(r.config,s)}
    <details><summary>本次计算范围 · ${r.evaluations} 次梯度求值</summary>${r.limits.map(t=>`<p>${esc(t)}</p>`).join('')}
      <small>计算输入 SHA-256　<code>${r.input_sha256}</code></small>
      <small>求值记录 SHA-256　<code>${r.log_sha256}</code></small></details>`
}

export function frameValues(r,i,key) {
  const f=r[key][i-1]
  const kind=`第 ${i} 帧 · ${key==='initial'?'初值':'末轮'}`
  const force=x=>x===null?'—':fmt(x,6)+' eV/Å'
  return `<div class="ps-values">
    ${value('初值相对 A',delta(r.initial[i-1].relative_a_kj_mol)+' kJ/mol')}
    ${value('末轮相对 A',delta(r.frames[i-1].relative_a_kj_mol)+' kJ/mol')}
    ${value(kind+'总能量',esc(f.energy_eh)+' Eh')}
    ${value(kind+'相对 B',delta(f.relative_b_kj_mol)+' kJ/mol')}
    ${value(kind+'最大真实力',force(f.true_max_ev_angstrom))}
    ${value(kind+'最大带力',force(f.band_max_ev_angstrom))}
    </div>`
}

export function viewer(root,r,s) {
  const get=id=>$('#pn-'+id,root),range=get('frame'),source=get('source')
  const scene=model($('.scene',root),{frames:[...r.frames,...r.initial],bonds:s.bonds})
  function select(n) {
    const key=source.value,f=r[key][n-1]
    const title=`第 ${n} / ${r.frames.length} 帧${n===r.peak_index?' · 末轮最高内点':''}`
    range.value=n
    range.setAttribute('aria-valuetext',title)
    get('frame-title').textContent=title
    get('coords-title').textContent=`第 ${n} 帧 · ${key==='initial'?'初始':'末轮'}坐标（Å）${f.dihedral_deg===null?'':' · 二面角 '+fmt(f.dihedral_deg)+'°'}`
    get('coords').innerHTML=f.atoms.map(a=>`<div><b>${a.element}${a.index}</b><span>${['x','y','z'].map(k=>`<span>${k}　${a[k]}</span>`).join('')}</span></div>`).join('')
    get('values').innerHTML=frameValues(r,n,key)
    scene.data.atoms=f.atoms
    scene.highlight(s.atoms.slice(1,3).map(i=>i-1))
    for(const b of $$('[data-pn-frame]',root)) b.setAttribute('aria-pressed',String(Number(b.dataset.pnFrame)===n))
    const col=$(`[data-pn-slot="${n}"]`,root)
    get('cursor').setAttribute('x',Number(col.getAttribute('x'))+Number(col.getAttribute('width'))/2-15)
  }
  for(const el of $$('[data-pn-frame],[data-pn-slot]',root)) el.onclick=()=>select(Number(el.dataset.pnFrame||el.dataset.pnSlot))
  range.oninput=source.onchange=()=>select(Number(range.value))
  select(r.peak_index)
  return ()=>scene.destroy()
}
