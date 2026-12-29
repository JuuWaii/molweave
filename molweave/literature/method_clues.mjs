// Browser-only reading aid. No DOM, storage, transport or external code.
// Work on a same-length index string. Never put the excerpt in the result.
const scope = '可定位常见 HF、DFT、MP2、xTB，部分 6-31、def2、相关一致与 MOLOPT 基组、CP2K 截断、色散及介质写法。仅比词项，未识别不表示原文未写。'
const MAX_HITS = 160, MAX_SEGMENTS = 64
const binding = Symbol('context')
const invalid = '请刷新项目并重新选择阅读语境。'
const tooMany = '线索过多，请按计算步骤分段核对。一次最多 64 个有线索的分句、160 个词项。'

function fold(text) {
  return text.replace(/[！-～]/g, c=>String.fromCharCode(c.charCodeAt(0)-0xfee0))
    .replace(/[₀-₉]/g, c=>String(c.charCodeAt(0)-0x2080))
    .replace(/[‐‑‒–—−﹣]/g,'-').replace(/[⁺₊]/g,'+').replace(/∗/g,'*')
    .replace(/[a-zA-ZΩ]/g, c=>c.toLowerCase())
}

// Bounded, literal vocabularies. A suffix of an unknown level of theory is
// not evidence for its shorter parent. Named variants take precedence.
const terms = []
function term(kind,label,pattern,hint='',right='(?![a-z0-9_+*-])',left='(?<![a-z0-9_+*-])') {
  terms.push({kind,label,pattern:new RegExp(left+'(?:'+pattern+')'+right,'gu'),hint})
}
const rx = String.raw
const generic = '只给出方法家族或宽泛描述，需找具体模型和版本。'
const programs = [
  ['Gaussian 09',rx`(?:gaussian[ \t]*0?9|g09)`],['Gaussian 16',rx`(?:gaussian[ \t]*16|g16)`],
  ['CP2K','cp2k'],['PySCF','pyscf'],['ORCA','orca'],['VASP','vasp'],['tblite','tblite'],
  ['Quantum ESPRESSO',rx`quantum[ _-]espresso`]
]
const solvents = [
  ['ALPB','alpb'],['GBSA','gbsa'],['SMD','smd'],['IEFPCM','ief-?pcm'],
  ['CPCM','c-?pcm'],['COSMO','cosmo'],['PCM','pcm']
]
// Do not consume a following, independently recognized qualifier. Require a
// complete program name in parentheses or a spaced plus and a named model.
const alternatives=items=>items.map(([,pattern])=>pattern).join('|')
const softwareAfter=rx`\([ \t]*(?:${alternatives(programs)})[ \t]*\)`
const solventAfter=rx`\+[ \t]+(?:${alternatives(solvents)})(?![a-z0-9_+*-])`
const independent=rx`(?=[ \t]+(?:${softwareAfter}|${solventAfter}))`
const noExtension=rx`(?![a-z0-9_+*-]|\s*[(+*]|[ \t]*\/[ \t]*(?:c|j|jk|jkfit|ri|aux)\b)`
const basisEnd=rx`(?:${independent}|${noExtension})`
const methodEnd = rx`(?![a-z0-9_*]|[+-](?!d[234](?:\(?bj\)?)?(?![a-z0-9_+-])))`
function method(label,pattern,hint) {
  // A dispersion suffix can itself distinguish members of the ωB97 family.
  // A decimal belongs to a method name (MP2.5), a sentence period does not.
  const end=label.includes('ωB97')?'(?![a-z0-9_*+(-])':methodEnd
  term('method',label,pattern,hint,rx`(?!\.\d)`+end)
}
for (const [label,pattern] of [
  ['ωB97X-D3',rx`(?:ω|w|omega)[ -]?b97x-?d3`],
  ['ωB97X-D',rx`(?:ω|w|omega)[ -]?b97x-?d`],
  ['ωB97X-V',rx`(?:ω|w|omega)[ -]?b97x-?v`],
  ['ωB97X',rx`(?:ω|w|omega)[ -]?b97x`],
  ['CAM-B3LYP','cam-?b3lyp'],['B3LYP','b3lyp'],['PBE0','pbe(?:-?0|1pbe)'],
  ['PBE','pbe(?:pbe)?'],['M06-2X','m06-?2x'],['HSE06','hse-?06']
]) {
  method('TD-'+label,rx`td[- ]?(?:${pattern})`)
  method(label,pattern)
}
method('HF',rx`hartree[ -]?fock|hf|哈特里[ -]?福克`)
for (const name of ['UHF','RHF','ROHF','MP2','UMP2','UB3LYP','RB3LYP','ETKDGv3','MMFF94s','MMFF94']) {
  method(name,name.toLowerCase())
}
method('CCSD(T)',rx`ccsd\(t\)`)
method('GFN2-xTB',rx`gfn[ -]?2[ -]?xtb`)
method('GFN1-xTB',rx`gfn[ -]?1[ -]?xtb`)
method('xTB','xtb',generic)
method('TD-DFT',rx`td[ -]?dft|time[ -]dependent density functional theory|含时密度泛函(?:理论)?`,generic)
method('DFT',rx`dft|density functional theory|密度泛函(?:理论)?`,generic)

