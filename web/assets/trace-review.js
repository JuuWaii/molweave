// Read-only views of the local trace files. Keep display state separate from
// the immutable source records. Use source + original number for every hint.
import { btn, esc, option, warnings } from './ui.js'

const letter=i=>'ABCD'[i]
const missing={missing:'无 DOI',invalid:'条目或 DOI 异常',self:'指回本篇'}
const noList={empty:'空列表',unavailable:'未提供列表',invalid:'列表异常'}

export function reviewPicker(hasReview,fromEditor) {
  return `<div class="stack">
    <div><h3>找出多篇论文共同引用的文献</h3>
      <p>选择 1–4 篇不同论文的追溯清单。单篇可恢复原编号、提示和勾选，多篇按相同 DOI 比对。</p></div>
    <div class="review-picker">
      <div class="row between wrap">
        ${btn('traceChoose','选择清单 JSON','folder','primary','aria-describedby="trace-file-help"')}
        ${btn('traceDemo','试用离线示例','layers','text')}
      </div>
      <input type="file" id="trace-files" aria-label="追溯清单" accept=".json,application/json" multiple hidden autocomplete="off">
      <small id="trace-file-help">请一次选齐。支持机理谱 0.21.0、0.22.0、0.23.0、0.24.0、0.25.0、0.26.0、0.27.0、0.28.0、0.29.0、0.30.0、0.31.0、0.32.0、0.33.0、0.34.0 和 0.35.0 的单篇追溯清单，每份最多 2 MiB、1,000 条，合计最多 8 MiB。</small>
      <div id="trace-read" role="status"></div>
    </div>
    <small>文件只在当前浏览器中读取，不上传、不写入项目。关闭或换清单后不会保留。${hasReview?'成功打开新清单将替换当前列表。':''}</small>
    ${hasReview?btn('traceKeep','返回当前列表','back','text'):
      `<small>${fromEditor?btn('traceReturn','返回单篇追溯','back','text'):'清单从哪里来？'}  在「追溯参考文献」查询一篇论文后，点「下载清单 JSON」。交叉核对结果不能作为原清单导入。</small>`}
  </div>`
}

export function prepareReview(view) {
  const {sources,original}=view,multi=sources.length>1
  const scopes=new Map(),allowed=new Set()
  function add(key,label,rows) { scopes.set(key,{label,rows}) }
  const groups=view.rows.map(({doi,hits})=>{
    allowed.add(doi)
    return {doi,hits,parents:new Set(hits.map(h=>h.source))}
  })
  const papers=sources.map((s,source)=>s.references.map(({index,doi,status})=>({
    doi,hits:[{source,index}],status
  })))
  add('all','全部可查 DOI',groups)
  if(multi) {
    add('common','共同列出 · 至少两篇',groups.filter(r=>r.parents.size>=2))
    if(sources.length>2) add('every','每篇均列出',groups.filter(r=>r.parents.size===sources.length))
    add('single','仅一篇列出',groups.filter(r=>r.parents.size===1))
    sources.forEach((_,i)=>add('only-'+i,'仅 '+letter(i)+' 列出',
      scopes.get('single').rows.filter(r=>r.parents.has(i))))
  }
  add('original','原选 DOI',groups.filter(r=>original.includes(r.doi)))
  papers.forEach((rows,i)=>add('paper-'+i,letter(i)+' 原序 · 含缺项',rows))
  add('excluded','无 DOI 或异常',papers.flat().filter(r=>['missing','invalid'].includes(r.status)))
  const n=sources.reduce((sum,s)=>sum+s.selected.length,0)
  return {view,scopes,allowed,overlap:n-original.length,
    initial:original.length>8?'original':multi?'all':'paper-0'}
}

const ref=(v,h)=>v.sources[h.source].references[h.index-1]
const matches=(v,h,needle)=>{
  const r=ref(v,h)
  return [r.title,r.year,r.journal,r.doi].some(t=>t.toLowerCase().includes(needle))
}
export function reviewRows({review,scope,keyword,chosen,ids}) {
  const rows=review.scopes.get(chosen?'all':scope)?.rows||[]
  if(chosen) return rows.filter(r=>ids.has(r.doi))
  const needle=keyword.trim().toLowerCase()
  return needle?rows.filter(r=>r.hits.some(h=>matches(review.view,h,needle))):rows
}

function sourceHTML(s,i) {
  const n=s.counts,reported=s.declared??'未知'
  const partial=s.list_status!=='provided'?noList[s.list_status]:
    s.truncated?`截断 ${s.truncated} 条`:s.declared!==null&&s.declared!==s.provided?'声明与列表条数不同':''
  const when=s.queried_at.replace('T',' ').replace(/(?:\+00:00|Z)$/,' UTC')
  return `<details class="review-source">
    <summary>
      <span class="badge">${letter(i)}</span>
      <span class="review-parent"><b>${esc(s.doi)}</b>
        <small>${esc(when)}<span> · v${esc(s.software.version)}</span></small></span>
      <span class="review-tally">
        <span class="review-version">v${esc(s.software.version)}</span>
        ${partial?`<span class="trace-tag">${partial}</span>`:''}
        ${s.references.length?`<span>可查 ${n.unique} · 原选 ${s.selected.length}</span>`:''}</span>
    </summary>
    <div class="trace-counts"><span>上游声明 ${reported}</span><span>实际列出 ${noList[s.list_status]||s.provided}</span>
      <span>已处理 ${s.references.length}</span><span>无 DOI ${n.missing}</span><span>异常 ${n.invalid}</span>
      <span>重复 ${n.duplicate}</span><span>指回本篇 ${n.self}</span></div>
  </details>`
}

