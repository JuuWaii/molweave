// Real loopback workbench. Only get CPU consent when the caller opts in.
// Default: preview only. Opt-in: Li(H2O)+ (Li second); optional 24-atom diglyme.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')
const sha=data=>require('node:crypto').createHash('sha256').update(data).digest('hex')
const id='li-cp-pbe0-svp',preview='/pyscf/li-cp/preview',route='/pyscf/difference'
const example='二甘醇二甲醚与锂离子'
const xyz='4\nsynthetic test\nO 0 0 0\nLi 0 -1.95 0\nH .757 .586 0\nH -.757 .586 0\n'
const near=(a,b)=>assert.ok(Number.isFinite(a)&&Math.abs(a-b)<1e-7,`${a} != ${b}`)

module.exports=async function cp({page,el,click,go,wait,shot,resize,post,latest,plan,job,writes,act,base,boot,type,env,work,python,reopen}) {
  const has=selector=>page.locator(selector).count()
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const confirm=act('confirm'),check='#li-cp-fragments',cpu='#consent',review=act('liCpPreview')
  const runs=()=>writes.filter(w=>w.path.endsWith('/run'))
  const noGeneric=async()=>{
    assert.equal(await has('[data-engine=pyscf],[data-import],'+act('liPreview')),0)
    assert.equal(await has(review),1)
    assert.match(await page.innerText('.cp-theory'),/Li⁺/)
  }
  const section=async selector=>{
    const s=await post(selector,route)
    await page.waitForSelector('#diff-root:not([aria-busy])')
    assert.ok(await el('#diff-canvas').isVisible(),await page.innerText('#diff-status'))
    assert.doesNotMatch(await page.innerText('#diff-root'),/水片段|水分子/)
    return s
  }
  const download=async selector=>{
    const [d]=await Promise.all([page.waitForEvent('download',{timeout:45000}),click(selector)])
    const file=path.join(work,type+'-'+d.suggestedFilename())
    await d.saveAs(file)
    return file
  }
  if(reopen) {
    assert.equal(boot.capabilities.pyscf.available,false)
    await click(act('history'))
    await click(act('open')+`[data-i="${boot.projects.findIndex(p=>p.id===reopen.id)}"]`)
    await page.waitForSelector(act('differenceOpen'))
    const plane=await section(act('differenceOpen'))
    assert.equal(plane.cube_sha256,reopen.hash)
    let lineCSV=''
    if(env.MW_WEB_DIFFERENCE_LINE==='1') {
      const bytes=fs.readFileSync(await download('#diff-files a[download$=".cube"]'))
      assert.equal(sha(bytes),plane.cube_sha256)
      const grid=bytes.toString('ascii').trim().split(/\r?\n/).slice(6+plane.atoms.length).join(' ').trim().split(/\s+/).map(Number)
      assert.equal(grid.length,65**3)
      const gridValue=([i,j,k])=>grid[((i-1)*65+j-1)*65+k-1]
      lineCSV=await require('./difference-line.cjs')({page,el,act,click,shot,resize,writes,work,type,base,pid:reopen.id,plane,gridValue})
    }
    await close()
    await go(4)
    const zip=await download(act('export'))
    execFileSync(python,['-c',`import hashlib,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    def take(end):
        f, = [p for p in z.namelist() if p.endswith(end)]
        return z.read(f)
    assert hashlib.sha256(take('-pyscf-difference.cube')).hexdigest()==sys.argv[2]
    assert take('difference.vmd') and take('difference.csv')
    if sys.argv[3]:
        import csv, io
        with open(sys.argv[3],encoding="utf-8") as f:
            screen=list(csv.reader(f))
        report=list(csv.reader(io.StringIO(take('/density-line/line.csv').decode('utf-8-sig'))))
        assert len(screen)==len(report)==202 and screen[0][:23]==report[0][:23]
        for a,b in zip(screen[1:],report[1:]):
            assert list(map(float,a[:14]))==list(map(float,b[:14])) and a[14:23]==b[14:23]
        for ext in ['json','png','svg']:
            assert take('/density-line/line.'+ext)
        print('PASS report curve, 201 direct and CUBE readings and all common columns match browser export')
    for name in ['report.html','report.md']:
        assert b"CP" in z.read(name)
`,zip,reopen.hash,lineCSV],{env,stdio:'inherit'})
    assert.equal(runs().length,0)
    console.log('PASS service restart with no PySCF, existing field verified, explicit ZIP original hash, VMD file and reports')
    return
  }

  const real=Boolean(env.MW_WEB_PYSCF_PYTHON),full=env.MW_WEB_LI_CP_FULL==='1'
  const p=await plan(example,'li-pbe0-svp')
  assert.ok(p.plans.some(v=>v.id===id))
  const fork=await post(act('liCpFork'),'/fork')
  assert.equal(fork.project.systems[0].text,p.systems[0].text)
  assert.match(await page.inputValue('#direction'),/BSSE/)
  const first=await post('#generate','/projects')
  assert.ok(first.id!==p.id&&first.selected_plan_id===null)
  assert.equal(first.plans[0].id,id)
  assert.deepEqual(first.results,[])
  await shot('cp-plans')
  const original=await post(act('selectPlan'),'/select')
  assert.equal(original.selected_plan_id,id)
  await noGeneric()
  assert.match(await page.innerText('.cp-theory'),/Li24/)
  await shot('cp-input')
  const view=await post(review,preview)
  assert.deepEqual(latest(preview),{plan_id:id})
  assert.equal(view.ready,real)
  assert.equal(view.scf_count,5)
  assert.equal(view.electrons,76)
  assert.equal(view.source_sha256,sha(p.systems[0].text))
  assert.equal(view.timeout,600)
  assert.deepEqual(view.cp_fragments.map(g=>g.electrons),[2,74])
  assert.deepEqual(view.cp_fragments[0].atoms,[24])
  assert.deepEqual(view.cp_fragments[1].atoms,Array.from({length:23},(_,i)=>i+1))
  await page.waitForSelector('dialog.li-cp-modal')
  assert.match(await page.innerText('dialog'),/600 秒/)
  await shot('cp-preview')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await shot('cp-preview-mobile')
  await click('dialog .li-files summary')
  await el('dialog .li-files').scrollIntoViewIfNeeded()
  await shot('cp-xyz-mobile')
  if(real) {
    await el(cpu).press('Space')
    assert.ok(await el(confirm).isDisabled())
    await el(check).press('Space')
    assert.ok(await el(confirm).isEnabled())
    await el(cpu).press('Space')
    assert.ok(await el(confirm).isDisabled())
    await shot('cp-check-mobile')
  } else {
    assert.match(await page.innerText('dialog'),/MOLWEAVE_PYSCF_PYTHON/)
    assert.equal(await has(check+','+cpu+','+confirm),0)
  }
  await close()
  await resize(1380)
  await page.emulateMedia({colorScheme:'light'})
  await page.route(base+'/api/projects/'+original.id+preview,r=>r.fulfill({json:{...view,cp_fragments:[...view.cp_fragments].reverse()}}),{times:1})
  await click(review)
  await page.waitForSelector('#notice.error')
  assert.equal(await has(check),0)
  assert.equal(runs().length,0)
  assert.deepEqual(await (await fetch(base+'/api/projects/'+p.id)).json(),p)
  console.log('PASS original single point preserved, 24-atom draft, 2+74 electrons, no generic submission, swapped fragments blocked')
  let chosen=original
  if(!full) {
    await click(act('new'))
    await click(act('examples'))
    const index=boot.examples.findIndex(x=>x.name===example)
    await click(act('example')+`[data-i="${index}"]`)
    await click('[data-cp-direction]')
    assert.match(await page.inputValue('#direction'),/BSSE/)
    await page.fill('[data-system=name]','合成水合锂')
    await page.fill('[data-system=text]',xyz)
    await page.fill('[data-system=charge]','')
    const invalid=await post('#generate','/projects')
    assert.ok(!invalid.plans.some(v=>v.id===id))
    assert.ok(invalid.li_cp_reason)
    await go(0)
    await page.fill('[data-system=charge]','1')
    const valid=await post('#generate','/projects')
    assert.equal(valid.plans[0].id,id,valid.li_cp_reason)
    chosen=await post(act('selectPlan'),'/select')
    await noGeneric()
    assert.match(await page.innerText('.cp-theory'),/Li2/)
  }
  const v=await post(review,preview)
  assert.ok(v.preview_id!==view.preview_id)
  assert.equal(v.electrons,full?76:12)
  assert.deepEqual(v.cp_fragments[0].atoms,[full?24:2])
  assert.equal(runs().length,0)
  if(!real) {
    await close()
    console.log('PASS no-engine preview only, example shortcut, charge required, Li can be second')
    // A synthetic, local form test only. Never send this article to a resolver.
    await go(4)
    await click(act('library'))
    await click(act('importRefs'))
    const doi='10.5555/mw-cp-synthetic'
    const article={id:'cp-local-test',type:'article-journal',title:'单锂方法核对模拟样本（非真实论文）',
      'container-title':'本机合成测试刊',author:[{family:'测试',given:'甲'}],volume:'1',page:'1–2',
      issued:{'date-parts':[[new Date().getFullYear()-1,5,1]]},DOI:doi}
    await page.selectOption('#import-refs [name=format]','csl-json')
    await page.fill('#ref-text',JSON.stringify([article]))
    await post(act('cslPreview'),'/literature/import/preview')
    await page.check('[name=authorized]')
    const books=await post('#import-refs button[type=submit]','/literature/import')
    const n=books.literature.findIndex(x=>x.doi===doi)
    assert.ok(n>=0)
    const card='[data-reference="'+n+'"] '
    if(await has(card+'.book-details:not([open])')) await click(card+'.book-details>summary')
    await click(card+'.review>summary')
    await click(card+act('review'))
    assert.equal(await has('[name=li_gas_single_point]'),0)
    assert.equal(await has('[name=li_counterpoise]:required:not(:checked)'),1)
    const fields={source_url:'https://example.invalid/mw-cp-synthetic',method:'RKS PBE0',basis:'def2-SVP',
      locator:'本机合成样本 2.1',relevance:'合成模拟核对反平衡校正声明，仅测试提交路径'}
    for(const [name,value] of Object.entries(fields)) await page.fill('#review-form [name='+name+']',value)
    await page.check('[name=li_counterpoise]')
    await page.check('#review-form [name=confirmed]')
    await shot('cp-review')
    const reviewed=await post('#review-form button[type=submit]','/review')
    assert.equal(latest('/review').li_counterpoise,true)
    assert.ok(!Object.hasOwn(latest('/review'),'li_gas_single_point'))
    const row=reviewed.literature.find(x=>x.doi===doi)
    assert.equal(row.user_review.li_counterpoise,true)
    assert.ok(!reviewed.selected_literature_ids.includes(row.id))
    console.log('PASS synthetic local review with a separate CP declaration and no automatic selection')
    return
  }
  assert.ok(!await el(check).isChecked()&&!await el(cpu).isChecked())
  await page.check(check)
  assert.ok(await el(confirm).isDisabled())
  await page.check(cpu)
  assert.equal(runs().length,0)
  const time=Date.now()
  const done=await job(chosen,'confirm')
  const r=done.results[0]
  assert.equal(runs().length,1)
  assert.deepEqual(latest('/pyscf/li-cp/run'),{plan_id:id,preview_id:v.preview_id,confirm_fragments:true,consent:true})
  assert.equal(r.plan_id,id)
  assert.deepEqual(r.cp_fragments,v.cp_fragments)
  assert.ok(r.steps.every(x=>x.converged))
  const [ab,a,ag,b,bg]=r.steps.map(x=>x.energy_eh)
  near(r.interaction_kj_mol,(ab-a-b)*r.eh_to_kj_mol)
  near(r.interaction_cp_kj_mol,(ab-ag-bg)*r.eh_to_kj_mol)
  near(r.bsse_kj_mol,r.interaction_cp_kj_mol-r.interaction_kj_mol)
  assert.equal(await has('.cp-result'),1)
  await shot('cp-results')
  await click('.cp-result summary')
  assert.equal(await has('.cp-result tbody tr'),5)
  for(const step of r.steps) assert.ok((await page.innerText('.cp-result')).includes(String(step.energy_eh)))
  await el('.cp-result details').scrollIntoViewIfNeeded()
  await shot('cp-energy')
  console.log('PASS real Li+',v.atom_count,'atoms RKS PySCF five steps raw / CP / correction kJ/mol',r.interaction_kj_mol,r.interaction_cp_kj_mol,r.bsse_kj_mol,(Date.now()-time)/1000,'s')
  const firstSection=await section(act('differenceOpen'))
  assert.deepEqual(firstSection.cp_fragments,v.cp_fragments)
  for(const atom of firstSection.atoms) assert.equal(atom.fragment,atom.element==='Li'?1:2)
  assert.ok(firstSection.minimum.value<0&&firstSection.maximum.value>0)
  assert.ok(await el('#diff-sitesOnly').isChecked())
  await shot('cp-section')
  await page.uncheck('#diff-sitesOnly')
  await page.uncheck('#diff-atoms')
  assert.ok(await el('#diff-sitesOnly').isDisabled())
  await page.check('#diff-atoms')
  await page.check('#diff-sitesOnly')
  const cube=fs.readFileSync(await download('#diff-files a[download$=".cube"]'))
  assert.equal(sha(cube),r.density_difference.cube_sha256)
  const values=cube.toString('ascii').trim().split(/\r?\n/).slice(6+v.atom_count).join(' ').trim().split(/\s+/).map(Number)
  assert.equal(values.length,65**3)
  const at=([x,y,z])=>values[(x-1)*65**2+(y-1)*65+z-1]
  const png=fs.readFileSync(await download(act('differencePNG')))
  assert.equal(png.toString('ascii',1,4),'PNG')
  const csv=fs.readFileSync(await download(act('differenceCSV')),'utf8').trim().split(/\r?\n/)
  assert.match(csv.shift(),/li_plus_atom_index/)
  assert.equal(csv.length,4225)
  for(const row of csv) {
    const c=row.split(',')
    assert.equal(Number(c[8]),at(c.slice(2,5).map(Number)))
    assert.equal(c[11],id)
    assert.equal(Number(c[12]),v.cp_fragments[0].atoms[0])
    assert.equal(c.at(-1),firstSection.cube_sha256)
  }
  for(const axis of 'xyz') {
    const button=act('differenceAxis')+`[data-axis="${axis}"]`
    if(await el(button).getAttribute('aria-pressed')==='true') continue
    const s=await section(button)
    const [u,w]=s.axes.map(k=>'xyz'.indexOf(k))
    const ijk=[s.index,s.index,s.index]
    for(let j=0;j<65;j++) for(let i=0;i<65;i++) {
      ijk[u]=i+1
      ijk[w]=j+1
      assert.equal(s.values[j][i],at(ijk))
    }
  }
  const sites=firstSection.atoms.filter(a=>['Li','O'].includes(a.element))
  assert.equal(await has('#diff-site option'),sites.length*2-1)
  const o=firstSection.atoms.find(a=>a.element==='O')
  await page.selectOption('#diff-site',{label:'O'+o.index+' 原子位置'})
  const site=await section(act('differenceSite'))
  const ijk=o.xyz_angstrom.map((x,i)=>1+Math.round((x-site.origin_angstrom[i])/site.step_angstrom[i]))
  assert.equal(site.index,ijk['xyz'.indexOf(site.axis)])
  assert.ok((await page.innerText('#diff-sample')).includes(ijk.join(' · ')))
  await section(act('differenceMax'))
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await shot('cp-section-mobile')
  await page.locator('#diff-content summary').last().click()
  await el('#diff-info').scrollIntoViewIfNeeded()
  await shot('cp-source-mobile')
  await close()
  await el('.cp-result').scrollIntoViewIfNeeded()
  await shot('cp-energy-mobile')
  assert.ok(await el('.cp-result .diff-table').evaluate(e=>e.scrollWidth<=e.clientWidth+1))
  assert.ok(await el('.cp-result td:last-child').evaluate(e=>e.scrollWidth<=e.clientWidth+1))
  assert.ok(!writes.some(x=>x.path.includes('/assistant')))
  assert.equal(runs().length,1)
  console.log('PASS real interaction plane identity, raw 65³, 4225-row CSV, PNG, axes, dark 320 px and no AI')
  return {id:done.id,hash:sha(cube)}
}