// Pople shell notation. Keep digit counts, H polarization and diffuse
// modifiers separate. Reject malformed extensions rather than matching a stem.
const pople = rx`(6[ \t]*-[ \t]*31(?:1)?)[ \t]*(\+{0,2})[ \t]*g(?:[ \t]*(\*{1,2}|\([ \t]*(?:d|2d|3d|df|2df|3df)[ \t]*(?:,[ \t]*(?:p|2p|3p|pd|2pd|3pd)[ \t]*)?\)))?`
term('basis',m=>{
  const tail=(m[3]||'').replace(/\s/g,'')
  return m[1].replace(/\s/g,'')+m[2]+'G'+(tail==='*'?'(d)':tail==='**'?'(d,p)':tail)
},pople,'',basisEnd)
for (const name of ['SV(P)','SVP','SVPD','TZVP','TZVPD','TZVPP','TZVPPD','QZVP','QZVPD','QZVPP','QZVPPD']) {
  term('basis','def2-'+name,'def2[ -]?'+name.toLowerCase().replace('(', '\\(').replace(')','\\)'),'',basisEnd)
}
term('basis','STO-3G','sto[ -]?3g','',basisEnd)
term('basis','LANL2DZ','lanl2dz','',basisEnd)
term('basis',m=>(m[1]||'')+'cc-pV'+m[2].toUpperCase()+'Z',rx`(aug-)?cc-pv([dtq56])z`,'',basisEnd)
term('basis',m=>m[1].toUpperCase()+(m[2]||''),rx`((?:s|d|t|q)zv(?:p{1,2}|2p)?-molopt(?:-sr)?-gth)(-q[1-9][0-9]?)?`,'',basisEnd)
term('parameter',m=>'GTH-PBE'+(m[1]||''),rx`gth-pbe(-q[1-9][0-9]?)?`)
// Require a named parameter. Do not extract arbitrary standalone numbers.
const cutoff=rx`(?:(rel[_ -]?)?cutoff(?:[ \t]+energy)?(?:[ \t]+(?:of|was set to|was|is))?|(?:(相对)|平面波)截断(?:能量|能)?)(?:设为|为|取)?[ \t]*[:=]?[ \t]{0,12}`
const number=rx`([0-9]{1,5}(?:\.[0-9]{1,6})?)`
const unit=rx`(rydbergs?|ry|ev)`
function grid([,rel,relative,a,b]) {
  const key=rel||relative?'REL_CUTOFF':'CUTOFF'
  const first=a==='ev'||a.startsWith('ry')
  const u=first?a:b
  return key+' '+Number(first?b:a)+' '+(u==='ev'?'eV':u?'Ry':'（单位待核）')
}
for (const value of [rx`\[${unit}\][ \t]*${number}`,rx`${number}[ \t]*\[${unit}\]`,rx`${number}[ \t]*${unit}`,number]) {
  term('parameter',grid,cutoff+value,'',rx`(?![a-z0-9_+-]|\.\d|[ \t]*/)`)
}

