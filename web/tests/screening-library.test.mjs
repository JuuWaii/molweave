import test from 'node:test'
import assert from 'node:assert/strict'
import {
  libraryMatches, libraryRequest, verifiedLibraryPreview, verifiedLibraryAddition
} from '../assets/screening-library.js'

function example() {
  const codes=['review','available','checked','removed','incomplete','conflict','available','duplicate','ambiguous','unmatched']
  const entries=codes.map((_,i)=>({row_number:i+1,row_key:String(i).padStart(64,'a'),reason:'other',status:i?'keep':'review'}))
  const rows=codes.map((code,i)=>{
    const id=i===7?'book6':'book'+i,curated=i===1
    return {reference_id:curated?'ref1':id,bibliography_id:id,doi:i<6?'10.5555/demo'+i:'',curated,
      occurrences:[{title:i<6?'water dimer '+i:'同名合成记录',source:'crossref'}],
      book:{id,curation:curated?{reference_id:'ref1'}:null,title:i===1?'水二聚体校补':'测试',
        bibliography_exportable:code!=='incomplete'},exportable:code!=='incomplete'}
  })
  const view={plan_id:'pbe0-svp',updated_at:'t',return_ids:['r1','r2'],summary_sha256:'a'.repeat(64),
    preview_id:'p'.repeat(32),revision:'r'.repeat(64),entries}
  const c={pid:'demo',data:{preview_id:'s'.repeat(32)},rows,project:{selected_bibliography_ids:['book3']},screen:{view}}
  const base=libraryRequest(c,new Set(['book2']))
  const v={...base,project_id:c.pid,library_preview_id:'l'.repeat(32),expires_in:600,limit:5000,remaining:4999,
    counts:{keep:9,checked:1,removed:1,incomplete:1,conflict:1,available:2,duplicate:1,ambiguous:1,unmatched:1},
    rows:entries.slice(1).map(({row_number,row_key})=>{
      const i=row_number-1,{reference_id,bibliography_id,curated}=rows[i]
      return {row_number,row_key,reference_id,bibliography_id,curated,code:codes[i],detail:'测试',duplicate_of:i===7?7:null,saved:i===3}
    })}
  const added={...base,project_id:c.pid,library_preview_id:v.library_preview_id,row_numbers:[2,7],added_ids:['book1','book6']}
  return {c,base,v,added}
}

test('keep-only preview binds original positions, draft order, current correction and exact screening snapshot',()=>{
  const {c,base,v}=example()
  assert.deepEqual(Object.keys(base).sort(),['draft_ids','plan_id','preview_id','return_ids','revision','summary_sha256','updated_at'])
  assert.equal(verifiedLibraryPreview(c,base,v),v)
  for(const patch of [{project_id:'other'},{plan_id:'other'},{updated_at:'changed'},{return_ids:['r2','r1']},
    {revision:'old'},{summary_sha256:'wrong'},{preview_id:'x'.repeat(32)},{library_preview_id:base.preview_id},
    {library_preview_id:c.data.preview_id},{expires_in:0},{expires_in:601},{draft_ids:['book3']},{limit:5001},
    {remaining:5000},{counts:{...v.counts,checked:2}},{rows:v.rows.slice(1)},{rows:[...v.rows].reverse()}])
    assert.throws(()=>verifiedLibraryPreview(c,base,{...v,...patch}))
  for(const patch of [{row_number:1},{row_number:'2'},{row_key:'wrong'},{reference_id:'book1'},
    {bibliography_id:'book2'},{curated:false},{code:'__proto__'},{detail:123},{duplicate_of:2},{saved:true}])
    assert.throws(()=>verifiedLibraryPreview(c,base,{...v,rows:[{...v.rows[0],...patch},...v.rows.slice(1)]}))
  const wrong=structuredClone(v)
  wrong.rows[3].code='available'
  wrong.counts.available++
  wrong.counts.incomplete--
  assert.throws(()=>verifiedLibraryPreview(c,base,wrong))
  const misdirected=structuredClone(v)
  misdirected.rows[6].duplicate_of=2
  assert.throws(()=>verifiedLibraryPreview(c,base,misdirected))
  const repeated=structuredClone(v)
  repeated.rows[6].code='available'
  repeated.rows[6].duplicate_of=null
  repeated.counts.available++
  repeated.counts.duplicate--
  assert.throws(()=>verifiedLibraryPreview(c,base,repeated))
})

test('cross-page selections stay distinct for missing DOI, corrected titles and previously unchecked rows',()=>{
  const {c,v}=example()
  const picked=new Set([2,7])
  const match=(status='',query='')=>libraryMatches(c,v.rows,status,query,picked).map(r=>r.row_number)
  assert.deepEqual(match('available'),[2,7])
  assert.deepEqual(match('picked','同名'),[7])
  assert.deepEqual(match('','同名'),[7,8,9,10])
  assert.deepEqual(match('duplicate'),[8])
  assert.deepEqual(match('removed'),[4])
  assert.deepEqual(match('',' ＤＥＭＯ３ '),[4])
  assert.deepEqual(match('','校补'),[2])
  assert.deepEqual(match('checked','crossref'),[3])
  assert.deepEqual(match('picked','  Water DIMER '),[2])
  assert.deepEqual([...picked],[2,7])
})

test('apply accepts only the exact, ordered additions, never a saved, blocked or already drafted item',()=>{
  const {c,base,v,added}=example()
  const check=(numbers,d,view=v)=>verifiedLibraryAddition(c,base,view,numbers,d)
  assert.deepEqual(check([2,7],added),['book1','book6'])
  for(const patch of [{row_numbers:[7,2]},{added_ids:['book6','book1']},{added_ids:['book1','book2']},
    {added_ids:['book1']},{draft_ids:[]},{revision:'old'},{library_preview_id:'bad'},{project_id:'other'}])
    assert.throws(()=>check([2,7],{...added,...patch}))
  for(const numbers of [[],[1],[3],[4],[5],[6],[8],[9],[10],[11],[2,2],[7,2],['2']])
    assert.throws(()=>check(numbers,{...added,row_numbers:numbers,added_ids:numbers.map(n=>c.rows[n-1]?.bibliography_id)}))
  assert.throws(()=>check([2,7],added,{...v,remaining:1}))
})

test('a near-full draft has one free place, a full draft can be reviewed but cannot be extended',()=>{
  const {c,base,v,added}=example()
  const draft=Array.from({length:4998},(_,i)=>'retained-'+i)
  const withDraft=(draft_ids,remaining)=>{
    const request={...base,draft_ids}
    const view=verifiedLibraryPreview(c,request,{...v,draft_ids,remaining})
    return (row_numbers,added_ids)=>verifiedLibraryAddition(c,request,view,row_numbers,{...added,draft_ids,row_numbers,added_ids})
  }
  const last=withDraft([...base.draft_ids,...draft],1)
  assert.deepEqual(last([2],['book1']),['book1'])
  assert.throws(()=>last([2,7],['book1','book6']))
  const full=withDraft([...base.draft_ids,...draft,'another'],0)
  assert.throws(()=>full([2],['book1']))
  assert.throws(()=>withDraft([...base.draft_ids,...draft,'another','overflow'],-1))
  assert.throws(()=>withDraft([...base.draft_ids,...draft,'book2'],0))
})
