import { referenceHeaders, refreshNote, validateRefresh } from './reference-day.js'
import { previewDeparture } from './preview-leave.js'
import { mrcHandoff } from './mrc-handoff.js'
import { liReceiver } from './li-receive.js'
import { reportChecker } from './report-check.js'
import { screeningReceiver } from './screening-receive.js'
import { studyGuide } from './study-routes.js'
import { finderButton, toolFinder } from './finder.js'
import { siteController, siteExample } from './site-energy.js'
import { forceController } from './force-view.js'
import { xrdController } from './xrd.js'
import { periodicController } from './periodic-neighbors.js'
import { energyController, historyMatches, projectHistory } from './frame-energy.js'
import { metalSpin } from './metal-spin.js'
import { siblingEnergy } from './sibling-energy.js'
import { completeModel } from './complete-model.js'
import { frameProjects } from './frame-project.js'
import { gaussianInput, gaussianInputKind } from './g09-input.js'
import { assemblyController } from './assembly.js'
import { pubchemController } from './pubchem.js'
import { molfileController, molfileKind } from './molfile.js'
import { gaussianController } from './conformer-g09.js'
import { conformerController } from './conformer-pbe0.js'
import { torsionController } from './torsion.js'
import { rankPreview } from './rank-preview.js'
import { researchDoc } from './research-doc.js'
import { lammpsMsd } from './lammps-msd.js'
import { periodicRdf } from './periodic-rdf.js'
import { evidenceMatrix } from './evidence-matrix.js'
import { bibFiles } from './bib-files.js'
import { referenceUpdates } from './reference-updates.js'
import { bibReturn } from './bib-return.js'
import { mergedLibrary } from './merged-library.js'
import { returnsController } from './search-returns.js'
import { summaryController } from './search-summary.js'
import { readingController } from './reading.js'
import { methodReader } from './method-reader.js'
import { citingWorks } from './citing.js'
import { referenceTrace } from './trace.js'
import { differenceController, differenceNotice } from './difference.js'
import { geometryController } from './geometry-view.js'
import { gridController } from './grid.js'
import { questionController } from './questions.js'
import { checklistController } from './checklist.js'
import { neighborController } from './neighbors.js'
import { liCompareController } from './li-comparison.js'
import { neutralCpController, neutralCpId } from './neutral-cp.js'
import { liCpDraft, liCpId, liCpPreview, liCpDirection } from './li-cp.js'
import { lithiumPreview, lithiumPlan, lithiumDraft } from './lithium.js'
import { trajectorySource } from './trajectory-batch.js'
import { showSeries } from './geometry-series.js'
import { trajectoryExample, trajectoryImporter } from './trajectory.js'
import { solvation } from './alpb.js'
import { espController } from './esp.js'
import { liBasisController } from './li-basis.js'
import { frontierController } from './frontier.js'
import { solventsController } from './solvents.js'
import { citationEntry, citationHTML, copyCredit } from './citation.js'
import { frequencies } from './frequency.js'
import { isotopes } from './isotopes.js'
import { pathReplay } from './path-replay.js'
import { pathSeed } from './path-seed.js'
import { xtbThermo } from './xtb-thermo.js'
import { infrared } from './infrared.js'
import { gaussianCombined } from './g09-combined.js'
import { gaussianThermo } from './g09-thermo.js'
import { gaussianPair } from './g09-pair.js'
import { gaussianOptimization } from './g09-opt.js'
import { gaussianVibrations } from './g09-vibrations.js'
import { switchPrompt } from './switch.js'
import { curation } from './curation.js'
import { relaxation } from './relax.js'
import { batchController } from './batch.js'
import { referenceImporter, cslFile } from './csl.js'
import { collectionTitles, libraryForm, libraryChanged, libraryIds, ordinaryRecords, readLibraryFilter } from './library.js'
import { $, $$, esc, btn, tool, icon, engineName, warnings, localURL } from './ui.js'
import { discovery } from './discovery.js'
import { Scene, sceneHTML, legend } from './scene.js'
import { draftFrom, blankSystem, duplicateSystem, payload, inputView, showDraft, directions, formats, systemTabs, systemOverview, structureFormat } from './model.js'
import { formatValue, download, plansView, runView, resultView, compareContent, selected, initialFigure, canRun, atomRows, atomicTable, xtbInputs } from './pages.js'
import { evidenceView, referenceLocation, resetSearch, matches, changed, strictDraftEdited, searchPayload, schemes, canReview, reviewForm } from './evidence.js'

const state={step:0,boot:null,active:0,project:null,dirty:false,focus:0,figure:0}
const root=$('#app'), modal=$('dialog'), notice=$('#notice')
const steps=['体系与机理','方案对比','计算与导入','结果图谱','文献与导出']
const views=[inputView,plansView,runView,resultView,evidenceView]
let scene,dialogScene,notifyTimer,afterConfirm,locked=false,previewTimer
let keyboard=false,focusKey='',nextFocus=null

// Retain keyboard position across a re-render without persisting any user-entered values.
function focusSelector(el) {
  if(!root.contains(el)) return ''
  const keys=['data-act','data-i','data-book','data-ref','data-frame','data-engine','data-mode','data-mode-list','data-ext','data-scheme','data-grid-id','data-system','data-field']
  if(el.matches('[name=scheme],[name=rank]')) keys.push('name','value')
  const attrs=keys.filter(k=>el.hasAttribute(k)).map(k=>`[${k}="${CSS.escape(el.getAttribute(k))}"]`)
  return attrs.length?el.localName+attrs.join(''):el.id?'#'+CSS.escape(el.id):''
}
function focusAfterUpdate() {
  if(nextFocus?.isConnected&&keyboard&&!modal.open) nextFocus.focus({preventScroll:true})
  nextFocus=null
}
document.addEventListener('pointerdown',()=>{keyboard=false;focusKey=''})
document.addEventListener('keydown',()=>{keyboard=true},true)
document.addEventListener('focusin',e=>{if(keyboard&&root.contains(e.target)) focusKey=focusSelector(e.target)})
const endpoint=(path='')=>`/api/projects/${encodeURIComponent(state.project.id)}${path}`

// Independent projects may be saved while the original workbench still
// holds unsaved inputs, references or selections. Opening is a separate
// decision in that case, never an implicit discard.
function openSavedProject(id) {
  return replaceDraft(()=>busy('正在读取项目…',async()=>{
    const item=await api('/api/projects/'+encodeURIComponent(id))
    if(item.id!==id) throw Error('项目已变化，请重新查找。')
    load(item,item.selected_plan_id?(item.results.length||item.media_runs?.length||item.li_basis_runs?.length?3:2):1)
  }))
}
function openIndependent(p,source) {
  const open=()=>{state.draftOrigin=null;load(p,1)}
  if(!hasChanges()) return open()
  confirmAction(source+'已另存为独立项目',`<p>「${esc(p.name)}」可从历史项目打开。取消或关闭此窗会保留当前编辑。</p>`,
    '放弃修改并打开新项目',open,'放弃当前未保存的输入、检索词、书目草稿或选择，前往新项目。')
}
const g09InputUI=gaussianInput({state,api,dialog,downloadPath,editSystems})
const molfileUI=molfileController({state,api,dialog,downloadPath,editSystems,busy,
  hasChanges:()=>hasChanges(),openProject:p=>openIndependent(p,'构型组')})
const assemblyUI=assemblyController({state,api,dialog,downloadPath,editSystems})
const pubchemUI=pubchemController({state,api,dialog,downloadPath,editSystems,
  local:()=>molfileUI.open($('[data-act=molfileOpen]',root))})
const frameUI=frameProjects({state,api,endpoint,dialog,busy,downloadPath,hasChanges:()=>hasChanges(),
  openProject:p=>openIndependent(p,'原帧')})
const metalUI=metalSpin({state,api,endpoint,dialog,downloadPath})
const siblingUI=siblingEnergy({state,api,endpoint,dialog,downloadPath,openProject:openSavedProject})
const modelUI=completeModel({state,api,endpoint,dialog,busy,readFile,hasChanges:()=>hasChanges(),
  openProject:p=>openIndependent(p,'补充结构后')})
const siteUI=siteController({state,api,endpoint,dialog,downloadPath})
const forceUI=forceController({state,api,endpoint,dialog,downloadPath})
const xrdUI=xrdController({state,api,endpoint,dialog,busy,render,downloadPath})
const periodicUI=periodicController({state,api,endpoint,dialog,downloadPath})
const energyUI=energyController({state,api,endpoint,dialog,closeModal,openFrame:frameUI.actions.frameOpen,downloadPath})
const trajectoryUI=trajectoryImporter({state,dialog,busy,load,api,endpoint,pickFile,readFile})
const booksUI=curation({state,dialog,closeModal,busy,api,endpoint,render,toast,keepSelection})
const msdUI=lammpsMsd({state,api,dialog,downloadPath})
const rdfUI=periodicRdf({state,api,dialog,downloadPath})
const g09ThermoUI=gaussianThermo({state,api,dialog,downloadPath,
  openModes:(...args)=>g09ModesUI.openFile(...args)})
const g09PairUI=gaussianPair({state,api,dialog,downloadPath,
  openReader:(kind,...args)=>(kind==='opt'?g09OptUI:g09ModesUI).openFile(...args)})
const g09OptUI=gaussianOptimization({state,api,dialog,downloadPath,openPair:g09PairUI.open})
const g09ModesUI=gaussianVibrations({state,api,dialog,downloadPath,openPair:g09PairUI.open,openThermo:g09ThermoUI.open})
const combinedUI=gaussianCombined({state,api,dialog,downloadPath,opt:g09OptUI,freq:g09ModesUI})
const replayUI=pathReplay({state,api,dialog,downloadPath})
const pathUI=pathSeed({state,api,dialog,downloadPath})
const xtbThermoUI=xtbThermo({state,api,endpoint,dialog,downloadPath,openPath:pathUI.open})
const infraredUI=infrared({state,api,endpoint,dialog,downloadPath})
const isotopeUI=isotopes({state,api,endpoint,dialog,downloadPath})
const frequencyUI=frequencies({state,api,endpoint,busy,dialog,closeModal,job,replaceDraft,fresh,toast,downloadPath})
const relaxUI=relaxation({state,api,endpoint,busy,dialog,closeModal,job,replaceDraft,fresh,toast})
const pairUI=solvation({state,api,endpoint,busy,dialog,closeModal,job})
const espUI=espController({state,api,endpoint,busy,dialog,load,toast,downloadPath})
const neutralUI=neutralCpController({state,api,endpoint,busy,dialog,closeModal,job,modal,toast})
const liBasisUI=liBasisController({state,api,endpoint,busy,dialog,load,toast,downloadPath})
const frontierUI=frontierController({state,api,endpoint,busy,dialog,load,toast,downloadPath})
const solventUI=solventsController({state,api,endpoint,busy,dialog,load,toast,downloadPath})
const liUI=liCompareController({state,api,endpoint,busy,dialog,replaceDraft,fresh,toast,downloadPath})
const batchUI=batchController({state,api,endpoint,dialog,closeModal,busy,job,pickFile,readFile,downloadPath,formatValue})
const neighborUI=neighborController({state,api,endpoint,busy,dialog,downloadPath,openBatch:batchUI.actions.trajectoryBatch})
const discoveryUI=discovery({state,dialog,closeModal,busy,api,endpoint,render,toast,keepSelection,
  compare:(ids,button)=>returnsUI.view(ids,button)})
