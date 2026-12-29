// MolWeave 机理谱 · © 2026 MolWeave contributors. See LICENSE and NOTICE.
// Adapted from MapLab field.js for the fixed local /view envelope only.
// The original CUBE is verified by the service. No archives or scripts here.
export const invalidField='场值、坐标或摘要与本次预览不符。请重选来源并重新预览。'
const check=ok=>{if(!ok)throw Error(invalidField)}
const decode=bytes=>new TextDecoder('ascii').decode(bytes)
const types=Object.freeze({
 difference:["差分电子密度","e/bohr³","density difference (e/bohr^3)",.001],
 orbital:["轨道振幅","bohr^(-3/2)","orbital amplitude (bohr^-3/2)",.04],
 density:["总电子密度","e/bohr³","electron density (e/bohr^3)",.004]
});
const symbols="X H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og".split(' ');
const axis=[0,1,2],bohr=.529177210544,fr=Math.fround;
const eq=(a,b)=>Array.isArray(a)&&a.length===b.length&&b.every((v,i)=>v===a[i]);
const num=x=>{check(x.length>0&&x.length<=128&&/^[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[EeDd][+-]?[0-9]+)?$/.test(x));const r=Number(x.replace(/[Dd]/,'e'));check(Number.isFinite(r));return r};
const rows=line=>line.trim().split(/\s+/);
const near=(a,b)=>Number.isFinite(a)&&Math.abs(a-b)<=3e-12*Math.max(1,Math.abs(b));
export const offset=(shape,pos)=>pos[0]+shape[0]*(pos[1]+shape[1]*pos[2]);
export const physical=(d,pos)=>axis.map(i=>d.origin[i]+pos[i]*d.step[i]);
const distance=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1],a[2]-b[2]);
function map(mrc,q,description){
  const v=new DataView(mrc.buffer,mrc.byteOffset,mrc.byteLength);
  const i=k=>v.getInt32(k,true),f=k=>v.getFloat32(k,true),three=(a,k)=>axis.map(j=>a(k+j*4));
  const shape=three(i,0),n=shape.reduce((a,b)=>a*b);
  check(shape.every(x=>x>=2&&x<=512)&&n===q.points&&n<=2e6&&mrc.length===1024+4*n&&eq(q.shape,shape));
  const a=q.mrc;
  check(a.format==="MRC2014"&&a.version===20141&&a.mode===2&&a.ispg===1&&a.byte_order==="little"&&a.fast_axis==="X"&&eq(a.mapcrs,[1,2,3])&&eq(a.starts,[0,0,0])&&eq(a.sampling,shape));
  check(i(12)===2&&eq(three(i,16),[0,0,0])&&eq(three(i,28),shape)&&eq(three(f,52),[90,90,90])&&eq(three(i,64),[1,2,3]));
  check(i(88)===1&&i(92)===0&&i(108)===20141&&i(220)===1);
  check(decode(mrc.subarray(208,216))==='MAP DD\0\0'&&decode(mrc.subarray(224,304))===("MolWeave | "+description+" | XYZ samples in angstrom").padEnd(80," "));
  for(const [l,r] of [[96,108],[112,196],[304,1024]])check(mrc.subarray(l,r).every(b=>b===0));
  const origin=three(f,196),cell=three(f,40),step=cell.map((x,j)=>x/shape[j]);
  check(eq(q.stored_origin_angstrom,origin)&&eq(q.stored_cell_angstrom,cell)&&eq(q.recovered_step_angstrom,step));
  check(q.position_limit_angstrom===2e-6&&q.step_fraction_limit===1e-4&&q.bohr_in_angstrom===bohr&&q.index_base===1&&q.cube_fast_axis==="Z");
  check([q.origin_bohr,q.step_bohr].every(t=>Array.isArray(t)&&t.length===3&&t.every(Number.isFinite)))
  let deviation=0;
  for(const j of axis){
     const N=shape[j],o=q.origin_bohr[j]*bohr,s=q.step_bohr[j]*bohr;
     check(Number.isFinite(o)&&Number.isFinite(s)&&s>0&&fr(o)===origin[j]&&fr(s*N)===cell[j]);
     check(o===q.origin_angstrom[j]&&s===q.step_angstrom[j]&&s*N===q.cell_angstrom[j]&&near(q.last_angstrom[j],o+s*(N-1)));
     let prev=-Infinity;
     for(let t=0;t<N;t++){
        const y=origin[j]+t*step[j],err=Math.abs(y-(o+t*s));
        check(fr(y)>prev&&err<=Math.min(2e-6,1e-4*s));
        deviation=Math.max(deviation,err);prev=fr(y)
     }
  }
  check(near(q.max_position_error_angstrom,deviation));
  const values=new Float32Array(n);let lo=Infinity,hi=-Infinity,sum=0,abs=0;
  for(let j=0;j<n;j++){
     const val=f(1024+4*j);check(Number.isFinite(val));values[j]=val;
     if(val<lo)lo=val;if(val>hi)hi=val;
     sum+=val;abs+=Math.abs(val)
  }
  const mean=sum/n
  check(f(76)===lo&&f(80)===hi&&Math.abs(f(84)-mean)<=Math.max(1e-44,abs/n*2e-7));
  // Two passes match the writer, including nearly constant series where
  // a running mean can lose the last few bits of a lone tail deviation.
  let m2=0
  for(let j=0;j<n;j++)m2+=(values[j]-mean)**2
  const sigma=Math.sqrt(m2/n);
  check(Math.abs(f(216)-sigma)<=Math.max(1e-44,sigma*3e-6));
  return {values,shape,n,origin,cell,step,deviation,range:[lo,hi]}
}

