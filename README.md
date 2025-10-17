# Looped – Local Development

This workspace hosts the three services that power Looped, the AI pipeline that turns PDFs into short-form study clips. Run the FastAPI generator, the Express bridge, and the Next.js frontend together to get the full upload → generate → feed loop working locally.

## Prerequisites

- Node.js 18+
- Python 3.10+ with `pip`
- FFmpeg available on your `PATH` (required by MoviePy)

## Environment Variables

Create the following files to configure local URLs and credentials:

- `backend/.env`
  ```env
  PORT=5001
  AI_SERVICE_URL=http://127.0.0.1:8000/generate_video
  SERVER_PUBLIC_URL=http://localhost:5001
  ```
- `ai_service/.env` (optional, only needed if you want to use OpenAI)
  ```env
  OPENAI_API_KEY=sk-...
  OPENAI_MODEL=gpt-4o-mini
  ```
- `tiktutor/.env.local`
  ```env
  NEXT_PUBLIC_SERVER_URL=http://localhost:5001
  # or VITE_SERVER_URL=http://localhost:5001 (supported fallback)
  ```

## Install Dependencies

```bash
# Python AI service
cd ai_service
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Node backend
cd ../backend
npm install

# Frontend
cd ../tiktutor
npm install
```

## Run the Services

Start each service in its own terminal tab:

```bash
# 1. FastAPI generator (port 8000)
cd ai_service
source .venv/bin/activate
uvicorn aiGenerator:app --host 0.0.0.0 --port 8000 --reload

# 2. Express bridge (port 5001)
cd backend
npm run dev

# 3. Next.js frontend (port 3000)
cd tiktutor
npm run dev
```

## End-to-End Flow

1. Upload a PDF from the **Upload** page (`http://localhost:3000/upload`).
2. The frontend posts the file to `http://localhost:5001/api/upload`.
3. Express forwards the file to the FastAPI generator running at `http://127.0.0.1:8000/generate_video`.
4. FastAPI parses the PDF, crafts a script, synthesizes audio, renders a vertical MP4, and returns metadata.
5. Express copies the MP4 into `backend/videos`, stores metadata in `backend/data/videos.json`, and responds to the frontend.
6. The Upload page shows the freshly generated clip instantly; the Feed page pulls from `/api/feed` to display the growing library.

Videos are served statically from `http://localhost:5001/videos/<clip-id>.mp4`. Each clip entry includes the script, summary, topic, and generated quiz metadata so the feed cards remain rich.