const importUI=referenceImporter({state,api,endpoint,busy,dialog,finish:finishImport,openDoi:discoveryUI.openImportedDoi})
const bookActions={
  correct:booksUI.actions.bookCorrect,review(ids) {
    const s=state.search
    for(const id of ids) s.library.ids.add(id)
    if(s.view!=='library') Object.assign(s,{view:'library',page:0,source:''})
    state.archive=null
    render(true)
    const button=$('[data-act=saveLibrary]')
    button?.focus({preventScroll:true})
    button?.scrollIntoView({block:'center'})
    toast(`已在一般文库勾选 ${ids.length} 篇，合计 ${s.library.ids.size} 篇。核对后请保存书目选择。`)
  }
}
const returnsUI=returnsController({state,api,endpoint,dialog,reuse:discoveryUI.reuseReturns,retitle:discoveryUI.retry.open,...bookActions})
const summaryUI=summaryController({state,api,endpoint,dialog,downloadPath,render,...bookActions})
const rankUI=rankPreview({state,api,endpoint,dialog,busy,readFile,downloadPath,updated:rankingUpdated})
const researchUI=researchDoc({state,api,endpoint,dialog,downloadPath,dirty:()=>hasChanges(true)})
const matrixUI=evidenceMatrix({state,api,endpoint,dialog,downloadPath,unsaved:()=>hasChanges(true)})
const updatesUI=referenceUpdates({state,api,endpoint,dialog,downloadPath})
const bibReturnUI=bibReturn({state,api,endpoint,dialog,downloadPath,openFiles:button=>bibFilesUI.open(button,true)})
const bibFilesUI=bibFiles({state,api,dialog,downloadPath,openSaved:button=>bibReturnUI.open(button)})
const mergedUI=mergedLibrary({state,api,endpoint,dialog,downloadPath})
const readingUI=readingController({state,api,endpoint,dialog,...bookActions})
const methodUI=methodReader({state,api,endpoint,dialog,downloadPath,review:ref=>{
  const p=state.project,index=p.literature.indexOf(ref)
  if(index>=0&&!ref.curation&&canReview(ref)) dialog('用户核对原文',reviewForm(ref,selected(p),index))
}})
const citingUI=citingWorks({state,api,endpoint,dialog,downloadPath,openDoi:discoveryUI.openCitingDoi})
const traceUI=referenceTrace({state,api,endpoint,busy,dialog,downloadPath,openDoi:discoveryUI.openTracedDoi})
const differenceUI=differenceController({state,dialog,api,endpoint,download,downloadPath})
const gaussianUI=gaussianController({state,dialog,busy,api,endpoint,load,toast,downloadPath})
const conformerUI=conformerController({state,dialog,busy,api,endpoint,load,toast,downloadPath})
const torsionUI=torsionController({state,dialog,busy,api,endpoint,load,toast,downloadPath,hasChanges:()=>hasChanges()})
const geometryUI=geometryController({state,dialog,busy,api,endpoint,load,toast,format:formatValue})
const gridUI=gridController({state,api,endpoint,busy,dialog,load,toast,downloadPath})
const questionsUI=questionController({state,dialog,busy,api,endpoint,load,downloadPath,toast,replaceDraft,
  hasChanges:()=>hasChanges(true),openSearch:discoveryUI.openSearch})
const checklistUI=checklistController({state,api,endpoint,busy,dialog,render,toast,downloadPath})

const finderUI=toolFinder({state,root,modal,steps,views,toast,
  isBusy:()=>Boolean(locked||state.job||liBasisUI.running||xrdUI.running||espUI.running||frontierUI.running||solventUI.running||
    gridUI.running||conformerUI.running||torsionUI.running),
  go:step=>{state.step=step;render()}})
const mrcUI=mrcHandoff({state,api,dialog,downloadPath})
const liReceiveUI=liReceiver({state,dialog,api,downloadPath})
const reportCheckUI=reportChecker({state,dialog,downloadPath})
const receiveUI=screeningReceiver({state,dialog})
const studyUI=studyGuide({state,root,modal,dialog,closeModal,steps,finder:finderUI,downloadPath})

const departure=previewDeparture()
async function api(url,body,file=false,signal) {
  const dateHeaders=body?referenceHeaders(url,state.project):{}
  let response
  try {
    // WebKit can serialize Origin as "null" on POST under the page's no-referrer policy.
    const payload=body?JSON.stringify(body):undefined
    const policy=departure.keep(url,payload,file,signal)?{keepalive:true}:{}
    response=await fetch(url,{...policy,signal,method:body?'POST':'GET',mode:'same-origin',referrerPolicy:'same-origin',redirect:'error',cache:'no-store',
      credentials:url==='/api/terms'||url==='/api/terms/suggest'?'omit':'same-origin',
      headers:body?{'Content-Type':'application/json','X-MolWeave-Token':state.boot.token,...dateHeaders}:{},
      body:payload})
  } catch {throw Error('无法连接本机服务，请检查工作台是否仍在运行。')}
  if(file==='path-pbe0'&&url==='/api/path-pbe0/download'&&response.ok) return response
  if(file&&response.ok) {
    if(file==='sdf') {
      if(url!=='/api/sdf-example'||response.headers.get('content-type')!=='chemical/x-mdl-sdfile'||
         response.headers.get('content-disposition')!=='attachment; filename="MolWeave-ethanol.sdf"')
        throw Error('未收到本机乙醇 SDF 示例。')
      return response.blob()
    }
    const svg=file.attachment==='MolWeave-frame-geometry.svg'&&url.endsWith('/frame/energies/geometry/svg')
    const impact=file.attachment==='MolWeave-ranking-impact.json'&&url.endsWith('/rankings/download')
    const gjf=file.attachment==='MolWeave-G09-frequency.gjf'&&url==='/api/gaussian/pair/prepare'
    const mime=gjf?'application/octet-stream':svg?'image/svg+xml':impact?'application/json':file==='csv'?'text/csv':file==='json'?'application/json':'application/zip'
    if(response.headers.get('content-type')?.split(';')[0].trim().toLowerCase()!==mime)
      throw Error('未返回有效的 '+(gjf?'GJF':svg?'SVG':mime==='application/zip'?'ZIP':impact?'JSON':String(file).toUpperCase())+' 文件。')
    if(file.attachment&&response.headers.get('content-disposition')!==`attachment; filename="${file.attachment}"`)
      throw Error('下载包与本次预览不匹配，请重新核对。')
    if(url.endsWith('/questions/download')&&response.headers.get('content-disposition')!=='attachment; filename="MolWeave-research-plan.zip"')
      throw Error('未收到本次研究路线简报。')
    if((file==='csv'||file==='json')&&response.headers.get('content-disposition')!==`attachment; filename="MolWeave-checklist.${file}"`)
      throw Error('未收到可下载的核对清单，请重新打开。')
    if(file.checkZip) return file.checkZip(response)
    return response.blob()
  }
  const data=await response.json().catch(()=>null)
  if(!response.ok||!data) {
    const error=Error(data?.error||`工作台返回异常（HTTP ${response.status}）`)
    error.httpStatus=response.status
    throw error
  }
  return data
}
function toast(message,error=false,persist=false) {
  clearTimeout(notifyTimer)
  const target=modal.open?$('.modal-notice'):notice
  target.classList.toggle('error',error)
  target.innerHTML=(persist?icon('spinner'):icon(error?'warn':'check'))+`<span>${esc(message)}</span>`
  if(!persist) notifyTimer=setTimeout(()=>target.replaceChildren(),error?8000:3700)
}
function report(e) { toast(e.message||'本次操作未完成。',true) }
async function busy(message,fn) {
  if(locked) return
  finderUI.reset()
  locked=true
  root.inert=true
  root.setAttribute('aria-busy','true')
  const origin=$('.modal-body',modal)
  if(origin) origin.inert=true
  const start=Date.now()
  toast(message,false,true)
  const timer=setInterval(()=>{
    const label=$('.i-spinner+span',modal.open?modal:notice)
    if(label&&!state.job) label.textContent=`${message} ${Math.floor((Date.now()-start)/1000)} 秒`
  },1000)
  try {await fn()} finally {
    clearInterval(timer)
    if(origin) origin.inert=false
    if($('.modal-notice .i-spinner',modal)) $('.modal-notice',modal).replaceChildren()
    locked=false
    root.inert=false
    root.removeAttribute('aria-busy')
    focusAfterUpdate()
    if($('.i-spinner',notice)) notice.replaceChildren()
  }
}
function closeModal() {
  finderUI.reset()
  const returnTrigger=modal.open&&keyboard&&!locked&&(neutralUI.trigger||rankUI.trigger||mrcUI.trigger||reportCheckUI.trigger||liReceiveUI.trigger||receiveUI.trigger||studyUI.trigger||researchUI.trigger||espUI.trigger||liBasisUI.trigger||frontierUI.trigger||msdUI.trigger||rdfUI.trigger||combinedUI.trigger||g09ThermoUI.trigger||g09PairUI.trigger||g09OptUI.trigger||g09ModesUI.trigger||replayUI.trigger||pathUI.trigger||xtbThermoUI.trigger||infraredUI.trigger||isotopeUI.trigger||solventUI.trigger||siteUI.trigger||forceUI.trigger||xrdUI.trigger||periodicUI.trigger||energyUI.trigger||metalUI.trigger||siblingUI.trigger||modelUI.trigger||frameUI.trigger||g09InputUI.trigger||assemblyUI.trigger||pubchemUI.trigger||molfileUI.trigger||gaussianUI.trigger||conformerUI.trigger||torsionUI.trigger||geometryUI.trigger||questionsUI.trigger||gridUI.trigger||citingUI.trigger||matrixUI.trigger||bibFilesUI.trigger||updatesUI.trigger||bibReturnUI.trigger||mergedUI.trigger||summaryUI.trigger||returnsUI.trigger||methodUI.trigger||readingUI.trigger||traceUI.trigger||differenceUI.trigger||discoveryUI.trigger||booksUI.trigger)
  const returnToCp=modal.open&&modal.classList.contains('li-cp-modal')&&keyboard&&!locked
  const returnToChecklist=modal.open&&modal.classList.contains('checklist-modal')&&keyboard&&!locked
  siteUI.destroy()
  forceUI.destroy()
  xrdUI.destroy()
  periodicUI.destroy()
  energyUI.destroy()
  metalUI.destroy()
  siblingUI.destroy()
  modelUI.destroy()
  frameUI.destroy()
  mrcUI.destroy()
  reportCheckUI.destroy()
  liReceiveUI.destroy()
  receiveUI.destroy()
  studyUI.destroy()
  g09InputUI.destroy()
  assemblyUI.destroy()
  pubchemUI.destroy()
  molfileUI.destroy()
  gaussianUI.destroy()
  conformerUI.destroy()
  torsionUI.destroy()
  geometryUI.destroy()
  questionsUI.destroy()
  gridUI.destroy()
  rankUI.destroy()
  researchUI.destroy()
  matrixUI.destroy()
  bibFilesUI.destroy()
  updatesUI.destroy()
  bibReturnUI.destroy()
  mergedUI.destroy()
  returnsUI.destroy()
  summaryUI.destroy()
  readingUI.destroy()
  methodUI.destroy()
  citingUI.destroy()
  traceUI.destroy()
  differenceUI.destroy()
  checklistUI.destroy()
  discoveryUI.dismiss()
  espUI.destroy()
  neutralUI.destroy()
  liBasisUI.destroy()
  frontierUI.destroy()
  solventUI.destroy()
  pairUI.destroy()
  neighborUI.destroy()
  batchUI.destroy()
  liUI.destroy()
  relaxUI.destroy()
  msdUI.destroy()
  rdfUI.destroy()
  combinedUI.destroy()
  g09ThermoUI.destroy()
  g09PairUI.destroy()
  g09OptUI.destroy()
  g09ModesUI.destroy()
  replayUI.destroy()
  pathUI.destroy()
  xtbThermoUI.destroy()
  infraredUI.destroy()
  isotopeUI.destroy()
  frequencyUI.destroy()
  booksUI.destroy()
  importUI.destroy()
  trajectoryUI.destroy()
  dialogScene?.destroy()
  dialogScene=null
  afterConfirm=null
  modal.close()
  modal.replaceChildren()
  if(returnToCp) $('[data-act=liCpPreview]',root)?.focus({preventScroll:true})
  if(returnToChecklist) $('[data-act=checklistOpen]',root)?.focus({preventScroll:true})
  if(returnTrigger?.isConnected) returnTrigger.focus({preventScroll:true})
}
modal.oncancel=e=>{
  if(e.target!==modal) return // A file chooser can bubble cancel with its selection intact.
  e.preventDefault()
  if(!locked&&!modelUI.back()&&!frameUI.back()&&!summaryUI.back()) closeModal()
}
function dialog(title,html,type='') {
  closeModal()
  notice.replaceChildren()
  modal.className=type
  modal.innerHTML=`<header class="row between"><h2 id="modal-title">${esc(title)}</h2>${tool('close','关闭','close')}</header>
    <div class="modal-body">${html}</div><div class="modal-notice" role="status"></div>`
  modal.showModal()
}
function confirmAction(title,body,label,fn,consent='') {
  dialog(title,`<div class="stack">${body}
    ${consent?`<label class="check"><input type="checkbox" id="consent">${esc(consent)}</label>`:''}
    <div class="row end">${btn('close','取消','','outline')}${btn('confirm',label,'','primary',consent?'disabled':'')}</div></div>`)
  afterConfirm=fn
}
function choices(title,content,count) {
  const prompt=count?'名称、#短号、方法或帧号，空格组合':'输入关键词筛选'
  dialog(title,`<input type="search" id="choice-search" aria-label="搜索${title}" placeholder="${prompt}" autocomplete="off">
    ${count?`<small id="project-count" role="status">本机共 ${count} 个项目</small>`:''}
    <div class="choices">${content}</div>
    <p id="no-match" hidden>没有匹配项，请调整关键词。</p>`,count?'project-history':'')
  $('#choice-search').focus({preventScroll:true})
}
const unsentQuery=()=>Boolean(state.guided||state.queryEdited)
const hasChanges=(preserveQuery=false)=>state.dirty||(!preserveQuery&&unsentQuery())||
  Boolean(state.bookDrafts?.size)||Boolean(state.project&&(strictDraftEdited(state.project,state.search)||libraryChanged(state.project,state.search.library)))
