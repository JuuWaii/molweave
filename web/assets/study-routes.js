// Reading progress belongs to this tab, never to a project. Only the public
// route id and manually checked step numbers can reach the Markdown exporter.
import {$,esc,icon} from './ui.js'

const entryLabel=chosen=>chosen?'继续路线':'研究路线'
const mastLabel=chosen=>icon('book',17)+entryLabel(chosen)
const mark=(n,checked)=>`<span class="study-num">${n}</span>${checked?'<small class="study-mark">已读</small>':''}`
const message='工作台已变化，请核对更新后的入口，再选择一次。'
const status={ready:'可定位',prepare:'先准备',busy:'暂不可用'}

export function studyContext({dirty,project}) {
  if(dirty) return '草稿有改动，按当前输入指路'
  if(!project) return '尚未建项目'
  if(!project.selected_plan_id) return '已有方案，尚未选定'
  if(project.plans?.find(p=>p.id===project.selected_plan_id)?.ready===false) return '已选方案，仅供规划'
  return '已选方案'
}

export function studyIndex(routes,positions) {
  const groups=new Map()
  for(const route of routes) {
    if(!groups.has(route.group)) groups.set(route.group,[])
    groups.get(route.group).push(route)
  }
  return `<h3 id="study-heading" tabindex="-1">你想从哪里开始？</h3>
    <p>按手头的材料选一条路线。随时可以换，草稿和项目保持原样。</p>
    <div id="study-list">${[...groups].map(([group,items])=>`<section>
      <h4>${esc(group)}</h4><div>${items.map(route=>{
        const resume=positions.get(route.id)?.at
        return `<button type="button" data-route="${esc(route.id)}">
          <strong>${esc(route.title)}</strong>${icon('right',16)}<small>${esc(route.brief)}</small>
          <span>${resume?`继续第 ${resume} 步 / `:''}共 ${route.steps.length} 步</span></button>`
      }).join('')}</div></section>`).join('')}</div>`
}

export function studyTarget(target,item,index,steps,exercise,pending=false) {
  const dest=item.target
  return `<div class="study-target" data-status="${pending?'prepare':esc(item.status)}">
    <div><div class="row wrap"><strong>${esc(target.label)}</strong><span>${pending?'先处理草稿':esc(status[item.status])}</span></div>
      <p id="study-hint-${index}">${pending?'当前页有文件或导入设置，先返回处理。':esc(item.hint)}</p>${exercise?`<small>${esc(exercise)}</small>`:''}</div>
    ${dest?`<div class="study-location"><small>工作台 · ${esc(steps[dest.step])}</small>
      <button type="button" class="outline" data-study-tool="${esc(target.id)}" data-choice="${index}"
        aria-label="定位到${esc(dest.label)} · ${esc(target.label)}" aria-describedby="study-hint-${index}">
        定位到${esc(dest.label)}${icon('next',16)}</button></div>`:''}
    </div>`
}

