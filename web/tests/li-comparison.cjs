// Browser-only test. Default responses are synthetic. Optional explicit QA copies use the real offline service.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const sha=s=>require('node:crypto').createHash('sha256').update(s).digest('hex')

const manifest=env=>JSON.parse(fs.readFileSync(env.MW_WEB_LI_QA,'utf8'))
exports.seed=env=>{
  const ids=manifest(env)
  for(const key of ['xtb','1','2','3','empty','relaxed']) {
    const id=ids[key]
    assert.match(id,/^[a-f0-9]{32}$/)
    const from=path.join(path.dirname(env.MW_WEB_LI_QA),id),to=path.join(env.MOLWEAVE_HOME,id)
    fs.mkdirSync(to,{recursive:true})
    fs.copyFileSync(path.join(from,'project.json'),path.join(to,'project.json'))
    fs.cpSync(path.join(from,'files'),path.join(to,'files'),{recursive:true,mode:fs.constants.COPYFILE_FICLONE})
  }
}

function verifyZip(file,v,env,python) {
  execFileSync(python,['-B','-c',String.raw`
from hashlib import sha256
import json, sys, zipfile
view = json.load(sys.stdin)
with zipfile.ZipFile(sys.argv[1]) as z:
    names = set(z.namelist())
    assert {"comparison.csv","comparison.json","manifest.json","README.txt","SHA256SUMS"} <= names
    assert set(json.loads(z.read("manifest.json"))["files"]) == names
    expected = {name: sha256(z.read(name)).hexdigest() for name in names - {"SHA256SUMS"}}
    assert {line[66:]:line[:64] for line in z.read("SHA256SUMS").decode().splitlines()} == expected
    data = json.loads(z.read("comparison.json"))
    assert data["rows"] == view["rows"]
    for side in ("xtb", "pbe0"):
        key = side + "_zero_source_index"
        assert data[key] == view[key]
    for name in names:
        assert not name.endswith((".xyz",".log","project.json"))
        text = z.read(name).decode()
        assert not any(p["name"] in text for p in view["projects"])
        assert view["preview_id"] not in text
`,file],{env,input:JSON.stringify(v)})
}

