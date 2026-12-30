// Original teaching geometry and a hand-entered XYZ. No engine or remote API.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const fs=require('node:fs')
const sha=x=>require('node:crypto').createHash('sha256').update(x).digest('hex')

module.exports=async({page,el,click,go,wait,shot,resize,post,latest,writes,act,base,boot,type,work,python,env,reopen})=>{
  const a=x=>act('metal'+x),key=(s,k='Enter')=>el(s).press(k),text=s=>el(s).textContent()
  const root='/metal-spin/',donor=n=>'[data-ms-donor="'+n+'"]'
  const ready=()=>page.waitForSelector('#ms-work[aria-busy=false]')
  const endpoint=p=>base+'/api/projects/'+p.id
  const direct=(p,action,data)=>page.request.post(endpoint(p)+root+action,{data,
    headers:{Origin:base,'X-MolWeave-Token':boot.token},maxRedirects:0})
  const snapshot=async p=>(await page.request.get(endpoint(p))).json()
  const revoke=v=>page.waitForResponse(r=>r.url().endsWith(root+'revoke')&&r.request().postDataJSON().preview_id===v.preview_id)
  const grant=v=>({...latest(root+'preview'),preview_id:v.preview_id,confirmed:true})
  const inspect=async p=>{
    const s=await post(a('Open'),root+'inspect')
    await ready()
    assert.equal(await text('#ms-note'),'')
    assert.deepEqual(latest(root+'inspect'),{updated_at:p.updated_at,plan_id:p.selected_plan_id})
    assert.equal(s.source_sha256,sha(p.systems[0].text))
    assert.equal(s.xyz_sha256,sha(p.structures[0].xyz))
    assert.equal(await page.locator('#ms-root :checked:not(option)').count(),0)
    for(const field of ['ox','shell','first','second']) assert.equal(await page.inputValue('#ms-'+field),'')
    return s
  }
  const fill=async(ids,ox,closed,m1,m2)=>{
    await key('#ms-center','Space')
    for(const n of ids) await key(donor(n),'Space')
    for(const [id,v] of Object.entries({ox,shell:closed?'yes':'no',first:m1,second:m2}))
      await page.selectOption('#ms-'+id,String(v))
  }
  const preview=async()=>{
    const v=await post(a('Preview'),root+'preview')
    await ready()
    assert.equal(await text('#ms-note'),'')
    assert.ok(await el(a('Export')).isDisabled())
    assert.ok(!await el('#ms-confirm').isChecked())
    return v
  }
  const close=async()=>{
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog',{state:'hidden'})
    await page.waitForSelector(a('Open')+':focus')
  }
  const download=async(p,v,tag)=>{
    const q=grant(v)
    await key('#ms-confirm','Space')
    assert.ok(await el(a('Export')).isEnabled())
    const [file]=await Promise.all([page.waitForEvent('download'),key(a('Export'))])
    assert.equal(file.suggestedFilename(),'MolWeave-metal-spin.zip')
    assert.deepEqual(latest(root+'export'),q)
    const output=path.join(work,type+'-metal-'+tag+'.zip')
    await file.saveAs(output)
    await ready()
    assert.match(await text('#ms-note'),/已下载/)
    assert.equal(await page.locator('#ms-confirm').count(),0)
    assert.equal((await direct(p,'export',q)).status(),409)
    execFileSync(python,['-B','-c',verifyZip,output],{env,input:JSON.stringify({
      v,source:p.systems[0].text,id:p.id,token:boot.token,version:boot.version
    })})
  }
  const ids=[2,5,8,11,14,17]
  if(reopen) {
    const {p,old}=reopen
    assert.equal((await direct(p,'export',old)).status(),409)
    await key(act('history'))
    await page.fill('#choice-search','#'+p.id.slice(0,8))
    await key(act('open')+'[data-project="'+p.id+'"]')
    await wait()
    await page.waitForSelector(a('Open'))
    await inspect(p)
    await fill(ids,2,true,5,1)
    const v=await preview()
    assert.deepEqual(v.states.map(s=>s.multiplicity),[5,1])
    await download(p,v,'reopen')
    const leave=await preview()
    const abandoned=grant(leave)
    await key('#ms-confirm','Space')
    await page.reload()
    await page.waitForSelector('#generate')
    assert.equal((await direct(p,'export',abandoned)).status(),409)
    assert.equal(await page.locator('#ms-confirm,#ms-root').count(),0)
    assert.deepEqual(await snapshot(p),p)
    console.log('PASS',type,'restart, reversed state order, fresh ZIP and reload revoked previous permit')
    return
  }

  await key(act('examples'))
  const i=boot.examples.findIndex(e=>e.name==='六水合铁(II)')
  assert.ok(i>=0)
  await key(act('example')+'[data-i="'+i+'"]')
  await shot('metal-example')
  const unselected=await post('#generate','/api/projects')
  assert.ok(unselected.plans.some(x=>x.id==='metal-dft'&&!x.ready))
  assert.equal(unselected.selected_plan_id,null)
  await shot('metal-plan')
  const s=await inspect(unselected)
  assert.equal(s.example,true)
  assert.deepEqual([s.metal_index,s.atom_count,s.charge,s.electrons],[1,19,2,84])
  assert.deepEqual(s.atoms.filter(r=>r.eligible).map(r=>r.index),ids)
  // The center is at the origin of this symmetric box, clear of other atoms.
  const canvas=el('#ms-root canvas'),rect=await canvas.boundingBox()
  await canvas.click({position:{x:rect.width/2-12,y:rect.height/2}})
  assert.equal(await el('#ms-center').isChecked(),true)
  await key('#ms-center','Space')
  await key('#ms-root canvas','ArrowRight')
  await key(a('Preview'))
  assert.match(await text('#ms-note'),/中心/)
  assert.equal(latest(root+'preview'),undefined)
  await fill(ids,2,true,1,5)
  await shot('metal-input')
  const v=await preview()
  assert.deepEqual(v.selection.donors,ids)
  assert.deepEqual(v.distances.map(r=>r.distance),[2.135,2.112,2.126,2.106,2.155,2.1025])
  assert.equal(v.d_electrons,6)
  assert.deepEqual(v.states.map(r=>[r.multiplicity,r.spin,r.n_alpha,r.n_beta,r.s2]),[[1,0,42,42,0],[5,2,44,40,6]])
  assert.equal(v.angles.length,15)
  assert.equal(v.angles.filter(x=>x.degrees===180).length,3)
  assert.equal(v.angles.filter(x=>x.degrees===90).length,12)
  assert.match(await text('#ms-reading'),/O2–Fe1–O5.*180°/)
  assert.equal(await page.locator('#ms-origin .ms-lit').count(),3)
  await shot('metal-preview')
  const preq=latest(root+'preview')
  assert.deepEqual(Object.keys(preq).sort(),['center','closed_shell_ligands','donors','multiplicities',
    'oxidation','plan_id','source_sha256','updated_at'])
  for(const change of [{center:2},{donors:[2,2]},{donors:[2,3]},{donors:[2,20]},{donors:[2]},
    {donors:[2,5,8,11,14,17,18,19,20]},{multiplicities:[1,4]},{states:v.states}])
    assert.equal((await direct(unselected,'preview',{...preq,...change})).status(),422)
  assert.equal((await direct(unselected,'preview',{...preq,source_sha256:'b'.repeat(64)})).status(),409)
  const res=await direct(unselected,'preview',preq)
  assert.equal(res.status(),200)
  const separate=await res.json()
  const unconfirmed={...preq,preview_id:separate.preview_id,confirmed:false}
  assert.equal((await direct(unselected,'export',unconfirmed)).status(),403)
  assert.equal((await direct(unselected,'export',{...unconfirmed,confirmed:true})).status(),409)
  for(const n of ids) {
    await key(a('First')+'[data-index="'+n+'"]')
    assert.equal(await page.locator(a('Second')).count(),5)
    for(const angle of v.angles.filter(r=>r.a===n)) {
      await key(a('Second')+'[data-index="'+angle.b+'"]')
      assert.ok((await text('#ms-reading')).includes('O'+n+'–Fe1–O'+angle.b))
      assert.ok((await text('#ms-reading')).includes(angle.degrees+'°'))
    }
  }
  await key('#ms-origin summary')
  assert.ok((await text('#ms-origin')).includes(s.source_sha256))
  await key(a('Locate')+'[data-index="3"]')
  assert.match(await text('#ms-reading'),/H3.*仅定位/)
  assert.ok(await canvas.evaluate(e=>e===document.activeElement))
  await key('#ms-origin summary')
  await key('#ms-confirm','Space')
  const permit=grant(v)
  await Promise.all([revoke(v),key(a('Edit'))])
  assert.equal((await direct(unselected,'export',permit)).status(),409)
  assert.ok(await el(donor(17)).isChecked())
  assert.equal(await page.inputValue('#ms-ox'),'2')
  assert.equal(await page.locator('#ms-confirm').count(),0)
  await page.selectOption('#ms-second','1')
  await key(a('Preview'))
  assert.match(await text('#ms-note'),/不同/)
  await page.selectOption('#ms-second','7')
  await post(a('Preview'),root+'preview',422)
  await ready()
  assert.match(await text('#ms-note'),/闭壳层/)
  assert.equal(await page.inputValue('#ms-second'),'7')
  assert.equal(await page.locator('[data-ms-donor]:checked').count(),6)
  await shot('metal-repair')
  await page.selectOption('#ms-second','5')
  const repaired=await preview()
  await download(unselected,repaired,'prepared')
  assert.deepEqual(await snapshot(unselected),unselected)
  console.log('PASS',type,'explicit model, six distances, fifteen angles, repair and ZIP read-back')
  const leaving=await preview()
  await Promise.all([revoke(leaving),close()])
  const p=await post(act('selectPlan'),'/select')
  assert.equal(p.selected_plan_id,'metal-dft')
  await resize(320)
  await page.emulateMedia({colorScheme:'dark'})
  await inspect(p)
  await fill(ids,2,true,1,5)
  await shot('metal-input-dark')
  const reviewed=await preview()
  await shot('metal-preview-dark')
  await key(a('First')+'[data-index="11"]')
  await key(a('Second')+'[data-index="14"]')
  await key(a('Scene'))
  assert.match(await text('#ms-reading'),/O11–Fe1–O14.*90°/)
  await key(a('Panel'))
  assert.ok(await el(a('Second')+'[data-index="14"]').evaluate(e=>document.activeElement===e))
  await shot('metal-angles-dark')
  const edited=grant(reviewed)
  await Promise.all([revoke(reviewed),key(a('Edit'))])
  assert.equal((await direct(p,'export',edited)).status(),409)

  // Delay a genuine permit, then verify that cancelling also releases it.
  let release,arrived
  const gate=new Promise(r=>{release=r}),sent=new Promise(r=>{arrived=r})
  await page.route('**'+root+'preview',async route=>{
    const reply=await route.fetch()
    arrived(await reply.json())
    await gate
    await route.fulfill({response:reply})
  },{times:1})
  await key(a('Preview'))
  const late=await sent
  await key(a('Stop'))
  const revoked=revoke(late)
  release()
  assert.equal((await revoked).status(),200)
  assert.equal(await page.locator(a('Export')).count(),0)
  assert.equal((await direct(p,'export',grant(late))).status(),409)
  await page.route('**'+root+'preview',async route=>{
    const reply=await route.fetch(),wrong=await reply.json()
    wrong.structure.source_sha256='a'.repeat(64)
    await route.fulfill({response:reply,json:wrong})
  },{times:1})
  await Promise.all([page.waitForResponse(r=>r.url().endsWith(root+'revoke')),key(a('Preview'))])
  await ready()
  assert.match(await text('#ms-note'),/不一致/)
  assert.equal(await page.locator('#ms-result table').count(),0)
  // Exercise the client timer without waiting ten minutes. The server
  // ticket remains real and must be revoked when the visible timer expires.
  await page.route('**'+root+'preview',async route=>{
    const reply=await route.fetch(),json=await reply.json()
    await route.fulfill({response:reply,json:{...json,expires_in:2}})
  },{times:1})
  const short=await preview()
  const expiredReply=revoke(short)
  await key('#ms-confirm','Space')
  assert.equal((await expiredReply).status(),200)
  await ready()
  assert.match(await text('#ms-note'),/过期/)
  assert.equal(await page.locator('#ms-confirm,#ms-states').count(),0)
  assert.equal((await direct(p,'export',grant(short))).status(),409)
  const fresh=await preview()
  // Damage only the throwaway, browser-created test project. Restore before reopening.
  const item=p.files.find(f=>f.path==='structures/s1/s1-original.xyz')
  assert.match(p.id,/^[a-f0-9]{32}$/)
  assert.match(item.bundle,/^[a-f0-9]{32}$/)
  const original=path.join(env.MOLWEAVE_HOME,p.id,'files',item.bundle,item.path)
  const data=fs.readFileSync(original)
  assert.equal(sha(data),s.source_sha256)
  await key('#ms-confirm','Space')
  try {
    fs.appendFileSync(original,'\n')
    const [failure]=await Promise.all([page.waitForResponse(r=>r.url().endsWith(root+'export')),key(a('Export'))])
    assert.equal(failure.status(),409)
    await ready()
    assert.equal(await page.locator('#ms-confirm,#ms-states,#ms-origin').count(),0)
    assert.match(await text('#ms-note'),/原件/)
    await shot('metal-stale-dark')
  } finally {fs.writeFileSync(original,data)}
  assert.equal((await direct(p,'export',grant(fresh))).status(),409)
  await post(a('Retry'),root+'inspect')
  await ready()
  assert.equal(await page.locator('[data-ms-donor]:checked').count(),0)
  await fill(ids,2,true,1,5)
  const resume=await preview()
  await download(p,resume,'dark')
  const req=latest(root+'preview')
  await close()
  assert.deepEqual(await snapshot(p),p)
  console.log('PASS',type,'cancelled and mismatched responses, modified original rejected and restored at 320 px')

  // A second model uses different charge, donor order and center index. Do
  // not infer a ligand state from the bundle example or its project name.
  await resize(1280)
  await page.emulateMedia({colorScheme:'light'})
  await go(0)
  await page.fill('#system-name','氯配位模型')
  await page.fill('#direction','比较过渡金属配位的两种总自旋 LOCAL_QUESTION')
  await page.fill('[data-system=text]','5\nLOCAL_COMMENT\nCl 4.2 2 2\nNi 2 2 2\nCl 2 4.2 2\nCl -0.25 2 2\nCl 2 -0.25 2.1\n')
  await page.fill('[data-system=charge]','-2')
  await page.fill('[data-system=multiplicity]','')
  const hand=await post('#generate','/api/projects')
  assert.notEqual(hand.id,p.id)
  const manual=await inspect(hand)
  assert.equal(manual.example,false)
  assert.deepEqual([manual.metal_index,manual.electrons,manual.charge,manual.multiplicity],[2,98,-2,null])
  await fill([5,3,4,1],2,false,3,1)
  const user=await preview()
  assert.equal(user.d_electrons,null)
  assert.equal(user.ligand_charge,-4)
  assert.deepEqual(user.distances.map(d=>d.index),[5,3,4,1])
  assert.doesNotMatch(await text('#ms-root'),/LOCAL_|六水合铁/)
  await shot('metal-manual')
  await download(hand,user,'manual')
  await close()
  assert.deepEqual(await snapshot(hand),hand)
  assert.deepEqual(await snapshot(p),p)
  assert.equal((await direct(hand,'preview',{...req,updated_at:hand.updated_at,plan_id:null})).status(),409)
  await go(0)
  await page.fill('[data-system=text]',hand.systems[0].text.replace('Cl 2 -0.25','Ni 2 -0.25'))
  const multi=await post('#generate','/api/projects')
  assert.equal(multi.structures[0].atoms.filter(row=>row.element==='Ni').length,2)
  assert.ok(multi.plans.some(x=>x.id==='metal-dft'))
  await post(a('Open'),root+'inspect',422)
  await ready()
  assert.match(await text('#ms-note'),/多中心|恰好一个/)
  assert.equal(await page.locator('#ms-form,#ms-states,#ms-confirm').count(),0)
  await close()
  for(const r of writes) {
    assert.ok(r.path==='/api/projects'||r.path.endsWith('/select')||r.path.includes(root),r.path)
    if(r.path.includes(root)) assert.doesNotMatch(JSON.stringify(r.body),/LOCAL_|direction|original|coordinates/)
  }
  // Keep a permit issued by the running server outside the dialog. Even an
  // unrevoked permit must be unusable when the service restarts.
  const issued=await direct(p,'preview',req)
  assert.equal(issued.status(),200)
  const old={...req,preview_id:(await issued.json()).preview_id,confirmed:true}
  console.log('PASS',type,'custom center, no closed-shell assumption, private comment removed, no job or edit')
  return {p,old}
}

