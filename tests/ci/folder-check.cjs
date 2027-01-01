'use strict'
// Run separately from the acceptance suite. No molecule or user files involved.
const {chromium}=require('playwright')
const fs=require('node:fs')
const path=require('node:path')
const os=require('node:os')
const assert=require('node:assert/strict')
async function main(){
  const created=[]
  const results=[]
  try{
    for(const [id,prefix,root,sandbox] of [
      ['packaged','mw 安装 xxxxxxxx','MolWeave/.local/web','work'],
      ['visible','mw 安装 xxxxxxxx','MolWeave/session/web','work'],
      ['ascii','molweave-test','MolWeave/.local/web','work'],
      ['ascii-visible','molweave-test','MolWeave/session/web','work'],
      ['separate-temp','mw 安装 xxxxxxxx','MolWeave/.local/web','tmp'],
      ['separate-files','mw 安装 xxxxxxxx','MolWeave/.local/web','files'],
      ['separate-both','mw 安装 xxxxxxxx','MolWeave/.local/web','both'],
      ['standard-temp','mw 安装 xxxxxxxx','MolWeave/.local/web','standard'],
    ]){
      const tmp=fs.mkdtempSync(path.join(os.tmpdir(),prefix.includes('安装')?'mw 安装 ci':'mw-ci-'))
      created.push(tmp)
      const home=path.join(tmp,'ui')
      const work=path.join(home,root,'flows-AbCcde')
      const under=(sandbox==='files'||sandbox==='both')?path.join(tmp,id,'ordinary'):work
      const folder=path.join(under,'chromium-sg-local-only')
      fs.mkdirSync(work,{recursive:true})
      for(const k of 'abcd') for(const j of '12'){
        const point=path.join(folder,'7'+k+'s'+j)
        fs.mkdirSync(point,{recursive:true})
        for(const name of ['deck.inp','run.out']) fs.writeFileSync(path.join(point,name),k+j+'\n')
      }
      fs.writeFileSync(path.join(folder,'secret.txt'),'ignore me')
      const td=sandbox==='standard'?os.tmpdir():(sandbox==='tmp'||sandbox==='both')?path.join(tmp,id,'scratch'):work
      fs.mkdirSync(td,{recursive:true})
      const browser=await chromium.launch({channel:'chrome',env:{PATH:process.env.PATH,HOME:home,LANG:'C.UTF-8',TMPDIR:td,TEMP:td,TMP:td}})
      try{
        if(!results.length)console.log('Runtime',process.platform,process.version,browser.version(),require('playwright/package.json').version)
        const page=await browser.newPage({viewport:{width:320,height:760},colorScheme:'dark'})
        await page.setContent('<label>目录<input type="file" id="sg-folder" webkitdirectory multiple></label>')
        const s='#sg-folder'
        await page.locator(s).evaluate(el=>{
          el.seen=[]
          for(const kind of ['input','change','cancel'])el.addEventListener(kind,()=>el.seen.push(kind))
        })
        const start=Date.now()
        let error
        try{await page.setInputFiles(s,folder,{timeout:12000})}catch(e){error=e.name}
        const evidence=await page.locator(s).evaluate(el=>({
          seen:el.seen,length:el.files.length,complete:Array.from(el.files).filter(f=>/^chromium-sg-local-only\/7[a-d]s[12]\/(deck\.inp|run\.out)$/.test(f.webkitRelativePath)).length
        }))
        const passed=!error&&evidence.length===17&&evidence.complete===16&&evidence.seen.join(',')==='input,change'
        results.push({id,passed})
        console.log('CASE',id,JSON.stringify({passed,...evidence,ms:Date.now()-start,error}))
      }finally{await browser.close()}
    }
    assert.equal(results.length,8)
    assert.ok(results.some(r=>r.passed),'No verified directory import')
  }finally{for(const tmp of created)fs.rmSync(tmp,{recursive:true,force:true})}
}
main().catch(error=>{console.error(error);process.exitCode=1})
