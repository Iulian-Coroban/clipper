"""
Pasul 2: transcribe.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/audio.wav
Scrie: data/jobs/{job_id}/transcript.json (app.schemas.Transcript)

Folosește WhisperX pentru transcriere cu timestamp pe cuvânt și diarizare
(etichetă de vorbitor per cuvânt, via pyannote — necesită HF_TOKEN).

Dacă transcript.json există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.schemas import Transcript


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    # TODO: verifică cache (transcript.json există și force=False -> return)
    # TODO: încarcă modelul WhisperX (settings.whisper_model/device/compute_type)
    # TODO: transcrie audio.wav cu alignment pe cuvânt
    # TODO: rulează diarizarea (pyannote, settings.hf_token) și asignează speaker per cuvânt
    # TODO: construiește un Transcript și scrie-l cu app.schemas.write_json
    raise NotImplementedError
