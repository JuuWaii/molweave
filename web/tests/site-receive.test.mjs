// Minimal invented envelopes. The end-to-end flow produces and reads real ZIPs.
import test from 'node:test'
import assert from 'node:assert/strict'
import {currentRelease} from '../assets/releases.js'
import {candidates,packageError,receiveEntry,validateReceived} from '../assets/site-receive.js'
import {siteResult} from '../assets/site-energy.js'

import {hash,example} from './site-report-fixture.mjs'

test('MW_WEB_SITE_RECEIVE · candidates are optional and scoped to the checked report',()=>{
  const {report}=example()
  assert.match(receiveEntry(report),/sr-open/)
  assert.equal(candidates({...report,report_version:'0.90.0'}).length,0)
  assert.equal(candidates({...report,site_runs:undefined}).length,0)
  assert.equal(candidates({...report,site_runs:[...report.site_runs,...report.site_runs]}).length,0)
  assert.equal(receiveEntry({...report,plan:{id:'xtb-gfn2'}}),'')
  report.site_runs[0].systems[0].system_id='s2'
  assert.match(receiveEntry(report),/请索取/)
  assert.equal(packageError([{size:2*1024*1024,name:'renamed'}]),'')
  for(const choice of [[],[{size:0}],[{size:1},{size:1}],[{size:2*1024*1024+1}]]) assert.ok(packageError(choice))
})
test('MW_WEB_SITE_RECEIVE · independent report and site versions, no project or archive actions in received result',()=>{
  const {report,q,v}=example()
  for(const version of ['0.91.0','0.94.0','0.95.0','0.96.0','0.97.0','0.98.0','0.99.0','0.100.0','0.101.0','0.102.0','0.103.0','0.104.0','0.105.0','0.106.0','0.107.0','0.108.0','0.109.0','0.110.0','0.111.0','0.112.0','0.113.0','0.114.0','0.115.0','0.116.0','0.117.0','0.118.0','0.119.0','0.120.0','0.121.0','0.122.0','0.123.0','0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0',currentRelease]) {
    report.report_version=v.report.version=version
    for(const source of ['0.94.0','0.95.0','0.96.0','0.97.0','0.98.0','0.99.0','0.100.0','0.101.0','0.102.0','0.103.0','0.104.0','0.105.0','0.106.0','0.107.0','0.108.0','0.109.0','0.110.0','0.111.0','0.112.0','0.113.0','0.114.0','0.115.0','0.116.0','0.117.0','0.118.0','0.119.0','0.120.0','0.121.0','0.122.0','0.123.0','0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0',currentRelease]) {
      v.site.version=source
      assert.equal(validateReceived(v,report,q),v)
    }
  }
  const html=siteResult(null,v.result,v.locations)
  assert.match(html,/s1-cp2k-pbe\.out/)
  assert.match(html,/B − A（s2 − s1）/)
  assert.match(html,/能量第 128 行/)
  assert.doesNotMatch(html,/siteDownload|<a |<img|<iframe|<script/)
})
test('MW_WEB_SITE_RECEIVE · hashes, inventory paths, system, values and output scope cannot drift',()=>{
  for(const change of [
    ({v})=>v.site.version='0.93.0',({v})=>v.site.commit='not-verified',({v})=>v.site.sha256=hash('d'),
    ({v})=>v.report.bytes++,({q})=>q.report.expected=null,({q})=>q.site.expected=hash('f'),
    ({v})=>v.result.plan_id+='-d3',({v})=>v.result.run_id='f'.repeat(12),({v})=>v.report.version=currentRelease,
    ({v})=>v.result.records.reverse(),({v})=>v.result.records[0].evidence_lines.forces=0,
    ({v})=>v.locations[0].input='../s1.inp',({v})=>v.locations.reverse(),
    ({report})=>report.files.pop(),({report})=>report.files[2].sha256=hash('d'),
    ({v})=>v.result.delta.exact_eh='0.2',({v})=>v.result.records[0].elements.O='<b>',
    ({v})=>v.result.records[1].source_format='xyz',({v})=>v.result.units.force='eV',
    ({v})=>v.receipt='previous',({v})=>v.mode='manual',({v})=>v.expires_in=601,
    ({v})=>v.result.records[1].max_atoms=[0],({v})=>v.result.registration_sha256=null
  ]) {
    const bundle=example()
    change(bundle)
    assert.throws(()=>validateReceived(bundle.v,bundle.report,bundle.q),/核对/,String(change))
  }
})
test('MW_WEB_SITE_RECEIVE · manual order is exact and cannot carry a site claim',()=>{
  const {v,q,report}=example(true)
  assert.equal(validateReceived(v,report,q),v)
  q.selection.systems.reverse()
  assert.throws(()=>validateReceived(v,report,q))
  q.selection.systems.reverse()
  v.site=example().v.site
  assert.throws(()=>validateReceived(v,report,q))
})
