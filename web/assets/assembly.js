// Assemble two ordinary XYZ monomers. Only the local service authorizes a
// geometry; the viewer and draft always use the exact XYZ it returned.
import {$,esc,icon,option,warnings} from './ui.js'
import {draftFrom,incompatibleSource} from './model.js'
import {neutralDirection} from './neutral-cp.js'
import {Scene,draftXYZ,sceneHTML} from './scene.js'
import {digest,sha} from './precision.js'

const endpoint='/api/assembly/',filename='MolWeave-assembly.zip'
const limit=32768,sides=['a','b'],axes=['+x','-x','+y','-y','+z','-z'],keys=['x','y','z']
const bad='返回的片段、参数或组合坐标与这次预览不符。请重新核对。'
const expired='预览已失效。请核对当前输入并重新预览。'
const check=ok=>{if(!ok) throw Error(bad)}
const isId=id=>typeof id==='string'&&/^[A-Za-z0-9_-]{32}$/.test(id)
const same=(v,fields)=>v&&Object.keys(fields).every(k=>v[k]===fields[k])
const within=(v,min,max)=>Number.isFinite(v)&&min<=v&&v<=max
const vector=v=>Array.isArray(v)&&v.length===3&&v.every(Number.isFinite)
const coord=a=>keys.map(k=>a[k])
const close=(x,y)=>Number.isFinite(x)&&Number.isFinite(y)&&Math.abs(x-y)<=1e-9
const size=text=>new TextEncoder().encode(text).length
const textError='每侧请提供一份非空、32 KiB 以内的单帧 UTF-8 XYZ。'
const checkSize=text=>{
  if(text.length>limit||!text.trim()||size(text)>limit) throw Error(textError)
}
export const waterExample={
  a:'3\nWater A (Angstrom)\nO 0 0 0\nH 0.9572 0 0\nH -0.2390 0.9270 0\n',
  b:'3\nWater B (Angstrom)\nO 0 0 0\nH 0.5860 0.7570 0\nH 0.5860 -0.7570 0\n'
}

export const ethanol='9\nEthanol B (Angstrom)\nO 0 0 0\nC 1.42 0 0\nC 1.96 1.42 0\nH -.32 .9 0\nH 1.8 -.5 .89\nH 1.8 -.5 -.89\nH 1.6 1.94 .88\nH 1.6 1.94 -.88\nH 3.04 1.42 0\n'

export function draftIssue(s) {
  if(s.format!=='xyz') return '仅限 XYZ'
  if(incompatibleSource(s)) return '原记录带电或有多个组分，请换单体'
  if(s.fragments.trim()) return '已分片，请改用单体'
  if(['surface','bulk','polymer','macromolecule','ts'].includes(s.role)) return '体系角色不适用'
  if(!['','0'].includes(s.charge)||!['','1'].includes(s.multiplicity)) return '需中性单重态'
  if(s.text.length>limit||size(s.text)>limit||!s.text.trim()) return '为空或超过 32 KiB'
  return ''
}

export async function readAssemblyFile(file) {
  if(!file?.size||file.size>limit||!/\.xyz$/i.test(file.name)) throw Error('请选择不超过 32 KiB 的单帧 .xyz 文件。')
  let text
  try {
    // Keep a leading BOM and CRLFs for source hashing; the textarea's DOM
    // value normalizes newlines, so use it only after a manual edit.
    text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer())
  } catch {throw Error('无法读取原件。请重新选择一份 UTF-8 XYZ 文本。')}
  checkSize(text)
  if(size(text)!==file.size) throw Error('文件已变化，请重新选择。')
  return text
}

export async function verifyMonomer(v,text) {
  checkSize(text)
  check(sha(v?.sha256)&&v.sha256===await digest(text)&&Number.isInteger(v.atom_count)&&
    within(v.atom_count,2,64)&&Number.isInteger(v.electrons)&&v.electrons>0&&
    typeof v.formula==='string'&&v.formula.length<256&&/^(?:[A-Z][a-z]?\d*)+$/.test(v.formula)&&
    Array.isArray(v.atoms)&&v.atoms.length===v.atom_count&&v.atoms.every((a,i)=>
      a.index===i+1&&/^(?:H|B|C|N|O|F|Si|P|S|Cl|Br|I)$/.test(a.element)&&coord(a).every(x=>within(x,-10000,10000))))
}

const ids=(first,n)=>Array.from({length:n},(_,i)=>i+first)
const groups=(a,b)=>[ids(1,a),ids(a+1,b)]
const sameData=(x,y)=>JSON.stringify(x)===JSON.stringify(y)
const axisLabel=axis=>axis.toUpperCase().replace('-','−')
const atomLabel=atom=>atom.element+atom.index
const atom=(v,side,n)=>v[side].atoms[n-1]
const parameters=['anchor_a','anchor_b','direction','from_a','distance','align_b','twist']

