import { $, btn, esc, option, warnings } from './ui.js'
import { draftXYZ, Scene, sceneHTML } from './scene.js'
import { digest } from './precision.js'
import { currentRelease } from './releases.js'
import { projectSdf, sdfOrder, sdfReceipt } from './sdf-origin.js'

const planHint='GFN2-xTB 气相固定几何单点能'
const changed='构型组与本次文件、原条号或坐标不符，请重新预览。'
const same=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i])
const matched=(a,b,keys)=>keys.every(k=>a[k]===b[k])
const usable=(v,n)=>Number.isInteger(n)&&v.records?.[n-1]?.valid===true&&v.records[n-1].atom_count>=2
const signed=n=>n>0?'+'+n:String(n)
const validOrder=(v,ids)=>v?.kind==='sdf'&&Array.isArray(ids)&&ids.length>=2&&ids.length<=100&&
  new Set(ids).size===ids.length&&ids.every(n=>usable(v,n))

// The group receipt is a data download. Exclude anything other than the
// versioned public fields, including local tickets and CTAB attributes.
const keys=(v,names)=>Boolean(v&&typeof v==='object'&&same(Object.keys(v).sort(),names.split(' ').sort()))
const canonical=value=>JSON.stringify(value,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?
  Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v)
async function graphBonds(g) {
  const graph=g.graph
  if(!keys(g,'kind file_sha256 file_bytes record_count rdkit_version method software version source units frame_count atom_count bond_count fragment_count formula formal_charge graph graph_sha256 xyz_sha256 frames warnings')||
    !keys(graph,'atoms bonds stereo_format chiral_flag')||!['','V2000','V3000'].includes(graph.stereo_format)||
    ![0,1].includes(graph.chiral_flag)||!Array.isArray(graph.atoms)||!Array.isArray(graph.bonds)||
    graph.atoms.length!==g.atom_count||graph.bonds.length!==g.bond_count||
    graph.atoms.some(a=>!keys(a,'element formal_charge valence parity')||
      !Number.isInteger(a.formal_charge)||Math.abs(a.formal_charge)>15||![0,1,2].includes(a.parity)||
      !Number.isInteger(a.valence)||a.valence< -1||a.valence>14)||
    graph.atoms.reduce((s,a)=>s+a.formal_charge,0)!==g.formal_charge||
    graph.bonds.some(b=>!keys(b,'a b order wedge')||![b.a,b.b].every(n=>Number.isInteger(n)&&n>=1&&n<=g.atom_count)||
      b.a===b.b||![1,2,3,4,9].includes(b.order)||![-1,0,1].includes(b.wedge))||
    new Set(graph.bonds.map(({a,b})=>Math.min(a,b)+'-'+Math.max(a,b))).size!==g.bond_count||
    await digest(canonical(graph))!==g.graph_sha256) return
  return graph.bonds.map(b=>[b.a,b.b,b.order])
}

// Independently check the byte-level linkage to the original preview, each
// position (including skipped records) and the actual concatenated download.
// The indexed bond graph comparison is performed on the local service.
export async function checkSdfGroup(data,v,ids) {
  const g=data?.receipt
  if(!validOrder(v,ids)||!keys(data,'group_id expires_in frames receipt')||!sdfReceipt(g)||g.version!==currentRelease||g.frame_count!==ids.length||
    !matched(v,g,['kind','file_sha256','file_bytes','record_count','rdkit_version'])||
    typeof data.group_id!=='string'||!/^[\w-]{32}$/.test(data.group_id)||data.expires_in!==600||
    !Array.isArray(data.frames)||data.frames.length!==ids.length) return
  const bonds=await graphBonds(g)
  if(!bonds) return
  const order=g.graph.atoms.map(a=>a.element)
  const geometries=[]
  for(const [i,position] of ids.entries()) {
    const row=v.records[position-1],f=data.frames[i],info=g.frames[i]
    if(!keys(f,'frame position xyz')||!keys(info,'frame position record_sha256 version xyz_sha256')||info.position!==position||f?.position!==position||f.frame!==i+1||
       !matched(row,info,['version','position','record_sha256','xyz_sha256'])||
       !matched(g,row,['formula','formal_charge','atom_count','bond_count','fragment_count'])||
       typeof f.xyz!=='string'||f.xyz.length>262144||!f.xyz.endsWith('\n')||/[^\x20-\x7e\n]/.test(f.xyz)||
       !f.xyz.startsWith(row.atom_count+'\nMolWeave XYZ (Angstrom)\n')||await digest(f.xyz)!==row.xyz_sha256) return
    const geom=draftXYZ(f.xyz,false)
    if(geom?.atoms.length!==g.atom_count||geom.atoms.filter(a=>a.element==='H').length!==row.hydrogen_count) return
    const elements=geom.atoms.map(a=>a.element)
    if(!same(elements,order)) return
    geom.bonds=bonds
    geometries.push(geom)
  }
  const text=data.frames.map(f=>f.xyz).join('')
  if(text.length>16*1024**2||await digest(text)!==g.xyz_sha256) return
  return {data,geometries,text}
}

