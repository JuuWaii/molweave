import assert from 'node:assert/strict'
import test from 'node:test'
import { dateRange, dateSummary, referenceHeaders, referencePanel, refreshNote, reviewDay, validateRefresh } from '../assets/reference-day.js'
import { queryDraft, searchOptions } from '../assets/discovery.js'
import { changed, strictDraftEdited, resetSearch } from '../assets/evidence.js'
import comparison from './project-comparison.cjs'

const leap={as_of:'2028-02-29',window_start:'2026-02-28'}
const march={as_of:'2028-03-01',window_start:'2026-03-01'}
const project=window=>({
  id:'original',updated_at:'revision',selected_plan_id:'plan',selected_literature_ids:['x'],
  reference_window:{...window},
  systems:[{multiplicity:1,text:'XYZ'}],results:[{status:'success',energy:-1,control:{steps:10}}],
  search_history:[{kind:'online',date_from:'2024-08-03',date_to:'2025-11-04'},{kind:'import'}],
  literature:[{id:'x',date:'2026-02-28',in_window:window===leap,date_status:window.as_of,evidence:'核对 '+window.as_of,
    authors:['模拟作者'],title:'测试',scie:false},{id:'y',date:'2027'}]
})

test('MW_WEB_REFERENCE_DAY clamp leap anniversaries and preserve the explicitly previewed dates',()=>{
  for(const [to,from] of [['2028-02-29','2026-02-28'],['2028-03-01','2026-03-01'],['2100-03-01','2098-03-01']]) {
    const options=dateRange('2y',to)
    assert.deepEqual(options,{date_from:from,date_to:to})
    assert.equal(reviewDay({reference_window:{as_of:to,window_start:from}}),to)
    assert.equal(queryDraft(options,to).period,'2y')
    const draft=queryDraft({...options,terms:['water']},'2030-04-12')
    assert.equal(draft.period,'custom')
    assert.equal(searchOptions(draft).date_to,to)
    assert.equal(searchOptions(draft).date_from,from)
  }
  assert.equal(reviewDay({reference_window:{...leap,window_start:'2026-03-01'}}),undefined)
  assert.equal(reviewDay({reference_window:{...leap,as_of:'2026-02-29'}}),undefined)
  assert.equal(dateSummary(dateRange('all',leap.as_of)),'不限起始年份，至 2028-02-29')
  assert.match(dateSummary({date_from:'2027-03-10',date_to:'2027-03-01'}),/待核/)
  const p=project(march)
  assert.match(referencePanel(p,1),/记录 1.*<time>2024-08-03<\/time> 至 <time>2025-11-04<\/time>/)
  p.search_history.push({kind:'online',timestamp:'2026-12-01',date_from:'<img>'})
  const body=referencePanel(p,1)
  assert.match(body,/记录 3.*范围待核/)
  assert.doesNotMatch(body,/<img>|2026-12-01/)
})

test('MW_WEB_REFERENCE_DAY only strict save, strict CSL and report require the displayed day',()=>{
  const p=project(leap)
  for(const path of ['references','references.csl.json','export']) {
    const url='/api/projects/original/'+path
    assert.deepEqual(referenceHeaders(url,p),{'X-MolWeave-Reference-Day':leap.as_of})
    assert.deepEqual(referenceHeaders(url.replace('original','other'),p),{})
    assert.throws(()=>referenceHeaders(url,{...p,reference_window:{...leap,as_of:'2028-04-12'}}),/核对日期/)
  }
  for(const path of ['literature','literature/preview','bibliography','candidates.csv','checklist','references/review','export/other'])
    assert.deepEqual(referenceHeaders('/api/projects/original/'+path,p),{})
})

test('MW_WEB_REFERENCE_DAY a saved selection aging out blocks export without becoming an unsaved edit',()=>{
  const p=project(march),s=resetSearch(p)
  assert.equal(changed(p,s),true)
  assert.equal(strictDraftEdited(p,s),false)
  assert.match(referencePanel(p,1),/有 1 条已选文献不符合/)
  s.ids.clear()
  assert.equal(strictDraftEdited(p,s),true)
  s.ids.add('x')
  s.byScheme.jcr.pop()
  assert.equal(strictDraftEdited(p,s),true)
  const next=project(leap)
  next.literature.reverse()
  validateRefresh(p,next)
  assert.match(refreshNote(p,next),/1 条进入日期范围，0 条移出/)
  assert.match(refreshNote(next,p),/0 条进入日期范围，1 条移出/)
  assert.doesNotMatch(refreshNote(p,p),/移出/)
  for(const override of [{id:'other'},{selected_plan_id:'other'},{updated_at:'other'},{reference_window:null},
    {literature:[]},{literature:[{id:'x'},{id:'x'}]},{literature:[{id:'x'},{id:'z'}]}]) {
    assert.throws(()=>validateRefresh(p,{...next,...override}))
  }
})

test('MW_WEB_REFERENCE_DAY complete independent oracle rejects synthetic project, day and original-file mutations',()=>{
  const {checkedView}=comparison
  const files={'project.json':'original','files/job/energy.json':'calculation'}
  const oracle=day=>({project:project(day),files})
  const before=checkedView(project(leap),[leap.as_of],oracle(leap))
  const check=(p,day,o=oracle(day))=>checkedView(p,[day.as_of],o,before)
  check(project(march),march)
  check(project(leap),leap)
  for(const day of [leap,march]) {
    for(const key of Object.keys(project(day).literature[0])) {
      const p=project(day)
      p.literature[0][key]='changed'
      assert.throws(()=>check(p,day),assert.AssertionError)
    }
    for(const alter of [
      p=>p.systems[0].multiplicity++,p=>p.results[0].energy++,p=>p.results[0].control.steps++,
      p=>p.search_history[0].date_to='2025-11-05',p=>p.updated_at='changed',
      p=>p.reference_window.window_start='2025-01-01',p=>p.literature[1].extra=true
    ]) {
      const p=project(day)
      alter(p)
      assert.throws(()=>check(p,day),assert.AssertionError)
    }
    for(const changed of [{...files,'project.json':'new'},{...files,'files/job/energy.json':'new'},
      {...files,extra:'file'},{'project.json':'original'}])
      assert.throws(()=>check(project(day),day,{project:project(day),files:changed}),assert.AssertionError)
  }
  assert.throws(()=>check(project(leap),march,oracle(leap)),assert.AssertionError)
  const divergent=project(leap)
  divergent.literature[0].title='changed'
  assert.throws(()=>check(divergent,leap,{project:divergent,files}),assert.AssertionError)
})