exports.exercise=async ctx=>{
  const {page,el,click,shot,resize,post,latest,writes,act,env,boot,work,python,type}=ctx
  const real=Boolean(env.MW_WEB_LI_QA)
  const ids=real?manifest(env):await simulate(ctx)
  const bytes=()=>real?Object.values(ids).map(id=>{
    const dir=path.join(env.MOLWEAVE_HOME,id)
    return fs.readdirSync(dir,{recursive:true}).sort().flatMap(name=>{
      const file=path.join(dir,name)
      return fs.statSync(file).isFile()?[[name,sha(fs.readFileSync(file))]]:[]
    })
  }):[]
  const before=bytes(),start=writes.length,reads=[]
  page.on('request',req=>{
    if(req.method()==='GET'&&/\/api\/projects\/[a-f0-9]{32}$/.test(req.url())) reads.push(req.url().split('/').at(-1))
  })
  await click(act('history'))
  const i=boot.projects.findIndex(x=>x.id===ids.xtb)
  assert.ok(i>=0)
  await click(act('open')+`[data-i="${i}"]`)
  await page.waitForSelector(act('liCompareStart'))
  await shot('li-xtb-results')
  await el(act('liCompareStart')).press('Enter')
  assert.equal(await page.inputValue('#li-source-index'),'')
  assert.ok(await el(act('liFrameDraft')).isDisabled())
  assert.ok(await page.locator('#li-source-index:focus').count())
  const sources=await page.locator('#li-source-index option').allTextContents()
  assert.deepEqual(sources.slice(1),['原帧 3 · 批内 1','原帧 1 · 批内 2','原帧 2 · 批内 3'])
  await shot('li-choices')
  await el(act('liPickProjects')).press('Enter')
  await page.waitForSelector('[data-li-project]')
  assert.deepEqual(reads,[ids.xtb])
  assert.equal(writes.length,start)
  assert.deepEqual(await page.locator('[data-li-project]').evaluateAll(nodes=>nodes.map(x=>x.value)),['','',''])
  const line=n=>`[data-li-source="${n}"] `,select=(n,key)=>page.selectOption(line(n)+'[data-li-project]',ids[key]||'')
  const read=async(n,key=n,code=200)=>{
    const count=writes.length
    await select(n,key)
    assert.equal(writes.length,count)
    assert.equal(await page.locator(line(n)+'[data-li-run]').count(),0)
    const r=await post(line(n)+act('liReadRuns'),'/xtb/li/runs',code)
    assert.equal(latest('/xtb/li/runs').project_id,ids[key])
    if(code!==200) {
      await page.waitForSelector('.modal-notice.error')
      assert.ok((await page.innerText(line(n)+'.li-runs')).includes(r.error))
      return
    }
    const target=line(n)+'[data-li-run]'
    assert.equal(await page.inputValue(target),'')
    assert.ok((await page.innerText(line(n)+'.li-target')).includes(ids[key]))
    assert.ok((await page.innerText(line(n)+'.li-target')).includes(r.name))
    assert.ok(await el(act('liComparePreview')).isDisabled())
    await page.selectOption(target,r.runs[0].run_id)
    assert.ok((await page.innerText(line(n)+'.li-point')).includes(r.runs[0].run_id))
  }
  const preview=async(indices,code=200)=>{
    assert.match(await page.innerText('#li-note'),/待核对构型/)
    const v=await post(act('liComparePreview'),'/xtb/li/preview',code)
    assert.deepEqual(latest('/xtb/li/preview').pairs.map(x=>x.source_index),indices)
    if(code!==200) {
      await page.waitForSelector('.modal-notice.error')
      assert.equal(await page.locator('.li-energy').count(),0)
      assert.match(await page.innerText('#li-note'),/核对未通过/)
      return
    }
    await page.waitForSelector('.li-energy')
    assert.match(await page.innerText('#li-note'),/已核对.*可下载/)
    assert.equal(await page.locator('#li-work img').count(),0)
    assert.deepEqual(v.rows.map(x=>x.source_index),indices)
    assert.deepEqual(v.rows.map(x=>x.frame_index),indices.map(n=>[3,1,2].indexOf(n)+1))
    assert.equal(v.matched_count,indices.length)
    for(const row of v.rows) {
      for(const m of ['xtb','pbe0']) {
        const number=await page.innerText(`[data-li-result="${row.source_index}"] .${m} strong`)
        assert.ok(Math.abs(Number(number)-row[m+'_relative_kj_mol'])<1e-5)
      }
    }
    return v
  }
  await read(3,'empty',409)
  await read(3)
  await read(2,3)
  assert.match(await page.innerText('#li-note'),/不同项目/)
  assert.ok(await el(act('liComparePreview')).isDisabled())
  await read(2,'relaxed')
  await preview([3,2],409)
  await shot('li-relaxed-rejected')
  await read(2,1)
  await preview([3,2],409)
  await read(2)
  await page.emulateMedia({colorScheme:'dark'})
  for(const width of [390,320]) {
    await resize(width)
    await el(line(2)+'[data-li-run]').scrollIntoViewIfNeeded()
    const dimensions=await page.locator('dialog[open]').evaluate(dialog=>{
      dialog.scrollLeft=200
      return [dialog.clientWidth,dialog.scrollWidth,dialog.scrollLeft]
    })
    console.log('chosen widths / overflow',width,...dimensions)
    await shot('li-picker-'+width)
    assert.equal(dimensions[2],0)
  }
  const subset=await preview([3,2])
  assert.equal(subset.xtb_zero_source_index,2)
  assert.equal(subset.pbe0_zero_source_index,real?2:3)
  await shot('li-subset-mobile')
  await click('.li-raw summary')
  assert.ok((await page.innerText('.li-raw')).includes(String(subset.rows[0].pbe0_energy_eh)))
  await shot('li-records-mobile')
  await select(3,'')
  assert.doesNotMatch(await page.innerText('#li-note'),/已核对|可下载/)
  assert.equal(await page.locator(act('liCompareZip')).count(),0)
  await read(3)
  await read(1)
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  const all=await preview([3,1,2])
  await shot('li-full')
  if(real) {
    for(const row of all.rows) {
      const i=row.source_index-1
      assert.ok(Math.abs(row.xtb_relative_kj_mol-[0,5.28142,17.19846][i])<1e-4)
      assert.ok(Math.abs(row.pbe0_relative_kj_mol-[0,9.46265,26.89648][i])<1e-4)
    }
    const [download]=await Promise.all([page.waitForEvent('download'),click(act('liCompareZip'))])
    const file=path.join(work,type+'-li-comparison.zip')
    await download.saveAs(file)
    verifyZip(file,all,env,python)
    assert.ok(await el(act('liCompareZip')).isDisabled())
    assert.match(await page.innerText('#li-note'),/已生成 ZIP.*重新核对/)
    await shot('li-downloaded')
    console.log('PASS real old project + 0.13 PBE0, subset zeros at 2 and ZIP',all.rows.map(r=>[r.source_index,r.xtb_relative_kj_mol,r.pbe0_relative_kj_mol]))
  } else {
    await click(act('liCompareZip'))
    await page.waitForSelector('.modal-notice.error')
    assert.equal(await page.locator(act('liCompareZip')).count(),0)
    assert.match(await page.innerText('#li-note'),/下载未完成/)
    console.log('PASS synthetic independent method minima, stale download rejection')
  }
  assert.deepEqual(latest('/xtb/li/download'),{...latest('/xtb/li/preview'),preview_id:all.preview_id,confirmed:true})
  assert.deepEqual(reads,[ids.xtb])
  await page.keyboard.press('Escape')
  await page.waitForSelector('dialog',{state:'hidden'})
  await click(act('liCompareOpen'))
  assert.equal(await page.inputValue('#li-source-index'),'')
  assert.equal(await page.locator('[data-li-project]').count(),0)
  await page.selectOption('#li-source-index','2')
  const draft=await post(act('liFrameDraft'),'/xtb/li/draft')
  assert.deepEqual(latest('/xtb/li/draft'),{plan_id:'xtb-gfn2',run_id:draft.run_id,source_index:2})
  assert.equal(draft.frame_index,3)
  await page.waitForSelector('#generate')
  assert.ok(writes.slice(start).every(w=>w.path.startsWith('/api/projects/'+ids.xtb+'/xtb/li/')))
  await shot('li-draft')
  const p=await post('#generate','/projects')
  assert.ok(!Object.values(ids).includes(p.id))
  assert.ok(!p.selected_plan_id&&!p.results.length&&!p.literature.length)
  assert.equal(p.systems[0].text,draft.xyz)
  assert.match(await page.innerText('.plan-info h2'),/单锂/)
  const selected=await post(act('selectPlan'),'/select')
  assert.equal(selected.selected_plan_id,'li-pbe0-svp')
  const v=await post(act('liPreview'),'/pyscf/li/preview')
  assert.equal(v.source_sha256,draft.sha256)
  assert.equal(v.ready,Boolean(env.MW_WEB_PYSCF_PYTHON))
  assert.ok(writes.slice(start).every(w=>!w.path.endsWith('/run')))
  assert.deepEqual(bytes(),before)
  if(real) console.log('PASS unchanged project / artifact hashes',before.flat().length)
  console.log('PASS source 2 = batch 3, no inherited results, no automatic reads/jobs, relaxed/wrong frames refused')
}

