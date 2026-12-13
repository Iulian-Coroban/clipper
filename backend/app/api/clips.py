"""
Endpoint-uri pentru editarea unui clip generat (start/end/hook/caption).

Responsabil: Persoana 3 (produs).

Citește/scrie: tabela `Clip` din baza de date (app.models) și
data/jobs/{job_id}/clips.json (app.schemas.Clips) pentru consistență.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api._clip_view import clip_to_dict, original_bounds
from app.config import Settings, get_settings
from app.db import get_session
from app.models import Clip as ClipModel
from app.queue import get_queue
from app.schemas import Clips, read_json, write_json

router = APIRouter(prefix="/api/clips", tags=["clips"])

MIN_CLIP_DURATION_S = 5.0
MAX_CLIP_DURATION_S = 90.0


class ClipPatch(BaseModel):
    start: float | None = None
    end: float | None = None
    hook: str | None = None
    caption: str | None = None


@router.patch("/{clip_id}")
async def update_clip(clip_id: str, patch: ClipPatch) -> dict:
    settings = get_settings()

    with get_session() as session:
        row = session.get(ClipModel, clip_id)
        if row is None:
            raise HTTPException(status_code=404, detail="clip inexistent")

        new_start = patch.start if patch.start is not None else row.start
        new_end = patch.end if patch.end is not None else row.end
        times_changed = new_start != row.start or new_end != row.end

        if times_changed:
            _validate_times(row.job_id, settings, new_start, new_end)
            _validate_within_original(row, settings, new_start, new_end)
            row.version += 1

        row.start = new_start
        row.end = new_end
        if patch.hook is not None:
            row.hook = patch.hook
        if patch.caption is not None:
            row.caption = patch.caption

        session.add(row)
        session.commit()
        session.refresh(row)

        job_dir = Path(settings.data_dir) / "jobs" / row.job_id
        result = clip_to_dict(row, job_dir)
        job_id = row.job_id

    _sync_clips_json(job_id, settings, result)

    if times_changed:
        get_queue().enqueue("app.worker.rerender_clip", job_id, result["clip_id"], job_timeout=3600)

    return result


def _validate_times(job_id: str, settings: Settings, start: float, end: float) -> None:
    if start >= end:
        raise HTTPException(status_code=400, detail="start trebuie să fie mai mic decât end")

    duration = end - start
    if not (MIN_CLIP_DURATION_S <= duration <= MAX_CLIP_DURATION_S):
        raise HTTPException(
            status_code=400,
            detail=f"durata clipului trebuie să fie între {MIN_CLIP_DURATION_S:.0f} și "
            f"{MAX_CLIP_DURATION_S:.0f} de secunde (are {duration:.1f}s)",
        )

    job_dir = Path(settings.data_dir) / "jobs" / job_id
    episode_duration = _episode_duration(job_dir)
    if episode_duration is not None and (start < 0 or end > episode_duration):
        raise HTTPException(
            status_code=400,
            detail=f"clipul trebuie să fie în interiorul episodului (0-{episode_duration:.1f}s)",
        )


# Toleranță pentru rotunjiri float între frontend și backend.
ORIGINAL_BOUNDS_EPS_S = 0.01


def _validate_within_original(row: ClipModel, settings: Settings, start: float, end: float) -> None:
    """Editorul permite doar tăiere: start/end trebuie să rămână în intervalul
    generat inițial pentru clip (dacă se poate calcula)."""
    bounds = original_bounds(row, Path(settings.data_dir) / "jobs" / row.job_id)
    if bounds is None:
        return
    orig_start, orig_end = bounds
    if start < orig_start - ORIGINAL_BOUNDS_EPS_S or end > orig_end + ORIGINAL_BOUNDS_EPS_S:
        raise HTTPException(
            status_code=400,
            detail=f"clipul poate fi doar tăiat, în intervalul original "
            f"({orig_start:.1f}-{orig_end:.1f}s)",
        )


def _episode_duration(job_dir: Path) -> float | None:
    for filename in ("meta.json", "transcript.json"):
        path = job_dir / filename
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return float(data["duration"])
        except (KeyError, ValueError, TypeError):
            continue
    return None


def _sync_clips_json(job_id: str, settings: Settings, patched: dict) -> None:
    job_dir = Path(settings.data_dir) / "jobs" / job_id
    clips_path = job_dir / "clips.json"
    if not clips_path.exists():
        return

    clips = read_json(clips_path, Clips)
    for c in clips.clips:
        if c.id == patched["clip_id"]:
            c.start = patched["start"]
            c.end = patched["end"]
            c.hook = patched["hook"]
            c.caption = patched["caption"]
            break
    write_json(clips_path, clips)
