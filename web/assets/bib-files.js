import { showRows, validatePositions, validReceipt } from './bib-return.js'
import { decodeBibliography, formats } from './library.js'
import { option } from './ui.js'

const sides=['baseline','received']
const names={baseline:'基准',received:'副本'}
const allowed=['ris','endnote','csl-json']
const path='/api/bibliography/files/'
const expiry='本次核对已过期。已保留两侧输入，请重新确认并核对。'
const empty=()=>({mode:'file',format:'auto',encoding:'auto',paste:'',file:null})
const activeText=slot=>slot.mode==='paste'?slot.paste:slot.file?.text||''
const identifier=slot=>slot.mode==='paste'?'粘贴稿 '+slot.pasteOrdinal:slot.file.example||'文件 '+slot.file.ordinal
const introduction='以原交付为基准，找出副本中缺失、多出或改动的题录。'

// Keep both drafts locally. Only the active text from each side crosses the loopback.
export function filesRequest(slots,review) {
  const body={confirmed:true}
  for(const side of sides) {
    const slot=slots[side],text=activeText(slot)
    if(!text.trim()||text.length>2_000_000) throw Error(names[side]+'应为非空文本，最多 200 万字符。')
    body[side]={format:slot.format,text}
  }
  if(review) {
    if(review.expires_at*1000<=Date.now()) throw Error(expiry)
    body.fingerprint=review.fingerprint
    body.expires_at=review.expires_at
  }
  if(new Blob([JSON.stringify(body)]).size>20*1024**2) throw Error('两份内容编码后的请求超过 20 MiB，请缩小范围再核对。')
  return body
}

export function validateFiles(result,request) {
  const reject=()=>{throw Error('核对范围或原序号不完整，请检查两侧输入后重试。')}
  const matches=(actual,side)=>allowed.includes(actual)&&['auto',actual].includes(request[side].format)
  if(!matches(result?.baseline_format,'baseline')||!matches(result.format,'received')||
     !Number.isSafeInteger(result.expires_at)) reject()
  if(result.expires_at*1000<=Date.now()) throw Error(expiry)
  validatePositions(result,reject)
  const {paired,changed}=result.order||{}
  const positions=result.rows.filter(row=>row.doi&&row.baseline.length===1&&row.received.length===1)
    .map(row=>row.received[0].index)
  if(paired!==positions.length||changed!==positions.some((value,i)=>i>0&&value<positions[i-1])) reject()
}

function source(side) {
  return `<fieldset class="bf-source" id="bf-${side}">
    <legend>${side==='baseline'?'基准 · 原交付':'副本 · 收到或修改后'}</legend>
    <div class="row between wrap">
      <button class="outline" data-bf="pick">选择本机文件</button>
      <input hidden type="file" data-bf="file" aria-label="${names[side]}文件" accept=".ris,.enw,.json,.txt">
      <button class="text" data-bf="mode">改用粘贴</button>
      <button class="text" data-bf="clear" hidden>清除此侧</button>
    </div>
    <textarea data-bf="paste" rows="3" hidden aria-label="粘贴${names[side]}" placeholder="粘贴${names[side]}题录" autocomplete="off" spellcheck="false" autocapitalize="off"></textarea>
    <div class="bf-options">
      <label>格式<select data-bf="format">${['auto',...allowed].map(k=>option(k,formats[k],'auto')).join('')}</select></label>
      <label>编码<select data-bf="encoding">
        <option value="auto">自动识别</option><option value="utf-8">UTF-8</option>
        <option value="gb18030">GB18030</option><option value="utf-16">UTF-16 (BOM)</option>
      </select></label>
    </div>
    <small data-bf="note" role="status"></small>
  </fieldset>`
}

