import test from 'node:test'
import assert from 'node:assert/strict'
import {
  focusRows,focusGroups,markedTitle,focusEvidence,focusAdvice,roundInput,roundInfo,bookDock,bookPicker
} from '../assets/focus-screen.js'
import {localRows,readingRow,readingTerms} from '../assets/reading.js'
import {resultHistory,returnControls} from '../assets/search-pages.js'

const suite='MW_WEB_FOCUS_SCREEN '
const id='a'.repeat(32),title='🧪ＮＨ₃ 与伞式振动',doi='10.5555/focus-1'
const empty=()=>({hits:[],doubtful:[]})
const hit=(term,start,end)=>({hits:[{term,start,end}],doubtful:[]})
function fixture() {
  const row={kind:'online',return_id:id,return_count:1,return_occurrences:2,plan_id:'p',terms:['NH3'],
    sources:['crossref','europe_pmc'],page:1,limit:8,providers:[{source:'crossref',count:1,status:'ok'},
      {source:'europe_pmc',count:1,status:'partial'}]}
  const q={plan_id:'p',updated_at:'t',terms:['NH3'],also:['伞式'],separate:['排放'],return_id:id}
  const base=[{reference_id:'ref-1',ai_eligible:true,checked:false,recent:true,ai_reason:'',source:'crossref',
    ref:{title,id:'ref-1',doi:'doi: 10.5555/FOCUS-1',sources:['crossref'],bibliography_exportable:true}}]
  const rows=row.sources.map((source,i)=>({bibliography_id:'ref-1',title,status:'matched',first:hit('NH3',1,4),
    also:hit('伞式',6,8),separate:empty(),reason:'两组命中',occurrence:{source,position:i?null:4,doi,
      journal:'测试刊',date:'2025',metadata_incomplete:false,metadata_conflict:false,curated:false,abstract_hits:i?['NH3']:null}}))
  const f={updated_at:q.updated_at,return_id:id,also:[...q.also],separate:[...q.separate],rows}
  return {f,q,base,entry:{index:3,row}}
}
const decode=({f,q,base,entry})=>focusRows(f,q,base,q.terms,entry)

test(suite+'line grammar leaves punctuation and chemistry intact, including mixed case',()=>{
  const inputs=['CO','Co','NH₃','+Li','A/B','PBE0/def2-SVP','Pt (111)','-CO']
  assert.deepEqual(readingTerms(inputs.join('\r\n')),inputs)
  assert.equal(readingTerms('氨'.repeat(64))[0].length,64)
  assert.throws(()=>readingTerms(inputs.join('\n')+'\n多一行'))
  assert.throws(()=>readingTerms('氨'.repeat(65)))
})

test(suite+'literal Unicode offsets, overlap and untrusted fields are escaped once',()=>{
  const d=fixture().f.rows[0]
  assert.equal(markedTitle(d),'🧪<mark class="rd-first">ＮＨ₃</mark> 与<mark class="rd-also">伞式</mark>振动')
  d.title+='<img src=x onerror=x>&'
  d.reason='<svg>'
  d.occurrence.journal='<script>'
  d.separate=hit('<img>',3,7)
  const html=markedTitle(d)+focusEvidence(d)
  assert.match(html,/rd-mixed/)
  assert.match(html,/&lt;img src=x onerror=x&gt;&amp;/)
  assert.doesNotMatch(html,/<img|<svg|<script/)
  assert.equal(markedTitle({...d,title:'',first:empty(),also:empty(),separate:empty()}),'缺少题名')
  const ref={...fixture().base[0].ref,title:d.title}
  assert.doesNotMatch(bookDock(new Map([[ref.id,ref]])),/<img/)
})

test(suite+'preserve each occurrence, unavailable and differing titles cannot enter AI',()=>{
  const x=fixture()
  let rows=decode(x)
  assert.deepEqual(rows.map(r=>r.index),[0,1])
  assert.equal(rows[0].ai_eligible,true)
  assert.match(readingRow(rows[1],false,new Set(),new Map()),/页内位置未知/)
  x.f.rows[1].title+='修订'
  rows=decode(x)
  assert.equal(rows[1].ai_eligible,false)
  assert.deepEqual(localRows(rows,'shortlist','all',new Set(['ref-1']),focusGroups(x.f)).list,[rows[0]])
  assert.match(readingRow(rows[1],false,new Set(),new Map()),/题名不同/)
  assert.doesNotMatch(readingRow(rows[1],true,new Set(),new Map()),/data-reading-id|data-reading-book/)
  x.f.rows[1].bibliography_id=null
  x.f.rows[1].occurrence.doi=''
  const unavailable=readingRow(decode(x)[1],false,new Set(),new Map())
  assert.match(unavailable,/无 DOI/)
  assert.match(unavailable,/无法唯一对应/)
  assert.doesNotMatch(unavailable,/data-reading-id|data-reading-book/)
  x.f.rows[0].occurrence.metadata_conflict=true
  assert.equal(decode(x)[0].ai_eligible,false)
})

