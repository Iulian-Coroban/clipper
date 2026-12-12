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


def _has_encoder(name: str) -> bool:
    if shutil.which("ffmpeg") is None:
        return False
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"], check=False, capture_output=True, text=True
    ).stdout
    return any(line.split()[1:2] == [name] for line in out.splitlines() if line.strip())


# ffmpeg-free de pe Fedora nu are libx264 — atunci sărim testele care au nevoie de el.
needs_x264 = pytest.mark.skipif(not _has_encoder("libx264"), reason="ffmpeg fără libx264")
needs_vp9 = pytest.mark.skipif(not _has_encoder("libvpx-vp9"), reason="ffmpeg fără libvpx-vp9")


def _make_video(
    path: Path,
    with_audio: bool = True,
    size: str = "320x240",
    duration: float = 2,
    rate: int = 25,
    codec: str = "libx264",
) -> None:
    """Video sintetic (implicit 2 s, 320x240 la 25 fps, H.264); opțional cu ton sinus stereo."""
    cmd = ["ffmpeg", "-y", "-v", "error",
           "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={size}:rate={rate}"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}:sample_rate=44100",
                "-ac", "2", "-c:a", "aac"]
    cmd += ["-c:v", codec]
    if codec == "libx264":
        cmd += ["-preset", "ultrafast"]
    elif codec == "libvpx-vp9":
        cmd += ["-deadline", "realtime", "-cpu-used", "8", "-b:v", "200k"]
    cmd += ["-pix_fmt", "yuv420p", "-shortest", str(path)]
    subprocess.run(cmd, check=True)


def _video_stream(path: Path) -> dict:
    info = ingest.probe(path)
    return next(s for s in info["streams"] if s["codec_type"] == "video")


def _audio_stream(path: Path) -> dict:
    info = ingest.probe(path)
    return next(s for s in info["streams"] if s["codec_type"] == "audio")


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def job_dir(tmp_path: Path) -> Path:
    d = tmp_path / "job"
    d.mkdir()
    return d


@needs_x264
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
    # mpeg4 e în orice build ffmpeg; inputul se normalizează, apoi eșuează pe lipsa audio.
    _make_video(job_dir / "input.mp4", with_audio=False, codec="mpeg4")

    with pytest.raises(ingest.IngestError, match="nu are stream audio"):
        ingest.run(job_dir, settings)

    assert not (job_dir / "meta.json").exists()
    assert not (job_dir / "audio.wav").exists()


def test_ingest_missing_input(job_dir: Path, settings: Settings) -> None:
    with pytest.raises(ingest.IngestError, match="Lipsește"):
        ingest.run(job_dir, settings)


@needs_x264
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


# --- normalizare -----------------------------------------------------------


@needs_x264
def test_h264_1080_or_less_is_left_alone(job_dir: Path, settings: Settings) -> None:
    src = job_dir / "input.mp4"
    _make_video(src)
    before = src.read_bytes()

    ingest.run(job_dir, settings)

    assert src.read_bytes() == before
    assert list(job_dir.glob("original.*")) == []


@needs_x264
@needs_vp9
def test_vp9_input_is_normalized(job_dir: Path, settings: Settings) -> None:
    src = job_dir / "input.mp4"
    _make_video(src, codec="libvpx-vp9")
    before = src.read_bytes()

    ingest.run(job_dir, settings)

    original = job_dir / "original.mp4"
    assert original.read_bytes() == before
    assert _video_stream(original)["codec_name"] == "vp9"

    v = _video_stream(src)
    assert v["codec_name"] == "h264"
    assert (v["width"], v["height"]) == (320, 240)  # nu mărim inputurile mici
    assert v["pix_fmt"] == "yuv420p"
    a = _audio_stream(src)
    assert a["codec_name"] == "aac"

    meta = read_json(job_dir / "meta.json", Meta)
    assert (meta.width, meta.height) == (320, 240)
    assert meta.fps == pytest.approx(25.0)
    assert meta.duration == pytest.approx(2.0, abs=0.15)
    assert meta.has_audio is True
    assert (job_dir / "audio.wav").exists()
    assert list(job_dir.glob("*.tmp.*")) == []


@needs_x264
def test_4k_h264_input_is_scaled_to_1080(job_dir: Path, settings: Settings) -> None:
    src = job_dir / "input.mp4"
    _make_video(src, size="3840x2160", duration=0.5, rate=10)

    ingest.run(job_dir, settings)

    assert _video_stream(job_dir / "original.mp4")["height"] == 2160
    v = _video_stream(src)
    assert v["codec_name"] == "h264"
    assert (v["width"], v["height"]) == (1920, 1080)

    meta = read_json(job_dir / "meta.json", Meta)
    assert (meta.width, meta.height) == (1920, 1080)
    assert meta.fps == pytest.approx(10.0)


@needs_x264
def test_odd_aspect_gets_even_width(job_dir: Path, settings: Settings) -> None:
    # 1002x1350 -> ~802x1080; lățimea trebuie să rămână pară pentru yuv420p.
    _make_video(job_dir / "input.mp4", size="1002x1350", duration=0.5, rate=10)

    ingest.run(job_dir, settings)

    meta = read_json(job_dir / "meta.json", Meta)
    assert meta.height == 1080
    assert meta.width % 2 == 0


@needs_x264
@needs_vp9
def test_falls_back_to_libx264_when_nvenc_fails(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=1)

    encoders: list[str] = []
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if "h264_nvenc" in cmd:
            encoders.append("h264_nvenc")
            raise subprocess.CalledProcessError(1, cmd, stderr="No NVENC capable devices found")
        if "libx264" in cmd:
            encoders.append("libx264")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(ingest.subprocess, "run", fake_run)

    ingest.run(job_dir, settings)

    assert encoders == ["h264_nvenc", "libx264"]
    assert _video_stream(job_dir / "input.mp4")["codec_name"] == "h264"
    assert not (job_dir / "input.tmp.mp4").exists()


@needs_vp9
def test_all_encoders_fail_keeps_original(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=1)
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if "h264_nvenc" in cmd or "libx264" in cmd:
            raise subprocess.CalledProcessError(1, cmd, stderr="boom")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(ingest.subprocess, "run", fake_run)

    with pytest.raises(ingest.IngestError, match="Normalizarea"):
        ingest.run(job_dir, settings)

    assert (job_dir / "original.mp4").exists()
    assert not (job_dir / "input.mp4").exists()
    assert not (job_dir / "meta.json").exists()


@needs_x264
@needs_vp9
def test_resumes_from_original_after_interrupted_encode(
    job_dir: Path, settings: Settings
) -> None:
    # Simulează un rulaj întrerupt: originalul a fost mutat, input.mp4 nu a apucat să apară.
    _make_video(job_dir / "original.mp4", codec="libvpx-vp9", duration=1)

    ingest.run(job_dir, settings)

    assert _video_stream(job_dir / "input.mp4")["codec_name"] == "h264"
    assert _video_stream(job_dir / "original.mp4")["codec_name"] == "vp9"


@needs_x264
@needs_vp9
def test_force_does_not_reencode_normalized_input(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=1)
    ingest.run(job_dir, settings)
    original_before = (job_dir / "original.mp4").read_bytes()

    calls: list[list[str]] = []
    real_run = subprocess.run

    def spy(cmd, *args, **kwargs):
        calls.append(cmd)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(ingest.subprocess, "run", spy)

    ingest.run(job_dir, settings, force=True)

    assert [c[0] for c in calls] == ["ffprobe", "ffmpeg"]  # probe + audio, fără re-encode
    assert (job_dir / "original.mp4").read_bytes() == original_before
