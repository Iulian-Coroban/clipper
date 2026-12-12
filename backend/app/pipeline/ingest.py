"""
Pasul 1: ingest.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/input.mp4
Scrie: data/jobs/{job_id}/meta.json (app.schemas.Meta)
       data/jobs/{job_id}/audio.wav (audio extras, mono, pentru WhisperX)

Dacă meta.json și audio.wav există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    # TODO: verifică cache (meta.json + audio.wav există și force=False -> return)
    # TODO: citește input.mp4, extrage metadate (ex. cu ffprobe) și scrie meta.json (app.schemas.Meta)
    # TODO: extrage track-ul audio cu ffmpeg într-un .wav mono (16kHz) pentru WhisperX
    raise NotImplementedError