function panel(projectMode) {
  return `<section id="bib-return" class="stack bf-reader">
    <div class="row between wrap">
      <p id="bf-intro">${introduction}</p>
      ${projectMode?'<button class="text" id="bf-project">改用项目勾选</button>':''}
    </div>
    <div id="bf-switch" hidden>
      <p>切换会清除本次两侧输入和结果，项目勾选保留。</p>
      <button class="outline" id="bf-leave">清除并切换</button>
      <button class="text" id="bf-stay">留在这里</button>
    </div>
    <div id="bf-input" class="stack">
      <div class="br-pair">${sides.map(source).join('')}</div>
      <div class="bf-examples">
        <strong>虚构练习</strong>
        <button id="bf-fill" class="text">填入两份练习</button>
        <button id="bf-original" class="text">下载原交付 ENW</button>
        <button id="bf-copy" class="text">下载修改版 CSL-JSON</button>
      </div>
      <small>可混用 ENW、RIS 和 CSL-JSON。每侧至多 500 条、200 万字符，文件不超过 8 MB。请先移除私注、附件和敏感信息。仅按明确 DOI 配对，不能验证原刊、方法或分区。</small>
      <label class="check"><input id="bf-consent" type="checkbox">我有权使用两份书目，同意将当前两侧文本交给本机服务只读核对。不导入、不写入项目、不联网、不发给 AI。</label>
    </div>
    <div class="row wrap">
      <button class="primary" id="bf-check">开始核对</button>
      <button class="outline" id="bf-adjust" hidden>调整输入</button>
      <button class="outline" id="bf-swap">交换方向</button>
      <button class="text" id="bf-clear">清空两侧</button>
      <button class="outline" id="bf-stop" hidden>取消</button>
    </div>
    <div id="bf-status" role="status" tabindex="-1"></div>
    <div id="bf-export" hidden>
      <small>下载时重核两份书目。清单涵盖全部组，省略题名、DOI 和署名。<span id="bf-until"></span></small>
      <div class="row wrap">
        <button class="outline" id="bf-html">下载离线清单 HTML</button>
        <button class="outline" id="bf-json">下载脱敏摘要 JSON</button>
      </div>
    </div>
    <div id="br-output" class="stack"></div>
  </section>`
}

