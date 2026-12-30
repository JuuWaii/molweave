import test from 'node:test'
import assert from 'node:assert/strict'
import {gridPlan,gridResult,gridFiles,validGrid,matchesFiles} from '../assets/site-grid.js'
import {siteResult} from '../assets/site-energy.js'
import {example,hash} from './site-report-fixture.mjs'

const check=(name,f)=>test('MW_WEB_SITE_GRID · '+name,f)
const delta=(exact_eh='0',eh=Number(exact_eh))=>({exact_eh,eh,ev:eh*27.211386245981,kj_mol:eh*2625.49964})
const pairs=[['a',500,60],['b',750,60],['c',500,85],['d',750,85]]
function fixture(){
  const original=example(true).v.result
  const points=pairs.flatMap(([key,cutoff_ry,rel_cutoff_ry],i)=>original.records.map(({role,system_id},j)=>({
    key,cutoff_ry,rel_cutoff_ry,role,system_id,folder:'7'+key+system_id,input_sha256:hash(String(i*2+j))
  })))
  const preview={source:structuredClone(original),points,batch_sha256:hash('d'),preview_id:'a'.repeat(32),expires_in:600,
    command:'cp2k -i deck.inp -o run.out',warnings:['<img src=x>']}
  const result=structuredClone(preview)
  result.preview_id='b'.repeat(32)
  result.archive_sha256=hash('b')
  result.baseline_repeat={A:delta('-2'),B:delta('-2')}
  result.receipt_sha256=hash('e')
  for(const [i,p] of result.points.entries()) Object.assign(p,{
    output_sha256:hash(String(i)),energy_printed:i%2===0?'-8.0':['-8.0','-7.99','-8.01','-7.9999999999999999'][i>>1],
    scf_steps:3,evidence_lines:{energy:101,scf:100,forces:110,cutoff:20,rel_cutoff:21,k_mesh:22,eps_scf:25,electrons:26},
    orbitals:{electrons:8,occupied:4,molecular:4,functions:9,independent:9},forces_sha256:hash('7'),max_force:0.001,max_atoms:[2]})
  result.rows=pairs.map(([key,cutoff_ry,rel_cutoff_ry],i)=>{
    const d=['0','0.01','-0.01','1E-16'][i]
    return {key,cutoff_ry,rel_cutoff_ry,delta:delta(d),vs_base:delta(d)}
  })
  result.changes=['ab','ac','bd','cd','ad','originala'].map((id,i)=>({
    from:id.slice(0,-1),to:id.at(-1),label:'参数 & 方向',
    change:delta(['0.01','-0.01','-0.0099999999999999','0.0100000000000001','1E-16','0'][i])
  }))
  return {original,preview,result}
}

check('限定原项目双角色、同一运行、标准 500/60 和四档目录',()=>{
  const {original,preview}=fixture()
  assert.doesNotMatch(siteResult(null,original),/siteGrid/)
  assert.ok(validGrid(preview,original))
  const plan=gridPlan(preview)
  for(const p of preview.points) assert.ok(plan.includes(p.folder))
  assert.match(plan,/cp2k -i deck\.inp -o run\.out/)
  assert.doesNotMatch(plan,/<img|checked|<script|href=/)
  for(const alter of [v=>v.command+=' --x',v=>v.preview_id='',v=>v.expires_in=601,
    v=>v.source.records.reverse(),v=>v.source.records[1].output_sha256=hash('a'),
    v=>v.source.run_id='other',v=>v.source.k_mesh[1]=3,v=>v.source.controls.eps_scf=1e-9,
    v=>v.points.pop(),v=>v.points.reverse(),v=>v.points[2].folder='7as1',
    v=>v.points[4].role='B',v=>v.points[7].rel_cutoff_ry=60,v=>v.points[0].cutoff_ry=750]){
    const x=structuredClone(preview)
    alter(x)
    assert.equal(validGrid(x,original),false,String(alter))
  }
})

check('核对带符号原打印精度、复算偏差和五个网格变化，不用显示值相减',()=>{
  const {result:v,original:o,preview:p}=fixture()
  assert.ok(validGrid(v,o,p))
  assert.ok(matchesFiles(v,{archive:hash('b')}))
  assert.ok(!matchesFiles(v,{archive:hash('c')}))
  assert.equal(Number(v.points[7].energy_printed),Number(v.points[6].energy_printed))
  const view=gridResult(v)
  assert.match(view,/\+1E-16 Eh/)
  assert.match(view,/-0\.01 Eh/)
  assert.match(view,/− Δb/)
  assert.match(view,/原子 2/)
  assert.equal(view.match(/data-grid-point/g).length,8)
  assert.doesNotMatch(view,/NaN|undefined|Infinity|<img|<script/)
  for(const alter of [t=>t.batch_sha256=hash('a'),t=>t.baseline_repeat.A=delta('1'),t=>t.receipt_sha256='',t=>t.preview_id=p.preview_id,
    t=>t.points[0].max_atoms=[3],t=>delete t.points[5].evidence_lines.forces,t=>t.points[3].max_force=-1,
    t=>t.points[0].scf_steps=0,t=>t.points[0].input_sha256=hash('e'),t=>t.points[3].output_sha256='bad',
    t=>t.points[1].energy_printed='-8.00001',t=>t.points[1].energy_printed='NaN',t=>t.rows.reverse(),
    t=>t.rows[2].delta.kj_mol*=1000,t=>t.rows[3].delta=delta(),t=>t.rows[1].vs_base=delta('-0.01'),
    t=>t.changes.pop(),t=>t.changes[1].from='d',t=>t.changes[4].change=delta('0'),t=>t.changes[5].change=delta('1E-16')]){
    const altered=structuredClone(v)
    alter(altered)
    assert.equal(validGrid(altered,o,p),false,String(alter))
  }
  v.points.forEach(t=>{t.energy_printed='-8'})
  v.rows.forEach(r=>{r.delta=delta();r.vs_base=delta()})
  v.changes.forEach(c=>{c.change=delta()})
  assert.ok(validGrid(v,o,p))
  assert.doesNotMatch(gridResult(v),/NaN|Infinity/)
})

check('只选 16 件固定相对路径，不泄漏根名或额外文件，严格区分文件夹和 ZIP 上限',()=>{
  const {points}=fixture().preview
  const single={size:12*1024*1024}
  assert.equal(gridFiles([single],false,points).entries[0][0],'archive')
  for(const files of [[],[{size:0}],[single,single],[{size:single.size+1}]]){
    assert.throws(()=>gridFiles(files,false,points))
  }
  const files=points.flatMap(p=>['deck.inp','run.out'].map(name=>({name,size:2048,webkitRelativePath:'本机文件/'+p.folder+'/'+name})))
  const extra={name:'run.out',size:2000,webkitRelativePath:'本机文件/子目录/7as1/run.out'}
  const s=gridFiles([extra,...files.slice().reverse()],true,points)
  assert.equal(s.ignored,1)
  assert.equal(s.entries.length,16)
  assert.deepEqual(s.entries.map(([k])=>k),files.map(f=>f.webkitRelativePath.slice(5)))
  assert.ok(s.entries.every(([,f],i)=>f===files[i]))
  for(const bad of [files.slice(1),[...files,files[0]],[{...files[0],size:65537},...files.slice(1)],
    [{...files[0],webkitRelativePath:'other/7as1/deck.inp'},...files.slice(1)],
    files.map(f=>f.name==='run.out'?{...f,size:2097152}:f)]) assert.throws(()=>gridFiles(bad,true,points))
})
