// CPU opt-in runs four actual jobs before restarting on a new, engine-free home.
// UI-only fixtures below are marked, never used as scientific evidence.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const {setTimeout:delay}=require('node:timers/promises')
const fs=require('node:fs')
const path=require('node:path')
const end=require('./end-replay.cjs')
const descent=require('./path-descent.cjs')
const neb=require('./path-neb.cjs')
const reveal=require('./file-tools.cjs')
const replay='/api/end-replay/check',exchange='/api/end-replay/exchange'
const digest=b=>createHash('sha256').update(b).digest('hex')
const fake='合成交互夹具 · 非真实计算'

function fixture(bytes,order='BA',issue='') {
  const v=end.fixture(bytes,false,issue,order),r=v.result,p=v.descent.peak
  const available=r.matched&&r.both_positive
  const reasons=available?[]:[fake+' · '+(!r.matched?'落点配对不清':issue==='negative'?'显著负模':'低频软模')]
  v.exchange={available,reasons,frames:available?['A','peak','B'].map((role,frame)=>{
    if(frame===1) return {frame,role,step:null,sign:0,image:p.config.peak_index,energy_eh:p.energy_eh}
    const s=r.sides.find(s=>s.reference===role)
    return {frame,role,step:s.step,sign:s.sign,image:null,energy_eh:s.source_energy_eh}
  }):[]}
  return v
}

async function crossTimestamp(started) {
  // ZIP DOS timestamps have a two-second resolution.
  await delay(Math.max(0,2100-(Date.now()-started)))
  assert.ok(Date.now()-started>=2000)
}
async function sender(ctx,original) {
  const {page,el,work,type,python,env}=ctx
  if(!env.MW_WEB_XTB_PYTHON) {
    assert.equal(ctx.boot.capabilities.xtb.available,false)
    console.log(type,fake,'sender disabled')
    return {real:false}
  }
  const {begin,ready,check,press,post,starts,text}=await descent.prepareSides(ctx)
  await begin(await ready())
  await page.waitForSelector('#pd-minima,#pd-error',{timeout:640000})
  assert.equal(await el('#pd-minima').isVisible(),true,await text('#ps-neb'))
  const save=async(id,file)=>{
    const name=id==='pd'?'descent':'minima'
    assert.ok(await el('#'+id+'-save').isDisabled())
    await check('#'+id+'-share')
    const [download]=await Promise.all([page.waitForEvent('download'),press('#'+id+'-save')])
    assert.equal(download.suggestedFilename(),'MolWeave-path-'+name+'.zip')
    await download.saveAs(file)
    return fs.readFileSync(file)
  }
  const pathOf=name=>path.join(work,type+'-'+name+'.zip')
  const parent=await save('pd',pathOf('descent')),start=Date.now()
  const plan=await post('#pd-minima','/api/path-minima/prepare')
  assert.ok(plan.runnable,plan.reason)
  assert.ok(await el('#pm-start').isDisabled())
  await check('#pm-consent')
  await post('#pm-start','/api/path-minima/start')
  await page.waitForSelector('#pm-share,#pm-error',{timeout:640000})
  assert.ok(await el('#pm-share').isVisible(),await text('#ps-neb'))
  const first=await save('pm',original),again=Date.now()
  await crossTimestamp(start)
  await post('#pm-back','/api/path-descent/review')
  assert.ok(parent.equals(await save('pd',pathOf('descent-again'))))
  await crossTimestamp(again)
  await post('#pd-reopen','/api/path-minima/review')
  assert.ok(first.equals(await save('pm',pathOf('minima-again'))))
  const nested=execFileSync(python,['-B','-c',
    "import sys,zipfile;sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read('source/path-descent.zip'))",
    original],{env,maxBuffer:32*1024**2})
  assert.ok(nested.equals(parent))
  assert.equal(starts(),4)
  await page.keyboard.press('Escape')
  console.log('PASS',type,'CPU · descent and minima across ZIP time boundaries, descent (also nested)',digest(parent),'minima',digest(first))
  return {real:true}
}

