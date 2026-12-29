// Read-only curve data never cross the page boundary. No DOM, network, storage
// or input-derived code. Only the explicit report call creates an attachment.
const encoder = new TextEncoder()
const fail = message => { throw new Error(message) }
const info = (line, message) => fail(`第 ${line} 行${message}。请核对原文件及列设置。`)
const finite = Number.isFinite
const validNumber = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d{1,3})?$/
const maxSize = 2 * 1024 * 1024
const maxPoints = 50000
const curves = new WeakSet()
const sources = new WeakSet()
const freeze = Object.freeze
const demoHeader = 'Wavenumber (cm-1),%T [SYNTHETIC]'
const demoPoint = x => {
  const band = (center, width) => Math.exp(-0.5 * ((x - center) / width) ** 2)
  return (97 - 66 * band(1598, 19) - 41 * band(3644, 31)).toFixed(6)
}

export function exampleCurve() {
  const lines = [demoHeader]
  for (let x = 4000; x >= 400; x -= 2) lines.push(`${x},${demoPoint(x)}`)
  return lines.join('\r\n') + '\r\n'
}

async function sha(bytes) {
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('')
}

// Quoted labels and individual quoted numbers are allowed. No multiline
// cells, comments, guessed separator, decimal commas or ignored columns.
function decode(bytes) {
  if (!(bytes instanceof Uint8Array) || !bytes.length || bytes.length > maxSize)
    fail('请选择单份非空、≤ 2 MiB 的两列 UTF-8 曲线。')
  let text
  try { text = new TextDecoder('utf-8', {fatal: true}).decode(bytes) }
  catch { fail('曲线编码无效。请另存为 UTF-8 文本。') }
  if (/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u061c\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]|\r(?!\n)/u.test(text))
    fail('曲线含异常控制符或换行，请使用 LF 或 CRLF。')
  const lines = text.replace(/\r?\n$/, '').split(/\r?\n/, maxPoints + 2)
  if (lines.length > maxPoints + 1) fail('最多 50,000 个采样点和一行表头。')
  if (lines.length < 2) fail('至少需要两个独立采样点。')
  const delimiter = lines[0].includes('\t') ? '\t' : ','
  return {lines, delimiter}
}

function cells(line, i, separator) {
  if (line.length > 256) info(i, '过长，单行最多 256 个字符')
  if (line.includes(separator === ',' ? '\t' : ',')) info(i, '混用分隔符或小数逗号')
  const cols = line.split(separator)
  if (cols.length !== 2) info(i, '需要恰好两列，不能跳过空行')
  return cols.map(col => {
    let value = col.trim()
    if (value.startsWith('"') && value.endsWith('"')) value = value.slice(1, -1).trim()
    if (!value || value.includes('"')) info(i, '存在空值或引号未配对')
    return value
  })
}

export function inspectCurve(bytes) {
  const {lines, delimiter} = decode(bytes)
  const rows = lines.slice(0, 5).map((line, j) => ({line: j + 1, cells: cells(line, j + 1, delimiter)}))
  return {rows, row_count: lines.length, delimiter}
}

function headerType(value) {
  // Only accept entire, known labels. Never strip an arbitrary unit suffix.
  const s = value.normalize('NFKC').toLowerCase().replace(/−/g, '-').replace(/[\s_]/g, '')
  const b = s.replace(/\[([^\][]+)\]$/, '($1)')
  if (/^(?:x|wavenumbers?|波数|波數|波数值|cm\^?-1|1\/cm)$/.test(b) ||
      /^(?:x|wavenumbers?|波数|波數)(?:\/?cm\^?-1|\((?:cm\^?-1|1\/cm)\))$/.test(b)) return 'x'
  if (b === 'y') return 'y'
  if (/^(?:a|a10|abs\.?|absorbance|吸光度|十进吸光度|十進吸光度)(?:\(a(?:10)?\))?$/.test(b)) return 'A'
  if (/^(?:t|transmittance|透射比|透射率|透过率|透過率)(?:\(t\))?$/.test(b)) return 'T'
  if (/^(?:%t|%transmittance|百分透射比|百分透射率|百分透过率|(?:t|transmittance|透射比|透射率|透过率|透過率)(?:\/?%|\(%t?\)))$/.test(b)) return '%T'
  return null
}

