// Surface planning is supplied by the selected project or question. In
// particular, a shared CP2K plan ID is not evidence for a surface study.
import { esc, warnings } from './ui.js'

const text=value=>typeof value==='string'&&value.trim().length>0
export function surfaceStudy(plan) {
  const s=plan?.surface_study
  if(!s||![s.reason,s.substrate,s.comparison,s.limit].every(text)||
    !Array.isArray(s.references)||s.references.length!==3||
    !s.references.every(r=>text(r?.label)&&text(r?.detail))||
    !Array.isArray(s.follow_up)||!s.follow_up.every(text)) return null
  return s
}

// In the main plan view the reason is already shown above the methods.
export function surfaceCard(study,expanded=false) {
  if(!study) return ''
  const {reason,substrate,references,comparison,limit,follow_up}=study
  return `<details class="surface-check" ${expanded?'open':''}>
    <summary>比较吸附位点 · 三份参照与判断边界</summary>
    ${expanded?'':`<p>${esc(reason)}</p>`}
    <p>${esc(substrate)}</p>
    <dl>${references.map(({label,detail})=>`<div><dt>${esc(label)}</dt><dd>${esc(detail)}</dd></div>`).join('')}</dl>
    <p class="surface-rule">${esc(comparison)}</p>
    <p>${esc(limit)}</p>
    ${follow_up.length?`<div class="surface-more"><strong>另行核对</strong><div>${follow_up.map(x=>`<p>${esc(x)}</p>`).join('')}</div></div>`:''}
  </details>`
}

// Keep each instruction visible once. Only remove verbatim repeats already
// rendered in the study, never infer a table or a route from any free text.
export function methodDetails(plan) {
  const s=surfaceStudy(plan)
  if(!s) return plan
  const shown=new Set([s.reason,s.substrate,s.comparison,s.limit,...s.follow_up,
    ...s.references.map(r=>r.label+'　'+r.detail)])
  return {
    ...plan,steps:plan.steps.filter(t=>!shown.has(t)),
    warnings:plan.warnings.filter(t=>!shown.has(t)||plan.blockers?.includes(t))
  }
}

export function surfaceLimits(plan) {
  const missing=plan.blockers||[]
  const notes=plan.warnings.filter(x=>!missing.includes(x))
  return warnings([...(plan.ready?[]:['当前仅供规划。先核对所缺条件，再决定怎样准备结构或查阅文献。']),...missing])+
    (notes.length?`<details class="surface-notes"><summary>方法条件与限制（${notes.length}）</summary>
      <ul>${notes.map(note=>`<li>${esc(note)}</li>`).join('')}</ul></details>`:'')
}
