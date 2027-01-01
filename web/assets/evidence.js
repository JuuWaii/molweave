import { referencePanel, reviewDay } from './reference-day.js'
import { bylineNote } from './byline-review.js'
import { dateOverlap, hasOverlap } from './domestic-dates.js'
import { cslArchive } from './csl.js'
import { citationEntry } from './citation.js'
import { doajInfo } from './catalog.js'
import { curatedCard, editable, canFindDoi } from './curation.js'
import { classifications, wosSerials, filterTitle, ordinaryRecords, libraryMatches, libraryChanged, libraryPanel, libraryButton, rankingRows } from './library.js'
import { aiButton, historyPanel, sourceName } from './discovery.js'
import { esc, icon, btn, warnings, option, doiURL } from './ui.js'
import { download, page, selected } from './pages.js'

export const referencePageSize=12
export const schemes={jcr:'JCR JIF',cas:'中科院大类'}
export const ranks={jcr:['Q1','Q2'],cas:['1','2']}
const label=(scheme,rank)=>scheme==='cas'?rank+' 区':rank
export function resetSearch(p) {
  const {scheme='jcr',ranks:chosen=ranks.jcr}=p.reference_filter||{}
  return {planId:p.selected_plan_id,scheme,byScheme:{jcr:[...ranks.jcr],cas:[...ranks.cas],[scheme]:[...chosen]},
    ids:new Set(p.selected_literature_ids),view:p.selected_bibliography_ids&&!p.selected_literature_ids?.length?'library':'verified',
    library:{ids:new Set(p.selected_bibliography_ids),filter:{}},page:0,source:''}
}
function confirmedCP(ref) {
  const review=ref.user_review
  return review?.li_counterpoise===true&&review.confirmed===true&&!review.li_gas_single_point&&
    review.plan_id===ref.plan_id&&review.reference_id===ref.id&&review.doi===ref.doi&&
    !ref.sources?.includes('builtin')&&ref.coverage==='user_review'&&
    review.method===ref.cited_method&&String(review.method).toUpperCase()==='RKS PBE0'&&
    review.basis===ref.cited_basis&&String(review.basis).toLowerCase()==='def2-svp'
}
function eligible(ref,scheme) {
  if(ref.plan_id==='li-cp-pbe0-svp'&&!confirmedCP(ref)) return false
  return ref.verified===true && ref.scie!==false && ref.in_window!==false &&
    ref.method_verified!==false && ref.metadata_verified!==false && ref.eligible?.[scheme]===true &&
    rankingRows(ref,scheme).some(r=>ranks[scheme].includes(String(r.rank)))
}
export function matches(ref,s) {
  if(ref.plan_id&&s.planId&&ref.plan_id!==s.planId) return false
  return eligible(ref,s.scheme)&&rankingRows(ref,s.scheme).some(row=>s.byScheme[s.scheme].includes(String(row.rank)))
}
export function searchPayload(p,s) {
  const ids=p.literature.filter(r=>matches(r,s)&&s.ids.has(r.id)).map(r=>r.id)
  return {scheme:s.scheme, ranks:s.byScheme[s.scheme],ids}
}
// A saved selection can age out without anyone editing the draft.
function filterEdited(p,s) {
  const filter=p.reference_filter||{scheme:'jcr',ranks:ranks.jcr}
  const chosen=s.byScheme[s.scheme]
  return filter.scheme!==s.scheme||chosen.length!==filter.ranks.length||
    chosen.some(x=>!filter.ranks.includes(x))
}
export function strictDraftEdited(p,s) {
  return filterEdited(p,s)||p.selected_literature_ids.length!==s.ids.size||
    p.selected_literature_ids.some(id=>!s.ids.has(id))
}
export function changed(p,s) {
  const payload=searchPayload(p,s)
  return filterEdited(p,s)||p.selected_literature_ids.length!==payload.ids.length||
    payload.ids.some(id=>!p.selected_literature_ids.includes(id))
}
const historyNote='中科院大类分区自 2026 年起停更，仅采用截至 2025 年的历史版本。'
const scieNote='JIF 分区与 SCIE 收录需独立核实，ESCI 不能代替 SCIE。'
export {doiURL}
export function pmcURL(ref) {
  if(ref.metadata_verified!==true||ref.user_review||typeof ref.pmcid!=='string'||
     !/^PMC[1-9][0-9]{0,11}$/.test(ref.pmcid)) return ''
  return 'https://pmc.ncbi.nlm.nih.gov/articles/'+ref.pmcid+'/'
}
export function citationLinks(ref,trace=false,bookIndex=-1,finderIndex=-1) {
  const doi=doiURL(ref.doi),pmc=pmcURL(ref)
  const link=(url,title)=>`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer" title="在新标签页打开外部网站">${esc(title)}${icon('external',14)}</a>`
  return `<div class="citation-links">
    ${doi?link(doi,'DOI '+ref.doi):`<span>DOI　${esc(ref.doi||'待核查')}</span>`}
    ${finderIndex>=0?btn('doiFind','查找 DOI','search','text',`data-i="${finderIndex}" aria-haspopup="dialog"`):''}
    ${pmc?link(pmc,'PMC 原文'):''}
    ${Number.isInteger(bookIndex)&&bookIndex>=0?btn('methodReader','读方法段','book','text',`data-book-index="${bookIndex}" aria-haspopup="dialog"`):''}
    ${doi&&trace?btn('citingPaper','谁引用了它','','text',`data-doi="${esc(ref.doi)}" aria-haspopup="dialog"`):''}
    ${doi&&trace?btn('tracePaper','查它引用了谁','','text',`data-doi="${esc(ref.doi)}" aria-haspopup="dialog"`):''}
  </div>`
}
export function canReview(ref) {
  if(['li-pbe0-svp','li-cp-pbe0-svp'].includes(ref.plan_id)&&ref.sources?.includes('builtin')) return false
  return !ref.user_review&&!ref.verified&&!ref.metadata_incomplete&&ref.method_verified===false&&ref.in_window===true&&
    Boolean(ref.id&&ref.plan_id&&!ref.plan_id.startsWith('clarify-'))&&
    Boolean(doiURL(ref.doi))&&/^\d{4}-\d\d-\d\d$/.test(ref.date)&&
    ref.date.startsWith(ref.year+'-')&&Boolean(ref.authors?.length)&&
    [ref.title,ref.journal,ref.volume,ref.article_number||ref.pages,...ref.authors].every(v=>typeof v==='string'&&v.trim())
}
export function reviewForm(ref,plan,index) {
  return `<form id="review-form" class="stack" data-i="${index}" autocomplete="off" spellcheck="false">
    <div class="demo">
      <strong>${esc(ref.title)}</strong>
      <small>${esc(ref.authors.join(', '))} · ${esc(ref.journal)} · ${esc(ref.date)} · 卷 ${esc(ref.volume)} · ${esc(ref.article_number||ref.pages)}</small>
      ${citationLinks(ref)}
    ${doajInfo(ref)}
    </div>
    <p>当前方案　${esc(plan.title)} · ${esc(plan.method)} / ${esc(plan.basis)}</p>
    ${plan.id==='li-pbe0-svp'?`<label class="check"><input type="checkbox" name="li_gas_single_point" required>我已核实原文为总电荷 +1、单重态的单锂含氧簇气相整簇固定几何单点，使用 RKS PBE0 和 def2-SVP。请分别在方法与基组栏如实填写这两项。其他体系可存入普通书目。</label>`:''}
    ${plan.id==='li-cp-pbe0-svp'?`<label class="check"><input type="checkbox" name="li_counterpoise" required>我已核实原文为气相单锂含氧簇固定几何，Li⁺ 与中性配体整体均为单重态，以 RKS PBE0 和 def2-SVP 做两片段反平衡校正。方法栏请填 RKS PBE0，基组栏请填 def2-SVP，并说明实际差异。此声明不证明差分密度及其他步骤，缺少依据时请保留为普通书目。</label>`:''}
    <label>原文 HTTPS 链接<input name="source_url" required type="url" pattern="https://.+" placeholder="https://…" maxlength="2048"></label>
    <label>页码、章节或图表位置<input name="locator" maxlength="500" required placeholder="填写能定位到该方法的原文位置"></label>
    <label>原文实际使用的方法<input name="method" maxlength="500" required placeholder="请按原文填写"></label>
    <label>原文基组或具体表示<input name="basis" maxlength="500" required placeholder="不使用基组时请注明具体模型、表示或参数"></label>
    <label>与当前方案的关系及差异<textarea name="relevance" maxlength="2000" required rows="3" placeholder="用一段话说明支持的步骤、设置差异和适用限制，请勿换行"></textarea></label>
    <small>链接仅存为证据，工作台不会访问。核对原文不替代 SCIE、近两年日期和分区审核，资料包会注明由用户核对。</small>
    <label class="check"><input name="confirmed" type="checkbox" required>我已人工核对题录、原文和对应方法步骤，并确认以上内容准确。</label>
    <div class="row end">${btn('close','取消','','outline')}<button class="primary" type="submit" disabled>保存核对记录</button></div>
  </form>`
}
function reviewInfo(ref,i) {
  const r=ref.user_review
  if(r) return `<details class="review"><summary>用户核对原文 · 查看记录</summary>
    ${ref.plan_id==='li-cp-pbe0-svp'&&confirmedCP(ref)?'<small>用户已核对 Li⁺ 与中性配体整体的气相两片段反平衡校正。差分密度和分区仍需分别核查。</small>':''}
    <p>原文　${esc(r.source_url)}</p>
    <p>位置　${esc(r.locator)}</p>
    <p>方法与基组　${esc(r.method)} / ${esc(r.basis)}</p>
    <p>关系与差异　${esc(r.relevance)}</p>
    <small>核对时间　${esc(r.recorded_at||r.date||'未记录')}</small>
    ${ref.original_match?.relevance?`<small>原始匹配　${esc(ref.original_match.relevance)}</small>`:''}
    ${btn('unreview','撤回核对记录','reset','text danger',`data-i="${i}"`)}
  </details>`
  if(!canReview(ref)) return ''
  return `<details class="review"><summary>补充原文核对</summary>
    <p>已阅读原文时，可记录文献的实际方法、基组、位置和与本方案的差异。分区与收录仍独立核验。</p>
    ${btn('review','填写核对记录','edit','text',`data-i="${i}"`)}
  </details>`
}
const origin=ref=>ref.sources||[]
export const readerAvailable=p=>Boolean(p?.selected_plan_id)&&!p.selected_plan_id.startsWith('macro-')&&
  !p.systems?.some(system=>system.role==='macromolecule')
