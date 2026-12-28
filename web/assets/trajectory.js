import { sdfOrder, projectSdf, sdfPositions } from './sdf-origin.js'
import { $, btn, esc, option } from './ui.js'
import { Scene, sceneHTML } from './scene.js'

export const measures={
  distance:{name:'距离',unit:'Å'},
  angle:{name:'夹角',unit:'°'},
  dihedral:{name:'有符号二面角',unit:'°'}
}
export const kindOf=atoms=>['distance','angle','dihedral'][atoms.length-2]
export const atomLabel=(atoms,structure)=>atoms.map(n=>structure.atoms[n-1].element+n).join('–')
const limit=6
const allowed=s=>s&&!s.periodic&&!s.cell?.length&&!s.pbc?.some(Boolean)&&!['bulk','macromolecule','surface'].includes(s.role)
export function trajectorySystems(p) {
  const plan=p.plans.find(x=>x.id===p.selected_plan_id)
  if(!plan||['macro-shape','macro-ensemble','xtb-alpb'].includes(plan.id)) return []
  return p.structures.filter(st=>{
    const s=p.systems.find(t=>t.id===st.id)
    return allowed(st)&&allowed(s)&&['smiles','xyz','pdb'].includes(s.format)&&
      (!plan.system_ids||plan.system_ids.includes(s.id))&&st.atoms?.length>=2&&st.atoms.length<=20000
  })
}
export function matchingExample(p,boot) {
  const example=boot.examples?.find(x=>x.name==='二甘醇二甲醚与锂离子')?.systems?.[0]
  const s=p.systems[0]
  return Boolean(boot.xtb_batch_example&&example&&p.systems.length===1&&s.format==='xyz'&&
    s.charge===example.charge&&s.multiplicity===example.multiplicity&&s.text.trim()===example.text.trim())
}
export function trajectoryExample(p,boot) {
  const li=boot.xtb_trajectory_example
  if(p.selected_plan_id==='xtb-gfn2'&&matchingExample(p,boot)&&li?.system_id==='s1'&&
    li.text===boot.xtb_batch_example&&p.systems[0].id===li.system_id) return li
  const sample=boot.trajectory_example
  if(sample?.text&&boot.examples?.[0]?.systems?.[0]?.text&&
    p.systems.find(s=>s.id===sample.system_id)?.text===boot.examples[0].systems[0].text) return sample
}
export function trajectoryEntry(p,boot) {
  const structures=trajectorySystems(p),example=trajectoryExample(p,boot)
  if(!structures.length) return '<p class="dim">请先准备与方案匹配的非周期普通分子或聚合物结构，至少需要两个原子。</p>'
  const li=example&&example===boot.xtb_trajectory_example
  const demo=example&&structures.some(st=>st.id===example.system_id)
  return `<p>统计构型变化和逐原子波动。选好文件后，可按原子编号追踪距离、夹角和有符号二面角。导入后还可按距离统计近邻，无需预填测量项。</p>
    <label>对应非周期体系<select id="trajectory-system">${structures.map(st=>option(st.id,st.name+' · '+st.atoms.length+' 个原子')).join('')}</select></label>
    <small>仅非生物体系。请先展开周期边界，核对每帧的元素和原子顺序。普通 XYZ（Å），2–2000 帧、累计不超过 25 万个原子位置，最多 16 MiB。</small>
    <div class="row end">${btn('trajectory','导入多帧 XYZ','upload','outline')}</div>
    ${demo?`<div id="trajectory-demo" class="demo" ${structures[0].id===example.system_id?'':'hidden'}>
      <strong>${li?'锂配位 · 三帧手工初猜':'水二聚体 · 多帧示例'}</strong>
      <p>${esc(example.description)}</p>
      ${li?'<small>示例会预填三项距离，确认前可逐项移除。</small>':example.measurements?.length?'<small>在确认窗点「填入示例测量」，可同时查看三类读数。</small>':''}
      <div class="row between wrap">${btn('trajectoryFile','下载 XYZ','download','text')}${btn('trajectoryDemo','用示例统计','layers','text')}</div>
    </div>`:''}`
}

