// Group identity, evidence and eligibility are defined by the server.
// All searches here use the comparison snapshot only.
import { esc, icon, option } from './ui.js'
import { checklistDetail, coverage, filterName } from './checklist.js'

export const pageSize=10
const metrics={groups:'全部',shared:'多项目共有',all:'全部共有',partial:'部分合格',invalid:'已选失效',conflicts:'题录差异',no_doi:'无 DOI'}
const kinds={saved:'符合保存条件',selected:'已勾选严格文献',missing:'方法未核实',ordinary:'仅普通书目',user:'用户核对',
  method_basis:'方法与基组',method:'方法步骤',sampling:'构象预筛',analysis:'分析步骤',candidate:'仅供参照'}
const normalize=s=>s.normalize('NFKC').toLowerCase()
const rank=r=>r.selected?r.eligible.saved?'已选有效':'已选失效':r.eligible.saved?'符合 · 未选':r.ordinary_only?'仅普通':'不符合'
const tone=r=>r.eligible.saved?'ok':r.selected?'warn':'neutral'
const extent=r=>r.ordinary_only?'仅普通书目':r.evidence_type==='user'?'用户核对':coverage[r.coverage]||
  (r.method_verified?'已核对步骤':'方法待核')
const badge=n=>`<b class="em-badge">P${n}</b>`
const warn=s=>`<span class="em-warn">${esc(s)}</span>`
const id=p=>`<code>#${esc(p.short)}</code>`
const method=p=>esc([p.method,p.basis].filter(Boolean).join(' / ')||p.selected_plan_id||'未选方案')
const field=(id,label,vals)=>`<label>${label}<select id="em-${id}">${Object.entries(vals).map(([k,v])=>option(k,v)).join('')}</select></label>`
export const command=(action,label,css='outline',attrs='')=>`<button type="button" class="${css}" data-em="${action}" ${attrs}>${label}</button>`
export const back=(action,label)=>command(action,icon('back',16)+label,'text')
export const terms=q=>normalize(q.trim()).split(/\s+/).filter(Boolean)
export const projectText=p=>normalize([p.name,'#'+p.id,p.selected_plan_id,p.method,p.basis].join(' '))
export const emptyFilter=()=>({query:'',metric:'groups',project:'',issue:'',kind:''})

export function groupInfo(g,n) {
  const byProject=Array.from({length:n},()=>[])
  for(const r of g.records) byProject[r.project-1].push(r)
  const present=byProject.filter(rows=>rows.length)
  const qualified=present.filter(rows=>rows.some(r=>r.eligible.saved)).length
  const matches={groups:true,shared:present.length>1,all:present.length===n,partial:qualified>0&&qualified<present.length,
    conflicts:g.differences.length>0,invalid:g.records.some(r=>r.selected&&!r.eligible.saved),no_doi:!g.doi}
  const search=g.records.map(r=>normalize([r.title,g.doi,r.journal,r.cited_method,r.cited_basis,r.locator].join(' ')))
  return {g,byProject,matches,search}
}

function kindMatch(r,k) {
  if(!k) return true
  if(k==='saved') return r.eligible.saved
  if(k==='selected') return r.selected
  if(k==='missing') return !r.method_verified&&!r.ordinary_only
  if(k==='user') return r.evidence_type==='user'
  if(k==='ordinary') return r.ordinary_only
  return !r.ordinary_only&&r.coverage===k
}

export function matchRows(groups,f) {
  const keys=terms(f.query)
  // Do not join a text match in P1 to evidence in P2.
  return groups.filter(({g,matches,search})=>matches[f.metric]&&g.records.some((r,i)=>
    (!f.project||'P'+r.project===f.project)&&kindMatch(r,f.kind)&&
    (!f.issue||r.issues.some(x=>x.code===f.issue))&&keys.every(t=>search[i].includes(t))))
}

export function paginate(list,page,mode='page') {
  const pages=Math.ceil(list.length/pageSize)
  if(pages<=1) return ''
  const number=i=>command(mode,String(i+1),'text',`data-index="${i}" aria-label="第 ${i+1} 页" ${page===i?'aria-current="page"':''}`)
  return `<div class="em-pager" role="group" aria-label="换页">
    ${command(mode,'上一页','text',`data-index="${page-1}" ${page===0?'disabled':''}`)}
    <span>${page+1} / ${pages}</span>
    ${command(mode,'下一页','text',`data-index="${page+1}" ${page===pages-1?'disabled':''}`)}
    ${pages>3?`<span class="em-ends">${number(0)} ${number(pages-1)}</span>`:''}</div>`
}
const slice=(items,page)=>items.slice(page*pageSize,(page+1)*pageSize)

