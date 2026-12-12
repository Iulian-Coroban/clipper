"""
Modelele SQLModel pentru persistența joburilor și a clipurilor generate.

Sursa de adevăr pentru conținutul unui clip rămâne clips.json (contractul
Clip din schemas.py) — rândurile Clip de aici sunt o copie, sincronizată de
worker (după refine) și de PATCH /api/clips/{id}. `segments` și `hashtags`
sunt serializate ca JSON (SQLite nu are tip de listă nativ).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlmodel import Field, SQLModel


class Job(SQLModel, table=True):
    id: str = Field(primary_key=True)
    filename: str | None = None
    status: str = "queued"  # queued | running | done | failed
    step: str | None = None
    progress: float = 0.0
    eta_seconds: float | None = None  # timp rămas estimat (app.pipeline.eta); None = necunoscut
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # Ultima schimbare de stare/progres -- folosit ca să detectăm joburile
    # "queued"/"running" abandonate (vezi app.api.jobs.mark_stale_jobs_failed).
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    mode: str = "full"  # "full" (video de la zero) | "transcript" (segment -> refine)


class Clip(SQLModel, table=True):
    id: str = Field(primary_key=True)  # f"{job_id}_{clip_id}"
    job_id: str = Field(index=True)
    start: float
    end: float
    segments: str  # JSON serializat, list[str]
    hook: str
    caption: str
    hashtags: str  # JSON serializat, list[str]
    reason: str
    score: float
    version: int = 1  # crește la fiecare re-render (cache-busting în frontend)
