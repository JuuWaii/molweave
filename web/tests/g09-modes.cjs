// Offline, standalone G09 reader. Invented numbers and tiny format fixtures
// only. No external logs or Gaussian installation required.
const assert=require('node:assert/strict')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const route='/api/gaussian/vibrations/'

// Linear, one vibration, no Raman columns, no IR intensity. The negative
// case is a parser and sign test only, not a computed Hessian or a claim
// about this geometry. Check CRLF preservation and inert title handling.
function fixture(f=4200) {
  const k=1.66053906660e-29*(2*Math.PI*29979245800)**2*Math.abs(f)*f*1.00783
  return `Entering Gaussian System, Link 0=g09
 Gaussian 09: G09RevC.01
 ------------------------
 #p RHF/STO-3G Freq=NoRaman
 ------------------------
 SYNTHETIC_H2_FORMAT_TEST <img src=x onerror="window.__gm=1"> PRIVATE_TEST_LABEL
 Charge = 0 Multiplicity = 1
 Standard orientation:
 ------------------------
 Center Atomic Atomic Coordinates (Angstroms)
 Number Number Type X Y Z
 ------------------------
 1 1 0  0.000000  0.000000 -0.370000
 2 1 0  0.000000  0.000000  0.370000
 ------------------------
 Standard basis: STO-3G (5D, 7F)
 SCF Done: E(RHF) = -1.00000 A.U. after 2 cycles
 Harmonic frequencies (cm**-1), IR intensities (KM/Mole), Raman scattering
 activities (A**4/AMU), depolarization ratios for plane and unpolarized
 incident light, reduced masses (AMU), force constants (mDyne/A),
 and normal coordinates:
                    1
                   SG
 Frequencies --    ${f.toFixed(4)}
 Red. masses --    1.0078
 Frc consts  --    ${k.toFixed(4)}
 IR Inten    --    0.0000
 Atom AN X Y Z
 1 1  0.00 0.00 -0.71
 2 1  0.00 0.00  0.71
 - Thermochemistry -
 Atom 1 has atomic number 1 and mass 1.00783
 Atom 2 has atomic number 1 and mass 1.00783
 Molecular mass: 2.01566 amu.
 Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.
`.replaceAll('\n','\r\n')
}

