// UI navigation only. These states exercise branching, never supply calculation results.
import assert from 'node:assert/strict'
import test from 'node:test'
import {findTools, toolIds, toolRoute} from '../../molweave/task_finder.mjs'
import {studyRoutes, exercises, exerciseLabel, routeMarkdown, version} from '../../molweave/study_routes.mjs'
import {currentRelease} from '../../web/assets/releases.js'
import {gridEntry} from '../../web/assets/grid.js'
import {trajectorySystems} from '../../web/assets/trajectory.js'
import {canRun} from '../../web/assets/pages.js'
import {stepAvailable} from '../../web/assets/finder.js'

const gas='xtb-gfn2', hf='hf-sto3g', crystal='cp2k-pbe-d3', rd='rdkit-conformers', li='li-pbe0-svp'
const available={available:true}
const capabilities={xtb:available,pyscf:available,cp2k:available,rdkit:available,vmd:available}
const boot={capabilities,assistant:available}
const without={capabilities:{}}
const selector=(id,state,options)=>toolRoute(id,state,options).target?.selector
const action=key=>'[data-act="'+key+'"]'
const at=(key,i)=>action(key)+'[data-i="'+i+'"]'
const result=(plan_id,engine,fields={})=>({engine,source:engine,status:'success',plan_id,...fields})
const freq=fields=>result(gas,'xtb-frequencies',{termination:'completed',electronic_converged:true,...fields})

function state(id=gas,engine='xtb') {
  const system={id:'s1',format:'xyz',role:'primary',charge:0,multiplicity:1,fragments:[]}
  const structure={...system,atoms:['O','H','H'].map(element=>({element}))}
  const project={
    selected_plan_id:id, plans:[{id,ready:true,engines:[engine],system_ids:['s1']}],
    systems:[system], structures:[structure], results:[], files:[{scope:'plan'}]
  }
  return {step:2,boot,project}
}
function bulk() {
  const s=state(crystal,'cp2k'), p=s.project
  Object.assign(p.systems[0],{role:'bulk',format:'cif'})
  Object.assign(p.structures[0],p.systems[0],{atoms:[{element:'Si'}],periodic:true,
    cell:[[5,0,0],[0,5,0],[0,0,5]],pbc:[true,true,true]})
  return s
}

