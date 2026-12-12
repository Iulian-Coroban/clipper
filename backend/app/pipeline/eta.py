"""
Estimarea timpului rămas (ETA) pentru un job.

Responsabil: Persoana 1 (video).

Nu e un pas din pipeline: îl folosesc transcribe.py (estimarea transcrierii,
pentru progresul „pe ceas”) și worker.py (eta_seconds pe job, la fiecare
actualizare de progres).

Viteza transcrierii e exprimată ca „× realtime” (secunde de audio pe secundă de
lucru): 2,4 înseamnă că 24 min de audio se transcriu în 10 min. Ordinea surselor:
  1. settings.transcribe_rtf (TRANSCRIBE_RTF în .env), dacă e setat;
  2. ultima viteză măsurată pe acest calculator, în data/stats.json, pe device
     (cuda / cpu) — transcribe.py o salvează după fiecare transcriere reușită;
  3. valori implicite: cuda 2,4×, cpu 1,9× (măsurat pe ep2: 1198 s audio în 494 s).

Restul timpului e aproximat cu constante: SELECT_EST_S pentru apelul Claude și
PER_CLIP_EST_S per clip (reframe + subtitrări + render pe o sursă 4K AV1).

Funcțiile de aici nu aruncă niciodată: o estimare lipsă e mai bună decât un
job picat din cauza ei. remaining_s întoarce None când nu poate estima.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path

from app.config import Settings
from app.schemas import Clips, Meta, Selection, read_json

log = logging.getLogger(__name__)

STATS_NAME = "stats.json"
DEFAULT_SPEED = {"cuda": 2.4, "cpu": 1.9}
FALLBACK_SPEED = 1.9  # device necunoscut (ex. "mps")

SELECT_EST_S = 45.0  # segment + apelul Claude + refine
PER_CLIP_EST_S = 16.0  # reframe (~7 s) + subtitles + render (~8 s), sursă 4K AV1

# Pașii de după select, cu partea din PER_CLIP_EST_S care se termină la începutul lor.
_CLIP_PHASE_START = {"reframe": 0.0, "subtitles": 0.45, "render": 0.5}
_CLIP_PHASE_SHARE = {"reframe": 0.45, "subtitles": 0.05, "render": 0.5}

_STEPS_BEFORE_SELECT = ("ingest", "transcribe", "segment")


def _device_key(device: str) -> str:
    return "cuda" if device.startswith("cuda") else device


def _stats_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / STATS_NAME


def _read_stats(data_dir: str | Path) -> dict:
    """stats.json ca dict; lipsă sau corupt = gol."""
    try:
        data = json.loads(_stats_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_speed(data_dir: str | Path, device: str) -> float | None:
    """Ultima viteză de transcriere măsurată pe `device` (× realtime), sau None."""
    entry = _read_stats(data_dir).get(_device_key(device))
    if not isinstance(entry, dict):
        return None
    speed = entry.get("transcribe_speed")
    if isinstance(speed, int | float) and speed > 0:
        return float(speed)
    return None


def save_speed(data_dir: str | Path, device: str, speed: float) -> None:
    """Salvează viteza măsurată pentru `device`; scriere atomică (tempfile + os.replace).

    Nu aruncă: dacă nu se poate scrie, loghează și merge mai departe.
    """
    if not speed or speed <= 0:
        return
    path = _stats_path(data_dir)
    stats = _read_stats(data_dir)
    entry = stats.get(_device_key(device))
    if not isinstance(entry, dict):
        entry = {}
    entry["transcribe_speed"] = round(float(speed), 3)
    stats[_device_key(device)] = entry
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(stats, fh, indent=2, ensure_ascii=False)
            os.chmod(tmp, 0o644)  # mkstemp creează 0600
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    except OSError:
        log.warning("eta: nu am putut scrie %s", path, exc_info=True)


def transcribe_speed(settings: Settings) -> float:
    """Viteza folosită pentru estimare: TRANSCRIBE_RTF > stats.json > implicit."""
    if settings.transcribe_rtf and settings.transcribe_rtf > 0:
        return float(settings.transcribe_rtf)
    measured = load_speed(settings.data_dir, settings.whisper_device)
    if measured:
        return measured
    return DEFAULT_SPEED.get(_device_key(settings.whisper_device), FALLBACK_SPEED)


def estimate_transcribe_s(job_dir: Path, settings: Settings) -> float | None:
    """Cât ar dura transcrierea jobului, din durata din meta.json. None dacă nu se știe."""
    try:
        duration = read_json(job_dir / "meta.json", Meta).duration
    except (OSError, ValueError):  # lipsă / JSON invalid / nu respectă Meta
        return None
    return duration / transcribe_speed(settings)


def _clip_count(job_dir: Path, settings: Settings) -> int:
    for name, model in (("clips.json", Clips), ("selection.json", Selection)):
        path = job_dir / name
        if not path.exists():
            continue
        try:
            return len(read_json(path, model).clips)
        except (OSError, ValueError):
            log.debug("eta: %s ilizibil, încerc următorul", path)
    return settings.max_clips


def remaining_s(
    job_dir: Path, settings: Settings, step: str | None, fraction: float = 0.0
) -> float | None:
    """Secunde rămase estimate, când jobul e la `step`, cu `fraction` (0–1) din el făcut.

    Transcrierea rămasă + SELECT_EST_S (dacă select nu s-a terminat) + PER_CLIP_EST_S
    × numărul de clipuri (cât din reframe/subtitles/render a rămas). None la orice
    eroare sau pentru un pas necunoscut.
    """
    try:
        fraction = min(max(float(fraction), 0.0), 1.0)
        total = 0.0

        if step in ("ingest", "transcribe"):
            est = estimate_transcribe_s(job_dir, settings)
            if est is None:
                return None
            total += est * (1.0 - fraction) if step == "transcribe" else est

        if step in _STEPS_BEFORE_SELECT:
            total += SELECT_EST_S
        elif step == "select":
            total += SELECT_EST_S * (1.0 - fraction)
        elif step not in ("refine", *_CLIP_PHASE_START):
            return None

        clip_phase_done = 0.0
        if step in _CLIP_PHASE_START:
            clip_phase_done = _CLIP_PHASE_START[step] + _CLIP_PHASE_SHARE[step] * fraction
        total += PER_CLIP_EST_S * _clip_count(job_dir, settings) * (1.0 - clip_phase_done)
        return max(total, 0.0)
    except Exception:
        log.warning("eta: nu am putut estima timpul rămas pentru %s", job_dir, exc_info=True)
        return None
