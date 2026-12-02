import {reportQuery, type Search} from "../dashboard";

// Proxy POST -> backend, mismo patron que ../export/route.ts (GET). La
// Capitalizacion Matematica Optimizada se congela aqui: el backend calcula
// la fraccion EN ESTE INSTANTE y crea su propia configuracion/ledger --
// nunca se recalcula despues (spec 11.B).
export async function POST(request: Request) {
  const search = Object.fromEntries(new URL(request.url).searchParams) as Search;
  const query = reportQuery(search, "simulator");
  const api = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  const response = await fetch(`${api}/capital-lab/optimal-fraction/freeze?${query}`, {method: "POST"});
  const body = await response.text();
  return new Response(body, {status: response.status, headers: {"Content-Type": "application/json"}});
}