test('goals, short names, bilingual fragments, filenames and full-width input',()=>{
  const cases={
    'path-replay':['核对两侧松弛 ZIP','路径回放','松弛报告','核对两侧末态频率 ZIP','末态频率 ZIP','频率包重放','path-minima.zip','path-descent.zip','path replay','路径三点','导出路径三点','路径三点交接','三点电子能','PySCF 三点','路径三点复算','三点日志','核对三点日志','路径三点日志','G09 三点日志','Gaussian 09 三点日志','重看三点结果','重看结果','三点结果','三点同源对照','MW-path-PBE0.zip','MW-path-G09.zip'],
    'path-seed':['准备构型路径','路径插值','绕单键转动','甲酸路径','正丁烷','路径预算','两侧松弛','核对落点','核对两侧末态频率','两侧末态频率','末态频率','局部极小值','path minima','n-butane','NEB','CI-NEB','能量路径','爬山图像','峰顶曲率','一阶鞍点','负模'],
    assembly:['搭建双片段','两个 XYZ','锚距','dimer'],
    pubchem:['PubChem','CID','名称找结构','查 CID'],
    'li-receive':['核对换基组 ZIP','复核换基组结果','收到换基组结果','li_basis.zip','锂氧距离','两份换基组结果','单锂 A/B 对照','锂氧距离变化'],
    'li-basis':['单水合锂','换基组复算','def2-TZVP'],
    'mrc-handoff':['MRC','mrc2014','CUBE 转 MRC','CCP4','等值面偏移','PyMOL 体数据交接','CUBE 等值面','三维读图','逐格取值','isosurface','格点读数'],
    'screening-receive':['核对检索与筛读','收到筛读包','汇总 ZIP','筛读差异','筛读对照','Screening.zip'],
    'bib-files':['核对两份书目','书目对照','两份书目','比较 ENW','RIS 对照','核对副本'],
    'report-check':['核对报告 ZIP','报告核验','收到报告','SHA256SUMS','manifest','校验清单'],
    'gaussian-input':['.gjf','.com','Gaussian 输入','高斯输入文件','笛卡尔坐标','G09 输入'],
    'gaussian-combined':['Opt Freq','Opt+Freq','Link1','连算','Gaussian 一个日志','高斯优化频率连算'],
    'gaussian-pair':['Gaussian 优化与频率','G09 Opt Freq','末步结构','核对优化与频率','频率输入'],
    'gaussian-thermo':['Gaussian 热化学','G09 频率热化学','ZPE','吉布斯自由能','Gibbs','热校正'],
    'gaussian-opt':['Gaussian 09 Opt','高斯优化','dvb_gopt.log','G09 优化诊断','步数耗尽'],
    plan:['无结构先提方案','只有研究问题','没有结构文件','从文字开始','文字起步','纯文字'],gaussian:['G 09 .LOG','我有 Gaussian 的 log 想看振动','benZene_freq.OUT','高斯拉曼'],
    'ir-compare':['把透过率对照红外','％Ｔ','吸光度.CSV','FT-IR','tSv'],xyz:['XYZ 多帧测量','多 帧 ＸＹＺ','二面角','RMSD'],
    sdf:['.SDF 选构型','mol 选构象'],lithium:['锂离子配位','Li⁺配位'],frontier:['HOMO/LUMO',' ｈＯＭＯ　lumo '],
    difference:['差分密度','电子密度差'],esp:['分子表面静电势','ESP'],isotope:['同位素','氘代'],
    xrd:['CIF 粉末衍射','XRD','pXrD','2θ'],cp2k:['CP2K 晶格'],kpoints:['cp2k k 点采样'],volume:['体积扫描'],
    energy:['换单位','比较计算结果','kJ / mol'],search:['文献检索','搜论文'],journal:['中文期刊','按刊名找 ISSN'],
    'lammps-msd':['MSD','LAMMPS 均方位移','均方位移','mean squared displacement','平均平方位移','展开坐标'],
    'periodic-rdf':['RDF','近邻明细','RDF 近邻明细','最近镜像','周期近邻明细','LAMMPS','dump custom','.lammpstrj','LAMMPS轨迹','径向分布函数','液相周期轨迹','g_AB(r)','radial distribution function'],
    'evidence-compare':['跨项目文献证据对照','同一篇论文','证据矩阵','跨方案文献'],
    checklist:['分区核对','中科院分区核对'],method:['读方法段'],endnote:['EndNote','导出 ris'],
    word:['WORD','写方案','.docx'],ai:['aI','AI 解读'],history:['切换历史项目','换个项目'],examples:['CO₂','没装引擎'],
    frame:['SDF 原帧','xyz选帧'],frequency:['xTB 振动'],merge:['多组文献合并'],
    'search-summary':['多轮汇总','多轮检索','补查新增','多轮共有','本机筛读','筛读决定','拟保留','核对拟保留','筛读到 EndNote'],
    import:['GB/T 7714','导入题录','Web of Science','wos','savedrecs.txt'],returns:['两次对照','检索历史']
  }
  for (const [id,terms] of Object.entries(cases))
    for (const query of terms) assert.equal(findTools(query)[0]?.id,id,query)
  assert.deepEqual(findTools('红外').map(t=>t.id),['gaussian','ir-compare','infrared'])
  assert.ok(findTools('CIF').some(t=>t.id==='structure'))
  assert.deepEqual(findTools(' \t ').map(t=>t.id),toolIds)
  for(const item of findTools('')) assert.equal(findTools(item.title)[0]?.id,item.id,item.title)
})

test('MRC handoff is independent of the old Cube slice and all rendering engines',()=>{
  assert.equal(findTools('读 Cube 截面')[0].id,'cube')
  for(const s of [{step:0,boot:without},state(),bulk()]) {
    assert.equal(selector('mrc-handoff',s),action('mrcOpen'))
    assert.equal(toolRoute('mrc-handoff',s).target.step,0)
  }
})

test('report inspection goes straight to the read-only tool even without a project',()=>{
  for (const s of [{step:0,boot:without},state(),bulk()]) {
    assert.equal(selector('path-replay',s),action('pathReplay'))
    assert.equal(selector('path-seed',s),action('pathSeed'))
    assert.equal(selector('assembly',s),action('assembly'))
    assert.equal(selector('pubchem',s),action('pubchem'))
    assert.equal(selector('li-receive',s),action('liReceive'))
    assert.equal(toolRoute('li-receive',s).target.step,0)
    assert.equal(selector('screening-receive',s),action('screeningReceive'))
    assert.equal(toolRoute('screening-receive',s).target.step,0)
    assert.equal(selector('bib-files',s),action('bibFiles'))
    assert.equal(toolRoute('bib-files',s).target.step,0)
    assert.equal(selector('report-check',s),action('reportCheck'))
    assert.equal(toolRoute('report-check',s).target.step,0)
  }
})

