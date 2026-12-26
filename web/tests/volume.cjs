// Only the executable is a stand-in. Exercise the local service, archive
// verification, browser and two restarts against private synthetic fixtures.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const fs=require('node:fs')
const path=require('node:path')
const sha=b=>createHash('sha256').update(b).digest('hex')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work,reopen})=>{
  const route='/cp2k/volume/',button=s=>act('volume'+s),series='.vg-entry'
  const launch=button('Run'),consent='#volume-consent',approve='#volume-import-consent',file='#volume-import-file'
  const count=s=>page.locator(s).count(),close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const snap=async(selector,name)=>{
    await el(selector).evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('volume-'+name)
  }
  const target=name=>path.join(work,type+'-volume-'+name+'.zip')
  const inspect=async id=>await (await fetch(base+'/api/projects/'+id)).json()
  const label=id=>button('Result')+'[data-volume-id="'+id+'"]'
  const read=async id=>{
    const v=await post(label(id),route+'result')
    assert.equal(v.run_id,id)
    assert.ok(await count('.vg-data'),await page.innerText('#notice'))
    return v
  }
  const preview=async()=>{
    const v=await post(button('Preview'),route+'preview')
    assert.ok(await count('.vg-sampling'),await page.innerText('#notice'))
    assert.equal(v.experiment,'volume')
    assert.deepEqual(v.points.map(t=>t.volume_percent),[94,96,98,100,102,104,106])
    assert.ok(v.points.every(t=>t.k_mesh.join()==='4,4,4'&&t.nominal_points===64&&
      Math.abs(t.volume_a3-5.43**3*t.volume_percent/100)<1e-9&&
      Math.abs(t.scale-Math.cbrt(t.volume_percent/100))<1e-12))
    assert.equal(v.inputs_sha256.d,v.base_input_sha256)
    assert.match(await page.innerText('dialog'),/35 分钟/)
    return v
  }
  const zip=async(v,name,kind)=>{
    const inputs=kind==='inputs'
    const [d]=await Promise.all([page.waitForEvent('download'),el(button(inputs?'Inputs':'Download')).press('Enter')])
    assert.equal(d.suggestedFilename(),'MolWeave-volume-'+kind+'.zip')
    await d.saveAs(target(name))
    await wait()
    const files=JSON.parse(execFileSync(python,['-B','-c',`
import sys,json,hashlib,csv
from zipfile import ZipFile
with ZipFile(sys.argv[1]) as z:
    kind=sys.argv[2]
    manifest=json.loads(z.read("manifest.json"))
    assert manifest["kind"]=="cp2k-volume-"+kind and manifest["source"]["experiment"]=="volume"
    assert set(manifest["files"])==set(z.namelist()) and not z.testzip()
    for line in z.read("SHA256SUMS").decode().splitlines():
        digest,key=line.split("  ",1)
        assert hashlib.sha256(z.read(key)).hexdigest()==digest
    decks={i: z.read(i+"/input.inp").decode() for i in "abcdefg"}
    for k,deck in decks.items():
        assert "SCHEME MONKHORST-PACK 4 4 4" in deck
        assert ("_v_" not in deck if k=="d" else "_v_"+k in deck)
    summary=None
    success=False
    if kind!="inputs":
        summary=json.loads(z.read("summary.json"))
        success=summary["status"]=="success"
        assert "volume.json" in z.namelist()
        assert len(list(csv.DictReader(z.read("points.csv").decode().splitlines())))==7
        if success:
            assert all(b"SYNTHETIC TEST ONLY" in z.read(k+"/output.out") for k in "abcdefg")
            assert all(k+"/forces.csv" in z.namelist() for k in "abcdefg")
            assert b"<script" not in z.read("report.html").lower()
    assert ("volume.svg" in z.namelist()) == success and "comparison.svg" not in z.namelist()
    print(json.dumps([decks,summary]))
`,target(name),kind],{env,encoding:'utf8'}))
    const [decks,summary]=files
    for(const id of 'abcdefg') assert.equal(sha(decks[id]),v.inputs_sha256[id])
    if(inputs) assert.deepEqual(decks,v.decks)
    else for(const k of ['points','minimum_ids','fit','central_fit','origin']) assert.deepEqual(summary[k],v[k])
  }
  if(reopen) {
    await click(act('history'))
    await click(act('open')+'[data-i="'+boot.projects.findIndex(x=>x.id===reopen.id)+'"]')
    await wait()
    await go(2)
    assert.equal((await preview()).ready,false)
    await close()
    if(!reopen.foreign) await click(series+' .cg-history summary')
    const view=await read(reopen.run)
    assert.deepEqual(view.points,reopen.points)
    assert.deepEqual(view.fit,reopen.fit)
    assert.deepEqual(view.origin,reopen.foreign)
    await close()
    assert.ok(!latest(route+'run'))
    if(reopen.foreign) {
      console.log('PASS no-engine restart retained derived volume record, source and seven energies')
      return
    }
    return receive(reopen)
  }
  const index=boot.examples.findIndex(x=>x.name==='晶体硅')
  await click(act('examples'))
  await click(act('example')+'[data-i="'+index+'"]')
  const editor='textarea.structure'
  await page.fill(editor,(await page.inputValue(editor)).replaceAll('5.43','9.9'))
  const draft=await post('#generate','/projects')
  await click(act('focus')+'[data-i="'+draft.plans.findIndex(x=>x.id==='cp2k-pbe'&&x.ready)+'"]')
  await post(act('selectPlan'),'/select')
  await post(button('Preview'),route+'preview',409)
  assert.match(await page.innerText('dialog'),/1000/)
  assert.equal(await count(consent+','+launch+','+button('Inputs')),0)
  await close()
  await click(act('new'))
  const source=await plan('晶体硅','cp2k-pbe')
  await snap(series,'entry')
  const first=await preview()
  assert.equal(first.ready,false)
  assert.equal(await count(consent+','+launch),0)
  await snap('.vg-sampling','no-engine')
  await el('.vg-decks>summary').press('Enter')
  for(const [i,id] of Array.from('abcdefg').entries()){
    const item=page.locator('.vg-decks details').nth(i)
    await item.locator('summary').press('Enter')
    assert.equal(await item.locator('pre').textContent(),first.decks[id])
  }
  await zip(first,'inputs','inputs')
  await close()
  assert.ok(await count(button('Preview')+':focus'))
  assert.deepEqual(await inspect(source.id),source)
  assert.ok(!latest(route+'run'))
  console.log('PASS oversized point refused; seven no-engine PBE inputs, same reference and fixed mesh, ZIP without writing a record')
  await click(act('new'))
  const p=await plan('晶体硅','cp2k-pbe-d3'),plan_id=p.selected_plan_id,root=base+'/api/projects/'+p.id
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await snap(series,'entry-dark')
  await el(button('Preview')).press('Enter')
  await page.waitForSelector(consent)
  await snap('.vg-sampling','preview-dark')
  await el(consent).press('Space')
  assert.ok(await el(launch).isEnabled())
  await close()
  const started=async first=>{
    const v=await preview()
    assert.equal(v.ready,true)
    assert.ok(!await page.isChecked(consent)&&await el(launch).isDisabled())
    await page.check(consent)
    if(first) {
      await zip(v,'d3','inputs')
      assert.ok(!await page.isChecked(consent)&&await el(launch).isDisabled())
      await page.check(consent)
      await snap(consent,'consent-dark')
    }
    const [response]=await Promise.all([page.waitForResponse(r=>r.url()===root+route+'run'),el(launch).press('Enter')])
    assert.deepEqual(latest(route+'run'),{plan_id,preview_id:v.preview_id,consent:true})
    const job=await response.json()
    assert.equal(job.project_id,p.id,job.error)
    return job
  }
  const updated=()=>page.waitForResponse(r=>r.url()===root&&r.request().method()==='GET').then(r=>r.json())
  const batch=updated()
  await started(true)
  const done=await batch
  await wait()
  assert.equal(done.results.length,0)
  assert.ok(!done.grid_runs?.length&&!done.kpoint_runs?.length&&!latest(route+'result'))
  assert.equal(done.volume_runs[0].status,'success')
  const checked=await read(done.volume_runs[0].id)
  assert.deepEqual(checked.minimum_ids,['d'])
  assert.ok(checked.fit.valid&&checked.central_fit.valid)
  assert.ok(Math.abs(checked.fit.volume0_a3-5.43**3)<1e-7)
  assert.ok(Math.abs(checked.fit.bulk_modulus_gpa-4/9*8/5.43**3*27.211386245981*160.2176634)<1e-6)
  assert.equal(await count('.vg-curve svg title'),7)
  await snap('.vg-curve','curve-dark')
  await snap('.vg-fits','fit-dark')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await snap('.vg-curve','curve')
  await snap('.vg-fits','fit')
  await zip(checked,'complete','results')
  await close()
  await go(3)
  assert.equal(await count('article.result'),0)
  await click('.cg-shortcut button')
  console.log('PASS synthetic PBE-D3 queue, seven measured points, analytic example fit and independent results ZIP')


  const second=updated()
  await started(false)
  const limited=await second
  await wait()
  const edge=await read(limited.volume_runs[0].id)
  assert.equal(edge.status,'success')
  assert.deepEqual(edge.minimum_ids,['a'])
  assert.ok(!edge.fit.valid&&!edge.central_fit.valid)
  assert.equal(await count('.vg-curve title'),7)
  assert.equal(await count('.vg-fits table'),0)
  assert.ok((await page.innerText('.vg-fits')).includes(edge.fit.reason))
  await snap('.vg-fits','edge')
  await zip(edge,'edge','results')
  await close()
  console.log('PASS synthetic boundary minimum preserved with all seven energies and no parameter estimates')

  // A transient polling error must not launch a second job on resume.
  await page.route(base+'/api/jobs/*',r=>r.abort(),{times:1})
  await started(false)
  await page.waitForSelector(button('Resume'))
  const after=updated()
  await click(button('Resume'))
  const failed=await after
  await wait()
  const diagnostic=await read(failed.volume_runs[0].id)
  assert.equal(diagnostic.status,'failed')
  assert.deepEqual(diagnostic.points.map(t=>t.status),['success','failed',...Array(5).fill('skipped')])
  assert.ok(diagnostic.points.every(t=>t.relative_mev_per_atom===null))
  assert.equal(await count('.vg-fits,.vg-curve'),0)
  await snap('.vg-data','failure')
  await zip(diagnostic,'failed','results')
  await close()
  await resize(390)
  const stopped=updated()
  const job=await started(false)
  await page.waitForSelector('#grid-cancel:enabled')
  await page.keyboard.press('Escape')
  await el('#grid-cancel').press('Enter')
  const cancelled=await stopped
  await wait()
  assert.deepEqual(latest(route+'cancel'),{plan_id,job_id:job.id})
  assert.equal(cancelled.volume_runs.length,4)
  assert.equal(cancelled.volume_runs[0].status,'cancelled')
  await read(cancelled.volume_runs[0].id)
  assert.equal(await count('.vg-fits,.vg-curve'),0)
  await close()
  assert.equal(writes.filter(w=>w.path.endsWith('/run')).length,4)
  assert.ok(!writes.some(w=>w.path.endsWith('/run')&&!w.path.endsWith(route+'run')))
  console.log('PASS interrupted poll resumed, incomplete SCF diagnostics only and scoped cancellation')

  const patch=(suffix,change)=>page.route(root+route+suffix,async r=>{
    const response=await r.fetch({maxRedirects:0}),data=await response.json()
    change(data)
    await r.fulfill({response,json:data})
  },{times:1})
  for(const edit of [v=>v.decks.a=v.decks.b,v=>v.inputs_sha256.g='0'.repeat(64),
    v=>v.points[2].k_mesh=[5,5,5],v=>v.experiment='kpoints',v=>v.method='WRONG METHOD']) {
    await patch('preview',edit)
    await post(button('Preview'),route+'preview')
    assert.equal(await count('dialog[open],'+launch),0)
  }
  await click(series+' .cg-history summary')
  for(const edit of [v=>v.fit.volume0_a3=999,v=>v.minimum_ids=['b'],v=>v.points[1].relative_mev_per_atom=1]) {
    await patch('result',edit)
    await post(label(checked.run_id),route+'result')
    assert.equal(await count('.vg-curve,'+button('Download')),0)
  }
  // Change our own synthetic source only and verify fail-closed re-reading.
  await read(checked.run_id)
  const folder=path.join(work,type+'-projects',p.id)
  assert.match(p.id,/^[a-f0-9]{32}$/)
  const bundle=JSON.parse(fs.readFileSync(path.join(folder,'project.json'))).volume_runs.find(r=>r.id===checked.run_id).bundle
  assert.match(bundle,/^[a-f0-9]{32}$/)
  const log=path.join(folder,'files',bundle,'volume','c','output.out')
  const raw=fs.readFileSync(log)
  assert.ok(raw.includes('SYNTHETIC TEST ONLY'))
  try {
    fs.appendFileSync(log,'TEST ONLY')
    await post(button('Download'),route+'download',409)
    assert.equal(await count('.vg-curve,'+button('Download')),0)
    await close()
    await post(label(checked.run_id),route+'result',409)
    assert.equal(await count('.vg-curve,'+button('Download')),0)
  } finally {fs.writeFileSync(log,raw)}
  await go(1)
  await click(act('focus')+'[data-i="'+p.plans.findIndex(x=>x.id==='cp2k-pbe')+'"]')
  const change=await post(act('selectPlan'),'/select/preview')
  assert.equal(change.counts.volume_runs,4)
  await click('.replace-plan summary')
  assert.match(await page.innerText('.replace-plan'),/体积扫描 4 批/)
  await close()
  console.log('PASS wrong deck, mesh, summary, method and modified files refused, plan switch warns about volume records')
  return {id:p.id,run:checked.run_id,points:checked.points,fit:checked.fit}

  async function receive(original) {
    const archive=fs.readFileSync(target('complete'))
    await click(act('new'))
    const upload=async(data,field=file)=>{
      const n=writes.length
      await page.setInputFiles(field,{name:'untrusted-name.zip',mimeType:'application/zip',buffer:data})
      assert.equal(writes.length,n)
      assert.equal(await count(approve+','+button('ImportSave')),0)
    }
    const other=await plan('晶体硅','cp2k-pbe')
    await click(button('Import'))
    await upload(archive)
    await post(button('ImportPreview'),route+'import/preview',409)
    assert.equal(await count('.cg-verified,'+approve),0)
    await close()
    assert.deepEqual(await inspect(other.id),other)
    await click(act('new'))
    const q=await plan('晶体硅','cp2k-pbe-d3')
    assert.notEqual(q.id,original.id)
    for(const kind of ['grid','kpoints']) {
      await click(act(kind+'Import'))
      await upload(archive,'#'+kind+'-import-file')
      await post(act(kind+'ImportPreview'),'/cp2k/'+kind+'/import/preview',409)
      assert.equal(await count('.cg-verified'),0)
      await close()
    }
    await resize(320)
    await page.emulateMedia({colorScheme:'dark'})
    await el(button('Import')).press('Enter')
    assert.ok(await count(file+':focus'))
    assert.match(await page.innerText('dialog'),/80 MiB/)
    const verify=()=>post(button('ImportPreview'),route+'import/preview')
    for(const key of ['failed','inputs']) {
      await upload(fs.readFileSync(target(key)))
      await post(button('ImportPreview'),route+'import/preview',409)
    }
    await upload(archive)
    const a=await verify()
    assert.equal(a.origin.archive_sha256,sha(archive))
    assert.equal(a.origin.run_id,original.run)
    assert.deepEqual(a.points,original.points)
    assert.deepEqual(a.fit,original.fit)
    assert.ok(await count('.vg-curve'))
    await snap('.cg-verified','receiver')
    await page.check(approve)
    await upload(archive)
    const b=await verify()
    assert.notEqual(b.preview_id,a.preview_id)
    assert.ok(!await page.isChecked(approve)&&await el(button('ImportSave')).isDisabled())
    assert.deepEqual(await inspect(q.id),q)
    await el(approve).press('Space')
    const request=page.waitForRequest(r=>r.url().endsWith(route+'import/save'))
    const receipt=await post(button('ImportSave'),route+'import/save')
    const headers=await (await request).allHeaders()
    assert.equal(headers['x-grid-plan'],q.selected_plan_id)
    assert.equal(headers['x-grid-preview'],b.preview_id)
    assert.equal(headers['x-grid-consent'],'true')
    assert.ok(!JSON.stringify(headers).includes('untrusted-name'))
    assert.deepEqual(receipt.origin,b.origin)
    assert.notEqual(receipt.run_id,original.run)
    const saved=await inspect(q.id)
    assert.ok(saved.volume_runs.length===1&&!saved.grid_runs?.length&&!saved.kpoint_runs?.length&&!saved.results.length)
    const imported=await read(receipt.run_id)
    assert.deepEqual(imported.points,original.points)
    assert.match(await page.innerText('.cg-result'),/派生复核包/)
    await zip(imported,'review','review')
    await close()
    await click(button('Import'))
    for(const raw of [archive,fs.readFileSync(target('review'))]){
      await upload(raw)
      await post(button('ImportPreview'),route+'import/preview',409)
      assert.equal(await count(approve+','+button('ImportSave')),0)
    }
    assert.deepEqual(await inspect(q.id),saved)
    assert.ok(!latest(route+'run'))
    console.log('PASS no-engine receiver, wrong plan, cross-route / invalid ZIP refused, replacement clears consent, duplicate and derived imports blocked')
    return {...original,id:q.id,run:receipt.run_id,foreign:receipt.origin}
  }
}