function headers(source,bytes) {
  return {'Content-Type':'application/zip','Content-Disposition':'attachment; filename="MW-path.zip"',
    'Content-Length':String(bytes.length),'X-MolWeave-Source-SHA256':digest(source),'X-MolWeave-Zip-SHA256':digest(bytes)}
}

async function denied({page,base,boot,type},source) {
  const send=async(data,key,value,status)=>{
    const h={Origin:base,'X-MolWeave-Token':boot.token,'Content-Type':'application/zip',
      'X-MolWeave-Check':'confirm','X-MolWeave-Export':'confirm','X-MolWeave-SHA256':digest(data)}
    if(!value) delete h[key]
    else h[key]=value
    const res=await page.request.post(base+exchange,{headers:h,data,maxRedirects:0})
    assert.equal(res.status(),status,key)
    assert.match(res.headers()['content-type'],/^application\/json/)
    assert.ok((await res.json()).error)
    await res.dispose()
  }
  await send(source,'X-MolWeave-Export',null,422)
  await send(source,'X-MolWeave-SHA256',null,422)
  await send(source,'X-MolWeave-SHA256','0'.repeat(64),409)
  await send(source.subarray(0,-16),'X-MolWeave-Export','confirm',422)
  console.log('PASS',type,'HTTP exchange rejects missing confirmation, missing or mismatched SHA, truncated ZIP with updated SHA')
}

