import test from 'node:test'
import assert from 'node:assert/strict'
import { validatePair } from '../assets/g09-pair.js'
import { firstMode, modeReading, pairResult, pairStart } from '../assets/g09-pair-view.js'

// Fictional two-atom records; exercise presentation checks only.
const version='0.71.0'
const hashes={opt:'a'.repeat(64),freq:'b'.repeat(64)}
function data(pair=true) {
  const row={synthetic:false,method:'HF',scf_method:'RHF',basis:'STO-3G (5D, 7F)',revision:'G09RevC.01',
    charge:0,multiplicity:1,atom_count:2,elements:['H','H'],energy_eh:-1,energy_printed:'-1.00000000',
    route_line:3,charge_line:7,orientation_line:8,first_atom_line:13,last_atom_line:14,basis_line:16,scf_line:17,
    termination_line:42,settings:['SCF=TIGHT']}
  const xyz='2\nsynthetic\nH 0 0 -0.4\nH 0 0 0.4\n'
  const keys=pair?['completion','source','method','basis','settings','revision','energy','state','order','alignment','distances']:['completion','prepare']
  return {version,example:null,preview_id:'P'.repeat(32),expires_in:600,status:pair?'matched':'opt_only',
    can_prepare:!pair,can_download:pair,synthetic:false,route:pair?null:'#P Freq HF/STO-3G 5D 7F SCF=TIGHT',
    prepare_reason:'请核对原件',energy_tolerance_eh:1e-6,energy_delta_eh:pair?0:null,
    checks:keys.map(key=>({key,ok:true,label:key,detail:'<unsafe>'})),warnings:['<unsafe>'],
    opt:{...row,xyz,source_sha256:hashes.opt,status:'converged',status_line:23,step_count:1,max_steps:5,step_line:18},
    freq:pair?{...row,source_sha256:hashes.freq,frequency_line:21,xyz:'2\nsynthetic\nH 0 -0.4 0\nH 0 0.4 0\n'}:null,
    geometry:pair?{raw_rmsd_a:Math.hypot(.4,.4),rmsd_a:0,max_residual_a:0,max_atom:1,max_pair_delta_a:0,
      max_pair:[1,2],rmsd_limit_a:1.74e-6,residual_limit_a:3.47e-6,pair_limit_a:3.47e-6,
      degenerate:true,reflection_risk:false,aligned_xyz:xyz,
      atoms:[-.4,.4].map((y,i)=>({index:i+1,element:'H',raw_a:[0,y,-y],aligned_a:[0,0,0],residual_a:0}))}:null,
    vibrations:pair?{mode_count:1,linear:true,negative_count:1,low_count:1,
      modes:[{index:1,frequency_cm1:-35,ir_km_mol:0,line:21,first_atom_line:26,last_atom_line:27}]}:null}
}

