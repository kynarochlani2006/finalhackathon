const fs = require("fs");
const path = require("path");

function createDataStore(filePath) {
  const resolved = path.resolve(filePath);
  const dir = path.dirname(resolved);
  fs.mkdirSync(dir, { recursive: true });

  let cache = loadFromDisk(resolved);

  function loadFromDisk(target) {
    try {
      const raw = fs.readFileSync(target, "utf-8");
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object") throw new Error("Invalid JSON payload");
      return {
        videos: Array.isArray(parsed.videos) ? parsed.videos : [],
      };
    } catch (error) {
      if (error.code !== "ENOENT") {
        console.warn("[dataStore] Failed to load videos.json, starting fresh", error.message);
      }
      return { videos: [] };
    }
  }

  function persist(nextCache) {
    cache = nextCache;
    fs.writeFileSync(resolved, JSON.stringify(cache, null, 2));
  }

  function getVideos() {
    return cache.videos;
  }

  function saveVideos(videos) {
    persist({ videos });
    return cache.videos;
  }

  function upsertVideos(newVideos) {
    const byId = new Map(cache.videos.map((video) => [video.id, video]));
    newVideos.forEach((video) => {
      byId.set(video.id, { ...byId.get(video.id), ...video });
    });
    const merged = Array.from(byId.values()).sort(
      (a, b) => new Date(b.createdAt || 0).getTime() - new Date(a.createdAt || 0).getTime()
    );
    saveVideos(merged);
    return merged;
  }

  function findVideoById(id) {
    return cache.videos.find((video) => video.id === id);
  }

  return {
    load: () => {
      cache = loadFromDisk(resolved);
      return cache;
    },
    getVideos,
    saveVideos,
    upsertVideos,
    findVideoById,
    filePath: resolved,
  };
}

module.exports = {
  createDataStore,
};
