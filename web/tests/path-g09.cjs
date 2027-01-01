// Only synthetic output formats. No Gaussian installation, license or calculation.
// Generate log bytes in memory from the actual handoff, never ship example logs.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const {createHash}=require('node:crypto')
const fs=require('node:fs')
const path=require('node:path')
const {pathToFileURL}=require('node:url')
const end=require('./end-replay.cjs')
const exchange=require('./path-exchange.cjs')
const reveal=require('./file-tools.cjs')
const replay='/api/end-replay/check',handoff='/api/end-replay/exchange',api='/api/path-g09/'
const digest=b=>createHash('sha256').update(b).digest('hex')
const fake='合成格式测试，未执行 Gaussian。'
const sentinel='PRIVATE_TEST_128'
const roles=['A','peak','B']

const generate=String.raw`
import sys,zipfile,json,base64
from tests.compute.g09_synthetic import synthetic_log
with zipfile.ZipFile(sys.argv[1]) as z:
    gjf=[z.read(r+'.gjf') for r in ['A','peak','B']]
def output(i,content=None):
    b=synthetic_log(content or gjf[i],energy=(-101.0,-100.98,-101.0000001)[i])
    b=b.replace(b'Entering Gaussian System, Link 0=TEST',b'Entering Gaussian System, Link 0=TEST\n PRIVATE_TEST_128')
    if i==1: b=b'\xef\xbb\xbf'+b.replace(b'\n',b'\r\n')
    return base64.b64encode(b).decode()
other=gjf[0].splitlines()
other[2]=other[2].replace(other[2].split(b'-')[3],b'0'*24)
print(json.dumps([output(0),output(1),output(2),output(0,b'\n'.join(other)+b'\n')]))
`
const inspect=String.raw`
import csv,hashlib,json,sys,zipfile
from pathlib import Path
from decimal import Decimal
def sha(b): return hashlib.sha256(b).hexdigest()
v=json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z,zipfile.ZipFile(sys.argv[2]) as handoff:
    names=z.namelist()
    assert len(names)==len(set(names))==22 and not z.testzip()
    assert {'frames.csv','differences.csv','frames.json','report.html','manifest.json','NOTICE','LICENSE'}<=set(names)
    assert not any(n.endswith(('.log','.out')) for n in names)
    checks={n:h for h,n in (s.split('  ',1) for s in z.read('SHA256SUMS').decode().splitlines())}
    assert checks=={n:sha(z.read(n)) for n in names if n!='SHA256SUMS'}
    for n in names:
        assert not any(key in z.read(n) for key in [b'PRIVATE_TEST_128',b'preview_id',b'log_index',b'Entering Gaussian System',b'/Users/'])
    doc=json.loads(z.read('frames.json'))
    assert doc['synthetic'] and doc['schema']=='molweave.path-g09/1'
    assert doc['source']==json.loads(handoff.read('frames.json'))['source']
    assert doc['sha256']==v['sha256'] and doc['differences']==v['differences']
    rows=list(csv.DictReader(z.read('frames.csv').decode('utf-8-sig').splitlines()))
    assert len(rows)==len(doc['frames'])==len(v['frames'])==3
    for i,(f,old,row) in enumerate(zip(doc['frames'],v['frames'],rows)):
        role=f['role']
        assert f=={k:x for k,x in old.items() if k!='log_index'}
        assert z.read(role+'/single.gjf')==handoff.read(role+'.gjf')
        assert z.read(role+'/geometry.xyz')==handoff.read(role+'.xyz')
        assert sha(handoff.read(role+'.gjf'))==f['gjf_sha256']
        assert row['log_sha256']==f['log_sha256']==json.loads(z.read(role+'/evidence.json'))['log_sha256']
        assert float(row['g09_eh'])==float(f['energy_printed_eh'])
    by={f['role']:f for f in doc['frames']}
    for d in doc['differences']:
        for field,name in [('energy_printed_eh','g09'),('energy_eh','xtb')]:
            x,y=[Decimal(str(by[d[k]][field])) for k in ('left','right')]
            assert abs(float((x-y)*Decimal(str(doc['eh_to_kj_mol'])))-d[name+'_kj_mol'])<1e-9
        assert abs(d['shift_kj_mol']-d['g09_kj_mol']+d['xtb_kj_mol'])<1e-9
    html=z.read('report.html')
    assert b'<script' not in html.lower() and '合成格式测试' in html.decode()
    Path(sys.argv[3]).write_bytes(html)
    print('PASS synthetic format only ·',len(names),'members, no raw logs, original XYZ, GJF, decimal differences and checksums')
`