for (const [name,p] of [
  ['D3(BJ)',rx`(?:gd|dft-?d|d)3(?:bj|\(bj\))`],['D3',rx`(?:gd|dft-?d|d)3`],
  ['D3(0)',rx`(?:gd|dft-?d|d)3\(0\)`],['D2',rx`(?:gd|dft-?d|d)2`],['D4',rx`(?:dft-?d|d)4`]
]) term('dispersion',name,p,'',rx`(?![a-z0-9_+*(-])`,rx`(?<![a-z0-9_])`)
for (const [name,p] of solvents) term('medium',name,p)
term('medium','气相',rx`gas[ -]phase|in vacuo|气相|真空中`)
for (const [name,p] of [
  ['水','water|aqueous|水'],['乙腈','acetonitrile|乙腈'],['甲醇','methanol|甲醇'],
  ['乙醇','ethanol|乙醇'],['丙酮','acetone|丙酮'],['四氢呋喃','thf|tetrahydrofuran|四氢呋喃'],
  ['二甲基亚砜','dmso|dimethyl sulfoxide|二甲基亚砜'],['甲苯','toluene|甲苯']
]) term('medium',name,p,'仅定位介质附近的物质名，需核对它是溶剂、显式组分还是研究对象。',
  '(?![a-z0-9_+*-])',rx`(?<=\b(?:alpb|smd|pcm|cpcm|iefpcm|solvent)[ (=:,]{1,5}|在|溶剂为|溶剂是|\bin )`)
for (const [name,p] of programs) term('software',name,p)
for (const [name,p] of [
  ['结构优化',rx`(?:geometry|geometries|structural|structure)[ -]+optimi[sz]ations?|optimi[sz](?:e[ds]?|ing|ations?)|opt|(?:结构|几何|构型|构象|晶格|晶胞)?(?:优化|弛豫|松弛)`],
  ['单点能',rx`single[ -]?points?(?:[ -]+energ(?:y|ies))?|单点(?:电子)?能(?:量)?|单点(?:计算)?`],
  ['频率分析',rx`(?:vibrational\s+)?frequenc(?:y|ies)|freq|hessian|振动(?:频率|分析)?|频率(?:计算|分析)?|谐频`],
  ['反平衡校正',rx`counter[ -]?poise(?:\s+correction)?|反平衡(?:校正|修正)?|均衡校正`],
  ['过渡态',rx`transition[ -]states?|qst[23]|过渡态`],
  ['激发态',rx`excited[ -]states?|激发态`],
  ['核磁屏蔽',rx`giao|nmr shielding|核磁屏蔽`],
  ['分子动力学',rx`molecular dynamics|分子动力学`],
  ['构象采样',rx`conformer search|构象(?:搜索|采样|筛选)`]
]) {
  // Latin abbreviations need word boundaries. Chinese verbs can directly
  // touch a code, as in “采用PBE0优化结构” or “单点能PBE0”.
  term('step',name,p,'',rx`(?:(?<=[\u3400-\u9fff])|(?![a-z0-9_+*-]))`,
    rx`(?:(?=[\u3400-\u9fff])|(?<![a-z0-9_+*-]))`)
}
term('parameter','BSSE',rx`bsse|basis[ -]set superposition error|基组重叠误差`,'提到 BSSE 不代表实施了反平衡校正。')

function scan(s) {
  const candidates=[]
  for (const {kind,pattern,label,hint} of terms) {
    for (const m of s.matchAll(pattern)) {
      if (candidates.length>=MAX_HITS*3) throw Error(tooMany)
      const name=typeof label==='function'?label(m):label
      candidates.push({kind,label:name,start:m.index,end:m.index+m[0].length,hint})
    }
  }
  candidates.sort((a,b)=>a.start-b.start||b.end-a.end)
  const hits=[]
  for (const h of candidates) {
    if (h.start<(hits.at(-1)?.end||0)) continue
    if (hits.length===MAX_HITS) throw Error(tooMany)
    hits.push(h)
  }
  return hits
}