test(suite+'reject wrong scope, stale assignment, malformed ranges, provider totals and unrelated cues',()=>{
  for(const change of [
    x=>x.f.updated_at='other',x=>x.f.return_id=null,x=>x.f.rows.pop(),x=>x.f.rows[0].bibliography_id='other',
    x=>x.f.rows[0].status='__proto__',x=>x.f.rows[0].first.hits[0].end=Array.from(title).length+1,
    x=>x.f.rows[0].first.hits[0].start=1.5,x=>x.f.rows[0].also.hits[0].term='排放',
    x=>x.f.rows[0].first.doubtful.push('NH3'),x=>x.f.rows[0].separate.doubtful=['Co'],
    x=>x.f.rows[1].occurrence.abstract_hits=['排放'],x=>x.f.rows[1].occurrence.position=0,
    x=>x.f.rows[1].occurrence.doi='10.5555/unrelated',x=>x.entry.row.providers[0].count=0,
    x=>x.f.rows[1].occurrence.source='other',x=>x.f.rows[0].occurrence.raw_abstract='forbidden'
  ]) {
    const x=fixture()
    change(x)
    assert.throws(()=>decode(x),/核对/,String(change))
  }
  const x=fixture()
  x.f.return_id=x.q.return_id=null
  x.entry=null
  x.f.rows.pop()
  x.f.rows[0].occurrence=null
  assert.equal(decode(x)[0].ref,x.base[0].ref)
  x.f.rows[0].title+='不同'
  assert.throws(()=>decode(x),/核对/)
})

test(suite+'every position counted once per scope in original order, no silent omission of conflict or uncertain items',()=>{
  const x=fixture(),states=focusGroups(x.f)
  const statuses=['missed','conflict','matched','review','separate','matched','conflict']
  const rows=statuses.map((status,i)=>({status,index:i,checked:i<2,recent:i>=4}))
  const scope=(s='all',g='all')=>localRows(rows,s,g,new Set(),states)
  assert.deepEqual(scope().sizes,{all:7,matched:2,conflict:2,review:1,separate:1,missed:1})
  assert.deepEqual(scope().list.map(r=>r.index),[2,5,1,6,3,4,0])
  assert.match(focusAdvice(scope('library').sizes,x.f,x.entry),/同时命中/)
  assert.equal(scope('recent','conflict').list[0].index,6)
  assert.deepEqual(rows.map(r=>r.status),statuses)
  const [r]=decode(x)
  assert.equal(bookPicker({...r,checked:true},new Map(),true),'')
  assert.match(bookPicker(r,new Map([[r.reference_id,r.ref]]),true),/checked/)
  const draft={...r,ref:{...r.ref,bibliography_exportable:false}}
  assert.match(bookPicker(draft,new Map(),true),/去校补题录/)
  assert.match(bookPicker(draft,new Map([[r.reference_id,r.ref]]),true),/disabled/)
})

test(suite+'empty or incomplete providers are visible, history shortcut omits untraceable older records',()=>{
  const x=fixture()
  x.entry.row.terms=['<svg>']
  assert.doesNotMatch(roundInput([x.entry],id)+roundInfo(x.entry),/<svg>/)
  assert.match(roundInfo(x.entry),/部分可用/)
  const old={...x.entry.row,return_id:undefined}
  const entries=search_history=>resultHistory({selected_plan_id:'p',search_history},{crossref:1,europe_pmc:1})
  assert.doesNotMatch(returnControls(entries([old]),old),/readingRound/)
  assert.match(roundInput([],''),/没有清单/)
  assert.match(returnControls(entries([x.entry.row,old]),old),/最近一轮题名分组/)
  assert.equal(entries([x.entry.row,x.entry.row]).length,0)
  x.f.rows=[]
  x.entry.row.return_occurrences=0
  x.entry.row.providers.forEach(p=>Object.assign(p,{count:0,status:'timeout'}))
  assert.deepEqual(decode(x),[])
  assert.match(roundInfo(x.entry),/超时/)
  assert.match(focusAdvice({all:0},x.f,x.entry),/核对各来源状态/)
})
