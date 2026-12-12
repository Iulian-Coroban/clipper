"""
Endpoint-uri pentru joburi: creare job (upload video sau transcript), status,
clipuri, transcript.

Responsabil: Persoana 3 (produs).

Citește/scrie: tabela `Job`/`Clip` din baza de date (app.models) și,
indirect, fișierele din data/jobs/{job_id}/ produse de pipeline (app.pipeline).
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from sqlmodel import select as sql_select

from app.api._clip_view import clip_to_dict
from app.config import get_settings
from app.db import get_session
from app.models import Clip as ClipModel
from app.models import Job
from app.queue import get_queue
from app.worker import mark_stale_jobs_failed

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MiB


async def _save_upload_streamed(file: UploadFile, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as out:
        while chunk := await file.read(UPLOAD_CHUNK_SIZE):
            out.write(chunk)


def _new_job_dir(job_id: str) -> Path:
    settings = get_settings()
    job_dir = Path(settings.data_dir) / "jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


@router.post("")
async def create_job(file: UploadFile = File(...)) -> dict:
    job_id = uuid.uuid4().hex[:12]
    job_dir = _new_job_dir(job_id)
    await _save_upload_streamed(file, job_dir / "input.mp4")

    with get_session() as session:
        session.add(Job(id=job_id, filename=file.filename, status="queued", mode="full"))
        session.commit()

    get_queue().enqueue("app.worker.process_job", job_id, job_timeout=3 * 3600)

    return {"id": job_id}


@router.post("/from-transcript")
async def create_job_from_transcript(
    transcript: UploadFile = File(...),
    video: UploadFile | None = File(None),
) -> dict:
    job_id = uuid.uuid4().hex[:12]
    job_dir = _new_job_dir(job_id)
    await _save_upload_streamed(transcript, job_dir / "transcript.json")

    filename = None
    if video is not None:
        await _save_upload_streamed(video, job_dir / "input.mp4")
        filename = video.filename

    with get_session() as session:
        session.add(Job(id=job_id, filename=filename, status="queued", mode="transcript"))
        session.commit()

    get_queue().enqueue("app.worker.process_job", job_id, job_timeout=3 * 3600)

    return {"id": job_id}


@router.get("")
async def list_jobs(limit: int = 10) -> dict:
    limit = max(1, min(limit, 50))
    settings = get_settings()

    # Joburile "queued"/"running" fără nicio actualizare de peste o oră (worker
    # omorât/repornit în timpul lor) devin "failed" -- verificat la fiecare
    # cerere a listei, nu doar la pornirea worker-ului, ca să se autocorecteze
    # chiar dacă worker-ul nu repornește curând.
    mark_stale_jobs_failed()

    with get_session() as session:
        jobs = session.exec(
            sql_select(Job)
            .where(Job.status != "failed")
            .order_by(Job.created_at.desc())
            .limit(limit)
        ).all()

        result = []
        for job in jobs:
            clip_rows = session.exec(sql_select(ClipModel).where(ClipModel.job_id == job.id)).all()

            thumb_url = None
            if clip_rows:
                job_dir = Path(settings.data_dir) / "jobs" / job.id
                thumb_url = clip_to_dict(clip_rows[0], job_dir)["thumb_url"]

            result.append(
                {
                    "id": job.id,
                    "filename": job.filename,
                    "status": job.status,
                    "step": job.step,
                    "progress": job.progress,
                    "created_at": job.created_at.isoformat(),
                    "clip_count": len(clip_rows),
                    "thumb_url": thumb_url,
                }
            )

    return {"jobs": result}


@router.get("/{job_id}")
async def get_job(job_id: str) -> dict:
    with get_session() as session:
        job = session.get(Job, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job inexistent")
        return {
            "id": job.id,
            "status": job.status,
            "step": job.step,
            "progress": job.progress,
            "eta_seconds": round(job.eta_seconds) if job.eta_seconds is not None else None,
            "error": job.error,
        }


@router.get("/{job_id}/clips")
async def get_job_clips(job_id: str) -> dict:
    settings = get_settings()
    job_dir = Path(settings.data_dir) / "jobs" / job_id

    with get_session() as session:
        job = session.get(Job, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job inexistent")
        rows = session.exec(sql_select(ClipModel).where(ClipModel.job_id == job_id)).all()
        clips = [clip_to_dict(row, job_dir) for row in rows]

    return {"clips": clips}


@router.get("/{job_id}/transcript")
async def get_job_transcript(job_id: str) -> dict:
    settings = get_settings()
    transcript_path = Path(settings.data_dir) / "jobs" / job_id / "transcript.json"
    if not transcript_path.exists():
        raise HTTPException(status_code=404, detail="transcript indisponibil pentru acest job")
    return json.loads(transcript_path.read_text(encoding="utf-8"))