const contexts = [
  [rx`未|没有|不(?:用|是|曾|以|再|采|作|做|考虑|含|计|选|使|加|引入|进行|适用)|排除|而非|并非|否定|无(?:需|须)|\b(?:not|never|no|neither|nor|without|excluded?|omitted|rejected|instead of|rather than|[a-z]+n['’]t)\b`,'有否定或排除表达，先查它修饰哪一步。'],
  [rx`(?<!模)拟|计划|打算|将|建议|可(?:以|能|用于|采用|选)|未来|有待|后续|若|假如|\b(?:may|might|can|could|would|should|will|if|plan(?:s|ned)?|future|intend\w*|propos\w*|recommend\w*|possible|potentially)\b`,'可能是计划、条件或建议，需找已经执行的描述。'],
  [rx`比较|对照|对比|参照|相比|优于|区别|类似|相较|或(?:者)?|不同于|\b(?:compar\w*|against|versus|vs|benchmark\w*|unlike|alternatively|either|or|contrast\w*)\b`,'可能有比较项或备选，核对本文采用的是哪一种。'],
  [rx`文献|他人|报道|已有|前人|先前|引用|据.{0,10}研究|等(?:人|采用|使用|提出|指出)|据称|\bet\s+al\b|\b(?:reported|previous\w*|literature|others|refs?|cited|according to|earlier|prior)\b|\[\s*[0-9]|\(\s*(?:19|20)\d\d\b|[“”「」"]`,'可能是引述或他人工作，回查原文和施动者。'],
  [rx`分别|\brespectively\b|//`,'并列或多层级写法，须回查各步骤各用哪种方法和基组。'],
  [rx`[?？]|\b(?:unclear|unknown|unspecified)\b|不详|不明确|待定|待查|不确定`,'有疑问或缺项，不能推断已采用。'],
  [rx`https?:|www\.|10\.\d{4,9}/|[<>]|@`,'片段可能含链接、标记或地址，不能作为方法陈述。']
].map(([pattern,message])=>[new RegExp(pattern,'u'),message])

// A sentence sets a conservative context for all its clauses. A clause
// boundary never creates a method/basis pair from terms on opposite sides.
function clauses(s,hits) {
  const result=[]
  let cursor=0, index=0, from=0
  function sentence(to) {
    const body=s.slice(from,to)
    const flags=contexts.filter(([pattern])=>pattern.test(body)).map(([,msg])=>msg)
    let start=from
    function cut(end) {
      while (start<end && /\s/u.test(s[start])) start++
      let last=end
      while (last>start && /\s/u.test(s[last-1])) last--
      if (last>start) {
        index++
        const first=cursor
        while (cursor<hits.length && hits[cursor].start<last) cursor++
        if (cursor>first) {
          if (result.length===MAX_SEGMENTS) throw Error(tooMany)
          result.push({index,start,end:last,flags,terms:hits.slice(first,cursor)})
        }
      }
      start=end
    }
    let next=cursor
    for (const m of body.matchAll(/[,，]|\b(?:whereas|while|then|followed by|subsequently|but|and|respectively)\b|随后|接着|然后|而(?:用|以|在|采)|再(?:以|用|采|进)|(?:并|及)(?=以|用|采|进|对)|但/gu)) {
      const at=from+m.index
      while (hits[next]?.end<=at) next++
      if (hits[next]?.start<=at || hits[next]?.start>=to || next===cursor || !hits[next]) continue
      const left=hits.slice(cursor,next), right=hits[next]
      const comma=m[0]===','
      // Leave a single level plus its settings together. At explicit changes
      // of subject, step or level, separate the clauses conservatively.
      if (!comma && m[0]!=='and' || left.some(h=>h.kind===right.kind&&['method','basis','step'].includes(h.kind))
          || right.kind==='step' && left.some(h=>h.kind==='method')
          || right.kind==='method' && left.some(h=>h.kind==='basis')) {
        cut(comma?at+1:at)
      }
    }
    cut(to)
    from=to
  }
  let n=0
  for (const m of s.matchAll(/[。;!?]|\r\n?|[\n\u2028\u2029]|\./gu)) {
    const i=m.index
    while (hits[n]?.end<=i) n++
    if (hits[n]?.start<=i) continue
    if (m[0]==='.' && (/[0-9]/.test(s[i+1]) && /[0-9]/.test(s[i-1])
        || /(?:\bet\s+al|\bvs|\brefs?|\be\.g|\bi\.e)$/u.test(s.slice(Math.max(0,i-9),i)))) continue
    sentence(i+m[0].length)
  }
  if (from<s.length) sentence(s.length)
  return result
}

