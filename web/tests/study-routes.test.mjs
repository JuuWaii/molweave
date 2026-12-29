import test from 'node:test'
import assert from 'node:assert/strict'
import {studyContext,studyIndex,studyTarget} from '../assets/study-routes.js'
import {stepAvailable} from '../assets/finder.js'
import {toolRoute} from '../../molweave/task_finder.mjs'
import {studyRoutes,exerciseLabel} from '../../molweave/study_routes.mjs'

const steps=['体系与机理','方案对比','计算与导入','结果图谱','文献与导出']
const secret='Private5493'
const sample={step:0,dirty:false,project:null,draft:{name:secret,direction:secret}}
const planned={...sample,project:{id:secret,plans:[{id:'hf-sto3g',ready:false}],selected_plan_id:null}}
const selected={...planned,project:{...planned.project,selected_plan_id:'hf-sto3g'}}
const edited={...selected,dirty:true}

test('Study: current prerequisites distinguish unsaved input, planning and ready without project identifiers',()=>{
  assert.match(studyContext(sample),/未建项目/)
  assert.match(studyContext(planned),/尚未选定/)
  assert.match(studyContext(selected),/仅供规划/)
  assert.match(studyContext(edited),/草稿有改动/)
  assert.equal(studyContext({...selected,project:{plans:[{id:secret,ready:true}],selected_plan_id:secret}}),'已选方案')
})

test('Study: index preserves group order and distinguishes resuming from having done a task',()=>{
  const positions=new Map([['start',{at:2,read:new Set([1])}]])
  const html=studyIndex(studyRoutes,positions)
  const groups=[...new Set(studyRoutes.map(r=>r.group))]
  assert.deepEqual([...html.matchAll(/<h4>(.*?)<\/h4>/g)].map(x=>x[1]),groups)
  assert.deepEqual([...html.matchAll(/data-route="(.*?)"/g)].map(x=>x[1]),
    groups.flatMap(group=>studyRoutes.filter(r=>r.group===group).map(r=>r.id)))
  assert.equal(html.match(/继续第 2 步/g).length,1)
  assert.doesNotMatch(html,/已完成|已读|data-act=|href=|onclick=/)
})

test('Study: each material choice uses a real destination, its own exercise, and inert unavailable state',()=>{
  for(const state of [sample,planned,selected,edited]) {
    const available=step=>stepAvailable(state,step)
    for(const {steps:items} of studyRoutes) for(const step of items) {
      step.targets.forEach((target,i)=>{
        const exercise=exerciseLabel(target.exercise)
        const item=toolRoute(target.id,state,{available})
        assert.ok(item?.target&&available(item.target.step),target.id)
        const html=studyTarget(target,item,i,steps,exercise)
        assert.ok(html.includes('data-study-tool="'+target.id+'"'))
        assert.ok(html.includes('data-choice="'+i+'"'))
        assert.ok(html.includes('aria-describedby="study-hint-'+i+'"'))
        assert.ok(html.includes(steps[item.target.step]))
        if(exercise) assert.ok(html.includes(exercise))
        else assert.doesNotMatch(html,/配套练习/)
        assert.doesNotMatch(html,/Private5493|data-act=|href=|onclick=|已完成/)
        const busy=studyTarget(target,toolRoute(target.id,state,{busy:true,available}),i,steps,exercise)
        assert.match(busy,/暂不可用/)
        assert.doesNotMatch(busy,/<button|data-study-tool=/)
      })
    }
  }
})

test('Study: pending imports take precedence, labels are escaped and selectors stay internal',()=>{
  const item={target:{label:'位置 " <input>',step:4,selector:secret},hint:'<img>',status:'ready'}
  const t={label:'位置 <script>',id:'library'}
  const html=studyTarget(t,item,0,steps,'')
  assert.doesNotMatch(html,/<input|<img|<script|Private5493/)
  assert.match(html,/&quot; &lt;input&gt;/)
  const blocked=studyTarget(t,item,0,steps,'',true)
  assert.doesNotMatch(blocked,/可定位/)
  assert.match(blocked,/先处理草稿/)
})
