// Engine-free tests. These deliberately invented H2 numbers and water examples
// are format exercises, not Gaussian calculations or third-party logs.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const path=require('node:path')

function fixture(n=2) {
  const parts=[`Entering Gaussian System, Link 0=g09
 Gaussian 09: G09RevC.01
 -----------------------------
 #p HF/STO-3G Opt(MaxCycles=${n})
 -----------------------------
 H2_FORMAT_ONLY <img src=x onerror="window.goptScript=1"> PRIVATE_TEST_LABEL
 Charge = 0 Multiplicity = 1
`]
  let geometry
  for(let i=1;i<=n;i++) {
    const d=(.37+.05/i).toFixed(6)
    geometry=` Standard orientation:
 -------------------------------------------------
 Center Atomic Atomic Coordinates (Angstroms)
 Number Number Type X Y Z
 -------------------------------------------------
 1 1 0 0.000000 0.000000 -${d}
 2 1 0 0.000000 0.000000  ${d}
 -------------------------------------------------
`
    parts.push(geometry,` Standard basis: STO-3G (5D, 7F)
 SCF Done: E(RHF) = ${(-1-.04*i/n).toFixed(9)} A.U. after 5 cycles
 Step number ${i} out of a maximum of ${n}
 Item Value Threshold Converged?
 Maximum Force             0.000312  0.000450 YES
 RMS Force                 0.000112  0.000300 YES
 Maximum Displacement      ${i===n?'0.001100  0.001800 YES':'0.007000  0.001800 NO'}
 RMS Displacement          0.000800  0.001200 YES
`)
  }
  return parts.join('')+` Optimization completed.
 -- Stationary point found.
${geometry} Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.
`
}

