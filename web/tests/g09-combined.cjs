// Only the built-in, handwritten water-shaped exercise. No external log or engine.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const zip='MolWeave-G09-combined.zip'
const view='/api/gaussian/combined/view',download='/api/gaussian/combined/download'
const action=k=>'[data-gc="'+k+'"]'
const file=buffer=>({name:'PRIVATE_GC_TEST.OUT',mimeType:'text/plain',buffer})

function inspect(python,env,out,v,n) {
  execFileSync(python,['-B','-c',`import csv, io, json, math, sys, zipfile
from hashlib import sha256
from xml.etree import ElementTree as ET
v, n = json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    assert {"LICENSE","NOTICE","README.txt","manifest.json","SHA256SUMS"} <= set(z.namelist())
    for line in z.read("SHA256SUMS").decode().splitlines():
        digest, name = line.split("  ",1)
        assert sha256(z.read(name)).hexdigest() == digest
    for name in z.namelist():
        assert not name.endswith((".log",".out",".gjf",".tcl",".sh"))
        assert not any(x in z.read(name) for x in (b"PRIVATE_GC_TEST", b"Entering Gaussian System",
            b"Standard orientation:", b"PRIVATE_CHECKPOINT", v["preview_id"].encode()))
    doc = json.loads(z.read("combined.json"))
    assert doc["mode_index"] == n and doc["frames"] == 24 and doc["synthetic"]
    for key in ("source_sha256","version","checks","thermo","link_line"):
        assert doc[key] == v[key]
    for key in ("opt","freq"):
        assert doc[key] == {k:x for k,x in v[key].items() if k not in ("preview_id","expires_in")}
    for filename in ("optimization.svg","spectrum.svg"):
        assert ET.fromstring(z.read(filename)).tag.endswith("svg")
    def table(name):
        return list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8-sig"))))
    steps, modes = v["opt"]["steps"], v["freq"]["modes"]
    for row,s in zip(table("steps.csv"),steps,strict=True):
        assert int(row["step"]) == s["index"] and float(row["energy_eh"]) == s["energy_eh"]
    for row,m in zip(table("modes.csv"),modes,strict=True):
        assert int(row["frequency_line"]) == m["line"] and int(row["mode"]) == m["index"]
        assert float(row["frequency_cm1"]) == m["frequency_cm1"] and float(row["ir_km_mol"]) == m["ir_km_mol"]
    for row in table("displacements.csv"):
        m, j = modes[int(row["mode"])-1], int(row["atom"])-1
        assert int(row["displacement_line"]) == m["first_atom_line"] + j
        assert [float(row[a]) for a in ("dx","dy","dz")] == m["displacements"][j]
    assert z.read("optimization.xyz").decode() == "".join(s["xyz"] for s in steps)
    assert z.read("standard.xyz").decode() == v["freq"]["xyz"]
    atoms = [s.split() for s in v["freq"]["xyz"].splitlines()[2:]]
    frames = z.read("mode.xyz").decode().splitlines()
    disps = modes[n-1]["displacements"]
    assert len(frames) == 24*(2+len(atoms))
    for k in range(24):
        scale = 0.35*math.sin(math.tau*k/24)/max(math.hypot(*d) for d in disps)
        first = k*(2+len(atoms))
        assert int(frames[first]) == len(atoms)
        for j,atom in enumerate(atoms):
            pos = frames[first+2+j].split()
            assert pos[0] == atom[0]
            for orig,shown,d in zip(atom[1:],pos[1:],disps[j],strict=True):
                assert abs(float(orig)+scale*d-float(shown)) < 1e-8
`,out],{env,input:JSON.stringify([v,n])})
}

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work,reopen})=>{
  const open=act('g09CombinedOpen')
  const press=(selector,key='Enter')=>el(selector).press(key)
  const example=execFileSync(python,['-B','-c',
    'from molweave.g09_combined import _EXAMPLES;import sys;sys.stdout.buffer.write(_EXAMPLES["matched"])'],
    {env,cwd:path.resolve(__dirname,'../..')}).toString('ascii')
  const bytes=Buffer.from(example.replace('file: teaching','file: PRIVATE_CHECKPOINT').replace(/\r?\n/g,'\r\n'))
  assert.ok(bytes.includes('PRIVATE_CHECKPOINT'))
  const hash=createHash('sha256').update(bytes).digest('hex')
  const ready=async()=>{
    await page.waitForSelector('#gopt-step,#gc-status.ir-risk')
    assert.ok(await el('#gopt-step').isVisible(),await page.innerText('#gc-status'))
    assert.ok(!await page.isChecked('#gc-confirm')&&await page.isDisabled(action('save')))
    assert.equal(await page.inputValue('#gopt-step'),'3')
    assert.match(await page.innerText('#gc-report'),/合成示例/)
    assert.doesNotMatch(await el('#gc-root').textContent(),/PRIVATE_|Entering Gaussian System/)
  }
  const fail=async pattern=>{
    await page.waitForSelector('#gc-status.ir-risk')
    assert.match(await page.innerText('#gc-status'),pattern)
    assert.ok(await el('#gc-start').isVisible())
    assert.equal(await page.locator('#gc-confirm,#gopt-content,#gm-content').count(),0)
  }
  const lesson=async()=>{
    const v=await post(action('matched'),view)
    await ready()
    assert.deepEqual(latest(view),{example:'matched'})
    assert.ok(v.synthetic&&v.example&&v.opt.step_count===3&&v.freq.mode_count===3)
    return v
  }
  const picked=async()=>{
    const [chooser]=await Promise.all([page.waitForEvent('filechooser'),press(action('choose'))])
    assert.ok(!chooser.isMultiple())
    const [response]=await Promise.all([page.waitForResponse(base+view),chooser.setFiles(file(bytes))])
    const v=await response.json()
    assert.equal(response.status(),200,v.error)
    await ready()
    assert.ok(!v.example&&v.synthetic&&v.source_sha256===hash)
    assert.deepEqual(latest(view),{content_base64:bytes.toString('base64')})
    return v
  }
  const save=async(v,name)=>{
    const mode_index=Number(await page.inputValue('#gm-mode'))
    await press('#gc-confirm','Space')
    const [d]=await Promise.all([page.waitForEvent('download'),press(action('save'))])
    assert.equal(d.suggestedFilename(),zip)
    const out=path.join(work,type+'-gc-'+name+'.zip')
    await d.saveAs(out)
    const body=latest(download)
    assert.deepEqual(body,{...latest(view),source_sha256:v.source_sha256,preview_id:v.preview_id,mode_index,confirm_coordinates:true})
    assert.ok(!await page.isChecked('#gc-confirm')&&await page.isDisabled(action('save')))
    inspect(python,env,out,v,mode_index)
  }
  if(reopen) {
    const r=await fetch(base+download,{method:'POST',headers:{'Content-Type':'application/json',
      'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(reopen)})
    assert.equal(r.status,409)
    await revealFileTool(page,open)
    await press(open)
    const v=await picked()
    await press(action('freq'))
    await save(v,'restarted')
    console.log('PASS old combined ticket refused after restart, same synthetic file reselected and ZIP verified')
    return
  }
  const start=writes.length,downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  const draft='连算练习 · 保留未保存的草稿'
  await page.fill('#direction',draft)
  await click('#find-tools')
  for(const query of ['Link1','连算','一个日志','Opt Freq']) {
    await page.fill('#finder-search',query)
    await page.waitForSelector('#finder-results [data-tool="gaussian-combined"]')
  }
  await click('#finder-results [data-tool="gaussian-combined"]')
  await page.waitForSelector(open+':focus')
  await page.keyboard.press('Enter')
  await page.waitForSelector(action('choose')+':focus')
  await el('#gc-file').dispatchEvent('cancel',{bubbles:true,cancelable:false})
  assert.equal(writes.length,start)
  await shot('gc-start')
  const v=await lesson(),s=v.opt.steps.at(-1)
  await shot('gc-opt')
  await press('#gopt-track','Home')
  assert.equal(await page.inputValue('#gopt-step'),'1')
  assert.match(await page.innerText('#gopt-selection'),/中间结构/)
  await press('#gopt-track','ArrowRight')
  assert.equal(await page.inputValue('#gopt-step'),'2')
  await press('#gopt-track','End')
  assert.match(await page.innerText('#gopt-lines'),new RegExp('能量 '+s.scf_line))
  await page.selectOption('#gopt-atom','3')
  assert.ok((await page.innerText('#gopt-coords')).includes('第 '+s.last_atom_line+' 行'))
  await press('#gc-proof summary')
  const proof=await page.innerText('#gc-proof')
  for(const value of [v.source_sha256,'Link1 '+v.link_line,s.energy_printed,'第 '+v.freq.scf_line+' 行',
    '正常结束 '+v.opt.end_line,'正常结束 '+v.freq.end_line,String(v.thermo.temperature_k)]) assert.ok(proof.includes(value),value)
  await shot('gc-proof')
  await press('#gc-proof summary')
  await press(act('g09CombinedFreq'))
  await page.waitForSelector(action('freq')+':focus')
  assert.equal(await page.locator('#gopt-root,#gm-pack,#ic-open').count(),0)
  assert.equal(await page.inputValue('#gm-atom'),'3')
  assert.match(await page.innerText('#gm-follow'),/保留此原子/)
  assert.match(await page.innerText('#gm-unit'),/km\/mol/)
  await press('#gm-track','End')
  assert.equal(await page.inputValue('#gm-mode'),'1')
  await press('#gm-track','ArrowLeft')
  assert.equal(await page.inputValue('#gm-mode'),'2')
  await page.selectOption('#gm-atom','3')
  assert.ok((await page.innerText('#gm-line')).includes(String(v.freq.modes[1].last_atom_line)))
  const components=await page.locator('#gm-components span').allTextContents()
  assert.deepEqual(components.map(t=>Number(t.slice(1))),v.freq.modes[1].displacements[2])
  await press('#gm-frame','ArrowRight')
  assert.equal(await page.inputValue('#gm-frame'),'1')
  await shot('gc-freq')
  await press(action('review'))
  assert.ok(await el('#gc-confirm:focus').count())
  await page.check('#gc-confirm')
  await press(act('g09ModesNext'))
  assert.equal(await page.inputValue('#gm-mode'),'3')
  assert.ok(!await page.isChecked('#gc-confirm')&&await page.isDisabled(action('save')))
  await page.check('#gc-confirm')
  await page.selectOption('#gm-atom','2')
  await press(action('opt'))
  assert.ok(!await page.isChecked('#gc-confirm')&&await el('#gc-export').isHidden())
  assert.equal(await page.inputValue('#gopt-step'),'3')
  assert.equal(await page.inputValue('#gopt-atom'),'2')
  await press(action('freq'))
  assert.equal(await page.inputValue('#gm-atom'),'2')
  assert.equal(await page.inputValue('#gm-mode'),'3')
  await press(act('g09ModesLeader'))
  assert.match(await page.innerText('#gm-follow'),/跟随/)
  assert.equal(writes.length,start+1)
  await save(v,'lesson')
  console.log('PASS finder, whole-file preview, Opt step, retained atom across stages, Freq slider and atom lines, mode revocation and ZIP replay')

  await press(action('reset'))
  await post(action('conflict'),view,422)
  await fail(/结构|构型/)
  await shot('gc-conflict')
  await page.setInputFiles('#gc-file',file(bytes.subarray(0,bytes.length-150)))
  await fail(/结束|连算|截断|完整/)
  await page.setInputFiles('#gc-file',file(Buffer.alloc(0)))
  await fail(/4 MiB/)
  const imaginary=Buffer.from(example.replace('80.0000 ','-80.0000 ').replace('0.0041 ','-0.0041 '))
  await page.setInputFiles('#gc-file',file(imaginary))
  await ready()
  await press('#gc-proof summary')
  assert.match(await page.innerText('#gc-proof'),/不推算/)
  assert.doesNotMatch(await page.innerText('#gc-proof'),/含校正的 G 总量/)
  await press(action('freq'))
  assert.match(await page.innerText('#gc-report'),/虚频 1/)
  await page.selectOption('#gm-mode','1')
  assert.match(await page.innerText('#gm-reading'),/虚频/)
  await press(action('reset'))
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await shot('gc-start-320')
  const pickedView=await picked()
  await shot('gc-opt-320')
  assert.equal(await page.inputValue('#gopt-atom'),'1')
  await press(action('freq'))
  await page.selectOption('#gm-mode','1')
  await shot('gc-spectrum-320')
  await press(act('g09ModesPlay'))
  await page.waitForFunction(()=>+document.querySelector('#gm-frame').value>0)
  await press(act('g09ModesPlay'))
  await click('#gm-structure [data-act=expand]')
  await page.waitForSelector('#gm-structure .scene.expanded')
  await page.keyboard.press('Escape')
  await page.waitForSelector('#gm-structure .scene:not(.expanded)')
  await page.waitForSelector('#gm-structure [data-act=expand]:focus')
  await page.selectOption('#gm-atom','2')
  await shot('gc-motion-320')
  await click(action('review'))
  await shot('gc-export-320')
  await save(pickedView,'picker')
  await page.keyboard.press('Escape')
  await page.waitForSelector(open+':focus')
  assert.equal(await page.inputValue('#direction'),draft)
  assert.deepEqual(downloads,[zip,zip])
  assert.ok(writes.slice(start).every(r=>[view,download].includes(r.path)))
  console.log('PASS synthetic conflict, truncated file, imaginary mode and no thermal values, uppercase CRLF byte SHA, 320px dark, playback, Escape and coordinate consent')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})

  // Ensure a native combined file cannot be treated as a standalone task.
  for(const [name,field,url] of [
    ['g09OptOpen','gopt','optimization'],['g09ModesOpen','gm','vibrations'],['g09ThermoOpen','gt','thermo']
  ]) {
    await press(act(name))
    const [r]=await Promise.all([page.waitForResponse(base+'/api/gaussian/'+url+'/view'),
      page.setInputFiles('#'+field+'-file',file(bytes))])
    assert.equal(r.status(),422)
    await page.waitForSelector('#'+field+'-status.ir-risk')
    await page.keyboard.press('Escape')
    await page.waitForSelector(act(name)+':focus')
  }
  await press(act('g09PairOpen'))
  await page.setInputFiles('#gp-opt',file(bytes))
  await post(act('g09PairView'),'/api/gaussian/pair/view',422)
  await page.waitForSelector('#gp-status.ir-risk')
  assert.equal(await el('#gp-confirm').count(),0)
  await page.keyboard.press('Escape')
  await page.waitForSelector(act('g09PairOpen')+':focus')

  await revealFileTool(page,open)
  await press(open)
  await page.route(base+view,r=>r.fulfill({status:409,json:{error:'busy'}}),{times:1})
  await press(action('matched'))
  await fail(/正忙/)
  const held=async(url,data)=>{
    let resume,done
    const gate=new Promise(ok=>{resume=ok}),finished=new Promise(ok=>{done=ok})
    const sent=page.waitForRequest(base+url)
    await page.route(base+url,async r=>{
      await gate
      try {await r.fulfill(data)} catch { /* browser already aborted */ } finally {done()}
    },{times:1})
    return {sent,release:async()=>{resume();await finished}}
  }
  await page.route(base+view,r=>r.fulfill({status:200,json:{...v,freq:{...v.freq,source_sha256:'9'.repeat(64)}}}),{times:1})
  await press(action('matched'))
  await fail(/核对/)
  const late=await held(view,{status:200,json:v})
  await press(action('matched'))
  await late.sent
  await press(action('stop'))
  await picked()
  await late.release()
  assert.ok((await el('#gc-proof').textContent()).includes(hash))
  await press(action('freq'))
  await page.evaluate(()=>{
    const read=File.prototype.arrayBuffer
    File.prototype.arrayBuffer=async function() {
      File.prototype.arrayBuffer=read
      const result=await read.call(this)
      new Uint8Array(result)[0]^=1
      return result
    }
  })
  const before=writes.length
  await page.check('#gc-confirm')
  await press(action('save'))
  await fail(/改变/)
  assert.equal(writes.length,before)

  await lesson()
  await press(action('freq'))
  const fake={status:200,headers:{'content-type':'application/zip',
    'content-disposition':'attachment; filename="'+zip+'"'},body:Buffer.from([80,75,3,4])}
  for(const change of ['abort','mode','reset']) {
    const inFlight=await held(download,fake)
    await page.check('#gc-confirm')
    await press(action('save'))
    await inFlight.sent
    if(change==='mode') await page.selectOption('#gm-mode',await page.inputValue('#gm-mode')==='1'?'2':'1')
    else await press(action(change))
    await inFlight.release()
    if(change!=='reset') assert.ok(!await page.isChecked('#gc-confirm')&&await page.isDisabled(action('save')))
  }
  await lesson()
  await press(action('freq'))
  await page.route(base+download,r=>r.fulfill({...fake,body:Buffer.from('fault')}),{times:1})
  await page.check('#gc-confirm')
  await press(action('save'))
  await fail(/下载包/)
  await lesson()
  await press(action('freq'))
  await page.check('#gc-confirm')
  await page.evaluate(()=>{window.realNow=Date.now;Date.now=()=>window.realNow()+610000})
  await press(action('save'))
  await fail(/失效/)
  await page.evaluate(()=>{Date.now=window.realNow;delete window.realNow})
  await lesson()
  await press(action('freq'))
  await page.check('#gc-confirm')
  const other=await page.context().newPage()
  try {
    await other.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort())
    await other.goto(base)
    await revealFileTool(other,open)
    await other.click(open)
    await other.click(action('matched'))
    await other.waitForSelector('#gopt-step')
  } finally {await other.close()}
  const [stale]=await Promise.all([page.waitForResponse(base+download),press(action('save'))])
  assert.equal(stale.status(),409)
  await fail(/失效/)
  await page.keyboard.press('Escape')
  await page.waitForSelector(open+':focus')
  assert.equal(await page.inputValue('#direction'),draft)
  assert.deepEqual(downloads,[zip,zip])
  console.log('PASS old readers reject combined file, stale tab, delayed requests, cancellation, altered bytes, invalid ZIP and local expiry')

  await click(act('new'))
  await click(act('confirm'))
  const project=await plan('水分子','hf-sto3g')
  const snapshot=()=>page.request.get(base+'/api/projects/'+project.id).then(r=>r.json())
  const original=await snapshot()
  await go(2)
  await wait()
  await page.selectOption('#log-engine','cp2k')
  await revealFileTool(page,open)
  await press(open)
  const preview=await picked()
  await press(action('freq'))
  const replay={...latest(view),preview_id:preview.preview_id,source_sha256:preview.source_sha256,
    mode_index:Number(await page.inputValue('#gm-mode')),confirm_coordinates:true}
  await page.keyboard.press('Escape')
  await page.waitForSelector(open+':focus')
  assert.equal(await page.inputValue('#log-engine'),'cp2k')
  assert.deepEqual(await snapshot(),original)
  return replay
}
