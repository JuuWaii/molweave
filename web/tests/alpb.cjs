// Local integration only. Use an in-page clipboard substitute; never read or write the OS clipboard.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {execFileSync}=require('node:child_process')

module.exports=async function alpb({page,el,click,go,shot,resize,post,latest,plan,job,calculate,writes,
  act,boot,type,python,work,env,wait}) {
  const capture=async (selector,name)=>{
    await el(selector).evaluate(node=>node.scrollIntoView({block:'center'}))
    await shot(name)
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
  }
  const get=async (selector,name)=>{
    const [file]=await Promise.all([page.waitForEvent('download'),click(selector)])
    if(name) assert.equal(file.suggestedFilename(),name)
    const save=path.join(work,name||type+'-pair.zip')
    await file.saveAs(save)
    return save
  }
  const files={cff:'CITATION.cff',enw:'MolWeave.enw',ris:'MolWeave.ris',bib:'MolWeave.bib'}
  const record=boot.software_citation
  assert.equal(record.version,boot.version)
  const downloads=[]
  page.on('request',req=>{
    if(req.url().includes('/api/software/')) downloads.push(new URL(req.url()).pathname)
  })
  await page.evaluate(()=>{
    window.testCopies=[]
    Object.defineProperty(navigator,'clipboard',{value:{async writeText(value) {
      if(window.testCopies.length===2) throw new Error('Test denied')
      window.testCopies.push(value)
    }}})
  })
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  await el('.brand').press('Enter')
  await el(act('citation')).press('Enter')
  for(const lang of ['zh','en']){
    assert.equal(await page.inputValue('#credit-'+lang),record[lang])
    await el(act('copyCredit')+`[data-lang="${lang}"]`).press('Enter')
    await page.waitForSelector('#credit-status-'+lang+':not(:empty)')
  }
  assert.deepEqual(await page.evaluate(()=>window.testCopies),[record.zh,record.en])
  await click(act('copyCredit')+'[data-lang=en]')
  const selected=await el('#credit-en').evaluate(x=>x.value.slice(x.selectionStart,x.selectionEnd))
  assert.equal(selected,record.en)
  assert.match(await el('#credit-status-en').innerText(),/已选中/)
  assert.deepEqual(downloads,[])
  await capture('.credit-links','citation')
  for(const [key,name] of Object.entries(files)) {
    const target=await get(`.credit-links a[href="/api/software/${key}"]`,name)
    const value=fs.readFileSync(target,'utf8')
    assert.ok(value.includes('MolWeave contributors')&&value.includes(boot.version))
    assert.ok(value.includes('https://github.com/JuuWaii/molweave'))
    if(key==='cff') assert.equal(value,fs.readFileSync('CITATION.cff','utf8'))
    if(key==='enw') assert.match(value,/^%0 Computer Program/)
    if(key==='ris') assert.match(value,/^TY  - COMP/)
    if(key==='bib') assert.match(value,/^@software/i)
  }
  assert.equal(writes.length,0)
  await close()
  console.log('PASS before creating a project, both credit strings, clipboard stub and denial fallback, four real local downloads')

  assert.equal(Object.keys(boot.alpb_solvents).length,8)
  for(const [key,value] of Object.entries(boot.alpb_solvents)){
    await page.selectOption('#alpb-solvent',key)
    assert.equal(await page.inputValue('[data-field=solvent]'),value)
    assert.equal(await el('#alpb-solvent option:checked').getAttribute('title'),key)
  }
  assert.equal(await page.inputValue('#alpb-solvent'),'toluene')
  await el('#alpb-solvent').focus()
  await page.keyboard.press('Shift+Tab')
  assert.equal(await page.locator('[data-field=solvent]:focus').count(),1)
  await page.fill('[data-field=solvent]','任意文本')
  await capture('#project-solvent','pair-input')
  assert.equal(await page.inputValue('[data-field=solvent]'),'任意文本')
  await click(act('new'))
  if(await el(act('confirm')).isVisible()) await click(act('confirm'))
  await resize(1360)
  await page.emulateMedia({colorScheme:'light'})
  const p=await plan('聚醚锂与乙腈溶剂对照','xtb-alpb')
  const body={plan_id:'xtb-alpb',solvent:'acetonitrile'}
  assert.equal(p.solvent,'乙腈')
  assert.equal(p.plans[0].id,'xtb-alpb')
  assert.equal(await page.locator([act('run'),act('importLog'),act('relaxOpen'),act('batchOpen')].join(',')).count(),0)
  await capture('.pair-panels','pair-start')
  const preview=()=>post(act('pairPreview'),'/xtb/alpb/preview')
  const first=await preview()
  assert.deepEqual(latest('/xtb/alpb/preview'),body)
  assert.equal(first.ready,calculate)
  assert.equal(first.point_count,2)
  assert.deepEqual(first.media,['gas','alpb'])
  assert.equal(first.convention,'gsolv')
  assert.equal(first.solvent_zh,'乙腈')
  assert.equal(first.xyz,p.structures[0].xyz)
  await page.waitForSelector('.pair-modal .batch-confirm')
  assert.match(await el('.pair-modal .warning').innerText(),/整体取向/)
  await shot('pair-preview')
  if(calculate) {
    assert.ok(await el(act('pairRun')).isDisabled())
    await page.check('#pair-consent')
  }
  await close()
  assert.equal(writes.filter(x=>x.path.endsWith('/run')).length,0)
  // Simulate an inconsistent local preview. Even a configured installation must withhold the grant.
  await page.route('**/xtb/alpb/preview',route=>route.fulfill({json:{...first,sha256:'0'.repeat(64)}}),{times:1})
  await preview()
  assert.equal(await page.locator('#pair-consent').count(),0)
  assert.match(await el('#notice').innerText(),/不一致/)
  await page.emulateMedia({colorScheme:'dark'})
  await resize(320)
  const v=await preview()
  assert.notEqual(v.preview_id,first.preview_id)
  await capture('.pair-modal .batch-confirm','pair-mobile')
  console.log('PASS eight choices, free text retained, gas and ALPB route isolation, altered geometry rejected, no run before consent')
  if(calculate) {
    assert.equal(await page.isChecked('#pair-consent'),false)
    await el('#pair-consent').press('Space')
    const saved=await job(p,'pairRun')
    assert.deepEqual(latest('/xtb/alpb/run'),{...body,preview_id:v.preview_id,consent:true})
    const r=saved.results.at(-1)
    assert.deepEqual(saved.systems,p.systems)
    assert.equal(r.geometry_sha256,v.sha256)
    assert.equal(r.source_sha256,v.source_sha256)
    assert.equal(r.engine,'xtb-alpb')
    assert.ok(r.complete)
    assert.equal(r.delta_eh,r.alpb.energy_eh-r.gas.energy_eh)
    assert.ok(Math.abs(r.delta_eh*2625.49964-r.delta_kj_mol)<1e-5)
    assert.equal(r.solvent,v.solvent)
    assert.equal(r.convention,'gsolv')
    await page.waitForSelector('.pair-delta')
    assert.match(await el('.pair-report .warning').innerText(),/整体取向/)
    assert.ok((await el('.pair-raw').textContent()).includes(String(r.delta_kj_mol)))
    await el('.pair-atoms summary').press('Enter')
    assert.equal(await page.locator('.pair-atoms tbody tr').count(),r.atom_count)
    const cell=el('.pair-atoms tbody td')
    assert.equal(Number(await cell.locator('span').last().getAttribute('title')),r.gas.atomic_charges_e[0])
    // WebKit and the Node test process can round the same norm one ulp apart.
    const norm=Number(await cell.locator('span').first().getAttribute('title'))
    const expectedNorm=Math.hypot(...r.gas.force_vectors_au[0])
    assert.ok(Number.isFinite(norm)&&Math.abs(norm-expectedNorm)<=8*Number.EPSILON*expectedNorm)
    assert.ok(await el('.pair-report .comparison-table').evaluate(x=>x.clientWidth+1>=x.scrollWidth))
    assert.ok(await el('.pair-atoms .atom-table').evaluate(x=>x.clientWidth+1>=x.scrollWidth))
    await capture('.pair-delta','pair-energy')
    await capture('.pair-atoms','pair-atoms')
    await resize(1360)
    await page.emulateMedia({colorScheme:'light'})
    await click('.pair-atoms summary')
    await page.waitForSelector('#notice:empty',{state:'attached'})
    await capture('.results .pane h2','pair-result')
    assert.equal(await page.locator('.pair-report .batch-figures button').count(),2)
    await page.locator('.pair-report .batch-figures button').last().click()
    await page.waitForSelector('.results .figure img')
    await page.waitForFunction(()=>document.querySelector('.results .figure img')?.naturalWidth>0)
    assert.equal(await page.locator('.pair-files a').count(),2)
    console.log('PASS real GFN2-xTB',r.solvent,r.atom_count,'atoms, gas and ALPB (Eh)',r.gas.energy_eh,r.alpb.energy_eh,
      'delta (kJ/mol)',r.delta_kj_mol,'max forces (Eh/bohr)',r.gas.max_force_eh_bohr,r.alpb.max_force_eh_bohr)
    const ai=await post(act('interpret'),'/assistant/preview')
    assert.equal(ai.result_summary.delta_kj_mol,r.delta_kj_mol)
    assert.equal(ai.result_summary.solvent,'acetonitrile')
    assert.deepEqual(ai.evidence_ids,[])
    assert.doesNotMatch(JSON.stringify(ai.messages),/atomic_charges|energy_eh|system_id|force_vectors|二甘醇二甲醚/)
    assert.ok(await el('#include-system').isDisabled())
    assert.ok(await el(act('advise')).isDisabled())
    await page.check('#ai-consent')
    await post(act('advise'),'/assistant')
    assert.match(await page.innerText('.ai-text'),/本机接口测试/)
    await click(act('forgetAi'))
    await click(act('pairPackage'))
    console.log('PASS separate aggregate consent via local simulated AI only')
  } else {
    assert.equal(await page.locator('#pair-consent,'+act('pairRun')).count(),0)
    await close()
    await go(4)
    console.log('PASS local preview with no configured engine, no run action')
  }
  await click('.package '+act('citation'))
  await shot('citation-export')
  await close()
  const archive=await get(act('export'))
  await wait()
  execFileSync(python,['-c',`import json,sys,zipfile,pathlib
root=pathlib.Path(sys.argv[1]).parent
with zipfile.ZipFile(sys.argv[1]) as z:
    assert not z.testzip()
    m=json.loads(z.read('manifest.json'))
    assert m['xtb_alpb_count']==int(sys.argv[2])
    for file in ('MolWeave.ris','MolWeave.enw','MolWeave.bib','CITATION.cff'):
        assert z.read('software/'+file)==(root/file).read_bytes(),file
    assert 'software/ATTRIBUTION.txt' in z.namelist()
    if int(sys.argv[2]):
        for file in ('input/geometry.xyz','records/points.json','records/comparison.json','comparison/s1-xtb-alpb-atoms.csv'):
            assert any(s.endswith('xtb-alpb/'+file) for s in z.namelist()),file`,archive,String(Number(calculate))],{env})
  if(calculate) {
    // Exercise a failed second point in a temporary browser response. The actual stored result stays intact.
    await page.route('**/api/projects/'+p.id,async route=>{
      const response=await route.fetch()
      const mock=await response.json(),r=mock.results.at(-1)
      Object.assign(r,{status:'failed',complete:false,delta_kj_mol:null,delta_eh:null,
        summary:'仅供测试 · 第二次单点失败',alpb:{status:'failed',summary:'电子自洽计算未收敛。'}})
      mock.figures=mock.figures.filter(f=>f.run_id!==r.run_id)
      await route.fulfill({response,json:mock})
    },{times:1})
    await click(act('history'))
    await click(act('open')+'[data-i="0"]')
    await page.waitForSelector('.pair-report')
    assert.match(await el('.pair-report').innerText(),/未收敛/)
    assert.equal(await page.locator('.pair-delta,.pair-atoms,.pair-report .batch-figures,'+act('interpret')).count(),0)
    await capture('.pair-report','pair-simulated-failure')
    await click(act('history'))
    await click(act('open')+'[data-i="0"]')
    await page.waitForSelector('.pair-delta')
    console.log('PASS simulated single-side failure withheld difference, plots and AI, reloaded real saved results')
  }
  await go(2)
  await click(act('pairEdit'))
  assert.equal(await page.locator('[data-field=solvent]:focus').count(),1)
  await page.fill('[data-field=solvent]','水和乙醇混合')
  const invalid=await post('#generate','/projects')
  assert.notEqual(invalid.id,p.id)
  assert.ok(!invalid.plans.some(x=>['xtb-alpb','xtb-gfn2'].includes(x.id)&&x.ready))
  assert.equal(writes.filter(x=>x.path.endsWith('/run')).length,Number(calculate))
  console.log('PASS ZIP software credit isolation, project immutability and mixed solvent blocked')
}
