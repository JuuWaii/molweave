// Read-only, whole-plan evidence snapshot. The service alone decides eligibility.
import { $, $$, btn, esc, icon, option } from './ui.js'
import { searchPayload, canReview, schemes, ranks, referenceLocation } from './evidence.js'
import { libraryChanged, ordinaryRecords, types } from './library.js'
import { selected } from './pages.js'
import { sourceName } from './discovery.js'

const route='/references/checklist'
const limit=10
const metrics={total:'全部题录',jcr:'JCR JIF Q1/Q2',cas:'中科院大类 1/2 区',both:'两者均符合',saved:'符合保存条件',selected:'已保存勾选'}
const evidence={builtin:'内置对照',user:'用户核对',unverified:'待核对',ordinary:'仅普通书目'}
const coverage={candidate:'仅供参照',analysis:'分析步骤',sampling:'构象预筛',method:'方法步骤',method_basis:'所列方法与基组',user_review:'用户核对的步骤'}
const scope={common:'通用',jcr:schemes.jcr,cas:schemes.cas,saved:'保存条件'}
const precision={day:'日',month:'月',year:'年',unknown:'未知'}
const formatRank=(k,rank)=>k==='cas'?rank+' 区':rank
const filterName=({scheme,ranks})=>schemes[scheme]+' '+ranks.map(x=>formatRank(scheme,x)).join(' / ')
const evidenceKey=r=>r.ordinary_only?'ordinary':r.evidence_type
const method=(name,basis)=>[name||'方法待核',basis||'基组或表示待核'].join(' / ')
const rowMethod=r=>r.cited_method||r.cited_basis?method(r.cited_method,r.cited_basis):'尚无方法与基组记录'
const selection=r=>r.selected?r.eligible.saved?'已勾选':'已选失效':r.eligible.saved?'符合 · 未选':'不符合'
const text=(...parts)=>parts.filter(Boolean).map(esc).join(' · ')
const pair=(name,value)=>`<div><dt>${name}</dt><dd>${esc(value||'待核')}</dd></div>`

// The cross-project view uses the same read-only row labels and provenance.
export { detail as checklistDetail, filterName, coverage }

export function checklistMatch(r,{metric='total',issue='',kind='',query=''}={}) {
  const e=r.eligible
  const include={total:true,jcr:e.jcr,cas:e.cas,both:e.jcr&&e.cas,saved:e.saved,
    selected:r.selected,invalid:r.selected&&!e.saved,available:e.saved&&!r.selected}
  if(!include[metric]||issue&&!r.issues.some(i=>i.code===issue)) return false
  if(kind==='missing-method'&&r.method_verified||kind==='has-method'&&!r.method_verified) return false
  if(kind&&Object.hasOwn(evidence,kind)&&kind!==evidenceKey(r)) return false
  const q=query.trim().toLowerCase()
  return !q||[r.title,r.doi,r.journal,r.cited_method,r.cited_basis,r.locator].some(x=>x&&x.toLowerCase().includes(q))
}

function draftNotice({project:p,search:s,bookDrafts}) {
  const notes=[]
  // A saved citation that just aged out is a separate warning, not an unsaved edit.
  const saved=p.reference_filter||{scheme:'jcr',ranks:ranks.jcr},ids=p.selected_literature_ids
  if(saved.scheme!==s.scheme||saved.ranks.length!==s.byScheme[s.scheme].length||
     saved.ranks.some(v=>!s.byScheme[s.scheme].includes(v))||s.ids.size!==ids.length||ids.some(id=>!s.ids.has(id))) {
    const draft=searchPayload(p,s)
    notes.push(`页面严格筛选或勾选尚未保存（${esc(filterName(draft))}，${draft.ids.length} 篇）。`)
  }
  if(libraryChanged(p,s.library)||bookDrafts?.size) notes.push('一般文库有未保存的选择或草稿。')
  return notes.length?`<div class="warning" id="checklist-draft">${icon('info')}<span>${notes.join('')}清单和文件仅反映已保存内容。关闭后可继续编辑。</span></div>`:''
}

