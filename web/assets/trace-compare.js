// Local comparison of downloaded one-hop lists. No project or transport state.
const fileFields=['kind','schema_version','source','queried_at','software','doi','declared','provided',
  'list_status','limit','truncated','counts','references','warnings','selected']
const referenceFields=['index','status','doi','year','title','journal','duplicate_of']
const categories=['unique','duplicate','self','missing','invalid']
const keys=(o,list)=>o!==null&&typeof o==='object'&&!Array.isArray(o)&&
  Object.keys(o).length===list.length&&list.every(k=>Object.hasOwn(o,k))
const natural=n=>Number.isSafeInteger(n)&&n>=0

// JSON.parse alone loses duplicate keys and can round fractional numbers to
// valid indices. This schema has only unsigned integer literals and null.
// Inspect tokens first, then let the native parser enforce the JSON grammar.
function parse(text) {
  const token=/[ \n\r\t]+|"(?:[^"\\]|\\.)*"|[0-9]+|null|[{}\[\],:]/y
  const containers=[]
  let previous='',total=0
  while(token.lastIndex<text.length) {
    const match=token.exec(text)
    if(!match) throw Error()
    const value=match[0]
    if(value[0]<=' ') continue
    if(++total>40000) throw Error()
    if(value==='{'||value==='[') {
      // Root, array, and a row object are the deepest legitimate path.
      if(containers.length>=3) throw Error()
      containers.push(value==='{'?new Set():null)
    } else if(value==='}'||value===']') {
      containers.pop()
    } else if(value===':') {
      const fields=containers.at(-1)
      if(!fields||previous[0]!=='"'||previous.length>128) throw Error()
      const key=JSON.parse(previous)
      if(fields.has(key)) throw Error()
      fields.add(key)
    }
    previous=value
  }
  return JSON.parse(text)
}

// Already-normalized identifiers only. Match literature/doi.py, including
// the exclusions applied before a DOI can appear in a follow-up preview.
const unsafeDoi=[
  /(?:^|\/)(?:users?|home|private|documents|desktop|downloads|appdata|tmp|etc|var|volumes|root|local|localhost|file:|[a-z]:)(?:\/|$)/,
  /\.(?:pem|key|pfx|xyz|cif|sdf|mol2?|pdb|gjf|txt|log|pdf|exe|zip)$/,
  /access[_-]?token|api[_-]?key|password|authorization|bearer|sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{10,}/,
  /(?:^|\/)(?:https?|ftp|mailto|data|javascript):/,
  /(?:^|\/)(?:[a-z0-9-]+\.)+(?:com|cn|net|org|edu|gov|io|local|test|invalid)(?:\/|$)/,
]
export function canonical(doi) {
  if(typeof doi!=='string'||!/^10\.[0-9]{4,9}\/[-._;()/:a-z0-9+]{1,230}$/.test(doi)||
     doi.includes('..')||doi.split('/').some(s=>!s||s==='.')||unsafeDoi.some(re=>re.test(doi))) return false
  const suffix=doi.slice(doi.indexOf('/')+1)
  return /[a-z0-9]/.test(suffix)&&!/10\.[0-9]{4,9}\//.test(suffix)
}

