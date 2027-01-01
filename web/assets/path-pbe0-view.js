import { esc,icon } from './ui.js'

const label={A:'A 落点',peak:'峰帧',B:'B 落点'}
const short={A:'A',peak:'峰帧',B:'B'}
const basis='RKS PBE0 / 6-31G(d,p)'
const limits='固定几何的气相电子能，不做优化、频率或 IRC。三点不能确认过渡态、真实势垒、自由能或速率。'
const method='球谐 5D · 不用对称性、色散或密度拟合。与外部 Gaussian 09 输入采用相同方法和基组，但程序实现、积分网格和收敛标准有别。'
const source=f=>f.frame===1?'路径第 '+f.image+' 帧':(f.sign<0?'负侧':'正侧')+' · 接受步 '+f.step
const toggle=(key,title,body)=>`<details id="pp-${key}"><summary>${title}</summary>${body}</details>`
export const button=(id,text,css='outline',disabled=false)=>`<button type="button" id="pp-${id}" class="${css}"${disabled?' disabled':''}>${text}</button>`

export function panel() {
  return `<details id="pp-panel">
    <summary id="pp-open">用本机 PySCF 对照三点电子能</summary>
    <div id="pp-body" class="ps-read"></div>
  </details>`
}

export function intro() {
  return `<p>换用 ${basis}，A 落点、峰帧和 B 落点的相对高低会变吗？</p>
    <small>限气相中性单重态，4–12 个原子、最多 60 电子和 144 个球基函数。单线程依次算 3 个单点，每点最多 300 秒。</small>
    <small>点预览即同意把同一末态 ZIP 再交本机核对，只检查原件、规模与运行条件。确认前不计算。无引擎也可用上方 Gaussian 09 / VMD 交接。</small>
    <div>${button('prepare','预览本机 PySCF 三点')}</div>`
}

function settings(p) {
  const c=p.config
  return `<b>${basis} · 气相中性单重态</b>
    <small>${c.atoms_count} 个原子 · ${c.electrons} 电子 · ${c.basis_functions} 个球基函数。原始 Å 坐标与编号不变，可在上方三点交接区查看结构。</small>
    <small>PySCF ${c.pyscf_version} · 网格 level ${c.grid_level} · SCF 阈值 10⁻¹⁰ Eh，最多 ${c.max_cycle} 轮。${method}</small>
    <small>末态原包 ${p.package_version} · SHA-256 <code>${p.sha256}</code></small>`
}

export function plan(p) {
  return `<div class="pp-points">${p.frames.map(f=>`<div><b>${label[f.role]}</b> · ${source(f)}<br>${f.energy_eh} Eh</div>`).join('')}</div>
    <div>${settings(p)}</div>
    <small>上方为 GFN2-xTB 原能量。${limits}</small>
    ${p.runnable?`<div class="ps-ack">
        <b>单线程串行 · 每点上限 ${p.config.max_seconds} 秒 · 共限 ${p.config.total_seconds} 秒</b>
        <small>PySCF 内存参数 ${p.config.max_memory_mb} MB，实际占用可能更高。可中途取消。任务完成后最多保留 30 分钟，请在收起、换包或关闭前下载。不会写入项目或历史。</small>
        <label class="check"><input id="pp-consent" type="checkbox" autocomplete="off">已核对三帧，同意用本机资源计算这三个单点（预览有效 ${p.expires_in} 秒）</label>
        <div class="row wrap">${button('start','开始计算三点','primary',true)}${button('reset','撤销预览','text')}</div>
      </div>`:
      `<p class="ps-risk" id="pp-blocked">${esc(p.reason)}</p>
       <small>如缺引擎，可在启动机理谱前将 <code>MOLWEAVE_PYSCF_PYTHON</code> 设为已安装 PySCF 2.15.0 的独立 Python 完整路径，再重启并重核原包。超出计算范围时仍可选上方三点交接。</small>
       <div>${button('reset','返回')}</div>`}`
}

export function progress(j) {
  const phase={check:'检查输入',A:'A 落点',peak:'峰帧',B:'B 落点',audit:'复核三份单点'}
  return `${phase[j.progress.phase]} · 已完成 ${j.progress.completed} / 3　${j.message}`
}

function amount(x) {
  if(x===0) return '0'
  return (x>0?'+':'')+(Math.abs(x)<.001?x.toExponential(3):x.toFixed(3))
}

