// Offline only: real RDKit, synthetic Gaussian-shaped records. No VMD, Gaussian
// license or external calculation. Never ship the fixture logs as results.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const fs=require('node:fs')
const sha=raw=>createHash('sha256').update(raw).digest('hex')
const sentinel='SYNTHETIC TEST ONLY - NO GAUSSIAN CALCULATION'

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen})=>{
  const a=name=>act('g09'+name),route='/conformer-g09/',plan_id='rdkit-conformers'
  const pv=route+'preview',inputs=route+'inputs',check=route+'check',save=route+'save'
  const consent='#g09-consent',chooser='#g09-logs',issue='#g09-issue'
  const pick=n=>a('Pick')+`[data-rank="${n}"]`,frame=i=>a('Frame')+`[data-frame="${i}"]`
  const open=i=>a('Open')+`[data-i="${i}"]`
  const result=id=>a('Result')+`[data-run-id="${id}"]`
  const writesOf=s=>writes.filter(w=>w.path.endsWith(s)).length
  const count=s=>page.locator(s).count()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const snap=async(s,name)=>{
    await el(s).evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('g09-'+name)
  }
  const inspect=async p=>(await fetch(base+'/api/projects/'+p.id)).json()
  const logs=v=>{
    const generated=JSON.parse(execFileSync(python,['-B','-c',`
from tests.compute.g09_synthetic import synthetic_log
import json,sys,base64
gjfs=json.load(sys.stdin)
print(json.dumps([base64.b64encode(synthetic_log(gjf,energy=-158.1-i*0.001)).decode() for i,gjf in enumerate(gjfs)]))
`],{input:JSON.stringify(v.frames.map(f=>f.gjf)),env,encoding:'utf8'}))
    return generated.map((s,i)=>{
      const buffer=Buffer.from(s,'base64')
      assert.ok(buffer.includes(sentinel))
      return {buffer,mimeType:'text/plain',name:'SYNTHETIC-FILE-LOCAL-'+i+(i?'.OUT':'.log')}
    }).reverse()
  }
  const archive=async(button,name)=>{
    const [d]=await Promise.all([page.waitForEvent('download',{timeout:30000}),click(button)])
    if(name!=='report') assert.match(d.suggestedFilename(),/^MolWeave-conformer-g09-([a-f0-9]{24}-inputs|[a-f0-9]{12}-review)\.zip$/)
    const filename=path.join(work,type+'-g09-SYNTHETIC-'+name+'.zip')
    await d.saveAs(filename)
    await wait()
    return JSON.parse(execFileSync(python,['-B','-c',`
import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    for name in z.namelist():
        raw=z.read(name)
        assert b"SYNTHETIC TEST ONLY" not in raw and b"SYNTHETIC-FILE-LOCAL" not in raw
    print(json.dumps({k:z.read(k).decode() for k in z.namelist() if (sys.argv[2]!="report" or "conformer-g09/" in k)
      and (k in {"SHA256SUMS","LICENSE","NOTICE"} or k.endswith((".csv",".json",".gjf",".xyz",".tcl",".svg",".txt")))}))
`,filename,name],{env,encoding:'utf8',maxBuffer:8*1024**2}))
  }
  const preview=async(p,i,ranks)=>{
    await el(open(i)).press('Enter')
    assert.ok(await el(a('Preview')).isDisabled())
    assert.equal(await count(a('Pick')+'[aria-pressed=true]'),0)
    for(const n of ranks) await el(pick(n)).press('Space')
    assert.match(await page.innerText('#g09-order'),new RegExp(ranks.join(' → ')))
    const v=await post(a('Preview'),pv)
    await page.waitForFunction(()=>document.querySelector('#g09-preview canvas')||document.querySelector('#g09-error').textContent&&!document.querySelector('#g09-error').textContent.includes('正在核对'))
    assert.ok(await el('#g09-preview canvas').isVisible(),await page.innerText('#g09-error'))
    assert.deepEqual(latest(pv),{plan_id,source_run_id:p.results[i].run_id,ranks})
    assert.equal(v.route,'#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D')
    assert.equal(v.source_run_id,p.results[i].run_id)
    assert.equal(await count(consent),0)
    return v
  }
  const choose=async files=>{
    await page.setInputFiles(chooser,files)
    assert.equal(await count(consent),0)
  }
  const read=async(v,files,selection=files)=>{
    await choose(selection)
    const before=writesOf(save)
    const c=await post(a('Check'),check)
    await page.waitForFunction(()=>document.querySelector('#g09-consent')||document.querySelector('#g09-issue')?.textContent)
    assert.ok(await el(consent).isVisible(),await page.innerText(issue))
    assert.deepEqual(latest(check),{plan_id,source_run_id:v.source_run_id,ranks:v.ranks,
      preview_id:v.preview_id,logs:files.map(f=>f.buffer.toString('base64'))})
    assert.ok(!await page.isChecked(consent))
    assert.ok(await el(a('Save')).isDisabled())
    assert.equal(writesOf(save),before)
    assert.equal(c.origin,'external-gaussian09')
    assert.equal(c.batch_id,v.batch_id)
    c.frames.forEach((f,i)=>{
      assert.equal(f.position,i+1)
      assert.equal(f.rank,v.ranks[i])
      assert.equal(f.log_index,files.length-i)
      assert.equal(f.log_sha256,sha(files[f.log_index-1].buffer))
      assert.equal(f.energy_eh,Number((-158.1-i*.001).toFixed(9)))
    })
    assert.equal(await count('.g09-row'),files.length)
    assert.equal(await count('.g09-row .cf-energy'),files.length>1?files.length:0)
    return c
  }
  const history=async(p,h,name)=>{
    const v=await post(result(h.run_id),route+'result')
    assert.equal(v.run_id,h.run_id)
    assert.ok(await el('.g09-verified').isVisible(),await page.innerText('#notice'))
    assert.equal(await count(consent+','+chooser),0)
    await snap('.g09-verified',name)
    const report=await archive(a('Download'),name)
    assert.deepEqual(latest(route+'download'),{plan_id,run_id:h.run_id,preview_id:v.preview_id})
    assert.equal(!!report['comparison.svg'],h.ranks.length>1)
    assert.ok(report['comparison.csv']&&report['frames/01/evidence.json'])
    assert.deepEqual(JSON.parse(report['result.json']).frames,v.frames)
    await close()
    assert.deepEqual(await inspect(p),p)
    return {report,v}
  }
  if(reopen) {
    const {p,h,frames}=reopen
    await click(act('history'))
    await wait()
    await click(act('open')+'[data-i="'+boot.projects.findIndex(r=>r.id===p.id)+'"]')
    await wait()
    assert.deepEqual(await inspect(p),p)
    const {v}=await history(p,h,'reopened')
    assert.deepEqual(v.frames,frames)
    // Only the temporary, synthetic record created by this test.
    assert.match(p.id,/^[a-f0-9]{32}$/)
    assert.match(h.run_id,/^[a-f0-9]{12}$/)
    const folder=path.join(work,type+'-projects',p.id)
    const member='conformer-g09/'+h.run_id+'/frames/01/evidence.json'
    const file=JSON.parse(fs.readFileSync(path.join(folder,'project.json'))).files.find(f=>f.path===member)
    assert.match(file.bundle,/^[a-f0-9]{32}$/)
    const proof=path.join(folder,'files',file.bundle,member)
    const raw=fs.readFileSync(proof)
    assert.equal(sha(raw),file.sha256)
    await post(result(h.run_id),route+'result')
    assert.equal(await count('.g09-verified'),1)
    fs.appendFileSync(proof,'SYNTHETIC TEST ONLY')
    try {
      await post(a('Download'),route+'download',409)
      assert.equal(await count('.g09-verified,'+a('Download')),0)
      await close()
      await post(result(h.run_id),route+'result',409)
      assert.equal(await count('dialog[open],.g09-verified,'+a('Download')),0)
    } finally {fs.writeFileSync(proof,raw)}
    console.log('PASS changed evidence blocks download, removes stale review and prevents reopening')
    await resize(390)
    const n=await preview(p,0,[2,1])
    assert.equal(n.batch_id,h.batch_id)
    await click(a('Import'))
    await read(n,logs(n))
    await page.check(consent)
    await post(a('Save'),save,409)
    assert.equal(await count(consent),0)
    assert.deepEqual(await inspect(p),p)
    console.log('PASS reloaded without Gaussian, reproduced batch, verified evidence and prevented duplicate save')
    return
  }
  const sample=async p=>{
    await click('[data-engine=rdkit]')
    await page.check('#consent')
    const next=await job(p,'confirm')
    assert.ok(next.results.at(-1).representative_count>=2)
    return next
  }
  let p=await sample(await plan('丁烷',plan_id))
  await go(2)
  p=await sample(p)
  const before=writes.length
  await snap(open(0),'entry')
  assert.equal(await count(act('conformerOpen')),2)
  const v=await preview(p,0,[2,1])
  await snap('#g09-preview','handoff')
  await el('#g09-preview canvas').press('ArrowLeft')
  await el(frame(1)).press('Enter')
  assert.match(await page.innerText('.g09-current'),/批内 2 · 代表 1 .*VMD 帧 1/)
  await click('.cf-files summary')
  assert.deepEqual(await page.locator('.cf-files textarea').evaluateAll(fields=>fields.map(f=>f.value)),[v.frames[1].gjf,v.frames[1].xyz])
  const handoff=await archive(a('Inputs'),'inputs')
  assert.deepEqual(latest(inputs),{...latest(pv),preview_id:v.preview_id})
  for(const f of v.frames) {
    const dir='frames/0'+f.position+'/'
    assert.equal(handoff[dir+'geometry.xyz'],f.xyz)
    assert.equal(handoff[dir+'single.gjf'],f.gjf)
    assert.ok(f.gjf.includes(f.title))
    assert.equal(f.xyz_sha256,sha(f.xyz))
  }
  assert.equal(handoff['representatives.xyz'],v.frames.map(f=>f.xyz).join(''))
  assert.ok(handoff['view.tcl'].includes('representatives.xyz'))
  for(const k of ['index.csv','structures.svg','source.json','SHA256SUMS','manifest.json','LICENSE','NOTICE','README.txt']) assert.ok(handoff[k],k)
  await close()
  assert.ok(await el(open(0)).evaluate(e=>e===document.activeElement))
  assert.deepEqual(await inspect(p),p)
  const files=logs(v)
  console.log('PASS two real RDKit sources, ordered representatives 2,1 to GJF, exact XYZ, index and VMD text files; no rendering or execution')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  const other=await preview(p,1,[2,1])
  assert.notEqual(v.batch_id,other.batch_id)
  await snap('#g09-preview','mobile-handoff')
  await click(a('Import'))
  assert.match(await page.innerText('#g09-import'),/用户名/)
  await choose(files.slice(0,1))
  assert.ok(await el(a('Check')).isDisabled())
  await choose([{...files[0],buffer:Buffer.alloc(2097153)},files[1]])
  assert.ok(await el(a('Check')).isDisabled())
  assert.match(await page.innerText(issue),/2 MiB/)
  await choose([files[0],{...files[1],buffer:files[0].buffer}])
  await click(a('Check'))
  await page.waitForFunction(()=>document.querySelector('#g09-issue').textContent.includes('相同'))
  assert.equal(writesOf(check),0)
  await choose(files)
  await post(a('Check'),check,422)
  assert.equal(await count(consent),0)
  assert.deepEqual(await inspect(p),p)
  await close()
  await preview(p,0,[1])
  await page.route(base+'/api/projects/'+p.id+inputs,route=>route.fulfill({
    contentType:'application/zip',headers:{'Content-Disposition':'attachment; filename="other.zip"'},body:Buffer.from('PK\x03\x04')
  }),{times:1})
  let wrongDownload=false
  const onDownload=()=>{wrongDownload=true}
  page.on('download',onDownload)
  await click(a('Inputs'))
  await wait()
  assert.match(await page.innerText('#g09-error'),/不匹配/)
  assert.equal(await count(a('Import')),0)
  assert.equal(wrongDownload,false)
  page.off('download',onDownload)
  await close()
  const single=await preview(p,0,[1])
  await click(a('Import'))
  const singleFiles=logs(single),samePath=path.join(work,type+'-SYNTHETIC-chooser.log')
  fs.writeFileSync(samePath,singleFiles[0].buffer)
  const one=await read(single,singleFiles,[samePath])
  assert.equal(one.frames[0].relative_kj_mol,null)
  await page.check(consent)
  const checked=writesOf(check)
  // The file chooser bubbles cancel without changing the FileList. The dialog's
  // own cancel is reserved for Escape. Re-select the very same file in Chromium.
  await el(chooser).dispatchEvent('cancel',{bubbles:true,cancelable:false})
  assert.equal(await count('dialog[open] '+chooser),1)
  if(type==='chromium') await page.setInputFiles(chooser,[samePath])
  assert.equal(await count('dialog[open] '+consent+':checked'),1)
  assert.equal(await el(chooser).evaluate(e=>e.files[0].name),path.basename(samePath))
  assert.ok(await el(a('Save')).isEnabled())
  assert.equal(writesOf(check),checked)
  assert.equal(writesOf(save),0)
  console.log('PASS file chooser cancel retains the dialog, selected file and checked approval')
  await click(a('Cancel'))
  assert.equal(await count(consent),0)
  assert.equal(await el(chooser).evaluate(e=>e.files.length),0)
  await read(single,logs(single))
  await page.check(consent)
  await el(a('Save')).evaluate(b=>{
    const now=Date.now
    try {Date.now=()=>now()+601000;b.click()} finally {Date.now=now}
  })
  assert.equal(writesOf(save),0)
  assert.match(await page.innerText('#g09-error'),/过期/)
  assert.equal(await count(consent+','+chooser),0)
  await close()
  const again=await preview(p,0,[2,1])
  assert.equal(again.batch_id,v.batch_id)
  await click(a('Import'))
  const bad=files[0].buffer.toString('ascii').replaceAll('D.01','D.02')
  await choose([{...files[0],buffer:Buffer.from(bad)},files[1]])
  await post(a('Check'),check,422)
  assert.equal(await count(consent),0)
  const c=await read(again,files)
  await snap('.g09-verified','mobile-check')
  assert.deepEqual(await inspect(p),p)
  await page.check(consent)
  await choose([...files].reverse())
  assert.equal(await count(a('Save')),0)
  // Simulate a late local check response after file order changed.
  let issued,release
  const ready=new Promise(r=>{issued=r}),hold=new Promise(r=>{release=r})
  await page.route(base+'/api/projects/'+p.id+check,async route=>{
    issued()
    await hold
    await route.fulfill({json:c}).catch(()=>{})
  },{times:1})
  await choose(files)
  await click(a('Check'))
  await ready
  await choose([...files].reverse())
  release()
  await page.waitForTimeout(80)
  assert.equal(await count(consent),0)
  assert.ok(await el(a('Inputs')).isEnabled())
  await read(again,files)
  await page.check(consent)
  await click(pick(1))
  assert.equal(await count(consent+','+chooser),0)
  await close()
  console.log('PASS excess size, duplicate, foreign or mixed revisions rejected, exact reversed log mapping')
  console.log('PASS mismatched ZIP blocked, single frame, cancellation and expiry, stale check ignored, changed input clears approval')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  const final=await preview(p,0,[2,1])
  await click(a('Import'))
  const accepted=await read(final,files)
  assert.deepEqual(accepted.frames,c.frames)
  await snap('.g09-verified','review')
  await page.check(consent)
  const [res]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(save)),el(a('Save')).evaluate(b=>{b.click();b.click()})])
  const next=await res.json()
  assert.equal(res.status(),200,next.error)
  await wait()
  assert.equal(writesOf(save),1)
  assert.deepEqual(latest(save),{...latest(check),consent:true,check_id:accepted.check_id})
  assert.equal(next.gaussian_batches.length,1)
  assert.deepEqual(next.results,p.results)
  assert.deepEqual(next.figures,p.figures)
  assert.equal(next.conformer_batches,undefined)
  assert.ok(!JSON.stringify(next).includes(sentinel))
  assert.ok(!JSON.stringify(next).includes('SYNTHETIC-FILE-LOCAL'))
  const h=next.gaussian_batches[0]
  const {report,v:saved}=await history(next,h,'saved')
  assert.deepEqual(saved.frames,accepted.frames)
  assert.ok(writes.slice(before).every(w=>w.path.includes(route)))
  assert.ok(!JSON.stringify(writes).includes('SYNTHETIC-FILE-LOCAL'))
  await go(4)
  const project=await archive(act('export'),'report')
  for(const k of ['result.json','comparison.csv','comparison.svg','frames/01/single.gjf','frames/02/evidence.json','representatives.xyz']) {
    const key=Object.keys(project).find(s=>s.endsWith('conformer-g09/'+h.run_id+'/'+k))
    assert.ok(key,k)
    assert.equal(project[key],report[k])
  }
  console.log('PASS one approved save, distinct external evidence, independent and project ZIP files agree without original logs')
  return {p:await inspect(next),h,frames:saved.frames}
}
