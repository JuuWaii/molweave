import assert from 'node:assert/strict'
import test from 'node:test'
import { createHash } from 'node:crypto'
import { gridController, gridEntry, gridRuns, validGridPreview, validGridResult,
  gridPreviewHTML, gridResultHTML, importReviewHTML, validImportPreview } from '../assets/grid.js'
import { gridFileError, validOrigin } from '../assets/grid-import.js'
import { validVolume } from '../assets/volume.js'
import { currentRelease, supportedFrom } from '../assets/releases.js'
import { switchPrompt } from '../assets/switch.js'

const scope='volume'
const hash=s=>createHash('sha256').update(s).digest('hex')
// Synthetic oblique crystal. Cell volume 192, not the product of vector lengths.
function sample() {
  const cell=[[4,0,0],[1,6,0],[1.5,0,8]]
  const norms=[Math.hypot(1/4,1/24,1.5/32),1/6,1/8].map(x=>x*2*Math.PI)
  const k_mesh=[6,4,3],atoms=[{element:'Si',x:0,y:0,z:0},{element:'O',x:1,y:2,z:3}]
  const plan={id:'cp2k-pbe',ready:true,engines:['cp2k'],method:'PBE',basis:'TEST'}
  const system={id:'s1',name:'Test <img>',charge:0,multiplicity:1,format:'poscar',role:'bulk',text:'TEST ONLY'}
  const run={id:'1'.repeat(32),created_at:'2026-03-01T03:00:00Z',status:'success',plan_id:plan.id}
  const points=Array.from('abcdefg',(id,i)=>{
    const volume_percent=94+2*i,scale=Math.cbrt(volume_percent/100)
    return {id,volume_percent,scale,volume_a3:192*volume_percent/100,k_mesh,cutoff_ry:500,rel_cutoff_ry:60,
      nominal_points:72,spacing_inv_a:norms.map((x,j)=>Number((x/k_mesh[j]/scale).toFixed(12)))}
  })
  const decks=Object.fromEntries(points.map(t=>{
    const xyz=vector=>vector.map(x=>(x*t.scale).toFixed(12)).join(' ')
    return [t.id,['  PROJECT mw_s1_pbe'+(t.id==='d'?'':'_v_'+t.id),
      '  RUN_TYPE ENERGY_FORCE','      CUTOFF 500','      REL_CUTOFF 60','      EPS_SCF 1.0E-7',
      '      MAX_SCF 120','    CHARGE 0','    MULTIPLICITY 1','      SCHEME MONKHORST-PACK 6 4 3','    &CELL','      PERIODIC XYZ',
      ...cell.map((row,i)=>'      '+'ABC'[i]+' '+xyz(row)),
      '    &END CELL','    &COORD','      UNIT angstrom',...atoms.map(a=>'      '+a.element+' '+xyz([a.x,a.y,a.z])),
      '    &END COORD'].join('\n')]
  }))
  const sha256=hash(decks.d)
  const p={id:'test',plans:[plan],selected_plan_id:plan.id,volume_runs:[run],systems:[system],
    structures:[{periodic:true,atoms,cell}],
    files:[{scope:'plan',system_id:'s1',path:'inputs/cp2k/s1-cp2k-pbe.inp',sha256}]}
  const base={experiment:scope,volume_a3:192,cell,k_mesh,system_id:'s1',plan_id:plan.id,method:plan.method,basis:plan.basis,
    atom_count:2,elements:['Si','O'],charge:0,multiplicity:1,d3:false,max_scf:120,eps_scf:1e-7,timeout:2100,point_timeout:300,
    source_sha256:hash(system.text),base_input_sha256:sha256,warnings:[],
    inputs_sha256:Object.fromEntries(points.map(t=>[t.id,hash(decks[t.id])]))}
  const v={...base,system_name:system.name,preview_id:'t'.repeat(32),points,decks,ready:false,detail:'TEST <script>'}
  const fit={valid:true,reason:'',bulk_modulus_gpa:90,volume0_a3:192,rms_mev_per_atom:0}
  const r={...base,run_id:run.id,snapshot_id:'2'.repeat(32),created_at:run.created_at,status:'success',
    minimum_ids:['d'],fit,central_fit:{...fit},points:points.map((t,i)=>{
      const offset=(i-3)**2
      const raw=(-10+offset/10000).toFixed(8)
      return {...t,status:'success',message:'<iframe>',scf_steps:12,energy_eh:Number(raw),energy_eh_printed:raw,
        relative_mev_per_atom:offset*27211.386245981/20000,max_force_ev_a:1e-14,max_force_atom:2}
    })}
  return {p,v,r}
}

