// Shared source checks and controls only. Each method owns its tickets,
// input settings, history, evidence and energy comparisons.
import { $$, btn, esc, warnings } from './ui.js'
import { canDrawGeometry } from './geometry-view.js'
import { sha } from './precision.js'

const plan='rdkit-conformers'
const count=r=>r.representative_count??r.values?.find(v=>v.label==='代表构象数')?.value
const finite=Number.isFinite
const positive=n=>Number.isInteger(n)&&n>0
const token=v=>typeof v==='string'&&/^[\w-]{32}$/.test(v)
const batchId=v=>typeof v==='string'&&/^[a-f0-9]{12}$/.test(v)
const ordered=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((v,i)=>v===b[i])
const text=t=>typeof t==='string'&&t.length>0
const strings=a=>Array.isArray(a)&&a.every(text)
const date=s=>text(s)&&finite(Date.parse(s))
const time=s=>date(s)?new Date(s).toLocaleString('zh-CN',{hour12:false}):'时间待核'
const sequence=ranks=>ranks.join(' → ')
const one=(rows,f)=>rows.filter(f).length===1
const limits='仅限中性单重态、全氢、单一连通的常规有机分子。元素限 H、C、N、O、F，至多 24 个原子、12 个重原子和 80 个电子。'

function eligible(p,r) {
  return p.selected_plan_id===plan&&r?.engine==='rdkit'&&canDrawGeometry(p,r)&&
    positive(r.representative_count)&&text(r.parameters?.rdkit_version)&&Array.isArray(p.events)&&
    one(p.events,e=>e.run_id===r.run_id&&e.action==='rdkit'&&sha(e.source_digest))
}
export function conformerRequest(p,r,ranks) {
  if(!eligible(p,r)) throw Error('源记录或构象文件不完整，请检查原运行或重新筛查。')
  if(!Array.isArray(ranks)||!ranks.length||ranks.length>4||new Set(ranks).size!==ranks.length||
    ranks.some(n=>!positive(n)||n>count(r))) throw Error('请选择本次运行中 1–4 个不同的代表序号。')
  return {plan_id:plan,source_run_id:r.run_id,ranks:[...ranks]}
}
function same(v,q) {
  return v?.plan_id===plan&&q.plan_id===plan&&v.source_run_id===q.source_run_id&&ordered(v.ranks,q.ranks)
}
function matchesSource(p,r,q,v) {
  if(!same(v,q)||!same(q,conformerRequest(p,r,q.ranks))||!token(v.preview_id)||v.rdkit_version!==r.parameters.rdkit_version||
    v.partial!==(r.status==='partial')||!strings(v.warnings)||
    !text(v.rationale)||!strings(v.references)||!Array.isArray(v.frames)||v.frames.length!==q.ranks.length) return false
  const atoms=p.structures[0].atoms,charges={H:1,C:6,N:7,O:8,F:9}
  const heavy=atoms.filter(a=>a.element!=='H').length
  const electrons=atoms.reduce((n,a)=>n+(charges[a.element]??NaN),0)
  if(atoms.length>24||heavy>12||atoms.length===heavy||!atoms.some(a=>a.element==='C')||
    !finite(electrons)||electrons>80||electrons%2||v.atom_count!==atoms.length||v.electrons!==electrons||
    v.representative_count!==count(r)||v.heavy_atom_count!==heavy||v.charge!==0||v.multiplicity!==1) return false
  return new Set(v.frames.map(f=>f?.rdkit_id)).size===q.ranks.length&&
    v.frames.every((f,i)=>f?.position===i+1&&f.rank===q.ranks[i]&&Number.isInteger(f.rdkit_id)&&f.rdkit_id>=0&&sha(f.xyz_sha256))
}
function caveats(v) {
  return `<details class="cf-caveats"><summary>方法与基组选择、限制和原始参考</summary>
    <p>${esc(v.rationale)}</p>
    ${warnings(v.warnings)}
    <ul>${v.references.map(t=>`<li>${esc(t)}</li>`).join('')}</ul>
  </details>`
}
export function rankControls(r,prefix) {
  return `<div>
      <div class="row between wrap"><strong id="cf-pick">依次选 1–4 个代表序号</strong>
        ${btn(prefix+'Clear','清空','reset','text','disabled')}</div>
      <div class="cf-ranks" role="group" aria-labelledby="cf-pick">
        ${Array.from({length:count(r)},(_,i)=>btn(prefix+'Pick',i+1,'','',
          `data-rank="${i+1}" aria-label="代表序号 ${i+1}" aria-pressed="false"`)).join('')}
      </div>
      <small>按点选顺序提交。再次点选可移除。这里的序号来自代表表，与 RDKit 构象 ID 不同。</small>
    </div>`
}
export function markRanks(c) {
  for(const el of $$('.cf-ranks [data-rank]',c.root)) {
    const rank=Number(el.dataset.rank),pos=c.ranks.indexOf(rank)
    el.setAttribute('aria-pressed',String(pos>=0))
    el.setAttribute('aria-label','代表序号 '+rank+(pos<0?'':'，批内第 '+(pos+1)+' 帧'))
    el.disabled=c.ranks.length>=4&&pos<0
  }
}

export function selectRank(c,button) {
  const rank=Number(button.dataset.rank),i=c.ranks.indexOf(rank)
  if(button.dataset.act.endsWith('Clear')) c.ranks=[]
  else if(i>=0) c.ranks.splice(i,1)
  else if(c.ranks.length<4&&positive(rank)&&rank<=count(c.r)) c.ranks.push(rank)
  else return
  return true
}
export {plan,count,ordered,token,batchId,positive,finite,text,date,time,sequence,one,limits,eligible,same,matchesSource,caveats}
