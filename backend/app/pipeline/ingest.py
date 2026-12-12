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
meta.json îl descrie pe acesta, nu pe original. audio.wav se extrage din
original (când există), ca Whisper să nu primească audio re-encodat.

Siguranță la întreruperi / rulări paralele:
  - un lock per job (.ingest.lock): al doilea ingest pe același job eșuează imediat;
  - encodările scriu într-un temporar unic per proces (input.<pid>.tmp.mp4),
    verificat cu ffprobe (stream-uri, codec, durată) înainte de rename;
  - cât timp există original.*, un input.mp4 incomplet/corupt e refăcut din original.

Progres: run() primește un callback opțional on_progress(fraction ∈ [0, 1]).
Normalizarea rulează ffmpeg cu `-progress pipe:1 -nostats` și raportează
out_time_us / durata din ffprobe (primele 95% din pas); extragerea audio e
ultimele 5%. Din CLI, fără callback, comportamentul e neschimbat; în log apare
oricum „ingest: h264_nvenc 40%” la fiecare 10%.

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
from app.schemas import Meta, write_json

log = logging.getLogger(__name__)

INPUT_NAME = "input.mp4"
META_NAME = "meta.json"
AUDIO_NAME = "audio.wav"
ORIGINAL_STEM = "original"
LOCK_NAME = ".ingest.lock"

# Toleranța la durată între original și input.mp4 normalizat (max cu 1% din durată).
DURATION_TOLERANCE_S = 1.0

MAX_HEIGHT = 1080
TARGET_CODEC = "h264"

# Doar micșorăm: un 720p VP9 rămâne 720p (dar devine H.264). -2 = lățime pară.
_SCALE_FILTER = f"scale=-2:'min({MAX_HEIGHT},ih)'"
_NVENC_ARGS = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"]
_X264_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]
ENCODERS: list[tuple[str, list[str]]] = [("h264_nvenc", _NVENC_ARGS), ("libx264", _X264_ARGS)]

OnProgress = Callable[[float], None]
NORMALIZE_SHARE = 0.95  # din progresul pasului; restul e extragerea audio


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
    """Șterge temporarele rămase de la rulări întrerupte (apelat doar cu lock-ul luat)."""
    for tmp in job_dir.glob("*.tmp.*"):
        log.warning("ingest: șterg fișierul temporar rămas %s", tmp.name)
        tmp.unlink(missing_ok=True)


def _duration(info: dict) -> float | None:
    raw = info.get("format", {}).get("duration")
    if raw is None:
        video = _video_stream(info)
        raw = video.get("duration") if video else None
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def _has_audio(info: dict) -> bool:
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def check_normalized(path: Path, src_info: dict) -> tuple[dict | None, str]:
    """Verifică dacă `path` e o normalizare completă a sursei descrise de `src_info`.

    Întoarce (ffprobe-ul lui path, "") dacă e în regulă, altfel (None, motivul).
    Prinde fișierele parțiale/corupte: fără moov, fără stream-uri, durată mai scurtă.
    """
    try:
        info = probe(path)
    except IngestError as e:
        return None, str(e)
    video = _video_stream(info)
    if video is None:
        return None, "nu are stream video"
    if needs_normalize(info):
        return None, f"nu e H.264 ≤{MAX_HEIGHT}p ({video.get('codec_name')}, {video.get('height')}p)"
    if _has_audio(src_info) and not _has_audio(info):
        return None, "a pierdut stream-ul audio"
    src_d, d = _duration(src_info), _duration(info)
    if src_d is not None and (d is None or abs(d - src_d) > max(DURATION_TOLERANCE_S, 0.01 * src_d)):
        return None, f"durata {d}s nu se potrivește cu originalul ({src_d:.2f}s)"
    return info, ""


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


def run_ffmpeg_with_progress(
    cmd: list[str], duration: float | None, on_fraction: OnProgress | None = None
) -> None:
    """Rulează `cmd` (ffmpeg ...) cu `-progress pipe:1 -nostats` și raportează out_time_us/durata.

    Ridică subprocess.CalledProcessError (cu stderr) dacă ffmpeg iese cu cod ≠ 0, ca
    subprocess.run(check=True). stderr merge într-un fișier temporar, nu într-un pipe:
    ffmpeg poate scrie mult pe stderr (o eroare per cadru) și un pipe plin l-ar bloca
    cât timp noi citim stdout.
    """
    cmd = [cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]]
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8", errors="replace"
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


def _encoder_progress(name: str, on_progress: OnProgress | None) -> OnProgress:
    """Loghează „ingest: <encoder> 40%” la fiecare 10% și trimite fracțiunea mai departe."""
    last_decile = 0

    def _cb(fraction: float) -> None:
        nonlocal last_decile
        decile = int(fraction * 10 + 1e-9)
        if decile > last_decile:
            last_decile = decile
            log.info("ingest: %s %d%%", name, decile * 10)
        if on_progress is not None:
            on_progress(fraction)

    return _cb


