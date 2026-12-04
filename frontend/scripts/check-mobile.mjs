/**
 * Browser regression check against a Chromium instance with remote debugging.
 * Node 22+ (or Node 21 with --experimental-websocket).
 * Optional APP_ORIGIN, CDP_ORIGIN, SCREENSHOT_DIR, VIEWPORTS and ONLY_ROUTES.
 */
import assert from "node:assert/strict";
import {mkdir, writeFile} from "node:fs/promises";
import {join} from "node:path";

const cdpOrigin = process.env.CDP_ORIGIN ?? "http://127.0.0.1:9333";
const appOrigin = process.env.APP_ORIGIN ?? "http://localhost:3001";
const output = process.env.SCREENSHOT_DIR;
const viewports = process.env.VIEWPORTS
  ? process.env.VIEWPORTS.split(",").map(size=>size.split("x").map(Number))
  : [[375,667],[390,844],[393,852],[430,932],[768,1024],[1920,1080],[844,390]];
const only = process.env.ONLY_ROUTES?.split(",");
const key = (width,height) => width+"x"+height;
const priority = {
  hoy: "/",
  estrategias: "/opportunity-performance/strategies?tab=history&scope=all",
  matriz: "/capital-lab?tab=comparison&scope=all&strategy=mixta_80_20&band=1.20-1.90",
  capital: "/capital-lab?tab=simulator&scope=all&strategy=mixta_80_20&band=1.20-1.90&method=fijo_10&period=all",
  arena: "/bot-center?tab=arena",
  supervisor: "/bot-center?tab=supervisor",
  explorador: "/explorer",
  partido: "/matches/59959",
};
const extra = {
  partidos:"/matches", selecciones:"/selecciones", equipos:"/teams", equipo:"/teams/963",
  competiciones:"/competitions", historico:"/history", historicoPartido:"/history/59959",
  pronosticos:"/prediction-history", pronostico:"/prediction-history/59959",
  historicoHoy:"/hoy-anterior", rendimiento:"/opportunity-performance",
  aprendizaje:"/opportunity-performance/learning", senales:"/top-signals",
  modelo:"/model", detalleSenal:"/signals/976603", tecnico:"/technical", analista:"/ai-analyst", ajustes:"/settings",
  banca:"/bot-bankroll", plan:"/bot-bankroll/plan",
  bot:"/bot-center/bots/1", directorio:"/bot-center/bots",
  ...Object.fromEntries(["summary","bots","builder","elite","evolution","history"]
    .map(tab=>["bots-"+tab,"/bot-center?tab="+tab])),
  ...Object.fromEntries(["operations","risk","supervisor","evolution"]
    .map(tab=>["ficha-"+tab,"/bot-center/bots/1?tab="+tab])),
  ...Object.fromEntries(["results","ranking","comparison","upcoming","evolution","markets","calibration"]
    .map(tab=>["estrategias-"+tab,"/opportunity-performance/strategies?scope=all&tab="+tab])),
  consenso:"/opportunity-performance/strategies?tab=consensus&scope=all",
  capitalEvolucion:"/capital-lab?tab=evolution&scope=all&strategy=mixta_80_20&band=1.20-1.90",
  capitalProspectivo:"/capital-lab?tab=live&scope=all&strategy=mixta_80_20&band=1.20-1.90",
  ranking:"/capital-lab?tab=ranking&period=weekend&scope=all",
  riesgo:"/capital-lab?tab=risk&scope=all&method=cai_v2_proteccion&strategy=mixta_80_20&band=1.20-1.90",
};

