from __future__ import annotations

import fcntl
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import proxy
from app.schemas import Meta, write_json

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg lipsește")


def _job(tmp_path: Path, source: str = "original.webm", size: str = "1280x720") -> Path:
    job = tmp_path / "job"
    job.mkdir()
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "300k",
            "-c:a", "libopus", "-shortest",
            str(job / source),
        ],
        check=True,
        capture_output=True,
    )
    w, h = map(int, size.split("x"))
    write_json(
        job / "meta.json",
        Meta(duration=2.0, width=w, height=h, fps=25, has_audio=True, codec="vp9", source_path=source),
    )
    return job


def _probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return json.loads(out)


@needs_ffmpeg
def test_proxy_is_480p_h264_full_length(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(proxy, "ENCODERS", [("libx264", proxy.X264_ARGS)])
    job = _job(tmp_path)

    out = proxy.run(job, Settings())

    assert out == job / "proxy.mp4"
    info = _probe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (v["codec_name"], v["width"], v["height"]) == ("h264", 854, 480)
    assert a["codec_name"] == "aac"
    assert float(info["format"]["duration"]) == pytest.approx(2.0, abs=0.15)
    assert list(job.glob("*.tmp.*")) == []


@needs_ffmpeg
def test_proxy_falls_back_to_x264(tmp_path: Path, monkeypatch) -> None:
    broken = ["-c:v", "nu_exista_encoderul"]
    monkeypatch.setattr(proxy, "ENCODERS", [("h264_nvenc", broken), ("libx264", proxy.X264_ARGS)])
    job = _job(tmp_path)
    assert proxy.run(job, Settings()) == job / "proxy.mp4"


@needs_ffmpeg
def test_proxy_cached(tmp_path: Path) -> None:
    job = _job(tmp_path)
    (job / "proxy.mp4").write_bytes(b"gata")
    assert proxy.run(job, Settings()) == job / "proxy.mp4"
    assert (job / "proxy.mp4").read_bytes() == b"gata"


def test_no_proxy_when_source_is_browser_playable(tmp_path: Path) -> None:
    job = tmp_path / "job"
    job.mkdir()
    write_json(
        job / "meta.json",
        Meta(duration=2, width=1920, height=1080, fps=25, has_audio=True, codec="h264",
             source_path="input.mp4"),
    )
    assert proxy.run(job, Settings()) is None
    assert not (job / "proxy.mp4").exists()


@needs_ffmpeg
def test_proxy_skips_when_another_process_holds_lock(tmp_path: Path) -> None:
    job = _job(tmp_path)
    with open(job / proxy.LOCK_NAME, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert proxy.run(job, Settings()) is None
    assert not (job / "proxy.mp4").exists()
