import { $, $$, esc, icon, option, warnings } from './ui.js'
import { pathBudget, canPrepare } from './path-budget.js'
import { Scene, sceneHTML } from './scene.js'

const button=(id,text,glyph='',cls='outline',attrs='')=>
  `<button id="ps-${id}" type="button" class="${cls}" ${attrs}>${glyph?icon(glyph):''}${text}</button>`
const sideName={a:'起点 A',b:'终点 B'}
const atom=(v,i)=>v.a.atoms[i-1].element+i
const names=(v,ids)=>ids.map(n=>atom(v,n)).join('–')
const sourceName={xyz:'本机 XYZ',example:'甲酸 · 教学坐标',butane:'正丁烷 · 教学坐标',xtb:'精细 GFN2-xTB 松弛末态'}
const fmt=x=>x===0?'0':Math.abs(x)<1e-5?x.toExponential(3):x.toFixed(5)

export function start(xtb) {
  return `<div id="ps" class="stack">
    <section id="ps-start" class="stack">
      <h3 tabindex="-1">1　选择同一分子的两个构象</h3>
      <p>先核对原子对应，再逐帧检查扭转或直线插值。仅限有权使用的普通非生物气相分子，4–32 个原子（H、C、N、O、F）。几何检查不运行求解器，也不修改项目。核对端点后可查看各档帧数的计算预算。条件满足时可分别授权本机 GFN2-xTB 能量路径（NEB）、峰顶曲率、两侧松弛和末态频率。</p>
      ${xtb?`<div class="ps-band">已从双构型对照带入 A 和 B。重新读取两份精细松弛末态，热校正和能量不参与插值。</div>
        ${button('reload','重新核对两份末态','reset')}`:`
      <div class="ps-sides">
        <div class="ps-band ps-demo">
          <div><strong>反式 → 顺式甲酸</strong><small>5 个原子 · H5 绕 C1–O3 转动</small></div>
          ${button('example','试用甲酸示例','orbit')}
        </div>
        <div class="ps-band ps-demo">
          <div><strong>反式 → 旁式正丁烷</strong><small>14 个原子 · 绕 C2–C3 转动</small></div>
          ${button('butane','试用正丁烷','orbit')}
        </div>
      </div>
      <small>两例使用团队自建的精细 xTB 松弛坐标，供练习，未预置路径计算结果。</small>
      <div class="ps-sides">${Object.entries(sideName).map(([id,title])=>`<div id="ps-${id}" class="ps-source">
        <div class="row between wrap"><strong>${title}</strong>
          ${button('pick-'+id,'选择 XYZ','folder','text',`aria-label="为${title}选择 XYZ"`)}
          <input type="file" accept=".xyz,.txt" aria-label="${title}文件" hidden>
        </div>
        <div class="ps-file" hidden><span></span>${button('paste-'+id,'改用粘贴','','text',`aria-label="${title}改用粘贴"`)}</div>
        <textarea rows="5" placeholder="或粘贴单帧 XYZ" spellcheck="false" autocomplete="off" aria-label="粘贴${title}单帧 XYZ"></textarea>
      </div>`).join('')}</div>
      <small>单位 Å · UTF-8 · 每份最多 32 KiB。两端原子顺序、元素与键连必须一致。请先清除注释中的私人信息。选文件不覆盖粘贴稿，仅使用当前显示的来源。若在外部改过文件，请重新选择。</small>
      <div class="row wrap">${button('inspect','核对端点','next','primary')}${button('clear','清空输入','','text')}</div>`}
    </section>
    <section class="stack" id="ps-setup" hidden></section>
    <section class="stack" id="ps-review" hidden></section>
    <section class="stack" id="ps-neb" hidden></section>
    <div class="row wrap"><span id="ps-status" role="status" tabindex="-1"></span>${button('cancel','取消本次操作','','outline','hidden')}</div>
  </div>`
}