const digits = raw => raw.split(/[eE]/, 1)[0].replace(/^[+-]/, '').replace('.', '').replace(/^0+|0+$/g, '')

function numeric(raw, i) {
  if (raw.length > 48 || !validNumber.test(raw))
    info(i, '需十进数字或 E 科学记数法，首行是列名时请勾选表头')
  const n = Number(raw)
  const significant = digits(raw)
  if (!finite(n) || (significant && (n === 0 || Math.abs(n) < 1e-300)) || significant.length > 17)
    info(i, '数值溢出、过小或有效数字超过 17 位')
  return n
}

// Disallow values just above an inclusive decimal upper bound that round
// onto the bound in binary64 (e.g. 1.0000000000000001 transmittance).
function above(n, raw, ceiling) {
  if (Math.abs(n) !== ceiling) return Math.abs(n) > ceiling
  const d = digits(raw)
  return d.length > 1 && d[0] === String(ceiling)[0]
}

function absorbance(y, raw, unit, line) {
  if (unit === 'A') {
    if (above(y, raw, 100)) info(line, '吸光度 A 须在 −100 到 100 之间')
    return y
  }
  const max = unit === 'T' ? 1 : 100
  if (y <= 0 || above(y, raw, max))
    info(line, `${unit} 须大于 0 且不超过 ${max}，零透射比没有有限吸光度`)
  // Guard the decimal input before log10 rounds a value just outside
  // the supported range to exactly 100, or a weak signal to zero.
  const min = unit === 'T' ? 1e-100 : 1e-98
  if (y < min || (y === min && digits(raw)[0] === '9'))
    info(line, '透射比过小，换算吸光度超出 100')
  if (y === max && digits(raw) !== '1')
    info(line, '透射比在双精度下与全透射无法区分')
  const t = y / max
  const a = t === 1 ? 0 : -Math.log10(t)
  if (!finite(a) || a > 100) info(line, '透射比过小，换算吸光度超出 100')
  return a
}

export async function parseCurve(bytes, options) {
  const {x_column, y_unit, header} = options || {}
  if (!options || Object.keys(options).length !== 3 || ![1, 2].includes(x_column) ||
      !['A', 'T', '%T'].includes(y_unit) || typeof header !== 'boolean')
    fail('请明确波数列、另一列的类型和首行是否为表头。')
  const {lines, delimiter} = decode(bytes)
  const xi = x_column - 1, yi = 1 - xi
  const count = lines.length - Number(header)
  if (count < 2 || count > maxPoints) fail('请提供 2–50,000 个数据点。')
  const tagged = lines[0] === demoHeader
  if (header) {
    const labels = cells(lines[0], 1, delimiter)
    if (tagged) labels[1] = '%T'
    if (headerType(labels[xi]) !== 'x' || ![y_unit, 'y'].includes(headerType(labels[yi])))
      info(1, '表头不能核对或与列义、单位矛盾，请用明确的波数 (cm⁻¹) 和 A、T 或 %T 列名')
  }
  const points = []
  let descending = false, sameDemo = count === 1801 && y_unit === '%T'
  for (let j = Number(header); j < lines.length; ++j) {
    const line = j + 1, row = cells(lines[j], line, delimiter)
    const raw_x = row[xi], raw_y = row[yi]
    const x = numeric(raw_x, line), y = numeric(raw_y, line)
    if (x <= 0 || above(x, raw_x, 50000)) info(line, '波数须大于 0 且不超过 50,000 cm⁻¹')
    const a = absorbance(y, raw_y, y_unit, line)
    if (points.length) {
      const prev = points.at(-1).x
      if (x === prev) info(line, '波数重复或在双精度下无法区分')
      if (points.length === 1) descending = x < prev
      if ((x < prev) !== descending) info(line, '波数次序改变，请使用严格递增或严格递减的列')
    }
    if (sameDemo) {
      const start = points[0]?.x ?? x
      const expected = start === 4000 ? 4000 - points.length * 2 : 400 + points.length * 2
      sameDemo = x === expected && y === Number(demoPoint(x))
    }
    points.push(freeze({line, x, y, a, raw_x, raw_y}))
  }
  const first = points[0].x, last = points.at(-1).x
  const curve = freeze({points: freeze(points), count, min: Math.min(first, last), max: Math.max(first, last),
    descending, sha256: await sha(bytes), x_column, y_unit, header, delimiter, synthetic: tagged || sameDemo})
  curves.add(curve)
  return curve
}

