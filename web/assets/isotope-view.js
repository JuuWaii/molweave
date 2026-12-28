// One-based atom and mode numbers throughout. Each composition is a sparse
// list relative to CIAAW, never relative to the other composition.
import { btn, esc, option, tool, warnings } from './ui.js'
import { sceneHTML } from './scene.js'
import { waveNumber } from './vibrations.js'

const superscript=n=>String(n).replace(/[0-9]/g,d=>'⁰¹²³⁴⁵⁶⁷⁸⁹'[d])
const nuclide=code=>code?superscript(code.split('-')[1])+code.split('-')[0]:'标准'
const number=n=>n===0?'0':Number(n.toPrecision(6)).toString()
const sideName=key=>key.toUpperCase()
const atomName=(s,n)=>s.elements[n-1]+n
const assigned=(rows,n)=>rows.find(r=>r.atom===n)?.isotope||''
const target=(s,code)=>s.isotopes[code.split('-')[0]]?.find(r=>r.isotope===code)
const defaultMass=(s,n)=>s.masses_amu[n-1]
const mass=(s,n,code)=>code?target(s,code).mass_amu:defaultMass(s,n)
const summary=rows=>{
  if(!rows.length) return '标准原子量'
  const counts=new Map()
  for(const r of rows) counts.set(r.isotope,(counts.get(r.isotope)||0)+1)
  return [...counts].map(([code,n])=>nuclide(code)+' × '+n).join('、')
}
export function sameSelection(a,b) {
  return a.length===b.length&&a.every((r,i)=>r.atom===b[i]?.atom&&r.isotope===b[i]?.isotope)
}
export function validSelection(s,rows) {
  return Array.isArray(rows)&&rows.length<=s.atom_count&&rows.every((r,i)=>
    Number.isInteger(r?.atom)&&r.atom>(i?rows[i-1].atom:0)&&r.atom<=s.atom_count&&
    typeof r.isotope==='string'&&s.isotopes[s.elements[r.atom-1]]?.some(x=>x.isotope===r.isotope))
}
export function replaceMass(s,rows,indices,code) {
  if(!validSelection(s,rows)||!Array.isArray(indices)||!indices.length||new Set(indices).size!==indices.length||
    !indices.every(n=>Number.isInteger(n)&&n>0&&n<=s.atom_count&&
      (code===''||s.isotopes[s.elements[n-1]]?.some(x=>x.isotope===code)))) return null
  const next=rows.filter(r=>!indices.includes(r.atom))
  if(code) for(const atom of indices) next.push({atom,isotope:code})
  return next.sort((a,b)=>a.atom-b.atom)
}
// Use only an explicit, complete partition. No distances or bonds define groups here.
export function partitions(groups,n) {
  if(!Array.isArray(groups)||groups.length<2||groups.length>n||
      !groups.every(g=>Array.isArray(g)&&g.length&&g.length<=n)) return []
  const all=groups.flat()
  return all.length===n&&new Set(all).size===n&&all.every(i=>Number.isInteger(i)&&i>=1&&i<=n)?groups:[]
}
export function choices(s) {
  return ['H','C','O','N','Li'].filter(k=>s.elements.includes(k)&&s.isotopes[k]?.length)
}
export function matching(c) {
  const ids=c.fragments[c.fragment-1]
  return c.s.elements.map((el,i)=>el===c.element&&(!ids||ids.includes(i+1))?i+1:null).filter(Boolean)
}
const intro=s=>`${s.linear?'线性 · 3N − 5':'非线性 · 3N − 6'} · ${s.atom_count} 个原子 · ${s.mode_count} 个振型`
const notes=`CIAAW 2024 简表标准原子量作为基线，¹H 和氘（²H，D）都是明确指定的同位素。质量单位 u。`
const comparison=(s,a,b)=>`<details class="iso-masses"><summary>逐原子核对质量 · u</summary>
  <small>${notes} 原子标签中的后缀数字为原子编号，上标为质量数。</small>
  <div class="table-scroll" role="region" aria-label="原子质量" tabindex="0"><table>
    <thead><tr><th>原子</th><th>原始</th><th>组成 A</th><th>组成 B</th></tr></thead>
    <tbody>${s.elements.map((el,i)=>{
      const n=i+1
      return `<tr><th scope="row">${el}${n}</th><td>${defaultMass(s,n)}</td>${[a,b].map(rows=>{
        const code=assigned(rows,n)
        return `<td>${code?`<b>${nuclide(code)}</b> `:''}${mass(s,n,code)}</td>`
      }).join('')}</tr>`
    }).join('')}</tbody></table>
  </div></details>`