async function offline(page,file) {
  const url=pathToFileURL(file).href,requests=[]
  const context=await page.context().browser().newContext({javaScriptEnabled:false})
  try {
    const p=await context.newPage()
    await p.route('**/*',r=>{
      if(r.request().url()===url) return r.continue()
      requests.push(r.request().url())
      return r.abort()
    })
    await p.goto(url)
    assert.match(await p.locator('body').textContent(),/合成格式测试，未执行 Gaussian/)
    assert.ok(await p.locator('table').count()>=2)
    assert.equal(await p.locator('iframe,script,object,embed').count(),0)
    assert.deepEqual(requests,[])
    await p.screenshot({path:file+'.png'})
  } finally {await context.close()}
}

module.exports=async ctx=>{
  const {page,el,act,type,work,env,python,shot,resize,boot,base,writes,reopen,pathG09Source}=ctx
  const hasSource=!!(pathG09Source||env.MW_WEB_XTB_PYTHON)
  if(!reopen&&hasSource&&!pathG09Source) assert.ok((await end(ctx)).real)
  if(reopen) {
    assert.equal(boot.capabilities.xtb.available,false)
    assert.equal(boot.capabilities.pyscf.available,false)
  }
  const source=hasSource?fs.readFileSync(pathG09Source||path.join(work,type+'-sender.zip')):Buffer.from(fake)
  const before=writes.length
  const name=ext=>path.join(work,type+'-FORMAT-ONLY-'+ext)
  const press=(s,key='Enter')=>el(s).press(key)
  const text=s=>el(s).textContent()
  const seen=s=>page.waitForSelector(s)
  const none=async s=>assert.equal(await page.locator(s).count(),0,s)
  const n=k=>writes.filter(w=>w.path===api+k).length
  const response=(url,id)=>page.waitForResponse(r=>r.url()===base+url&&(!id||r.request().postDataJSON().preview_id===id))
  const at=async(s,filename)=>{
    await el(s).evaluate(x=>x.scrollIntoView({block:'start'}))
    await shot('g09-'+filename)
  }
  const file=(buffer,i)=>({buffer,mimeType:'text/plain',name:sentinel+i+(i===1?'.OUT':'.log')})
  const pick=files=>page.setInputFiles('#pg-logs',files.map(file))
  const accept=()=>press('#pg-consent','Space')
  const open=async()=>{
    await reveal(page,act('pathReplay'))
    await press(act('pathReplay'))
    await press('#pr-kind-minima')
    await page.setInputFiles('#pr-zip',{name:sentinel+'.zip',mimeType:'application/zip',buffer:source})
    if(!hasSource) await page.route('**'+replay,r=>r.fulfill({json:exchange.fixture(source)}),{times:1})
    await press('#pr-consent','Space')
    const [res]=await Promise.all([response(replay),press('#pr-check')])
    assert.equal(res.status(),200,res.ok()?'':await res.text())
    await seen('#pr-title:focus')
    assert.ok(await el('#pp-open').isVisible()&&await el('#pg-open').isVisible())
    return res.json()
  }
  const v=await open()
  let logs,foreign
  const raw=name('handoff.zip')
  if(hasSource) {
    await press('#px-open')
    await seen('#px-scene canvas')
    const [res,d]=await Promise.all([response(handoff),page.waitForEvent('download'),press('#px-save')])
    assert.equal(res.status(),200)
    await d.saveAs(raw)
    await press('#px-open')
    const data=JSON.parse(execFileSync(python,['-B','-c',generate,raw],{env,encoding:'utf8'}))
    logs=data.slice(0,3).map(s=>Buffer.from(s,'base64'))
    foreign=Buffer.from(data[3],'base64')
  } else logs=roles.map(k=>Buffer.from(fake+k))
  assert.equal(n('preview'),0)
  await press('#pg-open')
  const selected=reopen?logs:[logs[2],logs[0],logs[1]]
  const verify=(res,files,id)=>{
    const req=res.request(),h=req.headers()
    assert.equal(h['content-type'],'application/octet-stream')
    assert.equal(h['x-molweave-sizes'],[source,...files].map(f=>f.length).join(','))
    assert.equal(h['x-molweave-sha256'],digest(source))
    assert.equal(h['x-molweave-check'],'confirm')
    assert.equal(h['x-molweave-export'],id?'confirm':undefined)
    assert.equal(h['x-molweave-preview'],id)
    assert.ok(!JSON.stringify(h).includes(sentinel))
    if(type!=='webkit') assert.ok(req.postDataBuffer().equals(Buffer.concat([source,...files])))
  }
  async function select(files) {
    const count=n('preview')
    await pick(files)
    await seen('#pg-consent:focus')
    assert.ok(await el('#pg-check').isDisabled()&&!await el('#pg-consent').isChecked())
    await accept()
    assert.equal(n('preview'),count)
    assert.ok(!(await text('#pg-body')).includes(sentinel))
  }
  const submit=async (files,status=200)=>{
    await select(files)
    const [res]=await Promise.all([response(api+'preview'),press('#pg-check')])
    assert.equal(res.status(),status,res.status()===status?'':(await res.text()).slice(0,240))
    verify(res,files)
    if(status!==200) {
      await seen('#pg-error:focus')
      assert.match(await text('#pg-error'),/日志|题行/)
      await none('#pg-result,#pg-save')
      return
    }
    await seen('#pg-title:focus,#pg-error:focus')
    assert.ok(await el('#pg-result').isVisible(),await text('#pg-error'))
    return res.json()
  }
  if(!reopen) {
    for(const invalid of [logs.slice(0,2),[...logs,logs[0]],[logs[0],Buffer.alloc(0),logs[2]],[logs[0],logs[1],Buffer.alloc(2**21+1)]]) {
      await pick(invalid)
      await seen('#pg-error')
      assert.ok(await el('#pg-consent').isDisabled())
    }
    assert.equal(n('preview'),0)
    if(hasSource) {
      await submit([logs[0],logs[0],logs[2]],422)
      await submit([logs[0],logs[1],logs[2].subarray(0,-36)],422)
      await submit([foreign,logs[1],logs[2]],422)
      console.log('PASS duplicate, truncated, wrong MW126 title rejected. No Gaussian execution.')
    }
  }
  if(hasSource) {
    if(!reopen) {
      const first=await submit(logs)
      const [revoked]=await Promise.all([response(api+'revoke',first.preview_id),press('#pg-open')])
      assert.equal(revoked.status(),200)
      assert.deepEqual(await revoked.json(),{revoked:true})
      assert.deepEqual(revoked.request().postDataJSON(),{preview_id:first.preview_id})
      await none('#pg-result,#pg-save')
      await press('#pg-open')
      assert.ok(await el('#pg-consent').isDisabled())
    }
    const review=await submit(selected),r=review.result
    assert.equal(r.synthetic,true)
    assert.ok(!(await text('#pg-body')).includes(sentinel))
    assert.equal(r.sha256,digest(source))
    assert.deepEqual(r.frames.map(f=>f.log_index),reopen?[1,2,3]:[2,3,1])
    assert.deepEqual(r.frames.map(f=>f.log_sha256),logs.map(digest))
    assert.match(await text('#pg-title'),/合成格式测试/)
    assert.match(await text('#pg-result'),/1 kJ\/mol/)
    assert.equal(n('download'),0)
    assert.ok(await el('#pg-save').isDisabled())
    if(!reopen) {
      await at('#pg-title','summary')
      await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
      await resize(320)
      await at('#pg-title','summary-320')
      await press('.pg-gaps > summary')
      await press('#pg-evidence > summary')
      for(const f of r.frames) {
        const sel='#pg-point-'+f.frame
        await press(sel+' > summary')
        const evidence=await text(sel)
        for(const x of [f.energy_printed_eh,f.energy_eh,f.log_sha256,f.title,'第 '+f.log_index+' 份',f.scf_line+' 行']) assert.ok(evidence.includes(String(x)),x)
      }
      await at('#pg-point-0','trace-320')
      assert.ok(await el('#pg-point-0 .pg-trace').evaluate(n=>n.scrollWidth<=n.clientWidth+1))
    }
    await press('#pg-share','Space')
    assert.equal(n('download'),0)
    const [res,d]=await Promise.all([response(api+'download'),page.waitForEvent('download'),press('#pg-save')])
    assert.equal(res.status(),200)
    verify(res,selected,review.preview_id)
    assert.equal(d.suggestedFilename(),'MW-path-G09.zip')
    const file=name(reopen?'second.zip':'first.zip')
    await d.saveAs(file)
    const hash=digest(fs.readFileSync(file))
    assert.equal(hash,res.headers()['x-molweave-zip-sha256'])
    await seen('#pg-saved:focus')
    await none('#pg-share,#pg-save')
    if(!reopen) {
      const html=name('report.html')
      execFileSync(python,['-B','-c',inspect,file,raw,html],{env,input:JSON.stringify(r),stdio:['pipe','inherit','inherit']})
      await offline(page,html)
      const denied=await page.request.post(base+api+'download',{data:Buffer.concat([source,...selected]),headers:{
        Origin:base,'X-MolWeave-Token':boot.token,'Content-Type':'application/octet-stream','X-MolWeave-Check':'confirm',
        'X-MolWeave-Export':'confirm','X-MolWeave-Preview':review.preview_id,'X-MolWeave-SHA256':r.sha256,
        'X-MolWeave-Sizes':[source,...selected].map(f=>f.length).join(',')},maxRedirects:0})
      assert.equal(denied.status(),409)
      await denied.dispose()
    } else {
      assert.equal(hash,reopen.hash)
      console.log('PASS',type,'engine-free restart and permuted order identical ZIP',v.package_version,hash,fake)
    }
    await press('#pg-clear')
    if(!reopen) await races({page,el,press,seen,none,pick,select,submit,response,logs,v,shot,type,resize})
    await press('#pg-open')
    await seen('#px-open')
    await page.keyboard.press('Escape')
    await seen(act('pathReplay')+':focus')
    assert.ok(writes.slice(before).every(w=>[replay,handoff,api+'preview',api+'download',api+'revoke'].includes(w.path)))
    return {hash}
  }
  if(!reopen) await races({page,el,press,seen,none,pick,select,submit,response,logs,v,shot,type,resize})
  await page.keyboard.press('Escape')
  await seen(act('pathReplay')+':focus')
  return {mock:true}
}

