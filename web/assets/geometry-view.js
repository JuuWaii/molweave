// A geometry rendering is a separate artifact of one verified result. Neither
// the input geometry nor any field from another calculation is a fallback.
import { $, btn, esc, option, warnings } from './ui.js'
import { digest, level, sha, startLabel, validRelaxation } from './precision.js'
import { Scene, draftXYZ, legend, sceneHTML } from './scene.js'

const rdkit='rdkit',relax='xtb-relax'
const renderers={local:'内置出图',pymol:'PyMOL',vmd:'VMD'}
const labels={
  'geometry.xyz':'精确 XYZ','view.tcl':'VMD 脚本','measurements.csv':'几何测量 CSV',
  'evidence.json':'来源 JSON','geometry-a.png':'内置图 A','geometry-b.png':'内置图 B',
  'pymol-a.png':'PyMOL 图 A','pymol-b.png':'PyMOL 图 B','vmd.png':'VMD 图'
}
const finite=Number.isFinite
const id=s=>typeof s==='string'&&/^[a-f0-9]{12}$/.test(s)
const date=s=>typeof s==='string'&&finite(Date.parse(s))
const time=s=>date(s)?new Date(s).toLocaleString('zh-CN',{hour12:false}):'时间待核'
const count=r=>r.representative_count??r.values?.find(v=>v.label==='代表构象数')?.value
const name=f=>f.path.split('/').at(-1)
const unique=(items,test)=>items.filter(test).length===1
const caution=r=>r.engine===rdkit?
  '仅比较本轮 MMFF94s 局部势能。有限采样不能确认全局最低、自由能或平衡布居。':
  '仅表示本次局部松弛达到力阈值。确认极小值还需验频，不能据此推断全局最低或自由能。'

export function canDrawGeometry(p,r) {
  if(!r||r.engine!==r.source||![rdkit,relax].includes(r.engine)||r.association||r.comparison||
    r.plan_id!==p.selected_plan_id||r.system_id!=='s1'||!id(r.run_id)||!date(r.recorded_at)||
    !p.results.includes(r)||!unique(p.results,x=>x.run_id===r.run_id)||
    p.systems?.length!==1||p.systems[0].id!=='s1'||p.systems[0].multiplicity!==1||
    !Number.isInteger(p.systems[0].charge)||p.structures?.length!==1||p.structures[0].id!=='s1'||
    !p.structures[0].atoms?.length||p.structures[0].periodic||p.structures[0].cell?.length) return false
  const file=(suffix,hash)=>unique(p.files,f=>f.run_id===r.run_id&&f.system_id==='s1'&&
    f.scope==='result'&&f.path===`results/${r.run_id}/${suffix}`&&sha(f.sha256)&&(!hash||hash===f.sha256))
  if(r.engine===rdkit) return r.plan_id==='rdkit-conformers'&&['success','partial'].includes(r.status)&&
    Number.isInteger(count(r))&&count(r)>=1&&count(r)<=24&&p.systems[0].charge===0&&
    ['.xyz','.csv','-audit.csv','.sdf','-lowest.xyz'].every(ext=>file('output/s1-conformers'+ext))
  return ['xtb-gfn2','rdkit-conformers'].includes(r.plan_id)&&validRelaxation(p,r)&&
    r.calculation_plan_id===relax&&r.charge===p.systems[0].charge&&r.multiplicity===1&&
    r.atom_count===p.structures[0].atoms.length&&sha(r.relaxed_sha256)&&
    file('xtb-relax/analysis/relaxed.xyz',r.relaxed_sha256)
}
export function geometryRequest(p,r,rank,renderer) {
  if(!canDrawGeometry(p,r)||!Object.hasOwn(renderers,renderer))
    throw Error('请选择本项目内可核对的计算记录和出图方式。')
  if(r.engine===rdkit?(!Number.isInteger(rank)||rank<1||rank>count(r)):rank!==null)
    throw Error('请核对本次运行中的构象序号。')
  return {plan_id:p.selected_plan_id,source:r.engine,source_run_id:r.run_id,rank,renderer}
}
function matches(p,r,g,body) {
  if(!g||!canDrawGeometry(p,r)||g.source!==r.engine||g.source_run_id!==r.run_id||
    g.system_id!=='s1'||g.plan_id!==p.selected_plan_id||g.recorded_at!==r.recorded_at||
    g.method!==r.method||g.basis!==r.basis||g.atom_count!==p.structures[0].atoms.length||
    g.charge!==p.systems[0].charge||g.multiplicity!==1||g.partial!==(r.status==='partial')||
    !finite(g.energy)||!sha(g.xyz_sha256)||typeof g.label!=='string'||!g.label) return false
  if(body&&['source_run_id','plan_id','source','rank'].some(k=>body[k]!==g[k])) return false
  if(r.engine===rdkit) {
    const minimum=r.values?.find(v=>v.label==='最低 MMFF94s 势能')?.value
    return finite(minimum)&&g.energy-minimum===g.relative_kcal_mol&&g.representative_count===count(r)&&Number.isInteger(g.rank)&&g.rank>=1&&
      g.rank<=count(r)&&Number.isInteger(g.rdkit_id)&&g.rdkit_id>=0&&g.energy_unit==='kcal/mol'&&
      finite(g.relative_kcal_mol)&&g.relative_kcal_mol>=0&&(g.rank!==1||g.relative_kcal_mol===0)&&
      g.precision===null&&g.step===null&&g.max_force_eh_bohr===null
  }
  return g.rank===null&&g.representative_count===null&&g.rdkit_id===null&&g.relative_kcal_mol===null&&
    g.precision===level(r.precision).id&&g.step===r.steps&&g.xyz_sha256===r.relaxed_sha256&&
    g.energy_unit==='Eh'&&g.energy===r.final_energy_eh&&g.max_force_eh_bohr===r.max_force_eh_bohr
}

