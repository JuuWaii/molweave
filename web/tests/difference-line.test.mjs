// Asymmetric synthetic coordinates and two *different* functions for the
// direct and nearest columns. This verifies rendering, not an AO implementation.
import assert from 'node:assert/strict'
import test from 'node:test'
import { contacts,correctLine,drawLine,lineCSV,lineGeometry,lineIndex,lineMove,pairLabel,windows } from '../assets/difference-line-plot.js'

const make=(a=2,b=4)=>{
  const q={plan_id:'hf-sto3g',run_id:'09a1d2f',system_id:'s1',a,b}
  const atoms=[[0,0,0],[1,0,0],[0,1,0],[3,0,0],[4,0,0],[3,1,0]]
    .map((xyz_angstrom,i)=>({xyz_angstrom,index:i+1,fragment:1+Math.floor(i/3),element:i%3===0?'O':'H'}))
  const start=atoms[a-1].xyz_angstrom,end=atoms[b-1].xyz_angstrom
  const distance_angstrom=Math.hypot(...start.map((x,k)=>end[k]-x))
  const unit='e/bohr^3',step_angstrom=[.125,.25,.0625],origin_angstrom=[-2,-3,-1]
  const grid=([x,y,z])=>x/128-y/64+z/256
  const direct=i=>i===0?-.08:i===200?.18:(i-100)*1e-8
  const s={...q,distance_angstrom,atoms,step_angstrom,origin_angstrom,method:'HF',basis:'STO-3G',unit,
    cube_sha256:'a'.repeat(64),input_sha256:'1'.repeat(64),grid:65,fragment_count:2,trace_delta:0,
    software:{version:'0.25.0'},points:Array.from({length:201},(_,i)=>{
      const xyz_angstrom=start.map((v,k)=>v+(end[k]-v)*i/200)
      const indices=xyz_angstrom.map((v,k)=>1+Math.round((v-origin_angstrom[k])/step_angstrom[k]))
      const xyz=indices.map((v,k)=>origin_angstrom[k]+step_angstrom[k]*(v-1))
      const nearest={indices,value:grid(indices),xyz_angstrom:xyz,offset_angstrom:Math.hypot(...xyz.map((v,k)=>v-xyz_angstrom[k]))}
      return {index:i+1,distance_angstrom:distance_angstrom*i/200,xyz_angstrom,value:direct(i),nearest}
    })}
  const plane=structuredClone(s)
  delete plane.points
  plane.axis='z'
  plane.axes=['x','y']
  plane.index=17
  plane.maximum={value:2}
  plane.minimum={value:-2}
  plane.values=Array.from({length:65},(_,y)=>Array.from({length:65},(_,x)=>grid([x+1,y+1,17])))
  return {s,q,plane}
}

test('All distinct endpoints and reversals match atom order, distances and the half-up grid convention',()=>{
  for(let a=1;a<=6;a++) for(let b=1;b<=6;b++) {
    const {s,q,plane}=make(a,b)
    assert.equal(correctLine(s,q,plane),a!==b)
  }
  const {s,plane}=make()
  assert.equal(pairLabel(s),'H2 → O4')
  assert.deepEqual(contacts(plane)[0],{a:2,b:4,distance:2})
  assert.equal(contacts(plane).length,4)
  plane.atoms[2].xyz_angstrom=[1,0,0]
  assert.equal(contacts(plane)[0].a,2)
  plane.plan_id='li-cp-pbe0-svp'
  plane.atoms[1].element='Li'
  for(const atom of plane.atoms) atom.fragment=atom.index===2?1:2
  assert.deepEqual(contacts(plane),[{a:2,b:1,distance:1},{a:2,b:4,distance:2}])
})

test('The profile rejects stale or malformed identity, fragment, line, point or grid data',()=>{
  for(const change of [
    s=>s.a=4,s=>s.b='4',s=>s.plan_id='li-pbe0-svp',s=>s.run_id='old',s=>s.system_id='other',
    s=>s.method='PBE0',s=>s.basis='def2-SVP',s=>s.unit='e/A^3',s=>s.grid=49,s=>s.origin_angstrom[0]+=.001,
    s=>s.step_angstrom[1]*=2,s=>s.cube_sha256='f'.repeat(64),s=>s.input_sha256='d'.repeat(64),
    s=>s.atoms[0].fragment=2,s=>s.cp_fragments=[],s=>s.trace_delta=1,s=>s.fragment_count=9,
    s=>s.atoms[4].element='C',s=>s.software.version='other',s=>s.distance_angstrom+=1e-4,
    s=>s.points.pop(),s=>s.points.reverse(),s=>s.points[3]=null,s=>s.points[200].distance_angstrom*=.95,
    s=>s.points[0].xyz_angstrom[0]+=.01,s=>s.points[100].xyz_angstrom.reverse(),
    s=>s.points[1].index=1,s=>s.points[15].value=Infinity,s=>s.points[0].nearest=null,
    s=>s.points[101].nearest.indices[1]=0,s=>s.points[200].nearest.indices[1]+=.1,
    s=>s.points[199].nearest.xyz_angstrom[2]+=1e-4,s=>s.points[87].nearest.offset_angstrom=-1,
    s=>s.points[80].nearest.value=NaN,s=>s.points[0].nearest.value=18,s=>s.points[1].nearest.value+=1e-9,
    (_,q)=>q.a=0,(_,q)=>q.b=8,(_,q)=>q.a=true,(_,q)=>q.system_id='other',
    (_,q,plane)=>plane.values[12][24]=0
  ]) {
    const {s,q,plane}=make()
    change(s,q,plane)
    assert.equal(correctLine(s,q,plane),false,change.toString())
  }
})

