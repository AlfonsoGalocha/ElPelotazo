import {NextRequest, NextResponse} from "next/server";

export async function GET(request: NextRequest) {
  try {
    const origin = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
    const params = new URLSearchParams(request.nextUrl.searchParams);
    const leaders = params.get("leaders") === "1";
    params.delete("leaders");
    const response = await fetch(origin + "/capital-lab/ranking" + (leaders ? "/leaders" : "") + "?" + params,
      {cache:"no-store", signal:request.signal});
    return new NextResponse(await response.text(), {
      status:response.status, headers:{"Content-Type":"application/json"},
    });
  } catch {
    return NextResponse.json({detail:"No se pudo consultar la clasificación."}, {status:502});
  }
}
