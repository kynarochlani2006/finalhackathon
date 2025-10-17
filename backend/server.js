import "dotenv/config";
import express from "express";
import cors from "cors";
import multer from "multer";
import path from "path";
import fs from "fs";
import axios from "axios";
import FormData from "form-data";
import { fileURLToPath } from "url";
import { v4 as uuidv4 } from "uuid";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const PORT = Number(process.env.PORT || 5001);
const PYTHON_ENDPOINT =
  process.env.AI_SERVICE_URL || "http://127.0.0.1:8000/generate_video";
const PUBLIC_BASE_URL =
  process.env.SERVER_PUBLIC_URL || `http://localhost:${PORT}`;

const uploadsDir = path.join(__dirname, "uploads");
const videosDir = path.join(__dirname, "videos");
const dataDir = path.join(__dirname, "data");
const storeFile = path.join(dataDir, "videos.json");

fs.mkdirSync(uploadsDir, { recursive: true });
fs.mkdirSync(videosDir, { recursive: true });
fs.mkdirSync(dataDir, { recursive: true });

const upload = multer({ dest: uploadsDir });
const app = express();

const defaultOrigins = [
  "http://localhost:5173",
  "http://127.0.0.1:5173",
  "http://localhost:3000",
  "http://127.0.0.1:3000",
];

const configuredOrigins = (process.env.ALLOWED_ORIGINS || "")
  .split(",")
  .map((item) => item.trim())
  .filter(Boolean);

const allowedOrigins = configuredOrigins.length
  ? configuredOrigins
  : defaultOrigins;

const corsOptions = {
  origin(origin, callback) {
    if (!origin || allowedOrigins.includes(origin)) {
      return callback(null, true);
    }
    console.warn(`[cors] blocked origin: ${origin}`);
    return callback(new Error("Not allowed by CORS"));
  },
  methods: ["GET", "POST", "OPTIONS"],
  credentials: true,
  allowedHeaders: ["Content-Type", "Authorization"],
};

app.use(cors(corsOptions));
app.options("*", cors(corsOptions));
app.use(express.json());
app.use("/videos", express.static(videosDir));

app.get("/healthz", (_req, res) => {
  const videos = readStore();
  res.json({
    ok: true,
    service: "looped-backend",
    videos: videos.length,
    time: new Date().toISOString(),
  });
});

app.get("/api/feed", (_req, res) => {
  const videos = readStore()
    .sort(
      (a, b) =>
        new Date(b.createdAt || 0).getTime() -
        new Date(a.createdAt || 0).getTime()
    )
    .map((video) => ({
      ...video,
      filepath: toAbsoluteUrl(video.filepath),
    }));

  res.json({ ok: true, videos });
});

app.post("/api/quiz/:videoId", (req, res) => {
  const { videoId } = req.params;
  const video = readStore().find((item) => item.id === videoId);
  if (!video) {
    return res.status(404).json({ error: "Video not found" });
  }

  const keyPoints = Array.isArray(video.keyPoints) ? video.keyPoints : [];
  const [first = "Keep practicing.", second = video.summary] = keyPoints;
  const distractors = shuffle([
    "Memorize once and forget it",
    "Rely only on intuition",
    "Skip examples to save time",
    second || video.summary || "",
  ]);

  const quiz = {
    videoId,
    questions: [
      {
        prompt: `What topic does this clip cover?`,
        choices: shuffle([
          video.topic,
          "Biology",
          "Physics",
          "Economics",
        ]),
        answerIndex: 0,
      },
      {
        prompt: "What is the key takeaway?",
        choices: shuffle([first, ...distractors.slice(0, 3)]),
        answerIndex: 0,
      },
      {
        prompt: "How should you apply this concept next?",
        choices: shuffle([
          `Use it when solving ${video.topic.toLowerCase()} problems soon after watching.`,
          "Wait a month before reviewing.",
          "Avoid doing any practice questions.",
          "Learn a different topic instead.",
        ]),
        answerIndex: 0,
      },
    ],
  };

  res.json(quiz);
});

