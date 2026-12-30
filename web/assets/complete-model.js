// Complete one saved description at a time. Neither a draft nor the current
// plan card is a trusted source of structure, electronic state or permission.
import {$,btn,esc,option,warnings} from './ui.js'
import {roles,formats,structureFormat} from './model.js'
import {Scene,sceneHTML,legend} from './scene.js'
import {sha,digest} from './precision.js'

const limit=1024*1024
const sources={file:'本机文件',text:'粘贴结构',example:'水分子示例'}
const types={xyz:'XYZ',poscar:'POSCAR',cif:'P1 CIF'}
const token=x=>typeof x==='string'&&/^[\w-]{32}$/.test(x)
const pid=x=>typeof x==='string'&&/^[a-f0-9]{32}$/.test(x)
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const messages=a=>Array.isArray(a)&&a.every(x=>typeof x==='string')
const array=(a,n)=>Array.isArray(a)&&a.length===n
const signed=n=>n==null?'未知':n>0?'+'+n:String(n)
const stateText=s=>`总电荷 ${signed(s.charge)} · 多重度 ${s.multiplicity??'未知'}`
const targetLabel=s=>`${s.id} · ${s.name}（${roles[s.role]}）`
const bad='预览无法与当前体系及输入对应。请关闭后重开原项目。'
const expired='预览已过期，请重新预览并核对。'
const uncertain='未能确认新项目是否已保存。请先检查历史项目，避免重复创建。'

