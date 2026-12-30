// Read only the models returned by the local verification. A metric request
// contains the ordered 1-based indices, never coordinates or measured values.
import {btn,esc,option} from './ui.js'
import {sha} from './precision.js'
import {measures,selectionError} from './trajectory.js'

const kinds={
  height:{name:'点到平面有向距离',unit:'Å',roles:['X · 测量点','A · 面上起点','B · 面上第二点','C · 面上第三点'],
    hint:'Signed height · h = (X−A)·[(B−A)×(C−A)] / ‖(B−A)×(C−A)‖。按 A→B、A→C 的右手法向定正，交换 B、C 后反号。面上三点共线时无定义。'},
  distance:{...measures.distance,roles:['A · 起点','B · 终点'],hint:'Distance · 两点的三维直线距离。选择原子不表示它们成键。'},
  angle:{...measures.angle,name:'夹角（键角）',roles:['A · 第一点','B · 顶点','C · 第三点'],hint:'Angle · ∠ABC，以 B 为顶点，范围 0° 至 180°。'},
  dihedral:{...measures.dihedral,roles:['A · 第一点','B · 轴起点','C · 轴终点','D · 第四点'],
    hint:'Dihedral · 按 A–B–C–D 的顺序，范围 (−180°, 180°]。两端在角度上相邻，图上按原始值分开。三点共线时相应平面无定义。'}
}
const same=(a,b)=>Array.isArray(a)&&a.length===b.length&&a.every((x,i)=>x===b[i])
const fields=(o,...keys)=>o&&Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k))
const text=x=>typeof x==='string'&&x.length<=512&&!/[\p{Cc}\p{Cf}]/u.test(x)
const check=ok=>{if(!ok) throw Error('几何横轴与所选模型或编号不一致，请重新核对。')}

export function checkAxisAtoms(list,picks,a) {
  const first=list.projects[picks[0].project]
  check(fields(a,'elements','models')&&Array.isArray(a.elements)&&a.elements.length===first.atom_count&&
    a.elements.every(e=>typeof e==='string'&&/^[A-Z][a-z]?$/.test(e))&&
    Array.isArray(a.models)&&a.models.length===picks.length)
  a.models.forEach((row,i)=>{
    const choice=picks[i],m=list.projects[choice.project]
    check(fields(row,'index','project_id','run_id','xyz_sha256','original_sha256','coordinates')&&row.index===i+1&&
      row.project_id===m.project_id&&row.run_id===m.runs[choice.run].run_id&&row.xyz_sha256===m.xyz_sha256&&
      sha(row.original_sha256)&&m.atom_count===first.atom_count&&Array.isArray(row.coordinates)&&
      row.coordinates.length===m.atom_count&&row.coordinates.every(pt=>Array.isArray(pt)&&pt.length===3&&pt.every(Number.isFinite)))
  })
  return a
}

export function axisMetric(kind,atoms,count) {
  check(Object.hasOwn(kinds,kind)&&Array.isArray(atoms)&&atoms.length===kinds[kind].roles.length)
  const error=selectionError(atoms,count)
  if(error) throw Error(error)
  return {kind,atoms:[...atoms]}
}

export function checkAxis(a,metric,g) {
  const {kind,atoms}=axisMetric(metric.kind,metric.atoms,a.elements.length)
  check(fields(g,'metric','elements','label','unit','values')&&fields(g.metric,'kind','atoms')&&g.metric.kind===kind&&
    same(g.metric.atoms,atoms)&&same(g.elements,a.elements)&&text(g.label)&&g.label.trim()&&g.unit===kinds[kind].unit&&
    Array.isArray(g.values)&&g.values.length===a.models.length)
  g.values.forEach((row,i)=>{
    check(fields(row,'index','value','reason','original_sha256')&&row.index===i+1&&
      row.original_sha256===a.models[i].original_sha256&&text(row.reason))
    const x=row.value
    if(x===null) check(row.reason.trim())
    else check(row.reason===''&&Number.isFinite(x)&&Number.isFinite(2*x)&&
      (kind!=='distance'||x>=0)&&(kind!=='angle'||x>=0&&x<=180)&&(kind!=='dihedral'||x> -180&&x<=180))
  })
}

