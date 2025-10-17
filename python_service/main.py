import os
import re
import tempfile
from datetime import datetime
from typing import List
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

try:
    from PyPDF2 import PdfReader
except ImportError:  # pragma: no cover - handled during runtime if dependency missing
    PdfReader = None  # type: ignore[assignment]

STOCK_CLIPS = [
    "https://storage.googleapis.com/gtv-videos-bucket/sample/ForBiggerJoyrides.mp4",
    "https://storage.googleapis.com/gtv-videos-bucket/sample/ForBiggerFun.mp4",
    "https://storage.googleapis.com/gtv-videos-bucket/sample/ForBiggerEscapes.mp4",
    "https://storage.googleapis.com/gtv-videos-bucket/sample/ForBiggerBlazes.mp4",
    "https://storage.googleapis.com/gtv-videos-bucket/sample/ForBiggerMeltdowns.mp4",
]


class VideoPayload(BaseModel):
    id: str
    title: str
    topic: str
    summary: str
    script: str
    key_points: List[str] = Field(default_factory=list)
    duration: int
    filepath: str
    createdAt: str


class GenerateResponse(BaseModel):
    videos: List[VideoPayload]


app = FastAPI(title="Looped Video Generator", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/generate_videos", response_model=GenerateResponse)
async def generate_videos(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Upload requires a filename.")

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    suffix = os.path.splitext(file.filename)[1].lower() or ".tmp"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(contents)
        tmp_path = tmp.name

    try:
        document_text = extract_text(tmp_path, file.content_type or "")
    finally:
        os.unlink(tmp_path)

    if not document_text.strip():
        raise HTTPException(status_code=400, detail="Unable to extract text from upload.")

    topic_chunks = chunk_text(document_text)
    videos = []

    for index, chunk in enumerate(topic_chunks):
        video_topic = infer_topic(chunk)
        title = craft_title(chunk, index)
        summary = craft_summary(chunk)
        key_points = derive_key_points(chunk)
        script = craft_script(title, summary, key_points)
        stock_clip = STOCK_CLIPS[index % len(STOCK_CLIPS)]

        videos.append(
            VideoPayload(
                id=f"clip-{uuid4().hex[:8]}",
                title=title,
                topic=video_topic,
                summary=summary,
                script=script,
                key_points=key_points,
                duration=34,
                filepath=stock_clip,
                createdAt=datetime.utcnow().isoformat() + "Z",
            )
        )

    return GenerateResponse(videos=videos[:6])


def extract_text(path: str, mime: str) -> str:
    if path.lower().endswith(".pdf") or mime == "application/pdf":
        if not PdfReader:
            raise HTTPException(
                status_code=500,
                detail="PDF support unavailable. Install PyPDF2 in the python_service environment.",
            )
        reader = PdfReader(path)
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages)

    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            return handle.read()
    except UnicodeDecodeError:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8", errors="ignore")


def chunk_text(text: str, target_words: int = 170) -> List[str]:
    paragraphs = [para.strip() for para in text.split("\n") if para.strip()]
    if not paragraphs:
        paragraphs = [text]

    chunks: List[str] = []
    current: List[str] = []
    word_count = 0

    for paragraph in paragraphs:
        words = paragraph.split()
        if word_count + len(words) > target_words and current:
            chunks.append(" ".join(current))
            current = [paragraph]
            word_count = len(words)
        else:
            current.append(paragraph)
            word_count += len(words)

    if current:
        chunks.append(" ".join(current))

    return chunks[:6]


def infer_topic(chunk: str) -> str:
    keywords = {
        "physics": ["force", "velocity", "acceleration", "energy", "motion", "gravity", "kinematics"],
        "calculus": ["derivative", "integral", "limit", "differential", "slope", "chain rule"],
        "biology": ["cell", "photosynthesis", "enzyme", "dna", "protein", "organism"],
        "chemistry": ["molecule", "reaction", "bond", "atomic", "stoichiometry"],
        "economics": ["market", "supply", "demand", "inflation", "economy", "price"],
        "history": ["revolution", "empire", "war", "historical", "decade", "century"],
        "computer science": ["algorithm", "data", "complexity", "runtime", "memory", "function"],
    }

    lowered = chunk.lower()
    for topic, terms in keywords.items():
        if any(term in lowered for term in terms):
            return topic.title()

    return "General Studies"


def craft_title(chunk: str, index: int) -> str:
    sentences = split_sentences(chunk)
    if sentences:
        primary = sentences[0]
    else:
        primary = chunk.strip()
    primary = primary.replace(":", " —")
    if len(primary) > 70:
        primary = primary[:67] + "…"
    return primary or f"Learning Clip {index + 1}"


def craft_summary(chunk: str) -> str:
    sentences = split_sentences(chunk)
    if sentences:

        summary = sentences[0]
    else:
        summary = chunk[:160]
    return summary.strip()


def derive_key_points(chunk: str) -> List[str]:
    sentences = split_sentences(chunk)
    key_sentences = sentences[:3] if sentences else [chunk]
    condensed: List[str] = []
    for sentence in key_sentences:
        cleaned = re.sub(r"\s+", " ", sentence).strip()
        if cleaned:
            condensed.append(cleaned)
    return condensed or ["Revisit this concept to reinforce mastery."]


def craft_script(title: str, summary: str, key_points: List[str]) -> str:
    hook = f"Hook: {title}"
    explainer = "Explain: " + " ".join(key_points[:-1] or key_points)
    takeaway = f"Takeaway: {key_points[-1]}" if key_points else summary
    prompt = "Call to action: Test yourself right after watching."
    return " ".join([hook, explainer, takeaway, prompt])


def split_sentences(text: str) -> List[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return [part.strip() for part in parts if part.strip()]


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "looped-generator", "version": "0.2.0"}


