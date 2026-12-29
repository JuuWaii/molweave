// All snippets below were written for this test. No real article text or network.
import test from 'node:test'
import assert from 'node:assert/strict'
import {analyze, note} from '../../molweave/literature/method_clues.mjs'

function context(settings={}) {
  const goals={method:['PBE0'],basis:['def2-SVP'],step:['单点能'],...settings}
  return {
    version:'0.60.0', plan_id:'example', reference_id:'fictional-reference', updated_at:'local-date',
    citation:{doi:'10.5555/synthetic',year:'2026'}, binding:'1'.repeat(64), limitations:[],
    targets:Object.entries(goals).flatMap(([kind,names])=>names.map(label=>({kind,label})))
  }
}
const ctx=context()
const parts=(s,c=ctx)=>analyze(s,c).segments
const hits=(s,c)=>parts(s,c).flatMap(p=>p.hits)
const labels=(s,c)=>hits(s,c).map(h=>h.label)

test('different steps in a single sentence do not share a level of theory',()=>{
  for(const s of [
    '结构优化采用 B3LYP/6-31G(d,p)，单点能采用 PBE1PBE/def2-SVP。',
    '采用B3LYP/6-31G(d,p)优化，而用PBE0/def2-SVP求单点能。',
    'Structures were optimized with B3LYP/6-31G(d,p) and single-point energies were calculated using PBE0/def2-SVP.'
  ]) {
    const a=parts(s)
    assert.deepEqual(a.map(p=>p.step),['结构优化','单点能'])
    assert.ok(a[0].hits.every(h=>h.relation==='different'))
    assert.ok(a[1].hits.every(h=>h.relation==='same'))
    assert.equal(a[0].hits.find(h=>h.kind==='basis').label,'6-31G(d,p)')
    assert.equal(a[1].hits.find(h=>h.kind==='method').label,'PBE0')
  }
  const [one,two]=parts('PBE0用于优化。单点能用def2-SVP。')
  assert.ok(one.reasons.some(r=>r.includes('基组')))
  assert.ok(two.reasons.some(r=>r.includes('具体方法')))
  assert.equal(one.hits.some(h=>h.kind==='basis'),false)
  assert.equal(two.hits.some(h=>h.kind==='method'),false)
})

test('locations in unchanged UTF-16 text include offsets before gaps and non-BMP characters',()=>{
  const s=' \n说明。\r\n  🧪 单点能采用ＰＢＥ₀／Ｄｅｆ２–ＳＶＰ！\n频率分析用ωB97X‑D/６－３１＋＋Ｇ（ｄ，ｐ）。'
  const segments=parts(s)
  assert.deepEqual(segments.map(p=>p.index),[2,3])
  assert.deepEqual(segments.flatMap(p=>p.hits.map(h=>s.slice(h.start,h.end))),
    ['单点能','ＰＢＥ₀','Ｄｅｆ２–ＳＶＰ','频率分析','ωB97X‑D','６－３１＋＋Ｇ（ｄ，ｐ）'])
  let previous=0
  for(const p of segments) {
    assert.ok(p.start>=previous)
    previous=p.start
    for(const h of p.hits) {
      assert.ok(h.start>=previous && h.end>h.start && h.end<=p.end)
      previous=h.end
    }
    previous=p.end
  }
})

test('Gaussian keywords, families, spin variants and dispersion are explicit',()=>{
  for(const [raw,result] of [
    ['PBE1PBE','PBE0'],['pbe-0','PBE0'],['PBEPBE','PBE'],['HF','HF'],['Hartree–Fock','HF'],
    ['ωB97X-D','ωB97X-D'],['WB97XD','ωB97X-D'],['ωB97X-D3','ωB97X-D3'],['ωB97X','ωB97X'],
    ['TD-wB97XD','TD-ωB97X-D'],['CAM-B3LYP','CAM-B3LYP'],['rhf','RHF'],['UHF','UHF'],
    ['M06–2X','M06-2X'],['HSE06','HSE06'],['MP2','MP2'],['CCSD(T)','CCSD(T)']
  ]) assert.deepEqual(labels(raw),[result])
  assert.deepEqual(labels('G09 B3LYP-D3(BJ); EmpiricalDispersion=GD3; DFT-D3(0).'),
    ['Gaussian 09','B3LYP','D3(BJ)','D3','D3(0)'])
  assert.ok(parts('PBE0-D3/def2-SVP 单点能。')[0].reasons.some(x=>x.includes('色散')))
  assert.equal(hits('PBE')[0].relation,'different')
  assert.equal(hits('PBE1PBE')[0].relation,'same')
  for(const raw of ['DFT','TD-DFT','xTB','HF molecule','HF（氟化氢）','HF','高频 HF 信号','BSSE']) {
    assert.equal(hits(raw)[0].relation,'context',raw)
  }
  assert.equal(hits('We calculated the spectrum of HF.')[0].relation,'context')
  assert.equal(hits('UHF/STO-3G',context({method:['HF']}))[0].relation,'context')
  assert.deepEqual(labels('XPBE0 PBE00 CAM-B3LYPX PBEsol B3LYP5 UHFX HF_1 GFN0-xTB ωB97X-D3extra'),[])
})

