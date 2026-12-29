import test from 'node:test'
import assert from 'node:assert/strict'
import { readerRequest, readerContext, readerTextError, readerRanges } from '../assets/method-reader.js'
import { citationLinks, readerAvailable } from '../assets/evidence.js'

const a={plan_id:'binding-example',id:'ref-a',title:'合成甲'}
const b={...a,id:'ref-b',title:'合成乙'}
const c={...a,id:'ref-c',plan_id:'other'}
const copy={...b,id:'bib-copy',curation:{reference_id:b.id}}
const p={id:'local',selected_plan_id:a.plan_id,updated_at:'revision',literature:[a,b,c],curated:[copy],systems:[{role:'primary'}]}

test('methods reader only accepts visible ordinary records of this plan, including a correction but never the superseded original',()=>{
  const q={plan_id:a.plan_id,updated_at:'revision',reference_id:null}
  assert.deepEqual(readerRequest(p,null),q)
  for(const r of [a,copy]) assert.deepEqual(readerRequest(p,r),{...q,reference_id:r.id})
  for(const r of [undefined,b,c,{...a}]) assert.equal(readerRequest(p,r),null)
  for(const project of [{...p,selected_plan_id:''},{...p,selected_plan_id:'macro-other'},{...p,systems:[...p.systems,{role:'macromolecule'}]}]) {
    assert.equal(readerAvailable(project),false)
    assert.equal(readerRequest(project,null),null)
  }
  assert.match(citationLinks(a,false,0),/data-act="methodReader" data-book-index="0"/)
  for(const key of [undefined,null,-1,'<script>']) assert.doesNotMatch(citationLinks(a,true,key),/methodReader|script/)
})
test('reader binding includes version, plan, revision, reference and only normalized citation metadata',()=>{
  const q=readerRequest(p,a)
  const ctx={...q,binding:'d'.repeat(64),version:'0.60.0',method:'PBE0',basis:'def2-SVP',
    citation:{doi:'',year:''},targets:[{kind:'method',label:'PBE0'}],limitations:[]}
  assert.equal(readerContext(ctx,q,ctx.version),true)
  for(const change of [{binding:'e'.repeat(63)},{binding:'g'.repeat(64)},{reference_id:null},{plan_id:'other'},
    {version:'old'},{updated_at:'stale'},{citation:{}},{method:1},{targets:[{}]},{targets:[{...ctx.targets[0],raw:'unwanted'}]},{limitations:[null]}])
    assert.equal(readerContext({...ctx,...change},q,ctx.version),false)
})
test('input bounds count UTF-16, preserve tabs and LF and refuse mixed controls or unmatched surrogate halves',()=>{
  assert.equal(readerTextError('\t中\n🧪'.repeat(1200)),'')
  for(const t of ['',' \t\n ','😀'.repeat(3001),'a\0b','a\rb','b\u007f','\ud83d','\udc00','a\u202eb','a\u2066b','a\u200bb'])
    assert.ok(readerTextError(t))
})
test('local offsets are ordered UTF-16 ranges in the original text with gaps allowed',()=>{
  const raw=' \n🧪 H₂O；PBE0/def2-SVP。'
  const hit={start:raw.indexOf('PBE0'),end:raw.indexOf('/'),kind:'method',label:'PBE0',relation:'same',reason:'示例'}
  const seg={index:4,start:2,end:raw.length,step:'示例',reasons:[],caution:false,hits:[hit]}
  const result={count:1,scope:'示例',warnings:[],segments:[seg]}
  assert.ok(readerRanges(result,raw))
  assert.equal(raw.slice(hit.start,hit.end),'PBE0')
  for(const part of [{start:3},{end:hit.start},{index:0},{end:raw.length+1},{hits:[]},{hits:[hit,hit]},
    ...[{kind:'__proto__'},{relation:'true'},{start:3},{end:3},{start:0},{start:2.5},{reason:null}].map(d=>({hits:[{...hit,...d}]}))])
    assert.equal(readerRanges({...result,segments:[{...seg,...part}]},raw),false)
  assert.equal(readerRanges({...result,segments:[seg,seg],count:2},raw),false)
  assert.equal(readerRanges({...result,segments:[],count:0},raw),true)
})
