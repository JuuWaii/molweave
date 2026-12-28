// Real offline project, empty discovery, history and child creation. Positive
// comparison controls use synthetic endpoint replies. Explicit MW_WEB_XTB_PYTHON
// additionally exercises two local ethyl alcohol single points, then reopens without it.
const {execFileSync}=require('node:child_process')
const assert=require('node:assert/strict')
const sha=value=>require('node:crypto').createHash('sha256').update(value).digest('hex')
const root='/frame/energies/',list=root+'list',preview=root+'preview',download=root+'download'
const sample='乙醇 · 同名示例'
function fixtures(source,group) {
  const candidates=[[1,'xtb'],[1,'pbe0'],[1,'pbe0'],[2,'xtb'],[2,'pbe0'],[3,'xtb']].map(([frame,method],i)=>({
    name:sample+' <img src=x> TEST ONLY',updated_at:'2026-12-01T10:00:00Z',frame,position:group.frames[frame-1].position,
    method,project_id:sha('project'+(i===2?1:i)).slice(0,32),run_id:sha('run'+i).slice(0,12),
    sha256:sha('evidence'+i),plan_id:method==='xtb'?'xtb-gfn2':'pbe0-svp',charge:0,multiplicity:1
  }))
  const receipt={source,candidates,warnings:['合成测试 · 仅验证工作台流程']}
  function response(selections) {
    const chosen=selections.map(pair=>candidates.find(c=>c.project_id===pair.project_id&&c.run_id===pair.run_id&&c.sha256===pair.sha256))
    const rows=[...new Set(chosen.map(x=>x.frame))].sort().map(frame=>({frame,position:group.frames[frame-1].position,xtb:null,pbe0:null}))
    const methods=[]
    for(const id of ['xtb','pbe0']) {
      const items=chosen.filter(x=>x.method===id)
      if(!items.length) continue
      const xtb=id==='xtb',count=items.length,energies=items.map(x=>xtb?-10+x.frame/100:-100-x.frame/100)
      const min=Math.min(...energies)
      methods.push({id,plan_id:items[0].plan_id,version:'TEST',label:id,method:xtb?'GFN2-xTB':'PBE0',
        engine:xtb?'tblite':'pyscf',basis:xtb?null:'def2-SVP',count,
        zero_frames:count===1?[]:[items[energies.indexOf(min)].frame]})
      items.forEach(({frame,project_id,run_id},i)=>{
        rows.find(r=>r.frame===frame)[id]={project_id,run_id,energy_eh:energies[i],
          relative_kj_mol:count===1?null:(energies[i]-min)*2625.49964,xyz_sha256:group.frames[frame-1].xyz_sha256}
      })
    }
    return {source,rows,methods,expires_in:600,preview_id:'_'.repeat(32),warnings:receipt.warnings}
  }
  return {receipt,response}
}
module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,calculate,job,python,env,reopen})=>{
  const geometry=env.MW_WEB_FRAME_GEOMETRY==='1'?require('./frame-geometry.cjs'):null
  const helpers={page,el,click,go,wait,shot,resize,post,latest,writes,act,base,type,calculate,job,python,env,reopen}
  page.setDefaultTimeout(20000)
  const a=k=>act('energy'+k),s=k=>act('sdf'+k),f=k=>act('frame'+k)
  const open='.sdf-origin '+a('Open'),track='.trajectory-launch '+a('Open')
  const press=(sel,key='Enter')=>el(sel).press(key)
  const waitUI=()=>page.waitForSelector('#energy-work[aria-busy=false]',{state:'attached'})
  const count=sel=>page.locator(sel).count()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog[open]',{state:'detached'})
  }
  const hist=async()=>{await click(act('history'));await wait();await page.waitForSelector('#choice-search')}
  const reads=[],downloads=[]
  page.on('request',r=>{
    if(r.method()==='GET'&&r.url().includes('/api/projects/')) reads.push(r.url())
  })
  page.on('download',d=>downloads.push(d.suggestedFilename()))
  const original=async pid=>{
    await hist()
    await page.fill('#choice-search','#'+pid)
    await press(act('open')+':visible')
    await wait()
  }
  const verify=async({pid,points})=>{
    await original(pid)
    const v=await post(open,list)
    await waitUI()
    assert.equal(v.candidates.length,2)
    await press(a('Bulk'))
    const view=await post(a('Preview'),preview)
    await waitUI()
    assert.equal(await count('.energy-table tbody tr'),2,await page.innerText('#energy-status'))
    const min=Math.min(...points.map(x=>x.energy))
    for(const [i,p] of points.entries()){
      const entry=view.rows[i]
      assert.equal(entry.frame,p.frame)
      assert.equal(entry.position,p.position)
      assert.equal(entry.xtb.run_id,p.job)
      assert.equal(entry.xtb.project_id,p.id)
      assert.equal(entry.xtb.energy_eh,p.energy)
      assert.equal(entry.xtb.relative_kj_mol,(p.energy-min)*2625.49964)
      assert.equal(entry.pbe0,null)
    }
    const [dl]=await Promise.all([page.waitForEvent('download'),press(a('Zip'))])
    assert.equal(dl.suggestedFilename(),'MolWeave-frame-energies.zip')
    execFileSync(python,['-B','-c',String.raw`
import csv,hashlib,io,json,sys,zipfile
d=json.load(sys.stdin)
del d['preview_id'],d['expires_in']
with zipfile.ZipFile(sys.argv[1]) as z:
 names=set(z.namelist())
 assert set(json.loads(z.read('manifest.json'))['files'])==names
 assert {line[66:]:line[:64] for line in z.read('SHA256SUMS').decode().splitlines()}=={n:hashlib.sha256(z.read(n)).hexdigest() for n in names-{'SHA256SUMS'}}
 assert json.loads(z.read('energies.json'))==d
 rows=list(csv.DictReader(io.StringIO(z.read('energies.csv').decode('utf-8-sig'))))
 assert len(rows)==2
 for x,v in zip(rows,d['rows']):
  assert int(x['frame'])==v['frame'] and int(x['sdf_position'])==v['position']
  for col in ('energy_eh','relative_kj_mol'):
   assert x['pbe0_'+col]=='' and float(x['xtb_'+col])==v['xtb'][col]
`,await dl.path()],{env,input:JSON.stringify(view)})
    if(geometry) await geometry.measured({...helpers,view,points,waitUI})
    console.log('PASS',type,'actual ethanol xTB projects, CSV JSON SHA256SUMS',reopen?'reopened without engine':'new results')
  }
  if(reopen) {
    await verify(reopen)
    const series=['geometry','geometry/svg','geometry/download']
    assert.deepEqual(writes.map(w=>w.path.split(root)[1]),['list','preview','download',
      ...(geometry?[...series,'geometry',...series,...series]:[])])
    return
  }
  await press(act('molfileOpen'))
  await press('.sdf-example summary')
  await post(s('Try'),'/molfile/preview')
  await press(s('Mode'))
  for(const i of [3,1,2]) await press(s('Mark')+'[data-i="'+i+'"]')
  await post(s('Check'),'/molfile/group')
  await press(s('Setup'))
  await page.fill('#sdf-name',sample)
  await press(s('Direction'))
  await page.fill('#sdf-charge','0')
  await page.fill('#sdf-multiplicity','1')
  await page.check('#sdf-confirm')
  const parent=await post(s('Create'),'/molfile/project')
  assert.ok(!writes.some(r=>r.path.includes(root)))
  const empty=await post(open,list)
  await waitUI()
  assert.deepEqual(latest(list),{source:'sdf',plan_id:null,updated_at:parent.updated_at,system_id:'s1',group_sha256:parent.sdf_group.group_sha256})
  assert.deepEqual(empty.candidates,[])
  assert.equal(await count(a('Preview')),0)
  await shot('energy-empty')
  await press(a('Start'))
  assert.equal(await page.inputValue('#origin-frame'),'')
  await post(f('Jump')+'[data-frame="2"]','/frame/preview')
  await page.fill('#origin-name',sample)
  await press(f('Direction')+'[data-i="0"]')
  await page.check('#origin-consent')
  const child=await post(f('Create'),'/frame/project')
  const i=child.plans.findIndex(p=>p.id==='xtb-gfn2')
  await click(act('focus')+'[data-i="'+i+'"]')
  await post(act('selectPlan'),'/select')
  const n=reads.length
  await hist()
  await shot('energy-history')
  const visible=act('open')+':visible'
  assert.equal(await count(visible),2)
  await page.fill('#choice-search','原帧2  GFN2 原条 1')
  assert.equal(await count(visible),1)
  assert.equal(await el(visible).getAttribute('data-project'),child.id)
  await page.fill('#choice-search','无结果示例')
  assert.ok(await el('#no-match').isVisible())
  await page.fill('#choice-search',parent.id.slice(0,8))
  assert.equal(await count(visible),2)
  await page.fill('#choice-search','#'+parent.id.slice(0,8))
  assert.equal(await count(visible),1)
  assert.equal(reads.length,n)
  await press(visible)
  await wait()
  const x=parent.plans.findIndex(p=>p.id==='xtb-gfn2')
  await click(act('focus')+'[data-i="'+x+'"]')
  await post(act('selectPlan'),'/select')
  await press(s('Trajectory'))
  const p=await post(act('confirm'),'/trajectory/sdf')
  const mapped=await post(track,list)
  await waitUI()
  assert.deepEqual(latest(list),{source:'trajectory',source_run_id:p.results[0].run_id,system_id:'s1',plan_id:'xtb-gfn2',updated_at:p.updated_at})
  assert.deepEqual(mapped.candidates,[])
  assert.equal(mapped.source.group_sha256,parent.sdf_group.group_sha256)
  await close()
  const {source}=await post(open,list)
  await waitUI()
  assert.equal(source.source_run_id,null)
  await close()
  console.log('PASS',type,'real offline SDF, unselected plan, no automatic lookup, same-name history, saved child without run, mapped source boundary')

  // Only replace the three read-only endpoints for this project, explicitly.
  const baseline=writes.length
  const {receipt,response}=fixtures(source,p.sdf_group)
  const url=base+'/api/projects/'+parent.id
  const parentJSON=async()=>await (await fetch(url)).json()
  const before=await parentJSON()
  await page.route(url+list,r=>r.fulfill({json:receipt}))
  await page.route(url+preview,r=>r.fulfill({json:response(r.request().postDataJSON().selections)}))
  await page.route(url+download,r=>r.fulfill({status:409,json:{error:'TEST_ONLY'}}))
  const present=async(sel,tail=preview,code=200)=>{
    const view=await post(sel,tail,code)
    await waitUI()
    return view
  }
  const pick=(m,frame,value=0)=>`[data-energy-pick="${m}"][data-frame="${frame}"][value="${value}"]`
  const status=()=>page.innerText('#energy-status')
  const selected=()=>page.innerText('#energy-selected')
  await present(open,list)
  assert.equal(await count('#energy-work img'),0)
  assert.ok(await el(a('Preview')).isDisabled())
  assert.match(await selected(),/已选 0/)
  await press(a('Bulk'))
  assert.match(await selected(),/已选 4/)
  assert.ok(!await page.isChecked(pick('pbe0',1)))
  await press('.energy-multiple summary')
  await press(pick('pbe0',1,1),'Space')
  assert.match(await selected(),/已选 5/)
  await shot('energy-pick')
  const full=await present(a('Preview'))
  assert.equal(full.rows[0].pbe0.run_id,receipt.candidates[2].run_id)
  assert.equal(await count('[data-energy-row]'),3)
  assert.match(await page.innerText('[data-energy-row="3"]'),/未找到/)
  assert.match(await page.innerText('#energy-work'),/零点 · 原帧 1.*零点 · 原帧 2/s)
  await shot('energy-partial')
  await press(a('Edit'))
  await press(a('Common'))
  assert.match(await selected(),/已选 4/)
  const shared=await present(a('Preview'))
  assert.deepEqual(shared.rows.map(x=>x.frame),[1,2])
  assert.equal(shared.rows[0].pbe0.run_id,receipt.candidates[2].run_id)
  await present(a('Zip'),download,409)
  assert.deepEqual(latest(download),{...latest(preview),preview_id:shared.preview_id})
  assert.match(await status(),/重新查找/)
  assert.equal(await count('.energy-table'),0)
  await press(a('Clear'))
  await page.selectOption('#energy-filter','all')
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await press(pick('xtb',1),'Space')
  await shot('energy-mobile')
  await present(a('Preview'))
  assert.equal(await count('.energy-table meter'),0)
  assert.match(await page.innerText('.energy-table'),/未选择/)
  await shot('energy-single')
  await press(a('Edit'))
  await press(a('Bulk'))
  await present(a('Preview'))
  await shot('energy-mobile-result')
  await press('#energy-raw summary')
  await shot('energy-precise')
  const calls=writes.length
  await el(a('Zip')).evaluate(b=>{
    const now=Date.now
    try {Date.now=()=>now()+601000;b.click()} finally {Date.now=now}
  })
  assert.equal(writes.length,calls)
  assert.match(await status(),/过期/)
  assert.equal(await count('.energy-table'),0)
  await page.route(url+preview,r=>{
    const wrong=response(r.request().postDataJSON().selections)
    wrong.rows[0].xtb.relative_kj_mol=5
    return r.fulfill({json:wrong})
  },{times:1})
  await present(a('Preview'))
  assert.match(await status(),/无法核对/)
  assert.equal(await count(a('Zip')),0)
  await page.route(url+preview,r=>r.fulfill({status:409,json:{error:'原帧 2 的 GFN2-xTB 记录未通过核验。TEST_ONLY'}}),{times:1})
  await present(a('Preview'),preview,409)
  assert.match(await status(),/原帧 2 · SDF 原条 1 的 GFN2-xTB/)
  assert.doesNotMatch(await status(),/TEST_ONLY/)
  assert.match(await page.innerText(a('Refresh')),/清空选择/)
  await page.route(url+preview,r=>r.fulfill({status:422,json:{error:'TEST_ONLY'}}),{times:1})
  await present(a('Preview'),preview,422)
  assert.match(await status(),/调整选择/)
  assert.match(await selected(),/已选 4/)
  console.log('PASS',type,'synthetic duplicates, no implicit choices, partial and common subsets, keyboard and dark mobile, bad zero, 409, expiry, 422')

  for(const exit of ['cancel','close']) {
    let release,end
    const received=page.waitForRequest(r=>r.url()===url+preview)
    const gate=new Promise(r=>{release=r}),ended=new Promise(r=>{end=r})
    await page.route(url+preview,async r=>{
      const data=response(r.request().postDataJSON().selections)
      await gate
      try {await r.fulfill({json:data})} catch { /* aborted */ } finally {end()}
    },{times:1})
    const start=writes.length
    await Promise.all([received,el(a('Preview')).evaluate(b=>{b.click();b.click()})])
    await page.waitForSelector('#energy-work[aria-busy=true]',{state:'attached'})
    try {
      if(exit==='cancel') {
        // Keyboard focus must stay on cancel after several failed requests.
        await page.waitForSelector(a('Stop')+':focus')
        await page.keyboard.press('Enter')
        await waitUI()
        assert.match(await status(),/取消/)
      } else await close()
    } finally {release()}
    await ended
    assert.equal(writes.length,start+1)
    assert.equal(await count('.energy-table'),0)
    if(exit==='cancel') assert.match(await status(),/取消/)
  }
  await page.route(url+list,r=>r.fulfill({json:{...receipt,source:mapped.source}}),{times:1})
  await present(open,list)
  assert.match(await status(),/无法核对/)
  await present(a('Refresh'),list)
  assert.match(await selected(),/已选 0/)
  await close()
  assert.ok(writes.slice(baseline).every(x=>[list,preview,download].some(t=>x.path.endsWith(t))))
  assert.deepEqual(await parentJSON(),before)
  assert.deepEqual(downloads,[])
  console.log('PASS',type,'abort and late responses, double-submit, wrong trajectory, recover, no mutation or downloads')
  if(geometry) {
    await geometry.synthetic({...helpers,parent:p,receipt,response,waitUI,present,open,close,url,track,mapped})
    assert.deepEqual(await parentJSON(),before)
  }
  if(!calculate) return
  for(const tail of [list,preview,download]) await page.unroute(url+tail)
  await resize(1280)
  const points=[]
  for(const frame of [1,3]) {
    if(points.length) await original(parent.id)
    await press('.sdf-origin '+f('Open'))
    const view=await post(f('Jump')+'[data-frame="'+frame+'"]','/frame/preview')
    await page.fill('#origin-name','单点复核示例')
    await press(f('Direction')+'[data-i="0"]')
    await page.check('#origin-consent')
    const copy=await post(f('Create'),'/frame/project')
    const i=copy.plans.findIndex(p=>p.id==='xtb-gfn2')
    await click(act('focus')+'[data-i="'+i+'"]')
    const selected=await post(act('selectPlan'),'/select')
    await click('[data-engine=xtb]')
    await page.check('#consent')
    const saved=await job(selected,'confirm')
    const point=saved.results.at(-1)
    assert.equal(point.engine,'xtb')
    points.push({frame,position:view.origin.sdf.position,job:point.run_id,id:saved.id,energy:point.energy_eh,...(geometry?{xyz:view.xyz}:{})})
  }
  const replay={pid:parent.id,points}
  await verify(replay)
  assert.deepEqual(await parentJSON(),before)
  return replay
}
