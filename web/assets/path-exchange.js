import { $, $$, esc, icon } from './ui.js'
import { sha } from './precision.js'
import { sceneHTML } from './scene.js'
import { model } from './path-seed-view.js'
import { fileHash } from './report-check.js'

export const exchangeName='MW-path.zip'
const roles=['A','peak','B']
const labels=['A 落点','峰帧','B 落点']
const side=f=>f.sign<0?'负侧':'正侧'
const origin=(f,c)=>f.frame===1?'CI-NEB 第 '+f.image+' / '+c.images+' 帧':side(f)+' · 接受步 '+f.step
const unavailable='三点与本次末态记录不一致。请重选原始末态频率 ZIP 核对。'

// Only reconcile a server offer with the already checked chain. Never use
// an energy, a position in the list or an initial endpoint to infer a match.
export function exchangeFrames(v) {
  const {result:r,exchange:x,descent:d}=v
  if(v.kind!=='path-minima'||x?.available!==true||!Array.isArray(x.reasons)||x.reasons.length||
     !Array.isArray(x.frames)||x.frames.length!==3||!r.matched||!r.both_positive||
     !['AB','BA'].includes(r.assignment)||r.assignment!==d.result.assignment||!d.peak.candidate) return null
  const frames=[]
  for(const [frame,role] of roles.entries()) {
    const f=x.frames[frame]
    if(f?.role!==role||f.frame!==frame||!Number.isFinite(f.energy_eh)) return null
    if(frame===1) {
      if(f.sign!==0||f.step!==null||f.image!==d.peak.config.peak_index||f.energy_eh!==d.peak.energy_eh) return null
      frames.push({...f,atoms:d.peak.atoms})
    } else {
      const i=r.assignment.indexOf(role),s=r.sides[i],end=d.result.sides[i].trajectory.at(-1)
      if(s.status!=='positive'||s.reference!==role||f.sign!==s.sign||f.image!==null||
         f.step!==s.step||f.step!==end.step||f.energy_eh!==s.source_energy_eh||f.energy_eh!==end.energy_eh) return null
      frames.push({...f,atoms:end.atoms})
    }
  }
  return frames
}

export function exchangeView(v) {
  if(v.kind!=='path-minima'||!v.exchange) return ''
  const frames=exchangeFrames(v)
  if(!frames) {
    const {available,reasons}=v.exchange
    const why=available===false&&Array.isArray(reasons)&&reasons.length&&reasons.every(t=>typeof t==='string'&&t.trim())?
      reasons.map(t=>esc(t)).join(' '):unavailable
    return `<div id="px-reason"><b>暂不能导出路径三点</b> · ${why}
      <small>准备输入、本机计算、日志核对与重看三点结果均需两侧唯一对应 A、B 且均通过双步长正曲率检查。仍可查看振型、落点与原图。</small></div>`
  }
  const c=v.result.config
  return `<details id="px">
    <summary id="px-open">准备输入 · Gaussian 09 / VMD</summary>
    <div class="ps-read">
      <small>逐帧核对原子顺序与气相 GFN2-xTB 电子能。A、B 取两侧松弛的最后接受步，峰帧取曲率复算的中心构型。正负侧按峰顶负模位移定义。</small>
      <div class="px-frames" role="group" aria-label="按 VMD 帧号切换结构">
        ${frames.map((f,i)=>`<button type="button" class="outline" data-px-frame="${i}">
          <b>${labels[i]} · VMD ${i}</b><span>${origin(f,c)}</span>
          <span>${f.energy_eh} Eh</span></button>`).join('')}
      </div>
      <div class="ps-player">
        <div>
          <div id="px-scene"></div>
          <small id="px-read" role="status"></small>
          <details><summary>原子编号与坐标（Å）</summary>
            <div id="px-atoms" class="ps-xyz" tabindex="0"></div></details>
        </div>
        <div>
          <strong>三份独立单点输入 · 一份三帧结构</strong>
          <small>${c.atoms_count} 个原子 · 电荷 0 · 单重态 · 保留原顺序与全部氢，不叠合、不施加振动位移。末态频率步长 0.005 / 0.010 Å。</small>
          <small>Gaussian 09 分别用 A.gjf、peak.gjf、B.gjf。PBE0 / 6-31G(d,p) 用于固定几何初筛，核对基组和方法敏感性后再解释。只生成输入，不含 Gaussian 结果。</small>
          <small>VMD 手动载入 path.xyz，帧号从 0 开始。猜测的连线不证明成键。三点不代表 IRC、已优化的过渡态、自由能或真实势垒。</small>
          <small>来源 · 末态原包 ${v.package_version} · SHA-256 <code>${v.sha256}</code></small>
        </div>
      </div>
      <div class="px-action">
        <small id="px-scope">点击下载即同意将同一原 ZIP 再交当前本机服务核对。交接包包含坐标、输入、VMD 辅助脚本、说明与校验清单。不会运行程序或脚本。</small>
        <button type="button" id="px-save" class="primary" aria-describedby="px-scope">${icon('download')}下载 MW-path.zip</button>
      </div>
      <div id="px-status" role="status"></div>
    </div>
  </details>`
}