export async function checkedFrame(p,r,body,v) {
  const xyz=typeof v?.xyz==='string'&&v.xyz.length<=64000&&draftXYZ(v.xyz)
  const fail='本次构型、出图方式或坐标与所选记录不符。请检查来源后重新预览。'
  if(!xyz||!matches(p,r,v.geometry,body)||!Object.hasOwn(renderers,body.renderer)||v.renderer!==body.renderer||
    typeof v.ready!=='boolean'||typeof v.detail!=='string'||!Array.isArray(v.warnings)||
    typeof v.preview_id!=='string'||!/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)||v.expires_in!==600||
    !Array.isArray(v.atoms)||v.atoms.length!==xyz.atoms.length||xyz.atoms.length!==v.geometry.atom_count||
    xyz.atoms.some((a,i)=>p.structures[0].atoms[i].element!==a.element||
      ['element','x','y','z'].some(k=>v.atoms[i]?.[k]!==a[k]))||
    await digest(v.xyz)!==v.geometry.xyz_sha256) throw Error(fail)
  if(r.engine===rdkit&&!v.xyz.split('\n')[1].startsWith(`Representative ${body.rank} MMFF94s relative `)) throw Error(fail)
  // Coordinates are always from the verified XYZ; proximity lines are visual aids only.
  return xyz
}

// One and only one rendering run must own the displayed image and every linked
// file. Re-open the original project on failure instead of guessing a nearby run.
export function savedGeometry(p,runId) {
  if(!id(runId)||!Array.isArray(p.geometry_views)||!unique(p.geometry_views,x=>x?.run_id===runId)||
    p.results.some(x=>x.run_id===runId)) return null
  const entry=p.geometry_views.find(x=>x.run_id===runId),g=entry.geometry
  const r=p.results.find(x=>x.run_id===g?.source_run_id)
  if(!Object.hasOwn(renderers,entry.renderer)||!date(entry.recorded_at)||!matches(p,r,g)) return null
  const files=p.files.filter(f=>f.run_id===runId)
  const linked=f=>f.scope==='result'&&f.geometry_source===g.source&&f.source_run_id===g.source_run_id&&
    f.system_id==='s1'&&typeof f.path==='string'&&f.path===`results/${runId}/geometry/${name(f)}`&&
    Object.hasOwn(labels,name(f))
  const pictures=p.figures.filter(f=>f.run_id===runId)
  const needed=['geometry.xyz','view.tcl','measurements.csv','evidence.json','geometry-a.png','geometry-b.png']
  if(entry.renderer==='vmd') needed.push('vmd.png')
  if(entry.renderer==='pymol') needed.push('pymol-a.png','pymol-b.png')
  if(needed.length!==files.length||new Set(files.map(f=>f.id)).size!==needed.length||
    !files.every(f=>linked(f)&&sha(f.sha256)&&
    /^[0-9a-f]{32}$/.test(f.id)&&f.url===`/api/projects/${p.id}/files/${f.id}`)||
    !needed.every(k=>unique(files,f=>name(f)===k))||
    files.find(f=>name(f)==='geometry.xyz').sha256!==g.xyz_sha256||
    files.find(f=>name(f)==='evidence.json').sha256!==entry.evidence_sha256||
    pictures.length!==needed.length-4||!pictures.every(f=>linked(f)&&f.system_id==='s1'&&
      name(f).endsWith('.png')&&unique(files,x=>x.path===f.path&&x.url===f.url))||
    new Set(pictures.map(name)).size!==pictures.length) return null
  return {entry,g,r,files,pictures,first:p.figures.indexOf(pictures[0]),origin:origin(p,r)}
}

