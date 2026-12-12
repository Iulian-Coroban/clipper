"""
Pasul 7: subtitles.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/transcript.json (app.schemas.Transcript)
         data/jobs/{job_id}/clips.json (app.schemas.Clips)
Scrie: data/jobs/{job_id}/subs/{clip_id}.ass, câte unul per clip

Generează fișiere de subtitrare .ass (stilizate, pentru a fi "arse" cu
ffmpeg peste video), decupând cuvintele din transcript.json care se
încadrează în intervalul [start, end] al fiecărui clip și convertind
timestamp-urile relativ la începutul clipului.

Dacă subs/{clip_id}.ass există deja pentru un clip și force=False,
clipul respectiv este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    # TODO: verifică cache per clip (subs/{clip_id}.ass există și force=False -> skip)
    # TODO: citește transcript.json (Transcript) și clips.json (Clips)
    # TODO: pentru fiecare clip, filtrează cuvintele din [start, end] și re-ancorează timpul la 0
    # TODO: generează conținutul .ass (stil, poziționare, diacritice românești) și scrie fișierul
    raise NotImplementedError