function inspect(python,env,file,v,n) {
  execFileSync(python,['-B','-c',`import csv, io, json, sys, zipfile
from hashlib import sha256
from xml.etree import ElementTree as ET
v, n = json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    for line in z.read("SHA256SUMS").decode().splitlines():
        digest, key = line.split("  ", 1)
        assert sha256(z.read(key)).hexdigest() == digest
    for key in z.namelist():
        assert not key.endswith((".log", ".out", ".tcl", ".sh"))
        assert not any(x in z.read(key) for x in (b"PRIVATE_TEST_LABEL", b"Entering Gaussian System",
                                                   b"private-name", v["preview_id"].encode()))
    for name in ("manifest.json", "optimization.json"):
        data = json.loads(z.read(name))
        for key in ("source_sha256", "example", "synthetic", "status"):
            assert data[key] == v[key]
        assert data["selected_step"] == n
    assert data["steps"] == v["steps"]
    assert z.read("selected.xyz").decode() == v["steps"][n-1]["xyz"]
    assert z.read("trajectory.xyz").decode() == "".join(s["xyz"] for s in v["steps"])
    rows = list(csv.DictReader(io.StringIO(z.read("steps.csv").decode("utf-8-sig"))))
    assert len(rows) == v["step_count"]
    for row, step in zip(rows, v["steps"]):
        assert int(row["step"]) == step["index"] and row["job_status"] == v["status"]
        assert row["energy_eh"] == step["energy_printed"]
        assert int(row["scf_line"]) == step["scf_line"]
        assert float(row["delta_first_kj_mol"]) == step["delta_first_kj_mol"]
        assert (float(row["delta_previous_kj_mol"]) if row["delta_previous_kj_mol"] else None) == step["delta_previous_kj_mol"]
        for c in step["criteria"]:
            assert row[c["key"]+"_flag"] == c["flag"]
            for k in ("value", "threshold", "ratio", "line"):
                assert float(row[c["key"]+"_"+k]) == c[k]
    ET.fromstring(z.read("optimization.svg"))
    assert b"VMD" in z.read("README.txt")
`,file],{env,input:JSON.stringify([v,n])})
}

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work,reopen})=>{
  const a=k=>act('g09Opt'+k),view='/api/gaussian/optimization/view',save='/api/gaussian/optimization/download'
  const press=(s,key='Enter')=>el(s).press(key)
  const ready=async()=>{
    await page.waitForSelector('#gopt-step,#gopt-status.ir-risk')
    assert.equal(await el('#gopt-step').isVisible(),true,await page.innerText('#gopt-status'))
  }
  const failed=async()=>{
    await page.waitForSelector('#gopt-status.ir-risk')
    assert.equal(await page.locator('#gopt-step,#gopt-track,#gopt-confirm,'+a('Download')).count(),0)
    assert.ok(await el(a('Choose')).isVisible())
  }
  const revoked=async()=>{
    assert.equal(await page.isChecked('#gopt-confirm'),false)
    assert.ok(await page.isDisabled(a('Download')))
  }
  const match=async(v,n)=>{
    const s=v.steps[n-1]
    assert.equal(await page.inputValue('#gopt-step'),String(n))
    assert.equal(await page.getAttribute('#gopt-track','aria-valuenow'),String(n))
    assert.equal(await page.innerText('#gopt-structure .scene-title h2'),'第 '+n+' 步')
    assert.ok((await page.innerText('#gopt-selection')).includes('VMD 第 '+(n-1)+' 帧'))
    assert.equal(await el('.gopt-counts strong').innerText(),s.energy_printed)
    assert.ok((await page.innerText('#gopt-lines')).includes('能量 '+s.scf_line))
    assert.deepEqual(await page.locator('.gopt-criteria b').allTextContents(),s.criteria.map(x=>x.flag))
    assert.equal(await page.locator('.gopt-strip span').count(),4*v.step_count)
    await revoked()
  }
  const sample=async id=>{
    const v=await post(a(id),view)
    await ready()
    const status=id.toLowerCase()
    assert.deepEqual(latest(view),{example:status})
    assert.equal(v.status,status)
    assert.ok(v.example&&v.synthetic)
    assert.match(await page.innerText('.gm-source'),/合成示例/)
    assert.match(await page.innerText('#gopt-outcome'),status==='converged'?/优化完成.*正常结束/:/步数耗尽.*未收敛.*错误结束/)
    await match(v,3)
    return v
  }
  const upload=async(text,code=200)=>{
    const buffer=Buffer.from(text)
    const [r]=await Promise.all([page.waitForResponse(base+view),page.setInputFiles('#gopt-file',
      {name:'private-name.OUT',mimeType:'text/plain',buffer})])
    assert.deepEqual(latest(view),{content_base64:buffer.toString('base64')})
    const data=await r.json()
    assert.equal(r.status(),code,data.error)
    if(code!==200) return failed()
    await ready()
    assert.equal(data.source_sha256,createHash('sha256').update(buffer).digest('hex'))
    assert.equal(data.example,false)
    assert.equal(await page.inputValue('#gopt-file'),'')
    assert.doesNotMatch(await page.innerText('#gopt-content'),/PRIVATE_TEST_LABEL|private-name|H2_FORMAT_ONLY/)
    assert.equal(await page.evaluate(()=>window.goptScript),undefined)
    return data
  }
  const zip=async(v,n,suffix)=>{
    await revoked()
    await press('#gopt-confirm','Space')
    const [d]=await Promise.all([page.waitForEvent('download'),press(a('Download'))])
    assert.equal(d.suggestedFilename(),'MolWeave-G09-optimization.zip')
    const file=path.join(work,type+'-gopt-'+suffix+'.zip')
    await d.saveAs(file)
    await revoked()
    const body=latest(save)
    assert.deepEqual(body,{...latest(view),source_sha256:v.source_sha256,preview_id:v.preview_id,
      step_index:n,confirm_coordinates:true})
    inspect(python,env,file,v,n)
    return body
  }
  if(reopen) {
    const r=await fetch(base+save,{method:'POST',headers:{'Content-Type':'application/json',
      'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(reopen)})
    assert.equal(r.status,409)
    await revealFileTool(page,a('Open'))
    await press(a('Open'))
    const v=await sample('Exhausted')
    assert.notEqual(v.preview_id,reopen.preview_id)
    await zip(v,3,'restart')
    console.log('PASS restarted service rejects an old G09 Opt ticket, fresh read and export')
    return
  }
  const start=writes.length,downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  await page.fill('#direction','保留未保存的教学草稿')
  await click('#find-tools')
  await page.fill('#finder-search','G09 优化')
  await click('#finder-results [data-tool="gaussian-opt"]')
  await page.waitForSelector(a('Open')+':focus')
  await page.keyboard.press('Enter')
  await page.waitForSelector(a('Choose')+':focus')
  await el('#gopt-file').dispatchEvent('cancel',{bubbles:true,cancelable:false})
  assert.equal(writes.length,start)
  await shot('gopt-start')
  const v=await sample('Converged')
  await shot('gopt-desktop')
  await page.selectOption('#gopt-atom','2')
  const lastCoord=await page.innerText('#gopt-coords')
  await page.check('#gopt-confirm')
  await press('#gopt-track','ArrowLeft')
  await match(v,2)
  assert.notEqual(await page.innerText('#gopt-coords'),lastCoord)
  assert.equal(await page.inputValue('#gopt-atom'),'2')
  assert.match(await page.innerText('.gopt-explain'),/能量下降.*位移.*NO/)
  await press('#gopt-track','Home')
  await match(v,1)
  assert.equal(await page.locator('.gopt-counts strong').last().innerText(),'—')
  await press('#gopt-track','End')
  await match(v,3)
  await click('#gopt-all summary')
  await press(a('Row')+'[data-step="2"]')
  await match(v,2)
  assert.equal(await page.locator('tr.gm-current [data-step="2"]').count(),1)
  await press('#gopt-structure canvas','ArrowDown')
  await press('#gopt-structure '+act('expand'))
  await page.waitForSelector('#gopt-structure .expanded')
  await page.keyboard.press('Escape')
  assert.ok(await el('#gopt-root').isVisible())
  assert.equal(await page.locator('#gopt-structure .expanded').count(),0)
  await zip(v,2,'completed')
  await press(a('Clear'))
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  const ex=await sample('Exhausted')
  assert.match(await page.innerText('.gopt-explain'),/下降.*NO/)
  await shot('gopt-320')
  await click('#gopt-proof summary')
  assert.ok((await page.innerText('#gopt-proof')).includes('第 '+ex.trailing_orientation_line+' 行重印'))
  await click('#gopt-all summary')
  await page.waitForSelector('tr.gm-current')
  await el('tr.gm-current').evaluate(n=>n.scrollIntoView({block:'center'}))
  await shot('gopt-320-table')
  assert.ok(await page.evaluate(()=>{
    const head=document.querySelector('dialog[open]>header').getBoundingClientRect()
    return document.querySelector('.gopt-navigation').getBoundingClientRect().top>=head.bottom-1
  }),'step navigation must not cover the close button')
  await press(a('Row')+'[data-step="1"]')
  await match(ex,1)
  await press(a('Next'))
  await match(ex,2)
  await press(a('Prev'))
  await page.selectOption('#gopt-step','3')
  await match(ex,3)
  await el('#gopt-structure').scrollIntoViewIfNeeded()
  await shot('gopt-320-structure')
  await zip(ex,3,'exhausted')
  assert.match(await page.innerText('#gopt-selection'),/未收敛/)
  console.log('PASS Opt finder, completed vs exhausted, selected atom, graph, table, keyboard, 320 px dark and two ZIP readbacks')
  await press(a('Clear'))
  await page.setInputFiles('#gopt-file',{name:'rejected.txt',mimeType:'text/plain',buffer:Buffer.from('invalid')})
  await failed()
  await upload(fixture().split(' Normal termination')[0],422)
  await upload(fixture().replace(' Opt(',' Opt Freq('),422)
  await upload(fixture()+fixture(),422)
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  const file=await upload(fixture().replaceAll('\n','\r\n'))
  await match(file,2)
  assert.match(await page.innerText('.gm-source'),/外部输出/)
  await el('#gopt-track').click({position:{x:2,y:9}})
  await match(file,1)
  await zip(file,1,'file')

  // Emulate the file object returning different bytes with the same size.
  await page.evaluate(()=>{
    const read=File.prototype.arrayBuffer
    File.prototype.arrayBuffer=async function(){
      File.prototype.arrayBuffer=read
      const bytes=await read.call(this)
      new Uint8Array(bytes)[0]^=1
      return bytes
    }
  })
  const prior=writes.length
  await page.check('#gopt-confirm')
  await press(a('Download'))
  await failed()
  assert.match(await page.innerText('#gopt-status'),/已改变/)
  assert.equal(writes.length,prior)
  await upload(fixture().replace('H2_FORMAT_ONLY','MOLWEAVE SYNTHETIC EXAMPLE'))
  assert.match(await page.innerText('.gm-source'),/合成示例/)
  await press(a('Clear'))
  const many=await upload(fixture(500))
  await match(many,500)
  await click('#gopt-all summary')
  await page.waitForSelector('tr.gm-current')
  assert.equal(await page.locator('#gopt-all tbody tr').count(),500)
  await press('#gopt-track','ArrowLeft')
  await match(many,499)
  await shot('gopt-dense')
  assert.ok(await page.locator('.gopt-axis span').last().evaluate(el=>{
    const r=el.getBoundingClientRect(),box=el.closest('.gopt-chart').getBoundingClientRect()
    return r.height<=parseFloat(getComputedStyle(el).lineHeight)+1&&r.right<=box.right
  }),'the final 500-step tick must fit on one line')
  console.log('PASS synthetic CRLF .OUT, private fields, exact SHA, 500 steps, truncation / Opt Freq / concatenation rejected')
  await press(a('Clear'))
  // Deliberately delay responses to check that switching step / file or
  // closing a reader can never start a download or overwrite a later view.
  const hold=async(url,data)=>{
    let resume,done
    const gate=new Promise(ok=>{resume=ok})
    const sent=page.waitForRequest(base+url)
    const finished=new Promise(ok=>{done=ok})
    await page.route(base+url,async r=>{
      await gate
      try {await r.fulfill(data)} catch { /* cancelled request */ } finally {done()}
    },{times:1})
    return {sent,release:async()=>{resume();await finished}}
  }
  await page.route(base+view,r=>r.fulfill({status:200,json:{...v,steps:v.steps.slice(1)}}),{times:1})
  await press(a('Converged'))
  await failed()
  const late=await hold(view,{status:200,json:v})
  await press(a('Converged'))
  await late.sent
  await press(a('Clear'))
  const newer=await sample('Exhausted')
  await late.release()
  await match(newer,3)
  const fake={status:200,headers:{'content-type':'application/zip',
    'content-disposition':'attachment; filename="MolWeave-G09-optimization.zip"'},body:Buffer.from([80,75,3,4])}
  for(const id of ['Cancel','Prev','Clear']) {
    const held=await hold(save,fake)
    await page.check('#gopt-confirm')
    await press(a('Download'))
    await held.sent
    await press(a(id))
    await held.release()
    if(id!=='Clear') await match(newer,id==='Cancel'?3:2)
  }
  await sample('Converged')
  await page.check('#gopt-confirm')
  const before=writes.length
  await page.evaluate(()=>{window.optClock=Date.now;Date.now=()=>window.optClock()+610000})
  await press(a('Download'))
  await failed()
  await page.evaluate(()=>{Date.now=window.optClock;delete window.optClock})
  assert.match(await page.innerText('#gopt-status'),/过期/)
  assert.equal(writes.length,before)
  await sample('Exhausted')
  await page.route(base+save,r=>r.fulfill({...fake,body:'invalid'}),{times:1})
  await page.check('#gopt-confirm')
  await press(a('Download'))
  await failed()
  // The second tab replaces this service's one live optimization preview.
  await sample('Converged')
  await page.check('#gopt-confirm')
  const other=await page.context().newPage()
  try {
    await other.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort())
    await other.goto(base)
    await revealFileTool(other,a('Open'))
    await other.click(a('Open'))
    await other.click(a('Exhausted'))
    await other.waitForSelector('#gopt-step')
    assert.match(await other.innerText('#gopt-outcome'),/步数耗尽/)
  } finally {await other.close()}
  const [conflict]=await Promise.all([page.waitForResponse(base+save),press(a('Download'))])
  assert.equal(conflict.status(),409)
  await failed()
  await sample('Converged')
  await page.keyboard.press('Escape')
  await page.waitForSelector(a('Open')+':focus')
  assert.equal(await page.inputValue('#direction'),'保留未保存的教学草稿')
  assert.ok(writes.slice(start).every(r=>[view,save].includes(r.path)))
  assert.equal(downloads.length,3)
  console.log('PASS rejected stale tab, simulated expiry / delayed reads and downloads / damaged responses, recover and keep draft')

  await click(act('new'))
  await click(act('confirm'))
  const p=await plan('水分子','hf-sto3g')
  const saved=()=>page.request.get(base+'/api/projects/'+p.id).then(r=>r.json())
  const original=await saved()
  await go(2)
  await wait()
  await page.selectOption('#log-engine','cp2k')
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  const replay=await zip(await sample('Exhausted'),3,'stored')
  await page.keyboard.press('Escape')
  assert.equal(await page.inputValue('#log-engine'),'cp2k')
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  const stopped=await hold(view,{status:200,json:v})
  await press(a('Converged'))
  await stopped.sent
  await page.keyboard.press('Escape')
  await go(0)
  await stopped.release()
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  assert.equal(await page.locator('#gopt-step').count(),0)
  await page.keyboard.press('Escape')
  assert.deepEqual(await saved(),original)
  console.log('PASS calculation logs entry, closed preview ignored on navigation, project and existing import form unchanged')

  // Separately use the pre-existing *saving* log importer to expose the
  // results-page shortcut. Never source the new preview from that record.
  await go(2)
  await wait()
  await page.selectOption('#log-engine','gaussian')
  const [picker]=await Promise.all([page.waitForEvent('filechooser'),click(act('importLog'))])
  await picker.setFiles({name:'incomplete.log',mimeType:'text/plain',
    buffer:Buffer.from(' #p HF/STO-3G\n SCF Done: E(RHF) = -1.0 A.U. after 1 cycles\n Error termination\n')})
  const logged=await post(act('confirm'),'/import')
  assert.notEqual(logged.results.at(-1).status,'success')
  const snapshot=await saved(),requests=writes.length
  await revealFileTool(page,a('Open'))
  await press(a('Open'))
  await page.waitForSelector('#gopt-start')
  assert.equal(await page.locator('#gopt-step').count(),0)
  assert.equal(writes.length,requests)
  await sample('Converged')
  await page.keyboard.press('Escape')
  assert.ok(await el(act('g09ModesOpen')).isVisible())
  assert.deepEqual(await saved(),snapshot)
  console.log('PASS independent results shortcut and original Gaussian log import unchanged')
  return replay
}

module.exports.fixture=fixture
