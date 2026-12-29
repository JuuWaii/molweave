import assert from 'node:assert/strict'
import test from 'node:test'
import { compareRequest, indexPreview } from '../assets/evidence-matrix.js'
import { confirmExport, details, emptyFilter, grid, groupInfo, matchRows, options, overview, picker } from '../assets/matrix-view.js'

// Synthetic checklist fixtures only. Scientific eligibility comes from the service.
const project=i=>({id:i.toString(16).padStart(32,'0'),selected_plan_id:'demo-'+i,updated_at:'2026-12-29T00:00:00Z',
  idx:i,name:'教学项目 '+i,short:'S'+i,method:'示例方法 '+i,basis:'示例基组',notes:'do not send'})
const chosen=[project(2),project(1)]
const q=compareRequest(chosen),doi='10.5555/test'
const record=i=>({project:i,position:1,doi,title:i===1?'甲：ＡＢＣ <img src=x>':'乙：EFG',journal:'测试期刊',
  date:'2026',date_status:'年',in_window:true,issns:[],sources:[],metadata_verified:true,metadata_missing:[],
  evidence_type:'builtin',coverage:i===1?'method':'candidate',cited_method:i===1?'MP2':'PBE0',cited_basis:'示例基组',
  locator:'合成定位 '+i,method_verified:i===1,ordinary_only:false,selected:true,scie:i===1,
  rankings:{jcr:[],cas:[]},eligible:{jcr:i===1,cas:false,saved:i===1},
  issues:i===1?[]:[{code:'method',scope:'common',label:'方法待核',action:'请核对原文'}]})

function fixture() {
  return {preview_id:'x'.repeat(32),expires_in:600,as_of:'2026-12-29',window_start:'2024-12-29',notes:[],
    counts:{records:2,groups:1,shared:1,all:1,partial:1,invalid:1,conflicts:1,no_doi:0},
    projects:q.projects.map((p,i)=>({...p,index:i+1,plan:{id:p.plan_id,title:'方案 '+(i+1),method:chosen[i].method,basis:chosen[i].basis},
      saved_filter:i?{scheme:'cas',ranks:['1']}:{scheme:'jcr',ranks:['Q1','Q2']},
      summary:{total:1,jcr:1-i,cas:0,saved:1-i,selected:1,selected_valid:1-i,selected_invalid:i}})),
    groups:[{id:1,doi,differences:['题名'],records:[record(1),record(2)]}]}
}

test('matrix request preserves click order and sends only version and plan identities',()=>{
  assert.deepEqual(q.projects,chosen.map(({id,selected_plan_id:plan_id,updated_at})=>({id,plan_id,updated_at})))
  const projects=Array.from({length:7},(_,i)=>project(i+1))
  assert.equal(compareRequest(projects.slice(0,6)).projects.length,6)
  for(const items of [[],[project(1)],projects,[project(1),project(1)],
    [project(1),{...project(2),selected_plan_id:''}],[project(1),{...project(2),updated_at:''}],
    [project(1),{...project(2),id:'../'}]]) assert.throws(()=>compareRequest(items),/重新预览/)
  assert.match(picker({items:[project(1)]}),/在新项目尝试/)
  const unplanned={...project(2),selected_plan_id:''}
  assert.match(options({chosen,pickerPage:0},[unplanned]),/disabled/)
})

test('matrix rejects a stale, shuffled or internally inconsistent snapshot before display',()=>{
  assert.equal(indexPreview(q,fixture()).length,1)
  for(const change of [
    v=>v.preview_id='',v=>v.expires_in=601,v=>v.projects.reverse(),v=>v.projects[0].updated_at='stale',
    v=>v.projects[1].plan.id='wrong',v=>v.projects[1].summary.selected_invalid=0,
    v=>v.groups[0].records.reverse(),v=>v.groups[0].records[1].doi='',v=>v.groups[0].records[1].project=1,
    v=>v.groups[0].records[1].position=0,v=>v.groups[0].records[1].eligible.saved='no',
    v=>v.groups[0].records[0].ordinary_only=true,v=>v.groups[0].records.pop(),v=>v.counts.shared=0,
    v=>v.counts.partial=0,v=>v.counts.records=3001,v=>v.groups[0].differences=[],
    v=>{v.groups[0].doi='';for(const r of v.groups[0].records) r.doi=''}
  ]) {
    const v=fixture()
    change(v)
    assert.throws(()=>indexPreview(q,v),/重新预览/,String(change))
  }
})

test('repeated rows in one project do not count as shared or as a missing-project failure',()=>{
  const a=record(1),b={...record(2),project:1,position:2}
  const info=groupInfo({doi,records:[a,b],differences:[]},3)
  assert.deepEqual(info.byProject.map(a=>a.length),[2,0,0])
  assert.equal(info.matches.shared,false)
  assert.equal(info.matches.partial,false)
  assert.equal(info.matches.invalid,true)
  const both=groupInfo({doi,records:[a,{...a,project:2}],differences:[]},3)
  assert.equal(both.matches.shared,true)
  assert.equal(both.matches.all,false)
  assert.equal(both.matches.partial,false)
})

test('all query words and row filters must match one record even with a shared DOI',()=>{
  const groups=indexPreview(q,fixture())
  const n=f=>matchRows(groups,{...emptyFilter(),...f}).length
  assert.equal(n({metric:'partial',query:' abc  10.5555/TEST ',kind:'saved',project:'P1'}),1)
  assert.equal(n({metric:'conflicts',query:'乙   合成定位',issue:'method',kind:'candidate',project:'P2'}),1)
  assert.equal(n({metric:'invalid',query:'甲 PBE0'}),0)
  assert.equal(n({project:'P1',issue:'method'}),0)
  assert.equal(n({kind:'missing',query:'甲'}),0)
  assert.equal(n({project:'P2',kind:'saved'}),0)
  assert.equal(n({metric:'no_doi'}),0)
  const copy={...record(2),ordinary_only:true,selected:false,doi:''}
  const other=groupInfo({doi:'',records:[copy],differences:[]},2)
  assert.equal(matchRows([other],{...emptyFilter(),metric:'no_doi',kind:'ordinary'}).length,1)
  assert.equal(matchRows([other],{...emptyFilter(),kind:'missing'}).length,0)
})

test('per-project coverage and positions are local to the row; delivery scope stays unfiltered',()=>{
  const v=fixture(),visible=indexPreview(q,v)
  const c={v,chosen,visible,index:0,page:0,detailPage:0,dirty:true}
  assert.match(overview(c),/未保存/)
  const table=grid(c)
  assert.match(table,/已选有效/)
  assert.match(table,/已选失效/)
  assert.match(table,/差异 · 题名/)
  const html=details(c)
  assert.doesNotMatch(table+html,/<img/)
  assert.match(html,/&lt;img src=x&gt;/)
  const [first,second]=html.split('data-em-p="2"')
  assert.match(first,/合成定位 1/)
  assert.doesNotMatch(first,/合成定位 2|PBE0/)
  assert.match(second,/合成定位 2/)
  assert.doesNotMatch(second,/合成定位 1|MP2/)
  assert.match(second,/请核对原文/)
  const confirmation=confirmExport({...c,visible:[]})
  assert.match(confirmation,/全部 1 组、2 条记录/)
  assert.match(confirmation,/筛选显示 0 组/)
  assert.doesNotMatch(confirmation,/do not send/)
})
