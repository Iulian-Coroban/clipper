"""
Pasul 2: transcribe.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/audio.wav
Scrie: data/jobs/{job_id}/transcript.json (app.schemas.Transcript)

Folosește WhisperX în doi sub-pași:
  1. transcriere (faster-whisper + VAD), limba forțată pe "ro";
  2. aliniere wav2vec2 → timpi pe fiecare cuvânt.

Diarizarea nu e încă implementată: toate cuvintele primesc vorbitorul "SPK_0".

Cuvintele pe care alinierea nu le poate plasa (numere, simboluri: „2026”, „%”)
nu se aruncă: primesc timpi interpolați din vecinii lor din același segment.

Modelele se încarcă pe rând și se eliberează după folosire (del + gc +
torch.cuda.empty_cache), ca să încapă pe un GPU cu 4 GB VRAM.

Progres: run() primește un callback opțional on_progress(fraction ∈ [0, 1]).
Un ProgressTicker îl apelează la 2 s cu progresul „pe ceas” (scurs / estimat,
din viteza din eta.py), plafonat la 95%. Dacă WhisperX acceptă
progress_callback (verificat cu inspect), progresul real îl înlocuiește când
e înainte: transcrierea ocupă 0–75%, alinierea 75–95%. După o transcriere
reușită, viteza măsurată se salvează în data/stats.json pentru ETA.

Dacă transcript.json există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

import gc
import importlib
import inspect
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

from app.config import Settings
from app.pipeline import eta
from app.pipeline.progress import ProgressTicker
from app.schemas import Transcript, Word, write_json

log = logging.getLogger(__name__)

AUDIO_NAME = "audio.wav"
TRANSCRIPT_NAME = "transcript.json"

LANGUAGE = "ro"
SAMPLE_RATE = 16000  # whisperx.load_audio întoarce mereu mono 16 kHz
DEFAULT_SPEAKER = "SPK_0"

# Folosit doar dacă WhisperX nu are un model de aliniere implicit pentru română.
RO_ALIGN_MODEL_FALLBACK = "gigant/romanian-wav2vec2"

# Cât din progresul pasului ocupă fiecare sub-pas raportat de WhisperX.
TRANSCRIBE_SHARE = (0.0, 0.75)
ALIGN_SHARE = (0.75, 0.95)
PROGRESS_INTERVAL_S = 2.0  # cât de des raportează ProgressTicker

OnProgress = Callable[[float], None]


class TranscribeError(RuntimeError):
    """Transcrierea nu poate rula (lipsește audio-ul etc.)."""


def _import_whisperx() -> ModuleType:
    """Import leneș: whisperx/torch sunt grele și nu trebuie încărcate în teste."""
    import whisperx

    return whisperx


def _free_gpu() -> None:
    """Eliberează memoria după `del model` (apelantul face del-ul)."""
    gc.collect()
    try:
        import torch
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


@contextmanager
def _timed(step: str) -> Iterator[None]:
    t0 = time.perf_counter()
    try:
        yield
    finally:
        log.info("transcribe: %s a durat %.1fs", step, time.perf_counter() - t0)


def load_align_model(whisperx: ModuleType, device: str) -> tuple[Any, dict]:
    """Modelul de aliniere pentru română: implicitul WhisperX, altfel fallback-ul explicit."""
    try:
        return whisperx.load_align_model(language_code=LANGUAGE, device=device)
    except ValueError:
        log.warning(
            "transcribe: WhisperX nu are model de aliniere implicit pentru %r, folosesc %s",
            LANGUAGE,
            RO_ALIGN_MODEL_FALLBACK,
        )
        return whisperx.load_align_model(
            language_code=LANGUAGE, device=device, model_name=RO_ALIGN_MODEL_FALLBACK
        )


def _has_time(word: dict) -> bool:
    return word.get("start") is not None and word.get("end") is not None


def _fill_gap(words: list[dict], lo: float, hi: float) -> None:
    """Împarte intervalul [lo, hi] între cuvintele fără timpi, proporțional cu lungimea lor."""
    hi = max(hi, lo)
    weights = [max(len(w.get("word", "")), 1) for w in words]
    total = sum(weights)
    t = lo
    for w, weight in zip(words, weights):
        w["start"] = t
        t += (hi - lo) * weight / total
        w["end"] = t


def interpolate_segment_words(segment: dict) -> list[dict]:
    """Întoarce cuvintele segmentului, cu timpi interpolați pentru cele nealiniate.

    Un șir de cuvinte fără timpi primește intervalul dintre `end`-ul vecinului
    din stânga și `start`-ul vecinului din dreapta; la margini se folosesc
    limitele segmentului. Cuvintele aliniate nu se modifică.
    """
    words = [dict(w) for w in segment.get("words", [])]
    seg_start = float(segment.get("start", 0.0))
    seg_end = float(segment.get("end", seg_start))

    i = 0
    while i < len(words):
        if _has_time(words[i]):
            i += 1
            continue
        j = i
        while j < len(words) and not _has_time(words[j]):
            j += 1
        lo = words[i - 1]["end"] if i > 0 else seg_start
        hi = words[j]["start"] if j < len(words) else seg_end
        _fill_gap(words[i:j], lo, hi)
        i = j
    return words


def build_transcript(aligned: dict, duration: float) -> Transcript:
    """Construiește Transcript din outputul `whisperx.align` (segments → words)."""
    out: list[Word] = []
    for segment in aligned.get("segments", []):
        for w in interpolate_segment_words(segment):
            text = str(w.get("word", "")).strip()
            if not text:
                continue
            score = w.get("score")
            out.append(
                Word(
                    w=text,
                    start=round(float(w["start"]), 3),
                    end=round(float(w["end"]), 3),
                    speaker=DEFAULT_SPEAKER,
                    score=None if score is None else round(float(score), 3),
                )
            )
    return Transcript(language=LANGUAGE, duration=round(duration, 3), words=out)


def accepts_kwarg(fn: Callable[..., Any], name: str) -> bool:
    """True dacă semnătura lui `fn` are explicit parametrul `name` (nu doar **kwargs)."""
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _align_impl(whisperx: Any) -> Callable[..., Any]:
    """Funcția reală de aliniere, pentru inspect.

    whisperx.align e un wrapper leneș `(*args, **kwargs)` care importă
    whisperx.alignment; semnătura lui nu spune ce acceptă. Dacă nu găsim
    modulul real, inspectăm ce avem (în teste: whisperx-ul fals).
    """
    if isinstance(whisperx, ModuleType):
        try:
            return importlib.import_module(f"{whisperx.__name__}.alignment").align
        except (ImportError, AttributeError):
            pass
    return whisperx.align


def _progress_kwargs(
    fn: Callable[..., Any], ticker: ProgressTicker, share: tuple[float, float]
) -> dict[str, Any]:
    """{"progress_callback": ...} dacă `fn` îl acceptă; WhisperX trimite procent 0–100."""
    if not accepts_kwarg(fn, "progress_callback"):
        return {}
    lo, hi = share

    def _cb(percent: float) -> None:
        ticker.report_real(lo + (hi - lo) * min(max(percent, 0.0), 100.0) / 100.0)

    return {"progress_callback": _cb}


def run(
    job_dir: Path,
    settings: Settings,
    force: bool = False,
    on_progress: OnProgress | None = None,
) -> None:
    audio_path = job_dir / AUDIO_NAME
    out_path = job_dir / TRANSCRIPT_NAME

    if not force and out_path.exists():
        log.info("transcribe: %s există, sar pasul", out_path)
        return

    if not audio_path.exists():
        raise TranscribeError(f"Lipsește {audio_path} — rulează întâi pasul ingest.")

    whisperx = _import_whisperx()
    device = settings.whisper_device
    t_total = time.perf_counter()

    with _timed("load_audio"):
        audio = whisperx.load_audio(str(audio_path))
    duration = len(audio) / SAMPLE_RATE

    use_cpu_threads = device == "cpu" and settings.whisper_threads > 0

    estimated_s = duration / eta.transcribe_speed(settings)
    with ProgressTicker(on_progress, estimated_s, interval=PROGRESS_INTERVAL_S) as ticker:
        with _timed(f"load_model ({settings.whisper_model}, {settings.whisper_compute_type})"):
            model_kwargs: dict[str, Any] = {}
            if use_cpu_threads:
                model_kwargs["threads"] = settings.whisper_threads
            model = whisperx.load_model(
                settings.whisper_model,
                device,
                compute_type=settings.whisper_compute_type,
                language=LANGUAGE,
                **model_kwargs,
            )
        with _timed("transcriere"):
            result = model.transcribe(
                audio,
                batch_size=settings.whisper_batch_size,
                language=LANGUAGE,
                **_progress_kwargs(model.transcribe, ticker, TRANSCRIBE_SHARE),
            )
        del model
        _free_gpu()

        if use_cpu_threads:
            import torch

            torch.set_num_threads(settings.whisper_threads)

        with _timed("load_align_model"):
            align_model, align_meta = load_align_model(whisperx, device)
        with _timed("aliniere"):
            aligned = whisperx.align(
                result["segments"],
                align_model,
                align_meta,
                audio,
                device,
                return_char_alignments=False,
                **_progress_kwargs(_align_impl(whisperx), ticker, ALIGN_SHARE),
            )
        del align_model
        _free_gpu()

        transcript = build_transcript(aligned, duration)
        write_json(out_path, transcript)

    elapsed = time.perf_counter() - t_total
    # Doar după o transcriere reușită: o eroare de mai sus iese din funcție înainte.
    if elapsed > 0:
        eta.save_speed(settings.data_dir, device, duration / elapsed)
    log.info(
        "transcribe: %d cuvinte, audio %.1fs, total %.1fs (%.2fx realtime)",
        len(transcript.words),
        duration,
        elapsed,
        duration / elapsed if elapsed else 0.0,
    )
