import {NextRequest} from "next/server";
import {canProxyRead} from "@/lib/browser-read";

export const dynamic = "force-dynamic";
const noStore = {"Cache-Control": "private, no-store"};

export async function GET(request: NextRequest, {params}: {params: {parts: string[]}}) {
  const path = "/" + params.parts.join("/");
  if (!canProxyRead(path) || params.parts.some(part => !/^[\w-]+$/.test(part))) {
    return Response.json({detail: "Ruta no disponible"}, {status: 404, headers: noStore});
  }
  const origin = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  const target = new URL(path, origin);
  target.search = request.nextUrl.search;
  try {
    const response = await fetch(target, {cache: "no-store", redirect: "error", signal: request.signal});
    return new Response(response.body, {
      status: response.status, headers: {...noStore, "Content-Type": response.headers.get("content-type") ?? "application/json"},
    });
  } catch {
    return Response.json({detail: "Sin conexión con ElPelotazo"}, {status: 503, headers: noStore});
  }
}