export function completionEntry(p) {
  if(!p.systems) return ''
  const o=p.model_origin,filled=p.systems.find(s=>s.id===o?.system_id)
  const origin=filled&&o?.format===filled.format&&Object.hasOwn(types,o.format)&&
    ['text','example'].includes(o.source)&&pid(o.source_project_id)&&o.source_project_id!==p.id&&sha(o.structure_sha256)
  const count=p.systems.filter(s=>s.format==='description').length
  if(!count&&!origin) return ''
  return `<aside class="cm-entry row between wrap">
    <div>${origin?`<div id="cm-origin"><strong>${o.source==='example'?'教学示例 · 水分子初猜':'独立项目 · 已补充结构'}</strong>
      ${esc(filled.name)} · ${types[o.format]}。原项目未改，可从历史项目搜索 #${o.source_project_id.slice(0,8)} 返回。${p.selected_plan_id?'':'请重新核对并选择方案。'}</div>`:''}
    ${count?`<span>${count===1?'已有模型了？':`还有 ${count} 套文字体系。`}保留原问题，补入 XYZ、POSCAR 或 CIF 后另建项目。</span>`:''}</div>
    ${p.systems.length===1?btn('siblingOpen','同源单点对照','layers','outline','aria-haspopup="dialog"'):''}
    ${count?btn('completeModel','补充结构','cube','outline','aria-haspopup="dialog"'):''}
  </aside>`
}

export function modelRequest(p,id,mode,format,text,charge,multiplicity) {
  if(!Object.hasOwn(sources,mode)||!p.systems.some(s=>s.id===id&&s.format==='description')) throw Error(bad)
  const example=mode==='example'
  if(!example) {
    if(!Object.hasOwn(types,format)||!text.trim()||text.includes('\0')) throw Error('请提供一份有效的结构文本。')
    if(text.length>limit||new TextEncoder().encode(text).length>limit) throw Error('结构文本超过 1 MiB，请改用较小的单份模型。')
  }
  const whole=(value,min,field)=>{
    const s=value.trim()
    if(!s) return null
    if(!/^[+-]?\d+$/.test(s)||Number(s)<min||Number(s)>999)
      throw Error(field+'须为 '+min+' 至 999 的整数，未知可留空。')
    return Number(s)
  }
  return {updated_at:p.updated_at,plan_id:p.selected_plan_id||null,system_id:id,source:example?'example':'text',
    format:example?'xyz':format,text:example?'':text,charge:whole(charge,-999,'总电荷'),multiplicity:whole(multiplicity,1,'多重度')}
}

const validGeometry=s=>Array.isArray(s.atoms)&&s.atoms.length>0&&s.atoms.length<=20000&&
  s.atoms.every(a=>/^[A-Z][a-z]?$/.test(a?.element)&&[a.x,a.y,a.z].every(Number.isFinite))&&
  Array.isArray(s.bonds)&&s.bonds.every(b=>Array.isArray(b)&&b.slice(0,2).length===2&&
    b.slice(0,2).every(i=>Number.isSafeInteger(i)&&i>=1&&i<=s.atoms.length))&&
  array(s.pbc,3)&&s.pbc.every(x=>typeof x==='boolean')&&typeof s.periodic==='boolean'&&
  (array(s.cell,0)&&!s.pbc.some(Boolean)||array(s.cell,3)&&s.cell.every(a=>array(a,3)&&a.every(Number.isFinite)))

export async function validModelPreview(v,p,q) {
  const s=v?.structure,old=p.systems.find(r=>r.id===q.system_id)
  if(!s||!token(v.preview_id)||!Number.isInteger(v.expires_in)||v.expires_in<1||v.expires_in>600||
    !v.project_name||typeof v.project_name!=='string'||v.system_id!==q.system_id||v.source!==q.source||
    v.previous_plan_id!==q.plan_id||v.format!==q.format||q.updated_at!==p.updated_at||q.plan_id!==(p.selected_plan_id||null)||
    old?.format!=='description'||s.name!==old.name||s.role!==old.role||s.id!==q.system_id||
    s.charge!==q.charge||s.multiplicity!==q.multiplicity||s.format!==q.format||!array(s.fragments,0)||
    typeof s.original!=='string'||!s.original.trim()||!sha(v.structure_sha256)||!s.formula||!validGeometry(s)||
    !messages(s.warnings)||!messages(v.warnings)||!Array.isArray(v.plans)||!v.plans.every(plan=>
      plan?.id&&plan.title&&typeof plan.ready==='boolean'&&messages(plan.blockers)&&messages(plan.warnings))||
    new Set(v.plans.map(r=>r.id)).size!==v.plans.length) return false
  if(q.source==='example'?(q.text!==''||q.format!=='xyz'||s.formula!=='H2O'||s.atoms.length!==3):
    q.source!=='text'||s.original!==q.text.replace(/^\uFEFF/,'')) return false
  return await digest(s.original)===v.structure_sha256
}

export function validModelProject(child,p,v) {
  const o=child?.model_origin,s=v.structure
  return pid(child?.id)&&child.id!==p.id&&child.name===v.project_name&&child.direction===p.direction&&
    child.solvent===(p.solvent??'')&&child.selected_plan_id===null&&array(child.results,0)&&
    array(child.selected_literature_ids,0)&&array(child.selected_bibliography_ids,0)&&array(child.search_history,0)&&
    o?.source_project_id===p.id&&o.system_id===s.id&&o.format===v.format&&o.source===v.source&&
    o.structure_sha256===v.structure_sha256&&array(child.systems,p.systems.length)&&
    child.systems.every((x,i)=>{
      const prior=p.systems[i],target=x.id===s.id
      const expected=target?s:prior
      return x.id===prior.id&&['name','role','format','charge','multiplicity','fragments'].every(k=>same(x[k],expected[k]))&&
        x.text===(target?s.original:prior.text)
    })&&array(child.structures,p.structures.length+1)&&
    same(child.structures.find(r=>r.id===s.id),s)&&
    same(child.structures.filter(r=>r.id!==s.id),p.structures)&&same(child.plans,v.plans)
}

function editor(p,unsaved) {
  const targets=p.systems.filter(s=>s.format==='description')
  return `<div id="cm">
    <section class="cm-intro">
      <b>${esc(p.direction)}</b>
      <small>${esc(p.name)} · ${p.solvent?'溶剂 '+esc(p.solvent):'未指定溶剂'} · 使用已保存的项目</small>
      ${unsaved?'<small>当前有未保存的编辑。新建后可留在原窗口继续编辑。</small>':''}
    </section>
    <label>补到哪个文字体系
      <select id="cm-target">${targets.map(s=>option(s.id,targetLabel(s),targets[0].id)).join('')}</select>
    </label>
    <details id="cm-old"></details>
    <fieldset>
      <legend>结构来源</legend>
      <div class="row wrap">${Object.entries(sources).map(([key,name])=>`<label class="check">
        <input type="radio" name="cm-source" value="${key}" ${key==='file'?'checked':''} autocomplete="off">${name}</label>`).join('')}</div>
    </fieldset>
    <div id="cm-fields"></div>
    <div class="row between wrap cm-bottom">
      <small>只在本机解析。预览不会新建项目或启动计算。</small>
      ${btn('cmPreview','预览结构与方案','eye','primary','id="cm-preview"')}
    </div>
    <div id="cm-status" hidden tabindex="-1" role="status"></div>
    <section id="cm-result" hidden></section>
  </div>`
}

// Retain in-dialog edits per target and source. A selected file or the
// example's electronic state must never silently move to another system.
function fields(mode) {
  const file=mode==='file'
  const block=document.createElement('div')
  block.className='cm-block'
  block.innerHTML=`${mode==='example'?
    `<section class="cm-example"><b>教学示例 · 水分子初猜</b>
      <p>仅用于练习。适合“水分子 / 气相基态单点能”，不会替换原来的研究方向。核实是中性单重态后，可手填总电荷 0、多重度 1。其他体系请用自己的结构。</p></section>`:
    `<div class="cm-input">
      ${file?`<label>本机文件<input type="file" id="cm-file" aria-describedby="cm-hint"></label>`:''}
      <label>结构格式<select id="cm-format">${Object.entries(types).map(([k,name])=>option(k,name,'xyz')).join('')}</select></label>
    </div>
    ${file?'':`<label>结构文本<textarea id="cm-text" rows="5" autocomplete="off" spellcheck="false" aria-describedby="cm-hint"></textarea></label>`}
    <small id="cm-hint">单帧 XYZ（Å）、POSCAR 或 P1 CIF。UTF-8 文本，最多 1 MiB。请删除注释中的私密信息，原文会保存在新项目中，也可能随报告导出。</small>`}
    <div class="cm-pair">
      <label>总电荷（e）<input type="text" id="cm-charge" placeholder="未知可留空" autocomplete="off"></label>
      <label>自旋多重度<input type="text" id="cm-multiplicity" placeholder="未知可留空" inputmode="numeric" autocomplete="off"></label>
    </div>
    <small>按新结构核实电子态。留空可能只能规划。不会沿用原分片。</small>`
  return block
}

function priorInfo(p,s) {
  return `<summary>原描述 · ${esc(stateText(s))}${p.systems.length>1?' · 其余体系保持原序':''}</summary>
    <p class="cm-raw">${esc(s.text)}</p>
    <small>仅在新项目中替换这份描述，保留体系名称和角色。要修改研究问题或其他输入，请返回「体系与机理」。</small>
    ${p.systems.length>1?`<ol>${p.systems.map(x=>`<li>${esc(targetLabel(x))} · ${x===s?'本次替换':esc(formats[x.format])+'，保留'}</li>`).join('')}</ol>`:''}`
}

export function modelPlans(v,p) {
  const before=p.plans.find(x=>x.id===p.selected_plan_id)
  const next=before&&v.plans.find(x=>x.id===before.id)
  const count=v.plans.filter(x=>x.ready).length
  const status=x=>x.ready?'可准备输入':'仅供规划'
  const change=x=>{
    const old=p.plans.find(y=>y.id===x.id)
    return !old?'新增 · ':old.ready===x.ready?'':status(old)+' → '
  }
  const common=!count&&v.plans.length?v.plans[0].blockers.filter(t=>v.plans.every(x=>x.blockers.includes(t))):[]
  const visible=next&&!next.ready?next.blockers:common
  const removed=p.plans.filter(x=>x!==before&&!v.plans.some(y=>y.id===x.id))
  return `<section id="cm-plans">
    <b>${v.plans.length} 个方案 · ${count?count+' 个可准备输入':'暂无可准备的输入'}</b>
    ${before?`<p>原选「${esc(before.title)}」${next?'现在'+status(next):'不在新列表中，请按当前结构重选'}。</p>`:
      '<p>原项目尚未选方案。新建后请对比方法和基组，再自行选择。</p>'}
    ${visible.length?`<div><small>${next?'原选方案仍缺':'各方案共同缺项'}</small>${warnings(visible)}</div>`:''}
    <details><summary>核对方案变化与缺项</summary>
      ${v.plans.map(x=>`<div class="cm-plan"><strong>${esc(x.title)}</strong>
        <span>${change(x)}${status(x)}</span>
        <small>${[x.method,x.basis].filter(Boolean).map(esc).join(' / ')}</small>
        ${!x.ready&&x!==next?warnings(x.blockers.filter(t=>next||!common.includes(t))):''}
        ${x.warnings.length?`<details><summary>方案提示</summary>${warnings(x.warnings)}</details>`:''}</div>`).join('')}
      ${removed.map(x=>`<small>「${esc(x.title)}」未出现在新列表中。</small>`).join('')}
    </details>
    <small>按新模型重新规划。可准备输入不代表本机装有引擎或已完成计算。</small>
  </section>`
}

export function modelResult(v,p) {
  const s=v.structure,example=v.source==='example'
  const periodic=s.periodic?'三维周期':s.pbc.some(Boolean)?'周期边界需核对':'非周期'
  const notes=[...new Set([...v.warnings,...s.warnings])]
  const review=s.charge==null||s.multiplicity==null?'电子态尚有未知项，我会补核。':'我已核对电子态。'
  return `<div class="row between wrap">
      <h3 id="cm-heading" tabindex="-1">${esc(s.formula)} · ${s.atoms.length} 个原子 · ${periodic}</h3>
      ${btn('cmEdit','返回修改','back','text','id="cm-edit"')}
    </div>
    <div class="cm-model">
      <div id="cm-scene">${s.atoms.length<=10000?sceneHTML():'超过一万原子，本窗口不绘图。请核对原文与晶胞。'}</div>
      <div class="cm-description">
        <b>${example?'教学用水分子 · 非实测':'本机结构 · '+types[s.format]}</b>
        <span>${esc(targetLabel(s))}</span>
        <span>${esc(stateText(s))}</span>
        ${modelPlans(v,p)}
      </div>
    </div>
    <details><summary>核对结构原文、单位与摘要</summary>
      <small>坐标按 Å 显示。投影与连线只作示意，请核对原子顺序、氢和周期边界。</small>
      ${s.cell.length?`<p>晶胞向量（Å）</p><pre>${esc(s.cell.map(a=>a.join('   ')).join('\n'))}</pre>`:''}
      <p>结构 SHA-256</p><code>${v.structure_sha256}</code>
      <pre class="cm-raw" tabindex="0">${esc(s.original)}</pre>
    </details>
    ${warnings(notes)}
    <section class="cm-save">
      <b>另建「${esc(v.project_name)}」</b>
      <p>${esc(p.direction)} · ${p.solvent?'溶剂 '+esc(p.solvent):'未指定溶剂'}</p>
      <small>原项目不变。保留体系名、角色、顺序和其余输入。不会复制原方案选择、题录、核查、勾选、计算结果或授权。</small>
      <label class="check"><input type="checkbox" id="cm-consent" autocomplete="off">
        ${review}${example?'仅将水分子示例用于本题练习，':'我已核对结构和单位，确认与原问题相符，'}同意另建独立项目。</label>
      ${btn('cmCreate','另建项目并查看方案','next','primary','id="cm-create" disabled')}
    </section>`
}

export function completeModel({state,api,endpoint,dialog,busy,openProject,hasChanges,readFile}) {
  let active
  const current=c=>active===c&&c.root.isConnected&&state.project===c.p&&!state.dirty&&state.step===c.step
  const revoke=(c,id)=>{if(token(id)) api(c.path+'revoke',{preview_id:id}).catch(()=>{})}

  function status(c,message='',error=false) {
    c.message.textContent=message
    c.message.hidden=!message
    c.message.classList.toggle('cm-error',error)
    if(error) {
      if(c.saving) requestAnimationFrame(()=>{if(current(c)&&!c.message.hidden) c.message.focus()})
      else c.message.focus()
      c.message.scrollIntoView({block:'nearest'})
    }
  }
  function reset(c) {
    clearTimeout(c.timer)
    c.pending=null
    revoke(c,c.view?.data.preview_id)
    c.view=null
    c.scene?.destroy()
    c.scene=null
    c.result.hidden=true
    c.result.replaceChildren()
    c.preview.disabled=false
    status(c)
  }
  function failure(c,message) {
    reset(c)
    status(c,message,true)
  }
  function destroy() {
    const c=active
    if(!c) return
    active=null
    reset(c)
    c.blocks.clear()
    c.root.oninput=c.root.onchange=c.root.onclick=null
  }
  function showFields(c) {
    const {root,p}=c
    const s=p.systems.find(s=>s.id===c.target.value)
    const mode=$('[name=cm-source]:checked',root).value
    const key=s.id+':'+mode
    if(!c.blocks.has(key)) c.blocks.set(key,fields(mode))
    $('#cm-fields',root).replaceChildren(c.blocks.get(key))
    $('#cm-old',root).innerHTML=priorInfo(p,s)
  }

  function open(button) {
    const p=state.project
    if(active||!p||state.dirty||![1,2].includes(state.step)||!button.isConnected||
       $('dialog').open||!p.systems.some(s=>s.format==='description')) return
    dialog('补充结构 · 另建项目',editor(p,hasChanges()),'cm-modal')
    const root=$('#cm'),target=$('#cm-target',root)
    const c=active={root,p,previousFiles:new WeakSet(),step:state.step,trigger:button,path:endpoint('/complete-model/'),target,blocks:new Map(),
      result:$('#cm-result',root),message:$('#cm-status',root),preview:$('#cm-preview',root)}
    showFields(c)
    target.focus()
    root.oninput=e=>{
      if(!c.result.contains(e.target)&&!c.saving) reset(c)
    }
    root.onchange=e=>{
      const t=e.target
      if(c.saving) return
      if(c.result.contains(t)) {
        if(t.id==='cm-consent') $('#cm-create',root).disabled=!t.checked||!c.view
        return
      }
      reset(c)
      if(t===target||t.name==='cm-source') showFields(c)
      if(t.id==='cm-file'&&t.files.length) {
        const format=structureFormat(t.files[0].name)
        if(Object.hasOwn(types,format)) $('#cm-format',root).value=format
        if(c.previousFiles.has(t)) {
          $('#cm-charge',root).value=$('#cm-multiplicity',root).value=''
          status(c,'已换文件，请重新核实总电荷和多重度。')
        }
        c.previousFiles.add(t)
      }
    }
    root.onclick=e=>{
      const b=e.target.closest('button')
      if(!b||b.disabled||c.saving||!current(c)) return
      e.stopPropagation()
      if(b===c.preview) return preview(c)
      if(b.id==='cm-edit') {
        reset(c)
        c.target.focus()
        c.root.scrollIntoView({block:'start'})
      }
      if(b.id==='cm-create') create(c)
    }
  }
  async function request(c) {
    const mode=$('[name=cm-source]:checked',c.root).value
    const value=k=>$('#cm-'+k,c.root)?.value
    const id=c.target.value,format=value('format'),charge=value('charge'),mult=value('multiplicity')
    const text=mode==='file'?await readFile($('#cm-file',c.root).files[0],limit,true):value('text')
    return modelRequest(c.p,id,mode,format,text,charge,mult)
  }
  const explain=(e,save)=>[403,404,409,413,422,429].includes(e.httpStatus)?e.message:
    save?uncertain:'无法完成本机预览，请检查服务并重试。'
  async function preview(c) {
    if(c.pending||c.saving) return
    reset(c)
    const t=c.pending={}
    const live=()=>current(c)&&c.pending===t
    c.preview.disabled=true
    status(c,'正在本机解析结构，复核原问题与可选方案…')
    let received,query
    try {
      query=await request(c)
      if(!live()) return
      const start=Date.now()
      // Read late receipts only to discard their authorization.
      const data=await api(c.path+'preview',query)
      received=data?.preview_id
      if(!live()) return revoke(c,received)
      const valid=await validModelPreview(data,c.p,query)
      if(!live()) return revoke(c,received)
      if(!valid) {
        revoke(c,received)
        return failure(c,bad)
      }
      const until=start+data.expires_in*1000
      c.view={query,data,until}
      received=null
      if(until<=Date.now()) return failure(c,expired)
      c.timer=setTimeout(()=>failure(c,expired),until-Date.now())
      c.result.innerHTML=modelResult(data,c.p)
      c.result.hidden=false
      const canvas=$('.scene',c.result)
      if(canvas) {
        c.scene=new Scene(canvas)
        c.scene.set(data.structure,'',legend(data.structure.atoms),'')
      }
      status(c)
      $('#cm-heading',c.result).focus({preventScroll:true})
      c.result.scrollIntoView({block:'start'})
    } catch(e) {
      revoke(c,received)
      if(live()) failure(c,query?explain(e,false):e.message)
    } finally {
      if(live()) {
        c.pending=null
        c.preview.disabled=false
      }
    }
  }
  function create(c) {
    const v=c.view
    if(!v||c.saving||!$('#cm-consent',c.result)?.checked) return
    c.saving=true
    return busy('正在重新核对原项目并另建项目…',async()=>{
      let sent=false
      try {
        const q=await request(c)
        if(!current(c)||v!==c.view) return
        if(!same(v.query,q)||!$('#cm-consent',c.result)?.checked) return failure(c,bad)
        if(Date.now()>=v.until) return failure(c,expired)
        clearTimeout(c.timer)
        sent=true
        const child=await api(c.path+'create',{...q,preview_id:v.data.preview_id,confirmed:true})
        if(!current(c)||v!==c.view) return
        if(!validModelProject(child,c.p,v.data)) return failure(c,uncertain)
        c.view=null
        openProject(child)
      } catch(e) {
        if(current(c)) failure(c,sent?explain(e,true):e.message)
      } finally {c.saving=false}
    })
  }
  function back() {
    const shrink=active&&$('.scene.expanded [data-act=expand]',active.result)
    if(!shrink) return false
    shrink.click()
    shrink.focus()
    return true
  }
  return {open,back,destroy,get trigger(){return active?.trigger}}
}
