import assert from 'node:assert/strict'
import test from 'node:test'
import {draftFrom,inputView,payload} from '../assets/model.js'

test('MW_WEB_FIRST_PROJECT · text entry has no implicit structure, electronic state or example metadata',()=>{
  const example={name:'水二聚体',direction:'氢键与频率',solvent:'乙腈',
    systems:[{name:'水二聚体',role:'complex',format:'xyz',text:'sample coordinates',
      charge:0,multiplicity:1,fragments:[[1,2,3],[4,5,6]]}]}
  const original=draftFrom(example),draft=draftFrom()
  assert.throws(()=>payload(draft),/体系的名称/)
  draft.systems[0].name='水与乙醇'
  assert.throws(()=>payload(draft),/研究方向/)
  draft.direction='比较分子间作用和构型'
  assert.deepEqual(payload(draft),{name:'水与乙醇',direction:draft.direction,solvent:'',
    systems:[{name:'水与乙醇',role:'primary',format:'description',text:'',fragments:[],charge:null,multiplicity:null}]})
  assert.deepEqual(payload(original),example)
  draft.systems[0].text='仅考虑气相'
  assert.equal(payload(draft).systems[0].text,'仅考虑气相')
  assert.equal(draftFrom().systems[0].text,'')
})

test('MW_WEB_FIRST_PROJECT · the two required fields precede one closed file group with all original destinations',()=>{
  const draft=draftFrom()
  draft.systems[0].name=draft.name='聚醚 <img src=x>'
  draft.direction='</textarea><img src=x>'
  const view=inputView({draft,active:0})
  assert.doesNotMatch(view,/<img src=x>/)
  assert.match(view,/data-act="textStart".*从文字开始/)
  const [start,rest]=view.split('<details id="start-tools">')
  const panel=rest.split('</details>')[0]
  assert.match(start,/data-system="name"[^>]*required[\s\S]*id="direction"[^>]*required[\s\S]*data-system="text"/)
  for(const action of ['examples','assembly','pubchem','structureFile','molfileOpen'])
    assert.ok(start.includes('data-act="'+action+'"'))
  assert.equal((panel.match(/<section>/g)||[]).length,3)
  assert.equal((panel.match(/data-act=/g)||[]).length,15)
  assert.match(panel,/data-act="pathReplay".*核对两侧松弛 ZIP/)
  assert.match(panel,/data-act="pathSeed".*准备构型路径/)
  assert.match(panel,/data-act="bibFiles".*核对两份书目/)
  assert.doesNotMatch(panel,/type="submit"|<input|<form|<a /)
  assert.match(rest,/id="generate" type="submit"/)
})
