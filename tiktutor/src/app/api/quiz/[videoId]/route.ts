import type { NextRequest } from "next/server";

const BACKEND_URL =
  process.env.BACKEND_URL ||
  process.env.NEXT_PUBLIC_SERVER_URL ||
  "http://localhost:5001";

export async function POST(
  _req: NextRequest,
  { params }: { params: { videoId: string } }
) {
  const { videoId } = params;

  try {
    const response = await fetch(`${BACKEND_URL}/api/quiz/${videoId}`, {
      method: "POST",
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
    console.error("[proxy quiz] failed", error);
    return new Response(JSON.stringify({ error: "Proxy quiz failed" }), {
      status: 500,
      headers: { "Content-Type": "application/json" },
    });
  }
}