function exportPanel(n) {
  return `<details class="cl-export"><summary>${icon('download',16)}下载整份清单</summary>
    <p>CSV 与 JSON 均含本方案全部 ${n} 条题录、日期、方法与分区核对结果及软件署名，含未选项。下方筛选仅用于查看。正式文库与资料包仍在「交付资料」导出。</p>
    <small>文件不含结构、检索词、凭据、用户核对自由文本或受信表原始出处。题名与 DOI 等可能透露研究方向，请核对后分享。快照 10 分钟内有效。</small>
    <div class="row wrap">${['csv','json'].map(fmt=>btn('checklistDownload','下载 '+fmt.toUpperCase(),'download','outline',`data-format="${fmt}"`)).join('')}</div>
    </details>`
}
export function checklistHTML(data,state) {
  const {plan,summary:n,saved_filter,notes}=data
  return `<div class="cl-overview">
    <div class="row between wrap"><h3>${esc(selected(state.project)?.title||plan.id)}</h3>${n.total?exportPanel(n.total):''}</div>
    <div class="cl-plan"><span>方案　<strong>${esc(method(plan.method,plan.basis))}</strong></span>
      <span>严格时间窗　${esc(data.window_start)} 至 ${esc(data.as_of)}（含两端）</span></div>
    ${draftNotice(state)}
    <div class="cl-totals" role="group" aria-label="按严格资格或已保存勾选筛选">
      ${Object.entries(metrics).map(([k,label])=>btn('checklistMetric',`<span>${label}</span><strong>${esc(n[k])}</strong>`,'','',`data-metric="${k}" aria-pressed="${k==='total'}" ${n.total?'':'disabled'}`)).join('')}
    </div>
    <div class="cl-saved"><span>已保存　<strong>${esc(filterName(saved_filter))}</strong></span><span>严格勾选 ${n.selected} 篇，当前有效 ${n.selected_valid} 篇</span>
      ${n.saved>n.selected_valid?btn('checklistMetric',`符合但未选 ${n.saved-n.selected_valid} 篇`,'','text','data-metric="available" aria-pressed="false"'):''}
      ${n.selected_invalid?btn('checklistMetric',`已失效 ${n.selected_invalid} 篇，导出严格文库前请重选`,'warn','text','data-metric="invalid" aria-pressed="false"'):''}
    </div>
    ${n.issues.length?`<div class="cl-common"><span>常见待补项</span>${n.issues.slice(0,3).map(i=>
      btn('checklistIssue',`${esc(i.label)} ${esc(i.count)} 篇`,'','',`data-code="${esc(i.code)}" aria-pressed="false"`)).join('')}</div>`:''}
    <details class="cl-notes"><summary>统计口径与限制</summary>
      ${notes.map(x=>`<p>${esc(x)}</p>`).join('')}</details>
    </div>
    ${!n.total?`<div class="cl-empty">${icon('book',28)}<h3>本方案暂无题录</h3><p>可先导入题录或手工录入普通书目，再回来核对。</p></div>`:`<div class="cl-filters">
      <label>在清单内查找<input type="search" id="cl-query" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="题名、DOI、期刊、方法或基组"></label>
      <label>待补项<select id="cl-issue">${option('','不限待补项','')}${n.issues.map(i=>option(i.code,`${i.label}（${i.count}）`)).join('')}</select></label>
      <label>证据类型<select id="cl-kind">${option('','全部类型','')}${Object.entries({...evidence,'has-method':'有方法核对依据','missing-method':'方法尚未核实'}).map(([k,v])=>option(k,v)).join('')}</select></label>
    </div>
    <small class="cl-help">${n.issues.length?'待补项按全清单统计，一篇可能有多项，篇数不可相加。':''}合格仅支持已核对步骤。展开题录可查分区出处与下一步。</small>
    <div class="row between wrap cl-status">
      <strong id="cl-count" tabindex="-1" role="status"></strong>${btn('checklistReset','清除清单筛选','reset','text')}
    </div><div id="cl-results"></div>`}`
}

