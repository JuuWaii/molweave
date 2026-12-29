// Synthetic hand-built metadata, never a claim of running a simulator.
import test from 'node:test'
import assert from 'node:assert/strict'
import {params, verifySource, verifyView} from '../assets/periodic-rdf.js'
import {dumpSelection, frameRange, mappedElements, stepsText} from '../assets/lammps-dump.js'
import {inputForm, setup, results, shellInfo, precision} from '../assets/rdf-view.js'

const hash='a'.repeat(64)
const s={format:'lammps',source_sha256:hash,example:false,frames:4,atoms:3,positions:12,pairs:12,
  steps:[0,100,200,300],stride:100,origin:[-4,2,-1],box:[8,8,8],columns:['type','zs','id','xs','ys'],
  scaled:true,types:[{type:4,count:1},{type:9,count:2}],allowed_elements:['Ar','Ne','Kr'],
  rounded_box:false,rounded_coordinates:0,outside:0,units:'metal',notes:['<script>not HTML</script>']}
const mapping=[{type:4,symbol:'Ar'},{type:9,symbol:'Ne'}]
const f={kind:'test',first:'2',last:'4',units:'metal',mapping,a:'Ar',b:'Ne',radius:'4',bins:'1'}
const q={...params(s,f),source_sha256:hash}
const build=()=>{
  const {steps,stride,origin,box,columns,scaled,types,rounded_box,rounded_coordinates,outside,units}=s
  const block=(frames,count)=>({frames,rows:[{index:1,count,cumulative:count,lo:0,hi:4,mid:2,
    shell_volume:256*Math.PI/3,n:count/frames,g:3*count/(Math.PI*frames)}]})
  return {...block(3,5),atoms:3,positions:9,pairs:9,elements:[{symbol:'Ne',count:2},{symbol:'Ar',count:1}],
    center:'Ar',neighbor:'Ne',n_a:1,n_b:2,effective_b:2,example:false,box,volume:512,bins:1,radius:4,bin_width:4,
    blocks:[{first:1,last:1,...block(1,1)},{first:2,last:3,...block(2,4)}],
    source_sha256:hash,source_type:'test',notes:s.notes,format:'lammps',preview_id:'a'.repeat(32),expires_in:600,
    dump:{frames:4,steps,stride,origin,box,columns,scaled,types,rounded_box,rounded_coordinates,outside,
      units,mapping,first:2,last:4,xyz_sha256:'b'.repeat(64)}}
}

test('custom dump inspect binds format, source, original steps, shape, columns and actual types before rendering',()=>{
  verifySource(s,hash,true)
  assert.throws(()=>verifySource(s,hash))
  verifySource({...s,scaled:false,columns:['y','type','id','x','z'],units:null},hash,true)
  for(const patch of [
    {format:null},{frames:3},{source_sha256:'b'.repeat(64)},{example:'yes'},{steps:[0,100,200,301]},
    {steps:[100,200,300]},{steps:[-100,0,100,200]},{stride:0},{stride:0.5},{units:'lj'},
    {origin:[-1,2,NaN]},{box:[0,1,2]},{box:[8,8,8,8]},{rounded_box:1},{outside:13},{rounded_coordinates:37},
    {scaled:false},{columns:['type','zs','id','ys','ys']},{columns:[...s.columns,'extra']},{columns:['x','y','z','type','id']},
    {types:[{type:1,count:2},{type:1,count:1}]},{types:[{type:0,count:3}]},{types:[{type:2,count:1}]},
    {allowed_elements:['<i>']},{allowed_elements:['Si','Si']},{notes:[null]}
  ]) assert.throws(()=>verifySource({...s,...patch},hash,true),Error,JSON.stringify(patch))
})

