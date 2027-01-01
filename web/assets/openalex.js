import { $, btn, esc, warnings } from './ui.js'

const alexSource=s=>s==='openalex'||s==='cnjournals'
const invalidPreview='OpenAlex 授权方式或目标与预览不符，请重新预览。'

// Only verified previews can expose a key field. A legacy service stays anonymous.
export function alexMode(view,sources,requested=false) {
  if(Object.hasOwn(view,'openalex_api_key')) throw Error(invalidPreview)
  if(!requested&&!Object.hasOwn(view,'use_openalex_key')&&!Object.hasOwn(view,'openalex_sources')) return null
  const expected=sources.filter(alexSource)
  if(view.use_openalex_key!==requested||requested&&!expected.length||!Array.isArray(view.openalex_sources)||
     view.openalex_sources.length!==expected.length||expected.some((s,i)=>s!==view.openalex_sources[i]))
    throw Error(invalidPreview)
  return expected.length?(requested?'key':'anonymous'):null
}
export const alexOption=use=>use?{use_openalex_key:true}:{}
export function alexPanel(mode,notes=[],action='alexMode') {
  if(!mode) return warnings(notes)
  const use=mode==='key'
  const note=notes.find(s=>typeof s==='string'&&s.startsWith(use?'确认时填写自己的 OpenAlex 密钥':'本次匿名访问 OpenAlex'))
  return `${warnings(notes.filter(s=>s!==note))}<section class="alex-access" aria-label="OpenAlex 本次访问方式">
    <div class="row between wrap">
      <strong>OpenAlex · ${use?'本次用密钥':'匿名访问'}</strong>
      ${btn(action,use?'改用匿名':'本次使用自己的密钥',use?'reset':'lock','text','id="alex-mode"')}
    </div>
    ${use?`<label for="openalex-key">OpenAlex API 密钥</label>
      <input id="openalex-key" type="password" autocomplete="off" autocapitalize="off" spellcheck="false"
        required aria-describedby="alex-purpose alex-validation" placeholder="仅填密钥，不含 Bearer">
      <small id="alex-validation" role="status"></small>
      <small id="alex-purpose">${esc(note||'本机服务仅向 api.openalex.org 转交本次密钥，可能消耗个人额度。工作台不保存密钥。')}不发给 AI 或其他来源。</small>`:
      `<small>${esc(note||'同一网络出口共享匿名额度。')}切换方式只会在本机重新预览。</small>`}
  </section>`
}
export async function switchAlex(mode,preview) {
  if(!mode) return
  await preview(mode!=='key')
  const target=$('#openalex-key')||$('#alex-mode')
  target?.focus({preventScroll:true})
  target?.closest('.alex-access').scrollIntoView({block:'center'})
}
export function clearAlex() {
  const input=$('#openalex-key')
  if(input) input.value=''
}
export const validAlexKey=value=>typeof value==='string'&&value.length>=8&&value.length<=256&&/^[A-Za-z0-9._~+/-]+={0,2}$/.test(value)

export function alexConsent(el,mode,id,action) {
  const consent=$('#'+id)
  if(!consent||el.id!==id&&el.id!=='openalex-key') return
  if(el.id==='openalex-key') consent.checked=false
  if(mode==='key') {
    const input=$('#openalex-key')
    const invalid=!validAlexKey(input?.value)
    consent.disabled=invalid
    if(input) {
      const show=invalid&&Boolean(input.value)
      input.setAttribute('aria-invalid',String(show))
      $('#alex-validation').textContent=show?'请填 8–256 位有效密钥，不含空白或 Bearer 前缀。':''
    }
  }
  $('[data-act='+action+']').disabled=consent.disabled||!consent.checked
}
// Read only from the current confirmation panel. Clear before starting the request.
export function consumeAlex(mode) {
  const input=$('#openalex-key')
  if(mode==='key'&&validAlexKey(input?.value)) {
    const openalex_api_key=input.value
    clearAlex()
    return {use_openalex_key:true,openalex_api_key}
  }
  clearAlex()
  if(mode==='key'||input) throw Error('OpenAlex 密钥无效或授权方式已变更，请重新预览。')
  return {}
}
export async function sendOnce(body,send) {
  if(!body.use_openalex_key) return send(body)
  const reflected=text=>text.toLowerCase().includes(body.openalex_api_key.toLowerCase())
  try {
    const result=await send(body)
    if(reflected(JSON.stringify(result))) throw Error('已拒收包含敏感信息的响应，请重新预览。')
    return result
  } catch(e) {
    if(!e?.message||reflected(e.message)) throw Error('本次 OpenAlex 请求失败，请重新预览。')
    throw e
  } finally {delete body.openalex_api_key}
}

// Use the offset at the specified instant, including daylight saving transitions.
export function localRetry(iso) {
  if(typeof iso!=='string'||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(iso)) return ''
  const d=new Date(iso)
  if(!Number.isFinite(d.valueOf())||d.toISOString().slice(0,19)!==iso.slice(0,19)) return ''
  const two=n=>String(n).padStart(2,'0'),offset=-d.getTimezoneOffset()
  const zone=`UTC${offset<0?'-':'+'}${two(Math.floor(Math.abs(offset)/60))}:${two(Math.abs(offset)%60)}`
  return `${d.getFullYear()}-${two(d.getMonth()+1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}（本机 ${zone}）`
}
function warningTime(message) {
  const m=typeof message==='string'&&message.match(/最早于 (\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) UTC/)
  return m?localRetry(m[1]+'T'+m[2]+'Z'):''
}
function accessNotice(limited,time,alternative,message) {
  const status=typeof message==='string'&&message.match(/OpenAlex 拒绝访问（(401|403)）/)
  const issue=limited?'OpenAlex 限流（429）':'OpenAlex 拒绝访问'+(status?'（'+status[1]+'）':'')
  const next=limited?(time?'最早可重试时间 '+time:'未提供可靠的重试时间，请稍后再试。'):'请核对访问方式和密钥。'
  return `<div class="alex-issue" role="status"><strong>${issue}</strong>
    <span>${esc(next)}</span><small>${alternative} 需重新预览并确认，不自动重试或切换来源。</small></div>`
}
export function alexIssue(record) {
  const rows=Array.isArray(record.providers)?record.providers:[]
  const issue=rows.find(r=>alexSource(r?.source)&&['rate_limited','auth_error'].includes(r.status))
  if(!issue) return ''
  const alt=record.kind==='doi'?'可在「按 DOI 补录」中手选 Crossref 或 Europe PMC。':
    issue.source==='cnjournals'?'可在检索来源中手选国内 · Crossref 或国内 · DOAJ。':'可在检索来源中手选 Crossref 或 DOAJ。'
  return accessNotice(issue.status==='rate_limited',localRetry(issue.retry_at)||warningTime(issue.message),alt,issue.message)
}
export function compareIssue(warnings=[]) {
  const message=warnings?.find(w=>typeof w==='string'&&/^OpenAlex\b/.test(w)&&/限流|拒绝访问/.test(w))
  if(!message) return ''
  return accessNotice(message.includes('限流'),warningTime(message),'可改选 Europe PMC 重新对照，或在「按 DOI 补录」中只查 Crossref。',message)
}
