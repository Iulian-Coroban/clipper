from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import render, subtitles
from app.schemas import Clip, Keyframe, Reframe, write_json

FIXTURE = Path(__file__).resolve().parents[2] / "eval" / "fixtures" / "fake_job"

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg lipsește")


def C(id: str = "c1", start: float = 1.0, end: float = 3.0) -> Clip:
    return Clip(
        id=id,
        start=start,
        end=end,
        segments=[],
        hook="",
        caption="",
        hashtags=[],
        reason="",
        score=0.5,
    )


def eval_x(expr: str, t: float) -> float:
    """Evaluează expresia de crop în Python (if/lt -> ternar)."""

    def _if(c, a, b):
        return a if c else b

    def _lt(a, b):
        return a < b

    return float(
        eval(expr.replace("if(", "_if(").replace("lt(", "_lt("), {"_if": _if, "_lt": _lt, "t": t})
    )


# ---------------------------------------------------------------- expresii / filtre


def test_crop_x_expr_single_keyframe_is_constant() -> None:
    assert render.crop_x_expr([(0.0, 640.0)]) == "640"


def test_crop_x_expr_interpolates_and_clamps_at_ends() -> None:
    expr = render.crop_x_expr([(1.0, 100.0), (3.0, 300.0), (5.0, 300.0)])
    assert eval_x(expr, 0.0) == 100.0  # înainte de primul keyframe
    assert eval_x(expr, 1.0) == 100.0
    assert eval_x(expr, 2.0) == pytest.approx(200.0)
    assert eval_x(expr, 4.0) == 300.0
    assert eval_x(expr, 10.0) == 300.0  # după ultimul


def test_crop_x_expr_ignores_duplicate_times() -> None:
    expr = render.crop_x_expr([(0.0, 10.0), (0.0, 50.0), (2.0, 30.0)])
    assert eval_x(expr, 1.0) == pytest.approx(20.0)


def test_center_crop_filter_for_1080p() -> None:
    f = render.build_filter(1920, 1080, None)
    assert "crop=w=606:h=1080:x='657':y=0" in f
    assert "scale=1080:1920" in f
    assert "ass=" not in f
    assert f.startswith("[0:v]") and f.endswith("[v]")


def test_reframe_filter_scales_keyframes_to_real_input() -> None:
    reframe = Reframe(
        mode="face",
        src_w=3840,
        src_h=2160,
        crop_w=1216,
        crop_h=2160,
        keyframes=[Keyframe(t=0.0, x=1280.0), Keyframe(t=2.0, x=5000.0)],
    )
    f = render.build_filter(1920, 1080, reframe)
    assert "crop=w=608:h=1080:" in f
    expr = f.split("x='")[1].split("'")[0]
    assert eval_x(expr, 0.0) == 640.0
    assert eval_x(expr, 5.0) == 1920 - 608  # x limitat la marginea din dreapta


def test_blur_fallback_filter() -> None:
    reframe = Reframe(
        mode="blur_fallback", src_w=1920, src_h=1080, crop_w=608, crop_h=1080, keyframes=[]
    )
    f = render.build_filter(1920, 1080, reframe)
    assert "boxblur" in f and "overlay" in f and f.endswith("[v]")


def test_subs_path_is_escaped(tmp_path: Path) -> None:
    subs = tmp_path / "a:b'c,d" / "c1.ass"
    f = render.build_filter(1920, 1080, None, subs, tmp_path)
    # nivel 1: a\:b\'c,d  ->  nivel 2: a\\:b\\\'c\,d
    assert r"a\\:b\\\'c\,d" in f
    assert f":fontsdir={tmp_path}" in f


def test_render_cmd_seeks_before_input() -> None:
    cmd = render.render_cmd(
        Path("in.mp4"), Path("out.mp4"), C(start=751.2, end=789.6), "[0:v]null[v]", render.X264_ARGS
    )
    assert cmd.index("-ss") < cmd.index("-i")
    assert cmd[cmd.index("-ss") + 1] == "751.2"
    assert cmd[cmd.index("-t") + 1] == "38.4"
    assert cmd.index("-t") > cmd.index("-i")
    assert cmd[cmd.index("-b:a") + 1] == "160k"


# ---------------------------------------------------------------- fallback / cache (fără ffmpeg real)


def _job(tmp_path: Path, clips: list[Clip]) -> Path:
    job = tmp_path / "job"
    job.mkdir()
    (job / "input.mp4").write_bytes(b"")
    (job / "meta.json").write_text(
        json.dumps({"duration": 30, "width": 1920, "height": 1080, "fps": 25, "has_audio": True})
    )
    (job / "clips.json").write_text(json.dumps({"clips": [c.model_dump() for c in clips]}))
    return job


def _fake_ffmpeg(monkeypatch, fail_on: str | None = None) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if fail_on and fail_on in cmd:
            raise subprocess.CalledProcessError(1, cmd, stderr="nu merge")
        Path(cmd[-1]).write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(render.subprocess, "run", fake_run)
    return calls


def test_nvenc_failure_falls_back_to_x264_once(tmp_path: Path, monkeypatch) -> None:
    job = _job(tmp_path, [C("c1"), C("c2")])
    calls = _fake_ffmpeg(monkeypatch, fail_on="h264_nvenc")
    render.run(job, Settings())

    encoders = [c[c.index("-c:v") + 1] for c in calls if "-c:v" in c]
    assert encoders == ["h264_nvenc", "libx264", "libx264"]  # nvenc nu se reîncearcă la c2
    for cid in ("c1", "c2"):
        assert (job / "out" / f"{cid}.mp4").exists()
        assert (job / "out" / f"{cid}.jpg").exists()
    assert not list((job / "out").glob("*.tmp.*"))


