import {test} from 'node:test'
import assert from 'node:assert/strict'
import {setupHTML,scopeProblem,previewMatches,summaryHTML} from '../assets/research-doc.js'

const p={
  selected_plan_id:'hf',plans:[{id:'hf',method:'HF',basis:'STO-3G',title:'水簇 A & B',ready:false}],
  systems:[{name:'<img src=x>'}],direction:'比较 A < B 和 "C"',selected_literature_ids:['r1'],
  selected_bibliography_ids:['b1','b2'],name:'internal name',query:'private query'
}
const q={plan_id:'hf',title:'A & B <水>',include_references:true,include_bibliography:true,include_results:true}
const base=['research-plan.docx','index.json','manifest.json','SHA256SUMS','README.txt']
const files=[...base,'references.enw','references.ris','bibliography.enw','bibliography.ris']
const view={
  preview_id:'a'.repeat(32),expires_in:600,plan_id:'hf',plan_title:p.plans[0].title,title:q.title,ready:false,
  counts:{systems:1,results:3,references:1,bibliography:2},files,warnings:['<img>待核'],
  sections:[{heading:'<iframe>',paragraphs:['</p><script>bad()</script>','[B2] 物化 Ω']}]}

test('research scope uses saved groups, identifies a planning-only route and preserves drafts',()=>{
  const html=setupHTML(p,true)
  assert.match(html,/仅规划/)
  assert.match(html,/尚未保存/)
  assert.match(html,/严格文献 · 已保存 1 篇/)
  assert.match(html,/普通书目 · 已保存 2 篇/)
  assert.match(html,/id="rdoc-references"[^>]*checked/)
  assert.match(html,/id="rdoc-results"[^>]*checked/)
  assert.doesNotMatch(html,/id="rdoc-bibliography"[^>]*checked/)
  assert.match(html,/&lt;img src=x&gt;/)
  assert.doesNotMatch(html,/internal name|private query|<img/)
  assert.doesNotMatch(setupHTML(p,false),/尚未保存/)
})
test('research title counts Unicode scalars, refuses hidden lines and warns at the exact group limit',()=>{
  const counts=n=>({...p,selected_bibliography_ids:Array(n).fill('id')})
  assert.equal(scopeProblem(counts(199),{...q,title:'𠮷'.repeat(80)}),'')
  for(const title of ['𠮷'.repeat(81),'test\nmore','a\u2029b','a\tb','a\u202eb'])
    assert.match(scopeProblem(p,{...q,title}),/80/)
  assert.match(scopeProblem(counts(200),q),/201 条/)
  assert.equal(scopeProblem(counts(200),{...q,include_references:false}),'')
  assert.equal(scopeProblem(counts(999),{...q,include_bibliography:false}),'')
})
test('research preview matches this choice, both export groups, ticket and the actual title',()=>{
  assert.equal(previewMatches(view,p,q),true)
  const bad=[null,{}, {...view,plan_id:'other'},{...view,plan_title:'other'},{...view,ready:true},
    {...view,title:'different'},...['',null,42,'x'.repeat(33)].map(preview_id=>({...view,preview_id})),
    ...[0,-1,3.5,'600',601].map(expires_in=>({...view,expires_in})),
    ...[{references:2},{bibliography:1},{results:-1},{systems:8}].map(x=>({...view,counts:{...view.counts,...x}})),
    {...view,files:[...files,'../bad']},{...view,files:[...files,'index.json']},
    {...view,sections:[{heading:'t',paragraphs:'p'}]},{...view,warnings:[{}]},
    ...files.filter(x=>x!=='README.txt').map(x=>({...view,files:files.filter(f=>f!==x)}))]
  for(const row of bad) assert.equal(previewMatches(row,p,q),false)
  assert.equal(previewMatches(view,p,{...q,include_results:false}),false)
  assert.equal(previewMatches(view,p,{...q,include_bibliography:false}),false)
  assert.equal(previewMatches(view,p,{...q,include_references:false}),false)
})
test('empty export can be previewed without empty citation files or a record count presented as calculations',()=>{
  const none={...q,title:'',include_references:false,include_bibliography:false,include_results:false}
  const empty={...view,title:'研究方案',counts:{systems:1,results:0,references:0,bibliography:0},files:base}
  assert.equal(previewMatches(empty,p,none),true)
  assert.equal(previewMatches({...empty,files},p,none),false)
  const html=summaryHTML(empty,none)
  assert.match(html,/未附题录/)
  assert.match(html,/记录摘要<\/dt><dd>不附/)
  assert.doesNotMatch(html,/实算次数|EndNote/)
})
test('research brief renders only escaped text, distinguishes static keys and reports every warning',()=>{
  const html=summaryHTML(view,q)
  assert.match(html,/A &amp; B &lt;水&gt;/)
  assert.match(html,/物化 Ω/)
  assert.match(html,/\[R1\].*\[B1\].*静态编号.*不含 EndNote 插件域/)
  assert.match(html,/&lt;img&gt;待核/)
  assert.match(html,/&lt;iframe&gt;/)
  assert.match(html,/&lt;script&gt;/)
  assert.doesNotMatch(html,/<(script|iframe|img)|aaaaaaaaaaaaaaaa/)
})
