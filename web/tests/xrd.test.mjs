import test from 'node:test'
import assert from 'node:assert/strict'
import { checkedPattern, checkedXrd, xrdEntry, xrdQuery } from '../assets/xrd.js'
import { hkl, layout, nearestPeak, parseHKL, peakGroups } from '../assets/xrd-plot.js'
import { plotArea } from '../assets/xrd-view.js'

// Deliberately small synthetic display fixtures, never saved or run through Gemmi.
const cell=[[3,0,0],[0,3,0],[0,0,3]]
const system={id:'s1',role:'bulk',format:'poscar',name:'Synthetic'}
const st={...system,periodic:true,pbc:[true,true,true],cell,atoms:[0,1.5].map(x=>({element:'Si',x,y:0,z:0}))}
const source='a'.repeat(64),structure='b'.repeat(64)
const project={id:'sample',updated_at:'date',systems:[system],structures:[st],files:[
  {scope:'structure',system_id:'s1',path:'structures/s1/s1-original.poscar',sha256:source},
  {scope:'structure',system_id:'s1',path:'structures/s1/s1.xyz',sha256:structure}]}
const q=xrdQuery(project,'s1','1.5','10','90')
const row=(h,i,cancelled)=>({peak_index:i,hkl:[h,0,0],d:3/i,two_theta:2*Math.asin(i/4)*180/Math.PI,
  s2:i*i/36,cancelled,phase:[[cancelled?0:2,0]],f0:null,f:null,f2:null})
const rows=[row(1,1,true),row(-1,1,true),row(2,2,false),row(-2,2,false)]
const view={...q,schema:'molweave.xrd.v1',producer_version:'0.59.0',gemmi_version:null,mode:'geometry',run_id:null,created_at:null,
  preview_id:'c'.repeat(32),expires_in:600,input_sha256:'d'.repeat(64),source_sha256:source,structure_sha256:structure,
  available:false,timeout_seconds:15,detail:'',can_save:true,format:'poscar',warnings:[],limitations:[],cell,
  atom_count:2,volume:27,atoms:st.atoms.map((a,i)=>({index:i+1,element:a.element,xyz:[a.x,0,0],fractional:[a.x/3,0,0]})),
  elements:['Si'],element_counts:[2],reflection_count:4,peak_count:2,cancelled_count:2,reflections:rows,
  peaks:[rows[0],rows[2]].map((r,i)=>({index:i+1,d:r.d,two_theta:r.two_theta,multiplicity:2,
    cancelled_count:i===0?2:0,sum_f2:null,relative:null,status:i===0?'cancelled':'candidate'}))}

test('XRD: saved full periodic inputs only, no plan or CP2K dependency, bounded decimal query',()=>{
  assert.equal(q.plan_id,null)
  assert.match(xrdEntry(project),/粉末衍射/)
  assert.equal(xrdQuery({...project,selected_plan_id:'cp2k-pbe'},'s1','.5','0','165').plan_id,'cp2k-pbe')
  for(const a of [{pbc:[true,false,true]},{periodic:false},{cell:null},{asymmetric_unit:true},{role:'surface'},
                  {role:'macromolecule'},{format:'smiles'}]) {
    const p={...project,structures:[{...st,...a}]}
    assert.equal(xrdEntry(p),'')
    assert.throws(()=>xrdQuery(p,'s1','1','0','1'))
  }
  for(const values of [['.49','0','1'],['3.001','0','1'],['1','10','10'],['1','-1','3'],['1','0','166'],
    ['1','0','0'],['1','1e1','11'],['','0','30'],['1','','5'],['1','0','Infinity'],['NaN','1','2']])
    assert.throws(()=>xrdQuery(project,'s1',...values))
})

