import assert from 'node:assert/strict'
import test from 'node:test'
import {checkDetail, frameChart, memberTable, reading} from '../assets/rdf-neighbors.js'

// Independent hand count for two equal-weight frames in an 8 Å cell.
function fixture(dump=false) {
  const id=n=>dump?[11,23,92,99,103,125][n-1]:null
  const step=n=>dump?(n-1)*10:null
  const frame=dump?3:1,shell=2
  const v={preview_id:'a'.repeat(32),source_sha256:'c'.repeat(64),frames:2,
    center:'Ar',neighbor:'Ne',n_a:1,effective_b:5,atoms:6,box:[8,8,8],radius:4,bins:4,
    rows:[null,{lo:1,hi:2,n:2.5,count:3,cumulative:5}]}
  if(dump) v.dump={first:3,last:4,steps:[0,10,20,30]}
  const center={row:1,id:id(1)}
  const m=(row,x,region,local_row,shift=0)=>({row,id:id(row),symbol:'Ne',delta:[x,0,0],
    distance:Math.abs(x),region,local_row,shift:[shift,0,0],half:[Math.abs(x)===4,false,false]})
  const d={preview_id:v.preview_id,detail_id:'_'.repeat(32),expires_in:600,source_sha256:v.source_sha256,
    center:v.center,neighbor:v.neighbor,centers:[center],center_row:1,center_id:id(1),
    frame,step:step(frame),shell,lo:1,hi:2,count:2,cumulative:3,mean:2.5,
    frames:[{frame,step:step(frame),count:2,cumulative:3},{frame:frame+1,step:step(frame+1),count:1,cumulative:2}],
    members:[m(4,.999999999999,'inner',2),m(2,-1,'shell',3,-1),m(3,1,'shell',4),
      m(6,2,'outside',null),m(5,4,'outside',null,-1)]}
  return {v,d,t:{frame,shell}}
}

test('RDF neighbors preserve original XYZ rows, true ID/step and separate instantaneous and mean counts',()=>{
  for(const dump of [false,true]) {
    const {v,d,t}=fixture(dump)
    assert.equal(checkDetail(d,v,t),d)
    assert.equal(checkDetail(d,v,{...t,center_row:1},d.centers),d)
    const html=memberTable(d,'all',0,true)
    assert.equal((html.match(/data-region=/g)||[]).length,5)
    assert.match(html,dump?/ID 23 · 行 2/:/原子行 2/)
    assert.match(html,/半盒 X 平局/)
    assert.match(html,/0\.999999999999/)
    assert.match(html,/X −1/)
    assert.match(html,/2<small>VMD 1<\/small>/)
    const text=reading(d)
    for(const s of ['本壳','上沿内均值','2 个','3 个','2.5 个 / 中心']) assert.ok(text.includes(s),s)
    assert.match(memberTable(d,'shell',0),/显示 2 \/ 5/)
    assert.match(memberTable(d,'outside',0),/显示 2 \/ 5/)
    assert.match(memberTable(d,'image',0),/显示 2 \/ 5/)
    assert.match(memberTable(d,'inner',0),/显示 1 \/ 5/)
    assert.match(frameChart(d),dump?/原帧 3 至 4/:/原帧 1 至 2/)
  }
})

