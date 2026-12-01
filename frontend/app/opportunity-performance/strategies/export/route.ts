import {reportQuery, type Search} from "../dashboard";

export async function GET(request: Request) {
  const search = Object.fromEntries(new URL(request.url).searchParams) as Search;
  const {query} = reportQuery(search, "export", search.focus ?? "original");
  const api = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  try {
    const response = await fetch(`${api}/publications/strategies?${query}`, {cache: "no-store"});
    if (!response.ok) return new Response("No se pudo exportar el historial.", {status: response.status});
    return new Response(response.body, {headers: {
      "Content-Type": response.headers.get("Content-Type") ?? "text/csv; charset=utf-8",
      "Content-Disposition": response.headers.get("Content-Disposition") ?? 'attachment; filename="laboratorio.csv"',
    }});
  } catch {
    return new Response("El servicio del Laboratorio no está disponible.", {status: 502});
  }
}