function example(v,logs,i=1) {
  const kj=4.3597447222060e-18*6.02214076e23/1000
  const frames=v.exchange.frames.map((f,index)=>{
    const xyz_sha256=digest('xyz'+index),g09_eh=[-101,-100.98,-101.0000001][index]
    return {...f,xyz_sha256,g09_eh,gjf_sha256:digest('job'+index),log_index:index+1,log_sha256:digest(logs[index]),
      title:`MW126-${index}-${f.role}-${v.sha256.slice(0,24)}-${xyz_sha256.slice(0,20)}`,
      title_line:12,orientation_line:24,scf_line:48,archive_line:54,energy_printed_eh:g09_eh.toFixed(9),
      conv:3.1e-9,cycles:1,iterations:[[1,g09_eh,3.12e-9,4e-8]],archive_rmsd:3.12e-9,archive_energy_eh:g09_eh,max_error_angstrom:1e-9}
  })
  const diff=(a,b)=>{
    const xtb_kj_mol=(frames[a].energy_eh-frames[b].energy_eh)*kj,g09_kj_mol=(frames[a].g09_eh-frames[b].g09_eh)*kj
    return {xtb_kj_mol,g09_kj_mol,shift_kj_mol:g09_kj_mol-xtb_kj_mol}
  }
  const differences=[[2,0],[1,0],[1,2]].map(([a,b])=>({left:roles[a],right:roles[b],...diff(a,b)}))
  frames.forEach((f,n)=>Object.assign(f,diff(n,0)))
  const order=k=>[...frames].sort((a,b)=>a[k]-b[k]).map(f=>f.role)
  const atoms=v.descent.peak.atoms,z={C:6,H:1,N:7,O:8,F:9}
  return {preview_id:String(i).padStart(32,'G'),expires_in:600,result:{
    sha256:v.sha256,package_version:v.package_version,descent_zip_sha256:v.descent.sha256,assignment:v.result.assignment,
    source:{...v.result.config,package_version:v.package_version,minima_zip_sha256:v.sha256,
      descent_zip_sha256:v.descent.sha256,assignment:v.result.assignment,dihedral_atoms:v.descent.result.config.dihedral_atoms},
    revision:'D.01',atoms_count:atoms.length,electrons:atoms.reduce((n,a)=>n+z[a.element],0),
    basis_functions:atoms.reduce((n,a)=>n+(a.element==='H'?5:14),0),
    route:'#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D',
    frames,xtb_order:order('energy_eh'),g09_order:order('g09_eh'),near_zero_kj_mol:1,
    differences,order_changed:differences.some(d=>Math.sign(d.xtb_kj_mol)!==Math.sign(d.g09_kj_mol)),
    warnings:[fake,'有读数相差不足 1 kJ/mol'],interpretation:fake+'用于异常交互核对。',synthetic:true}}
}
module.exports.example=example
module.exports.generate=generate