function replaceDraft(fn) {
  if(hasChanges()) confirmAction('放弃未保存的修改？','<p>当前输入、检索词、书目草稿或文献选择尚未保存，继续将丢失这些修改。</p>','继续',fn)
  else return fn()
}
// Changing tabs or cancelling a beforeunload prompt leaves editing and jobs alone.
window.addEventListener('pagehide',()=>departure.hide(()=>{
  questionsUI.forget()
  if(modal.open||$('#openalex-key')||$('#doi-finder')||pubchemUI.trigger||mrcUI.trigger||combinedUI.trigger||g09ThermoUI.trigger||g09PairUI.trigger||g09OptUI.trigger||g09ModesUI.trigger||replayUI.trigger||pathUI.trigger||xtbThermoUI.trigger||infraredUI.trigger) closeModal()
  else {
    gaussianUI.destroy();conformerUI.destroy();torsionUI.destroy();checklistUI.destroy();gridUI.destroy();matrixUI.destroy();bibFilesUI.destroy();updatesUI.destroy();bibReturnUI.destroy();mergedUI.destroy();returnsUI.destroy();summaryUI.destroy();methodUI.destroy();readingUI.destroy();citingUI.destroy();traceUI.destroy();differenceUI.destroy()
  }
}))
window.addEventListener('pageshow',event=>{
  if(departure.restore(event.persisted)) toast('上次预览已关闭。请重新核对后再操作。')
})
window.addEventListener('beforeunload',e=>{if(hasChanges()||modal.open&&modal.classList.contains('neutral-progress')||liBasisUI.running||xrdUI.running||espUI.running||frontierUI.running||solventUI.running||siteUI.running||gridUI.running||conformerUI.running||torsionUI.running){e.preventDefault();e.returnValue=true}})
function header() {
  const {project:p,step,dirty}=state
  const max=(!p||dirty)?0:p.selected_plan_id?4:1
  return `<header class="mast">
    <button type="button" class="brand" data-act="about" title="MolWeave contributors · 非商业免费，商用须事先另获书面许可 · 点击查看来源和软件引用" aria-label="机理谱 MolWeave 来源与授权、软件引用">
      <img src="/assets/mark.svg" width="38" height="38" alt=""><b>机理谱</b><span>MolWeave</span></button>
    <nav aria-label="工作流程">${steps.map((name,i)=>`<button type="button" data-act="go" data-i="${i}" class="step ${step===i?'current':i<step?'past':''}" ${i>max?'disabled':''} ${step===i?'aria-current="step"':''} aria-label="第 ${i+1} 步 ${name}">
      <i>${i+1}</i><span>${name}</span></button>`).join('')}</nav>
    <div class="mast-actions row">${studyUI.entry()}${finderButton()}${btn('new','新建','plus','outline','aria-label="新建"')}${tool('history','历史项目','history')}${tool('help','使用说明','help')}</div>
  </header>`
}
function render(keep=false) {
  if(!locked) notice.replaceChildren()
  const y=window.scrollY
  const side=$('.fields')?.scrollTop
  const toolsOpen=keep&&$('#start-tools')?.open
  clearTimeout(previewTimer)
  scene?.destroy()
  scene=null
  closeModal()
  document.title=`${steps[state.step]} · 机理谱 MolWeave`
  root.innerHTML=header()+questionsUI.returnBanner()+views[state.step](state)+(state.step?`<footer class="credits">
    ${btn('about','MolWeave 机理谱 · MolWeave contributors · 来源与授权','info','text muted')}
    <small>非商业免费，下载、使用、修改和分发须注明来源，商用须事先另获书面许可。</small>
  </footer>`:'')
  if(!state.step) {
    scene=new Scene($('.scene'))
    showDraft(scene,state)
    const tools=$('#start-tools')
    if(toolsOpen) tools.open=true
    tools.querySelector('summary').onclick=()=>requestAnimationFrame(()=>{
      if(tools.isConnected&&tools.open) tools.scrollIntoView({block:'nearest'})
    })
    if(keep) $('.fields').scrollTop=side||0
    $('.systems .active')?.scrollIntoView({inline:'nearest',block:'nearest'})
  }
  const thumb=$('.thumbs [aria-pressed=true]')
  if(thumb) thumb.scrollIntoView({inline:'nearest',block:'nearest'})
  window.scrollTo(0,keep?y:0)
  if(keyboard) {
    const previous=keep&&focusKey&&$(focusKey,root)
    nextFocus=previous&&!previous.disabled?previous:$('h1',root)
    if(!locked) focusAfterUpdate()
  }
}
function resetDiscovery() {
  importUI.forget()
  Object.assign(state,{bookDrafts:new Map(),query:null,guided:false,queryEdited:false,doiDraft:null,doiSource:null,undoQuery:null,advice:null,resultAdvice:new Map(),batchText:null,batchRep:null,distanceDraft:null})
}
function fresh(example=null,fromResult=false,draftOrigin=null,undo=null) {
  questionsUI.forget()
  resetDiscovery()
  Object.assign(state,{project:null,search:null,draftOrigin,step:0,active:0,focus:0,figure:0,draft:draftFrom(example),
    example:Boolean(example)&&!fromResult,dirty:fromResult,archive:null,job:null,undo})
  render()
}
function keepSelection(p,merged=false) {
  const search=state.search,previous=state.project
  if(merged) {
    // Never undo server-side invalidations when refreshing the union of sources.
    const old=new Map([...previous.literature,...previous.curated||[]].map(r=>[r.id,r]))
    search.library.restored=null
    const books=ordinaryRecords(p)
    search.library.recent=new Set(books.filter(r=>!old.has(r.id)).map(r=>r.id))
    // A new version of an existing DOI can leave the original citation incomplete.
    // Surface the change without counting it as a new paper or selecting it.
    search.library.newSources=new Set(books.filter(r=>{
      const before=old.get(r.id)
      return r.doi&&before?.doi===r.doi&&r.source_records?.length>(before.source_records?.length||0)
    }).map(r=>r.id))
    for(const id of previous.selected_literature_ids) if(!p.selected_literature_ids.includes(id)) search.ids.delete(id)
    for(const id of previous.selected_bibliography_ids||[]) {
      if(!p.selected_bibliography_ids?.includes(id)) search.library.ids.delete(id)
    }
    for(const ref of p.literature) if(old.get(ref.id)?.user_review&&!ref.user_review) {
      search.ids.delete(ref.id)
      search.library.ids.delete(ref.id)
    }
  }
  // A date-only expiry must not turn an untouched saved choice into a user edit.
  const saved=new Set(p.selected_literature_ids)
  const retained=new Set(p.literature.filter(r=>matches(r,search)||r.in_window===false&&saved.has(r.id)).map(r=>r.id))
  for(const id of search.ids) if(!retained.has(id)) search.ids.delete(id)
  search.library.ids=new Set(libraryIds(p,search.library))
  state.project=p
  state.archive=null
}
function load(p,step,keep=false,retain=false,figure=initialFigure(p)) {
  questionsUI.onProject(p.id)
  const pending=retain?state.search:null
  const target=step===1&&state.draftOrigin?.planId
  if(!retain) resetDiscovery()
  Object.assign(state,{project:p,step,draftOrigin:null,active:0,dirty:false,example:false,archive:null,
    focus:Math.max(0,p.plans.findIndex(x=>x.id===(target||p.selected_plan_id))),
    undo:null,draft:draftFrom(p),search:resetSearch(p),figure,job:null})
  if(pending) {
    state.search=pending
    keepSelection(p)
  }
  render(keep)
  if(target) toast(p.plans.some(x=>x.id===target)?'已新建独立项目并定位到目标方案，请核对后选择。':'当前输入未生成原目标方案，请检查新的方案列表。')
}
function dirty() {
  state.undo=null
  $('.undo-row')?.remove()
  if(state.example&&$('.start-guide')) {
    $('.start-guide').textContent='正在编辑示例。请核对下方结构和电子态。'
    $('.scene-title .badge')?.remove()
  }
  state.example=false
  $('[data-cp-direction]')?.remove()
  state.dirty=true
  $$('.step:not(.current)').forEach(el=>el.disabled=true)
  if(state.project) $('#generate').innerHTML='新建项目并生成方案'+icon('next')
}
function updateText(key,value) {
  const {draft,active}=state
  const sys=draft.systems[active]
  if(key==='name'&&draft.systems.length===1&&draft.name===sys.name) draft.name=value
  sys[key]=value
  if(key==='name'&&$('.systems .active')) $('.systems .active').textContent=value||`体系 ${active+1}`
  if(key==='fragments') $('.fragments summary span').textContent=value.trim()?value.split(/[|｜;；]/).length+' 个片段':'可选'
  dirty()
  if(key==='name') $('.scene-title h2',root).textContent=value||'未命名体系'
  if(key==='text'&&sys.format!=='description') {
    clearTimeout(previewTimer)
    previewTimer=setTimeout(()=>{if(scene) showDraft(scene,state)},200)
  }
}
async function init() {
  try {
    state.boot=await api('/api/bootstrap')
    fresh(state.boot.examples[0])
  } catch(error) {
    root.innerHTML=`<div class="splash"><img src="/assets/mark.svg" alt="" width="44" height="44">
      <h1>本地工作台尚未就绪</h1><p>${esc(error.message)}</p>${btn('retry','重试','reset','outline')}</div>`
  }
}
async function create() {
  if(state.project&&!state.dirty) {state.step=1;render();return}
  const data=payload(state.draft)
  if(new Blob([JSON.stringify(data)]).size>24*1024**2) throw Error('项目输入合计超过 24 MiB。请减少体系或用文字描述规划。')
  const submit=()=>busy('正在本机解析结构、生成方案…',async()=>load(await api('/api/projects',data),1))
  if(state.project&&(unsentQuery()||state.bookDrafts?.size||strictDraftEdited(state.project,state.search)||libraryChanged(state.project,state.search.library))) {
    confirmAction('用当前输入另建项目？','<p>原项目已保存的内容仍会保留。尚未保存的检索词、书目草稿和文献选择会丢失。</p>','另建项目',submit)
  } else await submit()
}
async function selectPlan() {
  const p=state.project,plan=p.plans[state.focus]
  if(plan.id===p.selected_plan_id) {state.step=2;render();return}
  const body={plan_id:plan.id}
  const apply=extra=>busy('正在生成输入、匹配离线文献…',async()=>{
    load(await api(endpoint('/select'),{...body,...extra}),2)
  })
  if(!p.selected_plan_id) return apply()
  await busy('正在检查更换方案的影响…',async()=>{
    const view=await api(endpoint('/select/preview'),body)
    dialog('更换分析方案？',switchPrompt(p,plan,view,hasChanges()))
    afterConfirm=()=>apply({preview_id:view.preview_id,confirmed:true})
  })
}
function forkPlan(li=null) {
  const p=state.project,target=li?selected(p):p.plans[state.focus]
  if((li===liCpId&&!liCpDraft(p))||(li===lithiumPlan&&!lithiumDraft(p))) throw Error('请先核对原始单锂簇坐标。')
  return replaceDraft(()=>busy('正在本机准备独立草稿…',async()=>{
    const data=await api(endpoint('/fork'),{plan_id:target.id})
    if(data.plan_id!==target.id||data.project?.systems?.length!==p.systems.length)
      throw Error('未能核对目标方案或体系，请重试。')
    if(li) {
      const [s]=data.project.systems
      if(s.text!==p.systems[0].text||s.charge!==1||s.multiplicity!==1)
        throw Error('草稿与原始输入不符，请检查本机项目。')
      if(li===liCpId) {
        if(s.fragments?.length||s.format!=='xyz'||s.role!==p.systems[0].role||data.project.solvent!==p.solvent)
          throw Error('草稿与原始分片或环境不符，请核对项目。')
        data.project.direction=liCpDirection
        fresh(data.project,true,{planId:liCpId,label:'原始 XYZ · 拟算 Li⁺ 固定几何相互作用能'})
      } else {
        data.project.direction='气相固定几何单点复算'
        fresh(data.project,true,{planId:lithiumPlan,label:'原始输入构型 · 拟复算 PBE0'})
      }
    } else fresh(data.project,true,{planId:target.id,label:'新项目试算 · '+target.title})
    toast('原项目已保留。请核对输入与目标方案，新项目不沿用既有记录与授权。')
  }))
}
async function readFile(file,limit,preserveBOM=false) {
  if(!file||!file.size) throw Error('请选择非空文本文件。')
  if(file.size>limit) throw Error(`文件超过 ${Math.floor(limit/1024/1024)} MiB，无法导入。`)
  try {
    const text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:preserveBOM}).decode(await file.arrayBuffer())
    if(text.includes('\0')||!text.trim()) throw Error()
    return text
  } catch {throw Error('请使用包含有效内容的 UTF-8 文本文件。')}
}
function pickFile(accept,fn,multiple=false) {
  const picker=document.createElement('input')
  picker.type='file'
  picker.accept=accept
  picker.multiple=multiple
  picker.onchange=()=>{if(picker.files[0]) Promise.resolve(fn(multiple?[...picker.files]:picker.files[0])).catch(report)}
  picker.click()
}
function previousInput(label) {
  const {draft,active,dirty,example,draftOrigin}=state
  return {label,draftOrigin,draft:{...draft,systems:draft.systems.slice()},active,dirty,example}
}
// Replacing the form never edits the saved project. While a project is open,
// keep its library/search drafts and require the usual separate create action.
function textStart(fromFormat=false) {
  const {draft,project,dirty,example,draftOrigin}=state
  const name=()=>$('[data-system=name]',root).focus()
  if((!project||dirty)&&!draftOrigin&&draft.systems.length===1&&!draft.direction&&!draft.name&&!draft.solvent&&
    Object.entries(blankSystem()).every(([k,v])=>draft.systems[0][k]===v)) return name()
  const apply=()=>{
    const undo=previousInput('已切到空白表单，编辑前可撤销')
    Object.assign(state,{draft:draftFrom(),draftOrigin:null,active:0,example:false,dirty:Boolean(project),undo})
    render()
    name()
  }
  if(!fromFormat&&example&&!dirty&&!project) return apply()
  confirmAction('从空白文字表单开始？',`<p>将替换当前 ${draft.systems.length} 套输入及研究方向。不会沿用结构、片段、电荷、多重度或溶剂。开始编辑前可以撤销。</p>
    <p>${project?'原项目保留。生成方案时另建项目。':'取消可继续编辑原草稿。'}</p>`,'替换为文字表单',apply)
}
function editSystems(label,fn) {
  const undo=previousInput(label)
  fn()
  dirty()
  state.undo=undo
  render(true)
}
async function readStructure(file,fallback) {
  const format=structureFormat(file.name,fallback)
  if(!format) throw Error(`未识别 ${file.name} 的格式，请单独导入并指定格式。`)
  const text=await readFile(file,16*1024**2)
  if(text.length>4000000) throw Error('单个结构文件最多 400 万字符。大体系可以先用文字描述进行规划。')
  const name=file.name.replace(/\.[^.]*$/,'').slice(0,128)||file.name.slice(0,128)
  return {...blankSystem(),name,format,text}
}
function batchFiles() {
  const draft=state.draft
  pickFile('',files=>{
    if(draft!==state.draft||state.step!==0||!$('.system-list',modal)) return
    if(files.length===1&&gaussianInputKind(files[0])) return g09InputUI.open($('[data-act=manage]'),files[0])
    if(files.some(gaussianInputKind)) return toast('Gaussian 输入请单独打开一份文件，尚未导入其他体系。',true)
    if(files.length===1&&molfileKind(files[0])) return molfileUI.open($('[data-act=manage]'),files[0])
    if(files.some(molfileKind)) return toast('MOL / SDF 请单独打开一份文件，尚未导入其他体系。',true)
    return busy('正在读取本机结构文件…',async()=>{
      const pristine=draft.systems.length===1&&JSON.stringify(draft.systems[0])===JSON.stringify(blankSystem())
      const start=pristine?0:draft.systems.length
      if(files.length+start>8) throw Error(`本次最多可导入 ${8-start} 个文件。未修改输入。`)
      const added=[]
      for(const file of files) added.push(await readStructure(file,null))
      editSystems(`已导入 ${files.length} 套结构，请核对电子态`,()=>{
        draft.systems=[...draft.systems.slice(0,start),...added]
        state.active=start
      })
      dialog('管理体系',systemOverview(draft,start))
    })
  },true)
}
function structureFile(trigger) {
  const {draft,active}=state,s=draft.systems[active]
  const current=()=>state.draft===draft&&state.active===active&&state.step===0&&trigger.isConnected&&!modal.open
  pickFile('',async file=>{
    if(!current()) return
    if(gaussianInputKind(file)) return g09InputUI.open(trigger,file)
    if(molfileKind(file)) return molfileUI.open(trigger,file)
    const next=await readStructure(file,s.format)
    if(!current()) return
    const apply=()=>editSystems('已载入文件，请核对格式与电子态',()=>{
      if(draft.systems.length===1&&draft.name===s.name) draft.name=next.name
      draft.systems[active]={...next,role:s.role}
    })
    if(s.name.trim()||s.text.trim()||s.fragments.trim()||s.charge||s.multiplicity)
      confirmAction('替换当前结构？',`<p>载入 ${esc(file.name)}，将替换体系名称与结构，并重置电荷、自旋和片段划分。</p>`,'替换',apply)
    else apply()
  })
}
function importLog() {
  const id=$('#log-system').value,engine=$('#log-engine').value,p=state.project
  pickFile('.log,.out,.txt',async file=>{
    const text=await readFile(file,10*1024**2)
    if(state.project!==p||state.step!==2||$('#log-engine').value!==engine||$('#log-system').value!==id) return
    const comparisonOption=engine==='gaussian'?`<div class="demo">
      <label class="check"><input id="comparison" type="checkbox">仅作外部对照图</label>
      <small>按日志原方法与基组独立绘图。即使方法相同，也不计入所选方案，不改变方案或文献。</small>
      <small>需要完整收敛、可绘图的记录，且原子顺序、电荷与自旋多重度必须和非周期输入结构相符。</small>
    </div>`:''
    let comparison=false
    confirmAction('导入日志',`<p>将 ${esc(engineName(engine))} 日志 ${esc(file.name)} 关联到「${esc(p.systems.find(s=>s.id===id)?.name)}」。原始日志会保存到本机项目并随资料包导出。</p>
      <p>请先确认文件不含敏感信息，并核对方法、基组和几何。</p>${comparisonOption}`,
      '解析并保存',()=>busy('正在解析日志…',async()=>{
        const body={system_id:id,text,engine}
        if(engine==='gaussian'&&comparison) body.comparison=true
        load(await api(endpoint('/import'),body),3,false,true)
      }))
    const toggle=$('#comparison',modal)
    if(toggle) toggle.onchange=()=>{
      comparison=toggle.checked
      $('[data-act=confirm]',modal).textContent=comparison?'生成外部对照图':'解析并保存'
    }
  })
}
function importCube() {
  const p=state.project,system_id=$('#cube-system').value,quantity=$('#quantity').value
  if(!$('#slice').reportValidity()) return
  const slice_index=$('#slice').valueAsNumber||null
  const label=quantity==='orbital'?'轨道振幅':'总电子密度'
  pickFile('.cube,.cub,.txt',async file=>{
    const text=await readFile(file,16*1024**2)
    if(state.project!==p||state.step!==2) return
    confirmAction('导入 Cube 截面',
      `<p>将 ${esc(file.name)} 关联到「${esc(p.systems.find(s=>s.id===system_id)?.name)}」。</p>
      <p>${label} · ${slice_index?'第 '+slice_index+' 层':'自动选层'}。请核对原子顺序、坐标和单位。</p>
      <p>原文件保存在本机项目中并随 ZIP 导出。此操作只绘图，不运行量化计算。</p>`,
      '解析并绘图',()=>busy('正在生成截面…',async()=>load(
        await api(endpoint('/cube'),{system_id,quantity,slice_index,text}),3,false,true)))
  })
}
async function job(engine,batch=null) {
  await busy('正在提交本机任务…',async()=>{
    const neutral=engine==='pyscf'&&batch?.plan_id===neutralCpId
    const pyscf=neutral?'/pyscf/neutral-cp/run':batch?.plan_id===liCpId?'/pyscf/li-cp/run':'/pyscf/li/run'
    const route={pyscf,'xtb-alpb':'/xtb/alpb/run','xtb-relax':'/xtb/relax/run','xtb-frequencies':'/xtb/frequencies/run'}
    let data=batch?await api(endpoint(route[engine]||'/xtb/run'),batch):
      await api(endpoint('/run'),{engine,consent:true,plan_id:state.project.selected_plan_id})
    const title=engine==='xtb-relax'&&batch?.precision==='tight'?'GFN2-xTB 精细松弛':engineName(engine)
    const start=Date.now()
    const id=data.id
    try {
      while(['running','queued'].includes(data.status)) {
        if(neutral) {
          if(!/^[0-9a-f]{32}$/.test(id)||data.id!==id||data.project_id!==state.project.id) throw Error('任务来源不符，请重开项目核对结果。')
          if(!modal.open) neutralUI.progress(data)
        }
        state.job=data
        toast(`${title} · ${data.message||'处理中'}（${Math.round((Date.now()-start)/1000)} 秒）`,false,true)
        await new Promise(resolve=>setTimeout(resolve,1000))
        data=await api(`/api/jobs/${encodeURIComponent(data.id)}`)
      }
      if(neutral&&(data.id!==id||data.project_id!==state.project.id)) throw Error('请重开项目核对任务状态。')
    } finally {
      if(neutral) {
        state.job=null
        if(modal.open&&modal.classList.contains('neutral-progress')) closeModal()
      }
    }
    const p=await api(endpoint())
    load(p,data.status==='success'||p.results.length>state.project.results.length?3:2,false,true)
    toast(data.message||'请检查任务记录。',data.status!=='success')
  })
}
function run(engine) {
  const p=state.project,x=selected(p)
  if(!canRun(p,state.boot.capabilities,engine)) throw Error('引擎不可用或方案条件不足。')
  const scope={
    vmd:'将本项目的输入坐标或 SMILES 初猜交给本机 VMD 渲染。不会自动采用优化后的几何。',
    pymol:'将输入坐标或 SMILES 初猜交给本机 PyMOL 渲染，不自动采用优化后的几何。如本方案中同体系最近一次成功 PySCF 计算生成了电子密度或 HOMO 预览网格，将一并绘制等值面。不会使用外部导入的 Cube。',
    xtb:'将已核对的坐标、电荷和自旋设置交给本机 tblite 计算 GFN2-xTB 单点。',
    cp2k:'将方案生成的周期输入文件交给本机 CP2K 计算。',
    gaussian:'将所选方案的输入文件交给本机 Gaussian 计算。',
    pyscf:'将所选方案的结构与设置交给本机 PySCF 计算。',
    rdkit:'将本体系 SMILES 交给本机 RDKit 执行 ETKDGv3 与 MMFF94s 构象筛查。仅比较力场相对势能，不提供 DFT、自由能或动力学结论。'
  }
  confirmAction(`启动本机 ${engineName(engine)}？`,`<p>${esc(x.title)} · ${esc(x.method)} / ${esc(x.basis)}</p>
    <p>${scope[engine]}</p>${engine==='xtb'?xtbInputs(p):engine==='pyscf'?differenceNotice(p,true):''}
    <p>涉及体系为 ${esc(p.systems.map(s=>s.name).join('、'))}。本次使用本机资源，输出保存至项目目录。请确认已正确安装且有权使用该软件。</p>
    ${warnings(x.warnings)}`,'启动一次',()=>job(engine),'我同意本次调用该软件处理上述数据。')
}
function structures(index=0) {
  const p=state.project,s=p.systems[index],data=p.structures.find(st=>st.id===s.id)
  dialog('检查输入结构',`${systemTabs(p.systems,index)}${sceneHTML()}${warnings(data?.warnings||p.structure_warnings)}`,'wide structure-modal')
  dialogScene=new Scene($('.scene',modal))
  const title=`<h2>${esc(s.name)}</h2><div class="meta"><span>${formats[s.format]}</span><span>${data?esc(data.formula)+' · '+data.atoms.length+' 个原子':'仅规划'}</span></div>`
  dialogScene.set(data,title,legend(data?.atoms),'<p>没有可用的几何结构，仍可查看规划。</p>')
}
function rankingUpdated(p,scheme) {
  const {library,view}=state.search
  state.project=p
  state.archive=null
  // The edited table and the saved strict filter need not use the same scheme.
  state.search={...resetSearch(p),library,view}
  render(true)
  toast(`${schemes[scheme]} 本地表 ${p.ranking_counts[scheme]} 行，严格勾选保留 ${p.selected_literature_ids.length} 篇。普通书目不变。`)
}
async function reviewChange(index,form=null) {
  const {project:p,search:s}=state
  const ref=p.literature[index]
  const body={reference_id:ref.id,plan_id:p.selected_plan_id}
  if(form) {
    if(!canReview(ref)||!form.elements.confirmed.checked||!form.reportValidity()) return
    body.doi=ref.doi
    for(const k of ['source_url','method','basis','locator','relevance']) {
      body[k]=form.elements[k].value.trim()
      if(!body[k]) throw Error('请填写全部核对字段。')
    }
    if(p.selected_plan_id===liCpId) {
      if(!form.elements.li_counterpoise?.checked) return
      body.li_counterpoise=true
    } else if(form.elements.li_gas_single_point) body.li_gas_single_point=form.elements.li_gas_single_point.checked
    body.confirmed=true
    form.elements.confirmed.checked=false
    $('button[type=submit]',form).disabled=true
  }
  await busy('正在更新原文证据…',async()=>{
    const next=await api(endpoint(form?'/review':'/unreview'),body)
    keepSelection(next)
    s.ids.delete(ref.id)
    const i=next.literature.findIndex(r=>r.id===ref.id)
    const qualify=i>=0&&matches(next.literature[i],s)
    Object.assign(s,i<0?{view:'pending',page:0,source:''}:referenceLocation(next,s,next.literature[i]))
    render()
    $(`[data-reference="${i}"]`)?.scrollIntoView({block:'start'})
    toast(form?(qualify?'核对记录已保存。符合当前筛选，请按需勾选。':'核对记录已保存，当前筛选下仍不符合条件。'):'已撤回用户核对记录。')
  })
}
function downloadPath(url,filename) {
  const a=document.createElement('a')
  a.href=url
  a.download=filename
  a.click()
}
function finishImport(next) {
  keepSelection(next,true)
  state.search.library.filter={}
  Object.assign(state.search,{view:'library',page:0,source:''})
  const record=next.search_history?.at(-1)
  render()
  const hasNotes=Boolean(record?.warnings?.length)
  toast(`导入完成，新增 ${record?.added??'—'} 篇。${hasNotes?'请查看记录中的提示。':''}请在一般文库勾选，保存后下载。`)
}
function filterBooks(filter) {
  state.search.library.filter=filter
  state.search.page=0
  render(true)
  $('.book-tabs').scrollIntoView({block:'nearest'})
}
async function downloadLibrary(kind,ext) {
  const p=state.project,s=state.search
  const general=kind==='bibliography',strict=kind==='references',json=ext==='csl.json'
  if(!Object.hasOwn(collectionTitles,kind)||!(json||!strict&&['ris','enw'].includes(ext)||kind==='candidates'&&ext==='csv')) return
  if(general&&libraryChanged(p,s.library)||strict&&changed(p,s)) throw Error('请先保存这类书目的选择。')
  const count=strict?searchPayload(p,s).ids.length:general?libraryIds(p,s.library).length:
    p.literature.filter(r=>r.plan_id===p.selected_plan_id&&r.verified===false&&
      (ext==='csv'||r.candidate_exportable===true&&!r.eligible?.jcr&&!r.eligible?.cas)).length
  if(!count) throw Error('当前没有可下载的题录。')
  return busy(`正在生成${collectionTitles[kind]}…`,async()=>{
    const path=endpoint('/'+kind+'.'+ext)
    const response=await fetch(path,{
      headers:referenceHeaders(path,p),
      mode:'same-origin',referrerPolicy:'same-origin',redirect:'error',cache:'no-store'
    }).catch(()=>null)
    if(!response) throw Error('无法连接本机服务。请检查工作台是否仍在运行。')
    if(!response.ok) {
      const data=await response.json().catch(()=>null)
      throw Error(data?.error||'无法导出，请重新核对题录完整性。')
    }
    const url=URL.createObjectURL(json?await cslFile(response,count):await response.blob())
    downloadPath(url,kind+'.'+ext)
    setTimeout(()=>URL.revokeObjectURL(url),30000)
    toast(strict?'已生成本次保存的严格文献。':general?'已生成普通书目，不包含严格文库的遴选结论。':'待核实候选已单独生成。建议导入临时库。')
  })
}
async function exportZip(endnoteOnly=false) {
  if(changed(state.project,state.search)||libraryChanged(state.project,state.search.library)) throw Error('请先保存筛选与文献选择。')
  await busy('正在生成 ZIP…',async()=>{
    const result=await api(endpoint('/export'),{})
    const url=localURL(result.url)
    if(!url) throw Error('未收到有效的本机资料包地址。')
    state.archive=result
    render(true)
    if(!endnoteOnly) downloadPath(url,result.filename)
    if(endnoteOnly&&!result.files?.length) throw Error('当前快照没有可导出的题录，请重新核查筛选条件。')
    toast(endnoteOnly?'题录已生成，请选择 RIS 或 ENW。':'本机资料包已生成。')
  })
}

