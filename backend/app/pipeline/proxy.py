"""
Proxy video pentru editorul din frontend (nu e un pas din run.py).

Responsabil: Persoana 1 (video).

Citește: sursa jobului (meta.json → source_path)
Scrie: data/jobs/{job_id}/proxy.mp4 — tot episodul, 480p H.264 + AAC, faststart

De ce: ingest nu mai re-encodează episodul, deci pentru o sursă 4K AV1 nu
mai există un input.mp4 pe care browserul să-l poată reda. ClipEditor are
nevoie de episodul întreg (cu timpii originali) ca să muți start/end; proxy-ul
e mic (~100–200 MB pe 20 min) și se redă oriunde.

Rulează în fundal, ca job RQ separat (app.worker.generate_proxy), pus în coadă
după transcribe — pipeline-ul nu îl așteaptă. Până e gata, API-ul nu dă
source_url pentru sursele 4K/AV1 și editorul folosește clipul randat.

Proxy-ul se face și când sursa e deja H.264 ≤1080p (rămasă input.mp4): acela e
uploadul brut, posibil fără faststart, cu bitrate mare și GOP lung. Până e gata
proxy-ul, source_url cade pe input.mp4.

CLI: python -m app.pipeline.proxy data/jobs/{job_id} [--force]
"""

from __future__ import annotations

import argparse
import fcntl
import logging
import subprocess
import time
from pathlib import Path

from app.config import Settings, get_settings
from app.pipeline.ingest import (
    _tmp_path,
    logged_progress,
    run_ffmpeg_with_progress,
    source_video,
)
from app.schemas import Meta, read_json

log = logging.getLogger(__name__)

PROXY_NAME = "proxy.mp4"
LOCK_NAME = ".proxy.lock"
PROXY_HEIGHT = 480

# -forced-idr 1: fără el, h264_nvenc ignoră -force_key_frames și păstrează GOP-ul implicit
# (250 de cadre, 8,3 s la 30 fps) — seek-ul din editor ar rămâne lent. Măsurat pe ep1.
NVENC_ARGS = [
    "-c:v",
    "h264_nvenc",
    "-preset",
    "p4",
    "-rc",
    "vbr",
    "-cq",
    "30",
    "-b:v",
    "0",
    "-forced-idr",
    "1",
]
X264_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "28"]
ENCODERS: list[tuple[str, list[str]]] = [("h264_nvenc", NVENC_ARGS), ("libx264", X264_ARGS)]


class ProxyError(RuntimeError):
    """Proxy-ul nu a putut fi generat."""


def proxy_cmd(src: Path, dst: Path, video_args: list[str]) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        f"scale=-2:'min({PROXY_HEIGHT},ih)'",
        *video_args,
        # Keyframe la fiecare secundă: seek-ul din ClipEditor nu mai decodează un GOP lung.
        "-force_key_frames",
        "expr:gte(t,n_forced*1)",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(dst),
    ]


def run(job_dir: Path, settings: Settings, force: bool = False) -> Path | None:
    """Generează proxy.mp4; întoarce calea, sau None dacă nu e nevoie / rulează deja."""
    out = job_dir / PROXY_NAME
    if not force and out.exists():
        log.info("proxy: %s există, sar", out)
        return out
    # Proxy și când sursa a rămas input.mp4 (H.264 ≤1080p): e uploadul brut, poate
    # avea moov-ul la final (browserul îl descarcă întreg înainte să redea), bitrate
    # mare și keyframe-uri rare (seek lent în editor).

    src, _, _ = source_video(job_dir)
    meta_path = job_dir / "meta.json"
    duration = read_json(meta_path, Meta).duration if meta_path.exists() else None

    with open(job_dir / LOCK_NAME, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.info("proxy: alt proces generează deja proxy-ul pentru %s", job_dir.name)
            return None

        tmp = _tmp_path(out)
        errors: list[str] = []
        for name, args in ENCODERS:
            t0 = time.perf_counter()
            try:
                run_ffmpeg_with_progress(
                    proxy_cmd(src, tmp, args),
                    duration,
                    logged_progress(name, None, step="proxy", logger=log),
                )
            except subprocess.CalledProcessError as e:
                tmp.unlink(missing_ok=True)
                errors.append(f"{name}: {e.stderr.strip()}")
                log.warning("proxy: %s a eșuat, încerc următorul encoder", name)
                continue
            tmp.replace(out)
            log.info("proxy: %s gata cu %s în %.1fs", out, name, time.perf_counter() - t0)
            return out
    raise ProxyError("Generarea proxy-ului a eșuat:\n" + "\n".join(errors))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generează proxy.mp4 (480p) pentru un job")
    parser.add_argument("job_dir", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    run(args.job_dir, get_settings(), args.force)


if __name__ == "__main__":
    main()
