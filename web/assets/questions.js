// All options come from the same planner as a new project. Keep only a temporary
// text draft across dialogs. No results, tickets or credentials persist.
import { bindGuide, checkedDraft, guideHTML, summaryTerms, validGuide } from './search-guide.js'
import { $, $$, btn, tool, esc, engineName, option, warnings } from './ui.js'
import { surfaceCard, surfaceStudy, methodDetails } from './surface-plan.js'
import { roles, formats } from './model.js'

export const splitQuestions=text=>text.split(/[;；?？\r\n]+/u).map(s=>s.trim()).filter(Boolean)
const strings=a=>Array.isArray(a)&&a.every(x=>typeof x==='string')
const plain=s=>typeof s==='string'&&s.trim().length>0
const ticket=s=>typeof s==='string'&&/^[A-Za-z0-9_-]{32}$/.test(s)
export function questionError(values) {
  if(!strings(values)||values.length<2||values.length>4) return '请分别填写 2–4 个问题。'
  const seen=new Map()
  for(const [i,s] of values.entries()) {
    if(!s.trim()) return `请填写第 ${i+1} 问。`
    if(/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}]/u.test(s)) return `第 ${i+1} 问含换行或隐藏字符，请每问填写一行。`
    if(s.trim().length>2400||[...s.trim()].length>1200) return `第 ${i+1} 问超过 1,200 字，请精简。`
    const key=s.replace(/\s+/gu,'')
    if(seen.has(key)) return `第 ${i+1} 问与第 ${seen.get(key)} 问重复，请区分研究目标。`
    seen.set(key,i+1)
  }
  return ''
}

function validPlan(p) {
  return p&&['id','title','method','cost','summary','rationale'].every(k=>plain(p[k]))&&
    typeof p.basis==='string'&&typeof p.ready==='boolean'&&
    ['engines','keywords','blockers','steps','tradeoffs','warnings'].every(k=>strings(p[k]))&&
    p.ready===(p.engines.length>0&&!p.blockers.length)
}
export function validPreview(v,texts) {
  if(!ticket(v?.preview_id)||v.expires_in!==600||!strings(v.warnings)||
    !Array.isArray(v.systems)||!v.systems.length||!v.systems.every((s,i)=>s?.id===`s${i+1}`&&
      Number.isInteger(s.atom_count)&&s.atom_count>=0&&Number.isInteger(s.fragment_count)&&s.fragment_count>=0)||
    !Array.isArray(v.rows)||v.rows.length!==texts.length) return false
  if(!v.rows.every((r,i)=>r?.id===`q${i+1}`&&r.direction===texts[i]&&plain(r.next_step)&&
    strings(r.related)&&strings(r.notes)&&strings(r.public_terms)&&Array.isArray(r.plans)&&r.plans.length&&
    r.plans.every(validPlan)&&new Set(r.plans.map(p=>p.id)).size===r.plans.length&&
    (r.search_guides===undefined||Array.isArray(r.search_guides)&&r.search_guides.length===r.plans.length&&
      r.search_guides.every((g,j)=>validGuide(g,r.plans[j].id))))) return false
  return v.rows.every(r=>{
    const other=v.rows.filter(x=>x!==r&&x.plans[0].id===r.plans[0].id)
    return other.length===r.related.length&&other.every((x,i)=>x.id===r.related[i])
  })
}
export function validChild(p,source,row,planId) {
  return ticket(p?.id)&&p.id!==source.id&&p.direction===row.direction&&p.selected_plan_id===planId&&
    p.name===source.name&&p.solvent===(source.solvent??'')&&Array.isArray(p.systems)&&
    p.systems.length===source.systems.length&&p.systems.every((s,i)=>{
      const input={charge:null,multiplicity:null,role:'primary',fragments:[],format:'description',...source.systems[i]}
      return ['name','format','text','role','charge','multiplicity'].every(k=>s?.[k]===input[k])&&
        JSON.stringify(s.fragments)===JSON.stringify(input.fragments)
    })&&
    Array.isArray(p.plans)&&p.plans.length===row.plans.length&&p.plans.every((x,i)=>
      ['id','title','method','basis','ready','cost'].every(k=>x?.[k]===row.plans[i][k]))&&
    ['files','figures'].every(k=>Array.isArray(p[k])&&p[k].every(f=>
      !f?.run_id&&(f?.scope==='structure'||(planId&&f?.scope==='plan'))))&&
    !p.grid_runs?.length&&!p.kpoint_runs?.length&&!p.volume_runs?.length&&!p.geometry_views?.length&&
    ['results','curated','search_history','selected_literature_ids','selected_bibliography_ids']
      .every(k=>Array.isArray(p[k])&&!p[k].length)
}