test('CSV always includes the 201 unsmoothed direct values and separate nearest positions, offsets and evidence',()=>{
  const {s}=make(3,5)
  const [header,...rows]=lineCSV(s).trim().split('\r\n')
  assert.equal(rows.length,201)
  assert.match(header,/delta_rho_e_per_bohr3/)
  assert.match(header,/nearest_delta_rho_e_per_bohr3/)
  for(const [i,row] of rows.entries()) {
    const cols=row.split(','),p=s.points[i],n=p.nearest
    assert.equal(cols.length,header.split(',').length)
    assert.deepEqual(cols.slice(0,14).map(Number),[p.index,p.distance_angstrom,...p.xyz_angstrom,p.value,
      ...n.indices,...n.xyz_angstrom,n.value,n.offset_angstrom])
    assert.deepEqual(cols.slice(14,18),['H3','1','H5','2'])
    assert.deepEqual(cols.slice(20,23),[s.run_id,s.input_sha256,s.cube_sha256])
    assert.deepEqual(cols.slice(-3),['direct_ao','cube_65x65x65',s.software.version])
  }
  for(const id of ['=2+1','example,untrusted','-THREAT','@x','x\nf']) assert.throws(()=>lineCSV({...s,run_id:id}))
})

test('Window boundaries, keyboard stops, pointer rounding and signed scales stay local to displayed direct points',()=>{
  const {s}=make()
  for(const [window,{start,end}] of Object.entries(windows)) {
    const view={window,index:start+12,grid:false}
    assert.equal(lineMove(view,'ArrowLeft',true),start+2)
    assert.equal(lineMove(view,'ArrowRight'),start+13)
    assert.equal(lineMove(view,'Home'),start)
    assert.equal(lineMove(view,'End'),end)
    assert.equal(lineMove({...view,index:end},'ArrowUp',true),end)
    assert.equal(lineMove(view,'Tab'),null)
    for(const width of [318,610,860]) {
      const g=lineGeometry(s,view,width)
      assert.equal(lineIndex(g,-1),start)
      assert.equal(lineIndex(g,width+80),end)
      assert.ok(g.low<0&&g.high>0&&g.Y(g.high)<g.Y(0))
      for(let i=start;i<=end;i++) {
        assert.equal(lineIndex(g,g.X(i)),i)
        const y=g.Y(s.points[i-1].value)
        assert.ok(y>=g.y&&y<=g.y+g.h)
      }
      if(window==='middle') {
        assert.ok(g.high<1e-5&&g.low> -1e-5)
        assert.ok(lineGeometry(s,{...view,grid:true},width).high>1e-5)
      }
    }
  }
  for(const p of s.points) p.value=0
  const g=lineGeometry(s,{window:'all'},500)
  assert.equal(g.Y(0),g.y+g.h/2)
})

test('Screen and PNG use finite plot positions even with axis ticks between A/B zoom samples',()=>{
  const {s}=make(1,6)
  s.software.url='https://github.com/JuuWaii/molweave'
  for(const window of Object.keys(windows)) for(const width of [267,611,860]) {
    const labels=[]
    const ctx=new Proxy({},{
      get:(_,key)=>(...args)=>{
        for(const arg of args) if(typeof arg==='number') assert.ok(Number.isFinite(arg))
        if(key==='fillText') labels.push(args[0])
      }
    })
    const canvas={clientWidth:width,getContext:()=>ctx}
    const {start,end}=windows[window]
    const g=drawLine(canvas,s,{window,index:(start+end)/2,grid:true},width===860)
    assert.ok(labels.includes(String(+(s.distance_angstrom*(start-1)/200).toFixed(3))))
    assert.ok(labels.includes(String(+(s.distance_angstrom*(end-1)/200).toFixed(3))))
    assert.ok(labels.every(s=>!/NaN|undefined/.test(s)))
    assert.ok(g.start===start&&g.end===end)
  }
})