export function editShell(s) {
  return `<div class="row between wrap"><strong>${intro(s)}</strong><small>频率记录 ${esc(s.run_id)} · 固定松弛末点</small></div>
    <div class="iso-grid">
      <div><div id="iso-structure">${sceneHTML()}</div>
        <small>拖动旋转，点击原子定位。绿色圈标出当前组成中已替换的原子。连线按距离示意。</small>
      </div>
      <section id="iso-pick" aria-label="编辑同位素组成"></section>
    </div>
    <div id="iso-apply"></div>`
}
export function editChoices(c) {
  const {s,edit,element,code,fragments,fragment}=c
  const rows=c[edit],list=matching(c),selected=target(s,code),all=list.every(n=>assigned(rows,n)===code)
  const from=defaultMass(s,s.elements.indexOf(element)+1)
  return `<div class="iso-sides" role="group" aria-label="选择要编辑的组成">
    ${['a','b'].map(k=>btn('isotopeSide',`<b>组成 ${sideName(k)}</b><small>${summary(c[k])}</small>`,'','',
        `aria-pressed="${k===edit}" data-side="${k}"`)).join('')}
    </div>
    <small>选 A 或 B 分别编辑。两组独立从标准原子量出发。</small>
    <div class="iso-fields">
      <label>元素<select id="iso-element">${choices(s).map(el=>option(el,el+' · '+s.elements.filter(e=>el===e).length+' 个',element)).join('')}</select></label>
      <label>目标同位素<select id="iso-mass">${s.isotopes[element].map(x=>option(x.isotope,
        nuclide(x.isotope)+(x.isotope==='H-2'?'（D，氘）':'')+' · '+x.isotope,code)).join('')}</select></label>
    </div>
    <div class="iso-read"><b>标准 ${from} u　→　${nuclide(code)} ${selected.mass_amu} u</b></div>
    <div class="row wrap between">${fragments.length?`<select id="iso-fragment" aria-label="按输入分片限定可选编号">${option(0,'全部输入分片',fragment)}
      ${fragments.map((g,i)=>option(i+1,`分片 ${i+1} · ${g.filter(n=>s.elements[n-1]===element).length} 个 ${element}`,fragment)).join('')}</select>`:'<b>选择原子</b>'}
      ${btn('isotopeAll',list.length&&all?'恢复这 '+list.length+' 个原子':`${list.length} 个 ${element} 全换为 ${nuclide(code)}`,'','text',list.length?'':'disabled')}
    </div>
    <div class="iso-chips" role="group" aria-label="按编号设置原子质量">
      ${list.length?list.map(n=>{
        const cur=assigned(rows,n)
        return btn('isotopeAtom',`<b>${atomName(s,n)}</b>${nuclide(cur)}`,'',cur?'iso-changed':'',
          `data-atom="${n}" aria-pressed="${cur===code}" aria-label="${atomName(s,n)} 当前${nuclide(cur)} ${mass(s,n,cur)} u，${cur===code?'恢复标准':'替换为'+nuclide(code)}"`)
      }).join(''):'<small>所选分片没有该元素，请换分片或元素。</small>'}
    </div>
    <small>点编号换为 ${nuclide(code)}，再点恢复标准。后缀数字为原子编号，默认采用 CIAAW 2024 标准原子量${element==='H'?'，与指定 ¹H 不同':''}。</small>
    <div class="row between wrap">
      ${btn('isotopeUndo','撤回上一步','reset','text',c.undo.length?'':'disabled')}
      ${btn('isotopeClear','清空组成 '+sideName(edit),'close','text',rows.length?'':'disabled')}
    </div>`
}
export function editFooter({s,a,b}) {
  const problem=!b.length?'请至少替换组成 B 中的一个原子。':sameSelection(a,b)?'两组质量相同，请调整其中一组。':''
  return `${comparison(s,a,b)}
    <div class="row between wrap iso-actions"><div>
      <strong>${problem||`A · ${summary(a)}　对照　B · ${summary(b)}`}</strong>
      <small>沿用原双步长力常数，在本机只读重算。不会启动 xTB 或写回项目。</small>
    </div>${btn('isotopeCompare','重算并对照','profile','primary',problem?'disabled':'')}</div>`
}
export function extent(v) {
  const values=[...v.a.modes,...v.b.modes].map(x=>x.frequency_cm1)
  const min=Math.min(0,...values),max=Math.max(0,...values)
  const span=Math.max(1,max-min)
  const step=10**Math.floor(Math.log10(span/4))
  const unit=[1,2,2.5,5,10].map(m=>m*step).find(x=>x>=span/5)||10*step
  const lo=Math.floor(min/unit)*unit,hi=Math.ceil(max/unit)*unit||(!min?unit:0)
  return {lo,hi,ticks:Array.from({length:Math.round((hi-lo)/unit)+1},(_,i)=>lo+i*unit)}
}
export const position=({lo,hi},n)=>100*(n-lo)/(hi-lo)
export function nearest(modes,x,previous) {
  const d=Math.min(...modes.map(m=>Math.abs(m.frequency_cm1-x)))
  const candidates=modes.filter(m=>Math.abs(Math.abs(m.frequency_cm1-x)-d)<1e-8)
  return (candidates.find(m=>m.index>previous)||candidates[0]).index
}
const tags=m=>[m.frequency_cm1<0?'虚频':'',Math.abs(m.frequency_cm1)<100?'低频':'',m.uncertain?'待复核':'',
  m.nearby.length?'近邻 '+m.nearby.join('、'):''].filter(Boolean)
