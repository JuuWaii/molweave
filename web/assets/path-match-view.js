import { esc, icon } from './ui.js'
import { amount } from './path-energy.js'

const names={xtb:'xTB',pyscf:'PySCF',g09:'G09'}
const labels={A:'A',peak:'峰帧',B:'B'}
const compact=x=>x&&Math.abs(x)<.001?(x>0?'+':'')+x.toExponential(1):amount(x)
const exact=x=>(x>0?'+':'')+x
const hash=(label,h)=>`<small>${label} SHA-256　<code>${h}</code></small>`
const synthetic=k=>k==='g09'?'合成格式测试，未执行 Gaussian。':'PySCF 合成格式测试，未执行 PySCF。'

export function panel() {
  return `<details id="pmt-panel">
    <summary id="pmt-open">重看三点结果 · 单份或两份 ZIP</summary>
    <div id="pmt-body" class="ps-read">
      <p>选此前保存的 <b>MW-path-PBE0.zip</b> 或 <b>MW-path-G09.zip</b>。一次选两份，可对照同一构型在两个程序中的相对能量。顺序不限。</p>
      <small>须来自上方完全相同的末态原包。PySCF 结果从 0.127 起，Gaussian 09 从 0.128 起。若手里是三份 .log 或 .out，请用「核对外来结果」。</small>
      <div class="row wrap report-pick">
        <label class="outline">${icon('archive')}<span id="pmt-label">选择结果 ZIP</span>
          <input id="pmt-files" type="file" multiple accept=".zip,application/zip" autocomplete="off" aria-describedby="pmt-info"></label>
        <small id="pmt-info" role="status">选 1 或 2 份，每份 ≤ 2 MiB</small>
        <button id="pmt-clear" type="button" class="text" hidden>清除结果包</button>
      </div>
      <div id="pmt-options" class="ps-ack">
        <label class="check"><input type="checkbox" id="pmt-consent" autocomplete="off" disabled>我有权查看，同意把当前末态原包和所选结果 ZIP 交给本机只读核对</label>
        <small>不运行包内文件，不调用引擎，不联网或写项目。只检查包内记录是否自洽，无法认证来源或证明实际执行。</small>
        <button type="button" class="primary" id="pmt-check" disabled>核对并重看</button>
      </div>
      <div id="pmt-wait" class="row wrap" hidden><span id="pmt-status" role="status"></span>
        <button type="button" class="outline" id="pmt-cancel">取消等待</button></div>
      <p id="pmt-error" role="alert" tabindex="-1" class="ps-risk"></p>
      <div id="pmt-output"></div>
    </div>
  </details>`
}

function ranking(r,k) {
  const order=r.orders[k]
  return order.map((role,i)=>{
    if(!i) return labels[role]
    const prev=order[i-1]
    const d=r.differences.find(x=>[role,prev].includes(x.left)&&[role,prev].includes(x.right))
    return (d.values[k]===0?' = ':' → ')+labels[role]
  }).join('')
}

function comparison(r,all) {
  const values=r.frames.flatMap(f=>all.map(k=>f.relative[k]))
  const lo=Math.min(0,...values),hi=Math.max(0,...values)
  const pos=x=>hi===lo?50:(x-lo)/(hi-lo)*100
  const zero=pos(0)
  const cell=x=>`<td><b>${compact(x)}</b><span aria-hidden="true" style="--zero:${zero}%;--left:${Math.min(pos(x),zero)}%;--w:${Math.abs(pos(x)-zero)}%"></span></td>`
  return `<table id="pmt-energy">
    <caption>各自相对 A · kJ/mol</caption>
    <thead><tr><th>构型</th>${all.map(k=>`<th scope="col">${names[k]}</th>`).join('')}</tr></thead>
    <tbody>${r.frames.map(f=>`<tr><th scope="row">${labels[f.role]}</th>${all.map(k=>cell(f.relative[k])).join('')}</tr>`).join('')}</tbody></table>
    <small>三帧固定几何，竖线为各自的零点。正值高于 A，负值低于 A。仅比较同列内的电子能差。</small>`
}

