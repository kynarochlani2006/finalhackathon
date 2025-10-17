const express = require("express");
const path = require("path");
const fs = require("fs");
const { randomUUID } = require("crypto");

const { requestVideoGeneration } = require("../services/openai_service");

module.exports = function createUploadRoute({ uploadMiddleware, store, uploadsDir, videosDir, publicBaseUrl }) {
  if (!uploadMiddleware) {
    throw new Error("uploadMiddleware is required for the upload route.");
  }

  const router = express.Router();

  router.post("/", uploadMiddleware.single("file"), async (req, res) => {
    if (!req.file) {
      return res.status(400).json({ error: "No file uploaded." });
    }

    const jobId = randomUUID();
    const tempPath = path.join(uploadsDir, req.file.filename);
    try {
      const generated = await requestVideoGeneration({
        filePath: tempPath,
        originalName: req.file.originalname,
      });

      const normalized = generated.map((video) => normalizeVideo(video, videosDir, publicBaseUrl));
      store.upsertVideos(normalized.map(({ persisted }) => persisted));

      return res.json({
        ok: true,
        jobId,
        videos: normalized.map(({ response }) => response),
      });
    } catch (error) {
      console.error("[upload] Failed to process upload", error);
      return res.status(500).json({ error: "Failed to generate videos from upload." });
    } finally {
      safeUnlink(tempPath);
    }
  });

  return router;
};

function normalizeVideo(video, videosDir, publicBaseUrl) {
  const id = video.id || randomUUID();
  const createdAt = video.createdAt || new Date().toISOString();
  const keyPoints = extractKeyPoints(video);
  const summary = video.summary || keyPoints[0] || "Generated study loop.";
  const script = video.script || keyPoints.join(" ");

  const localAssetPath = persistAsset(video, videosDir, id);
  const isRemote = isHttpUrl(localAssetPath);
  const relativePath = isRemote ? localAssetPath : `/videos/${path.basename(localAssetPath)}`;
  const publicPath = isRemote ? localAssetPath : toAbsoluteUrl(relativePath, publicBaseUrl);

  const base = {
    id,
    title: video.title || "Untitled clip",
    topic: video.topic || "General Studies",
    summary,
    script,
    keyPoints,
    duration: Number(video.duration) || 30,
    createdAt,
    thumbnail: video.thumbnail || null,
    filepath: relativePath,
  };

  return {
    persisted: base,
    response: {
      ...base,
      filepath: publicPath,
    },
  };
}

function persistAsset(video, videosDir, id) {
  if (video.filepath && isHttpUrl(video.filepath)) {
    return video.filepath;
  }

  const source = video.localPath || video.filepath;
  if (!source) {
    throw new Error("AI generator did not provide a filepath for the rendered video.");
  }

  const sourcePath = path.resolve(source);
  const extension = path.extname(sourcePath) || ".mp4";
  const targetName = `${id}${extension}`;
  const targetPath = path.join(videosDir, targetName);

  if (fs.existsSync(sourcePath)) {
    if (path.resolve(sourcePath) !== path.resolve(targetPath)) {
      fs.copyFileSync(sourcePath, targetPath);
    }
  } else {
    throw new Error(`Generated video file does not exist: ${sourcePath}`);
  }

  return targetPath;
}

function extractKeyPoints(video) {
  if (Array.isArray(video.keyPoints) && video.keyPoints.length > 0) {
    return video.keyPoints;
  }
  if (Array.isArray(video.key_points) && video.key_points.length > 0) {
    return video.key_points;
  }
  if (typeof video.summary === "string" && video.summary.trim()) {
    return [video.summary.trim()];
  }
  return [];
}

function toAbsoluteUrl(relative, base) {
  if (isHttpUrl(relative)) return relative;
  const normalized = relative.startsWith("/") ? relative : `/${relative}`;
  return `${base.replace(/\/$/, "")}${normalized}`;
}

function isHttpUrl(value) {
  return typeof value === "string" && /^https?:\/\//i.test(value);
}

function safeUnlink(target) {
  try {
    fs.unlinkSync(target);
  } catch (error) {
    if (error.code !== "ENOENT") {
      console.warn("[upload] Failed to remove temp file", target, error.message);
    }
  }
}