test('Independent Opt to Freq input is limited to the stated charge, completion, route and source',()=>{
  const input={hashes:{opt:hashes.opt}}
  const v=data(false)
  validatePair(v,input,version)
  const html=pairResult(v)
  assert.match(html,/下载 Freq 输入 .gjf/)
  assert.match(html,/第 1 步/)
  assert.doesNotMatch(html,/gp-mode|gp-overlay|核对 ZIP|gp-confirm" checked/)
  for(const edit of [
    x=>x.opt.status='exhausted',x=>x.opt.synthetic=x.synthetic=true,x=>x.opt.charge=null,
    x=>x.opt.multiplicity=2,x=>x.route+='\n%Chk=foo',x=>x.route+='\n--Link1--',x=>x.route+=' Opt',
    x=>x.route=x.route.replace('5D','6D'),x=>x.route=x.route.replace('HF','B3LYP'),
    x=>x.opt.settings=[],x=>x.freq=data().freq,x=>x.can_download=true,x=>x.checks[0].ok=false
  ]) {
    const x=data(false)
    edit(x)
    assert.throws(()=>validatePair(x,input,version),/一致/,String(edit))
  }
  v.opt.basis='6-31G** (6D, 7F)'
  v.opt.settings=['GEOM=CHECK','INT=ULTRAFINE','SCF=XQC']
  v.route='#P Freq HF/6-31G(D,P) 6D 7F\nINT=ULTRAFINE SCF=XQC'
  validatePair(v,input,version)
  assert.match(pairStart(),/虚构数据/)
})

test('Projection and table preserve direction, low negative modes and original numbering',()=>{
  const v=data(),draw=validatePair(v,{hashes},version)
  const html=pairResult(v)
  assert.match(html,/虚频 1 · 低频 1/)
  assert.match(html,/对齐朝向可能不唯一/)
  assert.match(html,/&lt;unsafe&gt;/)
  assert.doesNotMatch(html,/<unsafe>|下载 Freq 输入|id="gp-confirm"[^>]*checked/)
  assert.match(draw.draw('YZ','raw',2).text,/H2 .*0  0\.4  -0\.4/)
  for(const plane of ['XY','XZ','YZ']) {
    for(const key of ['raw','aligned']) {
      const {svg}=draw.draw(plane,key,1)
      assert.equal(svg.match(/<g transform/g).length,4)
      assert.doesNotMatch(svg,/NaN|Infinity/)
      assert.match(svg,/选中 H1/)
    }
  }
  const [m]=v.vibrations.modes
  assert.equal(firstMode([{...m,index:2,frequency_cm1:30},m]),1)
  assert.match(modeReading(m),/虚频 · 低频.*IR 0.*\n.*21 行/)
  assert.doesNotMatch(modeReading({...m,frequency_cm1:100}),/虚频|低频/)
})

test('Do not enable handoff or pair interpretation for missing checks, stale or contradictory fields',()=>{
  for(const edit of [
    x=>x.version='0.70.0',x=>x.example='rotated',x=>x.expires_in=0,x=>x.preview_id='',
    x=>x.opt.source_sha256=hashes.freq,x=>x.freq.source_sha256='c'.repeat(64),
    x=>x.opt.termination_line=4,x=>x.freq.first_atom_line=8,x=>x.opt.status='exhausted',
    x=>x.freq.multiplicity=3,x=>x.freq.basis='STO-3G (6D, 7F)',x=>x.freq.settings=['SCF=XQC'],
    x=>x.freq.method='B3LYP',x=>x.freq.revision='G09RevD.01',x=>x.freq.energy_printed='-2',
    x=>x.energy_delta_eh=1e-7,x=>x.opt.charge=1,x=>x.checks.pop(),x=>x.checks[0].ok=false,
    x=>x.status='mismatch',x=>x.can_prepare=true,x=>x.can_download=false,
    x=>x.geometry=null,x=>x.geometry.atoms.reverse(),x=>x.geometry.raw_rmsd_a=0,
    x=>x.geometry.max_pair=[1,1],x=>x.geometry.max_atom=3,x=>x.geometry.reflection_risk=true,
    x=>x.geometry.atoms[0].raw_a[1]=.4,x=>x.geometry.atoms[0].aligned_a[2]=1e-5,
    x=>x.geometry.atoms[1].residual_a=NaN,x=>x.geometry.max_pair_delta_a=.1,
    x=>x.geometry.aligned_xyz=x.freq.xyz,x=>x.freq.elements=['H','C'],
    x=>x.vibrations=null,x=>x.vibrations.negative_count=0,x=>x.vibrations.low_count=0,
    x=>x.vibrations.modes[0].ir_km_mol=-2,x=>x.vibrations.modes[0].line=500
  ]) {
    const x=data()
    edit(x)
    assert.throws(()=>validatePair(x,{hashes},version),/一致/,String(edit))
  }
  const x=data()
  x.status='mismatch'
  x.freq.revision='G09RevD.01'
  x.checks.find(k=>k.key==='revision').ok=false
  x.can_download=false
  x.vibrations=null
  validatePair(x,{hashes},version)
  const body=pairResult(x)
  assert.match(body,/核对未通过/)
  assert.doesNotMatch(body,/gp-mode|gp-confirm|g09PairDownload/)
})
