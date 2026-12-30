// The worksheet stays read-only. A separate permit is needed for a local trial.
import {pairChoice,pairRecords,trialActions} from './metal-pair.js'
import {$,$$,btn,esc,option,warnings} from './ui.js'
import {Scene,sceneHTML} from './scene.js'
import {digest,sha} from './precision.js'

const transition='Sc Ti V Cr Mn Fe Co Ni Cu Zn'.split(' ')
const metalPlan=id=>id==='metal-dft'||id==='metal-casscf'
const filename='MolWeave-metal-spin.zip'
const ticket=id=>typeof id==='string'&&/^[A-Za-z0-9_-]{32}$/.test(id)
const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const notes=a=>Array.isArray(a)&&a.every(t=>typeof t==='string'&&t.length<=1024)
const signed=n=>n>0?'+'+n:String(n)
const name=a=>a.element+a.index
const atom=(s,n)=>s.atoms[n-1]
const center=s=>atom(s,s.metal_index)
const short=x=>String(+x.toFixed(5))
const check=(ok,message='返回内容与当前原件或选项不一致。请重新打开准备单核对。')=>{
  if(!ok) throw Error(message)
}

export function metalEntry(p,plan) {
  if(!metalPlan(plan?.id)) return ''
  const valid=p.systems?.length===1&&p.systems[0].format==='xyz'
  const trial=valid&&plan.id==='metal-dft',selected=trial&&p.selected_plan_id===plan.id
  return `<div class="ms-entry row wrap">
    ${valid?btn('metalOpen','配位与自旋准备单','cube','outline','aria-haspopup="dialog"'):''}
    ${selected?btn('metalHistory','两态计算记录','','outline','aria-haspopup="dialog"'):''}
    <span>${trial?(selected?'先核对配位与电子数。仅六水合铁(II) 可在准备单中另行授权 PySCF 试算，记录可离线重核。':
      '单中心 Sc–Zn 可先做准备单。若要试算六水合铁(II) 两态，请先选定此 DFT 方案。'):
      valid?'单中心 Sc–Zn · 在同一几何下选供体、量夹角、核对两种总自旋。仅准备，不生成计算输入或能量。':
      '配位与自旋准备单需一个气相单中心 XYZ。可从「体系与机理 → 示例库 → 六水合铁(II)」练习。'}</span></div>`
}

// Bind the inspect response to the open project and every preview to that
// inspection. Atom numbers are 1-based throughout, including canvas picks.
export async function validateMetalSource(p,s) {
  const model=p.structures?.[0],sys=p.systems?.[0]
  check(p.systems?.length===1&&p.structures?.length===1&&model?.format==='xyz'&&sys?.format==='xyz'&&
    model.id===sys.id&&model.original===sys.text&&typeof sys.text==='string'&&
    s?.source_sha256===await digest(sys.text)&&sha(s.xyz_sha256)&&s.xyz_sha256===await digest(model.xyz)&&typeof s.example==='boolean'&&
    s.formula===model.formula&&typeof s.formula==='string'&&s.formula.length>0&&
    integer(s.atom_count,3,128)&&model.atoms.length===s.atom_count&&s.atoms?.length===s.atom_count&&
    s.charge===sys.charge&&s.charge===model.charge&&integer(s.charge,-6,6)&&
    s.multiplicity===model.multiplicity&&s.multiplicity===sys.multiplicity&&
    integer(s.electrons,1,10000)&&integer(s.metal_index,1,s.atom_count)&&notes(s.warnings))
  const m=center(s)
  check(transition.includes(m?.element)&&s.atoms.filter(a=>transition.includes(a?.element)).length===1)
  s.atoms.forEach((a,i)=>{
    check(a?.index===i+1&&/^[A-Z][a-z]?$/.test(a.element)&&
      ['element','x','y','z'].every(k=>a[k]===model.atoms[i][k])&&[a.x,a.y,a.z,a.distance].every(Number.isFinite)&&
      a.eligible===(a!==m&&a.element!=='H'&&a.distance>=1.3&&a.distance<=3.5)&&(a===m?a.distance===0:a.distance>0)&&
      Math.abs(Math.hypot(a.x-m.x,a.y-m.y,a.z-m.z)-a.distance)<1e-8)
  })
  return s
}