export function selectionError(atoms,count,rows=[]) {
  if(!Array.isArray(atoms)||atoms.length<2||atoms.length>4) return '每项需要 2–4 个编号。'
  if(atoms.some(n=>!Number.isInteger(n)||n<1||n>count)) return `请用 1 到 ${count} 的整数编号。`
  if(new Set(atoms).size!==atoms.length) return '同一项不能重复选择同一原子。'
  const same=ids=>rows.some(row=>row.atoms.length===ids.length&&row.atoms.every((id,i)=>id===ids[i]))
  if(same(atoms)||same(atoms.slice().reverse())) return '这组原子已添加，完全反序也算同一项。'
  if(rows.length>=limit) return `一次最多 ${limit} 项，请先移除一项。`
  return ''
}
export function measurementList(rows,st) {
  if(!Array.isArray(rows)||rows.length>limit) throw Error('一次最多添加 6 项测量。')
  const out=[]
  for(const row of rows) {
    const problem=selectionError(row?.atoms,st.atoms.length,out)
    if(problem) throw Error(problem)
    out.push({atoms:[...row.atoms]})
  }
  return out
}
export function parseSelection(value) {
  const v=value.trim()
  if(!v) return []
  if(!/^\d+(?:(?:\s*[,，、]\s*|\s+)\d+)*$/.test(v)) return null
  return v.split(/[\s,，、]+/).map(Number)
}
function title(ids,st) {
  const {name,unit}=measures[kindOf(ids)]
  return `<b>${esc(atomLabel(ids,st))}</b> <span>${name} · ${unit}</span>`
}
function confirmation(st,filename,example,group) {
  return `<div class="stack" id="trajectory-confirm">
    <div class="trajectory-origin">
      <strong>${esc(st.name)} · ${st.atoms.length} 个原子</strong>
      ${group?sdfOrder(group.frames.map(f=>f.position)):`<small>${example?'手工构建示例':'本机文件'}　${esc(filename)}</small>`}
    </div>
    <p>默认统计相对首帧的 RMSD、回转半径 Rg 和逐原子 RMSF。${group?'原子编号取项目首帧，按选取顺序统计全部构型。帧号不表示时间，统计不能推断平衡布居。':example?'示例仅演示几何变化。':'请确认坐标用 Å，已展开周期边界，各帧原子顺序与参考结构一致。'}</p>
    <section class="trajectory-options">
      <div class="row between wrap"><strong>原子测量 <span class="optional">可选</span></strong><span id="trajectory-count" class="badge neutral">0 / ${limit}</span></div>
      <div class="row between wrap">
        ${btn('trajectoryPick','选择原子','ruler','outline','aria-expanded="false" aria-controls="trajectory-picker"')}
        ${example?.measurements?.length?btn('trajectoryPreset','填入示例测量','layers','text'):''}
      </div>
      <div id="trajectory-picker" hidden>
        <div class="trajectory-pick">${sceneHTML()}</div>
        <div class="trajectory-entry">
          <label for="trajectory-atoms">依次选点或输入编号</label>
          <small id="trajectory-hint">从 1 起，用空格分隔。2 个点测距离，3 个测夹角，4 个测有符号二面角。</small>
          <div class="row"><input id="trajectory-atoms" maxlength="48" autocomplete="off" spellcheck="false" placeholder="如 1 4" aria-describedby="trajectory-hint trajectory-note">
          ${btn('trajectoryReset','清空','','text')}</div>
          <div id="trajectory-note" role="status"></div>
          ${btn('trajectoryAdd','添加此项','plus','outline','disabled')}
        </div>
      </div>
      <div id="trajectory-list" aria-live="polite"></div>
    </section>
    <small>仅在本机统计结构，不运行模拟。原始 XYZ 与结果保存在当前项目，随 ZIP 一同导出。</small>
    <div class="row end">${btn('close','取消','','outline')}${btn('confirm','导入并统计','check','primary')}</div>
  </div>`
}

