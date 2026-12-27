// Crossref lists journal descriptions, never a ranked recommendation.
// Compare its explicit ISSN array with the independently loaded local catalog.
import { esc } from './ui.js'
import { normalizeISSN } from './issn.js'

const endpoint='https://api.crossref.org/journals'
const identifier=/^(?:[ep]?issn\s*:?\s*)?(\d{4}-?\d{3}[\dx])$/i
const invalid='请填写一个公开刊名或校验位正确的 ISSN，末位可以是 X。'
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((v,i)=>v===b[i])
const keys=(value,list)=>value&&typeof value==='object'&&!Array.isArray(value)&&
  Object.keys(value).length===list.length&&list.every(k=>Object.hasOwn(value,k))
const bare=s=>s.replace(/^《(.*)》$/u,'$1')
const key=s=>s.normalize('NFKC').toLowerCase().replaceAll('&','and').replace(/[\s.\-‐‑–—]+/gu,'')
const titleMatch=(j,k)=>[j.name,j.english_name,...j.aliases||[]].some(s=>s&&key(s)===k)

// Never fall back to a broader name search for something that looks like a broken identifier.
export function crossrefCode(name) {
  if(!name) throw Error(invalid)
  const digits=identifier.exec(name)?.[1]
  if(digits&&normalizeISSN(digits)) return normalizeISSN(digits)
  const s=name.normalize('NFKC')
  if(/(?:^|[^a-z])[ep]?issn(?![a-z])/i.test(s)||(s.match(/\p{Nd}/gu)||[]).length>=5||
    /^[0-9x\s\-‐‑–—]+$/i.test(s)||/^\d{4}[\s\-‐‑–—]?[a-z0-9]{3,4}$/i.test(s)) throw Error(invalid)
  return ''
}
export function catalogEntry(name,catalog) {
  if(!name||[...name].length>96) return
  const value=bare(name.normalize('NFKC').trim()).trim()
  const digits=identifier.exec(value)?.[1],code=digits&&normalizeISSN(digits)
  const k=key(value)
  if(!k||digits&&!code||!code&&(/^\d{7}[\dx]$/.test(k)||value.includes('..'))) return
  return catalog.find(j=>code?j.issns.includes(code):titleMatch(j,k))
}
const sameEntry=(x,j,extra=[])=>keys(x,['name','english_name','issns',...extra])&&x.name===j.name&&
  x.english_name===j.english_name&&same(x.issns,j.issns)
export function validSuggestion(value,name,catalog) {
  const local=catalogEntry(name,catalog)
  return local?sameEntry(value,local):value===null
}

export function crossrefRequest(q,name) {
  const code=crossrefCode(name)
  const target=code?endpoint+'/'+code:endpoint
  const params=code?{}:{query:name,rows:8}
  const url=code?target:target+'?'+new URLSearchParams(params)
  return q.endpoint===target&&q.url===url&&keys(q.params,Object.keys(params))&&
    Object.entries(params).every(([k,v])=>q.params[k]===v)
}
function verifiedMatches(j,catalog) {
  const matches=j.catalog_matches,title=key(j.display_name)
  if(!Array.isArray(matches)) return false
  let n=0
  for(const entry of catalog) {
    const named=titleMatch(entry,title),common=entry.issns.filter(code=>j.issns.includes(code))
    if(!named&&!common.length) continue
    const row=matches[n++]
    if(!sameEntry(row,entry,['title_match','shared_issns'])||row.title_match!==named||!same(row.shared_issns,common)) return false
  }
  return matches.length===n
}
export function crossrefRows(d,catalog) {
  if(!validSuggestion(d.local_suggestion,d.name,catalog)) return false
  let code
  try {code=crossrefCode(d.name)} catch {return false}
  if(code&&(d.received!==1||d.total!==1||d.rows.length!==1||!d.rows[0].issns.includes(code))) return false
  const ids=d.rows.flatMap(j=>j.issns)
  if(new Set(ids).size!==ids.length) return false
  let previous=0
  return d.rows.every(j=>{
    const pos=Number(j.id.slice(3)),media=j.issn_types
    const match=code?'issn':key(bare(d.name))===key(j.display_name)?'title':'related'
    if(!/^CR-[1-8]$/.test(j.id)||pos<=previous||pos>d.received||match!==j.match||
      j.issn_l||j.aliases.length||j.matched_alias||j.country_code||j.is_oa!==null||
      !keys(media,j.issns)||!verifiedMatches(j,catalog)) return false
    previous=pos
    return j.issns.every(id=>[[],['print'],['electronic'],['print','electronic']].some(list=>same(media[id],list)))
  })
}

export function edition(types) {
  return types.length?types.map(t=>t==='print'?'印刷版':'网络版').join(' / '):'版别未标注'
}
export function journalEvidence(j) {
  const title={title:'刊名相符',issn:'刊号相符',related:'刊名有差异'}[j.match]
  const checks=j.catalog_matches.map(m=>{
    const names=m.title_match?'刊名或别名相符':'刊名有差异'
    const shared=m.shared_issns.length?'相同刊号 '+m.shared_issns.join('、'):'无共同刊号'
    const caution=!m.shared_issns.length||!m.title_match||j.catalog_matches.length>1
    const detail=caution?`<details><summary>查看本机目录记录</summary>
      <small>${esc(m.english_name)} · ${esc(m.issns.join('、'))}</small></details>`:''
    return `<small class="${caution?'jf-caution':'jf-alias'}">本机《${esc(m.name)}》 · ${names} · ${shared}</small>${detail}`
  }).join('')
  return `<small class="${j.match==='related'?'jf-caution':'jf-alias'}">Crossref 第 ${esc(j.id.slice(3))} 条 · ${title}</small>
    <strong>${esc(j.display_name)}</strong>
    <small>出版机构　${esc(j.publisher)||'未提供'}</small>
    ${checks||'<small>本机目录暂无相同刊名或刊号</small>'}`
}