export function atomTable(a,metric,index,subset=false) {
  const model=a.models[index]
  const labels=kinds[metric.kind].roles
  const ids=subset?metric.atoms:a.elements.map((_,i)=>i+1)
  return `<div class="sa-table-wrap" tabindex="0" role="region" aria-label="第 ${index+1} 项原子坐标">
    <table class="sa-coords"><caption>第 ${index+1} 项 · 原件坐标 / Å · 未对齐</caption>
      <thead><tr><th scope="col">编号</th>${['x','y','z'].map(d=>`<th scope="col">${d}</th>`).join('')}</tr></thead>
      <tbody>${ids.map(n=>{
        const roles=labels.flatMap((v,i)=>metric.atoms[i]===n?[v[0]]:[])
        return `<tr class="${roles.length?'sa-picked':''}"><th scope="row">${roles.length?roles.join('/')+' · ':''}${a.elements[n-1]}${n}</th>${
          model.coordinates[n-1].map(x=>`<td>${x}</td>`).join('')}</tr>`
      }).join('')}</tbody>
    </table></div>
    <small>输入原件 SHA-256 <code>${model.original_sha256}</code></small>`
}

export function axisInputs(a,metric) {
  const k=kinds[metric.kind]
  return `<div class="sa-roles">${k.roles.map((name,i)=>`<label>${name}
    <select id="sa-atom-${i}" data-sa-slot="${i}">${a.elements.map((el,j)=>option(j+1,(j+1)+' · '+el,metric.atoms[i])).join('')}</select>
  </label>`).join('')}</div><p class="se-hint">${k.hint}</p>`
}

export function axisEditor(a,metric,ids,reference) {
  return `<div id="sa-edit">
    <div class="row between wrap"><strong>按几何量看能量</strong>
      ${btn('siblingEdit','调整项目与参照','','text')}</div>
    <p class="se-hint">共 ${a.models.length} 个模型，第 ${reference} 项为零点。原子从 1 编号，初排顺序仅供核对。请对照各份 XYZ，确认同编号表示同一原子。</p>
    <label class="sa-kind">横坐标
      <select id="sa-kind">${Object.entries(kinds).map(([id,k])=>`<option value="${id}" ${id===metric.kind?'selected':''}
        ${k.roles.length>a.elements.length?'disabled':''}>${k.name} / ${k.unit}${k.roles.length>a.elements.length?' · 原子不足':''}</option>`).join('')}</select>
    </label>
    <div id="sa-inputs">${axisInputs(a,metric)}</div>
    <div class="row between wrap sa-actions">
      ${btn('siblingMeasure','核对几何量','','primary')}
      ${btn('siblingHand','重新核对手选顺序','','text')}</div>
    <label class="sa-kind">查看原子编号与位置
      <select id="sa-model">${a.models.map((m,i)=>option(i,'第 '+m.index+' 项 · #'+ids.get(m.project_id)+(reference===m.index?' · 参照':''),0)).join('')}</select>
    </label>
    <div id="sa-table">${atomTable(a,metric,0)}</div>
  </div>`
}
export function defaultMetric(count,kind=count>=4?'height':'distance') {
  return {kind,atoms:kinds[kind].roles.map((_,i)=>i+1)}
}
export const axisReading=(g,i)=>{
  const {value,reason}=g.values[i]
  return value===null?'未定义 · '+esc(reason):value+' '+g.unit
}

// Resize only the drawing. Never move equal points apart or wrap a dihedral.
const tick=n=>n===0?'0':Math.abs(n)>=1e4||Math.abs(n)<1e-3?n.toExponential(2):String(+n.toPrecision(4))
export function axisPositions(v,compact) {
  const rows=v.geometry.values.flatMap(({value},i)=>value===null?[]:
    [{i,x:value,y:Number(v.rows[i].relative_kj_mol)}])
  if(!rows.length) return null
  const xs=rows.map(p=>p.x),ys=[0,...rows.map(p=>p.y)]
  const xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys)
  const left=compact?60:92,right=compact?243:735,top=22,bottom=compact?160:198
  const scale=(a,b,start,end)=>n=>a===b?(start+end)/2:start+(n-a)/(b-a)*(end-start)
  const x=scale(xmin,xmax,left,right),y=scale(ymin,ymax,bottom,top)
  const positions=rows.map(p=>({...p,cx:x(p.x),cy:y(p.y)}))
  const points=positions.map(p=>({...p,near:positions.filter(q=>Math.hypot(q.cx-p.cx,q.cy-p.cy)<=12).map(q=>q.i)}))
  return {left,right,top,bottom,x,y,xmin,xmax,ymin,ymax,points}
}

