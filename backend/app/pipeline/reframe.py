"""
Pasul 6: reframe.

Responsabil: Persoana 1 (video).

Citește: sursa jobului (meta.json → source_path: original.* sau input.mp4)
         data/jobs/{job_id}/clips.json (app.schemas.Clips)
Scrie: data/jobs/{job_id}/reframe/{clip_id}.json (app.schemas.Reframe), câte unul per clip

Pentru fiecare clip, decide unde se așază fereastra 9:16 (crop_w x src_h) în
cadrul 16:9, ca să urmărească fața principală:

  1. ffmpeg decodează doar intervalul clipului din SURSĂ (`-ss` înainte de `-i`,
     `fps=4`, scalat la 640 px lățime, rawvideo bgr24 pe stdout). OpenCV din
     opencv-python-headless nu decodează garantat AV1, iar sursa nu mai e
     re-encodată la ingest. Coordonatele fețelor sunt scalate înapoi la sursă;
  2. detecție de fețe cu YuNet (cv2.FaceDetectorYN). MediaPipe short-range
     (blaze_face_short_range) a fost testat pe ep1 și rata fețele din cadrele
     largi (doi oameni la masă) și invitatul cu cagulă — e făcut pentru fețe
     la < 2 m de cameră;
  3. se ignoră fețele mici (< 12% din înălțime) și cele din partea de jos a
     cadrului — la Poligraf, overlay-ul cu fața invitatului din colțul
     stânga-jos e detectat în aproape fiecare cadru;
  4. din ce rămâne se alege fața urmărită — cu settings.reframe_stable=True
     (implicit), track_stable() nu schimbă ținta decât la o tăietură de
     cameră sau după o poziție confirmată pe mai multe eșantioane la rând
     (vezi constantele STABLE_* și diagnosticul de mai jos, în fișier);
     cu False, algoritmul vechi — pick_face() alege fața cea mai mare, iar
     între fețe de mărime apropiată (cadru larg) pe cea mai aproape de cea
     urmărită anterior;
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
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Protocol

import cv2
import numpy as np

from app.config import Settings
from app.pipeline.ingest import IngestError, source_video
from app.schemas import Clip, Clips, Keyframe, Reframe, read_json, write_json

log = logging.getLogger(__name__)

CLIPS_NAME = "clips.json"

MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "face_detection_yunet_2023mar.onnx"

SAMPLE_FPS = 4.0
ANALYSIS_WIDTH = (
    640  # ffmpeg scalează cadrele; fețele din cadrele largi rămân ~50 px (YuNet: ≥~20 px)
)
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

# --- REFRAME_STABLE: track_stable (vezi mai jos) -----------------------------
#
# Diagnostic (job 36071bea6fb5, cele 6 clipuri, vezi data/debug/reframe_before.png):
# încadrarea nu tremura fin — sărea susținut între cele două fețe (Selly/invitat)
# pentru 1-4 secunde, apoi revenea aproape exact la poziția inițială. Nu erau
# tăieturi de cameră (acelea ar rămâne pe noul plan, nu s-ar întoarce). Cauza:
# pick_face() alege fața cea mai apropiată de prev_cx; dacă fața urmărită
# lipsește o singură dată (ocluzie, clipire, unghi), prev_cx sare pe cealaltă
# față — iar din acel punct, ea e "cea mai apropiată de prev_cx" și rămâne
# ținta, uneori mai multe secunde, până revine ambiguitatea invers. Mediana pe
# 5 eșantioane (~1,25 s) nu ajută, fiindcă blocarea durează mai mult decât
# fereastra ei.
#
# track_stable() rezolvă asta unificând toate cele trei variante posibile
# într-o singură trecere: zonă moartă (o poziție nouă sub STABLE_DEAD_ZONE_FRAC
# nu contează deloc), histerezis + durată minimă (o poziție candidată devine
# ținta nouă doar după ce a fost cea mai apropiată STABLE_MIN_CONFIRM_S la
# rând — un singur cadru greșit nu mai deturnează nimic) și lipire de ținta
# urmărită (după o mutare, stă pe loc cel puțin STABLE_MIN_HOLD_S). Tăieturile
# de cameră tot sar imediat — folosesc același CUT_JUMP_FRAC de mai sus, nu o
# constantă nouă, ca pragul "ăsta e cu siguranță alt plan" să rămână unic.
STABLE_DEAD_ZONE_FRAC = 0.03  # din crop_w (~36 px la 1214 px) — sub atât, zgomot, nu mișcare
STABLE_MIN_CONFIRM_S = 0.9  # cât trebuie să fie stabilă o poziție candidată ca s-o acceptăm
STABLE_MIN_HOLD_S = 1.5  # cât stă pe loc încadrarea după o mutare confirmată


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
    """cv2.FaceDetectorYN pe cadrele de analiză (deja micșorate de ffmpeg); coordonate în pixelii cadrului."""

    def __init__(self, model: Path, frame_w: int, frame_h: int) -> None:
        if not model.exists():
            raise ReframeError(f"Lipsește modelul YuNet: {model}")
        self.size = (frame_w, frame_h)
        self.det = cv2.FaceDetectorYN.create(str(model), "", self.size, SCORE_THRESHOLD, 0.3, 5000)

    def detect(self, frame_bgr: np.ndarray) -> list[Face]:
        img = frame_bgr
        if (img.shape[1], img.shape[0]) != self.size:
            img = cv2.resize(img, self.size, interpolation=cv2.INTER_AREA)
        _, faces = self.det.detect(img)
        if faces is None:
            return []
        return [
            Face(cx=x + w / 2, cy=y + h / 2, w=w, h=h, score=score)
            # YuNet întoarce float32; convertim ca să nu ajungă 633.5999755859375 în JSON.
            for x, y, w, h, score in ((float(v) for v in (*f[:4], f[-1])) for f in faces)
        ]


def make_detector(frame_w: int, frame_h: int) -> Detector:
    return YuNetDetector(MODEL_PATH, frame_w, frame_h)


# ---------------------------------------------------------------- alegerea feței


def filter_faces(faces: list[Face], src_h: int) -> list[Face]:
    """Scoate fețele prea mici și pe cele din josul cadrului (overlay-uri)."""
    return [f for f in faces if f.h >= MIN_FACE_FRAC * src_h and f.cy <= MAX_FACE_CENTER_Y * src_h]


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


def track_stable(
    samples: list[list[Face]], src_h: int, crop_w: float, fps: float = SAMPLE_FPS
) -> list[float | None]:
    """Ca track(), dar ținta nu se schimbă decât la o tăietură de cameră reală
    sau după o poziție candidată confirmată pe mai multe eșantioane la rând —
    vezi diagnosticul de mai sus (STABLE_*). None = nicio față în eșantion
    (ținta rămâne unde era, ca în track()/_fill_gaps — nu se pierde).
    """
    cut_jump = CUT_JUMP_FRAC * crop_w
    dead_zone = STABLE_DEAD_ZONE_FRAC * crop_w
    confirm_n = max(1, round(STABLE_MIN_CONFIRM_S * fps))
    hold_n = max(1, round(STABLE_MIN_HOLD_S * fps))

    centers: list[float | None] = []
    current: float | None = None
    candidate: float | None = None
    candidate_run = 0
    since_move = hold_n  # la început nu există o mutare recentă de respectat

    for faces in samples:
        filtered = filter_faces(faces, src_h)
        since_move += 1

        if not filtered:
            centers.append(current)
            candidate, candidate_run = None, 0
            continue

        if current is None:
            current = max(filtered, key=lambda f: f.w).cx
            since_move = hold_n
            centers.append(current)
            continue

        nearest = min(filtered, key=lambda f: abs(f.cx - current))
        delta = abs(nearest.cx - current)

        if delta > cut_jump:
            current = nearest.cx  # tăietură de cameră: sare imediat, fără confirmare
            candidate, candidate_run = None, 0
            since_move = 0
            centers.append(current)
            continue

        if delta <= dead_zone or since_move < hold_n:
            candidate, candidate_run = None, 0
            centers.append(current)
            continue

        if candidate is not None and abs(nearest.cx - candidate) <= dead_zone:
            candidate_run += 1
        else:
            candidate, candidate_run = nearest.cx, 1

        if candidate_run >= confirm_n:
            current = candidate
            candidate, candidate_run = None, 0
            since_move = 0

        centers.append(current)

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


def analysis_size(src_w: int, src_h: int) -> tuple[int, int]:
    """Dimensiunile (pare) ale cadrelor de analiză: ANALYSIS_WIDTH lățime, aspectul sursei."""
    w = min(ANALYSIS_WIDTH, src_w) // 2 * 2
    h = max(2, round(src_h * w / src_w / 2) * 2)
    return w, h


def frames_cmd(source: Path, start: float, duration: float, w: int, h: int) -> list[str]:
    return [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(source),
        "-t",
        f"{duration:.3f}",
        "-an",
        "-vf",
        f"fps={SAMPLE_FPS:g},scale={w}:{h}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "pipe:1",
    ]


def iter_frames(source: Path, start: float, end: float, w: int, h: int) -> Iterator[np.ndarray]:
    """Cadre BGR w×h la SAMPLE_FPS din [start, end], decodate de ffmpeg (merge și pe AV1 4K).

    `-ss` înainte de `-i`: ffmpeg sare direct aproape de start, nu decodează episodul
    de la început. stderr merge într-un fișier temporar, ca un pipe plin să nu-l blocheze.
    """
    frame_bytes = w * h * 3
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            frames_cmd(source, start, end - start, w, h),
            stdin=subprocess.DEVNULL,  # vezi ingest.py: altfel ffmpeg e oprit cu SIGTTIN în worker
            stdout=subprocess.PIPE,
            stderr=err,
        )
        assert proc.stdout is not None
        try:
            while True:
                buf = proc.stdout.read(frame_bytes)
                if len(buf) < frame_bytes:
                    break
                yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
            rc = proc.wait()
        if rc not in (0, -9):
            err.seek(0)
            raise ReframeError(
                f"ffmpeg n-a putut citi {source.name} [{start:.2f}, {end:.2f}]: "
                + err.read().decode("utf-8", "replace").strip()
            )


def sample_frames(
    source: Path, start: float, end: float, detector: Detector, src_w: int, src_h: int
) -> tuple[list[float], list[list[Face]]]:
    """Detecții la SAMPLE_FPS în [start, end], în pixelii SURSEI; timpi relativi la start."""
    w, h = analysis_size(src_w, src_h)
    sx, sy = src_w / w, src_h / h
    times: list[float] = []
    samples: list[list[Face]] = []
    for i, frame in enumerate(iter_frames(source, start, end, w, h)):
        times.append(i / SAMPLE_FPS)
        samples.append(
            [
                Face(cx=f.cx * sx, cy=f.cy * sy, w=f.w * sx, h=f.h * sy, score=f.score)
                for f in detector.detect(frame)
            ]
        )
    return times, samples


def crop_width(src_w: int, src_h: int) -> int:
    """Lățimea pară a ferestrei 9:16 pe toată înălțimea (aceeași formulă ca în render)."""
    return min(max(2, int(src_h * 9 / 16) // 2 * 2), src_w)


def reframe_clip(
    source: Path,
    clip: Clip,
    detector: Detector,
    src_w: int,
    src_h: int,
    stable: bool = True,
) -> Reframe:
    crop_w = crop_width(src_w, src_h)
    times, samples = sample_frames(source, clip.start, clip.end, detector, src_w, src_h)
    centers = track_stable(samples, src_h, crop_w) if stable else track(samples, src_h)
    found = sum(c is not None for c in centers)
    ratio = found / len(centers) if centers else 0.0

    if ratio < MIN_FACE_RATIO:
        log.info(
            "reframe: %s — față în %d/%d cadre (%.0f%%), blur_fallback",
            clip.id,
            found,
            len(centers),
            100 * ratio,
        )
        return Reframe(
            mode="blur_fallback",
            src_w=src_w,
            src_h=src_h,
            crop_w=crop_w,
            crop_h=src_h,
            keyframes=[],
        )

    kfs = keyframes_from_track(times, centers, crop_w, src_w)
    log.info(
        "reframe: %s — față în %d/%d cadre (%.0f%%), %d keyframe-uri",
        clip.id,
        found,
        len(centers),
        100 * ratio,
        len(kfs),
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

    try:
        source, src_w, src_h = source_video(job_dir)
    except IngestError as e:
        raise ReframeError(str(e)) from e
    detector = make_detector(*analysis_size(src_w, src_h))
    out_dir.mkdir(parents=True, exist_ok=True)
    for clip in pending:
        reframe = reframe_clip(
            source, clip, detector, src_w, src_h, stable=settings.reframe_stable
        )
        # Scriere atomică: un .json parțial nu trebuie să păcălească cache-ul.
        path = out_dir / f"{clip.id}.json"
        tmp = path.with_name(path.stem + ".tmp.json")
        write_json(tmp, reframe)
        tmp.replace(path)
