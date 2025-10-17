const express = require("express");

module.exports = function createFeedRoute({ store, publicBaseUrl }) {
  const router = express.Router();

  router.get("/", (req, res) => {
    const videos = store
      .getVideos()
      .map((video) => ({
        ...video,
        filepath: toAbsoluteUrl(video.filepath, publicBaseUrl),
      }));

    res.json({ videos });
  });

  return router;
};

function toAbsoluteUrl(relative, base) {
  if (!relative) return "";
  if (/^https?:\/\//i.test(relative)) return relative;
  const normalized = relative.startsWith("/") ? relative : `/${relative}`;
  return `${base.replace(/\/$/, "")}${normalized}`;
}
