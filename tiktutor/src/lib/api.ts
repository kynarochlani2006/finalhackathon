export type FeedVideo = {
  id: string;
  title: string;
  topic: string;
  summary: string;
  script: string;
  keyPoints: string[];
  filepath: string;
  duration: number;
  thumbnail: string | null;
  createdAt: string;
};

export type QuizQuestion = {
  prompt: string;
  choices: string[];
  answerIndex: number;
};

export type QuizPayload = {
  videoId: string;
  questions: QuizQuestion[];
};

type ImportMetaMaybe = {
  env?: Record<string, unknown>;
};

const viteServerUrl =
  typeof import.meta !== "undefined" && "env" in import.meta
    ? (import.meta as ImportMetaMaybe).env?.VITE_SERVER_URL
    : undefined;

const SERVER_URL =
  (typeof viteServerUrl === "string" && viteServerUrl.trim()) ||
  (typeof process !== "undefined" &&
    typeof process.env?.NEXT_PUBLIC_SERVER_URL === "string" &&
    process.env.NEXT_PUBLIC_SERVER_URL.trim()) ||
  "http://localhost:5001";

const FEED_ENDPOINT = `${SERVER_URL}/api/feed`;
const UPLOAD_ENDPOINT = `${SERVER_URL}/api/upload`;
const QUIZ_ENDPOINT = (videoId: string) => `${SERVER_URL}/api/quiz/${videoId}`;

export async function fetchFeed(topic?: string): Promise<FeedVideo[]> {
  const params = topic ? `?topic=${encodeURIComponent(topic)}` : "";
  const res = await fetch(`${FEED_ENDPOINT}${params}`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch feed");
  const data = await res.json();
  return (data?.videos as FeedVideo[]) || [];
}

export async function uploadPdf(file: File): Promise<{ ok: boolean; jobId: string; videos: FeedVideo[] }> {
  const form = new FormData();
  form.append("file", file);
  try {
    console.info("[uploadPdf] uploading to", UPLOAD_ENDPOINT);
    const res = await fetch(UPLOAD_ENDPOINT, { method: "POST", body: form });
    const data = await res.json();
    if (data?.ok || data?.videos) {
      return data;
    }
    throw new Error(data?.error || "Upload failed");
  } catch (err) {
    console.error("Upload error:", err);
    throw err;
  }
}

export async function fetchQuiz(videoId: string): Promise<QuizPayload> {
  const res = await fetch(QUIZ_ENDPOINT(videoId), { method: "POST" });
  if (!res.ok) throw new Error("Failed to generate quiz");
  return res.json();
}
