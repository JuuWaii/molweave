import { esc, option, icon, btn, tool } from './ui.js'
import { siteExample } from './site-energy.js'
import { liCpDirection } from './li-cp.js'
import { sceneHTML, legend, draftXYZ } from './scene.js'

export const formats = {description:'文字描述',xyz:'XYZ',smiles:'SMILES',pdb:'PDB',cif:'CIF',poscar:'POSCAR'}
export const roles = {primary:'主体',complex:'复合物',fragment:'片段',reactant:'反应物',product:'产物',ts:'过渡态',reference:'参照物',surface:'表面',adsorbate:'吸附物',bulk:'体相',polymer:'聚合物',macromolecule:'大分子'}
const examples = {
  description:'可先描述体系、环境或构型，无需坐标即可比较建模路线。',
  xyz:'第一行原子数，第二行注释，随后每行填写元素和 x y z 坐标（Å）',
  smiles:'例如 CCO。生成的三维结构仅为初猜。',
  pdb:'粘贴完整 PDB 文本，或选择文件',
  cif:'粘贴包含晶胞参数与原子位置的 CIF',
  poscar:'粘贴含晶格、元素及原子坐标的 POSCAR'
}
export const directions = [
  '非共价作用与氢键结合能','吸附能与界面相互作用','反应路径、过渡态与 IRC','电子结构与电荷分布',
  '红外与拉曼光谱','激发态与紫外可见光谱','几何优化与振动频率','构象热力学与布居','溶剂化自由能',
  '自由基与自旋密度','过渡金属配位与自旋态','多分子簇的相互作用','聚合物与大体系构象采样',
  '周期材料与表面性质','聚合物玻璃化温度','NBO、QTAIM 与 NCI 分析','反应速率与同位素效应',
  '界面润湿与接触角','径向分布函数 RDF','酸解离常数 pKa','氧化还原电位','激发态发光',
  '离子输运与扩散','生物大分子的静态物化性质',
  '聚醚与锂离子配位 · GFN2-xTB 固定构型单点能与原子力初筛',
  'GFN2-xTB 气相与 ALPB 隐式溶剂配对单点对照',
  '单锂含氧簇 · 气相固定几何单点复算',liCpDirection
]
const opts = (items,value)=>Object.entries(items).map(([key,name])=>option(key,name,value)).join('')
export const blankSystem = () => ({name:'',format:'description',role:'primary',text:'',fragments:'',charge:'',multiplicity:''})
// XYZ cannot preserve the source connection table. Keep only a local veto
// on reusing a known charged or multicomponent record as a neutral monomer.
// No imported metadata, inferred state or extra fields enter project payloads.
const incompatibleSources=new WeakSet()
export const incompatibleSource=s=>incompatibleSources.has(s)
export function importedXYZ(name,text,record) {
  const system={...blankSystem(),name,format:'xyz',text}
  if(record.formal_charge!==0||record.fragment_count!==1) incompatibleSources.add(system)
  return system
}
export function duplicateSystem(s) {
  const copy={...s,name:s.name.slice(0,123)+' 副本'}
  if(incompatibleSource(s)) incompatibleSources.add(copy)
  return copy
}
export function draftFrom(p) {
  if(!p) return {name:'',direction:'',solvent:'',systems:[blankSystem()]}
  const systems=p.systems.map(s=>({
    name:s.name,role:s.role,format:s.format,text:s.text,charge:String(s.charge??''),multiplicity:String(s.multiplicity??''),
    fragments:(s.fragments||[]).map(f=>f.join(',')).join(' | ')
  }))
  return {name:p.name,direction:p.direction,solvent:p.solvent,systems}
}
function whole(number,min,field) {
  if(number==='') return null
  const n=Number(number)
  if(!Number.isInteger(n)||n<min||n>999) throw Error(`${field}需为 ${min} 至 999 的整数，未知时可留空。`)
  return n
}
// Compact ranges are a drafting aid only. The API still receives one-based lists.
export function fragmentGroups(text,name) {
  if(!text.trim()) return []
  const seen=new Set()
  const groups=text.split(/[|｜;；]/)
  if(groups.length>128) throw Error(`「${name}」最多可分为 128 个片段。`)
  return groups.map(group=>{
    const atoms=[]
    for(const value of group.trim().split(/[\s,，]+/)) {
      const range=/^([1-9]\d{0,5})(?:[-–]([1-9]\d{0,5}))?$/.exec(value)
      const start=Number(range?.[1]),end=Number(range?.[2]??start)
      if(!range||start>end||end>100000) throw Error(`请检查「${name}」的片段划分。原子序号从 1 起算，范围请按升序填写，如 1-6。`)
      for(let i=start;i<=end;i++) {
        if(seen.has(i)) throw Error(`「${name}」的原子 ${i} 在片段中重复，请核对。`)
        atoms.push(i)
        seen.add(i)
      }
    }
    return atoms
  })
}
export const structureFormat=(filename,fallback='description')=>{
  if(/^POSCAR(?:\.|$)|^CONTCAR(?:\.|$)/i.test(filename)) return 'poscar'
  const type=filename.split('.').at(-1).toLowerCase()
  return ({smi:'smiles',vasp:'poscar',txt:'description'})[type]||
    (Object.hasOwn(formats,type)?type:fallback)
}
const signed=value=>value===''?'未知':Number(value)>0?'+'+value:value
export function systemOverview(draft,active) {
  const systems=draft.systems
  const full=systems.length>=8
  return `<div class="stack">
    <p>每一行代表一套独立输入。研究一个复合物时，请把各片段放在同一套相对坐标中。另列的单体可作为参照，不会自动拼合。</p>
    <div class="system-list">${systems.map((s,i)=>`<div class="row between">
      <div><strong>${i+1}　${esc(s.name||'未命名体系')}</strong> ${i===active?'<span class="badge">当前</span>':''}
      <small>${esc(roles[s.role])} · ${esc(formats[s.format])} · 总电荷 ${esc(signed(s.charge))} · 多重度 ${esc(s.multiplicity||'未知')}</small></div>
      <div class="row">${btn('duplicate','复制','','text',`data-i="${i}" ${full?'disabled':''}`)}${btn('editSystem','编辑','edit','outline',`data-i="${i}"`)}</div>
    </div>`).join('')}</div>
    <small>已使用 ${systems.length} / 8 个位置。批量导入按文件新增体系，支持 XYZ、SMILES、PDB、CIF 和 POSCAR。MOL / SDF 和 Gaussian 输入（.gjf / .com）请单独选一份文件。导入后逐项检查角色、电荷和自旋，未知可留空。</small>
    <div class="row end">${btn('add','添加空白体系','plus','outline',full?'disabled':'')}${btn('batch','批量导入','upload','primary',full?'disabled':'')}</div>
  </div>`
}
export function payload(draft) {
  const systems=draft.systems.map((s,i)=>{
    const name=s.name.trim()
    if(!name) throw Error(`请填写第 ${i+1} 个体系的名称。`)
    if(s.format!=='description'&&!s.text.trim()) throw Error(`请为「${name}」输入结构，或改用文字描述。`)
    const charge=whole(s.charge,-999,'总电荷')
    const multiplicity=whole(s.multiplicity,1,'自旋多重度')
    const fragments=fragmentGroups(s.fragments,name)
    return {...s,name,charge,multiplicity,fragments}
  })
  const direction=draft.direction.trim()
  if(!direction) throw Error('请填写研究方向，或从常见方向中选择。')
  return {name:draft.name.trim()||systems[0].name,direction,solvent:draft.solvent.trim(),systems}
}
export function systemTabs(systems,active,editable=false) {
  if(!editable && systems.length<2) return ''
  return `<div class="tabs systems">${systems.map((s,i)=>btn('system',esc(s.name||`体系 ${i+1}`),'',active===i?'active':'',`data-i="${i}" aria-pressed="${i===active}"`)).join('')}
    ${editable&&systems.length<8?tool('add','添加体系','plus'):''}</div>`
}
function numeric(field,title,value,min) {
  return `<label>${title}<span class="numeric">
    <input type="number" data-system="${field}" min="${min}" max="999" value="${esc(value)}" placeholder="未知" aria-label="${title}">
    ${tool('decrease','减少'+title,'minus')}${tool('increase','增加'+title,'plus')}</span></label>`
}
// These tools are independent of project creation. A native disclosure keeps
// every original button discoverable to both the finder and study routes.
const fileTools=`<details id="start-tools">
    <summary>文件工具 <span>构型路径、Gaussian、轨迹、CUBE 与归档</span></summary>
    <section><h2>Gaussian 输入与日志</h2>
      <div class="rdf-direct">
        ${btn('g09InputOpen','读取 Gaussian 输入','file','text','aria-haspopup="dialog" title="从 .gjf / .com 读入笛卡尔坐标、电荷和多重度"')}
        ${btn('g09OptOpen','读取 Gaussian 优化','layers','text','aria-haspopup="dialog"')}
        ${btn('g09ModesOpen','读取 Gaussian 振动','profile','text','aria-haspopup="dialog"')}
        ${btn('g09CombinedOpen','读取 Gaussian 连算','next','text','aria-haspopup="dialog" title="一份 Opt Freq 日志"')}
        ${btn('g09PairOpen','核对优化与频率','swap','text','aria-haspopup="dialog"')}
        ${btn('g09ThermoOpen','核对 Gaussian 热化学','ruler','text','aria-haspopup="dialog"')}
      </div>
    </section>
    <section><h2>构型路径、周期轨迹与体数据</h2>
      <div class="rdf-direct">
        ${btn('pathSeed','准备构型路径','orbit','text','aria-haspopup="dialog" title="从两个 XYZ 核对逐帧几何，可试甲酸或正丁烷，检查本机 NEB 预算和峰顶曲率"')}
        ${btn('periodicRdfOpen','周期径向分布','cube','text','aria-haspopup="dialog"')}
        ${btn('lammpsMsdOpen','LAMMPS 均方位移','profile','text','aria-haspopup="dialog"')}
        ${btn('mrcOpen','CUBE 三维读图 · 转 MRC 给 PyMOL','layers','text mrc-direct','aria-haspopup="dialog"')}
      </div>
    </section>
    <section><h2>只读核对收到的文件</h2>
      <div class="report-tools rdf-direct">
        ${btn('reportCheck','核对报告 ZIP','archive','text','aria-haspopup="dialog" title="只读核对收到的机理谱完整报告，无需项目"')}
        ${btn('pathReplay','核对两侧松弛 ZIP / 末态频率','orbit','text','aria-haspopup="dialog" title="核对两侧松弛 ZIP 或末态频率 ZIP，重放原始 path-descent.zip 或 path-minima.zip 并保存 SVG"')}
        ${btn('bibFiles','核对两份书目','book','text','aria-haspopup="dialog" title="原交付与修改版，支持 ENW、RIS、CSL-JSON"')}
        ${btn('screeningReceive','核对检索与筛读','book','text','aria-haspopup="dialog" title="只读核对公开汇总或获准查看的私人筛读 ZIP"')}
        ${btn('liReceive','复核换基组结果','layers','text','aria-haspopup="dialog" title="打开单锂换基组复算独立 ZIP，核对两档能量与 Li–O 距离"')}
      </div>
    </section>
  </details>`

