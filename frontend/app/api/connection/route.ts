export const dynamic = "force-dynamic";

export async function GET() {
  const origin = process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
  let connected = false;
  try {
    connected = (await fetch(new URL("/health", origin), {
      cache: "no-store", signal: AbortSignal.timeout(5000), redirect: "error",
    })).ok;
  } catch {
    // The status check has no data payload and does not retry.
  }
  return Response.json({connected}, {
    status: connected ? 200 : 503,
    headers: {"Cache-Control": "no-store"},
  });
}