test('XRD: both geometric and weighted records bind actual angles, membership, atoms and hashes',()=>{
  assert.ok(checkedXrd(project,q,view))
  for(const alter of [a=>a.plan_id='other',a=>a.wavelength+=.001,a=>a.input_sha256='',
    a=>a.cell[0][2]=1,a=>a.element_counts=[3],a=>a.atoms[0].xyz[1]=2,a=>a.source_sha256=structure,
    a=>a.structure_sha256=source,a=>a.updated_at='before',a=>a.preview_id='',a=>a.producer_version='0.58.0',
    a=>a.reflections[0].hkl=[0,0,0],a=>a.reflections[0].hkl=[-1,0,0],a=>a.reflections[1].peak_index=2,
    a=>a.reflections[0].s2=5,a=>a.reflections[1].f=[1,2],a=>a.reflections[1].phase=[[1,NaN]],a=>a.reflections[2].two_theta=91,
    a=>a.peaks[1].relative=1,a=>a.peaks[1].status='weighted',a=>a.peaks[1].multiplicity=1,a=>a.cancelled_count=3]) {
    const copy=structuredClone(view)
    alter(copy)
    assert.equal(checkedXrd(project,q,copy),false,String(alter))
  }
  const run={...q,run_id:'0123456789ab',status:'success',mode:'it92',created_at:'date',reflection_count:4,
    peak_count:2,cancelled_count:2}
  const weighted={...view,...run,gemmi_version:'0.7.5',
    reflections:rows.map(r=>({...r,f0:[2],f:[r.cancelled?0:4,0],f2:r.cancelled?0:16})),
    peaks:view.peaks.map((p,i)=>({...p,sum_f2:i*32,relative:i*100,status:i?'weighted':'cancelled'}))}
  assert.ok(checkedXrd(project,q,weighted,run))
  assert.ok(!checkedXrd(project,q,weighted))
  assert.ok(!checkedXrd(project,q,weighted,{...run,run_id:'0123456789ac'}))
  for(const alter of [a=>a.peaks[0].relative=12,a=>a.peaks[1].sum_f2=64,a=>a.gemmi_version='0.7.4',
    a=>a.reflections[2].f[0]=2,a=>a.reflections[0].f0=null,a=>a.reflections[0].f2=1,a=>a.peaks[1].status='weak']) {
    const copy=structuredClone(weighted)
    alter(copy)
    assert.ok(!checkedPattern(copy))
  }
})

test('XRD: signed h k l lookup never substitutes absolute indices or a different member',()=>{
  for(const s of ['−1 2 -3','(-1, +2, -3)','-1， 2，-3','-12-3']) assert.deepEqual(parseHKL(s),[-1,2,-3])
  assert.deepEqual(parseHKL('220'),[2,2,0])
  assert.deepEqual(parseHKL('13 15 -12'),[13,15,-12])
  for(const s of ['12','1 2','1 -2-1','1,,1,0','1.1 1 0','1011','<script>','(1 2 3']) assert.equal(parseHKL(s),null)
  const g=peakGroups(view)
  assert.equal(hkl(g[1].lead),'(2 0 0)')
  assert.deepEqual(g.flatMap(p=>p.rows),rows)
})

test('XRD: no geometric pseudo-intensity, separate cancellation, true weighted scale and exact-angle selection',()=>{
  const g=peakGroups(view)
  const window={...view,mode:'geometry'}
  const groups=[g[0],g[1],{...g[1],index:3,two_theta:60.00001}]
  for(const width of [230,640]) {
    const a=layout(window,groups,2,false,width)
    assert.equal(a.scale,false)
    assert.equal(a.points[0].y,a.cross)
    assert.equal(a.points[1].y,a.points[2].y)
    assert.notEqual(a.points[1].x,a.points[2].x)
    for(const p of a.points) assert.equal(nearestPeak(a,p.x,p.y),p.g.index)
    const weighted=groups.map((p,i)=>({...p,relative:[0,100,.001][i]}))
    const b=layout({...window,mode:'it92'},weighted,2,true,width)
    assert.ok(b.scale)
    assert.ok(a.ticks.length>=2&&b.ticks.length>=2)
    assert.equal(b.points[0].y,b.top)
    assert.ok(Math.abs((b.base-b.points[1].y)/(b.base-b.top)-.00001)<1e-12)
  }
  assert.match(plotArea(view),/无强度含义/)
  const empty={...view,reflection_count:0,reflections:[],peak_count:0,peaks:[],cancelled_count:0}
  assert.ok(checkedPattern(empty))
  assert.doesNotMatch(plotArea(empty),/role="slider"/)
  const all={...view,reflections:rows.slice(0,2),peaks:view.peaks.slice(0,1),reflection_count:2,peak_count:1}
  assert.ok(checkedPattern(all))
  assert.match(plotArea(all),/均相消/)
})
