// Synthetic display contracts. No physical values in this file come from a user project.
import test from 'node:test'
import assert from 'node:assert/strict'
import { validPage, otherQuery, pairMatches } from '../assets/xtb-pair.js'
import { pairReport } from '../assets/xtb-pair-view.js'

function record(n) {
  return {project_id:'1'.repeat(32),plan_id:'xtb-gfn2',updated_at:'t'+n,name:'water <strong>demo</strong>',
    formula:'H2O',recorded_at:'time'+n,atom_count:3,linear:false,charge:0,multiplicity:1,
    geometry_sha256:'b'.repeat(64),reason:'',run_id:n.toString(16).padStart(12,'0')}
}
function fixture() {
  const r={...record(1),source_run_id:'a'.repeat(12),energy_eh:-5,masses_amu:[16,1,1],
    modes:[300,800,1800].map((f,i)=>({index:i+1,frequency_cm1:f,check_frequency_cm1:f+1,uncertain:false,
      issues:[],zpe_kj_mol:i+1,s_j_mol_k:1}))}
  const b={...record(2),project_id:'2'.repeat(32)}
  const q={run_id:r.run_id,plan_id:r.plan_id,updated_at:r.updated_at,temperature_k:300,pressure_kpa:100,
    symmetry_number:1,other:otherQuery(b,2)}
  const side=(entry,sigma)=>({ready:true,linear:false,atom_count:3,modes:structuredClone(r.modes),
    atoms:r.masses_amu.map((mass_amu,i)=>({index:i+1,element:i?'H':'O',xyz_angstrom:[0,i,0],mass_amu})),
    conditions:{temperature_k:300,pressure_kpa:100,symmetry_number:sigma},blockers:[],warnings:[],totals:{},
    source:{...entry,energy_eh:-5,medium:'gas',source_run_id:r.source_run_id,source_sha256:'3'.repeat(64),
      method:'GFN2-xTB',source_precision:'tight'}})
  const rows='model_eh model zpe model_zpe u model_u h model_h s minus_ts g model_g'.split(' ').map(key=>({
    key,label:key,unit:key==='model_eh'?'Eh':key==='s'?'J/(mol·K)':'kJ/mol',a:-5,b:-5,delta:0}))
  const v={direction:'B-A',ready:true,formula:'H2O',eh_to_kj_mol:2625.5,identical_geometry:true,warnings:[],
    blockers:[],a:side(r,1),b:side(b,2),rows,preview_id:'k'.repeat(32),expires_in:600}
  return {r,b,q,v}
}

test('MW_WEB_XTB_PAIR | list identity includes project and run, no implicit record or σ',()=>{
  const a=record(1),items=Array.from({length:30},(_,i)=>record(i+2))
  const page={total:31,items,limit:30,offset:0,formula:a.formula,skipped:0}
  const check=v=>validPage(v,0,a.project_id,a.run_id)
  assert.ok(check(page))
  assert.ok(!check({...page,limit:31}))
  assert.ok(!check({...page,total:8193}))
  assert.ok(!check({...page,items:[a,...items.slice(1)]}))
  assert.ok(!check({...page,items:[items[1],...items.slice(1)]}))
  assert.ok(validPage({...page,offset:30,items:[{...a,project_id:'9'.repeat(32)}]},30,a.project_id,a.run_id))
  assert.ok(!check({...page,items:[...items,a]}))
  assert.throws(()=>otherQuery(null,1))
  assert.throws(()=>otherQuery({...items[0],reason:'blocked'},1))
  for(const n of [undefined,false,0,-1,1.2,NaN,121,Infinity,'1']) assert.throws(()=>otherQuery(items[0],n))
  assert.throws(()=>otherQuery({...items[0],linear:true},3))
  assert.deepEqual(Object.keys(otherQuery(items[0],2)),['project_id','plan_id','run_id','updated_at','geometry_sha256','symmetry_number'])
})

test('MW_WEB_XTB_PAIR | cross-record, conditional and malformed views are not a report',()=>{
  const {v,q,r,b}=fixture()
  assert.ok(pairMatches(v,q,r,b))
  for(const edit of [x=>x.direction='A-B',x=>x.a.conditions.pressure_kpa++,x=>x.b.conditions.temperature_k++,
    x=>x.b.conditions.symmetry_number--,x=>x.a.source.run_id='f'.repeat(12),x=>x.b.source.geometry_sha256='a'.repeat(64),
    x=>x.a.atoms[0].mass_amu++,x=>x.b.atoms[0].xyz_angstrom[2]=NaN,x=>x.a.modes[0].frequency_cm1++,
    x=>x.b.modes[0].check_frequency_cm1=50,x=>x.b.modes[0].uncertain=true,x=>x.b.ready=false,x=>x.a.preview_id=v.preview_id,
    x=>x.rows.reverse(),x=>x.rows.pop(),x=>x.rows[0].unit='kcal/mol',x=>x.rows[1].delta=Infinity,x=>x.preview_id='']) {
    const other=structuredClone(v)
    edit(other)
    assert.ok(!pairMatches(other,q,r,b),String(edit))
  }
})

test('MW_WEB_XTB_PAIR | zero span, signed sub-display changes, escaping and blocked diagnostics',()=>{
  const {v,q,r,b}=fixture()
  const show=()=>pairReport(v,'<title>','<user>')
  assert.doesNotMatch(show(),/NaN|Infinity|<title>|<user>/)
  assert.match(show(),/不能视为发现了新构型/)
  v.rows.at(-1).delta=-1e-11
  v.rows[1].delta=1e-11
  assert.match(show(),/-1\.000000e-11/)
  assert.match(show(),/\+1\.000000e-11/)
  Object.assign(v,{ready:false,rows:[],preview_id:null,blockers:['<blocked>']})
  Object.assign(v.b,{ready:false,totals:null,blockers:['需复核 B']})
  Object.assign(v.b.modes[0],{frequency_cm1:-1,issues:['虚频'],uncertain:true})
  assert.ok(pairMatches(v,q,r,b))
  assert.match(show(),/&lt;blocked&gt;/)
  assert.match(show(),/虚频/)
  assert.doesNotMatch(show(),/id="xt-confirm"|xtbPairDownload|id="xp-g"/)
})
