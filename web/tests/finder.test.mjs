import test from 'node:test'
import assert from 'node:assert/strict'
import {finderKey,finderButton,finderItem,stepAvailable} from '../assets/finder.js'
import {toolIds,findTools,toolRoute} from '../../molweave/task_finder.mjs'

const steps=['体系与机理','方案对比','计算与导入','结果图谱','文献与导出']
const sample={step:0,project:null,dirty:false,draft:{name:'private',direction:'private'}}
const plans={...sample,project:{plans:[{id:'hf-sto3g'}],selected_plan_id:null}}
const chosen={...plans,project:{...plans.project,selected_plan_id:'hf-sto3g'}}

test('Finder: mnemonic shortcut is explicit and avoids normal typing, editable widgets, IME and previous handlers',()=>{
  const key={ctrlKey:true,key:'k',target:{closest:()=>null}}
  assert.ok(finderKey(key))
  assert.ok(finderKey({...key,key:'K',ctrlKey:false,metaKey:true}))
  for(const test of [{metaKey:true},{ctrlKey:false},{altKey:true},{shiftKey:true},{isComposing:true},
    {keyCode:229},{defaultPrevented:true},{repeat:true},{key:'j'},{target:{isContentEditable:true}}])
    assert.ok(!finderKey({...key,...test}))
  for(const field of ['textarea','select','input','textbox','searchbox','combobox','contenteditable']) {
    assert.ok(!finderKey({...key,target:{closest:q=>q.includes(field)}}))
  }
  assert.match(finderButton(),/aria-keyshortcuts="Control\+k Meta\+k"/)
})

test('Finder: the five-step ceiling follows the workbench and returns to input when dirty',()=>{
  for(const [state,max] of [[sample,0],[plans,1],[chosen,4],[{...chosen,dirty:true},0]]) {
    for(const step of [-1,0,1,2,3,4,5,0.1,null,false,'2',NaN])
      assert.equal(stepAvailable(state,step),Number.isInteger(step)&&step>=0&&step<=max)
  }
})

test('Finder: registered outcomes and prerequisites render in search order, query, raw selectors and arbitrary actions stay out of markup',()=>{
  const opts={available:step=>stepAvailable(sample,step)}
  const items=findTools('',sample,opts)
  assert.deepEqual(items.map(t=>t.id),toolIds)
  assert.equal(new Set(toolIds).size,toolIds.length)
  for(const [i,t] of items.entries()) {
    assert.deepEqual(toolRoute(t.id,sample,opts),t)
    assert.ok(t.need&&t.outcome&&t.hint&&t.title&&t.group)
    const ui=finderItem(t,i,steps)
    assert.match(ui,/role="option"/)
    assert.ok(ui.includes('data-tool="'+t.id+'"'))
    assert.doesNotMatch(ui,/\bdata-act=|private|href=|onclick=/)
    if(t.target) {
      assert.ok(stepAvailable(sample,t.target.step))
      assert.match(ui,/第 1 步 · 体系与机理/)
    } else assert.match(ui,/aria-disabled="true"/)
  }
  const test=finderItem({...items[0],hint:'" <img src=x>',need:'<script>',target:{step:1,label:'<button>',selector:'private'}},0,steps)
  assert.match(test,/&lt;img/)
  assert.doesNotMatch(test,/<img|<button|<script|private/)
  assert.equal(toolRoute('not-a-tool',sample,opts),null)
})

test('Finder: startup file and draft routes require no execution and all tasks become unavailable while busy',()=>{
  for(const [q,id,selector] of [
    ['无结构先提方案','plan','#direction'],['我有 Gaussian 的 log 想看振动','gaussian','g09ModesOpen'],
    ['LAMMPS 均方位移','lammps-msd','lammpsMsdOpen'],
    ['研究路线','study-routes','studyRoutes'],
    ['搭建双片段','assembly','assembly'],['两个 XYZ','assembly','assembly'],
    ['按名称找结构','pubchem','pubchem'],['查 CID','pubchem','pubchem'],
    ['CUBE 转 MRC','mrc-handoff','mrcOpen'],
    ['核对两份书目','bib-files','bibFiles'],['准备构型路径','path-seed','pathSeed'],
    ['核对报告 ZIP','report-check','reportCheck'],['核对两侧松弛 ZIP','path-replay','pathReplay'],
    ['核对两侧末态频率 ZIP','path-replay','pathReplay'],['path-minima.zip','path-replay','pathReplay'],
    ['核对检索与筛读','screening-receive','screeningReceive'],
    ['读取 Gaussian 输入','gaussian-input','g09InputOpen'],
    ['读取 Gaussian 连算','gaussian-combined','g09CombinedOpen'],
    ['核对 Gaussian 热化学','gaussian-thermo','g09ThermoOpen'],
    ['核对优化与频率','gaussian-pair','g09PairOpen'],['G09 优化','gaussian-opt','g09OptOpen'],['透过率 红外','ir-compare','g09ModesOpen'],['.sDf','sdf','molfileOpen'],['CIF 粉末衍射','xrd','structureFile']
  ]) {
    const route=findTools(q,sample).find(t=>t.id===id)
    assert.ok(route?.target?.selector.includes(selector),q)
  }
  for(const key of ['journal','endnote','word','frontier','isotope','cp2k','neighbors','xyz'])
    assert.equal(toolRoute(key,sample).status,'prepare')
  for(const t of findTools('',sample,{busy:true})) {
    assert.equal(t.status,'busy')
    assert.equal(t.target,null)
    assert.match(finderItem(t,0,steps),/aria-disabled="true"/)
  }
  assert.deepEqual(findTools('qzzxmv931658',sample),[])
})