test('a decimal suffix changes a method token, a final period does not',()=>{
  for (const suffix of ['.5','.5-test123XYZ','．5']) {
    assert.deepEqual(labels('MP2'+suffix),[])
  }
  assert.deepEqual(labels('MP2. 6-31G(d).'),['MP2','6-31G(d)'])
  assert.deepEqual(labels('MP2.5, followed by MP2.'),['MP2'])
  assert.equal(hits('MP2.5, followed by MP2.')[0].start,'MP2.5, followed by '.length)
})

test('Pople diffuse and polarization functions, Dunning and Karlsruhe suffixes stay distinct',()=>{
  const c=context({basis:['6-31++G(d,p)']})
  for(const [raw,expected] of [
    ['6-31G','6-31G'],['6 – 31 + G(d)','6-31+G(d)'],['6-31G*','6-31G(d)'],
    ['6-31++G∗∗','6-31++G(d,p)'],['6-31++g( d, p )','6-31++G(d,p)'],
    ['6-311++G(3df,2p)','6-311++G(3df,2p)'],['6-311+G**','6-311+G(d,p)'],
    ['def2-SV(P)','def2-SV(P)'],['DeF2svPd','def2-SVPD'],['def2 TZVPPD','def2-TZVPPD'],
    ['aug-cc-pVTZ','aug-cc-pVTZ'],['cc-pVDZ','cc-pVDZ'],['sto-3g','STO-3G']
  ]) {
    const [hit]=hits(raw,c)
    assert.equal(hit.label,expected)
    assert.equal(hit.relation,expected==='6-31++G(d,p)'?'same':'different')
  }
  for(const bad of ['6-31','6-31+++G','6-31G(d,p,f)','6-31G(d)+','6-31++G***','6-31G (d',
    '6-31G(d,p)foo','16-31G','def2-SVP/J','def2-SVP-aux','def2-SVPDX','def2-TZVPPD-PP',
    'jun-cc-pVTZ','cc-pVDZ-PP','def2-SVP+']) assert.deepEqual(labels(bad),[],bad)
})

test('a separate software parenthesis or solvent model leaves the complete basis intact',()=>{
  const software='6-31G(d) (Gaussian 16)'
  const model='B3LYP/6-31++G(d,p) + SMD'
  assert.deepEqual(labels(software),['6-31G(d)','Gaussian 16'])
  assert.deepEqual(labels(model),['B3LYP','6-31++G(d,p)','SMD'])
  for (const s of [software, model, '6-31G(d) （Gaussian 16）','6-31++G(d,p) + SMD(水)']) {
    const h=hits(s).find(x=>x.kind==='basis')
    assert.equal(s.slice(h.start,h.end),h.label)
  }
  for(const s of ['6-31G(d) (Gaussian 16','6-31G(d) (unknown)','6-31G(d',
    '6-31G(d) (p)','6-31++G(d,p)+ SMD','6-31++G(d,p) +SMD','6-31G(d) + extra',
    '6-31G(d) + SMDplus','6-31G(d) ++ SMD','6-31G(d) *','def2-SVP /J','def2-SVP/C']) {
    assert.ok(!hits(s).some(h=>h.kind==='basis'),s)
  }
})

test('negation, plans, quotation, alternatives and stacked levels only yield clues',()=>{
  for(const text of [
    '不使用 PBE0 优化。','本工作未使用 PBE0。','拟使用 PBE0。','另一个选择是PBE0或HF。',
    '已有文献指出，PBE0 单点更低。','张等采用PBE0。','“PBE0”','PBE0 [14]','PBE0?',
    'We did not use PBE0.','PBE0 wasn’t used.','We plan to test PBE0.',
    'Example et al. used PBE0.','Ref. 1 used PBE0.', 'PBE0 vs. PBE',
    'Compared with PBE, PBE0 gave another value.','PBE0/def2-SVP//B3LYP/6-31G**',
    'B3LYP and PBE0 for optimization and single points, respectively.',
    'PBE0和PBE分别计算单点能。','HF/def2-SVP 与 PBE0/6-31G*','PBE0优化与频率分析',
    'Citations (2024) used PBE0.','<img> PBE0'
  ]) {
    const a=parts(text)
    assert.ok(a.length && a.every(p=>p.caution&&p.hits.every(h=>h.relation==='context')),text)
  }
  assert.equal(hits('未用 PBE。采用PBE0。').at(-1).relation,'same')
})

