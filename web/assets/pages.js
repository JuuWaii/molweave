import { surfaceCard, surfaceStudy, surfaceLimits, methodDetails } from './surface-plan.js'
import { mrcFileButton } from './mrc-handoff.js'
import { rdfEntry } from './rdf-view.js'
import { siteEntry } from './site-energy.js'
import { forceEntry } from './force-view.js'
import { xrdEntry } from './xrd.js'
import { periodicEntry } from './periodic-neighbors.js'
import { metalEntry } from './metal-spin.js'
import { completionEntry } from './complete-model.js'
import { frameOriginPanel } from './frame-project.js'
import { sdfBanner } from './sdf-origin.js'
import { originPanel, pointOrigin } from './torsion-point.js'
import { torsionEntry, torsionHistory } from './torsion-view.js'
import { gaussianHistory } from './conformer-g09.js'
import { conformerEntry, conformerHistory } from './conformer-pbe0.js'
import { geometryEntry, geometryCaption, savedGeometry } from './geometry-view.js'
import { gridEntry, gridRuns } from './grid.js'
import { differencePlan, differenceFigure, differenceNotice, differenceEntry } from './difference.js'
import { canCompareLi } from './li-comparison.js'
import { liBasisEntry, liBasisHistory, liBasisReason } from './li-basis.js'
import { neutralCpId, neutralCpPanel, neutralCpTheory, neutralCpReport, neutralRecord, validNeutralCp } from './neutral-cp.js'
import { liCpId, liCpNext, liCpPanel, liCpReport, liCpTheory, validLiCp } from './li-cp.js'
import { lithiumPlan, lithiumNext, lithiumPanel, lithiumEvidence, lithiumReport } from './lithium.js'
import { trajectoryBatchEntry, linkedBatch } from './trajectory-batch.js'
import { trajectoryReport, seriesFigure } from './geometry-series.js'
import { trajectoryEntry, trajectorySystems } from './trajectory.js'
import { completePair, pairEngine, pairPlan, pairPanels, pairReport } from './alpb.js'
import { espEntry, espHistory } from './esp-view.js'
import { frontierEntry, frontierHistory, methods as frontierPlans } from './frontier-view.js'
import { solventEntry, solventHistory } from './solvent-view.js'
import { validRelaxation, relaxationLabel } from './precision.js'
import { frequencyEngine, frequencyEntry, frequencyReport, completeFrequencies } from './vibrations.js'
import { canRelax, relaxEntry, relaxReport } from './relax.js'
import { resultAction } from './result-ai.js'
import { batchEntry, rerunEntry, comparisonHTML, completeBatch, xtbSetup } from './batch.js'
import { aiButton } from './discovery.js'
import { esc, btn, icon, primary, option, warnings, engineName, localURL } from './ui.js'

export const selected = p=>p?.plans.find(x=>x.id===p.selected_plan_id)
const systemName=(p,id)=>p.systems.find(s=>s.id===id)?.name || id
const list=(items,tag='ul')=>`<${tag}>${(items||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</${tag}>`
const chip=(s,kind='')=>`<span class="badge ${kind}">${esc(s)}</span>`
const cost=plan=>chip('成本 '+plan.cost,'neutral')
const ready=plan=>plan.ready?plan.engines.map(e=>chip(engineName(e),'neutral')).join(''):chip('仅规划','amber')
const method=plan=>[plan.method,plan.basis].filter(Boolean).map(esc).join(' / ')
export const go=(i,text)=>btn('go',text,'next','outline',`data-i="${i}"`)
export const download=(file,title='',css='file-link')=>{
  const url=localURL(file?.url)
  if(!url) return ''
  return `<a class="${css}" href="${esc(url)}" download="${esc((file.filename||file.path||'').split('/').pop())}">${icon('download',16)}${esc(title||file.label||file.path)}</a>`
}
export function filesList(files) {
  return `<div class="file-list">${files.map(f=>`<div>${download(f)} ${mrcFileButton(f)}${f.comparison?chip('外部对照','amber'):''}<small>${esc(f.path)}</small></div>`).join('')||'<p class="dim">尚无可下载文件</p>'}</div>`
}
export function page(p,title,action,content) {
  return `<main class="page">
    <header class="page-top row between">
      <div>
        <div class="crumb">${esc(p.name)} · ${esc(p.direction)}</div>
        <h1 tabindex="-1">${title}</h1>
      </div>
      <div class="row actions">${action}</div>
    </header>
    ${p.warnings?.length?`<details class="cautions"><summary>${icon('warn',16)} 项目提示与限制（${p.warnings.length}）</summary>${warnings(p.warnings)}</details>`:''}
    ${content}
  </main>`
}