const verifyZip=String.raw`
import csv, hashlib, io, json, sys, zipfile
from xml.etree import ElementTree
payload=json.load(sys.stdin.buffer)
src=payload['source']
v=payload['v']
with zipfile.ZipFile(sys.argv[1]) as z:
    names=z.namelist()
    assert len(set(names))==len(names)==16
    manifest=json.loads(z.read('manifest.json'))
    assert manifest['kind']=='metal-spin' and manifest['files']==sorted(names)
    assert manifest['software'] and manifest['version']==payload['version']
    checks=z.read('SHA256SUMS').decode().splitlines()
    assert sorted(r[66:] for r in checks)==sorted(set(names)-{'SHA256SUMS'})
    for r in checks:
        assert hashlib.sha256(z.read(r[66:])).hexdigest()==r[:64]
    raw=b'\n'.join(z.read(n) for n in names)
    for marker in ['LOCAL_COMMENT','LOCAL_QUESTION',payload['id'],payload['token'],v['preview_id'],'preview_id','/Users/']:
        assert marker.encode() not in raw
    record=json.loads(z.read('preparation.json'))
    assert record['quantity']=='preparation_only'
    for key in ['selection','structure','distances','angles','states','ligand_charge','d_electrons']:
        assert record[key]==v[key]
    xyz=z.read('structure.xyz')
    assert xyz.decode().splitlines()[2:]==src.splitlines()[2:]
    assert hashlib.sha256(xyz).hexdigest()==record['structure_file_sha256']
    def rows(name):
        return list(csv.DictReader(io.StringIO(z.read(name+'.csv').decode('utf-8-sig'))))
    assert [(int(t['donor']),float(t['distance_angstrom'])) for t in rows('donors')]==[(d['index'],d['distance']) for d in v['distances']]
    assert [(int(t['donor_a']),int(t['donor_b']),float(t['angle_deg'])) for t in rows('angles')]==[(r['a'],r['b'],r['degrees']) for r in v['angles']]
    assert [(int(t['multiplicity']),int(t['n_alpha']),int(t['n_beta']),float(t['target_s2'])) for t in rows('states')]==[(r['multiplicity'],r['n_alpha'],r['n_beta'],r['s2']) for r in v['states']]
    svg=ElementTree.fromstring(z.read('structure.svg'))
    assert {int(e.attrib['data-atom']) for e in svg.iter() if 'data-atom' in e.attrib}==set(range(1,v['structure']['atom_count']+1))
    assert not any(e.tag.endswith('script') for e in svg.iter())
    assert '未计算能量' in z.read('README.txt').decode()
`