export function sdfProjectFields(fields) {
  const name=fields.name.trim(),direction=fields.direction.trim()
  if(!name||name.length>128||!direction||direction.length>1200||
    !/^[+-]?\d{1,3}$/.test(fields.charge)||!/^[1-9]\d{0,2}$/.test(fields.multiplicity)) return
  return {name,direction,charge:Number(fields.charge),multiplicity:Number(fields.multiplicity)}
}

export function createdFromSdf(p,group,fields) {
  const g=projectSdf(p)
  if(!g) return false
  const receipt={...g}
  delete receipt.group_sha256
  return Boolean(p.id&&p.name===fields.name&&p.direction===fields.direction&&!p.selected_plan_id&&
    p.systems[0].text===group.data.frames[0].xyz&&p.systems[0].charge===fields.charge&&
    p.systems[0].multiplicity===fields.multiplicity&&Array.isArray(p.plans)&&p.results?.length===0&&
    canonical(receipt)===canonical(group.data.receipt))
}

export const exampleHint=()=>`<details class="sdf-example"><summary>试用乙醇三构型示例</summary>
  <small>预览后点「选多构型」，按原条号 3、1、2 依次选入。示例为中性单重态（0、1）。可用「${planHint}」作方向，再测量二面角 1 2 3 9。</small>
  <div class="row wrap">${btn('sdfTry','直接预览示例','eye','outline')}
    ${btn('sdfExample','下载乙醇 SDF','download','text')}</div></details>`

function markLabel(n,ids) {
  const index=ids.indexOf(n)
  return btn('sdfMark',index<0?'选入':'帧 '+(index+1),'','outline',
    `data-i="${n}" aria-pressed="${index>=0}" aria-label="${index<0?'选入':'移出帧 '+(index+1)+'，'}原第 ${n} 条"`)
}
export function sdfRow(row,ids) {
  if(!ids) return ''
  if(row.atom_count<2) return '<small>不足两个原子</small>'
  return markLabel(row.position,ids)
}
export function groupControls(c) {
  if(c.view.kind!=='sdf'||c.view.records.filter(r=>r.valid&&r.atom_count>=2).length<2) return ''
  const ids=c.order
  const mode=btn('sdfMode',ids?'返回单条':'选多构型',ids?'back':'layers','text',`aria-pressed="${Boolean(ids)}"`)
  if(!ids) return `<div class="row wrap between sdf-start"><small>同一分子的多种构型可按顺序组成多帧 XYZ。</small>${mode}</div>`
  const index=c.orderIndex
  return `<div class="sdf-pick">
    <div class="row wrap between"><strong role="status">按选入顺序 · 已选 ${ids.length} 帧</strong>${mode}</div>
    ${ids.length?`<div class="row wrap sdf-arrange">
      <select id="sdf-order" aria-label="选择要调整的帧">${ids.map((n,i)=>option(i,`帧 ${i+1} · 原条 ${n}`,index)).join('')}</select>
      ${btn('sdfEarlier','前移','','text',index===0?'disabled':'')}
      ${btn('sdfLater','后移','','text',index===ids.length-1?'disabled':'')}
      ${btn('sdfDrop','移出','','text danger')}
    </div>`:''}
    <div class="row between wrap"><small>${ids.length?'原条号　'+ids.join(' → '):'选 2–100 条。须同原子编号、同键图，可跨页选择。'}</small>
      ${btn('sdfCheck','核对构型组','check','primary',ids.length<2?'disabled':'')}</div>
    <div id="sdf-issue" role="status" tabindex="-1"></div>
  </div>`
}

