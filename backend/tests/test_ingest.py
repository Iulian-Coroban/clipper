from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import ingest
from app.schemas import Meta, read_json

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe nu sunt instalate",
)


def _make_video(path: Path, with_audio: bool = True) -> None:
    """Video de 2 s, 320x240 la 25 fps; opțional cu ton sinus de 440 Hz stereo 44.1 kHz."""
    cmd = ["ffmpeg", "-y", "-v", "error",
           "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=25"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=44100",
                "-ac", "2", "-c:a", "aac"]
    # mpeg4 e inclus în orice build ffmpeg (ffmpeg-free de pe Fedora nu are libx264).
    cmd += ["-c:v", "mpeg4", "-pix_fmt", "yuv420p", "-shortest", str(path)]
    subprocess.run(cmd, check=True)


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def job_dir(tmp_path: Path) -> Path:
    d = tmp_path / "job"
    d.mkdir()
    return d


def test_ingest_writes_meta_and_audio(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "input.mp4")

    ingest.run(job_dir, settings)

    meta = read_json(job_dir / "meta.json", Meta)
    assert meta.width == 320
    assert meta.height == 240
    assert meta.fps == pytest.approx(25.0)
    assert meta.duration == pytest.approx(2.0, abs=0.1)
    assert meta.has_audio is True

    with wave.open(str(job_dir / "audio.wav")) as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() == 16000
        assert wav.getsampwidth() == 2  # pcm_s16le
        assert wav.getnframes() / wav.getframerate() == pytest.approx(2.0, abs=0.1)

    assert not (job_dir / "audio.tmp.wav").exists()


def test_ingest_without_audio_fails_clearly(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "input.mp4", with_audio=False)

    with pytest.raises(ingest.IngestError, match="nu are stream audio"):
        ingest.run(job_dir, settings)

    assert not (job_dir / "meta.json").exists()
    assert not (job_dir / "audio.wav").exists()


def test_ingest_missing_input(job_dir: Path, settings: Settings) -> None:
    with pytest.raises(ingest.IngestError, match="Lipsește"):
        ingest.run(job_dir, settings)


def test_ingest_cache_and_force(job_dir: Path, settings: Settings, monkeypatch) -> None:
    _make_video(job_dir / "input.mp4")
    ingest.run(job_dir, settings)

    calls: list[list[str]] = []
    real_run = subprocess.run

    def spy(cmd, *args, **kwargs):
        calls.append(cmd)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(ingest.subprocess, "run", spy)

    ingest.run(job_dir, settings)  # cache: nu rulează nimic
    assert calls == []

    ingest.run(job_dir, settings, force=True)
    assert [c[0] for c in calls] == ["ffprobe", "ffmpeg"]


@pytest.mark.parametrize(
    ("rate", "expected"),
    [("30000/1001", 29.97002997), ("25/1", 25.0), ("0/0", 0.0), ("", 0.0), (None, 0.0)],
)
def test_parse_rate(rate, expected) -> None:
    assert ingest._parse_rate(rate) == pytest.approx(expected)
