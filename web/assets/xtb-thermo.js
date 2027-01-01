import { $ } from './ui.js'
import { sha } from './precision.js'
import { completeFrequencies } from './vibrations.js'
import { form, report } from './xtb-thermo-view.js'
import { otherQuery, pairMatches, pairPicker } from './xtb-pair.js'
import { pairReport, pairScenes } from './xtb-pair-view.js'
import { pbe0Review } from './xtb-pbe0.js'

const route='/xtb/frequencies/thermo/'
const pairRoute='/xtb/frequencies/thermo-pair/'
const ticket=id=>typeof id==='string'&&/^[A-Za-z0-9_-]{32}$/.test(id)
const finite=Number.isFinite
const numbers=a=>Array.isArray(a)&&a.every(finite)
const messages=a=>Array.isArray(a)&&a.every(s=>typeof s==='string')
const row=o=>o&&[o.zpe_kj_mol,o.u_kj_mol,o.h_kj_mol,o.g_kj_mol,o.s_j_mol_k].every(finite)

export function conditions(r,t,p,sigma) {
  if(!finite(t)||t<1||t>5000) throw Error('温度请填 1–5000 K。')
  if(!finite(p)||p<.001||p>10000) throw Error('分压请填 0.001–10000 kPa。')
  if(!Number.isInteger(sigma)||sigma<1||sigma>(r.linear?2:120))
    throw Error(r.linear?'线性分子的 σ 请核实后填 1 或 2。':'σ 请填 1–120 的正整数。')
  return {temperature_k:t,pressure_kpa:p,symmetry_number:sigma}
}
export function thermoQuery(p,r) {
  if(!completeFrequencies(p,r)||r.source_precision!=='tight'||!p.updated_at||!/^[a-f0-9]{12}$/.test(r.run_id))
    throw Error('请先完成精细松弛，并从其末态核验双步长频率。')
  return {plan_id:p.selected_plan_id,run_id:r.run_id,updated_at:p.updated_at}
}
// Bind the display to this archived run, both signed spectra and this exact set of inputs.
// The service alone validates original files and computes the thermochemistry.
export function matches(v,q,r) {
  const s=v?.source,c=v?.conditions
  if(!s||!c||s.plan_id!==q.plan_id||s.run_id!==q.run_id||s.source_run_id!==r.source_run_id||
    s.system_id!==r.system_id||s.recorded_at!==r.recorded_at||!sha(s.source_sha256)||!sha(s.geometry_sha256)||
    s.geometry_sha256!==r.geometry_sha256||s.energy_eh!==r.energy_eh||
    c.temperature_k!==q.temperature_k||c.pressure_kpa!==q.pressure_kpa||c.symmetry_number!==q.symmetry_number||
    !finite(c.pressure_pa)||Math.abs(c.pressure_pa-1000*q.pressure_kpa)>1e-8||
    !Array.isArray(v.atoms)||v.atoms.length!==r.atom_count||!v.atoms.every((a,i)=>a&&a.index===i+1&&
      typeof a.element==='string'&&finite(a.mass_amu)&&a.mass_amu>0&&a.mass_amu===r.masses_amu?.[i])||
    !finite(s.electronic_temperature_k)||s.medium!=='gas'||s.method!==r.method||s.source_precision!=='tight'||
    ['hessian_sha256','input_sha256','output_sha256','records_sha256'].some(k=>!sha(s[k])||s[k]!==r[k])||
    v.linear!==r.linear||v.atom_count!==r.atom_count||!finite(v.mass_amu)||v.mass_amu<=0||
    !numbers(v.moments_amu_angstrom2)||v.moments_amu_angstrom2.length!==3||!numbers(v.rotational_temperatures_k)||
    !messages(v.warnings)||!messages(v.blockers)||!Array.isArray(v.components)||
    !Array.isArray(v.modes)||v.modes.length!==r.modes.length) return false
  if(!v.modes.every((m,i)=>{
    const a=r.modes[i]
    return m&&m.index===a.index&&m.frequency_cm1===a.frequency_cm1&&m.check_frequency_cm1===a.check_frequency_cm1&&
      m.uncertain===a.uncertain&&messages(m.issues)&&(v.ready?
        !m.uncertain&&!m.issues.length&&m.frequency_cm1>=100&&m.check_frequency_cm1>=100&&finite(m.zpe_kj_mol)&&finite(m.s_j_mol_k):
        m.zpe_kj_mol===null&&m.s_j_mol_k===null)
  })) return false
  if(v.ready===false) return !v.preview_id&&v.blockers.length>0&&v.totals===null&&!v.components.length
  return v.ready===true&&ticket(v.preview_id)&&(v.expires_in===undefined||Number.isInteger(v.expires_in))&&!v.blockers.length&&row(v.totals)&&
    v.rotational_temperatures_k.length===(v.linear?1:3)&&v.components.length===4&&
    ['translation','rotation','vibration','electronic'].every((key,i)=>{
      const part=v.components[i]
      return row(part)&&part.key===key&&typeof part.label==='string'
    })
}

