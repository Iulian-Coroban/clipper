"""
Pasul 1: ingest.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/input.mp4 (sau original.*, de la un ingest anterior)
Scrie: data/jobs/{job_id}/meta.json (app.schemas.Meta)
       data/jobs/{job_id}/audio.wav (audio extras, mono 16 kHz, pentru WhisperX)

Video-ul NU se mai re-encodează: pe un episod 4K AV1, re-encodarea completă la
1080p dura ~5–8 min, deși clipurile folosesc ~2 min din el. Reframe și render
citesc direct din sursă, doar intervalele clipurilor.

  - dacă input.mp4 e deja H.264 ≤1080p, rămâne input.mp4 (îl poate reda și browserul);
  - altfel e redenumit în original.<ext> (input.mp4 nu mai există), iar editorul
    din frontend primește proxy.mp4 (480p), generat în fundal după transcribe
    (vezi app/pipeline/proxy.py).

meta.json descrie SURSA (durată, rezoluție, fps, codec) și are `source_path`
(relativ la folderul jobului); ceilalți pași îl găsesc cu `source_video()`.

Siguranță la întreruperi / rulări paralele: un lock per job (.ingest.lock) și
fișiere temporare unice per proces (audio.<pid>.tmp.wav), redenumite la final.

Progres: run() primește un callback opțional on_progress(fraction ∈ [0, 1]),
calculat din `-progress pipe:1` al lui ffmpeg la extragerea audio (out_time_us /
durata din ffprobe). În log apare „ingest: audio 40%” la fiecare 10%.

Dacă meta.json și audio.wav există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path

from app.config import Settings
from app.schemas import Meta, read_json, write_json

log = logging.getLogger(__name__)

INPUT_NAME = "input.mp4"
META_NAME = "meta.json"
AUDIO_NAME = "audio.wav"
ORIGINAL_STEM = "original"
LOCK_NAME = ".ingest.lock"

# Ce poate reda orice browser fără proxy: H.264 până la 1080p.
BROWSER_MAX_HEIGHT = 1080
BROWSER_CODEC = "h264"

# stdin=DEVNULL la orice ffmpeg: worker-ul RQ rulează jobul într-un proces din fundal; dacă
# ffmpeg moștenește terminalul ca stdin (așteaptă „q”), kernelul îl oprește (SIGTTIN, stare T)
# și jobul stă blocat la nesfârșit.
OnProgress = Callable[[float], None]


class IngestError(RuntimeError):
    """Inputul nu poate fi procesat (lipsește, nu e video valid sau nu are audio)."""


# ---------------------------------------------------------------- ffprobe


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
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(video),
            ],
            check=True,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError as e:
        raise IngestError(f"{video} nu e un fișier video valid: {e.stderr.strip()}") from e
    return json.loads(result.stdout)


def _video_stream(info: dict) -> dict | None:
    return next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)


def _duration(info: dict) -> float | None:
    raw = info.get("format", {}).get("duration")
    if raw is None:
        video = _video_stream(info)
        raw = video.get("duration") if video else None
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def meta_from_probe(info: dict, source_path: str | None = None) -> Meta:
    """Construiește Meta din outputul ffprobe al sursei."""
    streams = info.get("streams", [])
    video = _video_stream(info)
    if video is None:
        raise IngestError("Fișierul nu conține niciun stream video.")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    fps = _parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate"))

    duration = _duration(info)
    if duration is None:
        raise IngestError("Nu am putut determina durata video-ului.")

    return Meta(
        duration=duration,
        width=int(video["width"]),
        height=int(video["height"]),
        fps=fps,
        has_audio=has_audio,
        codec=video.get("codec_name"),
        source_path=source_path,
    )


def browser_playable(info: dict) -> bool:
    """True dacă video-ul e H.264 ≤1080p — poate rămâne input.mp4 și fi servit direct."""
    video = _video_stream(info)
    if video is None:
        return False
    return (
        video.get("codec_name") == BROWSER_CODEC
        and int(video.get("height", 0)) <= BROWSER_MAX_HEIGHT
    )


# ---------------------------------------------------------------- sursa jobului


def _find_original(job_dir: Path) -> Path | None:
    return next(iter(sorted(job_dir.glob(f"{ORIGINAL_STEM}.*"))), None)


def source_video(job_dir: Path) -> tuple[Path, int, int]:
    """Video-ul sursă al jobului și dimensiunile lui, pentru reframe/render.

    Cu meta.json nou: `source_path` + dimensiunile din meta. Joburile vechi (meta
    fără source_path) au fost normalizate: input.mp4 e cel descris de meta. Fără
    meta.json (teste, rulări parțiale): original.* sau input.mp4, cu ffprobe.
    """
    meta_path = job_dir / META_NAME
    if meta_path.exists():
        meta = read_json(meta_path, Meta)
        path = job_dir / (meta.source_path or INPUT_NAME)
        if not path.exists():
            raise IngestError(f"Lipsește sursa jobului: {path} — rulează din nou ingest.")
        return path, meta.width, meta.height

    path = _find_original(job_dir) or job_dir / INPUT_NAME
    if not path.exists():
        raise IngestError(f"Lipsește {job_dir / INPUT_NAME} — rulează întâi pasul ingest.")
    video = _video_stream(probe(path))
    if video is None:
        raise IngestError(f"{path} nu are stream video.")
    return path, int(video["width"]), int(video["height"])


def prepare_source(job_dir: Path) -> tuple[Path, dict]:
    """Găsește sursa jobului (fără re-encodare); întoarce calea și ffprobe-ul ei.

    original.* existent (de la un ingest anterior) are prioritate. Un input.mp4
    care nu e H.264 ≤1080p e redenumit în original.<ext>, ca input.mp4 să însemne
    mereu „îl poate reda browserul”.
    """
    original = _find_original(job_dir)
    if original is not None:
        return original, probe(original)

    video = job_dir / INPUT_NAME
    if not video.exists():
        raise IngestError(f"Lipsește fișierul de intrare: {video}")
    info = probe(video)
    if browser_playable(info):
        return video, info

    original = job_dir / f"{ORIGINAL_STEM}{video.suffix or '.mp4'}"
    video.replace(original)
    v = _video_stream(info) or {}
    log.info(
        "ingest: %s (%s, %sp) păstrat ca %s, fără re-encodare",
        INPUT_NAME,
        v.get("codec_name"),
        v.get("height"),
        original.name,
    )
    return original, info


# ---------------------------------------------------------------- lock / temporare


def _tmp_path(dst: Path) -> Path:
    """Fișier temporar lângă dst, unic per proces: două rulări nu scriu niciodată în același fișier."""
    return dst.with_name(f"{dst.stem}.{os.getpid()}.tmp{dst.suffix}")


@contextmanager
def _job_lock(job_dir: Path) -> Iterator[None]:
    """Un singur ingest pe job o dată; al doilea eșuează imediat, nu se suprapune."""
    with open(job_dir / LOCK_NAME, "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise IngestError(f"Alt ingest rulează deja pe {job_dir}.") from e
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _remove_stale_tmp(job_dir: Path) -> None:
    """Șterge temporarele ingest-ului rămase de la rulări întrerupte (apelat cu lock-ul luat).

    Doar ale ingest-ului: proxy.<pid>.tmp.mp4 poate fi scris chiar acum de alt proces.
    """
    for pattern in (f"{Path(AUDIO_NAME).stem}.*.tmp.*", f"{Path(INPUT_NAME).stem}.*.tmp.*"):
        for tmp in job_dir.glob(pattern):
            log.warning("ingest: șterg fișierul temporar rămas %s", tmp.name)
            tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------- ffmpeg cu progres


def run_ffmpeg_with_progress(
    cmd: list[str], duration: float | None, on_fraction: OnProgress | None = None
) -> None:
    """Rulează `cmd` (ffmpeg ...) cu `-progress pipe:1 -nostats` și raportează out_time_us/durata.

    Ridică subprocess.CalledProcessError (cu stderr) dacă ffmpeg iese cu cod ≠ 0, ca
    subprocess.run(check=True). stderr merge într-un fișier temporar, nu într-un pipe:
    ffmpeg poate scrie mult pe stderr (o eroare per cadru) și un pipe plin l-ar bloca
    cât timp noi citim stdout.
    """
    cmd = [cmd[0], "-nostdin", "-progress", "pipe:1", "-nostats", *cmd[1:]]
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key != "out_time_us" or not duration or on_fraction is None:
                    continue
                try:
                    us = int(value)  # la început poate fi „N/A” sau negativ
                except ValueError:
                    continue
                on_fraction(min(max(us / 1e6 / duration, 0.0), 1.0))
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        rc = proc.wait()
        if rc:
            err.seek(0)
            raise subprocess.CalledProcessError(rc, cmd, stderr=err.read())


def logged_progress(
    label: str,
    on_progress: OnProgress | None,
    step: str = "ingest",
    logger: logging.Logger | None = None,
) -> OnProgress:
    """Loghează „<step>: <label> 40%” la fiecare 10% și trimite fracțiunea mai departe."""
    logger = logger or log
    last_decile = 0

    def _cb(fraction: float) -> None:
        nonlocal last_decile
        decile = int(fraction * 10 + 1e-9)
        if decile > last_decile:
            last_decile = decile
            logger.info("%s: %s %d%%", step, label, decile * 10)
        if on_progress is not None:
            on_progress(fraction)

    return _cb


def extract_audio(
    video: Path,
    out_wav: Path,
    duration: float | None = None,
    on_progress: OnProgress | None = None,
) -> None:
    """Extrage audio mono 16 kHz PCM s16le (formatul preferat de Whisper)."""
    tmp = _tmp_path(out_wav)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(video),
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(tmp),
    ]
    try:
        run_ffmpeg_with_progress(cmd, duration, logged_progress("audio", on_progress))
    except subprocess.CalledProcessError as e:
        tmp.unlink(missing_ok=True)
        raise IngestError(f"Extragerea audio din {video.name} a eșuat: {e.stderr.strip()}") from e
    # Redenumim doar la final, ca un audio.wav parțial să nu păcălească cache-ul.
    tmp.replace(out_wav)


# ---------------------------------------------------------------- run


def _safe(on_progress: OnProgress | None) -> OnProgress:
    """Un callback de progres care aruncă (ex. DB indisponibil) nu trebuie să oprească ingest-ul."""

    def _cb(fraction: float) -> None:
        if on_progress is None:
            return
        try:
            on_progress(fraction)
        except Exception:
            log.warning("ingest: callback-ul de progres a eșuat", exc_info=True)

    return _cb


def run(
    job_dir: Path,
    settings: Settings,
    force: bool = False,
    on_progress: OnProgress | None = None,
) -> None:
    meta_path = job_dir / META_NAME
    audio_path = job_dir / AUDIO_NAME

    if not force and meta_path.exists() and audio_path.exists():
        log.info("ingest: %s și %s există, sar pasul", meta_path, audio_path)
        return

    report = _safe(on_progress)
    t0 = time.perf_counter()
    with _job_lock(job_dir):
        _remove_stale_tmp(job_dir)
        source, info = prepare_source(job_dir)

        meta = meta_from_probe(info, source_path=source.name)
        if not meta.has_audio:
            raise IngestError(
                f"{source} nu are stream audio — Clipper are nevoie de vorbire ca să aleagă clipurile."
            )

        extract_audio(source, audio_path, meta.duration, report)
        # meta.json se scrie ultimul: dacă există, audio.wav e deja complet.
        write_json(meta_path, meta)
    report(1.0)
    log.info(
        "ingest: %s %.1fs, %dx%d %s, %.3f fps — %.1fs",
        meta.source_path,
        meta.duration,
        meta.width,
        meta.height,
        meta.codec,
        meta.fps,
        time.perf_counter() - t0,
    )
