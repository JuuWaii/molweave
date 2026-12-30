// Actual loopback server and persistent records, synthetic SCF worker on the
// first boot only. No solver, no third-party traffic, no precomputed archive.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const {pathToFileURL}=require('node:url')

function audit(python,env,file,view,project) {
  execFileSync(python,['-B','-c',String.raw`
import csv, hashlib, io, json, sys, zipfile
from xml.etree import ElementTree as ET
view, pid = json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as bundle:
    assert bundle.testzip() is None and sorted(bundle.namelist()) == sorted(view['files'])
    files = {n:bundle.read(n) for n in bundle.namelist()}
sha = lambda b: hashlib.sha256(b).hexdigest()
assert files['SHA256SUMS'].decode() == ''.join(
    f'{sha(files[k])}  {k}\n' for k in sorted(files) if k!='SHA256SUMS')
for name, data in files.items():
    s = data.decode('utf-8-sig')
    assert all(x not in s for x in [view['preview_id'],pid,'run_id','/Users/','.venv/','<script','created_at'])
    if name.endswith(('.svg','.html')):
        assert 'PBE' in s and 'kJ/mol' in s and 'src="http' not in s
assert ET.fromstring(files['comparison.svg']).tag.endswith('svg')
d = json.loads(files['review.json'])
assert d['kind']=='metal-review' and d['model']['structure_file_sha256']==sha(files['structure.xyz'])
assert len(files['structure.xyz'].splitlines())==21 and len(d['records'])==len(view['records'])
for k in ['version','change_eh','change_kj_mol','sign_changed']:
    assert view[k]==d[k]
def rows(name):
    assert files[name].startswith(b'\xef\xbb\xbf')
    return list(csv.DictReader(io.StringIO(files[name].decode('utf-8-sig'))))
gaps, states, trace = map(rows,['gaps.csv','states.csv','scf.csv'])
assert len(states)==2*len(d['records']) and len(gaps)==2*len(d['records'])-1
assert len(trace)==sum(int(t['cycles']) for t in states)
for i,(r,original) in enumerate(zip(d['records'],view['records'])):
    for k in ['method','producer_version','record_sha256','source_sha256','xyz_sha256','delta_eh','delta_kj_mol','selection','settings','occupations']:
        assert r[k]==original[k]
    method = r['method'].upper()
    assert gaps[i]['quantity']==method and float(gaps[i]['value_eh'])==r['delta_eh']
    assert float(gaps[i]['value_kj_mol'])==r['delta_kj_mol']
    for j,t in enumerate(r['states']):
        row=states[2*i+j]
        assert row['method']==method and int(row['multiplicity'])==t['multiplicity']
        assert float(row['energy_eh'])==t['energy_eh']==original['states'][j]['energy_eh']
        assert len(t['trace'])==t['cycles'] and t['occupations'] and t['converged']
    assert r['delta_eh']==r['states'][1]['energy_eh']-r['states'][0]['energy_eh']
if len(gaps)==3:
    assert float(gaps[2]['value_eh'])==float(gaps[1]['value_eh'])-float(gaps[0]['value_eh'])==d['change_eh']
    assert float(gaps[2]['value_kj_mol'])==d['change_kj_mol']
`,file],{env,input:JSON.stringify([view,project.id])})
}

// Simulate a recipient opening only the downloaded standalone page, with
// both script execution and network access disabled.
async function offline(page,python,env,file,view) {
  const target=file+'.html'
  execFileSync(python,['-B','-c',`
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as pack, open(sys.argv[2],'xb') as out:
    out.write(pack.read('index.html'))
`,file,target],{env})
  // WebKit's offline emulation also blocks file: navigation. Permit
  // only this one file in both engines and fail on any other request.
  const url=pathToFileURL(target).href,external=[]
  const context=await page.context().browser().newContext({javaScriptEnabled:false})
  try {
    await context.route('**/*',route=>route.request().url()===url?route.continue():route.abort())
    context.on('request',r=>{if(r.url()!==url) external.push(r.resourceType())})
    const reader=await context.newPage()
    await reader.goto(url)
    assert.equal(await reader.locator('script,iframe,object').count(),0)
    assert.equal(await reader.locator('svg').count(),1)
    const tables=await reader.locator('table').allTextContents()
    assert.ok(tables.length>=4&&tables.some(t=>t.includes(String(view.change_eh))))
    const shown=await reader.locator('body').textContent()
    for(const r of view.records) assert.ok(shown.includes(r.record_sha256)&&shown.includes(r.method.toUpperCase()))
    await reader.screenshot({path:file+'-offline.png'})
    await reader.setViewportSize({width:320,height:844})
    await reader.screenshot({path:file+'-narrow.png'})
    assert.deepEqual(external,[])
    console.log('PASS single local HTML, scripts disabled, no network or secondary requests')
  } finally {await context.close()}
}