function rankings(r,k) {
  return `<section><h4>${schemes[k]} · ${r.eligible[k]?'严格符合':'严格不符'}</h4>
    ${r.rankings[k].map(a=>`<div class="cl-ranking"><strong>${text(a.year,a.category,formatRank(k,a.rank),a.position?'名次 '+a.position:'')}</strong>
      <small>${text(a.rank_match?'分区在前两档':'分区不在前两档',a.saved_match?'命中保存档位':'',a.release_year?'发布于 '+a.release_year:'',a.jif!=null&&a.jif!==''?'JIF '+a.jif:'',a.index)}</small>
      <small>${text(a.origin==='user'?'用户受信表':a.origin==='public'?'公开核验':'来源待核',a.source)}</small>
      ${a.jif_source?`<small>JIF 依据　${esc(a.jif_source)}</small>`:''}
      ${a.index_source?`<small>收录依据　${esc(a.index_source)}</small>`:''}</div>`).join('')||'<small>暂无可核实分区</small>'}
    </section>`
}

function detail(r,plan) {
  const missing=r.metadata_missing?.join('、')
  return `<dl class="cl-detail">
    ${pair('出处',[r.journal,r.volume&&'卷 '+r.volume,r.issue&&'期 '+r.issue,r.pages&&'页 '+r.pages,r.article_number&&'文章号 '+r.article_number,types[r.document_type]].filter(Boolean).join(' · '))}
    ${pair('题录来源',r.sources?.map(sourceName).join(' · '))}
    ${pair('日期',r.date_status||(r.in_window?'在严格时间窗内':'未通过日期核验'))}
    ${pair('元数据',(r.metadata_verified?'已核实':'未核实')+(missing?' · 缺少'+missing:''))}
    ${pair('当前方案',method(plan.method,plan.basis))}
    ${pair('论文方法',r.cited_method)}${pair('基组或表示',r.cited_basis)}
    ${pair('核对范围',[evidence[evidenceKey(r)],r.method_verified?'方法已核实':'方法未核实',coverage[r.coverage]].filter(Boolean).join(' · '))}
    ${pair('原文定位',r.locator)}${pair('依据与差异',r.relevance||'暂无支持所选步骤的核对说明。')}
    ${pair('SCIE',[r.scie?'已核实':'未核实',r.scie_evidence,r.scie_source].filter((x,i,a)=>x&&a.indexOf(x)===i).join(' · '))}
    </dl>
    <div class="cl-ranks">${rankings(r,'jcr')}${rankings(r,'cas')}</div>
    ${r.issues.length?`<div class="cl-actions"><h4>待补项与下一步</h4>
      ${r.issues.map(i=>`<p><strong>${text(scope[i.scope],i.label)}</strong>　${esc(i.action)}</p>`).join('')}</div>`:''}`
}

export function checklistItem(r,i,plan) {
  const status=k=>`<span class="cl-status-cell ${r.eligible[k]?'cl-good':''}"><small>${schemes[k]}</small>${r.eligible[k]?'符合':'不符合'}</span>`
  return `<details class="cl-row" data-check-row="${i}">
    <summary>
      <span class="cl-record">
        <strong>${esc(r.title||'题名待补')}</strong>
        <small>${text(r.journal,r.date||'日期未知',r.date_precision==='unknown'?'':'精度至'+precision[r.date_precision],r.doi?'DOI '+r.doi:'无 DOI')}</small>
        <span class="cl-method">${text(evidence[evidenceKey(r)],r.evidence_type==='builtin'&&coverage[r.coverage],rowMethod(r))}${!r.method_verified&&(r.cited_method||r.cited_basis)?'（方法待核）':''}</span>
      </span>
      <span class="cl-states">${status('jcr')}${status('cas')}<span class="cl-status-cell ${r.eligible.saved?'cl-good':''}"><small>保存条件</small>${selection(r)}</span></span>
      ${r.issues.length?`<span class="cl-issues">${r.issues.map(t=>esc(t.label)).join(' · ')}</span>`:''}
    </summary>
    <div class="cl-body">${detail(r,plan)}
      <div class="row wrap between">${btn('checklistLocate',r.ordinary_only?'查看普通副本':r.evidence_type==='user'?'查看原题录与撤回入口':'查看原题录与核对入口','next','text',`data-i="${i}"`)}
      ${r.ordinary_only?'':`<small>沿用页面严格筛选，必要时显示全部来源。</small>`}</div>
    </div>
  </details>`
}

