import { hasOverlap } from './domestic-dates.js'
import { journalLanguages, doajRows, issns } from './catalog.js'
import { btn, esc, option, icon } from './ui.js'
import { dateRange, periods, periodPicker, sourceName } from './discovery.js'

export const languages={zh:'中文',en:'英文',other:'其他语种',unknown:'语种未知'}
const domestic={true:'国内期刊',false:'其他地区',unknown:'归属未知'}
export const types={'journal-article':'期刊论文',review:'综述',conference:'会议',thesis:'学位论文',book:'图书',other:'其他',unknown:'类型未知'}
export const origins={auto:'自动识别',cnki:'中国知网',wanfang:'万方',vip:'维普',import:'本机导入'}
export const formats={auto:'自动识别',wos:'Web of Science（WoS 纯文本）','gb-journal':'期刊引用文本（常见 GB/T 7714 写法）','csl-json':'CSL-JSON（.json）',ris:'RIS',endnote:'EndNote（ENW）',noteexpress:'NoteExpress',refworks:'RefWorks',bibtex:'BibTeX'}
const zones={jcr:['Q1','Q2','Q3','Q4','unknown'],cas:['1','2','3','4','unknown']}
const schemes={jcr:'JCR JIF',cas:'中科院大类'}
export const portals={cnki:'https://www.cnki.net/',wanfang:'https://www.wanfangdata.com.cn/',vip:'https://qikan.cqvip.com/',opaj:'https://opaj.napstic.cn/periodicals'}
const select=(title,name,options,value,all=true)=>`<label>${title}<select name="${name}">
  ${all?'<option value="">不限</option>':''}${Object.entries(options).map(([id,text])=>option(id,text,value)).join('')}</select></label>`
const zoneLabel=(z,id)=>id==='unknown'?'未分区或未知':z==='jcr'?id:id+' 区'
const origin=ref=>String(ref.domestic??'unknown')
const language=ref=>ref.language||'unknown'
const languageLabel=id=>id==='unknown'?'全文语种未知':languages[id]?'全文语种为'+languages[id]:''
const hanInTitle=/[\p{Unified_Ideograph}\u3007\uF900-\uFAFF\u{2F800}-\u{2FA1F}]/u
const type=ref=>ref.document_type||'unknown'
const sources=ref=>ref.sources?.length?ref.sources:['unknown']
const sourceTitle=id=>id==='unknown'?'来源未知':sourceName(id)
export const rankingRows=(ref,scheme)=>(ref.rankings?.[scheme]||[]).filter(row=>
  row.year&&row.category&&row.source&&(scheme!=='cas'||Number(row.year)<=2025))