const positive = n => Number.isInteger(n) && n > 0
const isSha = s => typeof s === 'string' && /^[a-f0-9]{64}$/.test(s)
const version = s => typeof s === 'string' && /^0\.\d{1,4}\.0$/.test(s)
const same = (a, b) => finite(a) && finite(b) && Math.abs(a - b) <= 1e-9 * Math.max(Math.abs(a), Math.abs(b))
const requireSource = ok => {
  if (!ok) fail('计算来源、谱线或步长无法核对，请重新打开原始振动结果。')
}

function printed(view) {
  requireSource(typeof view.example === 'boolean' && typeof view.revision === 'string' &&
    /^G09Rev(?:A\.0[12]|[B-E]\.01)$/.test(view.revision) &&
    typeof view.method === 'string' && /^[A-Z0-9-]{2,16}$/.test(view.method) &&
    ['R' + view.method, 'U' + view.method].includes(view.scf_method) &&
    typeof view.basis === 'string' && /^[A-Za-z0-9][A-Za-z0-9()+*, -]{0,60}$/.test(view.basis) &&
    Array.isArray(view.modes) && view.modes.length === view.mode_count && view.mode_count <= 295)
  return view.modes.map((m, i) => {
    const x = m?.frequency_cm1, y = m?.ir_km_mol
    requireSource(m?.index === i + 1 && finite(x) && Math.abs(x) <= 50000 && finite(y) && y >= 0 &&
      positive(m.line) && (!i || x >= view.modes[i - 1].frequency_cm1))
    return freeze({index: m.index, x, y, line: m.line, mode_indices: freeze([m.index]),
      reason: x < 0 ? '虚频' : x === 0 ? '零波数' : y === 0 ? 'IR 打印零' : ''})
  })
}

function grouped(view, side) {
  const s = view.stencils?.[side]
  requireSource(view.method === 'GFN2-xTB' && view.tblite_version === '0.8.0' && version(view.source_version) &&
    Number(view.source_version.split('.')[1]) >= 61 &&
    Number(view.source_version.split('.')[1]) <= Number(view.version.split('.')[1]) &&
    s?.step_angstrom === [0.005, 0.010][side] && view.stencils.length === 2 &&
    typeof view.normalization_blocked === 'boolean' && view.group_tolerance_cm1 === 5 &&
    finite(view.signal_floor_e2_u) && view.signal_floor_e2_u >= 1e-8 &&
    Array.isArray(s.groups) && Array.isArray(s.modes) && s.modes.length === view.mode_count && view.mode_count <= 91)
  const groups = []
  for (const [i, m] of s.modes.entries()) {
    const x = m?.frequency_cm1
    requireSource(m?.index === i + 1 && finite(x) && (!i || x >= s.modes[i - 1].frequency_cm1) &&
      finite(m.strength_e2_u) && m.strength_e2_u >= 0)
    if (x <= 0) { requireSource(m.group_index === null); continue }
    if (!groups.length || x - groups.at(-1)[0].frequency_cm1 > view.group_tolerance_cm1) groups.push([])
    requireSource(m.group_index === groups.length)
    groups.at(-1).push(m)
  }
  requireSource(s.groups.length === groups.length)
  const top = Math.max(0, ...s.groups.map(g => g?.strength_e2_u))
  const threshold = view.signal_floor_e2_u
  requireSource((view.normalization_blocked ? top <= threshold : threshold === 1e-8) &&
    (top > threshold ? same(top, s.max_strength_e2_u) : s.max_strength_e2_u === null))
  return s.groups.map((g, i) => {
    const members = groups[i], ids = members.map(m => m.index)
    const sum = members.reduce((n, m) => n + m.strength_e2_u, 0)
    const x = g?.frequency_cm1, y = g?.relative
    requireSource(g?.index === i + 1 && x > 0 && Array.isArray(g.mode_indices) &&
      g.mode_indices.length === ids.length && ids.every((n, k) => g.mode_indices[k] === n) &&
      g.min_cm1 === members[0].frequency_cm1 && g.max_cm1 === members.at(-1).frequency_cm1 &&
      same(x, members.reduce((n, m) => n + m.frequency_cm1, 0) / ids.length) && same(sum, g.strength_e2_u) &&
      (g.strength_e2_u <= threshold ? y === null : y > 0 && y <= 100 && same(y, 100 * (sum / top))))
    return freeze({index: g.index, x, y, line: null, mode_indices: freeze(ids),
      strength_e2_u: g.strength_e2_u, min_cm1: g.min_cm1, max_cm1: g.max_cm1,
      reason: y !== null ? '' : view.normalization_blocked ? '两步不宜归一' : '未超过显示底限'})
  })
}