function draw(view,page=0) {
  const {rows}=view.data
  const filters={metric:view.metric,issue:$('#cl-issue').value,kind:$('#cl-kind').value,query:$('#cl-query').value}
  const ids=[]
  rows.forEach((r,i)=>{if(checklistMatch(r,filters)) ids.push(i)})
  const pages=Math.ceil(ids.length/limit)
  const current=Math.max(0,Math.min(page,pages-1))
  const name=metrics[filters.metric]||(filters.metric==='invalid'?'已选失效':'符合但未选')
  const count=`${name} · 显示 ${ids.length} / ${rows.length} 条${pages>1?' · 第 '+(current+1)+' / '+pages+' 页':''}`
  $('#cl-count').textContent=count
  for(const b of $$('[data-act=checklistIssue]')) b.setAttribute('aria-pressed',String(b.dataset.code===filters.issue))
  for(const b of $$('[data-act=checklistMetric]')) b.setAttribute('aria-pressed',String(b.dataset.metric===filters.metric))
  const nav=pages>1?`<div class="row between cl-pages">
    ${btn('checklistPage','上一页','back','text',`data-i="${current-1}" ${current?'':'disabled'}`)}
    <small>第 ${current+1} / ${pages} 页</small>
    ${btn('checklistPage','下一页','next','text',`data-i="${current+1}" ${current+1<pages?'':'disabled'}`)}</div>`:''
  const visible=ids.slice(current*limit,(current+1)*limit)
  $('#cl-results').innerHTML=visible.map(i=>checklistItem(rows[i],i,view.data.plan)).join('')+nav||
    '<p class="cl-empty">没有符合这些条件的题录。可清除清单筛选后查看全部。</p>'
  for(const i of visible) {
    const ref=view.refs.get(rows[i].id)
    const b=$(`[data-act=checklistLocate][data-i="${i}"]`)
    if(!ref||view.expired) {
      b.disabled=true
      b.textContent=view.expired?'请重新核对清单后定位':'本页题录有变，请重开项目后定位'
    } else if(!rows[i].ordinary_only&&!ref.user_review&&!canReview(ref)) {
      b.textContent='查看原题录与依据'
    }
  }
}

