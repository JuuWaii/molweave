// No service, file access or application state. All curves and views are invented.
import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {crc32} from 'node:zlib'
import {exampleCurve, inspectCurve, parseCurve, makeSource, compare, report} from '../../molweave/compute/ir_compare.mjs'

const bytes = text => new TextEncoder().encode(text)
const digest = data => createHash('sha256').update(data).digest('hex')
const options = {x_column:1, y_unit:'A', header:false}
const parse = (text, extra={}) => parseCurve(bytes(text), {...options,...extra})
const sample = () => parse(exampleCurve(), {y_unit:'%T', header:true})
const privateData = {
  project_id:'project-PRIVATE', xyz:'coordinates-PRIVATE', preview_id:'ticket-PRIVATE',
  title:'title-PRIVATE', filename:'/PRIVATE/test.csv', run_id:'PRIVATE', token:'PRIVATE'
}
const view = () => ({
  ...privateData, version:'0.63.0', charge:0, multiplicity:1, example:false,
  source_sha256:'a'.repeat(64), revision:'G09RevD.01', method:'B3LYP', scf_method:'RB3LYP',
  basis:'6-31+G(d,p) (5D, 7F)', mode_count:7,
  modes:[[-21,12],[0,1],[1500,42],[1500,1],[1600,0],[1601,5],[3680,230]].map(([frequency_cm1,ir_km_mol],i)=>({
    index:i+1,frequency_cm1,ir_km_mol,line:83+Math.floor(i/3)*11,raman_a4_amu:349183,private:'PRIVATE'
  }))
})
const makeG = () => makeSource('g09',view())
function stencil(step_angstrom, shift, blocked=false) {
  const modes = [0,600,605,607,1550].map((x,i)=>({
    index:i+1,frequency_cm1:i===0?x:x+shift,group_index:[null,1,1,2,3][i],strength_e2_u:[5,1,3,0,2][i]
  }))
  const groups = [[2,3],[4],[5]].map((mode_indices,i)=>{
    const x=mode_indices.map(k=>modes[k-1].frequency_cm1)
    return {index:i+1,mode_indices,min_cm1:x[0],max_cm1:x.at(-1),frequency_cm1:(x[0]+x.at(-1))/2,
      strength_e2_u:[4,0,2][i],relative:blocked?null:[100,null,50][i]}
  })
  return {step_angstrom,modes,groups,max_strength_e2_u:blocked?null:4}
}
const xtb = (blocked=false) => ({
  ...privateData, version:'0.63.0', source_version:'0.61.0', source_sha256:'c'.repeat(64),
  charge:1,multiplicity:1,method:'GFN2-xTB',tblite_version:'0.8.0',mode_count:5,
  stencils:[stencil(.005,0,blocked),stencil(.010,3,blocked)],group_tolerance_cm1:5,
  normalization_blocked:blocked,signal_floor_e2_u:blocked?4:1e-8
})

test('raw two-column preview, BOM and CRLF, reversed columns, decimal preservation and hash', async()=>{
  const data = bytes('\uFEFF"透射比 (%)"\t"波数 (cm⁻¹)"\r\n100.000\t1.55800e3\r\n"10.00"\t+01559\r\n1.000\t1560.00\r\n')
  assert.deepEqual(inspectCurve(data),{row_count:4,delimiter:'\t',rows:[
    {line:1,cells:['透射比 (%)','波数 (cm⁻¹)']},{line:2,cells:['100.000','1.55800e3']},
    {line:3,cells:['10.00','+01559']},{line:4,cells:['1.000','1560.00']}
  ]})
  const curve=await parseCurve(data,{x_column:2,header:true,y_unit:'%T'})
  assert.equal(curve.sha256,digest(data))
  assert.equal(curve.descending,false)
  assert.deepEqual(curve.points.map(p=>p.a),[0,1,2])
  assert.deepEqual(curve.points[1],{x:1559,y:10,line:3,a:1,raw_x:'+01559',raw_y:'10.00'})
  assert.throws(()=>curve.points[0].x=8)
  assert.throws(()=>curve.points.reverse())
  assert.throws(()=>compare({...curve},makeG(),[]))
})

