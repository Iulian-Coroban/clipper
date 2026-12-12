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
    real_encode = ingest.run_ffmpeg_with_progress

    def fake_encode(cmd, *args, **kwargs):
        if "h264_nvenc" in cmd:
            encoders.append("h264_nvenc")
            raise subprocess.CalledProcessError(1, cmd, stderr="No NVENC capable devices found")
        encoders.append("libx264")
        return real_encode(cmd, *args, **kwargs)

    monkeypatch.setattr(ingest, "run_ffmpeg_with_progress", fake_encode)

    ingest.run(job_dir, settings)

    assert encoders == ["h264_nvenc", "libx264"]
    assert _video_stream(job_dir / "input.mp4")["codec_name"] == "h264"
    assert not (job_dir / "input.tmp.mp4").exists()


@needs_vp9
def test_all_encoders_fail_keeps_original(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=1)

    def fake_encode(cmd, *args, **kwargs):
        raise subprocess.CalledProcessError(1, cmd, stderr="boom")

    monkeypatch.setattr(ingest, "run_ffmpeg_with_progress", fake_encode)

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

    # probe original + probe input + audio, fără re-encode
    assert [c[0] for c in calls] == ["ffprobe", "ffprobe", "ffmpeg"]
    assert (job_dir / "original.mp4").read_bytes() == original_before


# --- siguranță: rulări paralele, fișiere parțiale, sursa audio ---------------


def test_second_ingest_on_same_job_fails_fast(job_dir: Path, settings: Settings) -> None:
    import fcntl

    _make_video(job_dir / "input.mp4", codec="mpeg4", duration=1)
    with open(job_dir / ingest.LOCK_NAME, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)  # simulează un ingest care rulează
        with pytest.raises(ingest.IngestError, match="rulează deja"):
            ingest.run(job_dir, settings)
    assert not (job_dir / "meta.json").exists()


def test_tmp_names_are_unique_per_process(tmp_path: Path) -> None:
    tmp = ingest._tmp_path(tmp_path / "input.mp4")
    assert tmp.parent == tmp_path
    assert tmp.name == f"input.{__import__('os').getpid()}.tmp.mp4"


def test_normalize_refuses_same_file(tmp_path: Path) -> None:
    f = tmp_path / "input.mp4"
    f.write_bytes(b"x")
    with pytest.raises(ingest.IngestError, match="același fișier"):
        ingest.normalize(f, tmp_path / "." / "input.mp4", src_info={})


@needs_x264
@needs_vp9
def test_corrupt_input_is_rebuilt_from_original(job_dir: Path, settings: Settings) -> None:
    # Ce a rămas pe ep1: original.mp4 bun, input.mp4 cu antet mp4 dar fără stream-uri.
    _make_video(job_dir / "original.mp4", codec="libvpx-vp9", duration=1)
    (job_dir / "input.mp4").write_bytes(b"\x00\x00\x00\x20ftypisom" + b"\x00" * 1000)
    (job_dir / "input.4242.tmp.mp4").write_bytes(b"junk")  # temporar rămas de la alt proces

    ingest.run(job_dir, settings)

    assert _video_stream(job_dir / "input.mp4")["codec_name"] == "h264"
    assert _audio_stream(job_dir / "input.mp4")["codec_name"] == "aac"
    assert list(job_dir.glob("*.tmp.*")) == []
    assert read_json(job_dir / "meta.json", Meta).has_audio is True


@needs_x264
@needs_vp9
def test_truncated_input_is_rebuilt_from_original(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "original.mp4", codec="libvpx-vp9", duration=2)
    _make_video(job_dir / "input.mp4", duration=0.5)  # H.264 valid, dar doar un sfert din durată

    ingest.run(job_dir, settings)

    assert read_json(job_dir / "meta.json", Meta).duration == pytest.approx(2.0, abs=0.15)


@needs_x264
@needs_vp9
def test_incomplete_nvenc_output_falls_back_to_x264(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=2)
    real_encode = ingest.run_ffmpeg_with_progress
    encoders: list[str] = []

    def fake_encode(cmd, *args, **kwargs):
        if "h264_nvenc" in cmd:
            # „reușește”, dar scrie doar 0,3 s — ca un fișier stricat de o scriere paralelă
            encoders.append("h264_nvenc")
            i = cmd.index("h264_nvenc")
            cmd = cmd[:i] + ["libx264", "-t", "0.3"] + cmd[i + 1 :]
        else:
            encoders.append("libx264")
        return real_encode(cmd, *args, **kwargs)

    monkeypatch.setattr(ingest, "run_ffmpeg_with_progress", fake_encode)
    ingest.run(job_dir, settings)

    assert encoders == ["h264_nvenc", "libx264"]
    assert read_json(job_dir / "meta.json", Meta).duration == pytest.approx(2.0, abs=0.15)
    assert list(job_dir.glob("*.tmp.*")) == []


@needs_x264
@needs_vp9
def test_audio_is_extracted_from_original(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=1)
    real_run = subprocess.run
    calls: list[list[str]] = []

    def spy(cmd, *args, **kwargs):
        calls.append(cmd)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(ingest.subprocess, "run", spy)
    ingest.run(job_dir, settings)

    audio_cmd = next(c for c in calls if "pcm_s16le" in c)
    assert audio_cmd[audio_cmd.index("-i") + 1] == str(job_dir / "original.mp4")


# --- progres: ffmpeg fals pe PATH -------------------------------------------

