import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from gtts import gTTS
from moviepy.audio.AudioClip import AudioArrayClip
from moviepy.audio.io.AudioFileClip import AudioFileClip
from moviepy.editor import ColorClip
import numpy as np
from openai import OpenAI
from pydantic import BaseModel, Field

try:
    from PyPDF2 import PdfReader
except ImportError:  # pragma: no cover
    PdfReader = None  # type: ignore

BASE_DIR = Path(__file__).resolve().parents[1]
VIDEO_OUTPUT_DIR = Path(os.getenv("VIDEO_OUTPUT_DIR", BASE_DIR / "videos")).resolve()
AUDIO_OUTPUT_DIR = Path(os.getenv("AUDIO_OUTPUT_DIR", VIDEO_OUTPUT_DIR / "audio")).resolve()

VIDEO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
MAX_CLIPS = int(os.getenv("MAX_GENERATED_CLIPS", "4"))


class GeneratedVideo(BaseModel):
    id: str
    title: str
    topic: str
    summary: str
    script: str
    key_points: List[str] = Field(default_factory=list)
    duration: float
    filepath: str
    localPath: str
    createdAt: str


class GenerateResponse(BaseModel):
    videos: List[GeneratedVideo]


app = FastAPI(title="Looped AI Generator", version="0.3.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
def healthz():
    return {
        "ok": True,
        "service": "looped-ai-generator",
        "version": app.version,
        "outputDir": str(VIDEO_OUTPUT_DIR),
    }


@app.post("/generate_videos", response_model=GenerateResponse)
async def generate_videos(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    suffix = Path(file.filename).suffix or ".tmp"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        contents = await file.read()
        if not contents:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        tmp.write(contents)
        tmp_path = Path(tmp.name)

    try:
        extracted_text = extract_text(tmp_path, file.content_type or "")
    finally:
        tmp_path.unlink(missing_ok=True)

    if not extracted_text.strip():
        raise HTTPException(status_code=400, detail="Unable to extract readable text from upload.")

    topic_chunks = chunk_text(extracted_text)[:MAX_CLIPS]
    generated: List[GeneratedVideo] = []

    for index, chunk in enumerate(topic_chunks):
        clip_id = f"clip-{uuid4().hex[:8]}"
        topic = infer_topic(chunk)
        summary = craft_summary(chunk)
        key_points = derive_key_points(chunk)
        script = build_script(topic, summary, key_points, chunk)
        audio_path = synthesize_audio(script, clip_id)
        video_path, duration = render_video(audio_path, index, clip_id)

        generated.append(
            GeneratedVideo(
                id=clip_id,
                title=craft_title(summary, topic, index),
                topic=topic,
                summary=summary,
                script=script,
                key_points=key_points,
                duration=duration,
                filepath=str(video_path),
                localPath=str(video_path),
                createdAt=datetime.utcnow().isoformat() + "Z",
            )
        )

    return GenerateResponse(videos=generated)


def extract_text(path: Path, mime: str) -> str:
    if path.suffix.lower() == ".pdf" or mime == "application/pdf":
        if PdfReader is None:
            raise HTTPException(status_code=500, detail="PyPDF2 is required to parse PDF files.")
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages)

    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_bytes().decode("utf-8", errors="ignore")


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

    return chunks


def infer_topic(chunk: str) -> str:
    keywords = {
        "Physics": ["force", "velocity", "acceleration", "energy", "motion", "gravity"],
        "Calculus": ["derivative", "integral", "limit", "differential", "slope", "chain rule"],
        "Biology": ["cell", "photosynthesis", "enzyme", "dna", "protein", "organism"],
        "Economics": ["market", "supply", "demand", "inflation", "economy", "price"],
        "History": ["revolution", "empire", "war", "historical", "decade", "century"],
        "Computer Science": ["algorithm", "data", "complexity", "runtime", "memory", "function"],
    }

    lowered = chunk.lower()
    for topic, terms in keywords.items():
        if any(term in lowered for term in terms):
            return topic

    return "General Studies"


def craft_summary(chunk: str) -> str:
    sentences = split_sentences(chunk)
    if sentences:
        summary = sentences[0]
    else:
        summary = chunk.strip().split(". ")[0]
    return summary.strip()


def derive_key_points(chunk: str) -> List[str]:
    sentences = split_sentences(chunk)
    condensed = []
    for sentence in sentences[:3]:
        cleaned = re.sub(r"\s+", " ", sentence).strip()
        if cleaned:
            condensed.append(cleaned)
    if not condensed:
        condensed.append(chunk.strip()[:120])
    return condensed


def craft_title(summary: str, topic: str, index: int) -> str:
    base = summary if summary else f"{topic} insight"
    sanitized = base.replace(":", " —").strip()
    if len(sanitized) > 70:
        sanitized = sanitized[:67] + "…"
    return sanitized or f"{topic} Concept {index + 1}"


def build_script(topic: str, summary: str, key_points: List[str], chunk: str) -> str:
    prompt = (
        "You are a study coach. Write a concise 18-22 second educational script for a vertical video.\n"
        f"Topic: {topic}\n"
        f"Summary: {summary}\n"
        f"Key points: {', '.join(key_points)}\n"
        "Format it as 3 short sentences with an engaging hook, explanation, and actionable takeaway.\n"
        "Keep language tight, energetic, and supportive for learners reviewing quickly."
    )

    api_key = os.getenv("OPENAI_API_KEY")
    if api_key:
        try:
            client = OpenAI(api_key=api_key)
            response = client.responses.create(
                model=OPENAI_MODEL,
                input=prompt,
                max_output_tokens=220,
            )
            script = response.output[0].content[0].text.strip()
            if script:
                return script
        except Exception as exc:  # pragma: no cover - network fallback
            print("[aiGenerator] OpenAI request failed, falling back to heuristic:", exc)

    # fallback script
    hook = f"Quick refresher: {summary}"
    explain = key_points[1] if len(key_points) > 1 else chunk[:140].strip()
    takeaway = key_points[2] if len(key_points) > 2 else "Keep practicing and loop the concept until it sticks."
    return f"{hook}. {explain}. {takeaway}."


def synthesize_audio(script: str, clip_id: str) -> Path:
    audio_path = AUDIO_OUTPUT_DIR / f"{clip_id}.mp3"

    try:
        tts = gTTS(text=script, lang="en", slow=False)
        tts.save(str(audio_path))
        return audio_path
    except Exception as exc:  # pragma: no cover - gTTS may fail without network
        print("[aiGenerator] gTTS failed, generating synthetic filler audio:", exc)
        return generate_silence_audio(script, clip_id)


def generate_silence_audio(script: str, clip_id: str) -> Path:
    words = max(len(script.split()), 1)
    duration = min(28, max(14, words * 0.6))
    fps = 44100
    total_samples = int(duration * fps)
    waveform = np.zeros((total_samples, 1), dtype=np.float32)
    audio_clip = AudioArrayClip(waveform, fps=fps)

    audio_path = AUDIO_OUTPUT_DIR / f"{clip_id}_fallback.wav"
    audio_clip.write_audiofile(str(audio_path), fps=fps, nbytes=2, codec="pcm_s16le")
    audio_clip.close()
    return audio_path


def render_video(audio_path: Path, index: int, clip_id: str):
    audio_clip = AudioFileClip(str(audio_path))
    duration = max(audio_clip.duration, 5)

    palette = [
        (15, 15, 15),
        (255, 107, 0),
        (124, 58, 237),
        (34, 211, 238),
        (15, 118, 110),
    ]
    color = palette[index % len(palette)]

    video_clip = ColorClip(size=(720, 1280), color=color).set_duration(duration)
    video_clip = video_clip.set_audio(audio_clip)

    output_filename = f"{clip_id}.mp4"
    output_path = VIDEO_OUTPUT_DIR / output_filename

    video_clip.write_videofile(
        str(output_path),
        fps=24,
        codec="libx264",
        audio_codec="aac",
        verbose=False,
        logger=None,
    )

    video_clip.close()
    audio_clip.close()

    return output_path, duration


def split_sentences(text: str) -> List[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return [part.strip() for part in parts if part.strip()]