export function metalRequest(q,s,selection) {
  const {center,donors,oxidation,closed_shell_ligands:closed,multiplicities:states}=selection
  check(center===s.metal_index,'请先选择金属中心，按原始 XYZ 编号核对。')
  check(Array.isArray(donors)&&integer(donors.length,2,8)&&new Set(donors).size===donors.length&&
    donors.every(i=>integer(i,1,s.atom_count)&&atom(s,i).eligible),'请手选 2–8 个不同的候选供体。')
  check(integer(oxidation,0,7),'请给出中心的形式氧化数。它与全分子的总电荷是两个量。')
  check(typeof closed==='boolean','请明确是否假设配体闭壳层。')
  check(Array.isArray(states)&&states.length===2&&states.every(m=>integer(m,1,11))&&states[0]!==states[1],
    '请分别选择两种不同的总自旋多重度 M。')
  return {...q,source_sha256:s.source_sha256,center,donors:[...donors],oxidation,closed_shell_ligands:closed,multiplicities:[...states]}
}

export function validateMetalPreview(s,q,v) {
  const t=v?.structure,a=v?.selection,n=q.donors.length
  check(ticket(v?.preview_id)&&integer(v.expires_in,1,600)&&notes(v.warnings)&&
    ['source_sha256','xyz_sha256','formula','atom_count','charge','multiplicity','electrons','metal_index','example']
      .every(k=>t?.[k]===s[k])&&same(t.warnings,s.warnings)&&t.atoms?.length===s.atoms.length&&
    t.atoms.every((r,i)=>['index','element','x','y','z','distance','eligible'].every(k=>r[k]===s.atoms[i][k]))&&
    a?.center===q.center&&a.oxidation===q.oxidation&&a.closed_shell_ligands===q.closed_shell_ligands&&
    same(a.donors,q.donors)&&same(a.multiplicities,q.multiplicities)&&
    v.ligand_charge===s.charge-q.oxidation&&(a.closed_shell_ligands?integer(v.d_electrons,0,10):v.d_electrons===null)&&
    v.states?.length===2&&v.distances?.length===n&&v.angles?.length===n*(n-1)/2)
  if(a.closed_shell_ligands) check(v.d_electrons===transition.indexOf(center(s).element)+3-a.oxidation)
  v.states.forEach(({multiplicity:m,spin,n_alpha:na,n_beta:nb,s2},i)=>{
    check(m===q.multiplicities[i]&&spin===(m-1)/2&&s2===spin*(spin+1)&&
      integer(na,0,s.electrons)&&integer(nb,0,s.electrons)&&na+nb===s.electrons&&na-nb===m-1)
  })
  v.distances.forEach((r,i)=>{
    const p=atom(s,q.donors[i])
    check(r.index===p.index&&r.element===p.element&&r.distance===p.distance)
  })
  const seen=new Set()
  for(const {a,b,degrees} of v.angles) {
    const key=[Math.min(a,b),Math.max(a,b)].join('/')
    check(a!==b&&q.donors.includes(a)&&q.donors.includes(b)&&!seen.has(key)&&Number.isFinite(degrees)&&degrees>=0&&degrees<=180)
    // Cross-check the displayed angle using the normalized dot product.
    // Compare cosines instead of taking acos at a collinear pair.
    const u=atom(s,a),w=atom(s,b),m=center(s)
    const dot=['x','y','z'].reduce((sum,k)=>sum+(u[k]-m[k])*(w[k]-m[k]),0)
    check(Math.abs(dot/(u.distance*w.distance)-Math.cos(degrees*Math.PI/180))<1e-9)
    seen.add(key)
  }
  return v
}

