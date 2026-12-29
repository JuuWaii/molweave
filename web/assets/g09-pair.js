// File handles live for one dialog only. Re-read on every operation and
// never move an authorization, a route or a cached payload between readers.
import { $ } from './ui.js'
import { draftXYZ } from './scene.js'
import { sha } from './precision.js'
import { fileRequest } from './g09-vibrations.js'
import { pairStart, pairResult, firstMode, modeReading, projection } from './g09-pair-view.js'

const path='/api/gaussian/pair/'
const invalid='未收到与本次来源一致的核对结果，请重新预览。'
const expired='预览已过期，请重新核对所选文件。'
const check=ok=>{if(!ok) throw Error(invalid)}
const positive=n=>Number.isSafeInteger(n)&&n>0
const finite=Number.isFinite
const vector=v=>Array.isArray(v)&&v.length===3&&v.every(finite)
const field=s=>typeof s==='string'&&s.length>0&&s.length<=512&&!/[\x00-\x1f\x7f]/.test(s)
const strings=a=>Array.isArray(a)&&a.every(field)
const close=(x,y)=>Math.abs(x-y)<=1e-10*Math.max(1,Math.abs(y))
const sides=['opt','freq']

function source(s,hash,opt) {
  check(s&&sha(s.source_sha256)&&(!hash||hash===s.source_sha256)&&typeof s.synthetic==='boolean'&&
    [s.method,s.scf_method,s.basis,s.revision,s.energy_printed].every(field)&&strings(s.settings)&&
    Number.isSafeInteger(s.charge)&&positive(s.multiplicity)&&
    finite(s.energy_eh)&&Number(s.energy_printed)===s.energy_eh&&
    positive(s.atom_count)&&s.atom_count>=2&&s.atom_count<=(opt?200:100)&&
    strings(s.elements)&&s.elements.length===s.atom_count&&typeof s.xyz==='string')
  const lines=[s.route_line,s.charge_line,s.orientation_line,s.first_atom_line,s.last_atom_line,s.basis_line,s.scf_line,
    ...(opt?[s.step_line,s.status_line]:[s.frequency_line]),s.termination_line]
  check(lines.every((n,i)=>positive(n)&&(!i||n>lines[i-1]))&&s.last_atom_line===s.first_atom_line+s.atom_count-1)
  if(opt) check(['converged','exhausted'].includes(s.status)&&positive(s.step_count)&&s.step_count<=s.max_steps&&s.multiplicity===1)
  const atoms=draftXYZ(s.xyz,false)?.atoms
  check(atoms?.length===s.atom_count&&atoms.every((a,i)=>a.element===s.elements[i]))
  return atoms
}

function alignment(g,opt,freq,matched) {
  const within=(n,limit)=>finite(n)&&n>=0&&(!matched||n<=limit)
  check(g&&Array.isArray(g.atoms)&&g.atoms.length===opt.length&&typeof g.degenerate==='boolean'&&
    [g.rmsd_limit_a,g.residual_limit_a,g.pair_limit_a].every(x=>finite(x)&&x>0)&&
    within(g.raw_rmsd_a,Infinity)&&within(g.rmsd_a,g.rmsd_limit_a)&&within(g.max_residual_a,g.residual_limit_a)&&
    within(g.max_pair_delta_a,g.pair_limit_a)&&positive(g.max_atom)&&g.max_atom<=opt.length&&
    Array.isArray(g.max_pair)&&g.max_pair.length===2&&g.max_pair[0]<g.max_pair[1]&&
    g.max_pair.every(i=>positive(i)&&i<=opt.length)&&(!matched||!g.reflection_risk))
  const fitted=typeof g.aligned_xyz==='string'&&draftXYZ(g.aligned_xyz,false)?.atoms
  check(fitted?.length===opt.length)
  let raw=0,aligned=0
  for(const [i,a] of g.atoms.entries()) {
    check(a?.index===i+1&&a.element===opt[i].element&&vector(a.raw_a)&&vector(a.aligned_a)&&
      fitted[i].element===a.element&&['x','y','z'].every((key,j)=>
        close(a.raw_a[j],freq[i][key]-opt[i][key])&&close(a.aligned_a[j],fitted[i][key]-opt[i][key]))&&
      finite(a.residual_a)&&a.residual_a>=0&&a.residual_a<=g.max_residual_a&&close(Math.hypot(...a.aligned_a),a.residual_a))
    raw+=Math.hypot(...a.raw_a)**2
    aligned+=a.residual_a**2
  }
  const [u,w]=g.max_pair.map(n=>n-1)
  const distance=atoms=>Math.hypot(...['x','y','z'].map(k=>atoms[u][k]-atoms[w][k]))
  check(close(g.max_pair_delta_a,Math.abs(distance(opt)-distance(freq)))&&
    close(g.atoms[g.max_atom-1].residual_a,g.max_residual_a)&&
    close(g.raw_rmsd_a,Math.sqrt(raw/opt.length))&&close(g.rmsd_a,Math.sqrt(aligned/opt.length)))
}