function setupHTML(edited,example) {
  return `<div id="sdf-setup" hidden>
    <h3>另建项目 · 首帧作参考</h3>
    <small>只保存本组 XYZ、条号和核对信息。原 SDF、属性、文件名不存入项目。当前输入及文献不会带入。${edited?'当前有未保存编辑，建好后可保留当前页面。':''}</small>
    <label>项目名称<input id="sdf-name" maxlength="128" required autocomplete="off" placeholder="如 乙醇构型对照"></label>
    <label>研究方向<textarea id="sdf-direction" rows="2" maxlength="1200" required placeholder="如 ${planHint}"></textarea></label>
    ${btn('sdfDirection','填入 GFN2-xTB 单点方向','plus','text')}
    ${example?`<small>仅此乙醇示例可填总电荷 0、自旋多重度 1。测量时可选原子 1 2 3 9。</small>`:''}
    <div class="line">
      <label>总电荷<input id="sdf-charge" type="number" min="-999" max="999" required autocomplete="off"></label>
      <label>自旋多重度<input id="sdf-multiplicity" type="number" min="1" max="999" required autocomplete="off"></label>
    </div>
    <label class="check"><input type="checkbox" autocomplete="off" id="sdf-confirm" disabled>
      已核对各帧为同一非周期、非生物体系。等价原子编号、立体化学、氢完整性及电子态一致。</label>
    <small id="sdf-note" role="status">请填写四项信息后核对。保存时不运行计算。</small>
    <div class="row wrap end">${btn('sdfCancel','取消建项','','outline')}${btn('sdfCreate','保存并生成方案','next','primary','disabled')}</div>
  </div>`
}

function groupHTML(g,edited,example) {
  return `<div class="row between wrap">
      ${btn('sdfBack','调整选取','back','text')}
      <h3 tabindex="-1" id="molfile-heading">${esc(g.formula)} · ${g.frame_count} 帧</h3>
    </div>
    <div class="mf-detail sdf-detail">
      <div>
        <div class="row sdf-nav">
          ${btn('sdfPrev','上一帧','back','text')}
          <select id="sdf-frame" aria-label="按帧查看原始构型">${g.frames.map(f=>option(f.frame,`帧 ${f.frame} · 原条 ${f.position}`,1)).join('')}</select>
          ${btn('sdfNext','下一帧','next','text')}
        </div>
        ${sceneHTML()}
        <small id="sdf-current" role="status"></small>
      </div>
      <div class="stack">
        <div><strong>原序与键表已对照</strong>
          <small>每帧 ${g.atom_count} 个原子 · ${g.bond_count} 个键 · ${g.fragment_count} 个片段。形式电荷合计 ${signed(g.formal_charge)}，仅作参考。</small></div>
        ${sdfOrder(g.frames.map(f=>f.position))}
        ${new Set(g.frames.map(f=>f.xyz_sha256)).size<g.frame_count?'<small class="sdf-alert">部分原条的 XYZ 完全相同，已保留重复帧，请核对。</small>':''}
        <small>按选取顺序排列，不能推断时间或平衡布居。XYZ 不带键级和立体标志，请对照原件核实等价原子。</small>
        <details><summary>本帧 XYZ 坐标（Å）</summary><textarea readonly id="sdf-xyz" aria-label="本帧 XYZ 坐标" wrap="off" rows="6" class="structure"></textarea></details>
        <details><summary>检查范围与来源</summary>
          ${warnings(g.warnings)}
          <small>原子顺序、形式电荷与键表按原编号核对。未重新嵌入、优化或增删氢。</small>
          <dl>${[['原文件',g.file_sha256],['键图',g.graph_sha256],['多帧 XYZ',g.xyz_sha256]].map(([k,v])=>`<dt>${k} SHA-256</dt><dd>${v}</dd>`).join('')}</dl>
        </details>
        <div class="row wrap mf-downloads">${btn('sdfXYZ','多帧 XYZ','download','text')}${btn('sdfReceipt','核对单 JSON','download','text')}</div>
        <div id="sdf-launch">
          <small>用首帧（原第 ${g.frames[0].position} 条）另建项目。选定方案后，可用整组做几何测量，符合条件时可另选帧比较单点能。</small>
          ${btn('sdfSetup','另建构型组项目','next','primary')}
        </div>
        ${setupHTML(edited,example)}
      </div>
    </div>`
}