test('volume previews use the oblique determinant, constant integers, scaled xyz and all seven digests',()=>{
  const {p,v}=sample()
  assert.ok(validGridPreview(p,v,scope))
  assert.ok(!validGridPreview(p,v)&&!validGridPreview(p,v,true))
  assert.equal(gridRuns(p,true).length,0)
  assert.match(gridEntry(p,scope),/volumeResult/)
  assert.doesNotMatch(gridEntry(p),/volumeResult/)
  const html=gridPreviewHTML(v,scope,p.structures[0])
  assert.match(html,/volumeInputs/)
  assert.match(html,/35 分钟/)
  assert.equal((html.match(/<pre /g)||[]).length,7)
  assert.doesNotMatch(html,/volumeRun|volume-consent|<script>|<img>/)
  assert.match(gridPreviewHTML({...v,ready:true},scope,p.structures[0]),/data-act="volumeRun" disabled/)
  for(const edit of [
    d=>d.cell[1][0]=0,d=>d.points.reverse(),d=>d.timeout=900,d=>d.max_scf=121,d=>d.experiment='kpoints',
    d=>d.points[1].scale=.96,d=>d.points[2].volume_a3=192,d=>d.points[3].id='a',d=>d.points[4].nominal_points=1,
    d=>d.points[5].spacing_inv_a[0]+=.0001,d=>d.points[6].k_mesh=[6,4,4],d=>d.inputs_sha256.d=hash('other'),
    d=>d.decks.a=d.decks.b,d=>d.decks.f=d.decks.f.replace('O ','F '),d=>d.decks.g=d.decks.g.replace(/O \d/,'O 4'),
    d=>d.decks.b+='\n&PRINT',d=>d.decks.c+='<script>',d=>d.fit={},d=>d.points[0].relative_mev_per_atom=0
  ]) {
    const d=structuredClone(v)
    edit(d)
    assert.ok(!validGridPreview(p,d,scope),String(edit))
  }
  assert.ok(!validVolume({...v,volume_a3:200}))
})

const noFit={valid:false,reason:'无内点 <script>',volume0_a3:null,bulk_modulus_gpa:null,rms_mev_per_atom:null}
test('the sampled minimum is distinct from each screened fit, including an unavailable central window',()=>{
  const {p,r}=sample()
  const valid=v=>validGridResult(p,v,r.run_id,scope)
  assert.ok(valid(r))
  assert.ok(!validGridResult(p,r,r.run_id,true))
  for(const edit of [
    v=>v.comparisons=[],v=>v.minimum_ids=['g'],v=>v.points[0].max_force_atom=0,v=>v.points[1].max_force_ev_a=Infinity,
    v=>v.points[1].energy_eh_printed='0',v=>v.points[1].relative_mev_per_atom+=.01,
    v=>v.fit.volume0_a3=2020,v=>v.central_fit.volume0_a3=183,v=>v.fit.rms_mev_per_atom=-1,
    v=>v.central_fit.bulk_modulus_gpa=0,v=>v.fit.bulk_modulus_gpa=10001,v=>v.central_fit.bulk_modulus_gpa=130,
    v=>v.fit.rms_mev_per_atom=10,v=>v.central_fit=noFit,v=>v.fit=noFit,v=>v.fit.valid=false,v=>v.minimum_ids.push('d')
  ]) {
    const d=structuredClone(r)
    edit(d)
    assert.ok(!valid(d),String(edit))
  }
  const five={...r,fit:{...r.fit,volume0_a3:184.32},central_fit:noFit,minimum_ids:['b'],
    points:r.points.map((t,i)=>{
      const offset=(i-1)**2,raw=(-10+offset/10000).toFixed(8)
      return {...t,energy_eh:Number(raw),energy_eh_printed:raw,relative_mev_per_atom:offset*27211.386245981/20000}
    })}
  assert.ok(valid(five))
  const html=gridResultHTML(five,p.structures[0],scope)
  assert.match(html,/中央五点未给出估计/)
  assert.match(html,/最低采样点/)
  assert.match(html,/1e-14/)
  assert.match(html,/report.html/)
  assert.doesNotMatch(html,/NaN|<script>|<iframe>|三档|四点/)
  const tied={...r,fit:noFit,central_fit:noFit,minimum_ids:Array.from('abcdefg'),
    points:r.points.map(t=>({...t,energy_eh_printed:'-10',energy_eh:-10,relative_mev_per_atom:0}))}
  assert.ok(valid(tied))
  const text=gridResultHTML(tied,p.structures[0],scope)
  assert.match(text,/并列最低采样点/)
  assert.doesNotMatch(text,/NaN|Infinity|B₀|>GPa</)
  assert.ok(!valid({...tied,fit:r.fit}))
})

