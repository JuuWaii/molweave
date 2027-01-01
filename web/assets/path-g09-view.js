import { esc, icon } from './ui.js'
import { plot } from './path-energy.js'
import { route } from './path-g09-data.js'

const exact=x=>(x>0?'+':'')+x
const names={A:'A',peak:'峰帧',B:'B'}
const origin=f=>f.image?'路径第 '+f.image+' 帧':(f.sign<0?'负侧':'正侧')+'接受步 '+f.step
const warning='仅核对打印记录与原包是否自洽，不能证明来源或实际执行。'
export function panel() {
  return `<details id="pg-panel">
    <summary id="pg-open">核对外来结果 · Gaussian 09 三份日志</summary>
    <div id="pg-body" class="ps-read">
      <p>已运行上方三点交接的 A.gjf、peak.gjf 和 B.gjf？一次选齐三份完整标准输出，顺序不限。按 MW126 题行和几何匹配。</p>
      <details><summary>接受哪些输出？</summary>
        <small>限同一 Gaussian 09 版本标识和修订号（A.01、A.02、B.01 至 E.01）原始单作业输出。每份 .log 或 .out 至多 2 MiB，ASCII 或 UTF-8。须保留题行、路线、Input orientation（Å）、SCF 迭代、归档段和正常终止行。</small>
        <small><code>${route}</code> · 气相 0 1。不能混用改过的输入、追加作业或其他单点。${warning}</small>
      </details>
      <div class="row wrap report-pick">
        <label class="outline">${icon('archive')}<span id="pg-label">选择三份日志</span>
          <input id="pg-logs" type="file" multiple accept=".log,.out" autocomplete="off" aria-describedby="pg-info"></label>
        <small id="pg-info" role="status">每份 .log 或 .out ≤ 2 MiB</small>
        <button id="pg-clear" type="button" class="text" hidden>清除日志</button>
      </div>
      <div id="pg-options" class="ps-ack">
        <label class="check"><input type="checkbox" autocomplete="off" id="pg-consent" disabled>我有权查看，同意将当前末态 ZIP 和三份日志交本机核对</label>
        <small>不发送文件名或路径，不联网、不执行程序、不写项目或历史。日志可能含私人信息，本机仅暂存核对摘要。</small>
        <button id="pg-check" type="button" class="primary" disabled>核对三份日志</button>
      </div>
      <div id="pg-wait" class="row wrap" hidden><span role="status" id="pg-status"></span>
        <button id="pg-cancel" type="button" class="outline">取消等待</button></div>
      <p id="pg-error" role="alert" class="ps-risk" tabindex="-1"></p>
      <div id="pg-output"></div>
    </div>
  </details>`
}

function point(f) {
  return `<details id="pg-point-${f.frame}">
    <summary>${names[f.role]} · ${origin(f)} · 第 ${f.log_index} 份日志 · SCF ${f.cycles} 轮</summary>
    <small>题行 ${f.title_line} 行 · <code>${esc(f.title)}</code></small>
    <small>Input orientation 第 ${f.orientation_line} 行 · 坐标分量最大偏差 ${f.max_error_angstrom} Å</small>
    <small>SCF Done 第 ${f.scf_line} 行 · ${f.energy_printed_eh} Eh · Conv ${f.conv}</small>
    <small>归档第 ${f.archive_line} 行 · ${f.archive_energy_eh} Eh · RMSD ${f.archive_rmsd}</small>
    <small>GFN2-xTB ${f.energy_eh} Eh · 相对 A 为 ${f.xtb_kj_mol} kJ/mol。G09 相对 A 为 ${f.g09_kj_mol} kJ/mol。</small>
    <ol class="pg-trace" tabindex="0" aria-label="${names[f.role]} 的 SCF 迭代">
      ${f.iterations.map(([cycle,e,rms,max])=>`<li value="${cycle}"><b>${e} Eh</b>
        <span>RMSDP ${rms}</span> <span>MaxDP ${max}</span></li>`).join('')}
    </ol>
    ${[['原日志','log'],['重建输入','gjf'],['坐标','xyz']].map(([name,key])=>`<small>${name} SHA-256　<code>${f[key+'_sha256']}</code></small>`).join('')}
  </details>`
}

export function result({result:r,expires_in}) {
  const rank=(order,key)=>order.map((x,i)=>{
    if(!i) return names[x]
    const y=order[i-1]
    const d=r.differences.find(p=>p.left===x&&p.right===y||p.left===y&&p.right===x)
    return (d[key]===0?' = ':' → ')+names[x]
  }).join('')
  const near=r.differences.some(d=>Math.min(Math.abs(d.xtb_kj_mol),Math.abs(d.g09_kj_mol))<1)
  const test='合成格式测试，未执行 Gaussian。'
  return `<div id="pg-result" class="ps-read">
    <div class="ps-band">
      <h3 id="pg-title" tabindex="-1">${r.synthetic?test:''}${near?'有接近读数，请谨慎解释':r.order_changed?'两列电子能的排序发生变化':'两列电子能的排序相同'}</h3>
      <div class="row wrap"><span>由低到高</span><span>GFN2-xTB　${rank(r.xtb_order,'xtb_kj_mol')}</span><span>Gaussian 09　${rank(r.g09_order,'g09_kj_mol')}</span></div>
    </div>
    ${r.warnings.filter(x=>x!==test).map(x=>`<small class="ps-risk">${esc(x)}</small>`).join('')}
    <small>${esc(r.synthetic?r.interpretation.replace(test,''):r.interpretation)}</small>
    <div>${plot(r.frames,true)}</div>
    <details class="pg-gaps"><summary>两两相减 · B − A、峰帧 − A、峰帧 − B</summary>
      ${r.differences.map(d=>`<small><b>${names[d.left]} − ${names[d.right]}</b> · kJ/mol<br>GFN2-xTB ${exact(d.xtb_kj_mol)}<br>G09 ${exact(d.g09_kj_mol)}<br>变化 ${exact(d.shift_kj_mol)}</small>`).join('')}
    </details>
    <small>气相 PBE0 / 6-31G(d,p) 固定几何单点。${warning}三点不能确认过渡态、IRC、真实势垒、自由能或速率。若高低改变，先核对构型和收敛，再评估方法与基组。</small>
    <details id="pg-evidence"><summary>查原始能量（Eh）、选择顺序和日志行号</summary>
      <small>Gaussian 09 Rev. ${esc(r.revision)} · ${r.atoms_count} 个原子 · ${r.electrons} 电子 · ${r.basis_functions} 个球基函数 · 0 1</small>
      <small><code>${esc(r.route)}</code></small>
      <small>末态原包 ${esc(r.package_version)} SHA-256　<code>${r.sha256}</code></small>
      <small>松弛原包 SHA-256　<code>${r.descent_zip_sha256}</code></small>
      ${r.frames.map(point).join('')}
    </details>
    <div id="pg-export" class="ps-ack">
      <label class="check"><input type="checkbox" id="pg-share" autocomplete="off">同意再提交同一组四份原件到本机重核，保存坐标、输入、核对表、报告与摘要</label>
      <small>不含原日志和文件名。保留净化后的数值证据和原日志 SHA-256，分享前请确认权限。下载许可 ${expires_in} 秒内有效一次。</small>
      <button id="pg-save" type="button" class="primary" disabled>${icon('download')}保存核对 ZIP</button>
    </div>
    <p id="pg-saved" role="status" tabindex="-1"></p>
  </div>`
}
