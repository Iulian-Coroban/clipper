"""
Pasul 8: render.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/input.mp4
         data/jobs/{job_id}/clips.json (app.schemas.Clips)
         data/jobs/{job_id}/reframe/{clip_id}.json (app.schemas.Reframe), opțional
         data/jobs/{job_id}/subs/{clip_id}.ass, opțional
Scrie: data/jobs/{job_id}/out/{clip_id}.mp4 + out/{clip_id}.jpg, câte unul per clip

Pentru fiecare clip:
  1. taie [start, end] din input.mp4 (`-ss` înainte de `-i`: căutare rapidă,
     iar re-encodarea face tăietura precisă; timpii clipului încep de la 0,
     la fel ca timpii din .ass și din keyframe-urile Reframe);
  2. crop 9:16 — după reframe/{clip_id}.json dacă există (x liniar pe bucăți
     între keyframe-uri, sau fundal blurat pentru mode="blur_fallback"),
     altfel crop fix pe centru;
  3. scale la 1080x1920 și arde subs/{clip_id}.ass (fonturi din backend/fonts);
  4. encodează cu h264_nvenc, iar dacă nu merge, cu libx264; audio AAC 160k;
  5. extrage un thumbnail out/{clip_id}.jpg din clipul randat.

Cache per clip: dacă out/{clip_id}.mp4 și out/{clip_id}.jpg există și
force=False, clipul e sărit (dacă lipsește doar thumbnail-ul, se refă doar el).
"""

from __future__ import annotations

import logging
import subprocess
from itertools import pairwise
from pathlib import Path

from app.config import Settings
from app.pipeline.ingest import probe
from app.schemas import Clip, Clips, Meta, Reframe, read_json

log = logging.getLogger(__name__)

INPUT_NAME = "input.mp4"
META_NAME = "meta.json"
CLIPS_NAME = "clips.json"

OUT_W = 1080
OUT_H = 1920
THUMB_AT_S = 1.0

FONTS_DIR = Path(__file__).resolve().parents[2] / "fonts"  # backend/fonts (în Docker: /app/fonts)

NVENC_ARGS = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0"]
X264_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]
ENCODERS: list[tuple[str, list[str]]] = [("h264_nvenc", NVENC_ARGS), ("libx264", X264_ARGS)]


class RenderError(RuntimeError):
    """Un clip nu poate fi randat (lipsește inputul, ffmpeg eșuează etc.)."""


# ---------------------------------------------------------------- escaping ffmpeg


def _escape_filter_value(value: str) -> str:
    """Escape pe două niveluri (opțiune de filtru, apoi filtergraph) pentru o cale.

    Nivelul 1 (valoarea opțiunii): `\\`, `'` și `:`.
    Nivelul 2 (filtergraph): `\\`, `'`, `[`, `]`, `,`, `;`.
    """
    for ch in ("\\", "'", ":"):
        value = value.replace(ch, "\\" + ch)
    for ch in ("\\", "'", "[", "]", ",", ";"):
        value = value.replace(ch, "\\" + ch)
    return value


# ---------------------------------------------------------------- crop


def _even(n: float) -> int:
    return max(2, int(n) // 2 * 2)


def _fmt(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".") or "0"


def crop_x_expr(keyframes: list[tuple[float, float]]) -> str:
    """Expresie ffmpeg pentru x(t): liniară pe bucăți între keyframe-uri, constantă la capete.

    `keyframes` = [(t, x)] cu t relativ la începutul clipului, deja în pixelii inputului.
    """
    if not keyframes:
        raise ValueError("crop_x_expr are nevoie de cel puțin un keyframe")
    kfs = sorted(keyframes)
    # Keyframe-urile consecutive cu același x nu schimbă nimic — mai puține if-uri imbricate.
    dedup = [kfs[0]]
    for t, x in kfs[1:]:
        if t <= dedup[-1][0]:
            continue
        dedup.append((t, x))
    if len(dedup) == 1:
        return _fmt(dedup[0][1])

    expr = _fmt(dedup[-1][1])
    for (t0, x0), (t1, x1) in reversed(list(pairwise(dedup))):
        piece = _fmt(x0) if x0 == x1 else f"{_fmt(x0)}+({_fmt(x1 - x0)})*(t-{_fmt(t0)})/{_fmt(t1 - t0)}"
        expr = f"if(lt(t,{_fmt(t1)}),{piece},{expr})"
    return f"if(lt(t,{_fmt(dedup[0][0])}),{_fmt(dedup[0][1])},{expr})"


def _subs_filter(subs: Path | None, fonts_dir: Path | None) -> str:
    if subs is None:
        return ""
    f = f",ass=filename={_escape_filter_value(str(subs.resolve()))}"
    if fonts_dir is not None:
        f += f":fontsdir={_escape_filter_value(str(fonts_dir.resolve()))}"
    return f


def build_filter(
    src_w: int,
    src_h: int,
    reframe: Reframe | None,
    subs: Path | None = None,
    fonts_dir: Path | None = None,
) -> str:
    """Filtergraph-ul video (intrare [0:v], ieșire [v]) pentru un clip."""
    tail = f"{_subs_filter(subs, fonts_dir)},setsar=1,format=yuv420p[v]"

    if reframe is not None and reframe.mode == "blur_fallback":
        return (
            "[0:v]split[a][b];"
            f"[a]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUT_W}:{OUT_H},boxblur=20[bg];"
            f"[b]scale={OUT_W}:-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2{tail}"
        )

    if reframe is not None and reframe.keyframes:
        # Reframe-ul e calculat pe dimensiunile lui; le aducem la ale inputului real.
        sx = src_w / reframe.src_w if reframe.src_w else 1.0
        sy = src_h / reframe.src_h if reframe.src_h else 1.0
        crop_w = min(_even(reframe.crop_w * sx), _even(src_w))
        crop_h = min(_even(reframe.crop_h * sy), _even(src_h))
        max_x = src_w - crop_w
        kfs = [(k.t, min(max(k.x * sx, 0.0), max_x)) for k in reframe.keyframes]
        x = crop_x_expr(kfs)
    else:
        crop_h = _even(src_h)
        crop_w = min(_even(crop_h * 9 / 16), _even(src_w))
        x = _fmt((src_w - crop_w) / 2)
    y = _fmt((src_h - crop_h) / 2)

    return f"[0:v]crop=w={crop_w}:h={crop_h}:x='{x}':y={y},scale={OUT_W}:{OUT_H}{tail}"


# ---------------------------------------------------------------- comenzi ffmpeg


def render_cmd(src: Path, dst: Path, clip: Clip, vfilter: str, video_args: list[str]) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-ss", _fmt(clip.start),
        "-i", str(src),
        "-t", _fmt(clip.end - clip.start),
        "-filter_complex", vfilter,
        "-map", "[v]",
        "-map", "0:a:0?",
        *video_args,
        "-c:a", "aac",
        "-b:a", "160k",
        "-movflags", "+faststart",
        str(dst),
    ]


