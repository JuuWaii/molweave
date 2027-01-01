import test from 'node:test'
import assert from 'node:assert/strict'
import neb from './path-neb.cjs'
import peak from './path-curvature.cjs'
import descent from './path-descent.cjs'
import { descentStage, descentEntry, validDescentPlan, validDescent } from '../assets/path-descent.js'
import { plan, progressLine, descentView } from '../assets/path-descent-view.js'
import { previewDeparture } from '../assets/preview-leave.js'

const atoms=Array.from('HOOH',(element,i)=>({index:i+1,element,x:i,y:i%2,z:i*.15}))
const seed={ready:true,atoms:[1,2,3,4],images:5,atoms_count:4,frames:Array.from({length:5},(_,i)=>
  ({atoms:atoms.map(a=>a.index===4?{...a,z:a.z+i*.2}:a),dihedral_deg:i*20}))}
const band=neb.fixture(seed),p=peak.fixture(band),result=descent.fixture(band,p)
const input={kind:'xyz',images:5},id='z'.repeat(32),curvature='p'.repeat(32)
const stage=descentStage(input,id,curvature,band,p)
const permit={preview_id:'b'.repeat(32),expires_in:600}
const offer={...permit,config:result.config,reason:'',runnable:true}
const valid=r=>validDescent({...permit,result:r},band,p,result.config)
const tamper=mutate=>{
  const r=structuredClone(result)
  mutate(r,r.sides[0],r.sides[0].trajectory[0])
  assert.equal(valid(r),false,String(mutate))
}

test('MW_WEB_PATH_DESCENT · strict candidate, descending probes and source-specific grant only',()=>{
  assert.match(descentEntry(p,false),/pcr-descent/)
  assert.doesNotMatch(descentEntry(p,false),/pcr-reopen/)
  assert.match(descentEntry(p,true),/pcr-reopen/)
  for(const bad of [peak.weak(p),{...p,candidate:false},{...p,mode_index:2},{...p,probe_log_sha256:null},
    {...p,sides:p.sides.slice().reverse()},...['energy_eh','outward_slope_eh_angstrom','delta_kj_mol'].map(k=>
      ({...p,sides:[{...p.sides[0],[k]:0},p.sides[1]]}))]) {
    assert.doesNotMatch(descentEntry(bad,true),/button/)
    assert.equal(validDescentPlan(offer,bad),false)
  }
  assert.deepEqual(stage.request,{input,neb_task_id:id,curvature_task_id:curvature})
  assert.ok(stage.validPlan(offer,seed))
  assert.ok(!stage.validPlan(offer,{...seed,atoms:[1,3,2,4]}))
  assert.ok(!stage.validResult({...permit,result},{...seed,atoms:[]},result.config))
  for(const field of ['probe','neb','curvature']) for(const kind of ['log','input']) {
    const config={...result.config,[field+'_'+kind+'_sha256']:'d'.repeat(64)}
    assert.ok(!validDescentPlan({...offer,config},p))
  }
  for(const expires_in of [0,601,2.3]) assert.ok(!validDescentPlan({...offer,expires_in},p))
  const off={config:result.config,runnable:false,reason:'无引擎 <x>',preview_id:null,expires_in:0}
  assert.ok(validDescentPlan(off,p))
  assert.doesNotMatch(plan(off,p),/pd-start|<x>/)
  assert.match(plan(off,p),/无引擎/)
  assert.match(plan(offer,p),/id="pd-start"[^>]*disabled/)
  assert.ok(!validDescentPlan({...off,...permit},p))
})

test('MW_WEB_PATH_DESCENT · progress stays with this job and within budget',()=>{
  const j={task_id:id,status:'running',message:'<unsafe>',progress:{phase:'negative',step:3,evaluations:7,max_force_eh_bohr:.002}}
  assert.doesNotMatch(progressLine(j),/<unsafe>/)
  assert.match(progressLine(j),/负侧.*7 次/)
  assert.ok(stage.validJob(j,id,result.config))
  assert.ok(!stage.validJob(j,curvature,result.config))
  for(const change of [{step:241},{evaluations:963},{phase:'center'},{max_force_eh_bohr:-1},{step:1.1}])
    assert.ok(!stage.validJob({...j,progress:{...j.progress,...change}},id,result.config))
})

test('MW_WEB_PATH_DESCENT · preserve both assignments, unresolved and unconverged evidence',()=>{
  for(const order of ['AB','BA',null]) {
    const r=descent.fixture(band,p,order)
    assert.ok(valid(r))
    const html=descentView(r,seed,100)
    if(order) assert.ok(html.includes('负侧 → '+order[0]+'，正侧 → '+order[1]+'　符合'))
    else assert.match(html,/落点过近/)
    assert.match(html,/id="pd-save"[^>]*disabled/)
    assert.match(html,/未做 IRC/)
    assert.match(html,/二面角差/)
    assert.match(html,/末态减参照/)
  }
  const r=descent.fixture(band,p,null)
  r.sides[0].converged=false
  r.sides[0].trajectory.at(-1).max_force_eh_bohr=.01
  r.sides[0].reason=r.verdict=r.reasons[0]='<未知>'
  assert.ok(valid(r))
  const html=descentView(r,{...seed,atoms:[]},100)
  assert.match(html,/未收敛/)
  assert.match(html,/未指定二面角/)
  assert.doesNotMatch(html,/二面角差|<未知>/)
})

test('MW_WEB_PATH_DESCENT · no receipt for swapped probes, incomplete logs, altered readings or contradictory pairing',()=>{
  for(const change of [
    r=>{r.sides.reverse()},r=>{r.references.reverse()},r=>{r.references[1].energy_eh+=1},
    r=>{r.peak_energy_eh+=.01},r=>{r.assignment='AB'},r=>{r.pairings[0].matched=true},
    r=>{r.reference_rmsd_angstrom=.01},r=>{r.landing_rmsd_angstrom=0},r=>{r.evaluations++},
    r=>{r.config.max_force_eh_bohr=.01},r=>{r.config.timeout_s++},r=>{r.config.engine='other'},
    (_,s)=>{s.converged=false},(_,s)=>{s.trajectory.pop()},(_,s)=>{s.log_sha256='x'},
    (_,s)=>{s.comparisons[1].similar=false},(_,s)=>{s.comparisons[0].energy_difference_kj_mol+=.01},
    (_,s)=>{s.trajectory[1].evaluation=1},(_,s)=>{s.trajectory.at(-1).max_force_eh_bohr=.01},
    (_,s,f)=>{f.atoms[1].x+=.5},(_,s,f)=>{f.energy_eh=NaN},(_,s,f)=>{f.delta_kj_mol*=-1},
    (_,s,f)=>{f.atoms.reverse()},(_,s,f)=>{f.max_force_eh_bohr=-1}
  ]) tamper(change)
})

test('MW_WEB_PATH_DESCENT · only a tiny revocation may outlive the dialog on pagehide',()=>{
  const d=previewDeparture(),body=JSON.stringify({preview_id:id})
  assert.ok(!d.keep(stage.base+'revoke',body))
  d.hide(()=>{
    assert.ok(d.keep(stage.base+'revoke',body))
    for(const path of ['prepare','start','status','cancel','review','download','revoke?']) assert.ok(!d.keep(stage.base+path,body))
    assert.ok(!d.keep(stage.base+'revoke',JSON.stringify({...stage.request,preview_id:id})))
  })
})
