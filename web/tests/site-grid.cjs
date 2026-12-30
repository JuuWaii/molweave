// Genuine HTTP, project, deck generator, log parser and downloads. Only the
// CP2K streams are invented fixtures. No external solver or sampling service.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const root='/site-grid/',prepare=root+'preview',verify=root+'verify',review=root+'download'
const command='cp2k -i deck.inp -o run.out'
const expected=['0.001000000000001','0.001200000000001','0.000900000000001','0.001000000000000']
const fingerprint=b=>createHash('sha256').update(b).digest('hex')
const proof=`import sys,io,csv,json,zipfile
from hashlib import sha256
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    names=z.namelist()
    manifest=json.loads(z.read("manifest.json"))
    assert len(set(names))==len(names) and sorted(names)==sorted(manifest["files"])
    assert {n:sha256(z.read(n)).hexdigest() for n in names if n!="SHA256SUMS"}=={n:h for h,n in (s.split("  ") for s in z.read("SHA256SUMS").decode().splitlines())}
    def rows(name):
        return list(csv.DictReader(io.StringIO(z.read(name+".csv").decode("utf-8-sig"))))
    data=json.loads(z.read(sys.argv[2]+".json"))
    assert data["batch_sha256"]==manifest["batch_sha256"]
    assert len(rows("points"))==8 and z.read("README.txt")
    if sys.argv[2]=="batch":
        assert manifest["kind"]=="site-grid-inputs"
        assert len([n for n in names if n.endswith(".inp")])==8 and not any(n.endswith(".out") for n in names)
        for p in data["points"]:
            deck=z.read(p["folder"]+"/deck.inp")
            assert sha256(deck).hexdigest()==p["input_sha256"]
            assert ("CUTOFF "+str(p["cutoff_ry"])+"\\n").encode() in deck
            assert ("REL_CUTOFF "+str(p["rel_cutoff_ry"])+"\\n").encode() in deck
            assert b"EPS_SCF 1.0E-7" in deck and b"ENERGY_FORCE" in deck
    else:
        if len(sys.argv)==4:
            assert sys.argv[3]=="local" and manifest["kind"]=="site-grid-local"
            assert data["local"]["status"]=="success" and data["local"]["completed"]==8
            assert "本机受控" in z.read("README.txt").decode()
        else:
            assert manifest["kind"]=="site-grid-review"
        assert not any(n.endswith((".inp",".out",".xyz",".vasp")) for n in names)
        assert [r["energy_Eh"] for r in rows("points")]==[p["energy_printed"] for p in data["points"]]
        assert [r["delta_Eh_per_cell"] for r in rows("differences")]==[r["delta"]["exact_eh"] for r in data["rows"]]
        assert [r["change_Eh_per_cell"] for r in rows("changes")]==[r["change"]["exact_eh"] for r in data["changes"]]
    print(json.dumps(data))
`

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,boot,work,python,env,reopen})=>{
  const open=act('siteOpen'),check=act('siteCheck'),start=act('siteGrid'),swap=act('siteSwap')
  const results='#sg-results',input='#sg-input',submit='#sg-verify',save='#sg-download'
  const press=(s,key='Enter')=>el(s).press(key)
  const show=s=>page.waitForSelector(s)
  const absent=async s=>assert.equal(await page.locator(s).count(),0,s)
  const message=()=>el('#sg-status').innerText()
  const request=path=>page.waitForResponse(r=>r.url().endsWith(path)&&r.request().method()==='POST')
  const pressAndRead=async(s,path,status=200)=>{
    const [resp]=await Promise.all([request(path),press(s)])
    const body=await resp.json()
    assert.equal(resp.status(),status,body.error||path)
    return body
  }
  const current=async id=>(await page.request.get(base+'/api/projects/'+id)).json()
  const direct=(suffix,data)=>page.request.post(base+'/api/projects/'+p.id+suffix,
    {headers:{'X-MolWeave-Token':boot.token,Origin:base},data})
  const screenshot=async(s,name)=>{
    await el(s).evaluate(x=>x.scrollIntoView({block:'start'}))
    await shot('sg-'+name)
  }
  const zip=path.join(work,type+'-sg-returned.zip'),bad=path.join(work,type+'-sg-swapped.zip')
  const folder=path.join(work,type+'-sg-local-only')
  const run=(script,...args)=>execFileSync(python,['-IB','-c',script,...args],{env,encoding:'utf8'})
  async function archive(button,name,v,tag=''){
    const [item]=await Promise.all([page.waitForEvent('download'),press(button)])
    assert.equal(item.suggestedFilename(),'MolWeave-site-grid-'+name+'.zip')
    const file=path.join(work,type+'-sg-'+name+tag+'.zip')
    await item.saveAs(file)
    const {preview_id,expires_in,...payload}=v
    const data=JSON.parse(run(proof,file,name==='inputs'?'batch':'review'))
    assert.deepEqual(data,payload)
    for(const hidden of [p.id,p.name,preview_id,...p.systems.map(s=>s.name),folder])
      assert.ok(!JSON.stringify(data).includes(hidden))
    return file
  }
  async function begin(reverse=false){
    const source=await pressAndRead(check,'/site-energy/preview')
    const q=latest('/site-energy/preview')
    await show(start)
    assert.equal(await el(start).isEnabled(),true)
    const v=await pressAndRead(start,prepare)
    assert.deepEqual(latest(prepare),{...q,records:q.records.slice(0,2)})
    assert.deepEqual(v.source.records,source.records.slice(0,2))
    assert.equal(v.source.frozen,null)
    assert.equal(v.command,command)
    assert.deepEqual(v.points.map(s=>s.folder),Array.from('abcd').flatMap(k=>
      (reverse?['s2','s1']:['s1','s2']).map(id=>'7'+k+id)))
    await show(input+',#sg-status.site-error')
    assert.equal(await page.locator(input).count(),1,await message())
    assert.ok(await el(input).isDisabled()&&await el(submit).isDisabled())
    assert.ok(!await page.isChecked('#sg-input-ok'))
    assert.ok(await el('#site-grid h3').evaluate(h=>document.activeElement===h))
    return v
  }
  async function select(file=zip,dir=false) {
    const n=writes.length
    await page.setInputFiles(dir?'#sg-folder':'#sg-file',file)
    assert.equal(writes.length,n)
    assert.ok(await el(submit).isDisabled())
    assert.ok(!await page.isChecked('#sg-verify-ok'))
    await press('#sg-verify-ok','Space')
    assert.ok(await el(submit).isEnabled())
  }
  async function read(reverse=false,dir=false) {
    const v=await pressAndRead(submit,verify)
    const data=latest(verify)
    assert.equal(data.consent,true)
    assert.equal(data.records.length,2)
    if(dir){
      assert.equal(Object.keys(data.files).length,16)
      assert.equal(v.archive_sha256,null)
      for(const t of v.points) for(const [key,file] of [['input','deck.inp'],['output','run.out']])
        assert.equal(fingerprint(Buffer.from(data.files[t.folder+'/'+file],'base64')),t[key+'_sha256'])
      assert.doesNotMatch(JSON.stringify(data.files),/local-only|secret\.txt/)
    } else {
      assert.deepEqual(Buffer.from(data.archive,'base64'),fs.readFileSync(zip))
      assert.equal(v.archive_sha256,fingerprint(fs.readFileSync(zip)))
    }
    await show(results+',#sg-status.site-error')
    assert.equal(await page.locator(results).count(),1,await message())
    assert.deepEqual(v.rows.map(r=>r.delta.exact_eh),expected.map(e=>reverse?'-'+e:e))
    assert.equal(v.changes[4].change.eh,reverse?1e-15:-1e-15)
    assert.equal(v.changes[5].change.eh,reverse?-1e-15:1e-15)
    for(const r of v.rows) {
      const row=await el('[data-grid-row="'+r.key+'"]').innerText()
      for(const d of [r.delta,r.vs_base])assert.ok(row.includes(d.exact_eh+' Eh'))
      assert.match(row,/kJ\/mol/)
    }
    await press('#sg-proof summary')
    for(const t of v.points) {
      const proof=await el('[data-grid-point="'+t.folder+'"]').innerText()
      assert.ok(proof.includes(t.energy_printed+' Eh')&&proof.includes(t.output_sha256)&&proof.includes(t.input_sha256))
      assert.ok(proof.includes('能量第 '+t.evidence_lines.energy+' 行'))
    }
    await press('#sg-proof summary')
    await press('#sg-changes summary')
    assert.equal(await page.locator('[data-grid-change]').count(),4)
    await press('#sg-changes summary')
    return v
  }

  let p
  if(reopen) {
    assert.equal(boot.capabilities.cp2k.available,false)
    await press(act('history'))
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await show(open)
    p=await current(reopen.id)
    assert.deepEqual(p,reopen.project)
    assert.equal((await direct(review,reopen.request)).status(),409)
    await press(open)
    await begin()
    await select()
    const v=await read()
    assert.equal(v.receipt_sha256,reopen.receipt)
    await archive(save,'review',v,'-reopened')
    assert.deepEqual(await current(p.id),p)
    assert.ok(!writes.some(x=>x.path.endsWith('/run')||x.path.endsWith(root+'inputs')))
    console.log('PASS',type,'cold restart, no engine, old ticket denied, fresh review without a new task, same readout')

    // Advance the page clock only. The local service still has live tickets.
    await page.clock.install()
    const expire=async v=>{
      const [resp]=await Promise.all([request(root+'revoke'),page.clock.fastForward((v.expires_in+1)*1000)])
      assert.equal(resp.status(),200)
      assert.deepEqual(latest(root+'revoke'),{preview_id:v.preview_id})
      await show('#sg-retry')
      assert.match(await message(),/过期/)
      await absent(results+','+save+','+input)
    }
    const first=await pressAndRead(act('sgAgain'),prepare)
    await show(input)
    await select()
    await expire(first)
    await press('#sg-retry')
    await show(input)
    assert.equal(await page.isChecked('#sg-verify-ok'),false)
    await select()
    const timed=await read()
    await expire(timed)
    await press('#sg-retry')
    await show(input)
    const [cancel]=await Promise.all([request(root+'revoke'),page.keyboard.press('Escape')])
    assert.equal(cancel.status(),200)
    assert.ok(await el(open).evaluate(e=>e===document.activeElement))
    await absent('#site-grid')
    assert.deepEqual(await current(p.id),p)
    console.log('PASS',type,'both ticket expiries, clear consent and result, Escape and return focus')
    return
  }
  const chosen=await plan('MgO(001) 与水的双面位点对照','cp2k-pbe-d3')
  await go(2)
  await press('[data-engine=cp2k]')
  await press('#consent','Space')
  const [response]=await Promise.all([
    page.waitForResponse(r=>r.url()===base+'/api/projects/'+chosen.id&&r.request().method()==='GET'),press(act('confirm'))])
  p=await response.json()
  assert.equal(p.results.length,5)
  await wait()
  await press(open)
  await page.selectOption('#site-mode','5')
  await absent(start)
  const initial=await begin()
  assert.equal(await el('#site-S').isVisible(),false)
  await screenshot('#site-grid','plan')
  await press('#sg-input-ok','Space')
  const inputs=await archive(input,'inputs',initial)
  assert.deepEqual(latest(root+'inputs'),{...latest(prepare),preview_id:initial.preview_id,consent:true})
  await absent(input)
  assert.match(await el('#sg-guide').innerText(),/cp2k -i deck\.inp -o run\.out/)
  run(`import sys,runpy,zipfile
from pathlib import Path
inputs=Path(sys.argv[1]).read_bytes()
returned=runpy.run_path("tests/solid/site_grid_fixture.py")["returned"]
Path(sys.argv[2]).write_bytes(returned(inputs))
Path(sys.argv[3]).write_bytes(returned(inputs,"swap"))
folder=Path(sys.argv[4])
with zipfile.ZipFile(sys.argv[2]) as z:
    for name in z.namelist():
        dest=folder/name
        assert dest.resolve().is_relative_to(folder.resolve())
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(z.read(name))
(folder/"secret.txt").write_text("ignore me")
`,inputs,zip,bad,folder)
  await select()
  const first=await read()
  assert.equal(first.batch_sha256,initial.batch_sha256)
  await screenshot(results,'deltas')
  await archive(save,'review',first)
  const used=latest(review)
  assert.deepEqual(used,{...latest(verify),preview_id:first.preview_id})
  await absent(save)
  assert.equal((await direct(review,used)).status(),409)
  assert.deepEqual(await current(p.id),p)
  console.log('PASS',type,'5-to-2 scope, consent, 8 independently hashed inputs, synthetic logs, 4 deltas, 6 changes, signed 1e-15 Eh, review CSV/JSON and replay denial')

  await press(swap)
  await absent('#site-grid')
  assert.equal(await page.inputValue('#site-A'),'s2')
  await page.selectOption('#site-mode','2')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  const other=await begin(true)
  assert.notEqual(other.batch_sha256,initial.batch_sha256)
  await screenshot('#site-grid','mobile')
  await select(folder,true)
  assert.match(await el('#sg-chosen').innerText(),/忽略 1 个/)
  const reversed=await read(true,true)
  await screenshot(results,'reversed')
  await archive(save,'review',reversed,'-reverse')
  for(let i=0;i<4;i++)assert.equal(first.rows[i].delta.kj_mol,-reversed.rows[i].delta.kj_mol)
  await press(act('sgAgain'))
  await show(input)
  await absent(results)
  assert.ok(await el(submit).isDisabled())
  await select(bad)
  await pressAndRead(submit,verify,422)
  await show('#sg-retry')
  assert.match(await message(),/7[ab]s[12]/)
  await absent(save)
  await screenshot('#sg-status','error')
  await press('#sg-retry')
  await show(input)
  await select()
  // Result must not survive a response for another selection.
  await page.route('**'+verify,async route=>{
    const response=await route.fetch({maxRedirects:0}),v=await response.json()
    v.rows[3].vs_base.exact_eh='0'
    await route.fulfill({response,json:v})
  },{times:1})
  await pressAndRead(submit,verify)
  await show('#sg-retry')
  assert.match(await message(),/不一致/)
  await absent(results)
  await absent(save)
  // A valid project output is not the requested independent baseline run.
  await press('#sg-retry')
  await show(input)
  const log=p.files.find(f=>f.kind==='log'&&f.system_id==='s1'&&f.run_id===p.results[0].run_id)
  assert.equal(log.path,'results/'+p.results[0].run_id+'/output/s1-cp2k-pbe-d3.out')
  assert.match(log.bundle,/^[0-9a-f]{32}$/)
  const original=fs.readFileSync(path.join(env.MOLWEAVE_HOME,p.id,'files',log.bundle,log.path))
  assert.match(original.toString(),/SYNTHETIC TEST ONLY/)
  const point=path.join(folder,'7as1','run.out'),fresh=fs.readFileSync(point)
  try {
    fs.writeFileSync(point,original)
    await select(folder,true)
    await pressAndRead(submit,verify,422)
    await show('#sg-retry')
    assert.match(await message(),/7as1/)
    await absent(results+','+save)
  } finally {fs.writeFileSync(point,fresh)}
  const permission=await pressAndRead('#sg-retry',prepare)
  await show(input)
  console.log('PASS',type,'swap, folder whitelist, 320px dark, wrong and reused project logs, fresh preview, forged delta rejected')
  const denied=await direct(root+'inputs',{...latest(prepare),preview_id:permission.preview_id,consent:false})
  assert.equal(denied.status(),403)
  await press('#sg-input-ok','Space')
  await pressAndRead(input,root+'inputs',409)
  await show('#sg-retry')
  await absent(results+','+save)
  const ticket=await pressAndRead('#sg-retry',prepare)
  await show(input)
  await select()
  const n=writes.length
  await page.setInputFiles('#sg-file',{name:'empty.zip',mimeType:'application/zip',buffer:Buffer.alloc(0)})
  assert.equal(await page.isChecked('#sg-verify-ok'),false)
  assert.ok(await el(submit).isDisabled())
  assert.match(await el('#sg-chosen').innerText(),/非空/)
  assert.equal(n,writes.length)
  await select()
  let release,arrive,finish
  const hold=new Promise(resolve=>{release=resolve})
  const pending=new Promise(resolve=>{arrive=resolve})
  const finished=new Promise(resolve=>{finish=resolve})
  await page.route('**'+verify,async route=>{
    const response=await route.fetch({maxRedirects:0})
    arrive({status:response.status(),body:await response.json()})
    await hold
    try {await route.fulfill({response})} finally {finish()}
  },{times:1})
  await press(submit)
  const late=await pending
  assert.equal(late.status,200)
  const revoked=page.waitForResponse(r=>r.url().endsWith(root+'revoke')&&r.request().postDataJSON().preview_id===ticket.preview_id)
  await press(act('sgStop'))
  assert.equal((await revoked).status(),200)
  const cleanup=page.waitForResponse(r=>r.url().endsWith(root+'revoke')&&r.request().postDataJSON().preview_id===late.body.preview_id)
  release()
  await finished
  await cleanup
  assert.match(await message(),/取消/)
  await absent(save+','+results)
  assert.equal((await direct(review,{...latest(verify),preview_id:late.body.preview_id})).status(),409)
  console.log('PASS',type,'denied consent, invalidated input, file replacement, cancellation while verified response in transit and replay denied')
  await press(act('sgBack'))
  await absent('#site-grid')
  await press(swap)
  const valid=await begin()
  await select()
  const final=await read()
  // Issue a separate, unconsumed ticket that closing the dialog cannot revoke.
  const active=await direct(prepare,latest(prepare))
  assert.equal(active.status(),200)
  const payload={...latest(verify),preview_id:(await active.json()).preview_id}
  const verified=await direct(verify,payload)
  assert.equal(verified.status(),200)
  const requestData={...payload,preview_id:(await verified.json()).preview_id}
  assert.notEqual(requestData.preview_id,final.preview_id)
  assert.equal(latest(verify).preview_id,valid.preview_id)
  assert.deepEqual(await current(p.id),p)
  return {id:p.id,project:p,receipt:final.receipt_sha256,request:requestData}
}
module.exports.proof=proof