// Keep the replay's selected mode and its camera independent. Create the
// comparison scene only on demand and discard it on collapse or file change.
export function mountExchange(root,v,save,cancel) {
  const panel=$('#px',root)
  if(!panel) return
  const frames=exchangeFrames(v),c=v.result.config,host=$('#px-scene',panel)
  const choices=$$('[data-px-frame]',panel)
  let scene
  function show(i) {
    const f=frames[i]
    scene.data.atoms=f.atoms
    scene.request()
    const title=labels[i]+' · '+origin(f,c)+' · '+f.role+'.xyz'
    scene.canvas.setAttribute('aria-label',title+'，方向键旋转，加减键缩放，0 复位')
    $('#px-read',panel).textContent=title+'。方向键旋转，0 复位。'
    $('#px-atoms',panel).innerHTML=f.atoms.map(a=>`<div><b>${esc(a.element)}${a.index}</b><span>${['x','y','z'].map(k=>`<span>${k}　${a[k]}</span>`).join('')}</span></div>`).join('')
    choices.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)))
  }
  function clear() {
    scene?.destroy()
    scene=null
    host.replaceChildren()
  }
  panel.ontoggle=()=>{
    if(!panel.open) {
      cancel()
      $('#px-status',panel).textContent=''
      clear()
    } else if(!scene) {
      host.innerHTML=sceneHTML()
      scene=model($('.scene',host),{frames,bonds:v.descent.seed.bonds})
      show(0)
    }
  }
  choices.forEach((b,i)=>b.onclick=()=>{if(scene) show(i)})
  $('#px-save',panel).onclick=()=>{if(scene&&panel.open) save()}
  return ()=>{panel.ontoggle=null;clear()}
}

export async function exchangeZip(response,source,signal,report=false) {
  const name=report==='match'?'MW-path-match.zip':report==='g09'?'MW-path-G09.zip':report===true?'MW-path-PBE0.zip':exchangeName
  const error='三点 ZIP 与原包不符或下载不完整。请重新核对原包。'
  const h=response.headers,hash=h.get('X-MolWeave-Zip-SHA256')
  const size=Number(h.get('Content-Length'))
  if(response.status!==200||!sha(source)||!sha(hash)||h.get('X-MolWeave-Source-SHA256')!==source||
     h.get('Content-Type')!=='application/zip'||h.get('Content-Disposition')!==`attachment; filename="${name}"`||
     !Number.isSafeInteger(size)||size<22||size>(report?2:1)*1024**2||h.has('Content-Encoding')) throw Error(error)
  try {
    const blob=await response.blob()
    if(signal.aborted||blob.size!==size) throw Error()
    const header=new DataView(await blob.slice(0,4).arrayBuffer())
    if(header.getUint32(0)!==0x504b0304||signal.aborted||await fileHash(blob,signal)!==hash||signal.aborted) throw Error()
    return blob
  } catch {throw Error(error)}
}
