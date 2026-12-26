import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { readTraces, traceExample, traceReport, traceSelection } from '../assets/trace-files.js'

// Always synthetic. A file name, declared browser MIME type or pretty printing cannot authenticate a record.
const base='10.5555/mw-offline-',a=base+'common',b=base+'only-b'
const software={
  version:'0.21.0',name:'MolWeave 机理谱',authors:'MolWeave contributors',
  url:'https://github.com/JuuWaii/molweave',license:'LicenseRef-MolWeave-NC-Attribution-1.0'
}
const stamp='2026-01-01T09:01:05.123+00:00'
const current=readFileSync(new URL('../../CITATION.cff',import.meta.url),'utf8').match(/^version: "(.+)"$/m)[1]
function single(n=1,dois=[a],selected=[1]) {
  const counts={unique:0,self:0,duplicate:0,missing:0,invalid:0}
  const obj={
    kind:'reference-trace',schema_version:1,source:'crossref',queried_at:stamp,software:{...software},
    doi:base+'parent-'+n,declared:dois.length,provided:dois.length,list_status:'provided',
    limit:1000,truncated:0,counts,warnings:[]
  }
  const first=new Map()
  obj.references=dois.map((value,k)=>{
    const doi=value||'',index=k+1
    const status=!doi?(value===null?'missing':'invalid'):doi===obj.doi?'self':first.has(doi)?'duplicate':'unique'
    if(status==='unique') first.set(doi,index)
    counts[status]++
    return {index,status,doi,title:'合成条目 不对外分享',year:'2019',journal:'模拟刊名',
      duplicate_of:status==='duplicate'?first.get(doi):null}
  })
  obj.selected=selected.map(index=>({index,doi:dois[index-1]}))
  return obj
}
const file=(obj,name='自选文件.JSON')=>new File([JSON.stringify(obj)],name)
const report=(view,...ids)=>traceReport(view,new Set(ids))

test('synthetic example uses a real parser, two distinct sources and three positions',()=>{
  const demo=traceExample()
  assert.equal(demo.example,true)
  assert.equal(demo.sources.length,2)
  assert.equal(demo.rows.length,3)
  assert.equal(demo.original.length,2)
  assert.deepEqual(demo.rows[0].hits,[{source:0,index:1},{source:1,index:2},{source:1,index:3}])
  const result=report(demo,demo.rows[0].doi)
  assert.equal(result.example,true)
  assert.match(result.notes.join(' '),/演示/)
  assert.ok(result.sources.every(s=>s.sha256===null&&s.software_version===current))
  assert.deepEqual(result.software,{...software,version:current})
  assert.equal(result.references[0].parent_count,2)
  assert.throws(()=>traceSelection(demo,new Set(demo.original)),/不能转入 DOI 补录/)
})

test('old and current files, identical names, mixed status, local path report, independent selection',async()=>{
  const first=single(1,[a,base+'parent-1',a,null,''])
  const next=single(2,[b,a],[1,2])
  next.software.version=current
  const files=[file(first),file(next)]
  const view=await readTraces(files)
  assert.equal(view.sources.length,2)
  assert.deepEqual(view.original,[a,b])
  const out=report(view,b)
  assert.equal(out.kind,'reference-comparison')
  assert.equal(out.schema_version,1)
  assert.equal(out.example,false)
  assert.equal(out.software.version,current)
  assert.deepEqual(out.selected,[b])
  assert.equal(out.sources[0].queried_at,stamp)
  assert.equal(out.sources[0].software_version,'0.21.0')
  assert.equal(out.sources[1].software_version,current)
  for(const [i,src] of [first,next].entries()) {
    assert.deepEqual(out.sources[i].selected,src.selected)
    assert.equal(out.sources[i].sha256,createHash('sha256').update(JSON.stringify(src)).digest('hex'))
    assert.equal(out.sources[i].doi,src.doi)
    assert.deepEqual(out.sources[i].counts,src.counts)
  }
  assert.deepEqual(out.sources[0].excluded,[{index:2,status:'self'},{index:4,status:'missing'},{index:5,status:'invalid'}])
  assert.deepEqual(out.references[0],{doi:a,parent_count:2,hits:[
    {source:1,index:1,status:'unique',duplicate_of:null},
    {source:1,index:3,status:'duplicate',duplicate_of:1},
    {source:2,index:2,status:'unique',duplicate_of:null}
  ]})
  assert.doesNotMatch(JSON.stringify(out),/自选文件|不对外分享|模拟刊名|preview_id|project_id|warnings|file:|authorization/i)
  assert.deepEqual(traceSelection(view,new Set([b,a])),[a,b])
  assert.deepEqual(traceSelection(view,new Set()),[])
  assert.deepEqual(report(view).selected,[])
  await assert.rejects(readTraces([file(out)]))
  await assert.rejects(readTraces([file(first),file(first,'改名.json')]))
})

