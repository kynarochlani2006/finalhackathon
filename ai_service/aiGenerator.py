import math
import os
import re
import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path
from typing import List, Optional
from uuid import uuid4

import numpy as np
import requests
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from gtts import gTTS
from moviepy.audio.AudioClip import AudioArrayClip
from moviepy.audio.io.AudioFileClip import AudioFileClip
from moviepy.editor import (
    ColorClip,
    CompositeVideoClip,
    ImageClip,
    TextClip,
    vfx,
)
from moviepy.video.VideoClip import VideoClip
from openai import OpenAI
from PIL import Image
from pydantic import BaseModel

try:
    from PyPDF2 import PdfReader
except ImportError:  # pragma: no cover
    PdfReader = None  # type: ignore

load_dotenv()

if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.Resampling.LANCZOS  # Pillow >= 10 compatibility

BASE_DIR = Path(__file__).resolve().parent
VIDEO_OUTPUT_DIR = Path(os.getenv("VIDEO_OUTPUT_DIR", BASE_DIR / "videos")).resolve()
AUDIO_OUTPUT_DIR = Path(os.getenv("AUDIO_OUTPUT_DIR", BASE_DIR / "audio")).resolve()

VIDEO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
MAX_TOKENS = int(os.getenv("OPENAI_MAX_TOKENS", "320"))

LEARNLOOP_ROOT = Path(
    os.getenv("LEARNLOOP_ROOT", Path(__file__).resolve().parents[1] / "learnloop_s2v")
)

# NEW: store raw PDFs for the learnloop pipeline
UPLOAD_ROOT = Path(
    os.getenv("LEARNLOOP_UPLOAD_DIR", LEARNLOOP_ROOT / "runs")
).resolve()
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)

FAL_IMAGE_ENDPOINT = os.getenv(
    "FAL_IMAGE_ENDPOINT", "https://api.fal.ai/v1/run/text-to-image"
)


generate_series = None  # type: ignore
if LEARNLOOP_ROOT.exists():
    src_path = LEARNLOOP_ROOT / "src"
    if src_path.exists():
        sys.path.insert(0, str(src_path))
        try:  # pragma: no cover
            from stages.gen_script import generate_series as _generate_series  # type: ignore

            generate_series = _generate_series
        except Exception as exc:  # pragma: no cover
            print(f"[aiGenerator] Failed to import learnloop pipeline: {exc}")
else:
    print(
        "[aiGenerator] learnloop_s2v directory not found. Set LEARNLOOP_ROOT env var to use custom pipeline."
    )

def fal_headers() -> dict:
    key = os.getenv("FAL_KEY")
    if not key:
        raise RuntimeError("FAL_KEY environment variable is not set.")
    return {"Authorization": f"Key {key}", "Content-Type": "application/json"}


