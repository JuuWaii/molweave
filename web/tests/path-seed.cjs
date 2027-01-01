// Real loopback requests. No solver. Synthetic xTB records are added only on restart.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const reveal=require('./file-tools.cjs')
const url='/api/path-seed/'
const seed=String.raw`
import json, os, sys
sys.path.insert(0,'tests/compute')
from xtb_thermo_fixture import seed
from molweave.storage import Store
from molweave.path_geometry import EXAMPLE
store=Store(os.environ['MOLWEAVE_HOME'])
print(json.dumps([seed(store, xyz=text) for text in EXAMPLE]))
`
let projects
module.exports=async ctx=>{
  const {page,el,go,wait,shot,resize,latest,writes,act,type,work,python,env,reopen,boot,base}=ctx
  const press=(s,k='Enter')=>el(s).press(k)
  const seen=s=>page.waitForSelector(s)
  const text=s=>el(s).textContent()
  const count=s=>page.locator(s).count()
  const resp=(action,id)=>page.waitForResponse(r=>r.url().endsWith(action)&&r.request().method()==='POST'&&
    (!id||r.request().postDataJSON()?.preview_id===id))
  const api=(action,data)=>page.request.post(base+url+action,{headers:{Origin:base,'X-MolWeave-Token':boot.token},data,maxRedirects:0})
  const post=async(source,action,status=200)=>{
    const [r]=await Promise.all([resp(action),press(source)])
    const body=await r.json()
    assert.equal(r.status(),status,body.error||action)
    return body
  }
  const inspect=async(source='#ps-example')=>{
    const v=await post(source,url+'inspect')
    await seen('#ps-setup')
    assert.equal(await count('#ps-ids button'),v.atoms_count)
    assert.ok((await text('#ps-setup')).includes(v.a.geometry_sha256))
    assert.ok((await text('#ps-setup')).includes(v.b.geometry_sha256))
    return v
  }
  const consent=async()=>{
    assert.ok(await el('#ps-preview').isDisabled())
    await press('#ps-map','Space')
    assert.ok(await el('#ps-preview').isDisabled())
    await press('#ps-state','Space')
    assert.ok(await el('#ps-preview').isEnabled(),await text('#ps-axis-note'))
  }
  const preview=async(ready=true)=>{
    const v=await post('#ps-preview',url+'preview')
    assert.equal(v.ready,ready,JSON.stringify(v.frames.map(f=>f.risks)))
    await seen('#ps-frame')
    assert.equal(await count('.ps-track button'),v.images)
    assert.equal(await count('#ps-confirm'),Number(ready))
    assert.equal(await count('#ps-download'),Number(ready))
    return v
  }
  const permission=v=>({input:latest(url+'preview'),preview_id:v.preview_id,confirmed:true})
  const save=async v=>{
    assert.ok(await el('#ps-download').isDisabled())
    await press('#ps-confirm','Space')
    const [dl,r]=await Promise.all([page.waitForEvent('download'),resp(url+'download'),press('#ps-download')])
    assert.equal(r.status(),200)
    assert.deepEqual(r.request().postDataJSON(),permission(v))
    assert.equal(dl.suggestedFilename(),'MolWeave-path-seed.zip')
    const out=path.join(work,type+'-path-'+v.kind+'.zip')
    await dl.saveAs(out)
    execFileSync(python,['-B','-c',readZip,out],{env,input:JSON.stringify(v)})
    await seen('#ps-download:disabled')
    assert.equal((await api('download',permission(v))).status(),409)
  }
  const revoke=async(v,action)=>{
    const [r]=await Promise.all([resp(url+'revoke',v.preview_id),action()])
    assert.equal(r.status(),200)
    assert.deepEqual(await r.json(),{revoked:true})
    assert.equal((await api('download',permission(v))).status(),409)
  }
  const slots=()=>page.locator('[data-ps-slot]').evaluateAll(xs=>xs.map(x=>Number(x.value)))
  const selectTurn=async()=>{
    await page.selectOption('#ps-method','arc')
    await press('#ps-pick')
    for(const i of [4,1,3,5]) await press(`#ps-ids [data-ps-atom="${i}"]`)
    assert.deepEqual(await slots(),[4,1,3,5])
    assert.match(await text('#ps-axis-note'),/C1 → O3.*O3、H5/)
  }
  const open=async()=>{
    await reveal(page,act('pathSeed'))
    await press(act('pathSeed'))
    await seen('#ps-example:focus')
  }

  if(reopen) {
    assert.equal((await api('download',reopen)).status(),409)
    const [a,b]=projects
    const get=async x=>(await page.request.get(base+'/api/projects/'+x.id)).json()
    const before=await Promise.all(projects.map(get))
    await press(act('history'))
    await page.fill('#choice-search','#'+a.id.slice(0,8))
    await press(act('open')+'[data-project="'+a.id+'"]')
    await wait()
    await page.waitForSelector('dialog',{state:'hidden'})
    await go(3)
    await press(act('xtbThermoOpen'))
    await page.fill('#xt-sigma','1')
    await press(act('xtbPairOpen'))
    await page.locator(act('xtbPairChoose')).filter({hasText:b.run_id}).press('Enter')
    await page.fill('#xp-sigma','1')
    const pair='/xtb/frequencies/thermo-pair/'
    const thermo=await post(act('xtbPairPreview'),pair+'preview')
    assert.ok(thermo.ready)
    const [r,v]=await Promise.all([resp(pair+'revoke',thermo.preview_id),inspect(act('xtbPathOpen'))])
    assert.equal(r.status(),200)
    assert.equal(await count('#xt'),0)
    assert.deepEqual(latest(url+'inspect'),{source:{kind:'xtb',project_id:a.id,query:latest(pair+'preview')}})
    for(const side of ['a','b']) assert.equal(v.archive_sha256[side].geometry_sha256,thermo[side].source.geometry_sha256)
    await selectTurn()
    await consent()
    const path=await preview()
    assert.equal(path.kind,'xtb')
    await save(path)
    await page.keyboard.press('Escape')
    await seen(act('xtbThermoOpen')+':focus')
    assert.deepEqual(await Promise.all(projects.map(get)),before)
    console.log('PASS',type,'MW_WEB_PATH_SEED cold restart invalidation, synthetic xTB archive recheck, original pair revoked and projects unchanged')
    return
  }

  // Entry from the first screen, even with an unsaved question. Finder only navigates.
  await open()
  await inspect()
  await consent()
  const reload=permission(await preview())
  await page.reload()
  await seen('#generate')
  assert.equal((await api('download',reload)).status(),409)
  assert.equal(await count('#ps'),0)

  const old=await page.inputValue('#direction'),draft=old+' 离线练习'
  await page.fill('#direction',draft)
  const n=writes.length
  await el('#find-tools').focus()
  await page.keyboard.press('Control+k')
  await page.fill('#finder-search','准备构型路径')
  await page.click('#finder-results [data-tool=path-seed]')
  await seen(act('pathSeed')+':focus')
  assert.equal(await count('dialog[open]'),0)
  await open()
  assert.equal(writes.length,n)
  const demo=await inspect()
  assert.deepEqual(latest(url+'inspect'),{source:{kind:'example'}})
  assert.equal(demo.kind,'example')
  assert.deepEqual(await slots(),[4,1,3,5])
  await press('#ps-ids [data-ps-atom="5"]')
  assert.match(await text('#ps-pick-note'),/H5/)
  await press('#ps-setup canvas','ArrowRight')
  await shot('path-map')
  await consent()
  await page.selectOption('#ps-method','linear')
  const linear=await preview(false)
  assert.equal(linear.preview_id,null)
  assert.ok(linear.frames[3].risks.length)
  assert.ok(linear.frames[3].closest.distance<.7)
  assert.match(await text('#ps-review'),/已阻止下载/)
  assert.equal(await page.inputValue('#ps-frame'),'4')
  await shot('path-linear')
  await press('#ps-adjust')
  await page.selectOption('#ps-method','arc')
  const arc=await preview()
  const q=latest(url+'preview')
  assert.equal((await api('preview',{...q,state_confirmed:false})).status(),403)
  assert.equal((await api('preview',{...q,mapping_confirmed:false})).status(),403)
  assert.equal(arc.images,7)
  assert.ok(Math.abs(arc.frames[3].dihedral_deg+90)<.01)
  assert.ok(arc.frames[3].closest.distance>.9)
  assert.match(await text('#ps-metrics'),/−?90\.00°/)
  await shot('path-arc')
  await press('#ps-frame','Home')
  assert.match(await text('#ps-now'),/· A/)
  await press('#ps-frame','ArrowRight')
  assert.equal(await page.inputValue('#ps-frame'),'2')
  await press('#ps-frame','End')
  assert.match(await text('#ps-now'),/· B/)
  const canvas=el('#ps-review canvas')
  const image=()=>canvas.evaluate(c=>c.toDataURL())
  await canvas.scrollIntoViewIfNeeded()
  const rect=await canvas.boundingBox(),x=rect.x+rect.width/2,y=rect.y+rect.height/2
  const first=await image()
  await page.mouse.move(x,y)
  await page.mouse.down()
  await page.mouse.move(x+70,y-22,{steps:4})
  await page.mouse.up()
  await canvas.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))))
  assert.ok(first!==await image(),'drag should rotate the same numbered frame')
  await press('#ps-play')
  await page.waitForFunction(()=>Number(document.querySelector('#ps-frame').value)>1)
  await press('#ps-play')
  assert.equal(await el('#ps-play').getAttribute('aria-pressed'),'false')
  await revoke(arc,()=>press('#ps-adjust'))
  await page.selectOption('#ps-direction','negative')
  const negative=await preview()
  assert.ok(negative.turn_deg<0&&negative.frames[3].dihedral_deg>89)
  await save(negative)
  await press('#ps-adjust')

  // Hold an actual loopback reply. Cancellation must revoke only the late ticket.
  let release,resolve
  const hold=new Promise(done=>{release=done}),got=new Promise(done=>{resolve=done})
  await page.route('**'+url+'preview',async route=>{
    const response=await route.fetch()
    resolve(await response.json())
    await hold
    await route.fulfill({response})
  },{times:1})
  await press('#ps-preview')
  const delayed=await got
  assert.ok(delayed.preview_id)
  await press('#ps-cancel')
  await page.selectOption('#ps-images','9')
  const next=await preview()
  const late=resp(url+'revoke',delayed.preview_id)
  release()
  assert.equal((await late).status(),200)
  assert.equal((await api('download',{...permission(delayed),input:{...q,direction:'negative'}})).status(),409)
  assert.equal(await count('.ps-track button'),9)
  await revoke(next,()=>page.keyboard.press('Escape'))
  await seen(act('pathSeed')+':focus')
  assert.equal(await page.inputValue('#direction'),draft)
  console.log('PASS',type,'example, linear collision, signed turns, drag/keys/play, late ticket revoked without closing newer preview')

  // Two independently selected sources. File selection never replaces the paste draft.
  await resize(320)
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await open()
  const xyz=side=>[demo.atoms_count,'PRIVATE-PATH-NOTE',...demo[side].atoms.map(p=>[p.element,p.x,p.y,p.z].join(' '))].join('\n')+'\n'
  const file=async (key,data)=>{
    const [dialog]=await Promise.all([page.waitForEvent('filechooser'),press('#ps-pick-'+key)])
    await dialog.setFiles({name:'PRIVATE-ORIGINAL.xyz',mimeType:'text/plain',buffer:Buffer.from(data)})
  }
  await page.fill('#ps-a textarea','粘贴草稿')
  await file('a','A'.repeat(32769))
  const before=writes.length
  await press('#ps-inspect')
  await seen('#ps-status:focus')
  assert.match(await text('#ps-status'),/32 KiB/)
  assert.equal(writes.length,before)
  await press('#ps-paste-a')
  assert.equal(await page.inputValue('#ps-a textarea'),'粘贴草稿')
  await file('a',xyz('a'))
  await page.fill('#ps-b textarea','bad xyz')
  await post('#ps-inspect',url+'inspect',422)
  await seen('#ps-status:focus')
  await page.fill('#ps-b textarea',xyz('a'))
  assert.ok((await inspect('#ps-inspect')).blockers.length)
  assert.equal(await count('#ps-preview'),0)
  await press('#ps-back')
  await file('b',xyz('b'))
  await shot('path-input-320')
  await press('#ps-paste-b')
  assert.equal(await page.inputValue('#ps-b textarea'),xyz('a'))
  await page.fill('#ps-b textarea',xyz('b'))
  await inspect('#ps-inspect')
  assert.deepEqual(latest(url+'inspect'),{source:{kind:'xyz',a:xyz('a'),b:xyz('b')}})
  await selectTurn()
  await page.selectOption('#ps-images','5')
  await consent()
  await shot('path-settings-320')
  const invalidated=await preview()
  assert.equal((await api('revoke',{preview_id:invalidated.preview_id})).status(),200)
  await press('#ps-confirm','Space')
  await post('#ps-download',url+'download',409)
  await seen('#ps-start')
  assert.equal(await count('#ps-download'),0)
  assert.equal(await page.inputValue('#ps-b textarea'),xyz('b'))
  await inspect('#ps-inspect')
  await selectTurn()
  await page.selectOption('#ps-images','5')
  await consent()
  const selected=await preview()
  assert.equal(selected.images,5)
  assert.equal(await el('#ps-play').getAttribute('aria-pressed'),'false')
  assert.doesNotMatch(await text('#ps-review'),/PRIVATE/)
  await press('#ps-frame','ArrowLeft')
  assert.equal(await page.inputValue('#ps-frame'),'2')
  await shot('path-frame-320')
  await save(selected)
  await press('#ps-adjust')
  const close=await preview()
  await revoke(close,()=>page.keyboard.press('Escape'))
  assert.equal(await page.inputValue('#direction'),draft)
  assert.ok(writes.slice(n).every(w=>w.path.startsWith(url)))
  console.log('PASS',type,'MW_WEB_PATH_SEED 320px dark, reduced motion, XYZ recovery, consent and downloaded ZIP readback')
  const fresh=await api('preview',q)
  assert.equal(fresh.status(),200)
  return {input:q,preview_id:(await fresh.json()).preview_id,confirmed:true}
}