export function assemblyInput(text,options) {
  const {anchor_a,anchor_b,direction,from_a,distance,align_b,twist}=options
  const index=n=>Number.isInteger(n)&&n>=1&&n<=64
  if(!index(anchor_a)||!index(anchor_b)) throw Error('请分别按片段内编号选择 A、B 的锚原子。')
  if(!within(distance,1,20)) throw Error('目标锚距须在 1–20 Å 之间。')
  if(!within(twist,-180,180)) throw Error('扭转角须在 −180° 至 +180° 之间。')
  if(direction==='atom'?(!index(from_a)||from_a===anchor_a):(!axes.includes(direction)||from_a!==null))
    throw Error('请指定坐标轴，或在 A 内选择与锚点不同的方向起点。')
  if(align_b!==null&&(!index(align_b)||align_b===anchor_b)) throw Error('B 的对齐原子必须与锚点不同。')
  const source=xyz=>{
    checkSize(xyz)
    return {xyz,charge:0,multiplicity:1,confirmed:true}
  }
  if(options.a!==true||options.b!==true) throw Error('请分别确认两份单体的单位、电荷与多重度。')
  return {a:source(text.a),b:source(text.b),anchor_a,anchor_b,distance,direction,from_a,align_b,twist}
}

export async function verifyAssembly(v,input,inspected) {
  check(isId(v?.preview_id)&&v.expires_in===600&&parameters.every(k=>v.parameters?.[k]===input[k]))
  for(const side of sides) {
    await verifyMonomer(v[side],input[side].xyz)
    const src=inspected[side],info=v[side]
    check(['sha256','formula','atom_count','electrons'].every(k=>src[k]===info[k])&&
      info.atoms.every((a,i)=>same(a,src.atoms[i]))&&atom(v,side,input['anchor_'+side]))
  }
  const na=v.a.atom_count,nb=v.b.atom_count,t=v.transform
  check(typeof v.water_pair==='boolean'&&Array.isArray(v.warnings)&&v.warnings.length<=128&&
    v.warnings.every(w=>typeof w==='string'&&w.length<2048)&&sameData(v.fragments,groups(na,nb))&&
    vector(v.axis)&&close(Math.hypot(...v.axis),1)&&vector(t?.pivot)&&vector(t.target)&&
    Array.isArray(t.rotation)&&t.rotation.length===3&&t.rotation.every(vector)&&close(t.determinant,1)&&
    within(t.max_internal_error,0,1e-9)&&sha(v.xyz_sha256)&&
    typeof v.xyz==='string'&&v.xyz.length<65536&&await digest(v.xyz)===v.xyz_sha256)
  const model=draftXYZ(v.xyz)
  check(model?.atoms.length===na+nb&&model.atoms.every((a,i)=>a.element===(i<na?v.a.atoms[i]:v.b.atoms[i-na]).element)&&
    v.a.atoms.every((a,i)=>keys.every(k=>close(model.atoms[i][k],a[k]))))
  // Check the displayed B against the same rigid transform and numbering
  // as the downloadable table. The service owns all acceptance criteria.
  const [x,y,z]=t.rotation
  const det=x[0]*(y[1]*z[2]-y[2]*z[1])+x[1]*(y[2]*z[0]-y[0]*z[2])+x[2]*(y[0]*z[1]-y[1]*z[0])
  check(close(det,1)&&keys.every((k,i)=>close(t.pivot[i],atom(v,'b',input.anchor_b)[k])&&
    close(t.target[i],model.atoms[na+input.anchor_b-1][k])))
  for(const [j,b] of v.b.atoms.entries()) {
    const delta=coord(b).map((u,i)=>u-t.pivot[i])
    check(t.rotation.every((row,i)=>close(t.target[i]+row.reduce((sum,r,k)=>sum+r*delta[k],0),
      model.atoms[na+j][keys[i]])))
  }
  // Never infer bonds from a short contact between the two fragments.
  model.bonds=model.bonds.filter(([i,j])=>i>na||j<=na)
  for(const p of [v.anchor,v.nearest]) {
    check(Number.isInteger(p?.a)&&Number.isInteger(p.b)&&atom(v,'a',p.a)&&atom(v,'b',p.b)&&
      p.global_a===p.a&&p.global_b===na+p.b&&p.distance>0)
    const a=model.atoms[p.global_a-1],b=model.atoms[p.global_b-1]
    check(close(Math.hypot(...keys.map(k=>a[k]-b[k])),p.distance))
  }
  check(v.anchor.a===input.anchor_a&&v.anchor.b===input.anchor_b&&close(v.anchor.distance,input.distance)&&
    v.nearest.distance<=v.anchor.distance+1e-8&&keys.every((k,i)=>
      close(model.atoms[v.anchor.global_b-1][k],model.atoms[input.anchor_a-1][k]+v.axis[i]*input.distance)))
  for(const a of v.a.atoms) for(const b of model.atoms.slice(na))
    check(Math.hypot(...keys.map(k=>a[k]-b[k]))>=v.nearest.distance-1e-9)
  return model
}

