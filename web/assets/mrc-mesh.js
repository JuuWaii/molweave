// MolWeave 机理谱 · © 2026 MolWeave contributors. See LICENSE and NOTICE.
// Adapted from the project's MapLab iso.js. Worker-safe software rasterizer,
// no inferred bonds. World positions in Å and thresholds on Float32 samples.
const check=ok=>{if(!ok)throw new Error('等值面参数或交点无效。')}
const ring=[1,3,2,6,4,5,1];
const shapes=Array.from({length:16},(_,mask)=>{
   const pos=[],neg=[];for(let j=0;j<4;j++)((mask>>j)&1?pos:neg).push(j);
   if(pos.length===0||neg.length===0)return [];
   if(neg.length===1)return pos.map(i=>[neg[0],i]);
   if(pos.length===1)return neg.map(i=>[pos[0],i]);
   return [[pos[0],neg[0]],[pos[0],neg[1]],[pos[1],neg[1]],[pos[1],neg[0]]]
});
const norm=(x,y,z)=>Math.sqrt(x*x+y*y+z*z)||1;
export function surface(d,threshold){
  const iso=Math.fround(threshold);
  const {shape:[nx,ny,nz],origin,step,values,range}=d;
  check(Number.isFinite(iso));
  if(!(iso>range[0]&&iso<range[1]))return null;
  const plane=nx*ny;
  const jump=[0,1,nx,nx+1,plane,plane+1,plane+nx,plane+nx+1];
  const stride=[1,nx,plane],sizes=[nx,ny,nz],cell=new Float64Array(8);
  const points=[],faces=[],seen=new Map(),normal=new Float64Array(3),dir=new Float64Array(3);
  const min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
  let edge=false,active=0;
  const limit="当前等值面过于复杂。保留全部截面和格点读数，可以调高阈值后再试。";
  function vertex(base,a,b,px,py,pz){
    let p=base+jump[a],q=base+jump[b];
    if(values[p]===iso)q=p;
    if(values[q]===iso)p=q;
    const code=Math.min(p,q)*(plane+nx+2)+Math.abs(p-q);
    const saved=seen.get(code);
    if(saved!==undefined)return saved;
    const k=points.length/6;
    if(k>=185000)throw new RangeError(limit);
    const fraction=(iso-cell[a])/(cell[b]-cell[a]);
    check(fraction>=0&&fraction<=1);
    for(let j=0;j<3;j++){
      const n=sizes[j]-1,h=stride[j],baseCoord=j===0?px:j===1?py:pz;
      const s=baseCoord+((a>>j)&1),t=baseCoord+((b>>j)&1);
      const coord=s+fraction*(t-s);
      if(coord===0||coord===n)edge=true;
      const world=origin[j]+step[j]*coord;
      points.push(world);min[j]=Math.min(min[j],world);max[j]=Math.max(max[j],world);
      const lo=base+jump[a],hi=base+jump[b];
      const u=(values[s<n?lo+h:lo]-values[s>0?lo-h:lo])/((s&&s<n?2:1)*step[j]);
      const v=(values[t<n?hi+h:hi]-values[t>0?hi-h:hi])/((t&&t<n?2:1)*step[j]);
      dir[j]=u+fraction*(v-u)
    }
    const mag=norm(dir[0],dir[1],dir[2]);for(let j=0;j<3;j++)normal[j]=dir[j]/mag;
    points.push(normal[0],normal[1],normal[2]);
    seen.set(code,k);return k
  }
  function triangle(a,b,c){
    if(a!==b&&a!==c&&b!==c){
      if(faces.length>=3*300000)throw new RangeError(limit);
      faces.push(a,b,c)
    }
  }
  // All 6 tetrahedra share the 0–7 diagonal. Their face diagonals match between cells.
  const tet=[0,0,0,7],out=[0,0,0,0];
  for(let z=0;z<nz-1;z++)for(let y=0;y<ny-1;y++){
    let base=(z*ny+y)*nx;
    for(let x=0;x<nx-1;x++,base++){
      let flags=0;
      for(let j=0;j<8;j++){const v=values[base+jump[j]];cell[j]=v;if(v>=iso)flags|=1<<j}
      if(flags===0||flags===255)continue;
      active++;
      for(let k=0;k<6;k++){
         tet[1]=ring[k];tet[2]=ring[k+1];
         const m=(flags&1)|(((flags>>tet[1])&1)<<1)|(((flags>>tet[2])&1)<<2)|((flags&128)>>4);
         const shape=shapes[m];if(!shape.length)continue;
         for(let j=0;j<shape.length;j++)out[j]=vertex(base,tet[shape[j][0]],tet[shape[j][1]],x,y,z);
         triangle(out[0],out[1],out[2]);
         if(shape.length===4)triangle(out[0],out[2],out[3])
      }
    }
  }
  if(!faces.length)return null;
  return {iso,active,edge,min,max,points:new Float64Array(points),faces:new Uint32Array(faces),count:faces.length/3,vertices:points.length/6}
}
export function rotation(angle,tilt){
  const a=angle*Math.PI/180,b=tilt*Math.PI/180,c=Math.cos(a),s=Math.sin(a),u=Math.cos(b),v=Math.sin(b);
  return [c,0,s,v*s,u,-v*c,-u*s,v,u*c]
}
export const pose=(d,angle,tilt,zoom,w,h)=>{
  const span=d.step.map((k,j)=>k*(d.shape[j]-1));
  const center=d.origin.map((p,j)=>p+span[j]/2);
  const r=rotation(angle,tilt);
  const extent=Math.max(...span),scale=zoom*Math.min(w/(1.08*extent),h/(.92*extent));
  function project(pos){
    const x=pos[0]-center[0],y=pos[1]-center[1],z=pos[2]-center[2];
    return [w/2+scale*(r[0]*x+r[2]*z),h/2-scale*(r[3]*x+r[4]*y+r[5]*z),scale*(r[6]*x+r[7]*y+r[8]*z)]
  }
  return {center,scale,r,extent,project}
};
// One depth buffer for the atoms and one per sign. Only the closest skin of each sign is composited.
export function raster(w,h,d,surfaces,view){
   // Bound screen-space iterations too: many nearly edge-on shells, extreme
   // aspect ratios or projected atom overlaps can defeat a triangle cap alone.
   check(Number.isInteger(w)&&Number.isInteger(h)&&w>0&&h>0&&w*h<=1200000);
   let budget=24000000;
   function charge(n){
     budget-=n;
     if(budget<0)throw new RangeError('对当前视角绘制的面积过大。请缩小图像、隐藏原子或调高阈值。')
   }
   const {r,center,scale,extent,project}=pose(d,view.angle,view.tilt,view.zoom,w,h);
   const len=w*h,rgba=new Uint8ClampedArray(4*len);
   const layer=()=>({depth:new Float32Array(len).fill(-Infinity),ink:new Uint8ClampedArray(3*len)});
   const solid=layer();
   let clipped=false;
   function sphere(cx,cy,cz,radius,rgb){
     const r2=radius*radius;
     const y0=Math.max(0,Math.ceil(cy-radius)),y1=Math.min(h-1,Math.floor(cy+radius));
     for(let y=y0;y<=y1;y++){
       const dy=y-cy,row=r2-dy*dy,dx0=Math.sqrt(Math.max(0,row));
       const x0=Math.max(0,Math.ceil(cx-dx0)),x1=Math.min(w-1,Math.floor(cx+dx0));
       charge(Math.max(0,x1-x0+1));
       let i=y*w+x0;
       for(let x=x0;x<=x1;x++,i++){
          const dx=x-cx,dz=Math.sqrt(Math.max(0,row-dx*dx)),depth=cz+dz;
          if(depth<=solid.depth[i])continue;
          solid.depth[i]=depth;
          const sun=Math.max(0,(-.34*dx-.55*dy+.763*dz)/radius);
          const lighting=.48+.55*sun,shine=96*Math.pow(Math.max(0,(-.18*dx-.29*dy+.94*dz)/radius),30);
          for(let j=0;j<3;j++)solid.ink[i*3+j]=rgb[j]*lighting+shine
       }
     }
   }
   const palette={Li:[154,80,203],O:[224,64,43],H:[227,233,241],C:[51,74,98],F:[56,175,155],N:[51,111,216],S:[222,168,62],Cl:[53,157,109]};
   if(view.atoms){
     const projected=d.atoms.map(x=>project(x.pos));
     const size=Math.min(.98,extent/7.3)*scale;
     for(let i=0;i<projected.length;i++){
       const p=projected[i],k=d.atoms[i].symbol;
       const radius=Math.min(95,Math.max(1.3,size*(k==="Li" ? .375 : k==="H" ? .145 : k==="O" ? .27 : .244)));
       if(p[0]-radius<0||p[1]-radius<0||p[0]+radius>=w||p[1]+radius>=h)clipped=true;
       sphere(...p,radius,palette[k]||[47,150,147])
     }
   }
   function paint(obj,base){
     if(!obj)return null;
     const {points,faces}=obj,{depth,ink}=layer(),pos=new Float32Array(obj.vertices*4);
     for(let i=0,k=0;i<points.length;i+=6,k+=4){
       const x=points[i]-center[0],y=points[i+1]-center[1],z=points[i+2]-center[2];
       pos[k]=w/2+scale*(r[0]*x+r[2]*z);pos[k+1]=h/2-scale*(r[3]*x+r[4]*y+r[5]*z);
       pos[k+2]=scale*(r[6]*x+r[7]*y+r[8]*z);
       if(pos[k]<0||pos[k+1]<0||pos[k]>=w||pos[k+1]>=h)clipped=true;
       const a=points[i+3],b=points[i+4],c=points[i+5];
       const dz=r[6]*a+r[7]*b+r[8]*c;
       const light=-.35*(r[0]*a+r[2]*c)+.45*(r[3]*a+r[4]*b+r[5]*c)+.82*dz;
       pos[k+3]=.53+.50*Math.max(0,dz>=0?light:-light)+.066*Math.abs(dz);
     }
     for(let k=0;k<faces.length;k+=3){
       const i=4*faces[k],j=4*faces[k+1],l=4*faces[k+2];
       const ax=pos[i],ay=pos[i+1],bx=pos[j],by=pos[j+1],cx=pos[l],cy=pos[l+1];
       const denom=(by-cy)*(ax-cx)+(cx-bx)*(ay-cy);
       if(Math.abs(denom)<1e-8)continue;
       const x0=Math.max(0,Math.ceil(Math.min(ax,bx,cx))),x1=Math.min(w-1,Math.floor(Math.max(ax,bx,cx)));
       const y0=Math.max(0,Math.ceil(Math.min(ay,by,cy))),y1=Math.min(h-1,Math.floor(Math.max(ay,by,cy)));
       if(x0>x1||y0>y1)continue;
       charge((x1-x0+1)*(y1-y0+1));
       const u0=(by-cy)/denom,u1=(cx-bx)/denom,v0=(cy-ay)/denom,v1=(ax-cx)/denom;
       for(let y=y0;y<=y1;y++){
          let at=y*w+x0,u=u0*(x0-cx)+u1*(y-cy),v=v0*(x0-cx)+v1*(y-cy);
          for(let x=x0;x<=x1;x++,at++,u+=u0,v+=v0){
            const t=1-u-v;
            if(u<-.000001||v<-.000001||t<-.000001)continue;
            const depthHere=u*pos[i+2]+v*pos[j+2]+t*pos[l+2];
            if(depthHere<=depth[at])continue;
            depth[at]=depthHere;
            const mult=u*pos[i+3]+v*pos[j+3]+t*pos[l+3];
            ink[3*at]=base[0]*mult;ink[3*at+1]=base[1]*mult;ink[3*at+2]=base[2]*mult
          }
       }
     }
     return {depth,ink}
   }
   const a=view.pos?paint(surfaces[0],[255,149,31]):null;
   const b=view.neg?paint(surfaces[1],[49,109,244]):null;
   const opacity=view.alpha;
   function mix(layer,i,j,depth){
      if(!layer||layer.depth[i]<=depth)return;
      const old=rgba[j+3]/255*(1-opacity),combined=old+opacity;
      for(let c=0;c<3;c++)rgba[j+c]=(layer.ink[i*3+c]*opacity+old*rgba[j+c])/combined;
      rgba[j+3]=combined*255
   }
   let occupied=0;
   for(let i=0,j=0;i<len;i++,j+=4){
      const depth=solid.depth[i];
      if(depth!==-Infinity){
        rgba[j]=solid.ink[3*i];rgba[j+1]=solid.ink[3*i+1];rgba[j+2]=solid.ink[3*i+2];rgba[j+3]=255
      }
      if(a&&b&&a.depth[i]>b.depth[i]){mix(b,i,j,depth);mix(a,i,j,depth)}
      else {mix(a,i,j,depth);mix(b,i,j,depth)}
      if(rgba[j+3])occupied++
   }
   return {clipped,occupied,rgba}
}