const transportPlan=plan=>['md-liquid','aimd-liquid','md-ion','aimd-ion'].includes(plan.id)
export function plansView({project:p,focus,boot}) {
  const plans=p.plans,plan=methodDetails(plans[focus])
  const structures = btn('questionsOpen','多问题规划','layers','outline','aria-haspopup="dialog"')+
    btn('structures','检查结构','cube','outline')+periodicEntry(p)+xrdEntry(p)
  if(!plan) return page(p,'方案对比',structures,`<div class="pane">暂无方案。请检查体系与方向。${completionEntry(p)}${go(0,'返回编辑')}</div>`)
  const action=primary('selectPlan',plan.id===p.selected_plan_id?'继续当前方案':plan.ready?'选择此方案':'选择规划方案')
  const study=surfaceStudy(plan)
  const compare=btn('compare','并列阅读方案','layers','outline')
  const status=plans.map(x=>planStatus(p,x,boot?.capabilities))
  return page(p,'方案对比',structures+action,`
    ${completionEntry(p)}
    ${originPanel(p,1,plan.id)}
    ${frameOriginPanel(p,download)}
    ${sdfBanner(p,1,false,download)}
    <div class="plan-guide row between">
      ${study?`<span class="surface-reason"><strong>${esc(plan.direction)}</strong> ${esc(study.reason)}</span>${compare}`:
        `<span>选择一行查看方法取舍。配置状态以本机设置为准，运行前仍需授权。</span>
        <div class="chips">${[...new Set(status)].map(t=>chip(`${t} ${status.filter(v=>v===t).length}`,t==='本机已配置'?'':'neutral')).join('')}</div>`}
    </div>
    <div class="plans pane">
      <div class="plan-row row-head"><span>研究路线</span><span>方法</span><span>基组</span><span>相对成本</span><span>引擎或状态</span></div>
      ${plans.map((x,i)=>`<button type="button" data-act="focus" data-i="${i}" class="plan-row" aria-pressed="${i===focus}">
        <span class="name"><i></i><span>${esc(x.title)} ${differencePlan(p,x)?chip('差分电子密度'):''} ${p.selected_plan_id===x.id?chip('已选'):''}</span></span>
        <span data-label="方法">${esc(x.method||'待定')}</span>
        <span data-label="基组">${esc(x.basis||'待定')}</span>
        <span data-label="相对成本">${esc(x.cost)}</span>
        <span class="chips">${ready(x)}${x.ready?`<small class="setup ${status[i]==='本机已配置'?'configured':''}">${status[i]}</small>`:''}</span>
      </button>`).join('')}
    </div>
    ${p.li_pbe0_reason?`<details class="cautions"><summary>为何没有单锂簇整簇单点方案？</summary><p>${esc(p.li_pbe0_reason)}</p></details>`:''}
    ${p.li_cp_reason?`<details class="cautions"><summary>为何没有 Li⁺ 固定几何相互作用能方案？</summary><p>${esc(p.li_cp_reason)}</p></details>`:''}
    <section class="pane plan-info">
      <div class="row between"><h2${study?' tabindex="-1"':''}>${esc(plan.title)}</h2>${cost(plan)}</div>
      <p>${esc(plan.summary)}${study?' '+esc(plan.rationale):''}</p>
      ${plan.ready&&plan.id===liCpId?liBasisReason:''}
      ${plan.ready&&p.systems.length===1&&Object.hasOwn(frontierPlans,plan.id)?'<small>选定后可在「计算与导入」另行预览分子表面静电势或前线轨道对照，需核对闭壳层与规模。</small>':''}
      ${metalEntry(p,plan)}
      ${transportPlan(plan)?rdfEntry():''}
      ${plan.id===pairEngine?pairPlan(p,plan):''}
      <p class="dim">${esc(plan.direction)} · ${esc((plan.system_ids||[]).map(id=>systemName(p,id)).join('、') || '整体体系')}</p>
      ${study?surfaceCard(study,true)+surfaceLimits(plan):
        warnings([...(plan.ready?[]:['当前仅供规划，可查阅文献和导出报告。'+(p.systems.some(s=>s.format==='description')?'如已有模型，点「补充结构」另建项目。':'补充条件后请从体系页另建项目。')]),...plan.warnings])}
      <div class="columns">
        <div><h3>方法与基组的取舍</h3>${study?'':`<p>${esc(plan.rationale)}</p>`}${list(plan.tradeoffs)}</div>
        <div><h3>分析步骤</h3>${list(plan.steps,'ol')}</div>
      </div>
      <div class="row between end">${study?'':compare}${action}</div>
    </section>`)
}

