"""
Helper partajat de api/jobs.py și api/clips.py: construiește reprezentarea
JSON a unui rând Clip din DB, cu URL-urile media calculate.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.config import get_settings
from app.models import Clip as ClipModel
from app.pipeline.refine import _padded_bounds
from app.schemas import Segments, read_json


@lru_cache(maxsize=16)
def _segments_cached(path: str, mtime_ns: int) -> tuple[list, dict[str, int]]:
    segs = read_json(Path(path), Segments).segments
    return segs, {s.id: i for i, s in enumerate(segs)}


def original_bounds(row: ClipModel, job_dir: Path) -> tuple[float, float] | None:
    """Intervalul generat inițial de pipeline pentru clip (înainte de orice
    editare), recalculat ca în refine: segmentele clipului (`row.segments`,
    neatinse de PATCH) + segments.json -> _padded_bounds, plafonat la
    max_clip_s. None dacă nu se poate calcula (lipsește segments.json etc.).
    """
    path = job_dir / "segments.json"
    try:
        segs, index_of = _segments_cached(str(path), path.stat().st_mtime_ns)
        ids = json.loads(row.segments)
        first, last = index_of[ids[0]], index_of[ids[-1]]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    start, end = _padded_bounds(first, last, segs)
    end = min(end, start + get_settings().max_clip_s)
    return start, end


def clip_to_dict(row: ClipModel, job_dir: Path) -> dict:
    clip_short_id = row.id.removeprefix(f"{row.job_id}_")

    video_url = None
    out_video = job_dir / "out" / f"{clip_short_id}.mp4"
    if out_video.exists():
        video_url = f"/media/jobs/{row.job_id}/out/{clip_short_id}.mp4?v={row.version}"

    thumb_url = None
    out_thumb = job_dir / "out" / f"{clip_short_id}.jpg"
    if out_thumb.exists():
        thumb_url = f"/media/jobs/{row.job_id}/out/{clip_short_id}.jpg?v={row.version}"

    # Episodul întreg pentru ClipEditor. proxy.mp4 (480p, generat în fundal după
    # transcribe) are prioritate; input.mp4 există doar dacă sursa e deja H.264
    # ≤1080p (ingest nu mai re-encodează: o sursă 4K/AV1 rămâne original.*).
    source_url = None
    for name in ("proxy.mp4", "input.mp4"):
        if (job_dir / name).exists():
            source_url = f"/media/jobs/{row.job_id}/{name}"
            break

    bounds = original_bounds(row, job_dir)

    return {
        "id": row.id,
        "clip_id": clip_short_id,
        "job_id": row.job_id,
        "start": row.start,
        "end": row.end,
        "segments": json.loads(row.segments),
        "hook": row.hook,
        "caption": row.caption,
        "hashtags": json.loads(row.hashtags),
        "reason": row.reason,
        "score": row.score,
        "version": row.version,
        "video_url": video_url,
        "thumb_url": thumb_url,
        "source_url": source_url,
        # Editorul permite doar tăiere în interiorul acestui interval.
        "original_start": bounds[0] if bounds else None,
        "original_end": bounds[1] if bounds else None,
    }
