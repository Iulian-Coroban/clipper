"""
Endpoint-uri pentru joburi: creare job (upload video), status, transcript.

Responsabil: Persoana 3 (produs).

Citește/scrie: tabela `Job` din baza de date (app.models) și, indirect,
fișierele din data/jobs/{job_id}/ produse de pipeline (app.pipeline).
"""

from __future__ import annotations

from fastapi import APIRouter, UploadFile

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.post("")
async def create_job(file: UploadFile) -> dict:
    # TODO: salvează fișierul uploadat în data/jobs/{job_id}/input.mp4
    # TODO: creează rândul Job în baza de date cu status="pending"
    # TODO: pune un task în coada RQ care rulează app.pipeline.run.run_all
    raise NotImplementedError


@router.get("/{job_id}")
async def get_job(job_id: str) -> dict:
    # TODO: citește rândul Job din baza de date și returnează status/step/progres/eroare
    raise NotImplementedError


@router.get("/{job_id}/clips")
async def get_job_clips(job_id: str) -> dict:
    # TODO: citește data/jobs/{job_id}/clips.json (app.schemas.Clips) și returnează clipurile
    raise NotImplementedError


@router.get("/{job_id}/transcript")
async def get_job_transcript(job_id: str) -> dict:
    # TODO: citește data/jobs/{job_id}/transcript.json (app.schemas.Transcript)
    raise NotImplementedError