test('frame selection separates one-based inclusive indices from step zero, keeps exact range and interval',()=>{
  assert.deepEqual(frameRange(s,'1','4'),{first:1,last:4})
  assert.equal(stepsText(s,1,4),'原帧 1–4 · 步 0–300')
  assert.equal(stepsText(s,2,2),'原帧 2 · 步 100')
  assert.equal(stepsText(s,2,4),'原帧 2–4 · 步 100–300')
  for(const pair of [['0','4'],['1','1'],['4','3'],['1','5'],['','4'],['1.0','3'],['1','3e0'],['100','300']])
    assert.throws(()=>frameRange(s,...pair))
  assert.deepEqual(q,{format:'lammps',source_sha256:hash,first:2,last:4,units:'metal',mapping,
    box:[8,8,8],radius:4,bins:1,source_type:'test',center:'Ar',neighbor:'Ne'})
  assert.deepEqual(params(s,{...f,x:'21',y:'21',z:'21'}).box,s.box)
  assert.throws(()=>params(s,{...f,x:'21',radius:'4.00000001'}))
})

test('mapping is explicit, stable, exhaustive, many-to-one and restricted to the declared unit system',()=>{
  const merged=[mapping[0],{type:9,symbol:'Ar'}]
  assert.deepEqual(mappedElements(s,merged),[{symbol:'Ar',count:3}])
  assert.equal(params(s,{...f,mapping:merged,b:'Ar'}).neighbor,'Ar')
  assert.throws(()=>params(s,{...f,mapping:merged}))
  assert.throws(()=>params(s,{...f,b:'Ar'}))
  assert.throws(()=>params(s,{...f,a:'Kr'}))
  assert.equal(dumpSelection({...s,units:null},{...f,units:'real'}).request.units,'real')
  for(const units of ['real','lj','',null]) assert.throws(()=>params(s,{...f,units}))
  for(const m of [[],mapping.slice(0,1),[...mapping].reverse(),[...mapping,mapping[0]],
    [mapping[0],{type:9,symbol:'ne'}],[mapping[0],{type:9,symbol:'9'}]])
    assert.throws(()=>mappedElements(s,m))
  assert.throws(()=>mappedElements({...s,example:true},merged))
  assert.throws(()=>params({...s,example:true},f))
  assert.equal(params({...s,example:true},{...f,kind:'example'}).source_type,'example')
})

test('RDF reply matches the original dump and the selected subset even with element order determined by ID',()=>{
  verifyView(build(),q,s)
  for(const patch of [{frames:3},{first:1},{last:3},{steps:[0,100,200,400]},{stride:101},
    {origin:[0,0,0]},{box:[8,8,8.1]},{columns:[...s.columns].reverse()},{scaled:false},
    {rounded_box:true},{rounded_coordinates:1},{outside:1},{units:'real'},{xyz_sha256:'wrong'},
    {mapping:[mapping[1],mapping[0]]},{types:[{type:4,count:2},{type:9,count:1}]}]) {
    const v=build()
    v.dump={...v.dump,...patch}
    assert.throws(()=>verifyView(v,q,s),Error,JSON.stringify(patch))
  }
  for(const patch of [{format:''},{dump:null},{frames:4,positions:12,pairs:12},{n_b:1},{n_a:2},
    {elements:[{symbol:'Ne',count:1},{symbol:'Ar',count:2}]}]) assert.throws(()=>verifyView({...build(),...patch},q,s))
  const v=build()
  v.blocks[0].first=2
  assert.throws(()=>verifyView(v,q,s))
})

test('dump UI distinguishes the selected interval, source steps, IDs and coordinate disclosure from XYZ',()=>{
  assert.match(inputForm(true),/xs ys zs/)
  const html=setup(s)
  assert.match(html,/type 4 · 1 个/)
  assert.doesNotMatch(html,/id="rdf-x"|<script>/)
  assert.match(html,/&lt;script&gt;/)
  const v=build()
  const out=results(v)
  assert.match(out,/原帧 2–4 · 步 100–300/)
  assert.match(out,/type 9 → Ne/)
  assert.match(out,/选用帧的全部换算坐标、原子 ID/)
  assert.match(out,/原文件共 4 帧 · 步 0–300/)
  assert.match(out,/XYZ · SHA-256　<code>b{64}/)
  assert.doesNotMatch(out,/type="checkbox" checked|<script>|确认附上全部帧坐标/)
  assert.match(shellInfo(v,0),/原帧/)
  assert.match(precision(v,0),/原帧 2 · 步 100/)
  assert.match(precision(v,0),/原帧 3–4 · 步 200–300/)
})
