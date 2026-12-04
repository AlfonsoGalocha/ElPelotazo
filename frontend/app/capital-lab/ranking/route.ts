import {NextRequest, NextResponse} from "next/server";

export async function GET(request: NextRequest) {
  try {
    const origin = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
    const response = await fetch(origin + "/capital-lab/ranking" + request.nextUrl.search,
      {cache:"no-store", signal:request.signal});
    return new NextResponse(await response.text(), {
      status:response.status, headers:{"Content-Type":"application/json"},
    });
  } catch {
    return NextResponse.json({detail:"No se pudo consultar la clasificación."}, {status:502});
  }
}