export function trajectoryImporter({state,dialog,busy,load,api,endpoint,pickFile,readFile}) {
  let draft,scene,generation=0
  function destroy() {
    generation++
    scene?.destroy()
    scene=draft=null
  }
  const picker=()=>$('#trajectory-picker')
  const input=()=>$('#trajectory-atoms')
  const button=act=>$('[data-act='+act+']',$('#trajectory-confirm'))
  function update() {
    const {st,rows}=draft,field=input(),ids=parseSelection(field.value)
    const any=Boolean(field.value.trim())
    const error=ids===null?'请用空格或逗号分隔正整数。':
      ids.length===1&&ids[0]>=1&&ids[0]<=st.atoms.length?'':selectionError(ids,st.atoms.length,rows)
    const ready=!error&&ids.length>=2
    const note=$('#trajectory-note')
    field.setAttribute('aria-invalid',String(any&&Boolean(error)))
    if(!any) note.textContent=rows.length>=limit?'已满 6 项。':'再次点选可取消。画布仅示意参考结构。'
    else if(error) note.textContent=error
    else if(!ready) note.textContent=atomLabel(ids,st)+' · 请再选一个原子。'
    else {
      const hint=ids.length===3?'第二个原子是顶点。':ids.length===4?'正轴从第二个原子指向第三个。':''
      note.innerHTML=title(ids,st)+`<small>${hint}请添加此项或清空输入。</small>`
    }
    if(scene) scene.highlight(error?[]:ids.map(i=>i-1))
    button('trajectoryAdd').disabled=!ready
    button('trajectoryReset').disabled=!any
    button('confirm').disabled=any
    const preset=button('trajectoryPreset')
    if(preset) preset.disabled=Boolean(any||rows.length)
  }
  function refresh() {
    const {rows,st}=draft
    $('#trajectory-count').textContent=rows.length+' / '+limit
    $('#trajectory-list').innerHTML=rows.map(({atoms},i)=>`<div class="row between">
      <div>${title(atoms,st)}</div>
      ${btn('trajectoryRemove','移除','close','text',`data-i="${i}" aria-label="移除 ${esc(atomLabel(atoms,st))}"`)}
    </div>`).join('')
    button('confirm').textContent=rows.length?`导入并测量 ${rows.length} 项`:'导入并统计'
    update()
  }
  function pick() {
    const {st}=draft
    const opening=picker().hidden
    if(!opening&&input().value.trim()) {
      input().focus()
      throw Error('请先添加此项或清空输入。')
    }
    picker().hidden=!opening
    button('trajectoryPick').setAttribute('aria-expanded',String(opening))
    if(opening&&!scene) {
      scene=new Scene($('.scene',picker()),n=>{
        const current=parseSelection(input().value)
        if(!current||current.some(id=>id<1||id>st.atoms.length)) return input().focus()
        if(current.includes(n)) current.splice(current.indexOf(n),1)
        else if(current.length<4) current.push(n)
        else {$('#trajectory-note').textContent='最多选四个原子，请先添加或取消一个点。';return}
        input().value=current.join(' ')
        update()
      })
      scene.set(st,'<b>参考结构</b>','','')
      scene.labels=st.atoms.length<=24
      input().oninput=update
      input().onkeydown=e=>{
        if(e.key==='Enter'&&!e.isComposing) {e.preventDefault();button('trajectoryAdd').click()}
      }
    }
    if(opening) {
      update()
      picker().scrollIntoView({block:'nearest'})
      input().focus({preventScroll:true})
    }
  }
  function add() {
    draft.rows=measurementList([...draft.rows,{atoms:parseSelection(input().value)}],draft.st)
    input().value=''
    refresh()
    input().focus()
  }
  function remove(b) {
    const i=Number(b.dataset.i)
    draft.rows.splice(i,1)
    refresh()
    const remaining=$('#trajectory-list').querySelectorAll('button')
    const target=remaining[Math.min(i,remaining.length-1)]||button('trajectoryPick')
    target.focus()
  }
  function begin(example) {
    const ticket=++generation
    const p=state.project,system=$('#trajectory-system')
    const sid=system.value,plan=p.selected_plan_id
    const st=trajectorySystems(p).find(x=>x.id===sid)
    if(!st||example&&(trajectoryExample(p,state.boot)!==example||example.system_id!==sid)) throw Error('请重新选择轨迹对应的非周期体系。')
    function ask(filename,text) {
      if(ticket!==generation||state.project!==p||state.step!==2||!system.isConnected||system.value!==sid||p.selected_plan_id!==plan||system.closest('[hidden]')) return
      dialog('导入多帧 XYZ',confirmation(st,filename,example),'trajectory-modal')
      draft={p,plan,st,system,text,example,rows:[]}
      if(example&&example===state.boot.xtb_trajectory_example&&example.measurements?.length) {
        draft.rows=measurementList(example.measurements,st)
        refresh()
      }
    }
    if(example) ask(example.name,example.text)
    else pickFile('.xyz,.txt',async file=>ask(file.name,await readFile(file,16*1024**2)))
  }
  function fromSdf() {
    const p=state.project,group=projectSdf(p)
    const system=$('#trajectory-system'),st=trajectorySystems(p).find(x=>x.id==='s1')
    if(!group||!st||state.step!==2||system?.value!=='s1'||st.atoms.length!==group.atom_count||
       !p.updated_at) throw Error('无法核对 SDF 构型组与当前体系，请重新打开项目。')
    dialog('统计项目 SDF 构型组',confirmation(st,'',null,group),'trajectory-modal')
    draft={p,plan:p.selected_plan_id,system,st,group,stamp:p.updated_at,rows:[]}
  }
  function submit() {
    const {p,plan,st,system,text,rows}=draft
    if(state.project!==p||state.step!==2||p.selected_plan_id!==plan||!system.isConnected||system.value!==st.id)
      throw Error('当前体系或方案已改变，请重新导入。')
    if(input().value.trim()) throw Error('请先添加此项或清空输入。')
    if(draft.group) {
      const {group,stamp}=draft
      if(projectSdf(p)!==group||stamp!==p.updated_at) throw Error('项目已变化，请重新核对构型组。')
      const body={system_id:st.id,plan_id:plan,group_sha256:group.group_sha256,updated_at:stamp,
        confirmed:true,measurements:measurementList(rows,st)}
      return busy('正在本机重验 SDF 构型组并统计…',async()=>{
        const next=await api(endpoint('/trajectory/sdf'),body)
        const added=next?.results?.filter(r=>!p.results.some(old=>old.run_id===r.run_id))
        if(state.project!==p||state.step!==2||p.selected_plan_id!==plan||draft?.group!==group||
          next?.id!==p.id||next.selected_plan_id!==plan||next.sdf_group?.group_sha256!==body.group_sha256||
          added?.length!==1||!sdfPositions(next,added[0])||
          JSON.stringify(measurementList(added[0].measurements??[],st))!==JSON.stringify(body.measurements)) {
          throw Error('返回的构型组统计无法关联本次选取，请重新打开项目核对。')
        }
        load(next,3,false,true)
      })
    }
    const body={system_id:st.id,text,plan_id:plan}
    if(rows.length) body.measurements=measurementList(rows,st)
    return busy('正在本机统计几何序列…',async()=>load(await api(endpoint('/trajectory'),body),3,false,true))
  }
  return {destroy,submit,actions:{
    sdfTrajectory:fromSdf,trajectory:()=>begin(),trajectoryDemo:()=>begin(trajectoryExample(state.project,state.boot)),trajectoryPick:pick,
    trajectoryAdd:add,trajectoryRemove:remove,trajectoryReset:()=>{input().value='';update();input().focus()},
    trajectoryPreset:()=>{
      if(!draft.rows.length&&!input().value.trim()) {
        draft.rows=measurementList(draft.example.measurements,draft.st)
        refresh()
        button('confirm').focus()
      }
    }
  }}
}
