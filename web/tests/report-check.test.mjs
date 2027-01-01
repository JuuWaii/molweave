// Synthetic service envelopes only. The browser workflow round-trips real archives.
import test from 'node:test'
import assert from 'node:assert/strict'
import {currentRelease} from '../assets/releases.js'
import {reportFileError,checksum,validateReport,reportSummary,reportPage} from '../assets/report-check.js'

const hash='a1'.repeat(32)
const binding={bytes:123,hash,expected:hash,version:currentRelease}
const file=path=>({path,purpose:'报告正文',size:100,sha256:hash})
function fixture() {
  return {
    version:currentRelease,report_version:'0.76.0',created_at:'2026-12-01T12:34:56+00:00',
    sha256:hash,compared:true,bytes:123,expanded_bytes:300,file_count:3,checked_count:2,
    plan:{id:'test',title:'示例',method:'HF',basis:'STO-3G',ready:true},
    systems:[{id:'s1',format:'xyz',atoms:3,periodic:false}],
    results:[{index:1,source:'电子能',status:'成功',system:'s1',kind:'imported'}],
    counts:{results:1,local_success:0,imported:1,figures:0,searches:0,references:0,bibliography:2,candidates:10},
    ranking:{scheme:'cas',ranks:['1','2']},csl_counts:{references:0,bibliography:2,candidates:8},
    highlights:[],notes:['严格引用留空。'],
    files:['report.md','manifest.json','SHA256SUMS'].map(file),
    suggestions:[{path:'report.md',purpose:'先看正文'}],receipt:'本机回执 '+hash
  }
}

test('report check selects one bounded ZIP, checksum case may vary',()=>{
  const f={name:'收到.ZIP',size:256*1024*1024}
  assert.equal(reportFileError([f]),'')
  for(const files of [null,[],[f,f],[{...f,size:0}],[{...f,size:1.2}],[{...f,name:'x.zip.html'}]])
    assert.ok(reportFileError(files))
  assert.match(reportFileError([{...f,size:f.size+1}]),/256 MiB/)
  assert.equal(checksum('  '+hash.toUpperCase()+' '),hash)
})

test('report responds only to the selected bytes and service version',()=>{
  const good=fixture()
  assert.equal(validateReport(good,binding),good)
  good.compared=false
  good.report_version='0.77.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.78.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.79.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.80.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.81.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.82.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.83.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.84.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.85.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.86.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.87.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.88.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.89.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.90.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.91.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.92.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.93.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.94.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.95.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.96.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.97.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.98.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.99.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.100.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.101.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.102.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.103.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.104.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.105.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.106.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.107.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.108.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version='0.109.0'
  assert.ok(validateReport(good,{...binding,expected:''}))
  good.report_version=currentRelease
  assert.ok(validateReport(good,{...binding,expected:''}))
  for(const replace of [{version:'unknown'},{bytes:121},{hash:'b'.repeat(64)},{expected:''},{expected:'c'.repeat(64)}])
    assert.throws(()=>validateReport(fixture(),{...binding,...replace}),/原包/)
  for(const replace of [{version:'unknown'},{report_version:'0.76.1'},{report_version:'0.100.1'},{report_version:'0.101.1'},{report_version:'0.102.1'},{report_version:'0.103.1'},{report_version:'0.104.1'},{report_version:'0.105.1'},{report_version:'0.106.1'},{report_version:'0.107.1'},{report_version:'0.108.1'},{report_version:'0.109.1'},{report_version:'0.110.1'},{report_version:'0.111.1'},{report_version:'0.112.1'},{report_version:'0.113.1'},{report_version:'0.114.1'},{report_version:'0.115.1'},{report_version:'0.116.1'},{report_version:'0.117.1'},{report_version:'0.118.1'},{report_version:'0.119.1'},{report_version:'0.120.1'},{report_version:'0.121.1'},{report_version:'0.122.1'},{report_version:'0.123.1'},{report_version:'0.124.1'},{report_version:'0.125.1'},{report_version:'0.126.1'},{report_version:'0.127.1'},{report_version:'0.128.1'},{report_version:'0.129.1'},{report_version:'0.130.1'},{report_version:'0.131.0'},{report_version:'0.75.0'},
    {receipt:'无关回执'},{compared:false},{expanded_bytes:299},{checked_count:3},{file_count:4},
    {results:[]},{systems:[]},{ranking:{scheme:'x',ranks:[]}},{notes:[null]}])
    assert.throws(()=>validateReport({...fixture(),...replace},binding),/原包/)
})

test('report paths, recommendations, registration and CSL counts agree before display',()=>{
  for(const mutate of [
    v=>v.files[0].sha256='x',v=>v.files[2].path='x',v=>v.files[2].path='manifest.json',
    v=>v.files[2].size=-1,v=>v.suggestions[0].path='missing.md',v=>v.counts.searches=null,
    v=>v.csl_counts.references=1,v=>v.csl_counts.candidates=11,v=>v.counts.imported=0,
    v=>v.counts.local_success=1,v=>v.results[0].index=2,v=>v.results[0].kind='constructor',
    ...['../x','/public','x/..','C:/test','https://example.test','a\\x','a\u202eb'].map(path=>
      v=>{v.files[0].path=v.suggestions[0].path=path})
  ]) {
    const v=fixture()
    mutate(v)
    assert.throws(()=>validateReport(v,binding),/原包/)
  }
})

test('report distinguishes scope, incomplete candidates and planning, renders no active links',()=>{
  const v=fixture()
  v.plan.title=v.notes[0]=v.suggestions[0].purpose='<script>alert("x")</script>'
  const text=reportSummary(validateReport(v,binding))
  assert.doesNotMatch(text,/<script|<a\s|href=|<iframe|<object|src=/i)
  assert.match(text,/&lt;script&gt;/)
  for(const item of ['中科院大类 1 区 / 2 区','严格引用','普通书目','待核候选','CSL-JSON 8 条','不可相加','外部导入','本机成功 0'])
    assert.ok(text.includes(item),item)
  v.plan.ready=false
  v.systems[0].atoms=null
  v.results=[]
  v.counts.imported=v.counts.results=0
  v.ranking={scheme:'jcr',ranks:['Q1']}
  const empty=reportSummary(validateReport(v,binding))
  for(const item of ['JCR JIF Q1','仅规划','未列原子数','不能证明已执行计算']) assert.ok(empty.includes(item))
})

test('report inventory searches all 8192 entries but renders a bounded page',()=>{
  const files=Array.from({length:8192},(_,i)=>file('part/'+i+'.csv'))
  files.at(-1).purpose='附图 <img src=x>'
  const first=reportPage(files,'')
  assert.equal(first.count,8192)
  assert.equal(first.html.match(/<code>/g).length,15)
  const last=reportPage(files,'',999)
  assert.equal(last.at,last.pages-1)
  assert.match(last.html,/8191\.csv/)
  assert.doesNotMatch(last.html,/<img/)
  assert.equal(reportPage(files,' PART/8191.CSV ').count,1)
  const linked=[...Array.from({length:30},(_,i)=>file(i+'/report.md')),file('report.md')]
  assert.match(reportPage(linked,'report.md').html,/<bdi>report\.md<\/bdi>/)
  assert.equal(reportPage(files,'附图').html,reportPage(files,'8191.csv').html)
  assert.deepEqual(reportPage(files,'abc'),{count:0,at:0,pages:0,html:''})
})
