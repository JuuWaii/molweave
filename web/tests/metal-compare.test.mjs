import assert from 'node:assert/strict'
import test from 'node:test'
import {compareChoice,reviewPanel,reviewText,validateReview} from '../assets/metal-compare.js'
import {kjMolPerEh} from '../assets/precision.js'
import {currentRelease} from '../assets/releases.js'

const check=(name,fn)=>test('MW_WEB_METAL_COMPARE · '+name,fn)
const sample=(method,gap)=>{
  const id=method==='pbe'?'a':'b'
  return {method,delta_eh:gap,delta_kj_mol:gap*kjMolPerEh,run_id:id.repeat(12),
    created_at:'2026-01-01T13:06:01Z',status:'success',producer_version:'0.108.0',
    record_sha256:id.repeat(64),xyz_sha256:'c'.repeat(64),source_sha256:'d'.repeat(64),
    versions:{pyscf:'2.15.0',libxc:'7',scipy:'1',numpy:'2'},selection:{center:1,donors:[2,5,8,11,14,17]},
    states:[1,5].map((m,i)=>({multiplicity:m,formalism:i?'UKS':'RKS',energy_eh:-10+i*gap,
      spin:m-1,cycles:2,grid_points:250,s2:i*6.01,target_s2:i*6,s2_deviation:i*.01,n_alpha:42+2*i,n_beta:42-2*i})),
    warnings:['<script>invalid</script>'],observations:{occupation_warnings:1,no_openmp:false},
    occupations:[1,5].map((m,i)=>({multiplicity:m,alpha:42+2*i,beta:42-2*i,orbitals:175}))}
}
const response=(first=-.25,last=.125)=>{
  const records=[sample('pbe',first),sample('pbe0',last)]
  return {records,change_eh:last-first,change_kj_mol:(last-first)*kjMolPerEh,
    sign_changed:first*last<0,warnings:[],version:currentRelease,preview_id:'p'.repeat(32),expires_in:600,
    files:['README.txt','index.html','comparison.svg','states.csv','gaps.csv','scf.csv','review.json','structure.xyz','SHA256SUMS']}
}
const rows=response().records,base=rows[1],ids=[base.run_id,rows[0].run_id]
const verify=(v,request=ids)=>{
  const calls=[]
  validateReview({base,rows},request,v,(_,row,r)=>{
    assert.equal(row.run_id,r.run_id)
    calls.push(row.method)
  })
  assert.deepEqual(calls,v.records.map(r=>r.method))
}
check('only other-method successes for this source are offered, and only on explicit selection',()=>{
  const same={...base,run_id:'d'.repeat(12)}
  const bad=['timeout','cancelled','failed'].map(status=>({...rows[0],status}))
  const candidates=[...bad,{...rows[0],source_sha256:'a'.repeat(64)},base,same]
  assert.doesNotMatch(compareChoice(base,candidates),/mc-other/)
  const html=compareChoice(base,[...candidates,rows[0]])
  assert.equal(html.match(/<option /g).length,2)
  assert.ok(html.includes(rows[0].run_id)&&!html.includes(same.run_id))
  assert.doesNotMatch(html,/selected|metalRun|checked/)
})
check('fixed PBE0 minus PBE, both rows verified even for reverse choices, no identifiers in pasted cells',()=>{
  const v=response()
  verify(v)
  const html=reviewPanel(v,base),tsv=reviewText(v)
  assert.match(html,/符号相反/)
  assert.match(html,/自旋污染/)
  assert.match(html,/metalDownload" disabled/)
  assert.doesNotMatch(html,/<script>|checked|metalRun/)
  assert.match(tsv,/方法\tPBE\tPBE0/)
  assert.match(tsv,/Δ\(PBE0\) − Δ\(PBE\) = 0\.375 Eh/)
  assert.ok(!tsv.includes(base.run_id)&&!tsv.includes(v.preview_id))
  v.records=[base]
  v.sign_changed=v.change_eh=v.change_kj_mol=null
  verify(v,[base.run_id])
  assert.doesNotMatch(reviewText(v)+reviewPanel(v,base),/Δ\(PBE0\) − Δ\(PBE\)|符号相反/)
  assert.throws(()=>verify({...v,sign_changed:false},[base.run_id]))
})
check('zero, near zero and same-sign pairs use one signed scale without invented sign changes',()=>{
  for(const [x,y] of [[0,0],[0,-.125],[-.125,0],[1e-9,2e-9],[.25,-.5],[-.375,-.125]]){
    const v=response(x,y),html=reviewPanel(v,base)
    verify(v)
    assert.equal(html.includes('恰为零'),x===0||y===0)
    assert.equal(html.includes('符号相反'),x*y<0)
    assert.ok(html.includes(String(v.change_kj_mol)))
    assert.doesNotMatch(html,/NaN|Infinity|undefined/)
    const bars=[...html.matchAll(/rect x="([^"]+)" y="3" width="([^"]+)" height="12" fill=/g)]
    assert.equal(bars.length,2)
    for(const [i,[,left,w]] of bars.entries()) {
      const n=[x,y][i]
      assert.equal(Number(w)===0,n===0)
      assert.equal(Number(left)<101,n<0)
      assert.ok(Number(left)+Number(w)<=201)
    }
  }
})
check('fail closed for stale, substituted, reversed, inconsistent, or unsafe data',()=>{
  for(const change of [v=>v.records.pop(),v=>v.records.reverse(),v=>v.records[1].run_id=ids[1],
    v=>v.records[0].run_id='c'.repeat(12),v=>v.records[1].record_sha256='f'.repeat(64),
    v=>v.records[0].method='pbe0',v=>v.records[0].versions.numpy='3',v=>v.records[0].states[0].grid_points++,
    v=>v.records[1].occupations.reverse(),v=>v.records[0].occupations[1].alpha++,v=>v.records[1].occupations[0].orbitals=0,
    v=>v.records[0].observations.occupation_warnings=-1,v=>v.change_eh*=-1,v=>v.change_kj_mol+=1e-9,
    v=>v.sign_changed=false,v=>v.files.push('unsafe.sh'),v=>v.files[1]='../index.html',
    v=>v.version='1.0.0',v=>v.records[0].producer_version='0.107.0',v=>v.preview_id='',v=>v.expires_in=601]){
    const v=response()
    change(v)
    assert.throws(()=>verify(v))
  }
  assert.throws(()=>verify(response(),[ids[0],ids[0]]))
})
