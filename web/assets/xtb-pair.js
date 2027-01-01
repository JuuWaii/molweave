import { $, btn, esc } from './ui.js'
import { sha } from './precision.js'

const text=s=>typeof s==='string'&&s.length>0
const run=s=>typeof s==='string'&&/^[0-9a-f]{12}$/.test(s)
const same=(r,pid,id)=>r.project_id===pid&&r.run_id===id
const messages=a=>Array.isArray(a)&&a.every(s=>typeof s==='string')
const finite=Number.isFinite

export function validPage(v,offset,pid,runId) {
  const seen=new Set()
  return v?.offset===offset&&v.limit===30&&Number.isSafeInteger(v.total)&&v.total>=0&&v.total<=8192&&text(v.formula)&&
    Number.isSafeInteger(v.skipped)&&v.skipped>=0&&
    Array.isArray(v.items)&&v.items.length===Math.max(0,Math.min(v.total-offset,v.limit))&&v.items.every(r=>{
      if(!r||!text(r.name)||[...r.name].length>256||!text(r.formula)||!text(r.project_id)||!/^[0-9a-f]{32}$/.test(r.project_id)||
        !run(r.run_id)||!text(r.recorded_at)||typeof r.reason!=='string'||same(r,pid,runId)) return false
      const key=r.project_id+'/'+r.run_id
      if(seen.has(key)) return false
      seen.add(key)
      return text(r.updated_at)&&text(r.plan_id)&&sha(r.geometry_sha256)&&
        Number.isInteger(r.atom_count)&&r.atom_count>=2&&r.atom_count<=32&&Number.isInteger(r.charge)&&
        Number.isInteger(r.multiplicity)&&typeof r.linear==='boolean'
    })
}
export function otherQuery(b,sigma) {
  if(!b||b.reason) throw Error('请先选一份 B 记录。')
  if(!Number.isInteger(sigma)||sigma<1||sigma>(b.linear?2:120))
    throw Error(b.linear?'B 为线性分子，σ 请填 1 或 2。':'请核实 B 的 σ，填 1–120 的正整数。')
  const {project_id,plan_id,run_id,updated_at,geometry_sha256}=b
  return {project_id,plan_id,run_id,updated_at,geometry_sha256,symmetry_number:sigma}
}

const keys=['model_eh','model','zpe','model_zpe','u','model_u','h','model_h','s','minus_ts','g','model_g']
export function validSide(v,q,source) {
  const s=v?.source,t=v?.conditions
  if(!s||!t||v.preview_id||s.run_id!==q.run_id||s.plan_id!==q.plan_id||s.recorded_at!==source.recorded_at||
    s.geometry_sha256!==source.geometry_sha256||!sha(s.source_sha256)||!run(s.source_run_id)||
    s.charge!==source.charge||s.multiplicity!==1||s.method!=='GFN2-xTB'||s.source_precision!=='tight'||
    s.medium!=='gas'||!finite(s.energy_eh)||v.linear!==source.linear||v.atom_count!==source.atom_count||
    t.symmetry_number!==q.symmetry_number||!Array.isArray(v.atoms)||v.atoms.length!==v.atom_count||
    !messages(v.blockers)||!messages(v.warnings)||!Array.isArray(v.modes)||v.modes.length!==3*v.atom_count-(v.linear?5:6)) return false
  if(!v.atoms.every((a,i)=>a?.index===i+1&&text(a.element)&&/^[A-Z][a-z]?$/.test(a.element)&&
    finite(a.mass_amu)&&a.mass_amu>0&&Array.isArray(a.xyz_angstrom)&&a.xyz_angstrom.length===3&&a.xyz_angstrom.every(finite))) return false
  return v.modes.every((m,i)=>m?.index===i+1&&finite(m.frequency_cm1)&&finite(m.check_frequency_cm1)&&messages(m.issues)&&
    (!v.ready||(m.frequency_cm1>=100&&m.check_frequency_cm1>=100&&m.uncertain===false&&!m.issues.length&&
      finite(m.zpe_kj_mol)&&finite(m.s_j_mol_k))))
}

// Match identities and meanings before drawing. Never subtract rounded numbers here.
export function pairMatches(v,q,r,b) {
  if(v?.direction!=='B-A'||!text(v.formula)||typeof v.identical_geometry!=='boolean'||
    !messages(v.blockers)||!messages(v.warnings)||!Array.isArray(v.rows)||
    !validSide(v.a,q,r)||!validSide(v.b,q.other,b)||v.a.source.source_run_id!==r.source_run_id||
    v.b.source.geometry_sha256!==q.other.geometry_sha256||v.formula!==b.formula||
    v.a.atoms.some((a,i)=>a.mass_amu!==r.masses_amu?.[i])||
    v.a.source.energy_eh!==r.energy_eh||['records','hessian','input','output'].some(k=>v.a.source[k+'_sha256']!==r[k+'_sha256'])||
    v.a.modes.some((m,i)=>m.frequency_cm1!==r.modes[i].frequency_cm1||m.check_frequency_cm1!==r.modes[i].check_frequency_cm1)||
    [v.a,v.b].some(side=>side.conditions.temperature_k!==q.temperature_k||side.conditions.pressure_kpa!==q.pressure_kpa))
    return false
  if(v.ready===false) return !v.preview_id&&!v.rows.length&&(v.blockers.length>0||v.a.blockers.length>0||v.b.blockers.length>0)
  if(v.ready!==true||v.blockers.length||!finite(v.eh_to_kj_mol)||v.eh_to_kj_mol<=0||
    !Number.isInteger(v.expires_in)||typeof v.preview_id!=='string'||!/^[A-Za-z0-9_-]{32}$/.test(v.preview_id)||
    ![v.a,v.b].every(x=>x.ready===true&&!x.blockers.length&&x.totals)||v.rows.length!==keys.length) return false
  return v.rows.every((row,i)=>row?.key===keys[i]&&text(row.label)&&
    row.unit===(i===0?'Eh':row.key==='s'?'J/(mol·K)':'kJ/mol')&&[row.a,row.b,row.delta].every(finite)&&
    (i!==0||row.a===v.a.source.energy_eh&&row.b===v.b.source.energy_eh))
}

