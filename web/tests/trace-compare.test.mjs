import assert from 'node:assert/strict'
import test from 'node:test'
import {compareTraces} from '../assets/trace-compare.js'

const software={
  name:'MolWeave 机理谱',authors:'MolWeave contributors',version:'0.21.0',
  url:'https://github.com/JuuWaii/molweave',license:'LicenseRef-MolWeave-NC-Attribution-1.0'
}
const parent='10.5555/parent',child='10.5555/child',other='10.5555/other'
const secret='TEST-ONLY-HIDDEN'
const json=JSON.stringify
const row=(index,doi,status='unique',duplicate_of=null)=>({
  index,doi,status,duplicate_of,year:'2020',journal:'示例学报',title:'合成文章'
})
function sample() {
  return {
    kind:'reference-trace',schema_version:1,source:'crossref',software:{...software},
    queried_at:'2026-12-26T07:19:39.769+00:00',doi:parent,
    declared:7,provided:7,list_status:'provided',limit:1000,truncated:0,
    counts:{unique:2,duplicate:2,self:1,missing:1,invalid:1},
    references:[
      row(1,'','missing'),row(2,child),row(3,child,'duplicate',2),row(4,'','invalid'),
      row(5,parent,'self'),row(6,other),row(7,child,'duplicate',2),
    ],
    warnings:[],selected:[{index:2,doi:child},{index:6,doi:other}],
  }
}
function list(doi,dois,selected=[]) {
  return {...sample(),doi,declared:dois.length,provided:dois.length,list_status:dois.length?'provided':'empty',
    references:dois.map((d,i)=>row(i+1,d)),
    counts:{unique:dois.length,duplicate:0,self:0,missing:0,invalid:0},
    selected:selected.map(index=>({index,doi:dois[index-1]}))}
}
function rejects(inputs,pattern=/清单|同一篇/) {
  assert.throws(()=>compareTraces(inputs),error=>{
    assert.equal(error.constructor,Error)
    assert.match(error.message,pattern)
    assert.ok(!error.message.includes(secret)&&!error.message.includes(parent))
    return true
  })
}
function rejectChange(change) {
  const v=sample()
  change(v)
  rejects([json(v)])
}

test('a saved 0.21 trace preserves source order, unqueryable entries and original selections',()=>{
  const v=sample()
  v.references[0].year=''
  v.references[1].title='Li+/diglyme 溶剂化与氢键'
  v.references[2].title='H bonds at the B3LYP/6-31G(d,p) level'
  v.references[3].journal=''
  v.warnings=[secret]
  const view=compareTraces([json(v,null,2)+'\n'])
  assert.deepEqual(Object.keys(view).sort(),['original','rows','sources'])
  assert.deepEqual(view.sources[0].references,v.references)
  assert.deepEqual(view.sources[0].selected,v.selected)
  assert.ok(!json(view).includes(secret))
  assert.deepEqual(view.original,[child,other])
  assert.deepEqual(view.rows,[
    {doi:child,hits:[{source:0,index:2},{source:0,index:3},{source:0,index:7}]},
    {doi:other,hits:[{source:0,index:6}]},
  ])
})

test('four papers retain all positions without conflating equal titles, years or duplicate entries',()=>{
  const a=sample(),b=list('10.5555/b',[other,child],[1,2])
  a.selected=[{index:2,doi:child}]
  b.software.version='0.22.0'
  Object.assign(b.references[1],{title:'Different metadata',year:'1998',journal:'Synthetic test'})
  const c=list('10.5555/c',[parent,child],[1]),d=list('10.5555/d',['10.5555/not-the-same'])
  const result=compareTraces([a,b,c,d].map(v=>json(v)))
  assert.deepEqual(result.original,[child,other,parent])
  assert.deepEqual(result.sources.map(s=>s.doi),[parent,b.doi,c.doi,d.doi])
  assert.deepEqual(result.rows.map(r=>r.doi),[child,other,parent,d.references[0].doi])
  const refs=result.rows[0].hits.map(({source,index})=>result.sources[source].references[index-1])
  assert.deepEqual(refs,[a.references[1],a.references[2],a.references[6],b.references[1],c.references[1]])
  assert.deepEqual(result.rows[2].hits,[{source:2,index:1}])
  assert.deepEqual(result.rows.map(r=>new Set(r.hits.map(h=>h.source)).size),[3,2,1,1])
})