export function classifications(ref) {
  return [languageLabel(language(ref)),domestic[origin(ref)],types[type(ref)]].filter(Boolean).join(' · ')
}
export function libraryMatches(ref,f={},today) {
  if(f.language&&f.language!==language(ref)||f.domestic&&f.domestic!==origin(ref)||f.type&&f.type!==type(ref)) return false
  if(f.sources?.length&&!sources(ref).some(id=>f.sources.includes(id))) return false
  if(f.journalLanguage&&(!doajRows(ref).length||!journalLanguages(ref).includes(f.journalLanguage))) return false
  if(f.journal) {
    const q=f.journal.toLowerCase().trim(),code=q.replaceAll('-','')
    const match=[ref,...doajRows(ref)].some(row=>(row.journal||'').toLowerCase().includes(q)||
      /^[0-9x]+$/.test(code)&&issns(row).some(id=>id&&id.toLowerCase().replaceAll('-','').includes(code)))
    if(!match) return false
  }
  if(f.onlyOverlap&&!hasOverlap(ref)) return false
  if(f.titleHan&&!hanInTitle.test(ref.title||'')) return false
  const keyword=f.keyword?.trim().toLowerCase()
  if(keyword&&![ref.title,ref.doi,...(ref.authors||[])].some(value=>value?.toLowerCase().includes(keyword))) return false
  if(f.period&&f.period!=='all') {
    const {date_from,date_to}=f.period==='custom'?f:dateRange(f.period,today)
    // Only compare the precision actually present in the metadata.
    const day=String(ref.date||ref.year||'')
    if(!day||day<date_from.slice(0,day.length)||day>date_to.slice(0,day.length)) return false
  }
  if(f.scheme) {
    const available=rankingRows(ref,f.scheme).map(row=>String(row.rank))
    if(!(available.length?available:['unknown']).some(value=>f.ranks.includes(value))) return false
  }
  return true
}
export function filterTitle(f={}) {
  return [f.period==='custom'?`${f.date_from} 至 ${f.date_to}`:periods[f.period||'all'],
    f.keyword?.trim()&&`关键词「${f.keyword.trim()}」`,f.titleHan&&'题名含汉字',f.onlyOverlap&&'历次国内检索有日期待核来源',
    languageLabel(f.language),domestic[f.domestic],types[f.type],f.journal&&`刊名或 ISSN「${f.journal}」`,f.journalLanguage&&`DOAJ 期刊语种 · ${languages[f.journalLanguage]||f.journalLanguage}`,
    ...(f.sources||[]).map(sourceTitle),
    f.scheme?schemes[f.scheme]+' '+f.ranks.map(id=>zoneLabel(f.scheme,id)).join(' / '):'分区不限'
  ].filter(Boolean).join(' · ')
}
// Only the ordinary library projects corrections over originals. Strict filters see the source records.
export function ordinaryRecords(p) {
  if(!p.curated?.length) return p.literature
  const copies=p.curated.filter(r=>r.plan_id===p.selected_plan_id)
  const hidden=new Set(copies.map(r=>r.curation?.reference_id).filter(Boolean))
  return [...p.literature,...copies].filter(r=>!hidden.has(r.id))
}
export function libraryForm(p,f) {
  const records=ordinaryRecords(p)
  const options=[...new Set(records.flatMap(sources))]
  const codes=new Set(records.filter(r=>doajRows(r).length).flatMap(journalLanguages))
  if(f.journalLanguage) codes.add(f.journalLanguage)
  return `<form id="library-filter" class="stack" autocomplete="off">
    <label>本地关键词 <span class="optional">题名、作者或 DOI</span>
      <input name="keyword" type="search" spellcheck="false" autocapitalize="off" autocorrect="off"
        value="${esc(f.keyword)}" placeholder="输入任意片段，不区分大小写"></label>
    <div class="row wrap">
      <label class="check"><input type="checkbox" name="titleHan" ${f.titleHan?'checked':''}>题名含汉字</label>
      <small>仅检查题名，不推断全文语种或期刊归属。</small>
    </div>
    ${f.onlyOverlap||records.some(hasOverlap)?`<label class="check"><input type="checkbox" name="onlyOverlap"
      ${f.onlyOverlap?'checked':''}>仅看历次国内检索中有日期待核来源的题录</label>`:''}
    <div class="line">${periodPicker(f.period||'all','name="period"')}${select('文章类型','type',types,f.type)}</div>
    <div class="line" id="custom-dates" ${f.period==='custom'?'':'hidden'}>
      <label>开始日期<input type="date" name="date_from" value="${esc(f.date_from)}"></label>
      <label>结束日期<input type="date" name="date_to" value="${esc(f.date_to)}"></label>
    </div>
    <div class="line">${select('全文语种','language',languages,f.language)}${select('期刊归属','domestic',domestic,f.domestic)}</div>
    <label>刊名或 ISSN<input name="journal" type="search" maxlength="250" value="${esc(f.journal)}" placeholder="输入部分中英文刊名或刊号"></label>
    ${codes.size?select('DOAJ 期刊语种 · 仅有该来源记录的题录','journalLanguage',
      Object.fromEntries([...codes].sort().map(k=>[k,languages[k]||k])),f.journalLanguage):''}
    ${options.length?`<div><strong>题录来源 <span class="optional">可多选，留空不限</span></strong>
      <div class="row wrap filter-list">${options.map(id=>`<label class="check"><input type="checkbox" name="sources" value="${esc(id)}"
        ${f.sources?.includes(id)?'checked':''}>${esc(sourceTitle(id))}</label>`).join('')}</div></div>`:''}
    <div><strong>分区 <span class="optional">每次用一套分区，可多选</span></strong>
      <div class="row wrap filter-list">${Object.entries({'':'不限',...schemes}).map(([id,title])=>
        `<label class="check"><input type="radio" name="zone" value="${id}" ${(f.scheme||'')===id?'checked':''}>${title}</label>`).join('')}</div>
      ${Object.entries(zones).map(([scheme,values])=>`<div class="row wrap filter-list" data-zone="${scheme}" ${f.scheme===scheme?'':'hidden'}>
        ${values.map(id=>`<label class="check"><input type="checkbox" name="${scheme}" value="${id}" ${f.scheme===scheme&&f.ranks.includes(id)?'checked':''}>${zoneLabel(scheme,id)}</label>`).join('')}
      </div>`).join('')}
    </div>
    <small>筛选仅在本机进行。全文语种和期刊归属以题录信息为准，日期按已有精度比较。中科院大类仅使用截至 2025 年的版本。</small>
    <div class="row between">${btn('resetLibrary','清空筛选','reset','text')}<button type="submit" class="primary">应用筛选</button></div>
  </form>`
}
export function readLibraryFilter(data) {
  const get=k=>String(data.get(k)||'').trim()
  const scheme=get('zone'),ranks=scheme?data.getAll(scheme):[]
  const period=get('period'),date_from=get('date_from'),date_to=get('date_to')
  if(scheme&&!ranks.length) throw Error('请至少选择一个区间，或将分区切换为不限。')
  if(period==='custom'&&(!date_from||!date_to||date_from>date_to)) throw Error('请确认自定义日期已填完，开始日期不晚于结束日期。')
  return {...(data.has('onlyOverlap')?{onlyOverlap:true}:{}),keyword:get('keyword'),titleHan:data.has('titleHan'),
    scheme,ranks,period,date_from,date_to,language:get('language'),type:get('type'),
    domestic:get('domestic'),journal:get('journal'),journalLanguage:get('journalLanguage'),sources:data.getAll('sources')}
}
export const libraryIds=(p,library)=>ordinaryRecords(p).filter(r=>r.bibliography_exportable===true&&r.plan_id===p.selected_plan_id&&library.ids.has(r.id)).map(r=>r.id)
export function libraryChanged(p,library) {
  const old=p.selected_bibliography_ids||[],ids=libraryIds(p,library)
  return old.length!==ids.length||ids.some(id=>!old.includes(id))
}
export function libraryPanel(p,library) {
  const saved=!libraryChanged(p,library),count=libraryIds(p,library).length
  return `<h3>一般文库 · 普通书目</h3>
    <p>跨页已选 ${count} 篇。可包含无 DOI 或未核实题录，独立保存为普通书目，不授予严格引用资格。</p>
    ${btn('saveLibrary',saved?'书目选择已保存':'保存书目选择','check','outline',saved?'disabled':'')}
    ${saved&&count?`<div class="row wrap library-download">${['ris','enw','csl.json'].map(ext=>libraryButton('bibliography',ext)).join('')}</div>`:''}
    <div class="row between">
      ${btn('restoreLibrary','撤销未保存选择','reset','text',saved?'disabled':'')}
      ${btn('emptyLibrary','取消全部选择','','text',count?'':'disabled')}
    </div>`
}

