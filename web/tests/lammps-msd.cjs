// Synthetic inert-atom trajectories through the local workbench. No MD engine.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const hash=text=>createHash('sha256').update(text).digest('hex')

// A common translation of 21 Å per frame across a 10 Å box. Reversed ID
// order on odd frames, nonzero bounds, no unit header. Retain the drift.
function drift(frames,atoms) {
  return '\ufeff'+Array.from({length:frames},(_,i)=>{
    const rows=Array.from({length:atoms},(_,j)=>[2+j%5,3*j+11,4+Math.floor(j/20),21*i-4+j%20/2,j%2?4:9].join(' '))
    if(i%2) rows.reverse()
    return ['ITEM: TIMESTEP',i*5,'ITEM: NUMBER OF ATOMS',atoms,'ITEM: BOX BOUNDS pp pp pp',
      '-4 6','2 12','1 18','ITEM: ATOMS zu id yu xu type',...rows,''].join('\r\n')
  }).join('')
}

// A translated, scaled trajectory with two or three crossings per stride.
// Positions are binary-exact fractions. The two representations must agree.
function scaled(image) {
  const columns=image?'iy zs type id ys ix xs iz':'zsu type id ysu xsu'
  return Array.from({length:81},(_,i)=>{
    const rows=Array.from({length:192},(_,j)=>{
      const x=j%16/16-2.5*i,y=Math.floor(j/16)/16,id=j+1
      return (image?[0,.5,7,id,y,Math.floor(x),x-Math.floor(x),0]:[.5,7,id,y,x]).join(' ')
    })
    if(i%2) rows.reverse()
    return ['ITEM: UNITS','real','ITEM: TIMESTEP',500+i*10,'ITEM: NUMBER OF ATOMS',rows.length,'ITEM: BOX BOUNDS pp pp pp',
      '80 90','-20 -4','3 19','ITEM: ATOMS '+columns,...rows,''].join('\n')
  }).join('')
}