const goals={
  neutral:neutralDirection,
  water:'氢键结合能与几何、频率',
  scan:'GFN2-xTB 刚性片段间距离序列',
  manual:''
}
// Both reference XYZs must use the actual placed rows, including all
// printed digits. Never take B from the untransformed input textarea.
function neutralDraft(v,receipt) {
  check(v.neutral_cp?.available===true&&!v.water_pair&&sameData(v.fragments,groups(v.a.atom_count,v.b.atom_count)))
  const rows=v.xyz.split('\n').slice(2,-1),base={format:'xyz',charge:0,multiplicity:1}
  check(rows.length===v.a.atom_count+v.b.atom_count&&rows.length<=24)
  const systems=[{...base,name:'复合物 AB',role:'complex',fragments:v.fragments,text:v.xyz}]
  for(const [i,group] of v.fragments.entries()) {
    const label=i?'B':'A'
    const text=[group.length,`MolWeave fragment ${label} (Angstrom) charge=0 multiplicity=1`,
      ...group.map(j=>rows[j-1]),''].join('\n')
    systems.push({...base,name:'片段 '+label,role:'fragment',text,fragments:[]})
  }
  if(receipt!==undefined) {
    check(receipt.direction===neutralDirection&&Array.isArray(receipt.systems)&&receipt.systems.length===3)
    for(const [i,{fragments,...fields}] of systems.entries()) {
      const s=receipt.systems[i]
      check(same(s,fields)&&sameData(s.fragments,fragments))
    }
  }
  return draftFrom({name:`${v.a.formula} 与 ${v.b.formula} · 双片段`,direction:neutralDirection,solvent:'',systems})
}

export function assemblyDraft(v,goal,receipt) {
  check(Object.hasOwn(goals,goal)&&(goal!=='water'||v.water_pair))
  if(receipt!==undefined) check(same(receipt,{xyz:v.xyz,xyz_sha256:v.xyz_sha256,role:'complex',format:'xyz',
    charge:0,multiplicity:1,water_pair:v.water_pair})&&sameData(receipt.fragments,v.fragments))
  if(goal==='neutral') return neutralDraft(v,receipt)
  const name=v.water_pair?'水二聚体':'双片段模型'
  return draftFrom({name,direction:goals[goal],solvent:'',systems:[
    {name,role:'complex',format:'xyz',charge:0,multiplicity:1,fragments:v.fragments,text:v.xyz}
  ]})
}

function source(side,systems) {
  const upper=side.toUpperCase(),id='asm-'+side
  const choices=systems.map((s,i)=>{
    const issue=draftIssue(s)
    return `<option value="${i}" ${issue?'disabled':''}>${i+1} · ${esc(s.name||'未命名')}${issue?'（'+issue+'）':''}</option>`
  }).join('')
  return `<section class="asm-card stack">
    <div class="row between wrap"><h3>${upper} · ${side==='a'?'固定原位':'平移与旋转'}</h3>
      <button type="button" class="text" id="${id}-read">${icon('folder')}读 .xyz 文件</button>
      <input id="${id}-file" type="file" accept=".xyz" hidden></div>
    <select id="${id}-source" aria-label="${upper} 的 XYZ 来源">
      <option value="">取自当前草稿…</option>
      ${side==='b'?'<option value="copy">复制 A 当前的 XYZ</option>':''}${choices}</select>
    <textarea id="${id}-text" aria-label="片段 ${upper} 的 XYZ" aria-describedby="${id}-note" rows="6" autocomplete="off" spellcheck="false" autocapitalize="off" placeholder="或粘贴单帧 XYZ，保留原子数与注释行"></textarea>
    <small id="${id}-note">${side==='a'?'可选择已带入草稿的 PubChem 结构。':'同一种分子可复制 A，之后两份分别编辑。'}</small>
  </section>`
}

function shell(systems) {
  return `<section id="asm" class="stack">
    <div id="asm-status" role="status" tabindex="-1"></div>
    <div id="asm-pending" hidden class="row between wrap"><span>正在本机核对…</span>
      <button type="button" id="asm-cancel" class="outline">取消</button></div>
    <div id="asm-input" class="stack">
      <div class="row between wrap"><h3 tabindex="-1" id="asm-start">1 / 2　准备两份单体 XYZ</h3>
        <div class="row wrap">
          <button type="button" id="asm-example" class="outline">填入水二聚体示例</button>
          <button type="button" id="asm-ethanol" class="outline">填入水与乙醇示例</button>
        </div></div>
      <p>仅限非周期、普通非生物小分子。每份应是完整含氢的稳定中性闭壳层单重态，坐标用 Å。只在本机处理，不改项目。</p>
      <div class="asm-columns">${sides.map(s=>source(s,systems)).join('')}</div>
      <div class="row between wrap"><small>每份 2–64 个原子，UTF-8 至多 32 KiB。编辑框改动后以框内文本为准。</small>
        <button type="button" id="asm-inspect" class="primary" disabled>检查两份 XYZ ${icon('right',16)}</button></div>
      <details><summary>水与乙醇怎么摆放？</summary><p>示例已将乙醇 O1 → C2 朝向 +X。两边都选 O1，保持原方向，先试 2.9 Å。用自己的 XYZ 时请按实际编号选氧，检查最近接触。预览后可选「两个中性分子」准备反平衡计算，也可另走距离序列。反平衡限水或饱和无环醇、醚、烷烃，分子式不同且至少一片含氧，仅 H/C/O、显式全氢，合计最多 24 个原子。</p></details>
    </div>
    <div id="asm-position" hidden class="stack"></div>
  </section>`
}