test('teaching bands are explicit even after reversing the numeric rows, no change to raw values',async()=>{
  const text=exampleCurve(),c=await sample()
  assert.equal(c.synthetic,true)
  assert.equal(c.descending,true)
  assert.equal(c.count,1801)
  assert.equal(inspectCurve(bytes(text)).rows.length,5)
  for (const [j,p] of [[1201,1598],[178,3644]]) {
    assert.equal(c.points[j].x,p)
    assert.ok(c.points[j-1].a<c.points[j].a&&c.points[j+1].a<c.points[j].a)
  }
  const reversed=text.trim().split('\r\n').slice(1).reverse().join('\n')
  const r=await parse(reversed,{y_unit:'%T'})
  assert.equal(r.synthetic,true)
  assert.notEqual(c.sha256,r.sha256)
  assert.deepEqual(r.points.map(p=>p.a).reverse(),c.points.map(p=>p.a))
})

for(const [unit,label,ys,expected] of [
  ['A','A',['-.01300','+.5','100.0'],[-.013,.5,100]],
  ['A','Absorbance',['-1E-3','-2.5e-4','0'],[-.001,-.00025,0]],
  ['A','吸光度',['-100','1.25','0'],[-100,1.25,0]],
  ['T','Transmittance',['.1','.25','1'],[1,.6020599913279624,0]],
  ['T','透过率',['1.0000E0','0.5','1e-100'],[0,.3010299956639812,100]],
  ['%T','%Transmittance',['1e2','50','1e-98'],[0,.3010299956639812,100]],
  ['%T','透射率/%',['100','50','0.01'],[0,.3010299956639812,4]],
  ['%T','Transmittance [%]',['100','10','0.001'],[0,1,5]]
]) test('explicit unit '+label,async()=>{
  const c=await parse('Wave number [cm^-1],'+label+'\n'+ys.map((y,i)=>`${50000-i},${y}`).join('\n'),{header:true,y_unit:unit})
  assert.equal(c.synthetic,false)
  assert.deepEqual(c.points.map(p=>p.raw_y),ys)
  c.points.forEach((p,i)=>assert.ok(Math.abs(p.a-expected[i])<1e-13))
})

for (const [name,text,extra,pattern] of [
  ['empty','',{},/非空/],
  ['one','10,0.1',{},/至少/],
  ['just header and one','x,y\n1,2',{header:true},/2–50/],
  ['blank line','10,1\n\n20,1',{},/第 2 行/],
  ['second final newline','10,1\n20,1\n\n',{},/第 3 行/],
  ['zero abscissa','10,1\n0,0',{},/第 2 行/],
  ['negative abscissa','10,1\n-1,0',{},/波数/],
  ['high abscissa','1,0\n50000.0001,1',{},/波数/],
  ['duplicate','123.00,1\n1.23e2,0',{},/重复/],
  ['unordered','3,1\n1,1\n2,1',{},/第 3 行/],
  ['mixed','123,1\n122\t2',{},/第 2 行/],
  ['extra data','1,2\n2,3,4',{},/第 2 行/],
  ['missing','1,2\n2,',{},/第 2 行/],
  ['quote','1,2\n"3,4',{},/引号/],
  ['bare CR','1,2\r2,3',{},/控制/],
  ['direction override','1,2\n2,\u202e3',{},/控制/],
  ['control byte','1,2\n2,\0',{},/控制/],
  ['overlong','1,2\n2,'+'0'.repeat(256),{},/过长/],
  ['skip a numeric row','1,2\n2,3\n3,4',{header:true},/表头/],
  ['ambiguous unit','um,A\n1,2\n2,3',{header:true},/表头/],
  ['not wavenumber','Wavelength (nm),A\n1,2\n2,3',{header:true},/表头/],
  ['conflicting units','波数 (cm-1),透射比\n1,1\n2,.2',{header:true,y_unit:'%T'},/表头/],
  ['wrong unit','cm⁻¹,%T\n1,.5\n2,.25',{header:true,y_unit:'T'},/表头/],
  ['wrong order','A,X\n0.1,1\n0.2,2',{header:true},/表头/],
  ['hidden formula','=1+2,A\n1,2\n2,3',{header:true},/表头/],
  ['omit header','x,y\n1,2\n2,3',{},/第 1 行/],
  ['zero transmittance','1,0\n2,1',{y_unit:'T'},/大于 0/],
  ['negative transmittance','1,-0.2\n2,1',{y_unit:'T'},/大于 0/],
  ['over 1','1,1.0000000000000001\n2,1',{y_unit:'T'},/超过/],
  ['rounds to full transmission','1,0.99999999999999999\n2,1',{y_unit:'T'},/双精度/],
  ['rounds to absorbance 100','1,9.9999999999999999e-101\n2,1',{y_unit:'T'},/过小/],
  ['percent rounds to absorbance 100','1,9.9999999999999999e-99\n2,1',{y_unit:'%T'},/过小/],
  ['over 100','1,100.01\n2,1',{y_unit:'%T'},/超过/],
  ['too small','1,1e-150\n2,1',{y_unit:'%T'},/过小/],
  ['high absorbance','1,100.1\n2,0',{},/吸光度/],
  ['untrusted number','1,1e-400\n2,1',{},/溢出/],
  ['length','1,1234567890123456789\n2,1',{},/有效数字/],
  ['units not specified','1,0\n2,1',{y_unit:null},/明确/],
  ['invalid column','1,0\n2,1',{x_column:'1'},/明确/],
  ['invalid header','1,0\n2,1',{header:0},/明确/],
  ['unsupported unit','1,0\n2,1',{y_unit:'mAU'},/明确/],
  ['extra settings','1,0\n2,1',{interpolate:true},/明确/],
]) test('reject '+name,async()=>assert.rejects(parse(text,extra),pattern))

