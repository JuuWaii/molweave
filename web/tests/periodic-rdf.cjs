// Only hand-constructed inert atom coordinates. The service and ZIP are real.
// Network traffic is restricted to the workbench by workflows.cjs.
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const hash=text=>createHash('sha256').update(text).digest('hex')
const zipCheck=`import csv, hashlib, io, json, sys, zipfile
from xml.etree import ElementTree as ET
v = json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    assert {'trajectory.xyz','rdf.svg','rdf.json','shells.csv','README.txt','manifest.json','SHA256SUMS','LICENSE','NOTICE'} <= set(z.namelist())
    for row in z.read('SHA256SUMS').decode().splitlines():
        digest,name=row.split(None,1)
        assert hashlib.sha256(z.read(name.lstrip('*'))).hexdigest()==digest
    data=json.loads(z.read('rdf.json'))
    assert json.loads(z.read('manifest.json'))['kind']=='periodic-rdf'
    assert data['snapshot_sha256']==hashlib.sha256(z.read('trajectory.xyz')).hexdigest()
    for k,value in v['view'].items():
        if k not in ('expires_in','preview_id'):
            assert data[k]==value,k
    et=ET.fromstring(z.read('rdf.svg'))
    assert et.tag.endswith('svg') and b'<script' not in z.read('rdf.svg').lower()
    rows=list(csv.DictReader(io.StringIO(z.read('shells.csv').decode('utf-8-sig'))))
    assert len(rows)==data['bins']*3
    for k,block in enumerate([data,*data['blocks']]):
        for i,item in enumerate(block['rows']):
            row=rows[k*data['bins']+i]
            assert int(row['ordered_pairs'])==item['count'] and int(row['cumulative_pairs'])==item['cumulative']
            assert float(row['g_AB'])==item['g'] and float(row['N_AB_lt_hi'])==item['n']
    if 'dump' in data:
        dump=json.loads(z.read('dump.json'))
        for k,item in data['dump'].items():
            assert dump[k]==item,k
        assert dump['xyz_sha256']==data['snapshot_sha256']
        assert dump['source_sha256']==data['source_sha256']
        assert dump['selected_steps']==dump['steps'][dump['first']-1:dump['last']]
        print(json.dumps([dump, z.read('trajectory.xyz').decode()]))
    else:
        assert 'dump.json' not in z.namelist()
    for file in z.namelist():
        assert not any(word.encode() in z.read(file) for word in v['secret'])
`