function origin(p,r) {
  if(r.engine!==relax) return ''
  const parent=p.results.find(x=>x.run_id===r.source_run_id)
  const refined=r.start_source==='relaxed'&&parent
  const start=refined?parent:r
  const batch=start.start_source==='batch'&&p.results.find(x=>x.run_id===start.source_run_id)
  const label=batch?.batch_source===rdkit?
    `RDKit ${batch.source_run_id} 代表 #${start.source_index} → xTB 批次 ${batch.run_id} 第 ${start.frame_index} 帧`:
    (batch?'xTB '+batch.run_id+' · ':'')+startLabel(p,start)
  return label+(refined?' → 标准松弛末帧 '+parent.run_id:'')
}

export function geometryEntry(p,r,i,current) {
  if(!canDrawGeometry(p,r)) return ''
  const fromRD=r.engine===rdkit
  const history=(p.geometry_views||[]).filter(v=>v.geometry?.source_run_id===r.run_id).slice().reverse()
  return `<div class="geometry-entry">
    <div class="row wrap between"><span><b>${fromRD?count(r)+' 个代表构象':level(r.precision).title+'末帧'}</b>
      <small>来源 ${esc(r.run_id)}</small></span>
      ${btn('geometryOpen',fromRD?'选代表构象出图':'用末帧出图','cube','outline',`data-i="${i}" aria-haspopup="dialog"`)}</div>
    ${history.length?`<details><summary>本次运行已保存的构型图 · ${history.length}</summary>
      ${history.map(item=>{
        const saved=savedGeometry(p,item.run_id)
        return saved?btn('viewRunFigure',`<span>${esc(saved.g.label)} · ${renderers[item.renderer]}
          <small>${time(item.recorded_at)} · 出图 ${item.run_id}</small></span>`,'eye','',
          `data-i="${saved.first}" aria-pressed="${saved.pictures.includes(p.figures[current])}"`):'<small>图件与来源不符，请检查项目原件。</small>'
      }).join('')}</details>`:''}
  </div>`
}
const quantity=(n,format)=>`<span title="原始值 ${esc(n)}">${esc(format(n))}</span>`
function metrics(g,format) {
  const rd=g.source===rdkit
  return `<dl class="geometry-metrics">
    <div><dt>${rd?'MMFF94s 势能':'末态总能'}</dt><dd>${quantity(g.energy,format)} ${rd?'kcal/mol':'Eₕ'}</dd></div>
    <div><dt>${rd?'相对本轮最低':'最大原子力'}</dt><dd>${rd?quantity(g.relative_kcal_mol,format)+' kcal/mol':quantity(g.max_force_eh_bohr,format)+' Eₕ/bohr'}</dd></div>
  </dl>`
}
function provenance(g) {
  return `<strong>${esc(g.label)}</strong>
    <small>原运行 ${esc(g.source_run_id)} · ${time(g.recorded_at)}</small>
    <small>${esc(g.method)} · ${esc(g.basis)} · ${g.atom_count} 原子 · 电荷 ${g.charge} · 多重度 ${g.multiplicity}</small>`
}
export function geometryCaption(saved,figure,download,format) {
  const {g,files,pictures,entry}=saved
  const byName=k=>files.find(f=>name(f)===k)
  return `<section class="geometry-saved" data-geometry="${entry.run_id}">
    <div class="row wrap between"><strong>${g.source===rdkit?'相对本轮最低 '+quantity(g.relative_kcal_mol,format)+' kcal/mol':'末态总能 '+quantity(g.energy,format)+' Eₕ'}</strong>
      <span class="badge">${renderers[entry.renderer]} · ${time(entry.recorded_at)}</span></div>
    <small>来源 ${esc(g.source_run_id)} · ${esc(g.method)} · <span class="geometry-count">${g.atom_count} 原子</span></small>
    <div class="row wrap geometry-links">${['geometry.xyz','view.tcl','measurements.csv','evidence.json'].map(k=>download(byName(k),labels[k],'text')).join('')}</div>
    <details><summary>复核能量与出图来源 · ${entry.run_id}</summary>
      ${provenance(g)}${metrics(g,format)}
      ${saved.origin?`<small>起点 · ${esc(saved.origin)}</small>`:''}
      ${entry.analysis!==figure.analysis?`<p>${esc(entry.analysis)}</p>`:''}
      <div class="row wrap geometry-links">${pictures.map(f=>download(f,labels[name(f)],'text')).join('')}</div>
      <small>请将 geometry.xyz 与 view.tcl 放在同一个新目录，保持原名。未叠加电子密度或轨道网格。</small>
      <small>XYZ SHA-256　${g.xyz_sha256}</small>${warnings(entry.warnings)}
    </details>
  </section>`
}