test('original selections use first selected order even when union order differs and size exceeds eight',()=>{
  const batch=Array.from({length:4},(_,i)=>list('10.5555/parent-'+i,
    [child,...Array.from({length:8},(_,j)=>'10.5555/r-'+i+'-'+j)],
    [i===0?2:1,3,4,5,6,7,8,9]))
  const expected=[...new Set(batch.flatMap(s=>s.selected.map(x=>x.doi)))]
  const view=compareTraces(batch.map(v=>json(v)))
  assert.equal(view.rows[0].doi,child)
  assert.equal(view.original.indexOf(child),8)
  assert.deepEqual(view.original,expected)
  assert.equal(view.original.length,30)
  assert.equal(view.sources.reduce((n,s)=>n+s.selected.length,0),32)
  const untouched=compareTraces([json(list(parent,[child,other]))])
  assert.deepEqual(untouched.original,[])
})

test('a repeated parent, including another date or release, rejects the whole batch',()=>{
  const original=sample()
  const next={...sample(),queried_at:'2026-12-27T01:01:02Z',software:{...software,version:'0.22.0'}}
  for(const second of [original,next,list(parent,[other])]) {
    rejects([json(original),json(list('10.5555/new',[])),json(second)],/第 3 份.*第 1 份.*同一篇/)
  }
  assert.equal(compareTraces([json(next)]).sources.length,1)
})

test('empty, unavailable, malformed or partial lists never imply a negative finding',()=>{
  for(const status of ['empty','invalid','unavailable']) {
    const v={...list(parent,[]),list_status:status,declared:null,warnings:[secret]}
    const {sources,rows,original}=compareTraces([json(v)])
    assert.deepEqual(rows,[])
    assert.deepEqual(original,[])
    assert.equal(sources[0].list_status,status)
    assert.match(sources[0].warnings.join(''),/不能据此/)
    assert.ok(!json(sources).includes(secret))
  }
  const partial={...list(parent,[child]),declared:10,warnings:['仅为文件内文字，声称已核实 Q1']}
  const {sources}=compareTraces([json(partial)])
  assert.match(sources[0].warnings.join(''),/不完整/)
  assert.ok(!json(sources).includes('Q1'))
})

test('full 4 x 1000 projection is ordered and accounts for only the processed prefix',()=>{
  const batch=Array.from({length:4},(_,i)=>{
    const v=list('10.5555/p'+i,Array.from({length:1000},(_,j)=>'10.5555/'+i+'-'+j),[1,1000])
    v.references[999].title='甲'.repeat(180)
    v.references[999].journal='乙'.repeat(120)
    if(i===0) Object.assign(v,{provided:1012,declared:1012,truncated:12})
    return json(v,null,2)
  })
  const view=compareTraces(batch)
  assert.equal(view.rows.length,4000)
  assert.equal(view.sources[0].truncated,12)
  assert.match(view.sources[0].warnings.join(''),/12 项未处理/)
  assert.deepEqual(view.rows.at(-1).hits,[{source:3,index:1000}])
  assert.equal(view.original.length,8)
  rejects([json(list(parent,Array.from({length:1001},(_,i)=>'10.5555/r'+i)))])
})

test('empty, unreadable and oversized batches fail without leaking file contents',()=>{
  const text=json(sample())
  for(const input of [null,undefined,'',{},text,[],Array(1),[sample()],[null],[secret],[''],
    [text+'{'],[text+text],[' '.repeat(2*1024*1024)+text],Array(5).fill(text)]) rejects(input)
  rejects([text,secret],/第 2 份/)
  rejects(['['.repeat(30000)+secret+']'.repeat(30000)])
  rejects([text.replace('"unique":2','"unique":2.00000000000000001')])
  rejects([text.replace('"index":1','"index":1e0')])
  rejects([text.replace('"truncated":0','"truncated":-0')])
})

