from __future__ import annotations

import fcntl
import logging
import os
import shutil
import stat
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import ingest
from app.schemas import Meta, read_json, write_json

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
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration}:size={size}:rate={rate}",
    ]
    if with_audio:
        cmd += [
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration}:sample_rate=44100",
            "-ac",
            "2",
            "-c:a",
            "aac",
        ]
    cmd += ["-c:v", codec]
    if codec == "libx264":
        cmd += ["-preset", "ultrafast"]
    elif codec == "libvpx-vp9":
        cmd += ["-deadline", "realtime", "-cpu-used", "8", "-b:v", "200k"]
    cmd += ["-pix_fmt", "yuv420p", "-shortest", str(path)]
    subprocess.run(cmd, check=True)


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def job_dir(tmp_path: Path) -> Path:
    d = tmp_path / "job"
    d.mkdir()
    return d


def _wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() == 16000
        assert wav.getsampwidth() == 2  # pcm_s16le
        return wav.getnframes() / wav.getframerate()


class _Spy:
    """Înregistrează comenzile ffmpeg/ffprobe fără să le schimbe.

    Doar Popen: subprocess.run trece și el prin Popen, deci fiecare comandă apare o dată.
    """

    def __init__(self, monkeypatch) -> None:
        self.calls: list[list[str]] = []
        real_popen = subprocess.Popen
        spy = self

        class Popen(real_popen):  # type: ignore[misc,valid-type]
            def __init__(self, cmd, *a, **k):
                spy.calls.append(list(cmd))
                super().__init__(cmd, *a, **k)

        monkeypatch.setattr(ingest.subprocess, "Popen", Popen)

    @property
    def tools(self) -> list[str]:
        return [c[0] for c in self.calls]


# --- comportament de bază ----------------------------------------------------


@needs_x264
def test_ingest_writes_meta_and_audio(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "input.mp4")

    ingest.run(job_dir, settings)

    meta = read_json(job_dir / "meta.json", Meta)
    assert (meta.width, meta.height) == (320, 240)
    assert meta.fps == pytest.approx(25.0)
    assert meta.duration == pytest.approx(2.0, abs=0.1)
    assert meta.has_audio is True
    assert meta.codec == "h264"
    assert meta.source_path == "input.mp4"
    assert _wav_seconds(job_dir / "audio.wav") == pytest.approx(2.0, abs=0.1)
    assert list(job_dir.glob("*.tmp.*")) == []


def test_ingest_without_audio_fails_clearly(job_dir: Path, settings: Settings) -> None:
    # mpeg4 e în orice build ffmpeg.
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

    spy = _Spy(monkeypatch)
    ingest.run(job_dir, settings)  # cache: nu rulează nimic
    assert spy.calls == []

    ingest.run(job_dir, settings, force=True)
    assert spy.tools == ["ffprobe", "ffmpeg"]  # probe + audio


@pytest.mark.parametrize(
    ("rate", "expected"),
    [("30000/1001", 29.97002997), ("25/1", 25.0), ("0/0", 0.0), ("", 0.0), (None, 0.0)],
)
def test_parse_rate(rate, expected) -> None:
    assert ingest._parse_rate(rate) == pytest.approx(expected)


# --- fără re-encodare ----------------------------------------------------------


@needs_x264
def test_h264_1080_or_less_stays_input(job_dir: Path, settings: Settings) -> None:
    src = job_dir / "input.mp4"
    _make_video(src)
    before = src.read_bytes()

    ingest.run(job_dir, settings)

    assert src.read_bytes() == before
    assert list(job_dir.glob("original.*")) == []


@needs_x264
@needs_vp9
def test_vp9_source_is_kept_as_original_without_reencode(
    job_dir: Path, settings: Settings, monkeypatch
) -> None:
    src = job_dir / "input.mp4"
    _make_video(src, codec="libvpx-vp9")
    before = src.read_bytes()
    spy = _Spy(monkeypatch)

    ingest.run(job_dir, settings)

    original = job_dir / "original.mp4"
    assert original.read_bytes() == before
    assert not src.exists()  # input.mp4 = „îl poate reda browserul”; VP9 nu intră aici
    meta = read_json(job_dir / "meta.json", Meta)
    assert (meta.codec, meta.source_path) == ("vp9", "original.mp4")
    assert (meta.width, meta.height) == (320, 240)
    assert _wav_seconds(job_dir / "audio.wav") == pytest.approx(2.0, abs=0.15)
    # Nicio encodare video: singurul ffmpeg e extragerea audio, direct din original.
    ffmpeg_cmds = [c for c in spy.calls if c[0] == "ffmpeg"]
    assert len(ffmpeg_cmds) == 1
    assert "-c:v" not in ffmpeg_cmds[0]
    assert ffmpeg_cmds[0][ffmpeg_cmds[0].index("-i") + 1] == str(original)


@needs_x264
def test_4k_source_meta_describes_source(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "input.mp4", size="3840x2160", duration=0.5, rate=10)

    ingest.run(job_dir, settings)

    meta = read_json(job_dir / "meta.json", Meta)
    assert (meta.width, meta.height, meta.fps) == (3840, 2160, 10.0)
    assert (meta.codec, meta.source_path) == ("h264", "original.mp4")
    assert not (job_dir / "input.mp4").exists()


