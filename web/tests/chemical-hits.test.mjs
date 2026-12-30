import test from 'node:test'
import assert from 'node:assert/strict'
import { accepts, hitEvidence, hitFilters, hitTools, validHits } from '../assets/chemical-hits.js'
import { returnFilter, returnRow } from '../assets/search-returns.js'

const record=terms=>({sources:['crossref','cn_crossref'],terms:[...terms,'示例刊'],
  queries:[{source:'crossref',topics:terms},{source:'cn_crossref',topics:terms.slice(1)}]})
const a=record(['CO','Pt(111)','surface sites']),b=record(['Co','Pt(111)','surface sites'])
const position=(i,title,hits=[],abstract_hits=null,partial_title_hits=[])=>({
  source:'crossref',position:i,title,hits,abstract_hits,partial_title_hits,reason:'合成',status:hits.length?'matched':'missed'
})
const row=(a,b=[])=>({a,b,all:[...a,...b],doi:'',group:'uncertain',
  hit:[...a,...b].some(o=>o.hits.length)?'matched':'missed'})
const data=[
  row([position(1,'版本甲'),position(3,'版本乙',['CO'])],[position(1,'版本甲')]),
  row([position(2,'版本丙',[],['CO'])],[position(2,'版本丙',['Co'])]),
  row([position(4,'版本丁',[],['CO'])]),
  row([position(5,'版本戊',[],[],['surface'])]),
  row([position(6,'版本己')])
]

test('MW_WEB_CHEMICAL_HITS · exact service labels count rows on the chosen side, not words in the displayed title',()=>{
  const opts=hitFilters([a,b],data)
  const [gas,,,metal]=opts
  assert.deepEqual([gas.label,metal.label],['A · CO','B · Co'])
  assert.equal(gas.count,3)
  assert.equal(metal.count,1)
  assert.equal(opts.some(f=>f.term==='示例刊'),false)
  assert.deepEqual(data.filter(r=>accepts(r,gas)),data.slice(0,3))
  assert.deepEqual(returnFilter(data,'all','missed','').filter(r=>accepts(r,gas)),[data[2]])
  assert.deepEqual(data.filter(r=>accepts(r,metal)),[data[1]])
  assert.deepEqual(data.filter(r=>accepts(r,opts.find(f=>f.kind==='none'))),data.slice(3))
  assert.equal(opts.find(f=>f.kind==='fragment').count,1)
  assert.equal(opts.find(f=>f.kind==='abstract').count,1)
  assert.equal(hitFilters([a],data.map(r=>row(r.a))).find(f=>f.kind==='abstract').count,2)
  assert.equal(accepts(data[0],{kind:'term',side:'a',term:'co'}),false)
  assert.ok(!accepts(data[0],{kind:'bogus'}))
  assert.deepEqual(hitFilters([{sources:['cn_crossref'],queries:[{source:'cn_crossref',topics:[]}],terms:['示例刊']}],data),[])
})

test('MW_WEB_CHEMICAL_HITS · reject swapped, invented, overlapping and out-of-scope receipt fields',()=>{
  const item=position(1,'合成',['CO'],['Pt(111)'],['sites'])
  assert.ok(validHits(item,a))
  assert.ok(!validHits(item,b))
  for(const patch of [{abstract_hits:['CO']},{abstract_hits:['co']},{abstract_hits:['示例刊']},
    {source:'cn_crossref'},{abstract_hits:2},{abstract_hits:['Pt(111)','Pt(111)','Pt(111)','Pt(111)']},
    {abstract_hits:undefined},{partial_title_hits:[null]},
    {partial_title_hits:[' ']},{partial_title_hits:'adsorption'},{partial_title_hits:undefined}])
    assert.ok(!validHits({...item,...patch},a),JSON.stringify(patch))
  assert.ok(validHits({source:'crossref',hits:['CO']},a))
  assert.match(hitEvidence({hits:[],status:'review'}),/待判断.*摘要未核/)
  assert.match(hitEvidence(data[3].a[0]),/摘要无额外命中.*题名片段 surface/)
  assert.match(hitEvidence(data[2].a[0],'CO'),/题名未直接命中.*摘要另命中 <mark>CO/)
})

test('MW_WEB_CHEMICAL_HITS · variant location stays visible and escaped, no promotion of a same-DOI version',()=>{
  const entries=[position(1,'第一题名'),position(2,'第二题名'),position(3,'<script>',['CO'])]
  const item={...row(entries),group:'a_only',side:'a_only',doi:'10.5555/fiction',i:0}
  const f=hitFilters([a],[item])[0]
  const html=returnRow(item,false,new Set(),new Map(),f)
  assert.match(html,/Crossref #1[\s\S]*题名未直接命中[\s\S]*Crossref #3[\s\S]*另一题名 · &lt;script&gt;[\s\S]*<mark>CO/)
  assert.match(html,/另 1 个位置见明细/)
  assert.match(html,/页内位置 2[\s\S]*第二题名/)
  assert.doesNotMatch(html+hitTools([{label:'<script>',count:1,kind:'term'}]),/<script>/)
  assert.match(hitTools(hitFilters([record(['a'.repeat(80)])],[item])),/<details>/)
})
