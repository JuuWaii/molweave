// Real local service, files and parser. The five CP2K outputs are synthetic.
// Restart without the test engine. No commercial, remote or molecular services.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const fs=require('node:fs')
const path=require('node:path')
const prefix='/site-energy/',preview=prefix+'preview',download=prefix+'download',revoke=prefix+'revoke'
const planId='cp2k-pbe-d3',demo='MgO(001) 与水的双面位点对照'
const all=['s1','s2','s3','s4','s5'],swapped=['s2','s1','s3','s5','s4']

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,boot,work,python,env,reopen})=>{
  const a=k=>act('site'+k),open=a('Open'),save=a('Download'),main=a('Check'),flip=a('Swap')
  const mode='#site-mode',out='.site-summary',status='#site-status'
  const press=(s,key='Enter')=>el(s).press(key)
  const seen=s=>page.waitForSelector(s)
  const count=s=>page.locator(s).count()
  const message=()=>el(status).textContent()
  const previews=()=>writes.filter(w=>w.path.endsWith(preview)).length
  const response=(suffix,id)=>page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()==='POST'&&
    (!id||r.request().postDataJSON().preview_id===id))
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    assert.equal(await count(open+':focus'),1)
  }
  const expectClean=async()=>{
    assert.equal(await count('[data-site-delta],[data-site-row],'+save),0)
  }
  const current=async id=>(await page.request.get(base+'/api/projects/'+id)).json()
  const choose=async(id,value)=>{
    await page.selectOption('#site-'+id,value)
    await expectClean()
  }
  async function enter(){
    const n=previews()
    await press(open)
    await seen(mode)
    assert.equal(await page.inputValue(mode),'2')
    assert.equal(await count(mode+':focus'),1)
    assert.equal(previews(),n)
    await expectClean()
  }
  async function check(p,ids,code=200) {
    const [reply]=await Promise.all([response(preview),press(main)])
    const v=await reply.json()
    assert.equal(reply.status(),code,v.error)
    const records=ids.map(sid=>{
      const {system_id,input_sha256,output_sha256}=p.results.find(r=>r.system_id===sid)
      return {system_id,input_sha256,output_sha256}
    })
    assert.deepEqual(latest(preview),{updated_at:p.updated_at,run_id:p.results[0].run_id,plan_id:planId,records})
    if(code!==200){
      await seen(status+'.site-error')
      await expectClean()
      assert.equal(await message(),v.error)
      return v
    }
    await seen(out+',#site-status.site-error')
    assert.equal(await count(out),1,await message())
    assert.deepEqual(v.records.map(r=>r.system_id),ids)
    assert.equal(v.records.length,await count('[data-site-row]'))
    assert.equal(v.delta.eh,ids[0]==='s1'?.001:-.001)
    assert.equal(v.delta.kj_mol,ids[0]==='s1'?2.62549964:-2.62549964)
    assert.ok((await el('[data-site-delta=cell]').innerText()).includes(v.delta.exact_eh+' Eh'))
    assert.equal(await count('[data-site-delta]'),ids.length===5?3:1)
    for(const record of v.records) {
      const row=await el('[data-site-row="'+record.role+'"]').innerText()
      assert.ok(row.includes(record.energy_printed+' Eh'))
      assert.ok(row.includes('Eh/bohr'))
      assert.deepEqual(record.max_atoms,[1,2])
    }
    if(ids.length!==2){
      assert.equal(v.substrate.atom_count,8)
      assert.equal(v.substrate.guest_count,6)
      assert.match(await el(out).innerText(),/8 个原子.*6 个原子/)
    } else assert.match(await el(out).innerText(),/未核对共有基底/)
    if(ids.length===5) {
      const sign=ids[0]==='s1'?1:-1
      assert.equal(v.frozen.delta.eh,sign*-.0005)
      assert.equal(v.frozen.guest_delta.eh,sign*.0015)
      assert.equal(v.frozen.a.eh,sign===1?-.00203456789:-.00253456789)
      assert.ok((await el('[data-site-delta=frozen]').innerText()).includes(v.frozen.delta.exact_eh+' Eh'))
      assert.match(await el(out).innerText(),/BSSE/)
    } else assert.equal(v.frozen,null)
    return v
  }
  const headers={'X-MolWeave-Token':boot.token}
  const direct=(id,route,data)=>page.request.post(base+'/api/projects/'+id+route,{headers,data})
  async function exportAndCheck(p,v){
    const q={...latest(preview),preview_id:v.preview_id}
    const [item]=await Promise.all([page.waitForEvent('download'),press(save)])
    assert.equal(item.suggestedFilename(),'MolWeave-site-energy.zip')
    const file=path.join(work,type+'-site'+(reopen?'-reopened':'')+'.zip')
    await item.saveAs(file)
    assert.deepEqual(latest(download),q)
    assert.equal(await count(save),0)
    assert.equal((await direct(p.id,download,q)).status(),409)
    const reported=JSON.parse(execFileSync(python,['-IB','-c',`import csv,sys,io,zipfile,json
from hashlib import sha256
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    names=z.namelist()
    assert len(names)==len(set(names))
    assert {f:sha256(z.read(f)).hexdigest() for f in names if f!='SHA256SUMS'}=={n:h for h,n in (s.split('  ') for s in z.read('SHA256SUMS').decode().splitlines())}
    assert json.loads(z.read('manifest.json'))['kind']=='site-energy'
    assert z.read('comparison.svg') and z.read('README.txt')
    data=json.loads(z.read('site-energy.json'))
    def rows(file):
        return list(csv.DictReader(io.StringIO(z.read(file).decode('utf-8-sig'))))
    assert [row['energy_Eh'] for row in rows('systems.csv')]==[r['energy_printed'] for r in data['records']]
    assert len(rows('mapping.csv'))==28
    differences=rows('differences.csv')
    assert len(differences)==5 and float(differences[0]['per_cell_Eh'])==0.001 and float(differences[-1]['per_cell_Eh'])==-0.0005
    assert not any(f.endswith(('.inp','.out','.xyz')) for f in names)
    print(json.dumps(data))`,file],{env,encoding:'utf8'}))
    const {preview_id,expires_in,...archive}=v
    assert.deepEqual(reported,archive)
    for(const key of [p.id,p.name,preview_id,...p.systems.map(s=>s.name)])assert.ok(!JSON.stringify(reported).includes(key))
  }
  if(reopen) {
    assert.equal(boot.capabilities.cp2k.available,false)
    await press(act('history'))
    await press(act('open')+'[data-project="'+reopen.id+'"]')
    await seen(open)
    assert.equal((await direct(reopen.id,download,reopen.request)).status(),409)
    await enter()
    await choose('mode','5')
    const p=await current(reopen.id),v=await check(p,all)
    assert.deepEqual(v.records,reopen.records)
    await exportAndCheck(p,v)
    await close()
    assert.equal(writes.filter(x=>x.path.endsWith('/run')).length,0)
    assert.deepEqual(await current(p.id),p)
    console.log('PASS',type,'restart without engine, prior token refused, same records and new ZIP, project unchanged')
    return
  }

  const idx=boot.examples.findIndex(e=>e.name===demo)
  assert.ok(idx>=0)
  const preset=act('example')+'[data-i="'+idx+'"]'
  await press(act('textStart'))
  await page.fill('#direction','保留文字草稿')
  await click(act('examples'))
  await press(preset)
  await seen(act('confirm'))
  await page.keyboard.press('Escape')
  assert.equal(await page.inputValue('#direction'),'保留文字草稿')
  await press(act('examples'))
  await page.fill('#choice-search','mgo')
  assert.equal(await count(act('example')+':visible'),1)
  await shot('site-chooser')
  await press(preset)
  await press(act('confirm'))
  assert.match(await el('.start-guide').innerText(),/4.24.*22.4.*A′.*B′/)
  assert.equal(writes.length,0)
  const project=await post('#generate','/projects')
  assert.deepEqual(project.structures.map(s=>s.atoms.length),[14,14,8,6,6])
  assert.ok(project.structures.every(s=>s.periodic&&s.cell[2][2]===22.4))
  const index=project.plans.findIndex(r=>r.id===planId&&r.ready)
  assert.ok(index>=0)
  await click(act('focus')+'[data-i="'+index+'"]')
  const selected=await post(act('selectPlan'),'/select')
  assert.equal(selected.results.length,0)
  await seen('.site-next')
  await go(3)
  assert.equal(await count(open),0)
  await go(2)
  assert.match(await el('.site-next').innerText(),/位点能量对照/)
  await press('[data-engine=cp2k]')
  assert.ok(await el(act('confirm')).isDisabled())
  assert.equal(writes.some(w=>w.path.endsWith('/run')),false)
  await press('#consent','Space')
  const [reply]=await Promise.all([
    page.waitForResponse(r=>r.url()===base+'/api/projects/'+selected.id&&r.request().method()==='GET'),
    press(act('confirm'))
  ])
  const p=await reply.json()
  assert.equal(p.results.length,5)
  assert.ok(p.results.every(r=>r.run_id===p.results[0].run_id&&r.source==='cp2k'&&r.status==='success'),JSON.stringify(p.warnings))
  await wait()
  await seen(open)
  await enter()
  const two=await check(p,all.slice(0,2))
  const revoked=response(revoke,two.preview_id)
  await choose('mode','3')
  assert.equal((await revoked).status(),200)
  await check(p,all.slice(0,3))
  await choose('mode','5')
  const first=await check(p,all)
  await shot('site-five')
  await press(out+' summary')
  assert.match(await el(out+' details').innerText(),/XYZ 周期.*k 点/)
  assert.ok((await el(out+' details').innerText()).includes(first.records[4].output_sha256))
  await press(out+' summary')
  await press(flip)
  await expectClean()
  const reverse=await check(p,swapped)
  assert.match(await el('#site-caption').innerText(),/s1 − s2/)
  assert.equal(reverse.frozen.b.eh,first.frozen.a.eh)
  assert.equal(reverse.frozen.a.eh,first.frozen.b.eh)
  console.log('PASS',type,'protected draft, five structures, explicit run, synthetic CP2K logs, 2/3/5 roles, exact opposite cell and frozen signs, swap with guests')

  await choose('GA','s4')
  assert.ok(await el(main).isDisabled())
  await choose('GB','s5')
  const mismatch=await check(p,['s2','s1','s3','s4','s5'],409)
  assert.match(mismatch.error,/客体|原位/)
  await press(flip)
  await choose('GA','s4')
  await choose('GB','s5')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await shot('site-controls')
  await check(p,all)
  await el('[data-site-delta=cell]').evaluate(x=>x.scrollIntoView({block:'start'}))
  await shot('site-mobile')
  await el('[data-site-row=S]').evaluate(x=>x.scrollIntoView({block:'center'}))
  await shot('site-rows')
  await press(out+' summary')
  assert.match(await el(out+' details').innerText(),/能量换算.*eV/)
  assert.match(await el('.site-hashes').innerText(),/Mg × 4、O × 6/)
  await el('.site-hashes').evaluate(x=>x.scrollIntoView({block:'center'}))
  await shot('site-sources')
  await press(out+' summary')
  const renewed=await direct(p.id,preview,latest(preview))
  assert.equal(renewed.status(),200)
  const [conflict]=await Promise.all([response(download),press(save)])
  assert.equal(conflict.status(),409)
  await seen(status+'.site-error')
  await expectClean()
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  console.log('PASS',type,'mismatched guest rejected, duplicate blocked, 320px dark, stale local preview refused')
  const log=p.files.find(f=>f.kind==='log'&&f.system_id==='s2'&&f.run_id===p.results[0].run_id)
  assert.equal(log.path,'results/'+p.results[0].run_id+'/output/s2-'+planId+'.out')
  assert.match(log.bundle,/^[0-9a-f]{32}$/)
  const target=path.join(env.MOLWEAVE_HOME,p.id,'files',log.bundle,log.path)
  const original=fs.readFileSync(target)
  assert.match(original.toString(),/SYNTHETIC TEST ONLY/)
  await check(p,all)
  try {
    fs.writeFileSync(target,Buffer.concat([original,Buffer.from('\n')]))
    const [broken]=await Promise.all([response(download),press(save)])
    assert.equal(broken.status(),409)
    await seen(status+'.site-error')
    await expectClean()
  } finally {fs.writeFileSync(target,original)}
  const result=await check(p,all)
  await exportAndCheck(p,result)
  await close()
  await enter()
  // Hold an already issued ticket before starting the next preview. The
  // order of two requests arriving at the service must not decide this test.
  const held=page.waitForRequest('**/site-energy/preview')
  let release,ready
  const barrier=new Promise(resolve=>{release=resolve})
  const issued=new Promise(resolve=>{ready=resolve})
  await page.route('**/site-energy/preview',async route=>{
    const result=await route.fetch({maxRedirects:0})
    ready(result)
    await barrier
    await route.fulfill({response:result})
  },{times:1})
  await press(main)
  assert.equal((await held).postDataJSON().records.length,2)
  const old=await issued
  assert.equal(old.status(),200)
  const ticketId=(await old.json()).preview_id
  assert.ok(ticketId)
  await seen(a('Stop'))
  await press(a('Stop'))
  assert.match(await message(),/已取消/)
  await choose('mode','5')
  const fresh=await check(p,all)
  const late=response(revoke,ticketId)
  release()
  // The second preview has already invalidated the first in this project.
  assert.equal((await late).status(),409)
  assert.notEqual(ticketId,fresh.preview_id)
  assert.equal(await count('[data-site-row]'),5)
  const currentRevoke=response(revoke,fresh.preview_id)
  await close()
  assert.equal((await currentRevoke).status(),200)
  // Local expiry must remove the result even without a network response.
  await page.clock.install()
  await enter()
  const timed=await check(p,all.slice(0,2))
  const timeoutRevoke=response(revoke,timed.preview_id)
  await page.clock.fastForward(1000*(timed.expires_in+1))
  await seen(status+'.site-error')
  await expectClean()
  assert.match(await message(),/过期/)
  assert.equal((await timeoutRevoke).status(),200)
  await choose('mode','5')
  await check(p,all)
  await close()
  assert.deepEqual(await current(p.id),p)
  assert.equal(writes.filter(x=>x.path.endsWith('/run')).length,1)
  assert.ok(writes.every(x=>!x.path.includes('/literature')&&!x.path.includes('/ai')))
  console.log('PASS',type,'changed original rejected, ZIP readback, late cancelled response revoked, expiry and recovery, focus and read-only state')
  const ticket=await direct(p.id,preview,latest(preview))
  assert.equal(ticket.status(),200)
  const previous={...latest(preview),preview_id:(await ticket.json()).preview_id}
  return {id:p.id,records:result.records,request:previous}
}
