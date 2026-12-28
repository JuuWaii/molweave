// Synthetic records test transport/selection semantics only, not a solver.
import assert from 'node:assert/strict'
import test from 'node:test'
import { draftXYZ } from '../assets/scene.js'
import { digest } from '../assets/precision.js'
import { modeCounts } from '../assets/vibrations.js'
import { sourceQuery, comparisonQuery, verifySource, verifyComparison, verifyMotion } from '../assets/isotopes.js'
import { choices, validSelection, replaceMass, partitions, matching, editFooter, readShell, detail, motion,
  nearest, distribution, extent, position, largest } from '../assets/isotope-view.js'

const xyz='3\nsynthetic <svg> &\nO -1 0 0\nC 0 0 0\nO 1 0 0\n'
const geometry_sha256=await digest(xyz)
const isotope='C-13',code={atom:2,isotope},plan_id='xtb-gfn2'
const boot={version:'0.53.0'}
function fixture() {
  const common={system_id:'s1',method:'GFN2-xTB',charge:0,multiplicity:1,atom_count:3,basis:'test',
    status:'success',plan_id,electronic_converged:true,timeout:600,force_threshold_eh_bohr:.0005,max_force_eh_bohr:.0004}
  const origin={...common,engine:'xtb-relax',source:'xtb-relax',calculation_plan_id:'xtb-relax',optimizer:'L-BFGS',
    termination:'converged',geometry_converged:true,run_id:'a'.repeat(12),relaxed_sha256:geometry_sha256,
    steps:0,max_steps:80,evaluations:1,max_evaluations:161,initial_energy_eh:-1,final_energy_eh:-1,
    delta_kj_mol:0,initial_max_force_eh_bohr:.0004,history:[{step:0,energy_eh:-1,max_force_eh_bohr:.0004}]}
  const modes=[[-40,-41],[600,601],[600,601],[1400,1440]].map(([f,g],i)=>({index:i+1,frequency_cm1:f,
    check_frequency_cm1:g,delta_cm1:Math.abs(f-g),uncertain:i===0||i===3}))
  const r={...common,engine:'xtb-frequencies',source:'xtb-frequencies',calculation_plan_id:'xtb-frequencies',
    source_run_id:origin.run_id,geometry_sha256,source_max_force_eh_bohr:.0004,evaluations:37,max_evaluations:37,
    steps_angstrom:[.005,.01],energy_eh:-1,termination:'completed',run_id:'b'.repeat(12),linear:true,rigid_modes:5,
    modes,...modeCounts(modes),masses_amu:[15.999,12.011,15.999],hessian_sha256:'1'.repeat(64),
    input_sha256:'2'.repeat(64),output_sha256:'3'.repeat(64)}
  const p={id:'example',updated_at:'2026-12-01T00:00:00Z',selected_plan_id:plan_id,systems:[common],
    structures:[draftXYZ(xyz)],results:[origin,r]}
  const q=sourceQuery(p,r)
  const group={masses_amu:r.masses_amu.slice(),substitutions:[],center_of_mass_angstrom:[0,0,0],...modeCounts(modes),
    modes:modes.map((row,i)=>({...row,nearby:i===1?[3]:i===2?[2]:[],displacements:[[-1,0,0],[0,0,0],[1,0,0]]}))}
  const s={...r,...q,project_id:p.id,version:boot.version,source_version:'0.52.0',source_precision:'standard',
    elements:['O','C','O'],xyz,source_sha256:'4'.repeat(64),tblite_version:'0.8.0',
    isotopes:{C:[{isotope:'C-12',mass_amu:12},{isotope,mass_amu:13.00335483507}],
      O:[{isotope:'O-16',mass_amu:15.99491461957},{isotope:'O-17',mass_amu:16.9991317565},{isotope:'O-18',mass_amu:17.99915961286}]},
    baseline:group,warnings:['<img src=bad>']}
  const c=comparisonQuery(q,s,[],[code])
  const v=structuredClone({...s,a:structuredClone(group),b:{...structuredClone(group),substitutions:[code],masses_amu:[15.999,13.00335483507,15.999]},
    preview_id:'x'.repeat(32),expires_in:600})
  return {p,r,q,s,c,v}
}