export function compareContent(p) {
  const study=surfaceStudy(p.plans[0])
  const shared=study&&p.plans.every(x=>JSON.stringify(surfaceStudy(x))===JSON.stringify(study))
  return `${shared?surfaceCard(study):''}<div class="compare">${p.plans.map(methodDetails).map((x,i)=>`<article>
    <div class="compare-heading"><h3>${esc(x.title)}</h3>${btn('compareFocus','查看该方案','eye','text',`data-i="${i}"`)}</div>
    <strong>${method(x)}</strong><div class="chips">${cost(x)} ${ready(x)}</div>
    ${shared?'':surfaceCard(surfaceStudy(x))}
    <p>${esc(x.summary)}</p><h4>选择依据</h4><p>${esc(x.rationale)}</p><h4>取舍</h4>${list(x.tradeoffs)}
    <h4>分析步骤</h4>${list(x.steps,'ol')}${warnings(x.warnings)}</article>`).join('')}</div>`
}
const renderers=['pymol','vmd']
export function canRun(p,capabilities,id) {
  const plan=selected(p)
  return Boolean(id!==pairEngine&&plan?.id!==pairEngine&&plan?.ready&&p.structures.length&&capabilities[id]?.available&&
    (renderers.includes(id)||(plan.id!==lithiumPlan&&plan.id!==liCpId&&plan.id!==neutralCpId&&plan.engines.includes(id))))
}
function enginePanel(p,caps,engine) {
  const cap=caps[engine],plan=selected(p)
  const ok=canRun(p,caps,engine)
  const drawing=renderers.includes(engine)
  const support=drawing?p.structures.length:plan.engines.includes(engine)
  const explanation=!plan.ready?'此路线仅供规划':!support?(drawing?'缺少可视化结构':'该方法不支持此引擎'):
    (!cap?.available?'本机不可用':'已配置')
  return `<div class="engine row between"><div><div class="row"><b>${esc(engineName(engine))}</b> ${chip(explanation,ok?'':'neutral')}</div>
    <small>${esc(cap?.detail||'未收到能力信息')}</small>
    ${ok&&['xtb','cp2k'].includes(engine)?'<small>本机单点成功后，可在「结果图谱」的对应记录查看受力方向。</small>':''}</div>
    ${btn('run',drawing?'渲染输入几何':'运行','play','outline',`data-engine="${engine}" ${ok?'':'disabled'}`)}</div>`
}
export function runView({project:p,boot,job,advice}) {
  const plan=selected(p)
  const metal=plan.id==='metal-dft'&&p.systems.length===1&&p.systems[0].format==='xyz'
  const pair=plan.id===pairEngine,li=plan.id===lithiumPlan,cp=plan.id===liCpId,neutral=plan.id===neutralCpId
  const records=p.files.filter(f=>!['conformer','gaussian','torsion'].includes(f.scope)&&!['ris','enw'].includes(f.kind))
    .sort((a,b)=>Number(b.scope==='plan')-Number(a.scope==='plan'))
  const engines=['rdkit','xtb','pyscf','gaussian','cp2k'].filter(e=>plan.engines.includes(e))
  const drawTools=renderers.filter(e=>boot.capabilities[e])
  const choices=p.systems.map(s=>option(s.id,s.name)).join('')
  const logs=`<section class="pane imports">
    <h2>导入本机文件</h2>
    <div class="tabs">
      ${['计算日志','Cube 截面','多帧 XYZ'].map((x,i)=>btn('fileTab',x,'',i?'':'active',`data-i="${i}" aria-pressed="${!i}"`)).join('')}
    </div>
    <div class="stack" data-import>
      <p>解析 .log 或 .out 文件（最大 10 MiB）。Gaussian 日志可在确认时选择仅作外部对照。</p>
      <label>日志格式<select id="log-engine">${option('gaussian','Gaussian',plan.engines.includes('cp2k')?'':'gaussian')}${option('cp2k','CP2K',plan.engines.includes('cp2k')?'cp2k':'')}</select></label>
      <label>对应体系<select id="log-system">${choices}</select></label>
      <div class="row end">${btn('importLog','选择日志并解析','upload','outline')}</div>
      <div class="gm-shortcut"><small>独立查看 G09 日志，不存入项目</small>
        ${btn('g09OptOpen','读取 Gaussian 优化','layers','text','aria-haspopup="dialog"')}
        ${btn('g09ModesOpen','读取 Gaussian 振动','profile','text','aria-haspopup="dialog"')}
        ${btn('g09CombinedOpen','读取 Gaussian 连算','next','text','aria-haspopup="dialog" title="一份 Opt Freq 日志"')}
        ${btn('g09PairOpen','核对优化与频率','swap','text','aria-haspopup="dialog"')}
        ${btn('g09ThermoOpen','核对 Gaussian 热化学','ruler','text','aria-haspopup="dialog"')}</div>
    </div>
    <div class="stack" data-import hidden>
      <p>从 Gaussian Cube 单个标量场绘制 xy 截面，保留原始样点和 CSV。上限 16 MiB。</p>
      <label>对应体系<select id="cube-system">${choices}</select></label>
      <div class="line">
        <label>物理量<select id="quantity"><option value="orbital">轨道振幅</option><option value="density">总电子密度</option></select></label>
        <label>切片序号<input id="slice" type="number" min="1" max="2000000" placeholder="自动选择"></label>
      </div>
      <small>从第 1 层起算。请确认坐标以 bohr 表示。此入口不接受差分场。</small>
      <div class="row between wrap">${btn('mrcOpen','三维读图 / PyMOL MRC','layers','text','aria-haspopup="dialog"')}${btn('importCube','选择 Cube 文件','upload','outline')}</div>
    </div>
    <div class="stack" data-import hidden>
      ${trajectoryEntry(p,boot)}
      ${transportPlan(plan)?'':rdfEntry()}
    </div>
  </section>`
  const study=surfaceStudy(plan),details=methodDetails(plan)
  const notes=study?details.warnings.filter(t=>!plan.blockers?.includes(t)):details.warnings
  const planning=!plan.ready&&!p.structures.length&&!p.results.length
  const next=planning?go(3,'查看结果图谱')+primary('go','文献与导出','data-i="4"')
    :go(4,'文献与导出')+primary('go','查看结果图谱','data-i="3"')
  return page(p,'计算与导入',xrdEntry(p)+periodicEntry(p)+aiButton(boot.assistant,advice)+next,`
    ${completionEntry(p)}
    ${originPanel(p,2,plan.id)}
    ${frameOriginPanel(p,download)}
    ${sdfBanner(p,2,p.sdf_group&&trajectorySystems(p).some(st=>st.id==='s1'),download)}
    ${pointOrigin(p)&&plan.ready?relaxEntry(p):''}
    <div class="route pane">
      <div class="row between"><h2>${esc(plan.title)}</h2>${btn('go','更换方案','back','text','data-i="1"')}</div>
      <p>${method(plan)}</p>
      ${plan.id==='xtb-gfn2'&&plan.ready?xtbInputs(p)+lithiumNext(p):''}
      ${liCpNext(p)}
      ${pair?pairPlan(p,plan):''}
      ${metalEntry(p,plan)}
      ${transportPlan(plan)?rdfEntry():''}
      ${study?surfaceCard(study)+(plan.ready?'':`<p>当前仅供规划。到「文献与导出」点「检索文献」，可预览公开词或按方案选词。补充模型前请核对以下条件。</p>${warnings(plan.blockers)}`):
        planning?`<p>当前仅供规划，尚无可用结构。点「文献与导出」检索相关论文或导出研究方案。${p.systems.some(s=>s.format==='description')?'有模型后点「补充结构」，预览新方案。':'要实际计算，请回「体系与机理」补充结构和已核实的电子态，另建项目。'}</p>`:
        metal?'<p>上方规划方法仅供参考。六水合铁(II) 试算单独采用 def2-SVP，不含 D3。</p>':
        !plan.ready?'<p>当前仅供规划，无法直接运行。可返回体系页补充输入，或继续筛选文献、导出报告。</p>':''}
      ${engines.includes('cp2k')&&plan.ready?'<p>请核对 CP2K 单点的周期边界、基组与赝势。下方三项独立实验仅限非磁性、非金属的三维体相小晶胞。无引擎也能下载输入或核验结果 ZIP。</p>':''}
      ${engines.includes('cp2k')&&plan.ready&&p.systems.length>1?'<small class="site-next">同一批至少两个同计量、同晶胞单点成功后，可在「结果图谱 → 位点能量对照」核对每胞 E(B) − E(A)。可另选同批基底和两份同盒客体。已有完整记录无需重算。</small>':''}
      ${differenceNotice(p,false,boot.capabilities.pyscf?.available===true)}
      ${engines.includes('rdkit')?'<p>构象筛查仅比较力场相对势能，不能据此推断自由能、布居或动力学。在「结果图谱」的计算记录中，可选 1–4 个合适的代表构象复算气相 PBE0 单点。或选「Gaussian 09 / VMD」在授权环境自行复算。至少两个代表时也能复算 GFN2-xTB。单个代表可从「扭转扫描」选点另建松弛项目。</p>':''}
      <details><summary>分析步骤与限制（${notes.length} 条提示）</summary>${warnings(notes)}${list(details.steps,'ol')}${list(plan.tradeoffs)}</details>
    </div>
    ${pair?solventEntry(p,boot)+pairPanels(p,boot,job):`<div class="columns">
      <section class="pane">
        <h2>本机软件</h2>
        <p>每次启动前需单独确认。已配置仅代表本机设置，未验证许可证。</p>
        ${job?`<p class="job">${esc(job.message)}</p>`:''}
        ${neutral?neutralCpPanel(p,boot):cp?liCpPanel(p,boot):li?lithiumPanel(boot):engines.map(e=>enginePanel(p,boot.capabilities,e)).join('')||(metal?'<p>可从上方准备单核对六水合铁(II) 的本机试算条件，预览不启动计算。</p>':'<p>当前方案没有可直接运行的引擎。</p>')}
        ${cp?liBasisEntry(p):''}
        ${engines.includes('xtb')&&plan.ready&&!boot.capabilities.xtb?.available?xtbSetup:''}
        ${plan.ready&&records.some(x=>x.scope==='plan')?btn('files','查看方案输入文件','download','text'):''}
        ${espEntry(p,boot)}
        ${frontierEntry(p,boot)}
        ${gridEntry(p,'volume')}${gridEntry(p)}${gridEntry(p,true)}
        ${plan.ready?batchEntry(p,boot)+(pointOrigin(p)?'':relaxEntry(p)):''}
        ${p.structures.length&&drawTools.length?`<details class="renderer">
          <summary>输入几何 · 外部渲染 ${drawTools.map(engineName).join(' / ')}</summary>
          <small>使用输入构型或 SMILES 初猜，未替换为优化坐标。${drawTools.includes('pymol')?'PyMOL 仅使用本方案同体系最近一次成功 PySCF 计算生成的预览网格。没有相应场时只渲染结构。':''}</small>
          ${['rdkit-conformers','xtb-gfn2'].includes(plan.id)?'<small>要画已计算的代表构象或收敛末帧，请到「结果图谱」选择具体运行。</small>':''}
          ${drawTools.map(e=>enginePanel(p,boot.capabilities,e)).join('')}
        </details>`:''}
      </section>${neutral?neutralCpTheory(p):cp?liCpTheory(p):li?lithiumEvidence():logs}
    </div>`}
    <section class="pane records"><h2>输入与项目文件</h2>
      <p>${pair?'气相与 ALPB 的输入文件分开保存，计算记录按本次配对归档。':'按需下载，在自己的计算环境中打开。VMD 脚本需配套结构文件。'}</p>
      ${filesList(records)}</section>`)
}
export function formatValue(value) {
  if(!Number.isFinite(value)) return '—'
  if(value===0) return '0'
  const rounded=Number(value.toPrecision(8))
  const size=Math.abs(rounded)
  return size<1e-4||size>=1e9?rounded.toExponential():String(rounded)
}
function quantities(values) {
  if(!values.length) return ''
  const rows=values.map(v=>({...v,display:formatValue(v.value),raw:String(v.value)}))
  const list=key=>`<dl>${rows.map(v=>`<div class="row between">
    <dt>${esc(v.label)}</dt>
    <dd title="原始值 ${esc(v.raw)} ${esc(v.unit)}">${esc(v[key])} <span>${esc(v.unit)}</span></dd>
  </div>`).join('')}</dl>`
  return list('display')+(rows.some(v=>v.display!==v.raw)?
    `<details class="raw-values"><summary>查看原始数值</summary>${list('raw')}</details>`:'')
}
// Prefer the comparison plot for the newest completed batch over a single geometry.
export function initialFigure(p) {
  const last=p.results.at(-1)
  if(p.selected_plan_id===neutralCpId&&(!last||neutralRecord(last))) {
    const i=p.figures.findIndex(f=>f.system_id==='s1'&&!f.run_id)
    if(i>=0) return i
  }
  if(last?.engine==='pyscf') {
    const i=differenceFigure(p,last)
    if(i>=0) return i
  }
  if(last?.engine==='trajectory') {
    const i=seriesFigure(p,last)
    if(i>=0) return i
  }
  if(last?.engine===pairEngine) return completePair(p,last)?p.figures.findIndex(x=>x.run_id===last.run_id):-1
  if(last?.engine==='xtb-batch'&&!linkedBatch(p,last)) return -1
  if((completeBatch(last,p)||last?.engine==='xtb-relax'||last?.engine===frequencyEngine)&&last.run_id) {
    const idx=p.figures.findIndex(x=>x.run_id===last.run_id)
    if(idx>=0) return idx
  }
  return Math.max(0,p.figures.length-1)
}
function batchFigures(p,r,current) {
  if(!completeBatch(r,p)||!r.run_id) return ''
  const links=p.figures.map((f,i)=>{
    if(f.run_id!==r.run_id) return ''
    const view=f.title.match(/结构视图 ([AB])$/)
    const label=view?'最低帧 '+view[1]:f.title.includes('相对能')?'能量与力':f.title
    return btn('viewRunFigure',esc(label),'','',
      `data-i="${i}" aria-pressed="${i===current}" title="${esc(f.title)}"`)
  }).join('')
  return links?`<div class="row wrap batch-figures">${links}</div>`:''
}
export function resultView({project:p,figure,resultAdvice,boot}) {
  const esp=espHistory(p),front=frontierHistory(p),basis=liBasisHistory(p)
  const media=solventHistory(p,boot)
  const fig=p.figures[figure]
  const drawn=['rdkit','xtb-relax'].includes(fig?.geometry_source)||p.geometry_views?.some(v=>v.run_id===fig?.run_id)
  const saved=drawn?savedGeometry(p,fig.run_id):null
  const vector=fig?.path&&p.files.find(f=>f.kind==='svg'&&f.path===fig.path.replace(/\.png$/i,'.svg'))
  const pair=fig?.run_id&&p.results.find(r=>r.run_id===fig.run_id&&r.engine===pairEngine)
  const pairFailed=p.results.at(-1)?.engine===pairEngine&&!completePair(p,p.results.at(-1))
  const batch=fig?.run_id&&p.results.find(r=>r.run_id===fig.run_id&&r.engine==='xtb-batch')
  const relaxation=fig?.run_id&&p.results.find(r=>r.run_id===fig.run_id&&r.engine==='xtb-relax')
  const vibration=fig?.run_id&&p.results.find(r=>r.run_id===fig.run_id&&r.engine===frequencyEngine)
  const density=fig?.run_id?p.results.findIndex(r=>r.run_id===fig.run_id&&differenceFigure(p,r)===figure):-1
  const fieldFiles=density<0?[]:p.files.filter(f=>f.run_id===fig.run_id&&f.system_id===fig.system_id&&
    (f.path.endsWith('-difference.cube')||f.kind==='csv'&&f.path.startsWith(fig.path.slice(0,fig.path.lastIndexOf('/')+1))))
  const related=drawn?[]:density>=0?fieldFiles:vibration||pair?[]:batch?p.files.filter(f=>f.run_id===fig.run_id&&/\/comparison\/.*\.(?:csv|xyz)$/.test(f.path)):fig?.run_id?p.files.filter(f=>f.run_id===fig.run_id&&f.system_id===fig.system_id&&['csv','cube'].includes(f.kind)&&!f.path.endsWith('-difference.cube')&&!f.path.includes('-difference/')):[]
  const eligibleLi=new Set(p.results.filter(r=>canCompareLi(p,r)))
  const cards=p.results.slice().reverse().map((r,i)=>`<article class="result ${r.comparison?'comparison':''}">
    <div class="row between">
      <h3>${r.comparison?'<span>外部对照·非所选方案</span>':''}${esc(systemName(p,r.system_id))} · ${esc(engineName(r.engine))}</h3>
      ${(neutralRecord(r)&&r.status==='success'&&!validNeutralCp(p,r)||r.plan_id===liCpId&&!validLiCp(p,r))?chip('未通过核对','amber'):r.engine==='xtb-batch'&&!linkedBatch(p,r)?chip('来源待核对','amber'):r.engine===pairEngine?completePair(p,r)?chip('配对完成'):chip('配对未完成','amber'):r.engine===frequencyEngine?completeFrequencies(p,r)?chip('核验完成'):chip('核验未通过','amber'):r.engine==='xtb-relax'?validRelaxation(p,r)?chip('已收敛'):chip('未收敛','amber'):chip(({success:'成功',partial:'部分结果',failed:'失败'})[r.status]||'状态未知',r.status==='success'?'':'amber')}
    </div>
    <small>${method(r)} · ${r.engine==='trajectory'?'导入多帧 XYZ':r.source==='import'?'导入日志':r.source?'本机运行':'来源未标明'}${r.recorded_at?' · '+esc(new Date(r.recorded_at).toLocaleString('zh-CN')):''}</small>
    ${(neutralRecord(r)&&r.status==='success'||r.plan_id===liCpId||r.engine==='xtb-batch'&&!linkedBatch(p,r)||r.engine===pairEngine||r.engine==='xtb-relax'&&validRelaxation(p,r)||r.engine===frequencyEngine&&r.status==='success')?'':`<p>${esc(r.summary)}</p>`}
    ${forceEntry(p,r,p.results.length-i-1)}
    ${geometryEntry(p,r,p.results.length-i-1,figure)}
    ${neutralCpReport(p,r,download)}
    ${liCpReport(p,r,download)}
    ${differenceEntry(p,r,p.results.length-i-1)}
    ${lithiumReport(p,r,download)}
    ${trajectoryBatchEntry(p,r,p.results.length-i-1)}
    ${trajectoryReport(p,r,p.results.length-i-1,formatValue,download,figure)}
    ${pairReport(p,r,formatValue,download,figure)}
    ${comparisonHTML(r,formatValue,r.batch_source==='distance'&&canRelax(p,r)?p.results.length-i-1:null,p,download)}
    ${eligibleLi.has(r)?`<div class="li-next">
      ${btn('liCompareOpen','按原帧复算或对照 PBE0','layers','text',`data-i="${p.results.length-i-1}"`)}
      <small>每次可新建一个独立草稿。已有至少两个同构型单点时，可只读对照。</small></div>`:''}
    ${batchFigures(p,r,figure)}
    ${r.engine==='xtb-batch'?relaxEntry(p,r,p.results.length-i-1):''}
    ${relaxReport(p,r,p.results.length-i-1,formatValue,download,figure)}
    ${r.engine==='xtb-relax'?frequencyEntry(p,r,p.results.length-i-1):''}
    ${frequencyReport(p,r,p.results.length-i-1,download,figure)}
    ${neutralRecord(r)||r.plan_id===liCpId?'':r.engine==='trajectory'&&r.measurements?.length?`<details class="batch-more"><summary>整体结构统计与原始读数</summary>${quantities(r.values||[])}</details>`:
      r.engine===pairEngine?'':r.engine===frequencyEngine?(r.values?.length&&completeFrequencies(p,r)?`<details class="batch-more"><summary>核验汇总与原始数值</summary><p>${esc(r.summary)}</p>${quantities(r.values)}</details>`:''):
      r.engine==='xtb-relax'?(r.values?.length?`<details class="batch-more"><summary>几何变化与完整数值</summary>
      ${validRelaxation(p,r)?`<p>${esc(r.summary)}</p>`:''}${quantities(r.values)}</details>`:''):r.engine!=='xtb-batch'?quantities(r.values||[]):completeBatch(r,p)?
      `<details class="batch-more"><summary>本批汇总与原始数值</summary>${quantities(r.values||[])}</details>`:''}
    ${rerunEntry(p,r,p.results.length-i-1,conformerEntry(p,r,p.results.length-i-1),torsionEntry(p,r,p.results.length-i-1))}
    ${atomicResults(r,p,p.results.length-i-1)}
    ${r.engine==='trajectory'&&r.measurements?.length&&r.warnings?.length?`<details class="batch-more"><summary>几何定义与限制（${r.warnings.length}）</summary>${warnings(r.warnings)}</details>`:
      r.engine===pairEngine?'':r.engine===frequencyEngine&&completeFrequencies(p,r)&&r.warnings?.length?
      `<details class="batch-more"><summary>复核提示与方法限制（${r.warnings.length}）</summary>${warnings(r.warnings)}</details>`:warnings(r.warnings)}
    ${resultAction(p,r,p.results.length-i-1,resultAdvice)}
  </article>`).join('')
  const figures=drawn&&!saved?warnings(['构型图与运行来源不符。请检查项目原件，或从计算记录重新核对出图。']):!fig&&pairFailed?`<div class="no-results">${icon('warn',38)}<h3>本轮没有配对图</h3>
    <p>请先查看本轮单点记录和失败提示，核对输入与引擎后再预览。</p>${go(2,'检查配对设置')}</div>`:!fig?`<div class="no-results">${icon('cube',40)}<h3>暂无可显示的图像</h3>
    <p>补充可解析的几何结构或计算记录后再查看。</p>${go(0,'查看体系')}</div>`:`
    <div class="row between"><h2>${esc(fig.title)}</h2><div class="row image-links">${download(fig,'PNG','text')}${download(vector,'SVG','text')}</div></div>
    ${saved?geometryCaption(saved,fig,download,formatValue):''}
    ${density>=0?btn('differenceJump','交互查看差分截面','layers','text',`data-i="${density}" aria-haspopup="dialog"`):''}
    ${pair?`<small>GFN2-xTB · ${esc(pair.solvent_zh)} · ${esc(new Date(pair.recorded_at).toLocaleString('zh-CN'))}</small>`:''}
    ${batch?`<small>GFN2-xTB ${batch.batch_source==='distance'?'刚性距离序列':batch.batch_source==='trajectory'?'轨迹选帧单点':'多帧单点'} · ${esc(new Date(batch.recorded_at).toLocaleString('zh-CN'))}</small>`:''}
    ${vibration?`<small>GFN2-xTB 谐振核验 · ${esc(new Date(vibration.recorded_at).toLocaleString('zh-CN'))}</small>`:''}
    ${relaxation?`<small>GFN2-xTB · ${esc(relaxationLabel(p,relaxation))}</small>`:''}
    <button type="button" class="figure" data-act="lightbox" title="放大查看"><img src="${esc(localURL(fig.url))}" alt="${esc(fig.title)}"></button>
    <div class="thumbs">${p.figures.map((x,i)=>`<button type="button" data-act="figure" data-i="${i}" aria-pressed="${i===figure}" title="${esc(x.title)}">
      <img loading="lazy" src="${esc(localURL(x.url))}" alt="${esc(x.title)}"></button>`).join('')}</div>
    <small>${esc(fig.caption)}</small>
    <h3>图像解读</h3><p>${esc(fig.analysis)}</p>
    ${related.length?filesList(related):''}`
  return page(p,'结果图谱',(eligibleLi.size?btn('liCompareStart','原帧与 PBE0 对照','layers','outline'):'')+xrdEntry(p)+periodicEntry(p)+btn('structures','输入几何','cube','outline')+primary('go','文献与导出','data-i="4"'),`
    ${p.systems?.length===1?completionEntry(p):''}
    ${siteEntry(p)}
    ${gridRuns(p).length||gridRuns(p,true).length||gridRuns(p,'volume').length?`<div class="cg-shortcut row between wrap">
      <span>CP2K 独立实验保存在「计算与导入」，请在对应批次中复核并下载报告。</span>${go(2,'查看实验批次')}</div>`:''}
    ${originPanel(p,3)}
    ${frameOriginPanel(p,download)}
    ${sdfBanner(p,3,false,download)}
    ${conformerHistory(p)}
    ${torsionHistory(p)}
    ${gaussianHistory(p)}
    ${p.results.some(r=>r.engine==='gaussian')?`<div class="cg-shortcut row between wrap">
      <span>另选 G09 独立任务或 Opt Freq 连算日志，不改本页记录。</span>
      ${btn('g09OptOpen','读取 Gaussian 优化','layers','outline','aria-haspopup="dialog"')}
      ${btn('g09ModesOpen','读取 Gaussian 振动','profile','outline','aria-haspopup="dialog"')}
      ${btn('g09CombinedOpen','读取 Gaussian 连算','next','outline','aria-haspopup="dialog" title="一份 Opt Freq 日志"')}
      ${btn('g09PairOpen','核对优化与频率','swap','outline','aria-haspopup="dialog"')}
      ${btn('g09ThermoOpen','核对 Gaussian 热化学','ruler','outline','aria-haspopup="dialog"')}</div>`:''}
    ${basis}${esp}${front}${media}
    ${!front&&Object.hasOwn(frontierPlans,p.selected_plan_id)&&p.results.some(r=>r.engine==='pyscf')?`<div class="cg-shortcut row between wrap">
      <span>普通单点没有同盒 HOMO / LUMO 对照。可另行预览，核对后再授权。</span>${go(2,'前线轨道对照入口')}</div>`:''}
    ${(basis||esp||front||media)&&!fig&&!cards?go(2,basis||esp||front?'返回计算与导入':'返回配对单点与输入文件'):`<div class="columns results">
      <section class="pane">${figures}</section>
      <section class="pane"><h2>计算记录</h2>
        ${cards||(basis?`<div class="no-results">${icon('layers',38)}<h3>换基组复算已独立保存</h3>
          <p>在上方选择批次核对两档结果。这里仅列常规计算与导入记录。</p>${go(2,'返回计算与导入')}</div>`:esp?`<div class="no-results">${icon('molecule',38)}<h3>静电势已单独保存</h3><p>在上方选择批次核对表面采样值及 CUBE。这里仅列常规计算与导入记录。</p>${go(2,'返回计算与导入')}</div>`:front?`<div class="no-results">${icon('orbit',38)}<h3>轨道对照已单独保存</h3>
          <p>在上方选择批次核对能级、格点和 CUBE。这里仅列常规计算与导入记录。</p>${go(2,'返回计算与导入')}</div>`:
          `<div class="no-results">${icon('lab',38)}<h3>${p.xrd_runs?.length?'粉末衍射已独立保存':'暂无计算结果'}</h3>${p.xrd_runs?.length?'<p>从页首「粉末衍射」重核并下载。此处只列常规计算与导入。</p>':''}
          <p>输入几何仅供检查，不能据此判断稳定性或能量。</p>${go(2,'运行或导入日志')}</div>`)}
      </section>
    </div>`}`)
}

