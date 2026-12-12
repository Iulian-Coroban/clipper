from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import eta
from app.schemas import Clip, Clips, Meta, write_json


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=str(tmp_path / "data"), whisper_device="cuda", max_clips=8)


@pytest.fixture
def job_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data" / "jobs" / "j1"
    d.mkdir(parents=True)
    write_json(
        d / "meta.json", Meta(duration=1200.0, width=3840, height=2160, fps=25, has_audio=True)
    )
    return d


def _clip(i: int) -> Clip:
    return Clip(
        id=f"c{i}",
        start=0,
        end=20,
        segments=[],
        hook="",
        caption="",
        hashtags=[],
        reason="",
        score=0.5,
    )


# --- stats.json -----------------------------------------------------------------


def test_load_speed_missing_file_is_none(tmp_path: Path) -> None:
    assert eta.load_speed(tmp_path, "cuda") is None


def test_save_and_load_speed_per_device(tmp_path: Path) -> None:
    eta.save_speed(tmp_path, "cuda", 2.42)
    eta.save_speed(tmp_path, "cpu", 0.8)
    eta.save_speed(tmp_path, "cuda:1", 2.5)  # „cuda:1” e tot cuda

    assert eta.load_speed(tmp_path, "cuda") == 2.5
    assert eta.load_speed(tmp_path, "cpu") == 0.8
    data = json.loads((tmp_path / "stats.json").read_text())
    assert set(data) == {"cuda", "cpu"}


def test_corrupt_stats_is_treated_as_empty(tmp_path: Path) -> None:
    (tmp_path / "stats.json").write_text("{nu e json")
    assert eta.load_speed(tmp_path, "cuda") is None

    eta.save_speed(tmp_path, "cuda", 2.0)  # suprascrie fișierul corupt

    assert eta.load_speed(tmp_path, "cuda") == 2.0


def test_save_speed_is_atomic(tmp_path: Path, monkeypatch) -> None:
    eta.save_speed(tmp_path, "cuda", 2.0)
    before = (tmp_path / "stats.json").read_text()
    replaced: list[tuple[str, str]] = []
    real_replace = os.replace

    def failing_replace(src, dst):
        replaced.append((str(src), str(dst)))
        raise OSError("disc plin")

    monkeypatch.setattr(eta.os, "replace", failing_replace)
    eta.save_speed(tmp_path, "cuda", 9.9)  # nu aruncă

    # Scrierea a mers într-un temporar din același folder, iar fișierul vechi e intact.
    assert replaced and Path(replaced[0][0]).parent == tmp_path
    assert (tmp_path / "stats.json").read_text() == before
    assert [p.name for p in tmp_path.iterdir()] == ["stats.json"]  # temporarul a fost șters
    monkeypatch.setattr(eta.os, "replace", real_replace)


def test_save_speed_ignores_nonpositive(tmp_path: Path) -> None:
    eta.save_speed(tmp_path, "cuda", 0)
    assert not (tmp_path / "stats.json").exists()


# --- viteză și estimarea transcrierii ---------------------------------------------


def test_speed_defaults_per_device(tmp_path: Path) -> None:
    assert eta.transcribe_speed(Settings(data_dir=str(tmp_path), whisper_device="cuda")) == 2.4
    assert eta.transcribe_speed(Settings(data_dir=str(tmp_path), whisper_device="cpu")) == 1.9


def test_speed_prefers_setting_then_stats(tmp_path: Path) -> None:
    eta.save_speed(tmp_path, "cuda", 3.0)
    assert eta.transcribe_speed(Settings(data_dir=str(tmp_path), whisper_device="cuda")) == 3.0
    s = Settings(data_dir=str(tmp_path), whisper_device="cuda", transcribe_rtf=1.5)
    assert eta.transcribe_speed(s) == 1.5


def test_estimate_transcribe_from_meta(job_dir: Path, settings: Settings) -> None:
    assert eta.estimate_transcribe_s(job_dir, settings) == pytest.approx(1200 / 2.4)


def test_estimate_transcribe_without_meta_is_none(tmp_path: Path, settings: Settings) -> None:
    assert eta.estimate_transcribe_s(tmp_path, settings) is None


# --- remaining_s ------------------------------------------------------------------


def test_remaining_during_transcribe(job_dir: Path, settings: Settings) -> None:
    # jumătate din 500 s de transcriere + 45 s select + 8 clipuri × 16 s
    assert eta.remaining_s(job_dir, settings, "transcribe", 0.5) == pytest.approx(250 + 45 + 128)


def test_remaining_before_transcribe_counts_it_all(job_dir: Path, settings: Settings) -> None:
    assert eta.remaining_s(job_dir, settings, "ingest", 0.9) == pytest.approx(500 + 45 + 128)


def test_remaining_uses_clip_count_from_clips_then_selection(
    job_dir: Path, settings: Settings
) -> None:
    from app.schemas import SelectedClip, Selection

    sel = SelectedClip(segments=[], hook="", caption="", hashtags=[], reason="", score=0.5)
    write_json(job_dir / "selection.json", Selection(clips=[sel] * 5))
    assert eta.remaining_s(job_dir, settings, "refine") == pytest.approx(5 * 16)

    write_json(job_dir / "clips.json", Clips(clips=[_clip(i) for i in range(3)]))
    assert eta.remaining_s(job_dir, settings, "refine") == pytest.approx(3 * 16)


def test_remaining_decreases_through_clip_steps(job_dir: Path, settings: Settings) -> None:
    write_json(job_dir / "clips.json", Clips(clips=[_clip(i) for i in range(4)]))
    values = [
        eta.remaining_s(job_dir, settings, "select", 0.0),
        eta.remaining_s(job_dir, settings, "refine"),
        eta.remaining_s(job_dir, settings, "reframe", 0.0),
        eta.remaining_s(job_dir, settings, "subtitles", 0.0),
        eta.remaining_s(job_dir, settings, "render", 0.0),
        eta.remaining_s(job_dir, settings, "render", 1.0),
    ]
    assert values == sorted(values, reverse=True)
    assert values[0] == pytest.approx(45 + 64)
    assert values[-1] == 0.0


def test_remaining_never_raises(job_dir: Path, settings: Settings, monkeypatch) -> None:
    assert eta.remaining_s(job_dir, settings, "pas_necunoscut") is None
    assert eta.remaining_s(job_dir.parent / "lipsa", settings, "transcribe", 0.1) is None

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(eta, "_clip_count", boom)
    assert eta.remaining_s(job_dir, settings, "render", 0.5) is None