const act=(suffix,text,css='outline',attrs='',glyph='')=>btn('metal'+suffix,text,glyph,css,attrs)
const choice=(id,title,options)=>`<label>${title}<select id="ms-${id}">${option('','请选择','')}${options.map(([k,v])=>option(k,v)).join('')}</select></label>`
const levels=Array.from({length:11},(_,i)=>[i+1,['1 · 单重态','2 · 双重态','3 · 三重态','4 · 四重态','5 · 五重态'][i]||String(i+1)])
const atomKey=a=>`<strong>${name(a)}</strong><small>${short(a.distance)} Å</small>`

function model(s) {
  return `<div class="ms-overview row wrap">
    <strong>${esc(s.formula)} · ${s.atom_count} 原子</strong>
    <span>总电荷 ${signed(s.charge)} · ${s.electrons} 电子 · 原填 M ${s.multiplicity??'未知'}</span>
    <span class="badge neutral">气相 · 固定结构</span></div>
    <div class="ms-columns">
      <section class="ms-left">
        ${sceneHTML()}
        <div id="ms-reading" role="status"></div>
        ${act('Panel','回到选择与读数','text ms-jump')}
        <details id="ms-origin"><summary>原子编号、坐标与指纹 · Å</summary>
          <p>按 XYZ 原序从 1 编号，不计文件头。点原子号在图中定位。r 为到 ${name(center(s))} 的三维距离。</p>
          <div class="ms-scroll" tabindex="0" role="region" aria-label="原始坐标和中心距离"><table>
            <thead><tr><th>原子</th><th>r</th><th>x</th><th>y</th><th>z</th></tr></thead>
            <tbody>${s.atoms.map(a=>`<tr data-ms-row="${a.index}"><td>${act('Locate',name(a),'text',`data-index="${a.index}"`)}</td>
              <td>${a.distance}</td><td>${a.x}</td><td>${a.y}</td><td>${a.z}</td></tr>`).join('')}</tbody>
          </table></div>
          <p>原件 SHA-256 <code>${s.source_sha256}</code></p>
          <p>规范 XYZ SHA-256 <code>${s.xyz_sha256}</code></p>
          ${warnings(s.warnings)}
        </details>
      </section>
      <section id="ms-panel"></section>
    </div>`
}

function editor(s) {
  const candidates=s.atoms.filter(a=>a.eligible).sort((a,b)=>a.distance-b.distance||a.index-b.index)
  return `<div id="ms-form">
    ${s.example?`<div class="ms-demo"><strong>六水合铁(II) · Hexaaquairon(II)</strong>
      <small>机理谱原创 [Fe(H₂O)₆]²⁺ 教学坐标，未优化、非实测。练习可选 Fe1 和六个 O（2、5、8、11、14、17），氧化数 +2，假设水配体闭壳层，试 M = 1 和 5。</small></div>`:''}
    <div class="row wrap between">
      <h3>1　核对配位原子</h3>
      <label class="check"><input id="ms-center" type="checkbox">选择中心 ${name(center(s))}</label>
    </div>
    <p>按距离列出 1.30–3.50 Å 内的非氢候选。手选 2–8 个供体，距离不代表成键。</p>
    <div class="ms-picks" role="group" aria-label="候选供体">${candidates.map(a=>`<label>
      <input type="checkbox" data-ms-donor="${a.index}"><span>${atomKey(a)}</span></label>`).join('')}</div>
    <small id="ms-count" role="status"></small>
    <h3>2　指定两种总自旋</h3>
    <div class="ms-fields">
      ${choice('ox',name(center(s))+' 形式氧化数',Array.from({length:8},(_,i)=>[i,signed(i)]))}
      ${choice('shell','假设配体闭壳层？',[['yes','是 · 用离子计数'],['no','不作此假设']])}
      ${choice('first','候选 A · 多重度 M',levels)}
      ${choice('second','候选 B · 多重度 M',levels)}
    </div>
    <p>总电荷属于全分子，形式氧化数只描述中心。M = 2S + 1，按全体系选两种不同的 M。原填 M 仅供核对。</p>
    <div class="row wrap between">
      <span>本机重核原件，不改项目</span>
      ${act('Preview','预览准备单','primary',candidates.length<2?'disabled':'')}
    </div>
  </div>`
}