function detail(c,route,{at,read},steps) {
  const {exerciseLabel}=c.content,step=route.steps[at-1]
  return `<div class="row between wrap study-top">
      <button type="button" class="text" id="study-all">${icon('back',16)}换路线</button>
      <small>${esc(route.group)} · 共 ${route.steps.length} 步</small>
    </div>
    <h3>${esc(route.title)}</h3>
    <p class="study-materials"><b>准备</b>${esc(route.materials)}</p>
    <div class="study-grid">
      <div role="group" aria-label="路线步骤" class="study-steps">${route.steps.map((s,i)=>`
        <button type="button" data-study-step="${i+1}" ${at===i+1?'aria-current="step"':''}>
          ${mark(i+1,read.has(i+1))}<span>${esc(s.title)}</span></button>`).join('')}
      </div>
      <select id="study-picker" aria-label="路线步骤">${route.steps.map((s,i)=>`<option value="${i+1}" ${at===i+1?'selected':''}>
        ${i+1}. ${esc(s.title)}${read.has(i+1)?'（已读）':''}</option>`).join('')}</select>
      <section id="study-step">
        <h3 id="study-heading" tabindex="-1">${at} / ${route.steps.length}　${esc(step.title)}</h3>
        <p>${esc(step.action)}</p>
        <div class="study-notes">
          <p><b>核对</b>${esc(step.read)}</p>
          <p><b>留意</b>${esc(step.limit)}</p>
        </div>
        <h4>${step.targets.length>1?'按材料选一个入口':'操作入口'}</h4>
        <div id="study-targets">${step.targets.map((t,i)=>studyTarget(t,c.items[i],i,steps,exerciseLabel(t.exercise),
          c.pending&&c.items[i].target&&c.items[i].target.step!==c.stepIndex)).join('')}</div>
        <div id="study-error" tabindex="-1" role="alert"></div>
        <small>只定位，不执行。操作后点顶栏「继续路线」回到这一步。</small>
        <div class="row wrap study-controls">
          <label class="check"><input type="checkbox" id="study-read" ${read.has(at)?'checked':''}>本步已读</label>
          <button type="button" class="outline" id="study-prev" ${at===1?'disabled':''}>上一步</button>
          ${at<route.steps.length?'<button type="button" class="primary" id="study-next">下一步'+icon('right',16)+'</button>':
            '<button type="button" class="outline" id="study-return">全部路线</button>'}
        </div>
      </section>
    </div>
    <div class="row between wrap study-footer">
      <div><small>已读 ${read.size} / ${route.steps.length} · 仅表示阅读进度，与计算无关。
        <button type="button" class="text" id="study-clear" ${read.size?'':'disabled'}>清除本路线标记</button></small>
        <small>本标签页内跨项目保留，刷新清空。清单含本路线全部步骤和已读标记，不含项目资料。</small>
      </div>
      <button type="button" class="outline" id="study-save">${icon('download',16)}下载清单 .md</button>
      <small id="study-result" role="status"></small>
    </div>`
}

