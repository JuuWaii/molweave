import test from 'node:test'
import assert from 'node:assert/strict'
import {currentRelease} from '../assets/releases.js'
import {receiveFileError,verifiedReceipt,receivedRows,filterReceived,receivedCard} from '../assets/screening-receive.js'

const hash='1'.repeat(64),key='2'.repeat(64),other='3'.repeat(64)
const ctx={version:currentRelease,hash,expected:'',bytes:4096,privateAllowed:true}
const title='H₂O <script>text</script> & "中文"'
function sample(v='0.81.0',pub=false) {
  const source='crossref',upstream=source,terms=['水二聚体']
  const provider={source,upstream,topics:terms,status:'ok',count:1,doi_count:0,uncertain:1}
  const rounds=[2,6].map(history_number=>({history_number,time:'2026-02-01T00:00:00Z',terms,
    date_from:'2025-01-01',date_to:'2025-12-31',page:1,limit:10,wait_seconds:10,journal_issn:'',
    openalex_journals_only:false,include_partial_dates:false,providers:[{...provider}],
    occurrences:1,doi_count:0,uncertain:1,new_dois:0,cumulative_dois:0,unique_dois:0}))
  const rows=rounds.map(({history_number})=>({identity:'uncertain',doi:'',title_conflict:false,round_count:1,
    history_numbers:[history_number],occurrences:[{history_number,source,upstream,position:1,title,year:2025,
      journal:'<a>仅测试</a>',date:'2025-06-03',partial_date:false,metadata_incomplete:false,metadata_conflict:false}]}))
  const g={upstream,round_count:2,occurrences:2,doi_count:0,uncertain:2,statuses:{ok:2}}
  const summary={format:'molweave.search-summary.v1',version:v,rounds,rows,warnings:[],sources:[{...g,source}],
    upstreams:[{...g,sources:[source]}],counts:{round_count:2,occurrences:2,doi_count:0,unique_dois:0,
      shared_dois:0,all_dois:0,uncertain:2,title_conflicts:0}}
  const screening=pub?null:{counts:{unread:1,review:0,keep:0,exclude:1},entries:[
    {row_number:1,status:'unread',reason:''},{row_number:2,status:'exclude',reason:'goal'}]}
  return {version:ctx.version,bytes:ctx.bytes,sha256:hash,compared:false,summary_sha256:key,
    kind:pub?'summary':'screening',file_count:pub?14:16,package_version:v,summary,screening}
}

test('receipt picker bounds; private consent and independent hash bind to one file',()=>{
  const f={name:'A.ZIP',size:32*1024**2}
  assert.equal(receiveFileError([f]),'')
  for(const files of [[],[f,f],[{...f,size:0}],[{...f,size:f.size+1}],[{...f,name:'A.ZIP.txt'}]])
    assert.ok(receiveFileError(files))
  const pub=sample('0.80.0',true),v=sample()
  assert.equal(verifiedReceipt(pub,{...ctx,privateAllowed:false}),pub)
  assert.equal(verifiedReceipt(v,ctx),v)
  for(const bad of [{privateAllowed:false},{hash:other},{expected:hash},{bytes:6},{version:'0.81.0'}])
    assert.throws(()=>verifiedReceipt(v,{...ctx,...bad}))
  v.compared=true
  assert.equal(verifiedReceipt(v,{...ctx,expected:hash}),v)
  assert.throws(()=>verifiedReceipt(v,{...ctx,expected:other}))
  for(const d of [sample('0.80.0'),sample('0.79.0',true),sample('0.82.1'),sample('1.0.0',true),
    {...pub,screening:v.screening},{...pub,kind:'constructor'},{...pub,kind:['summary']},{...v,file_count:14}])
    assert.throws(()=>verifiedReceipt(d,ctx))
})

test('never render a displaced choice, inconsistent totals or an unbound comparison',()=>{
  const a=verifiedReceipt(sample(),ctx)
  const compare=d=>verifiedReceipt(d,{...ctx,a})
  for(const alter of [
    d=>d.screening.entries[1].reason='method', // changed despite identical whole-file hash
    d=>d.screening.entries.reverse(),
    d=>d.screening.entries[1].reason='',
    d=>d.screening.entries[0].reason='goal',
    d=>d.screening.entries[0].status='constructor',
    d=>d.screening.entries[0].note='private',
    d=>d.screening.counts.unread++,
    d=>d.summary.counts.occurrences++,
    d=>d.summary.rounds[0].providers[0].count++,
    d=>d.summary.rows[0].occurrences[0].position=99,
    d=>d.summary.upstreams[0].round_count++,
    d=>d.summary_sha256=other,
    d=>d.summary.rows[1].occurrences[0].title='lookalike',
    d=>d.summary.rounds[1].page=2
  ]) {
    const b=sample()
    alter(b)
    assert.throws(()=>compare(b))
  }
  assert.throws(()=>compare(sample('0.81.0',true)))
  assert.equal(compare(sample()).summary_sha256,key)
})

test('pair only original summary rows; both filters must describe a single side',()=>{
  const a=sample(),b=sample()
  b.sha256=other
  b.screening.entries[1].reason='system'
  const rows=receivedRows(a,verifiedReceipt(b,{...ctx,hash:other,a})),find=f=>filterReceived(rows,2,f).map(r=>r.number)
  assert.deepEqual(find({group:'uncertain',query:'h2o'}),[1,2])
  assert.deepEqual(find({round:'6',query:'中文'}),[2])
  assert.deepEqual(find({difference:'pending'}),[1])
  assert.deepEqual(find({difference:'changed'}),[2])
  assert.deepEqual(find({difference:'status'}),[])
  assert.deepEqual(find({difference:'reason'}),[2])
  assert.deepEqual(find({side:'b',reason:'goal'}),[])
  assert.deepEqual(find({status:'unread',reason:'system'}),[])
  const html=receivedCard(rows[1],{})
  assert.match(html,/汇总行 2/)
  assert.match(html,/理由不同/)
  assert.match(html,/体系不同/)
  assert.match(html,/&lt;script&gt;/)
  assert.doesNotMatch(html,/<script>|<a>/)
  const pub=receivedRows(sample('0.80.0',true))
  assert.doesNotMatch(receivedCard(pub[0],{}),/未处理|rx-labels/)
})
