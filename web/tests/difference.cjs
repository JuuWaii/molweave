// Real loopback service and optionally real PySCF. No private files or online providers.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const sha=data=>require('node:crypto').createHash('sha256').update(data).digest('hex')
const route='/pyscf/difference'

function cubeData(bytes,s) {
  assert.equal(sha(bytes),s.cube_sha256)
  const rows=bytes.toString('ascii').trim().split(/\r?\n/)
  const row=i=>rows[i].trim().split(/\s+/).map(Number)
  assert.equal(row(2)[0],s.atoms.length)
  const values=rows.slice(6+s.atoms.length).join(' ').trim().split(/\s+/).map(Number)
  assert.equal(values.length,65**3)
  return ([x,y,z])=>values[(x-1)*65**2+(y-1)*65+z-1]
}
function checkPlane(s,field){
  const normal='xyz'.indexOf(s.axis),[u,v]=s.axes.map(axis=>'xyz'.indexOf(axis))
  const position=[1,1,1]
  position[normal]=s.index
  for(let j=1;j<=65;j++) for(let i=1;i<=65;i++) {
    position[u]=i
    position[v]=j
    assert.equal(s.values[j-1][i-1],field(position))
  }
  for(const peak of [s.minimum,s.maximum]) assert.equal(field(peak.indices),peak.value)
}

