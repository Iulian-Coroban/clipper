"""
Pasul 6: reframe.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/input.mp4
         data/jobs/{job_id}/clips.json (app.schemas.Clips)
Scrie: data/jobs/{job_id}/reframe/{clip_id}.json (app.schemas.Reframe), câte unul per clip

Pentru fiecare clip, detectează fața principală pe durata clipului cu
MediaPipe și calculează keyframe-uri pentru centrul de crop (reîncadrare
16:9 -> 9:16). Dacă nu se detectează nicio față, folosește mode="blur_fallback".

Dacă reframe/{clip_id}.json există deja pentru un clip și force=False,
clipul respectiv este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.schemas import Reframe


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    # TODO: verifică cache per clip (reframe/{clip_id}.json există și force=False -> skip)
    # TODO: citește clips.json (Clips)
    # TODO: pentru fiecare clip, rulează MediaPipe Face Detection pe cadrele din [start, end]
    # TODO: calculează keyframe-uri (t, x) pentru centrul de crop; fallback pe blur dacă nu găsește față
    # TODO: construiește un Reframe per clip și scrie-l în reframe/{clip_id}.json
    raise NotImplementedError
