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

export const delta=(exact_eh='0',eh=Number(exact_eh))=>({exact_eh,eh,ev:eh*27.211386245981,kj_mol:eh*2625.49964})
const pairs=[['a',500,60],['b',750,60],['c',500,85],['d',750,85]]
export function gridExample(){
  const original=example(true).v.result
  const points=pairs.flatMap(([key,cutoff_ry,rel_cutoff_ry],i)=>original.records.map(({role,system_id},j)=>({
    key,cutoff_ry,rel_cutoff_ry,role,system_id,folder:'7'+key+system_id,input_sha256:hash(String(i*2+j))
  })))
  const preview={source:structuredClone(original),points,batch_sha256:hash('d'),preview_id:'a'.repeat(32),expires_in:600,
    command:'cp2k -i deck.inp -o run.out',warnings:['<img src=x>']}
  const result=structuredClone(preview)
  result.preview_id='b'.repeat(32)
  result.archive_sha256=hash('b')
  result.baseline_repeat={A:delta('-2'),B:delta('-2')}
  result.receipt_sha256=hash('e')
  for(const [i,p] of result.points.entries()) Object.assign(p,{
    output_sha256:hash(String(i)),energy_printed:i%2===0?'-8.0':['-8.0','-7.99','-8.01','-7.9999999999999999'][i>>1],
    scf_steps:3,evidence_lines:{energy:101,scf:100,forces:110,cutoff:20,rel_cutoff:21,k_mesh:22,eps_scf:25,electrons:26},
    orbitals:{electrons:8,occupied:4,molecular:4,functions:9,independent:9},forces_sha256:hash('7'),max_force:0.001,max_atoms:[2]})
  result.rows=pairs.map(([key,cutoff_ry,rel_cutoff_ry],i)=>{
    const d=['0','0.01','-0.01','1E-16'][i]
    return {key,cutoff_ry,rel_cutoff_ry,delta:delta(d),vs_base:delta(d)}
  })
  result.changes=['ab','ac','bd','cd','ad','originala'].map((id,i)=>({
    from:id.slice(0,-1),to:id.at(-1),label:'参数 & 方向',
    change:delta(['0.01','-0.01','-0.0099999999999999','0.0100000000000001','1E-16','0'][i])
  }))
  return {original,preview,result}
}
