import {reportQuery, type Search} from "../dashboard";

export async function GET(request: Request) {
  const search = Object.fromEntries(new URL(request.url).searchParams) as Search;
  const query = reportQuery(search, "export");
  const api = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  const response = await fetch(`${api}/capital-lab/report?${query}`, {cache: "no-store"});
  return new Response(response.body, {
    headers: {
      "Content-Type": response.headers.get("Content-Type") ?? "text/csv; charset=utf-8",
      "Content-Disposition": response.headers.get("Content-Disposition") ?? 'attachment; filename="capital-lab.csv"',
    },
  });
}