module.exports=async ctx=>{
  const {page,el,act,writes,boot,reopen,type,shot,resize,work,python,env}=ctx
  const original=path.join(work,type+'-minima.zip')
  if(!reopen) return sender(ctx,original)
  assert.equal(boot.capabilities.xtb.available,false)
  const {real}=reopen,source=real?fs.readFileSync(original):Buffer.from(fake)
  const hash=digest(source),exported=path.join(work,type+'-MW-path.zip')
  const press=(s,k='Enter')=>el(s).press(k)
  const text=s=>el(s).textContent()
  const seen=s=>page.waitForSelector(s)
  const none=async s=>assert.equal(await page.locator(s).count(),0,s)
  const sent=()=>writes.filter(w=>w.path===exchange).length
  const response=url=>page.waitForResponse(r=>r.url().endsWith(url)&&r.request().method()==='POST')
  const pick=bytes=>page.setInputFiles('#pr-zip',{name:'QA-SECRET.zip',mimeType:'application/zip',buffer:bytes})
  const open=async()=>{
    await reveal(page,act('pathReplay'))
    await press(act('pathReplay'))
    await press('#pr-kind-minima')
    await seen('#pr-zip:focus')
  }
  const compare=async custom=>{
    const before=sent()
    await pick(source)
    await none('#px,#pr-save')
    if(custom||!real) await page.route('**'+replay,r=>r.fulfill({json:custom||fixture(source)}),{times:1})
    await press('#pr-consent','Space')
    const [res]=await Promise.all([response(replay),press('#pr-check')])
    assert.equal(res.status(),200,res.ok()?'':await res.text())
    await seen('#pr-title:focus')
    assert.equal(sent(),before)
    assert.equal(await page.inputValue('#pr-expected'),'')
    return res.json()
  }
  const inspect=async()=>{
    const n=sent()
    await press('#px-open')
    await seen('#px-scene canvas')
    assert.equal(sent(),n)
    assert.match(await text('#px'),/GFN2-xTB.*Eh.*Gaussian 09.*6-31G.*VMD.*path\.xyz.*IRC.*SHA-256.*本机/s)
    assert.ok((await text('#px')).includes(hash))
    assert.equal(await page.locator('[data-px-frame]').count(),3)
  }
  const show=async(v,i)=>{
    const role=['A','peak','B'][i]
    const sel='[data-px-frame="'+i+'"]'
    await press(sel)
    assert.equal(await el(sel).getAttribute('aria-pressed'),'true')
    const f=v.exchange.frames[i]
    assert.equal(f.role,role)
    const isPeak=i===1
    const s=isPeak?v.descent.peak:v.result.sides.find(s=>s.reference===role)
    const body=await text(sel)
    assert.ok(body.includes('VMD '+i))
    assert.ok(body.includes((isPeak?s.energy_eh:s.source_energy_eh)+' Eh'))
    assert.ok(body.includes(isPeak?'第 '+s.config.peak_index+' / '+s.config.images:'接受步 '+s.step))
    if(!isPeak) assert.ok(body.includes(s.sign<0?'负侧':'正侧'))
    const read=await text('#px-atoms')
    for(const a of s.atoms) for(const value of [a.element+a.index,a.x,a.y,a.z]) assert.ok(read.includes(String(value)))
    assert.ok((await text('#px-read')).includes(role+'.xyz'))
    await press('#px-scene canvas','ArrowRight')
  }

  await open()
  for(const [order,issue,reason] of [['BA','negative','显著负模'],['AB','soft','低频软模'],[null,'','配对不清']]) {
    await compare(fixture(source,order,issue))
    await none('#px-save')
    assert.ok(await el('#pr-save').isVisible()&&await el('#pm-mode').isVisible())
    assert.ok((await text('#px-reason')).includes(reason))
  }
  console.log(type,fake,'blocked negative, soft, ambiguous, retained modes and SVG')
  const v=await compare()
  if(real) await denied(ctx,source)
  assert.equal(v.compared,false)
  assert.ok(v.exchange.available&&v.result.both_positive&&v.result.matched)
  await inspect()
  for(const i of [0,1,2]) await show(v,i)
  await show(v,1)
  const align=selector=>el(selector).evaluate(n=>n.scrollIntoView({block:'start'}))
  await align('#px-open')
  await shot('exchange-desktop')
  await press('#px-open')
  await page.waitForSelector('#px-scene canvas',{state:'detached'})
  await inspect()
  assert.equal(sent(),0)
  const downloads=[]
  page.on('download',d=>downloads.push(d))
  const synthetic=()=>execFileSync(python,['-B','-c',neb.makeFixture],{env,input:JSON.stringify({fake})})
  const expected=real?null:synthetic()
  const serve=(bytes,more={})=>({body:bytes,headers:{...headers(source,bytes),...more}})
  const save=async filename=>{
    const n=sent()
    if(!real) await page.route('**'+exchange,r=>r.fulfill(serve(expected)),{times:1})
    const [res,d]=await Promise.all([response(exchange),page.waitForEvent('download'),press('#px-save')])
    assert.equal(res.status(),200,res.ok()?'':await res.text())
    const req=res.request(),h=req.headers()
    assert.equal(sent(),n+1)
    assert.equal(h['x-molweave-sha256'],hash)
    assert.equal(h['x-molweave-export'],'confirm')
    assert.equal(h['x-molweave-check'],'confirm')
    assert.equal(h['content-type'],'application/zip')
    assert.ok(!JSON.stringify(h).includes('QA-SECRET'))
    if(type!=='webkit') assert.ok(req.postDataBuffer().equals(source))
    await seen('#px-save:focus')
    assert.match(await text('#px-status'),/MW-path\.zip/)
    assert.equal(d.suggestedFilename(),'MW-path.zip')
    await d.saveAs(filename)
    const data=fs.readFileSync(filename)
    assert.equal(digest(data),res.headers()['x-molweave-zip-sha256'])
    assert.equal(res.headers()['x-molweave-source-sha256'],hash)
    if(!real) assert.ok(data.equals(expected))
    return data
  }
  const archive=await save(exported)
  const firstTime=Date.now()
  if(real) execFileSync(python,['-B','-c',readZip,exported,original],{env,input:JSON.stringify(v),stdio:['pipe','inherit','inherit']})
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await resize(320)
  await show(v,2)
  await align('#px-open')
  await shot('exchange-320')
  await align('#px-read')
  await shot('exchange-save-320')
  if(real) await crossTimestamp(firstTime)
  const second=await save(path.join(work,type+'-repeat.zip'))
  assert.ok(second.equals(archive))
  assert.equal(downloads.length,2)

  // Hold a previously valid download across a user change in this window.
  for(const action of ['cancel','replace','close','kind','edit','graph','collapse']) {
    let release,begin,finish
    const held=new Promise(r=>release=r),started=new Promise(r=>begin=r),done=new Promise(r=>finish=r)
    await page.route('**'+exchange,async r=>{
      begin()
      await held
      try {await r.fulfill(serve(archive))} catch {} finally {finish()}
    },{times:1})
    const n=sent()
    await Promise.all([started,press('#px-save')])
    try {
      assert.equal(sent(),n+1)
      assert.ok(await el('#px-save').isDisabled()&&await el('#pr-save').isDisabled())
      if(action==='cancel') await press('#pr-cancel')
      if(action==='replace') await pick(Buffer.from('wrong bytes'))
      if(action==='kind') await press('#pr-kind-descent')
      if(action==='edit') await press('#pr-edit')
      if(action==='graph') await press('#pr-sides')
      if(action==='collapse') await press('#px-open')
      if(action==='close') {
        await page.keyboard.press('Escape')
        await seen(act('pathReplay')+':focus')
        await open()
      }
    } finally {release()}
    await done
    if(action==='graph'||action==='collapse') {
      await seen('#pr-save:enabled')
      assert.ok(!(await text('#px-status')))
      if(action==='graph') await seen('#pd-frame')
    } else await none('#px,#pr-save,#pm-mode,#pr-sha')
    assert.equal(downloads.length,2)
    if(action==='kind') await press('#pr-kind-minima')
    await compare(v)
    await inspect()
  }
  for(const [key,value] of [['X-MolWeave-Source-SHA256','0'.repeat(64)],['X-MolWeave-Zip-SHA256','0'.repeat(64)],
    ['Content-Disposition','attachment; filename="wrong.zip"'],['Content-Type','text/html'],['body',Buffer.alloc(64)]]) {
    const bad=key==='body'?serve(value):serve(archive,{[key]:value})
    await page.route('**'+exchange,r=>r.fulfill(bad),{times:1})
    await press('#px-save')
    await seen('#pr-error:focus')
    assert.match(await text('#pr-error'),/未导出三点/)
    await none('#px,#pr-save,#pm-mode')
    assert.equal(downloads.length,2)
    await compare(v)
    await inspect()
  }
  await page.route('**'+exchange,r=>r.fulfill({status:409,json:{error:'同一原包需重新核对。'}}),{times:1})
  await press('#px-save')
  await seen('#pr-error:focus')
  assert.match(await text('#pr-error'),/同一原包/)
  await none('#px,#pr-save')
  await compare()
  await inspect()
  assert.ok((await save(path.join(work,type+'-recovery.zip'))).equals(archive))
  assert.equal(downloads.length,3)
  await press('#pr-clear')
  await none('#px,#pr-sha,#pr-save')
  await page.keyboard.press('Escape')
  await seen(act('pathReplay')+':focus')
  assert.ok(writes.every(w=>[replay,exchange].includes(w.path)))
  console.log('PASS',type,real?'CPU → cold receiver / '+v.result.assignment:fake,
    'three frames, two hashes, identical re-export, cancellation and recovery, 320px dark keyboard')
}
module.exports.fixture=fixture
module.exports.headers=headers