function form(p,r,caps) {
  const rd=r.engine===rdkit
  return `<div id="geometry-work" class="stack">
    <div><h3>${esc(p.systems[0].name)} · ${rd?'RDKit 代表构象':level(r.precision).title+'末帧'}</h3>
      <small>来源 ${r.run_id} · ${time(r.recorded_at)} · ${esc(r.method)}</small>
      ${rd?'':`<small>起点 · ${esc(origin(p,r))}。本次采用第 ${r.steps} 步的收敛末帧。</small>`}
      ${r.status==='partial'?warnings(['此次筛查只得到部分结果。仅列出通过核验的代表，其他构象可能未收敛。']):''}
    </div>
    <div class="geometry-options">
      ${rd?`<label>本轮代表构象<select id="geometry-rank" autocomplete="off">
        <option value="">请选择代表序号</option>
        ${Array.from({length:count(r)},(_,i)=>option(i+1,`代表 #${i+1} / ${count(r)}`)).join('')}
      </select></label>`:''}
      <label>出图方式<select id="geometry-renderer" autocomplete="off">
        ${Object.entries(renderers).map(([k,v])=>option(k,v+(k==='local'?' · 无需外部程序':caps?.[k]?.available?' · 已配置':' · 本机不可用'),'local')).join('')}
      </select></label>
      ${btn('geometryPreview','核对构型并预览','eye','outline',rd?'disabled':'')}
    </div>
    <small>仅核对所选运行的这一帧，不使用输入初猜、电子密度或轨道网格。预览不会启动渲染器。</small>
    <div id="geometry-error" tabindex="-1" role="alert"></div>
    <div id="geometry-body"></div>
  </div>`
}