export function distribution(v,side,index) {
  const domain=extent(v)
  const at=x=>`left:${position(domain,x)}%`
  return `<div class="row between wrap"><h3>主步长波数分布</h3><small>cm⁻¹ · 每条竖线表示一个振型，等高不代表强度</small></div>
    <div class="iso-spectrum">${['a','b'].map(k=>{
      const g=v[k],active=k===side,m=g.modes[active?index-1:0]
      return `<b>${sideName(k)}</b><div class="iso-lane">
        <div class="iso-track" role="slider" tabindex="0" aria-label="组成 ${sideName(k)}，按方向键逐个查看振型" data-side="${k}"
          aria-valuemin="1" aria-valuemax="${g.modes.length}" aria-valuenow="${m.index}" aria-valuetext="${active?'当前':'起点'} ${m.index} · ${waveNumber(m.frequency_cm1)} cm⁻¹">
          ${domain.ticks.map(x=>`<i class="iso-tick${!x&&domain.lo<0?' iso-zero':''}" style="${at(x)}"></i>`).join('')}
          ${g.modes.map(r=>`<i aria-hidden="true" class="iso-stick${r.uncertain?' iso-flag':''}" style="${at(r.frequency_cm1)}" title="${sideName(k)}${r.index} · ${waveNumber(r.frequency_cm1)} cm⁻¹"></i>`).join('')}
          ${active?`<span class="iso-marker" style="${at(m.frequency_cm1)}"><b>${sideName(k)}${m.index}</b></span>`:''}
        </div></div>`
    }).join('')}
    <div class="iso-axis">${domain.ticks.map(x=>`<span style="${at(x)}">${number(x)}</span>`).join('')}</div></div>
    <small>点击或用方向键选振型，虚线待复核。近简并处可重叠，请用下拉框逐个看。各组独立排序，同号不保证对应同一振型。</small>`
}
export function motion(s,m,k) {
  const scale=(k-10)/100
  return s.atoms.map(({element,x,y,z},i)=>{
    const [dx,dy,dz]=m.displacements[i]
    return {element,x:x+scale*dx,y:y+scale*dy,z:z+scale*dz}
  })
}
const groupLabel=(v,k)=>{
  const rows=v[k].substitutions
  if(!rows.length||rows.length>3) return summary(rows)
  return rows.map(({atom,isotope})=>atomName(v,atom)+' → '+nuclide(isotope)).join('、')
}
const rowNotes=g=>`${waveNumber(g.modes[0].frequency_cm1)} 至 ${waveNumber(g.modes.at(-1).frequency_cm1)} cm⁻¹ · ${g.negative_count} 个虚频 · ${g.uncertain_count} 个待复核`
const label=(k,m)=>`${sideName(k)}${m.index} · ${waveNumber(m.frequency_cm1)} cm⁻¹${m.uncertain?' · 待复核':''}`
export function readShell(v) {
  return `<div class="row between wrap">
      <div><strong>${intro(v)}</strong><small>记录 ${esc(v.run_id)} · 只读结果，关闭后不保留</small></div>
      ${btn('isotopeEdit','调整替换','edit','outline')}
    </div>
    <div class="iso-sides">${['a','b'].map(k=>`<div><b>${sideName(k)}　${groupLabel(v,k)}</b>
      <small>${rowNotes(v[k])}</small></div>`).join('')}</div>
    <div id="iso-plot"></div>
    <div class="iso-grid">
      <div><div id="iso-structure">${sceneHTML()}</div>
        <div class="mode-transport">
          ${btn('isotopePlay','播放','play','outline','aria-pressed="false"')}
          <label class="mode-slider"><input type="range" min="0" max="20" step="1" value="10" id="iso-frame" aria-label="示意位移帧">
            <span class="row between"><span>负向</span><span id="iso-step">中心</span><span>正向</span></span></label>
          ${btn('isotopeCenter','中心','','text')}
        </div>
        <small>绿色圈初始标出最大相对位移原子，可在表中改选。「标签」切换全部编号。两端最大位移 0.10 Å，正负为相位约定。速度和幅度仅供示意。</small>
      </div>
      <section>
        <div class="row iso-nav">
          ${tool('isotopePrev','同组上一振型','back')}
          <select id="iso-mode" aria-label="选择组成与振型">${['a','b'].map(k=>`<optgroup label="组成 ${sideName(k)}">
            ${v[k].modes.map(m=>option(k+m.index,label(k,m))).join('')}</optgroup>`).join('')}</select>
          ${tool('isotopeNext','同组下一振型','next')}
        </div>
        <div id="iso-detail"></div>
        <div class="iso-download">
          ${btn('isotopeDownload','下载核对 ZIP','download','primary')}
          <small>含两组数值、重建力常数、坐标和当前振型图与轨迹。分享前请核对范围。</small>
        </div>
        <div id="iso-verify"></div>
      </section>
    </div>
    ${comparison(v,v.a.substitutions,v.b.substitutions)}
    <details><summary>各组波数与双步长核对</summary><small>主步长 0.005 Å，对照 0.010 Å。各列按本组该步长分别升序排列。差值为两步长同序绝对差，仅反映数值敏感性。负值表示虚频。</small>
      ${v.a.substitutions.length?`<p>原始 CIAAW 基线　${rowNotes(v.baseline)}</p><small>主波数（cm⁻¹，按原序）　${v.baseline.modes.map(m=>waveNumber(m.frequency_cm1)).join('、')}</small>`:''}
      ${['a','b'].map(k=>`<div class="table-scroll" tabindex="0" role="region" aria-label="${sideName(k)} 波数表"><table>
        <caption>组成 ${sideName(k)} · cm⁻¹</caption>
        <thead><tr><th>振型</th><th>主波数</th><th>对照</th><th>绝对差</th><th>提示</th></tr></thead>
        <tbody>${v[k].modes.map(m=>`<tr><th scope="row">${btn('isotopeRow',sideName(k)+m.index,'','text',`data-side="${k}" data-index="${m.index}"`)}</th>
          ${[m.frequency_cm1,m.check_frequency_cm1,m.delta_cm1].map(n=>`<td title="${n}">${waveNumber(n)}</td>`).join('')}
          <td>${tags(m).join(' · ')||'—'}</td></tr>`).join('')}</tbody></table></div>`).join('')}
    </details>
    <details class="iso-proof"><summary>原始几何、质量依据与解释边界</summary>
      <p>${notes} 同位素质量来自 NIST。GFN2-xTB · ${esc(v.basis)} · tblite ${esc(v.tblite_version)} · 电荷 ${v.charge} e · 多重度 1。</p>
      <p>双步长分别重算质心和质量加权投影，剔除 ${v.rigid_modes} 个刚体自由度。比较分布和原子位移可帮助定位变化，不能单凭顺序或相近波数配对。简并空间内的方向可重新组合。</p>
      <p>任一步长的波数绝对值低于 100 cm⁻¹、异号或含零，或绝对差超过 5 cm⁻¹ 和主波数绝对值 1% 中的较大者，均待复核。不能据此推断实验谱、同位素效应速率或反应机理。</p>
      <small>来源版本 ${esc(v.source_version)} · 松弛 ${esc(v.source_run_id)} · 振动 ${esc(v.run_id)} · XYZ 单位 Å</small>
      <pre tabindex="0">${esc(v.xyz)}</pre>
      <small>几何 SHA-256　${v.geometry_sha256}</small>
      <small>力常数 SHA-256　${v.hessian_sha256}</small>
      ${warnings(v.warnings)}
    </details>`
}
export function largest(m) {
  const magnitude=m.displacements.map(a=>Math.hypot(...a)),peak=Math.max(...magnitude)
  return magnitude.flatMap((d,i)=>d===peak?[i]:[])
}
export function detail(v,k,m) {
  const note=tags(m),magnitude=m.displacements.map(a=>Math.hypot(...a))
  const atoms=v.elements.map((e,i)=>e+(i+1))
  const leaders=largest(m).map(i=>atoms[i])
  return `<div class="iso-reading">
    <b>${sideName(k)}${m.index}　<strong>${waveNumber(m.frequency_cm1)}</strong> cm⁻¹</b>
    <span>对照 ${waveNumber(m.check_frequency_cm1)} · 两步长波数差 ${waveNumber(m.delta_cm1)} cm⁻¹</span>
    <span>最大相对位移　${leaders.join('、')}</span>
    ${note.length?`<span class="iso-note">${note.join(' · ')}${m.nearby.length?'（同组相距 ≤5 cm⁻¹）':''}</span>`:''}
    </div>
    <small>先看哪些原子动得明显，再切换组成核对方向。</small>
    <details class="iso-vectors"><summary>各原子位移方向和质量</summary>
      <small>点编号在图中标记，左右滚动查看分量。主步长笛卡尔方向无量纲，最大单原子模归一至 1。极小分量不宜作物理解读。</small>
      <div class="table-scroll" tabindex="0" role="region" aria-label="原子位移方向"><table>
        <thead><tr><th>原子</th><th>质量 u</th><th>模</th><th>x</th><th>y</th><th>z</th></tr></thead>
        <tbody>${atoms.map((el,i)=>`<tr><th scope="row">${btn('isotopeMark',el,'','text',`data-atom="${i+1}" aria-pressed="false"`)}</th>
          <td>${nuclide(assigned(v[k].substitutions,i+1))} ${v[k].masses_amu[i]}</td>${[magnitude[i],...m.displacements[i]].map(n=>`<td title="${n}">${number(n)}</td>`).join('')}</tr>`).join('')}</tbody>
      </table></div>
    </details>
    ${btn('isotopeVerify','核对方向图与轨迹','eye','text')}`
}