export function xtbThermo({state,api,endpoint,dialog,downloadPath,openPath}) {
  let active
  const live=c=>active===c&&c.root.isConnected&&state.step===3&&state.project===c.p&&
    c.p.id===c.pid&&c.p.results[c.index]===c.r&&c.r.run_id===c.q.run_id&&
    c.p.selected_plan_id===c.q.plan_id&&c.p.updated_at===c.q.updated_at
  const button=(c,name)=>$('[data-act=xtb'+(c.pair?'Pair':'Thermo')+name+']',c.root)
  function values(c) {
    const data=conditions(c.r,...c.inputs.map(el=>el.valueAsNumber))
    if(c.pair) data.other=otherQuery(c.pair.selected,c.sigmaB.valueAsNumber)
    return data
  }
  const snapshot=c=>[...c.inputs,c.sigmaB].map(el=>el.value).join('|')
  function revoke(base,id) {
    if(ticket(id)) api(base+'revoke',{preview_id:id}).catch(()=>{})
  }
  function feedback(c,message,bad=false) {
    c.status.textContent=message
    c.status.classList.toggle('xt-risk',bad)
    c.result.setAttribute('aria-busy',String(!!c.op))
    button(c,'Preview').disabled=!!c.op||!!error(c)
  }
  function error(c) {
    try {values(c);return ''} catch(e) {return e.message}
  }
  function leaveReview(c) {
    c.refine?.destroy()
    c.refine=null
    $('#xt-main',c.root).hidden=false
  }
  function clear(c,submitted=false) {
    if(!submitted) leaveReview(c)
    c.pathSource=null
    c.review=null
    clearTimeout(c.timer)
    c.op?.controller?.abort()
    c.op=null
    c.clearScenes?.()
    c.clearScenes=null
    if(!submitted) revoke(c.base,c.id)
    c.id=null
    c.result.replaceChildren()
  }
  function destroy() {
    if(active) {active.pair?.destroy();clear(active)}
    active=null
  }
  function discard(c,message) {
    const focus=!!c.refine||c.result.contains(document.activeElement)
    clear(c)
    feedback(c,message,true)
    if(focus||document.activeElement===document.body) button(c,'Preview').focus()
  }
  function edited(c) {
    const now=snapshot(c)
    if(now===c.snapshot) return
    c.snapshot=now
    const reset=c.op||c.result.childElementCount
    clear(c)
    const reason=error(c)
    feedback(c,reason||(reset?'条件已改，请重新核对。':c.pair?'按回车或点「对照 B − A」。':'按回车或点「核对热校正」。'),!!reason)
  }
  function current(c,op) {
    if(active!==c||c.op!==op) return false
    if(live(c)&&snapshot(c)===c.snapshot) return true
    discard(c,'记录或条件已改变，请重开项目并核对。')
    return false
  }
  function toggle(pair) {
    const c=active
    if(!c||!live(c)||!!c.pair===pair) return
    clear(c)
    c.pair?.destroy()
    const panel=$('#xp',c.root)
    panel.replaceChildren()
    panel.hidden=!pair
    c.base=endpoint(pair?pairRoute:route)
    c.root.classList.toggle('xt-pair',pair)
    c.sigmaB.value=''
    c.sigmaB.disabled=true
    $('#xp-b-label',c.root).hidden=!pair
    $('#xt-s-label',c.root).textContent=pair?'A 的转动对称数 σ':'外部转动对称数 σ'
    $('#xt-s-range',c.root).textContent=pair?'两份分别填 1–120 的整数，线性仅 1 或 2。':
      c.r.linear?'线性分子只可填 1 或 2。':'正整数 1–120。'
    $('[data-act=xtbThermoPreview]',c.root).hidden=pair
    $('[data-act=xtbPairOpen]',c.root).hidden=pair
    $('[data-act=xtbPairPreview]',c.root).hidden=!pair
    const reset=()=>{
      clear(c)
      c.snapshot=snapshot(c)
      feedback(c,error(c)||'条件已改，请重新核对。')
    }
    c.pair=pair?pairPicker(c,api,live,reset):null
    reset()
    if(pair) return c.pair.load()
    c.inputs[2].focus()
  }
  function open(trigger) {
    if(active||state.step!==3) return
    const p=state.project,index=Number(trigger.dataset.i),r=p.results[index],q=thermoQuery(p,r)
    dialog('气相热化学',form(r),'xt-modal')
    const c=active={trigger,p,pid:p.id,index,r,q,base:endpoint(route),root:$('#xt'),status:$('#xt-status'),
      result:$('#xt-result'),sigmaB:$('#xp-sigma'),inputs:[$('#xt-t'),$('#xt-p'),$('#xt-sigma')]}
    c.snapshot=snapshot(c)
    const group=$('#xt-conditions')
    for(const event of ['input','change']) group.addEventListener(event,()=>edited(c))
    group.addEventListener('keydown',e=>{
      if(e.key==='Enter'&&!e.isComposing&&!e.repeat) {
        e.preventDefault()
        button(c,'Preview').click()
      }
    })
    c.result.addEventListener('change',e=>{
      if(e.target.id==='xt-confirm') button(c,'Download').disabled=!!c.op||!e.target.checked||!c.id
    })
    c.inputs[2].focus()
  }
  async function preview(trigger) {
    const c=active
    if(!c||c.op||trigger!==button(c,'Preview')) return
    if(!live(c)) return discard(c,'记录已改变，请重开项目。')
    clear(c)
    if(error(c)) return feedback(c,error(c),true)
    c.snapshot=snapshot(c)
    const q={...c.q,...values(c)},op=c.op={},started=Date.now(),base=c.base
    feedback(c,c.pair?'正在重核两份松弛与频率原件…':'正在本机核对精细松弛与频率原件…')
    let v
    try {
      // Let delayed responses return so that discarded tickets can also be revoked.
      v=await api(base+'preview',q)
      if(!current(c,op)) return revoke(base,v.preview_id)
      const b=c.pair?.selected
      if(!(b?pairMatches(v,q,c.r,b):matches(v,q,c.r))) throw Error('热校正与本次条件、波数或来源不符，请重开项目核对。')
      const html=b?pairReport(v,c.p.name,b.name):report(v)
      if(v.ready) {
        c.id=v.preview_id
        c.expires=started+1000*Math.min(600,v.expires_in??600)
        const expire=()=>discard(c,'预览已过期，请重新核对后继续。')
        if(Date.now()>=c.expires) return expire()
        c.timer=setTimeout(expire,c.expires-Date.now())
      }
      c.result.innerHTML=html
      if(b) {
        c.pathSource={query:q,evidence:{a:v.a.source,b:v.b.source}}
        c.clearScenes=pairScenes(c.result,v)
        if(v.ready) c.review={q,v,nameA:c.p.name,nameB:b.name,expires:c.expires}
      }
      c.op=null
      feedback(c,v.ready?'原件核对通过。':'存在不适用项，请检查下方诊断。',!v.ready)
      const heading=$('h3',c.result)
      heading.focus({preventScroll:true})
      heading.scrollIntoView({block:'start'})
    } catch(e) {
      if(c.id!==v?.preview_id) revoke(base,v?.preview_id)
      if(current(c,op)) discard(c,e.message+' 请修正后重新核对。')
    }
  }
  async function download(trigger) {
    const c=active
    if(!c||c.op||!c.id||trigger!==button(c,'Download')||!$('#xt-confirm',c.root)?.checked) return
    if(!live(c)||Date.now()>=c.expires||snapshot(c)!==c.snapshot)
      return discard(c,'预览已失效，请重新核对。')
    const filename=c.pair?'MolWeave-xtb-thermo-pair.zip':'MolWeave-xtb-thermo.zip'
    const op=c.op={controller:new AbortController()}
    const payload={...c.q,...values(c),preview_id:c.id,confirmed:true}
    button(c,'Download').disabled=true
    $('#xt-confirm',c.root).disabled=true
    feedback(c,'正在重核原件并生成报告…')
    try {
      const file=await api(c.base+'download',payload,{attachment:filename},op.controller.signal)
      if(!current(c,op)) return
      if(Date.now()>=c.expires||!file.size) return discard(c,'报告未保存，请重新核对。')
      const url=URL.createObjectURL(file)
      try {downloadPath(url,filename)} finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      if(!c.pair) clearTimeout(c.timer)
      c.op=c.id=null
      c.review=null
      $('#xb-entry',c.root)?.remove()
      const saved=c.pair?'已请求下载。再次下载或用 PBE0 复核请重新对照 B − A。':'已请求下载。再次下载请重新核对。'
      feedback(c,saved)
      const end=$('#xt-save',c.root)
      end.textContent=saved
      end.tabIndex=-1
      end.focus()
    } catch(e) {
      if(current(c,op)) discard(c,e.message+' 报告未保存，请重新核对。')
    }
  }
  function refine(fromPair) {
    const c=active
    if(!c||c.op||c.refine||!live(c)) return
    if(fromPair&&(!c.review||!c.id||Date.now()>=c.expires||snapshot(c)!==c.snapshot))
      return discard(c,'两份对照已失效，请重新核对。')
    if(fromPair) {
      $('#xt-confirm',c.root).checked=false
      button(c,'Download').disabled=true
    } else clear(c)
    $('#xt-main',c.root).hidden=true
    const panel=c.refine=pbe0Review({
      root:$('#xb',c.root),api,downloadPath,path:endpoint(pairRoute+'pbe0/'),pid:c.pid,
      left:c.q,record:c.r,review:c.review,
      current:()=>live(c)&&c.refine===panel&&(!c.review||snapshot(c)===c.snapshot),
      submitted:()=>clear(c,true),invalid:msg=>discard(c,msg),
      back(){
        leaveReview(c)
        const target=c.review?$('[data-act=xtbRefineOpen]',c.root):
          fromPair?button(c,'Preview'):$('[data-act=xtbRefineHistory]',c.root)
        feedback(c,c.review?'原件核对通过。':error(c)||'请重新核对后继续。')
        target.focus()
      },
    })
    panel.open()
  }
  function preparePath() {
    const c=active
    if(!c?.pair||!c.pathSource||c.op||c.refine) return
    if(!live(c)||snapshot(c)!==c.snapshot||c.id&&Date.now()>=c.expires)
      return discard(c,'构型或条件已改变，请重新对照。')
    // Only send the query. Check the fresh archive digests against both displayed records.
    const {query,evidence}=c.pathSource
    openPath(c.trigger,{kind:'xtb',project_id:c.pid,query},evidence)
  }
  const actions={
    xtbPathOpen:preparePath,
    xtbRefineOpen:()=>refine(true),xtbRefineHistory:()=>refine(false),
    xtbThermoOpen:open,xtbThermoPreview:preview,xtbThermoDownload:download,
    xtbPairOpen:()=>toggle(true),xtbPairBack:()=>toggle(false),
    xtbPairChoose:b=>active?.pair?.choose(b),xtbPairChange:()=>active?.pair?.load(),
    xtbPairFind:()=>active?.pair?.load(),xtbPairAll:()=>active?.pair?.all(),
    xtbPairPrev:()=>active?.pair?.move(-1),xtbPairNext:()=>active?.pair?.move(1),
    xtbPairPreview:preview,xtbPairDownload:download,
  }
  return {actions,destroy,get trigger(){return active?.trigger}}
}