test('an interrupted volume series exposes only verified individual point values and diagnostics',()=>{
  const {p,r}=sample()
  for(const status of ['failed','cancelled']) {
    const points=r.points.map((t,i)=>({...t,relative_mev_per_atom:null,...(i===0?{}:{
      status:i===1?status:'skipped',energy_eh:null,energy_eh_printed:null,max_force_ev_a:null,max_force_atom:null,scf_steps:null
    })}))
    const v={...r,status,points,minimum_ids:[],fit:null,central_fit:null}
    p.volume_runs[0].status=status
    assert.ok(validGridResult(p,v,r.run_id,scope))
    for(const patch of [{minimum_ids:['d']},{central_fit:noFit},{fit:r.fit},{points:r.points}])
      assert.ok(!validGridResult(p,{...v,...patch},r.run_id,scope))
    const html=gridResultHTML(v,p.structures[0],scope)
    assert.match(html,/诊断 ZIP/)
    assert.doesNotMatch(html,/vg-curve|vg-fits|report\.html|ΔE|GPa/)
  }
})

test('an external volume review requires its own exact version, file bound, archive, origin and distinct run',()=>{
  const {p,v,r}=sample()
  const archive=hash('archive')
  const origin={kind:'external',archive_sha256:archive,source_sha256:hash('other'),archive_version:'0.36.0',
    run_version:'0.36.0',cp2k_version:'2025.1',run_id:'d'.repeat(32),created_at:r.created_at}
  const view={...r,origin,preview_id:v.preview_id,system_name:v.system_name}
  for(const key of ['run_id','snapshot_id','created_at']) delete view[key]
  assert.ok(validImportPreview(p,view,archive,scope))
  assert.ok(!validImportPreview(p,view,archive,true))
  assert.match(importReviewHTML(view,p.structures[0],scope),/七份计算输入完全相同/)
  assert.ok(!validImportPreview(p,view,hash('changed'),scope))
  assert.ok(validOrigin({...origin,run_version:'0.37.0',archive_version:'0.37.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.38.0',archive_version:'0.38.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.39.0',archive_version:'0.39.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.40.0',archive_version:'0.40.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.41.0',archive_version:'0.41.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.42.0',archive_version:'0.42.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.43.0',archive_version:'0.43.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.44.0',archive_version:'0.44.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.45.0',archive_version:'0.45.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.46.0',archive_version:'0.46.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.47.0',archive_version:'0.47.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.48.0',archive_version:'0.48.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.49.0',archive_version:'0.49.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.50.0',archive_version:'0.50.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.51.0',archive_version:'0.51.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.52.0',archive_version:'0.52.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.53.0',archive_version:'0.53.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.54.0',archive_version:'0.54.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.55.0',archive_version:'0.55.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.56.0',archive_version:'0.56.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.57.0',archive_version:'0.57.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.58.0',archive_version:'0.58.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.59.0',archive_version:'0.59.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.60.0',archive_version:'0.60.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.61.0',archive_version:'0.61.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.62.0',archive_version:'0.62.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.63.0',archive_version:'0.63.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.64.0',archive_version:'0.64.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.65.0',archive_version:'0.65.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.66.0',archive_version:'0.66.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.67.0',archive_version:'0.67.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.68.0',archive_version:'0.68.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.69.0',archive_version:'0.69.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.70.0',archive_version:'0.70.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.71.0',archive_version:'0.71.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.72.0',archive_version:'0.72.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.73.0',archive_version:'0.73.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.74.0',archive_version:'0.74.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.75.0',archive_version:'0.75.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.76.0',archive_version:'0.76.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.77.0',archive_version:'0.77.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.78.0',archive_version:'0.78.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.79.0',archive_version:'0.79.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.80.0',archive_version:'0.80.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.81.0',archive_version:'0.81.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.82.0',archive_version:'0.82.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.83.0',archive_version:'0.83.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.84.0',archive_version:'0.84.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.85.0',archive_version:'0.85.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.86.0',archive_version:'0.86.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.87.0',archive_version:'0.87.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.88.0',archive_version:'0.88.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.89.0',archive_version:'0.89.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.90.0',archive_version:'0.90.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.91.0',archive_version:'0.91.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.92.0',archive_version:'0.92.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.93.0',archive_version:'0.93.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.94.0',archive_version:'0.94.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.95.0',archive_version:'0.95.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.96.0',archive_version:'0.96.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.97.0',archive_version:'0.97.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.98.0',archive_version:'0.98.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.99.0',archive_version:'0.99.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.100.0',archive_version:'0.100.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.99.0',archive_version:'0.100.0'},scope))
  assert.ok(!validOrigin({...origin,run_version:'0.100.0',archive_version:'0.99.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.101.0',archive_version:'0.101.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.100.0',archive_version:'0.101.0'},scope))
  assert.ok(!validOrigin({...origin,run_version:'0.101.0',archive_version:'0.100.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.102.0',archive_version:'0.102.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.102.0',archive_version:'0.103.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.102.0',archive_version:'0.104.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.103.0',archive_version:'0.103.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.103.0',archive_version:'0.104.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.104.0',archive_version:'0.104.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.104.0',archive_version:'0.105.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.105.0',archive_version:'0.105.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.105.0',archive_version:'0.106.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.106.0',archive_version:'0.106.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.106.0',archive_version:'0.107.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.107.0',archive_version:'0.107.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.107.0',archive_version:'0.108.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.108.0',archive_version:'0.108.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.108.0',archive_version:'0.109.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.109.0',archive_version:'0.109.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.109.0',archive_version:'0.110.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.110.0',archive_version:'0.110.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.110.0',archive_version:'0.111.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.111.0',archive_version:'0.111.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.111.0',archive_version:'0.112.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.112.0',archive_version:'0.112.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.112.0',archive_version:'0.113.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.113.0',archive_version:'0.113.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.113.0',archive_version:'0.114.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.114.0',archive_version:'0.114.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.114.0',archive_version:'0.115.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.115.0',archive_version:'0.115.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.115.0',archive_version:'0.116.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.116.0',archive_version:'0.116.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.116.0',archive_version:'0.117.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.117.0',archive_version:'0.117.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.117.0',archive_version:'0.118.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.118.0',archive_version:'0.118.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.118.0',archive_version:'0.119.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.119.0',archive_version:'0.119.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.119.0',archive_version:'0.120.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.120.0',archive_version:'0.120.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.120.0',archive_version:'0.121.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.121.0',archive_version:'0.121.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.121.0',archive_version:'0.122.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.122.0',archive_version:'0.122.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.122.0',archive_version:'0.123.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.123.0',archive_version:'0.123.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.123.0',archive_version:'0.124.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.124.0',archive_version:'0.124.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.124.0',archive_version:'0.125.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.125.0',archive_version:'0.125.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.125.0',archive_version:'0.126.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.126.0',archive_version:'0.126.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.126.0',archive_version:'0.127.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.127.0',archive_version:'0.127.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.127.0',archive_version:'0.128.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.128.0',archive_version:'0.128.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.128.0',archive_version:'0.129.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.129.0',archive_version:'0.129.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.129.0',archive_version:'0.130.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.130.0',archive_version:'0.130.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.101.0',archive_version:'0.102.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.101.0',archive_version:'0.103.0'},scope))
  assert.ok(validOrigin({...origin,run_version:'0.101.0',archive_version:'0.104.0'},scope))
  assert.ok(!validOrigin({...origin,run_version:'0.102.0',archive_version:'0.101.0'},scope))
  for(const version of ['0.35.0','0.36.1','0.37.1','0.38.1','0.39.1','0.40.1','0.41.1','0.42.1','0.43.1','0.44.1','0.45.1','0.46.1','0.47.1','0.48.1','0.49.1','0.50.1','0.51.1','0.52.1','0.53.1','0.54.1','0.55.1','0.56.1','0.57.1','0.58.1','0.59.1','0.60.1','0.61.1','0.62.1','0.63.1','0.64.1','0.65.1','0.66.1','0.67.1','0.68.1','0.69.1','0.70.1','0.71.1','0.72.1','0.73.1','0.74.1','0.75.1','0.76.1','0.77.1','0.78.1','0.79.1','0.80.1','0.81.1','0.82.1','0.83.1','0.84.1','0.85.1','0.86.1','0.87.1','0.88.1','0.89.1','0.90.1','0.91.1','0.92.1','0.93.1','0.94.1','0.95.1','0.96.1','0.97.1','0.98.1','0.99.1','0.100.1','0.101.1','0.102.1','0.103.1','0.104.1','0.105.1','0.106.1','0.107.1','0.108.1','0.109.1','0.110.1','0.111.1','0.112.1','0.113.1','0.114.1','0.115.1','0.116.1','0.117.1','0.118.1','0.119.1','0.120.1','0.121.1','0.122.1','0.123.1','0.124.1','0.125.1','0.126.1','0.127.1','0.128.1','0.129.1','0.130.1','0.131.0',null]) assert.ok(!validOrigin({...origin,run_version:version},scope))
  assert.ok(!validOrigin({...origin,archive_version:'0.35.0'},scope))
  p.volume_runs[0].origin=origin
  assert.ok(!validImportPreview(p,view,archive,scope))
  assert.ok(validGridResult(p,{...r,origin},r.run_id,scope))
  assert.ok(!validGridResult(p,r,r.run_id,scope))
  const file={name:'x.zip',size:80*1024*1024}
  assert.equal(gridFileError([file],scope),'')
  assert.ok(gridFileError([file])&&gridFileError([file],true))
  assert.ok(gridFileError([{...file,size:file.size+1}],scope))
  assert.equal(currentRelease,'0.130.0')
  assert.deepEqual(supportedFrom('0.36.1'),[])
})

test('plan switching warns on volume runs and stale asynchronous responses are ignored',async()=>{
  const {p}=sample()
  const next={id:'cp2k-pbe-d3',title:'d3'}
  const change={plan_id:next.id,current_plan_id:p.selected_plan_id,preview_id:'ticket',requires_confirmation:true,
    counts:{files:1,results:0,selected_literature:0,selected_bibliography:0,searches:0,reviews:0,curated:0,volume_runs:1}}
  assert.match(switchPrompt(p,next,change,false),/体积扫描 1 批/)
  assert.throws(()=>switchPrompt(p,next,{...change,requires_confirmation:false},false))
  let resolve
  const state={project:p,step:2}
  const requests=[]
  const ui=gridController({state,endpoint:s=>s,busy:(_,fn)=>fn(),api:(url,body)=>{
    requests.push([url,body])
    return new Promise(accept=>{resolve=accept})
  }})
  const pending=ui.actions.volumePreview({dataset:{act:'volumePreview'}})
  ui.destroy()
  resolve({})
  await pending
  ui.actions.volumeRun({dataset:{act:'volumeRun'}})
  assert.deepEqual(requests,[['/cp2k/volume/preview',{plan_id:p.selected_plan_id}]])
})