const basis=s=>s.basis.toUpperCase().replace('**','(D,P)').replace('*','(D)')
const numerical=s=>s.settings.filter(x=>/^(SCF|INT)=/.test(x)).join(' ')

// A GJF preview can contain only the rebuilt Freq route, not settings
// for a checkpoint or hints pasted from an earlier input file.
function prepareRoute(v) {
  const o=v.opt
  const parts=/^([A-Z0-9+(),-]+) \(([56]D), (7F|10F)\)$/.exec(basis(o))
  check(parts&&typeof v.route==='string'&&v.route.length<=160&&/^[A-Z0-9-]+$/.test(o.method))
  const settings=numerical(o)
  if(settings) check(settings.split(' ').every(x=>/^(SCF=(TIGHT|QC|XQC)|INT=(SUPERFINE|ULTRAFINE|FINE))$/.test(x)))
  const expected=['#P Freq',o.method+'/'+parts[1],parts[2],parts[3],settings].filter(Boolean).join(' ')
  check(v.route.replace('\n',' ')===expected)
}

function modes(m,s) {
  check(m&&typeof m.linear==='boolean'&&m.mode_count===s.atom_count*3-(m.linear?5:6)&&
    Array.isArray(m.modes)&&m.modes.length===m.mode_count&&m.modes.every((x,i)=>
      x?.index===i+1&&finite(x.frequency_cm1)&&finite(x.ir_km_mol)&&x.ir_km_mol>=0&&
      positive(x.line)&&x.line>=s.frequency_line&&positive(x.first_atom_line)&&x.first_atom_line>x.line&&
      x.last_atom_line===x.first_atom_line+s.atom_count-1&&x.last_atom_line<s.termination_line)&&
    m.negative_count===m.modes.filter(x=>x.frequency_cm1<0).length&&
    m.low_count===m.modes.filter(x=>Math.abs(x.frequency_cm1)<100).length)
}

// Fail closed on a stale file association or an inconsistent status. Only
// the service can pronounce the pair eligible and issue a matching preview.
export function validatePair(v,{example,hashes},version) {
  check(v&&v.version===version&&v.example===(example||null)&&
    typeof v.preview_id==='string'&&/^[a-zA-Z0-9_-]{32}$/.test(v.preview_id)&&
    positive(v.expires_in)&&v.expires_in<=600&&strings(v.warnings)&&field(v.prepare_reason)&&
    Array.isArray(v.checks)&&v.checks.length&&v.checks.every(k=>k&&field(k.label)&&field(k.detail)&&typeof k.ok==='boolean')&&
    v.energy_tolerance_eh===1e-6)
  const passed=v.checks.every(k=>k.ok),pair=!!(example||hashes.freq),matched=pair&&passed
  check(v.status===(pair?(matched?'matched':'mismatch'):'opt_only')&&
    v.can_prepare===(!pair&&passed)&&v.can_download===matched&&(!example||v.synthetic)&&
    (example||sha(hashes.opt))&&(!hashes.freq||sha(hashes.freq)))
  const opt=source(v.opt,hashes.opt,true)
  check(v.synthetic===(v.opt.synthetic||!!v.freq?.synthetic)&&(!passed||v.opt.status==='converged'))
  const keys=pair?['completion','source','revision','state','method','basis','settings','order','energy']:['completion','prepare']
  if(v.geometry) keys.push('distances','alignment')
  check(keys.every(key=>v.checks.filter(k=>k.key===key).length===1))
  if(v.can_prepare) {
    check(!v.synthetic&&opt.length<=100)
    prepareRoute(v)
  } else check(v.route===null)
  if(!matched) check(v.vibrations===null)
  if(!pair) {
    check(v.freq===null&&v.geometry===null&&v.energy_delta_eh===null)
    return
  }
  const freq=source(v.freq,hashes.freq,false)
  check(finite(v.energy_delta_eh)&&v.opt.source_sha256!==v.freq.source_sha256&&
    Math.abs(v.energy_delta_eh-(v.freq.energy_eh-v.opt.energy_eh))<=
      Number.EPSILON*(Math.abs(v.freq.energy_eh)+Math.abs(v.opt.energy_eh)+Math.abs(v.energy_delta_eh)))
  if(matched) {
    check(basis(v.opt)===basis(v.freq)&&numerical(v.opt)===numerical(v.freq)&&
      v.opt.synthetic===v.freq.synthetic&&Math.abs(v.energy_delta_eh)<=v.energy_tolerance_eh&&
      v.freq.multiplicity===1&&['charge','method','revision','scf_method'].every(k=>v.opt[k]===v.freq[k]))
    modes(v.vibrations,v.freq)
  }
  if(opt.length!==freq.length||opt.some((a,i)=>a.element!==freq[i].element)) {
    check(!matched&&v.geometry===null)
    return
  }
  alignment(v.geometry,opt,freq,matched)
  return projection(opt,v.geometry)
}

