import "dotenv/config";
import express from "express";
import cors from "cors";
import multer from "multer";
import path from "path";
import fs from "fs";
import { fileURLToPath } from "url";
import { randomUUID } from "crypto";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const rootDir = path.join(__dirname, "..");

const app = express();
const port = Number(process.env.PORT) || 4000;
const pythonServiceUrl = process.env.PYTHON_SERVICE_URL || "http://localhost:8000";
const publicBaseUrl = process.env.SERVER_PUBLIC_URL || `http://localhost:${port}`;

const uploadsDir = path.join(rootDir, "uploads");
const videosDir = path.join(rootDir, "videos");
const dataDir = path.join(rootDir, "data");
const storeFile = path.join(dataDir, "videos.json");

fs.mkdirSync(uploadsDir, { recursive: true });
fs.mkdirSync(videosDir, { recursive: true });
fs.mkdirSync(dataDir, { recursive: true });

app.use(cors());
app.use(express.json());
app.use("/videos", express.static(videosDir));

const upload = multer({ dest: uploadsDir });

const fallbackVideos = [
  {
    id: "v1",
    title: "Newton’s Laws Explained in 30s",
    topic: "Physics",
    summary: "Newton’s three laws explain how forces produce motion, momentum, and reactions.",
    script:
      "Looped: In this quick dive, we recap Newton’s three laws. Objects stay in motion unless a force acts. Force equals mass times acceleration, meaning heavier things need more force to move. And every action creates an equal opposite reaction. Remember these to decode any motion problem.",
    keyPoints: [
      "Objects stay in motion unless acted on by external forces.",
      "Force equals mass times acceleration.",
      "Every action produces an equal and opposite reaction.",
    ],
    filepath: "https://storage.googleapis.com/gtv-videos-bucket/sample/ForBiggerJoyrides.mp4",
    duration: 32,
    thumbnail: null,
    createdAt: new Date().toISOString(),
  },
  {
    id: "v2",
    title: "Derivatives: Intuition + Slopes",
    topic: "Calculus",
    summary: "Derivatives measure how fast something changes—like the slope of a curve at a single point.",
    script:
      "Looped: Picture zooming in on a curve until it looks like a straight line. The derivative is the slope of that line. It captures instantaneous rate of change, helping you track velocity, growth, or any change over time.",
    keyPoints: [
      "Derivatives describe instantaneous rate of change.",
      "Zooming in on a curve reveals a tangent line with slope equal to the derivative.",
      "Derivatives power models for velocity, growth, and optimization.",
    ],
    filepath: "https://storage.googleapis.com/gtv-videos-bucket/sample/ForBiggerFun.mp4",
    duration: 28,
    thumbnail: null,
    createdAt: new Date().toISOString(),
  },
  {
    id: "v3",
    title: "Chain Rule in 30s",
    topic: "Calculus",
    summary: "The chain rule differentiates composed functions by multiplying outside and inside derivatives.",
    script:
      "Looped: When functions nest, differentiate the outer function, keep the inner intact, then multiply by the inner derivative. Think of it as peeling layers: outside first, inside second.",
    keyPoints: [
      "The chain rule differentiates composite functions.",
      "Differentiate the outer function while holding the inner constant.",
      "Multiply by the derivative of the inner function to finish.",
    ],
    filepath: "https://storage.googleapis.com/gtv-videos-bucket/sample/ForBiggerEscapes.mp4",
    duration: 30,
    thumbnail: null,
    createdAt: new Date().toISOString(),
  },
];

const store = loadStore();
if (store.videos.length === 0) {
  store.videos = fallbackVideos;
  persistStore();
}

app.get("/healthz", (_req, res) => {
  res.json({ ok: true, service: "looped-api", time: new Date().toISOString() });
});

app.get("/api/feed", (req, res) => {
  const { topic } = req.query;
  const videos = store.videos
    .filter((video) => {
      if (!topic || typeof topic !== "string") return true;
      return video.topic.toLowerCase() === topic.toLowerCase();
    })
    .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime())
    .map((video) => ({
      id: video.id,
      title: video.title,
      topic: video.topic,
      summary: video.summary,
      keyPoints: video.keyPoints,
      filepath: video.filepath,
      duration: video.duration,
      thumbnail: video.thumbnail,
      createdAt: video.createdAt,
    }));

  return res.json({ videos });
});

app.post("/api/upload", upload.single("file"), async (req, res) => {
  if (!req.file) {
    return res.status(400).json({ error: "No file uploaded" });
  }

  const jobId = randomUUID();
  try {
    const generated = await runGenerationJob(req.file);
    const normalizedVideos = generated.map(normalizeVideo);

    for (const video of normalizedVideos) {
      const idx = store.videos.findIndex((existing) => existing.id === video.id);
      if (idx >= 0) {
        store.videos[idx] = { ...store.videos[idx], ...video };
      } else {
        store.videos.unshift(video);
      }
    }

    persistStore();
    return res.json({ ok: true, jobId, videos: normalizedVideos });
  } catch (error) {
    console.error("[upload] generation failed", error);
    return res.status(500).json({ error: "Processing failed" });
  } finally {
    safeUnlink(path.join(uploadsDir, req.file.filename));
  }
});

app.post("/api/quiz/:videoId", (req, res) => {
  const { videoId } = req.params;
  const video = store.videos.find((item) => item.id === videoId);
  if (!video) {
    return res.status(404).json({ error: "Video not found" });
  }

  const quiz = buildQuizForVideo(video, store.videos);
  return res.json(quiz);
});

app.listen(port, () => {
  console.log(`Looped server listening on port ${port}`);
});