export function picker(c) {
  const empty=!c.items.slice(1).some(p=>p.selected_plan_id)
  return `<div class="em-picker"><h3>要比较哪几个方案？</h3>
    <p>按顺序选 2–6 个本机项目。只读当前方案的已保存题录、核对依据与分区条件，含待核和未勾选条目。无需先计算。</p>
    ${c.dirty?warn('本页有未保存的选择或草稿，对照只使用上次保存的条件和勾选。'):''}
    <div id="em-picked"></div>
    <details class="em-explain" ${empty?'open':''}>
      <summary>${empty?'还需要一个选好方案的项目':'怎样比较同一体系的不同方案？'}</summary>
      <p>先关闭此窗口。回到「方案对比」，选另一条路线，点选择按钮后用「在新项目尝试」。核对原输入，另建项目并选定方案，再打开对照。</p>
      <p>直接在原项目更换方案可能清除已有记录。也可从历史项目打开尚未选定方案的项目，先完成选择。</p>
    </details>
    ${c.items.length>1?`<label for="em-project-search">添加项目</label>
      <input type="search" id="em-project-search" placeholder="名称、短号、方法或基组" maxlength="140" autocomplete="off" spellcheck="false">
      <div id="em-options"></div>`:''}
    <small>按点击顺序编号。项目名和短号只在本机显示。超过 3,000 条清单记录或体积上限时请分批。</small></div>`
}

export function picks(c) {
  return c.chosen.map((p,i)=>`<div class="em-choice">${badge(i+1)}
    <div><strong>${esc(p.name)}</strong> ${id(p)}<small>${method(p)}</small></div>
    ${!i?'<small>当前项目</small>':command('remove',icon('close',16),'square',`data-index="${i}" aria-label="取消选择 P${i+1}"`)}</div>`).join('')
}
export function options(c,list) {
  return `<div class="em-line"><small role="status">${list.length?'找到 '+list.length+' 个项目':'没有找到项目，请换个关键词'}</small>
    ${paginate(list,c.pickerPage,'pickPage')}</div>
    ${slice(list,c.pickerPage).map(p=>{
      const n=c.chosen.indexOf(p),unavailable=!p.selected_plan_id
      const date=new Date(p.updated_at)
      return `<label class="em-project"><input type="checkbox" data-em-project="${p.idx}" ${n>0?'checked':unavailable||c.chosen.length===6?'disabled':''}>
        <span><strong>${esc(p.name)}</strong> ${id(p)}
          <small>${method(p)}${unavailable?' · 先在原项目选择方案':''}</small></span>
        ${n>0?badge(n+1):`<small>${Number.isFinite(+date)?esc(date.toLocaleString('zh-CN',{hour12:false})):''}</small>`}
        </label>`
    }).join('')}`
}

function plans(c) {
  return `<div class="em-plans">${c.v.projects.map(({index:n,plan:p,summary:s,saved_filter:f})=>{
    const item=c.chosen[n-1]
    return `<div>${badge(n)}<div><strong>${esc(item.name)}</strong> ${id(item)}
      <p>${esc(p.title)} · ${method(p)}</p>
      <small>${esc(p.summary||'适用边界请回原方案核对。')}</small>
      <p>${esc(filterName(f))} · 清单 ${s.total} 条，符合 ${s.saved} 条 · 严格勾选 ${s.selected} 条，其中有效 ${s.selected_valid} 条</p></div></div>`
  }).join('')}</div>`
}

