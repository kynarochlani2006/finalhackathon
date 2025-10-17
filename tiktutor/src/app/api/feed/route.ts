import type { NextRequest } from "next/server";

const BACKEND_URL =
  process.env.BACKEND_URL ||
  process.env.NEXT_PUBLIC_SERVER_URL ||
  "http://localhost:5001";

export async function GET(req: NextRequest) {
  try {
    const url = new URL(req.url);
    const search = url.search ? url.search : "";
    const response = await fetch(`${BACKEND_URL}/api/feed${search}`, {
      cache: "no-store",
    });

    const body = await response.text();
    const headers = new Headers();
    headers.set("Content-Type", response.headers.get("content-type") ?? "application/json");

    return new Response(body, {
      status: response.status,
      statusText: response.statusText,
      headers,
    });
  } catch (error) {
    console.error("[proxy feed] failed", error);
    return new Response(JSON.stringify({ error: "Proxy feed failed" }), {
      status: 500,
      headers: { "Content-Type": "application/json" },
    });
  }
}
