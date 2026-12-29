import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import test from 'node:test'
import {params, sourceHash, verifySource, verifyView} from '../assets/periodic-rdf.js'
import {chart, chartLayout, fmt, nearestBin, precision, results, setup, shellInfo, shellTable, start} from '../assets/rdf-view.js'

const hash='a'.repeat(64)
const source={frames:3,atoms:3,positions:9,pairs:9,source_sha256:hash,example:false,
  elements:[{symbol:'Ar',count:1},{symbol:'Ne',count:2}]}
const fields={a:'Ar',b:'Ne',kind:'test',x:'8',y:'10',z:'12',radius:'4',bins:'4'}
const request={source_sha256:hash,...params(source,fields)}
// Ar at the origin. Ne pairs along x and y at (7.5,1), (4,-9) and (18.5,2).
// Minimum distances by hand: (0.5,1), (4,1), (2.5,2). The exact outer 4 is excluded.
function fixture() {
  function rows(counts,frames) {
    let cumulative=0
    return counts.map((count,i)=>{
      const shell_volume=4*Math.PI*((i+1)**3-i**3)/3
      cumulative+=count
      return {index:i+1,lo:i,hi:i+1,mid:i+.5,count,cumulative,shell_volume,n:cumulative/frames,
        g:count/(frames*2*shell_volume/960)}
    })
  }
  return {...source,...request,volume:960,bin_width:1,n_a:1,n_b:2,effective_b:2,
    rows:rows([1,2,2,0],3),blocks:[
      {first:1,last:1,frames:1,rows:rows([1,1,0,0],1)},
      {first:2,last:3,frames:2,rows:rows([0,1,2,0],2)}
    ],notes:['<img src=x>'],preview_id:'a'.repeat(32),expires_in:600}
}

test('periodic RDF hashes submitted UTF-8 bytes including BOM and CRLF, limits bytes before inspection',async()=>{
  const text='\ufeff2\r\n手工构造\r\nAr 0 0 0\r\nNe 0 1 0\r\n'.repeat(2)
  assert.equal(await sourceHash(text),createHash('sha256').update(text).digest('hex'))
  assert.notEqual(await sourceHash(text),await sourceHash(text.replaceAll('\r\n','\n')))
  await assert.rejects(sourceHash(''),/XYZ/)
  await assert.rejects(sourceHash('测'.repeat(3*1024*1024)),/8 MiB/)
  verifySource(source,hash)
  for(const v of [{source_sha256:'wrong'},{atoms:2},{positions:8},{pairs:8},{frames:1},
    {elements:[{symbol:'Ar',count:1},{symbol:'Ar',count:2}]},{elements:[{symbol:'<b>',count:3}]}])
    assert.throws(()=>verifySource({...source,...v},hash))
})

test('periodic RDF enforces explicit species, source, decimal limits, half box and finite bins',()=>{
  assert.deepEqual(params(source,fields),{box:[8,10,12],center:'Ar',neighbor:'Ne',radius:4,bins:4,source_type:'test'})
  assert.equal(params(source,{...fields,kind:'md',bins:'500',a:'Ne'}).center,'Ne')
  const demo={...source,example:true}
  assert.equal(params(demo,{...fields,kind:'example'}).source_type,'example')
  assert.throws(()=>params(demo,{...fields,kind:'md'}))
  assert.equal(params(source,{...fields,radius:'.01000000000'}).radius,.01)
  assert.equal(params(source,{...fields,z:'7.99999998',radius:'3.99999999'}).radius,3.99999999)
  for(const patch of [
    {a:''},{b:'Ar'},{b:'Si'},{kind:''},{kind:'example'},{x:''},{y:'.99'},{z:'1001'},{x:'1e2'},
    {radius:'0.00999'},{radius:'4.00000001'},{radius:'3.999999999'},{radius:'Infinity'},{radius:'3.5 Å'},
    {radius:'3,5'},{bins:'1.2'},{bins:'501'},{bins:'0'},{bins:'1e2'},{bins:'  '},{bins:'NaN'}
  ]) assert.throws(()=>params(source,{...fields,...patch}),Error,JSON.stringify(patch))
})

