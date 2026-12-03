// The private application and authentication always use the network.
self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

const disconnected = `<!doctype html>
<html lang="es"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#080d19">
<title>ElPelotazo · Sin conexión</title>
<style>
  :root { color-scheme: dark; font-family: system-ui, sans-serif; background: #080d19; color: #e2e8f0 }
  body { min-height: 100dvh; margin: 0; display: grid; place-items: center }
  main { box-sizing: border-box; max-width: 32rem; margin: 1rem; padding: 1.5rem;
    border: 1px solid #554273; border-radius: 1rem; background: #17172a }
  a { display: inline-flex; min-height: 44px; align-items: center; padding: 0 .9rem;
    border: 1px solid #9064d6; border-radius: .5rem; color: #ecddff; background: #302049 }
</style>
<main><p>ElPelotazo</p><h1>Sin conexión</h1>
<p>Comprueba tu conexión e inténtalo de nuevo para consultar datos actuales.</p>
<a href="/">Volver a intentar</a></main></html>`;

function offlineResponse() {
  return new Response(disconnected, {
    status: 503,
    headers: {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
  });
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || request.mode !== "navigate" ||
      new URL(request.url).origin !== self.location.origin) return;

  // Access redirects and authorization responses continue unmodified.
  // Cache Storage is deliberately unused, including for the fallback.
  event.respondWith(fetch(request, {cache: "no-store"})
    .then(response => [502, 503, 504].includes(response.status) ? offlineResponse() : response)
    .catch(offlineResponse));
});
