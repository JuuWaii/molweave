// Two real local projects, queue, receipts, restart and HTTP. Only the CP2K
// process / output streams are synthetic. No solver or outside data needed.
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {execFileSync}=require('node:child_process')
const root='/site-grid/',compare=root+'compare',options=compare+'-options',download=compare+'-download'
const check='#sgc-check',project='#sgc-project',batch='#sgc-batch',title='#sgc-heading',save='#sgc-download'
const proof=`import sys,io,csv,json,zipfile
from decimal import Decimal
from hashlib import sha256
from xml.etree import ElementTree
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    names=z.namelist()
    manifest=json.loads(z.read("manifest.json"))
    assert len(set(names))==len(names) and sorted(names)==sorted(manifest["files"])
    assert {n:sha256(z.read(n)).hexdigest() for n in names if n!="SHA256SUMS"}=={n:h for h,n in (s.split("  ") for s in z.read("SHA256SUMS").decode().splitlines())}
    data=json.loads(z.read("comparison.json"))
    assert data["receipt_sha256"]==manifest["receipt_sha256"]
    def rows(name):
        return list(csv.DictReader(io.StringIO(z.read(name+".csv").decode("utf-8-sig"))))
    assert len(rows("levels"))==4 and len(rows("changes"))==5
    pts=[p for k in ("pbe","d3") for p in data["methods"][k]["points"]]
    assert len(pts)==16
    for row,p in zip(rows("points"),pts,strict=True):
        assert row["energy_Eh"]==p["energy_printed"] and row["input_sha256"]==p["input_sha256"]
        assert row["output_sha256"]==p["output_sha256"] and int(row["energy_line"])==p["evidence_lines"]["energy"]
    svg=ElementTree.fromstring(z.read("comparison.svg"))
    assert svg.tag.endswith("}svg")
    for node in svg.iter():
        assert not node.tag.endswith(("}script","}image","}foreignObject"))
        assert not any(k.endswith("href") or k.startswith("on") for k in node.attrib)
    assert all(s in "".join(svg.itertext()) for s in ("PBE-D3","Ry","kJ/mol",data["receipt_sha256"]))
    lines=svg.findall('.//{*}line')
    bars=[Decimal(r['delta']['exact_eh']) for r in data['rows']]
    scale=max(map(abs,bars))
    origin=Decimal(lines[0].get('x1'))
    span=max(abs(Decimal(l.get('x2'))-origin) for l in lines)
    assert origin>span>0 and scale>0
    for line,delta,label in zip(lines,bars,rows('levels'),strict=True):
        assert Decimal(line.get('x1'))==origin
        assert abs(Decimal(line.get('x2'))-origin-delta*span/scale)<Decimal('0.000001')
        assert Decimal(label['delta_Eh'])==delta
        assert Decimal(label['delta_kJ_mol'])==delta*Decimal(data['kj_mol_per_eh'])
    print(json.dumps(data))`

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,boot,work,python,env,reopen})=>{
  const key=(selector,k='Enter')=>el(selector).press(k)
  const seen=selector=>page.waitForSelector(selector)
  const absent=async selector=>assert.equal(await page.locator(selector).count(),0,selector)
  const direct=(id,suffix,data)=>page.request.post(base+'/api/projects/'+id+suffix,{
    data,headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const replay=async(id,ticket)=>assert.equal((await direct(id,download,ticket)).status(),409)
  const ticket=v=>({...latest(compare),preview_id:v.preview_id,consent:true})
  const revoked=v=>page.waitForResponse(r=>r.url().endsWith(compare+'-revoke')&&r.request().postDataJSON().preview_id===v.preview_id)
  const calls=suffix=>writes.filter(w=>w.path.endsWith(suffix)).length
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  async function local(reverse) {
    if(reverse) await key(act('siteSwap'))
    await post(act('siteCheck'),'/site-energy/preview')
    await post(act('siteGrid'),root+'preview')
    const result=await post('#sgr-open',root+'local')
    await seen('#sgr-plan')
    return result.local
  }
  async function generate(reverse) {
    const v=await local(reverse)
    assert.equal(v.ready,true,v.detail)
    await key('#sgr-consent','Space')
    const pending=page.waitForResponse(r=>r.url().endsWith(root+'result'))
    await post('#sgr-start',root+'run')
    const out=await (await pending).json()
    await seen('#sgr-result')
    assert.equal(out.local.status,'success')
    return out.local.id
  }
  async function make(method) {
    const p=await plan('MgO(001) 与水的双面位点对照',method)
    await go(2)
    await key('[data-engine=cp2k]')
    await key('#consent','Space')
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url()===base+'/api/projects/'+p.id&&r.request().method()==='GET'),key(act('confirm'))])
    const saved=await response.json()
    assert.equal(saved.results.length,5)
    await wait()
    await key(act('siteOpen'))
    const ab=await generate(false)
    if(method==='cp2k-pbe-d3'){
      await key('#sgr-compare')
      assert.match(await el('#sgr-comparison').innerText(),/还缺另一份 PBE/)
      await absent(project)
      await key('#sgc-back')
      await seen('#sgr-single')
    }
    const ba=await generate(true)
    await close()
    return {id:p.id,ab,ba}
  }
  async function open(p,reverse=false) {
    const before=calls(options)
    await key(act('history'))
    await Promise.all([
      page.waitForResponse(r=>r.url()===base+'/api/projects/'+p.id&&r.request().method()==='GET'),
      key(act('open')+'[data-project="'+p.id+'"]')])
    await wait()
    await seen(act('siteOpen'))
    await key(act('siteOpen'))
    const v=await local(reverse)
    if(reopen) assert.equal(v.ready,false)
    await post('[data-grid-run="'+(reverse?p.ba:p.ab)+'"]',root+'result')
    await seen('#sgr-compare')
    await key('#sgr-compare')
    assert.equal(await el(project).inputValue(),'')
    assert.equal(await el('#sgc-load').isDisabled(),true)
    assert.equal(calls(options),before)
    await absent(title+','+save)
  }
  async function choose(p,reverse=false) {
    const before=calls(compare)
    await page.selectOption(project,p.id)
    const v=await post('#sgc-load',options)
    assert.equal(v.other_project_id,p.id)
    assert.equal(v.batches.length,2)
    await seen(batch)
    assert.equal(await el(batch).inputValue(),'')
    assert.equal(await el(check).isDisabled(),true)
    await page.selectOption(batch,reverse?p.ba:p.ab)
    assert.equal(calls(compare),before)
  }
  async function read(reverse=false) {
    const out=await post(check,compare)
    await seen(title+',#sgc-status:not([hidden])')
    assert.equal(await el(title).isVisible(),true,await el('#sgc-status').textContent())
    assert.match(await el(title).innerText(),/有正有负/)
    assert.equal(await el(save).isDisabled(),true)
    const expected=[0.0003,-0.0002,0,-1e-15]
    assert.deepEqual(out.rows.map(r=>Number(r.delta.exact_eh)),expected.map(n=>reverse&&n?-n:n))
    for(const m of Object.values(out.methods))assert.deepEqual(m.systems,reverse?['s2','s1']:['s1','s2'])
    return out
  }
  async function deliver(id,other,v) {
    const permit=ticket(v)
    await key('#sgc-consent','Space')
    const [file]=await Promise.all([page.waitForEvent('download'),key(save)])
    assert.equal(file.suggestedFilename(),'MolWeave-site-grid-compare.zip')
    const output=path.join(work,type+'-compare.zip')
    await file.saveAs(output)
    const saved=execFileSync(python,['-B','-c',proof,output],{env,encoding:'utf8'})
    const {preview_id,expires_in,...data}=v
    assert.deepEqual(JSON.parse(saved),data)
    for(const secret of [id,other,preview_id,'SYNTHETIC TEST ONLY','site-grid-local/',env.MOLWEAVE_HOME])
      assert.ok(!saved.includes(secret))
    assert.deepEqual(latest(download),permit)
    await absent(save+','+title)
    await replay(id,permit)
  }

  if(reopen){
    const {pbe,d3,old,rows}=reopen
    assert.equal(boot.capabilities.cp2k.available,false)
    await replay(pbe.id,old)
    await open(d3)
    await choose(pbe)
    const cold=await read()
    assert.deepEqual(cold.rows,rows)
    await deliver(d3.id,pbe.id,cold)
    const beforeReload=ticket(await read())
    await page.reload()
    await seen('#generate')
    await replay(d3.id,beforeReload)
    await page.clock.install()
    await open(d3)
    await choose(pbe)
    const expiring=await read()
    const [expired]=await Promise.all([revoked(expiring),page.clock.fastForward(601000)])
    assert.equal(expired.status(),200)
    await absent(title+','+save)
    await replay(d3.id,ticket(expiring))
    await close()
    assert.equal(calls(root+'run'),0)
    console.log('PASS',type,'cold restart without engine, reload and expiry, reversed method order, exact CSV/JSON/SVG archive')
    return
  }

  const d3=await make('cp2k-pbe-d3')
  await click(act('new'))
  const pbe=await make('cp2k-pbe')
  assert.equal(calls(root+'run'),4)
  await open(pbe)
  await choose(d3,true)
  await post(check,compare,409)
  await seen('#sgc-status:not([hidden])')
  await absent(save+','+title)
  assert.match(await el('#sgc-status').innerText(),/方向|顺序|反向/)
  await choose(d3)
  const v=await read()
  const permit=ticket(v)
  assert.equal(await el(title).evaluate(x=>document.activeElement===x),true)
  await shot('compare')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await key('[data-level="0"]','ArrowDown')
  assert.equal(await el('[data-level="1"]').getAttribute('aria-pressed'),'true')
  await el(title).evaluate(x=>x.scrollIntoView({block:'start'}))
  await shot('compare-dark')
  await page.keyboard.press('End')
  assert.equal(await el('[data-level="3"]').getAttribute('aria-pressed'),'true')
  const reading=await el('#sgc-reading').innerText()
  for(const m of Object.values(v.methods))for(const p of m.points.slice(-2))assert.ok(reading.includes(p.energy_printed))
  assert.ok(reading.includes(v.rows[3].delta.exact_eh))
  await key('#sgc-steps summary')
  await key('#sgc-proof>summary')
  assert.equal(await page.locator('[data-sgc-point]').count(),16)
  const point=v.methods.pbe.points[0],detail='[data-sgc-point="pbe-'+point.folder+'"]'
  await key(detail+' summary')
  assert.ok((await el(detail).innerText()).includes(point.input_sha256))
  await shot('compare-proof')
  await key('#sgc-consent','Space')
  const [reset]=await Promise.all([revoked(v),page.selectOption(batch,'')])
  assert.equal(reset.status(),200)
  await absent(title+','+save)
  await replay(pbe.id,permit)
  console.log('PASS',type,'one project, opt-in selection, opposite A/B rejected, keyboard, signed readings, 320 dark, revoked on change')
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  await page.selectOption(batch,d3.ab)
  let release,arrive
  const hold=new Promise(resolve=>{release=resolve})
  const pending=new Promise(resolve=>{arrive=resolve})
  await page.route('**'+compare,async route=>{
    const response=await route.fetch({maxRedirects:0})
    arrive(await response.json())
    await hold
    await route.fulfill({response})
  },{times:1})
  await key(check)
  const late=await pending
  const cleanup=revoked(late)
  await page.selectOption(project,'')
  release()
  assert.equal((await cleanup).status(),200)
  await absent(title+','+save)
  await replay(pbe.id,{...permit,preview_id:late.preview_id})
  // Change one *synthetic* peer log between comparison and export.
  // Neither its old receipt nor the other method can stand in for it.
  await choose(d3)
  const changed=await read()
  const dir=path.join(env.MOLWEAVE_HOME,d3.id,'site-grid-local')
  const names=fs.readdirSync(dir).filter(n=>n.startsWith(d3.ab+'-')&&/^[a-f0-9]{12}-[a-f0-9]{64}$/.test(n))
  assert.equal(names.length,1)
  const file=path.join(dir,names[0],'7as1','run.out')
  const original=fs.readFileSync(file)
  await key('#sgc-consent','Space')
  try {
    fs.appendFileSync(file,'\nCHANGED\n')
    await post(save,download,409)
    await page.waitForSelector(title,{state:'detached'})
    await absent(save)
    await seen('#sgc-status:not([hidden])')
  } finally {fs.writeFileSync(file,original)}
  await replay(pbe.id,ticket(changed))
  await choose(d3)
  const fresh=await read()
  const [left]=await Promise.all([revoked(fresh),key('#sgc-back')])
  assert.equal(left.status(),200)
  await absent(title+','+save)
  await seen('#sgr-single')
  const [single]=await Promise.all([page.waitForEvent('download'),key('#sgr-download')])
  assert.equal(single.suggestedFilename(),'MolWeave-site-grid-local.zip')
  assert.equal(await single.failure(),null)
  await close()
  await open(pbe,true)
  await choose(d3,true)
  const reversed=await read(true)
  await deliver(pbe.id,d3.id,reversed)
  await close()
  assert.equal(calls(root+'run'),4)
  const {preview_id,consent,...body}=permit
  const stillValid=await direct(pbe.id,compare,body)
  assert.equal(stillValid.status(),200)
  console.log('PASS',type,'late result discarded, changed peer log rejected, independent single-batch grant, simultaneous A/B reversal, download and replay')
  return {d3,pbe,rows:v.rows,old:{...permit,preview_id:(await stillValid.json()).preview_id}}
}
