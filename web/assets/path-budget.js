import { esc } from './ui.js'

const sizes=[5,7,9]
const integer=n=>Number.isSafeInteger(n)&&n>0
const cost=row=>integer(row?.max_evaluations)&&integer(row.timeout_s)&&integer(row.log_bytes)
const choice=(b,n)=>b.options.find(row=>row.images===n)

// Only the service sets the permitted sizes. Display estimates never go into
// the solver request and do not authorize the computation or the download.
export function validBudget(b,count) {
  if(!b||!integer(count)||b.atoms_count!==count||!integer(b.spatial_orbitals)||b.threads!==1||
    typeof b.engine_available!=='boolean'||typeof b.reason!=='string'||!integer(b.log_limit_bytes)||
    !cost(b.curvature)||!Array.isArray(b.options)||b.options.length!==sizes.length||
    !b.options.every((row,i)=>cost(row)&&integer(row.max_steps)&&row.images===sizes[i]&&
      typeof row.allowed==='boolean'&&typeof row.reason==='string'&&
      (row.allowed?row.log_bytes<=b.log_limit_bytes:!!row.reason))) return false
  const allowed=b.options.filter(row=>row.allowed)
  return Array.isArray(b.allowed_images)&&b.allowed_images.length===allowed.length&&
    allowed.every((row,i)=>row.images===b.allowed_images[i])
}

export function sameBudget(a,b) {
  if(a===undefined||b===undefined) return a===b
  // Availability and warnings can change after inspection. Work limits cannot.
  const equal=(x,y,keys)=>keys.every(k=>x[k]===y[k])
  const costs=['max_evaluations','log_bytes','timeout_s']
  return equal(a,b,['atoms_count','spatial_orbitals','threads','log_limit_bytes'])&&
    equal(a.curvature,b.curvature,costs)&&
    a.options.every((row,i)=>equal(row,b.options[i],[...costs,'images','allowed','max_steps']))
}

export function canPrepare(v) {
  // Pre-budget geometry responses only supported the original small paths.
  if(!v.ready) return false
  if(v.budget===undefined) return v.atoms_count<=12
  const b=v.budget
  return validBudget(b,v.atoms_count)&&choice(b,v.images)?.allowed&&(!b.engine_available||!b.reason)
}

export function matchesPlan(v,seed) {
  if(!canPrepare(seed)) return false
  const b=v.budget
  if(b===undefined) return seed.budget===undefined
  if(!validBudget(b,seed.atoms_count)||!sameBudget(seed.budget,b)) return false
  const row=choice(b,seed.images)
  return row.allowed&&(!v.runnable||(b.engine_available&&!b.reason))&&
    ['max_steps','max_evaluations','timeout_s'].every(k=>row[k]===v.config[k])
}

const mib=n=>Math.ceil(n*100/1048576)/100+' MiB'
const sizeText=b=>`${b.atoms_count} 个原子 · ${b.spatial_orbitals} 个空间轨道`
const costText=row=>`最多 ${row.max_evaluations} 次梯度求值 · 原始记录预估上界 ${mib(row.log_bytes)}`
const list=b=>b.allowed_images.length?b.allowed_images.join(' / ')+' 帧':'无可用档'

export function pathBudget(v,{images,method,direction,confirmed,problem}={}) {
  const b=v.budget
  if(!b) return ''
  const n=images??v.images,row=choice(b,n)
  if(!row) return ''
  const edit=images!==undefined
  const kind=(method??v.method)==='linear'?'直线':(direction??v.direction)==='positive'?'正向弧线':'负向弧线'
  const danger=!row.allowed||!!b.reason||!b.engine_available||v.ready===false
  const label=!row.allowed?'超出本机预算':v.ready===false?'有风险帧':
    !b.engine_available?'仅检查几何':b.reason?'暂不能计算':edit?'在预算内':'可准备本机计算'
  const note=edit?(problem?'请先修正路径设置。':confirmed?'还需逐帧检查几何。':'还需核对原子对应和电子态。'):
    v.ready&&row.allowed&&b.engine_available?'可单独下载几何初值。':''
  const smaller=b.allowed_images.filter(k=>k<n).at(-1)
  return `<div class="ps-budget-summary" role="status" aria-atomic="true">
      <strong${danger?' class="ps-risk"':''}>${kind} · ${n} 帧 · ${label}</strong>
      <small>${sizeText(b)} · ${costText(row)}</small>
      ${[...new Set([row.reason,b.reason].filter(Boolean))].map(t=>`<small class="ps-risk">${esc(t)}</small>`).join('')}
      ${note?`<small>${note}</small>`:''}
    </div>
    ${edit&&!row.allowed&&smaller?`<button id="ps-fewer" type="button" class="outline" data-images="${smaller}">改用 ${smaller} 帧</button>`:''}
    <details><summary>计算前检查 · 可选规模 ${list(b)}</summary>
      <div class="ps-budget-options">${b.options.map(item=>`<div ${item.images===n?'aria-current="true"':''}>
        <b>${item.images} 帧 · ${item.allowed?'预算内':'超限'}</b>
        <small>至多 ${item.max_steps} 步 · ${item.max_evaluations} 次梯度</small>
        <small>约 ${mib(item.log_bytes)} · 限 ${item.timeout_s} 秒</small>
        </div>`).join('')}</div>
      <small>${b.engine_available?'本机已配置引擎，运行前还会复核。':'无需引擎也可检查几何。'}本机 NEB 用 ${b.threads} 线程。记录量为未压缩求值日志的保守估计，限 ${mib(b.log_limit_bytes)}。时间是上限，实际用时取决于本机和收敛情况。</small>
      <small>峰顶曲率须另行授权，仅在单峰等条件通过后可做。${costText(b.curvature)} · 限 ${b.curvature.timeout_s} 秒。</small>
    </details>`
}

export function peakBudget(cost) {
  return cost?`<small>本次曲率与两侧求值的原始记录预估上界 ${mib(cost.log_bytes)}。</small>`:''
}

export function planBudget(v) {
  const b=v.budget
  if(!b) return ''
  return `<small>${sizeText(b)} · 本档原始记录预估上界 ${mib(choice(b,v.config.images).log_bytes)}，限 ${mib(b.log_limit_bytes)}。峰顶曲率另算，未包含在本次授权中。</small>`
}
