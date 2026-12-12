"""
Pasul 5: refine.

Responsabil: Persoana 2 (selecție).

Citește: data/jobs/{job_id}/selection.json (app.schemas.Selection)
         data/jobs/{job_id}/segments.json (app.schemas.Segments)
Scrie: data/jobs/{job_id}/clips.json (app.schemas.Clips)

Transformă fiecare SelectedClip (listă de id-uri de segmente) într-un Clip
final, cu id unic și start/end calculate din segmentele referite, respectând
limitele settings.min_clip_s / settings.max_clip_s.

Dacă clips.json există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.schemas import Clips


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    # TODO: verifică cache (clips.json există și force=False -> return)
    # TODO: citește selection.json (Selection) și segments.json (Segments)
    # TODO: pentru fiecare SelectedClip, calculează start/end din segmentele referite
    # TODO: ajustează/filtrează clipurile în afara [settings.min_clip_s, settings.max_clip_s]
    # TODO: construiește un Clips (cu id generat per clip) și scrie-l
    raise NotImplementedError