function previewHTML(v,r,format) {
  const g=v.geometry,external=v.renderer!=='local',renderer=renderers[v.renderer]
  const unavailable=v.ready?'':`<div class="geometry-off stack">
    ${warnings([v.detail||renderer+' 未就绪，请检查配置。'])}
    ${external?btn('geometryLocal','改用内置出图并重新预览','eye','outline'):''}
  </div>`
  return `${unavailable}<div class="batch-work">
    <div class="batch-view">${sceneHTML()}
      <small>可旋转、标号和测距。连线按距离示意，不能判断键级。保存的图采用独立视角。</small>
    </div>
    <div class="stack">
      <div>${provenance(g)}
        ${r.engine===rdkit?`<small>本轮 ${count(r)} 个代表 · RDKit 构象 ID ${g.rdkit_id}</small>`:''}</div>
      ${metrics(g,format)}
      <small>${esc(caution(r))}</small>
      <details><summary>核对单帧 XYZ 与原始数值</summary>
        <p>${r.engine===rdkit?'势能 '+esc(g.energy)+' kcal/mol · 相对势能 '+esc(g.relative_kcal_mol)+' kcal/mol':
          '总能 '+esc(g.energy)+' Eₕ · 最大原子力 '+esc(g.max_force_eh_bohr)+' Eₕ/bohr'}</p>
        <textarea aria-label="选中构型的 XYZ 坐标，单位 Å" readonly rows="5">${esc(v.xyz)}</textarea>
        <small>XYZ SHA-256　${g.xyz_sha256}</small></details>
      ${v.warnings.length?`<details><summary>本次提示与限制（${v.warnings.length}）</summary>${warnings(v.warnings)}</details>`:''}
      ${!v.ready?'':
        `<div class="geometry-save stack">${external?`<small>${esc(v.detail)}</small>`:''}
          <small>单独保存图片、几何测量 CSV、XYZ、VMD 脚本与来源记录，随后可在项目 ZIP 中复核。</small>
          ${external?`<label class="check row"><input type="checkbox" id="geometry-consent" autocomplete="off">
            我同意本次在本机调用 ${renderer}，仅渲染以上构型，不传入任何网格。</label>`:''}
          ${btn('geometryRun',external?'调用 '+renderer+' 出图一次':'保存构型图和文件',external?'play':'check','primary',external?'disabled':'')}
        </div>`}
    </div>
  </div>`
}
export function checkGeometryJob(item,p,first) {
  if(!item||item.project_id!==p.id||typeof item.id!=='string'||!/^[0-9a-f]{32}$/.test(item.id)||
    !id(item.geometry_id)||p.results.some(r=>r.run_id===item.geometry_id)||
    p.geometry_views?.some(v=>v.run_id===item.geometry_id)||
    (first&&(first.id!==item.id||first.geometry_id!==item.geometry_id))||
    !['queued','running','success','failed'].includes(item.status))
    throw Error('出图任务与当前项目不符，请重新打开历史项目核对。')
}
export function completedGeometry(p,original,v,runId) {
  if(p?.id!==original.id||p.selected_plan_id!==original.selected_plan_id)
    throw Error('项目或方案已变化。请重新打开历史项目。')
  const saved=savedGeometry(p,runId)
  if(!saved||saved.entry.renderer!==v.renderer||
    Object.keys(v.geometry).some(k=>saved.g[k]!==v.geometry[k]))
    throw Error('未能核对本次出图与预览的对应关系。请重新打开项目检查保存记录。')
  return saved
}