export function overview(c) {
  const {counts:n,notes,projects,as_of,window_start}=c.v
  const issues=new Map()
  for(const g of c.v.groups) for(const r of g.records) for(const i of r.issues) issues.set(i.code,i.label)
  return `<div class="em-line"><h3 id="em-heading" tabindex="-1">${projects.length} 个项目 · ${n.records} 条记录</h3>
    <small>检查日 ${esc(as_of)} · 严格时间窗 ${esc(window_start)} 至 ${esc(as_of)}</small></div>
    <details class="em-explain" ${n.groups?'':'open'}><summary>项目顺序、适用边界与统计口径</summary>
      ${plans(c)}${notes.map(t=>`<p>${esc(t)}</p>`).join('')}
      <p>严格 RIS / ENW 在各项目「交付资料」中下载。只想合并普通书目时，请用「跨项目合并书目」。</p>
    </details>
    ${c.dirty?warn('本页草稿与未保存的选择未纳入。'):''}
    ${n.groups?`<div class="em-metrics" role="group" aria-label="按组查看">
      ${Object.entries(metrics).map(([k,t])=>command('metric',`${t} <b>${n[k]}</b>`,'',`data-metric="${k}"`)).join('')}</div>
      <p class="em-guide">按规范 DOI 并排，组数可重叠。“部分合格”只比较有记录的项目，未列不作判定。JCR 和中科院分别核对前两档及方法、时间、SCIE 等条件。点题名看具体学科和分区。</p>
      <div class="em-filters">
        <label>查找条目<input id="em-query" type="search" autocomplete="off" maxlength="160" spellcheck="false" placeholder="题名、DOI、方法、原文编号"></label>
        ${field('project','项目',{'':'全部项目',...Object.fromEntries(projects.map(p=>['P'+p.index,'P'+p.index+' · '+p.plan.method]))})}
        ${field('kind','覆盖或状态',{'':'不限覆盖',...kinds})}
        ${field('issue','待补项',{'':'全部待补项',...Object.fromEntries(issues)})}
      </div>
      <div class="em-line"><div class="row wrap"><strong id="em-count" tabindex="-1" role="status"></strong>
        ${command('reset','清除筛选','text')}</div><div id="em-pages"></div></div>
      <div id="em-grid"></div>`:`<p class="em-empty">这些方案当前都没有题录。请先在原项目检索文献或导入题录，再打开对照。</p>`}`
}

const part=(r,k)=>r.eligible[k]?'符合':'不符'
const line=(r,k)=>`<span class="em-${r.eligible[k]?'ok':'neutral'}">${k==='jcr'?'JCR':'中科院'} 严格${part(r,k)}</span>`
const head=p=>`${badge(p.index)} <b>${esc(p.plan.method||p.plan.title)}</b>
  <small>${esc(p.plan.title)}</small>`
const note=g=>g.differences.length?warn('差异 · '+g.differences.join('、')):''
const doi=g=>esc(g.doi||'无规范 DOI · 单列')

function cell(rows) {
  if(!rows.length) return '<small class="em-none">未列</small>'
  if(rows.length>1) {
    const n=rows.filter(r=>r.eligible.saved).length,invalid=rows.filter(r=>r.selected&&!r.eligible.saved).length
    return `<b>${rows.length} 条 · ${n} 符合</b><small>${invalid?warn(invalid+' 已选失效'):'请逐条核对'}</small>`
  }
  const r=rows[0]
  return `<b class="em-${tone(r)}">${rank(r)}</b>
    <small>${esc(extent(r))}</small>${r.ordinary_only?'':`<small class="em-codes">${line(r,'jcr')}　${line(r,'cas')}</small>`}`
}
export function grid(c) {
  const {projects}=c.v
  if(!c.visible.length) return `<p class="em-empty">没有匹配的记录。组合条件要在同一条记录中满足，试试清除筛选。</p>`
  return `<table class="em-table ${projects.length>4?'em-many':''}" aria-label="按各项目已保存的严格条件对照">
    <thead><tr><th scope="col">题名与 DOI<small>点题名查看原文定位和缺项</small></th>
      ${projects.map(p=>`<th scope="col">${head(p)}<small>${esc(p.plan.basis||'未列单独基组')}</small>
        <small>${esc(filterName(p.saved_filter))}</small></th>`).join('')}</tr></thead>
    <tbody>${slice(c.visible,c.page).map(({g,byProject},i)=>`<tr data-em-row="${g.id}">
      <th scope="row">${command('detail',`<span>${esc(g.records[0].title||'题名待补')}</span>${icon('right',16)}`,'em-link',
        `data-index="${c.page*pageSize+i}" aria-label="查看第 ${g.id} 组 · ${esc(g.records[0].title||g.doi||'题名待补')}"`)}
        <small>${doi(g)}</small>${note(g)}</th>
      ${byProject.map((rows,j)=>`<td><div class="em-mobile">${head(projects[j])}<small>${esc(projects[j].plan.basis||'未列单独基组')}</small></div><div>${cell(rows)}</div></td>`).join('')}
      </tr>`).join('')}</tbody>
    </table>`
}

const sources=(p,r)=>`<div class="em-method"><strong>${esc(p.plan.title)}</strong>
  <p>${method(p.plan)}</p>
  <small>${esc(filterName(p.saved_filter))}${r?' · '+esc(rank(r)):''}</small></div>`
