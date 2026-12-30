// Read-only, no engine. Repackage the repository's path-free four-atom SCF
// records in an isolated directory, or also exercise an authorized 0.84 original.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const sha=bytes=>require('node:crypto').createHash('sha256').update(bytes).digest('hex')

function verifyDownload(python,env,output,data,plane) {
  const {result,sha256,compared,distances,hashes}=data
  execFileSync(python,['-IB','-c',`import csv, io, json, sys, zipfile
import xml.etree.ElementTree as ET
from hashlib import sha256
expected=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    sums=z.read('SHA256SUMS').decode().splitlines()
    assert len(sums)==len(z.namelist())-1
    for row in sums:
        digest,name=row.split('  ',1)
        assert sha256(z.read(name)).hexdigest()==digest
    review=json.loads(z.read('review.json'))
    for key in ['result','sha256','compared','distances','hashes']:
        assert review[key]==expected[key],key
    assert review['coordinate_export_confirmed'] is True
    assert review['selection']['projection']==expected['plane']
    assert 'preview_id' not in review and 'project_id' not in review['result']
    assert sha256(z.read('geometry.xyz')).hexdigest()==expected['result']['geometry_sha256']
    rows=lambda f:list(csv.DictReader(io.StringIO(z.read(f).decode('utf-8-sig'))))
    assert len(rows('points.csv'))==10 and len(rows('comparison.csv'))>1
    pair,=rows('distances.csv')
    assert [pair[k] for k in ('lithium','oxygen','li_vmd_index','o_vmd_index')]==['2','1','1','0']
    assert float(pair['distance_angstrom'])==1.95
    tcl=z.read('view.tcl')
    assert b'autobonds off' in tcl and b'measure bond {1 0}' in tcl
    image=ET.fromstring(z.read('projection.svg'))
    text=''.join(image.itertext())
    assert all(s in text for s in ('Li2','O1','1.95',expected['plane'].upper()))
    assert all(b'private-sample' not in z.read(name) for name in z.namelist())
`,output],{env,input:JSON.stringify({result,sha256,compared,distances,hashes,plane})})
}

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,shot,resize,post,writes,act,base,boot,type,env,work,python})=>{
  const dir=path.join(work,type+'-packets')
  execFileSync(python,['-IB','tests/compute/li_basis_packet.py',dir],{env,stdio:'inherit'})
  const get=name=>fs.readFileSync(path.join(dir,name+'.zip'))
  const first=env.MW_WEB_LI_RECEIVE_ZIP?fs.readFileSync(env.MW_WEB_LI_RECEIVE_ZIP):get('water')
  const second=get('other')
  const endpoint='/api/li-basis/',entry=act('liReceive'),run='#lr-run',exportBtn='#lr-download'
  const key=(s,k='Enter')=>el(s).press(k)
  const seen=s=>page.waitForSelector(s)
  const narrow=async()=>{
    await resize(320)
    await page.emulateMedia({colorScheme:'dark'})
    await page.waitForFunction(()=>document.querySelector('.mast-actions').getBoundingClientRect().right<=innerWidth+1&&
      document.documentElement.scrollWidth<=document.documentElement.clientWidth+1,undefined,{polling:100})
  }
  const text=s=>el(s).innerText()
  const counts=()=>writes.filter(w=>w.path.startsWith(endpoint)&&w.body?.binary).length
  const absent=async()=>{
    assert.equal(await page.locator('#lr-verdict,#lr-sha,#lr-map,#lr-download,#lb-scf').count(),0)
    assert.equal(await text('#lr-result'),'')
  }
  const choose=async (buffer,name='private-sample.ZIP')=>{
    const n=counts()
    const [picker]=await Promise.all([page.waitForEvent('filechooser'),key('#lr-zip')])
    assert.ok(!picker.isMultiple())
    await picker.setFiles({name,mimeType:'application/zip',buffer})
    await absent()
    assert.ok(await el(run).isDisabled())
    assert.ok(!await el('#lr-consent').isChecked())
    assert.ok(!(await text('#lr')).includes('private-sample'))
    assert.equal(counts(),n)
  }
  const submit=async(code=200)=>{
    await key('#lr-consent','Space')
    assert.ok(await el(run).isEnabled())
    const data=await post(run,endpoint+'check',code)
    await seen('#lr-verdict,#lr-error:not(:empty)')
    if(code!==200) {
      await absent()
      assert.equal(await text('#lr-error'),data.error||data.detail)
      assert.ok(await el(run).isDisabled())
      return text('#lr-error')
    }
    assert.equal(await text('#lr-error'),'')
    assert.ok(await el('#lr-verdict:focus').count())
    assert.ok(await el(exportBtn).isDisabled())
    assert.equal(await el('#lr-sha').textContent(),data.sha256)
    return data
  }
  const download=async(data,plane,name)=>{
    await key('#lr-export-consent','Space')
    assert.ok(await el(exportBtn).isEnabled())
    const [file,response]=await Promise.all([page.waitForEvent('download'),
      page.waitForResponse(r=>r.url()===base+endpoint+'download'),key(exportBtn)])
    assert.equal(response.status(),200)
    const headers=response.request().headers()
    assert.equal(headers['x-molweave-check'],'confirm')
    assert.equal(headers['x-molweave-export'],'confirm')
    assert.equal(headers['x-molweave-oxygen'],'1')
    assert.equal(headers['x-molweave-view'],plane)
    assert.equal(headers['x-molweave-preview'],data.preview_id)
    assert.equal(headers['x-molweave-sha256'],data.compared?data.sha256:undefined)
    assert.equal(file.suggestedFilename(),'MolWeave-li-basis-review.zip')
    const output=path.join(work,type+'-'+name+'.zip')
    await file.saveAs(output)
    verifyDownload(python,env,output,data,plane)
    assert.ok(await el(exportBtn).isDisabled())
    assert.ok(!await el('#lr-export-consent').isChecked())
  }
  const draft='本地保留的未提交方向'
  const start=writes.length,downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  await page.fill('#direction',draft)
  await click('#find-tools')
  await page.fill('#finder-search','收到换基组结果')
  await click('#finder-results [data-tool="li-receive"]')
  await seen(entry+':focus')
  await key(entry)
  await seen('#lr-zip:focus')
  await choose(first)
  await page.fill('#lr-expected','abc')
  assert.ok(await el('#lr-consent').isDisabled())
  await page.fill('#lr-expected','0'.repeat(64))
  assert.match(await submit(409),/SHA-256/)
  await page.fill('#lr-expected',sha(first).toUpperCase())
  const receipt=await submit()
  const v=receipt.result
  assert.equal(receipt.compared,true)
  assert.equal(receipt.sha256,sha(first))
  assert.equal(receipt.package_version,env.MW_WEB_LI_RECEIVE_ZIP?'0.84.0':boot.version)
  assert.equal(receipt.checked_count,18)
  assert.match(await text('#lr-measure'),/Li2–O1.*1\.9500 Å/)
  assert.equal(await el('[name=lr-plane]:checked').inputValue(),'xy')
  await shot('lr-ready')
  await key('#lb-full','Space')
  for(const k of ['raw','bsse','cp']) {
    const values=await page.locator('#lb-table [data-metric='+k+'] td').allInnerTexts()
    assert.deepEqual(values.map(Number),[...v.levels,v.delta].map(l=>l[k+'_kj_mol']))
  }
  await shot('lr-full')
  await key('#lb-scf summary')
  const points=await page.locator('.lb-points tbody tr td:last-child').allTextContents()
  assert.deepEqual(points.map(Number),v.levels.flatMap(l=>l.points.map(p=>p.energy_eh)))
  assert.match(await text('#lb-scf'),/E\(AB\) − E\(A 借 B\) − E\(B 借 A\)/)
  await el('#lb-scf').scrollIntoViewIfNeeded()
  await shot('lr-scf')
  await key('#lb-scf summary')
  await key('#lr-coordinates summary')
  assert.match(await text('#lr-coordinates'),/Li2 · VMD index 1[\s\S]*O1 · VMD index 0/)
  await key('#lr-export-consent','Space')
  await key('[name=lr-plane]:checked','ArrowRight')
  assert.ok(await el(exportBtn).isDisabled())
  assert.ok(!await el('#lr-export-consent').isChecked())
  assert.match(await el('#lr-map').textContent(),/投影重叠/)
  await key('[name=lr-plane]:checked','ArrowRight')
  assert.match(await text('#lr-permit'),/Li2–O1.*YZ/)
  await download(receipt,'yz','lr-review')
  console.log('PASS',type,receipt.package_version,'four atoms, 10 SCF values, Li2/O1 1.95 Å, ΔCP kJ/mol',v.delta.cp_kj_mol,'reopened ZIP')
  await choose(second)
  assert.equal(await page.inputValue('#lr-expected'),'')
  const other=await submit()
  assert.notEqual(other.result.run_id,v.run_id)
  assert.equal(other.sha256,sha(second))
  assert.equal(other.compared,false)
  await narrow()
  await shot('lr-dark')
  await el('#lr-geometry').scrollIntoViewIfNeeded()
  await shot('lr-dark-pair')
  await download(other,'xy','lr-second')
  await click('#lr-edit')
  await seen('#lr-expected:focus')
  await absent()
  await choose(get('inputs'))
  assert.match(await submit(422),/输入包/)
  await choose(get('bad'))
  assert.match(await submit(422),/重算|不一致/)
  await shot('lr-bad')
  await choose(Buffer.alloc(2*1024**2+1))
  assert.match(await text('#lr-error'),/2 MiB/)
  await choose(first,'private-sample.xyz')
  assert.match(await text('#lr-error'),/ZIP/)
  await choose(first)
  await submit()
  await click('#lr-clear')
  await absent()
  assert.equal(await page.inputValue('#lr-expected'),'')
  await page.keyboard.press('Escape')
  await seen(entry+':focus')
  assert.equal(await page.inputValue('#direction'),draft)
  assert.ok(writes.slice(start).every(w=>w.path.startsWith(endpoint)))
  console.log('PASS',type,'receiver-only requests, retained draft, replacement, digest, wrong input, restored manifest with changed result, 320px dark mode')

  await resize(1080)
  await key(entry)
  await choose(first)
  const original=await submit()
  await key('#lr-export-consent','Space')
  // Withdraw this specific preview on the live service. A stale local
  // tab must drop the entire result on a real 409 before accepting a retry.
  const discard=await page.request.post(base+endpoint+'discard',{headers:{
    'X-MolWeave-Token':boot.token,Origin:base},data:{preview_id:original.preview_id}})
  assert.equal(discard.status(),200)
  await post(exportBtn,endpoint+'download',409)
  await seen('#lr-error:not(:empty)')
  await absent()
  assert.ok(!await el('#lr-consent').isChecked())
  await submit()
  await el('#lr-zip').dispatchEvent('cancel')
  await absent()
  assert.ok(await el('#lr-consent').isDisabled())
  await choose(first)
  // Inject foreign or delayed replies and suppress transport cancellation.
  // These are UI failure tests only, never a substitute for a successful ZIP.
  await page.route(base+endpoint+'check',r=>r.fulfill({json:other}),{times:1})
  await key('#lr-consent','Space')
  await key(run)
  await seen('#lr-error:not(:empty)')
  await absent()
  assert.match(await text('#lr-error'),/不符/)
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
  for(const action of ['cancel','switch','close']) {
    const saving=action==='switch',url=endpoint+(saving?'download':'check')
    await choose(first)
    if(saving) await submit()
    await key(saving?'#lr-export-consent':'#lr-consent','Space')
    await page.evaluate(url=>{window.delayNext=url},url)
    const sent=page.waitForResponse(base+url)
    await key(saving?exportBtn:run)
    try {
      assert.equal((await sent).status(),200)
      await page.waitForFunction(()=>!!window.releaseResponse)
      await seen('#lr-cancel')
      if(action==='switch') await choose(second)
      if(action==='cancel') await key('#lr-cancel')
      if(action==='close') {
        await page.keyboard.press('Escape')
        await seen(entry+':focus')
        await key(entry)
      }
    } finally {
      await page.evaluate(()=>window.releaseResponse?.())
    }
    await page.waitForLoadState('networkidle')
    await absent()
    assert.equal(downloads.length,2)
    assert.ok(await el(run).isDisabled())
    assert.ok(!await el('#lr-consent').isChecked())
  }
  await choose(second)
  await submit()
  await key('#lr-export-consent','Space')
  const before=counts()
  await page.evaluate(()=>{const now=Date.now;Date.now=()=>now()+601000})
  await key(exportBtn)
  await seen('#lr-error:not(:empty)')
  assert.match(await text('#lr-error'),/过期/)
  assert.equal(counts(),before)
  await absent()
  await page.reload()
  await revealFileTool(page,entry)
  await seen(entry)
  await key(entry)
  await absent()
  assert.ok(await el('#lr-consent').isDisabled())
  await page.keyboard.press('Escape')
  await seen(entry+':focus')
  assert.equal(downloads.length,2)
  assert.ok(writes.slice(start).every(w=>w.path===endpoint+'discard'?Object.keys(w.body).join()==='preview_id':
    [endpoint+'check',endpoint+'download'].includes(w.path)&&w.body.binary))
  console.log('PASS real 409 after revocation; simulated stale reply, late check/download after cancel/replace/close and preview timeout; reload cleared')

  // Exercise the measurement component independently of the receiver with
  // the bundled initial geometry only. No simulated SCFs or 24-atom packet.
  await narrow()
  const xyz=boot.examples.find(e=>e.name==='二甘醇二甲醚与锂离子').systems[0].text
  const atoms=xyz.trim().split(/\r?\n/).slice(2).map((line,i)=>{
    const [element,x,y,z]=line.trim().split(/\s+/)
    return {element,index:i+1,x:+x,y:+y,z:+z}
  })
  assert.equal(atoms.length,24)
  assert.equal(atoms[23].element,'Li')
  const distances=atoms.filter(a=>a.element==='O').map(a=>({oxygen:a.index,
    distance_angstrom:Math.hypot(...['x','y','z'].map(k=>a[k]-atoms[23][k]))}))
    .sort((a,b)=>a.distance_angstrom-b.distance_angstrom||a.oxygen-b.oxygen)
  await page.evaluate(async data=>{
    const {measureLi}=await import('/assets/li-receive.js')
    const d=document.createElement('dialog')
    d.className='lb-modal lr-modal'
    d.innerHTML='<header>组件测试 · 24 原子初猜 · 无能量计算</header><div class="modal-body"><section id="lr-geometry"></section><output></output></div>'
    document.body.append(d)
    measureLi(d.querySelector('section'),data,(id,plane)=>{d.querySelector('output').value=id+' '+plane})
    d.showModal()
  },{lithium:24,atoms,distances})
  assert.deepEqual(await page.locator('input[name=lr-oxygen]').evaluateAll(nodes=>nodes.map(n=>Number(n.value))),
    distances.map(d=>d.oxygen))
  await key('input[name=lr-oxygen]:checked','ArrowRight')
  assert.equal(await el('input[name=lr-oxygen]:checked').inputValue(),String(distances[1].oxygen))
  await click('[name=lr-plane][value=xy]')
  for(const id of [2,5,8]) {
    await click(`[data-lr-o="${id}"] circle:last-child`)
    assert.equal(await text('dialog[open] output'),id+' xy')
    assert.match(await text('#lr-measure'),new RegExp('Li24–O'+id+'\\s'))
    assert.equal(await el('input[name=lr-oxygen]:checked').inputValue(),String(id))
    const position=await el('#lr-map').evaluate(svg=>{
      const [a,b]=Array.from(svg.querySelectorAll('g text'),n=>n.getBBox()).sort((a,b)=>a.x-b.x)
      return a.x>=0&&a.x+a.width<60&&b.x>360&&b.x+b.width<=420
    })
    assert.ok(position)
  }
  await key('#lr-coordinates summary')
  assert.match(await text('#lr-coordinates'),/Li24 · VMD index 23[\s\S]*O8 · VMD index 7/)
  await shot('lr-geometry-only')
  console.log('PASS isolated geometry-only component, Li24 O2/O5/O8, keyboard and pointer, labels clear of projection')
}