test('one-file Opt Freq is accessible alongside the two-file review without a project',()=>{
  assert.ok(findTools('G09 Opt Freq').slice(0,2).some(t=>t.id==='gaussian-combined'))
  for(const s of [{step:0,boot:without},state(),bulk()]) {
    assert.equal(selector('gaussian-input',s),action('g09InputOpen'))
    assert.equal(selector('gaussian-combined',s),action('g09CombinedOpen'))
    assert.equal(selector('gaussian-pair',s),action('g09PairOpen'))
  }
})

test('RDF and MSD are independent of projects and nonperiodic trajectory results',()=>{
  for (const s of [{step:0,boot:without},state(),state('md-liquid'),bulk()]) {
    assert.equal(selector('lammps-msd',s),action('lammpsMsdOpen'))
    assert.equal(selector('periodic-rdf',s),action('periodicRdfOpen'))
  }
})

test('no raw query, private fields, injected attributes or short-token substrings',()=>{
  for(const q of [null,34,{},'. /+','AI'.repeat(61),'catalog','mail','first','XRDxx','wording','nanotxt42'])
    assert.deepEqual(findTools(q),[],String(q))
  const s=state(), canary='PrivateOnly39642'
  Object.assign(s.project,{name:canary,direction:canary,results:[result(gas,canary)]})
  s.project.structures[0].name=canary
  s.project.systems[0].text=canary
  s.boot={...boot,token:canary}
  const before=structuredClone(s)
  const list=findTools('Gaussian .log <img src="'+canary+'">',s)
  assert.ok(list.length)
  assert.ok(!JSON.stringify([...list,...findTools('',s)]).includes(canary))
  assert.deepEqual(findTools(canary,s),[])
  assert.deepEqual(s,before)
  assert.equal(toolRoute(canary,s),null)
})

test('no project, dirty draft, unselected plan, inactive plan and changed controls narrow the same route',()=>{
  const s=state(hf,'pyscf')
  assert.equal(selector('frontier',s),action('frontierOpen'))
  assert.equal(selector('frontier',{...s,dirty:true}),'#generate')
  assert.equal(selector('frontier',s,{available:step=>step<2}),action('compare'))
  assert.equal(selector('frontier',s,{available:()=>false}),undefined)
  s.project.selected_plan_id=null
  assert.equal(selector('frontier',s),at('focus',0))
  assert.equal(selector('journal',s),action('selectPlan'))
  s.project.plans[0].ready=false
  assert.equal(selector('frontier',s),'#direction')
  s.project.selected_plan_id=hf
  assert.equal(selector('journal',s),action('lookup'))
  assert.equal(selector('word',s),action('researchOpen'))
  assert.equal(toolRoute('ai',{...s,boot:without}).status,'prepare')
  for(const job of ['queued','running']) assert.ok(findTools('',{...s,job:{status:job}}).every(x=>!x.target))
})

test('direct engine controls follow the workbench; missing engines preserve previews and saved fields',()=>{
  for(const [id,engine,key] of [[gas,'xtb','xtb'],[hf,'pyscf','quantum'],[rd,'rdkit','conformers'],[crystal,'cp2k','cp2k']]) {
    const s=id===crystal?bulk():state(id,engine)
    for(const b of [boot,without]) {
      const {status,target}=toolRoute(key,{...s,boot:b})
      assert.equal(status==='ready',canRun(s.project,b.capabilities,engine))
      assert.equal(target.selector,b===boot?action('run')+'[data-engine="'+engine+'"]':action('files'))
    }
  }
  const s=state(hf,'pyscf')
  s.boot=without
  for(const key of ['esp','frontier']) {
    assert.match(toolRoute(key,s).hint,/未配置/)
    assert.equal(selector(key,s),action(key+'Open'))
    s.project[key+'_runs']=[result(li,'pyscf'),result(hf,'pyscf'),result(hf,'pyscf',{status:'failed'})]
    assert.equal(selector(key,s),at(key+'View',1))
    delete s.project[key+'_runs']
  }
  s.project.systems[0].multiplicity=3
  assert.equal(toolRoute('esp',s).status,'prepare')
  s.project.systems[0].multiplicity=1
  s.project.structures[0].atoms[0].element='Fe'
  assert.equal(toolRoute('frontier',s).status,'prepare')
})