module.exports=async({page,el,click,go,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work})=>{
  const start=Date.now()
  const trimer=env.MW_WEB_DIFFERENCE_TRIMER==='1'
  const key=trimer||env.MW_WEB_DIFFERENCE_PBE0==='1'?'pbe0-svp':'hf-sto3g'
  const run='[data-engine=pyscf]',steps=trimer?7:5
  let p
  if(trimer) {
    const i=boot.examples.findIndex(x=>x.name==='水二聚体')
    await click(act('examples'))
    await click(act('example')+`[data-i="${i}"]`)
    const text=(await page.inputValue('[data-system=text]')).trim().split('\n').slice(2)
    await page.fill('[data-system=name]','合成水三聚体')
    await page.fill('#direction','氢键与非共价相互作用')
    await page.fill('[data-system=text]',['9','Water trimer test geometry',...text,
      'O -2.9000 0 0','H -1.9428 0 0','H -3.139 0.927 0'].join('\n'))
    await click('details.fragments summary')
    await page.fill('[data-system=fragments]','1-3 | 4-6 | 7-9')
    const draft=await post('#generate','/projects')
    const n=draft.plans.findIndex(x=>x.id===key&&x.ready)
    assert.ok(n>=0)
    await click(act('focus')+`[data-i="${n}"]`)
    p=await post(act('selectPlan'),'/select')
  } else p=await plan('水二聚体',key)
  const open=act('differenceOpen'),jump=act('differenceJump')
  const canvas='#diff-canvas',slider='#diff-index',xyz='#diff-sample',content='#diff-content'
  const axis=a=>act('differenceAxis')+`[data-axis="${a}"]`
  const count=s=>page.locator(s).count()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const quiet=()=>page.waitForSelector('#diff-root:not([aria-busy])')
  const section=async action=>{
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url().endsWith(route)&&r.request().method()==='POST',{timeout:30000}),action()
    ])
    const s=await response.json()
    assert.equal(response.status(),200,s.error)
    await quiet()
    assert.ok(await el(canvas).isVisible(),await page.innerText('#diff-status'))
    assert.equal(await page.inputValue(slider),String(s.index))
    assert.equal(await el(axis(s.axis)).getAttribute('aria-pressed'),'true')
    assert.match(await page.innerText('#diff-plane'),new RegExp(s.axes.join('').toUpperCase()))
    return s
  }
  const saved=async(selector,filename)=>{
    const [d]=await Promise.all([page.waitForEvent('download',{timeout:20000}),click(selector)])
    assert.equal(d.suggestedFilename(),filename)
    const target=path.join(work,type+'-'+filename)
    await d.saveAs(target)
    return fs.readFileSync(target)
  }
  assert.match(await page.innerText('.diff-intro'),/差分电子密度/)
  assert.match(await page.innerText('.diff-intro'),new RegExp(steps+' 次 SCF'))
  await shot('difference-ready')
  assert.equal(writes.filter(w=>w.path.endsWith('/run')).length,0)
  if(!env.MW_WEB_PYSCF_PYTHON) {
    assert.ok(await el(run).isDisabled())
    assert.match(await page.innerText('.diff-intro'),/MOLWEAVE_PYSCF_PYTHON/)
    await go(3)
    assert.equal(await count(open+','+jump),0)
    return console.log('PASS offline guidance without engine, no invented result')
  }
  assert.ok(boot.capabilities.pyscf.available)
  await el(run).press('Enter')
  assert.ok(await el(act('confirm')).isDisabled())
  assert.match(await page.innerText('dialog'),/65³ 网格/)
  await shot('difference-consent')
  await el('#consent').press('Space')
  await close()
  assert.equal(writes.filter(w=>w.path.endsWith('/run')).length,0)
  await click(run)
  assert.ok(!await el('#consent').isChecked())
  await page.check('#consent')
  const done=await job(p,'confirm'),r=done.results.at(-1)
  assert.deepEqual(latest('/run'),{engine:'pyscf',consent:true,plan_id:key})
  assert.equal(r.density_difference?.grid,65,JSON.stringify(r.warnings))
  assert.equal(r.steps.length,steps)
  if(key==='pbe0-svp') assert.equal(r.grid_level,3)
  for(const quantity of ['density','homo']) assert.deepEqual(r.cube_fields[quantity].shape,[49,49,49])
  const file=done.files.find(f=>f.run_id===r.run_id&&f.quantity==='difference'&&f.kind==='cube')
  assert.ok(file)
  assert.ok(done.files.some(f=>f.path.endsWith('/difference.vmd')))
  assert.equal(await count(open),1)
  assert.equal(await count(jump),1)
  assert.match(await page.innerText('.results h2'),/差分/)
  await shot('difference-results')
  const elapsed=(Date.now()-start)/1000
  const where={plan_id:key,run_id:r.run_id,system_id:r.system_id}
  const first=await section(()=>el(open).press('Enter'))
  assert.deepEqual(latest(route),where)
  assert.equal(first.axis,'z')
  assert.equal(first.index,33)
  assert.ok(first.minimum.value<0&&first.maximum.value>0)
  const bytes=await saved('#diff-files a[download$=".cube"]','s1-pyscf-difference.cube')
  const field=cubeData(bytes,first)
  checkPlane(first,field)
  console.log('PASS real',key,'explicit consent,',steps,'SCF, CUBE and 4225 samples',elapsed,'s',first.minimum.value,first.maximum.value)
  await shot('difference-default')
  const png=await saved(act('differencePNG'),'MolWeave-difference-z33.png')
  assert.equal(png.toString('ascii',1,4),'PNG')
  assert.equal(png.readUInt32BE(16),2232)
  assert.deepEqual(latest(route),{...where,axis:'z',index:33})
  await quiet()
  const cols=await saved(act('differenceCSV'),'MolWeave-difference-z33.csv')
  const lines=cols.toString().trim().split(/\r?\n/)
  assert.match(lines.shift(),/delta_rho_e_per_bohr3/)
  assert.equal(lines.length,4225)
  for(const [j,line] of lines.entries()){
    const row=line.split(','),ijk=row.slice(2,5).map(Number)
    assert.deepEqual(ijk,[j%65+1,Math.floor(j/65)+1,33])
    assert.equal(Number(row[8]),field(ijk))
    assert.equal(row.at(-1),first.cube_sha256)
    ijk.forEach((k,i)=>assert.equal(Number(row[i+5]),first.origin_angstrom[i]+(k-1)*first.step_angstrom[i]))
  }
  console.log('PASS standalone PNG and full 4225-row CSV match plane and source grid, downloads explicitly rechecked')

  await quiet()
  const counted=writes.length
  const verifyPoint=async point=>{
    const title=await el(xyz+' b').getAttribute('title')
    assert.equal(Number(title.split(' ')[0]),field(point))
    assert.match(await page.innerText(xyz),/最近原子 .*三维距离/)
    assert.ok((await page.innerText(xyz+' span')).includes(point.join(' · ')))
  }
  await verifyPoint([33,33,33])
  await el(canvas).press('ArrowRight')
  await el(canvas).press('Shift+ArrowUp')
  await verifyPoint([34,38,33])
  // Independent click at a known grid position, testing physical aspect and Y inversion.
  const clickSample=async(s,i,j)=>{
    await el(canvas).scrollIntoViewIfNeeded()
    const box=await el(canvas).boundingBox()
    const px=await el(canvas).evaluate(c=>({width:c.width/2,height:c.height/2}))
    const left=px.width===356?62:79,right=px.width===356?25:36
    const [u,v]=s.axes.map(a=>'xyz'.indexOf(a)),step=s.step_angstrom
    const scale=Math.min((px.width-left-right)/(65*step[u]),px.width*.76/(65*step[v]))
    const x=left+(px.width-left-right)/2+(i-33)*scale*step[u],y=19+(65.5-j)*scale*step[v]
    await page.mouse.click(box.x+box.width*x/px.width,box.y+box.height*y/px.height)
    const index=[s.index,s.index,s.index]
    index[u]=i
    index[v]=j
    await verifyPoint(index)
  }
  await clickSample(first,21,48)
  await page.uncheck('#diff-atoms')
  // Check displayed samples against real CUBE values independently of
  // pointer lookup. Avoid the selector and the outer border.
  const {densityRGB}=await import('../assets/difference-plot.js')
  const limit=Math.max(-first.minimum.value,first.maximum.value)
  const rgb=await el(canvas).evaluate((c,step)=>{
    const width=c.width/2
    const scale=Math.min((width-115)/(65*step[0]),width*.76/(65*step[1]))
    const center=79+(width-115)/2
    const context=c.getContext('2d'),pixels=[]
    for(let i=2;i<65;i+=2) for(let j=2;j<65;j+=2) {
      if(Math.abs(i-21)<4&&Math.abs(j-48)<4) continue
      const x=center+(i-33)*scale*step[0],y=19+(65.5-j)*scale*step[1]
      pixels.push([i,j,...context.getImageData(Math.floor(2*x),Math.floor(2*y),1,1).data])
    }
    return pixels
  },first.step_angstrom)
  for(const [i,j,...color] of rgb) assert.deepEqual(color,[...densityRGB(field([i,j,33]),limit),255])
  console.log('PASS',rgb.length,'displayed pixel colors versus signed CUBE values without projected atom overlays')
  await page.check('#diff-local')
  assert.equal(writes.length,counted)
  const xs=await section(()=>click(axis('x')))
  assert.deepEqual(latest(route),{...where,axis:'x',index:21})
  checkPlane(xs,field)
  await verifyPoint([21,48,33])
  await clickSample(xs,34,18)
  const ys=await section(()=>click(axis('y')))
  checkPlane(ys,field)
  assert.deepEqual(latest(route),{...where,axis:'y',index:34})
  await verifyPoint([21,34,18])
  const next=await section(()=>el(slider).press('ArrowRight'))
  assert.equal(next.index,35)
  checkPlane(next,field)
  assert.equal(await el('#diff-atoms').isChecked(),false)
  await page.check('#diff-atoms')
  const min=await section(()=>el(act('differenceMin')).press('Enter'))
  await verifyPoint(min.minimum.indices)
  assert.equal(min.index,first.minimum.indices[1])
  const max=await section(()=>click(act('differenceMax')))
  await verifyPoint(max.maximum.indices)
  assert.equal(max.index,first.maximum.indices[1])
  await shot('difference-maximum')
  console.log('PASS X/Y/Z 1-based orientation, pointer, shift/arrow keys, projection toggle and signed 3D extremes')
  await page.uncheck('#diff-local')
  const end=await section(()=>el(slider).press('End'))
  assert.equal(end.index,65)
  assert.ok(await el(act('differenceNext')).isDisabled())
  const home=await section(()=>el(slider).press('Home'))
  assert.equal(home.index,1)
  assert.ok(await el(act('differencePrev')).isDisabled())
  await section(()=>click(act('differenceReset')))
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await el(canvas).scrollIntoViewIfNeeded()
  await shot('difference-320')
  await clickSample(first,34,10)
  await page.locator('#diff-content summary').first().click()
  assert.equal(await count('#diff-positions tbody tr'),r.density_difference.fragment_count*3)
  await el('#diff-positions').scrollIntoViewIfNeeded()
  await shot('difference-table-320')
  await page.locator('#diff-content summary').last().click()
  assert.ok((await page.innerText('#diff-info')).includes(first.cube_sha256))
  assert.equal(await count('#diff-info tbody tr'),steps)
  assert.equal(await page.locator('#diff-info tbody td:last-child').allTextContents().then(c=>c.filter(v=>v==='−').length),first.fragment_count)
  assert.equal(await count('#diff-info a[download$=".json"]'),2)
  assert.ok(await el('#diff-info .diff-table').evaluate(e=>e.scrollWidth<=e.clientWidth+1))
  await el('#diff-info').scrollIntoViewIfNeeded()
  await shot('difference-proof-320')
  await close()
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await page.reload()
  await page.waitForSelector('#generate')
  await click(act('history'))
  await click(act('open')+'[data-i="0"]')
  await page.waitForSelector(jump)
  assert.deepEqual(await section(()=>el(jump).press('Enter')),first)
  assert.equal(writes.filter(w=>w.path.endsWith('/run')).length,1)
  console.log('PASS boundary layers, dark 320px, atomic table, evidence links and reloaded historical record without rerun')

  if(env.MW_WEB_DIFFERENCE_LINE==='1')
    await require('./difference-line.cjs')({page,el,act,click,shot,resize,writes,work,type,base,pid:p.id,plane:first,gridValue:field})

  // Only these negative tests intercept responses. A damaged plane with matching
  // labels, or a response arriving after close or replacement, must not be exported.
  const url=base+'/api/projects/'+p.id+route
  const downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  const wrong=structuredClone(first)
  wrong.values[0][0]*=.95
  await page.route(url,r=>r.fulfill({json:wrong}),{times:1})
  await click(act('differenceCSV'))
  await page.waitForSelector('#diff-status [role=alert]')
  assert.ok(await el(content).isHidden())
  assert.equal(await count('#diff-files a'),0)
  assert.deepEqual(downloads,[])
  const reset=act('differenceReset')
  await page.route(url,r=>r.fulfill({json:{...first,run_id:'ffffffffffff'}}),{times:1})
  await click(reset)
  await page.waitForFunction(()=>document.querySelector('#diff-status')?.textContent.includes('原始数值不符'))
  assert.ok(await el(content).isHidden())
  await shot('difference-rejected')
  await section(()=>click(reset))
  const delay=async(data,action)=>{
    let release
    const gate=new Promise(resolve=>{release=resolve})
    let signal
    const started=new Promise(resolve=>{signal=resolve})
    await page.route(url,async r=>{
      signal()
      await gate
      await r.fulfill({json:data})
    },{times:1})
    await action()
    await started
    return async()=>{release();await page.waitForTimeout(150)}
  }
  const showFirst=await delay(first,()=>click(reset))
  await section(()=>click(axis('x')))
  await showFirst()
  assert.equal(await el(axis('x')).getAttribute('aria-pressed'),'true')
  await section(()=>click(reset))
  const endDownload=await delay(first,()=>click(act('differencePNG')))
  await close()
  await endDownload()
  assert.deepEqual(downloads,[])
  assert.equal(await count('#diff-root'),0)
  assert.deepEqual(await section(()=>el(open).press('Enter')),first)
  await page.route(url,r=>r.fulfill({status:409,json:{error:'合成测试 · 原件校验失败'}}),{times:1})
  await click(act('differenceNext'))
  await page.waitForSelector('#diff-status [role=alert]')
  assert.ok(await el(content).isHidden())
  await close()
  assert.deepEqual(downloads,[])
  assert.deepEqual(await (await fetch(base+'/api/projects/'+p.id)).json(),done)
  assert.ok(writes.filter(w=>w.path.endsWith(route)).every(w=>w.body.run_id===r.run_id&&w.body.system_id==='s1'&&
    w.body.plan_id===key&&Object.keys(w.body).every(k=>['plan_id','system_id','run_id','axis','index'].includes(k))))
  console.log('PASS mismatch, stale responses, close during PNG, 409, correctly scoped reads and no project mutation', (Date.now()-start)/1000,'s total')
}
