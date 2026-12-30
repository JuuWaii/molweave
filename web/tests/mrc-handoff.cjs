// Loopback service, no project or engines required. All fields in this test
// are synthetic. Read the downloaded bytes independently of the converter.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const hash=data=>createHash('sha256').update(data).digest('hex')
const note='PRIVATE_MRC_NOTE',filename='private-mrc-test'
const cube=(values,atoms=['8 8 -1 1 -3','1 1 -1 2 -3','1 1 -2 2 -3'])=>[
  note+' <img src=x>','OUTER LOOP: X, MIDDLE LOOP: Y, INNER LOOP: Z',
  atoms.length+' -2 1 -3','4 0.5 0 0','3 0 0.75 0','2 0 0 0.25',
  ...atoms,...Array.from({length:4},(_,i)=>values.slice(i*6,i*6+6).join(' ')),''
].join('\n')
const values=Array.from({length:24},(_,i)=>(i-11)/128)
const checkZIP=`import json, sys, hashlib, struct, zipfile
req=json.load(sys.stdin)
v=req['view']
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert set(v["files"]+["SHA256SUMS","LICENSE","NOTICE"]) <= set(z.namelist())
    for name in z.namelist():
        for tag in req["secret"]:
            assert tag.encode() not in name.encode()+z.read(name),name
    for line in z.read("SHA256SUMS").decode().splitlines():
        h,f=line.split(None,1)
        assert hashlib.sha256(z.read(f.lstrip('*'))).hexdigest()==h
    grid=json.loads(z.read("grid.json"))
    m=z.read("field.mrc")
    assert grid["source_sha256"]==v["source_sha256"]
    assert hashlib.sha256(m).hexdigest()==grid["mrc_sha256"]==v["mrc_sha256"]
    nx,ny,nz=v["shape"]
    assert struct.unpack_from("<4i",m,0)==(nx,ny,nz,2)
    assert struct.unpack_from("<3i",m,16)==(0,0,0)
    assert struct.unpack_from("<3i",m,28)==(nx,ny,nz)
    assert struct.unpack_from("<3i",m,64)==(1,2,3)
    assert struct.unpack_from("<i",m,88)==(1,)
    assert m[196:208]==struct.pack("<3f",*v["origin_angstrom"])
    assert m[40:52]==struct.pack("<3f",*(n*s for n,s in zip(v["shape"],v["step_angstrom"])))
    assert m[208:212]==b'MAP ' and len(m)==1024+4*nx*ny*nz
    commands=z.read("pymol.txt").decode('ascii').splitlines()
    assert commands[0]=="set normalize_ccp4_maps, 0"
    assert commands[1].startswith("load field.mrc")
    assert any("unbond" in c and "Li" in c for c in commands)==v["has_lithium"]
    assert int(z.read("structure.xyz").splitlines()[0])==v["atom_count"]
    lines=z.read("field.cube").splitlines()
    source=[float(x) for line in lines[6+v["atom_count"]:] for x in line.split()]
    if req.get("expected"):
        assert source==req["expected"]
    for z in range(nz):
        for y in range(ny):
            for x in range(nx):
                pos=1024+4*((z*ny+y)*nx+x)
                assert m[pos:pos+4]==struct.pack("<f",source[(x*ny+y)*nz+z])
`
const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,shot,resize,post,plan,writes,act,base,boot,type,python,env,work})=>{
  const preview='/api/mrc/preview',download='/api/mrc/download',entry=act('mrcOpen')
  const press=(s,key='Enter')=>el(s).press(key)
  const focused=s=>el(s).evaluate(n=>n===document.activeElement)
  const seen=s=>page.waitForSelector(s)
  const read=s=>el(s).innerText()
  const latest=key=>writes.filter(x=>x.path===key).at(-1)?.body
  const binary=Buffer.from('\uFEFF'+cube(values).replaceAll('\n','\r\n'))
  const file=(buffer=binary,ext='.CUB')=>({name:filename+ext,mimeType:'application/octet-stream',buffer})
  const choose=async(source=file(),button='#mrc-choose')=>{
    const n=writes.length
    const [picker]=await Promise.all([page.waitForEvent('filechooser'),press(button)])
    assert.ok(!picker.isMultiple())
    await picker.setFiles(source)
    assert.equal(writes.length,n)
    if(button==='#mrc-choose') {
      await empty()
      assert.ok(await el('#mrc-local').isDisabled())
      assert.equal(await page.inputValue('#mrc-quantity'),'')
      assert.ok(!(await read('#mrc-root')).includes(filename))
    }
  }
  const empty=async()=>{
    assert.equal(await page.locator('#mrc-save,#mrc-hash,#mrc-title').count(),0)
    assert.ok(await el('#mrc-preview').isDisabled())
    assert.ok(!await el('#mrc-local').isChecked())
  }
  const open=async()=>{
    await revealFileTool(page,entry)
    await press(entry)
    await seen('#mrc-choose')
    assert.ok(await focused('#mrc-choose'))
    await empty()
  }
  const close=async(button=entry)=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.equal(await page.locator('#mrc-root').count(),0)
    assert.ok(await focused(button))
  }
  const agree=async()=>{
    assert.ok(!await el('#mrc-local').isChecked())
    await press('#mrc-local','Space')
    assert.ok(await el('#mrc-preview').isEnabled())
  }
  const review=async(code=200)=>{
    await agree()
    const data=await post('#mrc-preview',preview,code)
    if(code!==200) {
      await seen('#mrc-error:not(:empty)')
      await empty()
      return data
    }
    await seen('#mrc-title')
    assert.ok(await focused('#mrc-title'))
    assert.ok(await el('#mrc-save').isDisabled())
    assert.ok(!await el('#mrc-confirm').isChecked())
    assert.equal(await el('#mrc-hash').textContent(),data.source_sha256)
    assert.doesNotMatch(await read('#mrc-root'),/PRIVATE_MRC_NOTE|private-mrc-test/)
    return data
  }
  const save=async(view,expected)=>{
    await press('#mrc-confirm','Space')
    const [d]=await Promise.all([page.waitForEvent('download'),press('#mrc-save')])
    assert.equal(d.suggestedFilename(),'MolWeave-PyMOL-MRC.zip')
    const archive=path.join(work,type+'-mrc-'+view.source+'.zip')
    await d.saveAs(archive)
    assert.deepEqual(latest(download),{...latest(preview),preview_id:view.preview_id,
      source_sha256:view.source_sha256,confirm_coordinates:true})
    assert.ok(await el('#mrc-save').isDisabled())
    assert.ok(await el('#mrc-confirm').isDisabled())
    execFileSync(python,['-B','-c',checkZIP,archive],{env,input:JSON.stringify({
      view,expected,secret:[note,filename,boot.token,view.preview_id,'PRIVATE_DRAFT_MRC']
    })})
  }

  await page.fill('#direction','PRIVATE_DRAFT_MRC')
  await el('.scene canvas').focus() // Keep typing shortcuts with the draft field until focus leaves it.
  await page.keyboard.press('Control+k')
  await page.fill('#finder-search','CUBE 转 MRC')
  await click('#finder-results [data-tool="mrc-handoff"]')
  await seen('#finder-tip')
  assert.ok(await focused(entry))
  await open()
  await press('#mrc-example')
  assert.equal(writes.length,0)
  const demo=await review()
  assert.deepEqual(latest(preview),{example:'signed',confirm_local:true})
  assert.equal(demo.source,'example')
  assert.equal(new Set(demo.shape).size,3)
  assert.match(await read('#mrc-result'),/虚构教学/)
  assert.match(await read('#mrc-result'),/移除 Li/)
  assert.match(await read('#mrc-levels'),/\+0.001.*-0.001/)
  await shot('mrc-summary')
  // Simulate clipboard refusal without touching the system clipboard.
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,
    value:{writeText:async()=>{throw Error('denied')}}}))
  await press('#mrc-copy')
  await seen('#mrc-copied:not(:empty)')
  assert.equal(await page.evaluate(()=>getSelection().toString()),'set normalize_ccp4_maps, 0')
  await save(demo)
  const replay=await fetch(base+download,{method:'POST',headers:{'Content-Type':'application/json',
    'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(latest(download))})
  assert.equal(replay.status,409)
  await press('#mrc-back')
  await empty()
  assert.ok(await focused('#mrc-choose'))
  await choose(file(Buffer.from('x'),'.txt'))
  assert.match(await read('#mrc-error'),/\.cube/)
  await choose()
  await page.selectOption('#mrc-quantity','difference')
  await agree()
  await page.selectOption('#mrc-quantity','density')
  await empty()
  assert.match((await review(422)).error,/负/)
  await page.selectOption('#mrc-quantity','orbital')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await shot('mrc-picker')
  const field=await review()
  assert.equal(field.source,'file')
  assert.equal(field.source_sha256,hash(binary))
  assert.deepEqual(latest(preview),{quantity:'orbital',content_base64:binary.toString('base64'),confirm_local:true})
  assert.deepEqual(field.shape,[4,3,2])
  assert.deepEqual(field.maximum.index,[4,3,2])
  assert.match(await read('#mrc-title'),/轨道振幅/)
  assert.match(await read('#mrc-result'),/相位/)
  assert.ok(await page.locator('.mrc-panels td:last-child').evaluateAll(cells=>
    cells.length===3&&cells.every(td=>{
      const range=document.createRange()
      range.selectNodeContents(td)
      return range.getClientRects().length===1&&td.scrollWidth<=td.clientWidth+1
    })))
  await shot('mrc-dark')
  await press('#mrc-precision summary')
  await el('#mrc-hash').scrollIntoViewIfNeeded()
  await shot('mrc-precision')
  await save(field,values)
  await close()
  assert.equal(await page.inputValue('#direction'),'PRIVATE_DRAFT_MRC')
  await page.emulateMedia({colorScheme:'light'})
  await resize(1380)
  console.log('PASS empty workspace, finder, draft, explicit quantity and consent, 320px dark, two real ZIPs, axis order and replay')


  await open()
  await choose(file(Buffer.from(cube(values).replace('4 0.5 0 0','4 0.5 0.1 0'))))
  await page.selectOption('#mrc-quantity','orbital')
  await review(422)
  await choose()
  await page.selectOption('#mrc-quantity','orbital')
  await page.route(base+preview,r=>r.fulfill({json:{...field,source_sha256:'0'.repeat(64)}}),{times:1})
  await agree()
  await press('#mrc-preview')
  await seen('#mrc-error:not(:empty)')
  assert.match(await read('#mrc-error'),/摘要/)
  await empty()
  // Simulate expiry without waiting ten minutes; the next independent
  // download must receive no prior authorization.
  await review()
  await press('#mrc-confirm','Space')
  await page.evaluate(()=>{
    const original=Date.now
    window.restoreTime=()=>{Date.now=original}
    Date.now=()=>original()+3601000
  })
  const previous=writes.length
  await press('#mrc-save')
  await page.evaluate(()=>window.restoreTime())
  await empty()
  assert.match(await read('#mrc-error'),/失效/)
  assert.equal(writes.length,previous)
  // The File object can become unreadable or change after preview.
  await review()
  await page.evaluate(()=>{
    const original=File.prototype.arrayBuffer
    File.prototype.arrayBuffer=async function(){
      File.prototype.arrayBuffer=original
      const data=await original.call(this)
      new Uint8Array(data)[10]^=1
      return data
    }
  })
  await press('#mrc-confirm','Space')
  const checked=writes.length
  await press('#mrc-save')
  await seen('#mrc-error:not(:empty)')
  assert.match(await read('#mrc-error'),/文件已变化/)
  assert.equal(writes.length,checked)
  await empty()
  assert.ok(await el('#mrc-local').isDisabled())
  // Simulate an uncancellable transport, even after the user closes the tool.
  await page.evaluate(()=>{
    const original=window.fetch
    window.fetch=(request,init)=>original(request,new URL(request,location.href).pathname.startsWith('/api/mrc/')?
      {...init,signal:undefined}:init)
  })
  for(const action of ['cancel','replace','close']) {
    let release
    const gate=new Promise(ready=>{release=ready})
    await page.route(base+preview,async route=>{
      await gate
      await route.fulfill({json:field})
    },{times:1})
    await choose()
    await page.selectOption('#mrc-quantity','orbital')
    await agree()
    await Promise.all([page.waitForRequest(base+preview),press('#mrc-preview')])
    await seen('#mrc-cancel')
    try {
      if(action==='cancel') await press('#mrc-cancel')
      if(action==='replace') await press('#mrc-example')
      if(action==='close') {
        await close()
        await open()
      }
    } finally {
      const late=page.waitForResponse(base+preview)
      release()
      await (await late).finished()
    }
    await page.waitForLoadState('networkidle')
    await empty()
    if(action==='replace') assert.match(await read('#mrc-source'),/教学/)
  }
  await press('#mrc-example')
  await review()
  const names=[]
  page.on('download',d=>names.push(d.suggestedFilename()))
  await page.route(base+download,r=>r.fulfill({status:409,json:{error:'预览已失效（测试）'}}),{times:1})
  await press('#mrc-confirm','Space')
  await post('#mrc-save',download,409)
  await seen('#mrc-error:not(:empty)')
  await empty()
  // Even a valid ZIP must not be offered after the user returns to the picker.
  await review()
  let releaseZip
  const delayed=new Promise(ready=>{releaseZip=ready})
  await page.route(base+download,async route=>{
    await delayed
    await route.fulfill({path:path.join(work,type+'-mrc-example.zip'),contentType:'application/zip',
      headers:{'Content-Disposition':'attachment; filename="MolWeave-PyMOL-MRC.zip"'}})
  },{times:1})
  await press('#mrc-confirm','Space')
  await Promise.all([page.waitForRequest(base+download),press('#mrc-save')])
  try {await press('#mrc-back')}
  finally {
    const late=page.waitForResponse(base+download)
    releaseZip()
    await (await late).finished()
  }
  await page.waitForLoadState('networkidle')
  await empty()
  assert.deepEqual(names,[])
  assert.ok(writes.every(w=>w.path===preview||w.path===download))
  await close()
  await page.reload()
  await wait()
  await open()
  await close()
  console.log('PASS skewed grid, mismatched reply, local expiry, superseded, cancelled and closed requests, stale download and reload')

  // Test the original Cube slice import separately, then transfer by file ID
  // with no copy of the bytes. The handoff itself must leave the project intact.
  const p=await plan('水二聚体','hf-sto3g')
  const atoms=p.structures[0].atoms.map(({element,x,y,z})=>{
    const n=element==='O'?8:1
    return [n,n,...[x,y,z].map(c=>c/0.529177210903)].join(' ')
  })
  const density=values.map(Math.abs)
  const projectCube=Buffer.from(cube(density,atoms))
  await go(2)
  await click(act('fileTab')+'[data-i="1"]')
  await open()
  await close()
  await page.selectOption('#quantity','density')
  await choose(file(projectCube,'.cube'),act('importCube'))
  const registered=await post(act('confirm'),'/cube')
  const f=registered.files.find(x=>x.kind==='cube')
  assert.equal(f.sha256,hash(projectCube))
  const shortcut='[data-mrc-file="'+f.id+'"]'
  const current=async()=>(await fetch(base+'/api/projects/'+p.id)).json()
  const before=await current(),offset=writes.length
  await press(shortcut)
  await seen('#mrc-local')
  assert.ok(await focused('#mrc-local'))
  assert.equal(await page.inputValue('#mrc-project'),f.id)
  assert.match(await read('#mrc-source'),/导入.*总电子密度/)
  const record=await review()
  assert.equal(record.source,'imported')
  assert.equal(record.quantity,'density')
  assert.deepEqual(latest(preview),{project_id:p.id,plan_id:p.selected_plan_id,
    updated_at:registered.updated_at,file_id:f.id,file_sha256:f.sha256,confirm_local:true})
  await shot('mrc-registered')
  await save(record,density)
  await close(shortcut)
  assert.deepEqual(writes.slice(offset).map(x=>x.path),[preview,download])
  assert.deepEqual(await current(),before)
  console.log('PASS registered external Cube handoff from existing result by ID, immutable project and density ZIP')
}
