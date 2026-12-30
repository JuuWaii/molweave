// A synthetic CP2K process on the sender only. All other operations go
// through the real UI and loopback server. Restart with an empty receiver.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const fs=require('node:fs')
const path=require('node:path')
const reveal=require('./file-tools.cjs')
const hash=b=>createHash('sha256').update(b).digest('hex')
const prepare='/api/report/site/prepare',check='/api/report/site/check',revoke='/api/report/site/revoke'
const marker='PrivateAttachment952'
const file=buffer=>({name:marker+'.ZIP',mimeType:'application/zip',buffer})

function repack(bytes,edit,env,python) {
  // Rebuild every digest as well as reversing member order. An unchanged
  // payload survives this; a modified CSV with valid self-checks must fail.
  return execFileSync(python,['-IB','-c',`import io,sys,zipfile,hashlib
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as z:
    data={n:z.read(n) for n in z.namelist() if n!='SHA256SUMS'}
if sys.argv[1]=='edit':
    key='differences.csv'
    orig=data[key]
    data[key]=orig.replace(b'0.001',b'0.009',1)
    assert data[key]!=orig
data['SHA256SUMS']=''.join(hashlib.sha256(b).hexdigest()+'  '+n+'\\n' for n,b in sorted(data.items())).encode()
out=io.BytesIO()
with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as z:
    for n,b in reversed(list(data.items())):
        z.writestr(n,b)
sys.stdout.buffer.write(out.getvalue())`,edit?'edit':'unchanged'],{input:bytes,env})
}

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,type,boot,work,python,env,reopen})=>{
  const press=(s,key='Enter')=>el(s).press(key)
  const seen=s=>page.waitForSelector(s)
  const count=s=>page.locator(s).count()
  const reply=uri=>page.waitForResponse(r=>r.url()===base+uri&&r.request().method()==='POST')
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  async function download(s,label) {
    const [item]=await Promise.all([page.waitForEvent('download'),press(s)])
    const dest=path.join(work,type+'-site-receive-'+label+path.extname(item.suggestedFilename()))
    await item.saveAs(dest)
    await wait()
    return fs.readFileSync(dest)
  }
  async function sender(plan,full) {
    const idx=boot.examples.findIndex(e=>e.name==='MgO(001) 与水的双面位点对照')
    assert.ok(idx>=0)
    await click(act('examples'))
    await press(act('example')+'[data-i="'+idx+'"]')
    const p=await post('#generate','/projects')
    const n=p.plans.findIndex(x=>x.id===plan&&x.ready)
    assert.ok(n>=0)
    await click(act('focus')+'[data-i="'+n+'"]')
    const selected=await post(act('selectPlan'),'/select')
    await press('[data-engine=cp2k]')
    assert.ok(await el(act('confirm')).isDisabled())
    await press('#consent','Space')
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url()===base+'/api/projects/'+selected.id&&r.request().method()==='GET'),
      press(act('confirm'))
    ])
    const ran=await response.json()
    assert.equal(ran.results.length,5)
    assert.ok(ran.results.every(x=>x.status==='success'&&x.run_id===ran.results[0].run_id))
    await wait()
    await press(act('siteOpen'))
    await page.selectOption('#site-mode','5')
    await press(act('siteCheck'))
    await seen('.site-summary')
    const site=await download(act('siteDownload'),plan)
    await close()
    if(!full) return site
    await go(4)
    const report=await download(act('export'),'report')
    return {site,report,run:ran.results[0].run_id}
  }
  if(!reopen) {
    const result=await sender('cp2k-pbe-d3',true)
    await click(act('new'))
    const wrong=await sender('cp2k-pbe',false)
    await click(act('new'))
    await plan('水二聚体','hf-sto3g')
    await click(act('fileTab')+'[data-i="2"]')
    await click(act('trajectoryDemo'))
    const measured=await post(act('confirm'),'/trajectory')
    assert.equal(measured.results.at(-1).engine,'trajectory')
    await go(4)
    const trajectory=await download(act('export'),'trajectory')
    console.log('PASS',type,'two local exports from separate synthetic runs, authentic app inputs, logs, ZIPs and report')
    return {...result,wrong,trajectory}
  }
  assert.equal(boot.capabilities.cp2k.available,false)
  const {site,wrong,report,run}=reopen
  const edited=repack(site,true,env,python),reordered=repack(site,false,env,python)
  assert.notEqual(hash(site),hash(reordered))
  const choice='#sr-zip',expected='#sr-expected',consent='#sr-consent',start='#sr-check'
  const read=s=>el(s).innerText()
  const empty=async()=>{
    assert.equal(await count('#sr-save,#sr-verdict,#sr-output [data-site-row],#sr-stamps'),0)
    assert.ok(!(await el(consent).isChecked()))
    assert.ok(await el(start).isDisabled())
  }
  async function select(s,b) {
    const n=writes.length
    const [picker]=await Promise.all([page.waitForEvent('filechooser'),press(s)])
    assert.ok(!picker.isMultiple())
    await picker.setFiles(file(b))
    assert.equal(n,writes.length)
    assert.ok(!(await read('#report-check')).includes(marker))
  }
  async function choose(b) {
    await select(choice,b)
    await empty()
    assert.equal(await page.inputValue(expected),'')
  }
  async function agree() {
    await press(consent,'Space')
    assert.ok(await el(start).isEnabled())
  }
  async function checkFile(second,ids,provided=false) {
    await agree()
    const [resp]=await Promise.all([reply(check),press(start)])
    const v=await resp.json()
    assert.equal(resp.status(),200,v.error)
    const q=latest(prepare)
    assert.deepEqual(q,{consent:true,report:{bytes:report.length,sha256:hash(report),expected:hash(report)},
      site:second?{bytes:second.length,sha256:hash(second),expected:provided?hash(second):null}:null,
      selection:second?null:{run_id:run,systems:ids}})
    const h=resp.request().headers()
    assert.equal(h['content-type'],'application/octet-stream')
    assert.equal(h['x-molweave-check'],'site')
    assert.match(h['x-molweave-preview'],/^[\w-]{32}$/)
    assert.ok(!JSON.stringify(h).includes(marker))
    if(provided) {
      const replay=await page.request.post(base+check,{headers:{
        'X-MolWeave-Token':boot.token,'Content-Type':h['content-type'],
        'X-MolWeave-Check':'site','X-MolWeave-Preview':h['x-molweave-preview']
      },data:Buffer.concat([report,second])})
      assert.equal(replay.status(),409)
    }
    await seen('#sr-error:not(:empty),#sr-verdict')
    assert.equal(await read('#sr-error'),'')
    assert.equal(await count('#sr-verdict:focus'),1)
    assert.ok(!(await el(consent).isChecked()))
    assert.equal(v.mode,second?'paired':'manual')
    assert.equal(v.result.run_id,run)
    assert.deepEqual(v.result.records.map(r=>r.system_id),ids)
    assert.equal(v.result.delta.eh,ids[0]==='s1'?.001:-.001)
    assert.equal(v.result.frozen?.delta.eh,ids.length<5?undefined:ids[0]==='s1'?-.0005:.0005)
    assert.ok((await read('[data-site-delta=cell]')).includes(v.result.delta.exact_eh+' Eh'))
    assert.equal(await count('#sr-output [data-site-row]'),ids.length)
    assert.equal(await count('#sr-output script,#sr-output img,#sr-output iframe,#sr-output a,#sr-output [data-act]'),0)
    assert.match(await read('#sr-verdict'),second?/位点包与报告原件重算一致/:/自选体系/)
    return v
  }
  async function fail(code,pattern,uri=check) {
    await agree()
    const [r]=await Promise.all([reply(uri),press(start)])
    assert.equal(r.status(),code,(await r.json()).error)
    await seen('#sr-error:not(:empty)')
    await empty()
    assert.match(await read('#sr-error'),pattern)
  }
  await press(act('textStart'))
  await page.fill('#direction','原稿 '+marker)
  const entry=act('reportCheck')
  await reveal(page,entry)
  await press(entry)
  await select('#report-zip',report)
  await page.fill('#report-expected',hash(report).toUpperCase())
  await press('#report-consent','Space')
  const view=await post('#report-run','/report/check')
  assert.equal(view.site_runs[0].run_id,run)
  await seen('#sr-open')
  await shot('receive-entry')
  await press('#sr-open')
  assert.equal(await count('#sr-zip:focus'),1)
  assert.ok(await el(consent).isDisabled())
  await choose(site)
  await page.fill(expected,'x')
  assert.ok(await el(consent).isDisabled())
  await page.fill(expected,hash(wrong))
  assert.deepEqual(writes.map(w=>w.path),['/api/report/check'])
  await fail(409,/摘要|SHA/,prepare)
  assert.equal(writes.filter(w=>w.path===check).length,0)
  await page.fill(expected,hash(site).toUpperCase())
  await agree()
  await press(consent,'Space')
  await empty()
  await shot('receive-consent')
  const five=['s1','s2','s3','s4','s5']
  const good=await checkFile(site,five,true)
  await shot('receive-checked')
  await press('#sr-stamps summary')
  assert.ok((await read('#sr-stamps')).includes(hash(site)))
  await press('.site-summary summary')
  for(const [i,row] of good.result.records.entries()) {
    const t=await read('.site-summary')
    assert.ok(t.includes(row.output_sha256)&&t.includes(row.energy_printed)&&t.includes(good.locations[i].output))
  }
  const saved=(await download('#sr-save','receipt')).toString('utf8')
  assert.equal(saved,good.receipt)
  assert.ok(saved.includes(hash(report))&&saved.includes(hash(site))&&saved.includes(run))
  assert.ok(!saved.includes(marker)&&!saved.includes('preview_id')&&!saved.includes('/Users/'))
  console.log('PASS',type,'empty receiver, two permissions, spent ticket refused, external SHA mismatch and retry, direction, evidence and private-name-free receipt')
  await choose(wrong)
  await fail(422,/方案|PBE/)
  await choose(edited)
  await fail(422,/differences\.csv/)
  await choose(reordered)
  await checkFile(reordered,five)
  await press('#sr-clear')
  await empty()
  assert.ok(await el(consent).isDisabled())
  console.log('PASS',type,'wrong method and rehashed edited CSV refused, lossless repack accepted')

  // Hold only the JSON grant until the user has replaced the pending file.
  async function replacePending(cancel) {
    let release
    const held=new Promise(resolve=>{release=resolve})
    let issued
    const ready=new Promise(resolve=>{issued=resolve})
    await page.route('**'+prepare,async route=>{
      const response=await route.fetch({maxRedirects:0})
      issued((await response.json()).preview_id)
      await held
      await route.fulfill({response})
    },{times:1})
    await choose(site)
    await agree()
    const sent=writes.filter(w=>w.path===check).length
    const [,stale]=await Promise.all([press(start),ready,page.waitForRequest('**'+prepare)])
    await seen('#sr-cancel')
    if(cancel) {
      await press('#sr-cancel')
      await empty()
      assert.match(await read('#sr-status'),/已取消/)
    }
    await choose(reordered)
    const revoked=reply(revoke)
    release()
    assert.equal((await revoked).status(),200)
    assert.equal(latest(revoke).preview_id,stale)
    assert.equal(writes.filter(w=>w.path===check).length,sent)
    await empty()
  }
  await replacePending(true)
  await replacePending(false)
  // A delayed response with 200 status cannot substitute the old attachment.
  await page.route('**'+check,async route=>{
    // WebKit's route.fetch can omit a multipart Blob body. Replay the exact
    // agreed bytes for this interception only. All normal uploads above and
    // below run in the browser, with the service validating both byte hashes.
    const response=await route.fetch({maxRedirects:0,postData:Buffer.concat([report,reordered])})
    if(response.status()!==200) return route.fulfill({response})
    await route.fulfill({response,json:good})
  },{times:1})
  await fail(200,/对应|所选/)
  await checkFile(reordered,five)
  await press('#sr-manual')
  await empty()
  assert.equal(await page.inputValue(expected),'')
  assert.equal(await page.inputValue('#site-mode'),'2')
  await checkFile(null,five.slice(0,2))
  await page.selectOption('#site-mode','3')
  await empty()
  await checkFile(null,five.slice(0,3))
  await page.selectOption('#site-mode','5')
  await page.selectOption('#site-GB','s4')
  assert.ok(await el(consent).isDisabled())
  await page.selectOption('#site-GB','s5')
  await press('#sr-swap')
  assert.equal(await page.inputValue('#site-A'),'s2')
  assert.equal(await page.inputValue('#site-GA'),'s5')
  await page.selectOption('#site-GA','s4')
  await page.selectOption('#site-GB','s5')
  await fail(422,/原位|客体/)
  await page.selectOption('#site-GA','s5')
  await page.selectOption('#site-GB','s4')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await shot('receive-roles')
  const rev=await checkFile(null,['s2','s1','s3','s5','s4'])
  assert.equal(rev.result.frozen.a.eh,good.result.frozen.b.eh)
  assert.match(await read('#site-caption'),/s1 − s2/)
  assert.match(await read('#sr-output'),/未核对位点包/)
  await shot('receive-reversed')
  await press('.site-summary summary')
  await el('.site-hashes').evaluate(n=>n.scrollIntoView({block:'center'}))
  await shot('receive-lines')
  const manual=(await download('#sr-save','manual')).toString('utf8')
  assert.equal(manual,rev.receipt)
  assert.ok(!manual.includes(hash(site))&&!manual.includes(hash(reordered)))
  await press('#sr-paired')
  await empty()
  assert.ok(await el(consent).isDisabled())
  console.log('PASS',type,'cancel/replace pending grant revoked, substituted response blocked, report-only 2/3/5 roles, swap, mismatch, dark 320px and separate receipt')
  await page.clock.install()
  await choose(site)
  const timed=await checkFile(site,five)
  await page.clock.fastForward((timed.expires_in+1)*1000)
  await seen('#sr-error:not(:empty)')
  await empty()
  assert.match(await read('#sr-error'),/过期/)
  await checkFile(site,five)
  await press('#sr-back')
  assert.equal(await count('#sr-open:focus'),1)
  assert.equal(await count('#sr-save,#sr-zip'),0)
  await press('#sr-open')
  assert.ok(await el(consent).isDisabled())
  await choose(site)
  await checkFile(site,five)
  await select('#report-zip',reopen.trajectory)
  assert.equal(await count('#sr-work,#sr-verdict,#sr-save,#report-verdict'),0)
  assert.ok(await el('#report-run').isDisabled())
  assert.equal(await page.inputValue('#report-expected'),'')
  await press('#report-consent','Space')
  const trajectory=await post('#report-run','/report/check')
  await seen('#report-verdict')
  assert.deepEqual(trajectory.site_runs,[])
  assert.equal(await count('#sr-open,#sr-save,#sr-verdict'),0)
  await close()
  assert.equal(await count(entry+':focus'),1)
  assert.equal(await page.inputValue('#direction'),'原稿 '+marker)
  assert.ok(writes.every(w=>['/api/report/check',prepare,check,revoke].includes(w.path)))
  assert.ok(!JSON.stringify(writes).includes(marker))
  assert.equal(fs.readdirSync(path.join(work,type+'-receiver')).filter(n=>/^[a-f0-9]{32}$/.test(n)).length,0)
  console.log('PASS',type,'expiry, retry, return focus, both files cleared, trajectory report excluded, preserved draft, no receiver project')
}