test('project alternatives precede lithium forks, dedicated inputs and engines stay separate',()=>{
  const s=state(),p=s.project,opts={available:()=>true}
  p.plans.push({id:li,ready:true,engines:['pyscf']})
  assert.equal(selector('lithium',s,opts),at('focus',1))
  p.selected_plan_id=li
  assert.equal(selector('quantum',s,opts),action('liPreview'))
  p.plans.pop()
  p.selected_plan_id=gas
  assert.equal(selector('lithium',s,opts),action('liFork'))
  assert.equal(selector('li-cp',s,opts),action('liCpFork'))
  const pair=state('xtb-alpb','xtb-alpb')
  assert.equal(selector('inputs',pair),action('pairPreview'))
  assert.match(toolRoute('solvent',pair).hint,/未配置/)
  pair.boot={capabilities:{'xtb-alpb':available}}
  assert.match(toolRoute('solvent',pair).hint,/气相只算一次/)
  assert.notEqual(toolRoute('xyz',pair).status,'ready')
})

test('same-run IR, modes and isotope selection, older frequencies, gas restrictions and late result rejection',()=>{
  const s=state()
  const r=result(gas,'xtb-relax',{atom_count:3,geometry_converged:true,electronic_converged:true,termination:'converged'})
  s.project.results=[r,freq({infrared:true}),freq({}),freq({plan_id:rd,infrared:true}),
    freq({comparison:true,infrared:true}),freq({status:'failed',infrared:true}),freq({source:'import',infrared:true})]
  assert.equal(selector('infrared',s),at('infraredOpen',1))
  assert.equal(selector('ir-compare',{...s,boot:without}),at('infraredOpen',1))
  assert.equal(selector('frequency',s),'select[data-mode-list="2"]')
  assert.equal(selector('isotope',s),at('isotopeOpen',2))
  assert.equal(selector('isotope',s,{available:(_,sel)=>!sel.includes('data-i="2"')}),at('isotopeOpen',1))
  assert.equal(selector('geometry',s),at('geometryOpen',0))
  s.project.results[1].infrared=false
  assert.equal(selector('ir-compare',s),action('g09ModesOpen'))
  assert.equal(selector('infrared',s),at('frequencyPreview',0))
  assert.equal(toolRoute('infrared',s).status,'prepare')
  s.project.results=[r]
  assert.equal(selector('frequency',s),at('frequencyPreview',0))
  r.geometry_converged=false
  assert.equal(selector('frequency',s),action('relaxOpen'))
  assert.equal(toolRoute('geometry',s).status,'prepare')
  s.project.structures[0].atoms=Array(33).fill({element:'C'})
  assert.equal(selector('frequency',s),'#direction')
})

test('original trajectory and SDF group, no conversion service and no borrowed result',()=>{
  const s=state(), p=s.project
  assert.equal(trajectorySystems(p).length,1)
  assert.equal(selector('xyz',s),at('fileTab',2))
  assert.match(toolRoute('energy',s).hint,/同源原帧/)
  p.results=[result(gas,'trajectory'),result(gas,'trajectory',{association:true})]
  for(const [key,name] of Object.entries({batch:'trajectoryBatch',energy:'energyOpen',frame:'frameOpen',neighbors:'neighborOpen'}))
    assert.equal(selector(key,s),at(name,0))
  p.results=[]
  p.sdf_group={}
  assert.equal(selector('energy',s),action('energyOpen')+'[data-source="sdf"]')
  assert.equal(selector('xyz',s),action('sdfTrajectory'))
  p.selected_plan_id=null
  assert.equal(selector('frame',s),action('frameOpen')+'[data-source="sdf"]')
  assert.equal(toolRoute('xyz',s).status,'prepare')
  const c=bulk()
  assert.equal(trajectorySystems(c.project).length,0)
  assert.equal(selector('xyz',c),action('structureFile'))
})

