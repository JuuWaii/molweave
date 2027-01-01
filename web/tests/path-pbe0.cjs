// The receiver can use a test-only local ZIP, or a real teaching path made
// by end-replay's opt-in sender. Never exercise a real solver on a mock offer.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const fs=require('node:fs')
const path=require('node:path')
const end=require('./end-replay.cjs')
const exchange=require('./path-exchange.cjs')
const reveal=require('./file-tools.cjs')
const route='/api/path-pbe0/',check='/api/end-replay/check'
const fake='合成交互夹具 · 无实际单点'
const sha=b=>createHash('sha256').update(b).digest('hex')
const id=i=>String(i).padStart(32,'s')
const request=p=>({task_id:p.task_id,sha256:p.sha256})

function plan(v,n=1,ready=true) {
  return {sha256:v.sha256,package_version:v.package_version,assignment:v.result.assignment,
    descent_zip_sha256:v.descent.sha256,frames:v.exchange.frames,
    runnable:ready,reason:ready?'':fake+' · 未配置引擎',task_id:ready?id(2*n):null,
    preview_id:ready?id(2*n+1):null,expires_in:ready?600:0,
    config:{method:'PBE0',reference:'RKS',basis:'6-31G(d,p)',pyscf_version:'2.15.0',unit:'Angstrom',medium:'gas',
      charge:0,multiplicity:1,cart:false,symmetry:false,density_fitting:false,dispersion:false,
      grid_level:3,threads:1,conv_tol:1e-10,max_cycle:80,max_seconds:300,total_seconds:900,max_memory_mb:512,
      atoms_count:4,electrons:18,basis_functions:38}}
}
function fixture(p,energies=[-2,-1.98,-2.00001]) {
  const {config,assignment,package_version,sha256,descent_zip_sha256}=p
  const kj=4.3597447222060e-18*6.02214076e23/1000
  const frames=p.frames.map((f,i)=>{
    const xtb_kj_mol=(f.energy_eh-p.frames[0].energy_eh)*kj,pbe0_kj_mol=(energies[i]-energies[0])*kj
    return {...f,pbe0_eh:energies[i],xtb_kj_mol,pbe0_kj_mol,shift_kj_mol:pbe0_kj_mol-xtb_kj_mol,
      xyz_sha256:sha('xyz'+i),input_sha256:sha('job'+i),result_sha256:sha('result'+i),output_sha256:sha('output'+i),
      converged:true,cycles:2,grid_points:1234,trace_ds:config.electrons,scf_history_eh:[-1.75,energies[i]]}
  })
  const order=k=>[...frames].sort((x,y)=>x[k]-y[k]).map(f=>f.role)
  return {...request(p),preview_id:id(300),expires_in:600,result:{frames,config,assignment,package_version,sha256,
    descent_zip_sha256,near_zero_kj_mol:1,warnings:[fake],xtb_order:order('energy_eh'),pbe0_order:order('pbe0_eh'),
    versions:{pyscf:'2.15.0',libxc:fake,scipy:fake,numpy:fake}}}
}