def request_fal_image(prompt: str) -> str:
    try:
        response = requests.post(
            FAL_IMAGE_ENDPOINT,
            headers=fal_headers(),
            json={"prompt": prompt},
            timeout=180,
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        raise RuntimeError(f"FAL request failed: {exc}") from exc

    candidates = [
        payload.get("image_url"),
        payload.get("output", {}).get("image") if isinstance(payload.get("output"), dict) else None,
    ]
    if "images" in payload and isinstance(payload["images"], list):
        candidates.extend(payload["images"])

    for item in candidates:
        if isinstance(item, dict):
            url = item.get("url")
        else:
            url = item
        if isinstance(url, str) and url.startswith("http"):
            return url

    raise RuntimeError("FAL response missing image URL.")


def download_file(url: str, destination: Path):
    response = requests.get(url, stream=True, timeout=180)
    response.raise_for_status()
    with destination.open("wb") as handle:
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                handle.write(chunk)
    return destination


def build_ken_burns_clip(image_path: Path, duration: float) -> CompositeVideoClip:
    base = ImageClip(str(image_path)).set_duration(duration)
    target_size = (1080, 1920)
    scale = max(target_size[0] / base.w, target_size[1] / base.h) * 1.1
    scaled = base.resize(scale)

    def position_at(t: float):
        if duration <= 0:
            return ("center", "center")
        progress = max(0.0, min(t / duration, 1.0))
        shift_x = (scaled.w - target_size[0]) * -0.5 * progress
        shift_y = (scaled.h - target_size[1]) * 0.5 * (progress - 0.5)
        return (shift_x, shift_y)

    animated = scaled.set_position(position_at)
    return CompositeVideoClip([animated], size=target_size)


def build_visual_background(topic: str, summary: str, duration: float, clip_id: str):
    prompt = (
        f"Cinematic vertical background for a study reel about {topic}. "
        f"Use modern, high-energy lighting, abstract educational motifs, and vibrant colors. "
        f"Context: {summary[:200]}"
    )
    temp_image = VIDEO_OUTPUT_DIR / f"{clip_id}_bg.jpg"
    try:
        image_url = request_fal_image(prompt)
        download_file(image_url, temp_image)
        return build_ken_burns_clip(temp_image, duration)
    except Exception as exc:
        print(f"[aiGenerator] FAL background failed, using gradient fallback: {exc}")
        traceback.print_exc()
        base = ColorClip((1080, 1920), color=(18, 12, 28)).set_duration(duration)
        accent = ColorClip((1080, 1920), color=(255, 107, 0)).set_opacity(0.22).set_duration(duration)
        return CompositeVideoClip([base, accent.set_position(("center", "center"))], size=(1080, 1920))


class GenerationResponse(BaseModel):
    id: str
    title: str
    summary: str
    script: str
    key_points: List[str]
    topic: str
    duration: float
    video_path: str
    createdAt: str


app = FastAPI(title="Looped AI Generator", version="1.0.0")

default_allowed = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
configured_allowed = [
    origin.strip()
    for origin in os.getenv("AI_SERVICE_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
allowed_origins = configured_allowed or default_allowed

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)


@app.get("/healthz")
def healthz():
    return {
        "ok": True,
        "service": "looped-ai-generator",
        "version": app.version,
        "video_output": str(VIDEO_OUTPUT_DIR),
    }


@app.post("/generate_video", response_model=GenerationResponse)
async def generate_video(file: UploadFile = File(...)):
    request_id = uuid4().hex[:8]
    print(f"[generate_video] ({request_id}) received file: {file.filename}")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required.")

    suffix = Path(file.filename).suffix or ".tmp"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        contents = await file.read()
        tmp.write(contents)
        temp_path = Path(tmp.name)

    # Persist the original upload for the learnloop pipeline
    try:
        dest_dir = UPLOAD_ROOT / f"{Path(file.filename).stem}_{uuid4().hex[:6]}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = dest_dir / "source.pdf"
        pdf_path.write_bytes(contents)
    except Exception as exc:  # pragma: no cover
        print(f"[aiGenerator] Failed to persist source PDF for learnloop: {exc}")

    try:
        text = extract_text(temp_path, file.content_type or "")
    finally:
        temp_path.unlink(missing_ok=True)

    if not text.strip():
        raise HTTPException(status_code=400, detail="Unable to extract text from the file.")

    print(f"[generate_video] ({request_id}) extracted {len(text)} characters of text")
    summary = craft_summary(text)
    topic = infer_topic(text)
    key_points = derive_key_points(text)
    script = craft_script(topic, summary, key_points, text)
    print(f"[generate_video] ({request_id}) derived topic '{topic}' with {len(key_points)} key points")

    if generate_series:
        try:
            script_count = max(1, int(os.getenv("LEARNLOOP_SCRIPT_COUNT", "1")))
            learnloop_model = os.getenv("LEARNLOOP_MODEL", "gpt-5")
            series = generate_series(user_prompt=text, count=script_count, model=learnloop_model)
            series_scripts = [s for s in (series or {}).get("scripts", []) if s]
            if series_scripts:
                script = series_scripts[0]
                summary = craft_summary(script)
                key_points = derive_key_points(script)
            series_topic = (series or {}).get("topic")
            if isinstance(series_topic, str) and series_topic.strip():
                topic = series_topic.strip()
        except Exception as exc:  # pragma: no cover
            print(f"[aiGenerator] learnloop pipeline failed, using fallback script: {exc}")
    clip_id = f"clip-{uuid4().hex[:8]}"

    title = craft_title(summary, topic)
    audio_path = synthesize_audio(script, clip_id)
    print(f"[generate_video] ({request_id}) synthesized audio at {audio_path}")
    video_path, duration = render_video(
        script=script,
        audio_path=audio_path,
        clip_id=clip_id,
        title=title,
        topic=topic,
        summary=summary,
    )
    print(f"[generate_video] ({request_id}) rendered video at {video_path} ({duration:.2f}s)")

    return GenerationResponse(
        id=clip_id,
        title=title,
        summary=summary,
        script=script,
        key_points=key_points,
        topic=topic,
        duration=duration,
        video_path=str(video_path),
        createdAt=datetime.utcnow().isoformat() + "Z",
    )


def extract_text(path: Path, mime: str) -> str:
    if path.suffix.lower() == ".pdf" or mime == "application/pdf":
        if PdfReader is None:
            raise HTTPException(
                status_code=500,
                detail="PyPDF2 is required to parse PDF files. Install dependencies inside the AI service.",
            )
        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages)

    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_bytes().decode("utf-8", errors="ignore")


def craft_summary(text: str) -> str:
    sentences = split_sentences(text)
    if sentences:
        return sentences[0][:220]
    return text[:220]


def craft_title(summary: str, topic: str) -> str:
    base = summary if summary else topic
    cleaned = base.replace(":", " —").strip()
    if len(cleaned) > 60:
        cleaned = cleaned[:57] + "…"
    return cleaned or f"{topic} Insight"


def infer_topic(text: str) -> str:
    keywords = {
        "Physics": ["force", "velocity", "acceleration", "energy", "motion", "gravity"],
        "Calculus": ["derivative", "integral", "limit", "gradient", "function", "slope"],
        "Biology": ["cell", "organism", "photosynthesis", "enzyme", "protein", "dna"],
        "Chemistry": ["reaction", "molecule", "bond", "stoichiometry", "acid", "base"],
        "Economics": ["supply", "demand", "market", "inflation", "economy"],
        "History": ["revolution", "empire", "war", "treaty", "king", "dynasty"],
        "Computer Science": ["algorithm", "data", "complexity", "runtime", "graph", "network"],
    }
    lowered = text.lower()
    for topic, terms in keywords.items():
        if any(term in lowered for term in terms):
            return topic
    return "General Studies"


def derive_key_points(text: str) -> List[str]:
    sentences = split_sentences(text)
    points = []
    for sentence in sentences[:3]:
        cleaned = re.sub(r"\s+", " ", sentence).strip()
        if cleaned:
            points.append(cleaned)
    if not points:
        points.append(text[:160])
    return points


def craft_script(topic: str, summary: str, key_points: List[str], full_text: str) -> str:
    api_key = os.getenv("OPENAI_API_KEY")
    prompt = (
        "Write a concise, 60-second educational voiceover script for a vertical study video.\n"
        f"Topic: {topic}\n"
        f"Summary: {summary}\n"
        f"Key points: {', '.join(key_points)}\n"
        "Structure it with a hook, an explanation, and a practical takeaway. Keep sentences short and energetic.\n"
    )

    if api_key:
        try:
            client = OpenAI(api_key=api_key)
            result = client.responses.create(
                model=OPENAI_MODEL,
                input=prompt,
                max_output_tokens=MAX_TOKENS,
            )
            text = result.output[0].content[0].text.strip()
            if text:
                return text
        except Exception as exc:  # pragma: no cover
            print("[aiGenerator] OpenAI request failed, using fallback script:", exc)

    hook = f"Let's unlock {topic.lower()} in under a minute."
    explain = key_points[0] if key_points else summary
    takeaway = "Pause and rewind until the concept sticks—learning loops build mastery."
    return f"{hook} {explain} {takeaway}"


def synthesize_audio(script: str, clip_id: str) -> Path:
    audio_path = AUDIO_OUTPUT_DIR / f"{clip_id}.mp3"
    try:
        tts = gTTS(text=script, lang="en", slow=False)
        tts.save(str(audio_path))
        return audio_path
    except Exception as exc:  # pragma: no cover
        print("[aiGenerator] gTTS failed, using silence fallback:", exc)
        return fallback_audio(script, clip_id)


def fallback_audio(script: str, clip_id: str) -> Path:
    words = max(len(script.split()), 1)
    duration = min(65, max(18, words * 0.6))
    sample_rate = 44100
    samples = int(duration * sample_rate)
    waveform = np.zeros((samples, 1), dtype=np.float32)
    clip = AudioArrayClip(waveform, fps=sample_rate)

    audio_path = AUDIO_OUTPUT_DIR / f"{clip_id}_fallback.wav"
    clip.write_audiofile(str(audio_path), fps=sample_rate, nbytes=2, codec="pcm_s16le")
    clip.close()
    return audio_path


def build_gradient_overlay(duration: float) -> VideoClip:
    width, height = 1080, 1920

    def make_frame(_t):
        gradient = np.zeros((height, width, 3), dtype=np.uint8)
        for y in range(height):
            blend = int(30 + 110 * (y / height))
            gradient[y, :, 0] = min(255, blend)
            gradient[y, :, 1] = min(255, blend // 2)
            gradient[y, :, 2] = min(255, blend // 3)
        return gradient

    return VideoClip(make_frame, duration=duration).set_opacity(0.35)


def build_vignette_overlay(duration: float) -> VideoClip:
    width, height = 1080, 1920
    Y, X = np.ogrid[:height, :width]
    center_x, center_y = width / 2, height / 2
    distance = np.sqrt((X - center_x) ** 2 + (Y - center_y) ** 2)
    max_distance = np.sqrt(center_x**2 + center_y**2)
    mask = (distance / max_distance) ** 1.8

    def make_frame(_t):
        intensity = (mask * 220).astype(np.uint8)
        return np.stack([intensity] * 3, axis=2)

    return VideoClip(make_frame, duration=duration).set_opacity(0.55)


def safe_text_clip(
    text: str,
    fontsize: int,
    color: str,
    *,
    font: Optional[str] = None,
    stroke_color: Optional[str] = None,
    stroke_width: float = 0,
    method: str = "caption",
    size: Optional[tuple] = None,
    align: str = "center",
):
    try:
        return TextClip(
            txt=text,
            fontsize=fontsize,
            color=color,
            font=font,
            stroke_color=stroke_color,
            stroke_width=stroke_width,
            method=method,
            size=size,
            align=align,
        )
    except Exception as exc:
        print(f"[aiGenerator] TextClip failed ({text[:40]}): {exc}")
        traceback.print_exc()
        return None


def create_branding_layers(title: str, topic: str, duration: float):
    layers = []

    header_bar = ColorClip((1080, 220), color=(10, 10, 16)).set_opacity(0.72)
    layers.append(header_bar.set_duration(duration).set_position(("center", 0)))

    brand = safe_text_clip(
        "Looped Learning",
        fontsize=60,
        color="white",
        font="Helvetica-Bold",
        stroke_color="#FF6B00",
        stroke_width=1.2,
        method="label",
    )
    if brand:
        layers.append(brand.set_duration(duration).set_position(("center", 34)))

    topic_chip = safe_text_clip(
        topic.upper(),
        fontsize=34,
        color="#FF6B00",
        font="Helvetica-Bold",
        method="label",
    )
    if topic_chip:
        layers.append(topic_chip.set_duration(duration).set_position(("center", 122)))

    title_block = safe_text_clip(
        title,
        fontsize=58,
        color="white",
        font="Helvetica-Bold",
        stroke_color="black",
        stroke_width=2.5,
        method="caption",
        size=(900, None),
    )
    if title_block:
        layers.append(
            title_block.set_duration(duration)
            .set_position(("center", 280))
            .margin(top=20, opacity=0)
        )
    return layers


def create_caption_layers(script: str, duration: float):
    sentences = split_sentences(script)
    if not sentences:
        sentences = [script]

    total = len(sentences)
    step = duration / max(total, 1)
    clips = []

    for index, sentence in enumerate(sentences):
        text = sentence.strip()
        if not text:
            continue
        start = step * index
        panel = ColorClip((1000, 180), color=(8, 8, 12)).set_opacity(0.58)
        panel = panel.set_start(start).set_duration(
            min(step + 0.6, duration - start + 0.3)
        ).set_position(("center", 1230))
        clips.append(panel)
        caption = safe_text_clip(
            text,
            fontsize=40,
            color="white",
            font="Helvetica",
            stroke_color="black",
            stroke_width=2.0,
            method="caption",
            size=(960, None),
        )
        if caption:
            clips.append(
                caption.set_start(start)
                .set_duration(min(step + 0.6, duration - start + 0.3))
                .set_position(("center", 1290))
                .crossfadein(0.2)
                .crossfadeout(0.2)
            )
    return clips


def render_video(
    script: str,
    audio_path: Path,
    clip_id: str,
    *,
    title: str,
    topic: str,
    summary: str,
):
    audio_clip = AudioFileClip(str(audio_path))
    duration = max(audio_clip.duration, 18)

    background = build_visual_background(topic, summary, duration, clip_id)
    overlays = [
        background.set_position(("center", "center")),
        build_gradient_overlay(duration).set_position(("center", "center")),
        build_vignette_overlay(duration).set_position(("center", "center")),
    ]
    overlays.extend(create_branding_layers(title, topic, duration))
    overlays.extend(create_caption_layers(script, duration))

    video = CompositeVideoClip(overlays, size=(1080, 1920)).set_audio(audio_clip)
    video = video.fadein(0.6).fadeout(0.6)

    output_path = VIDEO_OUTPUT_DIR / f"{clip_id}.mp4"
    try:
        video.write_videofile(
            str(output_path),
            fps=24,
            codec="libx264",
            audio_codec="aac",
            verbose=False,
            logger=None,
        )
    finally:
        video.close()
        audio_clip.close()
        try:
            background.close()
        except Exception:
            pass
    return output_path, duration


def split_sentences(text: str) -> List[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return [part.strip() for part in parts if part.strip()]