// A single scale across the two methods; neither total energy is used as
// the other's zero. All displayed readings come from the reviewed result.
function plot(frames) {
  const values=frames.flatMap(f=>[f.xtb_kj_mol,f.pbe0_kj_mol])
  const low=Math.min(0,...values),high=Math.max(0,...values)
  const pos=x=>high===low?50:(x-low)*100/(high-low)
  const zero=pos(0)
  const mark=(x,method)=>`<div class="pp-value ${method}">
    <span aria-hidden="true" style="--zero:${zero}%;--left:${Math.min(zero,pos(x))}%;--w:${Math.abs(zero-pos(x))}%"></span>
    <b>${amount(x)}</b></div>`
  return `<table id="pp-energy">
    <caption>各点 − 同方法的 A · kJ/mol</caption>
    <thead><tr><th>构型</th><th>GFN2-xTB</th><th>PBE0</th><th>变化</th></tr></thead>
    <tbody>${frames.map(f=>`<tr><th scope="row">${short[f.role]}</th>
      <td>${mark(f.xtb_kj_mol,'pp-xtb')}</td><td>${mark(f.pbe0_kj_mol,'pp-dft')}</td>
      <td>${amount(f.shift_kj_mol)}</td></tr>`).join('')}</tbody></table>
    <small>同一比例，竖线为各自的零点。变化 = PBE0 相对值 − xTB 相对值，正值表示相对 A 抬高。不可跨方法相减绝对能。</small>`
}

function point(f) {
  return toggle('point-'+f.frame,label[f.role]+' · '+source(f)+' · SCF '+f.cycles+' 轮收敛',`
    <small>GFN2-xTB　${f.energy_eh} Eh　相对 A ${f.xtb_kj_mol} kJ/mol</small>
    <small>PBE0　${f.pbe0_eh} Eh　相对 A ${f.pbe0_kj_mol} kJ/mol</small>
    <small>相对值变化 ${f.shift_kj_mol} kJ/mol · 网格 ${f.grid_points} 点 · 密度迹 Tr(DS) ${f.trace_ds}</small>
    <small>SCF 逐轮总能（Eh）</small><ol tabindex="0">${f.scf_history_eh.map(x=>`<li>${x}</li>`).join('')}</ol>
    ${['坐标','输入','结果','输出'].map((name,i)=>`<small>${name} SHA-256　<code>${f[['xyz','input','result','output'][i]+'_sha256']}</code></small>`).join('')}`)
}

export function result(v) {
  const r=v.result
  const order=roles=>roles.map(k=>short[k]).join(' → ')
  const same=order(r.xtb_order)===order(r.pbe0_order)
  const near=['xtb_kj_mol','pbe0_kj_mol'].some(key=>r.frames.some((f,i)=>r.frames.slice(i+1).some(g=>Math.abs(f[key]-g[key])<r.near_zero_kj_mol)))
  return `<div id="pp-result">
    <div class="ps-band"><b>${near?'有能量接近的构型，请谨慎看待排序':same?'两种方法的电子能排序相同':'换用 PBE0 后，电子能排序改变'}</b>
      <div class="row wrap"><span>由低到高</span><span>GFN2-xTB　${order(r.xtb_order)}</span><span>PBE0　${order(r.pbe0_order)}</span></div></div>
    ${near?'<small class="ps-risk">至少一对差值小于 1 kJ/mol。仅按数值排列，不能据此断定高低。</small>':''}
    ${r.warnings.map(w=>`<small class="ps-risk">${esc(w)}</small>`).join('')}
    ${plot(r.frames)}
    <small>${basis} 单点。${limits}</small>
    ${toggle('evidence','原始能量（Eh）、收敛与记录摘要',r.frames.map(point).join('')+
      `<div>${settings(r)}<small>NumPy ${esc(r.versions.numpy)} · SciPy ${esc(r.versions.scipy)} · Libxc ${esc(r.versions.libxc)}</small></div>`)}
    </div>
    <div class="ps-ack">
      <label class="check"><input type="checkbox" id="pp-share" autocomplete="off">确认保存坐标、计算输入与日志、结果表、离线报告和来源摘要</label>
      <div class="row wrap">${button('save',icon('download')+'保存三点结果 ZIP','primary',true)}
        ${button('review','重核结果')}${button('reset','清除本次计算','text')}</div>
      <small id="pp-saved" role="status">下载许可 ${v.expires_in} 秒内有效一次。重核可再次下载，不重算。收起或关闭会清除临时结果。</small>
    </div>`
}