function summary(s,v,q,plan) {
  const a=v.selection
  return `<div id="ms-summary">
    <div class="row wrap between"><h3 tabindex="-1">两态同一几何</h3>${act('Edit','修改选择','text','','edit')}</div>
    <p>${name(center(s))} 形式氧化数 ${signed(a.oxidation)} · 配体形式电荷合计 ${signed(v.ligand_charge)}。
    ${a.closed_shell_ligands?`假设配体闭壳层，中心按简化离子模型计 <b>d<sup>${v.d_electrons}</sup></b>。局部计数不能确定分子总自旋。`:'未假设配体闭壳层，不提供离子模型 d 计数。'}</p>
    <table id="ms-states">
      <thead><tr><th>候选</th><th>M</th><th>S</th><th>Nα</th><th>Nβ</th><th>S(S+1)</th></tr></thead>
      <tbody>${v.states.map((r,i)=>`<tr><th scope="row">${'AB'[i]}</th><td>${r.multiplicity}</td><td>${r.spin}</td>
        <td>${r.n_alpha}</td><td>${r.n_beta}</td><td>${r.s2}</td></tr>`).join('')}</tbody>
    </table>
    <small>Nα + Nβ = ${s.electrons}，Nα − Nβ = M − 1。S(S+1) 为目标值（单位 ℏ²），未求波函数或能量。</small>
    ${pairChoice(q,center(s).element,plan)}
    <h3>供体距离 · ${name(center(s))} 为中心</h3>
    <div class="ms-picks" aria-label="选择夹角的第一端" role="group">
      ${v.distances.map(r=>act('First',atomKey(r),'',`data-index="${r.index}" aria-pressed="false"`)).join('')}
    </div>
    <div id="ms-angles"></div>
    ${act('Scene','查看图中标记','text ms-jump')}
    <small>先选上方供体，再选夹角另一端。图中虚线表示距离，不判键。按钮为近似值，图下可查三维原值。</small>
    <div class="ms-deliver">
      <label class="check"><input type="checkbox" id="ms-confirm">我确认可导出含坐标的 XYZ、结构图、距离与角度表、两态参数及来源校验。</label>
      ${act('Export','下载准备包 ZIP','primary','disabled','download')}
    </div>
    <small>仅准备垂直自旋比较。未生成计算输入，不判定配位构型、基态或稳定性。</small>
    <details><summary>核对条件和读法</summary><p>垂直比较须保持几何、方法、基组和环境一致。规划中的多参考或其他高级方法仍需单独验证。实算后还要核对收敛、占据与自旋污染。</p>${warnings(v.warnings)}</details>
  </div>`
}

function angleOptions(c,index) {
  const label=name(atom(c.s,index))+'–'+name(center(c.s))
  const neighbors=c.view.angles.filter(r=>r.a===index||r.b===index)
  return `<h3>${label}–另一供体 · °</h3>
    <div class="ms-picks" role="group" aria-label="选择夹角的另一端">
      ${neighbors.map(r=>{
        const other=index===r.a?r.b:r.a
        return act('Second',`<strong>${name(atom(c.s,other))}</strong><small>${short(r.degrees)}°</small>`,
          '',`data-index="${other}" aria-pressed="false"`)
      }).join('')}
    </div>`
}

const focus=node=>{
  node.focus({preventScroll:true})
  node.scrollIntoView({block:'nearest'})
}
const waitText={trial:'正在核对水配体、原件和引擎，尚未启动计算…',run:'正在提交，关闭窗口不会取消已启动的计算…',inspect:'正在核对原始 XYZ…',preview:'正在核对供体、距离和自旋…',export:'正在重读原件并生成准备包…'}

function highlight(c,indices,label,rays=false) {
  const m=c.s.metal_index
  c.rays=rays?indices.filter(n=>n!==m):[]
  c.scene.highlight(indices.map(i=>i-1))
  for(const row of $$('[data-ms-row]',c.root)) row.classList.toggle('ms-lit',indices.includes(+row.dataset.msRow))
  $('#ms-reading',c.root).textContent=label
}