module.exports=async ctx=>{
  const {page,el,act,type,work,python,env,base,boot,shot,resize,writes,reopen,pathPbe0Source}=ctx
  const raw=pathPbe0Source||path.join(work,type+'-sender.zip')
  const real=!!(pathPbe0Source||env.MW_WEB_XTB_PYTHON)
  const cpu=real&&!!env.MW_WEB_PYSCF_PYTHON&&!reopen
  const press=(s,key='Enter')=>el(s).press(key)
  const seen=s=>page.waitForSelector(s)
  const no=async s=>assert.equal(await page.locator(s).count(),0,s)
  const text=s=>el(s).textContent()
  const focus=s=>el(s).evaluate(n=>n.scrollIntoView({block:'start'}))
  const calls=k=>writes.filter(w=>w.path===route+k)
  const response=k=>page.waitForResponse(r=>r.url()===base+route+k&&r.request().method()==='POST')
  const post=async(s,k,status=200)=>{
    const [r]=await Promise.all([response(k),press(s)])
    assert.equal(r.status(),status,k+' '+(r.ok()?'':await r.text()))
    return r.json()
  }
  const direct=(k,data)=>page.request.post(base+route+k,{data,headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  if(reopen) {
    assert.equal(boot.capabilities.xtb.available,false)
    assert.equal(boot.capabilities.pyscf.available,false)
    if(reopen.task) assert.equal((await direct('status',reopen.task)).status(),409)
  } else if(!pathPbe0Source&&real) {
    assert.ok((await end(ctx)).real)
  }
  const before=writes.length
  const original=real?fs.readFileSync(raw):null
  const dummy=Buffer.from('UI fixture path-minima · '+fake)
  const pick=b=>page.setInputFiles('#pr-zip',{name:'private-test.zip',mimeType:'application/zip',buffer:b})
  const open=async()=>{
    await reveal(page,act('pathReplay'))
    await press(act('pathReplay'))
    await press('#pr-kind-minima')
    await seen('#pr-zip:focus')
  }
  const inspect=async(bytes,mock=false)=>{
    const n=calls('prepare').length
    await pick(bytes)
    if(mock) await page.route('**'+check,r=>r.fulfill({json:exchange.fixture(bytes)}),{times:1})
    await press('#pr-consent','Space')
    const [reply]=await Promise.all([page.waitForResponse(r=>r.url()===base+check),press('#pr-check')])
    assert.equal(reply.status(),200,reply.ok()?'':await reply.text())
    await seen('#pr-title:focus')
    await no('#pp-start,#pp-save')
    assert.ok(await el('#px-open').isVisible()&&await el('#pm-mode').isVisible())
    await press('#pp-open')
    await seen('#pp-prepare')
    assert.equal(calls('prepare').length,n)
    assert.match(await text('#pp-body'),/PBE0.*6-31G.*300.*确认前不计算/s)
    return reply.json()
  }
  const prepare=async source=>{
    const n=calls('start').length
    const p=await post('#pp-prepare','prepare')
    await seen('#pp-title:focus,#pp-error')
    await no('#pp-error')
    assert.equal(p.sha256,sha(source))
    assert.equal(calls('start').length,n)
    const req=calls('prepare').at(-1)
    assert.ok(req.body.binary)
    if(p.runnable) {
      assert.ok(await el('#pp-start').isDisabled())
      assert.ok(!await el('#pp-consent').isChecked())
      assert.match(await text('#pp-body'),/接受步.*路径第.*接受步.*球基函数.*900.*512/s)
    }
    return p
  }
  const start=async p=>{
    await press('#pp-consent','Space')
    const j=await post('#pp-start','start')
    assert.deepEqual(calls('start').at(-1).body,{...request(p),preview_id:p.preview_id,confirmed:true})
    return j
  }
  const save=async(p,ticket,file)=>{
    assert.ok(await el('#pp-save').isDisabled())
    await press('#pp-share','Space')
    const [res,d]=await Promise.all([response('download'),page.waitForEvent('download'),press('#pp-save')])
    assert.equal(res.status(),200)
    assert.deepEqual(calls('download').at(-1).body,{...request(p),preview_id:ticket,confirmed:true})
    assert.equal(d.suggestedFilename(),'MW-path-PBE0.zip')
    await d.saveAs(file)
    const b=fs.readFileSync(file)
    assert.equal(res.headers()['x-molweave-zip-sha256'],sha(b))
    assert.equal(res.headers()['x-molweave-source-sha256'],p.sha256)
    await seen('#pp-review:focus')
    assert.ok(await el('#pp-save').isDisabled()&&!await el('#pp-share').isChecked())
    return b
  }
  const narrow=async()=>{
    await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
    await resize(320)
    await focus('#pp-open')
  }
  await open()
  let task
  if(real) {
    const v=await inspect(original)
    const [req,p]=await Promise.all([response('prepare'),prepare(original)])
    const h=req.request().headers()
    assert.equal(h['x-molweave-check'],'confirm')
    assert.equal(h['x-molweave-prepare'],'confirm')
    assert.equal(h['x-molweave-export'],undefined)
    assert.equal(h['x-molweave-sha256'],v.sha256)
    assert.ok(!JSON.stringify(h).includes('private-test'))
    if(type!=='webkit') assert.ok(req.request().postDataBuffer().equals(original))
    assert.deepEqual(p.frames,v.exchange.frames)
    assert.equal(p.runnable,cpu,p.reason)
    await focus('#pp-open')
    await shot(cpu?'pbe0-preview':'pbe0-disabled')
    if(!cpu) {
      assert.equal(p.preview_id,null)
      assert.equal(p.task_id,null)
      await no('#pp-start,#pp-consent,#pp-share,#pp-result')
      assert.ok((await text('#pp-blocked')).includes(p.reason))
      assert.match(await text('#pp-body'),/MOLWEAVE_PYSCF_PYTHON/)
      await press('#px-open')
      await seen('#px-save')
      assert.ok(await el('#pr-save').isVisible())
      await press('#px-open')
      assert.equal(calls('start').length,0)
      console.log('PASS',type,'actual ZIP, no PySCF, no permit',p.package_version)
    } else {
      await post('#pp-reset','forget')
      assert.equal((await direct('start',{...request(p),preview_id:p.preview_id,confirmed:true})).status(),409)
      const canceling=await prepare(original)
      await start(canceling)
      await seen('#pp-progress')
      const [stopped]=await Promise.all([response('cancel'),press('#pp-cancel')])
      assert.equal(stopped.status(),200)
      assert.equal((await stopped.json()).status,'canceling')
      await page.waitForSelector('#pp-error',{timeout:30000})
      assert.match(await text('#pp-error'),/停止/)
      await no('#pp-share,#pp-result')
      assert.equal(calls('review').length,0)
      console.log('PASS',type,'PySCF task canceled before acceptance')
      const ready=await prepare(original)
      task=request(ready)
      const review=page.waitForResponse(r=>r.url()===base+route+'review',{timeout:930000})
      const job=await start(ready)
      assert.equal(job.task_id,task.task_id)
      await seen('#pp-progress')
      const reply=await Promise.race([review, page.waitForSelector('#pp-error',{timeout:930000}).then(async()=>{throw Error(await text('#pp-error'))})])
      assert.equal(reply.status(),200,reply.ok()?'':await reply.text())
      const v1=await reply.json(),r=v1.result
      await seen('#pp-share')
      assert.ok(!r.warnings.includes(fake))
      assert.equal(calls('start').length,2)
      assert.ok(calls('status').length)
      assert.deepEqual(calls('review')[0].body,task)
      await focus('#pp-open')
      await shot('pbe0-result')
      await narrow()
      await shot('pbe0-result-320')
      await press('#pp-evidence > summary')
      for(const f of r.frames) {
        const sel='#pp-point-'+f.frame
        await press(sel+' > summary')
        for(const x of [f.energy_eh,f.pbe0_eh,f.xtb_kj_mol,f.pbe0_kj_mol,f.shift_kj_mol,f.xyz_sha256]) assert.ok((await text(sel)).includes(String(x)))
      }
      const file=path.join(work,type+'-pbe0.zip')
      const b=await save(ready,v1.preview_id,file)
      execFileSync(python,['-B','-c',readZip,file],{env,input:JSON.stringify({v,r}),stdio:['pipe','inherit','inherit']})
      assert.equal((await direct('download',calls('download')[0].body)).status(),409)
      const fresh=await post('#pp-review','review')
      assert.notEqual(fresh.preview_id,v1.preview_id)
      assert.deepEqual(fresh.result,r)
      await seen('#pp-share')
      assert.ok((await save(ready,fresh.preview_id,path.join(work,type+'-pbe0-again.zip'))).equals(b))
      assert.equal(calls('start').length,2)
      await post('#pp-reset','forget')
      assert.equal((await direct('status',task)).status(),409)
      console.log('PASS',type,'PySCF real CPU',p.package_version,p.assignment,p.config.atoms_count,'atoms',
        r.xtb_order,r.pbe0_order,'ZIP',sha(b))
    }
    await press('#pr-clear')
    await no('#pp-panel,#px-open,#pr-save')
  }
  if(!reopen) await simulate({python,env,page,el,press,seen,text,inspect,prepare,start,calls,narrow,shot,no,pick,dummy,response})
  await page.keyboard.press('Escape')
  await seen(act('pathReplay')+':focus')
  assert.ok(writes.slice(before).every(w=>w.path===check||w.path.startsWith(route)))
  if(!reopen) return {task}
}
module.exports.plan=plan
module.exports.fixture=fixture

async function simulate({python,env,page,el,press,seen,text,inspect,prepare,start,calls,narrow,shot,no,pick,dummy,response}) {
  const v=await inspect(dummy,true)
  let i=10,p,mode='normal',release,received,downloaded=0
  const pending=new Promise(resolve=>received=resolve)
  page.on('download',()=>{downloaded++})
  await page.route('**'+route+'*',async r=>{
    const k=r.request().url().split('/').at(-1)
    if(k==='prepare') {
      p=plan(v,++i)
      if(mode==='stale') p.expires_in=1
      if(mode==='late') await new Promise(res=>{release=res;received()})
      if(mode==='wrong') p.assignment='AB'
      return r.fulfill({json:p})
    }
    const q=r.request().postDataJSON()
    if(k==='forget') return r.fulfill({json:{forgotten:true}})
    const status=k==='start'?'running':k==='cancel'?'canceled':mode==='failed'?'failed':'succeeded'
    const message=mode==='failed'?fake+' · 峰帧未收敛':fake
    if(k==='review') return r.fulfill({json:fixture(p)})
    if(k==='download') return r.fulfill({status:409,json:{error:fake+' · 下载许可过期'}})
    return r.fulfill({json:{task_id:q.task_id,sha256:q.sha256,status,message,
      progress:status==='succeeded'?{phase:'audit',completed:3}:{phase:'peak',completed:1}}})
  })
  const expectForget=async (s,act)=>{
    const [res]=await Promise.all([response('forget'),act()])
    assert.deepEqual(res.request().postDataJSON(),request(s))
    await no('#pp-result,#pp-consent,#pp-share')
  }
  mode='normal'
  await expectForget(await prepare(dummy),()=>press('#pp-open'))
  await press('#pp-open')
  await seen('#pp-prepare')
  mode='late'
  await Promise.all([pending,press('#pp-prepare')])
  await seen('#pp-reset')
  await pick(Buffer.from('same name different bytes'))
  await expectForget(p,async()=>release())
  await no('#pp-panel,#pr-save')
  await inspect(dummy,true)
  for(mode of ['stale','wrong']) {
    await expectForget(plan(v,i+1),async()=>{
      await press('#pp-prepare')
      await seen('#pp-error')
    })
    assert.match(await text('#pp-error'),mode==='stale'?/过期/:/不一致/)
  }
  mode='normal'
  const approved=await prepare(dummy)
  await start(approved)
  await seen('#pp-progress')
  await expectForget(approved,()=>press('#pp-cancel'))
  assert.deepEqual(calls('cancel').at(-1).body,request(approved))
  assert.match(await text('#pp-error'),/停止/)
  // A slow start acknowledgement cannot hold up a stop for the same task.
  const slow=await prepare(dummy)
  let acknowledge,submitted
  const ack=new Promise(res=>acknowledge=res)
  const posting=new Promise(res=>submitted=res)
  await page.route('**'+route+'start',async r=>{
    submitted()
    await ack
    await r.fulfill({json:{...request(slow),status:'running',message:fake,progress:{phase:'check',completed:0}}})
  },{times:1})
  const starting=start(slow)
  await posting
  try {
    await expectForget(slow,()=>press('#pp-cancel'))
    assert.deepEqual(calls('cancel').at(-1).body,request(slow))
  } finally {acknowledge()}
  await starting
  await no('#pp-progress,#pp-result')
  mode='failed'
  await start(await prepare(dummy))
  await seen('#pp-error')
  assert.match(await text('#pp-error'),/峰帧未收敛/)
  await no('#pp-result,#pp-save')
  mode='normal'
  await start(await prepare(dummy))
  await seen('#pp-result')
  assert.match(await text('#pp-result'),/1 kJ\/mol.*合成交互夹具/s)
  await narrow()
  await shot('pbe0-synthetic-320')
  await press('#pp-share','Space')
  await press('#pp-save')
  await seen('#pp-error')
  assert.equal(downloaded,0)
  assert.match(await text('#pp-error'),/下载许可过期/)
  await no('#pp-result,#pp-save')
  await press('#pp-review')
  await seen('#pp-error')
  assert.match(await text('#pp-error'),/不一致/)
  // A valid-looking reply held across a category switch must never trigger a download.
  const late=await prepare(dummy)
  await start(late)
  await seen('#pp-result')
  const bytes=execFileSync(python,['-B','-c',require('./path-neb.cjs').makeFixture],{env,input:JSON.stringify({fake})})
  let deliver,arrived,finish
  const sent=new Promise(res=>arrived=res),done=new Promise(res=>finish=res)
  const held=new Promise(res=>deliver=res)
  await page.route('**'+route+'download',async r=>{
    arrived()
    await held
    try {
      await r.fulfill({body:bytes,headers:{...exchange.headers(dummy,bytes),
        'Content-Disposition':'attachment; filename="MW-path-PBE0.zip"'}})
    } catch {} finally {finish()}
  },{times:1})
  await press('#pp-share','Space')
  await Promise.all([sent,press('#pp-save')])
  try {
    assert.ok(await el('#pp-save').isDisabled())
    await expectForget(late,()=>press('#pr-kind-descent'))
  } finally {deliver()}
  await done
  await no('#pp-panel,#pr-save')
  await press('#pr-kind-minima')
  await inspect(dummy,true)
  const clearing=await prepare(dummy)
  await expectForget(clearing,()=>press('#pr-clear'))
  await no('#pp-panel,#pr-sha,#pr-save')
  assert.equal(downloaded,0)
  console.log('PASS',fake,'collapse, late replacement and download, expiry, wrong mapping, cancel before and after start reply, failed frame, small gap, rejected save and recovery')
}

const readZip=String.raw`
import hashlib, json, sys, zipfile
def sha(b): return hashlib.sha256(b).hexdigest()
request=json.load(sys.stdin)
v,r=request['v'],request['r']
with zipfile.ZipFile(sys.argv[1]) as z:
    names=z.namelist()
    assert len(names)==len(set(names))==24 and not z.testzip()
    assert {'frames.csv','frames.json','report.html','manifest.json','NOTICE','LICENSE'}<=set(names)
    checks={k:h for h,k in (s.split('  ',1) for s in z.read('SHA256SUMS').decode().splitlines())}
    assert checks=={k:sha(z.read(k)) for k in names if k!='SHA256SUMS'}
    for n in names:
        assert not any(key in z.read(n) for key in [b'private-test',b'preview_id',b'task_id',b'/Users/',b'MOLWEAVE_'])
    doc=json.loads(z.read('frames.json'))
    assert doc['schema']=='molweave.path-pbe0/1'
    assert all(doc[k]==val for k,val in r.items())
    assert r['sha256']==v['sha256'] and r['descent_zip_sha256']==v['descent']['sha256']
    assert r['versions']['pyscf']=='2.15.0'
    assert b'<script' not in z.read('report.html').lower()
    for f,old in zip(r['frames'],v['exchange']['frames']):
        role=f['role']
        assert all(f[k]==val for k,val in old.items()) and f['converged']
        if role=='peak':
            atoms=v['descent']['peak']['atoms']
        else:
            j=r['assignment'].index(role)
            atoms=v['descent']['result']['sides'][j]['trajectory'][-1]['atoms']
        for field,leaf in [('xyz','geometry.xyz'),('input','job.json'),('output','output.log'),('result','result.json')]:
            assert sha(z.read(role+'/'+leaf))==f[field+'_sha256']
        job=json.loads(z.read(role+'/job.json'))
        assert job['role']==role and job['source_sha256']==r['sha256']
        assert job['atoms']==[[a['element'],[a[k] for k in 'xyz']] for a in atoms]
        result=json.loads(z.read(role+'/result.json'))
        assert result['converged'] and result['energy_eh']==f['pbe0_eh']
        assert result['basis_functions']==r['config']['basis_functions']
        for key,energy in [('xtb','energy_eh'),('pbe0','pbe0_eh')]:
            assert abs((f[energy]-r['frames'][0][energy])*2625.49963948-f[key+'_kj_mol'])<1e-6
        assert abs(f['shift_kj_mol']-(f['pbe0_kj_mol']-f['xtb_kj_mol']))<1e-8
    print('PASS 3 independent PySCF inputs, energies, original point mapping and',len(names),'ZIP members')
`