// Called only after the existing view-specific checks. Copy a minimal, immutable
// projection. No log, coordinates, project name, query, token or Raman data.
export function makeSource(kind, view, side = null) {
  const g = kind === 'g09'
  requireSource((g ? side === null : kind === 'xtb' && [0, 1].includes(side)) &&
    isSha(view?.source_sha256) && version(view.version) && positive(view.mode_count) &&
    Number.isInteger(view.charge) && positive(view.multiplicity))
  const sticks = g ? printed(view) : grouped(view, side)
  const modes = g ? view.modes : view.stencils[side].modes
  const step = g ? null : view.stencils[side].step_angstrom
  const label = g ? `${view.example ? '合成示例 · ' : ''}${view.revision} · ${view.scf_method} / ${view.basis}`
    : `气相 GFN2-xTB · ${step.toFixed(3)} Å · 峰组均值`
  const source = freeze({
    kind, label, unit: g ? 'km/mol' : '相对强度 (0–100)', version: view.version,
    source_sha256: view.source_sha256, example: g && view.example, side, step_angstrom: step,
    charge: view.charge, multiplicity: view.multiplicity, sticks: freeze(sticks),
    negative_count: modes.filter(m => m.frequency_cm1 < 0).length,
    low_count: modes.filter(m => Math.abs(m.frequency_cm1) < 100).length,
    ...(g ? {revision: view.revision, method: view.method, scf_method: view.scf_method, basis: view.basis}
      : {source_version: view.source_version, method: view.method, tblite_version: view.tblite_version,
        group_tolerance_cm1: view.group_tolerance_cm1, signal_floor_e2_u: view.signal_floor_e2_u,
        normalization_blocked: view.normalization_blocked})
  })
  sources.add(source)
  return source
}

export function compare(curve, source, marks) {
  if (!curves.has(curve) || !sources.has(source)) fail('对照数据已失效，请重新选择曲线和计算来源。')
  if (!Array.isArray(marks) || marks.length > 32) fail('最多标记 32 个原始采样点。')
  const xs = source.sticks.filter(s => s.x > 0).map(s => s.x)
  const eligible = source.sticks.filter(s => !s.reason && s.x >= curve.min && s.x <= curve.max)
  const used = new Set(), rows = []
  for (const mark of marks) {
    const {line, index} = mark || {}
    if (!positive(line) || Object.keys(mark).length !== 2 || used.has(line)) fail('请检查重复或无效的标记行号。')
    const point = curve.points[line - curve.points[0].line]
    if (point?.line !== line) fail('标记必须指向文件中的原始采样点。')
    const stick = index === null ? null : eligible.find(s => s.index === index)
    if (stick === undefined) fail('请选择曲线范围内有正 IR 信号的振型或峰组，也可只标记采样点。')
    used.add(line)
    rows.push({point, stick, delta: stick ? point.x - stick.x : null})
  }
  return {rows, eligible, min: Math.min(curve.min, ...xs), max: Math.max(curve.max, ...xs)}
}

