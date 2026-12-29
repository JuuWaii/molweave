import test from 'node:test'
import assert from 'node:assert/strict'
import { validateOpt } from '../assets/g09-opt.js'
import { criteria, delta, nearestStep, optAxis, optReading, optRows, optStart, optViewer } from '../assets/g09-opt-view.js'

const version='0.70.0',input={query:{content_base64:'AQ=='},hash:'b'.repeat(64)}
function fixture() {
  const diff=-.1*2625.499639479163
  return {version,example:false,synthetic:false,source_sha256:input.hash,preview_id:'a'.repeat(32),
    expires_in:600,revision:'G09RevA.02',basis:'STO-3G',method:'HF',scf_method:'RHF',
    status:'exhausted',route_line:4,charge_line:7,charge:0,multiplicity:1,step_count:2,max_steps:2,
    atom_count:2,elements:['H','H'],status_line:55,trailing_orientation_line:58,termination_line:68,
    warnings:['<unsafe>'],steps:[0,1].map(i=>{
      const start=8+20*i
      return {index:i+1,orientation_line:start,first_atom_line:start+5,last_atom_line:start+6,
        basis_line:start+8,scf_line:start+9,step_line:start+10,table_line:start+11,
        energy_eh:i?-1.1:-1,energy_printed:i?'-1.10000000':'-1.00000000',
        delta_first_kj_mol:i?diff:0,delta_previous_kj_mol:i?diff:null,
        xyz:`2\nsynthetic\nH 0 0 0\nH 0 0 ${i?.74:.8}\n`,
        criteria:criteria.map((key,j)=>({key,line:start+12+j,value:.0003,threshold:.0003,ratio:1,flag:j?'YES':'NO'}))}
    })}
}

test('Opt requires exact source, version, atom order, step numbers, bounds, lines and criteria',()=>{
  const {center,frameBounds}=validateOpt(fixture(),input,version)
  assert.deepEqual(center,[0,0,.4])
  assert.deepEqual(frameBounds.map(a=>a.z),[0,.8])
  for(const edit of [
    v=>v.version='0.69.0',v=>v.preview_id='invalid',v=>v.expires_in=0,v=>v.source_sha256='c'.repeat(64),
    v=>v.example=true,v=>v.method='',v=>v.charge=null,v=>v.status='partial',v=>v.max_steps++,
    v=>v.termination_line=55,v=>v.status_line=40,v=>v.trailing_orientation_line=9,v=>v.step_count=501,
    v=>v.atom_count=201,v=>v.elements[0]='Li',v=>v.steps[1].xyz+='H 0 0 .01\n',
    v=>v.steps[0].energy_eh=NaN,v=>v.steps[1].energy_printed='-1.0123',
    v=>v.steps[1].delta_first_kj_mol=0,v=>v.steps[0].delta_previous_kj_mol=0,
    v=>v.steps[1].delta_previous_kj_mol*=-1,v=>v.steps[0].criteria[0].ratio=0,
    v=>v.steps[0].criteria[0].flag='yes',v=>v.steps[0].criteria[0].threshold=0,
    v=>v.steps[1].criteria.reverse(),v=>v.steps[0].criteria.pop(),v=>v.steps[1].criteria[0].line++,
    v=>v.steps[0].index=0,v=>v.steps[1].orientation_line=14,v=>v.steps[0].last_atom_line++,
    v=>v.steps[1].basis_line+=8,v=>v.steps[0].scf_line=9
  ]) {
    const v=fixture()
    edit(v)
    assert.throws(()=>validateOpt(v,input,version),/不一致/,String(edit))
  }
  const sample={...fixture(),example:true,synthetic:true}
  validateOpt(sample,{query:{example:'exhausted'}},version)
  assert.throws(()=>validateOpt(sample,{query:{example:'converged'}},version),/不一致/)
  sample.synthetic=false
  assert.throws(()=>validateOpt(sample,{query:{example:'exhausted'}},version),/不一致/)
})

test('Opt uses printed flags at equality and the explicit end state, no HTML from metadata',()=>{
  const v=fixture()
  const body=optReading(v.steps[1])
  assert.match(body,/能量下降，最大力仍标为 NO/)
  assert.equal((body.match(/>YES</g)||[]).length,3)
  assert.equal((body.match(/1 倍/g)||[]).length,4)
  assert.match(body,/-1\.10000000/)
  assert.match(optRows(v),/第 2 步/)
  assert.match(optStart(),/数据.*虚构|虚构数据/)
  v.revision='<unsafe>'
  v.steps[1].criteria[0].flag='YES'
  const html=optViewer(v,optAxis(v.steps))
  assert.doesNotMatch(html,/<unsafe>/)
  assert.match(html,/步数耗尽 · 未收敛/)
  assert.match(html,/第 58 行重印/)
  assert.match(html,/全部 2 步/)
  assert.match(html,/id="gopt-confirm"[^>]*>/)
  assert.doesNotMatch(html,/id="gopt-confirm"[^>]*checked/)
  assert.equal(delta(null),'—')
  assert.equal(delta(1e-12),'+1e-12')
})

test('Opt stable small deltas at large absolute energies, one step, flat and 500-step curves',()=>{
  const v=fixture()
  for(const [i,s] of v.steps.entries()) {
    s.energy_printed='-22222222.000000000000000'+i
    s.energy_eh=Number(s.energy_printed)
    if(i) s.delta_first_kj_mol=s.delta_previous_kj_mol=-2625.499639479163e-16
  }
  validateOpt(v,input,version)
  v.steps[1].delta_previous_kj_mol=0
  assert.throws(()=>validateOpt(v,input,version),/不一致/)
  const points=values=>optAxis(values.map(delta_first_kj_mol=>({delta_first_kj_mol}))).points
  assert.deepEqual(points([0]),[{x:50,y:50}])
  assert.deepEqual(points([0,0]),[{x:25,y:50},{x:75,y:50}])
  assert.deepEqual(points([0,-1,1]).map(p=>p.y),[50,100,0])
  assert.deepEqual(points([0,-1e-12]).map(p=>p.y),[0,100])
  points(Array(500).fill(0)).forEach((p,i)=>assert.equal(nearestStep(p.x/100,500),i+1))
  assert.equal(nearestStep(-1,5),1)
  assert.equal(nearestStep(1,5),5)
})
