/** Reproduce the local Ganadores checks against a Chromium CDP session. */
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";

const cdp = process.env.CDP_ORIGIN ?? "http://127.0.0.1:9334";
const app = process.env.APP_ORIGIN ?? "http://127.0.0.1:3001";
const output = process.env.SCREENSHOT_DIR ?? "/tmp/ganadores-capturas";
const target = await (await fetch(cdp + "/json/new?about:blank", { method:"PUT" })).json();
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve,reject) => {
  socket.onopen=resolve;
  socket.onerror=reject;
});
let id=0;
const waiting=new Map();
socket.onmessage=({data})=>{
  const reply=JSON.parse(data);
  const request=waiting.get(reply.id);
  if (!request) return;
  waiting.delete(reply.id);
  clearTimeout(request.timer);
  if (reply.error) request.reject(new Error(reply.error.message));
  else request.resolve(reply.result);
};
function send(method,params={}) {
  const requestId=++id;
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(new Error(method+" timed out")),15000);
    waiting.set(requestId,{resolve,reject,timer});
    socket.send(JSON.stringify({id:requestId,method,params}));
  });
}
async function inspect(expression) {
  const response=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
  if(response.exceptionDetails) throw new Error(response.exceptionDetails.text);
  return response.result.value;
}
async function wait(expression) {
  for(let n=0;n<100;n++) {
    if(await inspect(`Boolean(${expression})`)) return;
    await new Promise(resolve=>setTimeout(resolve,150));
  }
  throw new Error("Missing page state: "+expression);
}
async function navigate(path,ready) {
  const navigation=await send("Page.navigate",{url:app+path});
  assert.equal(navigation.errorText,undefined);
  await wait(`document.readyState === 'complete' && (${ready})`);
  await inspect("document.fonts.ready.then(() => true)");
}

await mkdir(output,{recursive:true});
try {
  await send("Page.enable");
  for (const [width,height] of [[1920,1080],[375,812],[390,844],[430,932]]) {
    await send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
    await navigate("/bot-center","document.querySelectorAll('.win-cards .win-card').length === 3");
    const sizes=await inspect(`({
      viewport:innerWidth, scroll:document.documentElement.scrollWidth,
      cards:[...document.querySelectorAll('.win-cards .win-card')].map(e=>{
        const {x,y,width}=e.getBoundingClientRect();
        return {x,y,width};
      }), top:[...document.querySelectorAll('.win-ranking tbody')].map(e=>e.rows.length)
    })`);
    assert.equal(sizes.viewport,width);
    assert.ok(sizes.scroll <= width,JSON.stringify(sizes));
    assert.deepEqual(sizes.top,[10,10,10]);
    if (width>=1920) {
      assert.equal(sizes.cards[0].y,sizes.cards[2].y);
      assert.ok(sizes.cards[0].x < sizes.cards[1].x && sizes.cards[1].x < sizes.cards[2].x);
    } else {
      assert.equal(sizes.cards[0].x,sizes.cards[2].x);
      assert.ok(sizes.cards[0].y < sizes.cards[1].y && sizes.cards[1].y < sizes.cards[2].y);
    }
    const screenshot=await send("Page.captureScreenshot",{format:"png"});
    await writeFile(join(output,`ganadores-${width}.png`),Buffer.from(screenshot.data,"base64"));
    console.log(`${width} px: tres tarjetas, Top 10 y sin desbordamiento`);
  }
  await inspect("document.querySelector('.win-market-filter button').click(); true");
  await wait("location.search.includes('winner_no_corners=true') && document.querySelector('.win-market-filter button[aria-checked=true]')");
  assert.ok(await inspect("document.querySelector('.win-cards').textContent.includes('Sin córners')"));
  await inspect("document.querySelector('.win-market-filter button').click(); true");
  await wait("location.search.includes('winner_no_corners=false') && document.querySelector('.win-market-filter button[aria-checked=false]')");
  await inspect(`(() => {
    const form=document.querySelector('.win-minimum');
    form.elements.winner_min.value='100000';
    form.requestSubmit();
    return true;
  })()`);
  await wait("location.search.includes('winner_min=100000') && document.querySelectorAll('.win-cards .win-card .win-empty').length===3");
  assert.ok(await inspect("document.querySelector('#muestra-week summary').textContent.includes('Muestra insuficiente')"));
  await inspect(`(() => {
    const form=document.querySelector('.win-minimum');
    form.elements.winner_min.value='10';
    form.requestSubmit();
    return true;
  })()`);
  await wait("location.search.includes('winner_min=10') && document.querySelectorAll('.win-cards .win-name').length===3");
  await navigate("/bot-center?tab=winners&winner_period=last_week",
    "document.querySelector('#ranking-week tbody')");
  assert.ok(await inspect("document.querySelector('#ranking-week tbody').rows.length <= 25"));
  await inspect(`(() => {
    const form=document.querySelector('#ranking-week form');
    form.elements.winner_sort.value='risk';
    form.elements.winner_category.value='legionarios';
    form.requestSubmit();
    return true;
  })()`);
  await wait("location.search.includes('winner_category=legionarios') && document.querySelector('#ranking-week tbody')");
  assert.ok(await inspect("document.querySelector('#ranking-week .win-pager a[href*=winner_page]').href.includes('winner_category=legionarios')"));
  const firstBot=await inspect("document.querySelector('#ranking-week tbody a[href^=\"/bot-center/bots/\"]').getAttribute('href')");
  await navigate(firstBot,"document.querySelector('h1') && !document.querySelector('.win-cards')");
  console.log("Última semana, filtro de riesgo, enlace paginado y ficha del bot verificados");
} finally {
  socket.close();
  await fetch(cdp+"/json/close/"+target.id).catch(()=>{});
}
