// Called with a verified plane open. The new endpoints are only read from
// the test service. Synthetic intercepted replies are confined to negative tests.
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const near=(x,y,tol=1e-10)=>assert.ok(Math.abs(x-y)<tol,`${x} vs ${y}`)

module.exports=async({page,el,act,click,shot,resize,writes,work,type,base,pid,plane,gridValue})=>{
  const start=Date.now(),before=writes.length,project=base+'/api/projects/'+pid
  const path0='/pyscf/difference',path1=path0+'/line',url=project+path1
  const cp=plane.plan_id==='li-cp-pbe0-svp'
  const asKey=a=>a.element+a.index
  const button=k=>act('differenceLine'+k),canvas='#diff-line-canvas',slider='#diff-line-index'
  const aInput='#diff-line-a',bInput='#diff-line-b',error='#diff-line-error .warning'
  const query={plan_id:plane.plan_id,system_id:plane.system_id,run_id:plane.run_id}
  const snapshot=async()=>await (await fetch(project)).json()
  const original=await snapshot()
  const settle=()=>page.waitForSelector('#diff-root:not([aria-busy])')
  const request=async(action,suffix=path1)=>{
    const [response]=await Promise.all([page.waitForResponse(r=>r.url()===project+suffix),action()])
    const s=await response.json()
    assert.equal(response.status(),200,s.error)
    await settle()
    if(suffix===path1) {
      assert.ok(await el(canvas).isVisible(),await page.innerText('#diff-line-error'))
      assert.deepEqual(response.request().postDataJSON(),{...query,a:s.a,b:s.b})
      assert.equal(s.points.length,201)
      assert.equal(s.a,Number(await page.inputValue(aInput)))
      assert.equal(s.b,Number(await page.inputValue(bInput)))
    }
    return s
  }
  const shown=async(s,i)=>{
    const p=s.points[i-1]
    assert.ok(await el(canvas).isVisible(),await page.innerText('#diff-line-error'))
    assert.equal(await page.inputValue(slider),String(i))
    assert.equal(await el(canvas).getAttribute('aria-valuenow'),String(i))
    const val=async selector=>Number((await el(selector+' b').getAttribute('title')).split(' ')[0])
    assert.equal(await val('#diff-line-readout'),p.value)
    assert.equal(await val('#diff-line-nearest'),p.nearest.value)
    assert.ok((await page.innerText('#diff-line-nearest')).includes(p.nearest.indices.join(' · ')))
  }
  const line=await request(()=>el(button('')).press('Enter'))
  const A=line.atoms[line.a-1],B=line.atoms[line.b-1]
  assert.equal(A.element,cp?'Li':'H')
  assert.equal(B.element,'O')
  assert.notEqual(A.fragment,B.fragment)
  const dist=(a,b)=>Math.hypot(...a.map((v,i)=>v-b[i]))
  for(const a of line.atoms) for(const b of line.atoms)
    if(a.element===A.element&&b.element==='O'&&a.fragment!==b.fragment)
      assert.ok(line.distance_angstrom<=dist(a.xyz_angstrom,b.xyz_angstrom)+1e-11)
  assert.ok(await el(aInput+` option[value="${B.index}"]`).evaluate(o=>o.disabled))
  assert.ok(await el(bInput+` option[value="${A.index}"]`).evaluate(o=>o.disabled))
  for(const [i,p] of line.points.entries()){
    assert.equal(p.index,i+1)
    near(p.distance_angstrom,i/200*line.distance_angstrom)
    p.xyz_angstrom.forEach((v,k)=>near(v,A.xyz_angstrom[k]+(B.xyz_angstrom[k]-A.xyz_angstrom[k])*i/200))
    const n=p.nearest
    assert.equal(n.value,gridValue(n.indices))
    near(n.offset_angstrom,dist(p.xyz_angstrom,n.xyz_angstrom))
    n.xyz_angstrom.forEach((v,k)=>near(v,plane.origin_angstrom[k]+(n.indices[k]-1)*plane.step_angstrom[k]))
  }
  assert.ok(line.points.some(p=>p.nearest.offset_angstrom>1e-5&&Math.abs(p.nearest.value-p.value)>1e-7))
  await shown(line,101)
  await shot('line-full')
  const mark=writes.length
  await el(canvas).press('End')
  await shown(line,201)
  await el(canvas).press('Home')
  await shown(line,1)
  await el(canvas).press('Shift+ArrowRight')
  await el(slider).press('ArrowRight')
  await shown(line,12)
  await click('[data-window=first]')
  await el(canvas).press('End')
  await shown(line,51)
  await click('[data-window=last]')
  await shown(line,176)
  await click('[data-window=middle]')
  await shown(line,101)
  await page.check('#diff-line-grid')
  const box=await el(canvas).boundingBox()
  await page.mouse.move(box.x+box.width*.5,box.y+30)
  await page.mouse.down()
  await page.mouse.move(box.x+box.width-2,box.y+50,{steps:8})
  await page.mouse.up()
  await shown(line,151)
  await click(button('Prev'))
  await shown(line,150)
  await el(canvas).press('Home')
  await shown(line,51)
  await el(canvas).press('ArrowRight')
  await shown(line,52)
  assert.equal(writes.length,mark,'reading, overlay and zoom must stay in browser')
  await shot('line-middle')
  const download=async ext=>{
    const [d]=await Promise.all([page.waitForEvent('download'),click(button(ext.toUpperCase()))])
    assert.equal(d.suggestedFilename(),`MolWeave-line-${asKey(A)}-${asKey(B)}.${ext}`)
    const file=path.join(work,type+'-'+d.suggestedFilename())
    await d.saveAs(file)
    await settle()
    return fs.readFileSync(file)
  }
  const png=await download('png')
  assert.equal(png.toString('ascii',1,4),'PNG')
  assert.equal(png.readUInt32BE(16),2580)
  const rows=(await download('csv')).toString().trim().split('\r\n')
  assert.equal(writes.length,mark+2)
  assert.match(rows.shift(),/delta_rho_e_per_bohr3.*nearest_delta_rho_e_per_bohr3/)
  assert.equal(rows.length,201)
  for(const [i,v] of rows.entries()) {
    const row=v.split(','),p=line.points[i],n=p.nearest
    assert.deepEqual(row.slice(0,14).map(Number),[p.index,p.distance_angstrom,...p.xyz_angstrom,p.value,...n.indices,
      ...n.xyz_angstrom,n.value,n.offset_angstrom])
    assert.deepEqual(row.slice(14,18),[asKey(A),String(A.fragment),asKey(B),String(B.fragment)])
    assert.deepEqual(row.slice(18,20),[line.method,line.basis])
    assert.deepEqual(row.slice(20,23),[line.run_id,line.input_sha256,line.cube_sha256])
  }
  const reverse=await request(()=>el(button('Swap')).press('Enter'))
  assert.equal(reverse.a,B.index)
  assert.equal(reverse.b,A.index)
  reverse.points.forEach((p,i)=>near(p.value,line.points[200-i].value))
  await shown(reverse,150)
  const n=reverse.points[149].nearest
  const linked=await request(()=>click(button('Grid')),path0)
  assert.equal(linked.axis,plane.axis)
  assert.equal(linked.index,n.indices['xyz'.indexOf(linked.axis)])
  assert.match(await page.innerText('#diff-link'),/三维偏移/)
  assert.ok((await page.innerText('#diff-sample')).includes(n.indices.join(' · ')))
  assert.equal(Number((await el('#diff-sample b').getAttribute('title')).split(' ')[0]),n.value)
  await shot('line-nearest')
  await request(()=>click(button('')))
  await shown(reverse,150)
  const other=line.atoms.find(a=>a.index!==A.index&&a.index!==B.index&&a.fragment===B.fragment)
  const same=await request(()=>page.selectOption(bInput,String(other.index)))
  assert.equal(same.b,other.index)
  assert.equal(same.a,B.index)
  await request(()=>page.selectOption('#diff-line-contact','0'))
  await shown(line,101)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await shot('line-dark')
  await click('#diff-line-body details summary')
  await el('#diff-line-precision').scrollIntoViewIfNeeded()
  await shot('line-dark-precision')
  assert.ok((await page.innerText('#diff-line-precision')).includes(String(line.points[100].value)))
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await page.keyboard.press('Escape')
  await request(()=>el(button('Open')).press('Enter'))
  await shown(line,101)
  console.log('PASS real 201-point profile, CUBE comparison, direction, drag, zero new requests during local reads, 320px, PNG and CSV',line.plan_id,A.index,B.index,line.points[100].value)

  const downloads=[]
  const record=d=>downloads.push(d.suggestedFilename())
  page.on('download',record)
  // Material changes with plausible geometry must not be exported without a match.
  const changed=structuredClone(line)
  changed.points[19].value+=1e-7
  await page.route(url,r=>r.fulfill({json:changed}),{times:1})
  await click(button('PNG'))
  await page.waitForSelector(error)
  assert.ok(await el(canvas).isHidden())
  assert.ok(await el(button('CSV')).isHidden())
  await request(()=>click(button('Retry')))
  const swapped=structuredClone(reverse)
  swapped.atoms[0].fragment=9
  await page.route(url,r=>r.fulfill({json:swapped}),{times:1})
  await click(button('Swap'))
  await page.waitForSelector(error)
  assert.ok(await el(canvas).isHidden())
  await shot('line-rejected')
  await request(()=>click(button('Retry')))
  const delay=async (action,result)=>{
    let ready,resume,done
    const called=new Promise(resolve=>{ready=resolve})
    const gate=new Promise(resolve=>{resume=resolve})
    const finished=new Promise(resolve=>{done=resolve})
    await page.route(url,async r=>{
      ready()
      await gate
      await r.fulfill({json:result})
      done()
    },{times:1})
    await Promise.all([called,action()])
    return async()=>{resume();await finished;await page.waitForTimeout(120)}
  }
  const late=await delay(()=>click(button('Swap')),line)
  assert.ok(await el(canvas).isHidden())
  const fresh=await request(()=>page.selectOption(aInput,String(other.index)))
  await late()
  assert.equal(fresh.a,other.index)
  await shown(fresh,101)
  const save=await delay(()=>click(button('CSV')),fresh)
  await page.keyboard.press('Escape')
  await save()
  assert.equal(await page.locator('#diff-root').count(),0)
  await request(()=>el(button('Open')).press('Enter'))
  await page.route(url,r=>r.fulfill({status:409,json:{error:'合成测试 · 矩阵与原件不一致'}}),{times:1})
  await click(button('CSV'))
  await page.waitForSelector(error)
  assert.ok(await el(canvas).isHidden())
  assert.deepEqual(downloads,[])
  page.off('download',record)
  const back=await request(()=>click(act('differencePlane')),path0)
  assert.equal(back.cube_sha256,plane.cube_sha256)
  assert.deepEqual(await snapshot(),original)
  assert.ok(writes.slice(before).every(w=>[path0,path1].some(s=>w.path==='/api/projects/'+pid+s)&&w.body.run_id===plane.run_id))
  console.log('PASS stale, reordered and changed line, 409, close while exporting, no project writes, profile suite seconds',(Date.now()-start)/1000)
  return path.join(work,type+`-MolWeave-line-${asKey(A)}-${asKey(B)}.csv`)
}
