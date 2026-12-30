import test from 'node:test'
import assert from 'node:assert/strict'
import {currentRelease} from '../assets/releases.js'
import {pairIssue,methodScope,validateMethods,methodReading} from '../assets/site-methods.js'
import {receiveEntry} from '../assets/site-receive.js'
import {hash,example} from './site-report-fixture.mjs'

// Synthetic shapes only. Use the actual service and both original ZIPs in
// site-methods.cjs; no CP2K installation or numerical library is needed.
function pair(reverse=false) {
  const a=example(true),b=example(true,'cp2k-pbe-d3','0123456789ab')
  b.report.sha256=b.v.report.sha256=hash('b')
  b.report.compared=b.v.report.compared=false
  b.report.report_version=b.v.report.version='0.94.0'
  b.v.result.method='PBE-D3'
  const reports=[a.report,b.report],choices=[a.q.selection,b.q.selection]
  if(reverse) reports.reverse()
  const scope=methodScope(reports,choices)
  const delta={eh:1e-15,exact_eh:'0.000000000000001',ev:2.7e-14,kj_mol:2.6e-12}
  b.v.result.delta={...delta}
  const receipt=[hash('a'),hash('b'),'0.0000 Eh',delta.exact_eh+' Eh'].join(' ')
  const csv='\uFEFF'+[receipt,...[['PBE-D3 − PBE',delta],['PBE',a.v.result.delta],['PBE-D3',delta]]
    .map(([method,d])=>[method,'B − A',d.exact_eh,'Eh '+d.exact_eh,d.ev,d.kj_mol].join(','))].join('\r\n')
  const v={version:currentRelease,mode:'methods',expires_in:600,
    reports:[a,b].map(({v:{report,result,locations}},i)=>({
      index:reverse?2-i:i+1,report,result,locations})),
    change:{delta,frozen:null},notes:['<script>'],receipt,csv}
  return {reports,scope,choices,v}
}

test('MW_WEB_SITE_METHODS · one valid report exposes both paths, incompatible pairs block comparison',()=>{
  const {reports:[a,b]}=pair()
  assert.match(receiveEntry(a),/sm-open/)
  assert.match(receiveEntry(a),/sr-open/)
  assert.doesNotMatch(receiveEntry({...a,site_runs:[]}),/sm-open/)
  assert.match(pairIssue(a,a),/方法相同/)
  assert.match(pairIssue(a,{...a,sha256:hash('e')}),/PBE-D3/)
  assert.match(pairIssue(b,b),/PBE 完整报告/)
  assert.match(pairIssue(a,{...b,site_runs:[]}),/同批/)
  assert.match(pairIssue(a,{...b,report_version:'0.90.0'}),/0.91/)
  assert.equal(pairIssue(a,{...b,bytes:256*1024*1024-a.bytes}),'')
  assert.match(pairIssue(a,{...b,bytes:256*1024*1024-a.bytes+1}),/256 MiB/)
})
test('MW_WEB_SITE_METHODS · upload order follows the files while each role is local to its report',()=>{
  const {reports,choices}=pair(true)
  const s=reports[0].site_runs[0].systems[1]
  s.system_id=reports[0].systems[1].id='s4'
  choices[1].systems=['s4','s1']
  const q=methodScope(reports,choices)
  assert.deepEqual(q.reports.map(r=>r.systems),[['s4','s1'],['s1','s2']])
  assert.deepEqual(q.reports.map(r=>r.expected),[null,hash('a')])
  assert.deepEqual(q.reports.map(r=>r.plan_id),['cp2k-pbe-d3','cp2k-pbe'])
  choices[1].systems.reverse()
  assert.deepEqual(q.reports[0].systems,['s4','s1'])
  for(const ids of [['s1','s1'],['s1','s2'],[],['s1'],['s1','s4','s5']]) {
    choices[1].systems=ids
    assert.equal(methodScope(reports,choices),undefined)
  }
})
test('MW_WEB_SITE_METHODS · fixed subtraction direction, exact small change and safe evidence',()=>{
  for(const reverse of [true,false]) {
    const {reports,scope,v}=pair(reverse)
    assert.equal(validateMethods(v,reports,scope),v)
    const markup=methodReading(v)
    assert.match(markup,/PBE-D3 减 PBE/)
    assert.match(markup,/整胞 B − A 增大/)
    assert.match(markup,/\+0\.000000000000001 Eh/)
    assert.match(markup,/\+2\.60000e-12 kJ\/mol/)
    assert.match(markup,/s1-cp2k-pbe-d3.out/)
    assert.doesNotMatch(markup,/<script>|<a |<img|siteDownload|data-site-row="GA"/)
    assert.ok(markup.indexOf('PBE · s2')<markup.indexOf('PBE-D3 · s2'))
  }
})
test('MW_WEB_SITE_METHODS · reject mismatched evidence, report order, roles, units, derived value and downloads',()=>{
  for(const change of [
    x=>x.v.reports.reverse(),x=>x.v.reports[1].index=1,x=>x.v.version='0.95.0',x=>x.v.mode='manual',
    x=>x.scope.reports.reverse(),x=>x.v.reports[0].report.compared=false,x=>x.reports[0].files.pop(),
    x=>x.v.reports[0].result.run_id='different',x=>x.v.reports[1].result.records.reverse(),
    x=>x.v.reports[1].result.method='PBE',x=>x.v.reports[1].result.units.force='eV',
    x=>x.v.reports[1].locations[0].input='../invalid',x=>x.v.reports[0].report.sha256=hash('9'),
    x=>x.v.change.delta.exact_eh='1.2',x=>x.v.change.delta.kj_mol=Infinity,
    x=>x.v.change.delta={eh:0,exact_eh:'0',ev:0,kj_mol:0},x=>x.v.change.frozen={},x=>x.v.csv='stale',x=>x.v.receipt=hash('b'),x=>x.v.expires_in=0
  ]) {
    const x=pair()
    change(x)
    assert.throws(()=>validateMethods(x.v,x.reports,x.scope),String(change))
  }
})