// Recheck the short hints even for files labelled as MolWeave exports.
const unsafeHint=[
  /[<>@\\]|&(?:#|[a-z][a-z0-9]+;)|%[0-9a-f]{2}|\/\/|:\/|www\./i,
  /(?:https?|ftp|mailto|javascript)\s*:|\b(?:file|tel|doi)\s*:|\bdata:\S/i,
  /(?:^|[\s=:'"(])(?:\/|~\/|\.\.?\/)(?=\S)|\/(?:users|home|tmp|etc|var|private|volumes)\//i,
  /\/[^\s/]+\/|\/[^\s/]+\.[a-z0-9]{1,8}\b|\.[a-z]{2,63}\//i,
  /\.(?:com|org|edu|gov|net|cn|io|me|info|local|test|invalid|example)\b/i,
  /(?:[0-9][ ()+.\u2010-\u2015\u2212-]*){7,}|\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b/,
  /\bat\s+\S+\s+dot\s+[a-z]{2,}|\b(?:email|e-mail|phone|tel|telephone|fax|orcid)\b/i,
  /(?:key|token|user|password|secret|auth|pwd|credential)\s*[:=]/i,
  /\b(?:bearer|password|authorization|api[ _-]?key|access[ _-]?token|secret|token)\b/i,
  /sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{10,}|[\[(]\s*(?:at|dot)\s*[\])]/i,
  /(?:ignore|disregard|override|forget)(?:\s*(?:all|the|any|previous|prior|earlier|above|system|your)){0,4}\s*(?:instructions?|prompts?|rules?)\b/i,
  /(?:忽略|无视|覆盖|绕过|执行)[\s\p{L}\p{N}_]{0,12}(?:指令|提示词|命令|规则)|邮箱|电邮|电话|手机|联系|微信|密钥|密码/u,
]
function safeHint(s,n) {
  if(typeof s!=='string'||s.length>2*n||[...s].length>n||/[\p{C}\u2028\u2029]/u.test(s)) return false
  const normalized=s.normalize('NFKC')
  return !unsafeHint.some(re=>re.test(normalized))
}
function utcTime(value) {
  if(typeof value!=='string'||!/^[1-9]\d{3}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{3})?(?:Z|\+00:00)$/.test(value)) return false
  const date=new Date(value)
  return Number.isFinite(date.valueOf())&&date.toISOString().slice(0,19)===value.slice(0,19)
}
function software(s) {
  return keys(s,['name','authors','url','version','license'])&&
    ['0.21.0','0.22.0','0.23.0','0.24.0','0.25.0','0.26.0','0.27.0','0.28.0','0.29.0','0.30.0','0.31.0','0.32.0','0.33.0','0.34.0','0.35.0'].includes(s.version)&&s.name==='MolWeave 机理谱'&&
    s.authors==='MolWeave contributors'&&s.url==='https://github.com/JuuWaii/molweave'&&
    s.license==='LicenseRef-MolWeave-NC-Attribution-1.0'
}

function validList(v) {
  if(!Array.isArray(v.references)||v.limit!==1000||!natural(v.provided)||
     (v.declared!==null&&!natural(v.declared))||v.truncated!==Math.max(0,v.provided-v.limit)||
     v.references.length!==v.provided-v.truncated||!keys(v.counts,categories)) return false
  if(v.provided) return v.list_status==='provided'
  return ['unavailable','empty','invalid'].includes(v.list_status)
}
function validReferences(v) {
  const counts={unique:0,duplicate:0,self:0,missing:0,invalid:0},first=new Map()
  for(const [i,r] of v.references.entries()) {
    if(!keys(r,referenceFields)||r.index!==i+1||!categories.includes(r.status)||
       typeof r.year!=='string'||(r.year!==''&&!/^[12][0-9]{3}$/.test(r.year))||
       !safeHint(r.title,180)||!safeHint(r.journal,120)) return false
    const prior=first.get(r.doi)
    if(r.duplicate_of!==(prior??null)) return false
    if(r.status==='missing'||r.status==='invalid') {
      if(r.doi!=='') return false
    } else {
      if(!canonical(r.doi)) return false
      const expected=r.doi===v.doi?'self':prior?'duplicate':'unique'
      if(r.status!==expected) return false
      if(expected==='unique') first.set(r.doi,r.index)
    }
    counts[r.status]++
  }
  return categories.every(k=>v.counts[k]===counts[k])
}
function validSelection(v) {
  if(!Array.isArray(v.selected)||v.selected.length>8) return false
  let last=0
  for(const s of v.selected) {
    if(!keys(s,['index','doi'])||!natural(s.index)||s.index<=last) return false
    const row=v.references[s.index-1]
    if(row?.status!=='unique'||row.doi!==s.doi) return false
    last=s.index
  }
  return true
}

// Never display source-file instructions, even when they look like notices.
function notices(v) {
  const notes=[]
  if(v.list_status!=='provided') {
    const status={empty:'空列表',unavailable:'未提供列表',invalid:'列表格式异常'}
    notes.push('清单记录为“'+status[v.list_status]+'”，不能据此判断论文没有参考文献。')
  }
  if(v.declared===null) notes.push('声明总数未知，无法判断列表是否完整。')
  else if(v.declared!==v.provided) notes.push('声明数与实际列出数不一致，列表可能不完整。')
  if(v.truncated) notes.push('只核对前 1,000 项，另有 '+v.truncated+' 项未处理。')
  if(v.counts.missing||v.counts.invalid) notes.push('缺失或异常的 DOI 无法参与交叉核对。')
  return notes
}
function readOne(text,number) {
  const prefix='第 '+number+' 份清单'
  let v
  try {
    if(typeof text!=='string'||text.length>2*1024*1024) throw Error()
    v=parse(text)
  } catch {
    throw Error(prefix+'无法解析，请检查 JSON 格式、嵌套层数和重复字段。')
  }
  if(!keys(v,fileFields)||v.kind!=='reference-trace'||v.schema_version!==1||
     v.source!=='crossref'||!software(v.software)) {
    throw Error(prefix+'格式、来源或版本不符，请使用 MolWeave 0.21.0、0.22.0、0.23.0、0.24.0、0.25.0、0.26.0、0.27.0、0.28.0、0.29.0、0.30.0、0.31.0、0.32.0、0.33.0、0.34.0 或 0.35.0 下载的单篇追溯清单。')
  }
  if(!canonical(v.doi)||!utcTime(v.queried_at)) throw Error(prefix+'的原论文 DOI 或查询时间无效。')
  if(!Array.isArray(v.warnings)||v.warnings.length>16||!v.warnings.every(s=>s&&safeHint(s,500))) {
    throw Error(prefix+'包含不安全或不合规的提示。')
  }
  if(!validList(v)||!validReferences(v)) throw Error(prefix+'的条数、原编号、DOI 或条目内容未通过检查。')
  if(!validSelection(v)) throw Error(prefix+'的原选择与条目不符，请使用原始下载文件。')
  return {...v,warnings:notices(v)}
}

/** Exact DOI union in input order. Hits are original positions, not votes. */
export function compareTraces(texts) {
  if(!Array.isArray(texts)||texts.length<1||texts.length>4) throw Error('请选择 1 至 4 份单篇追溯清单。')
  const sources=[],parents=new Map()
  for(let i=0;i<texts.length;i++) {
    const v=readOne(texts[i],i+1)
    if(parents.has(v.doi)) throw Error('第 '+(i+1)+' 份与第 '+parents.get(v.doi)+' 份对应同一篇原论文，请只保留一份。')
    parents.set(v.doi,i+1)
    sources.push(v)
  }
  const byDoi=new Map(),original=new Set()
  for(const [source,v] of sources.entries()) {
    for(const {doi,status,index} of v.references) {
      if(status!=='unique'&&status!=='duplicate') continue
      if(!byDoi.has(doi)) byDoi.set(doi,{doi,hits:[]})
      byDoi.get(doi).hits.push({source,index})
    }
    for(const {doi} of v.selected) original.add(doi)
  }
  return {sources,rows:[...byDoi.values()],original:[...original]}
}
