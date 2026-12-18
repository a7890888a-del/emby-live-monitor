const CACHE="shark-admin-v4";
const BASE=self.location.pathname.indexOf("/seek/")===0?"/seek":"";
const CORE=[BASE+"/admin",BASE+"/admin-manifest.json",BASE+"/admin.css?v=20261017d",BASE+"/admin.js?v=20261017d",BASE+"/admin-icon-192.png",BASE+"/admin-icon-512.png"];
self.addEventListener("install",event=>{event.waitUntil(caches.open(CACHE).then(c=>c.addAll(CORE)).then(()=>self.skipWaiting()))});
self.addEventListener("activate",event=>{event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim()))});
self.addEventListener("fetch",event=>{
  const u=new URL(event.request.url);
  if(u.origin!==self.location.origin||event.request.method!=="GET")return;
  if(u.pathname.startsWith(BASE+"/api/"))return;
  event.respondWith(fetch(event.request).then(response=>{const copy=response.clone();caches.open(CACHE).then(c=>c.put(event.request,copy));return response}).catch(()=>caches.match(event.request).then(r=>r||caches.match(BASE+"/admin"))));
});
