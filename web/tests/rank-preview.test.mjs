// Synthetic records and ranks only. No service or provider.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { validImpact, validSaved, validReport, rankRows, impactHTML, impactItem } from '../assets/rank-preview.js'
const q={scheme:'jcr',plan_id:'plan',updated_at:'v0',action:'replace',text:'never echo this table'}
const p={id:'p',updated_at:q.updated_at,selected_plan_id:q.plan_id,name:'<i>demo</i>',
  plans:[{id:q.plan_id,title:'模拟方法'}],systems:[{id:'s1'}],
  reference_filter:{scheme:'cas',ranks:['1']},ranking_counts:{jcr:0,cas:2},
  literature:['α','β','γ','δ'].map((id,i)=>({id,title:'教学题名 '+id,journal:'期刊 '+i,doi:'10.5555/mock-'+i,plan_id:q.plan_id})),
  selected_literature_ids:['β','α'],selected_bibliography_ids:['δ']}
const empty={count:0,journals:0,categories:0,years:[],used:0,unused:0,matched_journals:0,matched_references:0}
const tag={year:2025,category:'合成 <b>甲</b>',rank:'Q2',jif:'2.7',position:'9/100',index:'SCIE',origin:'user',saved_match:false}
const evidence=(ok,used)=>({eligible:{jcr:ok,cas:ok,saved:ok},scie:ok,scie_evidence:'合成测试',method_verified:true,
  metadata_verified:true,in_window:true,rankings:{jcr:used?[tag]:[],cas:[]},
  issues:ok?[]:[{code:'scie',scope:'common',label:'<img> 待核'}]})
const counts={before:2,after:2,gained:1,lost:1}
const rows=p.literature.map((ref,i)=>({...ref,selected:i<2,retainable:i===0,changed:i!==3,scie_changed:i===1||i===2,
  source_changed:i===0,before:evidence(i<2,false),after:evidence(i===0||i===2,i<3)}))
const v={plan_id:'plan',scheme:'jcr',updated_at:q.updated_at,action:'replace',as_of:'2026-12-29',
  preview_id:'z'.repeat(32),expires_in:600,saved_filter:p.reference_filter,before:empty,
  after:{count:4,years:[2025],used:3,unused:1,journals:4,categories:2,matched_journals:3,matched_references:3},
  summary:{total:4,selected:2,retainable:1,selected_lost:1,bibliography:1,changed:3,scie_changed:2,saved:counts,jcr:counts,cas:counts},
  rows,unused:[{number:4,journal:'<untrusted>',issn:'',category:'q',rank:'Q2',reason:'<script>不匹配</script>'}],
  notes:['<a href="bad">来源</a>']}
const next={...p,updated_at:'v1',ranking_counts:{jcr:4,cas:2},literature:[...p.literature].reverse(),selected_literature_ids:['α']}