const refTag=r=>r.ordinary_only?'仅普通书目':r.evidence_type==='builtin'?'内置对照':r.evidence_type==='user'?'用户核对':'待核对'
const citation=r=>[r.journal,r.date||'日期未知',r.issns?.length&&'ISSN '+r.issns.join(' / ')].filter(Boolean).map(esc).join(' · ')
function detailRow(v,r,showTitle) {
  const p=v.projects[r.project-1],num=r.position
  if(!num) return `<section class="em-record absent" data-em-p="${p.index}">${badge(p.index)}${sources(p)}
    <p>该项目清单未列，不作资格判断。</p></section>`
  const user=r.evidence_type==='user'
  const located=user?'人工核对的内容与定位请回原项目查看。':[r.cited_method,r.cited_basis].filter(Boolean).join(' / ')
  return `<section class="em-record" data-em-p="${p.index}" data-em-pos="${num}">
    <div>${badge(p.index)}<small>第 ${num} 条</small></div>
    ${sources(p,r)}
    <div class="em-finding">
      <div class="em-line"><strong>${esc(extent(r))}${r.ordinary_only||user?'':' · '+refTag(r)}</strong>
        <b class="em-${tone(r)}">${rank(r)}</b></div>
      ${!user&&!r.ordinary_only&&r.cited_method?`<p>论文所述　${esc(located)}${r.method_verified?'':'（所选步骤待核）'}</p>`:''}
      ${!user&&r.locator?`<p class="em-location">原文位置　${esc(r.locator)}</p>`:''}
      <p class="em-context">${esc(user?located:r.relevance||'原文依据待核对。')}</p>
      ${!r.ordinary_only?`<div class="em-codes">
        <span>${r.in_window?'窗内':'日期待核或窗外'}</span><span>SCIE ${r.scie?'已核':'待核'}</span>
        ${line(r,'jcr')}${line(r,'cas')}</div>`:''}
      ${r.issues.length?warn('待查 · '+r.issues.map(i=>i.label).join(' / ')):''}
    </div>
    <div class="em-reference">
      ${showTitle?`<strong>${esc(r.title||'题名待补')}</strong>`:''}<small>${citation(r)}</small>
      <details class="em-proof">
        <summary>${r.ordinary_only?'原题录与说明':'核验依据、学科分区与下一步'}</summary>
        ${checklistDetail(r,p.plan)}
      </details>
    </div>
    </section>`
}

export function details(c) {
  const {g,byProject}=c.visible[c.index]
  const rows=byProject.flatMap((rs,i)=>rs.length?rs:[{project:i+1}])
  return `<div class="em-line">
      ${back('return','返回对照表')}
      <div class="em-pager">
        ${command('prev','上一组','text',c.index===0?'disabled':'')}
        <span>${c.index+1} / ${c.visible.length}</span>
        ${command('next','下一组','text',c.index===c.visible.length-1?'disabled':'')}</div></div>
    <div class="em-title">
      <small>第 ${g.id} 组 · ${doi(g)} · ${esc(c.v.as_of)} 核对</small>
      <h3 id="em-heading" tabindex="-1">${esc(g.records[0].title||'题名待补')}</h3>
      ${note(g)}
      ${g.differences.length?'<p>此处题名仅作索引。请核对各项目原值，勿直接合用。</p>':''}
      <p>各项目按自己的保存条件独立判定。条号对应原清单顺序。${g.doi?'同篇的原文步骤和证据可能不同。':'未用题名推断跨项目身份。'}</p>
      ${paginate(rows,c.detailPage,'detailPage')}
    </div>
    ${slice(rows,c.detailPage).map(r=>detailRow(c.v,r,g.differences.length>0)).join('')}`
}

export function confirmExport(c) {
  const {v}=c
  return `<div class="em-confirm">
    <h3 id="em-heading" tabindex="-1">下载完整核查包</h3>
    <strong>包含全部 ${v.counts.groups} 组、${v.counts.records} 条记录。当前筛选显示 ${c.visible.length} 组，不限制下载范围。</strong>
    <p>ZIP 含可打印的 HTML、CSV、JSON、说明、校验和软件引用。按 P 编号保留公开方案信息、原清单条号、题名、DOI、方法核对与分区结果，含未勾选项。题录和方法仍可能透露研究方向，请核对后分享。</p>
    ${plans(c)}
    <p>项目名与短号仅供本机核对。文件不含项目身份、结构、检索词、个人核对原文和授权表。需要 EndNote 时，请回各项目导出严格文库，或单独合并普通书目。</p>
  </div>`
}