function inspect(python,env,file,view,index) {
  execFileSync(python,['-B','-c',`import csv, json, math, sys, zipfile
from xml.etree import ElementTree as ET
from hashlib import sha256
v, idx=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    for row in z.read("SHA256SUMS").decode().splitlines():
        h,key=row.split("  ",1)
        assert sha256(z.read(key)).hexdigest()==h
    for key in z.namelist():
        assert not any(x in z.read(key) for x in [b"PRIVATE_TEST_LABEL",b"Entering Gaussian System",v["preview_id"].encode(),b"private-name"])
    d=json.loads(z.read("vibrations.json"))
    assert d["source_sha256"]==v["source_sha256"] and d["example"]==v["example"]
    assert d["modes"]==v["modes"] and "preview_id" not in d
    assert d["frames"]==24 and d["max_displacement_angstrom"]==.35 and d["mode_index"]==idx
    assert json.loads(z.read("manifest.json"))["mode_index"]==idx
    ET.fromstring(z.read("spectrum.svg"))
    assert z.read("README.txt") and z.read("standard.xyz").decode()==v["xyz"]
    def rows(name):
        return list(csv.DictReader(z.read(name+".csv").decode("utf-8-sig").splitlines()))
    assert len(rows("modes"))==v["mode_count"]
    assert len(rows("displacements"))==v["atom_count"]*v["mode_count"]
    for row, mode in zip(rows("modes"),v["modes"]):
        for k in ("frequency_cm1","ir_km_mol","raman_a4_amu"):
            assert mode[k]==(float(row[k]) if row[k] else None)
    lines=z.read("mode.xyz").decode().splitlines()
    atoms=[row.split() for row in v["xyz"].splitlines()[2:]]
    width=2+len(atoms)
    assert len(lines)==24*width
    vectors=v["modes"][idx-1]["displacements"]
    peak=max(math.hypot(*d) for d in vectors)
    for k in range(24):
        assert int(lines[k*width])==len(atoms)
        for i,row in enumerate(atoms):
            point=lines[k*width+2+i].split()
            assert point[0]==row[0]
            for p,q,r in zip(point[1:],row[1:],vectors[i]):
                assert abs(float(p)-float(q)-.35*math.sin(math.tau*k/24)*r/peak)<6e-10
`,file],{env,input:JSON.stringify([view,index])})
}

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work})=>{
  const a=k=>act('g09Modes'+k),press=(s,key='Enter')=>el(s).press(key)
  const count=s=>page.locator(s).count()
  const view=route+'view',download=route+'download'
  const snap=async(s,name)=>{
    await el(s).evaluate(n=>n.scrollIntoView({block:'center'}))
    await shot('gm-'+name)
  }
  const loaded=async()=>{
    await page.waitForSelector('#gm-mode,#gm-status.ir-risk')
    assert.equal(await count('#gm-mode'),1,await page.innerText('#gm-status'))
  }
  const error=async()=>{
    await page.waitForSelector('#gm-status.ir-risk')
    assert.equal(await count('#gm-mode,#gm-track,'+a('Download')),0)
    assert.ok(await el(a('Choose')).isVisible())
  }
  const mode=async i=>{
    assert.equal(await page.inputValue('#gm-mode'),String(i))
    assert.equal(await count('tr.gm-current [data-mode="'+i+'"]'),1)
    assert.equal(await count('#gm-track .ir-active[data-gm-index="'+i+'"]'),1)
    assert.match(await page.innerText('#gm-pack'),new RegExp('振型 '+i+' ·'))
  }
  const upload=async(text,status=200)=>{
    const buffer=Buffer.from(text),sha=createHash('sha256').update(buffer).digest('hex')
    const [r]=await Promise.all([page.waitForResponse(base+view),page.setInputFiles('#gm-file',
      {name:'private-name.OUT',mimeType:'text/plain',buffer})])
    const data=await r.json()
    assert.equal(r.status(),status,data.error)
    assert.deepEqual(latest(view),{content_base64:buffer.toString('base64')})
    if(status!==200) return error()
    await loaded()
    assert.equal(data.source_sha256,sha)
    assert.equal(await page.inputValue('#gm-file'),'')
    assert.doesNotMatch(await page.innerText('#gm-content'),/PRIVATE_TEST_LABEL|private-name|SYNTHETIC_H2_FORMAT_TEST/)
    assert.equal(await page.evaluate(()=>window.__gm),undefined)
    assert.equal(data.example,false)
    return data
  }
  const save=async(v,index,name)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(a('Download'))])
    assert.equal(d.suggestedFilename(),'MolWeave-G09-vibrations.zip')
    const file=path.join(work,type+'-gm-'+name+'.zip')
    await d.saveAs(file)
    assert.deepEqual(latest(download),{...latest(view),source_sha256:v.source_sha256,preview_id:v.preview_id,mode_index:index})
    inspect(python,env,file,v,index)
  }
  // Intentionally resolve an intercepted response after switching context.
  const hold=async(path,data)=>{
    let resume,done
    const gate=new Promise(ok=>{resume=ok})
    const sent=page.waitForRequest(base+path)
    const finished=new Promise(ok=>{done=ok})
    await page.route(base+path,async r=>{
      await gate
      try {await r.fulfill(data)} catch { /* the request was aborted */ } finally {done()}
    },{times:1})
    return {sent,release:async()=>{resume();await finished}}
  }
  const start=writes.length
  await page.fill('#direction','合成测试 / 未保存的原草稿')
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  assert.ok(await count(a('Choose')+':focus'))
  await el('#gm-file').dispatchEvent('cancel',{bubbles:true,cancelable:false})
  assert.ok(await el('.gm-modal[open]').isVisible())
  await snap('#gm-start','start')
  assert.equal(writes.length,start)
  const v=await post(a('Example'),view)
  await loaded()
  assert.deepEqual(latest(view),{example:true})
  assert.match(await page.innerText('.gm-source'),/合成示例/)
  assert.equal(v.mode_count,3)
  assert.equal(v.has_raman,true)
  await mode(1)
  await press('#gm-track','ArrowLeft')
  await mode(2)
  await press(a('Detail'))
  assert.equal(await count('#gm-track [data-gm-index]'),2)
  assert.equal(await count('#gm-track:focus'),1)
  await press(a('Reset'))
  await press(a('Near')+'[data-mode="3"]')
  await mode(3)
  assert.equal(await count('#gm-track .ir-muted.ir-active'),1)
  await press(a('Metric')+'[data-key=raman_a4_amu]')
  assert.match(await page.innerText('#gm-unit'),/Å⁴\/u/)
  assert.equal(await count('#gm-track .ir-stick.ir-active'),1)
  for(let i=0;i<7;i++) await press(a('In'))
  assert.equal(await page.innerText('#gm-factor'),'128×')
  await mode(3)
  assert.equal(await count('#gm-track [data-gm-index]'),2)
  await click('#gm-track [data-gm-index="2"]')
  await mode(2)
  await snap('#gm-track','neighbors')
  await press(a('Reset'))
  await press('#gm-track','End')
  await mode(1)
  await press('#gm-track','Home')
  await mode(3)
  await press(a('Prev'))
  await press(a('Play'))
  await page.waitForFunction(()=>document.querySelector('#gm-frame').value!=='0')
  await press(a('Play'))
  await press(a('Center'))
  await press('#gm-frame','ArrowRight')
  assert.equal(await page.inputValue('#gm-frame'),'1')
  assert.match(await page.innerText('#gm-frame-label'),/第 2 帧/)
  await press('#gm-structure canvas','ArrowRight')
  await page.selectOption('#gm-atom','3')
  assert.match(await page.innerText('#gm-line'),new RegExp(String(v.modes[1].last_atom_line)))
  const components=await el('#gm-components').locator('span').allTextContents()
  assert.deepEqual(components,v.modes[1].displacements[2].map((x,j)=>'XYZ'[j]+' '+x.toFixed(2)))
  await snap('#gm-track','plot')
  await save(v,2,'example')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await snap('#gm-track','narrow')
  await snap('#gm-structure','structure')
  await press('#gm-structure '+act('expand'))
  await page.waitForSelector('#gm-structure .scene.expanded')
  await press('#gm-frame','Home')
  await press('#gm-frame','ArrowRight')
  assert.equal(await page.inputValue('#gm-frame'),'1')
  await shot('gm-expanded')
  await page.keyboard.press('Escape')
  assert.equal(await count('#gm-structure .scene.expanded'),0)
  await mode(2)
  await press('.gm-table summary')
  await snap('.gm-table table','modes')
  await press(a('Row')+'[data-mode="3"]')
  await mode(3)
  assert.equal(await page.inputValue('#gm-atom'),'3')
  assert.equal(await el(a('Leader')).getAttribute('aria-pressed'),'false')
  await press(a('Leader'))
  assert.equal(await page.inputValue('#gm-atom'),'2')
  assert.equal(await el(a('Leader')).getAttribute('aria-pressed'),'true')
  await page.locator('.gm-table summary').nth(1).press('Enter')
  await press(a('Atom')+'[data-atom="1"]')
  assert.equal(await page.inputValue('#gm-atom'),'1')
  assert.equal(await count('#gm-rows tr.gm-current [data-atom="1"]'),1)
  await press('.gm-proof summary')
  assert.ok((await page.innerText('.gm-proof')).includes(v.source_sha256))
  await snap('.gm-proof','notes')
  console.log('PASS synthetic example, signed axes, IR/Raman, near modes, zoom, keyboard, 24 frames, atom selection, dark 320px, ZIP contents and hashes')

  const pending=await hold(download,{status:409,json:{error:'stale synthetic download'}})
  await press(a('Download'))
  await pending.sent
  await press(a('Prev'))
  await pending.release()
  await mode(2)
  await press(a('Clear'))
  await snap('#gm-start','narrow-start')
  const beforeInvalid=writes.length
  await page.setInputFiles('#gm-file',{name:'test.txt',mimeType:'text/plain',buffer:Buffer.from('invalid')})
  await error()
  assert.equal(writes.length,beforeInvalid)
  await upload(fixture().split('Normal termination')[0],422)
  await upload(fixture().replace('Freq=NoRaman','Freq=HPModes'),422)
  const negative=await upload(fixture(-40))
  assert.equal(negative.negative_count,1)
  assert.equal(negative.low_count,1)
  assert.equal(await count('#gm-track .gm-diagnostic'),1)
  assert.equal(await count('#gm-track .ir-stick'),0)
  assert.match(await page.innerText('#gm-reading'),/虚频/)
  assert.match(await page.innerText('#gm-reading'),/低频/)
  await snap('#gm-track','negative')
  await press(a('Clear'))
  const zero=await upload(fixture())
  assert.equal(zero.linear,true)
  assert.equal(await count(a('Metric')),1)
  assert.match(await page.innerText('#gm-caution'),/未提供 Raman/)
  assert.equal(await count('#gm-track .ir-muted'),1)
  assert.equal(await count('#gm-track .ir-stick'),0)
  assert.match(await page.innerText('#gm-track'),/均为 0/)
  await save(zero,1,'file')
  const mismatch=await page.request.post(base+download,{data:{...latest(download),source_sha256:'0'.repeat(64)},
    headers:{Origin:base,'X-MolWeave-Token':boot.token}})
  assert.equal(mismatch.status(),409)
  await page.evaluate(()=>{window.gmClock=Date.now;Date.now=()=>window.gmClock()+601000})
  const before=writes.length
  await press(a('Download'))
  await error()
  await page.evaluate(()=>{Date.now=window.gmClock;delete window.gmClock})
  assert.match(await page.innerText('#gm-status'),/过期/)
  assert.equal(writes.length,before)
  await page.route(base+view,r=>r.fulfill({status:200,json:{...v,mode_count:20}}),{times:1})
  await press(a('Example'))
  await error()
  const stale=await hold(view,{status:200,json:v})
  await press(a('Example'))
  await stale.sent
  await press(a('Clear'))
  await upload(fixture())
  await stale.release()
  assert.equal(await count('#gm-mode option'),1)
  await page.keyboard.press('Escape')
  await page.waitForSelector('dialog',{state:'hidden'})
  assert.equal(await count(a('Open')+':focus'),1)
  assert.equal(await page.inputValue('#direction'),'合成测试 / 未保存的原草稿')
  assert.ok(writes.slice(start).every(r=>[view,download].includes(r.path)))
  console.log('PASS independent synthetic CRLF .OUT, SHA, missing Raman, zero IR and imaginary, incomplete/HP refusal, invalid view, expiry and aborted reads/downloads')

  await resize(1120)
  await page.emulateMedia({colorScheme:'light'})
  await click(act('new'))
  await click(act('confirm'))
  const p=await plan('水分子','hf-sto3g')
  const saved=()=>page.request.get(base+'/api/projects/'+p.id).then(r=>r.json())
  const original=await saved()
  await go(2)
  await wait()
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  assert.equal(await count('#gm-mode'),0)
  await press(a('Example'))
  await loaded()
  await page.route(base+download,r=>r.fulfill({status:409,json:{error:'stale'}}),{times:1})
  await press(a('Download'))
  await error()
  await press(a('Example'))
  await loaded()
  await page.keyboard.press('Escape')
  const delayed=await hold(view,{status:200,json:v})
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  await press(a('Example'))
  await delayed.sent
  await page.keyboard.press('Escape')
  await go(0)
  await delayed.release()
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  assert.equal(await count('#gm-mode'),0)
  await page.keyboard.press('Escape')
  assert.deepEqual(await saved(),original)
  console.log('PASS existing calculation/import page, stale ticket refusal and recovery, no project changes or external jobs')
}
// The IR comparison regression also verifies local-file binding with this fixture.
module.exports.fixture=fixture
