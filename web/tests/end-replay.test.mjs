import test from 'node:test'
import assert from 'node:assert/strict'
import end from './end-replay.cjs'
import { currentRelease } from '../assets/releases.js'
import { replayFileError, validEndReplay, validReplay } from '../assets/end-replay.js'
import { replayPicker, replayHint, replayView } from '../assets/path-replay-view.js'
import { validMinima } from '../assets/path-minima.js'
import { frequencyView } from '../assets/path-minima-view.js'

const fixture=(issue='',order='AB')=>end.fixture(Buffer.from('frequency UI test'),true,issue,order)
const {sha256:hash,bytes}=fixture()
const request={hash,bytes,expected:hash,version:currentRelease}

test('separate local ZIP choices, initial consent off, limits specific to each type',()=>{
  const mb=1024**2,file={name:'自选.zip',size:48*mb}
  assert.match(replayFileError([file]),/32 MiB/)
  assert.equal(replayFileError([file],true),'')
  assert.match(replayFileError([{...file,size:file.size+1}],true),/48 MiB/)
  for(const files of [[],[file,file],[{...file,name:'x/y'}],[{...file,name:'y\u202e'}]])
    assert.ok(replayFileError(files,true))
  const picker=replayPicker()
  assert.match(picker,/pr-kind-descent.*pr-kind-minima.*pr-consent" disabled.*pr-check" class="primary" disabled/s)
  assert.doesNotMatch(picker,/checked|id="pr-save"/)
  assert.match(replayHint(true),/0\.124\.0.*0\.125\.0.*0\.126\.0.*0\.127\.0.*0\.128\.0.*0\.129\.0.*0\.130\.0.*path-minima\.zip.*梯度/)
  assert.match(replayHint(false),/0\.122\.0.*path-descent\.zip/)
})

test('end replay binds two generations without granting a live result or upgrading a warning',()=>{
  for(const issue of ['','negative','soft']) for(const order of ['AB','BA',null]) {
    const v=fixture(issue,order)
    for(const version of ['0.124.0','0.125.0','0.126.0','0.127.0','0.128.0','0.129.0',currentRelease]) {
      v.package_version=v.descent.package_version=version
      assert.ok(validEndReplay(v,request))
      assert.ok(validEndReplay({...v,compared:false},{...request,expected:''}))
      assert.equal(validReplay(v,request),false)
      assert.equal(validMinima(v,v.descent.result,v.result.config),false)
      assert.equal(v.result.both_positive,!issue)
      const html=frequencyView(v.result)+replayView(v)
      assert.match(html,/虚频.*软模.*待定.*pm-step.*pm-coords.*pr-upstream.*pr-frequencies.*pr-peak/s)
      assert.doesNotMatch(html,/pm-(share|replay|save|start|review|back)|<svg(?! aria-hidden="true")|<iframe|<object|<script/)
      if(!order) assert.match(html,/配对仍未确定/)
    }
  }
})

test('outer digest, nested identity, dual stencils, final steps, package versions and graphics cannot be swapped',()=>{
  const invalid=[
    v=>v.kind='path-descent',v=>v.package_version='0.123.0',v=>v.descent.package_version='0.124.0',
    v=>v.file_count--,v=>v.compared=false,v=>v.descent.compared=true,v=>v.descent.file_count++,
    v=>v.descent.bytes=33*1024**2,v=>v.descent.sha256=hash,v=>v.descent.seed.frames[0].atoms[0].x=Infinity,
    v=>v.preview_id='x',v=>v.result.task_id='x',v=>v.descent.expires_in=1,v=>v.descent.result.confirmed=true,
    v=>v.result.assignment='BA',v=>v.result.sides.reverse(),v=>v.result.sides[0].step++,
    v=>v.result.sides[0].atoms[0].x+=1,v=>v.result.sides[1].modes[0].coarse_cm1++,
    v=>v.result.sides[1].soft_counts[0]++,v=>v.result.sides[0].modes[2].overlap=.1,
    v=>v.result.config.descent_log_sha256[1]='0'.repeat(64),v=>v.result.config.steps_angstrom.reverse(),
    v=>v.figure_svg=v.descent.figure_svg,v=>v.descent.figure_svg=v.figure_svg,
    v=>v.figure_svg=v.figure_svg.replace('<text>','<text onload="x">'),
    v=>v.descent.figure_svg=v.descent.figure_svg.replace('</svg>','<image href="x"/></svg>'),
    v=>v.figure_svg=v.figure_svg.replace('</svg>','<script/></svg>'),v=>v.result=null,v=>v.descent=null
  ]
  for(const change of invalid) {
    // JSON on the wire never shares the same object across two payloads.
    const copy=JSON.parse(JSON.stringify(fixture()))
    change(copy)
    assert.equal(validEndReplay(copy,request),false,String(change))
  }
  const v=fixture()
  for(const mismatch of [{expected:''},{hash:'0'.repeat(64)},{bytes:bytes+1},{version:'0.124.0'}])
    assert.equal(validEndReplay(v,{...request,...mismatch}),false)
  assert.equal(validEndReplay({...v,bytes:49*1024**2},{...request,bytes:49*1024**2}),false)
})

test('static, reconstructed figures are not embedded, and text in diagnostics is escaped',()=>{
  const v=fixture()
  v.result.verdict=v.limits[0]=v.descent.limits[0]='<img src="x">'
  const html=frequencyView(v.result)+replayView(v)
  assert.match(html,/&lt;img/)
  assert.doesNotMatch(html,/<img/)
  assert.ok(!html.includes(v.figure_svg)&&!html.includes(v.descent.figure_svg))
})