def normalize(
    src: Path,
    dst: Path,
    src_info: dict | None = None,
    on_progress: OnProgress | None = None,
) -> tuple[str, dict]:
    """Re-encodează src în dst (H.264 ≤1080p + AAC 160k); întoarce (encoder, ffprobe dst).

    Încearcă h264_nvenc; dacă eșuează (build fără nvenc, fără GPU, driver vechi) sau
    produce un fișier incomplet, reia cu libx264. Scrie într-un temporar unic per proces,
    îl verifică și abia apoi îl redenumește în dst (rename atomic pe același disc).

    on_progress(fraction) primește progresul encodării curente (0 → 1); dacă nvenc
    eșuează și trecem pe libx264, progresul o ia de la 0.
    """
    if src.resolve() == dst.resolve():
        raise IngestError(f"Normalizarea nu poate citi și scrie același fișier: {src}")
    if src_info is None:
        src_info = probe(src)

    tmp = _tmp_path(dst)
    errors: list[str] = []
    for name, args in ENCODERS:
        t0 = time.perf_counter()
        try:
            run_ffmpeg_with_progress(
                _encode_cmd(src, tmp, args),
                _duration(src_info),
                _encoder_progress(name, on_progress),
            )
        except subprocess.CalledProcessError as e:
            tmp.unlink(missing_ok=True)
            errors.append(f"{name}: {e.stderr.strip()}")
            log.warning("ingest: encodarea cu %s a eșuat, încerc următorul encoder", name)
            continue
        info, reason = check_normalized(tmp, src_info)
        if info is None:
            tmp.unlink(missing_ok=True)
            errors.append(f"{name}: output invalid — {reason}")
            log.warning("ingest: outputul %s e invalid (%s), încerc următorul encoder", name, reason)
            continue
        tmp.replace(dst)
        log.info("ingest: normalizat cu %s în %.1fs", name, time.perf_counter() - t0)
        return name, info
    raise IngestError("Normalizarea video-ului a eșuat:\n" + "\n".join(errors))


def prepare_input(
    job_dir: Path, on_progress: OnProgress | None = None
) -> tuple[Path, dict, Path]:
    """Asigură că job_dir/input.mp4 e H.264 ≤1080p.

    Întoarce (input.mp4, ffprobe-ul lui, sursa audio). Sursa audio e originalul
    când există — audio-ul pentru Whisper nu trece prin re-encodarea AAC.

    Dacă inputul trebuie normalizat, e redenumit întâi în original.<ext>, apoi
    encodat într-un temporar și redenumit în input.mp4. Cât timp există
    original.*, input.mp4 e doar un fișier derivat: dacă lipsește sau e
    incomplet/corupt (de la o rulare întreruptă), e refăcut din original.
    """
    video = job_dir / INPUT_NAME
    original = _find_original(job_dir)

    if original is None:
        if not video.exists():
            raise IngestError(f"Lipsește fișierul de intrare: {video}")
        info = probe(video)
        if not needs_normalize(info):
            return video, info, video
        original = job_dir / f"{ORIGINAL_STEM}{video.suffix or '.mp4'}"
        video.replace(original)
        log.info("ingest: %s păstrat ca %s, normalizez", INPUT_NAME, original.name)
        src_info = info
    else:
        src_info = probe(original)
        if video.exists():
            info, reason = check_normalized(video, src_info)
            if info is not None:
                return video, info, original
            log.warning("ingest: %s e invalid (%s), îl refac din %s", video.name, reason, original.name)
            video.unlink()
        else:
            log.info("ingest: reiau normalizarea din %s", original.name)

    _, info = normalize(original, video, src_info, on_progress)
    return video, info, original


def extract_audio(video: Path, out_wav: Path) -> None:
    """Extrage audio mono 16 kHz PCM s16le (formatul preferat de Whisper)."""
    tmp = _tmp_path(out_wav)
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v", "error",
                "-i", str(video),
                "-map", "0:a:0",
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
        raise IngestError(f"Extragerea audio din {video.name} a eșuat: {e.stderr.strip()}") from e
    # Redenumim doar la final, ca un audio.wav parțial să nu păcălească cache-ul.
    tmp.replace(out_wav)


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
    with _job_lock(job_dir):
        _remove_stale_tmp(job_dir)
        video, info, audio_src = prepare_input(job_dir, lambda f: report(NORMALIZE_SHARE * f))

        meta = meta_from_probe(info)
        if not meta.has_audio:
            raise IngestError(
                f"{video} nu are stream audio — Clipper are nevoie de vorbire ca să aleagă clipurile."
            )

        extract_audio(audio_src, audio_path)
        # meta.json se scrie ultimul: dacă există, audio.wav e deja complet.
        write_json(meta_path, meta)
    report(1.0)
    log.info(
        "ingest: %.1fs, %dx%d, %.3f fps, audio din %s",
        meta.duration,
        meta.width,
        meta.height,
        meta.fps,
        audio_src.name,
    )