test('isotopes: only verified frequencies from this project and the original geometry, masses and double-step evidence',async()=>{
  const {p,r,s,q}=fixture()
  assert.deepEqual(q,{run_id:r.run_id,plan_id,updated_at:p.updated_at})
  const g=await verifySource(p,r,boot,s)
  assert.equal(g.atoms.length,3)
  assert.throws(()=>sourceQuery({...p,results:[...p.results,r]},r))
  assert.throws(()=>sourceQuery({...p,selected_plan_id:'other'},r))
  for(const changes of [{updated_at:'other'},{run_id:'a'.repeat(12)},{project_id:'other'},{version:'a'},
    {source_sha256:'x'},{source_run_id:'other'},{hessian_sha256:s.geometry_sha256},{xyz:xyz+' '},
    {geometry_sha256:s.hessian_sha256},{input_sha256:s.output_sha256},{output_sha256:s.input_sha256},
    {steps_angstrom:[.005,.02]},{elements:['O','O','C']},{linear:false},{masses_amu:[16,12,16]},
    {isotopes:{...s.isotopes,C:[s.isotopes.C[0],{isotope,mass_amu:13}]}},{isotopes:{...s.isotopes,X:[]}},
    {isotopes:{...s.isotopes,O:[]}}, {max_force_eh_bohr:1},{baseline:null}])
    await assert.rejects(verifySource(p,r,boot,{...s,...changes}))
})

test('isotopes: group changes stay independent, exact, sorted and typed; no guessed fragments',()=>{
  const {s,q}=fixture()
  assert.deepEqual(choices(s),['C','O'])
  const oxygen=replaceMass(s,[],[3,1],'O-18')
  assert.deepEqual(oxygen,[{atom:1,isotope:'O-18'},{atom:3,isotope:'O-18'}])
  assert.deepEqual(replaceMass(s,oxygen,[3],''),oxygen.slice(0,1))
  assert.equal(replaceMass(s,oxygen,[1,2],'O-17'),null)
  assert.equal(replaceMass(s,oxygen,[1,1],'O-17'),null)
  assert.equal(replaceMass(s,[],['1'],'O-17'),null)
  assert.equal(replaceMass(s,oxygen,[1],'C-13'),null)
  assert.ok(validSelection(s,oxygen))
  assert.throws(()=>comparisonQuery(q,s,[code],[code]))
  for(const bad of [null,{},[],[null],[code,code],[...oxygen].reverse(),[{atom:2,isotope:'O-18'}],
    [{atom:2,isotope:'13.003'}],...[true,0,1.5,'2',4,NaN].map(atom=>[{atom,isotope}])])
    assert.throws(()=>comparisonQuery(q,s,[],bad))
  const body=comparisonQuery(q,s,oxygen,[{...code,extra:'do not send'}])
  assert.deepEqual(body.a,oxygen)
  assert.deepEqual(body.b,[code])
  assert.doesNotMatch(JSON.stringify(body),/xyz|extra|13\.003/)
  for(const bad of [null,[[1,2],[2,3]],[[1,2]],[[1],[2]],[[3],[4,2]],[[1,2],['3']]]) assert.deepEqual(partitions(bad,3),[])
  const fragments=partitions([[1],[2,3]],3)
  assert.deepEqual(matching({s,element:'O',fragment:2,fragments}),[3])
  assert.match(editFooter({s,a:oxygen,b:oxygen}),/两组质量相同/)
  assert.match(editFooter({s,a:[],b:[]}),/请至少替换/)
})

