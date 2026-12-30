import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {siteEntry,siteRuns,siteQuery,validSite,siteResult,sourceMatch} from '../assets/site-energy.js'

// Synthetic response shapes only. Energy arithmetic belongs to the service.
const run='ab0123456789',plan='cp2k-pbe',hash=digit=>String(digit).repeat(64)
const ids=['s1','s2','s3','s4','s5']
const pair=ids.slice(0,2)
const level={method:'PBE',basis:'DZVP',version:'2025.1'}
const cell=[[5,0,0],[0,5,0],[0,0,15]]
const zero={eh:0,exact_eh:'0',ev:0,kj_mol:0}

function fixture(n=5) {
  const systems=ids.map(id=>({id,name:'<img src=x> & '+id}))
  const structures=ids.map((id,i)=>({id,periodic:true,format:'poscar',original:'测试\n'+id,cell,atoms:i<2?[{element:'O'},{element:'Mg'}]:[{element:i===2?'Mg':'O'}]}))
  const results=structures.map(({id,atoms},i)=>({
    engine:'cp2k',source:'cp2k',plan_id:plan,status:'success',run_id:run,system_id:id,run_type:'ENERGY_FORCE',
    normal_termination:true,scf_converged:true,method_source:'generated_input',...level,
    atom_count:atoms.length,charge:0,multiplicity:1,scf_steps:3,evidence_lines:{energy:80,forces:82},
    force_vectors_au:atoms.map(()=>[0,0,0]),energy_eh:i<2?-8:-4,input_sha256:hash(i),output_sha256:hash(i+5)
  }))
  const files=ids.flatMap(system_id=>[
    {system_id,scope:'structure',sha256:hash('a'),path:`structures/${system_id}/${system_id}.xyz`},
    {system_id,scope:'result',sha256:hash('b'),run_id:run,path:`results/${run}/output/${system_id}-${plan}-result.json`}
  ])
  const p={updated_at:'2026-12-30',version:'0.91.0',selected_plan_id:plan,systems,structures,results,files}
  const q=siteQuery(p,run,ids.slice(0,n))
  const records=q.records.map((row,i)=>{
    const {atom_count,charge,multiplicity,scf_steps,energy_eh,evidence_lines}=results[i]
    return {...row,role:['A','B','S','GA','GB'][i],atom_count,charge,multiplicity,scf_steps,energy_eh,
      elements:i<2?{Mg:1,O:1}:i===2?{Mg:1}:{O:1},evidence_lines:{...evidence_lines},energy_printed:String(energy_eh),max_force:0,max_atoms:i<2?[1,2]:[1],
      source_sha256:createHash('sha256').update(structures[i].original).digest('hex'),source_format:'poscar',
      structure_sha256:hash('a'),result_sha256:hash('b')}
  })
  const side=()=>({substrate_indices:[2],guest_indices:[1]})
  const v={...level,records,plan_id:plan,run_id:run,preview_id:'c'.repeat(32),expires_in:600,project_version:p.version,
    units:{energy:'Eh',cell:'Å',force:'Eh/bohr',delta:['Eh','eV','kJ/mol']},warnings:[],
    controls:{run_type:'ENERGY_FORCE',periodic:'XYZ',scheme:'MONKHORST-PACK',algorithm:'STANDARD',qs:'GPW',eps_scf:1e-7,max_scf:120},
    dispersion:null,ev_per_eh:'27.211386245981',kj_mol_per_eh:'2625.49964',k_mesh:[1,1,1],cutoff_ry:500,rel_cutoff_ry:60,cell:cell.map(row=>row.slice()),delta:{...zero},
    substrate:n>=3?{atom_count:1,guest_count:1,a:side(),b:side()}:null,
    frozen:n===5?{a:zero,b:zero,delta:zero,guest_delta:zero}:null}
  return {p,q,v}
}

