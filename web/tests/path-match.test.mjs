import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {validPreview,fileError} from '../assets/path-match-data.js'
import {panel,result} from '../assets/path-match-view.js'
import {replayView} from '../assets/path-replay-view.js'
import {previewDeparture} from '../assets/preview-leave.js'
import {exchangeZip} from '../assets/path-exchange.js'
import exchange from './path-exchange.cjs'
import match from './path-match.cjs'

const raw=Buffer.from('UI fixture only')
const files=['first','second'].map(s=>Buffer.from(s))
const hashes=files.map(b=>createHash('sha256').update(b).digest('hex'))
const v=exchange.fixture(raw)
const sample=()=>match.fixture(v,files)
const accepts=x=>validPreview(x,v,hashes)

test('path receipts only appear for an eligible minima ZIP, with no live job or pre-checked grant',()=>{
  for(const [a,why] of [[null,''],['AB','negative'],['BA','soft']])
    assert.doesNotMatch(replayView(exchange.fixture(raw,a,why)),/pmt-open|pmt-files/)
  assert.doesNotMatch(replayView(v.descent),/pmt-open/)
  assert.match(replayView(v),/px-open.*pg-open.*pp-open.*pmt-open.*pmt-files.*multiple.*pmt-consent.*pmt-check.*disabled/s)
  assert.doesNotMatch(panel(),/ checked|pm-consent|pm-save|pm-share|pmt-save|<iframe|<script/)
  const f={name:'untrusted',size:2**21}
  assert.equal(fileError([f]),'')
  assert.equal(fileError([f,f]),'')
  for(const bad of [[],[f,f,f],[{size:0}],[f,{size:2**21+1}],[f,{size:1.1}]])
    assert.ok(fileError(bad)&&!fileError(bad).includes('untrusted'))
})

test('AB and BA, independent columns, current and historic minima, receipt order and exact lineage',()=>{
  for(const assignment of ['AB','BA']) for(let version=124;version<=130;version++) {
    const original=exchange.fixture(raw,assignment)
    original.package_version=original.descent.package_version=`0.${version}.0`
    for(const methods of [['pyscf'],['g09'],['pyscf','g09']]) {
      const bytes=files.slice(0,methods.length),selected=hashes.slice(0,methods.length)
      const x=match.fixture(original,bytes,99,methods)
      x.result.reports.forEach(r=>r.version=`0.${Math.max(version,r.method==='pyscf'?127:128)}.0`)
      assert.ok(validPreview(x,original,selected))
      if(methods.length===1) {
        assert.doesNotMatch(result(x),/G09 − PySCF/)
        assert.ok(!validPreview(x,original,hashes))
      } else {
        assert.ok(!validPreview(x,original,[...hashes].reverse()))
        x.result.reports.forEach(r=>r.index=3-r.index)
        assert.ok(validPreview(x,original,[...hashes].reverse()))
      }
    }
  }
})

test('reject mismatched identities, method versions, fingerprints, original steps, roles and numerical evidence',()=>{
  assert.ok(accepts(sample()))
  for(const edit of [
    r=>r.sha256=hashes[0],r=>r.assignment='AB',r=>r.descent_zip_sha256=r.sha256,r=>r.package_version='0.124.0',
    r=>r.electrons++,r=>r.atoms_count--,r=>r.synthetic=false,r=>r.reports[0].synthetic=1,r=>r.reports[1].synthetic=false,
    r=>r.reports[1].method='pyscf',r=>r.reports[1].index=1,r=>r.reports.reverse(),r=>r.reports[0].engine='Injected',
    r=>r.reports[0].version='0.126.0',r=>r.reports[1].version='0.127.0',r=>r.reports[0].version='0.129.1',
    r=>r.reports[0].version='0.130.1',r=>r.reports[0].version='0.131.0',r=>r.reports[1].sha256=hashes[0],r=>r.frames.reverse(),
    r=>r.frames[1].image++,r=>r.frames[0].sign*=-1,r=>r.frames[2].step--,r=>r.frames[1].xyz_sha256=r.frames[0].xyz_sha256,
    r=>r.frames[0].eh.xtb='0',r=>r.frames[1].eh.g09='-1e999',r=>r.frames[0].eh.pyscf='</b>',r=>r.frames[0].cycles.g09=0,
    r=>r.frames[0].evidence_sha256.pyscf='x',r=>delete r.frames[2].eh.pyscf,r=>r.frames[2].relative.extra=0,
    r=>r.frames[1].relative.g09++,r=>r.frames[1].cycles.pyscf=81,r=>r.differences.reverse(),r=>r.differences[0].left='peak',
    r=>r.differences[1].values.xtb=Infinity,r=>r.differences[1].shifts.pyscf++,r=>r.differences[0].g09_minus_pyscf*=-1,
    r=>r.order_changed=!r.order_changed,r=>r.orders.g09.reverse(),r=>r.orders.xtb.pop(),r=>r.orders.pyscf[1]='A'
  ]) {
    const x=sample()
    edit(x.result)
    assert.equal(accepts(x),false,String(edit))
  }
  for(const bad of [{preview_id:''},{expires_in:601},{expires_in:0}]) assert.ok(!accepts({...sample(),...bad}))
})

