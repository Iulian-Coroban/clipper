"""
Pasul 3: segment.

Responsabil: Persoana 2 (selecție).

Citește: data/jobs/{job_id}/transcript.json (app.schemas.Transcript)
Scrie: data/jobs/{job_id}/segments.json (app.schemas.Segments)

Grupează cuvintele din transcript în segmente (propoziții/fraze), pe baza
pauzelor și a schimbării de vorbitor, pentru a fi oferite lui Claude la
pasul de selecție.

Dacă segments.json există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.schemas import Segments


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    # TODO: verifică cache (segments.json există și force=False -> return)
    # TODO: citește transcript.json (app.schemas.read_json cu Transcript)
    # TODO: grupează cuvintele în segmente pe baza pauzelor / schimbării de speaker
    # TODO: construiește un Segments și scrie-l cu app.schemas.write_json
    raise NotImplementedError
