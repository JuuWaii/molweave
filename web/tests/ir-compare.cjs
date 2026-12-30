// Offline workbench test. The G09 reader's water fixture and both curves are
// invented teaching data. With MW_WEB_XTB_PYTHON, CO2 uses actual tblite.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const path=require('node:path')
const fs=require('node:fs')
const g09='/api/gaussian/vibrations/',xtb='/xtb/infrared/'
const hash=bytes=>createHash('sha256').update(bytes).digest('hex')
function checkZip(python,env,file,expected) {
  const script=`import csv,json,sys,math
from hashlib import sha256
from zipfile import ZipFile
from xml.etree import ElementTree as ET
e=json.load(sys.stdin)
with ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    for row in z.read('SHA256SUMS').decode().splitlines():
        h,entry=row.split('  ',1)
        assert sha256(z.read(entry)).hexdigest()==h
    ET.fromstring(z.read('comparison.svg'))
    assert z.read('README.txt')
    for k in z.namelist():
        assert not any(t in z.read(k) for t in [b'private-marker',b'PRIVATE_TEST_LABEL',e['ticket'].encode(),b'Standard orientation:'])
    d=json.loads(z.read('summary.json'))
    manifest=json.loads(z.read('manifest.json'))
    for k in ('source_sha256','curve_sha256','synthetic_curve','synthetic_modes'):
        assert manifest[k]==d[k]==e[k],k
    assert manifest['kind']=='ir-comparison'
    assert d['source']['step_angstrom']==e['step']
    assert not set(d['source']).intersection(['xyz','run_id','project_id','preview_id','raman_a4_amu'])
    def rows(name):
        return list(csv.DictReader(z.read(name+'.csv').decode('utf-8-sig').splitlines()))
    curve=rows('curve')
    assert len(curve)==e['count']
    samples={int(r['line']):r for r in curve}
    if not e['synthetic_curve']:
        assert samples[2]['original_y']=='0.500' and samples[2]['wavenumber_cm1']=='1599.875'
        assert samples[2]['y_unit']=='T'
    for row in curve:
        y=float(row['original_y'])
        a=y if row['y_unit']=='A' else -math.log10(y/(100 if row['y_unit']=='%T' else 1))
        assert abs(float(row['absorbance_A'])-a)<1e-12
    sticks=rows('sticks')
    assert len(sticks)==len(d['source']['sticks'])==e['sticks']
    marks=rows('marks')
    assert len(marks)==len(d['marks'])==len(e['marks'])
    for row,m,(line,index) in zip(marks,d['marks'],e['marks']):
        assert line==int(row['line'])==m['line']
        assert row['original_y']==samples[line]['original_y']
        assert row['wavenumber_cm1']==samples[line]['wavenumber_cm1']
        assert m['index']==index
        if index is None:
            assert not row['index'] and not row['delta_cm1'] and m['delta_cm1'] is None
            continue
        b=sticks[index-1]
        assert int(row['index'])==index and b['eligible']=='1'
        assert float(row['calculated_cm1'])==float(b['wavenumber_cm1'])
        assert float(row['delta_cm1'])==m['delta_cm1']==float(row['wavenumber_cm1'])-float(row['calculated_cm1'])
        if e['step']:
            assert not row['ir_km_mol'] and not row['frequency_line']
            assert float(row['step_angstrom'])==e['step'] and 0<float(row['relative_100'])<=100
        else:
            assert not row['relative_100'] and int(row['frequency_line'])==e['frequency_line']
            assert float(row['ir_km_mol'])==42
`
  execFileSync(python,['-B','-c',script,file],{env,input:JSON.stringify(expected)})
}
const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,wait,shot,resize,post,latest,plan,job,writes,act,base,type,python,env,work,calculate})=>{
  const press=(s,key='Enter')=>el(s).press(key)
  const count=s=>page.locator(s).count()
  const txt=s=>page.innerText(s)
  const enabled=async s=>{await page.waitForSelector(s+':enabled')}
  const seen=async s=>{await page.waitForSelector(s)}
  const snap=async(s,label)=>{
    await el(s).evaluate(n=>n.scrollIntoView({block:'center'}))
    await shot('ic-'+label)
  }
  const download=async(s,name,id)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(s)])
    assert.equal(d.suggestedFilename(),name)
    const file=path.join(work,type+'-ic-'+id+path.extname(name))
    await d.saveAs(file)
    return file
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const next=async()=>{
    await press('#ic-open')
    await seen('#ic-file')
    assert.equal(await count('#ic-graph,#ic-marks,#ic-check'),0)
  }
  const demo=async()=>{
    await press('#ic-demo')
    await enabled('#ic-use')
    assert.equal(await page.inputValue('#ic-x'),'1')
    assert.equal(await page.inputValue('#ic-y'),'%T')
    assert.ok(await page.isChecked('#ic-header'))
    assert.match(await txt('#ic-check'),/1801/)
    await press('#ic-use')
    await seen('#ic-line')
  }
  const upload=async(data,name='private-marker.CSV')=>{
    await page.setInputFiles('#ic-upload',{name,mimeType:'text/plain',buffer:Buffer.from(data)})
    await seen('#ic-x,#ic-note.ir-risk')
  }
  const configure=async(column,unit,header)=>{
    await page.selectOption('#ic-x',String(column))
    await page.selectOption('#ic-y',unit)
    await page.setChecked('#ic-header',header)
    await press('#ic-parse')
    await seen('#ic-use:enabled,#ic-note.ir-risk')
  }
  const readOnly=async(before,expected)=>{
    assert.deepEqual(writes.slice(before),expected)
    assert.ok(await page.evaluate(()=>!JSON.stringify([localStorage,sessionStorage]).includes('private-marker')))
  }
  const report=async(v,sample,marks,name,side=null,example=true)=>{
    const gas=side===null
    const req=(gas?g09:xtb)+'verify'
    const before=writes.length
    const file=await download('#ic-download','MolWeave-IR-compare.zip',name)
    assert.equal(writes.length,before+1)
    assert.deepEqual(latest(req),{...latest((gas?g09:xtb)+'view'),preview_id:v.preview_id,source_sha256:v.source_sha256})
    checkZip(python,env,file,{ticket:v.preview_id,source_sha256:v.source_sha256,synthetic_modes:gas,
      curve_sha256:hash(sample),synthetic_curve:example,count:example?1801:3,marks,
      step:gas?null:v.stencils[side].step_angstrom,sticks:gas?v.modes.length:v.stencils[side].groups.length,
      frequency_line:gas?v.modes[0].line:null})
  }
  const gOpen=async()=>{
    await revealFileTool(page,act('g09ModesOpen'))
    await press(act('g09ModesOpen'))
    const v=await post(act('g09ModesExample'),g09+'view')
    await seen('#gm-mode')
    return v
  }
  const receipts=[]
  page.on('download',d=>receipts.push(d.suggestedFilename()))
  const v=await gOpen()
  await press('[data-act=g09ModesMetric][data-key=raman_a4_amu]')
  const before=writes.length
  await next()
  await snap('#ic-file','intro')
  const sample=fs.readFileSync(await download('#ic-sample','MolWeave-synthetic-IR.csv','demo'))
  assert.match(sample.toString(),/SYNTHETIC/)
  await demo()
  assert.equal(await count('#ic-sticks [data-ic-stick]'),3)
  assert.match(await txt('#ic-count'),/已标记 0/)
  assert.match(await txt('#ic-reading'),/IR 42 km\/mol/)
  await el('#ic-line').evaluate(n=>n.scrollIntoView({block:'center'}))
  const rect=await el('#ic-line').boundingBox()
  await page.mouse.move(rect.x+rect.width*.7,rect.y+20)
  await page.mouse.down()
  await page.mouse.move(rect.x+rect.width*.5,rect.y+22,{steps:4})
  await page.mouse.up()
  const actual=Number((await txt('#ic-reading')).match(/原行 (\d+)/)[1])
  assert.ok(Math.abs(actual-902)<10)
  assert.equal(await count('.ic-mark'),0)
  await click('[data-ic-stick="2"]')
  assert.ok(['2','3'].includes(await page.inputValue('#gm-mode')))
  await press('#ic-bars','End')
  await press('#ic-try')
  assert.match(await txt('#ic-reading'),/原行 1203 · 1598/)
  await press('#ic-line','ArrowLeft')
  assert.match(await txt('#ic-reading'),/原行 1202 · 1600/)
  await press('#ic-line','ArrowRight')
  await press('#ic-pair')
  assert.match(await txt('#ic-match'),/Δ -2 cm⁻¹/)
  await snap('#ic-graph','match')
  await press('#ic-in')
  assert.equal(await txt('#ic-zoom'),'2×')
  await press('#ic-bars','ArrowLeft')
  assert.equal(await page.inputValue('#gm-mode'),'2')
  await press('#ic-bars','Home')
  assert.equal(await page.inputValue('#gm-mode'),'3')
  assert.ok(await el('#ic-pair').isDisabled())
  assert.match(await txt('#ic-reading'),/打印零/)
  await press('#ic-reset')
  await page.fill('#ic-search','3644')
  await press('#ic-search')
  assert.match(await txt('#ic-reading'),/原行 180 · 3644/)
  await press('#ic-pin')
  await press('#ic-bars','ArrowRight')
  assert.equal(await page.inputValue('#gm-mode'),'2')
  await press('#ic-pair')
  assert.match(await txt('#ic-match'),/Δ -6/)
  await press('#ic-unpair')
  assert.match(await txt('#ic-count'),/已标记 2 .*对照 1/)
  await press('[data-ic=recall]')
  assert.equal(await page.inputValue('#gm-mode'),'1')
  await press('#gm-frame','ArrowRight')
  assert.equal(await page.inputValue('#gm-frame'),'1')
  await readOnly(before,[])
  // A second tab in the same context reads a different, synthetic G09
  // file with zero IR intensity. Its upload and receipt must stay separate.
  const other=await page.context().newPage()
  try {
    other.setDefaultTimeout(12000)
    const errors=[],requests=[]
    other.on('pageerror',e=>errors.push(e.message))
    await other.route('**/*',r=>{
      const request=r.request(),url=new URL(request.url())
      if(url.origin!==base) {errors.push('external');return r.abort()}
      if(request.method()==='POST') requests.push({path:url.pathname,body:request.postDataJSON()})
      return r.continue()
    })
    await other.goto(base)
    await revealFileTool(other,act('g09ModesOpen'))
    await other.click(act('g09ModesOpen'))
    const log=Buffer.from(require('./g09-modes.cjs').fixture(2400))
    const [resp]=await Promise.all([other.waitForResponse(base+g09+'view'),
      other.setInputFiles('#gm-file',{name:'private-marker.out',mimeType:'text/plain',buffer:log})])
    const second=await resp.json()
    assert.equal(second.source_sha256,hash(log))
    assert.notEqual(second.preview_id,v.preview_id)
    await other.click('#ic-open')
    await other.click('#ic-demo')
    await other.click('#ic-use')
    await other.waitForSelector('#ic-line')
    assert.equal(await other.locator('.ic-mark').count(),0)
    assert.match(await other.innerText('#ic-reading'),/IR 打印零/)
    assert.ok(await other.isDisabled('#ic-pair'))
    await other.click('#ic-pin')
    const [out]=await Promise.all([other.waitForEvent('download'),other.click('#ic-download')])
    const file=path.join(work,type+'-ic-second.zip')
    await out.saveAs(file)
    checkZip(python,env,file,{ticket:second.preview_id,source_sha256:second.source_sha256,synthetic_modes:false,
      curve_sha256:hash(sample),synthetic_curve:true,count:1801,marks:[[2,null]],step:null,sticks:1})
    const body={content_base64:log.toString('base64')}
    assert.deepEqual(requests,[{path:g09+'view',body},{path:g09+'verify',
      body:{...body,source_sha256:hash(log),preview_id:second.preview_id}}])
    assert.deepEqual(errors,[])
  } finally {await other.close()}
  await page.bringToFront()
  await readOnly(before,[])
  assert.equal(await count('.ic-mark'),2)
  await report(v,sample,[[1203,1],[180,null]],'marks')
  console.log('PASS two same-service tabs: uploaded synthetic CRLF .out with zero IR and water example keep separate marks, receipts and ZIP files')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await snap('#ic-graph','mobile')
  await snap('#ic-marks','marks')
  await press('[data-ic=detach]')
  await press('[data-ic=remove]')
  assert.match(await txt('#ic-count'),/已标记 1 .*对照 0/)
  await press('#ic-clear')
  assert.equal(await count('.ic-mark'),0)
  await press('#ic-change')
  await upload(sample)
  await snap('.ic-preview','preview')
  assert.equal(await page.inputValue('#ic-x'),'')
  assert.equal(await page.inputValue('#ic-y'),'')
  assert.ok(await el('#ic-parse').isDisabled())
  await configure(1,'A',true)
  assert.match(await txt('#ic-note'),/第 1 行/)
  await configure(1,'%T',true)
  assert.ok(await el('#ic-use').isEnabled())
  await page.selectOption('#ic-x','2')
  assert.ok(await el('#ic-use').isDisabled())
  await press('#ic-change')
  const tsv=Buffer.from('0.1000\t1000.00\r\n0.500\t1599.875\r\n1.0000\t2400.0\r\n')
  await upload(tsv,'private-marker.tsv')
  await configure(2,'T',false)
  await press('#ic-use')
  await page.selectOption('#ic-by','line')
  await page.fill('#ic-search','2')
  await press('#ic-locate')
  assert.match(await txt('#ic-reading'),/原行 2 · 1599.875/)
  assert.match(await txt('#ic-reading'),/0.500 .*0.30103/)
  await press('#ic-pair')
  assert.match(await txt('#ic-match'),/Δ -0.125/)
  await press('#ic-bars','ArrowLeft')
  assert.match(await txt('#ic-reading'),/超出曲线范围/)
  assert.ok(await el('#ic-pair').isDisabled())
  await report(v,tsv,[[2,1]],'columns',null,false)
  await press('#ic-open')
  assert.equal(await count('#ic-graph,.ic-mark'),0)
  await close()
  console.log('PASS G09 standalone synthetic reader, IR vs Raman, common axes, keyboard and 320 px dark, line mapping, T/%T, editable and unmatched markers, ZIP proof and no curve upload')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  const again=await gOpen()
  await next()
  const prior=writes.length
  await el('#ic-upload').dispatchEvent('cancel',{bubbles:true})
  assert.equal(await count('#ic-demo'),1)
  await upload(Buffer.alloc(2*1024*1024+1))
  assert.match(await txt('#ic-note'),/2 MiB/)
  await upload('<img src=x onerror=alert(1)>,Y\n1700,1\n1800,2')
  assert.match(await txt('.ic-preview'),/<img/)
  assert.equal(await count('.ic-preview img'),0)
  await configure(1,'A',true)
  assert.match(await txt('#ic-note'),/第 1 行/)
  for(const [bad,cause] of [['1600,1\n1600,0.5',/第 2 行.*重复/],['1000,0.2\n1001,0',/第 2 行/],
    ['1200,0.01\n1400,1\n1401,1.01',/第 3 行/],['1000,0.5\n1300,0.6\n1100,0.5',/第 3 行/]]) {
    await press('#ic-change')
    await upload(bad)
    await configure(1,'T',false)
    assert.match(await txt('#ic-note'),cause)
    assert.ok(await el('#ic-use').isDisabled())
  }
  await press('#ic-change')
  const dense='波数(cm⁻¹),吸光度\n'+Array.from({length:50000},(_,i)=>`${i+1},${i===313?-0.009876:0.0001}`).join('\n')
  await upload(dense)
  await configure(1,'A',true)
  await press('#ic-use')
  assert.match(await txt('#ic-content'),/50000 点/)
  const d=await el('#ic-curve path').getAttribute('d')
  assert.doesNotMatch(d,/NaN|Infinity/)
  assert.ok(d.length<150000)
  await press('#ic-line','Home')
  assert.match(await txt('#ic-reading'),/原行 50001 · 50000/)
  await page.fill('#ic-search','313.8')
  await press('#ic-search')
  assert.match(await txt('#ic-reading'),/原行 315 · 314/)
  assert.match(await txt('#ic-reading'),/-0.009876/)
  assert.match(await txt('#ic-note'),/实际采样行/)
  for(let i=0;i<12;i++) await press('#ic-in')
  assert.equal(await txt('#ic-zoom'),'4096×')
  await press('#ic-line','PageDown')
  assert.match(await txt('#ic-reading'),/原行 305 · 304/)
  await el('#ic-line').evaluate(line=>{
    const pin=document.getElementById('ic-pin')
    for(let i=0;i<33;i++) {
      pin.click()
      line.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowLeft'}))
    }
  })
  assert.equal(await count('.ic-mark'),32)
  await press('#ic-pin')
  assert.match(await txt('#ic-note'),/32/)
  await press('#ic-clear')
  await press('#ic-change')
  await page.evaluate(()=>{
    const original=File.prototype.arrayBuffer
    File.prototype.arrayBuffer=async function(){
      File.prototype.arrayBuffer=original
      await new Promise(ok=>{window.releaseFile=ok})
      return original.call(this)
    }
  })
  await page.setInputFiles('#ic-upload',{name:'synthetic.txt',mimeType:'text/plain',buffer:Buffer.from('10,0\n20,0')})
  await page.waitForFunction(()=>typeof window.releaseFile==='function')
  await demo()
  await page.evaluate(()=>window.releaseFile())
  await press('#ic-try')
  assert.match(await txt('#ic-reading'),/原行 1203 · 1598/)
  await readOnly(prior,[])
  console.log('PASS inert text, malformed and excessive files, 50,000 genuine sample rows from synthetic A, keyboard zoom, 32 marks, late read and no upload')

  const verify=base+g09+'verify'
  const nDownloads=receipts.length
  let release,finish
  const blocked=new Promise(ok=>{release=ok}),finished=new Promise(ok=>{finish=ok})
  await page.route(verify,async r=>{
    await blocked
    try {
      await r.fulfill({status:200,json:{ok:true,source_sha256:again.source_sha256,preview_id:again.preview_id}})
    } catch { /* request cancelled */ } finally {finish()}
  },{times:1})
  await Promise.all([page.waitForRequest(verify),press('#ic-download')])
  assert.ok(await el('#ic-download').isDisabled())
  await press('#ic-pin')
  release()
  await finished
  assert.ok(await el('#ic-download').isEnabled())
  assert.match(await txt('#ic-report-status'),/已取消/)
  await page.route(verify,r=>r.fulfill({status:503,json:{error:'test'}}),{times:1})
  await press('#ic-download')
  await page.waitForFunction(()=>document.querySelector('#ic-report-status').textContent.includes('重试'))
  assert.equal(await count('.ic-mark'),1)
  await page.route(verify,r=>r.fulfill({status:200,json:{ok:true,source_sha256:'0'.repeat(64),preview_id:again.preview_id}}),{times:1})
  await press('#ic-download')
  await seen('#gm-status.ir-risk')
  assert.equal(await count('#ic-content,.ic-mark,#gm-mode'),0)
  assert.equal(receipts.length,nDownloads)
  await press(act('g09ModesExample'))
  await seen('#gm-mode')
  await next()
  await demo()
  await press('#ic-pin')
  const beforeExpiry=writes.length
  await page.evaluate(()=>{window.icTime=Date.now;Date.now=()=>window.icTime()+601000})
  await press('#ic-download')
  await seen('#gm-status.ir-risk')
  await page.evaluate(()=>{Date.now=window.icTime;delete window.icTime})
  assert.equal(await count('#ic-content,.ic-mark,#gm-mode'),0)
  assert.equal(writes.length,beforeExpiry)
  await close()
  console.log('PASS local fault injection: aborted verify, retry, stale receipt and expiry all suppress old downloads and release the curve')
  if(!calculate) {console.log('PASS no engine path, no jobs');return}
  const p=await plan('线性二氧化碳','xtb-gfn2')
  await click(act('relaxOpen'))
  await post(act('relaxPreview'),'/xtb/relax/preview')
  await page.check('#relax-consent')
  const relaxed=await job(p,'relaxRun')
  const q=await post(act('frequencyPreview'),'/xtb/frequencies/preview')
  assert.equal(q.infrared,true)
  await page.check('#frequency-consent')
  const done=await job(relaxed,'frequencyRun')
  assert.equal(done.results.at(-1).evaluations,37)
  const data=await post(act('infraredOpen'),xtb+'view')
  await seen('#ir-mode')
  for(const side of [0,1]) {
    if(side) {
      await press('[data-act=infraredStep][data-step="1"]')
      assert.equal(await count('#ic-graph,.ic-mark'),0)
    }
    await next()
    await demo()
    const g=data.stencils[side].groups.find(g=>g.mode_indices.length>1&&g.relative>0)
    assert.ok(g)
    await page.selectOption('#ir-mode',String(g.mode_indices.at(-1)))
    assert.ok((await txt('#ic-reading')).includes('振型 '+g.mode_indices.join('、')))
    await page.fill('#ic-search',String(g.frequency_cm1))
    await press('#ic-locate')
    assert.equal(await count('.ic-mark'),0)
    await press('#ic-pair')
    assert.match(await txt('#ic-match'),/Δ /)
    const line=Number((await txt('#ic-reading')).match(/原行 (\d+)/)[1])
    await report(data,sample,[[line,g.index]],'xtb-'+side,side)
    await snap('#ic-graph','xtb-'+side)
    await press('#ir-frame','ArrowRight')
    const muted=data.stencils[side].groups.find(g=>g.relative===null)
    if(muted) {
      await page.selectOption('#ir-mode',String(muted.mode_indices[0]))
      assert.ok(await el('#ic-pair').isDisabled())
    }
  }
  // Abort only a simulated stale verification. Retry must load the live
  // project's spectrum anew, with no marks or input bytes from either step.
  const downloads=receipts.length
  await page.route('**/xtb/infrared/verify',r=>r.fulfill({status:409,json:{error:'stale'}}),{times:1})
  await press('#ic-download')
  await seen('#ir-status.ir-risk')
  assert.equal(await count('#ic-graph,.ic-mark,#ir-mode'),0)
  assert.equal(receipts.length,downloads)
  await post(act('infraredRetry'),xtb+'view')
  await seen('#ir-mode')
  await next()
  assert.equal(await count('#ic-x,#ic-check,.ic-mark'),0)
  await close()
  console.log('PASS simulated stale xTB receipt and fresh retry without residual selections')
  assert.deepEqual(await page.request.get(base+'/api/projects/'+done.id).then(r=>r.json()),done)
  console.log('PASS real CO2 GFN2-xTB relaxation, 37 dipoles, both independent stencil checks, group members, ZIP integrity, no project mutation')
}