function coordinates(v) {
  return `<details><summary>原始坐标与规范坐标摘要 · Å</summary>
    ${['a','b'].map(k=>`<small>${sideName[k]} SHA-256　<code>${v[k].geometry_sha256}</code></small>`).join('')}
    ${v.kind==='xtb'?['a','b'].map(k=>`<small>${sideName[k]} · 归档末态 SHA-256　<code>${v.archive_sha256[k].geometry_sha256}</code></small>`).join(''):''}
    <small>本次来源摘要　<code>${v.source_digest}</code></small>
    <div class="ps-xyz">${v.a.atoms.map(({index:i})=>`<div>
      <button type="button" class="text" data-ps-atom="${i}">${atom(v,i)}</button>
      <div>${['a','b'].map(k=>{
        const a=v[k].atoms[i-1]
        return `<div>${k.toUpperCase()}　${a.x}　${a.y}　${a.z}</div>`
      }).join('')}</div>
    </div>`).join('')}</div>
  </details>`
}

export function setup(v) {
  const {raw_rmsd,aligned_rmsd,determinant}=v.alignment
  return `<div class="row wrap between"><h3 tabindex="-1">2　核对原子与路径设置</h3>
    ${button('back',v.kind==='xtb'?'返回来源':'重选端点','back','text')}</div>
    <div><strong>${sourceName[v.kind]} · ${esc(v.formula)} · ${v.atoms_count} 个原子</strong>
      <small>${v.kind==='example'||v.kind==='butane'?`团队自建${v.kind==='example'?'反式 / 顺式甲酸':'反式 / 旁式正丁烷'}的气相精细 GFN2-xTB 松弛末态，仅供练习。`:''}同号原子 RMSD　${fmt(raw_rmsd)} → ${fmt(aligned_rmsd)} Å。只平移和正旋转 B（行列式 ${fmt(determinant)}），不反射、不缩放。</small>
    </div>
    ${warnings([...v.blockers,...v.warnings])}
    <div class="ps-sides">${sceneHTML()}${sceneHTML()}</div>
    <div>
      <small>原取向 · 点图或编号核对两侧同号原子。拖动或按方向键旋转。连线仅提示共同近邻，不能证明键连。</small>
      <div class="chips" id="ps-ids">${v.a.atoms.map(({index:i})=>`<button type="button" data-ps-atom="${i}" aria-pressed="false">${atom(v,i)}</button>`).join('')}</div>
      <div id="ps-pick-note" role="status"></div>
    </div>
    ${coordinates(v)}
    ${v.blockers.length?'<p class="ps-risk">端点未通过。请检查两份原件和同元素编号，修正后再试。</p>':`
    <div class="ps-controls">
      <div class="ps-fields">
        <label>初值方式<select id="ps-method"><option value="linear">笛卡尔直线</option><option value="arc">绕单键转动 · 弧线</option></select></label>
        <label>含端点帧数<select id="ps-images">${[5,7,9].map(n=>option(n,n+' 帧',7)).join('')}</select></label>
        <label id="ps-turn">绕 j → k 的旋向<select id="ps-direction"><option value="positive">正向 · 右手</option><option value="negative">负向 · 反向</option></select></label>
      </div>
      <div class="ps-axis">
        <label>候选转轴与四编号<select id="ps-axis">
          <option value="">手选编号</option>
          ${v.axes.map((item,n)=>option(n,names(v,item.atoms))).join('')}
        </select></label>
        <div class="ps-four">${['i','j','k','l'].map((label,n)=>`<label>${label}<select aria-label="二面角第 ${n+1} 个原子 ${label}" data-ps-slot="${n}">
          <option value="">—</option>${v.a.atoms.map(a=>option(a.index,atom(v,a.index))).join('')}</select></label>`).join('')}</div>
      </div>
      <div class="row wrap">${button('pick','依次点选四个原子','ruler','text','aria-pressed="false"')}
        ${button('reset','清空编号','','text')}</div>
      <div id="ps-axis-note" role="status"></div>
    </div>
    <div id="ps-budget" class="ps-budget"></div>
    <div class="ps-ack">
      <label class="check"><input id="ps-map" type="checkbox">已核实 A、B 是同一分子的构象，同号原子一一对应，键连一致，已排查等价原子换序和镜像。</label>
      <label class="check"><input id="ps-state" type="checkbox">已核实两端均为气相中性（电荷 0，${v.electrons} 电子）、闭壳层单重态（多重度 1）。</label>
      <small>XYZ 不能证明电子态或已收敛。不确定时请停在这里核实。</small>
      ${button('preview','生成逐帧预览','next','primary','disabled')}
    </div>`}`
}