const atoms=(s,exclude)=>s.atoms.filter(a=>a.index!==exclude).map(a=>option(a.index,atomLabel(a))).join('')
function controls(v) {
  return `<div class="row between wrap"><h3 id="asm-place" tabindex="-1">2 / 2　摆放与核对</h3>
    <button type="button" id="asm-back" class="text">返回修改 XYZ</button></div>
  <div class="asm-layout">
    <div id="asm-controls" class="stack">
      <p>片段内部各从 1 编号。先核实电子态，再选两枚锚原子。</p>
      ${sides.map(side=>{
        const name=side.toUpperCase(),s=v[side]
        return `<section class="asm-card stack">
          <div class="row between wrap"><strong>${name} · ${esc(s.formula)}</strong>
            <small>${s.atom_count} 原子 · 按中性计 ${s.electrons} 电子</small></div>
          <label class="check"><input type="checkbox" autocomplete="off" id="asm-confirm-${side}">我确认 ${name} 用 Å、电荷 0、多重度 1</label>
          <label class="asm-line"><span>${name} 锚原子</span><select id="asm-anchor-${side}">${atoms(s)}</select></label>
        </section>`
      }).join('')}
      <label class="asm-line"><span>A → B 方向</span><select id="asm-direction">
        ${axes.map(k=>option(k,axisLabel(k))).join('')}<option value="atom">沿 A 内两原子</option></select></label>
      <label class="asm-line" hidden id="asm-from-line"><span>指向 A 锚的起点</span><select id="asm-from"></select></label>
      <label class="asm-line"><span>目标锚距 (Å)</span><input type="number" min="1" max="20" step="any" value="2.9" id="asm-distance"></label>
      <label class="asm-line"><span>B 的初始朝向</span><select id="asm-align"></select></label>
      <label class="asm-line"><span>再绕正轴扭转 (°)</span><input type="number" min="-180" max="180" step="any" value="0" id="asm-twist"></label>
      <small>锚距 1–20 Å。扭转 −180° 到 +180°，正角按右手定则。</small>
      <div id="asm-axis" aria-live="polite"></div>
      <button type="button" id="asm-preview" class="primary" disabled>预览双片段</button>
    </div>
    <div id="asm-result" class="stack"></div>
  </div>`
}

function pairLabel(v,key) {
  const p=v[key],a=atomLabel(atom(v,'a',p.a)),b=atomLabel(atom(v,'b',p.b)),anchor=key==='anchor'
  return `<button type="button" class="asm-pair stack" id="asm-${key}" aria-pressed="${anchor}">
    <strong>${anchor?'实际锚距':'最近接触'} · ${p.distance.toFixed(5)} Å</strong>
    <span>A ${a} ${anchor?'→':'↔'} B ${b}　全局 ${p.global_a}、${p.global_b}</span></button>`
}

function previewHTML(v) {
  const n=v.a.atom_count,different=v.nearest.a!==v.anchor.a||v.nearest.b!==v.anchor.b
  return `<div class="row between wrap"><h3 id="asm-view" tabindex="-1">组合预览 · ${n+v.b.atom_count} 原子</h3>
      <div class="row wrap"><button type="button" id="asm-edit" class="text">返回调间距</button>
        <button type="button" id="asm-next" class="text">新草稿或下载 ${icon('down',14)}</button></div></div>
    <div id="asm-model">${sceneHTML()}</div>
    <small>全局编号　A 1–${n}　B ${n+1}–${n+v.b.atom_count}　·　点读数切换标记，拖动或用方向键旋转。</small>
    <div class="asm-columns">${pairLabel(v,'anchor')}${pairLabel(v,'nearest')}</div>
    <p>${v.parameters.from_a?'金色圈标出方向起点 A '+atomLabel(atom(v,'a',v.parameters.from_a))+'。':''}${different?'最近对与锚对不同。':'锚对也是最近对。'}读数取自三维坐标。图中箭头标方向，虚线标接触，投影可重叠。</p>
    ${warnings(v.warnings)}
    <details id="asm-proof"><summary>组合 XYZ、来源与变换参数</summary>
      <pre tabindex="0">${esc(v.xyz)}</pre>
      <p>SHA-256（UTF-8）</p>${['a','b','xyz'].map(k=>`<code>${k.toUpperCase()}　${k==='xyz'?v.xyz_sha256:v[k].sha256}</code>`).join('')}
      <p>单位轴 ${v.axis.join(' / ')}。B 的旋转行列式 ${v.transform.determinant}，片段内距离最大变化 ${v.transform.max_internal_error} Å。完整矩阵见模型包。</p></details>
    <section class="asm-card stack">
      <label for="asm-route"><strong>下一步 · 带到新气相草稿</strong></label>
      <select id="asm-route"><option value="">选择研究方向…</option>
        ${v.neutral_cp?.available===true&&!v.water_pair?option('neutral','两个中性分子 · 反平衡相互作用'):''}
        ${v.water_pair?option('water','水二聚体 · 反平衡路线'):''}
        ${option('scan','GFN2-xTB · 刚性片段间距离序列')}${option('manual','留空，稍后自填方向')}</select>
      ${!v.water_pair&&v.neutral_cp?.available===false?`<small>双中性反平衡暂不可用。${esc(v.neutral_cp.reason)}</small>`:''}
      <div id="asm-target" class="stack" hidden></div>
    </section>
    <details id="asm-export" class="asm-card"><summary>下载独立模型 ZIP</summary>
      <div class="stack"><label class="check"><input id="asm-zip-ok" type="checkbox" autocomplete="off">我确认导出两份原始 XYZ（含注释）、组合坐标、编号、来源与摆放参数。分享前请核对隐私。</label>
      <button type="button" class="outline" id="asm-download" disabled>${icon('download')}下载模型 ZIP</button></div></details>`
}

