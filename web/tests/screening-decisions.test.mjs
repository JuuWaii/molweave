import test from 'node:test'
import assert from 'node:assert/strict'
import { decisionRow, nextScreeningRow, screeningFilter, verifiedScreening } from '../assets/screening-decisions.js'
import { summaryRow } from '../assets/search-summary.js'

const hash=n=>n.toString(16).padStart(64,'0')
function fixture() {
  const base={project_id:'project',plan_id:'pbe0-svp',updated_at:'2026-01-01',return_ids:['a','b'],summary_sha256:hash(92)}
  const rows=Array.from({length:11},(_,i)=>({i,doi:i<8?'10.5555/example-'+i:'',
    history_numbers:[i===9?2:1],occurrences:[{title:'同题名 <img>',source:'crossref'}]}))
  const d={...base,rows,preview_id:'A'.repeat(32)}
  const v={...base,revision:hash(15),preview_id:'B'.repeat(32),expires_in:600,
    counts:{unread:9,keep:0,review:1,exclude:1},
    entries:rows.map(({i})=>({row_number:i+1,row_key:hash(i),
      status:i===1?'review':i===9?'exclude':'unread',reason:i===9?'system':''}))}
  return {d,v}
}
test('private view binds the current summary, exact row order, unique keys and all fixed decisions',()=>{
  const {d,v}=fixture()
  assert.equal(verifiedScreening(d,v),v)
  for(const patch of [{project_id:'other'},{plan_id:'other'},{updated_at:'yesterday'},
    {return_ids:['b','a']},{summary_sha256:hash(42)},{revision:'bad'},{preview_id:d.preview_id},
    {preview_id:'bad'},{expires_in:0},{expires_in:601},{counts:{...v.counts,keep:2}},
    {entries:v.entries.slice(0,-1)},{entries:[...v.entries].reverse()}])
    assert.throws(()=>verifiedScreening(d,{...v,...patch}))
  for(const [i,patch] of [[1,{row_number:'2'}],[1,{note:'unexpected'}],[9,{row_key:v.entries[0].row_key}],[1,{row_key:'X'.repeat(64)}],
    [9,{reason:''}],[1,{reason:'<script>'}],[1,{reason:[]}],[1,{status:['review']}],[9,{reason:'constructor'}],
    [0,{reason:'goal'}],[0,{status:'__proto__'}]]) {
    const entries=v.entries.map((e,index)=>index===i?{...e,...patch}:e)
    assert.throws(()=>verifiedScreening(d,{...v,entries}))
  }
})
test('a saved view must reflect only the requested change, not a concurrent decision or a reused ticket',()=>{
  const {d,v}=fixture()
  const change={...v.entries[8],status:'keep',reason:'method'}
  const updated={...v,revision:hash(17),preview_id:'C'.repeat(32),counts:{...v.counts,unread:8,keep:1},
    entries:v.entries.map((e,i)=>i===8?change:e)}
  assert.equal(verifiedScreening(d,updated,v,change),updated)
  for(const patch of [{preview_id:v.preview_id},{revision:v.revision},{entries:v.entries,counts:v.counts},
    {entries:updated.entries.map((e,i)=>i===9?{...e,reason:'other'}:e)},
    {entries:updated.entries.map((e,i)=>i===0?{...e,row_key:hash(120)}:e)}])
    assert.throws(()=>verifiedScreening(d,{...updated,...patch},v,change))
  const reset={...updated,revision:hash(18),preview_id:'D'.repeat(32),counts:{unread:11,keep:0,review:0,exclude:0},
    entries:updated.entries.map(e=>({...e,status:'unread',reason:''}))}
  assert.equal(verifiedScreening(d,reset,updated,{confirm_clear:true}),reset)
  assert.throws(()=>verifiedScreening(d,reset,updated,{...change,status:'unread',reason:''}))
})
test('filtered pages preserve original indexes, no DOI identities, and the public row when closed',()=>{
  const {d,v}=fixture(),screen={view:v,filter:'exclude'}
  const page=d.rows.slice(8)
  assert.deepEqual(screeningFilter(page,screen),[d.rows[9]])
  assert.equal(nextScreeningRow(page,{...screen,filter:'all'},8).i,10)
  assert.equal(nextScreeningRow(page,{...screen,filter:'all'},10).i,8)
  assert.equal(nextScreeningRow([d.rows[9]],{...screen,filter:'all'},8),undefined)
  assert.equal(decisionRow(null,9),'')
  const html=summaryRow(d.rows[9],new Set(),{query:''},screen)
  assert.match(html,/同题名 &lt;img&gt;/)
  assert.match(html,/排除 · 体系不同/)
  assert.doesNotMatch(html,/row_key|preview_id|revision|<img>|data-ss-book/)
  assert.doesNotMatch(summaryRow(d.rows[9],new Set(),{query:''}),/sd-row|体系不同/)
})