function cpConfirmed() {
  return Boolean($('#li-cp-fragments',modal)?.checked&&$('#consent',modal)?.checked)
}
async function act(button) {
  const {act:action,i}=button.dataset,index=Number(i)
  const {draft,active,boot,project:p,search:s}=state
  const sys=draft?.systems[active]
  if(action.startsWith('site')) return siteUI.act(button)
  if(action.startsWith('force')) return forceUI.act(button)
  if(action.startsWith('xrd')) return xrdUI.act(button)
  if(action==='lammpsMsdOpen') return msdUI.open(button)
  if(action==='periodicRdfOpen') return rdfUI.open(button)
  if(action.startsWith('periodic')) return periodicUI.act(button)
  if(action.startsWith('energy')) return energyUI.act(button)
  if(action==='pathReplay') return replayUI.open(pathUI.trigger||button,button.id==='pm-replay')
  if(action==='pathSeed') return pathUI.open(button)
  if(action==='assembly') return assemblyUI.open(button)
  if(action==='pubchem') return pubchemUI.open(button)
  if(action.startsWith('metal')) return metalUI.act(button)
  if(action.startsWith('sibling')) return siblingUI.act(button)
  if(action==='completeModel') return modelUI.open(button)
  if(action==='g09InputOpen') return g09InputUI.open(button)
  if(Object.hasOwn(frameUI.actions,action)) return frameUI.actions[action](button)
  if(Object.hasOwn(molfileUI.actions,action)) return molfileUI.actions[action](button)
  if(Object.hasOwn(differenceUI.actions,action)) return differenceUI.actions[action](button)
  if(Object.hasOwn(rankUI.actions,action)) return rankUI.actions[action](button)
  if(Object.hasOwn(researchUI.actions,action)) return researchUI.actions[action](button)
  if(action==='evidenceCompareOpen') return matrixUI.open(button)
  if(action==='bibFiles') return bibFilesUI.open(button)
  if(action==='referenceUpdates') return updatesUI.open(button)
  if(action==='bibReturn') return bibReturnUI.open(button)
  if(Object.hasOwn(mergedUI.actions,action)) return mergedUI.actions[action](button)
  if(Object.hasOwn(summaryUI.actions,action)) return summaryUI.actions[action](button)
  if(Object.hasOwn(returnsUI.actions,action)) return returnsUI.actions[action](button)
  if(action==='methodReader') return methodUI.open(button)
  if(Object.hasOwn(readingUI.actions,action)) return readingUI.actions[action](button)
  if(Object.hasOwn(citingUI.actions,action)) return citingUI.actions[action](button)
  if(Object.hasOwn(traceUI.actions,action)) return traceUI.actions[action](button)
  if(Object.hasOwn(gaussianUI.actions,action)) return gaussianUI.actions[action](button)
  if(Object.hasOwn(conformerUI.actions,action)) return conformerUI.actions[action](button)
  if(Object.hasOwn(torsionUI.actions,action)) return torsionUI.actions[action](button)
  if(Object.hasOwn(geometryUI.actions,action)) return geometryUI.actions[action](button)
  if(Object.hasOwn(gridUI.actions,action)) return gridUI.actions[action](button)
  if(Object.hasOwn(questionsUI.actions,action)) return questionsUI.actions[action](button)
  if(Object.hasOwn(checklistUI.actions,action)) return checklistUI.actions[action](button)
  if(Object.hasOwn(neighborUI.actions,action)) return neighborUI.actions[action](button)
  if(Object.hasOwn(trajectoryUI.actions,action)) return trajectoryUI.actions[action](button)
  if(Object.hasOwn(importUI.actions,action)) return importUI.actions[action](button)
  if(Object.hasOwn(booksUI.actions,action)) return booksUI.actions[action](index,button.dataset.field)
  if(action==='g09CombinedOpen') return combinedUI.open(button)
  if(Object.hasOwn(g09ThermoUI.actions,action)) return g09ThermoUI.actions[action](button)
  if(Object.hasOwn(g09PairUI.actions,action)) return g09PairUI.actions[action](button)
  if(Object.hasOwn(g09OptUI.actions,action)) return g09OptUI.actions[action](button)
  if(Object.hasOwn(g09ModesUI.actions,action)) return g09ModesUI.actions[action](button)
  if(Object.hasOwn(xtbThermoUI.actions,action)) return xtbThermoUI.actions[action](button)
  if(Object.hasOwn(infraredUI.actions,action)) return infraredUI.actions[action](button)
  if(Object.hasOwn(isotopeUI.actions,action)) return isotopeUI.actions[action](button)
  if(Object.hasOwn(frequencyUI.actions,action)) return frequencyUI.actions[action](index,Number(button.dataset.mode))
  if(action==='relaxDistance') return relaxUI.actions.relaxDistance(index,Number(button.dataset.frame))
  if(Object.hasOwn(relaxUI.actions,action)) return relaxUI.actions[action](index)
  if(Object.hasOwn(espUI.actions,action)) return espUI.actions[action](button)
  if(Object.hasOwn(liBasisUI.actions,action)) return liBasisUI.actions[action](button)
  if(Object.hasOwn(frontierUI.actions,action)) return frontierUI.actions[action](button)
  if(Object.hasOwn(solventUI.actions,action)) return solventUI.actions[action](button)
  if(Object.hasOwn(pairUI.actions,action)) return pairUI.actions[action]()
  if(Object.hasOwn(liUI.actions,action)) return liUI.actions[action](button)
  if(Object.hasOwn(batchUI.actions,action)) return batchUI.actions[action](index)
  if(action==='journalRetry'||action.startsWith('jr')) return discoveryUI.retry.act(button)
  if(action==='sourceRestore') return discoveryUI.restoreOne(button)
  if(Object.hasOwn(discoveryUI.actions,action)) return discoveryUI.actions[action](index)
  switch(action) {
    case 'mrcOpen': return mrcUI.open(button)
    case 'liReceive': return liReceiveUI.open(button)
    case 'reportCheck': return reportCheckUI.open(button)
    case 'screeningReceive': return receiveUI.open(button)
    case 'studyRoutes':case 'studyGuide': return studyUI.open(button)
    case 'findTools': return finderUI.open(button)
    case 'retry': return init()
    case 'go': state.step=index;render();return
    case 'pairEdit':
      state.step=0
      render()
      $('[data-field=solvent]').focus()
      toast('核对溶剂与研究方向后重新生成方案，原项目会保留。')
      return
    case 'distanceGroups':
      state.step=0
      render()
      $('.fragments').open=true
      $('[data-system=fragments]').focus()
      return
    case 'close': if(!frameUI.back()&&!summaryUI.back()) closeModal();return
    case 'confirm': {
      if($('#trajectory-confirm',modal)) return trajectoryUI.submit()
      if(modal.classList.contains('neutral-cp-modal')) return neutralUI.submit()
      if(modal.classList.contains('li-cp-modal')&&!cpConfirmed()) return
      if($('#consent')&&!$('#consent').checked) return
      const fn=afterConfirm
      closeModal()
      return fn?.()
    }
    case 'textStart': return textStart()
    case 'new': return replaceDraft(()=>{
      const undo=state.step===0&&state.dirty?previousInput('已准备新表单，编辑前可撤销'):null
      fresh(null,false,null,undo)
      $('[data-system=name]',root).focus()
    })
    case 'history': return busy('正在读取本机项目…',async()=>{
      state.boot=await api('/api/bootstrap')
      if(!state.boot.projects.length) return dialog('历史项目','<p>尚无本机项目。生成方案时将自动保存输入。</p>')
      choices('历史项目',projectHistory(state.boot.projects),state.boot.projects.length)
    })
    case 'open': return openSavedProject(boot.projects[index].id)
    case 'help': dialog('使用说明与授权',`<div class="stack help">
      <div class="row between wrap"><strong>机理谱 MolWeave　${esc(boot.version)}</strong>${btn('about','来源与授权','info','text')}</div>
      <div class="row wrap">${btn('studyGuide','研究路线','book','outline','aria-haspopup="dialog"')}<span>从手头材料出发，逐步定位到操作、读数与限制。</span></div>
      <h3>从结构或文字开始</h3>
      <p>点顶栏「找工具」，或在编辑框外按 Ctrl / ⌘ K。用文件后缀、方法名或研究问题查找，按 ↑ ↓ 选择、回车定位、Esc 退出。查找不执行操作。</p>
      <p>只有问题时点「从文字开始」。填体系名称和研究方向，生成方案后比较方法与基组，选择规划方案即可去「文献与导出」。坐标和电子态未知可留空。</p>
      <p>「示例库」可载入教学数据。「管理体系」可批量导入结构，逐项核对角色、电荷和自旋。「文件工具」集中读取 Gaussian 文件、周期轨迹、CUBE 和收到的 ZIP。</p>
      <p>三维 MOL 或多记录 SDF 可用「MOL / SDF」在本机逐条查看。选一条下载原序 XYZ 和来源 JSON，或加入独立的 XYZ 草稿后手动核对电荷与自旋。同一体系的 SDF 可按选取顺序核对构型组，用首帧另建项目，选定方案后再用整组测量。</p>
      <p>XYZ 预览按距离示意连线，水二聚体虚线标注输入坐标的原子间距。其他格式将在生成方案时解析。初猜构型和测距不能证明结合或稳定性。</p>
      <h3>方案、文件与计算</h3>
      <p>生成方案时会在本机保存项目。可检查结构、并列比较各方法和基组。修改输入会新建项目。仅规划路线也可导出。运行引擎须本机已配置且逐次同意。</p>
      <p>可在历史项目中重新打开，查阅结果或下载输入。导入的日志原文将纳入 ZIP，须自行核对来源与匹配性。</p>
      <p>选「晶体硅」生成方案，点「粉末衍射」预览几何峰位。查 111 与 200 比对相消，核对后可另行授权 Gemmi 计算结构因子。无需 CP2K。</p>
      <p>用「晶体硅」选择 CP2K 周期方案，在计算页点「预览四点」。可直接下载网格实验输入，或配置本机引擎后单独授权。请在原计算页复核本批结果。</p>
      <p>点「LAMMPS 均方位移」，用跨盒示例练习或选取带展开坐标或完整镜像标记的轨迹。先核对积分步长与帧间隔，再比较窗口平均与首帧起算的位移平方。保留整体漂移，不拟合扩散系数。</p>
      <p>同一份日志内先 Opt 再自动续算 Freq？点「读取 Gaussian 连算」，从优化末步查到振型和原文行号。两份独立日志请用「核对优化与频率」。</p>
      <p>点「核对 Gaussian 热化学」，选独立 Freq 日志，对照零点能、热能、焓和吉布斯自由能的校正及打印总量。先用虚构示例练习读数，看看重复加零点能会出现什么问题。</p>
      <p>点「核对优化与频率」，选一份完成优化的 Gaussian 09 日志准备独立 Freq 输入，或再选一份频率日志，检查结构是否对应优化末步。可用两组合成示例练习。</p>
      <p>点「读取 Gaussian 优化」，选常规 G09 Opt 日志，或用「步数耗尽」合成示例看能量为何下降但仍未收敛。点曲线逐步查判据和结构，确认坐标后可下载供 VMD 查看。</p>
      <p>有 Gaussian 09 的独立 Freq 日志时，在「体系与机理 → 文件工具」或「计算与导入 → 计算日志」点「读取 Gaussian 振动」。可先用合成水分子示例试读。只在本机查看和下载，不关联当前项目。点「对照红外曲线」可查看本地两列数据，或用合成曲线练习标记。</p>
      <p>想看相对红外棒谱，可选「线性二氧化碳」或「四水合锂离子」的 GFN2-xTB 方案。若用「水分子」，先把研究方向改为「GFN2-xTB 几何松弛与谐振模式核验」。分别授权气相松弛与频率核验，在本次频率结果点「红外棒谱」。也可点「对照红外曲线」按步长逐组核对。选峰组看位移，两种步长分别核对；旧记录若缺总偶极，需从原松弛末点重新授权核验。</p>
      <p>选「线性二氧化碳」或「四水合锂离子」的气相 GFN2-xTB 方案，先在本机分别授权局部松弛与谐振频率核验。频率结果下点「同位素重算」，可试 ¹³C 或把氢换为氘。沿用已存力常数，换质量时无需引擎。</p>
      <p>用「聚醚锂与乙腈溶剂对照」示例选择 ALPB 配对方案。可按原设定做气相与乙腈两次单点，也可在「多介质对照」点「选择介质」，试填水与乙腈。两种操作独立，均可先预览，另行授权后才运行。</p>
      <p>已保存的 SDF 构型组或多帧 XYZ 统计可点「选帧另建项目」。预览所选原帧，核对坐标与电子态后另行保存，不需要先运行单点。另建的项目完成气相 GFN2-xTB 或 PBE0/def2-SVP 单点后，回到原构型组或原轨迹点「核对原帧单点能」，按需勾选本机记录。</p>
      <p>在「计算与导入」打开「多帧 XYZ」，可选取原子，按输入帧号查看距离、夹角与有符号二面角。水二聚体示例可直接填入测量。</p>
      <p>用「水二聚体距离序列」示例选 GFN2-xTB，在多帧比较区选「片段距离序列」。自定义时，先给单个 XYZ 划分两个非共价片段。预览逐帧核对锚间距，结果中的帧号可用于另行松弛。</p>
      <p>GFN2-xTB 默认标准松弛。符合条件的 2–32 原子体系可在松弛时选精细档，或从一条已收敛的标准结果继续精修。两档收敛后均可单独核验频率。请分别检查力阈值、负频和数值敏感性。</p>
      <p>用「丁烷」做 RDKit 构象筛查，在「结果图谱」的该次记录点「PBE0 复算」，按顺序选代表构象。没有 PySCF 也能检查几何、下载输入和核对已存结果。</p>
      <p>在同一条 RDKit 记录点「Gaussian 09 / VMD」可选 1–4 个代表，下载交接包。在授权环境自行运行后，回到原记录按原顺序预览，选择全部输出文件。本机核对通过后需另行确认保存。</p>
      <h3>可选 AI 解读</h3>
      <p>选定方案后，在计算或文献页打开 AI 解读。默认提供 DeepSeek 官方接口，也可由管理员配置专用服务。请先核对消息、目标和模型。AI 建议需自行核实，检索词另行确认。</p>
      <p>文献页「一般文库 → 题名初筛」可在本机按两组中英文词筛选题名、单列干扰词。也可从检索记录按轮次分组。需要 AI 建议阅读顺序时，逐条选 2–6 篇未核的公开原题名，复核原文出处和完整发送内容后单独授权。关闭即清除。暂选普通书目后须另行加入草稿并保存。</p>
      <h3>证据与导出</h3>
      <p>在「文献与导出」或题录旁打开「读方法段」，粘贴有权使用的简短方法段。点分句中的标记可定位原文，核实步骤后再手工填写核对记录。原文只在当前浏览器弹窗内使用。</p>
      <p>离线匹配为默认方式。可在文献页编辑检索词、来源、日期、数量与页码。通用 Crossref 与 DOAJ 可按单个 ISSN 查刊，包括目录外期刊。在检索记录中恢复条件或尝试下一页，每次需重新预览和授权。Europe PMC 仅支持第 1 页。候选请单独导入临时库。JCR 与中科院大类分别筛选，分区不能替代 SCIE 证明。中科院大类仅使用 2025 年及以前的历史版本。</p>
      ${citationEntry(boot)}
      <p>从左上角机理谱标识打开「引用本软件」，可复制中英文署名并离线下载软件引用。软件引用与论文分开。</p>
      <p>要把几份书目放进同一 EndNote 文库，请先在各项目的一般文库保存勾选，再打开「跨项目合并书目」。同一 DOI 的不同版本可逐条对照，选定一整条后再下载。</p>
      <p>一般文库可保存各年份的完整书目。严格筛选仅接受近两年且符合所选分区与 SCIE 等条件的已核实文献。两套选择分别保存和导出。EndNote 中选择 RIS 或 EndNote Import 导入相应文件。CSL-JSON 供 Zotero、Pandoc 等使用，三类题录请分别导入。</p>
    </div>`);return
    case 'citation':
      dialog('引用本软件',citationHTML(boot),'credit-modal')
      for(const field of $$('.software-citation textarea')) field.style.height=(field.scrollHeight+2)+'px'
      return
    case 'copyCredit': return copyCredit(button.dataset.lang)
    case 'about':dialog('来源与授权',`<div class="stack">
      <div class="row"><img src="/assets/mark.svg" width="38" height="38" alt=""><h3>MolWeave 机理谱 · ${esc(boot.version)}</h3></div>
      <p>${esc(boot.attribution?.copyright||'Copyright (c) 2026 MolWeave contributors')}</p>
      ${citationEntry(boot)}
      <p>原始来源　<a class="text" href="https://github.com/JuuWaii/molweave" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">https://github.com/JuuWaii/molweave${icon('external',14)}</a></p>
      <p>${esc(boot.attribution?.terms||'下载、使用、修改与分发均须保留原始来源。非商业免费，商用须事先另获书面许可。')}修改版须保留署名并注明改动。</p>
      <p>第三方软件、数据和依赖按各自许可使用。完整条款见随附许可文件。</p>
      <small>《MolWeave 非商业使用与来源署名许可 1.0》</small>
      <div class="row"><a class="text" href="/license" target="_blank" rel="noopener noreferrer">本机许可全文</a>
        <a class="text" href="/notice" target="_blank" rel="noopener noreferrer">来源声明</a></div>
      ${btn('help','返回使用说明','back','outline')}
    </div>`);return
    case 'examples': choices('选择示例',boot.examples.map((e,n)=>
      btn('example',`<span>${esc(e.name)} <em>${formats[e.systems[0].format]}</em>${e.name===siteExample?' <span class="badge">五体系 · 位点能量对照</span>':e.name==='六水合铁(II)'?' <span class="badge">配位与自旋准备单</span>':e.name==='单水合锂'?' <span class="badge">可试换基组复算</span>':e.name==='晶体硅'?' <span class="badge">可试粉末衍射</span>':e.name==='水分子'?' <span class="badge">可试前线轨道与静电势</span>':e.name==='聚醚锂与乙腈溶剂对照'?' <span class="badge">可选多介质</span>':['四水合锂离子','线性二氧化碳'].includes(e.name)?' <span class="badge">可试同位素</span>':''}${['线性二氧化碳','四水合锂离子'].includes(e.name)?' <span class="badge">可试红外棒谱</span>':''}<small>${esc(e.description)}</small></span>${icon('right')}`,'molecule','',`data-i="${n}"`)).join(''));return
    case 'example': return replaceDraft(()=>fresh(boot.examples[index],false,null,
      state.dirty?previousInput('已载入示例，编辑前可撤销'):null))
    case 'directions': choices('常见研究方向',directions.map((x,n)=>btn('direction',x,'','',`data-i="${n}"`)).join(''));return
    case 'direction':
      draft.direction=directions[index]
      $('#direction').value=draft.direction
      dirty()
      closeModal()
      return
    case 'manage':dialog('管理体系',systemOverview(draft,active));return
    case 'batch':return batchFiles()
    case 'editSystem':
      state.active=index;render(true)
      $('[data-system=name]').focus()
      return
    case 'duplicate':case 'add': if(draft.systems.length<8) {
      const copy=action==='duplicate'?draft.systems[index]:null
      editSystems(copy?'已复制，请核对角色和电子态':'已新增空白体系',()=>{
        const item=copy?duplicateSystem(copy):blankSystem()
        state.active=draft.systems.push(item)-1
      })
      $('[data-system=name]').focus()
    } return
    case 'undoSystem': if(state.undo) {
      const {draft,active,dirty,example,draftOrigin}=state.undo
      Object.assign(state,{draft,active,dirty,example,draftOrigin,undo:null})
      render(true)
      if(keyboard) $('[data-system=name]',root).focus()
    } return
    case 'remove': confirmAction('移除此体系？',`<p>将从当前输入移除「${esc(sys.name||'未命名体系')}」。</p>`,'移除',()=>
      editSystems('已移除一套体系',()=>{
        draft.systems.splice(active,1)
        state.active=Math.max(0,active-1)
      }));return
    case 'system':
      if(dialogScene) structures(index)
      else { state.active=index;render(true) }
      return
    case 'increase': case 'decrease': {
      const input=$('input',button.parentNode)
      if(action==='increase') input.stepUp()
      else input.stepDown()
      updateText(input.dataset.system,input.value)
      return
    }
    case 'editText':
      dialog('编辑结构或描述',`<div class="stack">
        <p>${esc(formats[sys.format])} · 请核对格式、原子编号与片段划分。</p>
        <textarea id="bigtext" class="structure" spellcheck="false" maxlength="4000000" rows="16" aria-label="结构全文"></textarea>
        <div class="row end">${btn('close','取消','','outline')}${btn('saveText','应用','check','primary')}</div></div>`,'wide')
      $('#bigtext').value=sys.text
      return
    case 'saveText': updateText('text',$('#bigtext').value);render(true);return
    case 'structureFile': return structureFile(button)
    case 'focus': case 'compareFocus': {
      state.focus=index
      render(true)
      // Surface plans place comparison above the list. Return directly to
      // the inspected method, without committing a choice or starting work.
      if(action==='compareFocus'&&$('.plan-info .surface-check',root)) {
        const heading=$('.plan-info h2',root)
        heading.scrollIntoView({block:'start'})
        if(keyboard) heading.focus({preventScroll:true})
      }
      return
    }
    case 'structures':return structures()
    case 'compare':dialog('并列阅读方案',compareContent(p),'wide');return
    case 'selectPlan':return selectPlan()
    case 'forkPlan':return forkPlan()
    case 'liFork':return forkPlan(lithiumPlan)
    case 'liCpFork':return forkPlan(liCpId)
    case 'neutralCpPreview':return neutralUI.open(button)
    case 'liCpPreview':return busy('正在本机核对两片段与输入文件…',async()=>{
      if(p.selected_plan_id!==liCpId||state.step!==2) return
      const v=await api(endpoint('/pyscf/li-cp/preview'),{plan_id:liCpId})
      if(p!==state.project||state.step!==2||p.selected_plan_id!==liCpId) return
      dialog(v.ready?'核对两片段 · 本机 PySCF':'两片段预览 · 未启动',liCpPreview(p,v),'li-cp-modal')
      if(v.ready===true) afterConfirm=()=>{
        if(p!==state.project||state.step!==2||p.selected_plan_id!==liCpId) return
        liCpPreview(p,v)
        return job('pyscf',{plan_id:liCpId,preview_id:v.preview_id,confirm_fragments:true,consent:true})
      }
    })
    case 'liPreview':return busy('正在核对单锂簇与原始输入…',async()=>{
      const v=await api(endpoint('/pyscf/li/preview'),{plan_id:lithiumPlan})
      if(p!==state.project||state.step!==2) return
      const body=lithiumPreview(p,v)
      if(v.ready!==true) return dialog('单锂簇单点预览 · 未启动',`<div class="stack">${body}</div>`)
      confirmAction('本机 PySCF · 核对单次任务',body,'运行一次',
        ()=>job('pyscf',{plan_id:lithiumPlan,preview_id:v.preview_id,consent:true}),
        '我已核对坐标和闭壳层假设，同意本次使用本机 CPU 计算整簇单点并保存结果。')
    })
    case 'run':return run(button.dataset.engine)
    case 'fileTab':
      trajectoryUI.destroy()
      $$('[data-act=fileTab]').forEach((tab,j)=>{
        tab.classList.toggle('active',j===index)
        tab.setAttribute('aria-pressed',String(j===index))
      })
      $$('[data-import]').forEach((view,j)=>view.hidden=j!==index)
      return
    case 'files':$('.records').scrollIntoView({block:'start'});return
    case 'importLog':return importLog()
    case 'importCube':return importCube()
    case 'trajectoryFile': {
      const example=trajectoryExample(p,boot)
      if(!example||example.system_id!==$('#trajectory-system').value) return
      const url=URL.createObjectURL(new Blob([example.text],{type:'text/plain;charset=utf-8'}))
      downloadPath(url,example===boot.xtb_trajectory_example?'MolWeave-diglyme-li.xyz':'MolWeave-water-geometry-demo.xyz')
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      return
    }
    case 'viewRunFigure':
      state.figure=index
      render()
      $('.results .pane')?.scrollIntoView({block:'start'})
      return
    case 'figure':state.figure=index;render(true);return
    case 'lightbox': {
      const f=p.figures[state.figure]
      dialog(f.title,`<img class="lightbox" alt="${esc(f.title)}" src="${esc(localURL(f.url))}"><p>${esc(f.caption)}</p>`,'wide')
      return
    }
    case 'filterLibrary':dialog('筛选一般文库',libraryForm(p,s.library.filter),'discovery');return
    case 'resetLibrary':filterBooks({});return
    case 'overlapBooks':
      filterBooks({...s.library.filter,onlyOverlap:!s.library.filter.onlyOverlap})
      return
    case 'selectedBooks':
      s.library.filter=s.library.filter.selected?{}:{selected:true}
      filterBooks(s.library.filter)
      return
    case 'restoreLibrary':case 'emptyLibrary':
      s.library.ids=new Set(action==='restoreLibrary'?p.selected_bibliography_ids:[])
      state.archive=null
      render(true)
      return
    case 'pageLibrary': {
      const books=ordinaryRecords(p)
      const ids=$$('[data-book]').map(el=>books[Number(el.dataset.book)].id)
      const clear=ids.every(id=>s.library.ids.has(id))
      for(const id of ids) {
        if(clear) s.library.ids.delete(id)
        else s.library.ids.add(id)
      }
      state.archive=null
      render(true)
      return
    }
    case 'saveLibrary': return busy('正在保存一般文库选择…',async()=>{
      const ids=libraryIds(p,s.library)
      const updated=await api(endpoint('/bibliography'),{plan_id:p.selected_plan_id,updated_at:p.updated_at,ids})
        .catch(e=>{
          if(e.httpStatus===409) throw Error('项目可能已变更，未保存。勾选仍在当前页，请先记下所选题录，再重新打开项目核对。')
          throw e
        })
      if(state.project!==p||updated.id!==p.id||updated.selected_plan_id!==p.selected_plan_id)
        throw Error('书目与当前项目或方案不符，请重新打开项目核对。')
      keepSelection(updated)
      s.library.ids=new Set(updated.selected_bibliography_ids)
      render(true)
      if(keyboard) nextFocus=$('.library-download button')||$('.package h2')
      toast(`一般文库已保存，共 ${s.library.ids.size} 篇。`)
    })
    case 'library':case 'pending':case 'verified':
      s.view=action;s.page=0;s.source='';render(true)
      $('.literature .tabs').scrollIntoView({block:'nearest'})
      return
    case 'refPage':
      s.page=index
      render(true)
      $('.literature .tabs').scrollIntoView({block:'start'})
      return
    case 'review': {
      const ref=p.literature[index]
      if(canReview(ref)) dialog('用户核对原文',reviewForm(ref,selected(p),index))
      return
    }
    case 'unreview': confirmAction('撤回用户核对记录？',
      `<p>「${esc(p.literature[index].title)}」将恢复原有题录与证据，取消该条选择。分区表保持不变。</p>`,
      '确认撤回',()=>reviewChange(index));return
    case 'refreshReferences': return busy('正在按本机日期核对文献…',async()=>{
      if(keyboard) nextFocus=button
      const open=$('#reference-day')?.open
      const next=await api(endpoint())
      if(p!==state.project||s!==state.search||state.step!==4) return
      validateRefresh(p,next)
      state.project=next
      if(next.reference_window.as_of!==p.reference_window?.as_of) state.archive=null
      render(true)
      $('#reference-day').open=open
      $('#reference-note').textContent=refreshNote(p,next)
    })
    case 'saveRefs': return busy('正在核验所选题录…',async()=>{
      const updated=await api(endpoint('/references'),searchPayload(p,s))
      s.ids=new Set(updated.selected_literature_ids)
      state.project=updated
      state.archive=null
      render(true)
      toast('筛选条件和选择已保存。')
    })
    case 'references':case 'candidates':case 'bibliography':return downloadLibrary(action,button.dataset.ext)
    case 'export':return exportZip()
    case 'endnote':return exportZip(true)
    case 'trajectoryDetail': {
      const r=p.results[index],source=trajectorySource(p,r)
      const picker=source&&{limit:source.limit,open:ids=>{
        if(!locked&&state.project===p&&p.results[index]===r) {
          try {batchUI.actions.trajectoryBatch(index,ids)} catch(error){report(error)}
        }
      }}
      return showSeries(dialog,p,r,Number(button.dataset.measure),formatValue,download,picker)
    }
    case 'trajectoryPackage':
    case 'pairPackage':
      state.step=4
      render()
      $('.package').scrollIntoView({block:'start'})
      if(keyboard) $('[data-act=export]').focus()
      return
    case 'package':
      if(keyboard) $('.package h2').focus({preventScroll:true})
      $('.package').scrollIntoView({block:'start'})
      return
  }
}