function pickAngle(c,first,second) {
  const s=c.s,m=s.metal_index
  if(c.first!==first) {
    $('#ms-angles',c.root).innerHTML=angleOptions(c,first)
    c.first=first
  }
  const r=c.view.angles.find(({a,b})=>(a===first&&b===second)||(a===second&&b===first))
  const a=atom(s,first),b=r&&atom(s,second),metal=name(center(s))
  c.second=b?.index
  for(const el of $$('[data-act=metalFirst],[data-act=metalSecond]',c.root))
    el.setAttribute('aria-pressed',String(+el.dataset.index===(el.dataset.act==='metalFirst'?first:c.second)))
  highlight(c,b?[first,m,second]:[first,m],b?
    `${name(a)}–${metal}–${name(b)}　${r.degrees}° · ${a.distance} / ${b.distance} Å`:
    `${metal}–${name(a)}　${a.distance} Å · 再选一个供体查看夹角`,true)
}

function showPicks(c) {
  const {s,donors}=c,active=$('#ms-center',c.root).checked
  const ids=active?[s.metal_index,...donors]:donors
  const count=$$('[data-ms-donor]',c.root).length
  $('#ms-count',c.root).textContent=count<2?'范围内不足两个候选供体，请核对组成和 Å 单位。':
    `已选 ${donors.length} 个供体${donors.length?' · '+donors.map(n=>name(atom(s,n))).join(' → '):''}`
  highlight(c,ids,'点图选取或取消 · 拖动或按方向键旋转。虚线仅标识选中距离。',active)
}

function readForm(c) {
  const get=id=>$('#ms-'+id,c.root).value
  const number=id=>get(id)===''?null:Number(get(id))
  const picked=$$('[data-ms-donor]:checked',c.root)
  check(picked.length===c.donors.length&&picked.every(el=>c.donors.includes(+el.dataset.msDonor)))
  return metalRequest(c.q,c.s,{
    center:$('#ms-center',c.root).checked?c.s.metal_index:null,donors:c.donors,oxidation:number('ox'),
    closed_shell_ligands:get('shell')===''?null:get('shell')==='yes',multiplicities:[number('first'),number('second')]
  })
}

function mountModel(c,onPick) {
  c.work.innerHTML=model(c.s)
  const root=$('.scene',c.root)
  c.scene=new Scene(root,onPick)
  c.scene.set({atoms:c.s.atoms},'','','')
  c.scene.canvas.setAttribute('aria-label','原件空间图，可用方向键旋转、加减键缩放、0 复位。也可用下方表格核对原子。')
  c.scene.drawGuide=(ctx,points)=>{
    const p=points[c.s.metal_index-1]
    ctx.save()
    ctx.setLineDash([5,4])
    ctx.lineWidth=2
    ctx.strokeStyle='#009985'
    for(const n of c.rays) {
      const q=points[n-1]
      ctx.beginPath()
      ctx.moveTo(p.x,p.y)
      ctx.lineTo(q.x,q.y)
      ctx.stroke()
    }
    ctx.restore()
  }
  const panel=$('#ms-panel',c.root)
  panel.innerHTML=editor(c.s)+'<div id="ms-result"></div>'
  showPicks(c)
}

