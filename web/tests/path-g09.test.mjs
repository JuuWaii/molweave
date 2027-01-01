import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {replayView} from '../assets/path-replay-view.js'
import {previewDeparture} from '../assets/preview-leave.js'
import {exchangeZip} from '../assets/path-exchange.js'
import {fileError,validPreview} from '../assets/path-g09-data.js'
import {panel,result} from '../assets/path-g09-view.js'
import exchange from './path-exchange.cjs'
import g09 from './path-g09.cjs'

const raw=Buffer.from('FORMATTING ONLY')
const logs=['a','b','c'].map(x=>Buffer.from('synthetic '+x))
const hashes=logs.map(b=>createHash('sha256').update(b).digest('hex'))
const v=exchange.fixture(raw)
const review=()=>g09.example(v,logs)

test('local three-log picker requires the original accepted handoff and individual consent',()=>{
  for(const [order,issue] of [[null,''],['AB','negative'],['BA','soft']])
    assert.doesNotMatch(replayView(exchange.fixture(raw,order,issue)),/pg-open|pg-logs/)
  assert.match(replayView(v),/px-open.*pg-open.*pp-open/s)
  assert.match(panel(),/MW126.*Input orientation.*multiple.*pg-consent.*pg-check.*disabled/s)
  assert.doesNotMatch(panel(),/pg-share|pg-save|pp-start/)
  const files=[{name:'A.LOG',size:1},{name:'2.Out',size:2097152},{name:'3.log',size:77}]
  assert.equal(fileError(files),'')
  assert.ok(fileError(files.concat(files))&&fileError(files.slice(1))&&fileError([]))
  for(const x of [{size:0},{size:2**21+1},{size:1.3},{name:'secret.gjf'},{name:'../secret.log'},{name:'secret\n.log'}]) {
    const problem=fileError([files[0],{...files[1],...x},files[2]])
    assert.match(problem,/第 2 份/)
    assert.doesNotMatch(problem,/secret/)
  }
})

test('unordered inputs bind to MW126 by title, geometry, assignment and the three raw digests',()=>{
  for(const order of ['AB','BA']) for(const ver of ['0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0','0.130.0']) {
    const original=exchange.fixture(raw,order)
    original.package_version=original.descent.package_version=ver
    const x=g09.example(original,logs)
    assert.ok(validPreview(x,original,hashes))
    assert.equal(validPreview(x,original,[...hashes].reverse()),false)
    x.result.frames.forEach((f,i)=>f.log_index=3-i)
    assert.ok(validPreview(x,original,[...hashes].reverse()))
  }
  for(const edit of [
    r=>r.assignment='AB',r=>r.sha256=v.descent.sha256,r=>r.descent_zip_sha256=v.sha256,r=>r.source.peak_index++,
    r=>r.route+=' Opt',r=>r.package_version='0.123.0',r=>r.revision='F.01',r=>r.electrons++,r=>r.basis_functions++,
    r=>r.frames.reverse(),r=>r.frames.pop(),r=>r.frames[1].title+='x',r=>r.frames[0].xyz_sha256=hashes[0],
    r=>r.frames[1].log_index=1,r=>r.frames[0].sign*=-1,r=>r.frames[1].image++,r=>r.frames[2].step++,
    r=>r.frames[2].scf_line=0,r=>r.frames[0].gjf_sha256='broken',r=>delete r.synthetic
  ]) {
    const x=review()
    edit(x.result)
    assert.equal(validPreview(x,v,hashes),false,String(edit))
  }
})

test('reject inconsistent SCF, absolute, direction and relative readings before offering a download',()=>{
  const x=review()
  assert.ok(validPreview(x,v,hashes))
  for(const edit of [
    r=>r.frames[0].conv=Infinity,r=>r.frames[0].max_error_angstrom=.01,r=>r.frames[1].iterations[0][2]=-1,
    r=>r.frames[1].iterations[0][3]=.4,r=>r.frames[2].cycles=4,r=>r.frames[0].archive_energy_eh++,
    r=>r.frames[2].energy_printed_eh='1.2',r=>r.frames[1].energy_eh++,r=>r.frames[2].g09_eh=NaN,
    r=>r.frames[0].xtb_kj_mol++,r=>r.frames[1].g09_kj_mol*=-1,r=>r.frames[2].shift_kj_mol++,
    r=>r.differences.reverse(),r=>r.differences[0].right='peak',r=>r.differences[2].g09_kj_mol*=-1,
    r=>r.g09_order.reverse(),r=>r.xtb_order.pop(),r=>r.order_changed=!r.order_changed
  ]) {
    const changed=review()
    edit(changed.result)
    assert.equal(validPreview(changed,v,hashes),false,String(edit))
  }
  for(const error of [{expires_in:601},{expires_in:0},{preview_id:'?'},{preview_id:null}])
    assert.equal(validPreview({...x,...error},v,hashes),false)
})

test('labels synthetic formats, close energies and independent zeroes, escapes server text',()=>{
  const x=review()
  x.result.warnings.push('<script>')
  const html=result(x)
  assert.match(html,/合成格式测试，未执行 Gaussian.*接近.*同方法的 A.*G09 相对值.*峰帧 − B.*IRC.*Eh.*原日志.*pg-share.*pg-save.*disabled/s)
  assert.doesNotMatch(html,/<script>|pp-start|pg-start/)
  x.result.differences[0].g09_kj_mol=0
  assert.match(result(x),/B = A/)
  x.result.differences[0].g09_kj_mol=review().result.differences[0].g09_kj_mol
  for(const f of x.result.frames) assert.ok(html.includes(f.energy_printed_eh)&&html.includes(f.log_sha256))
  for(const d of x.result.differences) assert.ok(html.includes(String(d.g09_kj_mol)))
})

test('only the tiny scoped revoke may leave, and other coordinate archives cannot be substituted',async()=>{
  const d=previewDeparture(),body=JSON.stringify({preview_id:review().preview_id})
  const api='/api/path-g09/'
  assert.ok(!d.keep(api+'revoke',body))
  d.hide(()=>{
    assert.ok(d.keep(api+'revoke',body))
    for(const k of ['preview','download','revoke/','revoke?x']) assert.ok(!d.keep(api+k,body))
    for(const x of [body+' ',body.replace('preview_id','task_id'),body.slice(0,-1)]) assert.ok(!d.keep(api+'revoke',x))
  })
  const headers=new Headers(exchange.headers(raw,Buffer.alloc(90)))
  let touched=false
  const reply={headers,status:200,blob:()=>{touched=true}}
  await assert.rejects(exchangeZip(reply,v.sha256,new AbortController().signal,'g09'))
  headers.set('Content-Disposition','attachment; filename="MW-path-G09.zip"')
  await assert.rejects(exchangeZip(reply,v.sha256,new AbortController().signal,true))
  headers.set('Content-Length',String(2**21+1))
  await assert.rejects(exchangeZip(reply,v.sha256,new AbortController().signal,'g09'))
  assert.equal(touched,false)
})
