// The workbench only calls its own /api/pubchem/ endpoints. The upstream
// addresses below are independently checked display text, never browser links.
import {$,esc,icon,warnings} from './ui.js'
import {blankSystem} from './model.js'
import {molfileTarget,validRow} from './molfile.js'
import {Scene,draftXYZ,sceneHTML} from './scene.js'
import {digest,sha} from './precision.js'

const path='/api/pubchem/',archive='MolWeave-pubchem.zip'
const source='https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/'
const properties=ids=>source+'cid/'+ids+'/property/MolecularFormula,Charge,InChIKey,IUPACName,SMILES,ConnectivitySMILES/JSON'
const idsFor=name=>source+'name/'+encodeURIComponent(name).replace(/[!'()*]/g,s=>'%'+s.charCodeAt(0).toString(16).toUpperCase())+'/cids/JSON'
const modelUrl=cid=>source+'cid/'+cid+'/SDF?record_type=3d'
const expired='预览已失效或输入已改变。请从检索词重新预览，原草稿未更改。'
const invalid='返回的请求、CID 或结构与本次核对不一致。已停止，请重新预览。'
const check=ok=>{if(!ok) throw Error(invalid)}
const token=s=>typeof s==='string'&&/^[A-Za-z0-9_-]{32}$/.test(s)
const cid=n=>Number.isSafeInteger(n)&&n>0&&n<=999999999
const safe=(s,n=4096)=>typeof s==='string'&&s.length<=n&&!/[\p{Cc}\p{Cf}<>]/u.test(s)
const notes=list=>Array.isArray(list)&&list.length<=32&&list.every(x=>safe(x,512))
const equal=(urls,expected)=>Array.isArray(urls)&&urls.length===expected.length&&urls.every((s,i)=>s===expected[i])
const charge=n=>n===null?'未提供':n>0?'+'+n:String(n)
const ticket=(v,key)=>v?.expires_in===600&&token(v[key])
const queryMatches=(v,q)=>v?.mode===q.mode&&v.query===q.query&&!inputError(q.mode,q.query)

export function inputError(mode,query) {
  if(mode==='cid') return /^[1-9]\d{0,8}$/.test(query)?'':'CID 请输入 1–9 位正整数，不含前导零。'
  if(mode==='name'&&/^\d+$/.test(query)) return '只有编号？请选择 PubChem CID 后，输入已知的 CID。'
  if(mode!=='name'||!query||query.length>160||[...query].length>80||/[\p{Cc}\p{Cf}<>:/\\@]/u.test(query))
    return '请只输入一个公开化合物名称，最多 80 字。请勿粘贴路径、链接或说明。'
  return ''
}

export function verifyPubchemPreview(v,q) {
  check(ticket(v,'preview_id')&&queryMatches(v,q)&&equal(v.requests,
    q.mode==='cid'?[properties(q.query)]:[idsFor(q.query),properties('{CIDS}')]))
}

export function verifyPubchemLookup(v,q) {
  check(ticket(v,'lookup_id')&&queryMatches(v,q)&&Array.isArray(v.rows)&&v.rows.length<=8&&notes(v.warnings))
  const ids=new Set()
  for(const r of v.rows) {
    check(cid(r.cid)&&!ids.has(r.cid)&&typeof r.available==='boolean'&&notes(r.warnings)&&
      [r.formula,r.smiles,r.connectivity_smiles,r.iupac_name,r.inchikey].every(s=>safe(s))&&
      (r.charge===null||Number.isSafeInteger(r.charge))&&(!r.available||r.formula&&r.charge!==null&&
        r.smiles&&r.connectivity_smiles&&/^[A-Z]{14}-[A-Z]{10}-[A-Z]$/.test(r.inchikey)))
    ids.add(r.cid)
  }
  if(q.mode==='cid') check(equal(v.requests,[properties(q.query)])&&(!ids.size||ids.size===1&&ids.has(Number(q.query))))
  else check(equal(v.requests,ids.size?[idsFor(q.query),properties([...ids].join(','))]:[idsFor(q.query)]))
}

export function verifyStructurePreview(v,lookup,row) {
  check(row?.available&&lookup.rows.includes(row)&&ticket(v,'preview_id')&&v.lookup_id===lookup.lookup_id&&
    v.cid===row.cid&&equal(v.requests,[modelUrl(row.cid)]))
}

export async function verifyPubchemStructure(v,row) {
  check(row?.available&&ticket(v,'structure_id')&&v.cid===row.cid&&v.source_url===modelUrl(row.cid)&&
    sha(v.sdf_sha256)&&sha(v.xyz_sha256)&&notes(v.warnings)&&v.record?.valid&&validRow(v.record,1)&&
    v.record.version==='V2000'&&v.record.fragment_count===1&&v.record.atom_count<=128&&
    v.record.formal_charge===row.charge&&v.record.xyz_sha256===v.xyz_sha256&&
    typeof v.xyz==='string'&&v.xyz.length<262144&&v.xyz.endsWith('\n')&&!/[^\x20-\x7e\n]/.test(v.xyz))
  const lines=v.xyz.split('\n'),geometry=draftXYZ(v.xyz),r=v.record
  check(lines.length===r.atom_count+3&&lines[0]===String(r.atom_count)&&
    lines[1]===`PubChem CID ${v.cid} | 3D model | Angstrom | SDF SHA-256=${v.sdf_sha256}`&&
    geometry?.atoms.length===r.atom_count&&await digest(v.xyz)===v.xyz_sha256)
  const counts=new Map()
  for(const atom of geometry.atoms) counts.set(atom.element,(counts.get(atom.element)||0)+1)
  const symbols=[...counts.keys()].sort()
  const order=counts.has('C')?['C','H',...symbols.filter(k=>k!=='C'&&k!=='H')].filter(k=>counts.has(k)):symbols
  check((counts.get('H')||0)===r.hydrogen_count&&order.map(k=>k+(counts.get(k)>1?counts.get(k):'')).join('')===r.formula)
  // Compound formula order may differ from the XYZ-derived Hill order.
  const composition=new Map(counts)
  for(const [,symbol,n] of row.formula.matchAll(/([A-Z][a-z]?)(\d*)/g)) {
    check(composition.get(symbol)===Number(n||1))
    composition.delete(symbol)
  }
  check(!composition.size)
  return geometry
}

export function pubchemSystem(data,view,target) {
  check(Number.isInteger(target)&&target>=1&&target<=8&&data?.target===target&&
    ['cid','xyz','xyz_sha256','sdf_sha256'].every(k=>data[k]===view[k]))
  return {...blankSystem(),name:'PubChem CID '+view.cid,format:'xyz',text:view.xyz}
}

const button=(id,label,style='outline',attrs='')=>
  `<button type="button" class="${style}" id="pc-${id}" ${attrs}>${label}</button>`
const checkbox=(id,label)=>`<label class="check"><input id="pc-${id}" type="checkbox" autocomplete="off">${label}</label>`
const addresses=list=>list.map(s=>`<code>GET ${esc(s)}</code>`).join('')

function shell(target) {
  return `<div id="pc" class="stack">
    <div class="row between wrap">
      <ol id="pc-steps" aria-label="查找步骤">${['查找','核对身份','查看 3D'].map((s,i)=>`<li>${i+1}　${s}</li>`).join('')}</ol>
      ${button('reset','重新查找','text','hidden')}
    </div>
    <section id="pc-start" class="stack">
      <div class="pc-modes" role="radiogroup" aria-label="按什么查找">
        <label><input type="radio" name="pc-mode" value="name" checked>精确名称</label>
        <label><input type="radio" name="pc-mode" value="cid">PubChem CID</label>
      </div>
      <div>
        <div class="row between wrap"><label for="pc-query" id="pc-label"></label>${button('example','','text')}</div>
        <input id="pc-query" type="text" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" aria-describedby="pc-privacy">
        <small id="pc-privacy">仅查公开的普通非生物小分子。请勿输入项目名、私有代号、结构、路径或凭据。请求预览只在本机进行。</small>
      </div>
      ${!target?'':target>=8?'<small>已有 8 套体系，本次只能查看或下载。请先整理草稿再带入。</small>':
        `<small>带入时只会追加第 ${target+1} 套体系。若只研究这个分子，建议先保留当前输入，再从「新建」开始。</small>`}
      <div class="row between wrap" id="pc-entry">
        ${button('clear','清空','text')}
        ${button('preview','预览查找请求','primary','disabled')}
      </div>
    </section>
    <div id="pc-notice" role="status" tabindex="-1"></div>
    <div id="pc-pending" class="row between wrap" hidden>
      <span role="status"></span>${button('cancel','取消等待')}
    </div>
    <div id="pc-content"></div>
    <div id="pc-request"></div>
    <div id="pc-local" class="row between wrap">
      <small>已有文件或不能联网？</small>${button('offline','在本机导入 MOL / SDF','text')}
    </div>
  </div>`
}

function online(v,structure) {
  const byName=v.mode==='name'
  const purpose=structure?`只发 CID ${v.cid}，请求一份 3D SDF。不会在没有三维数据时改用 2D。`:
    byName?'先用名称查 CID。命中 1–8 个时，再用返回的编号替换 {CIDS}，一次查询这些编号的身份字段。':
      '只发 CID 和固定字段，查询化合物身份。此步不取结构。'
  const permit=structure?`我已核对 CID ${v.cid} 的身份，同意本次联网获取 3D SDF（1 次 GET）`:
    `我同意本次向 PubChem 发送上列${byName?'公开名称及返回的 CID（最多 2 次 GET）':'CID（1 次 GET）'}`
  return `<section class="pc-preview stack">
    <h3 id="pc-request-title" tabindex="-1">${structure?'3D 结构请求':'身份查找请求'} · PubChem PUG REST</h3>
    <p>${purpose}</p><div class="pc-urls">${addresses(v.requests)}</div>
    <small>仅限本次，最长 10 分钟。不会附带项目、草稿或密钥。已发请求无法收回，不自动重试或换源。</small>
    ${checkbox('consent',permit)}
    <div class="row between wrap">
      ${button('withdraw','撤销预览','text')}
      ${button(structure?'fetch':'lookup',icon('globe')+(structure?'联网获取 3D SDF':'联网查找身份'),'primary','disabled')}
    </div>
  </section>`
}

function identity(row) {
  const fields=[['IUPAC 名',row.iupac_name],['InChIKey',row.inchikey],
    ['SMILES',row.smiles],['ConnectivitySMILES',row.connectivity_smiles]]
  return `<dl class="pc-fields">${fields.map(([label,value])=>
    `<div><dt>${label}</dt><dd>${value?esc(value):'未提供'}</dd></div>`).join('')}</dl>`
}

function rowName(row) {
  return `<div class="pc-name"><strong>CID ${row.cid}</strong><span>${esc(row.formula||'分子式缺失')}</span>
    <span>净电荷 ${charge(row.charge)}</span></div>`
}

function candidates(v) {
  return `<div class="stack">
    <h3 id="pc-found" tabindex="-1">${v.mode==='name'?'「'+esc(v.query)+'」':'CID '+esc(v.query)} · ${v.rows.length?`${v.rows.length} 个候选，请核对后选择`:'未命中公开记录'}</h3>
    <details class="pc-urls"><summary>PubChem 实际请求 · ${v.requests.length} 次 GET</summary>${addresses(v.requests)}</details>
    ${warnings(v.warnings)}
    ${v.rows.length?`<small>SMILES 按原值显示，立体信息可能不完整。ConnectivitySMILES 只用于核对连接。分子式与净电荷不足以确定电子态。</small>
      ${v.rows.map(r=>`<article class="pc-candidate">
        ${rowName(r)}${identity(r)}${warnings(r.warnings)}
        <div class="row end">${r.available?button('pick-'+r.cid,'选择 CID '+r.cid+' · 预览 3D 请求','outline',`data-pc-cid="${r.cid}"`):'<small>本条暂不支持获取 3D 结构。</small>'}</div>
      </article>`).join('')}`:'<p>名称可能未收录或别名不同。请核对拼写、使用已知英文名或改查 CID。不会自动翻译。</p>'}
  </div>`
}

function review(row) {
  return `<div class="stack"><div class="row between wrap">
    <h3 id="pc-review" tabindex="-1">核对选定的化合物</h3>${button('back','返回候选','text')}</div>
    <div class="pc-candidate">${rowName(row)}${identity(row)}${warnings(row.warnings)}</div></div>`
}

function structure(v,row,target) {
  const r=v.record
  return `<div class="stack">
    <div class="row between wrap"><h3 id="pc-ready" tabindex="-1">CID ${v.cid} · ${esc(r.formula)} · PubChem 模型构象</h3>
      ${button('back','返回候选','text')}</div>
    <div class="pc-layout">
      <div id="pc-model">${sceneHTML()}</div>
      <div class="stack">
        <div class="pc-stats"><strong>${r.atom_count} 原子</strong><span>含氢 ${r.hydrogen_count} 个</span><span>形式电荷合计 ${charge(r.formal_charge)}</span></div>
        <p>${esc(row.iupac_name||'IUPAC 名未提供')} · SDF ${r.version}，坐标单位 Å。连线按距离示意，不能判定键级。</p>
        <p>请核对立体构型、质子化、氢原子和电子态。这是一个模型构象，不能据此认定最低能或实验结构。</p>
        <details id="pc-proof" class="pc-urls">
          <summary>核对身份、原序 XYZ 与来源摘要</summary>
          ${identity(row)}
          ${addresses([v.source_url])}
          <small>原始 SDF · SHA-256</small><code>${v.sdf_sha256}</code>
          <small>XYZ · SHA-256</small><code>${v.xyz_sha256}</code>
          <pre tabindex="0" aria-label="原序 XYZ 坐标">${esc(v.xyz)}</pre>
          ${warnings([...v.warnings,...r.warnings])}
        </details>
      </div>
    </div>
    <div class="pc-layout">
      <section class="pc-action">
        <h3>带入体系与机理</h3>
        ${target>=8?'<p>草稿已有 8 套体系，请先下载或在「管理体系」腾出空位后再查。</p>':`
          <p>${target?`保留原有 ${target} 套体系，追加到第 ${target+1} 套。`:'填入第 1 套空白体系。'}仅带入原序 XYZ、CID 和来源摘要，保留研究方向和溶剂。可撤销，不改原项目。</p>
          ${checkbox('draft-ok','我已核对目标和构象，电荷与多重度留空，带入后自行填写')}
          ${button('apply',target?`追加为第 ${target+1} 套体系`:'带入空白体系','primary','disabled')}`}
      </section>
      <section class="pc-action">
        <h3>保留 SDF 原件</h3>
        <p>XYZ 不含键级与立体标记。ZIP 另含原始 SDF、XYZ、来源与校验，供复核。下载和带入均不再联网。</p>
        ${checkbox('zip-ok','我确认下载含完整坐标和 PubChem 属性的文件')}
        ${button('download',icon('download')+'下载结构 ZIP','outline','disabled')}
      </section>
    </div>
  </div>`
}

const pending={
  preview:'正在本机核对检索词…',lookup:'正在向 PubChem 查询身份…',
  'structure-preview':'正在本机核对所选 CID…',structure:'正在获取并核对原始 3D SDF…',
  apply:'正在本机核对坐标与目标…',download:'正在本机核对 SDF 和来源…'
}
const idOf=v=>v?.preview_id??v?.structure_id??v?.lookup_id
const same=(object,snapshot)=>object&&Object.keys(snapshot).every(k=>object[k]===snapshot[k])

export function pubchemController({state,api,dialog,downloadPath,editSystems,local}) {
  let c
  const get=id=>$('#pc-'+id,c.root)
  const terms=()=>({mode:$('[name=pc-mode]:checked',c.root).value,query:c.input.value.trim()})
  const live=()=>c?.modal.open&&c.root.isConnected&&state.boot===c.boot&&state.step===0&&
    c.project===state.project&&c.updated===state.project?.updated_at&&c.plan===state.project?.selected_plan_id&&
    state.draft===c.draft&&state.active===c.index&&same(state.draft,c.fields)&&
    c.draft.systems.length===c.systems.length&&c.systems.every((s,i)=>same(c.draft.systems[i],s))
  const valid=()=>live()&&(!c.key||same(terms(),c.key))&&[...c.tickets.values()].every(t=>
    Date.now()<t.until&&performance.now()<t.deadline)

  function discard(id,boot) {
    if(token(id)&&boot===state.boot) api(path+'discard',{id}).catch(()=>{})
  }
  function drop(key,revoke=true) {
    const id=idOf(c[key])
    if(id&&c.tickets.delete(id)&&revoke) discard(id,c.boot)
    c[key]=null
  }
  function remember(key,data) {
    const id=idOf(data),duration=data.expires_in*1000
    check(token(id)&&!c.tickets.has(id))
    c[key]=data
    c.tickets.set(id,{until:Date.now()+duration,deadline:performance.now()+duration})
  }
  function schedule() {
    clearTimeout(c.timer)
    if(!c.tickets.size) return
    const session=c,wait=Math.min(...[...c.tickets.values()].map(t=>t.deadline-performance.now()))
    c.timer=setTimeout(()=>{if(c===session) reset(expired)},Math.max(0,wait))
  }
  function release(keepRows=false) {
    clearTimeout(c.timer)
    c.op?.abort()
    c.scene?.destroy()
    c.op=c.scene=c.row=null
    drop('preview')
    drop('structure')
    if(!keepRows) {
      drop('lookup')
      c.key=null
    }
    c.content.replaceChildren()
    c.request.replaceChildren()
    c.modal.classList.remove('gm-wide')
    schedule()
  }
  function destroy() {
    if(!c) return
    release()
    c.modal.removeEventListener('cancel',c.collapse,true)
    c.root.onclick=c.root.oninput=c.root.onchange=c.input.onkeydown=null
    c.input.value=''
    c.root.replaceChildren()
    c=null
  }
  function notice(message='',risk=false) {
    c.notice.textContent=message
    c.notice.classList.toggle('pc-risk',risk)
  }
  function focus(node) {
    c.modal.scrollTop=0
    node.focus()
  }
  function refresh() {
    const busy=!!c.op,q=terms(),byName=q.mode==='name',step=c.structure?2:c.lookup?1:0
    const issue=inputError(q.mode,q.query)
    Array.from(get('steps').children).forEach((el,i)=>el.setAttribute('aria-current',i===step?'step':'false'))
    get('start').hidden=!!c.lookup
    get('reset').hidden=!c.lookup
    get('entry').hidden=!!c.preview
    c.input.inputMode=byName?'text':'numeric'
    c.input.placeholder=byName?'如 ethanol':'如 702'
    c.input.setAttribute('aria-invalid',String(Boolean(q.query&&issue)))
    get('label').textContent=byName?'一个公开化合物名称':'正整数 CID'
    get('example').textContent=byName?'填入 ethanol':'填入 702'
    get('preview').disabled=busy||!!issue
    get('clear').disabled=!c.input.value&&!busy
    get('pending').hidden=!busy
    c.content.inert=c.request.inert=busy
    if(c.preview) {
      const send=get(c.row?'fetch':'lookup')
      send.disabled=busy||!get('consent').checked
    }
    if(c.structure) {
      if(get('apply')) get('apply').disabled=busy||!get('draft-ok').checked
      get('download').disabled=busy||!get('zip-ok').checked
    }
  }
  function reset(message='',keepRows=false,risk=true) {
    release(keepRows)
    if(c.lookup) c.content.innerHTML=candidates(c.lookup)
    notice(message,risk)
    refresh()
    focus(message?c.notice:c.lookup?get('found'):c.input)
  }
  function edit() {
    release()
    const q=terms()
    notice(q.query?inputError(q.mode,q.query):'',true)
    refresh()
  }
  function showStructure(view,geometry) {
    c.modal.classList.add('gm-wide')
    c.content.innerHTML=structure(view,c.row,molfileTarget(c.draft))
    const model=$('.scene',c.content)
    $('[data-act=saveImage]',model).remove()
    c.scene=new Scene(model)
    c.scene.set(geometry,'','','')
  }
  function body(action) {
    if(action==='preview') {
      const q=terms()
      check(!inputError(q.mode,q.query))
      c.key=q
      return q
    }
    if(action==='lookup'||action==='structure') {
      check(c.preview&&get('consent').checked)
      get('consent').checked=false
      if(action==='lookup') {
        verifyPubchemPreview(c.preview,c.key)
        return {...c.key,preview_id:c.preview.preview_id,consent:true}
      }
      verifyStructurePreview(c.preview,c.lookup,c.row)
      return {lookup_id:c.lookup.lookup_id,cid:c.row.cid,preview_id:c.preview.preview_id,consent:true}
    }
    if(action==='structure-preview') return {lookup_id:c.lookup.lookup_id,cid:c.row.cid}
    const {structure_id,cid,sdf_sha256,xyz_sha256}=c.structure
    const data={structure_id,cid,sdf_sha256,xyz_sha256,confirmed:true}
    if(action==='apply') {
      check(get('draft-ok')?.checked)
      data.target=molfileTarget(c.draft)+1
      check(data.target<=8)
    } else check(action==='download'&&get('zip-ok').checked)
    if(get('draft-ok')) get('draft-ok').checked=false
    get('zip-ok').checked=false
    return data
  }
  function failed(e,action) {
    const code=e.httpStatus
    if(e.message===invalid) return reset(invalid)
    if(code===409||code===403) return reset(code===403?
      '本次授权或本机会话已失效。请重新预览。若工作台已重启，请先保留草稿再刷新。':
      '预览已失效或本机正忙。请重新预览，草稿未更改。')
    const message=[413,422,429,502,504].includes(code)&&safe(e.message,512)?e.message:
      '本次操作未能完成。请检查本机服务，重新预览或改用本机文件。'
    reset(message,(action==='structure'||action==='structure-preview')&&!!c.lookup)
  }
  async function run(action) {
    if(c.op) return
    if(!valid()) return reset(expired)
    const session=c,task=c.op=new AbortController()
    const current=()=>c===session&&c.op===task
    let data
    try {
      const payload=body(action)
      notice()
      get('pending').querySelector('span').textContent=pending[action]
      refresh()
      focus(get('cancel'))
      data=await api(path+action,payload,action==='download'?{attachment:archive}:false,task.signal)
      if(!current()) return
      if(!valid()) return reset(expired)
      let next
      if(action==='preview'||action==='structure-preview') {
        if(action==='preview') verifyPubchemPreview(data,payload)
        else verifyStructurePreview(data,c.lookup,c.row)
        remember('preview',data)
        c.request.innerHTML=online(data,action==='structure-preview')
        next=get('request-title')
      } else if(action==='lookup'||action==='structure') {
        if(action==='lookup') {
          verifyPubchemLookup(data,c.key)
          remember('lookup',data)
          c.content.innerHTML=candidates(data)
          next=get('found')
        } else {
          const geometry=await verifyPubchemStructure(data,c.row)
          if(!current()) return
          if(!valid()) return reset(expired)
          remember('structure',data)
          showStructure(data,geometry)
          next=get('ready')
        }
        drop('preview',false) // consumed by this one network operation
        c.request.replaceChildren()
      } else if(action==='apply') {
        const target=molfileTarget(c.draft)+1
        check(target===payload.target)
        const system=pubchemSystem(data,c.structure,target)
        editSystems('已带入 '+system.name+'，请核对电荷、多重度、角色和环境',()=>{
          c.draft.systems[target-1]=system
          state.active=target-1
        })
        $('[data-system=charge]').focus()
        return
      } else {
        check(data instanceof Blob&&data.size>22&&await data.slice(0,4).text()==='PK\u0003\u0004')
        if(!current()) return
        if(!valid()) return reset(expired)
        const url=URL.createObjectURL(data)
        try {downloadPath(url,archive)}
        finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
        notice('已请求下载。带入体系仍需单独确认。')
        next=c.notice
      }
      c.op=null
      schedule()
      refresh()
      focus(next)
    } catch(e) {
      if(current()) failed(e,action)
    } finally {
      // Even if transport cancellation arrived too late, release the new
      // server-side ID. Do not disturb an unrelated, newer operation.
      const id=idOf(data)
      if(id&&!session.tickets.has(id)) discard(id,session.boot)
    }
  }
  function pick(cid) {
    const row=c.lookup?.rows.find(x=>x.cid===cid)
    if(!row?.available||c.op||c.row) return
    c.row=row
    c.content.innerHTML=review(row)
    return run('structure-preview')
  }
  function click(e) {
    const button=e.target.closest('button')
    if(!button||button.disabled||!c||!c.root.contains(button)) return
    const id=button.id.slice(3)
    if(id==='offline') return local()
    if(id==='clear'||id==='example') {
      c.input.value=id==='clear'?'':terms().mode==='name'?'ethanol':'702'
      edit()
      c.input.focus()
      return
    }
    if(id==='cancel') return reset('已停止等待，已发请求无法收回。请重新预览。',!!c.lookup,false)
    if(id==='reset') return reset()
    if(c.op||!button.id.startsWith('pc-')) return
    if(!valid()) return reset(expired)
    if(id==='back'||id==='withdraw') return reset('',!!c.lookup)
    if(button.dataset.pcCid) return pick(Number(button.dataset.pcCid))
    if(['preview','lookup','fetch','download','apply'].includes(id)) return run(id==='fetch'?'structure':id)
  }
  function open(trigger) {
    if(c||state.step!==0||!trigger?.isConnected||document.querySelector('dialog[open]')) return
    dialog('PubChem 找结构',shell(molfileTarget(state.draft)),'gm-modal pc-modal')
    const root=$('#pc'),modal=root.closest('dialog')
    c={trigger,root,modal,boot:state.boot,tickets:new Map(),draft:state.draft,index:state.active,
      fields:{...state.draft},systems:state.draft.systems.map(s=>({...s})),project:state.project,
      plan:state.project?.selected_plan_id,updated:state.project?.updated_at}
    for(const id of ['content','request','notice']) c[id]=get(id)
    c.input=get('query')
    c.collapse=e=>{
      const expand=$('.scene.expanded [data-act=expand]',root)
      if(e.target!==modal||!expand) return
      e.preventDefault()
      e.stopImmediatePropagation()
      expand.click()
      expand.focus()
    }
    modal.addEventListener('cancel',c.collapse,true)
    root.onclick=click
    root.oninput=e=>{
      e.stopPropagation()
      if(e.target===c.input) edit()
    }
    root.onchange=e=>{
      e.stopPropagation()
      if(e.target.name==='pc-mode') {
        c.input.value=''
        edit()
      } else if(e.target.matches('input[type=checkbox]')) refresh()
    }
    c.input.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing&&!c.op&&!c.preview&&!get('preview').disabled) {
        e.preventDefault()
        run('preview')
      }
    }
    refresh()
    c.input.focus()
  }
  return {open,destroy,get trigger(){return c?.trigger}}
}