export function geometryController({state,dialog,busy,api,endpoint,load,toast,format}) {
  let active=null
  const current=c=>c&&active===c&&state.project===c.project&&state.step===3&&c.host.isConnected
  function clear(c) {
    clearTimeout(c.timer)
    c.scene?.destroy()
    c.scene=null
    c.ticket=null
    c.revision++
    $('#geometry-body',c.host).replaceChildren()
    $('#geometry-error',c.host).textContent=''
    c.host.closest('dialog')?.classList.remove('wide')
  }
  function destroy() {
    if(active) clear(active)
    active=null
  }
  const request=c=>geometryRequest(c.project,c.r,c.r.engine===rdkit?Number($('#geometry-rank').value):null,$('#geometry-renderer').value)
  function fail(c,message) {
    if(!current(c)) return
    clear(c)
    $('#geometry-error').textContent=message
  }
  function focus(c) {
    if(!current(c)) return
    const target=c.ticket?$('#geometry-body [data-act=geometryLocal]')||$('#geometry-body canvas'):$('#geometry-error')
    target.focus({preventScroll:true})
    target.scrollIntoView({block:c.ticket?.v.ready&&matchMedia('(max-width:920px)').matches?'start':'nearest'})
  }
  function open(trigger) {
    const p=state.project,r=p?.results[Number(trigger.dataset.i)]
    if(state.step!==3||!canDrawGeometry(p,r)) throw Error('未能定位所选运行，请重新打开项目核对。')
    dialog('从计算结果出图',form(p,r,state.boot.capabilities),'structure-modal batch-modal geometry-modal')
    const c=active={project:p,r,trigger,host:$('#geometry-work'),revision:0}
    const rank=$('#geometry-rank'),renderer=$('#geometry-renderer')
    const invalidate=()=>{
      clear(c)
      $('[data-act=geometryPreview]').disabled=Boolean(rank&&!rank.value)
    }
    for(const el of [rank,renderer].filter(Boolean)) {
      el.oninput=invalidate
      el.onchange=invalidate
    }
    const first=rank||renderer
    first.focus({preventScroll:true})
  }
  function expired(c) {
    fail(c,'预览已过期。请重新核对本次构型。')
    focus(c)
  }
  async function preview() {
    const c=active
    if(!current(c)) return
    clear(c)
    const body=request(c),rev=c.revision,start=Date.now()
    await busy('正在复核本次计算的单帧坐标…',async()=>{
      try {
        const v=await api(endpoint('/geometry/preview'),body)
        const frame=await checkedFrame(c.project,c.r,body,v)
        if(!current(c)||rev!==c.revision) return
        if(JSON.stringify(body)!==JSON.stringify(request(c))) return fail(c,'选择已变化，请重新预览。')
        const until=start+1000*v.expires_in
        if(Date.now()>=until) return expired(c)
        c.host.closest('dialog').classList.add('wide')
        $('#geometry-body').innerHTML=previewHTML(v,c.r,format)
        c.scene=new Scene($('#geometry-body .scene'))
        const label=c.r.engine===rdkit?'代表 #'+v.geometry.rank:level(c.r.precision).title
        c.scene.set(frame,`<h2>${esc(label)}</h2><small>${v.geometry.atom_count} 原子</small>`,legend(frame.atoms),'')
        const consent=$('#geometry-consent')
        if(consent) consent.onchange=()=>{$('[data-act=geometryRun]').disabled=!consent.checked}
        c.ticket={v,body,until}
        c.timer=setTimeout(()=>expired(c),until-Date.now())
      } catch(e) {
        if(rev===c.revision) fail(c,e.message)
      }
    })
    if(current(c)&&(c.revision===rev||$('#geometry-error').textContent)) focus(c)
  }
  function localPreview() {
    const c=active
    if(!current(c)||!c.ticket||c.ticket.v.ready||c.ticket.body.renderer==='local') return
    $('#geometry-renderer').value='local'
    return preview()
  }
  async function run() {
    const c=active
    if(!current(c)||!c.ticket?.v.ready) return
    const {v,body,until}=c.ticket
    if(Date.now()>=until) return expired(c)
    if(body.renderer!=='local'&&!$('#geometry-consent')?.checked) return
    if(c.r.engine===rdkit&&!$('#geometry-rank').value||JSON.stringify(request(c))!==JSON.stringify(body)) {
      fail(c,'来源构型或出图方式已变化，请重新预览。')
      return focus(c)
    }
    clearTimeout(c.timer)
    c.ticket=null
    const rev=c.revision
    await busy('正在保存本次构型图…',async()=>{
      try {
        const first=await api(endpoint('/geometry/run'),{...body,preview_id:v.preview_id,consent:true})
        const start=Date.now()
        let item=first
        while(current(c)&&rev===c.revision) {
          checkGeometryJob(item,c.project,first)
          if(item.status==='failed') throw Error(item.message||'本次出图失败。')
          if(item.status==='success') break
          toast(`${renderers[body.renderer]} · ${item.message||'处理中'}（${Math.round((Date.now()-start)/1000)} 秒）`,false,true)
          await new Promise(resolve=>setTimeout(resolve,750))
          if(!current(c)||rev!==c.revision) return
          item=await api('/api/jobs/'+first.id)
        }
        if(!current(c)||rev!==c.revision) return
        const p=await api(endpoint())
        if(!current(c)||rev!==c.revision) return
        const saved=completedGeometry(p,c.project,v,first.geometry_id)
        load(p,3,false,true,saved.first)
        toast('已保存 '+saved.g.label+'。可下载本次出图对应的结构和脚本。')
      } catch(e) {
        if(rev===c.revision) fail(c,e.message+' 如任务状态不明，请先在历史项目中核对，再重新预览。')
      }
    })
    if(current(c)) focus(c)
    else if(state.step===3) $('.results .pane')?.scrollIntoView({block:'start'})
  }
  return {actions:{geometryOpen:open,geometryPreview:preview,geometryLocal:localPreview,geometryRun:run},destroy,get trigger(){return active?.trigger}}
}
