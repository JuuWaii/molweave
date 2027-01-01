const short={A:'A',peak:'峰帧',B:'B'}

export function amount(x) {
  if(x===0) return '0'
  return (x>0?'+':'')+(Math.abs(x)<.001?x.toExponential(3):x.toFixed(3))
}

// A single scale across the two methods; neither total energy is used as
// the other's zero. All displayed readings come from the reviewed result.
export function plot(frames,external=false) {
  const key=external?'g09_kj_mol':'pbe0_kj_mol'
  const name=external?'G09':'PBE0'
  // Keep very small signed values together even on a narrow display.
  const reading=x=>external&&x!==0&&Math.abs(x)<.001?(x>0?'+':'')+x.toExponential(1):amount(x)
  const values=frames.flatMap(f=>[f.xtb_kj_mol,f[key]])
  const low=Math.min(0,...values),high=Math.max(0,...values)
  const pos=x=>high===low?50:(x-low)*100/(high-low)
  const zero=pos(0)
  const mark=(x,method)=>`<div class="pp-value ${method}">
    <span aria-hidden="true" style="--zero:${zero}%;--left:${Math.min(zero,pos(x))}%;--w:${Math.abs(zero-pos(x))}%"></span>
    <b>${reading(x)}</b></div>`
  return `<table class="path-energy" id="${external?'pg':'pp'}-energy">
    <caption>各点 − 同方法的 A · kJ/mol</caption>
    <thead><tr><th>构型</th><th>GFN2-xTB</th><th>${name}</th><th>变化</th></tr></thead>
    <tbody>${frames.map(f=>`<tr><th scope="row">${short[f.role]}</th>
      <td>${mark(f.xtb_kj_mol,'pp-xtb')}</td><td>${mark(f[key],'pp-dft')}</td>
      <td>${reading(f.shift_kj_mol)}</td></tr>`).join('')}</tbody></table>
    <small>同一比例，竖线为各自的零点。变化 = ${name} 相对值 − xTB 相对值，正值表示相对 A 抬高。不可跨方法相减绝对能。</small>`
}
