"""
Audio Converter API (starter)

Run:
    pip install -r requirements.txt
    (ffmpeg must be installed and on PATH)
    API_KEY=mysecret uvicorn main:app --reload

Usage:
    curl -X POST localhost:8000/convert \
      -H "X-API-Key: mysecret" -H "Content-Type: application/json" \
      -d '{"url": "https://...", "format": "mp3"}'
    curl localhost:8000/jobs/<id> -H "X-API-Key: mysecret"
    curl -OJ localhost:8000/download/<id> -H "X-API-Key: mysecret"
"""
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import yt_dlp
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

API_KEY = os.environ.get("API_KEY", "")  # empty = no auth (fine for local testing)
REQUIRE_API_KEY = os.environ.get("REQUIRE_API_KEY", "").lower() in {"1", "true", "yes"}
DATA_DIR = Path(os.environ.get("DATA_DIR", "./downloads"))
MAX_DURATION = int(os.environ.get("MAX_DURATION", 3600))  # seconds
FILE_TTL = int(os.environ.get("FILE_TTL", 1800))  # delete files after 30 min
CORS_ORIGINS = [origin.strip() for origin in os.environ.get("CORS_ORIGINS", "*").split(",") if origin.strip()]

if REQUIRE_API_KEY and not API_KEY:
    raise RuntimeError("API_KEY must be configured when REQUIRE_API_KEY is enabled")

DATA_DIR.mkdir(parents=True, exist_ok=True)
jobs: dict[str, dict] = {}  # in-memory; use Redis/DB for production
jobs_lock = threading.RLock()

app = FastAPI(title="Audio Converter API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home():
    return (Path(__file__).parent / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok"}


def check_key(x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(401, "Invalid API key")


class ConvertRequest(BaseModel):
    url: str
    format: Literal["mp3", "m4a", "opus", "wav"] = "mp3"


def run_job(job_id: str, url: str, fmt: str):
    with jobs_lock:
        job = jobs[job_id]
    try:
        job["status"] = "processing"
        base_opts = {"quiet": True, "noplaylist": True}

        # Check duration before downloading anything
        with yt_dlp.YoutubeDL(base_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if (info.get("duration") or 0) > MAX_DURATION:
            raise ValueError(f"Media longer than {MAX_DURATION}s limit")
        job["title"] = info.get("title", "audio")

        opts = {
            **base_opts,
            "format": "bestaudio/best",
            "outtmpl": str(DATA_DIR / f"{job_id}.%(ext)s"),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": fmt,
                    "preferredquality": "192",
                }
            ],
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])

        job["file"] = str(DATA_DIR / f"{job_id}.{fmt}")
        job["status"] = "done"
    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)[:300]


@app.post("/convert", dependencies=[Depends(check_key)])
def convert(req: ConvertRequest, bg: BackgroundTasks):
    if urlparse(req.url).scheme not in ("http", "https"):
        raise HTTPException(400, "URL must be http(s)")
    job_id = uuid.uuid4().hex
    with jobs_lock:
        jobs[job_id] = {"status": "queued", "created": time.time(), "format": req.format}
    bg.add_task(run_job, job_id, req.url, req.format)
    return {"job_id": job_id, "status": "queued"}


@app.get("/jobs/{job_id}", dependencies=[Depends(check_key)])
def job_status(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    with jobs_lock:
        return {k: v for k, v in job.items() if k != "file"}


@app.get("/download/{job_id}", dependencies=[Depends(check_key)])
def download(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
    if not job or job["status"] != "done" or not Path(job["file"]).exists():
        raise HTTPException(404, "File not ready or expired")
    name = "".join(c for c in job.get("title", "audio") if c.isalnum() or c in " -_")[:80]
    return FileResponse(job["file"], filename=f"{name.strip() or 'audio'}.{job['format']}")


def cleanup_expired_jobs(now: float | None = None):
    now = time.time() if now is None else now
    with jobs_lock:
        for jid, job in list(jobs.items()):
            if job["status"] not in ("done", "failed"):
                continue
            if now - job["created"] > FILE_TTL:
                f = job.get("file")
                if f and Path(f).exists():
                    Path(f).unlink(missing_ok=True)
                jobs.pop(jid, None)


def cleanup_loop():
    while True:
        cleanup_expired_jobs()
        time.sleep(60)


threading.Thread(target=cleanup_loop, daemon=True).start()