const item=r=>`<strong>${esc(r.name)}</strong> · ${esc(r.formula)}
  <small>${esc(r.recorded_at)} · 频率 ${esc(r.run_id)} · 末态 ${esc(r.geometry_sha256.slice(0,10))} · 项目 #${esc(r.project_id.slice(0,8))}</small>`

export function pairPicker(c,api,live,change) {
  const root=$('#xp',c.root),sigma=$('#xp-sigma',c.root)
  root.innerHTML=`<div class="row wrap between">
      <strong>同条件对照 · B − A</strong>${btn('xtbPairBack','返回单份','','text')}
    </div>
    <div id="xp-current">A　<strong>${esc(c.p.name)}</strong> <span id="xp-formula"></span> · ${esc(c.r.run_id)}</div>
    <div id="xp-pick">
      <div class="row wrap">
        <label>查找本机 B 记录<input id="xp-keyword" maxlength="80" autocomplete="off" placeholder="项目名、分子式、编号或末态摘要"></label>
        ${btn('xtbPairFind','查找','','outline')}${btn('xtbPairAll','全部','','text')}
      </div>
      <small id="xp-count" role="status"></small>
      <div id="xp-choices"></div>
    </div>
    <div id="xp-chosen" hidden></div>`
  const word=$('#xp-keyword',root),count=$('#xp-count',root),choices=$('#xp-choices',root)
  const chosen=$('#xp-chosen',root),pick=$('#xp-pick',root)
  let page,selected,loading
  function reset() {
    loading?.abort()
    loading=page=null
    choices.replaceChildren()
    pick.setAttribute('aria-busy','false')
  }
  function invalidate() {
    reset()
    count.textContent='条件已改，按回车查找或点「全部」。'
  }
  word.addEventListener('input',invalidate)
  word.addEventListener('keydown',e=>{
    if(e.key==='Enter'&&!e.isComposing&&!e.repeat) {
      e.preventDefault()
      $('[data-act=xtbPairFind]',root).click()
    }
  })
  async function load(offset=0) {
    if(!live(c)) return
    reset()
    if(selected) {
      selected=null
      sigma.value=''
      sigma.disabled=true
      change()
    }
    chosen.hidden=true
    chosen.replaceChildren()
    pick.hidden=false
    word.focus()
    const keyword=word.value.trim().replace(/^#(?=[a-f0-9]{8,32}$)/i,'')
    const op=loading=new AbortController()
    count.textContent='正在查找其他精细松弛的频率记录…'
    pick.setAttribute('aria-busy','true')
    try {
      const v=await api(c.base+'list',{...c.q,keyword,offset},false,op.signal)
      if(!live(c)||op!==loading) return
      if(!validPage(v,offset,c.pid,c.r.run_id)) throw Error('记录清单与当前来源不符。')
      for(const r of v.items) {
        if(r.run_id===c.r.run_id) r.reason='这是同一次频率运行，请选另一条记录。'
      }
      page=v
      $('#xp-formula',root).textContent=v.formula
      count.textContent=v.items.length?`按归档时间从新到旧 · ${offset+1}–${offset+v.items.length} / ${v.total} 条，本页可选 ${v.items.filter(r=>!r.reason).length} 条。选定后仍需核对原件。`:
        keyword||offset?'当前页没有匹配记录，点「全部」重新查看。':'还没有其他可列出的精细双步长频率。请先在本机完成另一份记录，或返回单份。'
      if(v.skipped) count.textContent+=` 有 ${v.skipped} 份项目或记录无法列出，请检查归档。`
      if(!v.items.length) return
      choices.innerHTML=`<ol start="${offset+1}" aria-label="本页 B 候选记录" tabindex="0">${v.items.map((r,i)=>`<li>
        ${btn('xtbPairChoose',`<span>${item(r)}${r.reason?`<small class="xt-risk">${esc(r.reason)}</small>`:''}</span>`,
          '','xp-option',`data-i="${i}" ${r.reason?'disabled':''}`)}
      </li>`).join('')}</ol>
      ${v.total>v.limit?`<div class="row between">
        ${btn('xtbPairPrev','上一页','','text',offset?'':'disabled')}
        ${btn('xtbPairNext','下一页','','text',offset+v.limit<v.total?'':'disabled')}
      </div>`:''}`
    } catch(e) {
      if(live(c)&&op===loading) count.textContent=e.message+' 可重新查找或返回单份。'
    } finally {
      if(loading===op) {
        loading=null
        pick.setAttribute('aria-busy','false')
      }
    }
  }
  function choose(button) {
    const r=page?.items[Number(button.dataset.i)]
    if(!r||r.reason||!choices.contains(button)||!live(c)) return
    selected=r
    reset()
    pick.hidden=true
    chosen.innerHTML=`<div>B　${item(r)}</div>${btn('xtbPairChange','改选 B','swap','text')}`
    chosen.hidden=false
    sigma.max=r.linear?'2':'120'
    sigma.disabled=false
    change()
    const field=$('#xt-sigma',c.root)
    const target=field.value?sigma:field
    target.focus()
  }
  return {load,choose,get selected(){return selected},destroy:reset,all(){word.value='';return load()},
    move(n){if(page) return load(page.offset+n*page.limit)}}
}
