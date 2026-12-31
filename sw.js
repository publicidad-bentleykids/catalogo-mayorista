// Guarda imágenes, fuentes y datos en el teléfono: las visitas siguientes abren casi al instante.
// Las imágenes y los datos se muestran de inmediato desde lo guardado y se refrescan por detrás.
const V='bk-v17';
const SWR=/\/(img|fonts|data)\//;
self.addEventListener('install',e=>{self.skipWaiting()});
self.addEventListener('activate',e=>{e.waitUntil((async()=>{for(const k of await caches.keys())if(k!==V)await caches.delete(k);await self.clients.claim()})())});
self.addEventListener('fetch',e=>{
  const r=e.request;if(r.method!=='GET')return;const u=new URL(r.url);if(u.origin!==location.origin)return;
  if(SWR.test(u.pathname)){
    e.respondWith((async()=>{const c=await caches.open(V);const hit=await c.match(r);
      const red=fetch(r).then(res=>{if(res.ok)c.put(r,res.clone());return res}).catch(()=>hit);
      return hit||red})());
  }else if(r.mode==='navigate'){
    e.respondWith((async()=>{const c=await caches.open(V);
      try{const res=await Promise.race([fetch(r),new Promise((_,no)=>setTimeout(no,4000))]);if(res.ok)c.put(u.pathname,res.clone());return res}
      catch(_){return (await c.match(u.pathname))||fetch(r)}})());
  }
});