const number=i=>`<span class="q-number">${String(i+1).padStart(2,'0')}</span>`
const status=p=>p.ready?'可准备':'仅规划'
const method=p=>esc(p.method)+' / '+esc(p.basis||'未指定基组')
const list=items=>items.length?`<ul>${items.map(t=>`<li>${esc(t)}</li>`).join('')}</ul>`:''
const indexOfRow=r=>Number(r.id.slice(1))-1
const systemLine=s=>`${esc(s.id)} · ${esc(roles[s.role]||s.role)} · ${esc(formats[s.format]||s.format)} · ${s.atom_count?esc(s.atom_count)+' 原子':'无已解析结构'}${s.periodic?' · 周期':''}${s.fragment_count?' · '+s.fragment_count+' 片段':''} · 电荷 ${esc(s.charge??'未知')} · 多重度 ${esc(s.multiplicity??'未知')}`

function editor(c,message) {
  return `<section id="questions-editor" class="stack">
    <div><h3>同一套输入，分开看 2–4 个问题</h3>
      <p>每问单独给出方法、备选与检索建议。只读预览，原项目的方案和结果保持不变。</p></div>
    <div class="q-source"><small>原研究方向</small><p>${esc(c.source.direction)}</p>
      <div class="row wrap">${btn('questionsSplit','按原方向分题','layers','text')}
        ${btn('questionsSample','试填水二聚体问题','edit','text')}
        ${c.undo?btn('questionsUndo','撤销填入','reset','text'):''}</div>
      <small>只按分号、问号或换行拆分。请核对初稿，示例只换题文，沿用当前体系。</small></div>
    <div class="q-fields">${c.values.map((s,i)=>`<div class="q-field">
      <label for="q-text-${i}">第 ${i+1} 问</label>
      <textarea rows="2" id="q-text-${i}" autocomplete="off" spellcheck="false" aria-describedby="q-guidance">${esc(s)}</textarea>
      ${c.values.length>2?tool('questionsRemove',`移除第 ${i+1} 问`,'minus',`data-i="${i}"`):''}
    </div>`).join('')}</div>
    ${c.values.length<4?btn('questionsAdd','再加一问','plus','text'):''}
    <small id="q-guidance">每问用一行短句，限 1,200 字。请勿填写坐标、路径、链接或敏感信息。仅限常规非生物物化和无害材料。</small>
    <p id="questions-error" role="alert" tabindex="-1">${esc(message)}</p>
    <div class="row wrap between"><small>仅本机预览，不运行计算或联网。</small>${btn('questionsPreview','预览研究路线','next','primary')}</div>
  </section>`
}
export function matrixHTML(v) {
  return `<section id="questions-preview" class="stack">
    <div class="row between wrap"><h3 tabindex="-1">${v.rows.length} 个问题 · 各题首选</h3>
      ${btn('questionsEdit','修改问题','edit','text')}</div>
    <div class="q-matrix">${v.rows.map((r,i)=>{
      const p=r.plans[0]
      return `<button type="button" data-act="questionsRow" data-i="${i}" aria-pressed="${i===0}" aria-controls="q-detail">
        ${number(i)}<span><strong>${esc(r.direction)}</strong>
          ${r.related.length?`<small class="q-related">与第 ${r.related.map(id=>esc(id.slice(1))).join('、')} 问首选相同，需分别核对</small>`:''}</span>
        <span>${esc(p.title)}<small>${method(p)}</small></span>
        <span><b class="${p.ready?'':'q-related'}">${status(p)}</b><small>成本 · ${esc(p.cost)}</small></span>
      </button>`
    }).join('')}</div>
    <div class="q-brief row between wrap"><div><small>选一问查看备选与缺项。可准备仅指输入或流程条件，运行需另查环境并授权。</small>
      <small>简报含全部子问题原文、方案与检索建议，下载前请检查题文。ZIP 含可打印 HTML 和 JSON。</small></div>
      ${btn('questionsDownload','下载路线简报 ZIP','download','outline')}</div>
    <details class="q-assumptions"><summary>共同输入与适用边界 · ${v.systems.length} 个体系</summary>
      ${v.systems.map(s=>`<p>${systemLine(s)}</p>`).join('')}${list(v.warnings)}</details>
    <div id="q-detail" class="stack"></div>
  </section>`
}
export function detailHTML(row,choice,caps={}) {
  const p=methodDetails(row.plans[choice]),i=indexOfRow(row)
  const notes=p.warnings.filter(w=>!p.blockers.includes(w))
  const guide=row.search_guides?.[choice]
  const label=j=>j===0?'首选':'备选 '+j
  const prepared=x=>x.ready&&x.engines.some(k=>caps[k]?.available===true)
  const engines=p.engines.map(k=>engineName(k)+(caps[k]?(caps[k].available?'（已配置）':'（本机不可用）'):'')).join(' / ')
  return `<div>
      <div class="row wrap between"><h3 tabindex="-1">第 ${i+1} 问 · ${esc(row.direction)}</h3>
        ${btn('questionsTop','回到问题列表','back','text')}</div>
      <label for="questions-plan">查看路线 · ${row.plans.length} 项</label>
      <select id="questions-plan">${row.plans.map((x,j)=>option(x.id,`${label(j)} · ${x.title} · ${x.method} · ${prepared(x)?'本机已配置':status(x)}`,p.id)).join('')}</select>
    </div>
    <div class="q-method">
      <div><small>${label(choice)} · ${esc(p.title)}</small><strong>${method(p)}</strong></div>
      <div><small>相对成本 · ${esc(p.cost)}</small><strong>${status(p)}${p.ready?' · '+esc(engines):''}</strong></div>
      ${btn('questionsContinue','用本问新建项目','next','primary')}
    </div>
    ${guide?`<details id="q-guide"><summary>按本方案选词 · 带到文献检索</summary>${guideHTML(guide,p)}</details>`:''}
    <div><p>${esc(p.summary)}</p><p><strong>方法与基组取舍　</strong>${esc(p.rationale)}</p></div>
    ${surfaceCard(surfaceStudy(p))}
    ${warnings(p.ready?[]:p.blockers.length?p.blockers:['此路线仅供规划，暂不能准备计算输入。'])}
    <div class="q-next"><strong>${choice?'备选第一步':'下一步'}</strong>
      <p>${esc(choice?p.steps[0]||'先核对备选路线的适用条件。':row.next_step)}</p>
      ${!choice?row.notes.map(n=>`<p>${esc(n)}</p>`).join(''):''}
    </div>
    <details><summary>分析步骤、限制与注意事项</summary>
      ${list(p.steps)}${list(p.tradeoffs)}${list(notes)}
      ${choice?`<strong>首选路线提示</strong>${list([...row.notes,row.next_step])}`:''}</details>`
}