export function inputView({draft,active,project,dirty,undo,draftOrigin,boot,example}) {
  const s=draft.systems[active],multi=draft.systems.length>1
  const format=s.format
  return `<main class="workspace">${sceneHTML()}
  <form class="sidebar" id="input">
    <div class="fields">
      <div class="row between wrap gm-entry"><h1 tabindex="-1">体系与机理</h1>
        <div class="row start-actions">
          ${btn('textStart','从文字开始','edit','text','title="用空白表单填写体系名称和研究方向"')}
          ${btn('examples','示例库'+icon('down',14),'','text','aria-haspopup="dialog"')}
        </div>
      </div>
      <small class="start-guide">${example&&draft.name===siteExample?'同一周期盒 · 4.24 × 4.24 × 22.4 Å。前两份是 A、B，第三份是基底 S，最后两份是各自同盒的客体 A′、B′。选 CP2K 方案，同批单点成功后到「结果图谱」核对 B − A。':example&&draft.name==='六水合铁(II)'?'原创教学初猜 · 未优化、非实测。生成方案后点「配位与自旋准备单」核对供体和两种候选态。':example?'示例含结构。生成方案可比较方法与基组。':format==='description'&&!multi?'仅填体系名称和研究方向即可比较方法与基组。':'核对体系和研究方向，再比较方法与基组。'}</small>
      ${undo?`<div class="row between undo-row" role="status"><small>${esc(undo.label)}</small>${btn('undoSystem','撤销','reset','text')}</div>`:''}
      ${draftOrigin?`<small class="shared-source">${esc(draftOrigin.label)} · 原项目保留，尚未新建</small>`:''}
      ${multi||draftOrigin||draft.name!==s.name?`<label>项目名称<input data-field="name" maxlength="128" placeholder="默认采用首个体系名称" value="${esc(draft.name)}"></label>`:''}
      ${multi?systemTabs(draft.systems,active,true):''}
      <div class="row between">
        <label for="system-name">分子或材料体系</label>
        <div class="row editor-actions">${btn('manage','管理体系','layers','text muted')}
          ${multi?btn('remove','移除','trash','text danger'):btn('add','添加体系','plus','text muted')}</div>
      </div>
      <div class="line name-line">
        <input id="system-name" data-system="name" maxlength="128" value="${esc(s.name)}" aria-label="体系名称" placeholder="体系名称，如水与乙醇" required>
        <select aria-label="体系角色" data-system="role">${opts(roles,s.role)}</select>
      </div>
      <div class="row between"><label for="direction">研究方向</label>${btn('directions','常见方向'+icon('down',14),'','text')}</div>
      <textarea id="direction" data-field="direction" maxlength="1200" rows="2" required placeholder="写下想研究的机理或目标性质">${esc(draft.direction)}</textarea>
      ${example&&draft.name==='二甘醇二甲醚与锂离子'?btn('direction','改为 Li⁺ 相互作用能与差分密度','layers','text','data-i="'+directions.indexOf(liCpDirection)+'" data-cp-direction'):''}
      <div class="row between wrap pc-entrance">
        ${btn('assembly','搭建双片段','layers','text','aria-haspopup="dialog" title="两份 XYZ 保持片段内部几何，预览后另建气相草稿"')}
        <span>名称或 CID</span>
        ${btn('pubchem','PubChem 找结构','globe','text','aria-haspopup="dialog" title="预览并确认联网后，查询公开化合物并获取 3D SDF"')}
      </div>
      <div class="editor">
        <div class="editor-bar row between">
          <label>${icon('file',16)}<select aria-label="结构格式" data-system="format">${opts(formats,format)}</select>${icon('down',14)}</label>
          <div class="row">${btn('molfileOpen','MOL / SDF','','text','aria-label="导入三维结构 MOL / SDF"')}${btn('structureFile','导入文件','upload','text muted')}${tool('editText','展开编辑','expand')}</div>
        </div>
        <textarea class="structure ${format==='description'?'description':''}" data-system="text" spellcheck="false" maxlength="4000000" wrap="${['description','smiles'].includes(format)?'soft':'off'}" aria-label="结构或体系描述" placeholder="${esc(examples[format])}">${esc(s.text)}</textarea>
      </div>
      <div class="line">
        ${numeric('charge','总电荷',s.charge,-999)}
        ${numeric('multiplicity','自旋多重度',s.multiplicity,1)}
      </div>
      <details class="fragments"><summary>${icon('right',14)}片段划分 <span>${s.fragments.trim()?s.fragments.split(/[|｜;；]/).length+' 个片段':'可选'}</span></summary>
        <input data-system="fragments" value="${esc(s.fragments)}" aria-label="片段原子序号" placeholder="1,2,3 | 4,5,6">
        <small>按原子顺序从 1 起算，支持连续范围，如 1-6 | 7-9,11。更改结构后请核对。进行刚性距离比较时，单份 XYZ 请填写两个完整片段，例如 1-3 | 4-6。片段 1 固定，片段 2 平移，不得切断共价键。</small>
      </details>
      <div class="solvent-fields">
        <label for="project-solvent">溶剂环境</label>
        <input id="project-solvent" data-field="solvent" maxlength="100" list="solvents" placeholder="可选溶剂名称" value="${esc(draft.solvent)}">
        <datalist id="solvents"><option>水</option><option>乙醇</option><option>甲醇</option><option>乙腈</option><option>气相</option></datalist>
        ${boot?.alpb_solvents?`<select id="alpb-solvent" aria-label="选填 ALPB 溶剂">
          <option value="">ALPB 溶剂</option>
          ${Object.entries(boot.alpb_solvents).map(([id,zh])=>`<option value="${esc(id)}" title="${esc(id)}">${esc(zh)}</option>`).join('')}
        </select>`:''}
      </div>
      ${fileTools}
    </div>
    <div class="submit-area">
      <button class="primary" id="generate" type="submit">${project&&!dirty?'查看分析方案':project||draftOrigin?'新建项目并生成方案':'生成分析方案'}${icon('next')}</button>
      <small>${icon('shield',15)}生成时在本机保存项目，不自动计算或联网</small>
    </div>
  </form></main>`
}
export function showDraft(scene,{draft,active,project,example}) {
  const s=draft.systems[active],prev=project?.systems[active]
  const parsed=prev?.text===s.text&&prev.format===s.format
  const data=parsed?project.structures.find(x=>x.id===prev.id):(s.format==='xyz'&&draftXYZ(s.text))
  const formula=data?.formula?.replace(/[0-9]/g,n=>'₀₁₂₃₄₅₆₇₈₉'[+n])
  const title=`<div class="row"><h2>${esc(s.name||'未命名体系')}</h2>${example?'<span class="badge">示例</span>':''}</div>
    <div class="meta">${data?`<b>${esc(formula)}</b><span>${data.atoms.length} 个原子</span>`:''}<span>${formats[s.format]}</span>
    ${data?`<span>${s.format==='smiles'?'三维初猜':'输入构型'}</span>`:''}</div>`
  const description=s.format==='description',xyz=s.format==='xyz'
  const empty=`${icon(description?'layers':'cube',52)}
    <h2>${description?'先规划，再补充结构':parsed?'未获取可用几何':xyz?'暂时无法预览':'等待解析结构'}</h2>
    <p>${description?'无需坐标或计算引擎。选定规划方案后，可查看方法依据、检索文献和导出报告。':parsed?'请检查项目提示与限制。可编辑输入后另建项目。':xyz?'请核对 XYZ 原子数、注释行和坐标。即时预览最多支持一万原子。':'生成方案时会在本机解析结构，成功后可查看三维预览。'}</p>
    ${btn('structureFile','导入结构文件','upload','outline')}`
  const pair=example&&s.format==='xyz'&&data?.atoms?.length===6&&data.atoms.map(a=>a.element).join('')==='OHHOHH'?[1,3]:[]
  scene.set(data,title,legend(data?.atoms),empty,pair)
}
