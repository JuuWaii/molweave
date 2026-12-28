// All references and project names are inert text, even a resolvable DOI.
import { btn, esc, icon, option } from './ui.js'
import { languages, types } from './library.js'

export const fields={
  title:'题名',authors:'作者（原顺序）',author_details:'姓名结构',journal:'刊名或出版源',
  year:'年',date:'出版时间',volume:'卷',issue:'期',pages:'页码',article_number:'文章号',
  language:'语种',issn:'ISSN',doi:'DOI',document_type:'文献类型'
}
export const joinAuthors=names=>names.join('、')
const plain=(value,dict)=>Object.hasOwn(dict,value)?dict[value]:value
const field=(record,key)=>{
  const value=record[key]
  if(key==='authors') return value.map(esc).join('<br>')
  if(key==='author_details'&&value) {
    // The service retains existing CSL name parts; never split or infer names here.
    try {
      const authors=JSON.parse(value)
      if(Array.isArray(authors)&&authors.length&&authors.every(a=>a&&Object.keys(a).length&&
        Object.keys(a).every(k=>['整名','姓','名'].includes(k)&&typeof a[k]==='string')))
        return authors.map(a=>['整名','姓','名'].filter(k=>Object.hasOwn(a,k))
          .map(k=>k+' '+esc(a[k])).join(' · ')).join('<br>')
    } catch {}
  }
  if(key==='language') return esc(plain(value,languages))
  if(key==='document_type') return esc(plain(value,types))
  if(key==='date'&&value) return esc(value)+({4:' · 仅年',7:' · 到月',10:' · 到日'}[value.length]||'')
  return esc(value)
}
const attrs=(id,more='')=>`data-group="${id}" ${more}`
const time=s=>Number.isFinite(Date.parse(s))?new Date(s).toLocaleString('zh-CN'):'时间未记录'
const status={all:'所有组',conflicts:'同 DOI 多版本',pending:'多版本尚待取舍',similar:'相似待核',folded:'有相同记录折叠',
  missing:'无 DOI',kept:'已保留',excluded:'未保留'}
const pageSize=10
const pageLinks=(page,count)=>{
  const n=Math.ceil(count/pageSize)
  if(n<2) return ''
  return `<div class="row wrap ml-pages">
    ${btn('mergePrev','上页','back','text',page?'':'disabled')}
    <span>第 ${page+1} / ${n} 页</span>
    ${btn('mergeNext','下页','next','text',page<n-1?'':'disabled')}
  </div>`
}
const slice=(list,page)=>list.slice(page*pageSize,(page+1)*pageSize)
export function step(n) {
  return '<ol class="ml-steps">'+['选项目','对照题录','核对下载'].map((s,i)=>
    `<li ${i===n?'aria-current="step"':''}><span>${i+1}</span>${s}</li>`).join('')+'</ol>'
}
const badge=i=>`<span class="ml-badge">P${i}</span>`
const short=p=>`<code>#${esc(p.short)}</code>`
const method=p=>esc([p.method||p.selected_plan_id,p.basis].filter(Boolean).join(' / ')||'未选择方案')
export function picker(c) {
  return `${step(0)}
    <p>选择 <b>2–8 个本机项目</b>，含当前项目。点预览后只读各项目当前方案<b>已保存勾选</b>的普通书目，合计最多 2,000 条。</p>
    ${c.dirty?'<p class="ml-note">本页有未保存的书目勾选或校补草稿。本次沿用已保存的选择，关闭后可继续编辑。</p>':''}
    <div class="ml-pinned">
      <div>${badge(1)} <strong>${esc(c.p.name)}</strong> ${short(c.items[0])}</div>
      <small>当前项目 · ${method(c.items[0])} · 已保存 ${c.p.selected_bibliography_ids?.length||0} 条</small>
    </div>
    ${c.v?'<small class="ml-note">重新预览会重置原来选择的题录。返回原预览可保留上次勾选。</small>':''}
    <div id="ml-tags" class="row wrap"></div>
    ${c.items.length>1?`<label>添加其他项目<input type="search" id="ml-project-search" autocomplete="off" maxlength="160" placeholder="按名称、短号、方案或方法查找"></label>
    <div id="ml-options"></div>`:`<p class="ml-note">还没有其他本机项目。在另一个项目中选择方案，进入「一般文库」勾选并保存书目，再来合并。</p>`}
    <details class="ml-help"><summary>合并示例与范围</summary>
      <p>假设两份水二聚体书目都选了同一 DOI。一份只记年份，另一份写到月。预览时可对照字段，保留其中一整条或都不选。</p>
      <p>包括已保存的人工校补、新建和复用书目。不会另加严格文献、未勾选候选或核对说明，不改变原项目，不联网。</p>
    </details>`
}
export function tags(c) {
  return [...c.picks].map((i,n)=>btn('mergeRemove',badge(n+2)+' '+esc(c.items[i].name)+' '+short(c.items[i])+icon('close',14),'','ml-tag',
    `data-i="${i}" aria-label="移除 P${n+2} ${esc(c.items[i].name)} #${c.items[i].short}"`)).join('')
}
export function projectChoices(c,list) {
  const atLimit=c.picks.size>=7
  return `<div class="ml-meta row between wrap"><small role="status">找到 ${list.length} 个其他项目${atLimit?' · 已达 8 个项目上限':''}</small>
      ${pageLinks(c.page,list.length)}</div>
    ${list.length?`<div class="ml-projects">${slice(list,c.page).map(p=>`
      <label class="ml-project"><input type="checkbox" data-ml-project="${p.idx}" ${c.picks.has(p.idx)?'checked':atLimit?'disabled':''}>
        <span><strong>${esc(p.name)}</strong> ${short(p)}<small>${method(p)} · ${esc(time(p.updated_at))}</small></span>
      </label>`).join('')}</div>`:'<p>没有匹配项。可缩短名称或改查方案编号。</p>'}`
}

