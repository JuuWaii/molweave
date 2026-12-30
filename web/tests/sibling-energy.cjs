// Synthetic water records, real HTTP, archive verification and cold restart.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const fs=require('node:fs')
let fixture

module.exports=async({page,el,click,wait,shot,resize,post,latest,writes,act,base,boot,type,work,python,env,reopen})=>{
  const {parent,children}=fixture
  const root='/sibling-energy/',a=name=>act('sibling'+name)
  const row=(i,j=0)=>`[data-se-project="${i}"][data-se-run="${j}"]`
  const select=(i,j)=>el(row(i,j)).press('Space')
  const press=s=>el(s).press('Enter')
  const url=id=>base+'/api/projects/'+id
  const direct=(id,kind,data)=>page.request.post(url(id)+root+kind,{data,
    headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const snapshot=async()=>Promise.all([parent,...children].map(async id=>(await page.request.get(url(id))).json()))
  const original=await snapshot()
  const read=s=>el(s).textContent()
  const ready=()=>page.waitForSelector('#se-work[aria-busy=false]')
  const response=action=>page.waitForResponse(r=>r.url().endsWith(root+action))
  const load=async(id,selector)=>{
    await Promise.all([page.waitForResponse(r=>r.url()===url(id)&&r.request().method()==='GET'),press(selector)])
    await wait()
    await page.waitForSelector('dialog',{state:'hidden'})
    await page.waitForSelector(a('Open'))
  }
  const open=async()=>{
    const [answer]=await Promise.all([response('list'),press(a('Open'))])
    assert.equal(answer.status(),200)
    await ready()
    assert.equal(await page.locator('.se-model').count(),6,await read('#se-note'))
    assert.equal(await page.locator('[data-se-run]:checked').count(),0)
    return answer.json()
  }
  const preview=async()=>{
    const v=await post(a('Preview'),root+'preview')
    await ready()
    assert.equal(await page.locator('#se-result').count(),1,await read('#se-note'))
    return v
  }
  const permit=v=>({...latest(root+'preview'),preview_id:v.preview_id,confirmed:true})
  const history=async id=>{
    await press(act('history'))
    await page.fill('#choice-search','#'+id.slice(0,8))
    await load(id,act('open')+'[data-project="'+id+'"]')
  }
  if(reopen) {
    assert.deepEqual(original,reopen.original)
    assert.equal((await direct(parent,'export',reopen.old)).status(),409)
    await history(children[1])
    await open()
    await select(2)
    await select(0)
    const v=await preview()
    assert.deepEqual(v.rows.map(r=>Number(r.energy_eh)),[-74.997,-75.001])
    const [closed]=await Promise.all([response('revoke'),page.keyboard.press('Escape')])
    assert.equal(closed.status(),200)
    await page.waitForSelector(a('Open')+':focus')
    assert.deepEqual(await snapshot(),original)
    return
  }
  await history(parent)
  assert.equal(writes.length,0)
  const list=await open()
  assert.deepEqual(list.projects.map(p=>p.project_id),children)
  assert.deepEqual(list.projects.map(p=>p.runs.length),[2,1,1,0,0,1,1])
  for(const i of [3,4]) {
    assert.ok(list.projects[i].reason)
    assert.ok((await read(`[data-se-model="${i}"]`)).includes(list.projects[i].reason))
  }
  assert.ok(await el(a('Preview')).isDisabled())
  await select(0,1)
  assert.ok(await el(row(0)).isDisabled())
  await press(a('Page')+'[data-step="1"]')
  assert.ok(await el(row(6)).isDisabled())
  assert.match(await read('#se-models'),/相同坐标/)
  await el('#se-only').press('Space')
  assert.equal(await page.locator('.se-model').count(),5)
  await select(5)
  await post(a('Preview'),root+'preview',422)
  await ready()
  assert.match(await read('#se-note'),/第 2 项.*元素顺序/)
  assert.equal(await page.locator('#se-result').count(),0)
  assert.ok(await el(row(0,1)).isChecked())
  await select(5)
  await el('#se-find').fill(list.projects[1].xyz_sha256.slice(0,10))
  assert.equal(await page.locator('.se-model').count(),1)
  await select(1)
  await el('#se-find').fill('没有这样的项目')
  await press(a('Reset'))
  await select(2)
  await el('[name=se-reference][data-slot="0"]').press('ArrowDown')
  assert.ok(await el('[name=se-reference][data-slot="1"]').isChecked())
  await el('[name=se-reference][data-slot="0"]').press('Space')
  await press(a('Move')+'[data-slot="0"][data-step="1"]')
  assert.equal(await page.locator('[name=se-reference][data-slot="1"]:checked').count(),1)
  assert.equal(await page.locator('[name=se-reference]:focus').count(),1)
  await shot('sibling-select')
  const result=await preview()
  assert.deepEqual(latest(root+'preview'),{updated_at:original[0].updated_at,reference:2,
    selections:[[1,0],[0,1],[2,0]].map(([i,j])=>{
      const r=list.projects[i].runs[j]
      return {project_id:children[i],run_id:r.run_id,sha256:r.sha256}
    })})
  assert.equal(result.reference,2)
  assert.deepEqual(result.rows.map(x=>Number(x.energy_eh)),[-75.003,-75.0010000000001,-74.997])
  assert.deepEqual(result.rows.map(x=>Math.sign(Number(x.relative_kj_mol))),[-1,0,1])
  assert.equal(await page.locator('.se-chart:visible [data-se-dot]').count(),3)
  // A global disclosure marker must not shift energy or delta to the next column.
  assert.ok(await el('.se-table').evaluate(table=>{
    const headers=[...table.querySelectorAll('.se-headings>b')].map(x=>x.getBoundingClientRect().left)
    return [...table.querySelectorAll('summary')].every(row=>
      [...row.children].every((cell,i)=>Math.abs(cell.getBoundingClientRect().left-headers[i])<1))
  }))
  await click('.se-chart:visible [data-se-dot="0"] rect')
  assert.ok((await read('.se-point[open]')).includes(result.rows[0].input_sha256))
  await press('.se-point[open] summary')
  await press('.se-point.se-ref summary')
  assert.ok((await read('.se-point[open]')).includes(result.rows[1].output_sha256))
  await press('.se-point.se-ref summary')
  await el('#se-result').evaluate(e=>e.scrollIntoView({block:'start'}))
  await shot('sibling-energy')
  const expired=permit(result)
  assert.equal((await direct(children[0],'export',expired)).status(),409)
  const [revoke]=await Promise.all([response('revoke'),press(a('Edit'))])
  assert.equal(revoke.request().postDataJSON().preview_id,expired.preview_id)
  assert.equal((await direct(parent,'export',expired)).status(),409)
  // A response received after cancellation must be revoked, never opened.
  let release,received
  const gate=new Promise(r=>{release=r}),sent=new Promise(r=>{received=r})
  await page.route('**'+root+'preview',async route=>{
    const reply=await route.fetch()
    received(await reply.json())
    await gate
    await route.fulfill({response:reply})
  },{times:1})
  await press(a('Preview'))
  const late=await sent
  await press(a('Stop'))
  const revoked=response('revoke')
  release()
  assert.equal((await revoked).request().postDataJSON().preview_id,late.preview_id)
  assert.equal(await page.locator(a('Export')).count(),0)
  // Deliberately inconsistent readback must not render.
  await page.route('**'+root+'preview',async route=>{
    const reply=await route.fetch(),bad=await reply.json()
    bad.rows[0].energy_eh='-1'
    await route.fulfill({response:reply,json:bad})
  },{times:1})
  await Promise.all([response('revoke'),press(a('Preview'))])
  await ready()
  assert.match(await read('#se-note'),/不一致/)
  assert.equal(await page.locator('#se-result').count(),0)
  // Shorten the browser timer only. The real service keeps its ordinary TTL,
  // so replay would still succeed if the view did not revoke its ticket.
  await page.route('**'+root+'preview',async route=>{
    const reply=await route.fetch()
    await route.fulfill({response:reply,json:{...await reply.json(),expires_in:2}})
  },{times:1})
  const timeout=response('revoke'),timed=permit(await preview())
  assert.equal((await timeout).request().postDataJSON().preview_id,timed.preview_id)
  assert.equal((await direct(parent,'export',timed)).status(),409)
  assert.match(await read('#se-note'),/过期/)
  assert.equal(await page.locator(a('Export')).count(),0)
  // Remove one generated output only in this private fixture, after a valid preview.
  const stale=permit(await preview())
  const directory=path.join(env.MOLWEAVE_HOME,children[1],'files')
  const output=fs.readdirSync(directory).map(b=>path.join(directory,b,'results',result.rows[0].run_id,'output','s1-pyscf.out')).find(f=>fs.existsSync(f))
  assert.ok(output)
  const bytes=fs.readFileSync(output)
  fs.unlinkSync(output)
  try {
    await post(a('Export'),root+'export',409)
    await ready()
    assert.equal(await page.locator('#se-result').count(),0)
    assert.ok((await read('#se-note')).length)
    await post(a('Refresh'),root+'list')
    await ready()
    assert.equal(await page.locator('[data-se-project="1"]:enabled').count(),0)
    await shot('sibling-missing')
  } finally {
    fs.writeFileSync(output,bytes)
  }
  assert.equal((await direct(parent,'export',stale)).status(),409)
  // A changed question cannot match on name alone or disclose its new text.
  const source=path.join(env.MOLWEAVE_HOME,parent,'project.json')
  const backup=fs.readFileSync(source),changed=JSON.parse(backup)
  changed.systems[0].text='private-test-only'
  fs.writeFileSync(source,JSON.stringify(changed))
  try {
    const empty=await post(a('Refresh'),root+'list')
    await ready()
    assert.deepEqual(empty.projects,[])
    assert.doesNotMatch(JSON.stringify(empty),/private-test-only/)
    assert.match(await read('#se-work'),/来源/)
    assert.equal(await page.locator(a('Preview')).count(),0)
  } finally {
    fs.writeFileSync(source,backup)
  }
  await post(a('Refresh'),root+'list')
  await ready()
  await select(1)
  await select(0,1)
  await select(2)
  await el('[name=se-reference][data-slot="1"]').press('Space')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await press(a('Sequence'))
  await shot('sibling-order-dark')
  const verified=await preview()
  assert.deepEqual(verified.rows,result.rows)
  await shot('sibling-dark')
  await press('.se-point.se-ref summary')
  await shot('sibling-source-dark')
  const [d]=await Promise.all([page.waitForEvent('download'),response('export').then(async r=>{
    if(!r.ok()) assert.fail('download '+r.status()+' '+(await r.json()).error)
  }),press(a('Export'))])
  const zip=path.join(work,type+'-sibling.zip')
  assert.equal(d.suggestedFilename(),'MolWeave-sibling-energy.zip')
  await d.saveAs(zip)
  await ready()
  const download=permit(verified)
  assert.deepEqual(latest(root+'export'),download)
  assert.equal((await direct(parent,'export',download)).status(),409)
  assert.equal(await page.locator('#se-result').count(),0)
  assert.equal(await page.locator('[data-se-run]:checked').count(),3)
  execFileSync(python,['-IB','-c',checkZip,zip,JSON.stringify([parent,...children]),JSON.stringify(result.rows)],{env})
  await resize(1280)
  // Explicit jump into a selected model, then back to the original question.
  await load(children[0],a('Project')+'[data-project="0"]')
  const again=await open()
  assert.equal(again.parent_id,parent)
  assert.equal(latest(root+'list').updated_at,original[1].updated_at)
  await load(parent,a('Project')+'[data-project="-1"]')
  await open()
  await select(1)
  await select(0)
  const abandoned=permit(await preview())
  const blocked=[]
  page.on('console',m=>{
    if(/access control checks|fetch api cannot load/i.test(m.text())) blocked.push('access control')
  })
  await page.reload()
  await page.waitForSelector('#generate')
  assert.equal((await direct(parent,'export',abandoned)).status(),409)
  assert.deepEqual(blocked,[])
  assert.deepEqual(await snapshot(),original)
  assert.ok(writes.every(w=>w.path.includes(root)))
  // Leave an unconsumed ticket on the old service to check cold restart.
  const body=latest(root+'preview')
  const last=await direct(parent,'preview',body)
  assert.equal(last.status(),200)
  return {original,old:{...body,preview_id:(await last.json()).preview_id,confirmed:true}}
}

module.exports.seed=(python,env)=>{
  // Add one re-ordered model and one exact duplicate to the shared five.
  const seed=String.raw`
import json,runpy,sys
m=runpy.run_path('tests/core/sibling_fixture.py')
data=m['seed'](sys.argv[1])
store=m['Store'](sys.argv[1])
parent=store.load(data['parent'])
for dx,order in ((0.993,(1,0,2)),(0.93,(0,1,2))):
    child=m['child'](store,parent,dx,order=order)
    m['point'](store,child,-75.0)
    data['children'].append(child['id'])
print(json.dumps(data))
`
  fixture=JSON.parse(execFileSync(python,['-B','-c',seed,env.MOLWEAVE_HOME],{env,encoding:'utf8'}))
}

const checkZip=String.raw`
import csv,hashlib,io,json,sys,zipfile
from xml.etree import ElementTree as ET
with zipfile.ZipFile(sys.argv[1]) as z:
    assert sorted(z.namelist())==sorted(['energies.csv','energies.svg','comparison.json','README.txt','SHA256SUMS',
        'manifest.json','LICENSE','NOTICE','software/ATTRIBUTION.txt','software/CITATION.cff',
        'software/MolWeave.ris','software/MolWeave.enw','software/MolWeave.bib'])
    files={k:z.read(k) for k in z.namelist()}
    assert {line[66:]:line[:64] for line in files['SHA256SUMS'].decode().splitlines()}=={k:hashlib.sha256(v).hexdigest() for k,v in files.items() if k!='SHA256SUMS'}
    for word in json.loads(sys.argv[2])+['合成水模型']:
        assert all(word.encode() not in data for data in files.values())
    rows=json.loads(sys.argv[3])
    doc=json.loads(files['comparison.json'])
    table=list(csv.DictReader(io.StringIO(files['energies.csv'].decode('utf-8-sig'))))
    assert len(table)==len(rows)==len(doc['rows']) and doc['reference']==2
    for values,row,entry in zip(table,rows,doc['rows']):
        expected={k:v for k,v in row.items() if k not in ('project_id','run_id')}
        assert entry==expected
        assert values==dict({k:str(v) for k,v in expected.items()},reference_index='2')
    svg=ET.fromstring(files['energies.svg'])
    assert svg.tag.endswith('svg') and 'kJ' in ''.join(svg.itertext())
    assert b'<script' not in files['energies.svg']
`