// Scene handles picking in 1-based file order. Its highlight array alone is zero-based.
export function model(node,v,key,pick) {
  for(const el of $$('.scene-view,.scene-tools,.scene-help',node)) el.hidden=true
  const scene=new Scene(node,pick)
  const data=key?{atoms:v[key].atoms}:{atoms:v.frames[0].atoms,anchors:[],frameBounds:v.frames.flatMap(f=>f.atoms)}
  scene.set({...data,bonds:v.bonds,separateLabels:true},key?sideName[key]:'','','')
  const label=key?sideName[key]+'原始结构':'逐帧结构'
  node.setAttribute('aria-label',label)
  scene.canvas.setAttribute('aria-label',label+'，方向键旋转，加减键缩放，0 复位')
  const restore=()=>{
    scene.labels=true
    scene.rx=.62
    scene.ry=.58
    scene.request()
  }
  restore()
  scene.canvas.addEventListener('keydown',e=>{if(e.key==='0') restore()})
  $('[data-act=reset]',node).addEventListener('click',restore)
  return scene
}

const angle=f=>f.dihedral_deg===null?'未定义':f.dihedral_deg.toFixed(2)+'°'
const pair=(v,p)=>p?names(v,[p.i,p.j])+' <span>'+fmt(p.distance)+' Å</span>':'无此对'
const label=(v,i)=>i===1?'A':i===v.images?'B':String(i)
const risk=f=>f.risks.length?'风险':f.warnings.length?'提醒':''
const torsion=v=>v.atoms.length?names(v,v.atoms):'未指定'
// A visual ruler on the displayed coordinates, never an input to risk checks.
function arm(v,f) {
  if(!v.atoms.length) return ''
  const [i,j]=v.atoms.slice(2),a=f.atoms[i-1],b=f.atoms[j-1]
  return pair(v,{i,j,distance:Math.hypot(a.x-b.x,a.y-b.y,a.z-b.z)})
}
export function review(v) {
  const risks=v.frames.filter(f=>f.risks.length).map(f=>f.index)
  return `<div class="row wrap between"><h3 tabindex="-1">3　逐帧检查 · ${v.images} 帧</h3>
    <div class="row wrap">${button('adjust','调整设置','back','outline')}
    ${canPrepare(v)?button('neb-open',v.budget?.engine_available===false?'查看本机条件':'准备本机能量路径','profile','outline'):''}</div></div>
    <div><strong>${v.method==='linear'?'笛卡尔直线':`弧线 · ${names(v,v.atoms.slice(1,3))} · ${v.turn_deg>0?'+':''}${v.turn_deg.toFixed(3)}°`} · ${sourceName[v.kind]}</strong>
      <small>A → 对齐后的 B。帧号不代表时间，初值不能证明真实路径、过渡态、能量或速率。${v.ready&&canPrepare(v)?'确认前不计算。':''}</small>
    </div>
    ${v.budget?`<div id="ps-checked-budget" class="ps-budget">${pathBudget(v)}</div>`:''}
    ${risks.length?`<p class="ps-risk">第 ${risks.join('、')} 帧有风险，已阻止下载和计算。请试${v.method==='linear'?'绕单键转动':'另一旋向或转轴'}，并复核原子对应。</p>`:''}
    <div class="ps-player">
      <div class="ps-left">${sceneHTML()}
        <div class="ps-scrub">
          ${button('prev','上帧','back','text')}<input id="ps-frame" type="range" min="1" max="${v.images}" step="1" aria-label="路径帧号">${button('next','下帧','next','text')}
        </div>
        <div class="ps-track">${v.frames.map(f=>`<button data-ps-frame="${f.index}" type="button" class="${risk(f)?'ps-mark':''}" aria-label="第 ${f.index} 帧 ${label(v,f.index)} ${risk(f)}">${label(v,f.index)}${risk(f)?'!':''}</button>`).join('')}</div>
      </div>
      <div class="ps-read">
        <div class="row wrap between"><strong id="ps-now"></strong>${button('play','播放','play','outline','aria-pressed="false"')}</div>
        <div id="ps-metrics"></div>
        <small>${risks.length?'风险帧青圈标记最近一对，具体问题见提示。':''}${v.atoms.length?(risks.length?'其余帧':'')+'青圈标记 j、k。':''}拖动或用方向键旋转，滑杆换帧。! 表示风险或提醒。</small>
      </div>
    </div>
    <details><summary>逐帧读数与筛查依据 · Å、°</summary>
      ${v.frames.map(f=>`<div class="ps-line"><button class="text" type="button" data-ps-frame="${f.index}">第 ${f.index} 帧</button><div>
        ${v.atoms.length?`${angle(f)} · ${arm(v,f)}<br>`:''}最近 ${pair(v,f.closest)}<br>非邻接 ${pair(v,f.closest_nonbonded)}
        ${warnings([...f.risks,...f.warnings])}</div></div>`).join('')}
      ${v.atoms.length?'<small>二面角跨过 ±180° 时，读数可从正跳到负或从负跳到正。请结合旋向和相邻帧核对。</small>':''}
      ${v.limits.map(x=>`<small>${esc(x)}</small>`).join('')}
      <small>来源 SHA-256　<code>${v.source_digest}</code></small>
    </details>
    ${warnings(v.warnings)}
    ${v.ready?`<div id="ps-save" class="ps-ack">
      <label class="check"><input id="ps-confirm" type="checkbox">我确认保存含多帧 XYZ 坐标、逐帧读数、参数和来源摘要的 ZIP。</label>
      <div class="row wrap">${button('download','下载初始路径 ZIP','download','primary','disabled')}
      <small>仅限本次预览，10 分钟内一次。没有运行计算。</small></div>
    </div>`:button('fix','返回调整初值','back')}`
}

