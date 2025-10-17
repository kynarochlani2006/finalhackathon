const fs = require("fs");
const path = require("path");

const nativeFetch = typeof globalThis.fetch === "function" ? globalThis.fetch.bind(globalThis) : null;
const fetchPolyfill = (...args) => import("node-fetch").then(({ default: fetchFn }) => fetchFn(...args));
const fetchFn = nativeFetch || fetchPolyfill;

const BlobRef = globalThis.Blob;
const FormDataRef = globalThis.FormData;

if (!BlobRef || !FormDataRef) {
  throw new Error("This environment does not provide Blob/FormData. Please upgrade Node.js to v18+.");
}

async function requestVideoGeneration({ filePath, originalName }) {
  const serviceUrl = process.env.AI_GENERATOR_URL || "http://localhost:8000";
  const endpoint = `${serviceUrl.replace(/\/$/, "")}/generate_videos`;

  const absolutePath = path.resolve(filePath);
  const buffer = await fs.promises.readFile(absolutePath);
  const blob = new BlobRef([buffer], { type: guessMimeType(originalName) });
  const form = new FormDataRef();
  form.append("file", blob, originalName);

  const response = await fetchFn(endpoint, {
    method: "POST",
    body: form,
  });

  if (!response.ok) {
    const message = await safeRead(response);
    throw new Error(`AI generator failed (${response.status}): ${message}`);
  }

  const payload = await response.json();
  if (!payload || !Array.isArray(payload.videos)) {
    throw new Error("AI generator returned an unexpected payload.");
  }

  return payload.videos;
}

async function safeRead(response) {
  try {
    return await response.text();
  } catch (error) {
    return error.message;
  }
}

function guessMimeType(filename = "") {
  const lower = filename.toLowerCase();
  if (lower.endsWith(".pdf")) return "application/pdf";
  if (lower.endsWith(".txt")) return "text/plain";
  if (lower.endsWith(".md")) return "text/markdown";
  if (lower.endsWith(".png")) return "image/png";
  if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg";
  return "application/octet-stream";
}

module.exports = {
  requestVideoGeneration,
};