export function reviewHTML({review,keyword,scope}) {
  const {view,scopes,overlap}=review,{sources,original,example}=view
  const multi=sources.length>1,n=original.length,has=view.rows.length>0
  const metrics=multi?[['all','去重可查'],['common',sources.length===2?'共同列出':'至少两篇'],['single','仅一篇']]:
    [['paper-0','原序条目'],['all','去重可查'],['excluded','无 DOI 或异常']]
  const filter=(key,label)=>btn('traceScope',`${label}<b>${scopes.get(key).rows.length}</b>`,'','',
    `data-scope="${key}" aria-pressed="${scope===key}"`)
  return `<section class="trace-summary review-summary" tabindex="-1">
    <div class="row between wrap">
      <strong>${example?'合成示例 · 不可引用或补录':`本机清单 · ${sources.length} 篇`}</strong>
      ${btn('traceReplace','另选清单','folder','text')}
    </div>
    ${n>8?warnings([`原选 ${n} 个不同 DOI，超过 8 项，未自动勾选。请在「原选 DOI」中按需重选。`]):''}
    <small>父论文 DOI · 清单记录的 Crossref 查询时间，展开查看详情</small>
    ${sources.map(sourceHTML).join('')}
    <div class="review-metrics" role="group" aria-label="按清单范围筛选">
      ${metrics.map(([key,label])=>filter(key,label)).join('')}
      ${filter('original','原选 DOI')}
    </div>
    ${overlap?`<small>原选 ${n+overlap} 项，合并 ${overlap} 次重合后共 ${n} 个 DOI。</small>`:''}
    <small>${multi?'相同 DOI 在每篇只计一次。未见交集不能排除共同来源。':'仅首次列出的其他 DOI 可选。'}列表可能未开放、节选或缺 DOI。${has?'':'不能据此判断论文没有参考文献。'}</small>
    <small>仅核对文件内部一致性，无法证实来源、作者、方法支持、影响力或 JCR JIF 与中科院分区。</small>
  </section>
  <div class="trace-search">
    <label>本机查找<input id="trace-filter" type="search" value="${esc(keyword)}" maxlength="320" placeholder="题名、刊名、年份或 DOI" autocomplete="off" spellcheck="false"></label>
    <label>查看范围<select id="trace-scope">${Array.from(scopes,([key,x])=>
      option(key,`${x.label}（${x.rows.length}）`,scope)).join('')}</select></label>
  </div>
  <div id="trace-pages" class="row between wrap"></div>
  <ol id="trace-list" aria-label="追溯清单条目"></ol>
  <div class="trace-actions">
    ${has?`<div class="row wrap">
      <b id="trace-count" role="status"></b>
      ${btn('traceChosen','只看已选','','text','aria-pressed="false"')}
      ${btn('traceClear','清空','','text')}
    </div>`:''}
    <div class="row wrap">
      ${btn('traceDownload','下载核对 JSON','download','outline')}
      ${has?btn('traceTransfer','带入 DOI 补录','plus','primary','disabled'):''}
    </div>
    <small>下载含全部 DOI 路径、原编号、时间、统计、文件摘要、原选与本次选择，不含题名、刊名或文件名。${example?'示例仅供练习。':has?'补录须另行确认。':''}</small>
  </div>`
}

function hitHTML(view,h) {
  const r=ref(view,h),s=view.sources[h.source]
  const selected=s.selected.some(x=>x.index===h.index)
  const note=r.status==='duplicate'?`与 #${r.duplicate_of} 重复`:missing[r.status]
  const meta=[r.year,r.journal].filter(Boolean).map(esc).join(' · ')
  return `<span class="review-hit">
    <span class="review-pos">${letter(h.source)} #${h.index}</span>
    <span>${selected?'<span class="badge">原选</span> ':''}${note?`<span class="trace-tag">${note}</span> `:''}
      ${r.title?`<bdi>${esc(r.title)}</bdi>`:''}${meta?`<small><bdi>${meta}</bdi></small>`:''}</span>
  </span>`
}

export function reviewRowHTML(r,c) {
  const {view}=c.review,selectable=!r.status||r.status==='unique'
  const checked=selectable&&c.ids.has(r.doi),tag=selectable?'label':'div'
  // Keep the first occurrence in every parent visible. Retain every original
  // number, even if one parent lists a single DOI hundreds of times.
  const main=[],extra=[]
  for(const h of r.hits) {
    const fold=!r.status&&ref(view,h).status==='duplicate'&&r.hits.length>6
    if(fold) extra.push(h)
    else main.push(h)
  }
  const needle=!c.chosen&&c.keyword.trim().toLowerCase()
  const reveal=needle&&!main.some(h=>matches(view,h,needle))
  const paths=hits=>hits.map(h=>hitHTML(view,h)).join('')
  return `<li><${tag} class="trace-row review-row">
    ${selectable?`<input type="checkbox" data-review-doi="${esc(r.doi)}" autocomplete="off" ${checked?'checked':''}>`:''}
    <span class="trace-item">
      ${r.doi?`<span class="review-code"><span class="trace-code">${esc(r.doi)}</span>
        ${r.parents&&view.sources.length>1?`<small>${r.parents.size} 篇列出</small>`:''}</span>`:''}
      ${paths(main)}
    </span>
  </${tag}>${extra.length?`<details class="review-repeat" ${reveal?'open':''}>
    <summary>另有 ${extra.length} 个重复编号</summary>${paths(extra)}</details>`:''}</li>`
}