// Deliberately make the two zero points different in this synthetic test.
exports.sample=function sample(p,raw) {
  const marker='MolWeave GFN2-xTB Angstrom charge=1 multiplicity=1'
  const frames=[1,2,3],indices=[3,1,2],plan_id='xtb-gfn2',system_id='s1'
  const settings={role:'complex',format:'xyz',charge:1,multiplicity:1}
  if(!p) {
    const atoms=['O','H','H','Li'].map(element=>({element}))
    p={id:'f'.repeat(32),version:'0.10.0',selected_plan_id:plan_id,plans:[{id:plan_id,ready:true}],files:[],
      systems:[{...settings,id:system_id}],structures:[{...settings,id:system_id,atoms}]}
    raw=frames.map(i=>`4\nTEST\nO 0 0 0\nH 0.757 0.586 0\nH -0.757 0.586 0\nLi 0 -2.${i} 0\n`).join('')
  }
  const n=p.structures[0].atoms.length,rows=raw.trim().split(/\r?\n/)
  const xyz=i=>[n,marker,...rows.slice((n+2)*(i-1)+2,(n+2)*i),''].join('\n')
  const hashes={input_sha256:sha('TEST input'),output_sha256:sha('TEST output'),raw_sha256:sha('TEST raw')}
  const source={origin_sha256:sha('TEST origin'),engine:'trajectory',source:'trajectory',status:'success',system_id,plan_id,run_id:'a'.repeat(12),
    values:[{label:'帧数',value:3},{label:'每帧原子数',value:n}]}
  const r={...source,values:[],engine:'xtb-batch',source:'xtb-batch',batch_source:'trajectory',
    run_id:'b'.repeat(12),source_run_id:source.run_id,source_sha256:sha(raw),input_sha256:sha(indices.map(xyz).join('')),
    method:'GFN2-xTB',basis:'内置参数化原子轨道',calculation_plan_id:plan_id,atom_count:n,charge:1,multiplicity:1,indices,available_count:3,
    frame_count:3,success_count:3,complete:true,lowest_frame:2,selected_measurements:[],
    frames:indices.map((i,k)=>({...hashes,tblite:'test',frame_index:k+1,source_index:i,status:'success',frame_sha256:sha(xyz(i)),
      energy_eh:-10+i/1000,relative_kj_mol:(i-1)*2.62549964,max_force_eh_bohr:.1}))}
  p.results=[source,r]
  const file=(id,run_id,name,sha256)=>({id,run_id,scope:'result',system_id,kind:'xyz',sha256,size:raw.length,
    path:`results/${run_id}/${name}`,url:`/api/projects/${p.id}/files/${id}`})
  p.files.push(file('origin',source.run_id,'trajectory/source.json',source.origin_sha256),file('raw',source.run_id,'trajectory/trajectory.xyz',r.source_sha256),
    file('frames',r.run_id,'xtb-batch/input/frames.xyz',r.input_sha256))
  const ids={xtb:p.id,empty:'e'.repeat(32),relaxed:'d'.repeat(32)}
  const records={}
  for(const i of [...frames,'relaxed','empty']) {
    const ident=ids[i]??=String(i).repeat(32)
    records[ident]={project_id:ident,run_id:r.run_id,name:'TEST <img> '+i,version:'0.13.0',warnings:[],
      runs:i==='empty'?[]:[{run_id:ident.slice(0,12),energy_eh:-30-(Number(i)||0)/1000,source_sha256:sha('TEST'+i)}]}
  }
  const draft=i=>({plan_id:'li-pbe0-svp',run_id:r.run_id,source_run_id:source.run_id,source_index:i,
    frame_index:indices.indexOf(i)+1,xyz:xyz(i),sha256:sha(xyz(i)),warnings:[],
    project:{name:'TEST',direction:'气相固定几何 PBE0/def2-SVP 单点复算',solvent:'',
      systems:[{...settings,text:xyz(i),name:'TEST'}]}})
  const chosen=new Map(indices.map(i=>[i,{...records[ids[i]],...records[ids[i]].runs[0]}]))
  function preview(pairs) {
    const projects=pairs.map(pair=>({...pair,name:records[pair.project_id].name,version:'0.13.0'}))
    const rows=pairs.map(({source_index:i,project_id:id,run_id})=>{
      const f=r.frames.find(x=>x.source_index===i),a=records[id].runs[0]
      const proof=Object.fromEntries(Object.entries(hashes).flatMap(([k,v])=>[['pbe0_'+k,v],['xtb_'+k,v]]))
      return {...proof,version:records[id].version,pbe0_geometry_sha256:sha('TEST geometry'),source_index:i,frame_index:f.frame_index,project_id:id,run_id,max_delta_angstrom:1e-10,
        xtb_frame_sha256:f.frame_sha256,pbe0_source_sha256:a.source_sha256,xtb_energy_eh:f.energy_eh,pbe0_energy_eh:a.energy_eh}
    })
    const view={geometry:'fixed',charge:1,multiplicity:1,atom_count:n,coordinate_tolerance_angstrom:5.01e-9,
      kj_mol_per_eh:2625.49964,preview_id:'TEST-ONLY',project_id:p.id,run_id:r.run_id,source_run_id:source.run_id,
      frame_count:3,matched_count:rows.length,projects,rows,warnings:['TEST <img src=x>'],
      xtb:{project_id:p.id,version:p.version,basis:r.basis,run_id:r.run_id,source_run_id:source.run_id,method:'GFN2-xTB',medium:'gas',
        electronic_temperature_k:300,accuracy:.1,max_iter:250,tblite:'test'},
      pbe0:{method:'PBE0',basis:'def2-SVP',medium:'gas',reference:'RKS',grid_level:3,conv_tol:1e-10,
        max_cycle:80,density_fitting:false,threads:1,pyscf:'test'}}
    for(const key of ['xtb','pbe0']) {
      const energy=key+'_energy_eh',min=Math.min(...rows.map(x=>x[energy]))
      view[key+'_zero_source_index']=rows.find(x=>x[energy]===min).source_index
      for(const row of rows) row[key+'_relative_kj_mol']=(row[energy]-min)*2625.49964
    }
    return view
  }
  return {p,r,ids,records,chosen,preview,draft}
}

async function simulate({page,base,boot,plan}) {
  const p=await plan('二甘醇二甲醚与锂离子','xtb-gfn2')
  const {ids,records,preview,draft}=exports.sample(p,boot.xtb_batch_example)
  boot.projects=[p,...Object.values(records).map(x=>({id:x.project_id,name:x.name,selected_plan_id:'li-pbe0-svp'}))]
  const one=base+'/api/projects/'+p.id
  await page.route(base+'/api/bootstrap',route=>route.fulfill({json:boot}))
  await page.route(one,route=>route.fulfill({json:p}))
  await page.route(one+'/xtb/li/*',route=>{
    const req=route.request(),body=req.postDataJSON(),op=req.url().split('/').at(-1)
    const reject=error=>route.fulfill({status:409,json:{error}})
    if(op==='draft') return route.fulfill({json:draft(body.source_index)})
    if(op==='runs') return body.project_id===ids.empty?reject('TEST 无可用记录'):route.fulfill({json:records[body.project_id]})
    if(op==='preview') return body.pairs.every(pair=>pair.project_id===ids[pair.source_index])?
      route.fulfill({json:preview(body.pairs)}):reject('TEST 构型不符')
    return reject('TEST 预览过期')
  })
  return ids
}