export function frameView(v,f) {
  const line=(key,value)=>`<div><small>${key}</small><b>${value}</b></div>`
  return `<div class="ps-values">
    ${v.atoms.length?line('二面角 · '+torsion(v),angle(f))+line('末段距离 · k–l',arm(v,f)):''}
    ${line('最近原子对',pair(v,f.closest))}
    ${line('最近非邻接对',pair(v,f.closest_nonbonded))}
  </div>${warnings([...f.risks,...f.warnings])}`
}

export function player(root,v) {
  const get=id=>$('#ps-'+id,root)
  const scene=model($('.scene',root),v)
  const range=get('frame'),play=get('play'),motion=matchMedia('(prefers-reduced-motion: reduce)')
  let timer,index
  function pause() {
    clearInterval(timer)
    timer=null
    play.setAttribute('aria-pressed','false')
    play.innerHTML=icon('play')+(motion.matches?'手动播放':'播放')
  }
  function show(n) {
    const f=v.frames[n-1]
    index=n
    range.value=n
    const title=`第 ${n} / ${v.images} 帧${n===1?' · A':n===v.images?' · B':''} ${risk(f)}`
    get('now').textContent=title
    range.setAttribute('aria-valuetext',title)
    for(const b of $$('[data-ps-frame]',root)) b.setAttribute('aria-pressed',String(Number(b.dataset.psFrame)===n))
    get('prev').disabled=n===1
    get('next').disabled=n===v.images
    scene.data.atoms=f.atoms
    const pair=f.risks.length&&f.closest?[f.closest.i,f.closest.j]:v.atoms.slice(1,3)
    scene.highlight(pair.map(i=>i-1))
    get('metrics').innerHTML=frameView(v,f)
  }
  function select(n) {pause();show(n)}
  play.onclick=()=>{
    if(timer) return pause()
    if(index===v.images) show(1)
    play.innerHTML=icon('pause')+'暂停'
    play.setAttribute('aria-pressed','true')
    timer=setInterval(()=>{
      show(index+1)
      if(index===v.images) pause()
    },motion.matches?1450:780)
  }
  range.oninput=()=>select(Number(range.value))
  get('prev').onclick=()=>select(index-1)
  get('next').onclick=()=>select(index+1)
  for(const b of $$('[data-ps-frame]',root)) b.onclick=()=>{
    select(Number(b.dataset.psFrame))
    range.focus()
  }
  document.addEventListener('visibilitychange',pause)
  motion.addEventListener('change',pause)
  pause()
  const middle=(v.images+1)/2
  show(v.frames[middle-1].risks.length?middle:v.frames.find(f=>f.risks.length)?.index??middle)
  return ()=>{
    document.removeEventListener('visibilitychange',pause)
    motion.removeEventListener('change',pause)
    pause()
    scene.destroy()
  }
}
