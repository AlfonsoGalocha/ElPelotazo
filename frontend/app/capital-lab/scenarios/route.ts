import {NextRequest, NextResponse} from "next/server";
import type {CapitalReport} from "../dashboard";

export async function GET(request: NextRequest) {
  const query = new URLSearchParams(request.nextUrl.searchParams);
  const view = query.get("view");
  if (view !== "comparison" && view !== "evolution" && view !== "risk") {
    return NextResponse.json({error: "Vista desconocida"}, {status: 400});
  }
  try {
    const origin = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
    const response = await fetch(`${origin}/capital-lab/report?${query}`, {next: {revalidate: 60}});
    if (!response.ok) return NextResponse.json({error: "Escenario no disponible"}, {status: response.status});
    const report: CapitalReport = await response.json();
    return NextResponse.json({
      summary: report.summary, comparison: report.comparison, chart_curve: report.chart_curve,
      chart_clock: report.chart_clock, needs_freeze: report.needs_freeze,
      probability_of_loss: report.risk?.probability_of_loss,
    });
  } catch {
    return NextResponse.json({error: "No se pudo consultar Capital"}, {status: 502});
  }
}
