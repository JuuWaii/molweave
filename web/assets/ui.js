// All markup is local. Escape both text and attribute values before interpolation.
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
})[c])
export const $ = (selector, parent=document) => parent.querySelector(selector)
export const $$ = (selector, parent=document) => [...parent.querySelectorAll(selector)]
export const option = (key, label, value) =>
  `<option value="${esc(key)}" ${value===key?'selected':''}>${esc(label)}</option>`
// Only identifiers can become links. Never use a URL from a review, table or API.
export function doiURL(doi) {
  if(typeof doi!=='string'||!/^10\.[0-9]{4,9}\/[-._;()/:a-z0-9+]{1,230}$/i.test(doi)||
     doi.split('/').some(v=>!v||v==='.'||v==='..')) return ''
  return 'https://doi.org/'+doi
}
export const localURL = path => {
  if (!path || typeof path !== 'string') return ''
  try {
    const u = new URL(path, location.origin)
    return u.origin === location.origin && /^https?:$/.test(u.protocol) && !u.username && !u.password ? u.href : ''
  } catch { return '' }
}
export const engineName = id => ({pyscf:'PySCF', gaussian:'Gaussian', vmd:'VMD', pymol:'PyMOL', cp2k:'CP2K', rdkit:'RDKit', xtb:'GFN2-xTB', 'xtb-alpb':'GFN2-xTB 溶剂对照', 'xtb-batch':'GFN2-xTB 多帧单点', 'xtb-relax':'GFN2-xTB 几何松弛', 'xtb-frequencies':'GFN2-xTB 谐振频率', trajectory:'多帧结构统计'})[id] || id
const glyphs = {
  external:'M14 3h7v7M21 3 10 14M10 5H4v15h15v-6',
  plus: 'M5 12h14M12 5v14',
  minus:'M5 12h14',
  close:'m6 6 12 12M6 18 18 6',
  menu:'M3 6h18M3 12h18M3 18h18',
  profile:'M2 18h20M2 13h3l3-9 5 16 4-12 2 5h3',
  swap:'M3 7h18l-4-4M21 17H3l4 4',
  next:'M3 12h17m-7-7 7 7-7 7',
  back:'M21 12H4m7-7-7 7 7 7',
  down:'m6 9 6 6 6-6',
  right:'m9 6 6 6-6 6',
  check:'m4 12 5 5L20 6',
  upload:'M4 15v5h16v-5M12 16V3M6 9l6-6 6 6',
  download:'M4 15v5h16v-5M12 16V3M6 10l6 6 6-6',
  reset:'M3 10a9 9 0 1 1 2 8M3 4v6h6',
  history:'M3 10a9 9 0 1 1 2 8M3 4v6h6M12 7v6l3 2',
  edit:'M13 5 4 14l-1 6 6-1L20 8q2-2 0-4t-4-1l-3 3 5 5',
  folder:'M2 7V4h8l2 3h10v12H2V7h10',
  file:'M5 2h9l5 5v15H5ZM14 2v6h5M9 13h6m-6 4h4',
  globe:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-9 10 0 20 9-10 0-20',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3q-1 .4-1 2M12 17v.1',
  info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6m0-10v.1',
  warn:'M11 4q1-2 2 0l9 15q.7 1.5-1 1.5H3q-1.7 0-1-1.5ZM12 9v5m0 3v.1',
  orbit:'M20 5q-7-5-15 3t0 11 14-3q5-5 2-10M15 5l5 .5L21 1M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  ruler:'M15 3 2 16l6 6L21 9 15 3ZM6 12l2 2m1-5 3 3m0-6 2 2',
  expand:'M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6',
  shrink:'M9 3v6H3m18 0h-6V3M3 15h6v6m6 0v-6h6',
  label:'M3 7V4h18v3M12 4v16m-4 0h8',
  lock:'M5 10h14v11H5ZM8 10V7a4 4 0 0 1 8 0v3M12 14v3',
  shield:'M12 2Q8 5 3 5v6q0 7 9 11 9-4 9-11V5q-5 0-9-3Zm-4 9 3 3 5-5',
  layers:'m2 7 10-5 10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5',
  cube:'m12 2 9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5m-9 5v10',
  molecule:'M8 14a3 3 0 1 1-6 0 3 3 0 1 1 6 0M16 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M22 17a3 3 0 1 1-6 0 3 3 0 1 1 6 0M7 11.8l4-3.8m4 1 3 5',
  lab:'M8 2h8m-6 0v7L3 19q-1 2 1 2h16q2 0 1-2L14 9V2M7 13q4 3 10 0',
  pause:'M8 4v16M16 4v16',
  play:'M6 3v18l15-9Z',
  server:'M3 3h18v7H3Zm0 11h18v7H3ZM7 6.5h.1M7 17.5h.1',
  eye:'M2 12q10-16 20 0-10 16-20 0ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
  book:'M12 21Q8 18 2 19V4q6-1 10 2 4-3 10-2v15q-6-1-10 2ZM12 6v15',
  archive:'M3 3h18v5H3ZM5 8v13h14V8m-9 5h4',
  trash:'M3 6h18M9 6V3h6v3M5 6l1.5 15h11L19 6m-9 4v7m4-7v7',
  spinner:'M21 12a9 9 0 1 1-9-9'
}
export const icon = (name, size=18) => `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" class="icon i-${name}"><path d="${glyphs[name]}"/></svg>`
export const btn = (action, label, glyph='', css='', attrs='') =>
  `<button type="button" class="${css}" data-act="${action}" ${attrs}>${glyph ? icon(glyph) : ''}${label}</button>`
export const tool = (action, label, glyph, attrs='') =>
  btn(action, '', glyph, 'square', `title="${label}" aria-label="${label}" ${attrs}`)
export const primary = (action, label, attrs='') =>
  btn(action, label + icon('next'), '', 'primary', attrs)
export function warnings(items) {
  const list = [...new Set((items||[]).filter(Boolean))]
  return list.length ? `<aside class="warning">${icon('warn')}<div>${list.map(w=>`<p>${esc(w)}</p>`).join('')}</div></aside>` : ''
}
