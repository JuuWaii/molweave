// Minimal invented envelopes. The end-to-end flow produces and reads real ZIPs.
import test from 'node:test'
import assert from 'node:assert/strict'
import {currentRelease} from '../assets/releases.js'
import {candidates,packageError,receiveEntry,validateReceived} from '../assets/site-receive.js'
import {siteResult} from '../assets/site-energy.js'

const hash=i=>i.repeat(64)
const run_id='abcdef123456',plan_id='cp2k-pbe'
const ids=['s1','s2']
function example(manual=false) {
  const report={version:currentRelease,plan:{id:plan_id},report_version:'0.91.0',sha256:hash('a'),bytes:9000,compared:true,
    files:[],systems:ids.map(id=>({id,format:'poscar',periodic:true,atoms:2})),
    site_runs:[{run_id,plan_id,systems:ids.map(system_id=>({system_id,atom_count:2}))}]}
  const q={consent:true,report:{bytes:9000,sha256:hash('a'),expected:hash('a')},
    site:manual?null:{bytes:4200,sha256:hash('b'),expected:null},selection:manual?{run_id,systems:ids.slice()}:null}
  const locations=[],records=ids.map((system_id,i)=>{
    const s=system_id,stem=`${s}-${plan_id}`,path=`results/${run_id}/output/${stem}`
    const point={system_id,role:i?'B':'A',source_format:'poscar',energy_eh:-6,energy_printed:'-6.0000',
      atom_count:2,elements:{Mg:1,O:1},multiplicity:1,charge:0,scf_steps:5,evidence_lines:{energy:128,forces:130},
      max_atoms:[1],max_force:0.001}
    const files={source:`source/${s}.vasp`,structure:`structures/${s}/${s}.xyz`,
      input:'inputs/cp2k/'+stem+'.inp',output:path+'.out',result:path+'-result.json'}
    for(const [key,path] of Object.entries(files)) {
      const sha256=hash(String(report.files.length))
      report.files.push({path,sha256})
      point[key+'_sha256']=sha256
    }
    locations.push({system_id,...files})
    return point
  })
  const result={run_id,plan_id,method:'PBE',basis:'DZVP',version:'2025.1',project_version:'0.91.0',
    registration_sha256:hash('d'),records,substrate:null,frozen:null,
    delta:{exact_eh:'0.0000',eh:0,ev:0,kj_mol:0},units:{energy:'Eh',cell:'Å',force:'Eh/bohr',delta:['Eh','eV','kJ/mol']},
    controls:{run_type:'ENERGY_FORCE',periodic:'XYZ',scheme:'MONKHORST-PACK',algorithm:'STANDARD',qs:'GPW',eps_scf:1e-7,max_scf:120},
    dispersion:null,ev_per_eh:'27.211386245981',kj_mol_per_eh:'2625.49964',warnings:[],
    k_mesh:[1,1,1],cutoff_ry:500,rel_cutoff_ry:60,cell:[[4,0,0],[0,4,0],[0,0,4]]}
  const v={version:currentRelease,mode:manual?'manual':'paired',expires_in:600,locations,result,
    report:{version:'0.91.0',sha256:hash('a'),bytes:9000,compared:true},
    site:manual?null:{bytes:4200,sha256:hash('b'),compared:false,version:'0.94.0',commit:null},
    notes:[],receipt:'两份文件 '+hash('a')+(manual?'':' '+hash('b'))}
  return {v,q,report}
}

test('MW_WEB_SITE_RECEIVE · candidates are optional and scoped to the checked report',()=>{
  const {report}=example()
  assert.match(receiveEntry(report),/sr-open/)
  assert.equal(candidates({...report,report_version:'0.90.0'}).length,0)
  assert.equal(candidates({...report,site_runs:undefined}).length,0)
  assert.equal(candidates({...report,site_runs:[...report.site_runs,...report.site_runs]}).length,0)
  assert.equal(receiveEntry({...report,plan:{id:'xtb-gfn2'}}),'')
  report.site_runs[0].systems[0].system_id='s2'
  assert.match(receiveEntry(report),/请索取/)
  assert.equal(packageError([{size:2*1024*1024,name:'renamed'}]),'')
  for(const choice of [[],[{size:0}],[{size:1},{size:1}],[{size:2*1024*1024+1}]]) assert.ok(packageError(choice))
})
test('MW_WEB_SITE_RECEIVE · independent report and site versions, no project or archive actions in received result',()=>{
  const {report,q,v}=example()
  for(const version of ['0.91.0','0.94.0',currentRelease]) {
    report.report_version=v.report.version=version
    for(const source of ['0.94.0',currentRelease]) {
      v.site.version=source
      assert.equal(validateReceived(v,report,q),v)
    }
  }
  const html=siteResult(null,v.result,v.locations)
  assert.match(html,/s1-cp2k-pbe\.out/)
  assert.match(html,/B − A（s2 − s1）/)
  assert.match(html,/能量第 128 行/)
  assert.doesNotMatch(html,/siteDownload|<a |<img|<iframe|<script/)
})
test('MW_WEB_SITE_RECEIVE · hashes, inventory paths, system, values and output scope cannot drift',()=>{
  for(const change of [
    ({v})=>v.site.version='0.93.0',({v})=>v.site.commit='not-verified',({v})=>v.site.sha256=hash('d'),
    ({v})=>v.report.bytes++,({q})=>q.report.expected=null,({q})=>q.site.expected=hash('f'),
    ({v})=>v.result.plan_id+='-d3',({v})=>v.result.run_id='f'.repeat(12),({v})=>v.report.version=currentRelease,
    ({v})=>v.result.records.reverse(),({v})=>v.result.records[0].evidence_lines.forces=0,
    ({v})=>v.locations[0].input='../s1.inp',({v})=>v.locations.reverse(),
    ({report})=>report.files.pop(),({report})=>report.files[2].sha256=hash('d'),
    ({v})=>v.result.delta.exact_eh='0.2',({v})=>v.result.records[0].elements.O='<b>',
    ({v})=>v.result.records[1].source_format='xyz',({v})=>v.result.units.force='eV',
    ({v})=>v.receipt='previous',({v})=>v.mode='manual',({v})=>v.expires_in=601,
    ({v})=>v.result.records[1].max_atoms=[0],({v})=>v.result.registration_sha256=null
  ]) {
    const bundle=example()
    change(bundle)
    assert.throws(()=>validateReceived(bundle.v,bundle.report,bundle.q),/核对/,String(change))
  }
})
test('MW_WEB_SITE_RECEIVE · manual order is exact and cannot carry a site claim',()=>{
  const {v,q,report}=example(true)
  assert.equal(validateReceived(v,report,q),v)
  q.selection.systems.reverse()
  assert.throws(()=>validateReceived(v,report,q))
  q.selection.systems.reverse()
  v.site=example().v.site
  assert.throws(()=>validateReceived(v,report,q))
})
