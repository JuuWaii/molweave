'use strict'
// Run separately from the acceptance suite. No molecule or user files involved.
const {chromium}=require('playwright')
const fs=require('node:fs')
const path=require('node:path')
const os=require('node:os')
const assert=require('node:assert/strict')
const http=require('node:http')
const target=process.env.GRID_BROWSER
assert.ok(['headed','stable','shell'].includes(target))
const server=http.createServer((req,res)=>{res.writeHead(200,{'Content-Type':'text/html'});res.end('<label>目录<input type="file" id="sg-folder" webkitdirectory multiple></label>')})
async function main(){
  const created=[]
  const results=[]
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
  try{
    for(const [id,local] of [['packaged',false],['home',true]]){
      const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'mw 安装 ci'))
      created.push(tmp)
      const home=path.join(tmp,'ui')
      const work=path.join(home,'MolWeave/.local/web/flows-AbCcde')
      const under=local?fs.mkdtempSync(path.join(os.homedir(),'molweave-')):work
      if(local)created.push(under)
      const folder=path.join(under,'chromium-sg-local-only')
      fs.mkdirSync(work,{recursive:true})
      for(const k of 'abcd') for(const j of '12'){
        const point=path.join(folder,'7'+k+'s'+j)
        fs.mkdirSync(point,{recursive:true})
        for(const name of ['deck.inp','run.out']) fs.writeFileSync(path.join(point,name),k+j+'\n')
      }
      fs.writeFileSync(path.join(folder,'secret.txt'),'ignore me')
      const td=work
      fs.mkdirSync(td,{recursive:true})
      const browser=await chromium.launch({...(target==='shell'?{}:{channel:'chrome'}),headless:target!=='headed',env:{...(process.env.DISPLAY?{DISPLAY:process.env.DISPLAY}:{}),...(process.env.XAUTHORITY?{XAUTHORITY:process.env.XAUTHORITY}:{}),PATH:process.env.PATH,HOME:home,LANG:'C.UTF-8',TMPDIR:td,TEMP:td,TMP:td}})
      try{
        if(!results.length)console.log('Runtime',process.platform,target,process.version,browser.version(),require('playwright/package.json').version)
        const page=await browser.newPage({viewport:{width:320,height:760},colorScheme:'dark'})
        await page.goto('http://127.0.0.1:'+server.address().port+'/')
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
        console.log('CASE',target,id,JSON.stringify({passed,...evidence,ms:Date.now()-start,error}))
      }finally{await browser.close()}
    }
    assert.equal(results.length,2)
    assert.ok(results.every(r=>r.passed),'No verified directory import')
  }finally{server.close();for(const tmp of created)fs.rmSync(tmp,{recursive:true,force:true})}
}
main().catch(error=>{console.error(error);process.exitCode=1})
