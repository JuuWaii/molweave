// Hand-built non-equilibrium inert-atom fixtures, not an MD run.
const smallXYZ=[0,8].map(translate=>[
  '5','LOCAL-COMMENT-MARKER',
  'Ar '+translate+' 0 0',
  'Ne '+(translate+1)+' 0 0',
  'Ne '+(translate+2)+' 0 0',
  'Ne '+(translate+4)+' '+(translate-4)+' 0',
  'Ne '+(translate-8)+' '+(translate+8)+' 0.999999999999'
].join('\n')+'\n').join('')
// > one table page. Sorted by input row here, but distances are deliberately not monotonic.
const largeXYZ=[0,1].map(i=>[
  '101','LOCAL-COMMENT-MARKER','Ar 0 0 0',
  ...Array.from({length:100},(_,n)=>'Ne '+((100-n)/20)+' '+i+' 0')
].join('\n')+'\n').join('')
// Verify unzipped bytes independently of the workbench renderer.
// This does not execute Tcl or require VMD.
const checkZip=`import csv, hashlib, io, json, sys, zipfile
from xml.etree import ElementTree as ET
v=json.load(sys.stdin)
d=v["detail"]
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    names=set(z.namelist())
    assert {'neighbors.xyz','neighbors.json','neighbors.svg','view.tcl','README.txt','neighbors.csv',
            'frames.csv','manifest.json','SHA256SUMS','LICENSE','NOTICE'}<=names
    assert not {'trajectory.xyz','rdf.json'}&names
    for line in z.read("SHA256SUMS").decode().splitlines():
        digest,name=line.split(None,1)
        assert hashlib.sha256(z.read(name.lstrip("*"))).hexdigest()==digest
    assert json.loads(z.read("manifest.json"))["kind"]=="rdf-neighbors"
    j=json.loads(z.read("neighbors.json"))
    for key,val in d.items():
        if key not in ("detail_id","preview_id","expires_in"):
            assert j[key]==val,key
    assert j["rdf_row"]==v["view"]["rows"][d["shell"]-1]
    xyz=z.read("neighbors.xyz")
    assert j["snapshot_sha256"]==hashlib.sha256(xyz).hexdigest()
    lines=xyz.decode("ascii").splitlines()
    assert int(lines[0])==len(lines)-2==d["cumulative"]+1
    assert lines[2].split()[0]==d["center"] and [float(x) for x in lines[2].split()[1:]]==[0,0,0]
    tcl=z.read("view.tcl").decode("ascii")
    assert "neighbors.xyz" in tcl and "autobonds off" in tcl and "exec " not in tcl
    assert ET.fromstring(z.read("neighbors.svg")).tag.endswith("svg")
    csvrows=lambda k:list(csv.DictReader(io.StringIO(z.read(k+".csv").decode("utf-8-sig"))))
    rows=csvrows("neighbors")
    field=lambda v:"" if v is None else str(v)
    assert len(rows)==1+len(d["members"])
    assert rows[0]["region"]=="center" and rows[0]["row"]==str(d["center_row"])
    assert rows[0]["id"]==field(d["center_id"]) and rows[0]["vmd_index"]=="0"
    for row,m in zip(rows[1:],d["members"]):
        for k in ("row","id","symbol","region","local_row"):
            assert row[k]==field(m[k]),k
        assert [float(row["d"+x+"_A"]) for x in "xyz"]==m["delta"]
        assert [int(row[x]) for x in "hkl"]==m["shift"]
        assert float(row["distance_A"])==m["distance"]
        local=m["local_row"]
        if local is not None:
            symbol,*vec=lines[local+1].split()
            assert symbol==m["symbol"] and list(map(float,vec))==m["delta"]
            assert int(row["vmd_index"])==local-1
        else:
            assert not row["vmd_index"]
    assert csvrows("frames")==[{k:field(val) for k,val in f.items()} for f in d["frames"]]
    if d["step"] is not None:
        receipt=json.loads(z.read("dump.json"))
        assert receipt["selected_steps"]==[f["step"] for f in d["frames"]]
        assert receipt["source_sha256"]==j["source_sha256"]
    else:
        assert "dump.json" not in names
    for file in names:
        assert not any(item.encode() in z.read(file) for item in v["secret"])
`
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const revealFileTool=require('./file-tools.cjs')
module.exports=async({page,el,click,shot,resize,post,latest,writes,act,base,boot,type,python,env,work,reopen})=>{
  const prefix='/api/periodic-rdf/',inspect=prefix+'inspect',view=prefix+'view'
  const entry=act('periodicRdfOpen')
  const btn=id=>'[data-rdf="'+id+'"]'
  const press=(s,key='Enter')=>el(s).press(key)
  const seen=s=>page.waitForSelector(s)
  const count=s=>page.locator(s).count()
  const requests=url=>writes.filter(w=>w.path===url).length
  const val=id=>page.inputValue('#rdf-'+id)
  const choose=(id,value)=>page.selectOption('#rdf-'+id,value)
  const set=(id,value)=>page.fill('#rdf-'+id,value)
  const downloads=[]
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  async function open(dump=false) {
    await revealFileTool(page,entry)
    await press(entry)
    await seen('#rdf-text')
    assert.equal(await val('text'),'')
    if(dump) await press(btn('dump'),'Space')
  }
  async function close() {
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.equal(await count('#rdf-root'),0)
    assert.equal(await count(entry+':focus'),1)
  }
  async function example(dump=false) {
    await open(dump)
    await post(btn('example'),inspect)
    await seen('#rdf-consent')
  }
  async function run() {
    await press('#rdf-consent','Space')
    const v=await post(btn('run'),view)
    await seen('#rdf-plot svg')
    return v
  }
  async function plain(xyz,length,file=false) {
    await open()
    if(file) {
      const [picker]=await Promise.all([page.waitForEvent('filechooser'),press(btn('file'))])
      await picker.setFiles({name:'long-synthetic.xyz',mimeType:'text/plain',buffer:Buffer.from(xyz)})
      await page.waitForFunction(()=>document.querySelector('#rdf-text').value.length>0)
      assert.equal(await val('text'),xyz)
    } else await set('text',xyz)
    await post(btn('inspect'),inspect)
    await seen('#rdf-consent')
    for(const [id,value] of [['kind','test'],['a','Ar'],['b','Ne']]) await choose(id,value)
    for(const id of ['x','y','z']) await set(id,String(length))
    await set('radius','4')
    await set('bins','4')
    return run()
  }

  const download=prefix+'download'
  const summary='#rdf-neighbors>summary'
  const button=id=>'[data-rn="'+id+'"]'
  const expand=()=>press(summary,'Space')
  const share=()=>press('#rn-share','Space')
  const slider=key=>press('#rn-slider',key)
  const privatePost=body=>fetch(base+download,{method:'POST',headers:{'Content-Type':'application/json',
    'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(body)})
  async function inspectDetail(action) {
    const [r]=await Promise.all([
      page.waitForResponse(x=>x.url()===base+view&&x.request().method()==='POST'&&x.request().postDataJSON().detail),
      action()
    ])
    const d=await r.json()
    assert.equal(r.status(),200,d.error)
    await seen('#rn-ready:not([hidden]),#rn-status.rdf-error')
    assert.equal(await page.innerText('#rn-status'),'')
    assert.equal(await page.inputValue('#rn-frame'),String(d.frame))
    assert.equal(await page.inputValue('#rn-shell'),String(d.shell))
    assert.equal(await val('shell'),String(d.shell))
    assert.equal(await page.inputValue('#rn-center'),String(d.center_row))
    assert.ok(!await page.isChecked('#rn-share'))
    assert.ok(await el(button('download')).isDisabled())
    return d
  }
  async function layout(tag,selector='#rdf-neighbors') {
    await el(selector).evaluate(x=>x.scrollIntoView({block:'start'}))
    await shot('rn-'+tag)
    assert.deepEqual(await page.evaluate(()=>[...document.querySelectorAll(
      '#rdf-neighbors,#rn-ready,#rn-panel,#rn-chart,#rn-read,#rn-table,.rn-members,.rn-tools,.rn-delivery'
    )].filter(x=>x.scrollWidth>x.clientWidth+1).map(x=>[x.id||x.className,x.clientWidth,x.scrollWidth])),[])
  }
  async function save(v,d,tag) {
    assert.ok(!await page.isChecked('#rdf-share'))
    await share()
    assert.ok(await el(btn('download')).isDisabled())
    await share()
    assert.ok(await el(button('download')).isDisabled())
    await share()
    const [item]=await Promise.all([page.waitForEvent('download'),press(button('download'))])
    assert.equal(item.suggestedFilename(),'MolWeave-rdf-neighbors.zip')
    const file=path.join(work,type+'-rn-'+tag+'.zip')
    await item.saveAs(file)
    const q=latest(download)
    assert.deepEqual(q.detail,{frame:d.frame,shell:d.shell,center_row:d.center_row})
    assert.equal(q.preview_id,v.preview_id)
    assert.equal(q.detail_id,d.detail_id)
    assert.equal(q.include_coordinates,true)
    assert.ok(!await page.isChecked('#rn-share'))
    assert.ok(await el(button('download')).isDisabled())
    const secret=['LOCAL-COMMENT-MARKER','LOCAL-DRAFT-MARKER','ITEM: TIMESTEP',boot.token,q.editor,v.preview_id,d.detail_id]
    execFileSync(python,['-B','-c',checkZip,file],{env,input:JSON.stringify({view:v,detail:d,secret})})
    return q
  }
  if(reopen) {
    assert.equal((await privatePost(reopen)).status,409)
    await example()
    const fresh=await run()
    assert.notEqual(fresh.preview_id,reopen.preview_id)
    assert.equal(await count('#rn-share'),0)
    await inspectDetail(expand)
    await share()
    await page.route(base+download,r=>r.continue({headers:{...r.request().headers(),
      'x-molweave-token':'synthetic-expired-session'}}),{times:1})
    await post(button('download'),download,403)
    await seen('#rdf-status.rdf-error')
    assert.match(await page.innerText('#rdf-status'),/会话已失效/)
    assert.equal(await count('#rn-ready'),0)
    assert.equal(downloads.length,0)
    await close()
    console.log('PASS service restart, stale preview 409 and invalid session 403, no unexpected download')
    return
  }

  await page.fill('#direction','LOCAL-DRAFT-MARKER')
  await example()
  const v=await run()
  const original=latest(view),before=requests(view)
  await press('#rdf-shell','ArrowRight')
  assert.equal(requests(view),before)
  assert.equal(await count('#rn-share'),0)
  assert.match(await page.innerText(summary),/第 2 壳/)
  const d=await inspectDetail(expand)
  assert.deepEqual(latest(view),{...original,preview_id:v.preview_id,detail:{frame:1,shell:2}})
  assert.deepEqual(d.frames.map(f=>[f.count,f.cumulative]),[[1,1],[0,0],[1,1],[0,1]])
  assert.deepEqual([d.lo,d.hi,d.count,d.cumulative,d.mean],[1,2,1,1,.75])
  assert.deepEqual(d.members[0],{row:2,id:null,local_row:2,symbol:'Ne',distance:1,shift:[-1,0,0],
    delta:[-1,0,0],half:[false,false,false],region:'shell'})
  assert.equal(d.members[1].region,'outside')
  assert.match(await page.innerText('#rn-table'),/X −1/)
  assert.match(await page.innerText('#rn-read'),/0\.75/)
  await layout('xyz')
  const old=await save(v,d,'xyz')
  await share()
  const empty=await inspectDetail(()=>slider('ArrowRight'))
  assert.equal(empty.frame,2)
  assert.deepEqual(empty.members.map(m=>[m.distance,m.region,m.local_row]),[[2,'outside',null],[4,'outside',null]])
  assert.match(await page.innerText('#rn-table'),/半盒 X 平局/)
  assert.equal((await privatePost(old)).status,409)
  await page.selectOption('#rn-kind','shell')
  assert.match(await page.innerText('#rn-table'),/没有目标/)
  await save(v,empty,'empty')
  await page.selectOption('#rn-kind','all')
  const third=await inspectDetail(()=>press('#rdf-shell','ArrowRight'))
  assert.deepEqual([third.frame,third.shell,third.count],[2,3,1])
  const final=await inspectDetail(async()=>{
    const svg=el('#rn-chart svg')
    await svg.scrollIntoViewIfNeeded()
    const box=await svg.boundingBox()
    await page.mouse.click(box.x+box.width*.9,box.y+box.height*.5)
  })
  assert.deepEqual([final.frame,final.count,final.cumulative],[4,1,2])
  await share()
  await press(summary)
  await page.waitForSelector('#rn-share',{state:'detached'})
  await page.check('#rdf-share')
  const [full]=await Promise.all([page.waitForEvent('download'),press(btn('download'))])
  const archive=path.join(work,type+'-rn-full.zip')
  await full.saveAs(archive)
  assert.deepEqual(latest(download),{...original,preview_id:v.preview_id,include_coordinates:true})
  execFileSync(python,['-B','-c',require('./periodic-rdf.cjs').zipCheck,archive],
    {env,input:JSON.stringify({view:v,secret:[boot.token,old.detail_id,v.preview_id,original.editor]})})
  await close()
  console.log('PASS lazy opening, linked chart/shell/slider, half-box and exact bounds, separate empty, local and full ZIPs')

  await example()
  await choose('a','Ne')
  await run()
  await press('#rdf-shell','End')
  const pair=await inspectDetail(expand)
  assert.deepEqual(pair.centers,[{row:2,id:null},{row:3,id:null}])
  assert.equal(pair.members.length,1)
  assert.deepEqual(pair.members[0].delta,[-4,0,0])
  assert.equal(pair.members[0].region,'outside')
  await share()
  const rev=await inspectDetail(()=>page.selectOption('#rn-center','3'))
  assert.deepEqual([rev.center_row,rev.members[0].row],[3,2])
  assert.deepEqual(rev.members[0].delta,[4,0,0])
  await close()
  const precise=await plain(smallXYZ,8)
  await press('#rdf-shell','ArrowRight')
  const edge=await inspectDetail(expand)
  assert.deepEqual(edge.members.map(m=>[m.row,m.region]),[[5,'inner'],[2,'shell'],[3,'outside'],[4,'outside']])
  assert.deepEqual(edge.members[3].half,[true,true,false])
  const calls=requests(view)
  await press('#rn-precise','Space')
  assert.match(await page.innerText('#rn-table'),/0\.999999999999/)
  await page.selectOption('#rn-kind','image')
  assert.equal(await count('.rn-members tbody tr'),1)
  assert.match(await page.innerText('#rn-table'),/X \+1，Y −1/)
  assert.equal(requests(view),calls)
  await save(precise,edge,'boundary')
  const translated=await inspectDetail(()=>slider('End'))
  assert.equal(translated.frame,2)
  assert.deepEqual(translated.members.map(m=>[m.distance,m.region]),edge.members.map(m=>[m.distance,m.region]))
  assert.deepEqual(translated.members[3].delta,[4,4,0])
  await close()
  console.log('PASS same element and directed reversal, two frames, translations, 12-place precision and exact boundary ZIP')

  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await example(true)
  await run()
  await press('#rdf-shell','ArrowRight')
  const zero=await inspectDetail(expand)
  assert.equal(zero.step,0)
  assert.match(await page.innerText('#rn-title'),/步 0/)
  assert.deepEqual(zero.members.map(m=>m.id),[23,92])
  await share()
  await press(btn('edit'))
  assert.equal(await count('#rn-share'),0)
  assert.ok(!await page.isChecked('#rdf-consent'))
  await press(btn('skip'))
  await set('last','3')
  const sampled=await run()
  assert.deepEqual([sampled.dump.first,sampled.dump.last],[2,3])
  await press('#rdf-shell','ArrowRight')
  const subset=await inspectDetail(expand)
  assert.deepEqual(subset.frames.map(f=>[f.frame,f.step]),[[2,100],[3,200]])
  assert.deepEqual([subset.center_row,subset.center_id,subset.frame,subset.step],[1,11,2,100])
  assert.match(await page.innerText('#rn-title'),/原帧 2 · 步 100/)
  const selected=await inspectDetail(()=>slider('End'))
  assert.deepEqual([selected.frame,selected.step],[3,200])
  assert.deepEqual(selected.members.map(m=>[m.row,m.id,m.distance,m.local_row]),[[2,23,1.5,2],[3,92,2,null]])
  assert.match(await page.innerText('#rn-table'),/ID 23 · 行 2/)
  await layout('dump-320')
  await layout('members-320','#rn-table')
  await save(sampled,selected,'dump')
  const n=requests(view)
  for(const [id,value,match] of [['frame','1',/原帧/],['shell','5',/壳号/]]) {
    await page.fill('#rn-'+id,value)
    await seen('#rn-status.rdf-error')
    assert.match(await page.innerText('#rn-status'),match)
    assert.equal(await count('.rn-members'),0)
    assert.ok(!await page.isChecked('#rn-share'))
  }
  assert.equal(requests(view),n)
  await page.fill('#rn-frame','3')
  const moved=await inspectDetail(()=>page.fill('#rn-shell','3'))
  assert.equal(moved.members[1].region,'shell')
  assert.equal(moved.members[0].region,'inner')
  await close()
  assert.equal(await page.inputValue('#direction'),'LOCAL-DRAFT-MARKER')
  console.log('PASS dark 320px, step zero, original dump rows, stable IDs, two selected frames, invalid inputs, verified ZIP')

  await resize(720)
  const many=await plain(largeXYZ,12)
  const manyRows=await inspectDetail(expand)
  assert.equal(manyRows.members.length,100)
  assert.equal(await count('.rn-members tbody tr'),8)
  await layout('paging','#rn-table')
  const first=await page.innerText('.rn-members th[scope="row"]')
  assert.match(first,/101/)
  for(let i=0;i<12;i++) await press(button('next'))
  assert.equal(await count('.rn-members tbody tr'),4)
  assert.match(await page.innerText('#rn-table'),/13 \/ 13/)
  assert.equal(await count(button('prev')+':focus'),1)
  await press(button('prev'))
  assert.match(await page.innerText('#rn-table'),/12 \/ 13/)
  await page.selectOption('#rn-kind','image')
  assert.match(await page.innerText('#rn-table'),/0 \/ 100/)
  await save(many,manyRows,'all-targets')
  await close()
  console.log('PASS paging, keyboard focus, filtered view with complete all-target export')

  await resize(1100)
  await page.emulateMedia({colorScheme:'light'})
  await example(true)
  const live=await run()
  const firstRead=await inspectDetail(expand)
  const retry=()=>press(button('retry'))
  const once=(url,fn)=>page.route(base+url,fn,{times:1})
  async function failed(re) {
    await seen('#rn-status.rdf-error')
    assert.match(await page.innerText('#rn-status'),re)
    assert.ok(!await page.isChecked('#rn-share'))
    assert.ok(await el(button('download')).isDisabled())
    assert.equal(await count('.rn-members'),0)
  }
  // Replacing a detail (even with the same source and shell) must revoke
  // its child token independently of the main RDF ticket.
  const replace=await fetch(base+view,{method:'POST',headers:{'Content-Type':'application/json',
    'X-MolWeave-Token':boot.token,Origin:base},body:JSON.stringify(latest(view))})
  assert.equal(replace.status,200)
  assert.notEqual((await replace.json()).detail_id,firstRead.detail_id)
  const allowed=downloads.length
  await share()
  await post(button('download'),download,409)
  await failed(/重新确认/)
  await layout('recovery')
  const fixed=await inspectDetail(retry)
  assert.equal(fixed.preview_id,live.preview_id)
  assert.notEqual(fixed.detail_id,firstRead.detail_id)
  assert.equal(downloads.length,allowed)

  // Fault injection only: wrong step despite a plausible ID, shortened
  // local clock, delayed replies, invalid binary and a double click.
  await once(view,r=>r.fulfill({json:{...fixed,frame:2,step:0}}))
  await slider('ArrowRight')
  await failed(/不符/)
  await once(view,r=>r.fulfill({json:{...fixed,expires_in:1}}))
  await inspectDetail(()=>slider('Home'))
  await share()
  await failed(/过期/)
  await inspectDetail(retry)
  await once(download,r=>r.fulfill({headers:{'content-type':'application/zip',
    'content-disposition':'attachment; filename="MolWeave-rdf-neighbors.zip"'},body:'not-a-zip'}))
  await share()
  await press(button('download'))
  await failed(/ZIP|复核包/)
  await inspectDetail(retry)
  assert.equal(downloads.length,allowed)
  console.log('PASS actual stale child 409, recovery, simulated wrong step, short TTL and invalid ZIP')

  async function hold(url,action) {
    let release,finish
    const gate=new Promise(resolve=>{release=resolve})
    const done=new Promise(resolve=>{finish=resolve})
    await once(url,async r=>{
      await gate
      if(url===view) await r.fulfill({json:fixed}).catch(()=>{})
      else await r.fulfill({headers:{'content-type':'application/zip',
        'content-disposition':'attachment; filename="MolWeave-rdf-neighbors.zip"'},
        body:require('node:fs').readFileSync(path.join(work,type+'-rn-dump.zip'))}).catch(()=>{})
      finish()
    })
    await Promise.all([page.waitForRequest(base+url),action()])
    return async()=>{release();await done}
  }
  const release=await hold(view,()=>slider('End'))
  await seen('#rn-progress')
  const beforeQueue=requests(view)
  await page.fill('#rn-frame','2')
  await page.fill('#rn-frame','3')
  await page.waitForTimeout(240)
  assert.equal(requests(view),beforeQueue)
  await release()
  await seen('#rn-ready:not([hidden])')
  assert.equal(requests(view),beforeQueue+1)
  assert.equal(latest(view).detail.frame,3)
  assert.match(await page.innerText('#rn-title'),/原帧 3 · 步 200/)

  const beforeDownload=requests(download)
  await share()
  const finishDownload=await hold(download,()=>el(button('download')).evaluate(b=>{b.click();b.click()}))
  await press(button('stop'))
  await seen(button('retry'))
  await finishDownload()
  assert.equal(requests(download),beforeDownload+1)
  assert.equal(await count('.rn-members'),0)
  await inspectDetail(retry)
  await share()
  const late=await hold(download,()=>press(button('download')))
  await page.fill('#rn-shell','2')
  await late()
  await seen('#rn-ready:not([hidden])')
  assert.equal(await val('shell'),'2')
  assert.ok(!await page.isChecked('#rn-share'))
  assert.equal(downloads.length,allowed)
  await share()
  const untouched=requests(download)
  await el('#rn-frame').evaluate(node=>{node.value='2'})
  await press(button('download'))
  await failed(/不符/)
  assert.equal(requests(download),untouched)
  await inspectDetail(retry)

  const finishView=await hold(view,()=>slider('End'))
  await click(btn('edit'))
  await click(btn('source'))
  await press(btn('xyz'))
  await set('text','fresh XYZ draft')
  await finishView()
  await page.waitForTimeout(120)
  assert.equal(await count('#rdf-neighbors'),0)
  assert.equal(await val('text'),'fresh XYZ draft')
  assert.equal(downloads.length,allowed)
  await close()
  await example(true)
  await run()
  await inspectDetail(expand)
  await share()
  const initial=requests(download)
  await el('#rdf-type-1').evaluate(node=>{node.value='Ar'})
  await press(button('download'))
  await seen('#rdf-status.rdf-error')
  assert.equal(await count('#rn-share'),0)
  assert.ok(!await page.isChecked('#rdf-consent'))
  assert.equal(requests(download),initial)
  await close()
  assert.equal(await page.inputValue('#direction'),'LOCAL-DRAFT-MARKER')
  assert.ok(writes.every(w=>w.path.startsWith(prefix)&&!JSON.stringify(w.body).includes('LOCAL-DRAFT-MARKER')))
  console.log('PASS serialized coalescing, aborted or obsolete downloads, duplicate click, delayed answer, mapping and draft guards')
  // Issue a fresh, demonstrably downloadable ticket at the end so the
  // replay check can isolate a real service restart from earlier edits.
  const longXYZ=Array.from({length:2000},(_,i)=>
    '2\nLOCAL-COMMENT-MARKER\nAr 0 0 0\nNe '+(i%2?'3.999999999999':'4')+' 0 0\n').join('')
  await plain(longXYZ,8,true)
  await press(btn('edit'))
  await set('bins','500')
  const long=await run()
  await inspectDetail(expand)
  await inspectDetail(()=>page.fill('#rn-shell','500'))
  const last=await inspectDetail(()=>slider('End'))
  assert.deepEqual([last.frame,last.shell,last.count,last.mean],[2000,500,1,.5])
  assert.equal(last.frames.length,2000)
  await press('#rn-precise','Space')
  assert.match(await page.innerText('#rn-table'),/3\.999999999999/)
  assert.match(await page.innerText('#rn-table'),/VMD 1/)
  await layout('long')
  const readBack=await inspectDetail(async()=>{
    const svg=el('#rn-chart svg')
    await svg.scrollIntoViewIfNeeded()
    const box=await svg.boundingBox()
    await page.mouse.click(box.x+box.width*.01,box.y+box.height*.5)
  })
  assert.deepEqual([readBack.frame,readBack.count],[1951,0])
  const replay=await save(long,await inspectDetail(()=>slider('End')),'long')
  await close()
  console.log('PASS 2000 original frames, 500 shells, exact last frame and complete count history')
  return replay
}
