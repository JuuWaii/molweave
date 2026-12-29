import test from 'node:test'
import assert from 'node:assert/strict'
import { validateThermo } from '../assets/g09-thermo.js'
import { bars, modeReading, termReading, thermoStart, thermoViewer } from '../assets/g09-thermo-view.js'

// Response-shape fixtures only. Numerical RRHO checks are performed by the
// local service and exercised through the browser with invented logs.
const file={hash:'3'.repeat(64)},version='0.72.0'
const reading=(printed,line)=>({printed,line,value:Number(printed)})
function view() {
  const terms=['zpe','e','h','g'].map((key,i)=>({
    key,correction:reading(['0.016820','0.020426','0.021370','-0.001900'][i],50+i),
    total:reading(['-73.986417','-73.982811','-73.981866','-74.005137'][i],54+i),
    correction_kj_mol:[44.16,53.63,56.11,-4.99][i]
  }))
  const components=['total','electronic','translation','rotation','vibration'].map((key,i)=>({
    key,line:i+61,energy:reading('0.000',i+61),cv:reading('0.000',i+61),entropy:reading('0.000',i+61)
  }))
  const checks=['total_zpe','total_e','total_h','total_g','sum_energy','sum_cv','sum_entropy',
    'thermal_energy','correction_rt','correction_ts','total_rt','total_ts',
    'harmonic_zpe','vib_energy','vib_cv','vib_entropy'].map((key,i)=>({
    key,ok:true,label:'check <x>',unit:i<4?'Eh':'kJ/mol',left:terms[i]?.total.value??1,
    right:terms[i]?.total.value??1,delta:0,tolerance:1e-7,lines:[54+i,18,50+i]
  }))
  return {
    version,preview_id:'A'.repeat(32),expires_in:600,source_sha256:file.hash,synthetic:true,example:null,
    method:'HF',scf_method:'RHF',basis:'STO-3G (5D, 7F)',revision:'G09RevD.01',charge:0,multiplicity:1,
    atom_count:3,linear:false,route_line:4,charge_line:7,basis_line:17,thermo_line:36,termination_line:80,
    scf:reading('-74.003236549',18),temperature:reading('298.150',38),pressure:reading('1.00000',38),
    symmetry:reading('2.',43),terms,components,checks,low_count:1,mode_count:3,
    modes:[99.9999,100,3650].map((x,i)=>({index:i+1,line:25,frequency_cm1:x,frequency_printed:x.toFixed(4),
      low:x<100,zpe_kj_mol:1,entropy_j_mol_k:3e-12})),
    rt_kj_mol:2.479,ts_kj_mol:61.1,constants:{eh_kj_mol:2625.49964,kcal_kj_mol:4.184,r_j_mol_k:8.314},
    warnings:['<malformed>']
  }
}

test('signed correction lengths share one zero, including a zero, all-negative and tiny correction',()=>{
  const chart=(...values)=>bars(values.map(value=>({correction:{value}})))
  assert.deepEqual(chart(1,0,-3),[{zero:75,left:75,width:25},{zero:75,left:75,width:0},{zero:75,left:0,width:75}])
  assert.deepEqual(chart(0),[{zero:50,left:50,width:0}])
  assert.equal(chart(3,6)[0].width,50)
  assert.equal(chart(-3,-6)[1].zero,100)
  const [{width}]=chart(1e-14,10)
  assert.ok(width>0&&width<1e-10)
})

test('reading distinguishes total, conversion, entropy units, low-mode cutoff and source text',()=>{
  const v=view()
  validateThermo(v,file,version)
  const html=thermoViewer(v)
  assert.match(html,/0\.016820/)
  assert.match(html,/-0\.001900/)
  assert.match(html,/-74\.005137/)
  assert.match(html,/校正量 \/ Eh/)
  assert.match(html,/cal\/\(mol·K\)/)
  assert.match(html,/0\.000/)
  assert.match(html,/298\.150 K · 1\.00000 atm · 旋转对称数 2\./)
  assert.doesNotMatch(html,/<malformed>|<x>/)
  assert.match(termReading(v,v.terms[3]),/−TS/)
  assert.match(termReading(v,v.terms[3]),/Sum of electronic and thermal Free Energies/)
  assert.match(termReading(v,v.terms[3]),/-4\.99 kJ\/mol/)
  assert.match(modeReading(v.modes[0]),/低频/)
  assert.doesNotMatch(modeReading(v.modes[1]),/低频/)
  assert.match(modeReading(v.modes[1]),/3e-12 J\/\(mol·K\)/)
  assert.doesNotMatch(thermoStart(),/gt-confirm/)
  assert.match(thermoViewer(v),/g09ThermoModes/)
  assert.doesNotMatch(thermoViewer({...v,example:'lesson'}),/g09ThermoModes/)
})

test('reject mixed file, exercise, stale version, invalid line, missing term, threshold or nonpositive mode before display',()=>{
  const exercise={query:{example:'lesson'}}
  validateThermo({...view(),example:'lesson'},exercise,version)
  assert.throws(()=>validateThermo(view(),exercise,version))
  assert.throws(()=>validateThermo({...view(),example:'lesson',synthetic:false},exercise,version))
  for(const edit of [
    v=>v.source_sha256='1'.repeat(64),v=>v.preview_id=null,v=>v.version='0.71.0',v=>v.expires_in=0,
    v=>v.example='lesson',v=>v.charge=.5,v=>v.multiplicity=2,v=>v.thermo_line=17,v=>v.modes.reverse(),
    v=>v.modes[1].low=true,v=>v.modes[0].line=40,v=>v.low_count=0,v=>v.modes[0].frequency_cm1=-80,
    v=>v.scf.printed='<X>',v=>v.scf.value=NaN,v=>v.terms.reverse(),v=>v.terms.pop(),
    v=>v.terms[1].correction.line=80,v=>v.terms[2].total=reading('0.010000',56),
    v=>v.checks[0].lines=[18],v=>v.checks[1].delta=1e-6,v=>v.checks[2].ok=false,
    v=>v.checks[3].tolerance=Infinity,v=>v.checks.pop(),v=>v.components[2].energy.line++,
    v=>v.components.pop(),v=>v.constants.eh_kj_mol=0
  ]) {
    const v=view()
    edit(v)
    assert.throws(()=>validateThermo(v,file,version),/无法核对/,String(edit))
  }
})
