import { esc, icon, warnings } from './ui.js'

export function combinedStart() {
  return `<div id="gc-root">
    <input id="gc-file" type="file" accept=".log,.out" hidden>
    <div id="gc-status" role="status"></div>
    <button type="button" class="outline" data-gc="stop" hidden>取消读取</button>
    <div id="gc-start" class="stack">
      <div class="gm-welcome">
        ${icon('layers',28)}
        <h3>一份 Opt Freq 日志，从优化末步看到振型</h3>
        <p>选择 Gaussian 09 自动接续频率计算的完整 .log 或 .out（最多 4 MiB）。两段都需正常结束。</p>
        <div class="row"><button type="button" class="primary" data-gc="choose">${icon('upload')}选择连算日志</button></div>
      </div>
      <div class="gopt-lessons">
        <strong>用水分子练习</strong><small>两例均为手工构造的虚构数据，未运行 Gaussian。</small>
        <div class="row wrap">
          <button type="button" class="outline" data-gc="matched">${icon('check')}末结构一致</button>
          <button type="button" class="outline" data-gc="conflict">${icon('warn')}构型冲突</button>
        </div>
      </div>
      <small>日志可能含姓名和路径。只选有权使用的文件，仅在本机内存核对，关闭后需重新选取。不会写入项目、联网或启动计算。</small>
      <details><summary>我的文件适合这个入口吗？</summary>
        <p>适合气相基态闭壳层单重态、常规 HF 或受支持的 DFT、标准基组、无约束优化。限 2–100 个原子、最多 500 步。</p>
        <p>只接收 Opt Freq 自动生成的一段 Link1 续算。自定义多任务、拼接、截断、溶剂模型和特殊路径不适用。两份日志请用「核对优化与频率」，单独任务请用优化或振动阅读器。</p>
      </details>
    </div>
    <div id="gc-report"></div>
  </div>`
}

function proof(v) {
  const {opt:o,freq:f,checks:d,thermo:t}=v,s=o.steps.at(-1)
  const approx=x=>Number(x.toPrecision(6))
  return `<details id="gc-proof">
    <summary>核对两段衔接、原行号与热化学${t?'摘要':'范围'}</summary>
    <div class="gc-evidence">
      <div><b>Opt · 末步 ${s.index}</b>
        <p>路由 ${o.route_line} · 电荷与多重度 ${o.charge_line} · 标准取向 ${s.orientation_line} · 基组 ${s.basis_line} · 优化完成 ${o.status_line} · 正常结束 ${o.end_line}</p>
        <span>SCF ${esc(s.energy_printed)} Eh · 第 ${s.scf_line} 行</span>
      </div>
      <div><b>Freq · 自动继承</b>
        <p>Link1 ${v.link_line} · 路由 ${f.route_line}${f.checkpoint_line?` · 读取检查点 ${f.checkpoint_line}`:''} · 电荷与多重度 ${f.charge_line} · 标准取向 ${f.orientation_line} · 基组 ${f.basis_line} · 正常结束 ${f.end_line}</p>
        <span>SCF ${esc(f.energy_printed)} Eh · 第 ${f.scf_line} 行</span>
      </div>
    </div>
    ${f.stationary_check?`<p>频率段第 ${f.stationary_check.step_line} 行起为驻点复查，不另计优化步。</p>`:''}
    <p>上述行号从整份文件第 1 行起算。${esc(f.scf_method)} 能量差（Freq − Opt 末步）${d.energy_delta_eh} Eh，允许绝对差 ≤ ${d.energy_tolerance_eh} Eh。</p>
    <p>同序等权叠合，只平移和正旋转。RMSD ${approx(d.rmsd_a)} Å，最大残差 ${approx(d.max_residual_a)} Å，原子对距离最大绝对差 ${approx(d.max_distance_delta_a)} Å。限六位小数坐标的打印精度，不解读舍入量级的细小差别。读图和位移仍按各段原取向。</p>
    ${t?`<p>热化学 · ${t.temperature_k} K，${t.pressure_atm} atm（第 ${t.temperature_line} 行）。零点能校正 ${t.zpe_eh} Eh（第 ${t.zpe_line} 行），含校正的 G 总量 ${t.gibbs_eh} Eh（第 ${t.gibbs_line} 行）。请勿重复加上校正。</p>`:'<p>没有可供本工具核对的热化学摘要，不推算热校正或自由能。</p>'}
    ${warnings(v.warnings)}
    <small>整份日志 SHA-256　${v.source_sha256} · 机理谱 ${esc(v.version)}</small>
  </details>`
}

export function combinedResult(v) {
  const {opt:o,freq:f}=v
  return `<div class="gm-source row between wrap">
    <div><div class="row wrap"><span class="badge ${v.synthetic?'amber':'neutral'}">${v.synthetic?'合成示例 · 数据虚构':'外部文件 · 只读'}</span>
      <strong>${esc(o.method)} / ${esc(o.basis)}</strong><span class="gopt-yes">优化完成 · 两段正常结束</span></div>
      <small>${esc(o.revision)} · ${o.atom_count} 原子 · 电荷 ${o.charge} · 多重度 ${o.multiplicity} · ${f.linear?'线性':'非线性'} · 虚频 ${f.negative_count} · |波数| &lt; 100 cm⁻¹ 共 ${f.low_count}</small>
    </div>
    <button type="button" class="outline" data-gc="reset">${icon('folder')}换一份日志</button>
  </div>
  <div class="gc-steps" role="group" aria-label="同一文件的两个阶段">
    <button type="button" data-gc="opt" aria-pressed="true" aria-controls="gc-pane">优化 · ${o.step_count} 步<small>第 ${o.start_line}–${o.end_line} 行</small></button>
    <button type="button" data-gc="freq" aria-pressed="false" aria-controls="gc-pane">振动 · ${f.mode_count} 个振型<small>第 ${f.start_line}–${f.end_line} 行</small></button>
  </div>
  <div class="gc-read row between wrap">${proof(v)}
    <button type="button" class="text" data-gc="review" hidden>${icon('download')}核对下载范围</button>
  </div>
  <small>仅核对日志中可见的一致性。频率对应优化末步，虚频与低频需复查，不能据此确认极小值或机理。</small>
  <div id="gc-pane"></div>
  <div id="gc-export" hidden>
    <strong id="gc-selection" aria-live="polite"></strong>
    <small id="gc-scope">含全部 ${o.step_count} 步坐标、频率段取向、所有振型位移、所选振型动画及核对图表与来源摘要。可用 VMD 手动打开 optimization.xyz 或 mode.xyz。包内不含原日志、文件名和路径。</small>
    <label class="check"><input type="checkbox" id="gc-confirm" autocomplete="off" aria-describedby="gc-selection gc-scope"><span>已核对分享范围，确认下载以上坐标和位移。</span></label>
    <div class="row wrap">
      <button type="button" class="primary" data-gc="save" disabled>${icon('download')}下载连算 ZIP</button>
      <button type="button" class="outline" data-gc="abort" hidden>取消下载</button>
    </div>
    <small role="status" id="gc-feedback"></small>
  </div>`
}
