// No external engine. Both the teaching field and uploaded grids are synthetic.
// The service really creates the MRC, rechecks originals and issues the ZIP.
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const digest=x=>createHash('sha256').update(x).digest('hex')
const note='PRIVATE_VIEW_NOTE'
const makeCube=(f,{nx=4,ny=3,nz=5,atoms=['3 3 -2 1 -3','8 8 -1.25 1.5 0']}={})=>{
  const lines=[note,'<img src=x>',atoms.length+' -2 0.5 -3',nx+' 0.25 0 0',ny+' 0 0.5 0',nz+' 0 0 0.75',
    ...atoms]
  for(let x=0;x<nx;x++)for(let y=0;y<ny;y++)
    lines.push(Array.from({length:nz},(_,z)=>f(x,y,z)).join(' '))
  return Buffer.from(lines.join('\r\n')+'\r\n')
}
const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,shot,resize,post,plan,writes,act,base,boot,type,python,env,work})=>{
  const preview='/api/mrc/preview',view='/api/mrc/view',zip='/api/mrc/download',revoke='/api/mrc/revoke'
  const entry=act('mrcOpen'),vol='#mv-volume',slice='#mv-slice',show='#mrc-view'
  const press=(s,k='Enter')=>el(s).press(k)
  const seen=s=>page.waitForSelector(s)
  const text=s=>el(s).innerText()
  const focused=s=>el(s).evaluate(e=>document.activeElement===e)
  const last=p=>writes.filter(w=>w.path===p).at(-1)?.body
  const count=p=>writes.filter(w=>w.path===p).length
  const read=async()=>{
    assert.ok(!await el('#mrc-local').isChecked())
    await press('#mrc-local','Space')
    const before=count(view)
    const v=await post('#mrc-preview',preview)
    await seen('#mrc-view')
    assert.equal(count(view),before)
    assert.equal(await page.locator(vol).count(),0)
    return v
  }
  const ready=async()=>{
    await seen('#mv-png:enabled')
    assert.ok(await el(slice).isVisible())
  }
  const start=async()=>{
    await revealFileTool(page,entry)
    await press(entry)
    await seen('#mrc-choose')
    assert.equal(await page.locator('#mv-value').count(),0)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.ok(await focused(entry))
    assert.equal(await page.locator(vol).count(),0)
  }
  const inspect=async v=>{
    const r=await post(show,view)
    await ready()
    assert.deepEqual(last(view),{...last(preview),preview_id:v.preview_id,source_sha256:v.source_sha256,confirm_view:true})
    assert.equal(r.preview_id,v.preview_id)
    assert.equal(digest(Buffer.from(r.mrc_base64,'base64')),v.mrc_sha256)
    assert.equal(digest(r.xyz),v.xyz_sha256)
    assert.ok(await focused(vol))
    assert.ok(!await el('#mrc-overview').isVisible())
    assert.match(await text('#mv-render'),/个三角形/)
    return r
  }
  const choose=async(buffer,quantity='orbital')=>{
    const [picker]=await Promise.all([page.waitForEvent('filechooser'),press('#mrc-choose')])
    await picker.setFiles({name:'private-field.cub',mimeType:'text/plain',buffer})
    await page.selectOption('#mrc-quantity',quantity)
    return read()
  }
  const download=async(s,suffix)=>{
    const [d]=await Promise.all([page.waitForEvent('download'),press(s)])
    assert.ok(d.suggestedFilename().endsWith(suffix))
    const f=path.join(work,type+'-'+d.suggestedFilename())
    await d.saveAs(f)
    return f
  }
  const current=()=>Promise.all(['#mv-x','#mv-y','#mv-z'].map(async s=>Number(await page.inputValue(s))))
  const canvasKey=s=>el(s).evaluate(n=>n.toDataURL().slice(-12000))
  const draft='PRIVATE_VIEW_DRAFT'
  await page.fill('#direction',draft)
  await start()
  await press('#mrc-example')
  const v=await read()
  await press('#mrc-confirm','Space')
  const response=await inspect(v)
  assert.deepEqual(v.shape,[9,7,5])
  assert.match(await text('#mv-render'),/正值面.*负值面/)
  assert.match(await text('#mv-warning'),/边界/)
  assert.deepEqual(await current(),[5,4,3])
  await shot('mrc-view')
  const initial=await canvasKey(vol)
  await press(vol,'ArrowLeft')
  await ready()
  assert.notEqual(await canvasKey(vol),initial)
  await press(vol,'Home')
  await ready()
  assert.equal(await canvasKey(vol),initial)
  const bounds=await el(vol).boundingBox()
  await page.mouse.move(bounds.x+50,bounds.y+60)
  await page.mouse.down()
  await page.mouse.move(bounds.x+150,bounds.y+104,{steps:5})
  await page.mouse.up()
  await ready()
  assert.notEqual(await canvasKey(vol),initial)
  await press(slice,'ArrowRight')
  await press(slice,'PageUp')
  assert.deepEqual(await current(),[6,4,4])
  await page.selectOption('#mv-axis','0')
  assert.deepEqual(await current(),[6,4,4])
  assert.match(await text('#mv-layer-title'),/YZ.*第 6 层/)
  await press(slice,'Shift+ArrowUp')
  assert.deepEqual(await current(),[6,4,5])
  const countBefore=writes.length
  await press('#mv-min')
  assert.deepEqual(await current(),v.minimum.index)
  await press('#mv-max')
  assert.deepEqual(await current(),v.maximum.index)
  await press('#mv-neg','Space')
  await ready()
  assert.doesNotMatch(await text('#mv-render'),/负值面/)
  await page.fill('#mv-level','0')
  assert.ok(await el('#mv-png').isDisabled())
  await page.fill('#mv-level','0.0008')
  await ready()
  await press('#mv-full','Space')
  await ready()
  const png=fs.readFileSync(await download('#mv-png','.png'))
  assert.equal(png.toString('ascii',1,4),'PNG')
  assert.equal(png.readUInt32BE(16),2000)
  assert.equal(png.readUInt32BE(20),1320)
  assert.ok(png.length>20000)
  const rows=fs.readFileSync(await download('#mv-csv','X9.csv'),'utf8').trimEnd().split('\r\n')
  assert.equal(rows.length,36)
  assert.match(rows[0],/difference_e_per_bohr3/)
  for(const [i,line] of rows.slice(1).entries()) {
    const y=i%7,z=Math.floor(i/7),row=line.split(',')
    assert.deepEqual(row.slice(0,3).map(Number),[9,1+y,1+z])
    assert.deepEqual(row.slice(3,6).map(Number),[8,y,z].map((k,j)=>
      response.grid.stored_origin_angstrom[j]+k*response.grid.recovered_step_angstrom[j]))
    assert.equal(Number(row[6]),Math.fround((80+2*y+z-48)/10000))
    assert.deepEqual(row.slice(7,11),[v.mrc_sha256,v.source_sha256,'example',boot.version])
  }
  assert.equal(writes.length,countBefore)
  await press(show)
  assert.ok(!await el('#mrc-confirm').isChecked())
  assert.ok(await el('#mrc-save').isDisabled())
  await press(show)
  await ready()
  assert.equal(count(view),1)
  assert.deepEqual(await current(),v.maximum.index)
  await press(show)
  await press('#mrc-confirm','Space')
  const saved=await download('#mrc-save','.zip')
  assert.equal(last(zip).preview_id,v.preview_id)
  assert.equal(last(zip).confirm_coordinates,true)
  assert.ok(!Object.hasOwn(last(zip),'confirm_view'))
  execFileSync(python,['-B','-c',`import sys,hashlib,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    for i,name in enumerate(["field.mrc","structure.xyz"]):
        assert hashlib.sha256(z.read(name)).hexdigest()==sys.argv[i+2]
`,saved,v.mrc_sha256,v.xyz_sha256],{env})
  assert.equal(await page.locator(vol).count(),0)
  await close()
  assert.equal(await page.inputValue('#direction'),draft)
  console.log('PASS rotating synthetic field, keyboard and mouse, X slice all samples, PNG, independent ZIP with identical bytes')

  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await start()
  const f=(x,y,z)=>(x*15+5*y+z-28)/128
  const orbital=makeCube(f)
  const field=await choose(orbital)
  assert.deepEqual(field.shape,[4,3,5])
  assert.equal(field.source_sha256,digest(orbital))
  const payload=await inspect(field)
  assert.match(await text('.mv-footer'),/轨道振幅的相位/)
  assert.doesNotMatch(await text('#mrc-result'),/PRIVATE|img src/)
  await shot('mrc-view-dark')
  await page.fill('#mv-x','5')
  assert.ok(await el('#mv-png').isDisabled()&&await el('#mv-csv').isDisabled())
  await page.fill('#mv-x','1')
  await ready()
  await el(slice).scrollIntoViewIfNeeded()
  // In XY: the centre of the plot + 4 px in X is in cell (3,2).
  const r=await el(slice).boundingBox()
  await page.mouse.click(r.x+(r.width+12*(3.65-1.52))/2+4,r.y+(r.height+12*(.93-2.7))/2)
  assert.deepEqual(await current(),[3,2,3])
  assert.match(await text('#mv-value'),/\+0\.0703125 bohr/)
  await page.selectOption('#mv-axis','1')
  await press('#mv-layer','ArrowRight')
  await ready()
  assert.deepEqual(await current(),[3,3,3])
  await press('#mv-help summary')
  await press('#mv-min')
  assert.deepEqual(await current(),[1,1,1])
  assert.ok((await text('#mv-exact')).includes('场值 '+f(0,0,0)+' '))
  await page.fill('#mv-atom','2')
  await press('#mv-locate')
  assert.deepEqual(await current(),[4,3,5])
  assert.match(await text('#mv-near'),/O 2/)
  assert.match(await text('#mv-value'),/\+0\.2421875 bohr/)
  await el('#mv-csv').scrollIntoViewIfNeeded()
  await shot('mrc-view-point')
  const table=fs.readFileSync(await download('#mv-csv','Y3.csv'),'utf8')
  assert.doesNotMatch(table,/PRIVATE|private-field|img src/)
  for(const [i,row] of table.trimEnd().split('\r\n').slice(1).entries()){
    const [x,y,z,,,,value]=row.split(',').map(Number)
    assert.deepEqual([x,y,z,value],[i%4+1,3,1+Math.floor(i/4),f(i%4,2,Math.floor(i/4))])
  }
  const reset=async v=>{
    await Promise.all([page.waitForResponse(base+revoke),press('#mrc-back')])
    assert.deepEqual(last(revoke),{preview_id:v.preview_id})
    assert.equal(await page.locator(vol).count(),0)
    assert.ok(await el('#mrc-local').isDisabled())
  }
  await reset(field)
  await page.emulateMedia({colorScheme:'light'})
  await resize(1380)
  console.log('PASS asymmetric orbital, X-fast grid, Y slice CSV, atom navigation, invalid index, dark 320px pointer and reselect')

  const density=makeCube((x,y,z)=>(x*15+5*y+z)/512)
  const d=await choose(density,'density')
  await inspect(d)
  assert.equal(await page.locator('#mv-neg').count(),0)
  assert.match(await text('.mv-footer'),/总电子密度非负/)
  await page.fill('#mv-level','1')
  await ready()
  assert.match(await text('#mv-render'),/无交点/)
  await press('#mv-reset')
  await ready()
  assert.match(await text('#mv-render'),/个三角形/)
  const downloads=[]
  page.on('download',file=>downloads.push(file.suggestedFilename()))
  await page.evaluate(()=>{
    const original=Date.now
    window.restoreTime=()=>{Date.now=original}
    Date.now=()=>original()+3601000
  })
  await Promise.all([page.waitForResponse(base+revoke),press('#mv-png')])
  await page.evaluate(()=>window.restoreTime())
  await seen('#mrc-error:not(:empty)')
  assert.match(await text('#mrc-error'),/过期|失效/)
  assert.equal(await page.locator(vol).count(),0)
  assert.ok(!await el('#mrc-local').isChecked())

  const constant=await choose(makeCube(()=>0),'density')
  await post(show,view)
  await ready()
  assert.match(await text('#mv-level-problem'),/恒定/)
  assert.equal(await text('#mv-value'),'0 e/bohr³')
  assert.ok(await el('#mv-level').isDisabled())
  await reset(constant)
  const chaotic=await choose(makeCube((x,y,z)=>(x+y+z)%2,{nx:40,ny:40,nz:40}),'density')
  await post(show,view)
  await ready()
  assert.match(await text('#mv-warning'),/过于复杂/)
  await press(slice,'PageUp')
  assert.deepEqual(await current(),[20,20,21])
  assert.equal(await text('#mv-value'),'0 e/bohr³')
  await page.fill('#mv-level','2')
  await ready()
  assert.match(await text('#mv-render'),/无交点/)
  await reset(chaotic)
  console.log('PASS density, out-of-range threshold, reset, constant grid, mesh budget and expiry before PNG')

  for(const kind of ['xyz','mrc','grid','wrong-id','expired']) {
    const v=await choose(orbital)
    const damaged={...payload,preview_id:v.preview_id}
    if(kind==='grid')damaged.grid={...payload.grid,recovered_step_angstrom:[1,1,1]}
    if(kind==='wrong-id')damaged.preview_id=field.preview_id
    if(kind==='xyz')damaged.xyz=damaged.xyz.replace('Li','Be')
    if(kind==='mrc')damaged.mrc_base64=damaged.mrc_base64.slice(0,-8)+'AAAAAAAA'
    await page.route(base+view,r=>r.fulfill(kind==='expired'?
      {status:409,json:{error:'须重新预览（过期测试）'}}:{json:damaged}),{times:1})
    await press(show)
    await seen('#mrc-error:not(:empty)')
    assert.match(await text('#mrc-error'),kind==='expired'?/过期测试/:/不符/)
    assert.ok(!await el('#mrc-local').isChecked())
    assert.equal(await page.locator('#mv-png,#mrc-save').count(),0)
  }
  // A missing Worker must not hide values, show an old mesh, or weaken export consent.
  await page.evaluate(()=>{
    window.originalWorker=Worker
    window.Worker=class {constructor(){throw Error('simulated')}}
  })
  const retry=await read()
  await post(show,view)
  await ready()
  assert.match(await text('#mv-warning'),/不能绘制三维/)
  await press('#mv-max')
  assert.deepEqual(await current(),[4,3,5])
  await page.evaluate(()=>{window.Worker=window.originalWorker})
  await reset(retry)
  console.log('PASS MRC and XYZ substitution rejection, expired view, 2D fallback and fresh approval')

  // Simulate transport that still delivers a reply after cancellation/close.
  await page.evaluate(()=>{
    const original=window.fetch
    window.fetch=(request,init)=>original(request,new URL(request,location.href).pathname==='/api/mrc/view'?
      {...init,signal:undefined}:init)
  })
  for(const how of ['cancel','close']) {
    const v=await choose(orbital)
    let release
    const gate=new Promise(ready=>{release=ready})
    await page.route(base+view,async route=>{
      await gate
      await route.fulfill({json:{...payload,preview_id:v.preview_id}})
    },{times:1})
    await Promise.all([page.waitForRequest(base+view),press(show)])
    await seen('#mrc-cancel')
    try {
      if(how==='cancel')await press('#mrc-cancel')
      else {await close();await start()}
      await press('#mrc-example')
    } finally {
      const late=page.waitForResponse(base+view)
      release()
      await (await late).finished()
    }
    await page.waitForLoadState('networkidle')
    assert.match(await text('#mrc-source'),/教学/)
    assert.equal(await page.locator('#mv-png,#mrc-save').count(),0)
  }
  assert.deepEqual(downloads,[])
  await inspect(await read())
  // An encoder returning late must not download an image of an old layer.
  await page.evaluate(()=>{
    const orig=HTMLCanvasElement.prototype.toBlob
    HTMLCanvasElement.prototype.toBlob=function(done) {
      HTMLCanvasElement.prototype.toBlob=orig
      window.finishEncoding=()=>done(new Blob(['outdated']))
    }
  })
  await press('#mv-png')
  await press(slice,'PageUp')
  await page.evaluate(()=>window.finishEncoding())
  await ready()
  await close()
  assert.deepEqual(downloads,[])
  assert.equal(await page.inputValue('#direction'),draft)
  console.log('PASS cancel/close with late replies, no stale downloads and retained workspace draft')

  // The existing file button must pass a project binding, not a second upload.
  await page.reload()
  await wait()
  const p=await plan('水二聚体','hf-sto3g')
  const atoms=p.structures[0].atoms.map(({element,x,y,z})=>{
    const n=element==='O'?8:1
    return [n,n,...[x,y,z].map(c=>c/0.529177210903)].join(' ')
  })
  const cube=makeCube((x,y,z)=>(x+2*y+3*z)/64,{atoms})
  await go(2)
  await click(act('fileTab')+'[data-i="1"]')
  await page.selectOption('#quantity','density')
  const [picker]=await Promise.all([page.waitForEvent('filechooser'),press(act('importCube'))])
  await picker.setFiles({name:'grid.cube',mimeType:'text/plain',buffer:cube})
  const registered=await post(act('confirm'),'/cube')
  const file=registered.files.find(x=>x.kind==='cube')
  const getProject=async()=>(await fetch(base+'/api/projects/'+p.id)).json()
  const before=await getProject()
  const shortcut='[data-mrc-file="'+file.id+'"]'
  await press(shortcut)
  const item=await read()
  assert.equal(item.source,'imported')
  assert.deepEqual(last(preview),{project_id:p.id,plan_id:p.selected_plan_id,
    updated_at:registered.updated_at,file_id:file.id,file_sha256:digest(cube),confirm_local:true})
  await inspect(item)
  await press('#mv-max')
  assert.deepEqual(await current(),[4,3,5])
  await page.keyboard.press('Escape')
  await page.waitForSelector('dialog',{state:'hidden'})
  assert.ok(await focused(shortcut))
  assert.deepEqual(await getProject(),before)
  console.log('PASS registered density through result shortcut, no reupload, no project edits')
}
