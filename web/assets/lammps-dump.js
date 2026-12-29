// The service reads all frames, sorts by numerical ID and converts once.
// Here we bind controls and displayed provenance to that exact inspection.
import {esc, option} from './ui.js'

const fail='dump 的来源、类型、盒或步号不一致。请重新核对文件。'
const check=(ok,message=fail)=>{if(!ok) throw Error(message)}
const integer=(v,lo,hi=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(v)&&lo<=v&&v<=hi
const list=(v,len,fn)=>Array.isArray(v)&&v.length===len&&v.every(fn)
const same=(a,b)=>list(a,b.length,(x,i)=>x===b[i])
const unit=x=>x==='metal'||x==='real'
const sample={4:'Ar',9:'Ne'}
const itemList=(s,id)=>s.types.map(({type},i)=>({type,symbol:id(i)}))

export function verifyDump(s) {
  check(s.format==='lammps'&&(s.units===null||unit(s.units))&&
    integer(s.stride,1)&&list(s.steps,s.frames,(x,i)=>integer(x,0)&&(!i||x-s.steps[i-1]===s.stride))&&
    list(s.origin,3,Number.isFinite)&&list(s.box,3,x=>Number.isFinite(x)&&x>=1&&x<=1000)&&
    typeof s.scaled==='boolean'&&typeof s.rounded_box==='boolean'&&
    integer(s.rounded_coordinates,0,s.positions*3)&&integer(s.outside,0,s.positions)&&
    Array.isArray(s.notes)&&s.notes.every(x=>typeof x==='string'))
  const required=s.scaled?['id','type','xs','ys','zs']:['id','type','x','y','z']
  check(list(s.columns,5,x=>required.includes(x))&&new Set(s.columns).size===5)
  const a=s.allowed_elements
  check(Array.isArray(a)&&integer(a.length,1,118)&&a.every(x=>typeof x==='string'&&/^[A-Z][a-z]?$/.test(x))&&new Set(a).size===a.length)
  check(Array.isArray(s.types)&&integer(s.types.length,1,64)&&s.types.every((t,i)=>
    integer(t?.type,1,2147483647)&&integer(t.count,1,s.atoms)&&(!i||t.type>s.types[i-1].type))&&
    s.types.reduce((n,t)=>n+t.count,0)===s.atoms)
  if(s.example) {
    check(s.types.length===2&&s.types.every(t=>a.includes(sample[t.type])))
    check(s.units!=='real','该构型符合手工示例，但与示例的 metal 单位制冲突。请核对原数据。')
  }
}

export function frameRange(s,first,last) {
  const valid=x=>typeof x==='string'&&/^\d+$/.test(x.trim())&&integer(Number(x),1,s.frames)
  check(valid(first)&&valid(last),'请按原帧号填写首末帧，范围 1 至 '+s.frames+'，不要填步号。')
  check(+last>+first,'末帧须大于首帧，至少连续选用两帧。')
  return {first:+first,last:+last}
}

// More than one force-field type may denote the same element. Only after the
// entire mapping is explicit can the A/B selectors expose the merged counts.
export function mappedElements(s,mapping) {
  const counts=new Map()
  check(list(mapping,s.types.length,(m,i)=>m?.type===s.types[i].type))
  for(const [i,{symbol,type}] of mapping.entries()) {
    check(s.allowed_elements.includes(symbol),'请为 type '+type+' 选择元素。类型编号不能当作原子序数。')
    if(s.example) check(symbol===sample[type])
    counts.set(symbol,(counts.get(symbol)||0)+s.types[i].count)
  }
  return Array.from(counts,([symbol,count])=>({symbol,count}))
}

export function dumpFields(c) {
  return {units:c.get('units').value,first:c.get('first').value,last:c.get('last').value,
    mapping:itemList(c.source,i=>c.get('type-'+i).value)}
}
export function dumpSelection(s,f) {
  check(unit(f.units),'请从 LAMMPS 输入确认 units 为 real 或 metal，长度单位为 Å。')
  check(!s.units||s.units===f.units,'选择的单位制与 ITEM: UNITS 不符。请核对原文件。')
  if(s.example) check(f.units==='metal','手工示例仅允许 metal，请核对来源。')
  const range=frameRange(s,f.first,f.last)
  return {elements:mappedElements(s,f.mapping),request:{format:'lammps',units:f.units,mapping:f.mapping,...range}}
}

export function verifyDumpView(v,q,s) {
  const d=v.dump
  check(q.format==='lammps'&&v.format==='lammps'&&d&&d.units===q.units&&
    d.first===q.first&&d.last===q.last&&integer(q.first,1,s.frames-1)&&integer(q.last,q.first+1,s.frames)&&
    v.frames===q.last-q.first+1&&typeof d.xyz_sha256==='string'&&/^[0-9a-f]{64}$/.test(d.xyz_sha256))
  check(['frames','stride','scaled','rounded_box','rounded_coordinates','outside'].every(k=>d[k]===s[k])&&
    ['origin','box','columns','steps'].every(k=>same(d[k],s[k]))&&same(v.box,s.box)&&
    list(d.types,s.types.length,(t,i)=>t?.type===s.types[i].type&&t.count===s.types[i].count)&&
    list(d.mapping,s.types.length,(m,i)=>m?.type===q.mapping[i].type&&m.symbol===q.mapping[i].symbol))
  const expected=mappedElements(s,q.mapping)
  check(expected.length===v.elements.length&&expected.every(e=>v.elements.some(t=>t.symbol===e.symbol&&t.count===e.count)))
}

const rangeText=(left,right)=>left===right?String(left):left+'–'+right
export const stepsText=(s,first,last)=>'原帧 '+rangeText(first,last)+' · 步 '+rangeText(s.steps[first-1],s.steps[last-1])

export function dumpHint(c) {
  const s=c.source,first=c.get('first').value,last=c.get('last').value
  const skip=c.get('skip')
  if(skip) skip.disabled=Number(first)!==1||!(Number(last)>=3&&Number(last)<=s.frames)
  const el=c.get('selection')
  try {
    const r=frameRange(s,first,last)
    el.textContent=stepsText(s,r.first,r.last)+' · 选用 '+(r.last-r.first+1)+' 帧'+
      (s.frames===2&&s.steps[0]===0?'（至少两帧，不能排除第 0 步）':'')
    el.classList.remove('rdf-error')
  } catch(e) {
    el.textContent=e.message
    el.classList.add('rdf-error')
  }
}

export function updateElements(c) {
  const s=c.source
  let items=[]
  const {mapping}=dumpFields(c)
  c.visibleMapping=JSON.stringify(mapping)
  try {items=mappedElements(s,mapping)} catch { /* Keep both disabled until all types are known. */ }
  for(const key of ['a','b']) {
    const node=c.get(key)
    node.disabled=!items.length
    node.innerHTML=option('',items.length?'请选择':'先映射类型')+items.map(e=>
      option(e.symbol,e.symbol+' × '+e.count,s.example?(key==='a'?'Ar':'Ne'):'')).join('')
  }
}

function columns(s) {
  return `<p>列顺序 <code>${s.columns.join(' ')}</code>。${s.scaled?'以 X 轴为例，x = xlo + xs × (xhi − xlo)。':''}</p>`
}

export function dumpSetup(s) {
  const locked=s.example?'disabled':''
  const sampleUnit=s.example&&s.units==='metal'
  const field=(name,label,value)=>`<label>${label}<input id="rdf-${name}" type="text" inputmode="numeric" value="${value}" autocomplete="off" aria-describedby="rdf-selection"></label>`
  const options=s.allowed_elements.map(x=>option(x,x)).join('')
  return `<div class="rdf-meta">
    <p>${s.example?'<b>手工示例</b> · ':''}步 ${s.steps[0]}–${s.steps.at(-1)} · 间隔 ${s.stride} 步 · ${s.scaled?'分数坐标':'笛卡尔坐标'} · ${s.units?'文件声明 '+s.units:'文件未声明单位'}</p>
    <p>正交盒 ${s.box.join(' × ')} Å · 原点 (${s.origin.join(', ')}) Å</p>
    ${s.example?'<p>示例按 ID 对齐，4 → Ar、9 → Ne。仅演示跨盒计数，无平衡或实验数据。</p>':''}
    <details><summary>列与换算${s.rounded_box||s.rounded_coordinates?' · 有舍入':''}${s.outside?' · 含上界或盒外位置':''}</summary>
      ${columns(s)}${s.notes.map(note=>`<p>${esc(note)}</p>`).join('')}
      <p>原 dump · SHA-256　<code>${s.source_sha256}</code></p>
    </details>
  </div>
  <div>
    <div class="rdf-fields rdf-range">
      ${field('first','首帧（含）',1)}${field('last','末帧（含）',s.frames)}
      <label>单位制（长度 Å）<select id="rdf-units" ${sampleUnit?'disabled':''}>${sampleUnit?option('metal','metal'):option('','请核实 units')+['real','metal'].map(x=>option(x,x)).join('')}</select></label>
    </div>
    <div class="row wrap between rdf-steps"><small role="status" id="rdf-selection"></small>
      <div class="row wrap">${s.steps[0]===0&&s.frames>=3?'<button type="button" id="rdf-skip" class="text" data-rdf="skip">排除第 0 步</button>':''}
        <button type="button" class="text" data-rdf="all">用全部帧</button></div>
    </div>
  </div>
  <div>
    <h4>指定类型对应的元素</h4>
    <small>按力场或数据文件核实，勿将 type 当作原子序数。同元素的各类型合并计数。</small>
    <div class="rdf-types">${s.types.map(({type,count},i)=>`<label>type ${type} · ${count} 个
       <select id="rdf-type-${i}" data-rdf-type ${locked}>${s.example?option(sample[type],sample[type]):option('','选择元素')+options}</select></label>`).join('')}</div>
  </div>`
}

export function dumpResult(d) {
  return `<div id="rdf-origin"><b>${stepsText(d,d.first,d.last)}</b> · 间隔 ${d.stride} 步 · 原文件 ${d.frames} 帧
    <small>LAMMPS · ${d.units} · ${d.mapping.map(({type,symbol})=>`type ${type} → ${symbol}`).join('，')}</small></div>`
}

export function dumpDetails(d) {
  return `<p>原文件共 ${d.frames} 帧 · 步 ${d.steps[0]}–${d.steps.at(-1)}。${d.types.map(t=>`type ${t.type} × ${t.count}`).join('，')}。</p>
    <p>原点（下界）${d.origin.join(', ')} Å。</p>${columns(d)}<p>所选帧转换后 XYZ · SHA-256　<code>${d.xyz_sha256}</code></p>`
}