test('periodic RDF guards frame order, box, element selection, row values and independent block totals',()=>{
  verifyView(fixture(),request,source)
  for(const patch of [
    v=>v.source_sha256='b'.repeat(64),v=>v.example=true,v=>v.center='Ne',v=>v.neighbor='Ar',
    v=>v.box=[8,12,10],v=>v.volume=959,v=>v.bin_width=.5,v=>v.radius=3,v=>v.effective_b=1,
    v=>v.bins=1,v=>v.source_type='md',v=>v.preview_id='?',v=>v.expires_in=601,v=>v.expires_in=0,
    v=>v.rows.pop(),v=>v.rows.reverse(),v=>v.rows[0].mid=1,v=>v.rows[1].count=1,v=>v.rows[3].n=0,
    v=>v.rows[3].g=1e-16,v=>v.rows[1].g=Infinity,v=>v.blocks[1].first=1,v=>v.blocks[1].rows[0].count=-1,
    v=>v.blocks[0].rows[0].n=1/3,v=>v.blocks[1].rows[3].cumulative=0,v=>v.blocks.pop(),
    v=>{for(const row of v.blocks[0].rows) Object.assign(row,{g:0,count:0,n:0,cumulative:0})}
  ]) {
    const v=fixture()
    patch(v)
    assert.throws(()=>verifyView(v,request,source),/不符/,String(patch))
  }
})

test('periodic RDF aligns the g midpoint and strict N upper edge at 1, 4 and 500 bins',()=>{
  for(const width of [258,535,810]) for(const bins of [1,4,500]) {
    const v={...fixture(),bins,rows:Array.from({length:bins},()=>({g:0,n:0}))}
    const L=chartLayout(width,v)
    for(let i=0;i<bins;i++) {
      assert.equal(nearestBin(v,L,L.mid(i),L.top+2),i)
      assert.equal(nearestBin(v,L,L.hi(i),L.lower+2),i)
      assert.ok(Math.abs(L.hi(i)-L.mid(i)-L.span/(2*bins))<1e-10)
      assert.equal(L.g(i),L.base)
      assert.equal(L.n(i),L.bottom)
    }
    assert.equal(nearestBin(v,L,-1,0),0)
    assert.equal(nearestBin(v,L,L.w,0),bins-1)
    const svg=chart(v,L,0)
    assert.doesNotMatch(svg,/NaN|Infinity|undefined/)
    assert.match(svg,/N\(&lt;r\)/)
    assert.match(svg,/距离 r \/ Å/)
  }
  const v=fixture(),L=chartLayout(320,v)
  assert.ok(L.g(0)<L.g(1))
  assert.equal(L.n(2),L.n(3))
  assert.equal(L.n(2),L.lower)
})

test('periodic RDF separates example, user source, zero bin and cumulative results without HTML injection',()=>{
  const v=fixture()
  assert.match(start(),/普通 XYZ/)
  assert.match(setup(source),/请选择/)
  assert.match(setup({...source,example:true}),/手工示例/)
  const html=results(v)
  assert.doesNotMatch(html,/<img|type="checkbox" checked/)
  assert.match(html,/&lt;img src=x&gt;/)
  assert.match(html,/确认附上全部帧坐标/)
  assert.match(html,/data-rdf="download" disabled/)
  assert.match(shellInfo(v,3),/\[3, 4\) Å/)
  assert.ok(precision(v,3).includes(String(5/3)))
  assert.match(shellTable(v,0,3),/data-index="4" aria-current="true"/)
  assert.equal(fmt(0),'0')
  assert.equal(fmt(NaN),'—')
  for(const n of [1e-19,5e-7,8.341e18]) assert.equal(Number(fmt(n)),n)
})