const readZip=String.raw`
import csv, hashlib, io, json, sys, zipfile
from pathlib import Path
def sha(b): return hashlib.sha256(b).hexdigest()
v=json.load(sys.stdin)
source=Path(sys.argv[2]).read_bytes()
assert sha(source)==v['sha256']
def check_metadata(z):
    assert z.namelist()==sorted(z.namelist())
    for e in z.infolist():
        assert e.date_time==(1980,1,1,0,0,0)
        assert e.create_system==3 and (e.external_attr>>16)==0o100644
with zipfile.ZipFile(io.BytesIO(source)) as original:
    check_metadata(original)
    with zipfile.ZipFile(io.BytesIO(original.read('source/path-descent.zip'))) as parent:
        check_metadata(parent)
with zipfile.ZipFile(sys.argv[1]) as z:
    check_metadata(z)
    names=z.namelist()
    assert len(names)==len(set(names))==20 and not z.testzip()
    sums={k:h for h,k in (s.split('  ',1) for s in z.read('SHA256SUMS').decode().splitlines())}
    assert sums=={name:sha(z.read(name)) for name in names if name!='SHA256SUMS'}
    assert {'README.txt','NOTICE','LICENSE','path.xyz','view.tcl','manifest.json','frames.csv','frames.json'}<=set(names)
    assert not any(k.endswith(('.html','.zip','.log','.out')) for k in names)
    assert all(b'QA-SECRET' not in z.read(k) and b'task_id' not in z.read(k) for k in names)
    doc=json.loads(z.read('frames.json'))
    src=doc['source']
    assert src['minima_zip_sha256']==sha(source) and src['descent_zip_sha256']==v['descent']['sha256']
    assert src['assignment']==v['result']['assignment']
    assert doc['frame_index_base']==0 and doc['atom_index_base']==doc['image_index_base']==1
    assert doc['coordinate_unit']=='Angstrom' and doc['energy_unit']=='Eh'
    manifest=json.loads(z.read('manifest.json'))
    assert manifest['kind']=='path-exchange'
    assert all(manifest[k]==src[k] for k in ('minima_zip_sha256','descent_zip_sha256','assignment'))
    table=list(csv.DictReader(io.StringIO(z.read('frames.csv').decode('utf-8-sig'))))
    assert len(doc['frames'])==len(table)==3
    trajectory=b''
    for i,role in enumerate(('A','peak','B')):
        point=doc['frames'][i]
        assert point['role']==role and point['frame']==i
        assert all(table[i][k]==('' if point[k] is None else str(point[k]))
                   for k in ('title','frame','role','sign','step','image','energy_eh'))
        assert all(point[k]==x for k,x in v['exchange']['frames'][i].items())
        if i==1:
            p=v['descent']['peak']
            assert p['candidate'] and point['image']==p['config']['peak_index']
            assert p['atoms']==v['descent']['neb']['frames'][point['image']-1]['atoms']
        else:
            j=src['assignment'].index(role)
            p=v['descent']['result']['sides'][j]['trajectory'][-1]
            assert point['sign']==2*j-1 and point['step']==p['step']
        assert point['energy_eh']==p['energy_eh']
        xyz=z.read(role+'.xyz')
        trajectory+=xyz
        rows=xyz.decode('ascii').splitlines()
        assert int(rows[0])==len(rows)-2==len(p['atoms'])
        for a,row in zip(p['atoms'],rows[2:]):
            atom,*coords=row.split()
            assert atom==a['element'] and list(map(float,coords))==[a[k] for k in 'xyz']
        gjf=z.read(role+'.gjf')
        assert point['xyz_sha256']==sha(xyz) and point['gjf_sha256']==sha(gjf)
        title=point['title']
        assert sha(source)[:24] in title and sha(xyz)[:20] in title
        assert gjf.decode('ascii').splitlines()==['#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D','',title,'','0 1',*rows[2:],'']
    assert z.read('path.xyz')==trajectory
    tcl=z.read('view.tcl').decode('ascii')
    assert 'path.xyz' in tcl and 'mol new' in tcl and 'exec ' not in tcl and 'http' not in tcl
    print('PASS actual MW-path.zip',len(names),'members; all accepted geometries, center, assignments, GJF, XYZ, summaries',sha(Path(sys.argv[1]).read_bytes()))
`
