import test from 'node:test'
import assert from 'node:assert/strict'
import replay from './path-replay.cjs'
import { currentRelease } from '../assets/releases.js'
import { replayFileError, staticFigure, validReplay } from '../assets/path-replay.js'
import { replayPicker, replayView } from '../assets/path-replay-view.js'
import { validResult } from '../assets/path-neb.js'
import { validCurvature } from '../assets/path-curvature.js'
import { validDescent } from '../assets/path-descent.js'
import { landingView } from '../assets/path-descent-view.js'
import { peakView } from '../assets/path-curvature-view.js'
import { nebView } from '../assets/path-neb-view.js'

const fixture=(assignment='BA')=>replay.fixture(Buffer.from('UI fixture'),true,assignment)
const {sha256:hash,bytes}=fixture()
const request={hash,bytes,expected:hash,version:currentRelease}

test('one bounded local file, filename only for display, confirmation defaults off',()=>{
  const f={size:32*1024**2,name:'两侧 回放.zip'}
  assert.equal(replayFileError([f]),'')
  for(const files of [[],[f,f],[{...f,size:0}],[{...f,size:f.size+1}],[{...f,size:1.5}],
    [{...f,name:'../x'}],[{...f,name:'X\\folder\\x.zip'}],[{...f,name:'\u202ex.zip'}]]) assert.ok(replayFileError(files))
  assert.match(replayPicker(),/id="pr-consent" disabled/)
  assert.doesNotMatch(replayPicker(),/checked|id="pr-save"/)
})

test('replay accepts all six releases, either direction and an unresolved pair, without granting any job',()=>{
  for(const assignment of ['AB','BA',null]) {
    const v=fixture(assignment),{seed,neb,peak,result}=v
    for(const package_version of ['0.122.0','0.123.0','0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0',currentRelease]) {
      assert.ok(validReplay({...v,package_version},request))
      assert.ok(validReplay({...v,package_version,compared:false},{...request,expected:''}))
    }
    assert.equal(validResult({result:neb},seed,neb.config),false)
    assert.equal(validCurvature({result:peak},neb,peak.config),false)
    assert.equal(validDescent({result},neb,peak,result.config),false)
    const view=landingView(result,seed)+peakView(peak,seed)+nebView(neb,seed)
    assert.doesNotMatch(view,/-(?:share|consent|start|save|minima|reopen|review|back|descent|curvature)"|授权本机/)
    assert.match(view,/末态分别与 A、B 比较/)
    if(!assignment) {
      assert.match(view,/两个落点过近/)
      assert.match(replayView(v),/落点未能配对/)
    }
  }
})

test('bind selected bytes, public version, numerical checks, provenance and the saved image together',()=>{
  const v=fixture()
  for(const change of [{expected:''},{expected:'1'.repeat(64)},{bytes:bytes+1},{hash:'1'.repeat(64)},{version:'0.122.0'}])
    assert.equal(validReplay(v,{...request,...change}),false)
  for(const edit of [
    a=>a.version='0.122.0',a=>a.package_version='0.121.0',a=>a.package_version='0.123.1',a=>a.package_version='0.124.1',a=>a.package_version='0.125.1',a=>a.package_version='0.126.1',a=>a.package_version='0.127.1',a=>a.package_version='0.128.1',a=>a.package_version='0.129.1',a=>a.package_version='0.130.1',a=>a.package_version='0.131.0',
    a=>a.kind='path-neb',a=>a.file_count++,a=>a.compared=false,a=>a.bytes++,
    a=>a.sha256='2'.repeat(64),a=>a.seed.source_digest='?',a=>a.seed.bonds[0]=[1,1],
    a=>a.seed.frames[0].atoms[0].element='S',a=>a.seed.atoms.reverse(),a=>a.seed.images++,
    a=>a.neb.config.fixed_endpoints=false,a=>a.neb.frames[0].atoms[0].x++,
    a=>a.peak.config.neb_log_sha256='a'.repeat(64),a=>a.peak.sides[0].sign=1,
    a=>a.result.config.probe_input_sha256='2'.repeat(64),a=>a.result.peak_energy_eh++,
    a=>a.result.sides[1].trajectory[0].atoms[0].x++,a=>a.result.sides[0].trajectory.pop(),
    a=>a.result.sides[0].trajectory[1].evaluation=1,a=>a.result.sides[0].comparisons[1].energy_difference_kj_mol++,
    a=>a.result.matched=false,a=>a.result.pairings[1].matched=false,a=>a.result.assignment='AB',
    a=>a.figure_svg=a.figure_svg.replace(hash,'b'.repeat(64)),a=>a.figure_svg=null
  ]) {
    const changed=structuredClone(v)
    edit(changed)
    assert.equal(validReplay(changed,request),false,String(edit))
  }
})

test('only static local graphics can be saved and no report markup is embedded',()=>{
  const v=fixture(),svg=v.figure_svg
  assert.ok(staticFigure(svg))
  for(const body of ['<a href="x"/>','<foreignObject/>','<image/>','<script/>','<style/>','<text onload="fn()"/>',
    '<g style="fill:red"/>','<g xml:base="x"/>','<rect fill="url(x)"/>','<!DOCTYPE svg>','<animate/>','&#65;'])
    assert.equal(staticFigure(svg.replace('</svg>',body+'</svg>')),false,body)
  assert.equal(staticFigure(' '.repeat(1024*1024)+svg),false)
  const ui=replayView({...v,limits:['<img src="x">'],html:'<script>alert(1)</script>'})
  assert.match(ui,/&lt;img/)
  assert.doesNotMatch(ui,/<script|<img|<iframe|<object|<embed/)
  assert.ok(!ui.includes(svg))
  assert.match(ui,/接受步.*试算号.*回退试算/)
})