test('untrusted fields are never emitted in messages and cannot run or reach CSV',async()=>{
  for (const y of ['<img onerror=PRIVATE>','+1-PRIVATE','@PRIVATE','-PRIVATE()','=PRIVATE','10%','NaN','Infinity','1e999','0x10']) {
    await assert.rejects(parse(`1,1\n2,${y}`),e=>/第 2 行/.test(e.message)&&!e.message.includes('PRIVATE'))
  }
  for (const data of [new Uint8Array([255,254]), new Uint8Array(2097153), null]) {
    assert.throws(()=>inspectCurve(data))
    await assert.rejects(parseCurve(data,options))
  }
})

test('dual steps independent, zero/below-floor/no normalization and member ordinals',async()=>{
  const c=await parse('600,.1\n603,.4\n1550,1')
  const a=makeSource('xtb',xtb(),0), b=makeSource('xtb',xtb(),1)
  assert.deepEqual(a.sticks[0].mode_indices,[2,3])
  assert.deepEqual([a.step_angstrom,b.step_angstrom],[.005,.01])
  assert.deepEqual([a.sticks[0].x,b.sticks[0].x],[602.5,605.5])
  assert.deepEqual(compare(c,a,[]).eligible.map(x=>x.index),[1,3])
  assert.deepEqual(compare(c,b,[]).eligible.map(x=>x.index),[1])
  assert.deepEqual([a.sticks[0].y,a.sticks[1].y,a.sticks[2].y],[100,null,50])
  assert.equal(compare(c,a,[{line:2,index:1}]).rows[0].delta,.5)
  assert.equal(compare(c,b,[{line:2,index:1}]).rows[0].delta,-2.5)
  assert.throws(()=>compare(c,a,[{line:2,index:2}]))
  assert.throws(()=>compare(c,b,[{line:2,index:3}]))
  const disabled=makeSource('xtb',xtb(true),0)
  assert.deepEqual(compare(c,disabled,[]).eligible,[])
  assert.equal(compare(c,disabled,[{line:3,index:null}]).rows[0].delta,null)
})

test('no Raman substitution, imaginary, duplicate waves, zero, exact endpoints and no default association',async()=>{
  const c=await parse('A,cm⁻¹\n2,1601\n-0.52,1599\n1,1500',{header:true,x_column:2})
  const s=makeG()
  const {eligible,rows,min,max}=compare(c,s,[])
  assert.deepEqual([min,max],[1500,3680])
  assert.deepEqual(eligible.map(b=>b.index),[3,4,6])
  assert.deepEqual(rows,[])
  assert.deepEqual(s.sticks.map(b=>b.y),[12,1,42,1,0,5,230])
  assert.deepEqual(compare(c,s,[{line:2,index:6},{line:4,index:4},{line:3,index:null}]).rows.map(r=>r.delta),[0,0,null])
  for(const index of [0,1,2,5,7,999,'3',false,1.5,NaN]) assert.throws(()=>compare(c,s,[{line:2,index}]))
  for(const line of [1,5,0,'2',true,1.9]) assert.throws(()=>compare(c,s,[{line,index:null}]))
  assert.throws(()=>compare(c,s,[{line:2,index:3},{line:2,index:null}]))
  assert.throws(()=>compare(c,s,[{line:2,index:null,extra:'PRIVATE'}]))
  for (const b of [null,{},undefined,[null],Array(3)]) assert.throws(()=>compare(c,s,b))
})