async function verifyAttachment(blob,v) {
  if(v.can_prepare) {
    const o=v.opt,xyz=o.xyz.trimEnd().split('\n').slice(2).join('\n')
    const expected=`${v.route}\n\nMW Opt SHA256 ${o.source_sha256}\n\n${o.charge} ${o.multiplicity}\n${xyz}\n\n`
    check(blob.size===expected.length&&await blob.text()===expected)
  } else {
    const magic=new DataView(await blob.slice(0,4).arrayBuffer())
    check(magic.byteLength===4&&magic.getUint32(0)===0x504b0304)
  }
}

export function gaussianPair({state,api,dialog,downloadPath,openReader}) {
  let active
  const live=c=>c&&active===c&&c.root.isConnected&&c.step===state.step&&c.project===state.project&&
    c.updated===state.project?.updated_at&&c.plan===state.project?.selected_plan_id
  const act=(c,a)=>$('[data-act=g09Pair'+a+']',c.root)
  function status(c,text='',error=false) {
    c.note.textContent=text
    c.note.classList.toggle('ir-risk',error)
    c.result.setAttribute('aria-busy',String(!!c.op))
  }
  function discard(c) {
    c.op?.abort()
    clearTimeout(c.timer)
    c.op=c.view=c.confirm=c.draw=c.mode=null
    c.result.replaceChildren()
  }
  function destroy() {
    if(active) {discard(active);active.files={}}
    active=null
  }
  function start(c,message='',focus='opt') {
    discard(c)
    const root=c.root,modal=root.closest('dialog')
    modal.classList.remove('gm-wide')
    $('#gp-start',root).hidden=false
    $('#gp-busy',root).hidden=true
    const {opt,freq}=c.files
    for(const kind of sides) {
      const selected=c.files[kind]
      const name=$('#gp-'+kind+'-name',root)
      name.textContent=selected?selected.file.name:c.hints[kind]
      $('[data-act=g09PairPick][data-kind='+kind+']',root).lastChild.textContent=selected?'换文件':'选文件'
      $('[data-act=g09PairRemove][data-kind='+kind+']',root).hidden=!selected
    }
    act(c,'View').disabled=!opt
    act(c,'View').lastChild.textContent=opt&&!freq?'预览 Freq 输入':'核对两份日志'
    act(c,'Clear').hidden=!opt&&!freq
    $('#gp-exercises',root).hidden=!!(opt||freq)
    status(c,message,!!message)
    const dest=message?c.note:focus==='view'?act(c,'View'):$('[data-act=g09PairPick][data-kind='+focus+']',root)
    dest.focus({preventScroll:true})
    modal.scrollTop=0
  }
  function open(trigger,transfer) {
    if(active||!trigger.isConnected) return
    dialog('核对 Gaussian 优化与频率',pairStart(),'gm-modal gp-modal')
    const root=$('#gp-root')
    const c=active={trigger,root,step:state.step,project:state.project,updated:state.project?.updated_at,
      plan:state.project?.selected_plan_id,result:$('#gp-result',root),note:$('#gp-status',root),files:{},hints:{}}
    if(transfer) c.files[transfer.kind]=transfer
    for(const kind of sides) {
      c.hints[kind]=$('#gp-'+kind+'-name',root).textContent
      const input=$('#gp-'+kind,root)
      input.onchange=()=>{
        const file=input.files[0]
        input.value=''
        if(!file||!live(c)||c.op||c.view) return
        delete c.files[kind]
        if(!/\.(log|out)$/i.test(file.name)||!file.size||file.size>4*1024*1024)
          return start(c,'请选择单个非空的 .log 或 .out 文件，每份最多 4 MiB。')
        c.files[kind]={file}
        start(c,'',c.files.opt&&c.files.freq?'view':c.files.opt?'freq':'opt')
      }
    }
    start(c,'',transfer?.kind==='opt'?'freq':'opt')
  }
  function fresh(c) {
    if(!live(c)||!c.view) return false
    if(Date.now()<c.expires) return true
    start(c,expired)
    return false
  }
  async function read(c,example,current) {
    if(example) return {query:{example},example,hashes:{}}
    const query={},hashes={}
    for(const kind of sides) {
      const source=c.files[kind]
      if(!source) continue
      let parsed
      try {parsed=await fileRequest(source.file,current)} catch {}
      if(!current()) return
      if(!parsed||source.hash&&source.hash!==parsed.hash) {
        delete c.files[kind]
        start(c,kind==='opt'?'优化文件已改变或无法重读，请重选 Opt。':'频率文件已改变或无法重读，请重选 Freq。')
        return
      }
      hashes[kind]=parsed.hash
      query[kind+'_base64']=parsed.query.content_base64
    }
    return {query,hashes}
  }
  function failure(c,e) {
    if(e.httpStatus===409) return start(c,'预览已失效、原件不符或本机正忙，请重新核对。')
    if(e.httpStatus===403) return start(c,'本机会话已失效，请刷新工作台后重选文件。')
    if([413,422].includes(e.httpStatus)||e.message===invalid) return start(c,e.message)
    start(c,'本机读取或复核失败，请检查服务后重新预览。')
  }
  async function preview(c,example) {
    if(c.view||c.op||!example&&!c.files.opt||example&&(c.files.opt||c.files.freq)) return
    const op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op
    $('#gp-start',c.root).hidden=true
    $('#gp-busy',c.root).hidden=false
    $('#gp-busy button',c.root).focus()
    status(c,example?'正在读取合成示例…':'正在本机核对来源、计算层级和原子坐标…')
    try {
      const parsed=await read(c,example,current)
      if(!current()) return
      const begin=Date.now()
      const v=await api(path+'view',parsed.query,false,op.signal)
      if(!current()) return
      c.draw=validatePair(v,parsed,state.boot.version)
      for(const kind of Object.keys(parsed.hashes)) c.files[kind].hash=parsed.hashes[kind]
      c.view=v
      c.expires=begin+v.expires_in*1000
      if(!fresh(c)) return
      c.timer=setTimeout(()=>{if(live(c)&&c.view===v) start(c,expired)},c.expires-Date.now())
      present(c,v)
      c.op=null
      status(c)
    } catch(e) {if(current()) failure(c,e)}
  }
  function present(c,v) {
    const {root,result}=c
    $('#gp-busy',root).hidden=true
    const modal=root.closest('dialog')
    modal.classList.toggle('gm-wide',!!v.freq)
    result.innerHTML=pairResult(v)
    for(const kind of Object.keys(c.files)) {
      const label=$('#gp-'+kind+'-label',root)
      label.textContent=c.files[kind].file.name
      label.hidden=false
    }
    if(v.vibrations) {
      const mode=$('#gp-mode',root)
      mode.onchange=()=>{
        if(!fresh(c)) return
        c.mode=v.vibrations.modes[Number(mode.value)-1]
        $('#gp-reading',root).innerHTML=modeReading(c.mode)
      }
      mode.value=firstMode(v.vibrations.modes)
      mode.onchange()
    }
    if(c.draw) {
      const plane=$('#gp-plane',root),orientation=$('#gp-orientation',root),atom=$('#gp-atom',root)
      const draw=()=>{
        if(!fresh(c)) return
        const {svg,text}=c.draw.draw(plane.value,orientation.value,Number(atom.value))
        $('#gp-plot',root).innerHTML=svg
        $('#gp-vector',root).textContent=text
      }
      plane.value=c.draw.plane
      plane.onchange=orientation.onchange=atom.onchange=draw
      draw()
    }
    c.confirm=$('#gp-confirm',root)
    if(c.confirm) c.confirm.onchange=()=>{
      if(fresh(c)) act(c,'Download').disabled=!!c.op||!c.confirm.checked
    }
    $('#gp-title',root).focus({preventScroll:true})
    modal.scrollTop=0
  }
  function revoke(c,message) {
    c.op?.abort()
    c.op=null
    c.confirm.checked=c.confirm.disabled=false
    $('#gp-result [data-act=g09PairCancel]',c.root).hidden=true
    act(c,'Download').disabled=true
    $('#gp-save',c.root).textContent=message
    status(c)
    c.confirm.focus({preventScroll:true})
  }
  async function download(c) {
    if(!fresh(c)||c.op||!c.confirm?.checked) return
    const v=c.view,prepare=v.can_prepare
    const name=prepare?'MolWeave-G09-frequency.gjf':'MolWeave-G09-pair.zip'
    const op=c.op=new AbortController()
    const current=()=>live(c)&&c.op===op&&c.view===v&&fresh(c)
    c.confirm.checked=false
    c.confirm.disabled=true
    act(c,'Download').disabled=true
    const cancel=$('#gp-result [data-act=g09PairCancel]',c.root)
    cancel.hidden=false
    cancel.focus({preventScroll:true})
    $('#gp-save',c.root).textContent='正在重新核对原件与下载内容…'
    status(c)
    try {
      const parsed=await read(c,v.example,current)
      if(!current()) return
      const body={...parsed.query,preview_id:v.preview_id,confirm_coordinates:true,opt_sha256:v.opt.source_sha256}
      if(!prepare) body.freq_sha256=v.freq.source_sha256
      const blob=await api(path+(prepare?'prepare':'download'),body,{attachment:name},op.signal)
      if(!current()) return
      await verifyAttachment(blob,v)
      if(!current()) return
      const url=URL.createObjectURL(blob)
      try {downloadPath(url,name)}
      finally {setTimeout(()=>URL.revokeObjectURL(url),30000)}
      revoke(c,'已生成 '+name+'，分享前请核对坐标。')
    } catch(e) {if(current()) failure(c,e)}
  }
  function reader(c,kind) {
    const file=c.files[kind]
    if(!file||!fresh(c)||c.op||c.view.example||file.hash!==c.view[kind]?.source_sha256) return
    openReader(kind,c.trigger,file.file,file.hash,kind==='freq'?c.mode?.index:undefined)
  }
  function row(c,b,key) {
    if(!fresh(c)) return
    const field=$('#gp-'+key,c.root)
    field.value=b.dataset.index
    field.onchange()
    field.focus({preventScroll:true})
    field.scrollIntoView({block:'center'})
  }
  const run=fn=>b=>{if(live(active)&&active.root.contains(b)) return fn(active,b)}
  const actions={
    g09PairOpen:open,
    g09PairPick:run((c,b)=>{if(!c.view&&!c.op) $('#gp-'+b.dataset.kind,c.root).click()}),
    g09PairRemove:run((c,b)=>{if(!c.view&&!c.op) {delete c.files[b.dataset.kind];start(c,'',b.dataset.kind)}}),
    g09PairClear:run(c=>{c.files={};start(c)}),
    g09PairView:run(c=>preview(c)),
    g09PairRotated:run(c=>preview(c,'rotated')),
    g09PairDifferent:run(c=>preview(c,'different')),
    g09PairBack:run(c=>start(c,'',c.files.opt&&!c.files.freq?'freq':'opt')),
    g09PairStop:run(c=>{if(c.op&&!c.view) start(c)}),
    g09PairCancel:run(c=>{if(c.op&&c.view) revoke(c,'已取消下载，请重新确认。')}),
    g09PairAtom:run((c,b)=>row(c,b,'atom')),
    g09PairMode:run((c,b)=>row(c,b,'mode')),
    g09PairReadOpt:run(c=>reader(c,'opt')),
    g09PairReadFreq:run(c=>reader(c,'freq')),
    g09PairDownload:run(download)
  }
  return {actions,open,destroy,get trigger(){return active?.trigger}}
}