test('RDF neighbors reject wrong parent, frame, step, identities, stale centers, order, vector, edge and counts',()=>{
  for(const mutate of [
    d=>d.preview_id='b'.repeat(32),d=>d.source_sha256='d'.repeat(64),d=>d.expires_in=601,d=>d.detail_id='',
    d=>d.center='Ne',d=>d.neighbor='Ar',d=>d.center_row=2,d=>d.center_id=null,d=>d.frame=1,d=>d.step=0,
    d=>d.centers[0].id=2,d=>d.centers[0].row=0,d=>d.centers.push({row:2,id:23}),
    d=>d.shell=1,d=>d.mean=3,d=>d.lo=.99,d=>d.hi=2.01,d=>d.cumulative=4,d=>d.count=1,d=>d.frames.reverse(),
    d=>d.frames[1].count=2,d=>d.frames[1].step=3,d=>d.frames[0].cumulative=2,d=>d.frames[0].frame=0,
    d=>d.members.pop(),d=>d.members[1].row=4,d=>d.members[0].id=2,d=>d.members[0].id=2**53,
    d=>d.members[0].symbol='<img>',d=>d.members[0].id=23,d=>d.members[0].row=1,d=>d.members[4].id=null,
    d=>d.members[0].shift[0]=.1,d=>d.members[4].shift=[1,0,0],d=>d.members[0].distance=1.01,
    d=>d.members[1].delta[0]=NaN,d=>d.members[1].delta[0]=.99999999999999,d=>d.members[4].half[0]=false,d=>d.members[1].half[1]=true,
    d=>d.members[1].local_row=2,d=>d.members[3].region='shell',d=>d.members[3].local_row=5,
    d=>d.members[0].delta[0]=1,d=>d.members[3].distance=0,d=>d.members[3].shift=[],
    d=>d.members.splice(1,2,d.members[2],d.members[1])
  ]) {
    const {d,t,v}=fixture(true)
    mutate(d)
    assert.throws(()=>checkDetail(d,v,t),/不符/,String(mutate))
  }
  const {d,t,v}=fixture(true)
  assert.throws(()=>checkDetail(d,v,{...t,center_row:2}),/不符/)
  assert.throws(()=>checkDetail(d,v,t,[{row:1,id:12}]),/不符/)
})

test('RDF neighbors use squared integer distances for nonterminating thirds and projected display ties',()=>{
  const {d,v,t}=fixture()
  v.radius=3.00000001
  v.bins=3
  const lo=v.radius/3,hi=v.radius*2/3
  Object.assign(d,{lo,hi})
  Object.assign(v.rows[1],{lo,hi})
  // Both print like 1 to eight significant digits. Only the second is >= lo.
  const values=[1.000000003333,1.000000003334,1.1,2.000000006667,4]
  d.members.forEach((m,i)=>{
    m.distance=values[i]
    m.delta[0]=values[i]
  })
  checkDetail(d,v,t)
  d.members[1].delta[0]=values[0]
  assert.throws(()=>checkDetail(d,v,t),/不符/)
})

test('RDF neighbors can display all-zero 2000-frame counts and the last page of a 2047-target list',()=>{
  const {d}=fixture()
  d.frames=Array.from({length:2000},(_,i)=>({frame:i+1,count:0,cumulative:0,step:null}))
  d.frame=2000
  const chart=frameChart(d)
  assert.doesNotMatch(chart,/NaN|Infinity|undefined/)
  assert.match(chart,/1951 至 2000/)
  assert.match(chart,/49\.5/)
  assert.match(chart,/2000 帧中的 50 帧/)
  assert.match(chart,/图内最高 0 个/)
  d.members=Array.from({length:2047},(_,i)=>({...d.members[3],row:i+2}))
  const table=memberTable(d,'all',255)
  assert.match(table,/256 \/ 256/)
  assert.match(table,/原子行 2048/)
  assert.equal((table.match(/data-region=/g)||[]).length,7)
  assert.match(memberTable(d,'shell',0),/没有目标/)
})

test('every original frame lies inside its chart page, including uneven selections and nonzero offsets',()=>{
  const {d}=fixture()
  for(const n of [2,50,51,101,1998]) {
    d.frames=Array.from({length:n},(_,i)=>({frame:i+3,step:20+i*10,count:i%2,cumulative:1}))
    let end=2
    for(const f of d.frames) {
      d.frame=f.frame
      const [_,first,last]=frameChart(d).match(/原帧 (\d+) 至 (\d+)/).map(Number)
      assert.ok(first<=f.frame&&f.frame<=last&&last-first<50)
      if(f.frame>end) assert.equal(first,end+1)
      end=last
    }
    assert.equal(end,n+2)
  }
})
