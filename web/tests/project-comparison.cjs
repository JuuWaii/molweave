// Compare complete HTTP views against the very same files, including the fields
// recomputed at read time. Never take the response's evaluation day on trust.
const assert=require('node:assert/strict')
const {execFileSync}=require('node:child_process')
const path=require('node:path')
const fs=require('node:fs')
const {createHash}=require('node:crypto')
const root=path.resolve(__dirname,'../..')
function localDay() {
  const now=new Date()
  return [now.getFullYear(),now.getMonth()+1,now.getDate()].map(n=>String(n).padStart(2,'0')).join('-')
}
function trustedDay(window,days) {
  const day=window?.as_of
  assert.ok(days.includes(day),'unexpected service day '+day+' vs '+days)
  const [year,month,num]=day.split('-').map(Number)
  const end=new Date(Date.UTC(year,month-1,num)).toISOString().slice(0,10)
  const last=new Date(Date.UTC(year-2,month,0)).getUTCDate()
  const start=new Date(Date.UTC(year-2,month-1,Math.min(num,last))).toISOString().slice(0,10)
  assert.deepEqual(window,{as_of:end,window_start:start})
  return day
}
function projectDay(p,days) {
  if(!p.literature.length&&!p.reference_window) return days[0]
  return trustedDay(p.reference_window,days)
}
function checkedView(project,days,oracle,before) {
  const day=projectDay(project,days)
  assert.ok(oracle.files['project.json'])
  if(before) {
    assert.deepEqual(oracle.files,before.files,'project file inventory or contents changed')
    if(day===before.day) assert.deepEqual(project,before.project)
  }
  assert.deepEqual(project,oracle.project)
  return {project:structuredClone(project),files:oracle.files,day}
}
async function checkpoint({page,base,env,python},read,fixedDay) {
  async function capture(action,fixed,before) {
    const start=localDay()
    const actual=await action()
    const days=fixed?[fixed]:[start,localDay()]
    const day=projectDay(actual,days)
    const launch=localDay()
    const oracle=JSON.parse(execFileSync(python,['-B','tests/core/reference_day_oracle.py',actual.id,day],
      {cwd:root,env,encoding:'utf8',maxBuffer:64*1024*1024}))
    assert.ok([launch,localDay()].includes(oracle.local_day),'unexpected oracle process day')
    return checkedView(actual,days,oracle,before)
  }
  const snapshot=await capture(read,fixedDay)
  // One intentional export changes the inventory. Expect exactly the archive
  // identified by this POST and the bytes saved by the browser, never a glob.
  async function expectReport(response,download) {
    assert.equal(response.url(),base+'/api/projects/'+snapshot.project.id+'/export')
    assert.equal(response.request().method(),'POST')
    assert.equal(response.status(),200)
    const {url}=await response.json()
    const key=url.split('/').at(-1)
    assert.match(key,/^[a-f0-9]{32}$/)
    assert.equal(url,`/api/projects/${snapshot.project.id}/exports/${key}`)
    const filename=`exports/${key}.zip`
    assert.ok(!Object.hasOwn(snapshot.files,filename))
    snapshot.files[filename]=createHash('sha256').update(fs.readFileSync(download)).digest('hex')
  }
  return {project:structuredClone(snapshot.project),snapshot,expectReport,async verify(day) {
    const result=await capture(async()=>{
      const response=await page.request.get(base+'/api/projects/'+snapshot.project.id)
      assert.equal(response.status(),200)
      return response.json()
    },day,snapshot)
    return result.project
  }}
}
// Real engine runs may span midnight before the export itself. Only a
// verified calendar conflict can lead to one explicit refresh and new click.
async function requestReport({page,click,act,wait,base},fixedDay) {
  const send=async()=>{
    const [response]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/export')&&r.request().method()==='POST'),click(act('export'))])
    return response
  }
  const response=await send()
  if(response.status()!==409) return response
  const old=response.request().headers()['x-molweave-reference-day']
  assert.ok(old)
  assert.match((await response.json()).error,/核对日已变化/)
  const start=localDay()
  const result=await page.request.get(base+'/api/reference-day')
  assert.equal(result.status(),200)
  const window=await result.json()
  trustedDay(window,fixedDay?[fixedDay]:[start,localDay()])
  assert.notEqual(old,window.as_of)
  await wait()
  await click(act('refreshReferences'))
  await wait()
  const retry=await send()
  assert.equal(retry.request().headers()['x-molweave-reference-day'],window.as_of)
  return retry
}
module.exports={checkpoint,checkedView,localDay,requestReport}