function confirmation(c,unsaved,focus) {
  const row=c.view.rows[c.index],p=row.plans[c.choices[c.index]]
  return `<section id="questions-confirm" class="stack">
    <div><h3 tabindex="-1">新建独立项目 · 第 ${c.index+1} 问</h3>
      <p>${esc(row.direction)}</p></div>
    <div class="q-source"><small>沿用原始输入 · ${esc(c.source.name)} · ${esc(c.source.solvent||'无隐式溶剂')}</small>
      ${c.view.systems.map(s=>`<p>${systemLine(s)}</p>`).join('')}</div>
    <div><strong>${esc(p.title)} · ${status(p)}</strong>
      <p>${method(p)} · 相对成本 ${esc(p.cost)}</p>
      <small>${p.ready?'选定方案后，按常规流程准备输入。':'选定该方案仅供规划，可继续查阅文献。'}${focus?'':'也可只新建项目，稍后再比较。'}</small></div>
    ${focus?`<section class="sg sg-confirm"><small>将带到新项目的检索草稿</small>${summaryTerms(focus)}
      <small>只填入这些词，仍可编辑。请先预览，确认后才会联网。</small></section>`:''}
    <p>只在本机保存这个问题的新项目。原项目不变，不带入结果、题录、分区表、检索记录或授权。不会运行计算或联网。</p>
    <small>点「返回原问题组」取回题文${c.parentQuery?'和原检索草稿':''}。刷新或另开项目会清空暂存内容。</small>
    ${unsaved?`<label class="row check"><input type="checkbox" id="q-discard">我同意放弃原项目尚未保存的书目草稿或文献选择。</label>`:''}
    <div class="row wrap end">${btn('questionsBack','返回规划','back','text')}
      ${focus?btn('questionsCreateSearch','新建并带到检索','search','primary',unsaved?'disabled':''):
        btn('questionsCreateOnly','只新建，稍后选方案','','outline',unsaved?'disabled':'')+
        btn('questionsCreate','新建并选择本方案','check','primary',unsaved?'disabled':'')}</div>
  </section>`
}