function draftHTML(v,key,count) {
  const draft=assemblyDraft(v,key),s=draft.systems[0]
  const next={
    neutral:'生成方案后手选 PBE0/def2-SVP。PySCF 将用同一组坐标算 5 次气相单点，运行另行授权。',
    water:'生成方案后另选 PBE0/def2-SVP，核对两个水片段和 PySCF 反平衡输入。',
    scan:'另选 GFN2-xTB，进入距离序列。用全局编号重选两锚并核对各帧接触，只比较固定取向的总能与力。'+
      (v.water_pair&&v.a.atoms[0].element==='O'&&v.b.atoms[0].element==='O'&&v.anchor.global_a===1&&v.anchor.global_b===4?'示例可试 O1 / O4、2.6–3.8 Å、7 点。':''),
    manual:'在“体系与机理”补充方向后再生成方案。'
  }
  return `<p>${s.name}${key==='neutral'?'':' · 复合物'} · 气相 · 电荷 0 · 多重度 1<br>原子分组 ${s.fragments}<br>方向　${draft.direction||'留空'}</p>
    ${key==='neutral'?`<div id="asm-references">
      <strong>共 3 套 XYZ · 原位参照不单独优化</strong>
      ${draft.systems.slice(1).map((ref,i)=>`<details>
        <summary>${ref.name} · ${esc(i?v.b.formula:v.a.formula)} · 电荷 0 · 多重度 1</summary>
        <small>按全局 ${v.fragments[i].join('、')} 原序截取组合坐标（Å）</small>
        <pre tabindex="0">${esc(ref.text)}</pre></details>`).join('')}
      </div>`:''}
    <small>${next[key]} 仍须满足原有体系与引擎限制。</small>
    <label class="check"><input id="asm-draft-ok" type="checkbox" autocomplete="off">我确认用上方模型替换原草稿的 ${count} 套体系、名称、方向和环境。可在下次编辑前撤销。不会改动项目、建项或计算。</label>
    <button type="button" class="primary" id="asm-apply" disabled>带入新草稿</button>`
}

// Screen-space arrow for the two chosen global indices. No contact is inserted
// into the inferred intramolecular bond list or used for a measurement.
function drawGuide(ctx,points,p,arrow,from) {
  const a=points[p.global_a-1],b=points[p.global_b-1],dx=b.x-a.x,dy=b.y-a.y
  const len=Math.hypot(dx,dy)
  ctx.save()
  if(from) {
    const start=points[from-1]
    ctx.lineWidth=2
    ctx.strokeStyle='#b57912'
    ctx.beginPath()
    ctx.arc(start.x,start.y,start.r+3,0,2*Math.PI)
    ctx.stroke()
    if(arrow) {
      ctx.setLineDash([2,3])
      ctx.beginPath()
      ctx.moveTo(start.x,start.y)
      ctx.lineTo(a.x,a.y)
      ctx.stroke()
      ctx.setLineDash([])
    }
  }
  ctx.translate(a.x,a.y)
  ctx.rotate(Math.atan2(dy,dx))
  ctx.lineWidth=2.5
  ctx.strokeStyle=ctx.fillStyle='#00756d'
  ctx.beginPath()
  ctx.arc(0,0,a.r+3,0,2*Math.PI)
  ctx.stroke()
  if(len>40) {
    const start=Math.min(a.r+3,len*.25),end=len-Math.min(b.r+3,len*.25)
    if(!arrow) ctx.setLineDash([4,5])
    ctx.beginPath()
    ctx.moveTo(start,0)
    ctx.lineTo(arrow?end-8:end,0)
    ctx.stroke()
    ctx.setLineDash([])
    if(arrow) {
      ctx.beginPath()
      ctx.moveTo(end,0)
      ctx.lineTo(end-10,-5)
      ctx.lineTo(end-10,5)
      ctx.fill()
    }
  }
  ctx.strokeStyle='#6055a5'
  ctx.beginPath()
  ctx.arc(len,0,b.r+3,0,2*Math.PI)
  ctx.stroke()
  ctx.restore()
}

