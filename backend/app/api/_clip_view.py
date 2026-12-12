"""
Helper partajat de api/jobs.py și api/clips.py: construiește reprezentarea
JSON a unui rând Clip din DB, cu URL-urile media calculate.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.models import Clip as ClipModel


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

    source_url = None
    if (job_dir / "input.mp4").exists():
        source_url = f"/media/jobs/{row.job_id}/input.mp4"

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
    }
