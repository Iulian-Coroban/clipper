"""
Pasul 1: ingest.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/input.mp4
Scrie: data/jobs/{job_id}/meta.json (app.schemas.Meta)
       data/jobs/{job_id}/audio.wav (audio extras, mono, pentru WhisperX)

Normalizare: dacă video-ul nu e H.264 sau are înălțimea > 1080, fișierul
primit e păstrat ca original.<ext>, iar input.mp4 devine o versiune
re-encodată (H.264 ≤1080p, AAC 160k) — h264_nvenc dacă merge, altfel libx264.
Pașii următori (reframe, render) lucrează mereu pe input.mp4 normalizat, iar
meta.json îl descrie pe acesta, nu pe original.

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
ORIGINAL_STEM = "original"

MAX_HEIGHT = 1080
TARGET_CODEC = "h264"

# Doar micșorăm: un 720p VP9 rămâne 720p (dar devine H.264). -2 = lățime pară.
_SCALE_FILTER = f"scale=-2:'min({MAX_HEIGHT},ih)'"
_NVENC_ARGS = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"]
_X264_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]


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
    video = _video_stream(info)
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


def _video_stream(info: dict) -> dict | None:
    return next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)


def needs_normalize(info: dict) -> bool:
    """True dacă video-ul nu e H.264 sau e mai înalt de 1080 px."""
    video = _video_stream(info)
    if video is None:
        return False  # meta_from_probe dă eroarea clară
    return video.get("codec_name") != TARGET_CODEC or int(video.get("height", 0)) > MAX_HEIGHT


def _find_original(job_dir: Path) -> Path | None:
    return next(iter(sorted(job_dir.glob(f"{ORIGINAL_STEM}.*"))), None)


def _encode_cmd(src: Path, dst: Path, video_args: list[str]) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-i", str(src),
        "-map", "0:v:0",
        "-map", "0:a:0?",
        "-vf", _SCALE_FILTER,
        *video_args,
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "160k",
        "-movflags", "+faststart",
        str(dst),
    ]


def normalize(src: Path, dst: Path) -> str:
    """Re-encodează src în dst (H.264 ≤1080p + AAC 160k); întoarce encoderul folosit.

    Încearcă h264_nvenc; dacă eșuează (build fără nvenc, fără GPU, driver vechi),
    reia cu libx264. Scrie într-un fișier temporar și redenumește doar la final.
    """
    tmp = dst.with_name(dst.stem + ".tmp" + dst.suffix)
    errors: list[str] = []
    for name, args in (("h264_nvenc", _NVENC_ARGS), ("libx264", _X264_ARGS)):
        try:
            subprocess.run(
                _encode_cmd(src, tmp, args), check=True, capture_output=True, text=True
            )
        except subprocess.CalledProcessError as e:
            tmp.unlink(missing_ok=True)
            errors.append(f"{name}: {e.stderr.strip()}")
            log.warning("ingest: encodarea cu %s a eșuat, încerc următorul encoder", name)
            continue
        tmp.replace(dst)
        return name
    raise IngestError("Normalizarea video-ului a eșuat:\n" + "\n".join(errors))


def prepare_input(job_dir: Path) -> tuple[Path, dict]:
    """Asigură că job_dir/input.mp4 e H.264 ≤1080p; întoarce calea și ffprobe-ul lui.

    Dacă inputul trebuie normalizat, e redenumit întâi în original.<ext>, apoi
    encodat înapoi în input.mp4. Dacă un rulaj anterior s-a oprit la mijloc
    (există original.* dar nu input.mp4), reia encodarea din original.
    """
    video = job_dir / INPUT_NAME

    if not video.exists():
        original = _find_original(job_dir)
        if original is None:
            raise IngestError(f"Lipsește fișierul de intrare: {video}")
        log.info("ingest: reiau normalizarea din %s", original)
    else:
        info = probe(video)
        if not needs_normalize(info):
            return video, info
        original = job_dir / f"{ORIGINAL_STEM}{video.suffix or '.mp4'}"
        if original.exists():
            raise IngestError(
                f"{original} există deja, dar {video} nu e normalizat — nu suprascriu originalul."
            )
        video.replace(original)
        log.info("ingest: %s păstrat ca %s, normalizez", INPUT_NAME, original.name)

    encoder = normalize(original, video)
    log.info("ingest: input.mp4 normalizat cu %s", encoder)
    return video, probe(video)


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
    meta_path = job_dir / META_NAME
    audio_path = job_dir / AUDIO_NAME

    if not force and meta_path.exists() and audio_path.exists():
        log.info("ingest: %s și %s există, sar pasul", meta_path, audio_path)
        return

    video, info = prepare_input(job_dir)

    meta = meta_from_probe(info)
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