export function sourceList(list) {
  return `<details class="ml-help" open><summary>本次选择的来源</summary>
    ${list.map((p,i)=>`<small>${badge(i+1)} ${esc(p.name)} ${short(p)} · ${method(p)}</small>`).join('')}
  </details>`
}
function sources(v) {
  const {input,groups,folded,conflicts,similar}=v.counts
  return `<div class="ml-overview">
    <div class="row wrap between">
      <h3>${input} 条原书目 <span aria-hidden="true">→</span> ${groups} 组</h3>
      ${btn('mergeProjects','调整项目','back','text')}
    </div>
    <p>${v.projects.length} 个项目 · 折叠 ${folded} 条完全重复项 · ${conflicts?btn('mergeConflicts','核对同 DOI 多版本 '+conflicts+' 组','','text'):'同 DOI 多版本 0 组'} · 相似待核 ${similar} 组</p>
    <details ${v.projects.some(p=>p.reason)?'open':''}>
      <summary>来源与原条数${v.projects.some(p=>p.reason)?' · 含未参与项目':''}</summary>
      <ol>${v.projects.map(p=>`<li>${badge(p.index)} <b>${esc(p.name)}</b> <code>#${esc(p.id.slice(0,8))}</code> · ${p.count} 条
        <small>${esc(p.reason||p.plan_id||'未选方案')} · ${esc(time(p.updated_at))}</small></li>`).join('')}</ol>
      <small>原位置指各项目已保存的普通书目顺序。相同版本折叠后保留全部对应位置。同题或缺 DOI 只能作为核对线索，统计项可重叠。</small>
    </details></div>`
}
export const originTags=o=>[o.kind,...o.sources].filter(Boolean)
export function controls(c) {
  const v=c.v,filter=c.filter
  const channels=new Set(v.groups.flatMap(g=>g.variants.flatMap(r=>r.origins.flatMap(originTags))))
  return `${step(1)}${sources(v)}
    ${v.groups.length?`<div class="ml-filters">
      <input type="search" id="ml-query" maxlength="160" autocomplete="off" aria-label="检索全部版本的题名、作者、刊名、年份、DOI" placeholder="题名、作者、刊名、年份、DOI" value="${esc(filter.q)}">
      <select id="ml-project" aria-label="来源项目">${option('','全部项目',filter.project)}
        ${v.projects.map(p=>option(String(p.index),'P'+p.index+' · '+p.name,filter.project)).join('')}</select>
      <select id="ml-source" aria-label="题录来源">${option('','全部来源',filter.source)}
        ${[...channels].map(x=>option(x,x,filter.source)).join('')}</select>
      <select id="ml-status" aria-label="分组状态">${Object.entries(status).map(([k,x])=>option(k,x,filter.status)).join('')}</select>
      ${btn('mergeReset','重置','','text')}
    </div>
    <small>匹配组内的所有版本都可对照。默认保留单版本组，多版本请手选一条或排除。调整项目并重新预览会重置勾选。</small>
    <div id="ml-list"></div>`:
    '<p>所选项目没有可合并的普通书目。请在一般文库勾选可导出的题录并保存，或调整来源项目。</p>'}`
}

function location(o,v) {
  return `<span class="ml-origin">${badge(o.project)} ${esc(v.projects[o.project-1].name)} · 第 ${o.position} 条 · ${[...new Set(originTags(o))].map(esc).join(' / ')}</span>`
}
function provenance(r,v) {
  const seen=r.origins
  return seen.length===1?location(seen[0],v):
    `<details class="ml-more"><summary>${seen.length} 个原位置 · ${[...new Set(seen.map(o=>'P'+o.project))].join('、')}</summary>
      ${seen.map(o=>location(o,v)).join('')}</details>`
}
const summary=r=>`<b>${esc(r.title)}</b>
  <small>${esc([joinAuthors(r.authors),r.journal,r.date||r.year].filter(Boolean).join(' · '))}</small>`