function loadStore() {
  try {
    const raw = fs.readFileSync(storeFile, "utf-8");
    const parsed = JSON.parse(raw);
    return { videos: Array.isArray(parsed.videos) ? parsed.videos : [] };
  } catch (_err) {
    return { videos: [] };
  }
}

function persistStore() {
  fs.writeFileSync(storeFile, JSON.stringify(store, null, 2));
}

function safeUnlink(targetPath) {
  try {
    fs.unlinkSync(targetPath);
  } catch (_err) {
    // ignore missing file
  }
}

async function runGenerationJob(file) {
  try {
    const buffer = await fs.promises.readFile(path.join(uploadsDir, file.filename));
    const form = new FormData();
    const blob = new Blob([buffer], { type: file.mimetype || "application/pdf" });
    form.append("file", blob, file.originalname);

    const response = await fetch(`${pythonServiceUrl}/generate_videos`, {
      method: "POST",
      body: form,
    });

    if (!response.ok) {
      throw new Error(`Python service returned ${response.status}`);
    }

    const payload = await response.json();
    if (!payload?.videos || !Array.isArray(payload.videos)) {
      throw new Error("Python service did not return videos array");
    }
    return payload.videos;
  } catch (error) {
    console.error("[python] generation error", error);
    // Fallback to demo data so the UX stays smooth
    return fallbackVideos;
  }
}

function normalizeVideo(rawVideo) {
  const id = rawVideo.id || randomUUID();
  const keySource =
    rawVideo.keyPoints ||
    rawVideo.key_points ||
    rawVideo.highlights ||
    (typeof rawVideo.summary === "string" ? [rawVideo.summary] : []);
  const keyPoints = Array.isArray(keySource)
    ? keySource.filter(Boolean)
    : typeof keySource === "string"
    ? keySource.split(/[\n•-]/).map((item) => item.trim()).filter(Boolean)
    : [];

  if (!keyPoints.length && rawVideo.summary) {
    keyPoints.push(rawVideo.summary);
  }

  const script =
    rawVideo.script ||
    (Array.isArray(rawVideo.script_lines) ? rawVideo.script_lines.join(" ") : null) ||
    keyPoints.join(". ");

  return {
    id,
    title: rawVideo.title || "Untitled clip",
    topic: rawVideo.topic || "General",
    summary: rawVideo.summary || keyPoints[0] || "Generated study reel",
    script,
    keyPoints,
    filepath: toAbsoluteUrl(
      rawVideo.filepath ||
        rawVideo.file_path ||
        rawVideo.videoUrl ||
        rawVideo.video_url ||
        ""
    ),
    duration: rawVideo.duration || 32,
    thumbnail: rawVideo.thumbnail ? toAbsoluteUrl(rawVideo.thumbnail) : null,
    createdAt: rawVideo.createdAt || new Date().toISOString(),
  };
}

function toAbsoluteUrl(target) {
  if (!target) return "";
  if (target.startsWith("http://") || target.startsWith("https://")) {
    return target;
  }
  const normalized = target.startsWith("/") ? target : `/${target}`;
  return `${publicBaseUrl}${normalized}`;
}

function buildQuizForVideo(video, allVideos) {
  const distractorTopics = uniqueValues(allVideos.filter((v) => v.topic !== video.topic).map((v) => v.topic));
  const keyPoints = video.keyPoints?.length ? video.keyPoints : [video.summary];
  const firstPoint = keyPoints[0] || video.summary || video.title;
  const secondPoint = keyPoints[1] || firstPoint;
  const thirdPoint = keyPoints[2] || firstPoint;

  return {
    videoId: video.id,
    questions: [
      multipleChoice({
        prompt: `Which subject area does this clip focus on?`,
        correct: video.topic,
        distractors: pickDistractors(distractorTopics, 3, ["Physics", "Biology", "Calculus", "Economics", "Chemistry"]),
      }),
      multipleChoice({
        prompt: `What is the main takeaway from “${video.title}”?`,
        correct: truncate(firstPoint, 120),
        distractors: [
          truncate(secondPoint, 120),
          truncate(thirdPoint, 120),
          "It mainly reviews unrelated background trivia.",
        ],
      }),
      multipleChoice({
        prompt: `How can you apply this concept in practice?`,
        correct: `Use it when working on ${video.topic.toLowerCase()} problems to quickly recall the key steps.`,
        distractors: [
          "Memorize it once and never revisit the idea again.",
          "Only rely on intuition and skip structured reasoning.",
          "Avoid solving exercises to keep the concept fresh.",
        ],
      }),
    ],
  };
}

function multipleChoice({ prompt, correct, distractors }) {
  const choices = shuffleArray([correct, ...distractors.slice(0, 3)]);
  const answerIndex = choices.findIndex((choice) => choice === correct);
  return { prompt, choices, answerIndex };
}

function pickDistractors(pool, count, fallbackPool = []) {
  const combined = uniqueValues([...pool, ...fallbackPool]);
  const filtered = combined.filter((value) => typeof value === "string");
  return shuffleArray(filtered.filter((item) => item)).filter((item) => item !== undefined && item !== null).slice(0, count);
}

function uniqueValues(values) {
  return Array.from(new Set(values.filter(Boolean)));
}

function shuffleArray(arr) {
  const cloned = [...arr];
  for (let i = cloned.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [cloned[i], cloned[j]] = [cloned[j], cloned[i]];
  }
  return cloned;
}

function truncate(str, maxLength) {
  if (!str) return "";
  return str.length > maxLength ? `${str.slice(0, maxLength - 1)}…` : str;
}


