// Only the upstream byte fetch is replaced (offline_service.py). All ticket,
// identity, SDF, archive, draft and plan checks use the local workbench.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const endpoint='/api/pubchem/'
const filename='MolWeave-pubchem.zip'

function inspect(file,view,identity,python,env) {
  execFileSync(python,['-IB','-c',String.raw`import json, sys, zipfile
from hashlib import sha256
v,identity=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    assert {"structure.sdf","structure.xyz","source.json","README.txt","LICENSE","NOTICE","manifest.json","SHA256SUMS"}<=set(z.namelist())
    doc=json.loads(z.read("source.json"))
    assert doc["identity"]==identity and doc["record"]==v["record"]
    assert doc["source_url"]==v["source_url"] and doc["provider"]=="PubChem PUG REST" and doc["units"]=="angstrom"
    assert z.read("structure.xyz")==v["xyz"].encode("ascii")
    assert z.read("structure.sdf").startswith(str(v["cid"]).encode()+b"\n                    3D\n\n")
    for ext in ["sdf","xyz"]:
        field=ext+"_sha256"
        assert sha256(z.read("structure."+ext)).hexdigest()==doc[field]==v[field]
    for row in z.read("SHA256SUMS").decode().splitlines():
        digest, name=row.split("  ",1)
        assert sha256(z.read(name)).hexdigest()==digest
        assert b"PRIVATE_DRAFT" not in z.read(name) and v["structure_id"].encode() not in z.read(name)
`,file],{env,input:JSON.stringify([view,identity])})
}