export function metalSpin({state,api,endpoint,dialog,downloadPath}) {
  let current
  const live=c=>c&&c===current&&c.root.isConnected&&state.project===c.p&&state.step===c.step&&
    c.p.updated_at===c.q.updated_at&&c.p.selected_plan_id===c.q.plan_id
  const records=pairRecords({state,api,dialog,endpoint,downloadPath})
  const trial=trialActions({api,live,ready,start,fail,readForm,records})
  const revoke=(c,id)=>{
    if(ticket(id)) api(c.url+'revoke',{preview_id:id}).catch(()=>{})
  }
  function drop(c) {
    trial.discard(c)
    clearTimeout(c.timer)
    revoke(c,c.view?.preview_id)
    c.op?.abort()
    c.op=c.view=c.body=c.first=c.second=null
  }
  function destroy() {
    records.destroy()
    if(current) {
      drop(current)
      current.scene?.destroy()
      current=null
    }
  }
  function note(c,message='',problem=false) {
    c.notice.textContent=message
    c.notice.classList.toggle('ms-error',problem)
    if(message) focus(c.notice)
  }
  function ready(c) {
    c.op=null
    c.work.inert=false
    c.work.setAttribute('aria-busy','false')
    c.stop.hidden=true
    note(c)
  }
  function start(c,kind) {
    const op=c.op=new AbortController()
    c.work.inert=true
    c.work.setAttribute('aria-busy','true')
    c.stop.hidden=false
    note(c,waitText[kind])
    return op
  }
  function edit(c,message='',problem=false) {
    drop(c)
    ready(c)
    if(!c.s) {
      c.work.innerHTML=act('Retry','重新读取原件')
    } else {
      $('#ms-result',c.root).replaceChildren()
      $('#ms-form',c.root).hidden=false
      showPicks(c)
    }
    note(c,message,problem)
    if(!message) focus($('#ms-center',c.root))
  }
  function fail(c,e) {
    if([403,409].includes(e.httpStatus)) {
      c.scene?.destroy()
      c.s=c.scene=null
    }
    edit(c,e.httpStatus===403?'本机授权已失效，请刷新工作台后重开项目。':
      e.httpStatus===409?'项目、原件或预览已变化，请重新核对。若原项目有更新，请从历史项目重开。':
      e.message||'核对失败，请检查选项并重试。',true)
  }
  function change(c,el) {
    if(!live(c)||c.op||!c.s) return
    if(c.view&&el.id.startsWith('mp-')) return trial.change(c,el)
    if(el.id==='ms-confirm'&&c.view&&!c.trial) {
      $('[data-act=metalExport]',c.root).disabled=!el.checked
      return
    }
    if(!el.closest('#ms-form')) return
    if(c.view) return edit(c,'选择已变化，请重新核对。',true)
    note(c)
    if(el.hasAttribute('data-ms-donor')) {
      const n=+el.dataset.msDonor
      if(el.checked&&c.donors.length===8) {
        el.checked=false
        return note(c,'最多选 8 个供体，请先取消其他选择。',true)
      }
      if(el.checked) c.donors.push(n)
      else c.donors=c.donors.filter(i=>i!==n)
    }
    showPicks(c)
  }
  function pick(c,index) {
    if(!live(c)||c.op||!c.s) return
    if(c.view&&c.donors.includes(index)) {
      if(c.first&&c.first!==index&&!c.second) return pickAngle(c,c.first,index)
      return pickAngle(c,index)
    }
    const el=index===c.s.metal_index?$('#ms-center',c.root):$(`[data-ms-donor="${index}"]`,c.root)
    if(!c.view&&el) return el.click()
    locate(c,index)
  }
  function locate(c,index) {
    const p=atom(c.s,index)
    if(!p) return
    if(c.view) {
      c.first=c.second=null
      for(const el of $$('[data-index][aria-pressed]',c.root)) el.setAttribute('aria-pressed','false')
      $('#ms-angles',c.root).replaceChildren()
    }
    highlight(c,[index],`${name(p)} · ${index===c.s.metal_index?'中心':('距中心 '+p.distance+' Å')} · 仅定位，未改选择`)
  }
  async function inspect(c) {
    const op=start(c,'inspect')
    try {
      const s=await api(c.url+'inspect',c.q,false,op.signal)
      await validateMetalSource(c.p,s)
      if(!live(c)||op!==c.op) return
      c.s=s
      c.donors=[]
      mountModel(c,n=>pick(c,n))
      ready(c)
      focus($('#ms-center',c.root))
    } catch(e) {if(live(c)&&op===c.op) fail(c,e)}
  }
  async function preview(c) {
    let q
    try {q=readForm(c)} catch(e) {return note(c,e.message,true)}
    const op=start(c,'preview'),issued=Date.now()
    let v
    try {
      // Receive and release a late permit even after cancellation.
      v=await api(c.url+'preview',q)
      if(!live(c)||op!==c.op) return revoke(c,v?.preview_id)
      validateMetalPreview(c.s,q,v)
      c.expires=issued+v.expires_in*1000
      check(c.expires>Date.now()&&JSON.stringify(q)===JSON.stringify(readForm(c)),'选项已改变或预览过期，请重新核对。')
      c.view=v
      c.body=q
      c.timer=setTimeout(()=>{
        if(live(c)&&c.view===v) edit(c,'准备单已过期，请重新预览。',true)
      },c.expires-Date.now())
      $('#ms-form',c.root).hidden=true
      $('#ms-result',c.root).innerHTML=summary(c.s,v,c.q,c.plan)+'<div id="mp-panel"></div>'
      pickAngle(c,...q.donors.slice(0,2))
      ready(c)
      focus($('#ms-summary h3',c.root))
    } catch(e) {
      if(c.view!==v) revoke(c,v?.preview_id)
      if(live(c)&&op===c.op) fail(c,e)
    }
  }
  async function download(c) {
    if(!$('#ms-confirm',c.root)?.checked) return
    const op=start(c,'export')
    try {
      const q=readForm(c)
      check(Date.now()<c.expires&&JSON.stringify(q)===JSON.stringify(c.body),'准备单已失效，请重新核对。')
      const body={...q,preview_id:c.view.preview_id,confirmed:true}
      const blob=await api(c.url+'export',body,{attachment:filename},op.signal)
      if(!live(c)||op!==c.op) return
      check(Date.now()<c.expires&&$('#ms-confirm',c.root).checked,'授权已失效，请重新核对。')
      const url=URL.createObjectURL(blob)
      downloadPath(url,filename)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      c.view=null
      edit(c,'准备包已下载。选择已保留，再次下载请重新预览。')
    } catch(e) {if(live(c)&&op===c.op) fail(c,e)}
  }
  function open(trigger) {
    const p=state.project
    if(current||!p?.plans?.some(x=>metalPlan(x.id))) return
    dialog('配位与自旋准备单',`<div id="ms-root">
      <div class="row wrap between"><span id="ms-note" role="status" tabindex="-1"></span>${act('Stop','取消等待','text','hidden')}</div>
      <div id="ms-work"></div></div>`,'ms-modal')
    const root=$('#ms-root')
    const plan=state.step===1?p.plans[state.focus]?.id:p.selected_plan_id
    const c=current={root,p,step:state.step,trigger,plan,q:{updated_at:p.updated_at,plan_id:p.selected_plan_id},
      url:endpoint('/metal-spin/'),notice:$('#ms-note',root),work:$('#ms-work',root),stop:$('[data-act=metalStop]',root)}
    root.oninput=e=>change(c,e.target)
    return inspect(c)
  }
  function action(button) {
    const {act:kind,index}=button.dataset
    if(kind==='metalOpen') return open(button)
    if(kind==='metalHistory') return records.open(button)
    if(records.trigger) return records.act(button)
    const c=current
    if(!live(c)||!c.root.contains(button)) return
    if(c.op) {
      if(kind==='metalStop') edit(c,'已取消等待，可重新核对。')
      return
    }
    if(kind==='metalRetry'&&!c.s) return inspect(c)
    if(kind==='metalPanel'&&c.trial) return focus($('#mp-panel h3',c.root))
    if(kind==='metalPanel') return focus(c.view?($('[data-act=metalSecond][aria-pressed=true]',c.root)||
      $('[data-act=metalFirst]',c.root)):$('#ms-center',c.root))
    if(kind==='metalScene') return focus(c.scene.canvas)
    if(kind==='metalLocate') {
      locate(c,Number(index))
      focus(c.scene.canvas)
    }
    if(kind==='metalPreview'&&!c.view) return preview(c)
    if(!c.view) return
    if(c.trial) {
      if(kind==='metalRunBack') return trial.back(c)
      if(kind==='metalRun') return trial.run(c)
      return
    }
    if(kind==='metalRunPreview') return trial.preview(c)
    if(kind==='metalEdit') return edit(c)
    if(kind==='metalExport') return download(c)
    if(kind==='metalFirst') return pickAngle(c,Number(index))
    if(kind==='metalSecond') return pickAngle(c,c.first,Number(index))
  }
  return {act:action,destroy,get trigger(){return current?.trigger||records.trigger}}
}
