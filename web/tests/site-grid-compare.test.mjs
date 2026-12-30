import test from 'node:test'
import assert from 'node:assert/strict'
import {delta,gridExample,hash} from './site-report-fixture.mjs'
import {currentRelease} from '../assets/releases.js'
import {comparisonProjects,validOptions,validComparison,comparisonResult,selectedGrid} from '../assets/site-grid-compare.js'

const check=(name,f)=>test('MW_WEB_SITE_GRID_COMPARE · '+name,f)
const date='2026-02-03T04:05:06+00:00',pid='b'.repeat(32),peerID='b'.repeat(30)+'01'
const plans={pbe:'cp2k-pbe',d3:'cp2k-pbe-d3'}
const decimal=n=>(n<0n?'-':'')+(n<0n?-n:n).toString().padStart(17,'0').replace(/(\d{16})$/,'.$1')
const value=n=>delta(decimal(n))
const stamp=n=>n.toString(16).padStart(64,'0')

// Independent integer arithmetic in units of 10^-16 Eh. The smallest
// difference would be lost by subtracting the two binary64 total energies.
function sample(start='pbe',offset=[1250000000000n,-400000000000n,0n,1n]){
  const {result:local}=gridExample(),s=local.source
  const methods={}
  const pbe=[4000000000000n,3000000000000n,5000000000000n,7000000000000n]
  for(const key of ['pbe','d3']){
    const ix=key==='pbe'?1:2
    const points=structuredClone(local.points)
    const systems=key==='pbe'?['s1','s2']:['s3','s4']
    for(const [i,p] of points.entries()){
      const k=i>>1
      p.system_id=systems[i%2]
      p.folder='7'+p.key+p.system_id
      p.input_sha256=stamp(ix*100+i)
      p.output_sha256=stamp(ix*100+i+8)
      p.pw_meshes=[24,20,16,8].map(n=>[n,n,n])
      p.energy_printed=decimal(-80000000000000000n+(i%2?pbe[k]+(ix===2?offset[k]:0n):0n))
    }
    methods[key]={points,systems,plan_id:plans[key],project_version:'0.94.0',created_at:date,
      run_id:String(ix).repeat(12),site_grid_run_id:String(ix+2).repeat(12),
      batch_sha256:stamp(ix),receipt_sha256:stamp(ix+2),registration_sha256:stamp(ix+4),
      evidence_sha256:stamp(ix+6),installation_sha256:stamp(ix+8)}
  }
  const here=methods[start],there=methods[start==='pbe'?'d3':'pbe']
  Object.assign(s,{plan_id:here.plan_id,run_id:here.run_id,registration_sha256:here.registration_sha256,
    project_version:here.project_version})
  s.records.forEach((r,i)=>r.system_id=here.systems[i])
  Object.assign(local,{local:{id:here.site_grid_run_id,created_at:date,evidence_sha256:here.evidence_sha256,
    installation_sha256:here.installation_sha256},points:here.points,receipt_sha256:here.receipt_sha256,batch_sha256:here.batch_sha256})
  const other={id:there.site_grid_run_id,created_at:date,systems:there.systems,batch_sha256:there.batch_sha256}
  const rows=local.rows.map(({key,cutoff_ry,rel_cutoff_ry},i)=>({key,cutoff_ry,rel_cutoff_ry,pbe:value(pbe[i]),
    d3:value(pbe[i]+offset[i]),delta:value(offset[i]),vs_base:value(offset[i]-offset[0])}))
  const changes=local.changes.slice(0,5).map(({from,to,label})=>({from,to,label,
    change:value(offset['abcd'.indexOf(to)]-offset['abcd'.indexOf(from)])}))
  const v={schema:'site-grid-compare-v1',version:currentRelease,kj_mol_per_eh:s.kj_mol_per_eh,
    preview_id:'x'.repeat(32),expires_in:600,receipt_sha256:hash('c'),warnings:['<img src=x>'],methods,rows,changes}
  return {v:structuredClone(v),other,local}
}

check('只列另一方法的项目短号和时间，同前缀可区分，空和失败批次不混用',()=>{
  const entry=(id,selected_plan_id=plans.d3)=>({id,selected_plan_id,updated_at:date,name:'private',direction:'secret'})
  const options=comparisonProjects([entry(pid),entry('8'.repeat(32),plans.pbe),entry(peerID),entry('bad')],pid,plans.pbe)
  assert.deepEqual([...options.others.keys()],[peerID])
  assert.notEqual(options.others.get(peerID).short,options.short)
  assert.doesNotMatch(JSON.stringify([...options.others]),/private|secret/)
  assert.equal(comparisonProjects([],pid,plans.pbe).others.size,0)
  const {other}=sample()
  const req={other_project_id:peerID,plan_id:plans.pbe}
  const result={other_project_id:peerID,plan_id:plans.d3,batches:[other],revision_sha256:hash('e')}
  assert.ok(validOptions(result,req))
  assert.ok(validOptions({...result,batches:[]},req))
  for(const bad of [{plan_id:plans.pbe},{other_project_id:pid},{revision_sha256:'x'},{batches:[other,other]},
    {batches:Array.from({length:9},(_,i)=>({...other,id:String(i).repeat(12)}))},
    ...[{id:'id'},{created_at:'?'},{systems:['s1','s1']},{systems:['s1','../']},{batch_sha256:'?'}].map(x=>({batches:[{...other,...x}]}))])
    assert.ok(!validOptions({...result,...bad},req))
})