module.exports=async({page,el,click,go,shot,resize,post,latest,writes,act,base,boot,type,python,env,work,reopen})=>{
  const open=act('pubchem'),draft=()=>page.evaluate(()=>[
    (document.querySelector('#input [data-field=name]')||document.querySelector('#input [data-system=name]')).value,
    ...[...document.querySelectorAll('#input [data-system],#direction,#project-solvent')].map(e=>e.value)
  ])
  const field=k=>page.inputValue(`[data-system="${k}"]`)
  const press=(selector,key='Enter')=>el(selector).press(key)
  const tick=selector=>press(selector,'Space')
  const shown=selector=>page.waitForSelector(selector)
  const absent=selector=>page.waitForSelector(selector,{state:'detached'})
  const count=name=>writes.filter(w=>w.path===endpoint+name).length
  const send=(path,data)=>page.request.post(base+endpoint+path,{headers:{
    Origin:base,'X-MolWeave-Token':boot.token},data})
  const close=async()=>{
    await page.keyboard.press('Escape')
    await absent('dialog[open]')
  }
  const mode=async name=>{
    const s=`[name=pc-mode][value="${name}"]`
    if(!await page.isChecked(s)) await click(s)
  }
  const preview=async(kind,q)=>{
    await mode(kind)
    await page.fill('#pc-query',q)
    const v=await post('#pc-preview',endpoint+'preview')
    await shown('#pc-request-title')
    assert.deepEqual(latest(endpoint+'preview'),{mode:kind,query:q})
    assert.deepEqual(await page.locator('#pc-request code').allTextContents(),v.requests.map(s=>'GET '+s))
    assert.equal(await el('#pc a').count(),0)
    assert.ok(await page.isDisabled('#pc-lookup')&&!await page.isChecked('#pc-consent'))
    return v
  }
  const lookup=async(v,status=200)=>{
    await tick('#pc-consent')
    const found=await post('#pc-lookup',endpoint+'lookup',status)
    assert.deepEqual(latest(endpoint+'lookup'),{mode:v.mode,query:v.query,preview_id:v.preview_id,consent:true})
    await shown(status===200?'#pc-found':'#pc-notice.pc-risk')
    assert.equal(await el('#pc-consent').count(),0)
    return found
  }
  const select=async(found,cid)=>{
    const v=await post('#pc-pick-'+cid,endpoint+'structure-preview')
    await shown('#pc-request-title')
    assert.deepEqual(latest(endpoint+'structure-preview'),{lookup_id:found.lookup_id,cid})
    assert.equal(await el('#pc-request code').textContent(),`GET https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/${cid}/SDF?record_type=3d`)
    assert.ok(!await page.isChecked('#pc-consent')&&await page.isDisabled('#pc-fetch'))
    return v
  }
  const fetch=async(v,status=200)=>{
    await tick('#pc-consent')
    const view=await post('#pc-fetch',endpoint+'structure',status)
    assert.deepEqual(latest(endpoint+'structure'),{lookup_id:v.lookup_id,cid:v.cid,preview_id:v.preview_id,consent:true})
    await shown(status===200?'#pc-ready':'#pc-notice.pc-risk')
    if(status===200) {
      assert.ok(await page.isDisabled('#pc-download'))
      if(await el('#pc-apply').count()) assert.ok(await page.isDisabled('#pc-apply'))
    }
    return view
  }
  const bound=v=>({cid:v.cid,structure_id:v.structure_id,sdf_sha256:v.sdf_sha256,xyz_sha256:v.xyz_sha256,confirmed:true})
  const apply=async(v,target)=>{
    await tick('#pc-draft-ok')
    assert.ok(await page.isDisabled('#pc-download'))
    await post('#pc-apply',endpoint+'apply')
    await absent('#pc')
    assert.deepEqual(latest(endpoint+'apply'),{...bound(v),target})
    assert.equal(await field('name'),'PubChem CID '+v.cid)
    assert.equal(await field('text'),v.xyz)
    assert.equal(await field('charge'),'')
    assert.equal(await field('multiplicity'),'')
    assert.ok(await el('[data-system=charge]:focus').count())
  }
  if(reopen) {
    assert.equal((await send('lookup',reopen.unused)).status(),409)
    const restored=await page.request.get(base+'/api/projects/'+reopen.id).then(r=>r.json())
    assert.equal(restored.systems[0].text,reopen.xyz)
    assert.equal(restored.systems[0].name,'PubChem CID 702')
    assert.equal(restored.systems[0].charge,0)
    assert.equal(restored.systems[0].multiplicity,1)
    await press(open)
    await shown('#pc-query:focus')
    assert.equal(await page.inputValue('#pc-query'),'')
    assert.equal(await el('#pc-content article,#pc-consent,#pc-ready').count(),0)
    console.log('PASS',type,'cold restart invalidates unused query authorization, project retains confirmed XYZ only')
    return
  }
  const start=writes.length,downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  await page.fill('#direction','几何优化与振动频率 · PRIVATE_DRAFT')
  await page.fill('#project-solvent','乙腈')
  const before=await draft()
  await click('#find-tools')
  await page.fill('#finder-search','PubChem')
  await click('#finder-results [data-tool="pubchem"]')
  await shown(open+':focus')
  await page.keyboard.press('Enter')
  await shown('#pc-query:focus')
  assert.equal(await page.inputValue('#pc-query'),'')
  await press('#pc-example')
  assert.equal(await page.inputValue('#pc-query'),'ethanol')
  assert.equal(writes.length,start)
  const [previewResponse]=await Promise.all([page.waitForResponse(base+endpoint+'preview'),press('#pc-query')])
  await shown('#pc-request-title')
  await shot('pc-requests')
  await tick('#pc-consent')
  const revoked=await previewResponse.json()
  await Promise.all([page.waitForResponse(base+endpoint+'discard'),press('#pc-withdraw')])
  assert.deepEqual(latest(endpoint+'discard'),{id:revoked.preview_id})
  assert.equal(count('lookup'),0)
  await preview('name','ethanol')
  await tick('#pc-consent')
  await page.fill('#pc-query','sample')
  assert.equal(await el('#pc-lookup').count(),0)
  const found=await lookup(await preview('name','sample'))
  assert.deepEqual(found.rows.map(r=>r.cid),[962,702])
  assert.equal((await send('lookup',latest(endpoint+'lookup'))).status(),409)
  assert.match(await page.innerText('#pc-content'),/H2O[\s\S]*C2H6O/)
  assert.match(await page.innerText('#pc-content'),/LFQSCWFLJHTTHZ-UHFFFAOYSA-N/)
  assert.equal(count('structure-preview'),0)
  await shot('pc-candidates')
  await select(found,962)
  await tick('#pc-consent')
  await press('#pc-back')
  assert.equal(count('structure'),0)
  const view=await fetch(await select(found,702))
  assert.equal(view.record.atom_count,9)
  assert.equal(view.record.hydrogen_count,6)
  assert.equal(view.cid,702)
  await press('#pc-model canvas','ArrowRight')
  await press('#pc-model [data-act=expand]')
  await page.keyboard.press('Escape')
  await shown('#pc-model .scene:not(.expanded)')
  await press('#pc-proof summary')
  assert.equal(await el('#pc-proof pre').textContent(),view.xyz)
  await press('#pc-proof summary')
  await shot('pc-ethanol')
  const modelBox=await el('#pc-model canvas').boundingBox()
  const tools=await el('#pc-model .scene-tools').boundingBox()
  assert.ok(modelBox.y+modelBox.height<=tools.y+8)
  await tick('#pc-zip-ok')
  assert.ok(await page.isDisabled('#pc-apply'))
  const [file]=await Promise.all([page.waitForEvent('download'),press('#pc-download')])
  assert.equal(file.suggestedFilename(),filename)
  assert.deepEqual(latest(endpoint+'download'),bound(view))
  const out=path.join(work,type+'-pubchem.zip')
  await file.saveAs(out)
  inspect(out,view,found.rows[1],python,env)
  assert.ok(await page.isDisabled('#pc-download'))
  await apply(view,2)
  assert.equal((await send('apply',latest(endpoint+'apply'))).status(),409)
  assert.equal(await page.locator('.systems [data-act=system]').count(),2)
  await click(act('system')+'[data-i="0"]')
  assert.deepEqual(await draft(),before)
  await click(act('undoSystem'))
  assert.deepEqual(await draft(),before)
  console.log('PASS',type,'finder, explicit opt-ins, editable preview, two candidates, second CID, one-use tickets, real ZIP, nonempty draft and undo')

  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await press(open)
  await shown('#pc-query:focus')
  const none=await lookup(await preview('name','水样'))
  assert.equal(none.rows.length,0)
  assert.equal(none.requests.length,1)
  assert.match(await page.innerText('#pc-found'),/未命中/)
  await press('#pc-reset')
  await lookup(await preview('name','slow'),504)
  assert.match(await page.innerText('#pc-notice'),/超时/)
  await press('#pc-offline')
  await shown(act('molfileChoose')+':focus')
  await absent('#pc')
  await close()
  await press(open)
  await shown('#pc-query:focus')
  assert.equal(await page.inputValue('#pc-query'),'')
  await mode('cid')
  await page.fill('#pc-query','000702')
  assert.ok(await page.isDisabled('#pc-preview'))
  await press('#pc-example')
  assert.equal(await page.inputValue('#pc-query'),'702')
  const incomplete=await lookup(await preview('cid','900002'))
  assert.equal(incomplete.rows[0].available,false)
  assert.equal(await page.locator('[data-pc-cid]').count(),0)
  assert.match(await page.innerText('#pc-content'),/未提供/)
  await press('#pc-reset')
  for(const cid of [900003,900004]) {
    const bad=await lookup(await preview('cid',String(cid)))
    await fetch(await select(bad,cid),422)
    assert.match(await page.innerText('#pc-notice'),/三维|3D|CID/)
    assert.equal(await el('#pc-download,#pc-apply,#pc-consent').count(),0)
    await shown('#pc-pick-'+cid)
    await press('#pc-reset')
  }
  const waterPreview=await preview('cid','962')
  await shot('pc-phone-request')
  const water=await lookup(waterPreview)
  assert.equal(water.requests.length,1)
  await shot('pc-phone-candidate')
  const waterView=await fetch(await select(water,962))
  assert.equal(waterView.record.formula,'H2O')
  await shot('pc-phone-model')
  await tick('#pc-draft-ok')
  await el('#pc-apply').scrollIntoViewIfNeeded()
  await shot('pc-phone-actions')
  await send('discard',{id:waterView.structure_id})
  await post('#pc-apply',endpoint+'apply',409)
  await shown('#pc-notice.pc-risk')
  await shot('pc-expired')
  assert.equal(await el('#pc-download,#pc-apply,#pc-draft-ok,#pc-ready').count(),0)
  assert.deepEqual(await draft(),before)
  await close()
  await shown(open+':focus')
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  console.log('PASS',type,'320px dark keyboard, no results, timeout and local-file fallback, missing fields, CID mismatch, rejected 2D, stale structure')

  await press(open)
  const approved=await preview('cid','702')
  await tick('#pc-consent')
  await page.evaluate(()=>{window.normalClock=Date.now;Date.now=()=>window.normalClock()+601000})
  const calls=count('lookup')
  await press('#pc-lookup')
  await shown('#pc-notice.pc-risk')
  assert.equal(count('lookup'),calls)
  await page.evaluate(()=>{Date.now=window.normalClock})
  assert.equal(await page.inputValue('#pc-query'),approved.query)
  // Emulate a transport that has already received its response before abort.
  await page.evaluate(()=>{
    const send=window.fetch
    window.fetch=async(req,opts)=>{
      if(req!==window.delayNext) return send(req,opts)
      window.delayNext=null
      const response=await send(req,{...opts,signal:undefined})
      const body=await response.arrayBuffer()
      await new Promise(resolve=>{window.releaseResponse=resolve})
      window.releaseResponse=null
      return new Response(body,{headers:response.headers,status:response.status})
    }
  })
  const delay=async(button,name)=>{
    const url=endpoint+name
    await page.evaluate(u=>{window.delayNext=u},url)
    const n=count(name)
    const [res]=await Promise.all([page.waitForResponse(base+url),
      el(button).evaluate(b=>{b.click();b.click()})])
    assert.equal(res.status(),200)
    await page.waitForFunction(()=>!!window.releaseResponse)
    assert.equal(count(name),n+1)
    await shown('#pc-cancel')
    return res
  }
  const release=async()=>{
    await page.evaluate(()=>window.releaseResponse())
    await page.waitForFunction(()=>!window.releaseResponse)
  }
  await preview('cid','702')
  await tick('#pc-consent')
  const late=await (await delay('#pc-lookup','lookup')).json()
  await press('#pc-cancel')
  await page.fill('#pc-query','962')
  const remove=page.waitForRequest(req=>req.url()===base+endpoint+'discard'&&req.postDataJSON().id===late.lookup_id)
  await release()
  await remove
  assert.equal(await page.inputValue('#pc-query'),'962')
  assert.equal(await el('#pc-found,#pc-pick-702').count(),0)
  const byNumber=async cid=>fetch(await select(await lookup(await preview('cid',String(cid))),cid))
  await byNumber(962)
  await tick('#pc-zip-ok')
  await delay('#pc-download','download')
  await close()
  await press(open)
  await preview('name','ethanol')
  await release()
  await shown('#pc-lookup:disabled')
  await press('#pc-withdraw')
  await byNumber(962)
  await tick('#pc-draft-ok')
  await delay('#pc-apply','apply')
  await press('#pc-reset')
  await release()
  await shown('#pc-query')
  assert.equal(await el('#pc-draft-ok,#pc-apply').count(),0)
  assert.deepEqual(await draft(),before)
  assert.deepEqual(downloads,[filename])
  await close()
  console.log('PASS',type,'local expiry, discard after cancellation, late lookup/download/apply across close, reopen and reset, duplicate clicks')

  for(let i=1;i<8;i++) await click('#input '+act('add'))
  await press(open)
  await byNumber(962)
  assert.equal(await el('#pc-draft-ok,#pc-apply').count(),0)
  assert.match(await page.innerText('#pc-content'),/已有 8 套/)
  await close()
  await click(act('new'))
  await click(act('confirm'))
  await page.fill('#direction','几何优化与振动频率')
  await press(open)
  const fresh=await byNumber(702)
  assert.match(await page.innerText('#pc-apply'),/带入空白/)
  await apply(fresh,1)
  assert.equal(await page.locator('.systems').count(),0)
  assert.ok(writes.slice(start).every(w=>w.path.startsWith(endpoint)&&
    !/PRIVATE_DRAFT|乙腈|水二聚体|role|coordinates|project|Bearer/.test(JSON.stringify(w.body))))
  await shot('pc-draft')
  await page.fill('[data-system=charge]','0')
  await page.fill('[data-system=multiplicity]','1')
  const project=await post('#generate','/api/projects')
  assert.deepEqual(latest('/api/projects').systems,[{name:'PubChem CID 702',format:'xyz',text:fresh.xyz,
    role:'primary',fragments:[],charge:0,multiplicity:1}])
  assert.ok(project.systems[0].text.includes(fresh.sdf_sha256))
  assert.equal(project.results.length,0)
  assert.ok(project.plans.some(p=>p.ready))
  assert.doesNotMatch(JSON.stringify(project),/PRIVATE_DRAFT|LFQSCWFLJHTTHZ|pubchem\.ncbi\.nlm|preview_id|structure_id|lookup_id/)
  await go(0)
  await press(open)
  assert.equal(await page.inputValue('#pc-query'),'')
  const attempts=count('lookup')
  await lookup(await preview('name','pause'),429)
  assert.match(await page.innerText('#pc-notice'),/受限|暂停/)
  assert.equal(await page.inputValue('#pc-query'),'pause')
  assert.equal(await el('#pc-lookup,#pc-pick-702').count(),0)
  await close()
  assert.equal(count('lookup'),attempts+1)
  assert.equal(await field('text'),fresh.xyz)
  console.log('PASS',type,'full draft blocked, explicit CID to blank XYZ, manual electronic state and actual local planning, provenance retained, rate-limited without retry')
  // Create a fresh, deliberately unconsumed preview to test a real service restart.
  const q={mode:'cid',query:'962'}
  const ticket=await (await send('preview',q)).json()
  assert.match(ticket.preview_id,/^[A-Za-z0-9_-]{32}$/)
  return {id:project.id,xyz:fresh.xyz,unused:{...q,preview_id:ticket.preview_id,consent:true}}
}
