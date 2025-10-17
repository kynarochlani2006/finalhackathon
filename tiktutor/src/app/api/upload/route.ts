import type { NextRequest } from "next/server";

const BACKEND_URL =
  process.env.BACKEND_URL ||
  process.env.NEXT_PUBLIC_SERVER_URL ||
  "http://localhost:5001";

export const runtime = "edge";

export async function POST(req: NextRequest) {
  try {
    const incoming = await req.formData();
    const file = incoming.get("file");

    if (!(file instanceof File)) {
      return new Response(JSON.stringify({ error: "Missing file payload" }), {
        status: 400,
        headers: { "Content-Type": "application/json" },
      });
    }

    const form = new FormData();
    form.append("file", file, file.name);

    const target = `${BACKEND_URL.replace(/\/$/, "")}/api/upload`;

    const response = await fetch(target, {
      method: "POST",
      body: form,
    });

    const payload = await response.text();
    const headers = new Headers();
    headers.set(
      "Content-Type",
      response.headers.get("content-type") ?? "application/json"
    );

    return new Response(payload, {
      status: response.status,
      statusText: response.statusText,
      headers,
    });
  } catch (error) {
    console.error("[proxy upload] failed", error);
    return new Response(JSON.stringify({ error: "Proxy upload failed" }), {
      status: 500,
      headers: { "Content-Type": "application/json" },
    });
  }
}
