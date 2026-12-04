import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {runInNewContext} from "node:vm";

const listeners = new Map();
let reply;
let lastRequest;
runInNewContext(await readFile(new URL("../public/sw.js",import.meta.url), "utf8"), {
  URL, Response,
  self: {
    location: {origin:"https://elpelotazo.example"},
    addEventListener: (type,action)=>listeners.set(type,action),
  },
  fetch(request,options) {lastRequest=[request,options]; return reply();}
});
const navigation={url:"https://elpelotazo.example/capital-lab",method:"GET",mode:"navigate"};
function resolve(request) {
  let response;
  listeners.get("fetch")({request,respondWith(value){response=value;}});
  return response;
}
for(const status of [200,302,401,403]){
  const upstream=new Response("Origen",{status});
  reply=()=>Promise.resolve(upstream);
  assert.equal(await resolve(navigation),upstream);
  assert.equal(lastRequest[0],navigation);
  assert.equal(lastRequest[1].cache,"no-store");
}
for(const respond of [
  ()=>Promise.reject(new Error("network")),
  ...[502,503,504].map(status=>()=>Promise.resolve(new Response("",{status}))),
]){
  reply=respond;
  const response=await resolve(navigation);
  assert.equal(response.status,503);
  assert.equal(response.headers.get("cache-control"),"no-store");
  assert.match(await response.text(),/Sin conexión/);
}
assert.equal(resolve({...navigation,mode:"cors"}),undefined);
assert.equal(resolve({...navigation,method:"POST"}),undefined);
assert.equal(resolve({...navigation,url:"https://other.example/"}),undefined);
console.log("Service worker: red obligatoria, autenticación intacta y pantalla de desconexión.");
