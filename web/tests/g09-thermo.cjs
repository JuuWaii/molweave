// Offline browser fixture, entirely invented. No licensed program, actual
// calculation or third-party log. Different title and CRLF for byte checks.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const path=require('node:path')
const synthetic=`Entering Gaussian System, Link 0=g09
 Gaussian 09: G09RevD.01
 --------------------
 #p HF/STO-3G Freq=Raman
 --------------------
 MOLWEAVE SYNTHETIC EXAMPLE - PRIVATE_TEST_LABEL <img src=x onerror="throw 1">
 Charge = 0 Multiplicity = 1
 Standard orientation:
 --------------------
 Center Atomic Atomic Coordinates (Angstroms)
 Number Number Type X Y Z
 --------------------
 1 8 0  0.000000 0.000000 0.000000
 2 1 0  0.760000 0.000000 0.590000
 3 1 0 -0.760000 0.000000 0.590000
 --------------------
 Standard basis: STO-3G (5D, 7F)
 SCF Done: E(RHF) = -74.003236549 A.U. after 5 cycles
Harmonic frequencies (cm**-1), IR intensities (KM/Mole), Raman scattering
activities (A**4/AMU), depolarization ratios for plane and unpolarized
incident light, reduced masses (AMU), force constants (mDyne/A),
and normal coordinates:
                         1        2        3
                        A1       A1       B1
 Frequencies --  80.0000  3650.0000  3653.0000
 Red. masses --     1.0750     1.0524     1.0817
 Frc consts  --     0.0041     8.2610     8.5047
 IR Inten    --    42.0000    16.0000     0.0000
 Raman Activ --     0.5000     7.0000     2.7000
 Depolar (P) --     0.2500     0.0000     0.7500
 Depolar (U) --     0.4000     0.0000     0.8571
 Atom AN   X Y Z   X Y Z   X Y Z
 1 8  0.00 0.00  0.07   0.00 0.00 -0.05  -0.07 0.00  0.00
 2 1  0.46 0.00 -0.53   0.56 0.00  0.43   0.56 0.00  0.43
 3 1 -0.46 0.00 -0.53  -0.56 0.00  0.43   0.56 0.00 -0.43
 - Thermochemistry -
 -------------------
 Temperature   298.150 Kelvin.  Pressure  1.00000 Atm.
 Atom 1 has atomic number 8 and mass 15.99491
 Atom 2 has atomic number 1 and mass 1.00783
 Atom 3 has atomic number 1 and mass 1.00783
 Molecular mass: 18.01057 amu.
 Rotational symmetry number   2.
 Rotational temperatures (Kelvin)  38.92372   20.83270   13.56986
 Zero-point vibrational energy 44160.1 (Joules/Mol)
   10.55453 (Kcal/Mol)
 Vibrational temperatures:  115.10  5251.54  5255.85
 (Kelvin)

 Zero-point correction=                             0.016820 (Hartree/Particle)
 Thermal correction to Energy=                      0.020426
 Thermal correction to Enthalpy=                    0.021370
 Thermal correction to Gibbs Free Energy=          -0.001900
 Sum of electronic and zero-point Energies=       -73.986417
 Sum of electronic and thermal Energies=          -73.982811
 Sum of electronic and thermal Enthalpies=        -73.981866
 Sum of electronic and thermal Free Energies=     -74.005137

                      E (Thermal)        CV            S
                        KCal/Mol    Cal/Mol-Kelvin Cal/Mol-Kelvin
 Total                      12.817       7.924      48.977
 Electronic                  0.000       0.000       0.000
 Translational               0.889       2.981      34.608
 Rotational                  0.889       2.981      10.478
 Vibrational                11.040       1.963       3.891
 Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.
`.replaceAll('\n','\r\n')
const sha=text=>createHash('sha256').update(text).digest('hex')
const file=(text,ext='log')=>({name:'private-name.'+ext,mimeType:'text/plain',buffer:Buffer.from(text)})
const archive='MolWeave-G09-thermochemistry.zip'