const sha=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
  x=>x.toString(16).padStart(2,'0')).join('')

async function fieldBytes(encoded,n,signal) {
  check(Number.isSafeInteger(n)&&n>=8&&n<=2000000)
  const size=1024+n*4
  check(typeof encoded==='string'&&encoded.length===4*Math.ceil(size/3))
  const bytes=new Uint8Array(size)
  // Avoid a second, full binary string. Yield between blocks for large inputs.
  for(let i=0,at=0;i<encoded.length;i+=65536) {
    if(i&&i%1048576===0) await new Promise(resolve=>setTimeout(resolve,0))
    check(!signal?.aborted)
    const chunk=encoded.slice(i,i+65536),raw=atob(chunk)
    check(btoa(raw)===chunk)
    for(let j=0;j<raw.length;j++) bytes[at++]=raw.charCodeAt(j)
    check(at===Math.min(size,(i+65536)*3/4))
    if(i+65536>=encoded.length) check(at===size)
  }
  return bytes
}

function atomsFromXYZ(xyz,q) {
  check(Number.isSafeInteger(q.atom_count)&&q.atom_count>=1&&q.atom_count<=20000)
  const lines=xyz.split('\n')
  check(lines.length===q.atom_count+3&&lines.at(-1)===''&&lines[0]===String(q.atom_count)&&
    lines[1]==='MolWeave | CUBE atom order | angstrom | no bonds')
  const distinct=new Set()
  const atoms=lines.slice(2,-1).map(line=>{
    const [symbol,...values]=rows(line)
    check(symbols.indexOf(symbol)>0&&values.length===3)
    const pos=values.map(num)
    check(pos.every(x=>Math.abs(x)<=1e5&&Math.abs(fr(x)-x)<=2e-6))
    const mark=pos.map(fr).join(',')
    check(!distinct.has(mark))
    distinct.add(mark)
    return {symbol,pos}
  })
  check(q.has_lithium===atoms.some(x=>x.symbol==='Li'))
  return atoms
}

// Bind both payloads to the separately authorized, validated preview.
export async function readField(data,v,signal) {
  try {
    const {grid:q,xyz}=data
    check(data.preview_id===v.preview_id&&data.source_sha256===v.source_sha256)
    for(const key of ['source','version','quantity','label','unit','atom_count','has_lithium','points',
      'source_bytes','source_sha256','mrc_sha256','max_position_error_angstrom','max_value_error'])
      check(v[key]===q[key])
    for(const key of ['shape','origin_angstrom','step_angstrom','cell_angstrom','last_angstrom','levels'])
      check(eq(q[key],v[key]))
    check(q.numeric_sha256['field.mrc']===v.mrc_sha256&&q.numeric_sha256['structure.xyz']===v.xyz_sha256)
    check(typeof xyz==='string'&&xyz.length<=4000000&&/^[\x20-\x7E\n]+$/.test(xyz))
    check(Object.hasOwn(types,q.quantity)&&['example','file','pyscf','imported'].includes(q.source))
    const [name,unit,description,level]=types[q.quantity]
    check(q.label===name&&q.unit===unit)
    const mrc=await fieldBytes(data.mrc_base64,q.points,signal)
    const [a,b]=await Promise.all([sha(mrc),sha(new TextEncoder().encode(xyz))])
    check(!signal?.aborted&&a===v.mrc_sha256&&b===v.xyz_sha256)
    const d=map(mrc,q,description)
    const [lo,hi]=d.range
    check(q.quantity!=='density'||lo>=0)
    check(eq(q.levels,(q.quantity==='density'?[level]:[level,-level]).filter(x=>lo<fr(x)&&fr(x)<hi)))
    function extreme(key,target) {
      const p=q[key],preview=v[key]
      check(eq(p.index,preview.index)&&eq(p.position_angstrom,preview.position_angstrom)&&
        p.value===preview.value&&p.stored===preview.stored&&p.stored===target)
      const pos=p.index.map(x=>x-1)
      check(d.values[offset(d.shape,pos)]===p.stored)
      return pos
    }
    return {...d,atoms:atomsFromXYZ(xyz,q),name,unit,quantity:q.quantity,level,levels:q.levels,
      source:q.source,version:q.version,hash:a,sourceSHA:q.source_sha256,
      min:extreme('minimum',lo),max:extreme('maximum',hi)}
  } catch {
    throw Error(invalidField)
  }
}

export function nearest(d,pos) {
  const point=physical(d,pos)
  let best=Infinity,index=-1
  for(const [i,a] of d.atoms.entries()) {
    const r=distance(a.pos,point)
    if(r<best) {best=r;index=i}
  }
  return {index,distance:best,symbol:d.atoms[index].symbol}
}

export function atomPoint(d,i) {
  return d.atoms[i].pos.map((c,k)=>Math.max(0,Math.min(d.shape[k]-1,
    Math.round((c-d.origin[k])/d.step[k]))))
}

export function initialView(d) {
  const [lo,hi]=d.range
  // If no preset cuts the field, suggest a visible magnitude. This changes
  // only the drawing in the browser, never the MRC values or PyMOL commands.
  const fallback=!d.levels.length&&lo!==hi
  const level=fallback?(lo*hi>=0?Math.abs((lo+hi)/2):Math.max(-lo,hi)/2):d.level
  return {pos:d.shape.map(x=>Math.floor((x-1)/2)),axis:2,level,fallback,
    angle:-26,tilt:-21,zoom:.94,alpha:.65,posOn:hi>0,neg:lo<0,atoms:true,probe:true,full:false}
}