function reference(ref,s,i,bookIndex,reader) {
  const general=s.view==='library'
  const recent=s.library.recent?.has(ref.id),hasNewSource=s.library.newSources?.has(ref.id)
  const hasStored=doiURL(ref.doi)&&ref.source_records?.length&&!ref.metadata_verified
  const correct=general||s.view==='pending'&&bookIndex>=0&&(hasStored||ref.metadata_incomplete)
  const editLabel=general?'校补题录'+(hasStored?' · 查看已存来源':doiURL(ref.doi)?' · 双源对照':''):hasStored?'查看已存来源 · 校补普通书目':'校补普通书目'
  const enabled=ref.bibliography_exportable===true&&ref.plan_id===s.planId
  const bookCheck=enabled?`<input type="checkbox" data-book="${bookIndex}" ${s.library.ids.has(ref.id)?'checked':''}>`:''
  const badge=general?(ref.curation?'普通副本':ref.verified?'有核验记录':'待核实'):matches(ref,s)?'符合筛选':ref.verified?'不符本筛选':'待核查'
  const ok=matches(ref,s)
  const scie=ref.scie===true?(ref.scie_evidence?.startsWith('用户受信表')?'用户受信表':'公开核验'):'未核实'
  return `<article class="ref ${(general?enabled:ok)?'':'candidate'}" ${i>=0?`data-reference="${i}"`:`data-curated="${bookIndex}"`}>
    <div class="row between">
      <label>${general?bookCheck:ok?`<input type="checkbox" data-ref="${i}" ${s.ids.has(ref.id)?'checked':''}>`:''}<strong>${esc(ref.title)}</strong></label>
      <span class="badge ${(general?ref.verified:ok)?'':'amber'}">${badge}</span>
    </div>
    <small>${esc(ref.authors?.join('、')||'作者待补')} · ${esc(ref.journal)} · ${esc(ref.date||ref.year)}</small>
    <div class="ref-meta chips">${general&&s.library.restored===ref.id?'<span class="badge">已恢复原题录</span>':recent?'<span class="badge">本次新增</span>':hasNewSource?'<span class="badge">本次新增来源</span>':''}${origin(ref).map(id=>`<span class="badge neutral">${esc(sourceName(id))}</span>`).join('')}
      ${general?Object.entries(schemes).map(([scheme,name])=>{
        const rows=rankingRows(ref,scheme)
        const labels=[...new Set(rows.map(r=>r.year+' '+label(scheme,r.rank)))]
        return labels.length?`<span class="badge neutral">${name} ${esc(labels.join(' / '))}</span>`:''
      }).join(''):''}
      ${ref.import_format==='gb-journal'||ref.source_records?.some(x=>x.import_format==='gb-journal')?'<span class="badge neutral">期刊引用文本</span>':''}
      ${ref.import_format==='csl-json'||ref.source_records?.some(x=>x.import_format==='csl-json')?'<span class="badge neutral">CSL-JSON</span>':''}
      ${ref.import_format==='wos'||ref.source_records?.some(x=>x.import_format==='wos')?'<span class="badge neutral">WoS 纯文本</span>':''}
      ${!general&&!ok&&s.ids.has(ref.id)?'<span class="badge amber">原已选 · 当前不符合</span>':''}
      ${ref.in_window===false?'<span class="badge amber">未通过严格日期筛选</span>':''}
      ${ref.metadata_incomplete?'<span class="badge amber">题录不完整</span>':''}
      ${ref.method_verified===false?'<span class="badge amber">方法待核对</span>':''}</div>
    ${general?`<small>${esc(classifications(ref))}${enabled||ref.metadata_incomplete?'':' · 缺少可导出信息'}</small>`:''}
    ${ref.update_note?`<small class="ru-note">文献更新 · ${esc(ref.update_note)}</small>`:''}
    ${bylineNote(ref)}
    ${!general&&bookIndex<0?'<small>原候选仍保留。校补副本只用于普通书目，可在一般文库核对或撤回。</small>':
      ref.metadata_incomplete&&!enabled?`<small class="incomplete-note">题录可能缺列，署名也可能未完整读取。${correct&&editable(ref)?'请对照期刊原页后校补普通书目。':'请对照期刊原页，在一般文库校补。'}</small>`:''}
    ${dateOverlap(ref,sourceName)}
    ${citationLinks(ref,true,reader&&ref.plan_id===s.planId?bookIndex:-1,
      (general||s.view==='pending')&&ref.plan_id===s.planId&&canFindDoi(ref)?bookIndex:-1)}
    ${doajInfo(ref)}
    ${general&&ref.curation?curatedCard(ref,bookIndex):`
    ${correct&&editable(ref)?btn('bookCorrect',editLabel,'edit','text correct-link',`data-i="${i}"`):''}
    ${general?'<details class="book-details"><summary>方法、依据与核对记录</summary>':''}
    ${!ref.user_review&&ref.search_terms?.length&&ref.source_records?.some(x=>x.mode==='keyword')?
      '<small class="ref-original">入库时的检索说明 · 旧版记录保留原判断。有返回记录时请逐来源复核原词。</small>':''}
    <p>${esc(ref.relevance)}</p>
    <div class="rankings">${Object.entries(schemes).map(([scheme,title])=>{
      const rows=rankingRows(ref,scheme)
      return `<div><b>${title}</b><div>${rows.map(r=>`<p class="rank-line">
        <span>${esc(r.year)} · ${esc(r.category)}</span>
        <strong>${esc(label(scheme,r.rank))}</strong>
        <span class="provenance">${r.origin==='public'?'公开核验':r.origin==='user'?'用户受信表':'来源待核'}</span>
      </p>`).join('')||'未核实'}</div></div>`
    }).join('')}
    <div><b>SCIE</b><div>${ref.scie===true?'已收录　':''}<span class="provenance">${scie}</span></div></div></div>
    <details class="sources"><summary>展开题录、方法与分区依据</summary>
      <p>${esc(ref.journal)} · ${esc(ref.date||ref.year)}　卷 ${esc(ref.volume||'待核')}　期 ${esc(ref.issue||'待核')}　页码 ${esc(ref.pages||'待核')}　文章号 ${esc(ref.article_number||'待核')}</p>
      ${(ref.source_records||[]).map(x=>`<p>${esc(sourceName(x.source))}${x.import_format==='wos'?' · '+esc(['WoS 纯文本',...wosSerials(x)].join(' · ')):''}${x.journal_issn?' · 限定 ISSN '+esc(x.journal_issn):''}${x.source==='openalex'&&(x.openalex_journals_only===true||x.journal_issn)?' · 主来源期刊论文或综述':''}${Number.isInteger(x.page)?
        ` · 检索第 ${x.page} 页${Number.isInteger(x.position)&&x.position>0?' · 第 '+x.position+' 条':''}${Number.isInteger(x.limit)?' · 每页上限 '+x.limit:''}`:''}　${esc(x.date)}　${esc(x.metadata_url)}</p>${bylineNote(x)}`).join('')}
      ${ref.search_terms?.length?`<p>检索词　${esc(ref.search_terms.join(' · '))}</p>`:''}
      <p>${esc(ref.article_evidence||ref.evidence||'尚缺完整证据。')}</p>
      ${ref.date_status?`<p>${esc(ref.date_status)}</p>`:''}
      <p>SCIE　${esc(ref.scie_evidence||ref.scie_source||'未核实')}</p>
      ${Object.entries(schemes).map(([key,name])=>rankingRows(ref,key).map(r=>
        `<p>${name}　${esc(r.year)} · ${esc(r.category)} · ${esc(label(key,r.rank))} · ${esc(r.source)}
          ${r.jif_source?' · JIF 依据 '+esc(r.jif_source):r.jif?' · JIF '+esc(r.jif):''}</p>`
      ).join('')).join('')}
    </details>
    ${reviewInfo(ref,i)}
    ${warnings(ref.warnings)}
    ${general?'</details>':''}`}
  </article>`
}
export function candidatePanel(p) {
  const pending=p.literature.filter(r=>r.plan_id===p.selected_plan_id&&r.verified===false)
  if(!pending.length) return ''
  const complete=pending.filter(r=>r.candidate_exportable===true&&!r.eligible?.jcr&&!r.eligible?.cas)
  const button=ext=>libraryButton('candidates',ext)
  return `<div class="candidate-panel">
    <strong>待核实候选 · 独立下载</strong>
    <small>建议单独导入临时库，不属于合格参考文献。CSV 含本方案全部 ${pending.length} 条候选，不随页面筛选变化。</small>
    <div class="row wrap">${button('csv')}${complete.length?button('ris')+button('enw')+button('csl.json'):''}</div>
    <small>${complete.length?`RIS、ENW 与 CSL-JSON 仅含 ${complete.length} 条可导出的候选。`:'暂无可导出的完整候选。'}</small>
  </div>`
}
function referencePool(p,s,books,good,other) {
  const general=s.view==='library',tab=s.view==='verified'
  const {filter,recent,restored,newSources}=s.library
  const day=reviewDay(p)
  const pool=general?books.filter(r=>filter.selected?s.library.ids.has(r.id):libraryMatches(r,filter,day)):tab?good:other
  if(general&&restored) pool.sort((a,b)=>Number(restored===b.id)-Number(restored===a.id))
  else if((recent?.size||newSources?.size)&&!tab) {
    const priority=r=>recent?.has(r.id)?2:newSources?.has(r.id)?1:0
    pool.sort((a,b)=>priority(b)-priority(a))
  }
  return pool
}
// Follow the same order and source filter as the existing cards, including recent imports.
export function referenceLocation(p,s,ref) {
  const books=ordinaryRecords(p),index=p.literature.indexOf(ref)
  const view=index<0?'library':matches(ref,s)?'verified':'pending'
  const source=view!=='library'&&origin(ref).includes(s.source)?s.source:''
  const pool=referencePool(p,{...s,view},books,p.literature.filter(r=>matches(r,s)),p.literature.filter(r=>!matches(r,s)))
  const pos=(source?pool.filter(r=>origin(r).includes(source)):pool).indexOf(ref)
  if(pos<0) return null
  return {view,source,page:Math.floor(pos/referencePageSize)}
}
export function evidenceView({project:p,search:s,archive,boot,advice}) {
  const {scheme,view}=s, chosen=s.byScheme[scheme]
  const saved=!changed(p,s),count=searchPayload(p,s).ids.length
  const good=p.literature.filter(r=>matches(r,s)),other=p.literature.filter(r=>!matches(r,s))
  const general=view==='library',tab=view==='verified'
  const {filter}=s.library
  const books=ordinaryRecords(p),reader=readerAvailable(p)
  const pool=referencePool(p,s,books,good,other)
  const sources=[...new Set(pool.flatMap(origin))]
  const items=s.source?pool.filter(r=>origin(r).includes(s.source)):pool
  const perPage=referencePageSize,total=Math.ceil(items.length/perPage)
  const current=Math.max(0,Math.min(s.page||0,total-1))
  const pageLinks=total<=1?'':`<div class="ref-pages row between">
    ${btn('refPage','上一页','back','text',`data-i="${current-1}" ${current?'':'disabled'}`)}
    <small>第 ${current+1} / ${total} 页 · ${items.length} 条</small>
    ${btn('refPage','下一页','next','text',`data-i="${current+1}" ${current+1<total?'':'disabled'}`)}</div>`
  const slice=items.slice(current*perPage,(current+1)*perPage)
  const visible=slice.filter(r=>r.bibliography_exportable===true&&r.plan_id===s.planId)
  const allChecked=visible.length&&visible.every(r=>s.library.ids.has(r.id))
  const librarySaved=!libraryChanged(p,s.library)
  const files=archive?.files||[]
  return page(p,'文献与导出',btn('lookup','检索文献','search','primary')+btn('importRefs','导入题录 · 期刊引用等','upload','outline')+aiButton(boot?.assistant,advice)+btn('rankings','本地分区表','layers','outline','aria-haspopup="dialog"')+btn('package','交付资料 · Word','archive','outline compact'),`
    <div class="columns literature">
      <section class="pane">
        <div class="tabs book-tabs">
          ${btn('library',`一般文库 (${books.length})`,'',general?'active':'')}
          ${btn('verified',`近两年严格筛选 (${good.length})`,'',tab?'active':'')}
          ${btn('pending',`其他与候选 (${other.length})`,'',view==='pending'?'active':'')}
        </div>
        ${referencePanel(p,s.ids.size-count)}
        <div class="row between wrap ref-heading"><p class="dim">${esc(selected(p).title)} · ${esc(selected(p).method)}</p>
          <div class="row wrap book-add">
            ${reader?btn('methodReader','读方法段','book','outline','aria-haspopup="dialog"'):''}
            ${btn('checklistOpen','文献核对清单','book','outline','aria-haspopup="dialog"')}
            ${btn('evidenceCompareOpen','跨项目证据对照','layers','outline','aria-haspopup="dialog"')}
            ${btn('mergeOpen','跨项目合并书目','layers','outline','aria-haspopup="dialog"')}
            ${btn('citingOpen','谁引用了它','search','text','aria-haspopup="dialog"')}
            ${btn('traceOpen','追溯参考文献','book','text','aria-haspopup="dialog"')}
            ${btn('traceReview','离线比对追溯清单','layers','text','aria-haspopup="dialog"')}
            ${btn('doiOpen','按 DOI 补录','plus','text')}
            ${btn('referenceUpdates','复查文献更新','search','text','id="ru-open" aria-haspopup="dialog"')}
            ${general?btn('bookManual','手工录入','edit','text')+btn('bookReuse','复用本机书目','folder','text'):''}
          </div></div>
        ${historyPanel(p)}
        ${general?`<div class="book-tools">
          <div class="row between wrap">
            <div class="row wrap">${btn('readingOpen','题名初筛','book','outline','aria-haspopup="dialog"')}
              ${btn('filterLibrary','筛选书目','search','outline')}</div>
            ${btn('selectedBooks',filter.selected?'返回全部书目':`查看已选 (${s.library.ids.size})`,'eye','text',s.library.ids.size||filter.selected?'':'disabled')}
            ${!filter.selected&&(filter.onlyOverlap||books.some(hasOverlap))?
              btn('overlapBooks',filter.onlyOverlap?'取消日期待核筛选':'仅看日期待核','eye','text',`aria-pressed="${Boolean(filter.onlyOverlap)}"`):''}
            ${btn('pageLibrary',allChecked?'取消本页选择':'选择本页可导出项','check','text',visible.length?'':'disabled')}
          </div>
          <small>${items.length} 条 · ${filter.selected?'仅看已选书目':esc(filterTitle(filter))}</small>
          <small>本机可搜题名、作者或 DOI。「题名含汉字」可与全文语种、期刊归属、分区等条件叠加。勾选后在「交付资料」保存并下载。未核实题录仅供查阅。</small>
        </div>`:`<div class="filters">
        ${Object.entries(schemes).map(([key,title])=>`<div class="filter ${key===scheme?'current':''}">
          <label><input type="radio" name="scheme" value="${key}" ${key===scheme?'checked':''}>${title}</label>
          ${ranks[key].map(r=>`<label><input type="checkbox" name="rank" data-scheme="${key}" value="${r}" ${s.byScheme[key].includes(r)?'checked':''}>${label(key,r)}</label>`).join('')}
          <small>本地表 ${esc(p.ranking_counts?.[key]??0)} 行</small></div>`).join('')}
        </div>
        <p class="dim">两套体系分别筛选，每次按一套保存。${historyNote}${scieNote}</p>
        ${!tab?candidatePanel(p):''}
        ${sources.length>1?`<label class="row ref-source">筛选来源<select id="source-filter">
          <option value="">全部来源</option>${sources.map(id=>option(id,sourceName(id),s.source)).join('')}</select></label>`:''}
        `}
        ${pageLinks}
        ${slice.map(r=>reference(r,s,p.literature.indexOf(r),books.indexOf(r),reader)).join('')||`<div class="no-results">${icon('book',36)}
          <h3>${general?'暂无匹配书目':tab?'当前筛选下暂无已核实文献':'暂无其他候选题录'}</h3>
          <p>${general?'可调整筛选、导入题录或在线检索。':tab?'检查分区表、题录时间与收录证据，或查看待核查候选。':'可按需授权一次在线检索。'}</p>
          ${tab&&other.length?btn('pending','查看候选','eye','outline'):''}</div>`}
      ${pageLinks}
      </section>
      <aside class="pane package">
        <div class="row between wrap"><h2 tabindex="-1">交付资料</h2>${citationEntry(boot)}</div>
        ${btn('researchOpen',`<span><strong>中文研究方案 · Word</strong><small>预览可编辑文档与所选题录</small></span>${icon('right',16)}`,'file','rdoc-launch','aria-haspopup="dialog"')}
        ${general?libraryPanel(p,s.library):`<p>已选 ${count} 篇 · ${schemes[scheme]} ${chosen.map(r=>label(scheme,r)).join(' / ')}</p>
        ${btn('saveRefs',saved?'选择已保存':'保存筛选与选择','check','outline',saved?'disabled':'')}
        <div class="separator"></div>
        <h3>严格文献 · 正式文库</h3>
        <p>${count?'仅导出已保存且通过当前严格筛选的题录。':'尚未勾选符合条件的文献，资料包不含正式文库题录。'}</p>
        ${count&&saved?libraryButton('references','csl.json'):''}
        ${count&&!files.length?btn('endnote','生成 RIS 与 ENW','book','outline',saved&&librarySaved?'':'disabled'):''}
        ${files.map(f=>download(f,f.label||f.path,'file-link strict-file')).join('')}
        ${tab&&p.literature.some(r=>!r.verified)?btn('pending','转到候选独立下载','download','text'):''}
        `}
        ${!saved&&general?btn('verified','去保存严格筛选','next','text'):''}
        ${!librarySaved&&!general?btn('library','去保存一般文库','next','text'):''}
        ${btn('bibReturn','核对交付书目','book','outline','aria-haspopup="dialog"')}
        <details class="writing-guide"><summary>导入写作工具</summary>
          <small>EndNote 可导入 RIS 或 ENW。Zotero 可导入 CSL-JSON，Pandoc 可用它作参考书目。请按文件名区分 references（严格）、bibliography（普通）与 candidates（待核实）。</small>
          <small>CSL-JSON 仅交换书目信息。普通书目与待核实候选不代表严格证据，候选建议另放临时库。</small>
        </details>
        <div class="row between wrap report-tools"><h3>项目 ZIP</h3>${btn('reportCheck','核对报告 ZIP','archive','text','aria-haspopup="dialog" title="另选一份完整报告核对，不改变当前选择"')}
          ${btn('screeningReceive','核对检索与筛读','book','text','aria-haspopup="dialog" title="另选汇总或筛读 ZIP，只读核对，不写入项目"')}</div>
        <p>报告、结构、方案、图片、可用输入及记录。${p.results.some(r=>r.comparison)?'外部对照单独列示，不计入所选方案。':p.results.length?'包含已有计算或导入结果。':'当前没有计算结果。'}${p.geometry_views?.length?` 另含 ${p.geometry_views.length} 次构型出图及其坐标、脚本和来源记录。`:''}</p>
        ${p.curated?.some(r=>s.library.ids.has(r.id)&&r.curation?.basis)?
          '<small>已选书目含人工记录。ZIP 与报告将保留核对依据和对照字段，请核查内容后再分享。</small>':''}
        ${btn('export','导出 ZIP','archive','primary',saved&&librarySaved?'':'disabled')}
        ${saved&&librarySaved?'':'<small>请先保存两套文献选择的更改。</small>'}
        ${archive?download(archive,'重新下载 ZIP')+cslArchive(archive,p):''}
      </aside>
    </div>`)
}
export const csvHeader='journal,issn,year,category,rank,source'