def thumbnail_cmd(video: Path, dst: Path, at: float) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-ss", _fmt(at),
        "-i", str(video),
        "-frames:v", "1",
        "-q:v", "3",
        str(dst),
    ]


def _tmp(path: Path) -> Path:
    return path.with_name(path.stem + ".tmp" + path.suffix)


def _source_size(job_dir: Path, src: Path) -> tuple[int, int]:
    meta_path = job_dir / META_NAME
    if meta_path.exists():
        meta = read_json(meta_path, Meta)
        return meta.width, meta.height
    stream = next((s for s in probe(src).get("streams", []) if s.get("codec_type") == "video"), None)
    if stream is None:
        raise RenderError(f"{src} nu are stream video.")
    return int(stream["width"]), int(stream["height"])


class _Encoder:
    """Ține minte encoderele care au eșuat, ca să nu reîncercăm nvenc la fiecare clip."""

    def __init__(self) -> None:
        self.broken: set[str] = set()

    def encode(self, src: Path, dst: Path, clip: Clip, vfilter: str) -> str:
        tmp = _tmp(dst)
        errors: list[str] = []
        for name, args in ENCODERS:
            if name in self.broken:
                continue
            try:
                subprocess.run(
                    render_cmd(src, tmp, clip, vfilter, args),
                    check=True,
                    capture_output=True,
                    text=True,
                )
            except subprocess.CalledProcessError as e:
                tmp.unlink(missing_ok=True)
                errors.append(f"{name}: {e.stderr.strip()}")
                log.warning("render: %s a eșuat cu %s, încerc următorul encoder", clip.id, name)
                self.broken.add(name)
                continue
            tmp.replace(dst)
            return name
        # Dacă toate encoderele au eșuat, problema e probabil în clip (filtru, input), nu în
        # encoder — le dăm o nouă șansă la următorul clip.
        self.broken.clear()
        raise RenderError(f"Randarea clipului {clip.id} a eșuat:\n" + "\n".join(errors))


def make_thumbnail(video: Path, dst: Path, duration: float) -> None:
    at = min(THUMB_AT_S, max(duration / 2, 0.0))
    tmp = _tmp(dst)
    try:
        subprocess.run(thumbnail_cmd(video, tmp, at), check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        tmp.unlink(missing_ok=True)
        raise RenderError(f"Thumbnail-ul pentru {video.name} a eșuat: {e.stderr.strip()}") from e
    tmp.replace(dst)


# ---------------------------------------------------------------- run


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    clips = read_json(job_dir / CLIPS_NAME, Clips)
    out_dir = job_dir / "out"

    def done(c: Clip) -> bool:
        return (out_dir / f"{c.id}.mp4").exists() and (out_dir / f"{c.id}.jpg").exists()

    pending = [c for c in clips.clips if force or not done(c)]
    if not pending:
        log.info("render: toate cele %d clipuri există, sar pasul", len(clips.clips))
        return

    src = job_dir / INPUT_NAME
    if not src.exists():
        raise RenderError(f"Lipsește {src} — rulează întâi pasul ingest.")
    src_w, src_h = _source_size(job_dir, src)

    fonts_dir = FONTS_DIR if FONTS_DIR.is_dir() else None
    if fonts_dir is None:
        log.warning("render: %s nu există, libass va folosi fonturile sistemului", FONTS_DIR)

    out_dir.mkdir(parents=True, exist_ok=True)
    encoder = _Encoder()

    for clip in pending:
        if clip.end <= clip.start:
            raise RenderError(f"Clipul {clip.id} are end <= start ({clip.start}, {clip.end}).")
        mp4 = out_dir / f"{clip.id}.mp4"
        jpg = out_dir / f"{clip.id}.jpg"
        duration = clip.end - clip.start

        if force or not mp4.exists():
            reframe_path = job_dir / "reframe" / f"{clip.id}.json"
            reframe = read_json(reframe_path, Reframe) if reframe_path.exists() else None
            if reframe is None:
                log.info("render: %s fără reframe, crop pe centru", clip.id)

            subs = job_dir / "subs" / f"{clip.id}.ass"
            if not subs.exists():
                log.warning("render: %s nu are %s, randez fără subtitrări", clip.id, subs.name)
                subs = None

            vfilter = build_filter(src_w, src_h, reframe, subs, fonts_dir)
            name = encoder.encode(src, mp4, clip, vfilter)
            log.info("render: %s (%.1fs) cu %s", mp4, duration, name)

        make_thumbnail(mp4, jpg, duration)
        log.info("render: %s", jpg)
