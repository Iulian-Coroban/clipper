"""
Pasul 8: render.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/input.mp4
         data/jobs/{job_id}/clips.json (app.schemas.Clips)
         data/jobs/{job_id}/reframe/{clip_id}.json (app.schemas.Reframe)
         data/jobs/{job_id}/subs/{clip_id}.ass
Scrie: data/jobs/{job_id}/out/{clip_id}.mp4 + out/{clip_id}.jpg, câte unul per clip

Pentru fiecare clip, taie segmentul [start, end] din input.mp4, aplică
reîncadrarea 9:16 pe baza keyframe-urilor din Reframe (crop + eventual
pan/zoom între keyframe-uri), arde subtitrările .ass și generează un
thumbnail, totul cu ffmpeg.

Dacă out/{clip_id}.mp4 există deja pentru un clip și force=False,
clipul respectiv este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    # TODO: verifică cache per clip (out/{clip_id}.mp4 există și force=False -> skip)
    # TODO: citește clips.json (Clips) și, per clip, reframe/{clip_id}.json (Reframe)
    # TODO: construiește comanda ffmpeg: trim [start, end], crop/pan conform keyframes, burn subs/{clip_id}.ass
    # TODO: rulează ffmpeg și scrie rezultatul în out/{clip_id}.mp4
    # TODO: generează un thumbnail dintr-un cadru al clipului în out/{clip_id}.jpg
    raise NotImplementedError
