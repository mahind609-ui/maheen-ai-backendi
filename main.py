
import os
import uuid
import shutil
import zipfile
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, Form, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

app = FastAPI(title="MAHEEN AI MUSIC SPLITTER PRO")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Production mein apne app domain tak limit karna
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

BASE = Path("/tmp/maheen_ai_jobs")
BASE.mkdir(parents=True, exist_ok=True)

jobs = {}

ALLOWED = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac"}
MAX_SIZE = 100 * 1024 * 1024  # 100 MB


@app.get("/")
def home():
    return {
        "app": "MAHEEN AI MUSIC SPLITTER PRO",
        "status": "online"
    }


@app.get("/health")
def health():
    return {"status": "ok"}


def run_separation(job_id, input_path, mode, work_dir):
    try:
        jobs[job_id]["status"] = "processing"

        output_dir = work_dir / "output"
        output_dir.mkdir(exist_ok=True)

        if mode == "2":
            model = "htdemucs"
            extra = ["--two-stems", "vocals"]
        elif mode == "4":
            model = "htdemucs"
            extra = []
        elif mode == "6":
            model = "htdemucs_6s"
            extra = []
        else:
            raise ValueError("Invalid stem mode")

        command = [
            sys.executable,
            "-m",
            "demucs",
            "-n", model,
            "--out", str(output_dir),
            *extra,
            str(input_path)
        ]

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=3600
        )

        if result.returncode != 0:
            raise RuntimeError("AI separation failed")

        zip_path = work_dir / "MAHEEN_SEPARATED_STEMS.zip"

        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for audio_file in output_dir.rglob("*.wav"):
                archive.write(
                    audio_file,
                    audio_file.relative_to(output_dir)
                )

        if not zip_path.exists() or zip_path.stat().st_size == 0:
            raise RuntimeError("No separated audio files were created")

        jobs[job_id]["status"] = "completed"
        jobs[job_id]["download"] = str(zip_path)

    except Exception as error:
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["error"] = str(error)


@app.post("/separate")
async def separate_audio(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    stems: str = Form("4")
):
    extension = Path(file.filename or "").suffix.lower()

    if extension not in ALLOWED:
        raise HTTPException(400, "Unsupported audio format")

    if stems not in {"2", "4", "6"}:
        raise HTTPException(400, "Choose 2, 4 or 6 stems")

    job_id = str(uuid.uuid4())
    work_dir = BASE / job_id
    work_dir.mkdir(parents=True)

    input_path = work_dir / ("input" + extension)
    size = 0

    try:
        with input_path.open("wb") as destination:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break

                size += len(chunk)
                if size > MAX_SIZE:
                    raise HTTPException(413, "File exceeds 100 MB limit")

                destination.write(chunk)
    except Exception:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise
    finally:
        await file.close()

    jobs[job_id] = {
        "status": "queued",
        "download": None,
        "error": None
    }

    background_tasks.add_task(
        run_separation,
        job_id,
        input_path,
        stems,
        work_dir
    )

    return {
        "job_id": job_id,
        "status": "queued"
    }


@app.get("/status/{job_id}")
def get_status(job_id: str):
    job = jobs.get(job_id)

    if not job:
        raise HTTPException(404, "Job not found")

    return {
        "job_id": job_id,
        "status": job["status"],
        "error": job["error"]
    }


@app.get("/download/{job_id}")
def download_result(job_id: str):
    job = jobs.get(job_id)

    if not job:
        raise HTTPException(404, "Job not found")

    if job["status"] != "completed":
        raise HTTPException(400, "Separation is not complete")

    return FileResponse(
        job["download"],
        filename="MAHEEN_SEPARATED_STEMS.zip",
        media_type="application/zip"
)
  