export function bibFiles({state,api,dialog,downloadPath,openSaved}) {
  let trigger,dispose
  function destroy() {dispose?.();trigger=dispose=null}
  function open(button,projectMode=false) {
    dialog('核对两份书目',panel(projectMode),'br-modal')
    trigger=button
    const root=document.getElementById('bib-return'),project=state.project
    const get=id=>root.querySelector('#bf-'+id)
    const at=(side,key)=>get(side).querySelector('[data-bf="'+key+'"]')
    const consent=get('consent'),output=root.querySelector('#br-output'),status=get('status')
    const slots={baseline:empty(),received:empty()}
    let review,timer,controller,serial=0
    const occupied=()=>sides.some(side=>slots[side].file||slots[side].paste)
    const active=()=>!!dispose&&root.isConnected&&project===state.project
    function refresh(){
      const pending=sides.some(side=>slots[side].file?.pending)
      const available=sides.every(side=>{
        const text=activeText(slots[side])
        return text.length<=2_000_000&&text.trim()
      })
      get('intro').textContent=review?'本次方向　基准 · '+identifier(slots.baseline)+' → 副本 · '+identifier(slots.received):introduction
      get('input').hidden=get('check').hidden=!!review
      get('adjust').hidden=get('export').hidden=!review
      get('stop').hidden=!controller
      get('swap').disabled=!occupied()||pending
      get('clear').disabled=!occupied()
      get('fill').disabled=!!controller||occupied()
      get('json').disabled=get('html').disabled=!!controller
      consent.disabled=!available
      get('check').disabled=!available||!consent.checked||!!controller
    }
    function discard(message='') {
      clearTimeout(timer)
      controller?.abort()
      controller=review=null
      consent.checked=false
      get('switch').hidden=true
      output.replaceChildren()
      status.textContent=message
    }
    function reset(message) {
      discard(message)
      refresh()
    }
    function paint(side) {
      const slot=slots[side],paste=slot.mode==='paste',file=slot.file
      const input=at(side,'paste')
      if(input.value!==slot.paste) input.value=slot.paste
      input.hidden=!paste
      at(side,'pick').hidden=at(side,'encoding').closest('label').hidden=paste
      at(side,'mode').textContent=paste?'改用文件':'改用粘贴'
      at(side,'clear').hidden=!slot.paste&&!file
      at(side,'format').value=slot.format
      at(side,'encoding').value=slot.encoding
      const note=at(side,'note')
      const error=paste?(slot.paste.length>2_000_000?'粘贴内容超过 200 万字符。':''):file?.error
      const label=paste?(slot.paste?`${identifier(slot)} · ${slot.paste.length} 字符`:'尚未粘贴内容'):
        !file?'尚未选择文件':file.pending?'正在读取…':
        `${identifier(slot)} · ${file.codec} · ${file.text?.length} 字符`
      const other=paste?file&&'文件':slot.paste&&'粘贴稿'
      note.textContent=(error||label)+(other?'。另一份'+other+'已保留，不参与此次核对。':'')
      note.classList.toggle('bf-error',!!error)
    }
    function redraw(message) {
      discard(message)
      sides.forEach(paint)
      refresh()
    }
    function save(data,mime,name) {
      const url=URL.createObjectURL(new Blob([data],{type:mime}))
      downloadPath(url,name)
      setTimeout(()=>URL.revokeObjectURL(url),30000)
    }

    async function read(side,blob,ordinal,example) {
      discard()
      const slot=slots[side],record={blob,ordinal,example,pending:true}
      slot.file=record
      paint(side)
      refresh()
      try {
        if(!blob.size||blob.size>8_000_000) throw Error('请选择非空文件，最多 8 MB。')
        const bytes=await blob.arrayBuffer().catch(()=>{throw Error('文件无法读取，请重新选择。')})
        const {text,encoding}=decodeBibliography(new Uint8Array(bytes),slot.encoding)
        record.text=text
        record.codec=encoding.toUpperCase()
      } catch(e) {
        record.error=names[side]+' · '+e.message
      }
      if(!active()||slots[side].file!==record) return
      record.pending=false
      paint(side)
      refresh()
    }
    function bind(side) {
      const field=k=>at(side,k)
      field('pick').onclick=()=>field('file').click()
      field('file').onchange=e=>{
        const file=e.target.files[0]
        e.target.value=''
        if(file) read(side,file,++serial)
      }
      field('paste').oninput=e=>{
        if(!slots[side].paste&&e.target.value) slots[side].pasteOrdinal=++serial
        slots[side].paste=e.target.value
        paint(side)
        reset()
      }
      field('format').onchange=e=>{
        slots[side].format=e.target.value
        reset()
      }
      field('encoding').onchange=e=>{
        const slot=slots[side],file=slot.file
        slot.encoding=e.target.value
        if(file) read(side,file.blob,file.ordinal,file.example)
        else reset()
      }
      field('mode').onclick=()=>{
        const slot=slots[side]
        slot.mode=slot.mode==='file'?'paste':'file'
        paint(side)
        reset()
        field(slot.mode==='file'?'pick':'paste').focus()
      }
      field('clear').onclick=()=>{
        slots[side]=empty()
        paint(side)
        reset()
        field('pick').focus()
      }
    }
    async function example(which) {
      if(controller||review||which==='fill'&&occupied()) return
      const token=controller=new AbortController()
      status.textContent='正在读取本机虚构练习…'
      refresh()
      try {
        const sample=await api(path+'example',undefined,false,token.signal)
        if(!active()||controller!==token) return
        controller=null
        const original=sample.baseline?.endnote,copy=sample.received?.['csl-json']
        if(![original,copy].every(value=>typeof value==='string'&&value.length&&value.length<=2_000_000))
          throw Error('练习数据缺失。')
        if(which==='fill'&&!occupied()) {
          for(const side of sides) slots[side]=empty()
          await Promise.all([read('baseline',new Blob([original]),0,'练习原交付 ENW'),
            read('received',new Blob([copy]),0,'练习修改版 CSL-JSON')])
          if(!active()||!sides.every(side=>slots[side].file?.example)) return
          status.textContent='已准备虚构练习。请确认后开始核对，展开基准 #1 查看署名和文章号。'
          consent.focus()
        } else if(which!=='fill') {
          if(which==='original') save(original,'text/plain;charset=utf-8','MolWeave-example-original.enw')
          else save(copy,'application/json','MolWeave-example-revised.csl.json')
          status.textContent='已生成虚构练习文件，当前输入未改变。'
        }
        refresh()
      } catch {
        if(active()&&controller===token) reset('未能读取练习文件，请重试。')
      }
    }
    function expire() {
      if(!review) return
      const left=review.expires_at*1000-Date.now()
      if(left>0) timer=setTimeout(expire,Math.min(left,600000))
      else {
        reset(expiry)
        status.focus()
      }
    }
    async function submit(action) {
      if(controller||action==='check'&&get('check').disabled||action!=='check'&&!review) return
      const token=controller=new AbortController()
      status.textContent=review?'正在重核两份书目…':'正在本机核对…'
      refresh()
      try {
        const body=filesRequest(slots,review)
        const data=await api(path+action,body,false,token.signal)
        if(!active()||controller!==token) return
        if(action==='check') {
          validateFiles(data,body)
          review=data
          consent.checked=false
          const until=new Date(review.expires_at*1000).toLocaleTimeString('zh-CN',{hour12:false})
          get('until').textContent='请在本机时间 '+until+' 前下载。'
          status.textContent=''
          refresh()
          showRows(output,review)
          expire()
        } else {
          if(review.expires_at*1000<=Date.now()) throw Error(expiry)
          if(action==='summary') {
            if(!validReceipt(data,review)) throw Error('清单与核对结果不符，请重新核对。')
            save(JSON.stringify(data,null,2)+'\n','application/json','MolWeave-bibliography-diff.json')
          } else {
            if(typeof data.html!=='string'||!/^<!doctype html>/i.test(data.html))
              throw Error('未收到有效的离线清单。')
            save(data.html,'text/html;charset=utf-8','MolWeave-bibliography-diff.html')
          }
          status.textContent='已重核并生成全部脱敏清单。'
        }
        controller=null
        refresh()
      } catch(error) {
        if(!active()||controller!==token) return
        reset(error.message)
        status.focus()
      }
    }
    sides.forEach(bind)
    for(const id of ['fill','original','copy']) get(id).onclick=()=>example(id)
    consent.onchange=()=>{
      if(!consent.checked&&controller) reset('已取消核对。')
      else refresh()
    }
    get('check').onclick=()=>submit('check')
    get('json').onclick=()=>submit('summary')
    get('html').onclick=()=>submit('html')
    get('swap').onclick=()=>{
      const first=slots.baseline
      slots.baseline=slots.received
      slots.received=first
      redraw('已交换基准与副本。请核实方向后重新确认。')
    }
    get('clear').onclick=()=>{
      for(const side of sides) slots[side]=empty()
      redraw('已清空两侧输入和结果。')
      at('baseline','pick').focus()
    }
    get('stop').onclick=()=>{reset('已取消，输入仍保留。');status.focus()}
    get('adjust').onclick=()=>{reset();at('baseline','mode').focus()}
    if(projectMode) {
      get('project').onclick=()=>{
        if(!occupied()) return openSaved(button)
        get('switch').hidden=false
        get('stay').focus()
      }
      get('stay').onclick=()=>{get('switch').hidden=true;get('project').focus()}
      get('leave').onclick=()=>openSaved(button)
    }
    dispose=()=>{
      discard()
      for(const side of sides) {
        slots[side]=empty()
        at(side,'paste').value=''
      }
    }
    redraw()
    at('baseline','pick').focus()
  }
  return {open,destroy,get trigger(){return trigger}}
}