app.post("/api/upload", upload.single("file"), async (req, res) => {
  if (!req.file) {
    return res.status(400).json({ error: "No file uploaded." });
  }

  const jobId = uuidv4();
  const tempPath = path.join(uploadsDir, req.file.filename);
  console.log(`[upload] Received file "${req.file.originalname}" (${jobId})`);

  try {
    const generated = await callGenerator(tempPath, req.file.originalname);
    const persistedVideo = persistVideo(generated);
    const videos = appendVideo(persistedVideo.persisted);

    console.log(
      `[upload] Generation complete (${jobId}) -> ${persistedVideo.persisted.filepath}`
    );

    return res.json({
      ok: true,
      jobId,
      videos: [persistedVideo.response],
      totalVideos: videos.length,
    });
  } catch (error) {
    console.error("[upload] Failed to generate video", error);
    const message =
      error.message || (typeof error === "string" ? error : "Unknown error");
    if (message.includes("AI generator")) {
      return res.status(503).json({ error: "AI generator unavailable" });
    }
    return res.status(500).json({ error: "Video generation failed" });
  } finally {
    safeUnlink(tempPath);
  }
});

app.use((_req, res) => {
  res.status(404).json({ error: "Not found" });
});

app.listen(PORT, () => {
  console.log(`Looped backend listening on ${PORT}`);
});

function readStore() {
  try {
    const raw = fs.readFileSync(storeFile, "utf-8");
    const parsed = JSON.parse(raw);
    if (!parsed || !Array.isArray(parsed.videos)) {
      throw new Error("Invalid store shape");
    }
    return parsed.videos;
  } catch (error) {
    if (error.code !== "ENOENT") {
      console.warn("[store] Failed to read store file", error.message);
    }
    return [];
  }
}

function writeStore(videos) {
  fs.writeFileSync(storeFile, JSON.stringify({ videos }, null, 2));
  return videos;
}

function appendVideo(video) {
  const videos = readStore();
  videos.unshift(video);
  return writeStore(videos);
}

async function callGenerator(filePath, originalName) {
  try {
    const form = new FormData();
    form.append("file", fs.createReadStream(filePath), originalName);
    const response = await axios.post(PYTHON_ENDPOINT, form, {
      headers: form.getHeaders(),
      timeout: Number(process.env.AI_REQUEST_TIMEOUT_MS || 600000),
    });
    return response.data;
  } catch (error) {
    if (error.code === "ECONNREFUSED" || error.code === "ECONNABORTED") {
      throw new Error("AI generator unavailable");
    }
    if (axios.isAxiosError(error)) {
      const message =
        error.response?.data?.detail ||
        error.response?.data?.error ||
        error.message;
      throw new Error(message);
    }
    throw error;
  }
}

function persistVideo(payload) {
  if (!payload?.video_path) {
    throw new Error("Video generator did not return a video path");
  }

  const id = payload.id || uuidv4();
  const createdAt = payload.createdAt || new Date().toISOString();
  const sourcePath = payload.video_path;
  let destinationRelative = `/videos/${id}${
    path.extname(sourcePath) || ".mp4"
  }`;
  let destinationAbsolute = path.join(
    __dirname,
    destinationRelative.replace(/^\//, "")
  );

  if (isHttpUrl(sourcePath)) {
    destinationRelative = sourcePath;
    destinationAbsolute = sourcePath;
  } else {
    if (!fs.existsSync(sourcePath)) {
      throw new Error(`Generated video file missing: ${sourcePath}`);
    }
    fs.copyFileSync(sourcePath, destinationAbsolute);
  }

  const record = {
    id,
    title: payload.title || "Looped Study Reel",
    topic: payload.topic || "General Studies",
    summary: payload.summary || payload.script?.slice(0, 120) || "",
    script: payload.script || "",
    keyPoints: payload.key_points || payload.keyPoints || [],
    filepath: isHttpUrl(destinationRelative)
      ? destinationRelative
      : destinationRelative,
    duration: Number(payload.duration) || 60,
    createdAt,
    thumbnail: payload.thumbnail || null,
  };

  const response = {
    ...record,
    filepath: toAbsoluteUrl(destinationRelative),
  };

  return { persisted: record, response };
}

function toAbsoluteUrl(filepath) {
  if (!filepath) return "";
  if (isHttpUrl(filepath)) return filepath;
  const normalized = filepath.startsWith("/") ? filepath : `/${filepath}`;
  return `${PUBLIC_BASE_URL.replace(/\/$/, "")}${normalized}`;
}

function safeUnlink(target) {
  try {
    fs.unlinkSync(target);
  } catch (error) {
    if (error.code !== "ENOENT") {
      console.warn("[cleanup] Failed to remove temp file", target, error);
    }
  }
}

function isHttpUrl(value) {
  return typeof value === "string" && /^https?:\/\//i.test(value);
}

function shuffle(arr) {
  const copy = [...arr];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}