function inspect(python,env,out,v) {
  execFileSync(python,['-B','-c',`import csv, io, json, sys, zipfile
from hashlib import sha256
from xml.etree import ElementTree as ET
v = json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    checksums = z.read("SHA256SUMS").decode().splitlines()
    for line in checksums:
        digest, key = line.split("  ", 1)
        assert sha256(z.read(key)).hexdigest() == digest
    for key in z.namelist():
        assert not key.endswith((".log", ".out", ".xyz", ".tcl", ".sh"))
        assert not any(x in z.read(key) for x in (b"PRIVATE_TEST_LABEL", b"Entering Gaussian System",
            b"private-name", b"onerror", b"Standard orientation:", v["preview_id"].encode()))
    assert "manifest.json" in z.namelist()
    doc = json.loads(z.read("thermochemistry.json"))
    for key in ("terms", "components", "checks", "supplemental", "modes", "source_sha256", "synthetic", "scf"):
        assert doc[key] == v[key], key
    svg = ET.fromstring(z.read("thermochemistry.svg"))
    assert svg.tag.endswith("svg")
    assert "Eh" in "".join(svg.itertext())
    for name in ("terms","checks","components","modes"):
        rows = list(csv.DictReader(io.StringIO(z.read(name+".csv").decode("utf-8-sig"))))
        expected = v[name] + (v["supplemental"] if name == "checks" else [])
        for row, entry in zip(rows, expected, strict=True):
            assert row["source_sha256"] == v["source_sha256"]
            if name == "terms":
                for field in ("correction","total"):
                    assert row[field+"_eh"] == entry[field]["printed"]
                    assert int(row[field+"_line"]) == entry[field]["line"]
            if name == "modes":
                assert row["frequency_cm1"] == entry["frequency_printed"] and int(row["line"]) == entry["line"]
            if name == "checks":
                assert row["key"] == entry["key"] and float(row["left_minus_right"]) == entry["delta"]
                assert abs(entry["delta"]) <= float(row["tolerance"]) == entry["tolerance"]
            if name == "components":
                assert row["entropy_cal_mol_k"] == entry["entropy"]["printed"]
`,out],{env,input:JSON.stringify(v)})
}

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work,reopen})=>{
  const api='/api/gaussian/thermo/',view=api+'view',download=api+'download',a=k=>act('g09Thermo'+k)
  const press=(selector,key='Enter')=>el(selector).press(key)
  const ready=async()=>{
    await page.waitForSelector('#gt-heading,#gt-status.ir-risk')
    assert.ok(await el('#gt-heading').isVisible(),await page.innerText('#gt-status'))
    assert.equal(await page.locator('.gt-term').count(),4)
    assert.ok(!await page.isChecked('#gt-confirm')&&await page.isDisabled(a('Download')))
    assert.doesNotMatch(await page.innerText('#gt-result'),/private-name|PRIVATE_TEST_LABEL|onerror/)
    assert.equal(await page.locator('#gt-result img').count(),0)
  }
  const fail=async re=>{
    await page.waitForSelector('#gt-status.ir-risk')
    assert.match(await page.innerText('#gt-status'),re)
    assert.ok(await el('#gt-start').isVisible())
    assert.equal(await page.locator('#gt-heading,#gt-confirm,#gt-ledger,'+a('Download')).count(),0)
  }
  const lesson=async()=>{
    const v=await post(a('Lesson'),view)
    await ready()
    assert.deepEqual(latest(view),{example:'lesson'})
    assert.ok(v.synthetic&&v.example==='lesson'&&v.low_count===1)
    return v
  }
  const save=async(v,name)=>{
    await press('#gt-confirm','Space')
    const [d]=await Promise.all([page.waitForEvent('download'),press(a('Download'))])
    assert.equal(d.suggestedFilename(),archive)
    const out=path.join(work,type+'-gthermo-'+name+'.zip')
    await d.saveAs(out)
    assert.ok(!await page.isChecked('#gt-confirm')&&await page.isDisabled(a('Download')))
    const body=latest(download)
    assert.deepEqual(body,{...latest(view),source_sha256:v.source_sha256,preview_id:v.preview_id,confirm_export:true})
    inspect(python,env,out,v)
    return body
  }
  if(reopen) {
    const r=await fetch(base+download,{method:'POST',headers:{'Content-Type':'application/json',
      'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(reopen)})
    assert.equal(r.status,409)
    await revealFileTool(page,a('Open'))
    await press(a('Open'))
    await save(await lesson(),'restarted')
    console.log('PASS service restart rejects previously active preview, new lesson and explicit ZIP verified')
    return
  }
  const start=writes.length,downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  const draft='未保存的气相教学草稿'
  await page.fill('#direction',draft)
  await click('#find-tools')
  await page.fill('#finder-search','核对 Gaussian 热化学')
  await click('#finder-results [data-tool="gaussian-thermo"]')
  await page.waitForSelector(a('Open')+':focus')
  await page.keyboard.press('Enter')
  await page.waitForSelector(a('Choose')+':focus')
  await el('#gt-file').dispatchEvent('cancel',{bubbles:true,cancelable:false})
  assert.equal(writes.length,start)
  await shot('gthermo-start')
  const lessonView=await lesson()
  assert.match(await page.innerText('#gt-result'),/合成示例/)
  assert.match(await page.innerText('#gt-reading'),/吉布斯自由能 G/)
  assert.match(await page.innerText('#gt-ledger'),/已含 ZPE/)
  assert.match(await page.innerText('.gt-grid'),/H − E ≈ RT[\s\S]*H − G ≈ TS/)
  const term=k=>a('Term')+'[data-term="'+k+'"]'
  for(const t of lessonView.terms) {
    const line=await page.innerText(term(t.key))
    assert.ok(line.includes(t.correction.printed)&&line.includes(t.total.printed))
  }
  const positions=await page.locator('.gt-track').evaluateAll(list=>list.map(n=>{
    const box=n.getBoundingClientRect(),bar=n.querySelector('i').getBoundingClientRect()
    return {lo:(bar.left-box.left)/box.width,hi:(bar.right-box.left)/box.width}
  }))
  assert.ok(positions[3].hi<.5&&positions[3].lo<.001&&Math.abs(positions[0].lo-positions[3].hi)<.001)
  assert.ok(positions[2].hi>.999&&positions[0].hi<positions[1].hi&&positions[1].hi<positions[2].hi)
  await shot('gthermo-ledger')
  await press(term('g'),'Home')
  await page.keyboard.press('ArrowDown')
  assert.ok(await el(term('e')+'[aria-pressed=true]:focus').count())
  assert.match(await page.innerText('#gt-reading'),/不要再加一次 ZPE/)
  await page.keyboard.press('End')
  const g=lessonView.terms[3]
  assert.match(await page.innerText('#gt-reading'),new RegExp('第 '+g.correction.line+' 行.*第 '+g.total.line+' 行'))
  await press('#gt-checks summary')
  assert.equal(await page.locator('#gt-checks tbody tr').count(),lessonView.checks.length)
  assert.match(await page.innerText('#gt-checks'),/容许误差/)
  await el('#gt-checks').evaluate(n=>n.scrollIntoView({block:'center'}))
  await shot('gthermo-checks')
  await press('#gt-components summary')
  assert.equal(await page.locator('#gt-components tbody tr').count(),5)
  assert.match(await page.innerText('#gt-components'),/恒容热容/)
  await press('#gt-source summary')
  assert.ok((await page.innerText('#gt-source')).includes(lessonView.source_sha256))
  await press(a('Export'))
  await page.waitForSelector('#gt-confirm:focus')
  assert.ok(!await page.isChecked('#gt-confirm')&&await page.isDisabled(a('Download')))
  await save(lessonView,'lesson')
  await press(a('Clear'))
  await post(a('Conflict'),view,422)
  await fail(/行/)
  await shot('gthermo-conflict')
  console.log('PASS finder, printed totals, signed common scale, keyboard, verification rows, exercise and ZIP contents')

  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await page.setInputFiles('#gt-file',file(synthetic,'txt'))
  await fail(/4 MiB/)
  await shot('gthermo-start-320')
  const [chooser]=await Promise.all([page.waitForEvent('filechooser'),press(a('Choose'))])
  assert.ok(!chooser.isMultiple())
  const [resp]=await Promise.all([page.waitForResponse(base+view),chooser.setFiles(file(synthetic,'OUT'))])
  const hand=await resp.json()
  assert.equal(resp.status(),200,hand.error)
  await ready()
  assert.equal(hand.source_sha256,sha(synthetic))
  assert.deepEqual(latest(view),{content_base64:Buffer.from(synthetic).toString('base64')})
  assert.equal(await page.inputValue('#gt-file'),'')
  await shot('gthermo-320')
  await press('#gt-modes summary')
  await press(a('Mode')+'[data-mode="3"]')
  assert.equal(await page.inputValue('#gt-mode'),'3')
  assert.match(await page.innerText('#gt-mode-note'),/3653\.0000.*频率第/)
  await page.selectOption('#gt-mode','1')
  assert.match(await page.innerText('#gt-mode-note'),/低频/)
  assert.ok(await el('#gt-modes .table-scroll').evaluate(n=>n.scrollTop<1))
  await shot('gthermo-mode-320')
  await save(hand,'file')
  await page.selectOption('#gt-mode','2')
  await page.check('#gt-confirm')
  await press(a('Modes'))
  await page.waitForSelector('#gm-mode')
  assert.equal(await page.inputValue('#gm-mode'),'2')
  assert.deepEqual(latest('/api/gaussian/vibrations/view'),latest(view))
  assert.ok(!await el('#gt-confirm').count())
  const transfer='#gm-content '+act('g09ModesThermo')
  await click('#ic-open')
  assert.ok(await el(transfer).isHidden())
  await click('#ic-open')
  await page.selectOption('#gm-mode','3')
  await press(transfer)
  await ready()
  assert.equal(await page.inputValue('#gt-mode'),'3')
  await page.keyboard.press('Escape')
  await page.waitForSelector(a('Open')+':focus')
  await press(act('g09ModesOpen'))
  await page.setInputFiles('#gm-file',file(require('./g09-modes.cjs').fixture(-80).replace('-1.00000 ','-1.000000000 ')))
  await page.waitForSelector('#gm-mode')
  await press(transfer)
  await fail(/虚频/)
  await press(a('Return'))
  await page.waitForSelector('#gm-mode')
  assert.match(await page.innerText('#gm-reading'),/虚频/)
  await page.keyboard.press('Escape')
  await page.waitForSelector(act('g09ModesOpen')+':focus')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  console.log('PASS 320 px dark, file chooser, CRLF SHA, preserved mode and draft, no carried approval, IR protection and return')

  const held=async(url,data)=>{
    let resume,done
    const gate=new Promise(ok=>{resume=ok}),finished=new Promise(ok=>{done=ok})
    const sent=page.waitForRequest(base+url)
    await page.route(base+url,async r=>{
      await gate
      try {await r.fulfill(data)} catch { /* aborted */ } finally {done()}
    },{times:1})
    return {sent,release:async()=>{resume();await finished}}
  }
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  await page.route(base+view,r=>r.fulfill({status:200,json:{...lessonView,terms:lessonView.terms.slice(0,3)}}),{times:1})
  await press(a('Lesson'))
  await fail(/无法核对/)
  const late=await held(view,{status:200,json:lessonView})
  await press(a('Lesson'))
  await late.sent
  await press(a('Stop'))
  await page.setInputFiles('#gt-file',file(synthetic))
  await ready()
  await late.release()
  assert.ok((await el('#gt-source').textContent()).includes(sha(synthetic)))
  await page.evaluate(()=>{
    const read=File.prototype.arrayBuffer
    File.prototype.arrayBuffer=async function() {
      File.prototype.arrayBuffer=read
      const bytes=await read.call(this)
      new Uint8Array(bytes)[0]^=1
      return bytes
    }
  })
  const before=writes.length
  await page.check('#gt-confirm')
  await press(a('Download'))
  await fail(/变动/)
  assert.equal(writes.length,before)
  await lesson()
  const fake={status:200,headers:{'content-type':'application/zip',
    'content-disposition':'attachment; filename="'+archive+'"'},body:Buffer.from([80,75,3,4])}
  for(const key of ['Cancel','Clear']) {
    const inFlight=await held(download,fake)
    await page.check('#gt-confirm')
    await press(a('Download'))
    await inFlight.sent
    await press(a(key))
    await inFlight.release()
    if(key==='Cancel') assert.ok(!await page.isChecked('#gt-confirm')&&await page.isDisabled(a('Download')))
  }
  await lesson()
  await page.route(base+download,r=>r.fulfill({...fake,body:Buffer.from('invalid synthetic archive')}),{times:1})
  await page.check('#gt-confirm')
  await press(a('Download'))
  await fail(/无法完成/)
  await lesson()
  await page.check('#gt-confirm')
  await page.evaluate(()=>{window.realNow=Date.now;Date.now=()=>window.realNow()+610000})
  await press(a('Download'))
  await fail(/过期/)
  await page.evaluate(()=>{Date.now=window.realNow;delete window.realNow})
  await lesson()
  await page.check('#gt-confirm')
  const other=await page.context().newPage()
  try {
    await other.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort())
    await other.goto(base)
    await revealFileTool(other,a('Open'))
    await other.click(a('Open'))
    await other.click(a('Lesson'))
    await other.waitForSelector('#gt-heading')
  } finally {await other.close()}
  const [conflict]=await Promise.all([page.waitForResponse(base+download),press(a('Download'))])
  assert.equal(conflict.status(),409)
  await fail(/失效/)
  await page.keyboard.press('Escape')
  assert.equal(await page.inputValue('#direction'),draft)
  assert.ok(writes.slice(start).every(r=>/^\/api\/gaussian\/(thermo|vibrations)\//.test(r.path)))
  assert.deepEqual(downloads,[archive,archive])
  console.log('PASS rejected incomplete response, cancelled late preview/download, changed bytes, expiry, cross-tab conflict and recovery')

  await click(act('new'))
  await click(act('confirm'))
  const project=await plan('水分子','hf-sto3g')
  const snapshot=()=>page.request.get(base+'/api/projects/'+project.id).then(r=>r.json())
  const original=await snapshot()
  await go(2)
  await wait()
  await page.selectOption('#log-engine','cp2k')
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  const v=await lesson()
  const replay={...latest(view),preview_id:v.preview_id,source_sha256:v.source_sha256,confirm_export:true}
  await page.keyboard.press('Escape')
  assert.equal(await page.inputValue('#log-engine'),'cp2k')
  assert.deepEqual(await snapshot(),original)
  return replay
}