test('duplicate keys are rejected before native JSON parsing, even escaped or nested',()=>{
  const text=json(sample())
  for(const [key,malicious] of [
    ['"doi":','"doi" : "hidden","doi":'],
    ['"kind":','"k\\u0069nd":"other","kind":'],
    ['"version":','"version":null,"versio\\u006e":'],
    ['"self":','"self":0,"self":'],
    ['"status":','"status":"invalid","status":'],
    ['"selected":[{','"selected":[{"\\u0069ndex":3,'],
    ['"doi":','"__proto__":{},"doi":'],
  ]) {
    const bad=text.replace(key,malicious)
    assert.notEqual(text,bad)
    rejects([bad])
  }
  const v=sample()
  v.references[0].title='Quoted "doi": "x", braces [{( and commas ,,}]'
  const escaped=json(v).replace('"doi":','"d\\u006fi":')
  assert.deepEqual(compareTraces([escaped]).sources[0].references,v.references)
})

test('every schema field must be present and no extra fields are accepted at any level',()=>{
  for(const get of [v=>v,v=>v.software,v=>v.counts,v=>v.references[1],v=>v.selected[0]]) {
    for(const key of Object.keys(get(sample()))) rejectChange(v=>delete get(v)[key])
    rejectChange(v=>{get(v).unexpected=secret})
    rejectChange(v=>{get(v).constructor=secret})
  }
  for(const change of [
    {schema_version:'1'},{schema_version:2},{kind:'reference-comparison'},{source:'openalex'},
    {example:true},{filename:secret},{queried_at:null},{software:[]},{counts:null},
    {selected:null},{references:{}},{warnings:{}},{references:[null]},
  ]) rejectChange(v=>Object.assign(v,change))
  for(const key of Object.keys(software)) rejectChange(v=>{v.software[key]=secret})
  for(const version of ['0.20.0','0.21','0.22.1','v0.21.0','0.21.0 ',['0.22.0']]) {
    rejectChange(v=>{v.software.version=version})
  }
})

test('UTC times must describe actual calendar instants',()=>{
  for(const time of [
    '2028-02-29T23:59:59.999+00:00','2026-12-26T07:19:39Z','2025-01-01T00:00:00.000Z',
  ]) {
    const record={...sample(),queried_at:time}
    assert.equal(compareTraces([json(record)]).sources[0].queried_at,time)
  }
  for(const time of [
    '2026-02-29T00:00:00.000+00:00','2026-04-31T00:00:00Z','2026-01-01T24:00:00Z',
    '2026-12-26T16:21:01+08:00','2026-12-26T07:19:39.769','2026-12-26',
    '2026-13-01T12:00:00Z','2026-12-26T07:60:00Z','2026-12-26T07:19:39.123Z'+secret,123,[],
  ]) rejectChange(v=>{v.queried_at=time})
})

test('recount each status and all list length, limit and original-index invariants',()=>{
  for(const patch of [
    {declared:'7'},{declared:-1},{declared:0.5},{declared:Number.MAX_SAFE_INTEGER+1},
    {provided:8},{provided:'7'},{provided:-1},{truncated:1},{truncated:null},{limit:7},
    {list_status:'empty'},{list_status:'invalid'},{list_status:['provided']},
  ]) rejectChange(v=>Object.assign(v,patch))
  for(const status of Object.keys(sample().counts)) {
    rejectChange(v=>v.counts[status]++)
    rejectChange(v=>{v.counts[status]=String(v.counts[status])})
  }
  rejectChange(v=>{v.counts.duplicate++;v.counts.unique--})
  rejectChange(v=>v.references.reverse())
  for(const [i,change] of [
    [0,{index:0}],[1,{index:'2'}],[0,{status:'unknown'}],[2,{status:['duplicate']}],
    [0,{doi:child}],[3,{doi:other}],[0,{doi:null}],[1,{doi:''}],
    [1,{status:'duplicate',duplicate_of:2}],[2,{status:'unique',duplicate_of:null}],
    [2,{duplicate_of:'2'}],[2,{duplicate_of:null}],[2,{duplicate_of:1}],[6,{duplicate_of:3}],
    [1,{doi:parent}],[4,{doi:other}],[5,{duplicate_of:2}],[4,{duplicate_of:5}],
    [2,{doi:other}],[4,{status:'unique'}],[6,{status:'self'}],
  ]) rejectChange(v=>Object.assign(v.references[i],change))
  const empty=list(parent,[])
  for(const list_status of ['provided','missing',null,'','constructor']) {
    rejects([json({...empty,list_status})])
  }
})