test('preview binds edition, saved filter, plan and independent strict counts to the active project',()=>{
  assert.ok(validImpact(p,q,v))
  for(const d of [{plan_id:'p2'},{scheme:'cas'},{updated_at:'old'},{preview_id:''},{expires_in:0},
    {action:'clear'},{rows:[{...rows[0],source_changed:1},...rows.slice(1)]},{saved_filter:{scheme:'cas',ranks:['1','2']}},{rows:[rows[0],...rows.slice(0,-1)]},
    {before:v.after},{after:{...v.after,used:2}},{rows:[{...rows[0],title:'other'},...rows.slice(1)]},
    {summary:{...v.summary,retainable:2}},{summary:{...v.summary,jcr:{...counts,lost:0}}},
    {summary:{...v.summary,bibliography:2}},{summary:{...v.summary,selected_lost:2}},
    {notes:[{}]},{rows:[{...rows[0],after:null},...rows.slice(1)]}])
    assert.equal(validImpact(p,q,{...v,...d}),false)
  assert.ok(!validImpact(p,q,null))
  assert.ok(!validImpact(p,{...q,action:'clear'},v))
  assert.ok(validImpact({...p,literature:[...p.literature,{plan_id:'old',id:'other'}]},q,v))
})
test('filter by saved selection, independent provenance or strict status changes and local search',()=>{
  const list=(kind,word='')=>rankRows(v,kind,word).map(r=>r.id).join('')
  assert.equal(list('selected'),'αβ')
  assert.equal(list('lost'),'β')
  assert.equal(list('blocked'),'β')
  assert.equal(list('gained'),'γ')
  assert.equal(list('evidence'),'α')
  assert.equal(list('used'),'αβγ')
  assert.equal(list('scie'),'βγ')
  assert.equal(list('cas'),'βγ')
  assert.equal(list('changed',' 教学题名 Α '),'α')
  assert.equal(list('all',' 期刊 2 '),'γ')
  assert.equal(list('used','MOCK-3'),'')
  assert.equal(list('all','MOCK-3'),'δ')
})
test('impact escapes local labels, distinguishes evidence, flags changed sources and sample truncation',()=>{
  const html=impactHTML(p,{...v,after:{...v.after,unused:101}},true)+rows.map(impactItem).join('')
  assert.doesNotMatch(html,/<(?:script|img|i>|a |untrusted|b>甲)|never echo|zzzzzzz/)
  assert.match(html,/&lt;untrusted&gt;/)
  assert.match(html,/&lt;script&gt;/)
  assert.match(html,/&lt;b&gt;甲/)
  assert.match(html,/不可保留 1 篇/)
  assert.match(html,/仅列出前 1 行/)
  assert.match(html,/中科院大类 1 区/)
  assert.match(html,/证据变动 · 资格不变/)
  assert.match(html,/出处变化/)
  assert.match(html,/&lt;img&gt; 待核/)
})
test('saved result allows refreshed order but rejects the wrong ids, rank table, plan, filter or ordinary changes',()=>{
  assert.ok(validSaved(p,v,next,true))
  assert.ok(validSaved(p,v,{...next,selected_literature_ids:[]},false))
  assert.equal(validSaved(p,v,next,false),false)
  for(const d of [{id:'p2'},{selected_plan_id:'other'},{reference_filter:{scheme:'jcr',ranks:['Q1']}},
    {selected_literature_ids:['γ']},{selected_bibliography_ids:[]},{ranking_counts:{jcr:4,cas:0}},
    {literature:[...next.literature.slice(1),next.literature.at(-1)]}]) assert.equal(validSaved(p,v,{...next,...d},true),false)
})
test('empty result, no saved selection, no table left after clearing',()=>{
  const no={before:0,after:0,gained:0,lost:0}
  assert.ok(validImpact({...p,literature:[],selected_literature_ids:[]},{...q,action:'clear',text:''},
    {...v,action:'clear',rows:[],unused:[],after:empty,
      summary:{total:0,changed:0,scie_changed:0,selected:0,retainable:0,selected_lost:0,bibliography:1,saved:no,jcr:no,cas:no}}))
})

test('worksheet covers the whole preview in order and preserves redactions and evidence boundaries',()=>{
  const file={kind:'ranking-impact',scheme:v.scheme,action:v.action,as_of:v.as_of,
    saved_filter:v.saved_filter,before:v.before,after:v.after,summary:v.summary,
    rows:v.rows.map(({id,plan_id,...row},i)=>({...row,number:i+1,after:{...row.after,
      rankings:{cas:[],jcr:row.after.rankings.jcr.map(({category,jif,position,...safe})=>safe)}}}))}
  file.rows[0].journal='仅本机显示'
  assert.ok(validReport(v,file))
  const first=file.rows[0]
  for(const d of [{scheme:'cas'},{action:'clear'},{rows:file.rows.slice(1)},{rows:[...file.rows].reverse()},
    {summary:{...file.summary,changed:0}},{unused:[]},{preview_id:v.preview_id}]) {
    assert.equal(validReport(v,{...file,...d}),false)
  }
  for(const d of [{title:'wrong'},{journal:'another journal'},{doi:'10.5555/wrong'},{id:'α'},{selected:false},
    {after:{...first.after,method_verified:false}},{after:rows[0].after}]) {
    assert.equal(validReport(v,{...file,rows:[{...first,...d},...file.rows.slice(1)]}),false)
  }
})