test('bulk and vacuum-layer cases differ; grid selectors match actual CP2K buttons',()=>{
  const s=bulk(),p=s.project
  assert.equal(selector('periodic',s),action('periodicOpen'))
  assert.equal(selector('xrd',s),action('xrdOpen'))
  for(const [key,mode] of [['grid',false],['volume','volume'],['kpoints',true]]) {
    const t=toolRoute(key,{...s,boot:without})
    assert.match(t.hint,/未配置 CP2K/)
    assert.ok(gridEntry(p,mode).includes(t.target.selector.slice(1,-1)))
  }
  p.systems[0].role=p.structures[0].role='surface'
  assert.equal(toolRoute('xrd',s).status,'prepare')
  assert.equal(toolRoute('periodic',s).status,'ready')
  p.structures[0].pbc[2]=false
  assert.equal(toolRoute('periodic',s).status,'prepare')
})

test('reading, evidence, unsaved export, ordinary selections and returns have separate requirements',()=>{
  const s=state(),p=s.project
  assert.equal(selector('reading',s),action('importRefs'))
  assert.equal(selector('endnote',s),action('importRefs'))
  assert.equal(selector('returns',s),action('lookup'))
  p.literature=[{}]
  assert.equal(selector('search-summary',s),action('lookup'))
  p.search_history=[{kind:'import'}]
  assert.equal(selector('search-summary',s),action('summaryOpen'))
  p.search_history=[{kind:'online',plan_id:rd,return_id:'a'.repeat(32)}]
  assert.equal(selector('returns',s),action('lookup'))
  p.search_history[0].plan_id=gas
  assert.equal(selector('returns',s),action('returnsOpen'))
  assert.equal(selector('reading',s),action('library'))
  s.search={view:'library'}
  assert.equal(selector('reading',s),action('readingOpen'))
  assert.equal(selector('endnote',s),action('library'))
  p.selected_bibliography_ids=['one']
  assert.equal(selector('endnote',s),'.writing-guide summary')
  const blocked=toolRoute('report',s,{available:(_,sel)=>sel!==action('export')})
  assert.equal(blocked.status,'prepare')
  assert.equal(blocked.target.selector,'.package h2')
})

test('every task has a reachable direct destination, and never jumps beyond the available steps',()=>{
  const water=state(hf,'pyscf'),r=state(rd,'rdkit'),s=state(),lib=state(),seen=new Set()
  water.project.systems[0].fragments=[[1,2,3],[4,5,6]]
  water.project.structures[0].atoms.push(...water.project.structures[0].atoms)
  water.project.results=[result(hf,'pyscf',{density_difference:true})]
  r.project.results=[result(rd,'rdkit')]
  s.project.results=[result(gas,'trajectory'),freq({infrared:true}),result(gas,'xtb',{medium:'gas',converged:true})]
  lib.search={view:'library'}
  Object.assign(lib.project,{literature:[{}],selected_bibliography_ids:['x'],
    search_history:[{kind:'online',plan_id:gas,return_id:'b'.repeat(32)}]})
  for (const scene of [{step:0},state(),bulk(),water,lib,r,s,state('xtb-alpb'),state(li,'pyscf'),state('li-cp-pbe0-svp','pyscf')]) {
    for (const t of findTools('',scene)) {
      assert.ok(stepAvailable(scene,t.target.step),t.id)
      if(t.status==='ready') seen.add(t.id)
    }
  }
  assert.deepEqual(toolIds.filter(k=>!seen.has(k)),[])
})

test('study routes are ordered, bounded, immutable instructions using only registered targets',()=>{
  const ids=studyRoutes.map(r=>r.id)
  assert.equal(version,currentRelease)
  assert.equal(new Set(ids).size,ids.length)
  for(const key of ['start','input','butane','gaussian','frames','interaction','solvent','fields',
    'vibrations','trajectory','crystal','papers','delivery']) assert.ok(ids.includes(key))
  const text=value=>{
    assert.equal(typeof value,'string')
    assert.ok(value.trim().length>0)
    assert.doesNotMatch(value,/[<>\u0000-\u001f]|https?:|\]\(/)
  }
  assert.ok(Object.isFrozen(studyRoutes))
  for(const r of studyRoutes) {
    assert.match(r.id,/^[a-z-]+$/)
    assert.ok(Object.isFrozen(r)&&Object.isFrozen(r.steps))
    for(const key of ['title','brief','group','materials']) text(r[key])
    assert.ok(r.steps.length>=3&&r.steps.length<=6)
    for(const s of r.steps) {
      for(const key of ['title','action','read','limit']) text(s[key])
      assert.ok(Object.isFrozen(s)&&Object.isFrozen(s.targets))
      assert.ok(s.targets.length>=1&&s.targets.length<=3)
      for(const t of s.targets) {
        assert.ok(Object.isFrozen(t))
        text(t.label)
        assert.ok(toolIds.includes(t.id)&&t.id!=='study-routes',t.id)
      }
    }
  }
})

