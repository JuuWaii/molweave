import test from 'node:test'
import assert from 'node:assert/strict'
import neb from './path-neb.cjs'
import peak from './path-curvature.cjs'
import descent from './path-descent.cjs'
import minima from './path-minima.cjs'
import { minimaStage, minimaEntry, validMinima, validMinimaPlan } from '../assets/path-minima.js'
import { plan, progressLine, modeRead, modeFilters, minimaView } from '../assets/path-minima-view.js'
import { descentView } from '../assets/path-descent-view.js'
import { previewDeparture } from '../assets/preview-leave.js'

// Synthetic browser-side guards, not numerical evidence.
const atoms=Array.from('HOOH',(element,i)=>({index:i+1,element,x:i,y:i%2,z:i*.15}))
const seed={ready:true,atoms:[1,2,3,4],images:5,atoms_count:4,frames:Array.from({length:5},(_,i)=>
  ({atoms:atoms.map(a=>a.index===4?{...a,z:a.z+i*.2}:a),dihedral_deg:i*20}))}
const band=neb.fixture(seed),p=peak.fixture(band),d=descent.fixture(band,p)
const result=minima.fixture(d)
const input={kind:'xyz',images:5},nebID='n'.repeat(32),peakID='p'.repeat(32),sideID='d'.repeat(32)
const stage=minimaStage(input,nebID,peakID,sideID,d)
const permit={preview_id:'b'.repeat(32),expires_in:600}
const offer={...permit,config:result.config,reason:'',runnable:true}

test('MW_WEB_PATH_MINIMA · only two converged local sides enable a new, independent request',()=>{
  assert.deepEqual(stage.request,{input,neb_task_id:nebID,curvature_task_id:peakID,descent_task_id:sideID})
  assert.doesNotMatch(descentView(d,seed,100),/pd-minima|pd-reopen/)
  assert.doesNotMatch(minimaEntry(d,false),/pd-reopen/)
  assert.match(minimaEntry(d,true),/pd-reopen/)
  for(const i of [0,1]) for(const change of [{converged:false},{log_sha256:''},{input_sha256:null}]) {
    const bad=structuredClone(d)
    Object.assign(bad.sides[i],change)
    assert.doesNotMatch(minimaEntry(bad,true),/button/)
    assert.ok(!validMinimaPlan(offer,bad))
  }
  assert.ok(stage.validPlan(offer))
  assert.match(plan(offer,d),/id="pm-start"[^>]*disabled/)
  const off={...offer,runnable:false,reason:'无引擎 <x>',preview_id:null,expires_in:0}
  assert.ok(validMinimaPlan(off,d))
  assert.doesNotMatch(plan(off,d),/pm-start|<x>/)
  for(const v of [{...off,...permit},{...offer,preview_id:''},{...offer,expires_in:601},{...offer,expires_in:0}])
    assert.ok(!validMinimaPlan(v,d))
  for(const change of [{steps_angstrom:[.01,.005]},{descent_log_sha256:offer.config.descent_log_sha256.slice().reverse()},
    {descent_input_sha256:[]},{assignment:'AB'},{last_steps:[3,2]},{probe_input_sha256:''},{engine:'X'},{timeout_s:0},
    {threads:2},{max_log_bytes_per_side:0},{max_evaluations_per_side:48},{max_evaluations:96},{soft_cm1:0},
    {min_overlap:.9},{min_separation_cm1:0},{center_energy_tolerance_eh:1e-5},{absolute_tolerance_cm1:10}])
    assert.ok(!validMinimaPlan({...offer,config:{...offer.config,...change}},d),JSON.stringify(change))
})

test('MW_WEB_PATH_MINIMA · per-side progress and exact same-origin departure',()=>{
  const j={task_id:nebID,status:'running',message:'<bad>',progress:{phase:'positive',evaluations:51,side_evaluations:2}}
  assert.match(progressLine(j),/正侧.*51.*2 次/)
  assert.doesNotMatch(progressLine(j),/<bad>/)
  assert.ok(stage.validJob(j,nebID,result.config))
  assert.ok(!stage.validJob(j,peakID,result.config))
  for(const change of [{phase:'probe'},{side_evaluations:-1},{side_evaluations:50},{evaluations:1},{evaluations:99}])
    assert.ok(!stage.validJob({...j,progress:{...j.progress,...change}},nebID,result.config))
  const depart=previewDeparture(),body=JSON.stringify({preview_id:nebID})
  assert.ok(!depart.keep(stage.base+'revoke',body))
  depart.hide(()=>{
    assert.ok(depart.keep(stage.base+'revoke',body))
    for(const k of ['start','prepare','review','download','cancel','status','revoke?']) assert.ok(!depart.keep(stage.base+k,body))
    assert.ok(!depart.keep(stage.base+'revoke',JSON.stringify({...stage.request,preview_id:nebID})))
  })
})