async function browser() {
  const tab = await (await fetch(cdpOrigin+"/json/new?about:blank",{method:"PUT"})).json();
  const socket = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((resolve,reject) => {socket.onopen=resolve; socket.onerror=reject;});
  let id=0;
  const waiting=new Map();
  socket.onmessage=({data})=>{
    const message=JSON.parse(data);
    if(message.id!==undefined){
      const waiter=waiting.get(message.id);
      if(waiter) clearTimeout(waiter.timeout);
      if(message.error) waiter?.reject(Error(message.error.message));
      else waiter?.resolve(message.result);
      waiting.delete(message.id);
    }
  };
  const call=(method,params={})=>new Promise((resolve,reject)=>{
    const requestId=++id;
    const timeout=setTimeout(()=>{
      waiting.delete(requestId);
      reject(Error("Tiempo de espera de Chromium: "+method));
    },18000);
    waiting.set(requestId,{resolve,reject,timeout});
    socket.send(JSON.stringify({id:requestId,method,params}));
  });
  const read=async expression=>{
    const result=await call("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
    if(result.exceptionDetails) throw Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
    return result.result.value;
  };
  const wait=async (expression,limit=25000)=>{
    const deadline=Date.now()+limit;
    while(Date.now()<deadline){
      if(await read("Boolean("+expression+")")) return;
      await new Promise(resolve=>setTimeout(resolve,80));
    }
    throw Error("No disponible: "+expression);
  };
  await call("Page.enable");
  return {call,read,wait,close:async()=>{socket.close(); await fetch(cdpOrigin+"/json/close/"+tab.id);}};
}

async function setupPage(tab,[width,height],route){
  await tab.call("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
  await tab.call("Emulation.setTouchEmulationEnabled",{enabled:width<1024,maxTouchPoints:width<1024?5:1});
  await tab.call("Page.navigate",{url:appOrigin+route});
  const redirects = {"/bot-bankroll":"/bot-center", "/bot-bankroll/plan":"/bot-center",
    "/bot-center/bots":"/bot-center", "/prediction-history":"/history", "/prediction-history/59959":"/history/59959"};
  const pathname=new URL(route,appOrigin).pathname;
  await tab.wait(`document.readyState==='complete' && document.querySelector('.app-content')
    && [${JSON.stringify(pathname)},${JSON.stringify(redirects[pathname] ?? pathname)}].includes(location.pathname)`);
  await new Promise(resolve=>setTimeout(resolve,route.startsWith("/explorer")?950:290));
}

const measure = `(() => {
  const html=document.documentElement;
  const visible = element => element.getClientRects().length > 0;
  const regions=[...document.querySelectorAll('.responsive-table-viewport')].filter(visible);
  let rows=0, cards=0, scrollable=0, unmarked=0;
  if(innerWidth>=1024) rows=[...document.querySelectorAll('main table > tbody > tr')].filter(visible).length;
  for (const viewport of regions) {
    const table=viewport.querySelector('table');
    rows+=[...table.tBodies].reduce((n,body)=>n+body.rows.length,0);
    if(viewport.hasAttribute('data-mobile-cards')) cards++;
    if(viewport.scrollWidth<=viewport.clientWidth+2) continue;
    scrollable++;
    if(!viewport.previousElementSibling?.classList.contains('responsive-table-hint')) unmarked++;
    viewport.scrollLeft=viewport.scrollWidth;
    if(viewport.scrollLeft+viewport.clientWidth<viewport.scrollWidth-3) throw Error('Columna final inaccesible');
    viewport.scrollLeft=0;
  }
  const culprits=[...document.querySelectorAll('main *')].filter(e => visible(e) && !e.closest('.responsive-table-viewport') &&
    e.getBoundingClientRect().right > html.clientWidth+3 && !e.closest('nav')).slice(0,8)
    .map(e=>[e.tagName,e.className?.baseVal ?? e.className,Math.round(e.getBoundingClientRect().right)]);
  return {width:html.clientWidth, page:html.scrollWidth, rows, cards, scrollable, unmarked, culprits};
})()`;

async function save(tab,name){
  if(!output) return;
  await mkdir(output,{recursive:true});
  const capture=await tab.call("Page.captureScreenshot",{format:"png"});
  await writeFile(join(output,name+".png"),Buffer.from(capture.data,"base64"));
}

let failures=0;
async function review(viewport, pages){
  const [width,height]=viewport;
  const tab=await browser();
  try {
    for(const [name,route] of Object.entries(pages)){
      if (only && !only.includes(name)) continue;
      try {
        await setupPage(tab,viewport,route);
        if (width<1024) {
          await tab.wait(`[...document.querySelectorAll('.responsive-table-viewport')].every(e =>
            !e.getClientRects().length || e.scrollWidth <= e.clientWidth+2 ||
            e.previousElementSibling?.classList.contains('responsive-table-hint'))`, 4500);
        }
        const info=await tab.read(measure);
        console.log(JSON.stringify({size:key(width,height),name,...info}));
        assert(info.page <= info.width+2, "desbordamiento horizontal de la página");
        if(width<1024){
          assert.equal(info.unmarked,0,"una tabla desplazable carece de indicador");
          const toggle=await tab.read(`(async () => {
            const button=[...document.querySelectorAll('.responsive-row-toggle button')].find(e=>e.getClientRects().length);
            if(!button) return null;
            button.click();
            await new Promise(resolve=>setTimeout(resolve,50));
            return [...button.closest('tr').cells].slice(0,-1).every(cell=>cell.getClientRects().length);
          })()`);
          assert.notEqual(toggle,false,"una métrica continúa oculta después de expandir");
        }
        if ([390,1920].includes(width) && (Object.hasOwn(priority,name) || ["ranking","bot"].includes(name))) {
          await save(tab,(width===1920?"escritorio-despues-":"movil-")+name);
        }
      } catch(error) {
        failures++;
        console.error(key(width,height),name,error.message);
      }
    }
  } finally {await tab.close();}
}

for(const viewport of viewports){
  const [width,height]=viewport;
  await review(viewport,only || (width===390 && height===844) ? {...priority,...extra} : priority);
}
if(failures) process.exitCode=1;