test('periodic settings distinguish two grids, units, pseudopotential and basis variants',()=>{
  const c=context({method:['PBE'],software:['CP2K'],basis:['DZVP-MOLOPT-SR-GTH'],
    parameter:['GTH-PBE','CUTOFF 500 Ry','REL_CUTOFF 60 Ry']})
  const s='CP2K 采用 PBE，DZVP-MOLOPT-SR-GTH 与 GTH-PBE-q4。CUTOFF [Ry] 500.0，REL_CUTOFF = 80 Ry.'
  assert.deepEqual(hits(s,c).map(h=>[h.label,h.relation]),[
    ['CP2K','same'],['PBE','same'],['DZVP-MOLOPT-SR-GTH','same'],['GTH-PBE-q4','context'],
    ['CUTOFF 500 Ry','same'],['REL_CUTOFF 80 Ry','different']])
  assert.deepEqual(labels('DZVP-MOLOPT-GTH; DZVP-MOLOPT-SR-GTH-q4; GTH-PBE.'),
    ['DZVP-MOLOPT-GTH','DZVP-MOLOPT-SR-GTH-q4','GTH-PBE'])
  assert.equal(hits('CUTOFF 500',c)[0].relation,'context')
  assert.equal(hits('REL_CUTOFF 60 [Ry]',c)[0].relation,'same')
  assert.equal(hits('CUTOFF 500 eV',c)[0].relation,'context')
  assert.equal(hits('CUTOFF 5000 Ry',c)[0].relation,'different')
  assert.deepEqual(labels('平面波截断能设为 500 Ry，相对截断取 60 Ry。'),['CUTOFF 500 Ry','REL_CUTOFF 60 Ry'])
  for (const s of ['VASP 的平面波截断为 500 Ry。','CUTOFF 0 Ry。','CUTOFF 500 Ry 与 CUTOFF 600 Ry。']) {
    assert.ok(hits(s,c).length>0 && hits(s,c).every(h=>h.relation==='context'))
  }
  assert.deepEqual(labels('CUTOFF 123456789. CUTOFF 5e22. REL_CUTOFF 60.1234567'),[])
})

test('implicit models do not identify the solvent or the electronic method by themselves',()=>{
  const c=context({method:['GFN2-xTB'],basis:[],medium:['ALPB','气相']})
  assert.deepEqual(labels('GFN₂‑xTB + ALPB (acetonitrile)，单点能；气相。'),
    ['GFN2-xTB','ALPB','乙腈','单点能','气相'])
  assert.deepEqual(hits('GFN1-xTB ALPB(水)',c).map(h=>h.relation),['different','same','context'])
  assert.deepEqual(labels('IEF-PCM, CPCM, SMD, GBSA, PCM'),['IEFPCM','CPCM','SMD','GBSA','PCM'])
  assert.deepEqual(labels('水二聚体与乙腈分子'),[])
})

test('result and note contain no quoted text, private metadata, IDs or authority',()=>{
  const marker='PRIVATE-EXCERPT-CANARY'
  const sentence=marker+' 🧪 单点能用 PBE1PBE/def2-SVP.'
  const c={...ctx, title:marker,query:marker}
  const a=analyze(sentence,c)
  assert.throws(()=>{a.segments[0].hits[0].label=marker})
  const json=note(a,JSON.parse(JSON.stringify(c)))
  for(const text of [json,JSON.stringify(a)]) {
    for(const secret of [marker,'PBE1PBE',c.binding,c.plan_id,c.reference_id,c.updated_at,'🧪']) {
      assert.equal(text.includes(secret),false)
    }
  }
  const obj=JSON.parse(json)
  assert.equal(obj.schema,'molweave.method-clues.v1')
  assert.deepEqual(obj.reference,ctx.citation)
  assert.equal(obj.segments[0].hits[1].start,sentence.indexOf('PBE1PBE'))
  for(const change of [{binding:'0'.repeat(64)},{plan_id:'changed'},{citation:{doi:'',year:''}},{targets:[]}]) {
    assert.throws(()=>note(a,{...c,...change}))
  }
  assert.throws(()=>note(JSON.parse(JSON.stringify(a)),c))
  assert.throws(()=>note(analyze(marker,c),c))
})

test('limits, non-printing characters and many fragments fail explicitly, never partially',()=>{
  assert.equal(analyze('测'.repeat(6000),ctx).count,0)
  for(const bad of ['', '   ','abc\0','HF\u2060', '甲\udf42','x'.repeat(6001),'HF。'.repeat(65),'PBE0 '.repeat(161)]) {
    assert.throws(()=>analyze(bad,ctx))
  }
  assert.equal(analyze('HF。'.repeat(64),ctx).segments.length,64)
  assert.equal(analyze('PBE0 '.repeat(160),ctx).count,160)
  assert.throws(()=>analyze('PBE0',{}))
})