function metadata(record,diff=[]) {
  const parts=Object.entries(fields).filter(([key])=>diff.includes(key)||record[key]?.length)
  const out=changed=>parts.filter(([k])=>diff.includes(k)===changed).map(([k,title])=>
    `<div><dt>${title}</dt><dd>${field(record,k)||'未提供'}</dd></div>`).join('')
  return `${diff.length?`<dl class="ml-fields ml-diff">${out(true)}</dl>`:''}
    <details class="ml-more"><summary>${diff.length?'其余字段':'完整题录'}</summary><dl class="ml-fields">${out(false)}</dl></details>`
}
function choice(g,r,v,checked) {
  return `<section class="ml-variant ${checked?'ml-in':''}">
    <label><input type="radio" name="ml-variant-${g.id}" data-ml-choose="${g.id}" value="${r.id}" ${checked?'checked':''}>
      <b>保留版本 ${r.id}</b></label>
    ${provenance(r,v)}
    ${g.differences.includes('title')?'':`<strong>${esc(r.record.title)}</strong>`}
    ${metadata(r.record,g.differences)}
  </section>`
}
function references(g) {
  if(!g.similar.length) return ''
  return `<div class="ml-similar">相似待核 · 另有 ${g.similar_count} 组${g.similar_count>g.similar.length?'（列出前 12 组）':''} · 不自动合并
    ${g.similar.map(id=>btn('mergeSimilar','第 '+id+' 组','','text',attrs(id))).join(' ')}
  </div>`
}
function row(c,g) {
  const single=g.variants.length===1,r=g.variants[0],selected=c.kept.get(g.id)
  const doi=g.doi?'DOI '+esc(g.doi):'无 DOI'
  return `<article class="ml-row" data-ml-group="${g.id}" tabindex="-1">
    <div class="row between wrap ml-meta">
      <span>第 ${g.id} 组 · ${doi}</span>
      ${single?'':`<strong class="ml-conflict">${selected?'已选版本 '+selected:selected===0?'已排除':'同 DOI · 待取舍'}</strong>`}
    </div>
    ${single?`<label class="ml-keep"><input type="checkbox" data-ml-keep="${g.id}" ${selected?'checked':''}>
       <span>${summary(r.record)}</span></label>
      <div class="ml-reference">${provenance(r,c.v)}${metadata(r.record)}</div>`:
      `<details class="ml-alternatives" ${c.open.has(g.id)?'open':''}>
        <summary><span>${g.variants.length} 个版本 · ${g.differences.map(k=>fields[k]).join('、')}有差异
        <small>${esc([...new Set(g.variants.map(x=>x.record.title))].slice(0,2).join(' / '))}</small></span></summary>
        <label class="ml-none"><input type="radio" name="ml-variant-${g.id}" data-ml-choose="${g.id}" value="0" ${selected===0?'checked':''}>本组不导出</label>
        <div class="ml-versions">${g.variants.map(x=>choice(g,x,c.v,x.id===selected)).join('')}</div>
      </details>`}
    ${references(g)}
  </article>`
}
export function results(c,list) {
  const single=list.filter(g=>g.variants.length===1).length
  return `<div class="row between wrap ml-meta">
    <span role="status">匹配 ${list.length} / ${c.v.groups.length} 组</span>
    ${pageLinks(c.page,list.length)}
    ${c.related?btn('mergeBack','回到原筛选','back','text'):''}
  </div>
  ${list.length?`<div class="row wrap ml-bulk">
      <span>筛选内全部页 · ${single} 个单版本组</span>
      ${['All','Invert','None'].map((a,i)=>btn('merge'+a,['全选','反选','全不选'][i],'','text',single?'':'disabled')).join('')}
    </div>
    ${slice(list,c.page).map(g=>row(c,g)).join('')}${pageLinks(c.page,list.length)}`:'<p>未找到匹配组。请调整筛选，或重置后再查。</p>'}`
}
export function review(c,list) {
  const skipped=c.v.groups.filter(g=>g.variants.length>1&&!c.kept.has(g.id)).length
  return `${step(2)}
    <div class="ml-overview">
      <h3 id="ml-download-title" tabindex="-1">将下载 ${list.length} 条普通书目</h3>
      <p>下载全部已勾选题录，按原分组顺序。${c.outside?'包含筛选外 '+c.outside+' 条。':''}未选 ${c.v.groups.length-list.length} 组${skipped?'，其中 '+skipped+' 组多版本尚未取舍':''}。</p>
      <small>ZIP 仅含所选题录、匿名项目序号与原位置、复核页及软件署名。请先检查题录字段本身是否适合分享。项目名仅在本机显示。</small>
    </div>
    <p>解压后，在 EndNote 中选择 RIS 或 ENW 其中一种导入。CSL-JSON 供 Zotero、Pandoc 等使用。三份顺序一致，均不证明分区、方法适用性或文献质量。</p>
    <div class="row between wrap"><h3>下载顺序</h3>${pageLinks(c.page,list.length)}</div>
    ${slice(list,c.page).map((g,i)=>{
      const r=g.variants.find(x=>x.id===c.kept.get(g.id))
      return `<article class="ml-row">
        <div class="ml-meta">${c.page*pageSize+i+1} · 第 ${g.id} 组 · 版本 ${r.id} · ${g.doi?'DOI '+esc(g.doi):'无 DOI'}</div>
        ${summary(r.record)}${provenance(r,c.v)}${metadata(r.record)}
      </article>`
    }).join('')}${pageLinks(c.page,list.length)}`
}
export {pageSize}