export const collectionTitles={references:'严格文献',bibliography:'普通书目',candidates:'待核实候选'}
export function libraryButton(kind,ext) {
  const name=ext==='csl.json'?'CSL-JSON':ext.toUpperCase()
  return btn(kind,name,'download','text',`data-ext="${ext}" aria-label="下载${collectionTitles[kind]} · ${name}"`)
}

export function wosSerials(row) {
  return [row.print_issn&&'印刷 ISSN '+row.print_issn,row.electronic_issn&&'电子 ISSN '+row.electronic_issn].filter(Boolean)
}

export function importForm(example=false,journal=false) {
  return `<form class="stack" id="import-refs" autocomplete="off">
    <div class="line">${select('题录格式','format',formats,'auto',false)}${select('题录来源','source',origins,'auto',false)}</div>
    <label>选择题录文件<input type="file" id="ref-file" accept=".json,.ris,.enw,.txt,.bib,.net,.ref,.ciw,text/plain,application/json,application/vnd.citationstyles.csl+json"></label>
    <div id="ref-replace" hidden>
      <small role="status">文本框内已有题录。使用新文件将替换全部文本，需重新预览。</small>
      <div class="row wrap">${btn('keepRefs','保留原文','','outline')}${btn('replaceRefs','使用新文件','','text')}</div>
    </div>
    <div>
      <div class="row between wrap"><label for="ref-text">或粘贴、编辑题录文本</label>
        <div class="row wrap ref-examples">
          ${journal?btn('journalExample','期刊引用示例','book','text'):''}
          ${btn('wosExample','WoS 示例','book','text')}
          ${example?btn('cslExample','CSL-JSON 示例','layers','text'):''}
        </div></div>
      <textarea id="ref-text" name="text" required maxlength="2000000" spellcheck="false" rows="6" aria-describedby="ref-file-note"
        placeholder="可粘贴期刊引用文本、WoS 纯文本、CSL-JSON 数组、RIS、EndNote（ENW）、NoteExpress、RefWorks 或 BibTeX"></textarea>
      <small id="ref-file-note">预览默认选中全部可导入项，可逐条调整。最多 500 条、200 万字符。CSL-JSON 用 UTF-8，旧格式也支持 GB18030 或带 BOM 的 UTF-16。</small>
      <small id="ref-decoded" role="status"></small>
    </div>
    <div class="ref-format">
      <div id="journal-guide">
        <strong>期刊引用文本</strong> · 常见 GB/T 7714 写法
        <small>[序号] 作者. 题名[J]. 刊名, 年, 卷(期): 页码. DOI</small>
        <small>也可用 [J/OL]。编号条目可换行，无编号时每条占一行。仅支持部分写法，合并前可逐条对照。</small>
      </div>
      <details id="wos-guide"><summary>Web of Science · 怎样导出 savedrecs.txt</summary>
        <p>在 Web of Science 核心合集中选中论文，点「导出」→ Plain Text（纯文本），内容选 Full Record（全记录）。选择文件或粘贴整份文本，保留换行和三空格续行。</p>
        <p>核对开头 FN、VR 1.0，每条 PT 至 ER，末行 EF。仅支持期刊论文和综述，须有题名 TI、刊名 SO、类型 DT 和出版年 PY。制表符文件、检索式请改从核心合集导出。</p>
      </details>
      <details id="csl-guide"><summary>CSL-JSON（.json）字段与限制</summary>
        <p>支持 Zotero 等工具导出的部分题录字段。普通 JSON、项目档案和单个对象无法直接导入。</p>
        <p>使用方括号包围 1–500 条记录。期刊论文使用 article-journal，提供 id、type、title、container-title、issued.date-parts。日期仅限单组年、年月或年月日。</p>
        <p>综述用 article-journal 并设置 genre 为 Review article。paper-conference、document 也需 container-title。book、thesis 则使用 publisher。</p>
        <p>author 为数组。已知姓与名时使用 family 和 given，中文整名或机构可用 literal。无 DOI 也可导入。缺作者需补录，缺题名、载体、年份或不支持的类型可能跳过。</p>
        <p>卷期、页码和文章号请分别核对 volume、issue、page 和 number。导入不会沿用原 ID、链接、分区或审核状态，也不会访问题录网址。</p>
      </details>
    </div>
    <details class="portal-links">
      <summary>国内数据库 · 站外手动检索</summary>
      <div class="row wrap">${Object.entries(portals).map(([id,url])=>
        `<a class="text" href="${url}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${id==='opaj'?'国家科技期刊平台':origins[id]}${icon('external',14)}</a>`).join('')}</div>
      <small>仅在点击后打开对应网站，不附带检索词。登录与导出权限由各平台管理，工作台不接入这些平台的账号或 API。</small>
    </details>
    <small id="csl-status" role="status"></small>
    <div id="csl-preview" tabindex="-1"></div>
    <label class="check" id="ref-permission"><input name="authorized" type="checkbox" disabled required><span></span></label>
    <div class="row end wrap">${btn('close','取消','','outline')}${btn('cslPreview','本机预览','eye','primary','hidden')}
      <button class="primary" type="submit" disabled hidden>导入所选</button></div>
  </form>`
}
export function decodeBibliography(raw,preference='auto') {
  if(!raw.length||raw.length>8_000_000) throw Error('请选择非空题录文件，最多 200 万字符。')
  const bom=raw[0]===255&&raw[1]===254?'utf-16le':raw[0]===254&&raw[1]===255?'utf-16be':null
  const marked=bom?'utf-16':raw[0]===239&&raw[1]===187&&raw[2]===191?'utf-8':null
  if(!['auto','utf-8','gb18030','utf-16'].includes(preference)||
    preference!=='auto'&&(marked||preference==='utf-16')&&marked!==preference)
    throw Error('编码与文件标记不符。UTF-16 需要 BOM，请核对后重新选择。')
  const choices=bom?[bom]:preference==='auto'?['utf-8','gb18030']:[preference]
  for(const encoding of choices) {
    let text
    try {text=new TextDecoder(encoding,{fatal:true}).decode(raw)} catch {continue}
    if(text.length>2_000_000) throw Error('题录超过 200 万字符，请分批导入。')
    if(text.includes('\0')||!text.trim()) break
    return {text,encoding}
  }
  throw Error('无法读取题录，请选择正确的文本文件或直接粘贴。')
}