test('MW_WEB_SITE_ENERGY · retain eligible single run records, do not borrow rows',()=>{
  const {p}=fixture()
  assert.match(siteEntry(p),/siteOpen/)
  assert.deepEqual(siteRuns(p).get(run).map(r=>r.system_id),ids)
  for(const patch of [{engine:'xtb'},{source:'import'},{run_id:'ab0123456780'},{status:'failed'},
    {scf_converged:false},{plan_id:plan+'-d3'},{run_type:'GEO_OPT'},{energy_eh:null},{force_vectors_au:[]}]) {
    const orig=p.results[0]
    p.results[0]={...orig,...patch}
    assert.equal(siteQuery(p,run,pair),undefined)
    p.results[0]=orig
  }
  p.results.push({...p.results[0]})
  assert.equal(siteQuery(p,run,pair),undefined)
  p.results=p.results.slice(1,2)
  assert.match(siteEntry(p),/同一批至少两份/)
  p.selected_plan_id='xtb-gfn2'
  assert.equal(siteEntry(p),'')
})

test('MW_WEB_SITE_ENERGY · directional 2/3/5 choices, hashes only, no display names or energies',()=>{
  for(const n of [2,3,5]) {
    const {p,q,v}=fixture(n)
    assert.ok(validSite(p,q,v))
    assert.deepEqual(q.records.map(r=>r.system_id),ids.slice(0,n))
    assert.deepEqual(Object.keys(q.records[0]),['system_id','input_sha256','output_sha256'])
    const reversed=siteQuery(p,run,['s2','s1','s3','s5','s4'].slice(0,n))
    assert.equal(validSite(p,reversed,v),false)
    const html=siteResult(p,v)
    assert.match(html,/&lt;img src=x&gt; &amp; s1/)
    assert.doesNotMatch(html,/<img|NaN|Infinity/)
    assert.match(html,/O1、Mg2/)
    assert.match(html,/Mg × 1、O × 1/)
    assert.match(html,n===2?/未核对共有基底/:n===3?/尚未扣除客体能量/:/整胞差 − 客体差/)
    assert.equal(html.includes('data-site-delta="frozen"'),n===5)
  }
  const {p}=fixture()
  for(const bad of [[],['s1'],['s1','s1'],['s1','s6'],ids.slice(0,4)]) assert.equal(siteQuery(p,run,bad),undefined)
})

test('MW_WEB_SITE_ENERGY · stale, swapped or inconsistent proof cannot enable download',()=>{
  for(const mutate of [
    ({p})=>p.updated_at='2026-12-31',({p})=>p.files[1].run_id='ab0123456780',
    ({p})=>p.results[0].output_sha256=hash('f'),({v})=>v.records.reverse(),
    ({v})=>v.records[0].evidence_lines.energy++,({v})=>delete v.records[0].evidence_lines.forces,
    ({v})=>v.records[1].max_atoms=[3],({v})=>v.records[0].structure_sha256=hash('d'),
    ({v})=>v.controls.periodic='XY',({v})=>v.records[0].source_format='cif',({v})=>v.records[0].max_force=1e-9,
    ({v})=>v.records[0].elements.O++,({v})=>v.records[0].max_atoms=[1,1],({v})=>v.ev_per_eh='0',
    ({v})=>v.substrate.b.guest_indices=[2],({v})=>v.frozen.delta=null,({v})=>v.units.cell='bohr',
    ({v})=>v.cell[0][0]+=1e-8,({v})=>v.version='2026',({v})=>v.expires_in=0,
    ({v})=>v.delta.exact_eh='1',({v})=>v.delta.ev=NaN,({v})=>v.preview_id='../other'
  ]) {
    const item=fixture()
    mutate(item)
    assert.equal(validSite(item.p,item.q,item.v),false,String(mutate))
  }
})

test('MW_WEB_SITE_ENERGY · tiny signed differences survive equal displayed floats',()=>{
  const {p,q,v}=fixture(2)
  v.records[1].energy_printed='-8.0000000000000001'
  v.delta={eh:-1e-16,exact_eh:'-1E-16',ev:-2.721e-15,kj_mol:-2.6255e-13}
  assert.equal(Number(v.records[1].energy_printed),v.records[0].energy_eh)
  assert.ok(validSite(p,q,v))
  const html=siteResult(p,v)
  assert.match(html,/-8\.0000000000000001 Eh/)
  assert.match(html,/-1E-16 Eh/)
  assert.match(html,/-2\.62550e-13 kJ\/mol/)
  assert.match(html,/不据此判稳/)
})

test('MW_WEB_SITE_ENERGY · original UTF-8 and generated XYZ have distinct bindings',async()=>{
  const {p,v}=fixture()
  assert.equal(await sourceMatch(p,v),true)
  p.structures[4].original+=' '
  assert.equal(await sourceMatch(p,v),false)
})