@needs_x264
@needs_vp9
def test_rerun_uses_existing_original(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "original.mp4", codec="libvpx-vp9", duration=1)

    ingest.run(job_dir, settings)

    assert read_json(job_dir / "meta.json", Meta).source_path == "original.mp4"
    assert not (job_dir / "input.mp4").exists()


# --- source_video: ce citesc reframe și render -----------------------------------


def _meta(**kw) -> Meta:
    base = {"duration": 10.0, "width": 3840, "height": 2160, "fps": 25.0, "has_audio": True}
    return Meta(**(base | kw))


def test_source_video_from_meta(job_dir: Path) -> None:
    (job_dir / "original.mp4").write_bytes(b"x")
    write_json(job_dir / "meta.json", _meta(codec="av1", source_path="original.mp4"))
    assert ingest.source_video(job_dir) == (job_dir / "original.mp4", 3840, 2160)


def test_source_video_legacy_meta_uses_normalized_input(job_dir: Path) -> None:
    # Joburi vechi (ex. ep1): meta descrie input.mp4 normalizat, original.mp4 e 4K.
    (job_dir / "original.mp4").write_bytes(b"x")
    (job_dir / "input.mp4").write_bytes(b"x")
    write_json(job_dir / "meta.json", _meta(width=1920, height=1080))
    assert ingest.source_video(job_dir) == (job_dir / "input.mp4", 1920, 1080)


def test_source_video_missing_file_is_clear(job_dir: Path) -> None:
    write_json(job_dir / "meta.json", _meta(source_path="original.mp4"))
    with pytest.raises(ingest.IngestError, match="Lipsește sursa"):
        ingest.source_video(job_dir)


@needs_x264
def test_source_video_without_meta_probes(job_dir: Path) -> None:
    _make_video(job_dir / "input.mp4", size="640x360", duration=0.5)
    assert ingest.source_video(job_dir) == (job_dir / "input.mp4", 640, 360)


# --- siguranță: rulări paralele, temporare -------------------------------------


def test_second_ingest_on_same_job_fails_fast(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "input.mp4", codec="mpeg4", duration=1)
    with open(job_dir / ingest.LOCK_NAME, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)  # simulează un ingest care rulează
        with pytest.raises(ingest.IngestError, match="rulează deja"):
            ingest.run(job_dir, settings)
    assert not (job_dir / "meta.json").exists()


def test_tmp_names_are_unique_per_process(tmp_path: Path) -> None:
    tmp = ingest._tmp_path(tmp_path / "audio.wav")
    assert tmp.parent == tmp_path
    assert tmp.name == f"audio.{os.getpid()}.tmp.wav"


@needs_x264
def test_stale_ingest_tmp_removed_but_not_proxy(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "input.mp4", duration=1)
    (job_dir / "audio.4242.tmp.wav").write_bytes(b"junk")
    (job_dir / "proxy.4243.tmp.mp4").write_bytes(b"in lucru")  # alt proces scrie proxy-ul

    ingest.run(job_dir, settings)

    assert not (job_dir / "audio.4242.tmp.wav").exists()
    assert (job_dir / "proxy.4243.tmp.mp4").exists()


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
def test_ingest_run_reports_audio_progress_and_logs_every_10_percent(
    job_dir: Path, settings: Settings, fake_ffmpeg: Path, monkeypatch, caplog
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=2)
    monkeypatch.setenv("FAKE_FFMPEG_DURATION", "2")
    seen: list[float] = []

    with caplog.at_level(logging.INFO, logger="app.pipeline.ingest"):
        ingest.run(job_dir, settings, on_progress=seen.append)

    assert seen == sorted(seen)
    assert seen[0] == pytest.approx(0.1)
    assert seen[-1] == 1.0
    logged = [r.getMessage() for r in caplog.records if r.getMessage().startswith("ingest: audio ")]
    assert logged == [f"ingest: audio {k}%" for k in range(10, 101, 10)]
    assert _wav_seconds(job_dir / "audio.wav") == pytest.approx(
        2.0, abs=0.15
    )  # ffmpeg-ul real a mers


@needs_x264
@needs_vp9
def test_audio_extraction_failure_is_clear(
    job_dir: Path, settings: Settings, fake_ffmpeg: Path, monkeypatch
) -> None:
    _make_video(job_dir / "input.mp4", codec="libvpx-vp9", duration=1)
    monkeypatch.setenv("FAKE_FFMPEG_MODE", "fail")

    with pytest.raises(ingest.IngestError, match="FAKE_FATAL"):
        ingest.run(job_dir, settings)

    assert not (job_dir / "audio.wav").exists()
    assert list(job_dir.glob("*.tmp.*")) == []


@needs_x264
def test_failing_progress_callback_does_not_break_ingest(job_dir: Path, settings: Settings) -> None:
    _make_video(job_dir / "input.mp4", duration=1)

    def boom(fraction: float) -> None:
        raise RuntimeError("DB indisponibil")

    ingest.run(job_dir, settings, on_progress=boom)

    assert (job_dir / "meta.json").exists()
