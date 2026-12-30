// Independent offline workflow. All H2 records here are deliberately invented
// format fixtures. Never submit these values to Gaussian or distribute a log.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const path=require('node:path')
const opt=require('./g09-opt.cjs').fixture().replaceAll('\n','\r\n')
const freq=require('./g09-modes.cjs').fixture(4200).replace('-1.00000 ','-1.040000000 ').replaceAll('0.370000','0.395000')
const exhausted=opt.replace('0.001100  0.001800 YES','0.007000  0.001800 NO')
  .replace(' Optimization completed.\r\n -- Stationary point found.',
    ' Optimization stopped.\r\n -- Number of steps exceeded,  NStep=   2')
  .replace(' Normal termination of Gaussian 09 at',' Error termination request processed by link 9999.\r\n Error termination via Lnk1e in l9999.exe at')+
    ' Job cpu time: 0 days 0 hours 0 minutes 0.0 seconds.\r\n File lengths (MBytes): RWF= 0 Scr= 0\r\n'
const sha=s=>createHash('sha256').update(s).digest('hex')
const file=(s,ext='log')=>({name:'private-name.'+ext,mimeType:'text/plain',buffer:Buffer.from(s)})

function inspect(python,env,out,v) {
  execFileSync(python,['-B','-c',`import csv, io, json, sys, zipfile
from pathlib import Path
from hashlib import sha256
from xml.etree import ElementTree as ET
v, out = json.load(sys.stdin), Path(sys.argv[1])
if v["can_prepare"]:
    text = out.read_text(encoding="ascii")
    opt = v["opt"]
    assert text.splitlines()[:5] == [v["route"], "", "MW Opt SHA256 "+opt["source_sha256"], "", "0 1"]
    assert text.splitlines()[5:7] == opt["xyz"].splitlines()[2:]
    assert "5D 7F" in text and text.startswith("#P Freq HF/STO-3G")
    assert "%" not in text and "PRIVATE_TEST_LABEL" not in text and "MaxCycles" not in text
    sys.exit(0)
with zipfile.ZipFile(out) as z:
    assert not z.testzip()
    for line in z.read("SHA256SUMS").decode().splitlines():
        digest, key = line.split("  ", 1)
        assert sha256(z.read(key)).hexdigest() == digest
    for key in z.namelist():
        assert not key.endswith((".log", ".out", ".tcl", ".sh"))
        assert not any(x in z.read(key) for x in (b"PRIVATE_TEST_LABEL", b"Entering Gaussian System",
            b"private-name", b"onerror", v["preview_id"].encode()))
    doc = json.loads(z.read("pair.json"))
    assert doc["status"] == "matched" and doc["synthetic"] == v["synthetic"]
    for name in ("opt","freq","vibrations"):
        assert doc[name] == v[name]
    assert ET.fromstring(z.read("pair.svg")).tag.endswith("svg")
    def rows(name):
        return list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8-sig"))))
    atoms, modes = rows("atoms.csv"), rows("modes.csv")
    for i,(a,b) in enumerate(zip(atoms,v["geometry"]["atoms"],strict=True)):
        assert int(a["index"]) == i+1 and a["element"] == b["element"]
        assert abs(float(a["residual_a"])-b["residual_a"]) < 1e-9
        assert int(a["opt_line"]) == v["opt"]["first_atom_line"]+i
        assert int(a["freq_line"]) == v["freq"]["first_atom_line"]+i
    for a,b in zip(modes,v["vibrations"]["modes"],strict=True):
        assert float(a["frequency_cm1"]) == b["frequency_cm1"] and int(a["line"]) == b["line"]
    n = len(atoms)+2
    for xyz, second in (("original.xyz",v["freq"]["xyz"]),("aligned.xyz",doc["geometry"]["aligned_xyz"])):
        lines = z.read(xyz).decode().splitlines()
        assert len(lines) == 2*n and lines[2:n] == v["opt"]["xyz"].splitlines()[2:]
        assert lines[n+2:] == second.splitlines()[2:]
`,out],{env,input:JSON.stringify(v)})
}

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,plan,shot,resize,post,latest,writes,act,base,boot,type,python,env,work,reopen})=>{
  const a=k=>act('g09Pair'+k),api='/api/gaussian/pair/',view=api+'view'
  const press=(s,key='Enter')=>el(s).press(key)
  const set=(kind,text,ext)=>page.setInputFiles('#gp-'+kind,file(text,ext))
  const read=async(key='View')=>{
    const v=await post(a(key),view)
    await page.waitForSelector('#gp-title,#gp-status.ir-risk')
    assert.ok(await el('#gp-title').isVisible(),await page.innerText('#gp-status'))
    assert.equal(await el('#gp-confirm').count(),Number(v.can_prepare||v.can_download))
    if(v.can_prepare||v.can_download) {
      assert.ok(!await page.isChecked('#gp-confirm'))
      assert.ok(await page.isDisabled(a('Download')))
    }
    // Only the local per-source labels may show file names. No request or
    // delivery contains them. Titles / path-like contents never appear.
    const labels=await page.locator('#gp-result .gp-name:visible').allTextContents()
    assert.equal(labels.length,v.example?0:v.freq?2:1)
    assert.ok(labels.every(n=>/^private-name\.(log|out)$/i.test(n)))
    assert.doesNotMatch(await el('#gp-result').evaluate(node=>{
      const copy=node.cloneNode(true)
      copy.querySelectorAll('.gp-name').forEach(n=>n.remove())
      return copy.textContent
    }),/private-name|PRIVATE_TEST_LABEL|onerror/)
    assert.doesNotMatch(JSON.stringify(latest(view)),/private-name/)
    assert.equal(await page.locator('#gp-result img').count(),0)
    return v
  }
  const fail=async(pattern)=>{
    await page.waitForSelector('#gp-status.ir-risk')
    assert.match(await page.innerText('#gp-status'),pattern)
    assert.ok(await el('#gp-start').isVisible())
    assert.equal(await page.locator('#gp-title,#gp-plot,#gp-mode,#gp-confirm,'+a('Download')).count(),0)
  }
  const save=async(v,key)=>{
    const prepare=v.can_prepare,url=api+(prepare?'prepare':'download')
    await press('#gp-confirm','Space')
    const [d]=await Promise.all([page.waitForEvent('download'),press(a('Download'))])
    assert.equal(d.suggestedFilename(),prepare?'MolWeave-G09-frequency.gjf':'MolWeave-G09-pair.zip')
    const out=path.join(work,type+'-gpair-'+key+(prepare?'.gjf':'.zip'))
    await d.saveAs(out)
    const body=latest(url)
    assert.deepEqual(body,{...latest(view),preview_id:v.preview_id,opt_sha256:v.opt.source_sha256,
      ...prepare?{}:{freq_sha256:v.freq.source_sha256},confirm_coordinates:true})
    assert.ok(await page.isDisabled(a('Download')))
    assert.ok(!await page.isChecked('#gp-confirm'))
    inspect(python,env,out,v)
    return body
  }
  if(reopen) {
    const r=await fetch(base+api+'download',{method:'POST',headers:{'Content-Type':'application/json',
      'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(reopen)})
    assert.equal(r.status,409)
    await revealFileTool(page,a('Open'))
    await press(a('Open'))
    await save(await read('Rotated'),'restarted')
    console.log('PASS service restart rejects old pair, accepts new preview and explicit download')
    return
  }
  const start=writes.length,downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  await page.fill('#direction','保留未保存的教学草稿')
  await click('#find-tools')
  await page.fill('#finder-search','G09 Opt Freq')
  await click('#finder-results [data-tool="gaussian-pair"]')
  await page.waitForSelector(a('Open')+':focus')
  await page.keyboard.press('Enter')
  await page.waitForSelector(a('Pick')+'[data-kind=opt]:focus')
  await el('#gp-opt').dispatchEvent('cancel',{bubbles:true,cancelable:false})
  assert.equal(writes.length,start)
  await shot('gpair-start')
  const rotated=await read('Rotated')
  assert.deepEqual(latest(view),{example:'rotated'})
  assert.ok(rotated.synthetic&&rotated.status==='matched'&&!rotated.can_prepare)
  assert.ok(rotated.geometry.raw_rmsd_a>.1&&rotated.geometry.rmsd_a<1e-6)
  assert.match(await page.innerText('#gp-reading'),/虚频.*低频.*-80\.0000/)
  assert.match(await page.innerText('#gp-result'),/合成示例/)
  await shot('gpair-matched')
  const aligned=await page.innerHTML('#gp-plot')
  await page.selectOption('#gp-orientation','raw')
  assert.notEqual(await page.innerHTML('#gp-plot'),aligned)
  await page.selectOption('#gp-plane','YZ')
  await page.selectOption('#gp-atom','2')
  assert.match(await page.innerText('#gp-vector'),/H2.*原取向/)
  await press('#gp-modes summary')
  await press(a('Mode')+'[data-index="3"]')
  assert.equal(await page.inputValue('#gp-mode'),'3')
  assert.match(await page.innerText('#gp-reading'),/3653\.0000.*IR 0 /)
  assert.ok(await el('#gp-mode:focus').count())
  await press('#gp-overlay summary')
  await press(a('Atom')+'[data-index="1"]')
  assert.equal(await page.inputValue('#gp-atom'),'1')
  await press('#gp-evidence summary')
  assert.match(await page.innerText('#gp-evidence'),/六位小数/)
  const ticket=await save(rotated,'sample')
  await press(a('Back'))
  const wrong=await read('Different')
  assert.equal(wrong.status,'mismatch')
  assert.equal(wrong.vibrations,null)
  assert.match(await page.innerText('#gp-result'),/未通过/)
  assert.equal(await el('#gp-mode').count(),0)
  await shot('gpair-mismatch')
  await press(a('Back'))
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await shot('gpair-start-320')
  await read('Rotated')
  await el('#gp-overlay').evaluate(n=>n.scrollIntoView({block:'center'}))
  await shot('gpair-320')
  await press('#gp-modes summary')
  await el('#gp-modes').evaluate(n=>n.scrollIntoView({block:'center'}))
  await shot('gpair-mode-320')
  await page.check('#gp-confirm')
  await press(a('Back'))
  assert.ok(!await el('#gp-confirm').count())
  console.log('PASS finder, keyboard, rotated and wrong structures, linked atom and vibration tables, dark 320 px and synthetic ZIP')

  const [chooser]=await Promise.all([page.waitForEvent('filechooser'),press(a('Pick')+'[data-kind=freq]')])
  assert.ok(!chooser.isMultiple())
  await chooser.setFiles(file(freq,'OUT'))
  assert.equal(await page.innerText('#gp-freq-name'),'private-name.OUT')
  assert.ok(await page.isDisabled(a('View')))
  await set('opt',opt,'txt')
  await fail(/4 MiB/)
  const [optChooser]=await Promise.all([page.waitForEvent('filechooser'),click(a('Pick')+'[data-kind=opt]')])
  await optChooser.setFiles(file(opt))
  await shot('gpair-files-320')
  await click(a('Remove')+'[data-kind=freq]')
  const single=await read()
  assert.equal(single.opt.source_sha256,sha(opt))
  assert.equal(single.status,'opt_only')
  assert.ok(single.can_prepare)
  assert.deepEqual(latest(view),{opt_base64:Buffer.from(opt).toString('base64')})
  await el('#gp-confirm').evaluate(n=>n.scrollIntoView({block:'center'}))
  await shot('gpair-input-320')
  await save(single,'input')
  await press(a('Back'))
  await set('freq',opt,'out')
  await post(a('View'),view,422)
  await fail(/Freq/)
  await set('freq',freq,'out')
  const paired=await read()
  assert.equal(paired.status,'matched')
  assert.equal(paired.freq.source_sha256,sha(freq))
  assert.equal(paired.vibrations.mode_count,1)
  assert.match(await page.innerText('#gp-result'),/近共线/)
  await save(paired,'files')
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  await press(a('Back'))
  await set('freq',freq.replaceAll('0.395000','0.420000'),'out')
  const earlier=await read()
  assert.equal(earlier.status,'mismatch')
  assert.ok(earlier.warnings.some(x=>x.includes('第 1 步')))
  assert.match(await page.innerText('#gp-result'),/较早步/)
  await press(a('Back'))
  await set('opt',exhausted)
  const unfinished=await read()
  assert.equal(unfinished.opt.status,'exhausted')
  assert.equal(unfinished.status,'mismatch')
  await press(a('Back'))
  await click(a('Remove')+'[data-kind=freq]')
  assert.ok(!(await read()).can_prepare)
  await press(a('Back'))
  await set('opt',opt.replace('H2_FORMAT_ONLY','MOLWEAVE SYNTHETIC EXAMPLE'))
  assert.ok(!(await read()).can_prepare)
  await press(a('Back'))
  await press(a('Clear'))
  console.log('PASS manually selected H2 CRLF fixtures, permissions, GJF and two-frame XYZ readback, wrong source, earlier step, synthetic marker and exhaustion')

  // Go from each existing reader to the comparison and back using the
  // same File, never the other reader's approval. Restore the outer focus.
  await page.keyboard.press('Escape')
  await page.waitForSelector(a('Open')+':focus')
  await press(act('g09OptOpen'))
  await page.setInputFiles('#gopt-file',file(opt))
  await page.waitForSelector('#gopt-step')
  await press('#gopt-track','Home')
  await page.check('#gopt-confirm')
  await press('#gopt-content '+act('g09OptPair'))
  assert.equal(await page.innerText('#gp-opt-name'),'private-name.log')
  assert.ok(!await el('#gopt-confirm').count())
  await set('freq',freq,'out')
  const handoff=await read()
  assert.equal(handoff.opt.step_count,2)
  assert.equal(handoff.opt.source_sha256,sha(opt))
  await page.check('#gp-confirm')
  await press(a('ReadFreq'))
  await page.waitForSelector('#gm-mode')
  assert.equal(await page.inputValue('#gm-mode'),'1')
  assert.deepEqual(latest('/api/gaussian/vibrations/view'),{content_base64:Buffer.from(freq).toString('base64')})
  await click('#ic-open')
  await page.waitForSelector('#ic-panel')
  assert.ok(await el('#gm-content '+act('g09ModesPair')).isHidden())
  await click('#ic-open')
  await press('#gm-content '+act('g09ModesPair'))
  assert.equal(await page.innerText('#gp-freq-name'),'private-name.out')
  assert.ok(await page.isDisabled(a('View')))
  await set('opt',opt)
  await read()
  await press(a('ReadOpt'))
  await page.waitForSelector('#gopt-step')
  assert.equal(await page.inputValue('#gopt-step'),'2')
  assert.ok(!await page.isChecked('#gopt-confirm'))
  await page.keyboard.press('Escape')
  await page.waitForSelector(act('g09OptOpen')+':focus')
  await press(act('g09ModesOpen'))
  await press(act('g09ModesExample'))
  await page.waitForSelector('#gm-mode')
  await press('#gm-content '+act('g09ModesPair'))
  assert.ok(await el('#gp-exercises').isVisible())
  assert.ok(await page.isDisabled(a('View')))
  console.log('PASS reader handoff preserves original files, not example or approval, protects IR comparison and returns focus')

  const hold=async(url,data)=>{
    let resume,done
    const gate=new Promise(ok=>{resume=ok})
    const sent=page.waitForRequest(base+url)
    const finished=new Promise(ok=>{done=ok})
    await page.route(base+url,async r=>{
      await gate
      try {await r.fulfill(data)} catch { /* request aborted by controller */ } finally {done()}
    },{times:1})
    return {sent,release:async()=>{resume();await finished}}
  }
  await page.route(base+view,r=>r.fulfill({status:200,json:{...rotated,geometry:null}}),{times:1})
  await press(a('Rotated'))
  await fail(/一致/)
  const late=await hold(view,{status:200,json:rotated})
  await press(a('Rotated'))
  await late.sent
  await press(a('Stop'))
  await read('Different')
  await late.release()
  assert.match(await page.innerText('#gp-title'),/未通过/)
  await press(a('Back'))

  await set('opt',opt)
  await read()
  await page.route(base+api+'prepare',r=>r.fulfill({status:200,headers:{'content-type':'application/octet-stream',
    'content-disposition':'attachment; filename="MolWeave-G09-frequency.gjf"'},body:'#P Freq HF/STO-3G\n\nbogus\n\n'}),{times:1})
  await page.check('#gp-confirm')
  await press(a('Download'))
  await fail(/一致/)
  await set('freq',freq)
  await read()
  await page.evaluate(()=>{
    const read=File.prototype.arrayBuffer
    File.prototype.arrayBuffer=async function(){
      File.prototype.arrayBuffer=read
      const bytes=await read.call(this)
      new Uint8Array(bytes)[0]^=1
      return bytes
    }
  })
  const changed=writes.length
  await page.check('#gp-confirm')
  await press(a('Download'))
  await fail(/已改变/)
  assert.equal(writes.length,changed)
  assert.ok(await page.isDisabled(a('View')))
  await press(a('Clear'))

  const fake={status:200,headers:{'content-type':'application/zip',
    'content-disposition':'attachment; filename="MolWeave-G09-pair.zip"'},body:Buffer.from([80,75,3,4])}
  await read('Rotated')
  for(const id of ['Cancel','Back']) {
    const held=await hold(api+'download',fake)
    await page.check('#gp-confirm')
    await press(a('Download'))
    await held.sent
    await press('#gp-result '+a(id))
    await held.release()
    if(id==='Cancel') {
      assert.ok(await page.isDisabled(a('Download')))
      assert.ok(!await page.isChecked('#gp-confirm'))
    }
  }
  await read('Rotated')
  await page.check('#gp-confirm')
  const before=writes.length
  await page.evaluate(()=>{window.gpClock=Date.now;Date.now=()=>window.gpClock()+610000})
  await press(a('Download'))
  await fail(/已过期/)
  await page.evaluate(()=>{Date.now=window.gpClock;delete window.gpClock})
  assert.equal(writes.length,before)
  await read('Rotated')
  await page.check('#gp-confirm')
  const other=await page.context().newPage()
  try {
    await other.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort())
    await other.goto(base)
    await revealFileTool(other,a('Open'))
    await other.click(a('Open'))
    await other.click(a('Different'))
    await other.waitForSelector('#gp-title')
    assert.match(await other.innerText('#gp-title'),/未通过/)
  } finally {await other.close()}
  const [conflict]=await Promise.all([page.waitForResponse(base+api+'download'),press(a('Download'))])
  assert.equal(conflict.status(),409)
  await fail(/失效/)
  await read('Rotated')
  await page.keyboard.press('Escape')
  assert.equal(await page.inputValue('#direction'),'保留未保存的教学草稿')
  assert.ok(writes.slice(start).every(r=>/^\/api\/gaussian\/(pair|vibrations|optimization)\//.test(r.path)))
  assert.deepEqual(downloads,['MolWeave-G09-pair.zip','MolWeave-G09-frequency.gjf','MolWeave-G09-pair.zip'])
  console.log('PASS cancellation, damaged pair and GJF, file mutation, simulated expiry, delayed response, two-tab conflict and recovery')

  await click(act('new'))
  await click(act('confirm'))
  const project=await plan('水分子','hf-sto3g')
  const saved=()=>page.request.get(base+'/api/projects/'+project.id).then(r=>r.json())
  const original=await saved()
  await go(2)
  await wait()
  await page.selectOption('#log-engine','cp2k')
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  const replay=await save(await read('Rotated'),'project')
  assert.notEqual(replay.preview_id,ticket.preview_id)
  await page.keyboard.press('Escape')
  assert.equal(await page.inputValue('#log-engine'),'cp2k')
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  const stopped=await hold(view,{status:200,json:rotated})
  await press(a('Rotated'))
  await stopped.sent
  await page.keyboard.press('Escape')
  await go(0)
  await stopped.release()
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  assert.equal(await page.locator('#gp-title').count(),0)
  await page.keyboard.press('Escape')
  assert.deepEqual(await saved(),original)
  console.log('PASS log-import shortcut, project and selection unchanged, stale view ignored after closing and navigation')
  return replay
}