const explain={
  method:'确认泛函或模型的完整名称、电子态及具体任务。',
  basis:'逐字核对弥散与极化修饰和各元素所用基组。',
  medium:'核对介质模型、溶剂和标准态，勿混同比较气相与溶液结果。',
  dispersion:'核查色散修正及阻尼形式，不能由泛函名补出。',
  parameter:'核对单位、适用的网格与参数定义。',
  step:'核对该步骤与前后各步使用的几何和层级。',
  software:'程序名不能证明使用了某一套计算设置。'
}
const axis=label=>label.startsWith('REL_CUTOFF ')?'rel':label.startsWith('CUTOFF ')?'grid':label.startsWith('GTH-')?'pseudo':''
const isArrayOfText=a=>Array.isArray(a) && a.every(v=>typeof v==='string')
function compare(h,targets,guarded) {
  const {start,end,kind,label,hint}=h
  const result={start,end,kind,label,relation:'context',reason:hint||explain[kind]}
  const names=targets.filter(t=>t.kind===kind &&
    (kind!=='parameter'||axis(t.label)===axis(label))).map(t=>t.label)
  if (kind==='parameter' && axis(label)) {
    if (label.includes('单位待核')) result.reason='未定位到明确的受支持单位，不能按模板代填 Ry。'
    else if (axis(label)==='pseudo') result.reason='GTH 是赝势。另核对元素与显式价电子数。'
    else if (label.endsWith(' eV')) result.reason='这里用 eV。需先核对程序、网格定义和换算，不能直接与 Ry 比数值。'
    else result.reason=axis(label)==='rel'?'REL_CUTOFF 影响高斯函数的多重网格分配。':'CUTOFF 控制最细密度网格，不是局域轨道基组。'
  }
  if (kind==='basis' && label.includes('MOLOPT')) result.reason='这是局域轨道基组。分别核对 SR、元素和 q 后缀。'
  if (kind==='method' && label==='ωB97X-D') result.reason='含色散的长程修正泛函，不要与 ωB97X 或 ωB97X-D3 混用。'
  if (hint || !names.length || label.includes('单位待核') || guarded) return result
  if (kind==='method' && names.includes('HF') && ['RHF','UHF','ROHF'].includes(label)) {
    result.reason='HF 写法还区分限制、非限制和开壳层处理，请对照电荷与多重度。'
    return result
  }
  const same=names.includes(label)
  if (!same && kind==='basis' && label.startsWith('6-') && names.some(n=>n.startsWith('6-')))
    result.reason='核对分裂价层、+ 与 ++ 的弥散范围，以及括号里是否含氢的极化函数。'
  if (!same && kind==='method' && [label,...names].every(m=>m==='PBE'||m==='PBE0'))
    result.reason='PBE 与含精确交换的杂化泛函 PBE0 不同。'
  if (!same && (/-q\d+$/.test(label) || kind==='dispersion' && label.startsWith('D3') && names.includes('D3')
    || label==='PCM' || / eV$/.test(label))) return result
  result.relation=same?'same':'different'
  result.reason=(same?'与方案词项同名。':'方案列出 '+names.join('、')+'。')+result.reason
  return result
}

function describe({index,start,end,flags,terms},s,ctx) {
  const part=s.slice(start,end)
  const reasons=[...flags]
  const names=kind=>[...new Set(terms.filter(h=>h.kind===kind).map(h=>h.label))]
  const methods=names('method'), bases=names('basis'), steps=names('step')
  if (methods.length>1||bases.length>1||steps.length>1) {
    reasons.push('同一分句涉及多个层级或步骤，不能按先后顺序配对。')
  }
  if (methods.includes('HF') && terms.some(h=>h.label==='HF' && s.slice(h.start,h.end)==='hf')
      && (!bases.length && !/hartree|方法|水平|理论|method|level|theory/.test(part)
          || /氟化氢|氢氟酸|氟化物|hydrogen fluoride|hydrofluoric|hf[ -]?(?:molecules?|分子|酸)|高频|high.frequency/.test(part))) {
    reasons.push('HF 也可能指氟化氢或高频等缩写，先核查定义。')
  }
  if (ctx.targets.some(t=>t.label==='CP2K') && names('software').some(n=>n!=='CP2K')) {
    reasons.push('分句中出现其他程序，截断、基组和赝势的定义需分别核实。')
  }
  for (const key of ['grid','rel']) {
    const values=names('parameter').filter(n=>axis(n)===key)
    if (values.length>1 || values.some(v=>v.split(' ')[1]==='0')) {
      reasons.push('同一截断有不同取值或出现零值，请确认具体步骤和所用设置。')
      break
    }
  }
  const guarded=reasons.length>0
  if (!methods.length) reasons.push('本分句未定位到具体方法，不从邻句借用。')
  if (methods.some(m=>['DFT','TD-DFT','xTB'].includes(m))) reasons.push(generic)
  if (names('dispersion').length && !ctx.targets.some(t=>t.kind==='dispersion')) {
    reasons.push('本句另列色散修正，对照项未单列这一修正。须分别核对，不能只比泛函名。')
  }
  if (!bases.length && ctx.targets.some(t=>t.kind==='basis')) reasons.push('本分句未找到受支持的基组写法，请查补充材料。')
  if (!steps.length) reasons.push('未明确对应步骤，请核对动词和计算对象。')
  if (ctx.targets.some(t=>t.kind==='step'&&t.label==='反平衡校正') && !steps.includes('反平衡校正')) {
    reasons.push('另查是否实际做了反平衡校正，不能只凭能量或 BSSE 字样。')
  }
  const step=steps.length===0?'步骤未明确':steps.length>1?'多个步骤，需拆读':steps[0]
  return {index,start,end,step,caution:reasons.length>0,reasons,hits:terms.map(h=>compare(h,ctx.targets,guarded))}
}

