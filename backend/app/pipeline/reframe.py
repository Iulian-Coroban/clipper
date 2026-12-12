"""
Pasul 6: reframe.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/input.mp4
         data/jobs/{job_id}/clips.json (app.schemas.Clips)
Scrie: data/jobs/{job_id}/reframe/{clip_id}.json (app.schemas.Reframe), câte unul per clip

Pentru fiecare clip, decide unde se așază fereastra 9:16 (crop_w x src_h) în
cadrul 16:9, ca să urmărească fața principală:

  1. OpenCV sare la clip.start (CAP_PROP_POS_MSEC) și eșantionează ~4 fps:
     grab() pe toate cadrele, retrieve() doar pe cele folosite;
  2. detecție de fețe cu YuNet (cv2.FaceDetectorYN). MediaPipe short-range
     (blaze_face_short_range) a fost testat pe ep1 și rata fețele din cadrele
     largi (doi oameni la masă) și invitatul cu cagulă — e făcut pentru fețe
     la < 2 m de cameră;
  3. se ignoră fețele mici (< 12% din înălțime) și cele din partea de jos a
     cadrului — la Poligraf, overlay-ul cu fața invitatului din colțul
     stânga-jos e detectat în aproape fiecare cadru;
  4. din ce rămâne se alege fața cea mai mare; dacă mai multe au mărimi
     apropiate (cadru larg), o păstrăm pe cea urmărită deja, ca să nu sară;
  5. x = centru − crop_w/2, limitat la [0, src_w − crop_w];
  6. netezire: mediană + EMA, separat pe fiecare „plan” (un salt mai mare de
     15% din crop_w între două eșantioane e o tăietură de cameră: acolo
     crop-ul sare, nu alunecă);
  7. ~1 keyframe/s, cu timpi relativi la clip.start;
  8. dacă sub 50% din cadrele eșantionate au o față → mode="blur_fallback".

Dacă reframe/{clip_id}.json există deja pentru un clip și force=False,
clipul respectiv este sărit.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Protocol

import cv2
import numpy as np

from app.config import Settings
from app.schemas import Clip, Clips, Keyframe, Reframe, read_json, write_json

log = logging.getLogger(__name__)

INPUT_NAME = "input.mp4"
CLIPS_NAME = "clips.json"

MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "face_detection_yunet_2023mar.onnx"

SAMPLE_FPS = 4.0
DETECT_WIDTH = 960  # YuNet rulează pe cadrul micșorat; fețele din cadrele largi rămân ~80 px
SCORE_THRESHOLD = 0.7
MIN_FACE_FRAC = 0.12  # fețe mai mici de 12% din înălțime = overlay-uri / fundal
MAX_FACE_CENTER_Y = 0.8  # centrul feței în ultima cincime a cadrului = overlay
SIMILAR_SIZE = 0.8  # fețe cu ≥80% din lățimea celei mai mari concurează pe continuitate
MIN_FACE_RATIO = 0.5  # sub atât → blur_fallback

MEDIAN_WINDOW = 5  # eșantioane (~1,25 s la 4 fps)
EMA_ALPHA = 0.3
KEYFRAME_INTERVAL_S = 1.0
# Salt între două eșantioane (0,24 s) peste care considerăm tăietură de cameră, nu mișcare.
# La Poligraf, planurile diferite au fețele tot pe lângă centru (salturi de 100–300 px),
# iar mișcarea reală a capului e ~30 px între eșantioane.
CUT_JUMP_FRAC = 0.15  # din crop_w (~90 px la 1080p)
CUT_EPS_S = 0.01  # la o tăietură: keyframe cu poziția veche chiar înainte de cea nouă


class ReframeError(RuntimeError):
    """Reîncadrarea nu poate rula (lipsește video-ul, modelul etc.)."""


@dataclass(frozen=True)
class Face:
    cx: float
    cy: float
    w: float
    h: float
    score: float


class Detector(Protocol):
    def detect(self, frame_bgr: np.ndarray) -> list[Face]: ...


class YuNetDetector:
    """cv2.FaceDetectorYN pe cadrul micșorat la DETECT_WIDTH; coordonatele revin în pixelii sursei."""

    def __init__(self, model: Path, src_w: int, src_h: int) -> None:
        if not model.exists():
            raise ReframeError(f"Lipsește modelul YuNet: {model}")
        self.scale = min(1.0, DETECT_WIDTH / src_w)
        self.size = (round(src_w * self.scale), round(src_h * self.scale))
        self.det = cv2.FaceDetectorYN.create(str(model), "", self.size, SCORE_THRESHOLD, 0.3, 5000)

    def detect(self, frame_bgr: np.ndarray) -> list[Face]:
        img = frame_bgr
        if (img.shape[1], img.shape[0]) != self.size:
            img = cv2.resize(img, self.size, interpolation=cv2.INTER_AREA)
        _, faces = self.det.detect(img)
        if faces is None:
            return []
        s = 1.0 / self.scale
        return [
            Face(
                cx=(x + w / 2) * s,
                cy=(y + h / 2) * s,
                w=w * s,
                h=h * s,
                score=score,
            )
            # YuNet întoarce float32; convertim ca să nu ajungă 633.5999755859375 în JSON.
            for x, y, w, h, score in ((float(v) for v in (*f[:4], f[-1])) for f in faces)
        ]


def make_detector(src_w: int, src_h: int) -> Detector:
    return YuNetDetector(MODEL_PATH, src_w, src_h)


# ---------------------------------------------------------------- alegerea feței


def filter_faces(faces: list[Face], src_h: int) -> list[Face]:
    """Scoate fețele prea mici și pe cele din josul cadrului (overlay-uri)."""
    return [
        f for f in faces if f.h >= MIN_FACE_FRAC * src_h and f.cy <= MAX_FACE_CENTER_Y * src_h
    ]


def pick_face(faces: list[Face], prev_cx: float | None) -> Face | None:
    """Fața cea mai mare; între fețe de mărime apropiată, cea mai aproape de cea urmărită."""
    if not faces:
        return None
    largest = max(faces, key=lambda f: f.w)
    if prev_cx is None:
        return largest
    close = [f for f in faces if f.w >= SIMILAR_SIZE * largest.w]
    return min(close, key=lambda f: abs(f.cx - prev_cx))


def track(samples: list[list[Face]], src_h: int) -> list[float | None]:
    """Centrul X al feței urmărite pentru fiecare eșantion (None = nicio față)."""
    centers: list[float | None] = []
    prev: float | None = None
    for faces in samples:
        face = pick_face(filter_faces(faces, src_h), prev)
        if face is not None:
            prev = face.cx
        centers.append(None if face is None else face.cx)
    return centers


# ---------------------------------------------------------------- netezire / keyframes


def _median_filter(values: list[float], window: int) -> list[float]:
    half = window // 2
    return [median(values[max(0, i - half) : i + half + 1]) for i in range(len(values))]


def _ema(values: list[float], alpha: float) -> list[float]:
    out: list[float] = []
    for v in values:
        out.append(v if not out else alpha * v + (1 - alpha) * out[-1])
    return out


def _fill_gaps(centers: list[float | None]) -> list[float]:
    """Eșantioanele fără față țin poziția anterioară (la început: prima poziție cunoscută)."""
    first = next(c for c in centers if c is not None)
    out: list[float] = []
    for c in centers:
        out.append(c if c is not None else (out[-1] if out else first))
    return out


def _split_shots(values: list[float], jump: float) -> list[tuple[int, int]]:
    """Intervale [i, j) între salturi mai mari decât `jump` (tăieturi de cameră)."""
    bounds = [0] + [i for i in range(1, len(values)) if abs(values[i] - values[i - 1]) > jump]
    return list(zip(bounds, bounds[1:] + [len(values)], strict=True))


def keyframes_from_track(
    times: list[float], centers: list[float | None], crop_w: int, src_w: int
) -> list[Keyframe]:
    """Mediană + EMA pe fiecare plan, apoi ~1 keyframe/s; x = colțul stâng al crop-ului."""
    if not any(c is not None for c in centers):
        return []
    filled = _fill_gaps(centers)
    # Mediana întâi și pentru detectarea tăieturilor: un singur cadru greșit nu e un plan nou.
    med = _median_filter(filled, MEDIAN_WINDOW)
    max_x = src_w - crop_w
    # Eșantionul cel mai apropiat de 1 s, nu primul de după (la 25 fps pasul e 0,24 s).
    dt = median(b - a for a, b in pairwise(times)) if len(times) > 1 else 0.0
    min_gap = KEYFRAME_INTERVAL_S - dt / 2

    kfs: list[Keyframe] = []
    for i, j in _split_shots(med, CUT_JUMP_FRAC * crop_w):
        smooth = _ema(_median_filter(filled[i:j], MEDIAN_WINDOW), EMA_ALPHA)
        xs = [min(max(c - crop_w / 2, 0.0), max_x) for c in smooth]
        ts = times[i:j]
        if kfs and ts[0] - CUT_EPS_S > kfs[-1].t:
            kfs.append(Keyframe(t=round(ts[0] - CUT_EPS_S, 3), x=kfs[-1].x))  # tăietură, nu pan
        last_t = None
        for k, (t, x) in enumerate(zip(ts, xs, strict=True)):
            if last_t is None or t - last_t >= min_gap or k == len(ts) - 1:
                kfs.append(Keyframe(t=round(t, 3), x=round(x, 1)))
                last_t = t
    return kfs


# ---------------------------------------------------------------- video


def sample_frames(
    cap: cv2.VideoCapture, start: float, end: float, detector: Detector
) -> tuple[list[float], list[list[Face]]]:
    """Detecții la ~SAMPLE_FPS în [start, end]; timpii sunt relativi la start."""
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, round(fps / SAMPLE_FPS))
    n_frames = round((end - start) * fps)

    cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000.0)
    times: list[float] = []
    samples: list[list[Face]] = []
    for i in range(n_frames):
        if not cap.grab():
            break
        if i % step:
            continue
        ok, frame = cap.retrieve()
        if not ok:
            break
        times.append(i / fps)
        samples.append(detector.detect(frame))
    return times, samples


def crop_width(src_w: int, src_h: int) -> int:
    """Lățimea pară a ferestrei 9:16 pe toată înălțimea (aceeași formulă ca în render)."""
    return min(max(2, int(src_h * 9 / 16) // 2 * 2), src_w)


def reframe_clip(
    cap: cv2.VideoCapture, clip: Clip, detector: Detector, src_w: int, src_h: int
) -> Reframe:
    crop_w = crop_width(src_w, src_h)
    times, samples = sample_frames(cap, clip.start, clip.end, detector)
    centers = track(samples, src_h)
    found = sum(c is not None for c in centers)
    ratio = found / len(centers) if centers else 0.0

    if ratio < MIN_FACE_RATIO:
        log.info(
            "reframe: %s — față în %d/%d cadre (%.0f%%), blur_fallback",
            clip.id, found, len(centers), 100 * ratio,
        )
        return Reframe(
            mode="blur_fallback", src_w=src_w, src_h=src_h, crop_w=crop_w, crop_h=src_h, keyframes=[]
        )

    kfs = keyframes_from_track(times, centers, crop_w, src_w)
    log.info(
        "reframe: %s — față în %d/%d cadre (%.0f%%), %d keyframe-uri",
        clip.id, found, len(centers), 100 * ratio, len(kfs),
    )
    return Reframe(
        mode="face", src_w=src_w, src_h=src_h, crop_w=crop_w, crop_h=src_h, keyframes=kfs
    )


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    clips = read_json(job_dir / CLIPS_NAME, Clips)
    out_dir = job_dir / "reframe"

    pending = [c for c in clips.clips if force or not (out_dir / f"{c.id}.json").exists()]
    if not pending:
        log.info("reframe: toate cele %d fișiere există, sar pasul", len(clips.clips))
        return

    video = job_dir / INPUT_NAME
    if not video.exists():
        raise ReframeError(f"Lipsește {video} — rulează întâi pasul ingest.")
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise ReframeError(f"OpenCV nu poate deschide {video}.")
    try:
        src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        detector = make_detector(src_w, src_h)
        out_dir.mkdir(parents=True, exist_ok=True)
        for clip in pending:
            reframe = reframe_clip(cap, clip, detector, src_w, src_h)
            # Scriere atomică: un .json parțial nu trebuie să păcălească cache-ul.
            path = out_dir / f"{clip.id}.json"
            tmp = path.with_name(path.stem + ".tmp.json")
            write_json(tmp, reframe)
            tmp.replace(path)
    finally:
        cap.release()
