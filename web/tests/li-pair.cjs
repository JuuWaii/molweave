// Local receiver only. water/other repackage the recorded test receipt.
// shifted/mismatch are deliberately synthetic one-cycle records for UI QA.
// No SCF, VMD, external service or archive script is run here.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const sha=bytes=>require('node:crypto').createHash('sha256').update(bytes).digest('hex')

function checkZip(python,env,output,expected) {
  execFileSync(python,['-IB','-c',`import csv, io, json, sys, zipfile
import xml.etree.ElementTree as ET
from hashlib import sha256
e=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    sums=z.read("SHA256SUMS").decode().splitlines()
    assert len(sums)==len(z.namelist())-1
    for row in sums:
        digest,name=row.split('  ',1)
        assert sha256(z.read(name)).hexdigest()==digest
    p=json.loads(z.read("pair.json"))
    assert p["mapping_confirmed"] and p["coordinate_export_confirmed"]
    for key in ["a_sha256","b_sha256","geometry_status","distances","svp","tzvp","a_delta","b_delta","contrast"]:
        assert p[key]==e["pair"][key],key
    assert p["selection"]["projection"]==e["plane"] and p["selection"]["oxygen"]==e["oxygen"]
    rows=lambda name:list(csv.DictReader(io.StringIO(z.read(name).decode('utf-8-sig'))))
    for letter in ("A","B"):
        info=p[letter.lower()]
        assert info["sha256"]==e[letter]["sha256"] and info["compared"]==e[letter]["compared"]
        assert sha256(z.read(letter+"/geometry.xyz")).hexdigest()==e[letter]["result"]["geometry_sha256"]
        assert len(rows(letter+"/points.csv"))==10
    values=rows("comparison.csv")
    assert len(values)==9
    for row,key in zip(values[4:],["svp","tzvp","a_delta","b_delta","contrast"]):
        for k,value in e["pair"][key].items():
            assert float(row[k])==value
    ds=rows("distances.csv")
    assert [int(r["oxygen"]) for r in ds]==[d["oxygen"] for d in p["distances"]]
    assert all(float(r["delta_angstrom"])==d["delta_angstrom"] for r,d in zip(ds,p["distances"]))
    image=ET.fromstring(z.read("pair.svg"))
    text="".join(image.itertext())
    assert all(s in text for s in ("Li"+str(p["lithium"]),"O"+str(e["oxygen"]),p["a_sha256"],p["b_sha256"]))
    assert not any(name.endswith((".log",".zip",".py",".tcl")) for name in z.namelist())
    for name in z.namelist():
        assert not any(s in z.read(name) for s in (b"private-packet", b"preview_id",b"project_id"))
`,output],{env,input:JSON.stringify(expected)})
}

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,shot,resize,post,writes,act,base,boot,type,env,work,python})=>{
  const dir=path.join(work,type+'-packets')
  // Reuse the bounded test writer, with two extra synthetic receipts only
  // in the isolated test directory. No application endpoint creates these.
  const xyz=boot.examples.find(e=>e.name==='二甘醇二甲醚与锂离子').systems[0].text
  execFileSync(python,['-IB','-c',`import runpy, sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
mod=runpy.run_path("tests/compute/li_basis_packet.py")
out=Path(sys.argv[1])
mod["samples"](out)
test=mod["synthetic"]
(out/"tiny.zip").write_bytes(test(mod["job"]()["atoms"],rid="feed00000003",offsets=(.002,.001+1e-12)))
if sys.argv[2]=="synthetic":
    rows=sys.stdin.buffer.read().decode("utf-8").strip().splitlines()[2:]
    atoms=[[e,list(map(float,xyz))] for e,*xyz in map(str.split,rows)]
    assert len(atoms)==24
    (out/"multi.zip").write_bytes(test(atoms,rid="feed00000004"))
`,dir,env.MW_WEB_LI_PAIR_GLYME?'original':'synthetic'],{env,input:xyz})
  const get=name=>fs.readFileSync(path.join(dir,name+'.zip'))
  const a=get('water'),b=get('shifted'),draft='保留我的研究草稿'
  const endpoint='/api/li-basis/',entry=act('liReceive'),save='#lp-download'
  const key=(selector,k='Enter')=>el(selector).press(k)
  const space=selector=>key(selector,'Space')
  const text=selector=>el(selector).innerText()
  const seen=selector=>page.waitForSelector(selector)
  const count=()=>writes.filter(w=>w.body?.binary).length
  const downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  const absent=async()=>assert.equal(await page.locator('#lp-map-a,#lp-map-b,#lp-distance,#lp-contrast,#lp-download').count(),0)
  const pick=async(prefix,buffer)=>{
    const n=count()
    const [picker]=await Promise.all([page.waitForEvent('filechooser'),key(prefix+'-zip')])
    assert.ok(!picker.isMultiple())
    await picker.setFiles({name:'private-packet.zip',mimeType:'application/zip',buffer})
    assert.equal(count(),n)
    assert.ok(await el(prefix+'-run').isDisabled())
    assert.ok(!await el(prefix+'-consent').isChecked())
    assert.ok(!(await text(prefix)).includes('private-packet'))
    await absent()
  }
  const first=async(buffer=a)=>{
    await pick('#lr',buffer)
    await page.fill('#lr-expected',sha(buffer).toUpperCase())
    await space('#lr-consent')
    const data=await post('#lr-run',endpoint+'check')
    await seen('#lr-verdict')
    assert.equal(data.compared,true)
    await space('#lr-export-consent')
    await key('#lr-add')
    await seen('#lp-zip:focus')
    assert.equal(await page.locator('#lr-download').count(),0)
    assert.ok(await el('#lp-run').isDisabled())
    assert.equal(await el('#lp-expected').inputValue(),'')
    assert.ok((await text('#lp-identities')).includes(data.sha256.slice(0,12)))
    return data
  }
  const second=async(buffer=b,digest='',code=200)=>{
    await pick('#lp',buffer)
    await page.fill('#lp-expected',digest)
    await space('#lp-consent')
    const data=await post('#lp-run',endpoint+'check',code)
    if(code!==200) {
      await seen('#lp-alert:not(:empty)')
      assert.ok(await el('#lp-run').isDisabled())
      await absent()
      return
    }
    await seen('#lp-swap')
    assert.equal(data.compared,!!digest)
    assert.ok(!await el('#lp-mapping').isChecked())
    assert.ok(await el('#lp-compare').isDisabled())
    assert.ok((await text('#lp-identities')).includes(data.sha256.slice(0,12)))
    return data
  }
  const compare=async(A,B,code=200)=>{
    assert.ok(!await el('#lp-mapping').isChecked())
    assert.ok(await el('#lp-compare').isDisabled())
    const n=count()
    await space('#lp-mapping')
    assert.equal(count(),n)
    const sent=page.waitForRequest(base+endpoint+'pair')
    const data=await post('#lp-compare',endpoint+'pair',code)
    const headers=(await sent).headers()
    assert.equal(headers['content-type'],'application/octet-stream')
    assert.equal(headers['x-molweave-a-bytes'],String(A.bytes))
    assert.equal(headers['x-molweave-check'],'confirm')
    assert.equal(headers['x-molweave-mapping'],'confirm')
    for(const [key,view] of [['a',A],['b',B]]) {
      assert.equal(headers['x-molweave-'+key+'-preview'],view.preview_id)
      assert.equal(headers['x-molweave-'+key+'-sha256'],view.compared?view.sha256:undefined)
    }
    if(code!==200) return data
    await seen('#lp-verdict,#lr-error:not(:empty)')
    assert.equal(await text('#lr-error'),'')
    assert.ok(await el('#lp-verdict:focus').count())
    assert.equal(data.a_sha256,A.sha256)
    assert.equal(data.b_sha256,B.sha256)
    assert.ok(await el(save).isDisabled())
    assert.equal(await el('#lp-export-consent').isChecked(),false)
    assert.equal(await el('input[name=lp-metric]:checked').inputValue(),'cp')
    assert.equal(await el('#lp-unit').inputValue(),'kj_mol')
    return data
  }
  const download=async(A,B,pair,oxygen,plane)=>{
    await space('#lp-export-consent')
    const [file,response]=await Promise.all([page.waitForEvent('download'),
      page.waitForResponse(base+endpoint+'pair-download'),key(save)])
    assert.equal(response.status(),200)
    assert.equal(file.suggestedFilename(),'MolWeave-li-basis-pair.zip')
    const headers=response.request().headers()
    assert.equal(headers['x-molweave-export'],'confirm')
    assert.equal(headers['x-molweave-oxygen'],String(oxygen))
    assert.equal(headers['x-molweave-view'],plane)
    assert.equal(headers['x-molweave-preview'],pair.preview_id)
    const output=path.join(work,type+'-li-pair-'+oxygen+'.zip')
    await file.saveAs(output)
    checkZip(python,env,output,{A,B,pair,oxygen,plane})
    assert.ok(await el(save).isDisabled())
    assert.ok(!await el('#lp-export-consent').isChecked())
  }
  const narrow=async()=>{
    await resize(320)
    await page.emulateMedia({colorScheme:'dark'})
    await page.waitForFunction(()=>document.querySelector('.mast-actions').getBoundingClientRect().right<=innerWidth+1&&
      document.documentElement.scrollWidth<=document.documentElement.clientWidth+1,undefined,{polling:100})
  }
  const wide=async()=>{
    await resize(1380)
    await page.emulateMedia({colorScheme:'light'})
  }
  const start=writes.length
  await page.fill('#direction',draft)
  await click('#find-tools')
  await page.fill('#finder-search','单锂构型对照')
  await click('#finder-results [data-tool="li-receive"]')
  await seen(entry+':focus')
  await key(entry)
  const A=await first()
  assert.ok(await el('#lp-consent').isDisabled())
  await pick('#lp',Buffer.alloc(0))
  assert.match(await text('#lp-alert'),/非空/)
  await pick('#lp',b)
  await space('#lp-consent')
  await page.fill('#lp-expected','abc')
  assert.ok(await el('#lp-consent').isDisabled())
  assert.ok(!await el('#lp-consent').isChecked())
  await el('#lp-zip').dispatchEvent('cancel')
  assert.equal(await el('#lp-expected').inputValue(),'')
  assert.ok(await el('#lp-consent').isDisabled())
  await second(get('inputs'),'',422)
  assert.match(await text('#lp-alert'),/输入包/)
  await second(b,'0'.repeat(64),409)
  await second(get('bad'),'',422)
  await second(get('mismatch'))
  assert.match(await text('#lp-alert'),/顺序不同/)
  assert.ok(await el('#lp-mapping').isDisabled())
  await key('#lp-clear')
  const B=await second()
  await shot('lp-before')
  await key('#lp-inspect summary')
  assert.ok((await text('#lp-inspect')).includes(B.sha256))
  assert.ok((await text('#lp-inspect')).includes(A.sha256))
  assert.match(await text('#lp-inspect'),/Li.+-1\.95.+-2\.35/)
  await key('#lp-inspect summary')
  const pair=await compare(A,B)
  assert.equal(pair.geometry_status,'different')
  assert.ok(pair.svp.cp_kj_mol>0&&pair.tzvp.cp_kj_mol>0&&pair.contrast.cp_kj_mol<0)
  assert.match(await text('#lp-measure'),/Li2–O1 · B−A = \+0\.4 Å/)
  assert.match(await text('#lp-contrast'),/^-/)
  await shot('lp-forward')
  await space('#lp-full')
  await el('#lp-unit').selectOption('eh')
  for(const m of ['cp','raw','bsse']) {
    await click('[name=lp-metric][value='+m+']')
    const rows=await page.locator('#lp-energy tbody tr').evaluateAll(rs=>rs.map(r=>Array.from(r.cells).slice(1).map(e=>Number(e.textContent))))
    assert.deepEqual(rows,[[...A.result.levels,pair.a_delta],[...B.result.levels,pair.b_delta],[pair.svp,pair.tzvp,pair.contrast]]
      .map(row=>row.map(v=>v[m+'_eh'])))
  }
  await space('#lp-export-consent')
  await key('input[name=lp-plane]:checked','ArrowRight')
  assert.equal(await el('[name=lp-plane]:checked').inputValue(),'xz')
  assert.ok(await el(save).isDisabled())
  await download(A,B,pair,1,'xz')
  await space('#lp-export-consent')
  await key('#lp-swap')
  await absent()
  const reverse=await compare(B,A)
  for(const k of ['svp','tzvp','contrast']) for(const metric of Object.keys(pair[k]))
    assert.equal(reverse[k][metric],-pair[k][metric]||0)
  assert.deepEqual(reverse.a_delta,pair.b_delta)
  assert.deepEqual(reverse.b_delta,pair.a_delta)
  assert.match(await text('#lp-measure'),/−A = -0\.4 Å/)
  assert.match(await text('#lp-contrast'),/^\+/)
  await narrow()
  await shot('lp-reverse-mobile')
  await space('#lp-full')
  await el('#lp-energy').evaluate(e=>e.scrollIntoView({block:'center'}))
  await shot('lp-full-mobile')
  await key('#lp-geometry-summary')
  await shot('lp-map-mobile')
  await key('#lp-back')
  await seen('#lr-add:focus')
  await key('#lr .lr-provenance > summary')
  assert.equal(await text('#lr-sha'),B.sha256)
  assert.ok(await el('#lr-download').isDisabled())
  await absent()
  await key('#lr-clear')
  await wide()
  console.log('PASS',type,'recorded water vs synthetic shifted test, two independent checks, bad digest/record/order, CP/raw/BSSE, signed swaps, archive replay, narrow keyboard')


  const sameA=await first(),sameB=await second(a,sha(a))
  assert.notEqual(sameA.preview_id,sameB.preview_id)
  const duplicate=await compare(sameA,sameB)
  assert.equal(duplicate.geometry_status,'same_file')
  assert.match(await text('#lp-verdict'),/重复/)
  assert.equal(duplicate.contrast.cp_eh,0)
  await key('#lp-clear')
  await absent()
  const sameCoords=await second(get('other'))
  const same=await compare(sameA,sameCoords)
  assert.equal(same.geometry_status,'same_coordinates')
  assert.match(await text('#lp-verdict'),/坐标相同/)
  // Local service revocation, not a fulfilled error response.
  const discard=await page.request.post(base+endpoint+'discard',{headers:{
    'X-MolWeave-Token':boot.token,Origin:base},data:{preview_id:sameCoords.preview_id}})
  assert.equal(discard.status(),200)
  await space('#lp-export-consent')
  await post(save,endpoint+'pair-download',409)
  await seen('#lr-error:not(:empty)')
  await absent()
  assert.ok(await el('#lr-consent').isDisabled())
  assert.equal(downloads.length,1)

  await first()
  await second()
  // A valid-looking pair for other originals must not be displayed.
  await page.route(base+endpoint+'pair',r=>r.fulfill({json:duplicate}),{times:1})
  await space('#lp-mapping')
  await key('#lp-compare')
  await seen('#lr-error:not(:empty)')
  assert.match(await text('#lr-error'),/不符/)
  await absent()
  console.log('PASS',type,'same original, identical coordinates, actual revocation 409, simulated mismatched response')

  // Hold real same-origin responses until after cancellation or slot change.
  // Ignore AbortSignal in this test to force the late delivery paths.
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
  const left=await first()
  await pick('#lp',b)
  let right
  for(const action of ['check','pair','pair-download']) {
    const url=endpoint+action
    if(action==='pair') right=await second()
    if(action==='pair-download') await compare(left,right)
    const [consent,submit,interrupt]={
      check:['#lp-consent','#lp-run','#lp-cancel'],
      pair:['#lp-mapping','#lp-compare','#lp-cancel'],
      'pair-download':['#lp-export-consent',save,'#lp-swap']
    }[action]
    await space(consent)
    await page.evaluate(url=>{window.delayNext=url},url)
    const sent=page.waitForResponse(base+url)
    await key(submit)
    try {
      assert.equal((await sent).status(),200)
      await page.waitForFunction(()=>!!window.releaseResponse)
      await seen('#lp-cancel')
      await key(interrupt)
    } finally {await page.evaluate(()=>window.releaseResponse?.())}
    await page.waitForLoadState('networkidle')
    await absent()
    assert.equal(downloads.length,1)
    assert.ok(!await el('#lp-mapping').isChecked())
    assert.ok(!await el('#lp-consent').isChecked())
  }
  await key('#lp-reset')
  await seen('#lr-zip')
  assert.ok((await text('#lr-source')).includes('2 MiB'))
  console.log('PASS',type,'late B, late pair after cancellation, late archive after swap; no stale result or download')

  assert.equal(!!env.MW_WEB_LI_PAIR_AQUA,!!env.MW_WEB_LI_PAIR_GLYME,'Supply both optional local QA fixtures')
  const tinyA=await first(b),tinyB=await second(get('tiny'))
  const tiny=await compare(tinyA,tinyB)
  assert.ok(tiny.contrast.cp_kj_mol>0&&tiny.contrast.cp_kj_mol<1e-7)
  assert.match(await text('#lp-contrast'),/^\+.+e-\d+ kJ\/mol$/)
  await space('#lp-full')
  assert.equal(parseFloat(await text('#lp-contrast')),tiny.contrast.cp_kj_mol)
  await key('#lp-reset')
  console.log('PASS',type,'synthetic sub-micro contrast remained signed and nonzero')
  const original=!!env.MW_WEB_LI_PAIR_GLYME
  {
    // The default multi-oxygen case tests only interactions on the built-in
    // teaching geometry with synthetic records, never a 24-atom calculation.
    const aqua=original?fs.readFileSync(env.MW_WEB_LI_PAIR_AQUA):a
    const glyme=original?fs.readFileSync(env.MW_WEB_LI_PAIR_GLYME):get('multi')
    const qa=await first(aqua),qb=await second(aqua,sha(aqua))
    assert.equal(qa.package_version,original?'0.84.0':boot.version)
    assert.equal((await compare(qa,qb)).geometry_status,'same_file')
    await key('#lp-clear')
    const large=await second(glyme,sha(glyme))
    assert.equal(large.atoms.length,24)
    assert.equal(large.package_version,original?'0.84.0':boot.version)
    assert.match(await text('#lp-alert'),/原子数不同/)
    assert.ok(await el('#lp-mapping').isDisabled())
    await key('#lp-swap')
    await key('#lp-clear')
    const other=await second(glyme)
    const multiple=await compare(large,other)
    assert.equal(multiple.geometry_status,'same_file')
    assert.deepEqual(multiple.distances.map(d=>d.oxygen),[2,5,8])
    await space('#lp-export-consent')
    await key('[name=lp-oxygen]:checked','ArrowRight')
    assert.match(await text('#lp-measure'),/Li24–O5/)
    assert.ok(await el(save).isDisabled())
    for(const [side,id] of [['b',2],['a',8]]) {
      await click(`#lp-map-${side} [data-lr-o="${id}"] circle:last-child`)
      assert.equal(await el('[name=lp-oxygen]:checked').inputValue(),String(id))
      for(const map of ['#lp-map-a','#lp-map-b']) {
        assert.match(await el(map).getAttribute('aria-label'),new RegExp('Li24 与 O'+id))
        assert.ok(await el(map).evaluate(svg=>{
          const [l,r]=Array.from(svg.querySelectorAll('g text'),n=>n.getBBox()).sort((a,b)=>a.x-b.x)
          return l.x>=0&&l.x+l.width<60&&r.x>360&&r.x+r.width<=420
        }))
      }
    }
    await shot('lp-glyme')
    await download(large,other,multiple,8,'xy')
    await narrow()
    await el('#lp-drawing').evaluate(e=>e.scrollIntoView({block:'center'}))
    await shot('lp-glyme-mobile')
    await key('#lp-reset')
    await wide()
    console.log('PASS',type,original?'original 0.84 teaching files checked separately':'synthetic 24-atom test',
      'incompatible ligands blocked, repeated 24-atom file, pointer and keyboard O2/O5/O8, ZIP verified')
  }
  const closingA=await first(),closingB=await second()
  await compare(closingA,closingB)
  await space('#lp-export-consent')
  await page.keyboard.press('Escape')
  await seen(entry+':focus')
  await key(entry)
  await absent()
  assert.equal(await el('#lr-expected').inputValue(),'')
  assert.ok(await el('#lr-consent').isDisabled())
  const finalA=await first(),finalB=await second(b,sha(b))
  await compare(finalA,finalB)
  const n=count(),nDownloads=downloads.length
  await space('#lp-export-consent')
  await page.evaluate(()=>{const now=Date.now;Date.now=()=>now()+601000})
  await key(save)
  await seen('#lr-error:not(:empty)')
  assert.match(await text('#lr-error'),/过期/)
  assert.equal(count(),n)
  await absent()
  await page.keyboard.press('Escape')
  await seen(entry+':focus')
  assert.equal(await page.inputValue('#direction'),draft)
  assert.equal(downloads.length,nDownloads)
  assert.ok(writes.slice(start).every(w=>w.path===endpoint+'discard'?Object.keys(w.body).join()==='preview_id':
    ['check','pair','pair-download'].some(s=>w.path===endpoint+s)&&w.body.binary))
  await page.reload()
  await revealFileTool(page,entry)
  await seen(entry)
  await key(entry)
  await absent()
  assert.ok(await el('#lr-consent').isDisabled())
  console.log('PASS',type,'simulated local deadline, preserving draft and trigger focus, no ghost download, no saved pair on reload')
}