const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,plan,writes,act,base,boot,type,python,env,work})=>{
  const prefix='/api/periodic-rdf/',inspect=prefix+'inspect',view=prefix+'view',download=prefix+'download'
  const openButton=act('periodicRdfOpen')
  const btn=id=>'[data-rdf="'+id+'"]'
  const seen=s=>page.waitForSelector(s)
  const count=s=>page.locator(s).count()
  const press=(selector,key='Enter')=>el(selector).press(key)
  const results=()=>seen('#rdf-plot svg')
  const calls=path=>writes.filter(w=>w.path===path)
  const downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  const open=async()=>{
    const n=writes.length
    await revealFileTool(page,openButton)
    await press(openButton)
    await seen('#rdf-text')
    assert.equal(await page.inputValue('#rdf-text'),'')
    assert.equal(writes.length,n)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.equal(await count('#rdf-root'),0)
    assert.equal(await count(openButton+':focus'),1)
  }
  const layout=async label=>{
    await shot('rdf-'+label)
    const over=await page.evaluate(()=>[...document.querySelectorAll('#rdf-root,#rdf-plot,.rdf-side,.rdf-fields,.rdf-data,.rdf-direct')]
      .filter(x=>x.scrollWidth>x.clientWidth+1).map(x=>[x.className,x.id,x.clientWidth,x.scrollWidth]))
    assert.deepEqual(over,[])
  }
  const run=async()=>{
    assert.ok(await el(btn('run')).isDisabled())
    await press('#rdf-consent','Space')
    const v=await post(btn('run'),view)
    await results()
    assert.ok(await el(btn('download')).isDisabled())
    return v
  }
  const save=async(v,tag)=>{
    const before=downloads.length
    await page.check('#rdf-share')
    await page.uncheck('#rdf-share')
    assert.ok(await el(btn('download')).isDisabled())
    await page.check('#rdf-share')
    const [d]=await Promise.all([page.waitForEvent('download'),press(btn('download'))])
    const file=path.join(work,type+'-rdf-'+tag+'.zip')
    await d.saveAs(file)
    assert.equal(d.suggestedFilename(),'MolWeave-periodic-rdf.zip')
    assert.deepEqual(latest(download),{...latest(view),include_coordinates:true,preview_id:v.preview_id})
    assert.equal(downloads.length,before+1)
    assert.ok(await el(btn('download')).isDisabled())
    execFileSync(python,['-B','-c',zipCheck,file],{env,input:JSON.stringify({
      view:v,secret:['LOCAL-COMMENT-MARKER','file-specific-name','LOCAL-DRAFT-MARKER',boot.token,latest(view).editor,v.preview_id]
    })})
  }
  const example=async()=>{
    const s=await post(btn('example'),inspect)
    await seen('#rdf-consent')
    assert.equal(s.example,true)
    assert.equal(s.source_sha256,hash(s.text))
    assert.match(latest(inspect).editor,/^[0-9a-f]{32}$/)
    assert.deepEqual(Object.keys(latest(inspect)).sort(),['editor','example'])
    assert.deepEqual(s.elements,[{symbol:'Ar',count:1},{symbol:'Ne',count:2}])
    assert.equal(await page.inputValue('#rdf-kind'),'example')
    assert.ok(await el('#rdf-kind').isDisabled())
    return s
  }

  await resize(1350)
  await layout('entry')
  await page.fill('#direction','LOCAL-DRAFT-MARKER')
  await press('#find-tools')
  await page.fill('#finder-search','径向分布 RDF')
  await click('[data-tool=periodic-rdf]')
  assert.equal(await count(openButton+':focus'),1)
  await open()
  await layout('start')
  const demo=await example()
  const first=latest(inspect).editor
  await layout('box')
  const v=await run()
  assert.deepEqual(latest(view),{editor:first,text:demo.text,source_sha256:demo.source_sha256,box:[8,8,8],
    center:'Ar',neighbor:'Ne',radius:4,bins:4,source_type:'example',confirmed:true})
  assert.deepEqual(v.rows.map(r=>r.count),[1,2,3,1])
  assert.deepEqual(v.rows.map(r=>r.n),[.25,.75,1.5,1.75])
  assert.ok(Math.abs(v.rows[0].g-48/Math.PI)<1e-10)
  await press('#rdf-shell','ArrowRight')
  assert.equal(await page.inputValue('#rdf-shell'),'2')
  assert.match(await page.innerText('#rdf-detail'),/第 2 壳/)
  // Use the stable viewport. Its SVG can be replaced when the dialog resizes.
  const plot=el('#rdf-plot')
  await plot.scrollIntoViewIfNeeded()
  const area=await plot.boundingBox()
  assert.ok(area&&area.width>200&&area.height>200)
  assert.equal(await count('#rdf-plot svg #rdf-marker circle'),2)
  await page.mouse.click(area.x+57+(area.width-76)*.63,area.y+area.height*.25)
  assert.equal(await page.inputValue('#rdf-shell'),'3')
  await layout('example')
  await press('#rdf-list summary')
  await press(btn('select')+'[data-index="4"]')
  assert.equal(await page.inputValue('#rdf-shell'),'4')
  assert.equal(await count('#rdf-shell:focus'),1)
  assert.match(await page.innerText('#rdf-detail'),/1\.75/)
  await save(v,'example')
  await click(btn('edit'))
  assert.equal(await count('#rdf-plot'),0)
  assert.equal(await count(btn('download')),0)
  await page.check('#rdf-consent')
  await page.selectOption('#rdf-a','Ne')
  assert.ok(!await page.isChecked('#rdf-consent'))
  const same=await run()
  assert.equal(same.effective_b,1)
  assert.deepEqual(same.rows.map(r=>r.count),[0,0,2,4])
  await close()
  assert.equal(await page.inputValue('#direction'),'LOCAL-DRAFT-MARKER')
  console.log('PASS teaching XYZ, finder, raw counts, g and N, same species, actual ZIP, focus, linked pointer and keyboard')

  const frame=(x,y,comment='LOCAL-COMMENT-MARKER')=>`3\n${comment}\nAr 0 0 0\nNe ${x} 0 0\nNe 0 ${y} 0\n`
  const text=frame('7.5','1')+frame('4','-9')+frame('18.5','2')
  const dimensions=async()=>{
    for(const id of ['x','y','z','a','b','kind','radius','bins']) assert.equal(await page.inputValue('#rdf-'+id),'')
    await page.selectOption('#rdf-a','Ar')
    await page.selectOption('#rdf-b','Ne')
    await page.selectOption('#rdf-kind','test')
    for(const [name,value] of Object.entries({x:8,y:10,z:12,radius:4,bins:4}))
      await page.fill('#rdf-'+name,String(value))
  }
  const fail=async re=>{
    await seen('#rdf-status.rdf-error')
    assert.match(await page.innerText('#rdf-status'),re)
    assert.equal(await count('#rdf-plot'),0)
  }
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await open()
  await layout('narrow')
  await page.fill('#rdf-text',text.replace('LOCAL-COMMENT-MARKER','Lattice="8 0 0 0 10 0 0 0 12"'))
  await post(btn('inspect'),inspect,422)
  await fail(/注释|晶胞|扩展/)
  await page.fill('#rdf-text',text)
  await click(btn('example'))
  await click(btn('keep'))
  assert.equal(await page.inputValue('#rdf-text'),text)
  await post(btn('inspect'),inspect)
  await seen('#rdf-setup')
  const second=latest(inspect).editor
  assert.notEqual(first,second)
  assert.deepEqual(latest(inspect),{editor:second,text})
  await dimensions()
  await layout('narrow-box')
  const sent=calls(view).length
  for(const [field,value,restore,expected] of [['b','Ar','Ne',/同元素/],['bins','501','4',/1–500/],['radius','4.00000001','4',/最短边/]]) {
    const set=value=>field==='b'?page.selectOption('#rdf-b',value):page.fill('#rdf-'+field,value)
    await set(value)
    await page.check('#rdf-consent')
    await click(btn('run'))
    await fail(expected)
    assert.ok(await el(btn('run')).isDisabled())
    await set(restore)
  }
  assert.equal(calls(view).length,sent)
  const own=await run()
  assert.equal(own.example,false)
  assert.equal(own.source_type,'test')
  assert.deepEqual(own.rows.map(r=>r.count),[1,2,2,0])
  assert.deepEqual(own.blocks.map(b=>[b.first,b.last]),[[1,1],[2,3]])
  await press('#rdf-shell','End')
  assert.match(await page.innerText('#rdf-detail'),/第 4 壳/)
  await layout('narrow-plot')
  await click('#rdf-list summary')
  await el('#rdf-table').scrollIntoViewIfNeeded()
  await layout('narrow-table')
  await save(own,'custom')
  await click(btn('edit'))
  await page.fill('#rdf-bins','500')
  await page.fill('#rdf-radius','0.01')
  const small=await run()
  assert.equal(small.rows.length,500)
  assert.ok(small.rows.every(r=>r.g===0&&r.n===0))
  await press('#rdf-shell','End')
  await click('#rdf-list summary')
  await seen('#rdf-table [data-index="500"]')
  await layout('narrow-many')
  await click(btn('prev'))
  await press(btn('select')+'[data-index="490"]')
  assert.equal(await page.inputValue('#rdf-shell'),'490')
  await close()
  console.log('PASS pasted text, extended XYZ refused, 320px dark, invalid local choices, odd blocks, custom ZIP, 500 empty shells')

  await resize(1160)
  await page.emulateMedia({colorScheme:'light'})
  const upload=async value=>{
    await page.setInputFiles('#rdf-file',{name:'file-specific-name.xyz',mimeType:'text/plain',buffer:Buffer.from(value)})
    await seen('#rdf-status:not(:empty)')
  }
  await open()
  await upload(new Uint8Array([255,255]))
  await fail(/UTF-8/)
  const raw='\ufeff'+text.replaceAll('\n','\r\n')
  await upload(raw)
  await page.waitForFunction(()=>document.querySelector('#rdf-text').value.includes('7.5'))
  const loaded=await post(btn('inspect'),inspect)
  assert.equal(latest(inspect).text,raw)
  assert.equal(hash(raw),loaded.source_sha256)
  await dimensions()
  const fromFile=await run()
  assert.deepEqual(fromFile.rows,own.rows)
  await save(fromFile,'file')
  await click(btn('edit'))
  await click(btn('source'))
  await page.fill('#rdf-text',frame('-.5','1')+frame('-4','1')+frame('2.5','-8'))
  await post(btn('inspect'),inspect)
  await seen('#rdf-consent')
  await dimensions()
  // Selector test only. This is still a synthetic fixture, never an MD run or an MD export.
  await page.selectOption('#rdf-kind','md')
  assert.equal(await page.inputValue('#rdf-kind'),'md')
  await page.selectOption('#rdf-kind','test')
  const translated=await run()
  assert.notEqual(translated.source_sha256,own.source_sha256)
  assert.deepEqual(translated.rows,own.rows)
  assert.deepEqual(translated.blocks,own.blocks)
  await click(btn('edit'))
  await click(btn('source'))
  await page.fill('#rdf-text',frame('8','2')+frame('1','3'))
  await post(btn('inspect'),inspect)
  await seen('#rdf-consent')
  await dimensions()
  await page.check('#rdf-consent')
  await post(btn('run'),view,422)
  await fail(/重合/)
  await page.fill('#rdf-x','12')
  await run()
  await close()
  console.log('PASS file, UTF-8, BOM/CRLF source hash, no file name or comments archived, translated hand fixture, actual overlap and recovery')

  // A subsequent real preview for this editor invalidates its old download.
  await open()
  await example()
  const original=await run()
  const replay=await fetch(base+view,{method:'POST',headers:{'Content-Type':'application/json',
    'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify({...latest(view),bins:8})})
  assert.ok(replay.ok)
  assert.notEqual((await replay.json()).preview_id,original.preview_id)
  await page.check('#rdf-share')
  await post(btn('download'),download,409)
  await fail(/核对|过期|预览|失效/)
  assert.equal(await count(btn('download')),0)
  await run()
  await page.check('#rdf-share')
  await el('#rdf-bins').evaluate(n=>{n.value='5';n.dispatchEvent(new Event('input',{bubbles:true}))})
  assert.equal(await count(btn('download')),0)
  await page.fill('#rdf-bins','4')
  await page.fill('#rdf-radius','3')
  await page.fill('#rdf-radius','4')
  assert.equal(await count('#rdf-share'),0)
  assert.ok(await el(btn('run')).isDisabled())
  await close()
  console.log('PASS real competing preview, stale download 409 without file, edit and fresh confirmation')

  // Intercept only the following boundary paths. No browser clock override.
  const once=(url,fn)=>page.route(base+url,fn,{times:1})
  await open()
  await once(inspect,r=>r.fulfill({status:413,json:{error:'测试：请缩小轨迹'}}))
  await post(btn('example'),inspect,413)
  await fail(/缩小轨迹/)
  await example()
  await once(view,r=>r.fulfill({json:{...original,box:[9,8,8]}}))
  await page.check('#rdf-consent')
  await post(btn('run'),view)
  await fail(/不符/)
  await once(view,r=>r.fulfill({json:{...original,expires_in:1}}))
  await run()
  await page.check('#rdf-share')
  await fail(/过期/)
  assert.equal(await count(btn('download')),0)
  await run()
  await once(download,r=>r.fulfill({status:200,contentType:'text/plain',body:'test'}))
  await page.check('#rdf-share')
  await click(btn('download'))
  await fail(/ZIP/)
  await close()
  console.log('PASS synthetic 413, wrong box, TTL, wrong MIME and no hidden old preview')

  const delay=async(url,node,reply)=>{
    let release
    const gate=new Promise(resolve=>{release=resolve})
    await once(url,async r=>{await gate;await r.fulfill(reply).catch(()=>{})})
    const start=calls(url).length
    await Promise.all([page.waitForRequest(base+url),el(btn(node)).evaluate(b=>{b.click();b.click()})])
    await seen('#rdf-body[aria-busy]')
    return async()=>{
      release()
      await page.waitForTimeout(120)
      assert.equal(calls(url).length,start+1)
    }
  }
  await open()
  const delayed=await delay(inspect,'example',{json:demo})
  await click(btn('stop'))
  await page.fill('#rdf-text',text)
  await delayed()
  assert.equal(await page.inputValue('#rdf-text'),text)
  assert.equal(await count('#rdf-consent'),0)
  await click(btn('example'))
  await post(btn('replace'),inspect)
  await seen('#rdf-consent')
  await run()
  await page.check('#rdf-share')
  const later=await delay(download,'download',{contentType:'application/zip',body:Buffer.from([80,75,3,4,9]),
    headers:{'content-disposition':'attachment; filename="MolWeave-periodic-rdf.zip"'}})
  await close()
  await open()
  await later()
  assert.equal(downloads.length,3)
  assert.equal(await count('#rdf-plot'),0)
  assert.equal(await page.inputValue('#rdf-text'),'')
  await close()
  assert.equal(await page.inputValue('#direction'),'LOCAL-DRAFT-MARKER')
  assert.ok(writes.every(w=>w.path.startsWith(prefix)&&!JSON.stringify(w.body).includes('LOCAL-DRAFT-MARKER')&&
    !JSON.stringify(w.body).includes('file-specific-name')))
  console.log('PASS duplicate click, cancellation, replacement and close before delayed response, draft retained')

  await page.fill('#direction','液体结构与径向分布 RDF')
  const p=await post('#generate','/projects')
  const i=p.plans.findIndex(t=>t.id==='md-liquid')
  assert.ok(i>=0)
  await click(act('focus')+'[data-i="'+i+'"]')
  await open()
  await close()
  const selected=await post(act('selectPlan'),'/select')
  assert.equal(selected.selected_plan_id,'md-liquid')
  const jobs=writes.length
  await open()
  await example()
  await run()
  await close()
  assert.ok(writes.slice(jobs).every(w=>w.path.startsWith(prefix)))
  const stored=await (await fetch(base+'/api/projects/'+p.id,{headers:{'X-MolWeave-Token':boot.token}})).json()
  assert.deepEqual(stored,selected)
  await click(act('fileTab')+'[data-i="2"]')
  assert.match(await page.innerText('[data-import]:not([hidden])'),/非周期/)
  assert.equal(downloads.length,3)
  console.log('PASS md-liquid plan and chosen route, original nonperiodic importer and project untouched')
}

module.exports.zipCheck=zipCheck