// Status is independent of method cost and does not count a renderer as a solver.
export function planStatus(p,plan,caps) {
  if(!plan.ready) return '仅规划'
  return p.structures.length&&plan.engines.some(id=>caps?.[id]?.available)?'本机已配置':'需外部环境'
}

export function xtbInputs(p) {
  const s=p.systems[0],geometry=p.structures.find(g=>g.id===s.id)
  const fields=[
    ['结构',geometry?`${geometry.formula} · ${geometry.atoms.length} 原子`:'待检查'],
    ['总电荷',s.charge==null?'未知':`${s.charge>0?'+':''}${s.charge} e`],
    ['自旋多重度',s.multiplicity??'未知'],
    ['环境',p.solvent||'无隐式溶剂']
  ]
  return `<dl class="xtb-input">${fields.map(([name,value])=>`<div><dt>${name}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>
    <p>${pointOrigin(p)?'下方「本机软件」中的单点入口用于固定构型初筛，':'固定构型单点初筛，'}采用内置参数。输入坐标用 Å，总能用 Eₕ，原子力为负梯度（Eₕ/bohr），部分电荷用 e。只计算整套结构，不做优化，单个总能不能给出结合自由能。</p>`
}

export function atomRows(result,p) {
  const {force_vectors_au:forces,atomic_charges_e:charges,atom_count:n}=result
  const atoms=p.structures.find(g=>g.id===result.system_id)?.atoms
  if(result.status!=='success'||result.engine!=='xtb'||!n||atoms?.length!==n||
    !Array.isArray(forces)||forces.length!==n||!Array.isArray(charges)||charges.length!==n||
    forces.some(v=>!Array.isArray(v)||v.length!==3||!v.every(Number.isFinite))||
    !charges.every(Number.isFinite)) return []
  return atoms.map((a,i)=>({number:i+1,element:a.element,charge:charges[i],force:Math.hypot(...forces[i]),vector:forces[i]}))
}
function bar(value,max,signed) {
  const span=max?Math.abs(value)/max*(signed?49:99):0,origin=signed?50:0
  const start=origin-(value<0?span:0)
  return `<svg class="atom-bar" viewBox="0 0 100 12" preserveAspectRatio="none" aria-hidden="true">
    <rect width="100" height="12" fill="#f0f4f6"/>
    <rect x="${start}" width="${span}" height="12" fill="${!signed?'#367bb0':value<0?'#008478':'#bb7234'}"/>
    ${signed?'<path d="M50 0v12" stroke="#657983"/>':''}</svg>`
}
export function atomicTable(rows,order='number') {
  const sorted=rows.slice().sort((a,b)=>order==='force'?b.force-a.force:order==='charge'?b.charge-a.charge:a.number-b.number)
  const maxF=Math.max(...rows.map(r=>r.force)),maxQ=Math.max(...rows.map(r=>Math.abs(r.charge)))
  const cell=(v,max,signed)=>`<td title="${v}">${formatValue(v)}${bar(v,max,signed)}</td>`
  return `<table><thead><tr><th>原子</th><th>|F| · Eₕ/bohr</th><th>q · e</th></tr></thead>
    <tbody>${sorted.map(r=>`<tr><th scope="row">${r.number} ${esc(r.element)}</th>${cell(r.force,maxF,false)}${cell(r.charge,maxQ,true)}</tr>`).join('')}</tbody></table>`
}
function atomicResults(result,p,index) {
  const rows=atomRows(result,p)
  if(!rows.length) return ''
  return `<details class="atom-data" open>
    <summary>逐原子结果 · ${rows.length} 个原子</summary>
    <label class="row between">排序方式<select data-atoms="${index}">
      <option value="number">输入序号</option><option value="force">力的大小 ↓</option><option value="charge">部分电荷 ↓</option>
    </select></label>
    <div class="atom-table" role="region" tabindex="0" aria-label="逐原子力与部分电荷">${atomicTable(rows)}</div>
    <small>蓝条为力的大小，电荷以中线为零，左负右正。长度按本次各列最大绝对值缩放。部分电荷依赖模型，力的分量与原始值见 CSV。</small>
  </details>`
}