def test_cache_per_clip(tmp_path: Path, monkeypatch) -> None:
    job = _job(tmp_path, [C("c1"), C("c2"), C("c3")])
    out = job / "out"
    out.mkdir()
    for name in ("c1.mp4", "c1.jpg", "c2.mp4"):  # c1 gata, c2 fără thumbnail, c3 nimic
        (out / name).write_bytes(b"old")
    calls = _fake_ffmpeg(monkeypatch)
    render.run(job, Settings())

    rendered = [Path(c[-1]).name for c in calls]
    assert rendered == ["c2.tmp.jpg", "c3.tmp.mp4", "c3.tmp.jpg"]
    assert (out / "c1.mp4").read_bytes() == b"old"

    calls.clear()
    render.run(job, Settings())
    assert calls == []

    render.run(job, Settings(), force=True)
    assert len(calls) == 6


def test_all_encoders_fail_raises(tmp_path: Path, monkeypatch) -> None:
    job = _job(tmp_path, [C("c1")])
    _fake_ffmpeg(monkeypatch, fail_on="-c:v")
    with pytest.raises(render.RenderError, match="c1"):
        render.run(job, Settings())
    assert not (job / "out" / "c1.mp4").exists()


def test_missing_input_raises(tmp_path: Path) -> None:
    job = _job(tmp_path, [C("c1")])
    (job / "input.mp4").unlink()
    with pytest.raises(render.RenderError, match="ingest"):
        render.run(job, Settings())


# ---------------------------------------------------------------- integrare: fake_job + video sintetic


def _probe(path: Path) -> dict:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)


@needs_ffmpeg
def test_render_fake_job_with_synthetic_video(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        render, "ENCODERS", [("libx264", render.X264_ARGS)]
    )  # determinist, fără GPU
    job = tmp_path / "fake job:'x"  # spații, două puncte și apostrof în cale
    shutil.copytree(FIXTURE, job)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1280x720:rate=25:duration=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=24",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-shortest",
            str(job / "input.mp4"),
        ],
        check=True,
        capture_output=True,
    )
    subtitles.run(job, Settings())
    (job / "reframe").mkdir()
    write_json(  # c2 cu pan de la stânga la dreapta; c1 rămâne pe centru
        job / "reframe" / "c2.json",
        Reframe(
            mode="face",
            src_w=1280,
            src_h=720,
            crop_w=404,
            crop_h=720,
            keyframes=[Keyframe(t=0.0, x=0.0), Keyframe(t=8.0, x=876.0)],
        ),
    )

    render.run(job, Settings())

    for cid, dur in (("c1", 14.25), ("c2", 8.0)):
        mp4 = job / "out" / f"{cid}.mp4"
        info = _probe(mp4)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        a = next(s for s in info["streams"] if s["codec_type"] == "audio")
        assert (v["width"], v["height"], v["codec_name"]) == (1080, 1920, "h264")
        assert a["codec_name"] == "aac"
        assert float(info["format"]["duration"]) == pytest.approx(dur, abs=0.15)
        jpg = _probe(job / "out" / f"{cid}.jpg")["streams"][0]
        assert (jpg["width"], jpg["height"]) == (1080, 1920)


def test_crop_computed_on_4k_source() -> None:
    f = render.build_filter(3840, 2160, None)
    assert "crop=w=1214:h=2160:x='1313':y=0" in f
    assert "scale=1080:1920" in f


@needs_ffmpeg
def test_render_reads_source_from_meta(tmp_path: Path, monkeypatch) -> None:
    """ingest lasă sursa ca original.mp4 (VP9 aici); render taie direct din ea."""
    from app.schemas import Meta

    monkeypatch.setattr(render, "ENCODERS", [("libx264", render.X264_ARGS)])
    job = tmp_path / "job"
    shutil.copytree(FIXTURE, job)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1280x720:rate=25:duration=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=24",
            "-c:v",
            "libvpx-vp9",
            "-deadline",
            "realtime",
            "-cpu-used",
            "8",
            "-b:v",
            "300k",
            "-c:a",
            "libopus",
            "-shortest",
            str(job / "original.webm"),
        ],
        check=True,
        capture_output=True,
    )
    write_json(
        job / "meta.json",
        Meta(
            duration=24.0,
            width=1280,
            height=720,
            fps=25.0,
            has_audio=True,
            codec="vp9",
            source_path="original.webm",
        ),
    )
    render.run(job, Settings())

    info = _probe(job / "out" / "c2.mp4")
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"], v["codec_name"]) == (1080, 1920, "h264")
    assert float(info["format"]["duration"]) == pytest.approx(8.0, abs=0.15)


def test_render_missing_source_is_clear(tmp_path: Path) -> None:
    from app.schemas import Meta

    job = tmp_path / "job"
    shutil.copytree(FIXTURE, job)
    write_json(
        job / "meta.json",
        Meta(
            duration=24, width=1920, height=1080, fps=25, has_audio=True, source_path="original.mp4"
        ),
    )
    with pytest.raises(render.RenderError, match="Lipsește sursa"):
        render.run(job, Settings())
