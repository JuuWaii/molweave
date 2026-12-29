// Same-origin ES worker. A viewer owns exactly one dataset and one worker.
// Keep the triangulations here; only bounded RGBA buffers return to the UI.
import {surface,raster} from './mrc-mesh.js'

let data
const cache=[null,null]
function layer(i,show,level) {
  if(!show) return null
  const iso=Math.fround(i===0?level:-level)
  if(cache[i]?.iso!==iso) {
    cache[i]=null
    cache[i]={iso,mesh:surface(data,iso)}
  }
  return cache[i].mesh
}
self.onmessage=({data:msg})=>{
  if(msg.grid) {
    data=msg.grid
    return
  }
  const {id,w,h,camera}=msg
  try {
    const surfaces=[layer(0,camera.pos,camera.level),layer(1,camera.neg,camera.level)]
    const image=raster(w,h,data,surfaces,camera)
    const layers=surfaces.map(x=>x&&{count:x.count,edge:x.edge,min:x.min,max:x.max,iso:x.iso})
    self.postMessage({id,...image,layers},[image.rgba.buffer])
  } catch(e) {
    const issue=e instanceof RangeError?'complex':'unavailable'
    self.postMessage({id,issue})
  }
}
