import { btn, esc, warnings } from './ui.js'

const counters={
  results:'计算和导入记录',files:'方案与结果文件',selected_literature:'已选正式文献',
  selected_bibliography:'已选一般书目',searches:'检索记录',reviews:'原文核对记录'
}
export function switchPrompt(p,target,view,dirty) {
  if(!view?.preview_id||view.plan_id!==target.id||view.current_plan_id!==p.selected_plan_id||
    target.id===view.current_plan_id||typeof view.requires_confirmation!=='boolean'||
    [...Object.keys(counters),'curated'].some(k=>!Number.isInteger(view.counts?.[k])||view.counts[k]<0))
    throw Error('未能核实目标方案和原项目记录，请刷新后重试。')
  const counts=view.counts
  const grids=counts.grid_runs??p.grid_runs?.length??0
  if(!Number.isSafeInteger(grids)||grids<0||grids!==(p.grid_runs?.length||0)||grids&&!view.requires_confirmation)
    throw Error('网格实验记录与当前项目不一致，请重新打开项目再更换方案。')
  const samples=counts.kpoint_runs??p.kpoint_runs?.length??0
  if(!Number.isSafeInteger(samples)||samples<0||samples!==(p.kpoint_runs?.length||0)||samples&&!view.requires_confirmation)
    throw Error('k 点采样记录与当前项目不一致，请重新打开项目再更换方案。')
  const volumes=counts.volume_runs??p.volume_runs?.length??0
  if(!Number.isSafeInteger(volumes)||volumes<0||volumes!==(p.volume_runs?.length||0)||volumes&&!view.requires_confirmation)
    throw Error('体积扫描记录与当前项目不一致，请重新打开项目再更换方案。')
  const drawings=counts.geometry_views??p.geometry_views?.length??0
  if(!Number.isSafeInteger(drawings)||drawings<0||drawings!==(p.geometry_views?.length||0)||drawings&&!view.requires_confirmation)
    throw Error('构型图记录与当前项目不一致，请重新打开项目再更换方案。')
  const conformers=counts.conformer_batches??p.conformer_batches?.length??0
  if(!Number.isSafeInteger(conformers)||conformers<0||conformers!==(p.conformer_batches?.length||0)||conformers&&!view.requires_confirmation)
    throw Error('构象复算记录与当前项目不一致，请重新打开项目再更换方案。')
  const gaussian=counts.gaussian_batches??p.gaussian_batches?.length??0
  if(!Number.isSafeInteger(gaussian)||gaussian<0||gaussian!==(p.gaussian_batches?.length||0)||gaussian&&!view.requires_confirmation)
    throw Error('外部构象回读记录与当前项目不一致，请重新打开项目再更换方案。')
  const torsion=counts.torsion_batches??p.torsion_batches?.length??0
  if(!Number.isSafeInteger(torsion)||torsion<0||torsion!==(p.torsion_batches?.length||0)||torsion&&!view.requires_confirmation)
    throw Error('扭转扫描记录与当前项目不一致，请重新打开项目再更换方案。')
  const esp=counts.esp_runs??p.esp_runs?.length??0
  if(!Number.isSafeInteger(esp)||esp<0||esp!==(p.esp_runs?.length||0)||esp&&!view.requires_confirmation)
    throw Error('表面静电势记录与当前项目不一致，请重新打开项目再更换方案。')
  const orbitals=counts.frontier_runs??p.frontier_runs?.length??0
  if(!Number.isSafeInteger(orbitals)||orbitals<0||orbitals!==(p.frontier_runs?.length||0)||orbitals&&!view.requires_confirmation)
    throw Error('前线轨道记录与当前项目不一致，请重新打开项目再更换方案。')
  const basis=counts.li_basis_runs??p.li_basis_runs?.length??0
  if(!Number.isSafeInteger(basis)||basis<0||basis!==(p.li_basis_runs?.length||0)||basis&&!view.requires_confirmation)
    throw Error('换基组复算记录与当前项目不一致，请重新打开项目再更换方案。')
  const media=counts.media_runs??p.media_runs?.length??0
  if(!Number.isSafeInteger(media)||media<0||media!==(p.media_runs?.length||0)||media&&!view.requires_confirmation)
    throw Error('多介质批次与当前项目不一致，请重新打开项目再更换方案。')
  const affected=Object.keys(counters).filter(k=>counts[k]).map(k=>`${counters[k]} ${counts[k]} 项`)
  if(basis) affected.push(`换基组复算 ${basis} 批（含两档反平衡输入与结果）`)
  if(esp) affected.push(`分子表面静电势 ${esp} 次（含同盒密度和静电势文件）`)
  if(orbitals) affected.push(`前线轨道对照 ${orbitals} 次（含轨道文件和计算记录）`)
  if(media) affected.push(`多介质对照 ${media} 批（含逐点输入、日志和结果）`)
  if(gaussian) affected.push(`Gaussian 09 外部回读 ${gaussian} 批（含核对数据和输入）`)
  if(conformers) affected.push(`PBE0 构象复算 ${conformers} 批（含逐帧输入、日志和结果）`)
  if(torsion) affected.push(`扭转扫描 ${torsion} 批（含逐点输入、日志和结果）`)
  if(drawings) affected.push(`计算构型出图 ${drawings} 次（含图件、坐标和脚本）`)
  if(volumes) affected.push(`CP2K 体积扫描 ${volumes} 批（含原始输入和输出）`)
  if(grids) affected.push(`CP2K 网格实验 ${grids} 批（含原始输入和输出）`)
  if(samples) affected.push(`CP2K k 点采样 ${samples} 批（含原始输入和输出）`)
  return `<div class="stack plan-switch">
    <div><small>准备尝试</small><h3>${esc(target.title)}</h3><p>${esc(target.method)} · ${esc(target.basis)}</p></div>
    <div class="demo stack">
      <strong>保留当前项目</strong>
      <p>仅用原始体系、研究方向和溶剂填写新草稿。核对后再新建，不带入已有结果、书目、分区表或核对记录。</p>
      ${dirty?'<small>当前有未保存的修改。建议返回原项目先保存。</small>':''}
      <div class="row end">${btn('close','返回','','outline')}${btn('forkPlan','在新项目尝试','plus','primary')}</div>
    </div>
    <details class="replace-plan">
      <summary>在原项目中更换方案${view.requires_confirmation?' · 会清除记录':''}</summary>
      <div class="stack">
        ${affected.length?`<strong>将重置　${affected.join('、')}</strong>`:''}
        ${dirty?'<small>未保存的草稿和选择也会丢失。</small>':''}
        ${counts.curated?`<small>已保存的 ${counts.curated} 份普通书目副本仍在原方案下，切回后需重新勾选。</small>`:''}
        ${warnings(view.warnings)}
        <label class="check"><input type="checkbox" id="consent">已核对影响范围，同意清除上述记录并在原项目中更换。此操作无法撤销。</label>
        <div class="row end">${btn('confirm','确认更换原方案','trash','outline danger','disabled')}</div>
      </div>
    </details>
  </div>`
}
