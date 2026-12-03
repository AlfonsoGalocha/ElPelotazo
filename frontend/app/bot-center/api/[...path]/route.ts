import {NextRequest} from "next/server";

// Proxy generico GET/POST -> backend /bot-center/*, mismo patron que
// capital-lab/freeze/route.ts y capital-lab/export/route.ts, generalizado
// porque el Centro de Bots expone muchas mas acciones (constructor,
// ciclo de vida) que justifican un unico proxy en vez de un route.ts por
// accion.
function apiOrigin(): string {
  return process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
}

async function proxy(request: NextRequest, path: string[], method: "GET" | "POST") {
  const target = `${apiOrigin()}/bot-center/${path.join("/")}${request.nextUrl.search}`;
  const init: RequestInit = {method, cache: "no-store"};
  if (method === "POST") {
    init.headers = {"Content-Type": "application/json"};
    init.body = await request.text();
  }
  let response: Response;
  try {
    response = await fetch(target, init);
  } catch {
    return new Response(JSON.stringify({detail: "No se pudo conectar con el Centro de Bots"}), {
      status: 502, headers: {"Content-Type": "application/json"},
    });
  }
  const body = await response.text();
  return new Response(body, {status: response.status, headers: {"Content-Type": "application/json"}});
}

export async function GET(request: NextRequest, {params}: {params: {path: string[]}}) {
  return proxy(request, params.path, "GET");
}

export async function POST(request: NextRequest, {params}: {params: {path: string[]}}) {
  return proxy(request, params.path, "POST");
}