test('only matching tools mention an original exercise number; the 0.42 collection adds none',()=>{
  const numbers=Array.from({length:41},(_,n)=>35+n).filter(n=>n!==42)
  assert.deepEqual(Object.keys(exercises).map(Number),numbers)
  assert.ok(Object.isFrozen(exercises))
  for(const bad of [null,undefined,42,0,76,'75',35.1,{},true]) assert.equal(exerciseLabel(bad),'')
  assert.equal(exerciseLabel(75),'配套练习 75 · 读取输入')
  const byExercise={
    35:['library'],36:['volume'],37:['reading'],38:['torsion'],39:['relax','frequency'],
    40:['journal'],41:['sdf'],43:['sdf'],44:['frame'],45:['energy'],46:['search'],
    47:['energy'],48:['periodic'],49:['forces'],50:['search'],51:['returns'],52:['solvent'],
    53:['isotope'],54:['merge'],55:['frontier'],56:['word'],57:['rankings'],58:['esp'],
    59:['xrd'],60:['method'],61:['infrared'],62:['gaussian'],63:['ir-compare'],64:[],
    65:['evidence-compare'],66:['periodic-rdf'],67:['periodic-rdf'],68:['periodic-rdf'],
    69:['import'],70:['gaussian-opt'],71:['gaussian-pair'],72:['gaussian-thermo'],
    73:['lammps-msd'],74:['gaussian-combined'],75:['gaussian-input']
  }
  for(const r of studyRoutes) {
    const markdown=routeMarkdown(r.id)
    const references=r.steps.flatMap(s=>s.targets).filter(t=>t.exercise!==null)
    for(const {exercise,id} of references) {
      assert.ok(Number.isInteger(exercise))
      assert.ok(byExercise[exercise]?.includes(id),r.id+' / '+id+' / '+exercise)
      assert.ok(markdown.includes(exerciseLabel(exercise)))
    }
    assert.deepEqual([...markdown.matchAll(/配套练习 (\d+) ·/g)].map(m=>Number(m[1])),references.map(t=>t.exercise))
  }
})

test('route availability follows the active page, actual controls, project and work in progress',()=>{
  for(const q of ['研究路线','继续路线','换路线','路线清单','研究路线图','如何开始','先做什么','工作流程','配套练习','Study Lab'])
    assert.equal(findTools(q)[0].id,'study-routes',q)
  const scene=state()
  scene.project.name='PRIVATE-LAB'
  scene.project.direction='PRIVATE-DIRECTION'
  scene.draft={name:'PRIVATE-DRAFT',systems:[{text:'PRIVATE-INPUT'}]}
  scene.boot={...boot,token:'PRIVATE-KEY'}
  for(let step=0;step<=4;step++) {
    const t=toolRoute('study-routes',{...scene,step})
    assert.equal(t.target.step,step)
    assert.equal(t.target.selector,action('studyRoutes'))
  }
  const saved=structuredClone(scene)
  const all=new Set(studyRoutes.flatMap(r=>r.steps.flatMap(s=>s.targets.map(t=>t.id))))
  for(const id of all) {
    for(const s of [{step:0},{...scene,dirty:true},scene,bulk(),state('xtb-alpb','xtb-alpb')]) {
      const item=toolRoute(id,s,{available:step=>stepAvailable(s,step)})
      assert.ok(item.hint&&item.target?.label,id)
      assert.ok(stepAvailable(s,item.target.step))
      assert.doesNotMatch(JSON.stringify(item),/PRIVATE-/)
      assert.equal(toolRoute(id,s,{available:()=>false}).target,null)
      assert.equal(toolRoute(id,s,{busy:true}).target,null)
    }
  }
  assert.deepEqual(scene,saved)
  assert.equal(selector('library',scene),action('library'))
  assert.equal(selector('library',{...scene,dirty:true}),'#generate')
  assert.match(toolRoute('library',scene).hint,/暂无/)
  scene.project.literature=[{}]
  assert.match(toolRoute('library',scene).hint,/校补/)
  assert.equal(toolRoute('library',{...scene,project:null}).status,'prepare')
})