export function checklistController({state,api,endpoint,busy,dialog,render,toast,downloadPath}) {
  let active,revision=0
  function destroy() {
    active=null
    revision++
  }
  const current=v=>v&&v===active&&state.step===4&&v.project===state.project&&
    v.data.plan.id===state.project.selected_plan_id&&v.root?.isConnected
  function open() {
    const p=state.project,plan_id=p.selected_plan_id,version=revision
    return busy('正在本机核对全部题录…',async()=>{
      const data=await api(endpoint(route),{plan_id})
      if(state.step!==4||p!==state.project||plan_id!==p.selected_plan_id||version!==revision) return
      if(data.plan?.id!==plan_id||typeof data.snapshot_id!=='string'||!/^[-A-Za-z0-9_]{32}$/.test(data.snapshot_id)||
        ![...Object.keys(metrics),'selected_valid','selected_invalid'].every(k=>Number.isSafeInteger(data.summary?.[k])&&data.summary[k]>=0)||
        !Array.isArray(data.rows)||data.rows.length!==data.summary?.total||
        new Set(data.rows.map(r=>r.id)).size!==data.rows.length) throw Error('清单与当前方案不符，请重开项目核对。')
      const refs=new Map()
      for(const r of [...p.literature,...(p.curated||[])]) {
        if(r.plan_id===plan_id&&r.id) refs.set(r.id,refs.has(r.id)?null:r)
      }
      for(const r of data.rows) {
        const ref=refs.get(r.id)
        if(!ref||ref.title!==r.title||Boolean(ref.curation)!==r.ordinary_only||
          Boolean(ref.user_review)!==(r.evidence_type==='user')) refs.delete(r.id)
      }
      dialog('文献核对清单',checklistHTML(data,state),'checklist-modal')
      const view=active={project:p,data,refs,metric:'total',root:$('.cl-overview')}
      if(!data.rows.length) return
      const update=()=>{if(current(view)) draw(view)}
      $('#cl-query').oninput=update
      $('#cl-issue').onchange=$('#cl-kind').onchange=update
      draw(view)
    })
  }
  function locate(button) {
    if(!current(active)||active.expired) return
    const row=active.data.rows[Number(button.dataset.i)]
    const ref=active.refs.get(row?.id)
    if(!ref) return
    const {project:p,search:s}=state
    const target=referenceLocation(p,s,ref)
    if(!target) throw Error('此普通副本未在一般文库的当前筛选中。请调整书目筛选后查看。')
    const selector=row.ordinary_only?`[data-curated="${ordinaryRecords(p).indexOf(ref)}"]`:
      `[data-reference="${p.literature.indexOf(ref)}"]`
    Object.assign(s,target)
    render(true)
    const card=$(selector)
    if(!card) return
    const details=$(row.ordinary_only?'.book-details':'.review',card)
    if(details) details.open=true
    card.tabIndex=-1
    card.focus({preventScroll:true})
    card.scrollIntoView({block:'start'})
  }
  function download(button) {
    const view=active,format=button.dataset.format
    if(!current(view)||view.expired||!view.data.rows.length||!['json','csv'].includes(format)) return
    const body={plan_id:view.data.plan.id,snapshot_id:view.data.snapshot_id,format}
    return busy('正在复核已保存状态并生成清单…',async()=>{
      try {
        const blob=await api(endpoint(route+'/download'),body,format)
        if(!current(view)) return
        if(!blob.size) throw Error('清单附件为空。')
        const url=URL.createObjectURL(blob)
        downloadPath(url,'MolWeave-checklist.'+format)
        setTimeout(()=>URL.revokeObjectURL(url),30000)
        toast(`已生成全部 ${view.data.rows.length} 条题录的 ${format.toUpperCase()} 清单。`)
      } catch(error) {
        if(!current(view)) return
        view.expired=true
        for(const b of $$('[data-act=checklistLocate]')) b.disabled=true
        const root=$('.cl-export')
        root.open=true
        root.innerHTML=`<summary>未下载清单</summary><div role="alert" class="warning">${esc(error.message)}</div>
          ${btn('checklistOpen','重新核对清单','reset','outline')}`
      }
    }).finally(()=>{
      if(current(view)) (view.expired?$('.cl-export [data-act=checklistOpen]'):button)?.focus({preventScroll:true})
    })
  }
  return {destroy,actions:{
    checklistOpen:open,checklistDownload:download,checklistLocate:locate,
    checklistReset:()=>{
      if(!current(active)) return
      active.metric='total'
      for(const el of $$('.cl-filters input,.cl-filters select')) el.value=''
      draw(active)
      $('#cl-query').focus()
    },
    checklistIssue:b=>{
      if(!current(active)) return
      const sel=$('#cl-issue')
      sel.value=sel.value===b.dataset.code?'':b.dataset.code
      draw(active)
    },
    checklistMetric:b=>{
      if(!current(active)||!active.data.rows.length) return
      active.metric=b.dataset.metric
      draw(active)
    },
    checklistPage:b=>{
      if(!current(active)) return
      draw(active,Number(b.dataset.i))
      $('#cl-count').focus({preventScroll:true})
      $('#cl-count').scrollIntoView({block:'start'})
    }
  }}
}