test('four thousand positions and 32 original choices are retained even when transfer needs reselection',async()=>{
  const lists=[1,2,3,4].map(n=>file(single(n,Array.from({length:1000},(_,i)=>base+n+'-'+i),[1,2,3,4,5,6,7,8])))
  const view=await readTraces(lists)
  assert.equal(view.rows.length,4000)
  assert.equal(view.original.length,32)
  assert.throws(()=>traceSelection(view,new Set(view.original)),/8/)
  assert.throws(()=>report(view,...view.original.slice(0,9)),/8/)
  const exported=report(view,...view.original.slice(-8))
  assert.equal(exported.sources.flatMap(s=>s.selected).length,32)
  assert.equal(exported.references.length,4000)
  assert.deepEqual(exported.selected,view.original.slice(-8))
  assert.deepEqual(exported.references[3999].hits,[{source:4,index:1000,status:'unique',duplicate_of:null}])
})

test('file list is captured immediately, and selection never accepts a copied or altered result',async()=>{
  const files=[file(single())]
  const pending=readTraces(files)
  files[0]=file(single(2,[b]))
  const view=await pending
  assert.deepEqual(view.original,[a])
  assert.throws(()=>{view.rows[0].doi=b})
  assert.throws(()=>{view.sources[0].references[0].index=99})
  assert.throws(()=>traceSelection(view,[a]))
  assert.throws(()=>traceSelection(view,new Set([b])))
  assert.throws(()=>traceSelection({...view},new Set([a])))
  assert.throws(()=>report(view,b))
})

test('reject the complete batch before reading any bytes on invalid count, extension or size',async()=>{
  let reads=0
  class Monitor extends File {
    async arrayBuffer(){++reads;return super.arrayBuffer()}
  }
  const probe=new Monitor(['{}'],'a.json')
  for(const files of [[],null,[probe,probe,probe,probe,probe],[probe,new File([],'b.json')],
    [probe,new File(['{}'],'b.json.exe')],[probe,new File([new Uint8Array(2097153)],'heavy.json')],
    [probe,{}]]) await assert.rejects(readTraces(files))
  assert.equal(reads,0)
})

test('exact byte limits and UTF-8 including optional BOM, hash uses the actual bytes',async()=>{
  const raw=[1,2,3,4].map(n=>{
    const bytes=Buffer.from('\ufeff'+JSON.stringify(single(n)))
    return Buffer.concat([bytes,Buffer.alloc(2097152-bytes.length,0x20)])
  })
  const view=await readTraces(raw.map(b=>new File([b],'示例.json')))
  assert.equal(view.rows.length,1)
  assert.equal(report(view).sources[3].sha256,createHash('sha256').update(raw[3]).digest('hex'))
})

test('invalid encoding, short reads and file system errors do not echo paths or contents',async()=>{
  class Broken extends File {async arrayBuffer(){throw Error('SYNTHETIC-HIDDEN')}}
  class Changed extends File {async arrayBuffer(){return new ArrayBuffer(0)}}
  const label='SYNTHETIC-HIDDEN.json'
  for(const bad of [new File([new Uint8Array([0xc3,0x28])],label),new Broken(['{}'],label),new Changed(['{}'],label)])
    await assert.rejects(readTraces([file(single()),bad]),err=>/第 2 份/.test(err.message)&&!err.message.includes('HIDDEN'))
})