check('从任一方法进入均按 D3 减 PBE，正负、零、最末一位及十六份证据可见',()=>{
  const a=sample('pbe'),b=sample('d3')
  for(const {v,local,other} of [a,b]) assert.ok(validComparison(v,local,other))
  const html=comparisonResult(a.v)
  assert.equal(html,comparisonResult(b.v))
  assert.match(html,/δ 在不同网格下有正有负/)
  assert.match(html,/Δ\(PBE-D3\) − Δ\(PBE\)/)
  assert.equal(html.match(/data-sgc-point=/g).length,16)
  assert.equal(html.match(/data-level=/g).length,4)
  assert.ok(html.includes('四层网格点数')&&html.includes('24 × 24 × 24'))
  assert.ok(html.includes('δd − δb')&&html.includes('δd − δc'))
  assert.doesNotMatch(html,/<img|NaN|Infinity|<script/i)
  assert.match(html,/&lt;img/)
  for(const [i,r] of a.v.rows.entries()){
    const row=selectedGrid(a.v,i)
    for(const n of [r.pbe,r.d3,r.delta,r.vs_base])assert.ok(row.includes(n.exact_eh+' Eh'))
    for(const k of ['pbe','d3']) for(const p of a.v.methods[k].points.slice(i*2,i*2+2)){
      assert.ok(row.includes(p.energy_printed))
      assert.ok(html.includes(p.input_sha256)&&html.includes(p.output_sha256))
    }
  }
  assert.equal(a.v.rows[3].delta.exact_eh,'0.0000000000000001')
  assert.ok(selectedGrid(a.v,3).includes('+0.0000000000000001 Eh'))
})

check('零跨度、极小差和全负值保留量纲，不人为加最小条宽',()=>{
  for(const n of [0n,1n,-1n]){
    const {v,local,other}=sample('pbe',Array(4).fill(n))
    assert.ok(validComparison(v,local,other))
    const html=comparisonResult(v)
    const w=n?'50':'0',x=n<0n?'0':'50'
    assert.equal(html.split(`left:${x}%;width:${w}%`).length,5)
    assert.ok(html.includes(n===0n?'都为零':n>0n?'均增大':'均减小'))
    assert.doesNotMatch(html,/NaN|Infinity|已收敛|更稳定/)
  }
})

check('拒绝混批、错方向、重复点、失效许可、摘要与十进制差值冲突',()=>{
  const {v,local,other}=sample()
  for(const replace of [
    x=>x.preview_id=local.preview_id,x=>x.expires_in=601,x=>x.version='0.101.0',x=>x.schema='other',
    x=>x.methods.pbe.run_id='3'.repeat(12),x=>x.methods.d3.plan_id=plans.pbe,x=>x.methods.d3.systems.reverse(),
    x=>x.methods.d3.site_grid_run_id='2'.repeat(12),x=>x.methods.pbe.evidence_sha256=hash('d'),
    x=>x.methods.d3.points[2].role='B',x=>x.methods.d3.points[2].cutoff_ry=500,
    x=>x.methods.d3.points[2].pw_meshes[0][0]++,x=>x.methods.d3.points[2].pw_meshes=[[2,2,2]],x=>x.methods.pbe.points[3].output_sha256=hash('a'),
    x=>x.methods.d3.points[7].energy_printed='-8.0001',x=>x.methods.d3.points[1].evidence_lines.energy=0,
    x=>x.methods.d3.points[4].output_sha256=x.methods.pbe.points[4].output_sha256,
    x=>x.methods.d3.points.pop(),x=>x.rows.reverse(),x=>x.rows[3].delta=value(0n),
    x=>x.rows[0].d3.kj_mol*=1000,x=>x.rows[1].vs_base=value(0n),x=>x.changes[4].change=value(0n),
    x=>x.changes[1].to='b',x=>x.receipt_sha256='?',x=>x.warnings=['\u0000']
  ]){
    const bad=structuredClone(v)
    replace(bad)
    assert.equal(validComparison(bad,local,other),false,String(replace))
  }
})