async function races({page,el,press,seen,none,pick,select,submit,response,logs,v,shot,resize}) {
  let mode='late',i=0,arrive,release,downloads=0
  page.on('download',()=>downloads++)
  const started=new Promise(resolve=>arrive=resolve)
  const wait=new Promise(resolve=>release=resolve)
  await page.route('**'+api+'revoke',r=>r.fulfill({json:{revoked:true}}))
  await page.route('**'+api+'preview',async r=>{
    const x=example(v,logs,++i)
    if(mode==='late') {arrive();await wait}
    if(mode==='wrong') x.result.frames[1].log_sha256=digest('wrong file')
    if(mode==='expires') x.expires_in=1
    await r.fulfill({json:x})
  })
  const revoking=id=>response(api+'revoke',id)
  await page.route('**'+api+'preview',r=>r.fulfill({status:408,json:{error:'本机未能及时收齐文件，请检查原件后重新确认。'}}),{times:1})
  await select(logs)
  await press('#pg-check')
  await seen('#pg-error:focus')
  assert.match(await el('#pg-error').textContent(),/未能及时收齐文件/)
  await none('#pg-result,#pg-save')
  await select(logs)
  await Promise.all([started,press('#pg-check')])
  await seen('#pg-cancel')
  await press('#pg-cancel')
  await none('#pg-result')
  mode='normal'
  const newer=await submit(logs)
  const revoked=revoking(example(v,logs,1).preview_id)
  release()
  await revoked
  await seen('#pg-result')
  await Promise.all([revoking(newer.preview_id),press('#pg-open')])
  await none('#pg-result')
  await press('#pg-open')
  for(mode of ['wrong','expires']) {
    await select(logs)
    const clear=revoking(example(v,logs,i+1).preview_id)
    await press('#pg-check')
    await clear
    await seen('#pg-error:focus')
    await none('#pg-result,#pg-save')
    assert.match(await el('#pg-error').textContent(),mode==='wrong'?/不符/:/过期/)
  }
  mode='normal'
  const first=await submit(logs)
  await page.emulateMedia({colorScheme:'dark',reducedMotion:'reduce'})
  await resize(320)
  await el('#pg-title').evaluate(n=>n.scrollIntoView({block:'start'}))
  await shot('g09-synthetic-320')
  await page.route('**'+api+'download',r=>r.fulfill({status:409,json:{error:'测试预览过期。'}}),{times:1})
  await press('#pg-share','Space')
  await Promise.all([revoking(first.preview_id),press('#pg-save')])
  await seen('#pg-error:focus')
  await none('#pg-result')
  const next=await submit(logs)
  let sent,resume,done
  const hold=new Promise(resolve=>resume=resolve)
  const sending=new Promise(resolve=>sent=resolve)
  const finish=new Promise(resolve=>done=resolve)
  await page.route('**'+api+'download',async r=>{
    sent()
    await hold
    try {await r.fulfill({status:409,json:{error:'迟到的错误不得覆盖下一次操作。'}})} catch {} finally {done()}
  },{times:1})
  await press('#pg-share','Space')
  await Promise.all([sending,press('#pg-save')])
  try {
    await Promise.all([revoking(next.preview_id),pick([logs[0],logs[1],Buffer.from('same name changed bytes')])])
  } finally {resume()}
  await finish
  await none('#pg-result,#pg-save')
  assert.equal(await el('#pg-error').textContent(),'')
  assert.ok(!await el('#pg-consent').isChecked())
  assert.equal(downloads,0)
  const last=await submit(logs)
  await Promise.all([revoking(last.preview_id),press('#pg-clear')])
  await none('#pg-result')
  console.log('PASS',fake,'408, late preview, revoke exact ticket, collapse, hash mismatch, expiry, failed and late save, recovery')
}