test('MW_WEB_PATH_MINIMA · pairing is independent of curvature and numerical sign',()=>{
  for(const order of ['AB','BA',null]) {
    const parent=descent.fixture(band,p,order)
    assert.match(minimaEntry(parent,false),/pd-minima/)
    for(const issue of ['','soft','negative']) {
      const r=minima.fixture(parent,issue)
      assert.ok(validMinima({...permit,result:r},parent,r.config))
      assert.equal(r.both_positive,!issue)
      r.verdict='<unsafe>'
      const html=minimaView(r,seed,100)
      assert.doesNotMatch(html,/<unsafe>/)
      assert.match(html,/id="pm-save"[^>]*disabled/)
      assert.match(html,/未做 IRC/)
      if(order) assert.ok(html.includes('负侧 · 接近 '+order[0])&&html.includes('正侧 · 接近 '+order[1]))
      else assert.match(html,/配对仍未确定/)
      const modes=r.sides[1].modes
      assert.match(modeRead(modes[1]),/组 2–3.*子空间/)
      assert.doesNotMatch(modeRead(modes[1]),/绝对重合/)
      if(issue==='soft') assert.match(modeRead(modes[0]),/软模/)
      if(issue==='negative') assert.match(modeRead(modes[0]),/虚频/)
    }
  }
})

test('MW_WEB_PATH_MINIMA · reject a changed center, partial proof, malformed vector or inconsistent group',()=>{
  const valid=r=>stage.validResult({...permit,result:r},seed,result.config)
  assert.ok(valid(result))
  for(const mutate of [
    r=>r.sides.reverse(),r=>r.sides.pop(),r=>r.evaluations++,r=>r.versions.tblite='x',r=>r.config.max_log_bytes_per_side++,
    r=>r.masses_amu[1]=0,r=>r.matched=false,r=>r.both_positive=false,r=>r.assignment='AB',
    (_,s)=>s.reference='B',(_,s)=>s.atoms[0].z+=1,(_,s)=>s.step++,(_,s)=>s.energy_eh+=1e-5,(_,s)=>s.source_energy_eh+=1,
    (_,s)=>s.gradient_difference_eh_bohr=.001,(_,s)=>s.max_force_eh_bohr=1,(_,s)=>s.rigid_modes=5,(_,s)=>s.modes.pop(),
    (_,s)=>s.lowest_cm1.reverse(),(_,s)=>s.log_sha256='',(_,s)=>s.soft_counts[1]++,(_,s)=>s.status='uncertain',
    (_,s)=>s.modes[1].group=[2,2],(_,s)=>s.modes[1].overlap=.96,(_,s,m)=>m.overlap=.2,(_,s,m)=>m.frequency_cm1=NaN,
    (_,s,m)=>m.coarse_cm1+=.001,(_,s,m)=>m.vector.pop(),(_,s,m)=>m.coarse_vector[0][1]=4,(_,s,m)=>m.index++
  ]) {
    const r=structuredClone(result),side=r.sides[1]
    mutate(r,side,side.modes[0])
    assert.equal(valid(r),false,String(mutate))
  }
})

test('MW_WEB_PATH_MINIMA · a long spectrum can be read by ordinal even when all modes agree',()=>{
  const modes=Array.from({length:91},(_,i)=>({index:i+1,status:'positive'}))
  assert.deepEqual([...modeFilters(modes.slice(0,12)).keys()],[''])
  const sets=modeFilters(modes)
  assert.equal(sets.get('from-85').rows.length,7)
  assert.deepEqual([...sets.values()].slice(1).flatMap(v=>v.rows),modes)
  modes[1].status='negative'
  modes[12].status='uncertain'
  const varied=modeFilters(modes)
  assert.equal(varied.get('negative').rows[0].index,2)
  assert.equal(varied.get('uncertain').rows[0].index,13)
  assert.equal(varied.get('positive').rows.length,89)
  assert.equal(varied.get('from-13').rows[0].index,13)
})
