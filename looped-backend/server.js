require("dotenv").config();

const express = require("express");
const cors = require("cors");
const path = require("path");
const fs = require("fs");
const multer = require("multer");

const { createDataStore } = require("./services/dataStore");
const createUploadRoute = require("./routes/upload");
const createFeedRoute = require("./routes/feed");

const app = express();

const port = Number(process.env.PORT || 4000);
const baseDir = __dirname;
const uploadsDir = path.join(baseDir, "uploads");
const videosDir = path.join(baseDir, "videos");
const dataFile = path.join(baseDir, "data", "videos.json");
const publicBaseUrl = process.env.SERVER_PUBLIC_URL || `http://localhost:${port}`;

[uploadsDir, videosDir].forEach((dir) => fs.mkdirSync(dir, { recursive: true }));

const store = createDataStore(dataFile);
store.load();

const uploadMiddleware = multer({ dest: uploadsDir });

app.set("publicBaseUrl", publicBaseUrl);
app.set("videosDir", videosDir);
app.set("uploadsDir", uploadsDir);
app.set("store", store);

app.use(cors());
app.use(express.json());
app.use("/videos", express.static(videosDir));

app.get("/healthz", (_req, res) => {
  res.json({
    ok: true,
    service: "looped-server",
    time: new Date().toISOString(),
    videoCount: store.getVideos().length,
  });
});

app.use(
  "/api/upload",
  createUploadRoute({
    uploadMiddleware,
    store,
    uploadsDir,
    videosDir,
    publicBaseUrl,
  })
);

app.use(
  "/api/feed",
  createFeedRoute({
    store,
    publicBaseUrl,
  })
);

app.listen(port, () => {
  console.log(`Looped backend listening on ${port}`);
});