test('a simulated PySCF-only report is not labelled as a Gaussian experiment',()=>{
  const x=match.fixture(v,files.slice(0,1),0,['pyscf'])
  x.result.synthetic=x.result.reports[0].synthetic=true
  assert.ok(validPreview(x,v,hashes.slice(0,1)))
  assert.match(result(x),/PySCF 合成格式测试，未执行 PySCF/)
  assert.doesNotMatch(result(x),/Gaussian|G09/)
  x.result.synthetic=false
  assert.ok(!validPreview(x,v,hashes.slice(0,1)))
})

test('original precision, exact ties, distinct zero points, caveats and escaped text',()=>{
  const x=sample(),r=x.result
  r.warnings.push('<img src=x>')
  r.limits.push('<script>')
  r.interpretation='<input>'
  r.differences[0].values.g09=0
  const html=result(x)
  assert.match(html,/合成格式测试.*B = A.*各自相对 A.*G09 − PySCF.*没有原日志.*pmt-evidence.*comparison.svg.*pmt-save.*disabled/s)
  assert.doesNotMatch(html,/<script|<img|<input>|<iframe|pp-start|pg-save/)
  for(const f of r.frames) for(const value of [f.xyz_sha256,...Object.values(f.eh),...Object.values(f.evidence_sha256)])
    assert.ok(html.includes(value))
})

test('match downloads reject other ZIPs and wrong size or hashes, only exact revoke is retained on leave',async t=>{
  // Node's Blob has arrayBuffer but FileReader belongs to the browser.
  const prior=globalThis.FileReader
  globalThis.FileReader=class {
    async readAsArrayBuffer(blob) {
      this.result=await blob.arrayBuffer()
      this.onloadend()
    }
  }
  t.after(()=>{if(prior) globalThis.FileReader=prior;else delete globalThis.FileReader})
  const d=previewDeparture(),body=JSON.stringify({preview_id:sample().preview_id}),base='/api/path-match/'
  assert.ok(!d.keep(base+'revoke',body))
  d.hide(()=>{
    assert.ok(d.keep(base+'revoke',body))
    for(const k of ['download','preview','revoke?','revoke/']) assert.ok(!d.keep(base+k,body))
    assert.ok(!d.keep(base+'revoke',body+' '))
  })
  const bytes=Buffer.alloc(50)
  bytes.write('PK\x03\x04')
  const headers=new Headers(exchange.headers(raw,bytes))
  const get=()=>exchangeZip(new Response(bytes,{headers}),v.sha256,new AbortController().signal,'match')
  for(const name of ['MW-path.zip','MW-path-G09.zip','MW-path-PBE0.zip']) {
    headers.set('Content-Disposition',`attachment; filename="${name}"`)
    await assert.rejects(get())
  }
  headers.set('Content-Disposition','attachment; filename="MW-path-match.zip"')
  assert.equal((await get()).size,bytes.length)
  for(const [key,value] of [['Content-Length','2097153'],['X-MolWeave-Source-SHA256',hashes[0]],['X-MolWeave-Zip-SHA256',hashes[1]]]) {
    const original=headers.get(key)
    headers.set(key,value)
    await assert.rejects(get())
    headers.set(key,original)
  }
})