// Only standardized per-record faults are shown. Other server errors, paths
// and browser exceptions must never be echoed into this pre-project UI.
export function groupIssue(error,ids) {
  const row=error.httpStatus===422&&/^原第 (\d{1,3}) 条：/.exec(error.message)
  const n=row&&Number(row[1])
  if(!ids.includes(n)) return {text:'这组构型无法通过核对。请检查记录是否完整、原子编号和键表是否一致。'}
  const issue=/^(原子数|显式键数|手性标记或立体信息格式|原子 \d{1,3}(?:–\d{1,3})? 的(?:元素或编号|形式电荷|价态标记|立体标记|连接关系或原子编号|键级或键型|配位键方向|楔形键标记或方向))与首帧/.exec(error.message.slice(row[0].length))
  const detail=issue?issue[1]+'与首帧（原第 '+ids[0]+' 条）不同':'未通过同一构型组检查'
  return {n,text:`原第 ${n} 条 · ${detail}。可查看该条或移出后重新核对。`}
}

export function sdfController({active,live,ready,controls,clearView,list,focus,reset,readMolfile,api,
  busy,downloadPath,openProject,hasChanges,pageSize}) {
  const button=(c,k)=>$('[data-act=sdf'+k+']',c.box)
  const frozen=c=>!c||!ready(c)||c.saving
  const listed=c=>!frozen(c)&&!c.group&&!c.selected&&c.view.kind==='sdf'
  function refresh(c,key,n) {
    const panel=$('#sdf-controls',c.box)
    panel.innerHTML=groupControls(c)
    const picker=$('#sdf-order',panel)
    if(picker) picker.onchange=()=>{
      if(!listed(c)||!picker.isConnected) return
      c.orderIndex=picker.selectedIndex
      button(c,'Earlier').disabled=!c.orderIndex
      button(c,'Later').disabled=c.orderIndex===c.order.length-1
    }
    if(key==='Mark') {
      const target=$('[data-act=sdfMark][data-i="'+n+'"]',c.box)
      if(target) target.focus({preventScroll:true})
    } else if(key) {
      const target=button(c,key)
      const next=target&&!target.disabled?target:picker||button(c,'Mode')
      next.focus()
    }
  }
  function updateRows(c,key,n) {
    $('.sdf-mismatch',c.box)?.classList.remove('sdf-mismatch')
    for(const b of c.box.querySelectorAll('[data-act=sdfMark]')) {
      b.outerHTML=markLabel(Number(b.dataset.i),c.order)
    }
    refresh(c,key,n)
  }
  function toggle(c) {
    if(!listed(c)) return
    c.order=c.order?null:[]
    c.orderIndex=0
    list(c,c.page)
    button(c,'Mode')?.focus()
  }
  function mark(c,b) {
    if(!listed(c)||!c.order||!c.box.contains(b)) return
    const n=Number(b.dataset.i)
    if(!usable(c.view,n)||Math.floor((n-1)/pageSize)!==c.page) return
    const i=c.order.indexOf(n)
    if(i>=0) c.order.splice(i,1)
    else c.order.push(n)
    c.orderIndex=Math.max(0,Math.min(i<0?c.order.length-1:i,c.order.length-1))
    updateRows(c,'Mark',n)
  }
  function move(c,delta) {
    if(!listed(c)||!c.order?.length) return
    const i=c.orderIndex,j=i+delta,ids=c.order
    if(!ids[i]||!ids[j]) return
    const [id]=ids.splice(i,1)
    if(delta) ids.splice(j,0,id)
    c.orderIndex=Math.max(0,Math.min(j,ids.length-1))
    updateRows(c,delta<0?'Earlier':delta?'Later':'Drop')
  }
  function stop(c) {
    c.pending.abort()
    controls(c)
    c.checking=false
    c.status.textContent='已取消核对，保留原选取。'
    list(c,c.page)
    button(c,'Check')?.focus()
  }
  async function check(c) {
    if(!listed(c)||!validOrder(c.view,c.order)) return
    const op=new AbortController(),view=c.view,ids=c.order.slice(),file=c.file
    clearView(c)
    controls(c,op)
    c.checking=true
    c.status.textContent='正在本机按编号核对元素、形式电荷与键表…'
    c.stop.focus()
    const current=()=>{
      if(c!==active()||op!==c.pending) return false
      if(live(c)&&c.file===file&&c.kind.value==='sdf'&&c.view===view&&Date.now()<c.until&&same(ids,c.order)) return true
      reset(c,'预览已过期或文件已变化，请重新预览。')
      return false
    }
    try {
      const raw=await readMolfile(file,'sdf')
      if(!current()) return
      if(raw.file_sha256!==view.file_sha256) return reset(c,changed)
      const body={kind:'sdf',preview_id:view.preview_id,file_sha256:raw.file_sha256,
        data_base64:raw.data_base64,positions:ids}
      const reply=await api('/api/molfile/group',body,false,op.signal)
      if(!current()) return
      const group=await checkSdfGroup(reply,view,ids)
      if(!current()) return
      if(!group) return reset(c,changed)
      c.checking=false
      controls(c)
      c.status.textContent=''
      show(c,group)
    } catch(e) {
      if(!current()) return
      if(e.httpStatus===409) return reset(c,'文件预览已变化、过期或正忙，请重新预览。')
      c.checking=false
      controls(c)
      c.status.textContent=''
      const {n,text}=groupIssue(e,ids)
      if(n) c.orderIndex=ids.indexOf(n)
      list(c,n?Math.floor((n-1)/pageSize):c.page)
      const issue=$('#sdf-issue',c.box)
      issue.textContent=e.httpStatus===422?text:'本机核对未完成，请检查文件和工作台后重试。'
      issue.focus()
      if(n) $('[data-act=sdfMark][data-i="'+n+'"]',c.box)?.closest('li').classList.add('sdf-mismatch')
    }
  }

  function frame(c,n) {
    if(frozen(c)||!c.group||!Number.isInteger(n)) return
    const {geometries,data}=c.group,f=data.frames[n-1]
    if(!f) return
    const scene=c.scene
    const keep=c.frame?{rx:scene.rx,ry:scene.ry,rz:scene.rz,tx:scene.tx,ty:scene.ty,zoom:scene.zoom,
      labels:scene.labels,measuring:scene.measuring,pair:scene.pair.slice()}:{labels:data.receipt.atom_count<=18}
    c.frame=n
    $('#sdf-frame',c.box).value=String(n)
    $('#sdf-xyz',c.box).value=f.xyz
    $('#sdf-current',c.box).textContent=`帧 ${n} / ${data.frames.length} · SDF 原第 ${f.position} 条 · ${data.receipt.frames[n-1].version}。连线按文件键表，仅示意连接。`
    scene.set(geometries[n-1],'','','')
    Object.assign(scene,keep)
    scene.hint()
    button(c,'Prev').disabled=n===1
    button(c,'Next').disabled=n===data.frames.length
  }
  function show(c,group) {
    c.group=group
    c.frame=0
    c.note.hidden=true
    c.modal.classList.add('mf-inspect')
    c.box.innerHTML=groupHTML(group.data.receipt,hasChanges(),c.example)
    c.scene=new Scene($('.scene',c.box))
    const picker=$('#sdf-frame',c.box)
    picker.onchange=()=>frame(c,Number(picker.value))
    picker.onkeydown=e=>{
      if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key)||e.altKey||e.ctrlKey||e.metaKey) return
      e.preventDefault()
      frame(c,({ArrowLeft:c.frame-1,ArrowRight:c.frame+1,Home:1,End:group.data.frames.length})[e.key])
    }
    frame(c,1)
    $('#sdf-setup',c.box).oninput=e=>validate(c,e.target)
    focus(c)
  }
  function save(c,summary) {
    if(frozen(c)||!c.group) return
    const {text,data}=c.group
    const blob=new Blob([summary?JSON.stringify(data.receipt,null,2)+'\n':text],
      {type:summary?'application/json':'text/plain;charset=utf-8'})
    const url=URL.createObjectURL(blob)
    downloadPath(url,'MolWeave-sdf-group.'+(summary?'json':'xyz'))
    setTimeout(()=>URL.revokeObjectURL(url),30000)
  }
  function setup(c,open) {
    if(frozen(c)||!c.group) return
    $('#sdf-launch',c.box).hidden=open
    $('#sdf-setup',c.box).hidden=!open
    validate(c)
    if(open) $('#sdf-name',c.box).focus()
    else button(c,'Setup').focus()
  }
  const read=c=>sdfProjectFields(Object.fromEntries(['name','direction','charge','multiplicity'].map(k=>[k,$('#sdf-'+k,c.box).value])))
  function validate(c,el) {
    if(frozen(c)||!c.group) return
    const values=read(c),ok=$('#sdf-confirm',c.box)
    if(!values||el!==ok) ok.checked=false
    ok.disabled=!values
    c.consent=ok.checked?JSON.stringify(values):null
    button(c,'Create').disabled=!c.consent
    button(c,'Direction').hidden=Boolean($('#sdf-direction',c.box).value)
    const difference=values&&values.charge!==c.group.data.receipt.formal_charge
    const note=$('#sdf-note',c.box)
    note.classList.toggle('sdf-alert',Boolean(difference))
    note.textContent=!values?'请填写名称、方向与整数电荷和多重度。':(difference?'所填电荷与形式电荷合计不同，请复核。':'')+'独立保存，不运行计算。'
  }
  function create(c) {
    if(frozen(c)||!c.group||$('#sdf-setup',c.box).hidden) return
    const fields=read(c),group=c.group,ids=c.order.slice()
    const valid=()=>live(c)&&c.group===group&&Date.now()<c.until&&c.kind.value==='sdf'&&same(ids,c.order)&&
      $('#sdf-confirm',c.box).checked&&c.consent===JSON.stringify(fields)&&c.consent===JSON.stringify(read(c))
    if(!fields||!valid()) return validate(c)
    c.saving=true
    return busy('正在重验构型组并保存独立项目…',async()=>{
      const {receipt,group_id}=group.data
      let posted=false
      try {
        const raw=await readMolfile(c.file,'sdf')
        if(active()!==c) return
        if(!valid()||raw.file_sha256!==receipt.file_sha256) return reset(c,changed)
        posted=true
        const next=await api('/api/molfile/project',{kind:'sdf',group_id,file_sha256:receipt.file_sha256,
          xyz_sha256:receipt.xyz_sha256,positions:ids,data_base64:raw.data_base64,...fields,confirmed:true})
        if(active()!==c) return
        if(!valid()||next?.id===c.project?.id||!createdFromSdf(next,group,fields)) return reset(c,'返回的项目与预览无法核对，请先检查历史项目，勿重复保存。')
        c.consent=null
        openProject(next)
      } catch(e) {
        if(active()!==c) return
        c.saving=false
        if(!posted||e.httpStatus===409) return reset(c,'预览已过期或文件已变化，请重新预览。')
        if(e.httpStatus!==422) return reset(c,'无法确认保存结果，请先检查历史项目，勿重复保存。')
        validate(c)
        const note=$('#sdf-note',c.box)
        if(note) {
          note.classList.add('sdf-alert')
          note.textContent='请核对方向、结构完整性及电荷与自旋多重度是否符合电子数。修改后重新确认。'
        }
      } finally {
        c.saving=false
        if(active()===c&&c.view&&Date.now()>=c.until) reset(c,'预览已过期，请重新预览。')
      }
    })
  }
  return {refresh,stop,actions:{
    sdfExample:()=>downloadPath('/api/sdf-example','MolWeave-ethanol.sdf'),
    sdfMode:()=>toggle(active()),sdfMark:b=>mark(active(),b),sdfCheck:()=>check(active()),
    sdfEarlier:()=>move(active(),-1),sdfLater:()=>move(active(),1),sdfDrop:()=>move(active(),0),
    sdfPrev:()=>frame(active(),active()?.frame-1),sdfNext:()=>frame(active(),active()?.frame+1),
    sdfBack:()=>{const c=active();if(!frozen(c)&&c.group) list(c,c.page)},
    sdfXYZ:()=>save(active(),false),sdfReceipt:()=>save(active(),true),
    sdfSetup:()=>setup(active(),true),sdfCancel:()=>setup(active(),false),
    sdfDirection:()=>{
      const c=active()
      if(frozen(c)||!c.group) return
      const area=$('#sdf-direction',c.box)
      if(!area.value) area.value=planHint
      validate(c)
      area.focus()
    },
    sdfCreate:()=>create(active())
  }}
}