export function studyGuide({state,root,modal,dialog,closeModal,steps,finder,downloadPath}) {
  let active=null,chosen='',retries=0
  const positions=new Map()
  const entry=()=>`<button type="button" class="study-entry" data-act="studyRoutes" aria-haspopup="dialog"
    title="研究路线 · 按材料和目标分步查看">${mastLabel(chosen)}</button>`
  const current=c=>active===c&&modal.open&&c.box.isConnected
  const destroy=()=>{active=null}
  function updateEntry() {
    const button=$('[data-act=studyRoutes]',root)
    if(button) button.innerHTML=mastLabel(chosen)
  }
  function focus(c,selector) {
    const node=$(selector,c.box)
    if(!node) return
    node.focus({preventScroll:true})
    if(selector==='#study-heading') modal.scrollTop=0
    else node.scrollIntoView({block:'nearest'})
  }
  function fail(c) {
    if(!current(c)) return
    c.box.innerHTML=`<p role="alert">本机路线暂时无法载入。草稿仍在，可重试或返回原工作流程。</p>
      <button type="button" class="outline" id="study-retry">重新载入路线</button>`
    focus(c,'#study-retry')
  }
  function show(c,{list=false,focusOn='#study-heading',error=''}={}) {
    if(!current(c)) return
    try {
      const routes=c.content.studyRoutes
      c.route=!list&&routes.find(r=>r.id===chosen)
      c.items=[]
      if(c.route) {
        Object.assign(c,finder.context(),{stepIndex:state.step})
        const step=c.route.steps[positions.get(chosen).at-1]
        c.items=step.targets.map(t=>c.task.toolRoute(t.id,state,{busy:finder.isBusy(),available:c.available}))
      }
      c.box.innerHTML=`<small class="study-context">${esc(studyContext(state))} · ${esc(steps[state.step])}</small>`+
        (c.route?detail(c,c.route,positions.get(chosen),steps):studyIndex(routes,positions))
      if(error) $('#study-error',c.box).textContent=error
      focus(c,focusOn)
    } catch {fail(c)}
  }
  async function load(c) {
    c.box.innerHTML='<p role="status">正在读取本机路线…</p>'
    try {
      // Browser module maps retain failed imports. A retry only changes a
      // local URL fragment and never sends the selected route or progress.
      const suffix=retries?'#retry'+retries:''
      const [content,task]=await Promise.all([import('/assets/study-routes.mjs'+suffix),import('/assets/task-finder.mjs'+suffix)])
      if(!current(c)) return
      c.content=content
      c.task=task
      show(c)
    } catch {fail(c)}
  }
  function locate(c,index) {
    const item=c.items[index]
    if(!item?.target) return
    let result
    try {
      if(!finder.unchanged(c)||finder.isBusy()) result={error:message}
      else result=finder.resolve(c.task,item)
    } catch {return fail(c)}
    if(result.error) return show(c,{error:result.error,focusOn:'#study-error'})
    closeModal()
    finder.locate({...result.route,hint:result.route.hint+' 点顶栏「继续路线」返回本步。'})
  }
  function save(c) {
    const info=$('#study-result',c.box)
    let url
    try {
      const text=c.content.routeMarkdown(chosen,[...positions.get(chosen).read].sort((a,b)=>a-b))
      url=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}))
      downloadPath(url,'MolWeave-route-'+chosen+'.md')
      info.textContent='已请求下载本路线清单。'
    } catch {
      info.textContent='无法创建清单。请检查浏览器下载权限后重试。'
    } finally {
      if(url) setTimeout(()=>URL.revokeObjectURL(url),30000)
    }
  }
  function listen(c) {
    c.box.oninput=e=>e.stopPropagation()
    c.box.onchange=e=>{
      e.stopPropagation()
      if(!current(c)||!c.route) return
      const pos=positions.get(chosen)
      if(e.target.id==='study-read') {
        if(e.target.checked) pos.read.add(pos.at)
        else pos.read.delete(pos.at)
      } else if(e.target.id==='study-picker') pos.at=Number(e.target.value)
      else return
      show(c,{focusOn:'#'+e.target.id})
    }
    c.box.onclick=e=>{
      const b=e.target.closest('button')
      if(!b||!current(c)||b.disabled) return
      e.stopPropagation()
      if(b.id==='study-retry') {retries++;return load(c)}
      if(b.dataset.route) {
        chosen=b.dataset.route
        if(!positions.has(chosen)) positions.set(chosen,{at:1,read:new Set()})
        updateEntry()
        return show(c)
      }
      if(!c.route) return
      if(b.dataset.studyTool) return locate(c,Number(b.dataset.choice))
      if(b.id==='study-save') return save(c)
      if(b.id==='study-all'||b.id==='study-return') return show(c,{list:true,focusOn:'[data-route="'+chosen+'"]'})
      const pos=positions.get(chosen)
      if(b.id==='study-clear') {pos.read.clear();return show(c,{focusOn:'#study-read'})}
      const next=b.dataset.studyStep?Number(b.dataset.studyStep):
        b.id==='study-next'?pos.at+1:b.id==='study-prev'?pos.at-1:0
      if(!c.route.steps[next-1]) return
      pos.at=next
      show(c)
    }
  }
  function open(trigger) {
    if(!trigger?.isConnected||!state.boot||active||root.inert||$('.scene.expanded',root)) return
    if(modal.open&&(!modal.contains(trigger)||!trigger.matches('.tf-modal [data-act=studyGuide],.help [data-act=studyGuide]'))) return
    dialog('研究路线','<div id="study-root"></div>','study-modal')
    const c=active={box:$('#study-root',modal),trigger:$('[data-act=studyRoutes]',root)}
    listen(c)
    return load(c)
  }
  window.addEventListener('pagehide',()=>{
    positions.clear()
    chosen=''
    updateEntry()
  })
  return {entry,open,destroy,get trigger(){return active?.trigger}}
}