test('a constructed or inconsistent source cannot replace a read snapshot',async()=>{
  const c=await sample(), original=view(), s=makeSource('g09',original)
  original.modes[2].ir_km_mol=0
  assert.equal(s.sticks[2].y,42)
  assert.throws(()=>s.sticks.push({}))
  assert.throws(()=>s.sticks[1].mode_indices.pop())
  assert.throws(()=>compare(c,{...s},[]))
  for (const patch of [{mode_count:8},{method:'RHF&PRIVATE'},{basis:'<PRIVATE>'},{source_sha256:'?'},{revision:'PRIVATE'},{revision:['G09RevD.01']}])
    assert.throws(()=>makeSource('g09',{...view(),...patch}))
  for(const patch of [{index:10},{ir_km_mol:-1},{frequency_cm1:NaN},{line:0}]) {
    const v=view();Object.assign(v.modes[0],patch)
    assert.throws(()=>makeSource('g09',v))
  }
  for(const side of [2,-1,'1',false,null]) assert.throws(()=>makeSource('xtb',xtb(),side))
  for (const source_version of ['0.60.0','0.99.0','invalid'])
    assert.throws(()=>makeSource('xtb',{...xtb(),source_version},0))
  for(const patch of [{relative:0},{frequency_cm1:603},{mode_indices:[1,3]},{strength_e2_u:40}]) {
    const v=xtb();Object.assign(v.stencils[0].groups[0],patch)
    assert.throws(()=>makeSource('xtb',v,0))
  }
  assert.throws(()=>makeSource('g09',xtb(),0))
  assert.throws(()=>makeSource('xtb',view(),0))
  assert.throws(()=>makeSource('raman',view()))
})

// Independent checks of the central directory, member bytes and both checksums.
async function unpack(blob) {
  assert.equal(blob.type,'application/zip')
  const data=Buffer.from(await blob.arrayBuffer())
  const e=data.length-22,n=data.readUInt16LE(e+10)
  assert.equal(data.readUInt32LE(e),0x06054b50)
  const files={}
  let cursor=data.readUInt32LE(e+16)
  assert.equal(cursor+data.readUInt32LE(e+12),e)
  for(let i=0;i<n;i++) {
    assert.equal(data.readUInt32LE(cursor),0x02014b50)
    const off=data.readUInt32LE(cursor+42),size=data.readUInt32LE(cursor+24)
    const len=data.readUInt16LE(cursor+28),path=data.toString('ascii',cursor+46,cursor+46+len)
    assert.equal(data.readUInt32LE(off),0x04034b50)
    assert.equal(data.readUInt16LE(off+8),0)
    assert.equal(data.readUInt32LE(off+18),size)
    assert.equal(data.toString('ascii',off+30,off+30+len),path)
    const content=data.subarray(off+30+len,off+30+len+size)
    assert.equal(crc32(content),data.readUInt32LE(cursor+16))
    assert.equal(crc32(content),data.readUInt32LE(off+14))
    assert.ok(!Object.hasOwn(files,path))
    files[path]=content.toString('utf8')
    cursor+=46+len
  }
  assert.equal(cursor,e)
  assert.deepEqual(Object.keys(files).sort(),['README.txt','SHA256SUMS','comparison.svg','curve.csv',
    'manifest.json','marks.csv','sticks.csv','summary.json'])
  const manifest=JSON.parse(files['manifest.json'])
  assert.deepEqual(manifest.files,Object.keys(files))
  assert.equal(manifest.kind,'ir-comparison')
  assert.equal(manifest.version,'0.63.0')
  const hashLines=files.SHA256SUMS.trimEnd().split('\n')
  assert.deepEqual(hashLines,manifest.files.slice(0,-1).map(k=>digest(files[k])+'  '+k))
  const text=Object.values(files).join('')
  assert.doesNotMatch(text,/PRIVATE|349183|<script|href=|\bNaN\b|Infinity|[Oo]nload=/)
  return files
}