function gaps(r,all) {
  return `<details id="pmt-gaps"><summary>两两相减与变化量 · kJ/mol</summary>
    <small>每个程序先用左边构型减右边构型。再比较这些差值，避免跨程序相减绝对能。</small>
    <div class="pmt-three">${r.differences.map(d=>`<div><b>${labels[d.left]} − ${labels[d.right]}</b>
      ${all.map(k=>`<small>${names[k]}　${exact(d.values[k])}</small>`).join('')}
      ${all.slice(1).map(k=>`<small>${names[k]} − xTB　${exact(d.shifts[k])}</small>`).join('')}
      ${d.g09_minus_pyscf===null?'':`<strong>G09 − PySCF　${exact(d.g09_minus_pyscf)}</strong>`}
    </div>`).join('')}</div></details>`
}

function evidence(r) {
  const description=f=>f.image?'CI-NEB 第 '+f.image+' 帧':(f.sign<0?'负侧':'正侧')+'接受步 '+f.step
  return `<details id="pmt-evidence"><summary>逐帧查原值、收敛与来源</summary>
    <small>末态原包 ${r.package_version} · ${r.atoms_count} 个原子 · ${r.electrons} 电子。帧号从 0 计，与原交接三帧 XYZ 同序。可在「准备输入」中查看原子坐标。</small>
    ${hash('末态原件',r.sha256)}${hash('内含松弛包',r.descent_zip_sha256)}
    ${r.reports.map(x=>`<small><b>第 ${x.index} 份 · ${esc(x.engine)}</b> · 机理谱 ${x.version}${x.synthetic?' · '+synthetic(x.method):''}</small>
      ${hash('结果包',x.sha256)}`).join('')}
    ${r.frames.map(f=>`<details id="pmt-point-${f.frame}"><summary>${f.frame} · ${labels[f.role]} · ${description(f)}</summary>
      ${hash('坐标',f.xyz_sha256)}
      <small>GFN2-xTB　${f.eh.xtb} Eh</small>
      ${r.reports.map(({method:k})=>`<small>${names[k]}　${f.eh[k]} Eh · SCF ${f.cycles[k]} 轮</small>
        ${hash(k==='g09'?'G09 原日志（仅摘要）':'PySCF 输出',f.evidence_sha256[k])}`).join('')}
    </details>`).join('')}
    ${r.limits.map(s=>`<small>${esc(s)}</small>`).join('')}
  </details>`
}

export function result({result:r}) {
  const methods=r.reports.map(x=>x.method),all=['xtb',...methods]
  const near=r.differences.some(d=>all.some(k=>Math.abs(d.values[k])<r.near_zero_kj_mol))
  const testNote=r.warnings.find(x=>x.startsWith('含')&&x.includes('合成格式测试'))
  const testLabel=r.reports.filter(x=>x.synthetic).map(x=>synthetic(x.method)).join(' ')
  const title=r.synthetic?testLabel+'请勿将这些读数用于研究。':near?'有接近读数，请谨慎比较':r.order_changed?'相对高低发生变化':'三帧排序一致'
  return `<div id="pmt-result" class="ps-read">
    <div class="ps-band">
      <h3 id="pmt-title" tabindex="-1">${title}</h3>
      <div class="row wrap"><span>由低到高</span>${all.map(k=>`<span>${names[k]}　${ranking(r,k)}</span>`).join('')}</div>
    </div>
    ${r.warnings.filter(x=>x!==testNote).map(s=>`<small class="ps-risk">${esc(s)}</small>`).join('')}
    ${comparison(r,all)}
    <small>${esc(testNote?r.interpretation.replace(testNote,''):r.interpretation)}</small>
    ${gaps(r,all)}
    <small>GFN2-xTB 与 PBE0 / 6-31G(d,p) 气相单点。方法和基组同名也不保证程序实现、网格和收敛标准相同。小能差或排序变化请先复查坐标、收敛与计算设置。三点不能确认势垒、IRC、速率或热力学。</small>
    <small>${methods.includes('pyscf')?'PySCF 重核任务、输出和收敛记录。':''}${methods.includes('g09')?'G09 归档只含净化证据，没有原日志，不能代替重新核对三份日志。':''}未重算电子结构，无法认证执行或来源。</small>
    ${evidence(r)}
    <div class="ps-ack" id="pmt-export">
      <label class="check"><input id="pmt-share" type="checkbox" autocomplete="off">同意把同一组原件再次交给本机复核并保存对照 ZIP</label>
      <small>内含离线报告、comparison.svg、数表和来源摘要。不带原日志、项目或来源 ZIP。</small>
      <button id="pmt-save" type="button" class="primary" disabled>${icon('download')}保存对照 ZIP</button>
    </div>
    <p id="pmt-saved" role="status" tabindex="-1"></p>
  </div>`
}
