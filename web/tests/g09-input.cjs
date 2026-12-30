// Handwritten geometry exercises only. Real offline preview, draft and
// project APIs. No Gaussian executable and no user input files.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const {readFileSync}=require('node:fs')
const path=require('node:path')
const view='/api/gaussian/input/view',select='/api/gaussian/input/select',download='/api/gaussian/input/download'
const hash=data=>createHash('sha256').update(data).digest('hex')
const file=(name,buffer)=>({name,mimeType:'application/octet-stream',buffer:Buffer.from(buffer)})
const ammonium=file('PRIVATE_GI.COM',[
  '\ufeff%chk=PRIVATE_GI.chk','#P HF/STO-3G SP',' UNITS=ANGSTROM','','PRIVATE_GI 手工教学','','+1 1',
  '7 0 0 0','1 +.5900000001234 .59 .59','H -.59 -.59 5.9D-1','H -.59 .59 -.59','H .59 -.59 -.59','',''
].join('\r\n'))
const hydrogen=file('PRIVATE_GI.gjf','# HF/STO-3G SP\n\nPRIVATE_GI single atom\n\n0 2\nH +1.00000000 0 0\n\n')
const archive='MolWeave-G09-input.zip'
const hidden=value=>assert.doesNotMatch(value,/PRIVATE_GI|%chk=PRIVATE|#P HF\/STO-3G SP|UNITS=ANGSTROM/)
const gi=k=>`[data-gi="${k}"]`

function inspect(python,env,out,v) {
  execFileSync(python,['-B','-c',`import json, sys, zipfile
from hashlib import sha256
v=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    assert {"structure.xyz","source.json","README.txt","LICENSE","NOTICE","manifest.json","SHA256SUMS"}<=set(z.namelist())
    for row in z.read("SHA256SUMS").decode().splitlines():
        digest, name=row.split("  ",1)
        assert sha256(z.read(name)).hexdigest()==digest
    for name in z.namelist():
        assert not name.endswith((".gjf",".com",".chk",".log",".out",".sh",".tcl"))
        assert not any(x in z.read(name) for x in (b"PRIVATE_GI",b"#P HF/STO-3G SP",v["preview_id"].encode()))
    assert z.read("structure.xyz")==v["xyz"].encode("ascii")
    doc=json.loads(z.read("source.json"))
    assert doc=={k:x for k,x in v.items() if k not in ("preview_id","expires_in","xyz")}
    assert json.loads(z.read("manifest.json"))["source_sha256"]==v["source_sha256"]
`,out],{env,input:JSON.stringify(v)})
}

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,boot,type,python,env,work,reopen})=>{
  const open=act('g09InputOpen')
  const press=(s,key='Enter')=>el(s).press(key)
  const choose=async(s,f)=>{
    const [picker]=await Promise.all([page.waitForEvent('filechooser'),press(s)])
    await picker.setFiles(f)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog[open]',{state:'detached'})
  }
  const draft=()=>page.evaluate(()=>[
    (document.querySelector('#input [data-field=name]')||document.querySelector('#input [data-system=name]')).value,
    ...[...document.querySelectorAll('#input [data-system],#direction,#project-solvent')].map(e=>e.value)
  ])
  const field=k=>page.inputValue(`[data-system="${k}"]`)
  const ready=async()=>{
    await page.waitForSelector('#gi-summary,#gi-status.ir-risk')
    assert.ok(await el('#gi-summary').isVisible(),await page.innerText('#gi-status'))
    assert.ok(!await page.isChecked('#gi-coordinates')&&await page.isDisabled(gi('download')))
    assert.ok(!await page.isChecked('#gi-state')&&await page.isDisabled(gi('select')))
    hidden(await el('#gi-root').textContent())
  }
  const fail=async pattern=>{
    await page.waitForSelector('#gi-status.ir-risk')
    assert.match(await page.innerText('#gi-status'),pattern)
    hidden(await el('#gi-root').textContent())
    assert.equal(await page.locator('#gi-state,#gi-coordinates,#gi-summary').count(),0)
    assert.ok(await el(gi('choose')).isVisible())
  }
  const water=async()=>{
    const v=await post(gi('water'),view)
    await ready()
    assert.deepEqual(latest(view),{example:'water'})
    assert.ok(v.example&&v.synthetic&&v.atom_count===3)
    return v
  }
  const selected=async(f=ammonium,picker=gi('choose'))=>{
    const before=writes.length
    await choose(picker,f)
    await page.waitForSelector(gi('preview')+':focus')
    assert.equal(writes.length,before)
    hidden(await el('#gi-root').textContent())
    const v=await post(gi('preview'),view)
    await ready()
    assert.deepEqual(latest(view),{content_base64:f.buffer.toString('base64')})
    assert.ok(!v.example&&v.source_sha256===hash(f.buffer)&&v.source_bytes===f.buffer.length)
    assert.equal(hash(v.xyz),v.xyz_sha256)
    hidden(JSON.stringify(v))
    return v
  }
  const proof=v=>({...latest(view),preview_id:v.preview_id,source_sha256:v.source_sha256,xyz_sha256:v.xyz_sha256})
  const save=async(v,label)=>{
    await press('#gi-coordinates','Space')
    const [d]=await Promise.all([page.waitForEvent('download'),press(gi('download'))])
    assert.equal(d.suggestedFilename(),archive)
    const out=path.join(work,type+'-gi-'+label+'.zip')
    await d.saveAs(out)
    assert.deepEqual(latest(download),{...proof(v),confirm_coordinates:true})
    assert.ok(!await page.isChecked('#gi-state')&&await page.isDisabled(gi('select')))
    assert.ok(!await page.isChecked('#gi-coordinates')&&await page.isDisabled(gi('download')))
    inspect(python,env,out,v)
  }
  const add=async v=>{
    await press('#gi-state','Space')
    const n=writes.length
    await el(gi('select')).evaluate(b=>{b.click();b.click()})
    await page.waitForSelector('dialog[open]',{state:'detached'})
    assert.deepEqual(writes.slice(n),[{path:select,body:{...proof(v),confirm_state:true}}])
    assert.equal(await field('text'),v.xyz)
    assert.equal(await field('charge'),String(v.charge))
    assert.equal(await field('multiplicity'),String(v.multiplicity))
    assert.equal(await field('format'),'xyz')
    assert.ok(await el('[data-system=name]:focus').count())
  }
  if(reopen) {
    const r=await fetch(base+download,{method:'POST',headers:{'Content-Type':'application/json',
      'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(reopen.body)})
    assert.equal(r.status,409)
    const restored=await page.request.get(base+'/api/projects/'+reopen.id).then(r=>r.json())
    assert.ok(restored.systems[0].text.includes(hash(ammonium.buffer)))
    assert.equal(restored.systems[0].charge,1)
    hidden(JSON.stringify(restored))
    await revealFileTool(page,open)
    await press(open)
    await save(await selected(),'reopened')
    console.log('PASS',type,'real restart rejects previous ticket, project has anonymous source SHA, file can be reviewed again')
    return
  }
  const start=writes.length,downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  await page.fill('#direction','几何优化与振动频率 · 保留已有草稿')
  await page.fill('#project-solvent','乙腈')
  const original=await draft()
  await click('#find-tools')
  for(const query of ['.gjf','.com','Gaussian 输入','笛卡尔坐标']) {
    await page.fill('#finder-search',query)
    await page.waitForSelector('#finder-results [data-tool="gaussian-input"]')
  }
  await click('#finder-results [data-tool="gaussian-input"]')
  await page.waitForSelector(open+':focus')
  await page.keyboard.press('Enter')
  await page.waitForSelector(gi('choose')+':focus')
  await el('#gi-file').dispatchEvent('cancel',{bubbles:true})
  assert.equal(writes.length,start)
  await shot('gi-start')
  await post(gi('checkpoint'),view,422)
  await fail(/检查点/)
  await shot('gi-error')
  const demo=await water()
  assert.match(await page.innerText('#gi-summary'),/虚构.*H2O/)
  await page.selectOption('#gi-b','3')
  await press('#gi-a','h')
  assert.equal(await page.inputValue('#gi-a'),'2')
  assert.equal(await page.inputValue('#gi-b'),'3')
  assert.match(await page.innerText('#gi-distance'),/H2.*H3.*1\.52 Å/)
  assert.match(await page.innerText('#gi-lines'),/第 9 行.*\n.*0\.76/)
  await press('#gi-model canvas','ArrowRight')
  await shot('gi-water')
  // Picking an atom in the same live canvas updates the source-line panel.
  const canvas=el('#gi-model canvas')
  const box=await canvas.boundingBox()
  await canvas.click({position:{x:box.width/2,y:box.height/2}})
  assert.equal(await page.inputValue('#gi-a'),'1')
  assert.match(await page.innerText('#gi-lines'),/O1.*第 8 行/)
  await press('#gi-model [data-act=expand]')
  await page.keyboard.press('Escape')
  await page.waitForSelector('#gi-model .scene:not(.expanded)')
  await press('#gi-proof summary')
  assert.equal(await el('#gi-proof pre').textContent(),demo.xyz)
  await press('#gi-proof summary')
  await press('#gi-state','Space')
  await save(demo,'water')
  await press(gi('clear'))
  const atom=await selected(hydrogen)
  assert.equal(await el('#gi-b').count(),0)
  assert.match(await page.innerText('#gi-report'),/单原子无法测距/)
  await add(atom)
  assert.equal(await field('multiplicity'),'2')
  assert.equal(await page.locator('.systems [data-act=system]').count(),2)
  await click(act('system')+'[data-i="0"]')
  assert.deepEqual(await draft(),original)
  await click(act('undoSystem'))
  assert.deepEqual(await draft(),original)
  console.log('PASS',type,'finder, water distance, keyboard, example ZIP, single atom doublet, append and undo')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  const v=await selected(ammonium,'.editor '+act('structureFile'))
  assert.equal(v.charge,1)
  assert.equal(v.multiplicity,1)
  assert.equal(v.electrons,10)
  assert.match(v.xyz,/H \+\.5900000001234 .59 .59\nH -.59 -.59 5\.9E-1/)
  await shot('gi-narrow')
  await press('#gi-proof summary')
  await el('#gi-proof pre').focus()
  await shot('gi-source-320')
  await press('#gi-proof summary')
  await el('#gi-coordinates').focus()
  await shot('gi-actions-320')
  await save(v,'ammonium')
  await close()
  await page.waitForSelector(act('structureFile')+':focus')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await click(act('manage'))
  await choose(act('batch'),[ammonium,file('water.xyz',demo.xyz)])
  assert.match(await page.innerText('.modal-notice'),/单独/)
  await selected(hydrogen,act('batch'))
  await close()
  assert.deepEqual(await draft(),original)
  assert.deepEqual(downloads,[archive,archive])
  console.log('PASS',type,'320px dark, .COM BOM CRLF with D exponent, real ZIP proof, generic and mixed batch protection')

  // Real invalid inputs and recovery. Continue on the existing draft.
  await revealFileTool(page,open)
  await press(open)
  const tryFile=async(f,pattern)=>{
    await choose(gi('choose'),f)
    await post(gi('preview'),view,422)
    await fail(pattern)
  }
  await tryFile(file('two.gjf',hydrogen.buffer.toString()+'--Link1--\n'),/Link1/)
  await tryFile(file('spin.gjf',hydrogen.buffer.toString().replace('0 2','0 1')),/奇偶/)
  await choose(gi('choose'),file('binary.COM',Buffer.from([77,90,0,33])))
  const beforeBinary=writes.length
  await press(gi('preview'))
  await fail(/空字节/)
  for(const bad of [file('wrong.log','abc'),file('huge.gjf',Buffer.alloc(262145,32))]) {
    await choose(gi('choose'),bad)
    await fail(/256 KiB/)
  }
  assert.equal(writes.length,beforeBinary)
  await selected()
  await press('#gi-state','Space')
  await press('#gi-coordinates','Space')
  await page.setInputFiles('#gi-file',hydrogen)
  assert.equal(await el('#gi-state').count(),0)
  await post(gi('preview'),view)
  await ready()
  assert.equal(await el('#gi-b').count(),0)
  await press(gi('clear'))
  await selected()
  await press('#gi-coordinates','Space')
  const other=await page.context().newPage()
  try {
    await other.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort())
    await other.goto(base)
    await revealFileTool(other,open)
    await other.click(open)
    await other.click(gi('water'))
    await other.waitForSelector('#gi-summary')
  } finally {await other.close()}
  const [stale]=await Promise.all([page.waitForResponse(base+download),press(gi('download'))])
  assert.equal(stale.status(),409)
  await fail(/失效/)
  console.log('PASS',type,'real invalid inputs, cleared consent on file replacement, second tab invalidated previous ticket')

  // Only these fault paths inject a changed browser read, clock, or HTTP reply.
  await selected()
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
  await page.check('#gi-state')
  await press(gi('select'))
  await fail(/改变/)
  assert.equal(writes.length,before)
  await water()
  await page.check('#gi-coordinates')
  await page.evaluate(()=>{window.realNow=Date.now;Date.now=()=>window.realNow()+610000})
  await press(gi('download'))
  await fail(/失效/)
  await page.evaluate(()=>{Date.now=window.realNow;delete window.realNow})
  await page.route(base+view,r=>r.fulfill({status:500,json:{error:'PRIVATE_GI'}}),{times:1})
  await press(gi('water'))
  await fail(/本机读取失败/)
  await page.route(base+view,r=>r.fulfill({status:200,json:{...demo,xyz:v.xyz}}),{times:1})
  await press(gi('water'))
  await fail(/不一致/)
  const altered=await water()
  await page.route(base+select,r=>r.fulfill({status:200,json:{...altered,charge:1}}),{times:1})
  await page.check('#gi-state')
  await press(gi('select'))
  await fail(/不一致/)
  const fake={status:200,headers:{'content-type':'application/zip','content-disposition':'attachment; filename="'+archive+'"'},body:Buffer.from('not-a-zip')}
  await water()
  await page.route(base+download,r=>r.fulfill(fake),{times:1})
  await page.check('#gi-coordinates')
  await press(gi('download'))
  await fail(/不一致/)
  const delay=async(url,data)=>{
    let resume,done
    const gate=new Promise(ok=>{resume=ok}),finished=new Promise(ok=>{done=ok})
    const sent=page.waitForRequest(base+url)
    await page.route(base+url,async r=>{
      await gate
      try {await r.fulfill(data)} catch { /* browser may already have aborted */ } finally {done()}
    },{times:1})
    return {sent,release:async()=>{resume();await finished}}
  }
  const late=await delay(view,{status:200,json:demo})
  await press(gi('water'))
  await late.sent
  await press(gi('stop'))
  await selected()
  await late.release()
  assert.ok((await el('#gi-proof').textContent()).includes(v.source_sha256))
  const pending=await delay(select,{status:200,json:v})
  await page.check('#gi-state')
  await press(gi('select'))
  await pending.sent
  await press(gi('abort'))
  await pending.release()
  assert.ok(await page.isDisabled(gi('select'))&&!await page.isChecked('#gi-state'))
  assert.deepEqual(await draft(),original)
  const old=await delay(download,{...fake,body:readFileSync(path.join(work,type+'-gi-ammonium.zip'))})
  await page.check('#gi-coordinates')
  await press(gi('download'))
  await old.sent
  await close()
  await page.waitForSelector(open+':focus')
  await revealFileTool(page,open)
  await press(open)
  await water()
  await old.release()
  await close()
  assert.deepEqual(await draft(),original)
  assert.deepEqual(downloads,[archive,archive])
  console.log('PASS',type,'simulated changed bytes, expiry, malformed replies, abort, late preview and ZIP after closing')

  // Simulate an independent form edit in flight. Even a valid response
  // belongs to the previous draft, which must not receive a new system.
  await revealFileTool(page,open)
  await press(open)
  const preview=await water()
  const switching=await delay(select,{status:200,json:preview})
  await page.check('#gi-state')
  await press(gi('select'))
  await switching.sent
  await page.evaluate(()=>{
    const field=document.querySelector('#direction')
    field.value='另一次编辑'
    field.dispatchEvent(new Event('input',{bubbles:true}))
  })
  await switching.release()
  await fail(/草稿/)
  await close()
  assert.equal(await page.inputValue('#direction'),'另一次编辑')
  assert.equal(await page.locator('.systems').count(),0)
  for(let i=1;i<8;i++) await click('#input '+act('add'))
  assert.equal(await page.locator('.systems '+act('system')).count(),8)
  await revealFileTool(page,open)
  await press(open)
  await post(gi('water'),view)
  await page.waitForSelector('#gi-summary')
  assert.equal(await el('#gi-state').count(),0)
  assert.equal(await el(gi('select')).count(),0)
  assert.ok(await page.isDisabled(gi('download')))
  assert.match(await page.innerText('#gi-report'),/已有 8 套/)
  await close()
  console.log('PASS',type,'simulated stale draft receipt rejected, full draft has no add action')
  assert.ok(writes.slice(start).every(r=>[view,select,download].includes(r.path)))
  await click(act('new'))
  await click(act('confirm'))
  await page.fill('#direction','几何优化与振动频率')
  await revealFileTool(page,open)
  await press(open)
  const fresh=await selected()
  await add(fresh)
  assert.equal(await page.locator('.systems').count(),0)
  await shot('gi-draft')
  const p=await post('#generate','/api/projects')
  assert.equal(p.results.length,0)
  assert.deepEqual(latest('/api/projects').systems,[{name:'Gaussian · '+fresh.formula,format:'xyz',
    role:'primary',text:fresh.xyz,charge:1,multiplicity:1,fragments:[]}])
  assert.ok(p.systems[0].text.includes(fresh.source_sha256))
  hidden(JSON.stringify(p))
  const i=p.plans.findIndex(x=>x.ready&&x.engines.includes('gaussian'))
  assert.ok(i>=0)
  await click(act('focus')+`[data-i="${i}"]`)
  const chosen=await post(act('selectPlan'),'/select')
  assert.equal(chosen.selected_plan_id,p.plans[i].id)
  assert.equal(chosen.results.length,0)
  const [newFile]=await Promise.all([page.waitForEvent('download'),click('.records a[download$=".gjf"]')])
  const deck=readFileSync(await newFile.path(),'utf8')
  assert.match(deck,/\n1 1\nN 0\.0+ 0\.0+ 0\.0+\nH 0\.5900000001 /)
  hidden(deck)
  await shot('gi-regenerated')
  await go(0)
  await wait()
  await revealFileTool(page,open)
  await press(open)
  const rt=await selected(file('second.gjf',deck))
  assert.deepEqual(rt.atoms.map(a=>a.element),['N','H','H','H','H'])
  assert.equal(rt.charge,1)
  await press(gi('clear'))
  const final=await selected()
  await save(final,'before-restart')
  await close()
  assert.deepEqual(await page.request.get(base+'/api/projects/'+p.id).then(r=>r.json()),chosen)
  console.log('PASS',type,'reviewed charge +1 to a new project, generated Gaussian input read back, project unchanged')
  return {body:latest(download),id:p.id}
}