document.addEventListener('click',e=>{
  const button=e.target.closest('button[data-act]')
  if(button&&!button.disabled&&!locked) act(button).catch(report)
})
document.addEventListener('keydown',e=>{
  if(keyboard&&root.contains(e.target)) focusKey=focusSelector(e.target)
  if(e.key==='Escape'&&!modal.open&&$('.scene.expanded')) $('.scene [data-act=expand]').click()
})
document.addEventListener('submit',e=>{
  e.preventDefault()
  if(locked) return
  if(e.target.id==='book-editor') booksUI.preview().catch(report)
  if(e.target.id==='library-filter') {
    try {filterBooks(readLibraryFilter(new FormData(e.target)))} catch(error){report(error)}
  }
  if(e.target.id==='import-refs') importUI.save(e.target).catch(report)
  if(e.target.id==='input') create().catch(report)
  if(e.target.id==='review-form') reviewChange(Number(e.target.dataset.i),e.target).catch(report)
})
document.addEventListener('input',e=>{
  const el=e.target
  booksUI.input(el)
  pairUI.input(el)
  batchUI.input(el)
  liUI.input(el)
  relaxUI.input(el)
  frequencyUI.input(el)
  discoveryUI.input(el)
  importUI.input(el)
  if(el.form?.id==='review-form') {
    if(el.name!=='confirmed') el.form.elements.confirmed.checked=false
    $('button[type=submit]',el.form).disabled=!el.form.elements.confirmed.checked
  }
  if(el.id==='choice-search') {
    const term=el.value.toLowerCase().trim()
    const items=$$('.choices button',modal)
    const count=$('#project-count',modal)
    items.forEach(b=>b.hidden=count?!historyMatches(b.textContent+' #'+b.dataset.project,term):!b.textContent.toLowerCase().includes(term))
    const n=items.filter(b=>!b.hidden).length
    if(count) count.textContent=term?`匹配 ${n} / ${items.length} 个项目`:`本机共 ${n} 个项目`
    $('#no-match').hidden=n>0
  }
  if(el.id==='alpb-solvent') {
    const value=state.boot.alpb_solvents?.[el.value]
    if(!value) return
    $('[data-field=solvent]').value=value
    state.draft.solvent=value
    dirty()
    return
  }
  if(el.dataset.field) {
    if(el.dataset.field==='solvent'&&$('#alpb-solvent')) $('#alpb-solvent').value=''
    state.draft[el.dataset.field]=el.value
    dirty()
  }
  if(el.dataset.system) {
    if(el.dataset.system==='format'&&el.value==='description'&&state.draft.systems.length===1) {
      const s=state.draft.systems[0]
      if(s.format!=='description'&&(s.text||s.fragments||s.charge||s.multiplicity||state.draft.solvent)) {
        el.value=s.format
        return textStart(true)
      }
    }
    updateText(el.dataset.system,el.value)
    if(el.dataset.system==='format') render(true)
  }
})
document.addEventListener('change',e=>{
  const el=e.target
  if(el.id==='trajectory-system') {
    const demo=$('#trajectory-demo')
    if(demo) demo.hidden=el.value!==trajectoryExample(state.project,state.boot)?.system_id
    if($('#trajectory-confirm')) closeModal()
    else trajectoryUI.destroy()
  }
  if(el.id==='ref-file') {
    const file=el.files[0]
    if(file) busy('正在本机解码…',()=>importUI.read(file)).catch(error=>{importUI.readError(el);report(error)})
  }
  if(el.name==='period') $('#custom-dates').hidden=el.value!=='custom'
  if(el.name==='zone') $$('[data-zone]').forEach(box=>box.hidden=box.dataset.zone!==el.value)
  if(el.dataset.atoms!==undefined) {
    const rows=atomRows(state.project.results[Number(el.dataset.atoms)],state.project)
    const box=$('.atom-table',el.closest('details'))
    box.innerHTML=atomicTable(rows,el.value)
    box.scrollTop=0
  }
  if(el.id==='consent'||el.id==='li-cp-fragments') {
    $('[data-act=confirm]',modal).disabled=modal.classList.contains('li-cp-modal')?!cpConfirmed():!el.checked
  }
  const s=state.search
  if(el.id==='source-filter') {
    s.source=el.value
    s.page=0
    render(true)
  }
  if(el.name==='scheme'||el.name==='rank') {
    const key=el.dataset.scheme||el.value
    if(el.name==='rank') {
      const items=$$(`[name=rank][data-scheme=${key}]:checked`).map(x=>x.value)
      if(!items.length) {el.checked=true;toast('每套体系至少保留一个区间。',true);return}
      s.byScheme[key]=items
    }
    s.scheme=key
    s.view='verified'
    s.page=0
    s.source=''
    for(const ref of state.project.literature) if(!matches(ref,s)) s.ids.delete(ref.id)
    state.archive=null
    render(true)
  }
  if(el.dataset.book!==undefined) {
    const ref=ordinaryRecords(state.project)[+el.dataset.book]
    if(el.checked&&ref.bibliography_exportable===true) s.library.ids.add(ref.id)
    else s.library.ids.delete(ref.id)
    state.archive=null
    render(true)
  }
  if(el.dataset.ref!==undefined) {
    const ref=state.project.literature[+el.dataset.ref]
    if(el.checked&&matches(ref,s)) s.ids.add(ref.id)
    else s.ids.delete(ref.id)
    state.archive=null
    render(true)
  }
})
document.addEventListener('error',e=>{
  if(e.target instanceof HTMLImageElement) {
    e.target.alt='图片加载失败，请检查本机文件'
    e.target.classList.add('image-error')
  }
},true)
init()
