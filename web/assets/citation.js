import { $, btn, esc, icon } from './ui.js'

const formats=[
  ['cff','CFF','CITATION.cff'],
  ['enw','ENW','MolWeave.enw'],
  ['ris','RIS','MolWeave.ris'],
  ['bib','BibTeX','MolWeave.bib']
]

export function citationEntry(boot) {
  return boot?.software_citation?btn('citation','引用本软件','book','text citation-entry'):''
}

export function citationHTML(boot) {
  const record=boot?.software_citation
  if(!record||record.version!==boot.version||!['zh','en'].every(key=>
    typeof record[key]==='string'&&record[key].trim()&&record[key].includes(boot.version)))
    return '<p>未能核对当前版本的软件署名，请刷新工作台后重试。</p>'
  const links=formats.map(([key,name,file])=>{
    const url='/api/software/'+key
    if(record.downloads?.[key]!==url) return `<span class="dim">${name} 暂不可用</span>`
    return `<a class="outline" href="${url}" download="${file}" title="${file}">${icon('download',16)}${name}</a>`
  })
  return `<section class="stack software-citation">
    <div><h3>机理谱 MolWeave · ${esc(boot.version)}</h3>
      <small>引用当前运行的软件版本。与方案论文、期刊分区和 EndNote 文库选择分开保存。</small></div>
    ${['zh','en'].map((key,i)=>`<div>
      <div class="row between"><label for="credit-${key}">${i?'English':'中文署名'}</label>
        ${btn('copyCredit',i?'复制英文':'复制中文','','text',`data-lang="${key}"`)}</div>
      <textarea rows="3" readonly spellcheck="false" lang="${key}" id="credit-${key}">${esc(record[key])}</textarea>
      <small role="status" id="credit-status-${key}"></small>
    </div>`).join('')}
    <div><h3>离线下载软件引用</h3><div class="credit-links">${links.join('')}</div>
      <small>ENW 和 RIS 可导入 EndNote。项目 ZIP 内的软件引用单独放在 software/ 目录。</small></div>
    <small>下载、使用、修改、分发须保留原始来源。修改版须注明改动。非商业免费，商用须事先另获书面许可。第三方依其许可使用。</small>
  </section>`
}

export async function copyCredit(key) {
  if(!['zh','en'].includes(key)) return
  const field=$('#credit-'+key),status=$('#credit-status-'+key)
  if(!field?.value||!status) return
  try {
    await navigator.clipboard.writeText(field.value)
    status.textContent='已复制'+(key==='zh'?'中文':'英文')+'署名。'
  } catch {
    if(!field.isConnected) return
    field.focus()
    field.select()
    status.textContent='浏览器未能复制。已选中文字，请按 Ctrl+C 或 ⌘C，也可长按复制。'
  }
}