module.exports.seed=(python,env)=>{
  projects=JSON.parse(execFileSync(python,['-B','-c',seed],{env,encoding:'utf8'}))
}

const readZip=String.raw`
import csv, hashlib, io, json, math, sys, zipfile
v=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    files=z.namelist()
    m=json.loads(z.read('manifest.json'))
    assert m['kind']=='path-seed' and m['files']==sorted(files)
    assert z.read('SHA256SUMS').decode()==''.join(f'{hashlib.sha256(z.read(f)).hexdigest()}  {f}\n' for f in sorted(files) if f!='SHA256SUMS')
    report=json.loads(z.read('review.json'))
    assert report['length_unit']=='angstrom' and report['angle_unit']=='degree'
    assert all(v[k]==report[k] for k in ('frames','direction','kind','atoms','turn_deg','images','method','a','b'))
    assert report.get('archive_sha256')==v.get('archive_sha256')
    for side in 'ab':
        assert hashlib.sha256(z.read(side.upper()+'.xyz')).hexdigest()==v[side]['geometry_sha256']
    assert hashlib.sha256(z.read('path.xyz')).hexdigest()==report['path_sha256']
    xyz=z.read('path.xyz').decode().splitlines()
    rows=list(csv.DictReader(io.StringIO(z.read('frames.csv').decode('utf-8-sig'))))
    assert len(rows)==v['images'] and len(xyz)==len(rows)*(v['atoms_count']+2)
    for row,f in zip(rows,v['frames']):
        assert int(row['image'])==f['index'] and float(row['dihedral_deg'])==f['dihedral_deg']
        offset=(f['index']-1)*(v['atoms_count']+2)
        assert int(xyz[offset])==v['atoms_count']
        for a in f['atoms']:
            fields=xyz[offset+1+a['index']].split()
            assert fields[0]==a['element']
            assert all(math.isclose(float(n),a[k],abs_tol=1e-12) for n,k in zip(fields[1:],'xyz'))
    for f in files:
        assert not any(b.encode() in z.read(f) for b in [v['source_digest'],v['preview_id'],'PRIVATE-PATH-NOTE','PRIVATE-ORIGINAL'])
`
