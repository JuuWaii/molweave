import test from 'node:test'
import assert from 'node:assert/strict'
import {previewDeparture} from '../assets/preview-leave.js'

const base='/api/projects/'+'a9'.repeat(16)+'/'
const endpoints=['site-grid/local-revoke','xtb/frequencies/thermo/revoke','xtb/frequencies/thermo-pair/revoke','xtb/frequencies/thermo-pair/pbe0/revoke','site-grid/revoke','site-grid/compare-revoke','site-energy/revoke','doi-finder/revoke','reference-updates/revoke','complete-model/revoke','sibling-energy/revoke','metal-spin/revoke','metal-spin/run-revoke','metal-spin/compare-revoke']
const id='aZ0_-n45'.repeat(4)
const body=JSON.stringify({preview_id:id})
const url=base+endpoints[0]

test('MW_WEB_PREVIEW_LEAVE · only fourteen small project revocations during synchronous pagehide cleanup',async()=>{
  const departure=previewDeparture()
  const keep=(path=url,payload=body,file=false,signal)=>departure.keep(path,payload,file,signal)
  assert.equal(keep(),false)
  let late
  departure.hide(()=>{
    for(const path of endpoints) assert.equal(keep(base+path),true)
    for(const path of ['reference-updates/preview','reference-updates/selected','reference-updates/check','reference-updates/download',
      'xtb/frequencies/thermo-pair/pbe0/preview','xtb/frequencies/thermo-pair/pbe0/run',
      'xtb/frequencies/thermo-pair/pbe0/history','xtb/frequencies/thermo-pair/pbe0/result',
      'xtb/frequencies/thermo-pair/pbe0/download','xtb/frequencies/thermo-pair/pbe0/cancel','xtb/frequencies/thermo/pbe0/revoke',
      'site-grid/local','site-grid/run','site-grid/review','site-grid/inputs','site-grid/verify',
      'site-grid/compare','site-grid/compare-download','site-grid/compare-options','site-grid/local-compare-revoke',
      'site-grid/download','site-grid/result','site-energy/download','site-energy/preview','doi-finder/file-apply',
      'metal-spin/compare','metal-spin/compare-export','metal-spin/run','metal-spin/cancel','metal-spin/run-preview','metal-spin/inspect','metal-spin/preview','metal-spin/export','sibling-energy/list','sibling-energy/preview','sibling-energy/export','complete-model/preview','complete-model/create','doi-finder/apply','doi-finder/search','curation/save','select','cancel','xtb/frequencies/thermo-pair/list','xtb/frequencies/thermo-pair/preview','xtb/frequencies/thermo-pair/download','xtb/frequencies/thermo/preview','xtb/frequencies/thermo/download','xtb/frequencies/revoke','other/revoke','../site-grid/revoke'])
      assert.equal(keep(base+path),false,path)
    for(const path of ['https://example.invalid'+url,'//example.invalid'+url,'/'+url,url+'?x=1',url+'#',url+'/',
      url+'\n',url.toUpperCase(),url.replace('a9','g1'),url.replace('a9',''),url.replace('a9','a9a9'),
      url.replace('grid','%67rid'),url.replace('grid','grid/..'),url.replace('local','local\\'),null,[url]])
      assert.equal(keep(path),false,JSON.stringify(path))
    for(const payload of [null,{},[body],body+'\n',' '+body,JSON.stringify({preview_id:id,consent:true}),
      JSON.stringify({result_id:id}),JSON.stringify({preview_id:id.repeat(4096)}),
      ...['',id.slice(1),id+'.',id+'1',id.slice(1)+'*'].map(preview_id=>JSON.stringify({preview_id}))])
      assert.equal(keep(url,payload),false)
    assert.equal(keep(url,body,{attachment:'x.zip'}),false)
    assert.equal(keep(url,body,false,new AbortController().signal),false)
    late=Promise.resolve().then(()=>keep())
  })
  assert.equal(await late,false)
  assert.equal(keep(),false)
})

test('MW_WEB_PREVIEW_LEAVE · no replay on pageshow, no notice without a ticket, rearm after restoration',()=>{
  const departure=previewDeparture()
  assert.equal(departure.restore(true),false)
  departure.hide(()=>{})
  departure.hide(()=>assert.fail('duplicate cleanup'))
  assert.equal(departure.restore(true),false)
  for(const persisted of [true,false,true]){
    departure.hide(()=>assert.equal(departure.keep(url,body),true))
    assert.equal(departure.restore(persisted),persisted)
    assert.equal(departure.restore(persisted),false)
    assert.equal(departure.keep(url,body),false)
  }
  assert.throws(()=>departure.hide(()=>{throw Error('interrupted')}),/interrupted/)
  assert.equal(departure.keep(url,body),false)
  assert.equal(departure.restore(true),false)
})