function plot(v,compact) {
  const p=axisPositions(v,compact)
  if(!p) return ''
  const {left,right,top,bottom,x,y,xmin,xmax,ymin,ymax,points}=p
  const collision=xmin!==xmax&&tick(xmin)===tick(xmax)
  const xticks=xmin===xmax?[xmin]:[xmin,xmax]
  if(xmin<0&&xmax>0&&Math.min(x(0)-left,right-x(0))>55) xticks.splice(1,0,0)
  const yticks=[ymin,ymax].filter(n=>Math.abs(y(n)-y(0))>18).concat(0)
  const width=compact?278:780
  return `<svg class="se-chart sa-chart ${compact?'se-narrow':'se-wide'}" viewBox="0 0 ${width} ${bottom+34}" aria-hidden="true" focusable="false">
    ${yticks.map(n=>`<line x1="${left-6}" x2="${right+8}" y1="${y(n)}" y2="${y(n)}"
       stroke="${n?'var(--edge)':'var(--dim)'}" ${n?'stroke-dasharray="4 3"':''}/>
       <text x="${left-12}" y="${y(n)+4}" text-anchor="end">${tick(n)}</text>`).join('')}
    ${xticks.map(n=>`<line x1="${x(n)}" x2="${x(n)}" y1="${top-8}" y2="${bottom+6}" stroke="var(--edge)" stroke-dasharray="3 3"/>
       <text x="${x(n)}" y="${bottom+24}" text-anchor="middle">${collision?(n===xmin?'min':'max'):tick(n)}</text>`).join('')}
    ${points.map(({i,cx,cy,near})=>{
      const ref=i+1===v.reference
      return `<g data-sa-dot="${i}" data-near="${near.join(',')}" transform="translate(${cx} ${cy})" class="${ref?'se-zero':''}">
        <title>第 ${i+1} 项 · ${axisReading(v.geometry,i)} · ${v.rows[i].relative_kj_mol} kJ/mol</title>
        <circle class="sa-halo" r="10" fill="none" stroke="var(--ink)" stroke-width="1.5"/>
        ${ref?'<path d="M0 -8l8 8 -8 8 -8 -8Z" fill="currentColor"/>':'<circle r="5" fill="currentColor"/>'}
        ${near.length>1?'<circle r="7" fill="none" stroke="var(--body)" stroke-dasharray="2 1"/>':''}
        <circle r="12" fill="transparent"/>
      </g>`
    }).join('')}</svg>`
}

export function siblingAxis(v) {
  const g=v.geometry,points=g.values.filter(p=>p.value!==null)
  const same=points.length>1&&points.every(p=>p.value===points[0].value)
  const xs=points.map(r=>r.value),min=Math.min(...xs),max=Math.max(...xs)
  const range=points.length&&min!==max&&tick(min)===tick(max)?`min = ${min}，max = ${max} ${g.unit}。`:''
  const zero=g.values[v.reference-1].value===null?`第 ${v.reference} 项为参照 · 横坐标未定义`:`◆ 第 ${v.reference} 项为参照`
  return `<figure class="se-figure" id="sa-figure" tabindex="-1">
    <div class="row between wrap"><b>相对电子能 ΔE · kJ/mol</b><span>${zero}</span></div>
    ${points.length?plot(v,false)+plot(v,true):'<p class="se-alert">所有模型的横坐标都未定义。请查下表原因或调整原子。</p>'}
    <div class="sa-label">${esc(g.label)} / ${g.unit}</div>
    <figcaption>${points.length} / ${g.values.length} 项可画。${range}${points.length<g.values.length?'未定义项保留能量，不补零。':''}${same?'横坐标相同，居中显示。':''}${
      points.length?'虚圈表示重合或很近的点，再点可轮换。刻度为近似值。':''}序号沿用手选顺序。</figcaption>
    <div class="row wrap between sa-readout">
      <span id="sa-current" role="status"></span>
      <div class="row wrap">${btn('siblingStep','上一项','','outline','data-step="-1"')}${btn('siblingStep','下一项','','outline','data-step="1"')}
        ${btn('siblingPoint','查坐标','','text')}</div>
    </div></figure>
    <p class="se-hint">${kinds[g.metric.kind].hint} 独立单点不代表连续路径，不能由点间差值推断实验势垒或自由能。</p>`
}

export function markPoint(root,v,i,ids) {
  root.querySelectorAll('[data-sa-dot]').forEach(dot=>dot.classList.toggle('sa-on',Number(dot.dataset.saDot)===i))
  root.querySelectorAll('.se-point').forEach((point,j)=>point.classList.toggle('sa-on',i===j))
  const row=v.rows[i],delta=row.relative_kj_mol
  root.querySelector('#sa-current').innerHTML=`<strong>第 ${i+1} 项${v.reference===i?' · 参照':''}</strong> · #${ids.get(row.project_id)} · ${axisReading(v.geometry,i)}
    <small>ΔE ${Number(delta)>0&&!delta.startsWith('+')?'+':''}${delta} kJ/mol</small>`
}