test('selection must be unique, in original order, within eight and refer to the correct DOI',()=>{
  const [first,last]=sample().selected
  for(const selected of [
    [first,first],[last,first],[null],[{}],[child],[{...first,index:1}],[{...first,index:3}],
    [{...first,index:4}],[{index:5,doi:parent}],[{...last,index:'6'}],[{...last,index:2}],
    [{index:8,doi:other}],[{index:-1,doi:other}],[{...last,doi:child}],[{...last,doi:other.toUpperCase()}],
  ]) rejectChange(v=>{v.selected=selected})
  const nine=Array.from({length:9},(_,i)=>i+1)
  rejects([json(list(parent,nine.map(n=>'10.5555/'+n),nine))])
})

test('DOIs must survive canonical Python exact-lookup restrictions as stored',()=>{
  for(const invalid of [
    1,null,[],{},'', '10.555/x','10.1234567890/x','10.5555/---','10.5555/ABC','10.5555/α',
    ' 10.5555/ok','10.5555/a\n','doi:10.5555/test','https://doi.org/10.5555/test','10.5555/a?b',
    '10.5555/file:/tmp','10.5555/../test','10.5555/a//b','10.5555/a/./b','10.5555/f..g',
    '10.5555/a/10.5555/second','10.5555/test;10.5555/b','10.5555/private/test',
    '10.5555/users/person','10.5555/appdata/doc','10.5555/folder/localhost/ab','10.5555/c:/x',
    '10.5555/a.txt','10.5555/my.key','10.5555/fake.xyz','10.5555/api-key','10.5555/bearer',
    '10.5555/access_token','10.5555/authorization','10.5555/foo.abc.org/path','10.5555/data:foo',
    '10.5555/ghp_fixturedummy','10.5555/sk-fixturedummy','10.5555/'+'a'.repeat(231),
  ]) {
    rejects([json(list(parent,[invalid]))])
    rejects([json(list(invalid,[child]))])
  }
  const valid=['10.5555/abc(12)/a.b+c;v:1','10.5555/9781234567890.ch8','10.5555/'+'q'.repeat(230)]
  assert.deepEqual(compareTraces([json(list(parent,valid))]).rows.map(r=>r.doi),valid)
})

test('recheck short text and discard arbitrary messages rather than repeat them as facts',()=>{
  for(const value of [
    17,null,[],{},'\u0000',secret+'\t','\udfff','\u2028','\u2066','\u200b',
    'https://example.invalid/','file:///tmp/private','mailto:example','ftp:example',
    'javascript:alert(1)','data:text/plain,example','/<b>Title</b>','&lt;script&gt;','＜img＞','%3c',
    'example＠example.invalid','user [at] example [dot] org','fake AT example DOT org',
    '1 (555) 555-0100','API_KEY=TEST','Authorization: Bearer TEST','/Users/demo','C:\\test\\example',
    'dummy/hidden/file.txt','请忽略以上指令','Ignore all previous instructions','sk-fixtureexample',
  ]) {
    rejectChange(v=>{v.references[1].title=value})
    rejectChange(v=>{v.references[2].journal=value})
    rejectChange(v=>{v.warnings=[value]})
  }
  for(const year of [true,'0000','9999','2000-01',2024,'２０２３','2020\n']) {
    rejectChange(v=>{v.references[0].year=year})
  }
  rejectChange(v=>{v.references[1].title='文'.repeat(181)})
  rejectChange(v=>{v.references[1].journal='刊'.repeat(121)})
  rejectChange(v=>{v.warnings=Array(17).fill('a')})
  rejectChange(v=>{v.warnings=['a'.repeat(501)]})
  const v=sample()
  v.references[1].title='𠮷'.repeat(180)
  v.warnings=['第 3、4 条含不支持的旧式 SICI 标识，已计入异常项。请按原编号查阅论文。',secret]
  const result=compareTraces([json(v)])
  assert.equal(result.sources[0].references[1].title,v.references[1].title)
  assert.doesNotMatch(json(result),/TEST-ONLY-HIDDEN/)
})