test('a water project can move from an engine prerequisite to a result and evidence without treating a draft as a run',()=>{
  const r=studyRoutes.find(x=>x.id==='interaction')
  const routeTargets=r.steps.map(s=>s.targets.map(t=>t.id))
  assert.deepEqual(routeTargets,[['state','examples'],['plans'],['water-cp','li-cp','li-basis'],
    ['difference'],['search','method'],['checklist','endnote','report']])
  const s=state('pbe0-svp','pyscf'),p=s.project
  p.systems[0].fragments=[[1,2,3],[4,5,6]]
  p.structures[0].atoms.push(...p.structures[0].atoms)
  s.boot=without
  assert.equal(selector('water-cp',s),action('files'))
  assert.equal(toolRoute('difference',s).status,'prepare')
  assert.equal(toolRoute('search',s).status,'ready')
  s.boot=boot
  assert.equal(selector('water-cp',s),action('run')+'[data-engine="pyscf"]')
  assert.equal(toolRoute('difference',s).status,'prepare')
  p.results=[result('pbe0-svp','pyscf',{density_difference:true})]
  assert.equal(selector('difference',s),at('differenceOpen',0))
  assert.equal(toolRoute('difference',{...s,dirty:true}).status,'prepare')
  p.results[0].plan_id=li
  assert.equal(toolRoute('difference',s).status,'prepare')
})

test('portable Markdown is a static whitelist plus explicit one-based reading marks only',()=>{
  for(const r of studyRoutes) {
    const n=r.steps.length, plain=routeMarkdown(r.id)
    assert.ok(plain.includes(version)&&plain.includes('MolWeave contributors')&&plain.includes('保留来源'))
    assert.ok(plain.includes(r.materials)&&plain.includes(r.brief))
    assert.equal((plain.match(/〔未标记〕/g)||[]).length,n)
    assert.equal(plain.match(/^## /gm).length,n)
    const marked=routeMarkdown(r.id,[n,1])
    assert.equal(marked,routeMarkdown(r.id,[1,n]))
    assert.equal(marked.replaceAll('〔已读〕','〔未标记〕'),plain)
    assert.equal((marked.match(/〔已读〕/g)||[]).length,2)
    for(const [i,s] of r.steps.entries()) {
      assert.ok(marked.includes('## '+(i+1)+'. '+s.title+'　'+(i===0||i===n-1?'〔已读〕':'〔未标记〕')))
      for(const v of [s.action,s.read,s.limit,...s.targets.map(t=>t.label)]) assert.ok(plain.includes(v))
    }
    for(const bad of [null,'1',[1,1],[0],[n+1],[NaN],[-1],[true],['1'],new Array(1),[{}],{progress:[1]},[1.5]])
      assert.throws(()=>routeMarkdown(r.id,bad),/已读/)
    assert.equal(routeMarkdown(r.id),plain)
  }
  for(const unknown of ['../start','__proto__','toString',null,{id:'start'},['start'],'START','',1])
    assert.throws(()=>routeMarkdown(unknown),/研究路线/)
})

test('Li basis comparison is a distinct action only under the ready two-fragment project',()=>{
  const cp=state('li-cp-pbe0-svp','pyscf')
  assert.equal(selector('li-basis',cp),action('li_basisOpen'))
  assert.equal(selector('li-cp',cp),action('liCpPreview'))
  cp.boot=without
  assert.equal(selector('li-basis',cp),action('li_basisOpen'))
  cp.project.plans[0].ready=false
  for(const s of [cp,state(li,'pyscf'),state()]) assert.notEqual(selector('li-basis',s),action('li_basisOpen'))
})

test('neutral counterpoise only targets its separate budget review',()=>{
  const s=state('neutral-cp-pbe0-svp','pyscf')
  assert.equal(selector('quantum',s),action('neutralCpPreview'))
  assert.match(toolRoute('quantum',{...s,boot:without}).hint,/预览并下载输入/)
  for (const key of ['logs','cube','xyz'])
    assert.equal(toolRoute(key,s).status,'prepare')
  s.project.selected_plan_id=null
  assert.equal(selector('quantum',s),at('focus',0))
})