test('isotopes: reject incorrect composition, nearby indices, mode order, vectors and stale tickets',async()=>{
  const {p,r,s,c,v}=fixture()
  await verifyComparison(p,r,boot,s,c,v)
  for(const modify of [
    t=>t.source_sha256='9'.repeat(64),t=>t.preview_id='x',t=>t.expires_in=601,
    t=>t.source_version='0.51.0',t=>t.b.masses_amu[1]=12.011,t=>t.a.substitutions=[code],
    t=>t.b.substitutions=[{atom:2,isotope:'C-12'}],t=>t.a.modes[3].index=2,t=>t.b.negative_count++,
    t=>t.b.modes[1].nearby=[],t=>t.b.modes[0].nearby=[1],t=>t.a.modes[0].uncertain=false,
    t=>t.b.modes[0].displacements[0][0]=2,t=>t.b.modes[0].displacements[0].pop(),
    t=>t.b.center_of_mass_angstrom[0]=Infinity,t=>t.b.modes[1].frequency_cm1=NaN,t=>t.b.modes.reverse()
  ]) {
    const row=structuredClone(v)
    modify(row)
    await assert.rejects(verifyComparison(p,r,boot,s,c,row),undefined,String(modify))
  }
})

test('isotopes: signed common chart scale, crowded and degenerate modes, original numbering and safe text',()=>{
  const {v}=fixture()
  const scale=extent(v)
  assert.ok(scale.lo<0&&scale.hi>=1400)
  assert.ok(position(scale,-40)<position(scale,0))
  assert.equal(nearest(v.a.modes,600,0),2)
  assert.equal(nearest(v.a.modes,600,2),3)
  assert.equal(nearest(v.a.modes,600,3),2)
  const html=distribution(v,'b',2)
  assert.equal((html.match(/class="iso-stick/g)||[]).length,8)
  assert.match(html,/同号不保证/)
  assert.match(detail(v,'a',v.a.modes[0]),/虚频/)
  assert.match(detail(v,'b',v.b.modes[1]),/近邻 3/)
  assert.match(readShell(v),/C2 → ¹³C/)
  assert.doesNotMatch(readShell(v),/<svg>|<img src=bad>/)
  assert.deepEqual(largest(v.b.modes[0]),[0,2])
  for(const both of [[0,0],[1,1],[-12,-22],[-.0001,0]]) {
    const group={modes:both.map(frequency_cm1=>({frequency_cm1}))}
    const d=extent({a:group,b:group})
    assert.ok(d.hi>d.lo&&d.ticks.length>1&&d.ticks.length<10)
    for(const x of both) assert.ok(position(d,x)>=0&&position(d,x)<=100)
  }
})

test('isotopes: independent 21-frame fixture verifies selected group, modes, atom order and signs',()=>{
  const {p,c,v}=fixture()
  const m=v.b.modes[2]
  const frames=Array.from({length:21},(_,i)=>{
    const d=(i-10)/100
    return `3\nsynthetic\nO ${-1-d} 0 0\nC 0 0 0\nO ${1+d} 0 0\n`
  })
  const request={...c,side:'b',mode_index:3,preview_id:v.preview_id}
  const view={...request,...m,geometry_sha256,xyz,image_base64:'iVBORw0KGgoAAAA=',trajectory_xyz:frames.join('')}
  const actual=verifyMotion(p,v,request,view)
  for(const [i,frame] of actual.entries()) assert.deepEqual(motion(p.structures[0],m,i),frame)
  for(const patch of [{side:'a'},{run_id:'wrong'},{source_sha256:'abc'},{mode_index:2},{preview_id:'old'},
    {trajectory_xyz:frames.slice(1).join('')},{trajectory_xyz:frames.slice().reverse().join('')},
    {trajectory_xyz:frames.join('').replace('C 0','H 0')},{image_base64:'invalid'}])
    assert.throws(()=>verifyMotion(p,v,request,{...view,...patch}))
})
