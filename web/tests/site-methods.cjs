// Offline only. The sender simulates just the CP2K process. The restarted
// receiver has an empty store and no test engine. Reports are never fixtures.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const reveal=require('./file-tools.cjs')
const hash=b=>createHash('sha256').update(b).digest('hex')
const marker='NoNameInCSV096'
const report='/api/report/check',prepare='/api/report/site/prepare',check='/api/report/site/check',revoke='/api/report/site/revoke'
const ids=['s1','s2','s3','s4','s5'],reversed=['s2','s1','s3','s5','s4']
const byID=(s,role)=>'#sm-'+s+'-'+role

module.exports=async({page,el,click,go,wait,shot,resize,latest,plan,writes,act,base,type,boot,work,python,env,reopen})=>{
  const press=(s,k='Enter')=>el(s).press(k)
  const text=s=>el(s).innerText()
  const seen=s=>page.waitForSelector(s)
  const count=s=>page.locator(s).count()
  const reply=uri=>page.waitForResponse(r=>r.url()===base+uri&&r.request().method()==='POST')
  async function download(button,name) {
    const [item]=await Promise.all([page.waitForEvent('download'),press(button)])
    if(name.includes('.')) assert.equal(item.suggestedFilename(),'MolWeave-site-methods.'+name.split('.')[1])
    const dest=path.join(work,type+'-site-methods-'+name+(name.includes('.')?'':'.zip'))
    await item.saveAs(dest)
    await wait()
    return fs.readFileSync(dest)
  }
  async function sender(id) {
    const project=await plan('MgO(001) 与水的双面位点对照',id)
    await press('[data-engine=cp2k]')
    assert.ok(await el(act('confirm')).isDisabled())
    await press('#consent','Space')
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url()===base+'/api/projects/'+project.id&&r.request().method()==='GET'),
      press(act('confirm'))
    ])
    const {results}=await response.json()
    assert.equal(results.length,5)
    assert.ok(results.every(r=>r.status==='success'&&r.run_id===results[0].run_id))
    await wait()
    await go(4)
    const bytes=await download(act('export'),id)
    return {id,run:results[0].run_id,bytes,sha:hash(bytes)}
  }
  if(!reopen) {
    const d3=await sender('cp2k-pbe-d3')
    await click(act('new'))
    const pbe=await sender('cp2k-pbe')
    assert.notEqual(d3.sha,pbe.sha)
    console.log('PASS',type,'two full reports using synthetic engine output, real UI and project exports')
    const grant=await page.request.post(base+prepare,{headers:{'X-MolWeave-Token':boot.token},
      data:{consent:true,reports:[pbe,d3].map(t=>({bytes:t.bytes.length,sha256:t.sha,expected:null,plan_id:t.id,run_id:t.run,systems:ids}))}})
    assert.equal(grant.status(),200)
    const ticket=(await grant.json()).preview_id
    assert.match(ticket,/^[\w-]{32}$/)
    return {pbe,d3,ticket}
  }
  assert.equal(boot.capabilities.cp2k.available,false)
  const {pbe,d3,ticket}=reopen
  // A grant issued before a real restart is invalid even with the new token.
  const stale=await page.request.post(base+check,{headers:{
    'X-MolWeave-Token':boot.token,'Content-Type':'application/octet-stream',
    'X-MolWeave-Check':'methods','X-MolWeave-Preview':ticket
  },data:Buffer.concat([pbe.bytes,d3.bytes])})
  assert.equal(stale.status(),409)
  console.log('PASS',type,'unused pre-restart grant refused by the new server')
  const choose=async(s,item)=>{
    const n=writes.length
    const [picker]=await Promise.all([page.waitForEvent('filechooser'),press(s)])
    assert.ok(!picker.isMultiple())
    await picker.setFiles({name:marker+'.zip',mimeType:'application/zip',buffer:item.bytes})
    assert.equal(writes.length,n)
    assert.ok(!(await text('#report-check')).includes(marker))
    assert.equal(await count('#sm-verdict,#sm-csv,#sm-txt'),0)
  }
  async function loadFirst(item) {
    await choose('#report-zip',item)
    await page.fill('#report-expected',item.sha.toUpperCase())
    await press('#report-consent','Space')
    const [res]=await Promise.all([reply(report),press('#report-run')])
    assert.equal(res.status(),200)
    const view=await res.json()
    assert.equal(view.plan.id,item.id)
    assert.equal(view.site_runs[0].run_id,item.run)
    await seen('#sr-open')
    await seen('#sm-open')
    await press('#sm-open')
    assert.equal(await count('#sm-zip:focus'),1)
    assert.ok(await el('#sm-inspect').isDisabled())
  }
  async function inspect(status=200) {
    await press('#sm-permit','Space')
    const [res]=await Promise.all([reply(report),press('#sm-inspect')])
    const data=await res.json()
    assert.equal(res.status(),status,data.error)
    await seen('#sm-title:visible,#sm-error:not(:empty)')
    assert.ok(!(await el('#sm-permit').isChecked()))
    return data
  }
  async function empty() {
    assert.equal(await count('#sm-verdict,#sm-csv,#sm-txt,#sm-output [data-sm-row]'),0)
    assert.ok(!(await el('#sm-consent').isChecked()))
    assert.ok(await el('#sm-check').isDisabled())
  }
  async function loadSecond(item) {
    await choose('#sm-zip',item)
    assert.equal(await page.inputValue('#sm-expected'),'')
    await page.fill('#sm-expected',item.sha)
    const data=await inspect()
    assert.equal(await text('#sm-error'),'')
    assert.equal(data.sha256,item.sha)
    assert.equal(await count('#sm-title:focus'),1)
    assert.equal(await page.inputValue('#sm-pbe-run'),pbe.run)
    assert.equal(await page.inputValue('#sm-d3-run'),d3.run)
    assert.equal(await text('#sm-pbe-id'),'#'+pbe.run)
    assert.equal(await text('#sm-d3-id'),'#'+d3.run)
    await empty()
  }
  const approve=async()=>{
    await press('#sm-consent','Space')
    assert.ok(await el('#sm-check').isEnabled())
  }
  async function compare(first,systems) {
    const files=first===pbe?[pbe,d3]:[d3,pbe]
    await approve()
    const [res]=await Promise.all([reply(check),press('#sm-check')])
    const v=await res.json()
    assert.equal(res.status(),200,v.error)
    const headers=res.request().headers()
    assert.equal(headers['x-molweave-check'],'methods')
    assert.match(headers['x-molweave-preview'],/^[\w-]{32}$/)
    assert.equal(headers['content-type'],'application/octet-stream')
    assert.ok(!JSON.stringify(headers).includes(marker))
    assert.deepEqual(latest(prepare),{consent:true,reports:files.map(item=>({
      expected:item.sha,sha256:item.sha,bytes:item.bytes.length,plan_id:item.id,run_id:item.run,systems
    }))})
    await seen('#sm-verdict,#sm-error:not(:empty)')
    assert.equal(await text('#sm-error'),'')
    assert.equal(await count('#sm-verdict:focus'),1)
    assert.equal(v.mode,'methods')
    assert.deepEqual(v.reports.map(r=>r.report.sha256),[pbe.sha,d3.sha])
    assert.deepEqual(v.reports.map(r=>r.index),first===pbe?[1,2]:[2,1])
    const sign=systems[0]==='s1'?1:-1
    for(const r of v.reports) assert.deepEqual(r.result.records.map(d=>d.system_id),systems)
    assert.equal(v.reports[0].result.delta.eh,.0007*sign)
    assert.equal(v.reports[1].result.delta.eh,.001*sign)
    assert.equal(v.change.delta.eh,.0003*sign)
    assert.match(await text('#sm-verdict'),sign===1?/增大/:/减小/)
    const reading=await text('[data-sm-row=cell]')
    assert.ok(reading.includes(v.change.delta.exact_eh+' Eh')&&reading.includes('kJ/mol')&&reading.includes(' eV'))
    assert.ok(Math.abs(v.change.delta.kj_mol-sign*.787649892)<1e-12)
    if(systems.length===5) {
      assert.equal(v.change.frozen.delta.eh,-.0001*sign)
      assert.equal(v.change.frozen.guest_delta.eh,.0004*sign)
      assert.ok((await text('[data-sm-row=delta]')).includes(v.change.frozen.delta.exact_eh+' Eh'))
    } else {
      assert.equal(v.change.frozen,null)
      assert.equal(await count('[data-sm-row=delta]'),0)
    }
    assert.equal(await count('#sm-output a,#sm-output img,#sm-output script,#sm-output iframe,#sm-output [data-act]'),0)
    return {v,headers}
  }
  const open=act('reportCheck')
  await press(act('textStart'))
  await page.fill('#direction','草稿 '+marker)
  await reveal(page,open)
  await press(open)
  await loadFirst(d3)
  await choose('#sm-zip',d3)
  await inspect()
  assert.match(await text('#sm-error'),/相同/)
  assert.equal(await count('#sm-mode'),0)
  await choose('#sm-zip',pbe)
  await page.fill('#sm-expected','x')
  assert.ok(await el('#sm-permit').isDisabled())
  await page.fill('#sm-expected',d3.sha)
  await inspect(409)
  assert.match(await text('#sm-error'),/摘要|SHA/)
  assert.ok(writes.every(w=>w.path===report))
  await loadSecond(pbe)
  await page.selectOption('#sm-mode','5')
  await shot('methods-roles')
  await page.selectOption('#sm-pbe-A','s2')
  assert.ok(await el('#sm-consent').isDisabled())
  await page.selectOption('#sm-pbe-B','s1')
  await page.selectOption('#sm-pbe-GA','s5')
  await page.selectOption('#sm-pbe-GB','s4')
  await approve()
  const [bad]=await Promise.all([reply(check),press('#sm-check')])
  assert.equal(bad.status(),422)
  await seen('#sm-error:not(:empty)')
  assert.match(await text('#sm-error'),/方向相反/)
  await empty()
  assert.equal(await page.inputValue('#sm-pbe-A'),'s2')
  assert.equal(await page.inputValue('#sm-d3-A'),'s1')
  for(const [key,id] of Object.entries({A:'s1',B:'s2',GA:'s4',GB:'s5'})) await page.selectOption(byID('pbe',key),id)
  const {v,headers}=await compare(d3,ids)
  const replay=await page.request.post(base+check,{headers:{
    'X-MolWeave-Token':boot.token,'Content-Type':headers['content-type'],
    'X-MolWeave-Check':'methods','X-MolWeave-Preview':headers['x-molweave-preview']
  },data:Buffer.concat([d3.bytes,pbe.bytes])})
  assert.equal(replay.status(),409)
  await shot('methods-result')
  await press('.sm-evidence summary')
  await press('.sm-evidence .site-summary summary')
  const t=await text('.sm-evidence')
  for(const [i,item] of v.reports[0].result.records.entries()) {
    assert.ok(t.includes(item.energy_printed)&&t.includes(item.output_sha256))
    assert.ok(t.includes(v.reports[0].locations[i].output))
  }
  const before=writes.length
  const csv=await download('#sm-csv','comparison.csv')
  const txt=await download('#sm-txt','comparison.txt')
  assert.equal(writes.length,before)
  assert.equal(csv.toString('utf8'),v.csv)
  assert.equal(txt.toString('utf8'),v.receipt)
  assert.ok(v.csv.startsWith('\uFEFF'))
  for(const body of [v.csv,v.receipt]) {
    assert.ok(body.includes(pbe.sha)&&body.includes(d3.sha))
    assert.ok(!body.includes(marker)&&!body.includes('preview_id')&&!body.includes('/Users/'))
  }
  execFileSync(python,['-IB','-c',`import csv,io,sys
rows=list(csv.reader(io.StringIO(sys.stdin.buffer.read().decode("utf-8-sig"))))
assert len(rows)>10 and len(set(map(len,rows)))==1
assert any(sys.argv[1] in cell for row in rows for cell in row)
assert any(sys.argv[2] in cell for row in rows for cell in row)
`,v.change.delta.exact_eh,v.change.frozen.delta.exact_eh],{env,input:csv})
  console.log('PASS',type,'same method, SHA mismatch, role reversal refused, replay blocked, signed values, original locations and CSV/TXT readback')
  await press('#sm-swap')
  await empty()
  for(const col of ['pbe','d3']) {
    for(const [role,id] of Object.entries({A:'s2',B:'s1',S:'s3',GA:'s5',GB:'s4'}))
      assert.equal(await page.inputValue(byID(col,role)),id)
  }
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await el('#sm-grid').evaluate(node=>node.scrollIntoView({block:'start'}))
  await shot('methods-narrow')
  const rev=(await compare(d3,reversed)).v
  assert.equal(rev.change.delta.eh,-v.change.delta.eh)
  assert.equal(rev.change.frozen.delta.eh,-v.change.frozen.delta.eh)
  await shot('methods-reversed')
  assert.equal((await download('#sm-csv','reverse.csv')).toString('utf8'),rev.csv)
  await press('#sm-adjust')
  await empty()
  assert.equal(await count('#sm-mode:focus'),1)
  await page.selectOption('#sm-mode','3')
  await compare(d3,reversed.slice(0,3))
  await page.selectOption('#sm-mode','2')
  await empty()
  await press('#sm-swap')
  await compare(d3,ids.slice(0,2))
  await press('#sm-edit')
  await empty()
  assert.equal(await count('#sm-expected:focus'),1)
  await press('#sm-clear')
  assert.equal(await count('#sm-zip:focus'),1)
  assert.equal(await page.inputValue('#sm-expected'),'')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await loadSecond(pbe)
  console.log('PASS',type,'both roles and guests swapped, 2/3/5 definitions, 320px dark and edit/clear')
  // Hold the one-use grant. Changing a file or cancelling before grant
  // delivery must revoke it and must never upload either report for comparison.
  for(const cancel of [true,false]) {
    let release,issued
    const held=new Promise(resolve=>{release=resolve})
    const ready=new Promise(resolve=>{issued=resolve})
    const n=writes.filter(w=>w.path===check).length
    await page.route('**'+prepare,async route=>{
      const response=await route.fetch({maxRedirects:0})
      issued((await response.json()).preview_id)
      await held
      await route.fulfill({response})
    },{times:1})
    await approve()
    const [,ticket]=await Promise.all([press('#sm-check'),ready,page.waitForRequest('**'+prepare)])
    await seen('#sm-cancel')
    if(cancel) await press('#sm-cancel')
    else await choose('#sm-zip',d3)
    const returned=reply(revoke)
    release()
    assert.equal((await returned).status(),200)
    assert.equal(latest(revoke).preview_id,ticket)
    assert.equal(writes.filter(w=>w.path===check).length,n)
    await empty()
  }
  await press('#sm-back')
  assert.equal(await count('#sm-open:focus'),1)
  assert.equal(await count('#sm-zip,#sm-verdict,#sm-csv'),0)
  await loadFirst(pbe)
  await loadSecond(d3)
  await page.selectOption('#sm-mode','5')
  // Replace a successful response only. Pass the exact authorized binary
  // bytes in this interception because WebKit may omit a Blob in route.fetch.
  await page.route('**'+check,async route=>{
    const response=await route.fetch({maxRedirects:0,postData:Buffer.concat([pbe.bytes,d3.bytes])})
    if(response.status()!==200) return route.fulfill({response})
    const fake=await response.json()
    fake.change.delta={eh:0,exact_eh:'0',ev:0,kj_mol:0}
    await route.fulfill({response,json:fake})
  },{times:1})
  await approve()
  const [edited]=await Promise.all([reply(check),press('#sm-check')])
  assert.equal(edited.status(),200)
  await seen('#sm-error:not(:empty)')
  await empty()
  await page.clock.install()
  const normal=(await compare(pbe,ids)).v
  assert.deepEqual(normal.change,v.change)
  await page.clock.fastForward((normal.expires_in+1)*1000)
  await seen('#sm-error:not(:empty)')
  assert.match(await text('#sm-error'),/过期/)
  await empty()
  await compare(pbe,ids)
  await choose('#report-zip',pbe)
  assert.equal(await count('#sm-zip,#sm-verdict,#sm-csv,#report-verdict'),0)
  await page.keyboard.press('Escape')
  await page.waitForSelector('dialog',{state:'hidden'})
  assert.equal(await count(open+':focus'),1)
  assert.equal(await page.inputValue('#direction'),'草稿 '+marker)
  assert.ok(writes.every(w=>[report,prepare,check,revoke].includes(w.path)))
  assert.ok(!JSON.stringify(writes).includes(marker))
  assert.deepEqual(fs.readdirSync(path.join(work,type+'-receiver')).filter(n=>/^[a-f0-9]{32}$/.test(n)),[])
  console.log('PASS',type,'pending grant cancelled and replaced, tampered reply refused, upload order invariant, expiry and retry, draft and empty receiver')
}
