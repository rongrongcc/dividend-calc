// 離線用：網頁和 data.json 先上網抓最新的，抓不到就用上次存下來的
const VERSION='__BUILD__';
const CACHE='cdc-'+VERSION;
const SHELL=['./','index.html','data.json','manifest.webmanifest','icons/apple-touch-icon.png','icons/icon-192.png','icons/icon-512.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting()))});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith('cdc-')&&k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim()))});
const timeout=(p,ms)=>new Promise((res,rej)=>{const t=setTimeout(()=>rej(new Error('timeout')),ms);p.then(v=>{clearTimeout(t);res(v)},e=>{clearTimeout(t);rej(e)})});
async function networkFirst(req,key){
 const c=await caches.open(CACHE);
 try{const r=await timeout(fetch(req,{cache:'no-cache'}),5000);if(r.ok)c.put(key||req,r.clone());return r}
 catch(e){const m=await c.match(key||req,{ignoreSearch:true});if(m)return m;throw e}
}
async function cacheFirst(req){
 const c=await caches.open(CACHE);const m=await c.match(req);if(m)return m;
 const r=await fetch(req);if(r.ok||r.type==='opaque')c.put(req,r.clone());return r;
}
self.addEventListener('fetch',e=>{
 const req=e.request;if(req.method!=='GET')return;
 const u=new URL(req.url);
 if(req.mode==='navigate'){e.respondWith(networkFirst(req,'index.html'));return}
 if(u.origin===location.origin&&/\/(data\.json|index\.html)?$/.test(u.pathname)){e.respondWith(networkFirst(req));return}
 if(u.origin===location.origin||/fonts\.(googleapis|gstatic)\.com$/.test(u.hostname)){e.respondWith(cacheFirst(req));return}
});