module.exports=async({page,el,go,wait,shot,resize,post,latest,writes,act,base,boot,type,work,python,env,reopen})=>{
  const a=x=>act('metal'+x),root='/metal-spin/',key=(s,k='Enter')=>el(s).press(k)
  const response=name=>page.waitForResponse(r=>r.url().endsWith(root+name))
  const text=s=>el(s).textContent()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const direct=(name,data)=>page.request.post(base+'/api/projects/'+p.id+root+name,{data,
    headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const all=async()=>post(a('History'),root+'history')
  const read=async id=>{
    const r=await post(a('Read')+'[data-run="'+id+'"]',root+'result')
    await page.waitForSelector('#mp-result')
    assert.equal(r.run_id,id)
    assert.equal(await page.locator('#mc-review,#mc-confirm').count(),0)
    return r
  }
  const chosen=(ids)=>({updated_at:p.updated_at,plan_id:p.selected_plan_id,run_ids:ids})
  const exportBody=(v,ids)=>({...chosen(ids),preview_id:v.preview_id,confirmed:true})
  const preview=async(...ids)=>{
    if(ids.length===2) {
      await page.selectOption('#mc-other',ids[1])
      assert.match(await text(a('Compare')),/两种方法/)
      assert.ok((await text('#mc-scope')).includes(ids[1]))
    }
    const [reply]=await Promise.all([response('compare'),key(a('Compare'))])
    assert.equal(reply.status(),200)
    const v=await reply.json()
    assert.deepEqual(latest(root+'compare'),chosen(ids))
    await page.waitForSelector('#mc-review h3:focus')
    assert.equal(await el('#mc-confirm').isChecked(),false)
    assert.ok(await el(a('Download')).isDisabled())
    const shown=await text('#mc-review')
    assert.equal(v.records.length,ids.length)
    for(const file of v.files) assert.ok(shown.includes(file))
    for(const r of v.records) {
      assert.ok(ids.includes(r.run_id)&&shown.includes(r.record_sha256)&&shown.includes(r.xyz_sha256))
      for(const t of r.states) {
        assert.ok(shown.includes(String(t.energy_eh))&&shown.includes(t.n_alpha+' / '+t.n_beta))
        assert.ok(shown.includes(t.s2+' ℏ²'))
      }
      assert.ok(shown.includes(String(r.delta_eh))&&shown.includes(String(r.delta_kj_mol)))
    }
    if(ids.length===2) {
      assert.deepEqual(v.records.map(x=>x.method),['pbe','pbe0'])
      assert.equal(v.change_eh,v.records[1].delta_eh-v.records[0].delta_eh)
      assert.ok(v.sign_changed&&v.change_eh>0)
      assert.match(shown,/符号相反/)
      assert.ok(shown.includes('+'+v.change_eh+' Eh')&&shown.includes('+'+v.change_kj_mol+' kJ/mol'))
      assert.ok((await text('#mc-shift')).startsWith('+'))
    } else {
      assert.equal(v.sign_changed,null)
      assert.equal(v.change_eh,null)
      assert.doesNotMatch(shown,/Δ\(PBE0\) − Δ\(PBE\)/)
    }
    assert.match(shown,/自旋污染/)
    return v
  }
  const save=async(v,ids,label)=>{
    await key('#mc-confirm','Space')
    const [download,reply]=await Promise.all([page.waitForEvent('download'),response('compare-export'),key(a('Download'))])
    assert.equal(reply.status(),200)
    assert.equal(download.suggestedFilename(),'MolWeave-metal-review.zip')
    const body=exportBody(v,ids)
    assert.deepEqual(latest(root+'compare-export'),body)
    const file=path.join(work,type+'-metal-'+label+'.zip')
    await download.saveAs(file)
    await page.waitForSelector('#mp-history [role=status]')
    assert.equal(await page.locator('#mc-confirm,#mc-review').count(),0)
    audit(python,env,file,v,p)
    assert.equal((await direct('compare-export',body)).status(),409)
    return file
  }
  const launch=async(method,donors)=>{
    await post(a('Open'),root+'inspect')
    await page.waitForSelector('#ms-work[aria-busy=false]')
    await key('#ms-center','Space')
    for(const n of donors) await key('[data-ms-donor="'+n+'"]','Space')
    const first=method==='pbe'?'1':'5'
    for(const [id,value] of Object.entries({ox:'2',shell:'yes',first,second:first==='5'?'1':'5'}))
      await page.selectOption('#ms-'+id,value)
    await post(a('Preview'),root+'preview')
    await page.selectOption('#mp-method',method)
    const v=await post(a('RunPreview'),root+'run-preview')
    assert.ok(v.ready)
    await key('#mp-confirm','Space')
    const job=await post(a('Run'),root+'run')
    await page.waitForSelector('#mp-result')
    assert.ok((await text('#mp-result')).includes(job.metal_run_id))
    return job.metal_run_id
  }
  let p
  if(!reopen) {
    await key(act('examples'))
    const i=boot.examples.findIndex(e=>e.name==='六水合铁(II)')
    assert.ok(i>=0)
    await key(act('example')+'[data-i="'+i+'"]')
    await post('#generate','/api/projects')
    p=await post(act('selectPlan'),'/select')
    assert.equal(p.selected_plan_id,'metal-dft')
    await go(2)
    const oxygen=[2,5,8,11,14,17]
    const hybrid=await launch('pbe0',oxygen)
    assert.equal(await page.locator('#mc-other').count(),0)
    assert.match(await text('.mc-choice'),/没有同一原件的 PBE 成功记录/)
    assert.ok(!latest(root+'compare'))
    const single=await preview(hybrid)
    await shot('metal-single')
    await save(single,[hybrid],'single')
    await close()
    const pbe=await launch('pbe',[...oxygen].reverse())
    assert.equal(await page.inputValue('#mc-other'),'')
    assert.equal(await page.locator('#mc-other option').count(),2)
    const ids=[pbe,hybrid],v=await preview(...ids)
    await shot('metal-methods')
    await key('#mc-proof summary')
    await shot('metal-proof')
    const file=await save(v,ids,'both')
    await close()
    const again=await launch('pbe',oxygen)
    assert.equal((await direct('compare',chosen([pbe,again]))).status(),409)
    await post(a('Refresh'),root+'history')
    await read(hybrid)
    assert.deepEqual(await page.locator('#mc-other option').evaluateAll(list=>list.map(x=>x.value)),['',again,pbe])
    // Hold a second independent server permit over the cold restart.
    const fresh=await direct('compare',chosen(ids))
    assert.equal(fresh.status(),200)
    assert.equal(writes.filter(w=>w.path.endsWith(root+'run')).length,3)
    assert.deepEqual(await (await page.request.get(base+'/api/projects/'+p.id)).json(),p)
    console.log('PASS',type,'synthetic worker only, single and dual offline packages checked')
    return {p,pbe,hybrid,file,old:exportBody(await fresh.json(),ids)}
  }

  p=reopen.p
  const {hybrid,pbe}=reopen,ids=[hybrid,pbe]
  assert.equal((await direct('compare-export',reopen.old)).status(),409)
  await key(act('history'))
  await page.fill('#choice-search','#'+p.id.slice(0,8))
  await key(act('open')+'[data-project="'+p.id+'"]')
  await wait()
  await page.waitForSelector(a('History'))
  await go(2)
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  const h=await all()
  assert.equal(h.active,null)
  assert.equal(h.history.filter(r=>r.status==='success').length,3)
  await read(hybrid)
  await shot('metal-selector-dark')
  const v=await preview(...ids)
  await shot('metal-reversed-dark')
  await key(a('Copy'))
  await page.waitForFunction(()=>document.querySelector('#mc-copy').textContent.length>0)
  const fallback=page.locator('#mc-copy textarea')
  if(await fallback.count()) assert.match(await fallback.inputValue(),/方法\tPBE\tPBE0/)
  else assert.match(await text('#mc-copy'),/已复制/)
  await key('#mc-proof summary')
  await key('#mc-confirm','Space')
  await shot('metal-sharing-dark')
  const revoked=response('compare-revoke')
  await key(a('Read'))
  assert.equal((await revoked).status(),200)
  assert.equal(latest(root+'compare-revoke').preview_id,v.preview_id)
  assert.equal((await direct('compare-export',exportBody(v,ids))).status(),409)
  await page.waitForSelector('#mp-result')
  assert.equal(await page.locator('#mc-review,#mc-confirm').count(),0)
  assert.equal(await page.inputValue('#mc-other'),'')
  // Inject a short UI deadline; server revocation is real.
  await page.route('**'+root+'compare',async route=>{
    const reply=await route.fetch()
    await route.fulfill({response:reply,json:{...await reply.json(),expires_in:2}})
  },{times:1})
  const short=await preview(hybrid)
  await key('#mc-confirm','Space')
  await response('compare-revoke')
  await page.waitForSelector('#mp-history [role=alert]')
  assert.match(await text('#mp-history'),/过期/)
  assert.equal(latest(root+'compare-revoke').preview_id,short.preview_id)
  assert.equal(await page.locator('#mc-review,#mc-confirm').count(),0)
  await post(a('Refresh'),root+'history')
  await read(hybrid)
  const toDamage=await preview(...ids)
  await key('#mc-confirm','Space')
  // A second, unselected-as-base log changes between preview and export.
  assert.match(p.id,/^[a-f0-9]{32}$/)
  const dir=path.join(env.MOLWEAVE_HOME,p.id,'metal-spin-local')
  const folder=fs.readdirSync(dir).find(n=>n.startsWith(pbe+'-'))
  assert.match(folder,/^[a-f0-9]{12}-[a-f0-9]{64}$/)
  const log=path.join(dir,folder,'output.log'),raw=fs.readFileSync(log)
  let unexpected=false
  const notice=()=>{unexpected=true}
  page.on('download',notice)
  try {
    fs.appendFileSync(log,'\n')
    await post(a('Download'),root+'compare-export',409)
    await page.waitForSelector('#mp-history [role=alert]')
    assert.equal(await page.locator('#mc-review,#mc-confirm,#mp-delta').count(),0)
    assert.equal(unexpected,false)
    await shot('metal-refusal-dark')
  } finally {
    fs.writeFileSync(log,raw)
    page.off('download',notice)
  }
  assert.equal((await direct('compare-export',exportBody(toDamage,ids))).status(),409)
  await post(a('Refresh'),root+'history')
  await read(hybrid)
  // Late approved response must not repopulate the dialog after Escape.
  let release,notify
  const gate=new Promise(resolve=>{release=resolve}),issue=new Promise(resolve=>{notify=resolve})
  await page.route('**'+root+'compare',async route=>{
    const reply=await route.fetch()
    notify(await reply.json())
    await gate
    await route.fulfill({response:reply})
  },{times:1})
  await key(a('Compare'))
  const late=await issue
  await close()
  await page.waitForSelector(a('History')+':focus')
  await all()
  const abandoned=response('compare-revoke')
  release()
  assert.equal((await abandoned).status(),200)
  assert.equal(latest(root+'compare-revoke').preview_id,late.preview_id)
  assert.equal(await page.locator('#mc-review,#mc-confirm').count(),0)
  await read(hybrid)
  const fresh=await preview(...ids)
  const file=await save(fresh,ids,'reverse')
  assert.ok(fs.readFileSync(file).equals(fs.readFileSync(reopen.file)),'reverse selection should yield identical bytes')
  await close()
  await offline(page,python,env,file,fresh)
  assert.deepEqual(await (await page.request.get(base+'/api/projects/'+p.id)).json(),p)
  assert.ok(writes.every(r=>/\/metal-spin\/(history|result|compare|compare-export|compare-revoke)$/.test(r.path)))
  console.log('PASS',type,'no engine after restart, reversed order, stale and damaged evidence refused, identical archive')
}