export function assemblyController({state,api,dialog,downloadPath,editSystems}) {
  let c
  const get=id=>$('#asm-'+id,c.root)
  const live=()=>c?.modal.open&&c.root.isConnected&&state.boot===c.boot&&state.step===0&&
    state.project===c.project&&state.project?.selected_plan_id===c.plan&&state.project?.updated_at===c.updated&&
    state.active===c.index&&state.draftOrigin===c.origin&&state.draft===c.draft&&same(c.draft,c.fields)&&
    c.draft.systems.length===c.systems.length&&c.systems.every((s,i)=>same(c.draft.systems[i],s))
  const fresh=()=>!c.view||Date.now()<c.until&&performance.now()<c.deadline
  const discard=(id,boot)=>{
    if(isId(id)&&boot===state.boot) api(endpoint+'discard',{preview_id:id}).catch(()=>{})
  }
  function status(text='',error=false) {
    get('status').textContent=text
    get('status').classList.toggle('asm-error',error)
    if(text) get('status').focus()
  }
  function drop() {
    clearTimeout(c.timer)
    discard(c.view?.preview_id,c.boot)
    c.view=c.input=null
    c.scene?.destroy()
    c.scene=null
    if(c.info) get('result').innerHTML=`<div class="asm-wait">
      <strong>A 固定　→　B 移动</strong>
      <p>把 B 锚放到目标位置，按所选方向摆正，再绕轴扭转。只做刚体变换，保留两个片段内部几何和原子次序。</p>
      <p>预览后请对照锚距和最近接触，再下载模型或带入新草稿。</p></div>`
  }
  const missingSide=()=>sides.find(side=>c[side]?.oversize||!c[side]?.raw.trim())
  function refresh() {
    const busy=!!c.op
    get('pending').hidden=!busy
    get('input').inert=get('position').inert=busy||!!c.prompt
    get('inspect').disabled=!!missingSide()
    if(c.info) get('preview').disabled=sides.some(side=>!get('confirm-'+side).checked)||!!c.view
    if(c.view) {
      get('download').disabled=!get('zip-ok').checked
      if(get('apply')) get('apply').disabled=!get('draft-ok').checked
    }
  }
  function cancel(message,error=false) {
    c.op?.abort()
    c.op=null
    drop()
    refresh()
    status(message,error)
  }
  function destroy() {
    if(!c) return
    c.op?.abort()
    drop()
    c.modal.removeEventListener('cancel',c.collapse,true)
    c.root.onclick=c.root.oninput=c.root.onchange=null
    c.root.replaceChildren()
    c=null
  }
  function back() {
    drop()
    c.info=null
    get('position').replaceChildren()
    get('position').hidden=true
    get('input').hidden=false
    status()
    refresh()
    get('start').focus()
  }
  function write(side,raw,note,file) {
    const field=get(side+'-text')
    field.value=raw
    field.removeAttribute('aria-invalid')
    c[side]={raw,shown:field.value,file}
    get(side+'-note').textContent=note
  }
  function replace(entries) {
    const affected=Object.keys(entries)
    const commit=()=>{
      for(const s of affected) write(s,...entries[s])
      status()
      refresh()
      const empty=missingSide()
      get(empty?empty+'-text':'inspect').focus()
    }
    const filled=affected.filter(s=>c[s]?.raw)
    if(!filled.length) return commit()
    c.prompt=commit
    const block=document.createElement('div')
    block.className='row wrap'
    block.id='asm-replace'
    block.innerHTML=`<p>替换工具内 ${filled.join('、').toUpperCase()} 已填的 XYZ？原研究草稿保持不变。</p>
      <button type="button" id="asm-yes" class="outline">替换</button>
      <button type="button" id="asm-no" class="text">保留原输入</button>`
    get('input').before(block)
    refresh()
    get('no').focus()
  }
  function sourceChoice(side,target) {
    const key=target.value
    target.value=''
    if(!key) return
    if(side==='b'&&key==='copy') {
      if(c.a?.oversize||!c.a?.raw.trim()) return status('请先填好 A（至多 32 KiB），再复制到 B。',true)
      replace({b:[c.a.raw,'复制自 A，后续分别编辑']})
    } else {
      const s=c.draft.systems[Number(key)]
      if(!s||draftIssue(s)) return status('这份草稿暂不能作为单体，请核对格式、片段和电子态。',true)
      replace({[side]:[s.text,'取自草稿第 '+(Number(key)+1)+' 套 XYZ']})
    }
  }
  function options() {
    const num=id=>Number(get(id).value),direction=get('direction').value
    return {a:get('confirm-a').checked,b:get('confirm-b').checked,anchor_a:num('anchor-a'),anchor_b:num('anchor-b'),
      direction,distance:get('distance').valueAsNumber,twist:get('twist').valueAsNumber,
      from_a:direction==='atom'?num('from'):null,align_b:num('align')||null}
  }
  function guide(changed) {
    const {anchor_a,anchor_b,direction}=options()
    const a=atomLabel(atom(c.info,'a',anchor_a)),b=atomLabel(atom(c.info,'b',anchor_b))
    if(!changed||changed==='asm-anchor-a') get('from').innerHTML=atoms(c.info.a,anchor_a)
    if(!changed||changed==='asm-anchor-b') get('align').innerHTML=option('','保持原方向')+
      c.info.b.atoms.filter(t=>t.index!==anchor_b).map(t=>option(t.index,b+' → '+atomLabel(t)+' 对齐正轴')).join('')
    get('from-line').hidden=direction!=='atom'
    const start=direction==='atom'?'A '+atomLabel(atom(c.info,'a',Number(get('from').value)))+' → ':axisLabel(direction)+'　'
    const align=Number(get('align').value)
    const tail=align?' → B '+atomLabel(atom(c.info,'b',align)):''
    get('axis').textContent='正轴　'+start+'A '+a+' → B '+b+tail
  }
  function highlight(key) {
    const {scene,view}=c,p=view[key]
    scene.root.querySelector('[data-act=rotate]').click()
    scene.data.anchors=[p.global_a-1,p.global_b-1]
    scene.drawGuide=(ctx,points)=>drawGuide(ctx,points,p,key==='anchor',view.parameters.from_a)
    for(const id of ['anchor','nearest']) get(id).setAttribute('aria-pressed',String(id===key))
    scene.request()
  }
  function show(v,model,input) {
    c.view=v
    c.input=input
    const ms=v.expires_in*1000,session=c
    c.until=Date.now()+ms
    c.deadline=performance.now()+ms
    c.timer=setTimeout(()=>{if(c===session&&c.view===v) cancel(expired,true)},ms)
    get('result').innerHTML=previewHTML(v)
    const root=$('.scene',get('model'))
    $('[data-act=saveImage]',root).remove()
    $('canvas',root).setAttribute('aria-describedby','asm-axis asm-anchor asm-nearest')
    c.scene=new Scene(root)
    c.scene.set(model,'','','')
    highlight('anchor')
  }
  function text() {
    for(const side of sides) {
      if(!c[side]||get(side+'-text').value!==c[side].shown) throw Error('输入已有变化，请返回重新检查 XYZ。')
    }
    return {a:c.a.raw,b:c.b.raw}
  }
  async function recheck(session,original) {
    for(const side of sides) {
      const {file}=session[side]
      if(file&&await readAssemblyFile(file)!==original[side]) throw Error('原文件已变化。请返回并重新选择。')
    }
  }
  async function run(action,file) {
    const session=c,task=new AbortController(),current=()=>session===c&&c.op===task
    const post=(path,payload,attachment=false)=>api(endpoint+path,payload,attachment,task.signal)
    let ticket,part=''
    c.op=task
    status()
    refresh()
    get('cancel').focus()
    try {
      if(action==='a'||action==='b') {
        const raw=await readAssemblyFile(file)
        if(!current()) return
        if(!live()) throw Error(expired)
        c.op=null
        replace({[action]:[raw,'已读本机 XYZ，未编辑时保留原文件字节',file]})
        return
      }
      const {info,view}=c,original=text(),input=info?assemblyInput(original,options()):null
      for(const side of sides) checkSize(original[side])
      const goal=view?get('route').value:null
      const valid=()=>{
        if(!live()||!fresh()||!same(text(),original)||info!==c.info||view!==c.view||
          info&&!sameData(assemblyInput(text(),options()),input)||
          view&&(!sameData(input,c.input)||goal!==get('route').value)) throw Error(expired)
      }
      await recheck(session,original)
      if(!current()) return
      valid()
      let next
      if(!info) {
        const result={}
        for(const side of sides) {
          part='片段 '+side.toUpperCase()+' · '
          const res=await post('inspect',{xyz:original[side]})
          if(!current()) return
          await verifyMonomer(res,original[side])
          if(!current()) return
          valid()
          result[side]=res
        }
        c.info=result
        get('input').hidden=true
        get('position').hidden=false
        get('position').innerHTML=controls(result)
        guide()
        drop()
        next=get('place')
      } else if(action==='preview') {
        const v=await post('preview',input)
        ticket=v.preview_id
        if(!current()) return
        const model=await verifyAssembly(v,input,info)
        if(!current()) return
        valid()
        show(v,model,input)
        ticket=null
        next=get('view')
      } else {
        const apply=action==='apply',approval=get(apply?'draft-ok':'zip-ok')
        check(view&&approval?.checked)
        const payload={input,preview_id:view.preview_id,xyz_sha256:view.xyz_sha256,confirmed:true}
        const path=apply&&goal==='neutral'?'neutral':action
        const data=await post(path,payload,apply?false:{attachment:filename})
        if(!current()) return
        if(!apply) check(data instanceof Blob&&data.size>22&&await data.slice(0,4).text()==='PK\u0003\u0004')
        if(!current()) return
        await recheck(session,original)
        if(!current()) return
        valid()
        check(approval.checked)
        approval.checked=false
        if(apply) {
          check(data)
          const draft=assemblyDraft(view,goal,data)
          c.view=null // consumed
          editSystems('双片段已带入，可在下一次编辑前撤销',()=>{
            state.draft=draft
            state.draftOrigin=null
            state.active=0
          })
          $('[data-system=name]').focus()
          return
        }
        const url=URL.createObjectURL(data)
        try {downloadPath(url,filename)}
        finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      }
      c.op=null
      refresh()
      if(next) {
        next.focus()
        next.scrollIntoView({block:'nearest'})
      } else status('已请求下载模型 ZIP。带入新草稿仍须单独确认。')
    } catch(e) {
      if(current()) cancel(part+(e.httpStatus===409?expired:e.message||bad),true)
    } finally {
      if(ticket) discard(ticket,session.boot)
    }
  }


  function click(e) {
    const button=e.target.closest('button')
    if(!button||button.disabled||!button.id.startsWith('asm-')) return
    const key=button.id.slice(4)
    if(key==='cancel') return cancel('已取消本次操作。请重新核对。')
    if(c.op) return
    if(!live()) return cancel('原草稿或项目已变化，请关闭后重新打开。',true)
    if(!fresh()) return cancel(expired,true)
    if(c.prompt) {
      const replaceNow=c.prompt
      get('replace').remove()
      c.prompt=null
      refresh()
      if(key==='yes') replaceNow()
      else get('start').focus()
      return
    }
    if(!c.info) {
      if(key==='ethanol') return replace({a:[waterExample.a,'水 A · 教学初猜'],b:[ethanol,'乙醇 B · 教学初猜']})
      if(key==='example') return replace({a:[waterExample.a,'水 A · 教学初猜'],b:[waterExample.b,'水 B · 教学初猜']})
      if(key==='a-read'||key==='b-read') get(key[0]+'-file').click()
      if(key==='inspect') return run(key)
      return
    }
    if(key==='back') return back()
    if(key==='preview'&&!c.view) return run(key)
    if(!c.view) return
    if(key==='anchor'||key==='nearest') return highlight(key)
    if(key==='edit') return get('distance').focus()
    if(key==='next') {
      get('route').focus()
      get('route').scrollIntoView({block:'center'})
      return
    }
    if(key==='apply'||key==='download') return run(key)
  }
  function input(e) {
    e.stopPropagation()
    if(e.target.type==='file'||e.target.tagName==='SELECT') return
    const side=sides.find(s=>e.target===get(s+'-text'))
    if(side) {
      if(c.op) cancel()
      if(c.info) back()
      const raw=e.target.value,oversize=raw.length>limit||size(raw)>limit
      c[side]={raw,shown:raw,oversize}
      e.target.setAttribute('aria-invalid',String(oversize))
      get(side+'-note').textContent=oversize?'超过 32 KiB，请检查原子数和注释。':'手动输入 · 按当前 UTF-8 文本核对'
      status()
      refresh()
    } else if(e.target.closest('#asm-controls')) update(e.target)
  }
  function update(target) {
    if(c.op) cancel()
    status()
    if(c.view) drop()
    guide(target.id)
    refresh()
  }
  function change(e) {
    e.stopPropagation()
    const target=e.target
    // A file chosen via the keyboard can blur a just-edited textarea.
    // Its change event reports the same value as the earlier input event.
    if(target.tagName==='TEXTAREA'||target.type==='number') return
    if(c.op) cancel()
    if(!live()||!fresh()) return cancel(expired,true)
    if(!c.info) {
      for(const side of sides) {
        if(target===get(side+'-source')) return sourceChoice(side,target)
        if(target===get(side+'-file')) {
          const file=target.files[0]
          target.value=''
          if(file) return run(side,file)
        }
      }
    } else if(target.closest('#asm-controls')) update(target)
    else if(c.view) {
      if(target===get('route')) {
        get('target').hidden=!target.value
        get('target').innerHTML=target.value?draftHTML(c.view,target.value,c.systems.length):''
        get('zip-ok').checked=false
      }
      refresh()
    }
  }
  function open(trigger) {
    if(c||state.step!==0||!trigger?.isConnected||document.querySelector('dialog[open]')) return
    dialog('搭建双片段',shell(state.draft.systems),'gm-modal gm-wide asm-modal')
    const root=$('#asm'),modal=root.closest('dialog')
    c={root,modal,trigger,project:state.project,updated:state.project?.updated_at,plan:state.project?.selected_plan_id,
      boot:state.boot,draft:state.draft,index:state.active,origin:state.draftOrigin,fields:{...state.draft},
      systems:state.draft.systems.map(s=>({...s}))}
    c.collapse=e=>{
      const expand=$('.scene.expanded [data-act=expand]',root)
      if(e.target!==modal||!expand) return
      e.preventDefault()
      e.stopImmediatePropagation()
      expand.click()
      expand.focus()
    }
    modal.addEventListener('cancel',c.collapse,true)
    root.onclick=click
    root.oninput=input
    root.onchange=change
    get('example').focus()
  }
  return {open,destroy,get trigger(){return c?.trigger}}
}
