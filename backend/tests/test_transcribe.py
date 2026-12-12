"""Teste unitare pentru transcribe.py — WhisperX e înlocuit cu un modul fals.

Nu se încarcă niciun model real și nu se descarcă nimic.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.config import Settings
from app.pipeline import transcribe
from app.schemas import Transcript, read_json


class FakeWhisperX:
    """Imită API-ul whisperx folosit de transcribe.run și înregistrează apelurile."""

    def __init__(self, aligned: dict, audio_seconds: float = 10.0, has_default_ro: bool = True):
        self.aligned = aligned
        self.audio = np.zeros(int(audio_seconds * transcribe.SAMPLE_RATE), dtype=np.float32)
        self.has_default_ro = has_default_ro
        self.calls: list[tuple[str, tuple, dict]] = []

    def load_audio(self, *args, **kwargs):
        self.calls.append(("load_audio", args, kwargs))
        return self.audio

    def load_model(self, *args, **kwargs):
        self.calls.append(("load_model", args, kwargs))
        fake = self

        class Model:
            def transcribe(self, *a, **kw):
                fake.calls.append(("transcribe", a, kw))
                return {"segments": [{"start": 0.0, "end": 1.0, "text": "x"}], "language": "ro"}

        return Model()

    def load_align_model(self, *args, **kwargs):
        self.calls.append(("load_align_model", args, kwargs))
        if kwargs.get("model_name") is None and not self.has_default_ro:
            raise ValueError("No default align-model for language: ro")
        return object(), {"language": "ro"}

    def align(self, *args, **kwargs):
        self.calls.append(("align", args, kwargs))
        return self.aligned

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]

    def call(self, name: str) -> tuple[tuple, dict]:
        return next((a, kw) for n, a, kw in self.calls if n == name)


ALIGNED = {
    "segments": [
        {
            "start": 0.5,
            "end": 3.0,
            "words": [
                {"word": "deci", "start": 0.5, "end": 0.8, "score": 0.93},
                {"word": "în"},  # nealiniat la mijloc
                {"word": "2026", "score": None},
                {"word": "crește", "start": 1.6, "end": 2.0, "score": 0.81},
                {"word": "%"},  # nealiniat la final
            ],
        },
        {
            "start": 4.0,
            "end": 5.0,
            "words": [{"word": " bine ", "start": 4.1, "end": 4.5, "score": 0.9}],
        },
    ]
}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # data_dir în tmp: transcribe scrie stats.json acolo (viteza măsurată, pentru ETA).
    return Settings(
        whisper_model="large-v3",
        whisper_device="cuda",
        whisper_compute_type="float16",
        data_dir=str(tmp_path / "data"),
    )


@pytest.fixture
def job_dir(tmp_path: Path) -> Path:
    d = tmp_path / "job"
    d.mkdir()
    (d / "audio.wav").write_bytes(b"")  # conținutul nu contează, load_audio e fals
    return d


@pytest.fixture
def fake(monkeypatch) -> FakeWhisperX:
    fw = FakeWhisperX(ALIGNED)
    monkeypatch.setattr(transcribe, "_import_whisperx", lambda: fw)
    monkeypatch.setattr(transcribe, "_free_gpu", lambda: fw.calls.append(("free_gpu", (), {})))
    return fw


# --- interpolare -------------------------------------------------------------


def test_interpolates_middle_run_from_neighbours() -> None:
    words = transcribe.interpolate_segment_words(ALIGNED["segments"][0])

    # „în” (2 caractere) și „2026” (4) împart [0.8, 1.6] proporțional: 1/3 vs 2/3.
    assert words[1]["start"] == pytest.approx(0.8)
    assert words[1]["end"] == pytest.approx(0.8 + 0.8 / 3)
    assert words[2]["start"] == pytest.approx(words[1]["end"])
    assert words[2]["end"] == pytest.approx(1.6)


def test_interpolates_trailing_word_up_to_segment_end() -> None:
    words = transcribe.interpolate_segment_words(ALIGNED["segments"][0])
    assert (words[4]["start"], words[4]["end"]) == (pytest.approx(2.0), pytest.approx(3.0))


def test_interpolates_leading_word_from_segment_start() -> None:
    seg = {
        "start": 1.0,
        "end": 2.0,
        "words": [{"word": "10"}, {"word": "ani", "start": 1.5, "end": 2.0}],
    }
    words = transcribe.interpolate_segment_words(seg)
    assert (words[0]["start"], words[0]["end"]) == (pytest.approx(1.0), pytest.approx(1.5))


def test_segment_without_any_aligned_word_spreads_over_segment() -> None:
    seg = {"start": 2.0, "end": 4.0, "words": [{"word": "1"}, {"word": "2"}]}
    words = transcribe.interpolate_segment_words(seg)
    assert [(w["start"], w["end"]) for w in words] == [
        (pytest.approx(2.0), pytest.approx(3.0)),
        (pytest.approx(3.0), pytest.approx(4.0)),
    ]


def test_no_gap_between_neighbours_gives_non_negative_times() -> None:
    seg = {
        "start": 0.0,
        "end": 2.0,
        "words": [
            {"word": "a", "start": 0.0, "end": 1.0},
            {"word": "%"},
            {"word": "b", "start": 0.9, "end": 2.0},  # se suprapune cu vecinul din stânga
        ],
    }
    w = transcribe.interpolate_segment_words(seg)[1]
    assert w["start"] == pytest.approx(1.0)
    assert w["end"] >= w["start"]


def test_interpolation_does_not_mutate_input() -> None:
    seg = {"start": 0.0, "end": 1.0, "words": [{"word": "%"}]}
    transcribe.interpolate_segment_words(seg)
    assert seg["words"] == [{"word": "%"}]


def test_build_transcript_keeps_all_words_and_is_monotonic() -> None:
    t = transcribe.build_transcript(ALIGNED, duration=10.0)

    assert [w.w for w in t.words] == ["deci", "în", "2026", "crește", "%", "bine"]
    assert all(w.speaker == "SPK_0" for w in t.words)
    assert all(w.start <= w.end for w in t.words)
    assert all(a.end <= b.start + 1e-9 for a, b in zip(t.words, t.words[1:]))
    assert t.words[0].score == pytest.approx(0.93)
    assert t.words[1].score is None
    assert t.language == "ro"
    assert t.duration == pytest.approx(10.0)


def test_build_transcript_skips_empty_tokens_and_empty_segments() -> None:
    aligned = {
        "segments": [{"start": 0, "end": 1, "words": [{"word": "  "}]}, {"start": 1, "end": 2}]
    }
    assert transcribe.build_transcript(aligned, duration=2.0).words == []


# --- run ---------------------------------------------------------------------


def test_run_writes_transcript_with_settings(
    job_dir: Path, settings: Settings, fake: FakeWhisperX
) -> None:
    transcribe.run(job_dir, settings)

    t = read_json(job_dir / "transcript.json", Transcript)
    assert len(t.words) == 6
    assert t.duration == pytest.approx(10.0)

    args, kwargs = fake.call("load_model")
    assert args == ("large-v3", "cuda")
    assert kwargs["compute_type"] == "float16"
    assert kwargs["language"] == "ro"

    _, kwargs = fake.call("transcribe")
    assert kwargs == {"batch_size": 4, "language": "ro"}

    _, kwargs = fake.call("load_align_model")
    assert kwargs == {"language_code": "ro", "device": "cuda"}


def test_run_frees_each_model_before_loading_the_next(
    job_dir: Path, settings: Settings, fake: FakeWhisperX
) -> None:
    transcribe.run(job_dir, settings)
    assert fake.names() == [
        "load_audio",
        "load_model",
        "transcribe",
        "free_gpu",
        "load_align_model",
        "align",
        "free_gpu",
    ]


def test_run_falls_back_to_explicit_romanian_align_model(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    fw = FakeWhisperX(ALIGNED, has_default_ro=False)
    monkeypatch.setattr(transcribe, "_import_whisperx", lambda: fw)
    monkeypatch.setattr(transcribe, "_free_gpu", lambda: None)

    transcribe.run(job_dir, settings)

    align_loads = [kw for n, _, kw in fw.calls if n == "load_align_model"]
    assert align_loads[-1]["model_name"] == transcribe.RO_ALIGN_MODEL_FALLBACK
    assert (job_dir / "transcript.json").exists()


def test_run_uses_cache_unless_forced(
    job_dir: Path, settings: Settings, fake: FakeWhisperX
) -> None:
    (job_dir / "transcript.json").write_text('{"language": "ro", "duration": 1, "words": []}')

    transcribe.run(job_dir, settings)
    assert fake.calls == []

    transcribe.run(job_dir, settings, force=True)
    assert "transcribe" in fake.names()
    assert len(read_json(job_dir / "transcript.json", Transcript).words) == 6


def test_run_missing_audio(tmp_path: Path, settings: Settings, fake: FakeWhisperX) -> None:
    with pytest.raises(transcribe.TranscribeError, match="ingest"):
        transcribe.run(tmp_path, settings)
    assert fake.calls == []


def test_run_logs_duration_of_each_substep(
    job_dir: Path, settings: Settings, fake: FakeWhisperX, caplog
) -> None:
    with caplog.at_level(logging.INFO, logger=transcribe.__name__):
        transcribe.run(job_dir, settings)

    text = caplog.text
    for step in (
        "load_audio",
        "load_model",
        "transcriere",
        "load_align_model",
        "aliniere",
        "total",
    ):
        assert step in text


def test_free_gpu_without_cuda_does_not_fail(monkeypatch) -> None:
    import sys

    fake_torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False, empty_cache=None))
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    transcribe._free_gpu()


# --- progres și viteza pentru ETA --------------------------------------------


class ProgressWhisperX(FakeWhisperX):
    """Ca FakeWhisperX, dar cu progress_callback explicit în semnături (ca whisperx 3.8)."""

    def __init__(self, *a, step_s: float = 0.03, fail_align: bool = False, **kw):
        super().__init__(*a, **kw)
        self.step_s = step_s
        self.fail_align = fail_align

    def load_model(self, *args, **kwargs):
        self.calls.append(("load_model", args, kwargs))
        fake = self

        class Model:
            def transcribe(self, audio, batch_size=None, language=None, progress_callback=None):
                fake.calls.append(
                    ("transcribe", (audio,), {"progress_callback": progress_callback})
                )
                for pct in (25, 50, 100):
                    time.sleep(fake.step_s)
                    if progress_callback:
                        progress_callback(pct)
                return {"segments": [{"start": 0.0, "end": 1.0, "text": "x"}], "language": "ro"}

        return Model()

    def align(
        self,
        segments,
        model,
        meta,
        audio,
        device,
        return_char_alignments=False,
        progress_callback=None,
    ):
        self.calls.append(("align", (), {"progress_callback": progress_callback}))
        if self.fail_align:
            raise RuntimeError("CUDA out of memory")
        for pct in (50, 100):
            time.sleep(self.step_s)
            if progress_callback:
                progress_callback(pct)
        return self.aligned


@pytest.fixture
def pfake(monkeypatch) -> ProgressWhisperX:
    fw = ProgressWhisperX(ALIGNED, audio_seconds=600.0)  # 10 min: progresul pe ceas e neglijabil
    monkeypatch.setattr(transcribe, "_import_whisperx", lambda: fw)
    monkeypatch.setattr(transcribe, "_free_gpu", lambda: None)
    monkeypatch.setattr(transcribe, "PROGRESS_INTERVAL_S", 0.01)
    return fw


def test_progress_callback_not_passed_when_signature_lacks_it(
    job_dir: Path, settings: Settings, fake: FakeWhisperX
) -> None:
    # FakeWhisperX are doar *args/**kwargs: nu știm că acceptă progress_callback.
    transcribe.run(job_dir, settings, on_progress=lambda f: None)
    assert "progress_callback" not in fake.call("transcribe")[1]
    assert "progress_callback" not in fake.call("align")[1]


def test_progress_advances_during_transcription_and_stays_below_95(
    job_dir: Path, settings: Settings, pfake: ProgressWhisperX
) -> None:
    seen: list[float] = []
    transcribe.run(job_dir, settings, on_progress=seen.append)

    assert pfake.call("transcribe")[1]["progress_callback"] is not None
    assert pfake.call("align")[1]["progress_callback"] is not None
    assert seen == sorted(seen)  # monoton
    assert max(seen) <= 0.95
    # Progresul real a trecut prin transcriere (≤75%) și apoi prin aliniere (75–95%).
    assert any(0.15 <= f <= 0.75 for f in seen)
    assert any(0.75 < f <= 0.95 for f in seen)


def test_success_saves_measured_speed(
    job_dir: Path, settings: Settings, pfake: ProgressWhisperX
) -> None:
    from app.pipeline import eta

    transcribe.run(job_dir, settings)

    speed = eta.load_speed(settings.data_dir, "cuda")
    assert speed is not None and speed > 0
    assert (Path(settings.data_dir) / "stats.json").exists()


def test_failure_saves_nothing_and_stops_ticker(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    import threading

    fw = ProgressWhisperX(ALIGNED, audio_seconds=600.0, fail_align=True)
    monkeypatch.setattr(transcribe, "_import_whisperx", lambda: fw)
    monkeypatch.setattr(transcribe, "_free_gpu", lambda: None)
    monkeypatch.setattr(transcribe, "PROGRESS_INTERVAL_S", 0.01)

    with pytest.raises(RuntimeError, match="out of memory"):
        transcribe.run(job_dir, settings, on_progress=lambda f: None)

    assert not (Path(settings.data_dir) / "stats.json").exists()
    assert not (job_dir / "transcript.json").exists()
    assert not any(t.name == "progress-ticker" for t in threading.enumerate())


def test_accepts_kwarg() -> None:
    def explicit(a, progress_callback=None): ...

    def only_kwargs(*a, **kw): ...

    assert transcribe.accepts_kwarg(explicit, "progress_callback")
    assert not transcribe.accepts_kwarg(only_kwargs, "progress_callback")
    assert not transcribe.accepts_kwarg(print, "progress_callback")


# --- WHISPER_THREADS / WHISPER_BATCH_SIZE (CPU) ------------------------------


def _cpu_settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(
        whisper_model="large-v3-turbo",
        whisper_device="cpu",
        whisper_compute_type="int8",
        data_dir=str(tmp_path / "data"),
        **overrides,
    )


def test_threads_passed_to_load_model_on_cpu_when_set(
    job_dir: Path, tmp_path: Path, fake: FakeWhisperX, monkeypatch
) -> None:
    import sys

    set_calls: list[int] = []
    monkeypatch.setitem(
        sys.modules, "torch", SimpleNamespace(set_num_threads=lambda n: set_calls.append(n))
    )

    settings = _cpu_settings(tmp_path, whisper_threads=8)
    transcribe.run(job_dir, settings)

    _, kwargs = fake.call("load_model")
    assert kwargs["threads"] == 8
    assert set_calls == [8]


def test_threads_not_passed_on_cpu_when_zero(
    job_dir: Path, tmp_path: Path, fake: FakeWhisperX
) -> None:
    settings = _cpu_settings(tmp_path, whisper_threads=0)
    transcribe.run(job_dir, settings)

    _, kwargs = fake.call("load_model")
    assert "threads" not in kwargs


def test_threads_not_passed_on_cuda_even_if_set(
    job_dir: Path, settings: Settings, fake: FakeWhisperX
) -> None:
    # fixture `settings` e pe cuda; threads nu are efect decât pe cpu.
    settings.whisper_threads = 8
    transcribe.run(job_dir, settings)

    _, kwargs = fake.call("load_model")
    assert "threads" not in kwargs


def test_batch_size_from_settings(job_dir: Path, tmp_path: Path, fake: FakeWhisperX) -> None:
    settings = _cpu_settings(tmp_path, whisper_batch_size=16)
    transcribe.run(job_dir, settings)

    _, kwargs = fake.call("transcribe")
    assert kwargs["batch_size"] == 16


def test_batch_size_defaults_to_four(job_dir: Path, settings: Settings, fake: FakeWhisperX) -> None:
    transcribe.run(job_dir, settings)
    _, kwargs = fake.call("transcribe")
    assert kwargs["batch_size"] == 4


def test_set_num_threads_called_before_alignment(
    job_dir: Path, tmp_path: Path, fake: FakeWhisperX, monkeypatch
) -> None:
    import sys

    order: list[str] = []
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(set_num_threads=lambda n: order.append("set_num_threads")),
    )
    original_align = fake.align

    def _tracking_align(*a, **kw):
        order.append("align")
        return original_align(*a, **kw)

    fake.align = _tracking_align

    settings = _cpu_settings(tmp_path, whisper_threads=4)
    transcribe.run(job_dir, settings)

    assert order == ["set_num_threads", "align"]
