import test from 'node:test'
import assert from 'node:assert/strict'
import exchange from './path-exchange.cjs'
import { exchangeFrames, exchangeView, exchangeZip } from '../assets/path-exchange.js'
import { validEndReplay } from '../assets/end-replay.js'
import { replayView } from '../assets/path-replay-view.js'
import { currentRelease } from '../assets/releases.js'

const sample=Buffer.from('UI only')
const fixture=(order,issue)=>exchange.fixture(sample,order,issue)
const request={bytes:sample.length,hash:fixture().sha256,version:currentRelease,expected:null}

test('checked endpoints follow both assignments and the peak, independently of mode sign and source version',()=>{
  for(const assignment of ['AB','BA']) for(const version of ['0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0',currentRelease]) {
    const v=fixture(assignment)
    v.package_version=v.descent.package_version=version
    assert.ok(validEndReplay(v,request))
    const frames=exchangeFrames(v)
    assert.deepEqual(frames.map(f=>f.role),['A','peak','B'])
    for(const [i,f] of frames.entries()) {
      assert.equal(f.frame,i)
      if(i===1) {
        assert.equal(f.image,v.descent.neb.peak_index)
        assert.equal(f.atoms,v.descent.peak.atoms)
        assert.equal(f.energy_eh,v.descent.peak.energy_eh)
      } else {
        const j=assignment.indexOf(f.role)
        const last=v.descent.result.sides[j].trajectory.at(-1)
        assert.equal(f.sign,2*j-1)
        assert.equal(f.atoms,last.atoms)
        assert.equal(f.energy_eh,last.energy_eh)
        assert.equal(f.step,last.step)
      }
    }
    const ui=exchangeView(v)
    assert.match(ui,/A 落点 · VMD 0.*峰帧 · VMD 1.*B 落点 · VMD 2/s)
    assert.match(ui,/0\.005.*0\.010 Å.*PBE0.*6-31G.*path\.xyz.*同一原 ZIP.*MW-path\.zip/s)
    assert.ok(ui.includes(v.sha256))
    assert.doesNotMatch(ui,/script|<iframe|data-act=|pm-share|pm-start|自动计算/)
    assert.equal(exchangeView(v.descent),'')
    assert.equal(exchangeView({...v,exchange:undefined}),'')
  }
})

test('a blocked offer keeps the four views and an escaped reason but gives no action',()=>{
  for(const [order,issue] of [['AB','soft'],['BA','negative'],[null,'']]) {
    const v=fixture(order,issue)
    assert.ok(validEndReplay(v,request))
    const html=replayView(v)
    assert.match(html,/pr-save.*px-reason.*pr-frequencies.*pr-sides.*pr-neb.*pr-peak/s)
    assert.doesNotMatch(html,/px-save|px-open/)
    v.exchange.reasons=['<img src="x">']
    assert.match(exchangeView(v),/&lt;img/)
    assert.doesNotMatch(exchangeView(v),/<img/)
    v.exchange=fixture(order||'AB').exchange
    assert.equal(exchangeFrames(v),null)
  }
})

test('wrong provenance, energies, numbering, roles and duplicate rows are never shown for download',()=>{
  for(const mutate of [
    v=>v.exchange.available='true',v=>v.exchange.frames.reverse(),v=>v.exchange.frames.pop(),
    v=>v.exchange.frames[1]=v.exchange.frames[2],v=>v.exchange.frames[0].role='B',
    v=>v.exchange.frames[0].sign*=-1,v=>v.exchange.frames[2].step--,
    v=>v.exchange.frames[0].frame=1,v=>v.exchange.frames[1].image--,
    v=>v.exchange.frames[1].energy_eh+=.0001,v=>v.exchange.frames[2].energy_eh=NaN,
    v=>v.exchange.frames[0].energy_eh-=1e-10,v=>v.exchange.frames[1].step=0,
    v=>v.exchange.frames[2].image=1,v=>v.exchange.reasons=['unexpected'],
    v=>v.descent.peak.candidate=false,v=>v.descent.result.assignment='AB',
    v=>v.result.sides[1].reference='B',v=>v.result.sides[1].source_energy_eh+=1e-10,
    v=>v.descent.result.sides[1].trajectory.at(-1).energy_eh-=1e-10
  ]) {
    const v=fixture('BA')
    mutate(v)
    assert.equal(exchangeFrames(v),null,String(mutate))
    assert.doesNotMatch(exchangeView(v),/px-save|px-open/)
  }
})

test('attachment metadata is checked before reading bytes, with a separate original and download hash',async()=>{
  const body=Buffer.alloc(100),h=exchange.headers(sample,body)
  for(const patch of [
    {'Content-Type':'text/plain'},{'Content-Encoding':'gzip'},{'Content-Length':'0'},
    {'Content-Length':String(1024**2+1)},{'Content-Length':'123.4'},
    {'Content-Disposition':'attachment; filename="old.zip"'},
    {'X-MolWeave-Source-SHA256':h['X-MolWeave-Zip-SHA256']},{'X-MolWeave-Zip-SHA256':'bad'}
  ]) {
    let reads=0
    const res={status:200,headers:new Headers({...h,...patch}),blob:()=>{reads++}}
    await assert.rejects(exchangeZip(res,request.hash,new AbortController().signal),/三点 ZIP/)
    assert.equal(reads,0)
  }
})