const verifyZip=`import csv, hashlib, io, json, sys, zipfile
from xml.etree import ElementTree as ET
req=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert {'msd.csv','msd.json','msd.svg','manifest.json','README.txt','NOTICE','LICENSE','SHA256SUMS'} <= set(z.namelist())
    checked=set()
    for line in z.read('SHA256SUMS').decode().splitlines():
        digest,name=line.split(None,1)
        name=name.lstrip('*')
        assert hashlib.sha256(z.read(name)).hexdigest()==digest
        checked.add(name)
    assert checked==set(z.namelist())-{'SHA256SUMS'}
    for name in z.namelist():
        assert not any(word.encode() in z.read(name) for word in req['secret'])
    manifest=json.loads(z.read('manifest.json'))
    assert manifest['kind']=='lammps-msd' and manifest['coordinates_included'] is False
    data=json.loads(z.read('msd.json'))
    assert 'origin' not in data and 'editor' not in data and data['method']['com_removed'] is False
    for key,value in req['view'].items():
        if key not in ('origin','editor','preview_id','expires_in'):
            assert data[key]==value,key
    xml=ET.fromstring(z.read('msd.svg'))
    assert xml.tag.endswith('svg') and b'<script' not in z.read('msd.svg').lower()
    assert all(word in ''.join(xml.itertext()) for word in ('ps','Å²','窗口','首帧'))
    rows=list(csv.DictReader(io.StringIO(z.read('msd.csv').decode('utf-8-sig'))))
    assert len(rows)==data['selected_frames']
    for row,src in zip(rows,data['rows']):
        for k in ('lag','delta_steps','frame','step','origins','pairs'):
            assert int(row[k])==src[k]
        assert float(row['time_ps'])==src['time_ps']
        for origin in ('window','single'):
            for axis in ('x','y','z','total'):
                assert float(row[origin+'_'+axis+'_a2'])==src[origin][axis]
`

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,wait,shot,resize,post,latest,writes,act,base,boot,type,python,env,work,reopen})=>{
  const prefix='/api/lammps-msd/',inspect=prefix+'inspect',view=prefix+'view',download=prefix+'download'
  const button=act('lammpsMsdOpen'),btn=k=>'[data-msd="'+k+'"]'
  const seen=s=>page.waitForSelector(s)
  const press=(s,k='Enter')=>el(s).press(k)
  const focus=s=>page.locator(s+':focus').count()
  const requests=u=>writes.filter(w=>w.path===u).length
  const disabled=s=>el(s).isDisabled()
  const once=(u,fn)=>page.route(base+u,fn,{times:1})
  const call=(u,body)=>fetch(base+u,{method:'POST',headers:{'Content-Type':'application/json',
    'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(body)})
  const downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  const status=async pattern=>{
    await seen('#msd-status:not(:empty)')
    assert.match(await page.innerText('#msd-status'),pattern)
    assert.equal(await page.locator('#msd-plot').count(),0)
  }
  const open=async()=>{
    const before=writes.length
    await revealFileTool(page,button)
    await press(button)
    await seen(btn('file'))
    assert.equal(await focus(btn('file')),1)
    assert.equal(await page.locator('#msd-dt').count(),0)
    assert.equal(writes.length,before)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.equal(await focus(button),1)
    assert.equal(await page.locator('#msd-root').count(),0)
  }
  const demo=async()=>{
    const s=await post(btn('walk'),inspect)
    await seen('#msd-dt')
    assert.deepEqual(s.steps,[100,110,120,130])
    assert.deepEqual(s.origin,[-4,2,-1])
    assert.equal(s.coordinates,'x+image')
    assert.ok(s.example&&await disabled('#msd-units')&&await disabled('#msd-consent'))
    assert.equal(await page.inputValue('#msd-dt'),'')
    await page.fill('#msd-dt','0.002')
    assert.match(await page.innerText('#msd-hint'),/步 100–130.*0\.02 ps/)
    return s
  }
  const run=async()=>{
    assert.ok(await disabled(btn('run')))
    await press('#msd-consent','Space')
    const v=await post(btn('run'),view)
    await seen('#msd-plot svg')
    assert.equal(v.preview_id.length,32)
    assert.ok(await disabled(btn('download')))
    return v
  }
  const save=async(v,name)=>{
    const before=downloads.length
    await press(btn('export'))
    assert.equal(await focus('#msd-share'),1)
    await page.check('#msd-share')
    await page.uncheck('#msd-share')
    assert.ok(await disabled(btn('download')))
    await page.check('#msd-share')
    const [d]=await Promise.all([page.waitForEvent('download'),press(btn('download'))])
    const file=path.join(work,type+'-msd-'+name+'.zip')
    await d.saveAs(file)
    assert.equal(downloads.length,before+1)
    assert.equal(d.suggestedFilename(),'MolWeave-LAMMPS-MSD.zip')
    assert.ok(await disabled(btn('download')))
    assert.deepEqual(latest(download),{...latest(view),preview_id:v.preview_id,confirm_export:true})
    execFileSync(python,['-B','-c',verifyZip,file],{env,input:JSON.stringify({view:v,
      secret:['private-input-name','MSD-DRAFT-MARKER','ITEM: TIMESTEP',boot.token,v.editor,v.preview_id,latest(view).inspect_id]})})
  }
  const choose=async(text,code=200)=>{
    const file={name:'private-input-name.lammpstrj',mimeType:'text/plain',buffer:Buffer.from(text)}
    const [chooser]=await Promise.all([page.waitForEvent('filechooser'),press(btn('file'))])
    const [r]=await Promise.all([page.waitForResponse(base+inspect),chooser.setFiles(file)])
    assert.equal(r.status(),code)
    if(code!==200) return
    const s=await r.json()
    await seen('#msd-dt')
    assert.equal(s.source_sha256,hash(text))
    assert.equal(latest(inspect).text,text)
    assert.equal(await page.inputValue('#msd-dt'),'')
    return s
  }
  if(reopen) {
    assert.equal((await call(download,reopen)).status,409)
    await open()
    await demo()
    const v=await run()
    assert.notEqual(v.editor,reopen.editor)
    assert.notEqual(v.preview_id,reopen.preview_id)
    await once(download,r=>r.continue({headers:{...r.request().headers(),'x-molweave-token':'synthetic-stale-session'}}))
    await page.check('#msd-share')
    await post(btn('download'),download,403)
    await status(/重启/)
    assert.equal(downloads.length,0)
    await close()
    console.log('PASS restart, expired preview and invalid session header, no stale export')
    return
  }

  await resize(1280)
  await page.fill('#direction','MSD-DRAFT-MARKER')
  await press('#find-tools')
  await page.fill('#finder-search','LAMMPS 均方位移')
  await click('[data-tool=lammps-msd]')
  assert.equal(await focus(button),1)
  await open()
  await shot('msd-entry')
  await post(btn('wrapped'),inspect,422)
  await status(/镜像/)
  const s=await demo()
  await page.check('#msd-consent')
  await page.fill('#msd-dt','0')
  assert.ok(await disabled('#msd-consent')&&await disabled(btn('run')))
  await page.fill('#msd-dt','0.002')
  await page.check('#msd-consent')
  await page.selectOption('#msd-type','4')
  assert.equal(await page.isChecked('#msd-consent'),false)
  await shot('msd-setup')
  const a=await run()
  assert.deepEqual(latest(view),{editor:s.editor,inspect_id:s.inspect_id,source_sha256:s.source_sha256,example:'walk',
    first:1,last:4,units:'metal',timestep:'0.002',atom_type:4,confirmed:true})
  assert.ok(Math.abs(a.rows[1].window.total-14/3)<1e-12)
  assert.equal(a.rows[1].single.total,1)
  assert.equal(a.rows[3].window.total,36)
  assert.match(await page.innerText('#msd-read'),/4\.66666667/)
  await press('#msd-lag','ArrowRight')
  assert.match(await page.innerText('#msd-read'),/步 100 → 120/)
  await press('#msd-lag','End')
  assert.match(await page.innerText('#msd-read'),/尾端/)
  await press('#msd-lag','Home')
  assert.match(await page.innerText('#msd-read'),/同帧相减/)
  await click('[data-axis=y]')
  assert.match(await page.innerText('#msd-overlap'),/均为零/)
  await press('[data-axis=x]')
  const box=await el('#msd-plot').boundingBox()
  await page.mouse.click(box.x+67+(box.width-99)/3,box.y+100)
  assert.equal(await page.inputValue('#msd-lag'),'1')
  await shot('msd-reading')
  await save(a,'lesson')
  const old=latest(download)
  await click(btn('edit'))
  await page.selectOption('#msd-type','')
  const all=await run()
  assert.ok(Math.abs(all.rows[1].window.total-29/9)<1e-12)
  assert.equal(all.rows[1].single.total,2)
  assert.match(await page.innerText('#msd-result .rdf-demo'),/29\/9 Å²/)
  assert.equal((await call(download,old)).status,409)
  await close()
  assert.equal(await page.inputValue('#direction'),'MSD-DRAFT-MARKER')
  console.log('PASS finder, hand check across a boundary, total and axes, both origins, keyboard, pointer, ZIP, old view rejected')

  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await open()
  await choose(drift(3,2).replace('TIMESTEP\r\n10','TIMESTEP\r\n11'),422)
  await status(/步/)
  await page.setInputFiles('#msd-file',{name:'invalid.dump',mimeType:'text/plain',buffer:Buffer.from([0xff])})
  await status(/UTF-8/)
  const calls=requests(inspect)
  await page.setInputFiles('#msd-file',{name:'huge.dump',mimeType:'text/plain',buffer:Buffer.alloc(8*1024*1024+1)})
  await status(/8 MiB/)
  assert.equal(requests(inspect),calls)
  const text=drift(121,108)
  const file=await choose(text)
  assert.equal(file.coordinates,'xu')
  assert.equal(file.frames,121)
  assert.equal(file.atoms,108)
  assert.equal(await page.inputValue('#msd-units'),'')
  await page.fill('#msd-dt','0.002')
  assert.ok(await disabled('#msd-consent'))
  await page.selectOption('#msd-units','metal')
  await page.fill('#msd-dt','0.002')
  await page.check('#msd-consent')
  await page.selectOption('#msd-units','real')
  assert.equal(await page.inputValue('#msd-dt'),'')
  assert.equal(await page.isChecked('#msd-consent'),false)
  await page.fill('#msd-dt','2')
  await page.check('#msd-consent')
  await click(btn('skip'))
  assert.equal(await page.inputValue('#msd-first'),'2')
  assert.ok(await disabled(btn('run')))
  await page.fill('#msd-last','2')
  assert.ok(await disabled('#msd-consent'))
  await page.fill('#msd-last','3')
  await shot('msd-setup-320')
  const two=await run()
  assert.deepEqual(two.rows.map(r=>[r.origins,r.time_ps,r.step,r.window.x,r.single.x]),[[2,0,5,0,0],[1,.01,10,441,441]])
  assert.match(await page.innerText('#msd-overlap'),/重合/)
  await click(btn('edit'))
  await click(btn('all'))
  const large=await run()
  assert.equal(large.pairs,108*121*120/2)
  assert.equal(large.rows.length,121)
  for(const [i,r] of large.rows.entries()) {
    assert.equal(r.window.total,(21*i)**2)
    assert.equal(r.single.total,r.window.total)
    assert.equal(r.origins,121-i)
    assert.equal(r.pairs,(121-i)*108)
    assert.equal(r.step,i*5)
  }
  await shot('msd-320')
  await press('#msd-list summary')
  await press(btn('pageNext'))
  await press('[data-msd=row][data-index="12"]')
  assert.equal(await page.inputValue('#msd-lag'),'12')
  assert.match(await page.innerText('#msd-read'),/原帧 1 → 13.*步 0 → 60/)
  await press('#msd-lag','End')
  await el('#msd-table').scrollIntoViewIfNeeded()
  await shot('msd-last-320')
  const lastButton=await el('[data-index="120"]').boundingBox()
  assert.ok(lastButton.width>=80&&lastButton.height<45,JSON.stringify(lastButton))
  assert.match(await page.innerText('#msd-table'),/第 13 \/ 13 页/)
  await save(large,'drift')
  const storedRequest=latest(download)
  assert.equal(storedRequest.text,text)
  assert.equal((await call(download,{...storedRequest,timestep:'3'})).status,409)
  await page.check('#msd-share')
  const before=requests(download)
  await page.evaluate(()=>{
    const original=File.prototype.arrayBuffer
    File.prototype.arrayBuffer=async function(){
      File.prototype.arrayBuffer=original
      const bytes=await original.call(this)
      new Uint8Array(bytes)[bytes.byteLength-1]=32
      return bytes
    }
  })
  await click(btn('download'))
  await status(/文件内容已变/)
  assert.equal(requests(download),before)
  assert.equal(downloads.length,2)
  await close()
  console.log('PASS UTF-8/BOM, CRLF, file picker, 8 MiB limit, changed file, nonuniform steps, 121 × 108 ordered drift, real units, 320 dark, all rows and ZIP')

  await page.emulateMedia({colorScheme:'light'})
  await resize(1220)
  await open()
  let expected
  for(const image of [false,true]) {
    const src=await choose(scaled(image))
    assert.equal(src.coordinates,image?'xs+image':'xsu')
    assert.ok(await disabled('#msd-units'))
    assert.equal(await page.inputValue('#msd-units'),'real')
    await page.fill('#msd-dt','2e0')
    const v=await run()
    assert.equal(v.frame_ps,.02)
    assert.equal(v.rows.at(-1).step,1300)
    assert.equal(v.rows.at(-1).window.total,4000000)
    if(!image) {
      expected=v.rows
      await click(btn('edit'))
      await click(btn('change'))
    } else {
      assert.deepEqual(v.rows,expected)
      assert.equal((await call(inspect,latest(inspect))).status,200)
      await page.check('#msd-share')
      await post(btn('download'),download,409)
      await status(/失效|过期|核对|已变/)
      assert.equal(downloads.length,2)
    }
  }
  console.log('PASS 81 × 192, nonzero bounds, negative image flags across multiple boxes, xsu and xs+image agree, superseded review 409')
  // Real server rejection of excessive total positions, no hidden slicing.
  await choose(drift(2001,1),413)
  await status(/2000|上限/)
  await demo()
  await page.check('#msd-consent')
  await once(view,async r=>{
    const v=await (await r.fetch()).json()
    v.rows[1].step++
    await r.fulfill({json:v})
  })
  await post(btn('run'),view)
  await status(/不符/)
  await once(view,async r=>r.fulfill({json:{...await (await r.fetch()).json(),expires_in:1}}))
  await run()
  await page.check('#msd-share')
  await status(/过期/)
  assert.equal(await page.locator('#msd-consent').count(),0)
  await demo()
  await run()
  await page.check('#msd-share')
  await el('#msd-dt').evaluate(t=>{t.value='42'})
  const oldCalls=requests(download)
  await click(btn('download'))
  await status(/条件已改变/)
  assert.equal(requests(download),oldCalls)
  await click(btn('change'))
  await demo()
  await run()
  await page.check('#msd-share')
  await once(download,r=>r.fulfill({contentType:'application/zip',headers:{
    'Content-Disposition':'attachment; filename="MolWeave-LAMMPS-MSD.zip"'},body:'not a zip'}))
  await click(btn('download'))
  await status(/有效 ZIP/)
  assert.equal(downloads.length,2)
  await click(btn('change'))
  await demo()
  const firstWindow=latest(inspect).editor
  await page.check('#msd-consent')
  const beforeView=requests(view)
  let release,done
  const gate=new Promise(resolve=>{release=resolve})
  const finished=new Promise(resolve=>{done=resolve})
  await once(view,async r=>{
    await gate
    await r.fulfill({json:all}).catch(()=>{})
    done()
  })
  await Promise.all([page.waitForRequest(base+view),el(btn('run')).evaluate(b=>{b.click();b.click()})])
  await seen('#msd-wait')
  await press(btn('stop'))
  await status(/已取消/)
  assert.ok(await disabled(btn('run')))
  await click(btn('change'))
  await choose(drift(3,2))
  release()
  await finished
  assert.equal(requests(view),beforeView+1)
  assert.equal(await page.inputValue('#msd-units'),'')
  assert.equal(await page.inputValue('#msd-dt'),'')
  assert.equal(await page.locator('#msd-plot').count(),0)
  await close()
  assert.equal(downloads.length,2)
  assert.ok(writes.every(w=>w.path.startsWith(prefix)&&!JSON.stringify(w.body).includes('MSD-DRAFT-MARKER')
    &&!JSON.stringify(w.body).includes('private-input-name')))
  assert.equal(await page.inputValue('#direction'),'MSD-DRAFT-MARKER')
  console.log('PASS 413, synthetic wrong step and TTL, hidden edit and wrong ZIP rejected, double submit, late response canceled, draft unchanged')

  await page.fill('#direction','液体结构与径向分布 RDF')
  const p=await post('#generate','/projects')
  const i=p.plans.findIndex(t=>t.id==='md-liquid')
  assert.ok(i>=0)
  await click(act('focus')+'[data-i="'+i+'"]')
  assert.ok(await el(act('periodicRdfOpen')).isVisible())
  await shot('msd-plan')
  await open()
  await close()
  const selected=await post(act('selectPlan'),'/select')
  assert.equal(selected.selected_plan_id,'md-liquid')
  await open()
  await demo()
  const active=await run()
  assert.notEqual(active.editor,firstWindow)
  const secondary=await page.context().newPage(),errors=[]
  secondary.on('pageerror',e=>errors.push(e.message))
  await secondary.route('**/*',r=>{
    if(new URL(r.request().url()).origin===base) return r.continue()
    errors.push('nonlocal request')
    return r.abort()
  })
  try {
    secondary.setDefaultTimeout(12000)
    await secondary.goto(base)
    await revealFileTool(secondary,button)
    await secondary.locator(button).first().click()
    await secondary.click(btn('walk'))
    await secondary.fill('#msd-dt','0.001')
    await secondary.fill('#msd-first','2')
    await secondary.check('#msd-consent')
    const [sent]=await Promise.all([secondary.waitForRequest(base+view),secondary.click(btn('run'))])
    assert.notEqual(sent.postDataJSON().editor,active.editor)
    await secondary.waitForSelector('#msd-plot svg')
    assert.match(await secondary.innerText('#msd-result .rdf-meta'),/步 110–130.*0\.01 ps/)
    assert.match(await page.innerText('#msd-result .rdf-meta'),/步 100–130.*0\.02 ps/)
    assert.deepEqual(errors,[])
  } finally {await secondary.close()}
  await save(active,'independent')
  await close()
  assert.equal(downloads.length,3)
  const stored=await (await fetch(base+'/api/projects/'+p.id,{headers:{'X-MolWeave-Token':boot.token}})).json()
  assert.deepEqual(stored,selected)
  await wait()
  console.log('PASS md-liquid plan and calculation shortcuts, two independent editors, read-only project')
  return latest(download)
}
