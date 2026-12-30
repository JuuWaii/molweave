// Synthetic envelopes shared by the report replay and two-method UI tests.
import {currentRelease} from '../assets/releases.js'

export const hash=i=>i.repeat(64)
const ids=['s1','s2']
export function example(manual=false,plan_id='cp2k-pbe',run_id='abcdef123456') {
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
