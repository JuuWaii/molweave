import { currentRelease } from './releases.js'
// Local-only. Keep the original files out of requests, project storage and the comparison download.
import { compareTraces } from './trace-compare.js'

const maxBytes=2*1024*1024
const software=Object.freeze({
  name:'MolWeave 机理谱',authors:'MolWeave contributors',version:currentRelease,
  url:'https://github.com/JuuWaii/molweave',license:'LicenseRef-MolWeave-NC-Attribution-1.0'
})
const opened=new WeakMap()

// Only immutable views built by the strict parser can be used for lookup or export.
// UI filters and checkbox state belong to a separate Set, never to a source record.
function seal(data) {
  if(data!==null&&typeof data==='object') {
    for(const value of Object.values(data)) seal(value)
    Object.freeze(data)
  }
  return data
}
function viewOf(texts,hashes,example=false) {
  const view=compareTraces(texts)
  if(example) view.example=true
  opened.set(seal(view),hashes)
  return view
}
async function digest(bytes) {
  const result=await crypto.subtle.digest('SHA-256',bytes)
  return Array.from(new Uint8Array(result),b=>b.toString(16).padStart(2,'0')).join('')
}

export async function readTraces(files) {
  // Snapshot a live FileList before the first await. Check the entire batch before reading.
  if(!files||!Number.isInteger(files.length)||files.length<1||files.length>4)
    throw Error('请选择 1–4 份不同论文的追溯清单。')
  const batch=Array.from(files)
  let total=0
  for(const [i,file] of batch.entries()) {
    if(!(file instanceof File)||!file.name.toLowerCase().endsWith('.json'))
      throw Error(`第 ${i+1} 份需要是工作台下载的 .json 追溯清单。`)
    if(!file.size||file.size>maxBytes||(total+=file.size)>4*maxBytes)
      throw Error(`第 ${i+1} 份大小超出范围。文件不能为空，单份最多 2 MiB，合计最多 8 MiB。`)
  }
  const texts=[],hashes=[]
  for(const [i,file] of batch.entries()) {
    try {
      const bytes=await file.arrayBuffer()
      if(bytes.byteLength!==file.size) throw Error()
      texts.push(new TextDecoder('utf-8',{fatal:true}).decode(bytes))
      hashes.push(await digest(bytes))
    } catch {
      // A browser read error can include the local path. Never display it.
      throw Error(`无法读取第 ${i+1} 份清单。请检查文件是否完整且为 UTF-8 编码，重新选择。`)
    }
  }
  return viewOf(texts,hashes)
}

function selection(view,ids) {
  if(!opened.has(view)||!(ids instanceof Set)||ids.size>8)
    throw Error('请重新核对清单，最多选择 8 个不同的 DOI。')
  const selected=view.rows.filter(row=>ids.has(row.doi)).map(row=>row.doi)
  if(selected.length!==ids.size) throw Error('所选 DOI 与当前清单不符，请重新选择。')
  return selected
}
export function traceSelection(view,ids) {
  if(view?.example) throw Error('离线示例仅用于练习，不能转入 DOI 补录。')
  return selection(view,ids)
}

export function traceReport(view,ids) {
  const selected=selection(view,ids)
  const hashes=opened.get(view)
  // All public positions are one-based. Preserve repeat positions without adding support.
  const references=view.rows.map(({doi,hits})=>({
    doi,
    parent_count:new Set(hits.map(h=>h.source)).size,
    hits:hits.map(({source,index})=>{
      const {status,duplicate_of}=view.sources[source].references[index-1]
      return {source:source+1,index,status,duplicate_of}
    })
  }))
  return {
    kind:'reference-comparison',schema_version:1,software,created_at:new Date().toISOString(),
    example:Boolean(view.example),
    notes:[
      ...(view.example?['离线合成示例，所有文献、编号和时间均为演示，不可引用。']:[]),
      'source 为清单序号，index 为父论文列表中的原编号，均从 1 开始。原选保留在各自清单，selected 为本次选择。',
      '仅按相同 DOI 汇总。每篇父论文只计一次，重复项保留原编号。仅涵盖清单中已处理的条目，不受界面筛选影响。',
      '本机只核对结构一致性。文件摘要用于对照原件，不能证明外部来源、作者或数据真实。',
      '未见交集不能排除共同来源。共同列出不证明方法适用、影响力或期刊分区。'
    ],
    sources:view.sources.map((s,i)=>({
      source:i+1,provider:s.source,doi:s.doi,queried_at:s.queried_at,
      software_version:s.software.version,sha256:hashes[i],list_status:s.list_status,
      declared:s.declared,provided:s.provided,limit:s.limit,truncated:s.truncated,
      counts:s.counts,selected:s.selected,
      excluded:s.references.filter(r=>!r.doi||r.status==='self').map(({index,status})=>({index,status}))
    })),
    references,selected
  }
}

// Exercise exactly the same parser for the two synthetic lists. No real literature is implied.
export function traceExample() {
  const shared='10.5555/mw-demo-shared'
  function sample(parent,refs,indices,counts) {
    const references=refs.map(([doi,title,year,status='unique'],i)=>({
      index:i+1,status,doi,year,title,journal:year?'合成演示期刊':'',
      duplicate_of:status==='duplicate'?2:null
    }))
    return JSON.stringify({
      kind:'reference-trace',schema_version:1,source:'crossref',software,
      queried_at:'2026-01-01T00:00:00.000+00:00',doi:'10.5555/mw-demo-'+parent,
      declared:refs.length,provided:refs.length,list_status:'provided',limit:1000,truncated:0,
      counts:{unique:2,duplicate:0,missing:0,invalid:0,self:0,...counts},references,warnings:[],
      selected:indices.map(index=>({index,doi:references[index-1].doi}))
    })
  }
  return viewOf([
    sample('a',[
      [shared,'晶体能量的计算方法（演示）','2021'],
      ['10.5555/mw-demo-grid','网格参数的选择（演示）','2023'],
      ['','未报告 DOI 的条目（演示）','','missing']
    ],[1],{missing:1}),
    sample('b',[
      ['10.5555/mw-demo-basis','轨道基组的选取（演示）','2022'],
      [shared,'晶体能量的计算方法（演示）','2021'],
      [shared,'','','duplicate']
    ],[1,2],{duplicate:1})
  ],[null,null],true)
}
