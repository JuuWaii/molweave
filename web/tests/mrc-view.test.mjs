// Analytic, deliberately asymmetric synthetic fields. Positions below
// are sample points, never pixel corners. No PyMOL or test archives.
import test from 'node:test'
import assert from 'node:assert/strict'
import {currentRelease} from '../assets/releases.js'
import {offset,physical,nearest,atomPoint,initialView} from '../assets/mrc-field.js'
import {surface,pose,raster} from '../assets/mrc-mesh.js'
import {planeCSV} from '../assets/mrc-plots.js'

const close=(a,b,eps=1e-11)=>assert.ok(Math.abs(a-b)<eps,`${a} differs from ${b}`)
const shape=[7,8,9],origin=[-2.15625,3.125,-4.75],step=[.125,.25,.375]
function grid(f,n=shape) {
  const values=new Float32Array(n[0]*n[1]*n[2])
  let lo=Infinity,hi=-Infinity,i=0
  for(let z=0;z<n[2];z++)for(let y=0;y<n[1];y++)for(let x=0;x<n[0];x++) {
    const v=Math.fround(f(x,y,z))
    values[i++]=v
    lo=Math.min(lo,v)
    hi=Math.max(hi,v)
  }
  return {shape:n,origin,step,values,range:[lo,hi],levels:[.001,-.001],level:.001,atoms:[],
    source:'file',hash:'a'.repeat(64),sourceSHA:'b'.repeat(64),version:currentRelease,quantity:'difference'}
}

test('affine planes in all three directions cross the exact physical axes and cover the entire rectangle once',()=>{
  for(const k of [0,1,2]){
    const d=grid((...p)=>p[k]-3.25)
    const [i,j]=[0,1,2].filter(a=>a!==k)
    // Include a cut exactly on a layer of grid points (shared vertices).
    for(const t of [-.25,.001,.25,-.43]){
      const m=surface(d,t)
      assert.ok(m.edge)
      const want=origin[k]+(3.25+Math.fround(t))*step[k]
      close(m.min[k],want)
      close(m.max[k],want)
      for(let v=0;v<m.points.length;v+=6){
        close(m.points[v+k],want)
        close(m.points[v+k+3],1)
        close(m.points[v+i+3],0)
        close(m.points[v+j+3],0)
      }
      let area=0
      const p=m.points
      for(let f=0;f<m.faces.length;f+=3){
        const [a,b,c]=Array.from(m.faces.slice(f,f+3),x=>6*x)
        assert.ok(a!==b&&a!==c&&b!==c)
        const det=(p[b+i]-p[a+i])*(p[c+j]-p[a+j])-(p[b+j]-p[a+j])*(p[c+i]-p[a+i])
        assert.ok(Math.abs(det)>0)
        area+=Math.abs(det)/2
      }
      close(area,(shape[i]-1)*step[i]*(shape[j]-1)*step[j])
    }
  }
})

test('oblique interpolation and normals account for unequal spatial spacing, with no half-cell shift',()=>{
  const d=grid((x,y,z)=>x-2*y+3*z-10)
  const {points}=surface(d,-.125)
  for(let i=0;i<points.length;i+=6){
    const [x,y,z,a,b,c]=points.slice(i,i+6)
    close(x-origin[0]-(y-origin[1])+(z-origin[2]),(10-.125)/8)
    close(a,1/Math.sqrt(3))
    close(b,-a)
    close(c,a)
  }
})

test('camera centres on samples and preserves spatial scale; the two signs have independent layers',()=>{
  const d=grid((x,y,z)=>z-4)
  const v={angle:0,tilt:0,alpha:.7,zoom:.7,pos:true,neg:false,atoms:false}
  const project=pose(d,0,0,.7,280,180)
  assert.deepEqual(project.project(physical(d,[3,3.5,4])),[140,90,0])
  const pair=[surface(d,.25),surface(d,-.25)]
  const render=x=>raster(280,180,d,pair,{...v,...x})
  const middle=(90*280+140)*4
  const front=render({}),back=render({pos:false,neg:true})
  assert.ok(front.occupied>0&&front.occupied===back.occupied)
  assert.ok(front.rgba[middle]>front.rgba[middle+2])
  assert.ok(back.rgba[middle]<back.rgba[middle+2])
  assert.equal(render({pos:false}).occupied,0)
  assert.equal(render({angle:90}).occupied,0)
  assert.ok(render({zoom:3}).clipped)
  assert.throws(()=>raster(2000,2000,d,pair,v))
})

test('no invented constant or extreme level; pathological topology fails closed without changing the underlying grid',()=>{
  const flat=grid(()=>0)
  assert.equal(surface(flat,0),null)
  assert.equal(initialView(flat).fallback,false)
  const d=grid((x,y,z)=>(x+y+z)%2,[40,40,40])
  assert.equal(surface(d,0),null)
  assert.equal(surface(d,1),null)
  assert.throws(()=>surface(d,NaN))
  assert.throws(()=>surface(d,.5),RangeError)
  assert.equal(d.values[0],0)
  assert.equal(d.values[1],1)
  const tiny=grid(x=>1e-8*(x+1))
  const view=initialView({...tiny,levels:[]})
  assert.ok(view.fallback&&view.posOn&&!view.neg)
  assert.ok(surface(tiny,view.level))
})

test('real sample indexing, nearest atom ties and nearest in-box grid point for atoms beyond the edge',()=>{
  const d=grid((x,y,z)=>x+10*y+100*z)
  d.atoms=[{symbol:'Li',pos:physical(d,[2,4,2])},{symbol:'O',pos:physical(d,[2,4,4])},
    {symbol:'O',pos:physical(d,[-2,2.49,20])}]
  assert.deepEqual(nearest(d,[2,4,3]),{symbol:'Li',index:0,distance:step[2]})
  assert.deepEqual(atomPoint(d,2),[0,2,8])
  assert.deepEqual(atomPoint(d,1),[2,4,4])
  assert.equal(d.values[offset(shape,[5,6,7])],765)
})

test('all three slice CSVs preserve IEEE values, Å, displayed one-based order and both hashes; cancellation drops the file',async()=>{
  const d=grid((x,y,z)=>(x+10*y+100*z-12)/11)
  d.note='=NEVER_EXPORT'
  const s=initialView(d)
  for(const [k,[a,b]] of [[1,2],[0,2],[0,1]].entries()){
    const file=await planeCSV(d,{...s,axis:k},()=>true)
    const csv=await file.text()
    assert.doesNotMatch(csv,/NEVER_EXPORT/)
    const [header,...rows]=csv.trimEnd().split('\r\n')
    assert.match(header,/z_angstrom,difference_e_per_bohr3/)
    assert.equal(rows.length,shape[a]*shape[b])
    for(const [i,row] of rows.entries()){
      const p=s.pos.slice()
      p[a]=i%shape[a]
      p[b]=Math.floor(i/shape[a])
      const data=row.split(',')
      assert.deepEqual(data.slice(0,3).map(Number),p.map(x=>x+1))
      assert.deepEqual(data.slice(3,6).map(Number),p.map((x,j)=>origin[j]+x*step[j]))
      assert.equal(Number(data[6]),Math.fround((p[0]+10*p[1]+100*p[2]-12)/11))
      assert.deepEqual(data.slice(7,11),[d.hash,d.sourceSHA,'file',currentRelease])
    }
  }
  const big=grid(()=>1,[64,90,3])
  assert.equal(await planeCSV(big,initialView(big),()=>false),null)
})