export function questionController({state,dialog,busy,api,endpoint,load,downloadPath,toast,replaceDraft,hasChanges,openSearch}) {
  let active=null,draft=null
  const trail=[]
  const current=c=>c&&active===c&&state.project===c.source&&state.step===1&&c.host.isConnected
  function invalidate(c) {
    clearTimeout(c.timer)
    c.view=null
    c.selection=null
    c.choice=null
  }
  function destroy() {
    if(active) invalidate(active)
    active=null
  }
  function forget() {
    destroy()
    draft=null
    trail.length=0
  }
  function onProject(pid) {
    if(draft?.pid!==pid) draft=null
    if(trail.at(-1)?.child!==pid) trail.length=0
  }
  function focus(c,selector,top=true) {
    if(!current(c)) return
    const el=$(selector,c.host)
    if(top) c.host.closest('dialog').scrollTop=0
    el?.focus({preventScroll:true})
    if(!top) el?.scrollIntoView({block:selector==='#q-detail h3'?'start':'nearest'})
  }
  function renderEditor(c,message='',field=0) {
    invalidate(c)
    c.host.innerHTML=editor(c,message)
    draft={pid:c.source.id,values:c.values}
    for(const [i,input] of $$('textarea',c.host).entries()) {
      input.value=c.values[i]
      input.oninput=()=>{
        c.values[i]=input.value
        c.undo=null
        $('[data-act=questionsUndo]',c.host)?.remove()
        $('#questions-error',c.host).textContent=''
      }
    }
    focus(c,`#q-text-${field}`,field===0)
  }
  function open(trigger) {
    const source=state.project
    if(!source||state.step!==1) return
    dialog('多问题研究规划','<div id="questions"></div>','questions-modal')
    active={source,trigger,host:$('#questions'),values:source.id===draft?.pid?draft.values:['','']}
    renderEditor(active)
  }
  function change(values,index=0) {
    const c=active
    if(c.values.some(v=>v.trim())) c.undo=c.values.slice()
    c.values=values
    renderEditor(c,'',index)
  }
  function split() {
    const parts=splitQuestions(active.source.direction)
    if(parts.length<2||parts.length>4) {
      const msg=parts.length>4?`原方向可拆出 ${parts.length} 问，超过 4 问。请手动分组填写，现有题文已保留。`:
        '没有找到明确的分题边界，请在下方分别填写问题。'
      $('#questions-error').textContent=msg
      focus(active,'#questions-error',false)
      return
    }
    change(parts)
  }
  function detail(c) {
    const row=c.view.rows[c.index]
    const guide=row.search_guides?.[c.choices[c.index]]
    $('#q-detail').innerHTML=detailHTML(row,c.choices[c.index],state.boot.capabilities)
    c.choice=null
    c.selection=guide?bindGuide($('#q-guide',c.host),guide):null
    $('#questions-plan').onchange=e=>{
      if(!current(c)||!c.view) return
      const i=row.plans.findIndex(x=>x.id===e.target.value)
      if(i<0) return renderEditor(c,'路线已变化，请重新预览。')
      c.choices[c.index]=i
      detail(c)
      focus(c,'#questions-plan',false)
    }
    $$('.q-matrix button',c.host).forEach((b,i)=>b.setAttribute('aria-pressed',String(c.index===i)))
  }
  function matrix(c) {
    c.host.innerHTML=matrixHTML(c.view)
    detail(c)
  }
  function expire(c) {
    if(!current(c)||!c.view||c.creating) return
    renderEditor(c,'预览已过期。题文仍保留，请重新预览。')
    focus(c,'#questions-error',false)
  }
  function valid(c) {
    if(!current(c)||!c.view) return false
    if(Date.now()<c.until) return true
    expire(c)
    return false
  }
  async function preview() {
    const c=active
    c.values=$$('#questions-editor textarea').map(el=>el.value)
    draft.values=c.values
    const error=questionError(c.values)
    if(error) {
      $('#questions-error').textContent=error
      focus(active,'#questions-error',false)
      return
    }
    const texts=c.values.map(s=>s.trim())
    const started=Date.now()
    await busy('正在逐题核对本机输入与可用路线…',async()=>{
      try {
        const view=await api(endpoint('/questions/preview'),{questions:texts})
        if(!current(c)) return
        if(!validPreview(view,texts)||view.systems.length!==c.source.systems.length)
          throw Error('问题、体系或方案与本次预览不符，请重试。')
        Object.assign(c,{view,texts,index:0,choices:texts.map(()=>0),until:started+view.expires_in*1000})
        if(!valid(c)) return
        c.timer=setTimeout(()=>expire(c),c.until-Date.now())
        matrix(c)
      } catch(e) {
        if(current(c)) renderEditor(c,e.message)
      }
    })
    if(current(c)) {
      if(c.view) focus(c,'#questions-preview h3')
      else focus(c,'#questions-error',false)
    }
  }
  const receipt=c=>({questions:c.texts,preview_id:c.view.preview_id})
  async function download() {
    const c=active
    if(!valid(c)) return
    await busy('正在核对并生成路线简报…',async()=>{
      try {
        const blob=await api(endpoint('/questions/download'),receipt(c),true)
        if(!valid(c)) return
        const url=URL.createObjectURL(blob)
        try {downloadPath(url,'MolWeave-research-plan.zip')} finally {setTimeout(()=>URL.revokeObjectURL(url),60000)}
      } catch(e) {
        if(current(c)) renderEditor(c,e.message+' 请重新预览后下载。')
      }
    })
    if(current(c)) focus(c,c.view?'[data-act=questionsDownload]':'#questions-error',false)
  }
  function confirm(search=false) {
    const c=active
    if(!valid(c)||!$('#q-detail',c.host)) return
    const selected=search?c.selection?.():null
    if(search&&!selected) return
    const g=c.view.rows[c.index].search_guides?.[c.choices[c.index]]
    c.choice=selected?{guide_id:g.guide_id,focus_id:selected.id}:null
    c.parentQuery=state.query?{planId:c.source.selected_plan_id,query:state.query,undoQuery:state.undoQuery}:null
    c.host.innerHTML=confirmation(c,hasChanges(),selected)
    const discard=$('#q-discard')
    if(discard) discard.onchange=()=>{
      for(const b of $$('[data-act^="questionsCreate"]',c.host)) b.disabled=!discard.checked
    }
    focus(c,'#questions-confirm h3')
  }
  async function create(select,search=false) {
    const c=active
    if(!valid(c)||!$('#questions-confirm')||c.creating||(hasChanges()&&!$('#q-discard')?.checked)) return
    const row=c.view.rows[c.index],planId=select?row.plans[c.choices[c.index]].id:null
    if(Boolean(c.choice)!==search) return
    const body={...receipt(c),question_id:row.id,plan_id:planId,confirmed:true}
    if(search) body.search_choice=c.choice
    c.creating=true
    invalidate(c)
    await busy('正在本机新建独立项目…',async()=>{
      try {
        const {search_draft,...p}=await api(endpoint('/questions/create'),body)
        if(!current(c)) return
        if(!validChild(p,c.source,row,planId)) throw Error('未能核对新项目与目标路线。')
        const terms=checkedDraft(search_draft,p,row,body.search_choice)
        trail.push({child:p.id,pid:c.source.id,values:c.values,index:c.index,parentQuery:c.parentQuery})
        load(p,terms?4:select?2:1)
        if(terms) return openSearch(p,terms,c.index)
        toast('已新建独立项目。原项目已保留，尚未执行计算。')
      } catch(e) {
        if(!current(c)) return
        c.creating=false
        renderEditor(c,e.message+' 请检查历史项目，确认未建成后再重新预览。')
      }
    })
    if(current(c)) focus(c,'#questions-error',false)
  }
  function returnBanner() {
    const back=trail.at(-1)
    if(!state.step||!back||state.project?.id!==back.child) return ''
    return `<div class="q-return row wrap between"><span>独立项目 · 来自第 ${back.index+1} 问，共 ${back.values.length} 问</span>
      ${btn('questionsReturn','返回原问题组','back','text','aria-haspopup="dialog"')}</div>`
  }
  function resume() {
    const back=trail.at(-1)
    if(!back||state.project?.id!==back.child) return
    return replaceDraft(async()=>{
      await busy('正在读取原项目…',async()=>{
        const parent=await api('/api/projects/'+encodeURIComponent(back.pid))
        if(back!==trail.at(-1)||state.project?.id!==back.child) return
        if(parent?.id!==back.pid) throw Error('原项目不符，请检查历史项目。')
        const saved=back.parentQuery
        if(saved&&parent.selected_plan_id!==saved.planId) throw Error('原项目方案已变化，不能恢复旧检索草稿。请从历史项目重新打开。')
        trail.pop()
        draft={pid:parent.id,values:back.values}
        load(parent,1)
        if(saved) Object.assign(state,{query:saved.query,undoQuery:saved.undoQuery,guided:true})
        open($('[data-act=questionsOpen]'))
      })
      if(active?.source.id===back.pid) focus(active,'#q-text-0')
    })
  }
  return {
    get trigger(){return active?.trigger},
    destroy,forget,onProject,returnBanner,
    actions:{
      questionsOpen:open,questionsSplit:split,questionsPreview:preview,questionsDownload:download,
      questionsSample:()=>change(['氢键相互作用能','振动光谱与红外频率']),
      questionsUndo:()=>{
        active.values=active.undo
        active.undo=null
        renderEditor(active)
      },
      questionsAdd:()=>{
        if(active.values.length<4) {
          active.values.push('')
          renderEditor(active,'',active.values.length-1)
        }
      },
      questionsRemove:b=>{
        if(active.values.length>2) change(active.values.filter((_,i)=>i!==Number(b.dataset.i)))
      },
      questionsEdit:()=>renderEditor(active),
      questionsTop:()=>focus(active,'.q-matrix button[aria-pressed=true]',false),
      questionsRow:b=>{
        if(!valid(active)) return
        active.index=Number(b.dataset.i)
        detail(active)
        focus(active,'#q-detail h3',false)
      },
      questionsContinue:()=>confirm(),questionsToSearch:()=>confirm(true),questionsCreateSearch:()=>create(true,true),
      questionsBack:()=>{
        if(!valid(active)) return
        matrix(active)
        focus(active,'#q-detail h3',false)
      },
      questionsCreate:()=>create(true),questionsCreateOnly:()=>create(false),questionsReturn:resume
    }
  }
}
