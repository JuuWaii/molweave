// Real local queues, files, re-verification and imports. Only the CP2K
// configuration and process output are synthetic. Reopen without that fixture.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const fs=require('node:fs')
const path=require('node:path')
const sha=bytes=>createHash('sha256').update(bytes).digest('hex')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work,reopen})=>{
  const prefix='/cp2k/kpoints/',action=s=>act('kpoints'+s)
  const preview=action('Preview'),run=action('Run'),result=action('Result'),consent='#kpoints-consent'
  const open=action('Import'),file='#kpoints-import-file',verify=action('ImportPreview'),save=action('ImportSave')
  const approve='#kpoints-import-consent',panel='#kpoints-import-panel'
  const target=name=>path.join(work,type+'-kpoints-'+name+'.zip')
  const count=s=>page.locator(s).count(),visible=s=>el(s).isVisible()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const screen=async(s,name)=>{
    await el(s).evaluate(x=>x.scrollIntoView({block:'center'}))
    await shot('kpoints-'+name)
  }
  const read=async id=>(await fetch(base+'/api/projects/'+id)).json()
  const history=async id=>{
    await click(act('history'))
    await click(act('open')+`[data-i="${boot.projects.findIndex(x=>x.id===id)}"]`)
    await wait()
    await go(2)
  }
  let downloads=0
  page.on('download',()=>downloads++)
  async function zip(view,name,kind='inputs') {
    const inputs=kind==='inputs',success=view.status==='success'
    const [d]=await Promise.all([page.waitForEvent('download'),el(action(inputs?'Inputs':'Download')).press('Enter')])
    assert.equal(d.suggestedFilename(),'MolWeave-kpoints-'+kind+'.zip')
    await d.saveAs(target(name))
    await wait()
    const data=JSON.parse(execFileSync(python,['-B','-c',`
from zipfile import ZipFile
import csv,hashlib,json,sys
with ZipFile(sys.argv[1]) as z:
    names=set(z.namelist())
    assert z.testzip() is None and len(names)==len(z.namelist())
    meta=json.loads(z.read("manifest.json"))
    assert meta["kind"]=="cp2k-kpoints-"+sys.argv[2] and meta["source"]["experiment"]=="kpoints"
    assert names==set(meta["files"]) and {"LICENSE","NOTICE","README.md"}<=names
    assert "grid.json" not in names and not any(x.startswith("d/") for x in names)
    for row in z.read("SHA256SUMS").decode().splitlines():
        digest,item=row.split("  ",1)
        assert hashlib.sha256(z.read(item)).hexdigest()==digest
    decks={i:z.read(i+"/input.inp").decode() for i in "abc"}
    for i,n in zip("abc","345"):
        assert "SCHEME MONKHORST-PACK "+" ".join(n*3) in decks[i]
        assert "CUTOFF 500" in decks[i] and "REL_CUTOFF 60" in decks[i]
        assert "ENERGY_FORCE" in decks[i] and "_k_"+i in decks[i]
    summary=None
    if sys.argv[2]=="inputs":
        assert not {"kpoints.json","points.csv","summary.json"}&names
    else:
        summary=json.loads(z.read("summary.json"))
        assert len(list(csv.DictReader(z.read("points.csv").decode().splitlines())))==3
        assert "kpoints.json" in names
        if summary["status"]=="success":
            assert all(b"SYNTHETIC TEST ONLY" in z.read(i+"/output.out") for i in "abc")
            for name,num in [("comparisons",3),("force-deltas",24)]:
                assert len(list(csv.DictReader(z.read(name+".csv").decode().splitlines())))==num
            assert "comparison.svg" in names
        else:
            assert not {"comparisons.csv","force-deltas.csv","comparison.svg"}&names
    print(json.dumps([meta["source"],decks,summary]))
`,target(name),kind],{env,encoding:'utf8'}))
    const [source,decks,summary]=data
    assert.equal(source.source_sha256,view.source_sha256)
    for(const id of 'abc') assert.equal(sha(decks[id]),view.inputs_sha256[id])
    if(inputs) assert.deepEqual(decks,view.decks)
    else {
      assert.deepEqual(summary.points,view.points)
      assert.deepEqual(summary.comparisons,view.comparisons)
      assert.equal(Boolean(summary.comparisons.length),success)
      assert.deepEqual(summary.origin,view.origin)
    }
  }
  const upload=async raw=>{
    const start=writes.length
    await page.setInputFiles(file,{name:'untrusted-name.ZIP',mimeType:'application/octet-stream',buffer:raw})
    assert.equal(writes.length,start)
    assert.equal(await count(approve+','+save+',.cg-verified'),0)
  }
  const review=async id=>{
    const view=await post(result+'[data-kpoints-id="'+id+'"]',prefix+'result')
    assert.equal(view.run_id,id)
    assert.equal(view.experiment,'kpoints')
    return view
  }
  if(reopen) {
    await history(reopen.id)
    const unavailable=await post(preview,prefix+'preview')
    assert.equal(unavailable.ready,false)
    await close()
    if(reopen.foreign) {
      const saved=await review(reopen.run)
      assert.deepEqual(saved.origin,reopen.foreign)
      assert.deepEqual(saved.comparisons,reopen.rows)
      assert.match(await page.innerText('dialog'),/派生复核包/)
      assert.ok(!latest(prefix+'run'))
      console.log('PASS second no-engine restart retained imported origin, energies and force comparisons')
      return
    }
    await click('.kg-entry .cg-history summary')
    const view=await review(reopen.run)
    assert.deepEqual(view.comparisons,reopen.rows)
    await close()
    console.log('PASS no-engine restart and re-verification of native k-point batch')
    return receive(reopen)
  }

  for(const [length,issue] of [['9.0',/3×3×3.*重复/],['3.2',/9×9×9.*512/]]) {
    const index=boot.examples.findIndex(x=>x.name==='晶体硅')
    await click(act('examples'))
    await click(act('example')+'[data-i="'+index+'"]')
    const editor='textarea.structure'
    await page.fill(editor,(await page.inputValue(editor)).replaceAll('5.43',length))
    const draft=await post('#generate','/projects')
    const planIndex=draft.plans.findIndex(x=>x.id==='cp2k-pbe'&&x.ready)
    await click(act('focus')+'[data-i="'+planIndex+'"]')
    await post(act('selectPlan'),'/select')
    await post(preview,prefix+'preview',409)
    assert.match(await page.innerText('dialog'),issue)
    assert.equal(await count(consent+','+run+','+action('Inputs')),0)
    await close()
    assert.ok(!latest(prefix+'run'))
    await click(act('new'))
  }
  console.log('PASS repeated and oversized meshes explained, no silent change or run')
  const pbe=await plan('晶体硅','cp2k-pbe')
  assert.ok(await visible(preview)&&await visible(act('gridPreview')))
  assert.equal(writes.filter(x=>x.path.endsWith(prefix+'preview')).length,2)
  await screen('.kg-entry','entry')
  const unavailable=await post(preview,prefix+'preview')
  assert.ok(await visible('.kg-mesh'),await page.innerText('#notice'))
  assert.equal(unavailable.ready,false)
  assert.deepEqual(unavailable.points.map(x=>x.k_mesh),[[3,3,3],[4,4,4],[5,5,5]])
  assert.deepEqual(unavailable.points.map(x=>x.nominal_points),[27,64,125])
  assert.deepEqual(unavailable.points.map(x=>x.target_spacing_inv_a),[.40,.32,.24])
  for(const x of unavailable.points) for(const b of x.spacing_inv_a)
    assert.ok(Math.abs(b-2*Math.PI/(5.43*x.k_mesh[0]))<1e-12)
  assert.equal(await count(consent+','+run),0)
  await screen('.kg-mesh','preview-no-engine')
  await el('.kg-decks>summary').press('Enter')
  for(const [i,key] of Array.from('abc').entries()) {
    const x=page.locator('.kg-decks details').nth(i)
    await x.locator('summary').press('Enter')
    assert.equal(await x.locator('pre').textContent(),unavailable.decks[key])
    if(i===0) await screen('.kg-decks details pre','input-a')
  }
  await zip(unavailable,'pbe-inputs')
  await close()
  assert.ok(await visible(preview+':focus'))
  assert.ok(!latest(prefix+'run')&&!latest('/cp2k/grid/preview'))
  assert.equal((await read(pbe.id)).kpoint_runs,undefined)
  console.log('PASS unconfigured silicon PBE three meshes, exact input text + ZIP, no implicit jobs or grid requests')
  await click(act('new'))
  const p=await plan('晶体硅','cp2k-pbe-d3'),plan_id=p.selected_plan_id
  const root=base+'/api/projects/'+p.id
  const refresh=()=>page.waitForResponse(r=>r.url()===root&&r.request().method()==='GET').then(r=>r.json())
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await screen('.kg-entry','entry-dark')
  await el(preview).press('Enter')
  await page.waitForSelector(consent)
  assert.ok(!await page.isChecked(consent)&&await el(run).isDisabled())
  await screen('.kg-mesh','preview-dark')
  await el(consent).press('Space')
  assert.ok(await el(run).isEnabled())
  await close()
  assert.ok(!latest(prefix+'run'))
  const v=await post(preview,prefix+'preview')
  assert.equal(v.ready,true)
  assert.ok(!await page.isChecked(consent))
  await page.check(consent)
  await zip(v,'d3-inputs')
  assert.ok(!await page.isChecked(consent)&&await el(run).isDisabled())
  await page.check(consent)
  await screen(run,'consent-dark')
  const launch=async view=>{
    const [r]=await Promise.all([page.waitForResponse(r=>r.url()===root+prefix+'run'),el(run).press('Enter')])
    assert.deepEqual(latest(prefix+'run'),{plan_id,preview_id:view.preview_id,consent:true})
    const job=await r.json()
    assert.equal(job.project_id,p.id,job.error)
    return job
  }
  const first=refresh()
  await launch(v)
  const done=await first
  await wait()
  assert.equal(done.results.length,0)
  assert.equal(done.grid_runs?.length||0,0)
  assert.equal(done.kpoint_runs[0].status,'success')
  assert.equal(await count(result),1)
  assert.equal(await count(act('gridResult')),0)
  assert.match(await page.innerText('.kg-entry'),/待复核/)
  assert.ok(!latest(prefix+'result'))
  const checked=await review(done.kpoint_runs[0].id)
  assert.equal(await count('.cg-deltas .cg-scale'),6)
  assert.deepEqual(checked.comparisons.map(r=>r.from+r.to),['ab','bc','ac'])
  const [ab,bc]=checked.comparisons
  assert.ok(ab.delta_mev_per_atom<0&&bc.delta_mev_per_atom>0)
  assert.ok(Math.abs(ab.max_force_delta_ev_a-1e-8*27.211386245981/.529177210544)<1e-18)
  assert.match(await page.innerText('.cg-read'),/不单调/)
  await screen('.cg-deltas','changes-dark')
  await el('.cg-result>div>.cg-raw summary').press('Enter')
  await screen('.kg-energies','energies-dark')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await screen('.cg-deltas','changes')
  await zip(checked,'synthetic','results')
  await close()
  await go(3)
  assert.ok(await visible('.cg-shortcut'))
  assert.equal(await count('article.result'),0)
  await click('.cg-shortcut button')
  console.log('PASS synthetic PBE-D3 execution, two adjacent and one end-to-end comparisons, exact log energies, force vectors and ZIP')
  // Interrupt one status poll. Resume the same job, without a second POST.
  const start=async()=>{
    const x=await post(preview,prefix+'preview')
    assert.ok(!await page.isChecked(consent))
    await page.check(consent)
    return launch(x)
  }
  await page.route(base+'/api/jobs/*',r=>r.abort(),{times:1})
  await start()
  await page.waitForSelector(action('Resume'))
  const end=refresh()
  await click(action('Resume'))
  const failed=await end
  await wait()
  assert.equal(failed.kpoint_runs[0].status,'failed')
  assert.equal(failed.kpoint_runs.length,2)
  const diagnosis=await review(failed.kpoint_runs[0].id)
  assert.deepEqual(diagnosis.points.map(t=>t.status),['success','failed','skipped'])
  assert.equal(await count('.cg-deltas'),0)
  assert.deepEqual(diagnosis.comparisons,[])
  await screen('.kg-energies','failed')
  await zip(diagnosis,'failed','results')
  await close()
  await resize(390)
  const stopped=refresh()
  const running=await start()
  await page.waitForSelector('#grid-cancel:enabled')
  await page.keyboard.press('Escape')
  assert.ok(await visible('#grid-cancel'))
  await shot('kpoints-cancel')
  await el('#grid-cancel').press('Enter')
  const cancelled=await stopped
  await wait()
  assert.deepEqual(latest(prefix+'cancel'),{plan_id,job_id:running.id})
  assert.equal(cancelled.kpoint_runs[0].status,'cancelled')
  assert.equal(cancelled.results.length,0)
  const stop=await review(cancelled.kpoint_runs[0].id)
  assert.equal(stop.status,'cancelled')
  assert.equal(await count('.cg-deltas'),0)
  assert.equal(writes.filter(w=>w.path.endsWith(prefix+'run')).length,3)
  assert.ok(!writes.some(w=>w.path.endsWith('/run')&&!w.path.endsWith(prefix+'run')))
  await close()
  console.log('PASS resumed interrupted poll, synthetic uncompleted SCF, diagnostic-only ZIP, isolated project cancellation')

  const patch=(suffix,change)=>page.route(root+prefix+suffix,async r=>{
    const response=await r.fetch({maxRedirects:0})
    const data=await response.json()
    change(data)
    await r.fulfill({response,json:data})
  },{times:1})
  await patch('preview',v=>v.decks.a=v.decks.b)
  await post(preview,prefix+'preview')
  assert.equal(await count('dialog[open],'+run),0)
  await patch('preview',v=>v.inputs_sha256.c='0'.repeat(64))
  await post(preview,prefix+'preview')
  assert.equal(await count('dialog[open],'+run),0)
  await patch('preview',v=>{
    for(const id of 'abc') {
      v.decks[id]=v.decks[id].replace('CHARGE 0','CHARGE 1')
      v.inputs_sha256[id]=sha(v.decks[id])
    }
  })
  await post(preview,prefix+'preview')
  assert.equal(await count('dialog[open],'+run),0)
  await click('.kg-entry .cg-history summary')
  const older=result+'[data-kpoints-id="'+checked.run_id+'"]'
  for(const change of [v=>v.points[0].spacing_inv_a.reverse().fill(.4),v=>v.comparisons[0].delta_mev_per_atom=0]) {
    await patch('result',change)
    await post(older,prefix+'result')
    assert.equal(await count('dialog[open],.cg-deltas,'+action('Download')),0)
  }
  // Corrupt only this test's own synthetic log. No download is permitted
  // after invalidation, and the previous table should no longer be visible.
  await review(checked.run_id)
  assert.match(p.id,/^[0-9a-f]{32}$/)
  const folder=path.join(work,type+'-projects',p.id)
  const record=JSON.parse(fs.readFileSync(path.join(folder,'project.json'))).kpoint_runs.find(x=>x.id===checked.run_id)
  assert.match(record.bundle,/^[0-9a-f]{32}$/)
  const log=path.join(folder,'files',record.bundle,'kpoints','a','output.out')
  const before=downloads,raw=fs.readFileSync(log)
  assert.ok(raw.includes('SYNTHETIC TEST ONLY'))
  fs.appendFileSync(log,'TEST ONLY')
  try {
    await post(action('Download'),prefix+'download',409)
    assert.equal(downloads,before)
    assert.equal(await count('.cg-deltas,'+action('Download')),0)
    await close()
    await post(older,prefix+'result',409)
    assert.equal(await count('.cg-deltas,'+action('Download')),0)
  } finally {fs.writeFileSync(log,raw)}
  await resize(1380)
  await go(1)
  const other=p.plans.findIndex(x=>x.id==='cp2k-pbe')
  await click(act('focus')+'[data-i="'+other+'"]')
  const change=await post(act('selectPlan'),'/select/preview')
  assert.equal(change.counts.kpoint_runs,3)
  await click('.replace-plan summary')
  assert.match(await page.innerText('.replace-plan'),/k 点采样 3 批/)
  assert.ok(await el(act('confirm')).isDisabled())
  await close()
  console.log('PASS mismatched deck, digest, spacing, energy, modified files, plan-change warning')
  return {id:p.id,run:checked.run_id,rows:checked.comparisons}

  async function receive(original) {
    const archive=fs.readFileSync(target('synthetic'))
    await click(act('new'))
    const q=await plan('晶体硅','cp2k-pbe-d3')
    assert.notEqual(q.id,original.id)
    const baseState=await read(q.id)
    await click(act('gridImport'))
    await page.setInputFiles('#grid-import-file',{name:'kpoint.zip',mimeType:'application/zip',buffer:archive})
    await post(act('gridImportPreview'),'/cp2k/grid/import/preview',409)
    assert.equal(await count('#grid-import-consent,.cg-verified'),0)
    await close()
    await resize(320)
    await page.emulateMedia({colorScheme:'dark'})
    await el(open).press('Enter')
    assert.ok(await el(verify).isDisabled()&&await visible(file+':focus'))
    await upload(fs.readFileSync(target('failed')))
    await post(verify,prefix+'import/preview',409)
    await upload(archive)
    const first=await post(verify,prefix+'import/preview')
    assert.equal(first.origin.run_id,original.run)
    assert.equal(first.origin.archive_sha256,sha(archive))
    assert.deepEqual(first.comparisons,original.rows)
    assert.ok(await visible(approve)&&!await page.isChecked(approve)&&await el(save).isDisabled())
    assert.match(await page.innerText(panel),/未启动 CP2K/)
    assert.doesNotMatch(await page.innerText(panel),/untrusted-name/)
    await screen('.cg-verified','import-dark')
    await page.check(approve)
    await upload(archive)
    const second=await post(verify,prefix+'import/preview')
    assert.notEqual(first.preview_id,second.preview_id)
    assert.ok(!await page.isChecked(approve)&&await el(save).isDisabled())
    assert.deepEqual(await read(q.id),baseState)
    await el(approve).press('Space')
    const saving=page.waitForRequest(r=>r.url().endsWith(prefix+'import/save'))
    const receipt=await post(save,prefix+'import/save')
    const headers=await (await saving).allHeaders()
    assert.equal(headers['x-grid-plan'],q.selected_plan_id)
    assert.equal(headers['x-grid-preview'],second.preview_id)
    assert.equal(headers['x-grid-consent'],'true')
    assert.equal(headers['content-disposition'],undefined)
    assert.ok(!JSON.stringify(headers).includes('untrusted-name'))
    await wait()
    assert.deepEqual(receipt.origin,second.origin)
    assert.notEqual(receipt.run_id,original.run)
    const saved=await read(q.id)
    assert.equal(saved.kpoint_runs.length,1)
    assert.deepEqual(saved.kpoint_runs[0].origin,second.origin)
    assert.equal(saved.grid_runs?.length||0,0)
    assert.equal(saved.results.length,0)
    assert.match(await page.innerText('.kg-entry'),/外部导入/)
    await screen('.kg-entry','imported-dark')
    const imported=await review(receipt.run_id)
    assert.deepEqual(imported.comparisons,original.rows)
    assert.match(await page.innerText('dialog'),/派生复核包/)
    await resize(1380)
    await screen('.cg-origin','review')
    await zip(imported,'review','review')
    await close()
    await click(open)
    await upload(fs.readFileSync(target('review')))
    await post(verify,prefix+'import/preview',409)
    assert.ok(!latest(prefix+'run')&&!latest('/cp2k/grid/run'))
    assert.equal(await count(approve+','+save),0)
    await close()
    assert.deepEqual(await read(q.id),saved)
    console.log('PASS no-engine receiver: cross-route and incomplete archives refused, source digest, consent reset on replacement, independent saved batch, review ZIP cannot be re-imported')
    return {id:q.id,run:receipt.run_id,rows:original.rows,foreign:receipt.origin}
  }
}
