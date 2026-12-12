"""
Pasul 1: ingest.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/input.mp4
Scrie: data/jobs/{job_id}/meta.json (app.schemas.Meta)
       data/jobs/{job_id}/audio.wav (audio extras, mono, pentru WhisperX)

Dacă meta.json și audio.wav există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

import json
import logging
import subprocess
from fractions import Fraction
from pathlib import Path

from app.config import Settings
from app.schemas import Meta, write_json

log = logging.getLogger(__name__)

INPUT_NAME = "input.mp4"
META_NAME = "meta.json"
AUDIO_NAME = "audio.wav"


class IngestError(RuntimeError):
    """Inputul nu poate fi procesat (lipsește, nu e video valid sau nu are audio)."""


def _parse_rate(rate: str | None) -> float:
    """Transformă un frame rate ffprobe ("30000/1001", "25/1", "0/0") în float; 0.0 dacă e invalid."""
    if not rate:
        return 0.0
    try:
        value = Fraction(rate)
    except (ValueError, ZeroDivisionError):
        return 0.0
    return float(value)


def probe(video: Path) -> dict:
    """Rulează ffprobe și întoarce outputul JSON (format + streams)."""
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                str(video),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        raise IngestError(f"{video} nu e un fișier video valid: {e.stderr.strip()}") from e
    return json.loads(result.stdout)


def meta_from_probe(info: dict) -> Meta:
    """Construiește Meta din outputul ffprobe."""
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise IngestError("Fișierul nu conține niciun stream video.")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    fps = _parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate"))

    duration_raw = info.get("format", {}).get("duration") or video.get("duration")
    if duration_raw is None:
        raise IngestError("Nu am putut determina durata video-ului.")

    return Meta(
        duration=float(duration_raw),
        width=int(video["width"]),
        height=int(video["height"]),
        fps=fps,
        has_audio=has_audio,
    )


def extract_audio(video: Path, out_wav: Path) -> None:
    """Extrage audio mono 16 kHz PCM s16le (formatul preferat de Whisper)."""
    tmp = out_wav.with_name(out_wav.stem + ".tmp.wav")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v", "error",
                "-i", str(video),
                "-vn",
                "-ac", "1",
                "-ar", "16000",
                "-c:a", "pcm_s16le",
                str(tmp),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        tmp.unlink(missing_ok=True)
        raise IngestError(f"Extragerea audio a eșuat: {e.stderr.strip()}") from e
    # Redenumim doar la final, ca un audio.wav parțial să nu păcălească cache-ul.
    tmp.replace(out_wav)


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    video = job_dir / INPUT_NAME
    meta_path = job_dir / META_NAME
    audio_path = job_dir / AUDIO_NAME

    if not force and meta_path.exists() and audio_path.exists():
        log.info("ingest: %s și %s există, sar pasul", meta_path, audio_path)
        return

    if not video.exists():
        raise IngestError(f"Lipsește fișierul de intrare: {video}")

    meta = meta_from_probe(probe(video))
    if not meta.has_audio:
        raise IngestError(
            f"{video} nu are stream audio — Clipper are nevoie de vorbire ca să aleagă clipurile."
        )

    extract_audio(video, audio_path)
    # meta.json se scrie ultimul: dacă există, audio.wav e deja complet.
    write_json(meta_path, meta)
    log.info(
        "ingest: %.1fs, %dx%d, %.3f fps", meta.duration, meta.width, meta.height, meta.fps
    )