function checkContext(ctx) {
  if (!ctx || !/^[a-f0-9]{64}$/.test(ctx.binding) || !/^0\.\d+\.\d+$/.test(ctx.version) ||
    !Array.isArray(ctx.targets)||ctx.targets.length>24||!ctx.targets.every(t=>Object.hasOwn(explain,t?.kind)&&typeof t.label==='string'&&t.label.length<=80)
    || !isArrayOfText(ctx.limitations)) throw Error(invalid)
  return JSON.stringify([ctx.binding,ctx.version,ctx.reference_id,ctx.plan_id,ctx.updated_at,
    ctx.targets,ctx.limitations,ctx.citation])
}

function freeze(value) {
  if (value && typeof value==='object') {
    for (const child of Object.values(value)) freeze(child)
    Object.freeze(value)
  }
  return value
}

export function analyze(text,ctx) {
  const key=checkContext(ctx)
  if (typeof text!=='string'||text.length>6000||!text.trim()) throw Error('请输入 1–6000 个 UTF-16 单位的短方法段，超长请分段。')
  if (/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\p{Cs}\p{Cf}]/u.test(text)) throw Error('请先清除控制符、隐藏格式字符或不完整字符。')
  const s=fold(text), hits=scan(s)
  const segments=clauses(s,hits).map(c=>describe(c,s,ctx))
  const warnings=['同名仅指单个术语。分句和语气提示可能有误，须回原文核对，不能据此确认论文或分区。']
  if (!hits.length) warnings.push('未定位到已支持的词项，请检查公式、表格和补充材料。')
  const result={segments,count:hits.length,warnings,scope}
  Object.defineProperty(result,binding,{value:key})
  return freeze(result)
}

export function note(result,ctx) {
  const key=checkContext(ctx)
  if (result?.[binding]!==key || !result.count) throw Error(invalid)
  const {doi='',year=''}=ctx.citation||{}
  if (doi && !/^10\.[0-9]{4,9}\/[-._;()/:a-z0-9+]{1,230}$/.test(doi) ||
      year && !/^[12]\d{3}$/.test(year)) throw Error(invalid)
  return JSON.stringify({
    schema:'molweave.method-clues.v1', version:ctx.version,
    software:'MolWeave 机理谱 · MolWeave contributors', source:'https://github.com/JuuWaii/molweave',
    reference:{doi,year}, targets:ctx.targets.map(({kind,label})=>({kind,label})),
    origin:'仅定位当前浏览器内的片段，可能为教学示例。原文归原权利人，题录关联、方法和步骤须自行回查。',
    offsets:'粘贴框内 UTF-16 单位，0 起，含起点不含终点。分句号从 1 起，换行按框内内容计。',
    relation:{same:'单项名称相同',different:'词项有差异',context:'仅线索或语境待核'},
    warnings:result.warnings,scope:result.scope,limitations:ctx.limitations,
    segments:result.segments
  },null,2)+'\n'
}