const software = {
  name: 'MolWeave 机理谱', authors: 'MolWeave contributors',
  copyright: 'Copyright (c) 2026 MolWeave contributors',
  source: 'https://github.com/JuuWaii/molweave',
  license: 'LicenseRef-MolWeave-NC-Attribution-1.0',
  terms: '公开源码，非商业免费，商用须事先另获书面许可。下载、使用、修改和分发均须保留来源。'
}
const references = ['https://goldbook.iupac.org/terms/view/A00028', 'https://goldbook.iupac.org/terms/view/T06484']
const deltaRule = 'Δ = 原采样波数 − 所选计算波数，单位 cm⁻¹。正值表示采样位置的波数更高。'
const status = (c, s) => s.reason || (s.x < c.min || s.x > c.max ? '超出采样范围' : '')
const provenance = (c, s) => [
  c.synthetic ? '合成教学曲线' : '用户曲线',
  s.example ? '合成振型示例' : s.kind === 'g09' ? '外部日志' : '本机频率记录'
].join(' · ')

// Fixed headers, controlled fields and validated numeric tokens only. Never
// copy a file name, arbitrary column title or comment to a spreadsheet.
function csv(labels, rows) {
  const cell = v => {
    if (v === null) return ''
    const t = String(v)
    if (/[\n\r"]/.test(t) || (/^[=+\-@\s]/.test(t) && !validNumber.test(t)))
      fail('表格值无法安全导出。')
    return t.includes(',') ? '"' + t + '"' : t
  }
  return '\ufeff' + labels.split(' ').join(',') + '\r\n' + rows.map(row => row.map(cell).join(',')).join('\r\n') + '\r\n'
}

function tables(c, s, {rows}) {
  const g = s.kind === 'g09'
  const strength = b => g ? [b.y, null, null] : [null, b.y, b.strength_e2_u]
  return {
    'curve.csv': csv('line wavenumber_cm1 original_y y_unit absorbance_A', c.points.map(
      p => [p.line, p.raw_x, p.raw_y, c.y_unit, p.a])),
    'sticks.csv': csv(
      'index mode_indices wavenumber_cm1 ir_km_mol relative_100 strength_e2_u step_angstrom min_cm1 max_cm1 frequency_line eligible exclusion',
      s.sticks.map(b => [b.index, b.mode_indices.join(' '), b.x, ...strength(b), s.step_angstrom,
        b.min_cm1 ?? null, b.max_cm1 ?? null, b.line, status(c, b) ? 0 : 1, status(c, b)])),
    'marks.csv': csv(
      'mark line wavenumber_cm1 original_y y_unit absorbance_A index mode_indices calculated_cm1 delta_cm1 ir_km_mol relative_100 strength_e2_u step_angstrom frequency_line',
      rows.map(({point: p, stick: b, delta}, i) => [i + 1, p.line, p.raw_x, p.raw_y, c.y_unit, p.a,
        b?.index ?? null, b?.mode_indices.join(' ') ?? null, b?.x ?? null, delta,
        ...(b ? strength(b) : [null, null, null]), s.step_angstrom, b?.line ?? null]))
  }
}

function notes(c, s, result) {
  const g = s.kind === 'g09'
  return `红外曲线与计算棒谱手动对照
${provenance(c, s)}。${c.synthetic || s.example ? '含合成教学数据，不可作为实测或真实归属证据。' : '仅核对所给数值，不能认证样品或测量来源。'}
${s.label}。总电荷 ${s.charge} e，多重度 ${s.multiplicity}。虚频 ${s.negative_count} 个，绝对波数低于 100 cm⁻¹ 的振型 ${s.low_count} 个。
${s.negative_count ? '有虚频，整份对照只供诊断。先检查负曲率方向和结构收敛。' : ''}低波数对数值及几何敏感，宜复核原始位移、投影和残余力。
原曲线 SHA-256  ${c.sha256}
计算来源 SHA-256  ${s.source_sha256}

从 comparison.svg 看覆盖范围。上方为十进吸光度，线段只连接按原序排列的 ${c.count} 个采样点。
原表第 ${c.x_column} 列为波数 cm⁻¹，第 ${3 - c.x_column} 列为 ${c.y_unit}，${c.header ? '首行为表头' : '无表头'}。
curve.csv 保存原始行号、两列数字文本和换算值，不带原文件、原表头、路径或计算坐标。需要保留数字写法时请按文本导入原值列。
A 列照录。T 为正透射比，%T 先除以 100，再取 A = −log₁₀ T。没有平滑、基线校正、波数校准或自动寻峰。

下方的计算棒与曲线共用波数轴，各自纵轴不可比较。sticks.csv 逐号列出原值及能否手选。
${g ? 'Gaussian 09 按原振型号与频率表行号定位，IR 强度为 km/mol。负频与零频保留在表中，打印零可能含舍入。没有使用 Raman 活性。'
    : `GFN2-xTB，tblite ${s.tblite_version}，源记录版本 ${s.source_version}，本次选用 ±${s.step_angstrom.toFixed(3)} Å 位移。每组从首个正频起跨度 ≤5 cm⁻¹，位置是组内算术平均。组和用 e²/u，超过底限且步长核验允许时才按该套全谱最高组归一到 100。底限为 ${s.signal_floor_e2_u} e²/u。组号与原振型号分列，不按相同编号跨步长配对。`}
${s.normalization_blocked ? '两套步长的结果不支持可靠归一，均保留组和，不能配对。\n' : ''}曲线范围外、非正频、打印零或未归一的棒不能配对。可选 ${result.eligible.length} 条，含义仅为允许手选对照。
marks.csv 共 ${result.rows.length} 个手工标记，按加标顺序。未配对的计算波数和差值留空。${deltaRule}
标记指向具体采样行，未必是峰顶。近邻、简并、多振型重叠和仪器分辨率会影响判断。请另核样品、环境、理论层级和谐振近似。任何差值均不自动确定归属、物种或机理。

summary.json 给出本次选择、纵轴、原始行号与来源范围。manifest.json 列文件，SHA256SUMS 用于校验其余全部文件。
定义见 IUPAC Gold Book，${references.join(' 和 ')}。
${software.name} ${s.version} · ${software.copyright}
${software.source}
${software.terms}
${software.source}/blob/main/LICENSE
`
}

const short = n => String(Number(n.toPrecision(7)))
const xml = text => String(text).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
const px = x => x.toFixed(4)

// A full-range SVG. One path vertex per actual sample, even in a dense band.
// Numbers and connectors denote manual marks only. No correspondence is inferred.
function figure(c, s, {rows, min, max}) {
  const height = 800 + 27 * Math.ceil(rows.length / 2)
  const parts = [
    `<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="${height}" viewBox="0 0 1280 ${height}">`,
    '<title>红外采样与计算棒谱 · 全范围手动对照</title>',
    '<rect width="100%" height="100%" fill="white"/>',
    '<g font-family="Arial, PingFang SC, Microsoft YaHei, sans-serif" fill="#132f43" font-size="16">'
  ]
  const text = (x, y, content, size=16, align='start') =>
    parts.push(`<text x="${x}" y="${y}" text-anchor="${align}" font-size="${size}">${xml(content)}</text>`)
  const line = (a,b,u,v,color,width=1,dash='') =>
    parts.push(`<path d="M${px(a)} ${px(b)} L${px(u)} ${px(v)}" fill="none" stroke="${color}" stroke-width="${width}"${dash ? ' stroke-dasharray="'+dash+'"' : ''}/>`)
  const dot = (x,y,r,color,fill='white') =>
    parts.push(`<circle cx="${px(x)}" cy="${px(y)}" r="${r}" fill="${fill}" stroke="${color}" stroke-width="2"/>`)
  const g = s.kind === 'g09', left=145, right=1195, teal='#007269', blue='#275792', accent='#b33e05'
  const X = v => left + ((max - v) / (max - min)) * (right - left)
  let high=0, low=0
  for (const p of c.points) { high = Math.max(high, p.a); low = Math.min(low, p.a) }
  const A = a => high === low ? 220 : 120 + ((high - a) / (high - low)) * 200
  const top = g ? Math.max(0, ...s.sticks.filter(b => b.x > 0).map(b => b.y)) : 100
  const Y = y => top ? 584 - (y / top) * 182 : 584
  text(40,41,'红外曲线与计算棒谱',27)
  text(1235,41,provenance(c,s),18,'end')
  text(40,75,s.label + '   ·   手动标记 ' + rows.length + ' 处')
  text(40,106,`十进吸光度 A   ·   原列 ${c.y_unit}   ·   ${c.count} 点，连接线仅引导视线`,17)
  text(40,389,g ? 'Gaussian 09   /   IR 强度 (km/mol)' : 'GFN2-xTB   /   峰组相对棒高 (0–100)',17)
  text(1230,389,'共用横轴，纵轴独立',15,'end')
  for (let j=0;j<=4;j++) {
    if (high !== low || j === 0) {
      const a = low + (high - low) * j / 4
      text(129,A(a)+5,short(a),14,'end')
      line(left,A(a),right,A(a),'#dbe5e9')
    }
    if (top || j === 0) {
      const y = top * j / 4
      text(129,Y(y)+5,short(y),14,'end')
      line(left,Y(y),right,Y(y),'#dbe5e9')
    }
  }
  if (low < 0 && high > 0) line(left,A(0),right,A(0),'#829eaa')
  const ticks = (max - min) / max < 1e-5 ? 1 : 6
  for (let j=0;j<=ticks;j++) {
    const pos=left+(right-left)*j/ticks
    const x=j===0?max:j===ticks?min:max-(max-min)*j/ticks
    line(pos,120,pos,320,'#e3ecf0')
    line(pos,402,pos,584,'#e3ecf0')
    text(pos,609,ticks===1?String(x):short(x),15,'middle')
  }
  text(670,640,'波数 / cm⁻¹',17,'middle')
  parts.push(`<path id="curve" fill="none" stroke="${teal}" stroke-width="1.7" d="M${c.points.map(p=>px(X(p.x))+' '+px(A(p.a))).join(' L')}"/>`)
  if (c.count <= 150) for (const p of c.points) dot(X(p.x),A(p.a),1.8,teal,teal)
  for (const b of s.sticks) if (b.x > 0) {
    const x=X(b.x), color=status(c,b)?'#83909b':blue
    if (b.y === null) {
      line(x-3,581,x+3,587,color,2)
      line(x-3,587,x+3,581,color,2)
    } else if (b.y === 0) dot(x,584,3,color)
    else line(x,584,x,Y(b.y),color,2.2)
  }
  if (!s.sticks.some(b=>b.x>0&&b.y>0)) text(662,493,'没有可画的正频正强度棒',17,'middle')
  rows.forEach(({point:p,stick:b,delta}, i) => {
    const x=X(p.x), y=A(p.a)
    dot(x,y,5,accent)
    line(x,y,x,332,accent,1.1,'4 5')
    if (b) {
      const u=X(b.x)
      line(x,332,u,364,accent)
      line(u,399,u,Y(b.y),accent,1.2,'4 5')
      dot(u,Y(b.y),4,accent)
    }
    const detail=b ? `${g?'振型':'组'} ${b.index}    Δ ${delta>0?'+':''}${short(delta)}` : '未配对'
    text(40+610*(i%2),741+27*Math.floor(i/2),`${i+1}.   第 ${p.line} 行    ${short(p.x)} cm⁻¹      ${detail}`)
  })
  const labels = []
  rows.forEach(({point}, i) => {
    const x = X(point.x)
    if (labels.every(other => Math.abs(x - other) > 27)) {
      labels.push(x)
      dot(x,341,11,accent)
      text(x,346,i+1,13,'middle')
    }
  })
  text(40,674,'橙圈为标记和所选计算棒，密集处省略部分编号。灰色不可配对，空心小圈为零，× 为未归一。非正波数只列表。')
  text(40,701,'Δ = 采样 − 计算（cm⁻¹）。邻近点可能重叠，按 marks.csv 逐行查值。未经校准或拟合，不能据此认定归属。')
  text(40,height-35,`${software.name} ${s.version}   ·   ${software.authors}   ·   ${software.source}`,14)
  text(1235,height-35,`曲线 ${c.sha256.slice(0,12)}…    计算 ${s.source_sha256.slice(0,12)}…`,14,'end')
  return parts.join('\n')+'\n</g></svg>\n'
}

// Small bounded ZIP32 (stored, fixed ASCII member names, no executable bits).
// CRC-32 is for ZIP readers; SHA256SUMS independently covers every other file.
const crcTable = Uint32Array.from({length: 256}, (_, n) => {
  for (let i = 0; i < 8; i++) n = n & 1 ? (n >>> 1) ^ 0xedb88320 : n >>> 1
  return n
})
function crc32(data) {
  let n = -1
  for (const b of data) n = (n >>> 8) ^ crcTable[(n ^ b) & 255]
  return ~n >>> 0
}

async function zip(texts) {
  const files = [], local = [], central = []
  let sums = '', offset = 0, size = 0
  for (const [name, text] of Object.entries(texts)) {
    const data = encoder.encode(text)
    sums += `${await sha(data)}  ${name}\n`
    files.push([name, data])
  }
  files.push(['SHA256SUMS', encoder.encode(sums)])
  for (const [name, data] of files) {
    const path = encoder.encode(name)
    const header = new DataView(new ArrayBuffer(30))
    header.setUint32(0, 0x04034b50, true)
    header.setUint16(4, 20, true)
    header.setUint16(12, 33, true) // DOS 1980-01-01
    header.setUint32(14, crc32(data), true)
    header.setUint32(18, data.length, true)
    header.setUint32(22, data.length, true)
    header.setUint16(26, path.length, true)
    local.push(header, path, data)
    const directory = new DataView(new ArrayBuffer(46))
    directory.setUint32(0, 0x02014b50, true)
    directory.setUint16(4, 20, true)
    new Uint8Array(directory.buffer, 6, 26).set(new Uint8Array(header.buffer, 4))
    directory.setUint32(42, offset, true)
    central.push(directory, path)
    offset += 30 + path.length + data.length
    size += 46 + path.length
  }
  const end = new DataView(new ArrayBuffer(22))
  end.setUint32(0, 0x06054b50, true)
  end.setUint16(8, files.length, true)
  end.setUint16(10, files.length, true)
  end.setUint32(12, size, true)
  end.setUint32(16, offset, true)
  return new Blob([...local, ...central, end], {type: 'application/zip'})
}

export async function report(curve, source, marks) {
  // Resolve the actual lines again before any await. Do not serialize the caller's
  // object or mix in pending editor state while hashing the finished files.
  const r = compare(curve, source, marks)
  const {points, ...meta} = curve
  const selection = r.rows.map(({point, stick, delta}) => ({
    line: point.line, wavenumber_cm1: point.x, original_y: point.raw_y, absorbance_A: point.a,
    index: stick?.index ?? null, calculated_cm1: stick?.x ?? null, delta_cm1: delta
  }))
  const provenance = {
    kind: 'ir-comparison', schema_version: 1, version: source.version, software,
    curve_sha256: meta.sha256, source_sha256: source.source_sha256,
    synthetic_curve: meta.synthetic, synthetic_modes: source.example
  }
  const json = data => JSON.stringify(data, null, 2) + '\n'
  const entries = {
    ...tables(curve, source, r),
    'comparison.svg': figure(curve, source, r),
    'summary.json': json({...provenance, curve: meta, source, eligible_indices: r.eligible.map(b => b.index),
      marks: selection, delta_definition: deltaRule, references}),
    'README.txt': notes(curve, source, r)
  }
  entries['manifest.json'] = json({...provenance, files: [...Object.keys(entries), 'manifest.json', 'SHA256SUMS']})
  return zip(entries)
}