FAKE_FFMPEG = r"""#!{python}
# ffmpeg fals pentru teste. Cu `-progress pipe:1`, scrie liniile de progres pe care le-ar
# scrie ffmpeg; apoi, dacă FAKE_FFMPEG_REAL e setat, rulează ffmpeg-ul real (fără
# -progress/-nostats) ca să producă fișierul. FAKE_FFMPEG_MODE=fail: mult stderr + cod 1.
import os, subprocess, sys
args = sys.argv[1:]
mode = os.environ.get("FAKE_FFMPEG_MODE", "")
if mode == "fail":
    sys.stderr.write("Reserved bit set.\n" * 20000)  # ~360 KB, mult peste un pipe de 64 KB
    sys.stderr.write("FAKE_FATAL\n")
    sys.exit(1)
if "-progress" in args:
    i = args.index("-progress")
    del args[i : i + 2]
    args.remove("-nostats")
    dur = float(os.environ["FAKE_FFMPEG_DURATION"])
    print("frame=0\nout_time_us=N/A\nprogress=continue", flush=True)
    for k in range(1, 11):
        print(f"frame={{k}}\nout_time_us={{int(dur * k / 10 * 1e6)}}\nprogress=continue", flush=True)
    print("progress=end", flush=True)
real = os.environ.get("FAKE_FFMPEG_REAL")
if real:
    sys.exit(subprocess.call([real, *args], stdout=subprocess.DEVNULL))
"""


@pytest.fixture
def fake_ffmpeg(tmp_path: Path, monkeypatch) -> Path:
    import os
    import stat
    import sys

    real = shutil.which("ffmpeg")
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    script = bin_dir / "ffmpeg"
    script.write_text(FAKE_FFMPEG.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    if real:
        monkeypatch.setenv("FAKE_FFMPEG_REAL", real)
    return script


def test_progress_parsed_from_out_time_us(fake_ffmpeg: Path, monkeypatch) -> None:
    monkeypatch.setenv("FAKE_FFMPEG_DURATION", "20")
    monkeypatch.delenv("FAKE_FFMPEG_REAL", raising=False)
    seen: list[float] = []

    ingest.run_ffmpeg_with_progress(["ffmpeg", "-i", "x", "y"], 20.0, seen.append)

    assert seen == pytest.approx([k / 10 for k in range(1, 11)])  # „N/A” e ignorat


def test_progress_clamped_and_skipped_without_duration(fake_ffmpeg: Path, monkeypatch) -> None:
    monkeypatch.setenv("FAKE_FFMPEG_DURATION", "30")  # ffmpeg raportează mai mult decât ffprobe
    monkeypatch.delenv("FAKE_FFMPEG_REAL", raising=False)
    seen: list[float] = []
    ingest.run_ffmpeg_with_progress(["ffmpeg", "-i", "x", "y"], 20.0, seen.append)
    assert max(seen) == 1.0

    seen.clear()
    ingest.run_ffmpeg_with_progress(["ffmpeg", "-i", "x", "y"], None, seen.append)
    assert seen == []


def test_ffmpeg_failure_with_lots_of_stderr_does_not_hang(fake_ffmpeg: Path, monkeypatch) -> None:
    monkeypatch.setenv("FAKE_FFMPEG_MODE", "fail")
    with pytest.raises(subprocess.CalledProcessError) as exc:
        ingest.run_ffmpeg_with_progress(["ffmpeg", "-i", "x", "y"], 10.0, lambda f: None)
    assert exc.value.returncode == 1
    assert exc.value.stderr.rstrip().endswith("FAKE_FATAL")


@needs_x264
@needs_vp9
def test_ingest_run_reports_progress_and_logs_every_10_percent(
    job_dir: Path, settings: Settings, fake_ffmpeg: Path, monkeypatch, caplog
) -> None:
    import logging

    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=2)
    monkeypatch.setenv("FAKE_FFMPEG_DURATION", "2")
    monkeypatch.setattr(ingest, "ENCODERS", [("libx264", ingest._X264_ARGS)])
    seen: list[float] = []

    with caplog.at_level(logging.INFO, logger="app.pipeline.ingest"):
        ingest.run(job_dir, settings, on_progress=seen.append)

    assert seen == sorted(seen)
    assert seen[-2] == pytest.approx(ingest.NORMALIZE_SHARE)  # normalizarea completă
    assert seen[-1] == 1.0  # + extragerea audio
    logged = [r.getMessage() for r in caplog.records if r.getMessage().startswith("ingest: libx264 ")]
    assert logged == [f"ingest: libx264 {k}%" for k in range(10, 101, 10)]
    assert _video_stream(job_dir / "input.mp4")["codec_name"] == "h264"  # ffmpeg-ul real a mers


@needs_x264
def test_ingest_run_without_normalize_reports_done(
    job_dir: Path, settings: Settings
) -> None:
    _make_video(job_dir / "input.mp4")
    seen: list[float] = []
    ingest.run(job_dir, settings, on_progress=seen.append)
    assert seen == [1.0]


@needs_x264
@needs_vp9
def test_failing_progress_callback_does_not_break_ingest(
    job_dir: Path, settings: Settings, fake_ffmpeg: Path, monkeypatch
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=1)
    monkeypatch.setenv("FAKE_FFMPEG_DURATION", "1")
    monkeypatch.setattr(ingest, "ENCODERS", [("libx264", ingest._X264_ARGS)])

    def boom(fraction: float) -> None:
        raise RuntimeError("DB indisponibil")

    ingest.run(job_dir, settings, on_progress=boom)

    assert (job_dir / "meta.json").exists()