test('whole-curve ZIP, full original digits, immutable order, anonymous source and unmatched mark',async()=>{
  const c=await parse('y,x\n+.1500,1601.00\n-0.012300,1.599000e3\n1.0,1500.00',{header:true,x_column:2})
  const s=makeG(), marks=[{line:3,index:6},{line:2,index:null},{line:4,index:3}]
  const output=report(c,s,marks)
  marks[0].index=1
  marks.reverse()
  const files=await unpack(await output)
  const d=JSON.parse(files['summary.json'])
  assert.equal(d.source_sha256,s.source_sha256)
  assert.equal(d.curve_sha256,c.sha256)
  assert.equal(d.curve.y_unit,'A')
  assert.equal(d.curve.x_column,2)
  assert.equal(d.source.example,false)
  assert.deepEqual(d.marks.map(m=>[m.line,m.index,m.delta_cm1]),[[3,6,-2],[2,null,null],[4,3,0]])
  assert.match(files['curve.csv'],/3,1\.599000e3,-0\.012300,A,-0\.0123/)
  assert.match(files['marks.csv'],/2,2,1601\.00,\+\.1500,A,0\.15,{9}\r/)
  assert.match(files['sticks.csv'],/6,6,1601,5,,,,,,94,1,/)
  assert.match(files['comparison.svg'],/km\/mol/)
  assert.match(files['README.txt'],/IUPAC/)
  assert.match(files['README.txt'],/MolWeave contributors/)
  assert.match(files['comparison.svg'],/https:\/\/github\.com\/JuuWaii\/molweave/)
  await assert.rejects(report(c,s,[{line:2,index:7}]))
})

test('independent group provenance, no automatic normalization or pairing, synthetic status',async()=>{
  const c=await sample()
  for (const side of [0,1]) {
    const s=makeSource('xtb',xtb(),side)
    const files=await unpack(await report(c,s,[{line:1203,index:3}]))
    const d=JSON.parse(files['summary.json'])
    assert.equal(d.source.side,side)
    assert.equal(d.source.step_angstrom,side?.01:.005)
    assert.equal(d.source.source_version,'0.61.0')
    assert.equal(d.synthetic_curve,true)
    assert.equal(d.marks[0].delta_cm1,side?45:48)
    assert.match(files['sticks.csv'],/2 3,60[25]\.5,,100,4,/)
    assert.match(files['comparison.svg'],/合成教学曲线/)
    assert.match(files['README.txt'],/组号与原振型号分列/)
  }
  const a=makeSource('xtb',xtb(true),0)
  const files=await unpack(await report(c,a,[]))
  assert.equal(files['marks.csv'].trim().split('\n').length,1)
  assert.match(files['comparison.svg'],/没有可画/)
  const example=await unpack(await report(c,makeSource('g09',{...view(),example:true}),[]))
  assert.ok(JSON.parse(example['summary.json']).synthetic_modes)
})

test('flat signals, absent positive modes and narrow spans remain finite',async()=>{
  const v=view()
  v.modes.forEach((m,i)=>{m.frequency_cm1=i-6;m.ir_km_mol=0})
  for(const text of ['1000,0\n1000.0000000001,0','1e-299,0\n1e-300,0','1,-100\n2,0']) {
    const c=await parse(text),s=makeSource('g09',v)
    const files=await unpack(await report(c,s,[{line:1,index:null}]))
    assert.match(files['comparison.svg'],/没有可画/)
    assert.deepEqual(compare(c,s,[]).eligible,[])
  }
})

test('maximum number of samples, irregular density, 32 explicit marks, oversized and invalid last row',async()=>{
  const text=Array.from({length:50000},(_,i)=>`${i+1},${i%2===0?'-.0010':'0.99765'}`).join('\n')
  const c=await parse(text),s=makeG()
  const marks=Array.from({length:32},(_,i)=>({line:1+i*1600,index:i%2?3:null}))
  const files=await unpack(await report(c,s,marks))
  assert.equal(files['curve.csv'].trimEnd().split('\n').length,50001)
  assert.equal(files['marks.csv'].trimEnd().split('\n').length,33)
  assert.equal(files['comparison.svg'].match(/id="curve" [^>]+/)[0].split(' L').length,50000)
  assert.throws(()=>compare(c,s,[...marks,{line:50000,index:3}]),/32/)
  await assert.rejects(parse(text+'\n50001,0'),/50,000/)
  await assert.rejects(parse(text.slice(0,-2)+'xx'),/第 50000 行/)
  await assert.rejects(parse('A,X\n'+text+'\n50001,0',{header:true,x_column:2}),/50,000/)
})
