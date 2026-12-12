from __future__ import annotations

import shutil
import subprocess
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest

from app.config import Settings
from app.pipeline import reframe as rf
from app.pipeline import render
from app.schemas import Meta, Reframe, read_json, write_json

FIXTURE = Path(__file__).resolve().parents[2] / "eval" / "fixtures" / "fake_job"

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg lipsește")


def F(cx: float, w: float = 200, cy: float = 400, score: float = 0.9) -> rf.Face:
    return rf.Face(cx=cx, cy=cy, w=w, h=w, score=score)


# ---------------------------------------------------------------- alegerea feței


def test_filter_drops_small_faces_and_bottom_overlay() -> None:
    real = F(900, w=160)
    overlay = rf.Face(cx=125, cy=944, w=118, h=118, score=0.94)  # colțul stânga-jos din ep1
    tiny = F(400, w=60)
    low_big = rf.Face(cx=900, cy=1000, w=200, h=200, score=0.9)
    assert rf.filter_faces([real, overlay, tiny, low_big], src_h=1080) == [real]


def test_pick_largest_without_history() -> None:
    assert rf.pick_face([F(300, w=150), F(1300, w=250)], prev_cx=None).cx == 1300


def test_pick_keeps_tracked_face_when_sizes_are_similar() -> None:
    # Cadru larg cu doi oameni: nu sărim pe celălalt doar pentru că e cu 5% mai mare.
    faces = [F(764, w=157), F(1289, w=165)]
    assert rf.pick_face(faces, prev_cx=780).cx == 764


def test_pick_switches_when_other_face_is_much_bigger() -> None:
    assert rf.pick_face([F(764, w=100), F(1289, w=300)], prev_cx=780).cx == 1289


def test_track_marks_missing_samples() -> None:
    samples = [[F(900)], [], [F(910)]]
    assert rf.track(samples, src_h=1080) == [900, None, 910]


# ---------------------------------------------------------------- netezire / keyframes


def test_keyframes_about_one_per_second_and_relative_times() -> None:
    times = [i / 4 for i in range(41)]  # 10 s la 4 fps
    centers = [960.0] * 41
    kfs = rf.keyframes_from_track(times, centers, crop_w=606, src_w=1920)
    assert [k.t for k in kfs] == [float(i) for i in range(11)]
    assert all(k.x == 657.0 for k in kfs)


def test_keyframes_clamped_to_frame() -> None:
    times = [0.0, 0.25, 0.5]
    kfs = rf.keyframes_from_track(times, [10.0, 10.0, 10.0], crop_w=606, src_w=1920)
    assert {k.x for k in kfs} == {0.0}
    kfs = rf.keyframes_from_track(times, [1915.0] * 3, crop_w=606, src_w=1920)
    assert {k.x for k in kfs} == {1920 - 606}


def test_median_removes_single_outlier() -> None:
    times = [i / 4 for i in range(9)]
    centers = [960.0] * 4 + [400.0] + [960.0] * 4  # o detecție greșită izolată
    kfs = rf.keyframes_from_track(times, centers, crop_w=606, src_w=1920)
    assert {k.x for k in kfs} == {657.0}


def test_camera_cut_jumps_instead_of_panning() -> None:
    times = [i / 4 for i in range(16)]
    centers = [600.0] * 8 + [1400.0] * 8  # tăietură la t=2.0
    kfs = rf.keyframes_from_track(times, centers, crop_w=606, src_w=1920)
    before = [k for k in kfs if k.t < 2.0]
    after = [k for k in kfs if k.t >= 2.0]
    assert before[-1].t == pytest.approx(2.0 - rf.CUT_EPS_S)
    assert before[-1].x == pytest.approx(600 - 303)
    assert after[0].x == pytest.approx(
        1400 - 303
    )  # fără EMA care să ducă poziția veche în planul nou


def test_gaps_hold_last_position() -> None:
    times = [i / 4 for i in range(8)]
    centers = [None, None, 900.0, 900.0, None, None, None, 900.0]
    kfs = rf.keyframes_from_track(times, centers, crop_w=606, src_w=1920)
    assert {k.x for k in kfs} == {597.0}


# ---------------------------------------------------------------- run pe fake_job cu video sintetic


class BrightBoxDetector:
    """Detector fals: „fața” e pătratul alb din video-ul sintetic."""

    def detect(self, frame: np.ndarray) -> list[rf.Face]:
        mask = frame.mean(axis=2) > 200
        if not mask.any():
            return []
        ys, xs = np.nonzero(mask)
        w = float(xs.max() - xs.min() + 1)
        return [rf.Face(cx=float(xs.mean()), cy=float(ys.mean()), w=w, h=w, score=1.0)]


def _synthetic_job(tmp_path: Path) -> Path:
    """fake_job + video 24 s 1280x720: pătrat alb 160 px care merge spre dreapta 40 px/s până la 15 s."""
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
            "color=c=black:size=1280x720:rate=25:duration=24",
            "-f",
            "lavfi",
            "-i",
            "color=c=white:size=160x160:rate=25:duration=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=24",
            "-filter_complex",
            "[0:v][1:v]overlay=x='100+40*t':y=200:enable='lt(t,15)'[v]",
            "-map",
            "[v]",
            "-map",
            "2:a",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(job / "input.mp4"),
        ],
        check=True,
        capture_output=True,
    )
    return job


@needs_ffmpeg
def test_run_fake_job(tmp_path: Path, monkeypatch) -> None:
    # Testează lag-ul EMA exact al algoritmului vechi -- explicit reframe_stable=False
    # (implicitul True ar folosi track_stable, care nu urmărește lin o mișcare continuă
    # ca asta, ci o ignoră sub zona moartă/o confirmă ca mutare -- alt comportament,
    # testat separat în test_track_stable_*).
    job = _synthetic_job(tmp_path)
    monkeypatch.setattr(rf, "make_detector", lambda w, h: BrightBoxDetector())

    rf.run(job, Settings(reframe_stable=False))

    c1 = read_json(job / "reframe" / "c1.json", Reframe)  # 0.25–14.5: pătratul e vizibil
    assert c1.mode == "face"
    assert (c1.src_w, c1.src_h, c1.crop_w, c1.crop_h) == (1280, 720, 404, 720)
    assert c1.keyframes[0].t == 0.0
    assert c1.keyframes[-1].t <= 14.25
    gaps = [b.t - a.t for a, b in pairwise(c1.keyframes)]
    assert max(gaps) == pytest.approx(1.0)  # ffmpeg fps=4 → pas exact 0,25 s
    # Centrul pătratului = 180 + 40*(clip.start + t); x = centru − 202.
    # La viteză constantă, EMA rămâne în urmă cu v·dt·(1−α)/α (≈23 px aici).
    lag = 40 * 0.25 * (1 - rf.EMA_ALPHA) / rf.EMA_ALPHA
    for k in c1.keyframes[3:-1]:
        expected = 180 + 40 * (0.25 + k.t) - 202 - lag
        assert k.x == pytest.approx(expected, abs=8)
    assert all(b.x >= a.x for a, b in pairwise(c1.keyframes))

    c2 = read_json(job / "reframe" / "c2.json", Reframe)  # 15–23: pătratul a dispărut
    assert c2.mode == "blur_fallback"
    assert not list((job / "reframe").glob("*.tmp.*"))


@needs_ffmpeg
def test_run_cache_and_force(tmp_path: Path, monkeypatch) -> None:
    job = _synthetic_job(tmp_path)
    calls: list[int] = []

    class Counting(BrightBoxDetector):
        def detect(self, frame):
            calls.append(1)
            return super().detect(frame)

    monkeypatch.setattr(rf, "make_detector", lambda w, h: Counting())
    (job / "reframe").mkdir()
    (job / "reframe" / "c1.json").write_text("{}")  # c1 „există”, doar c2 se calculează

    rf.run(job, Settings())
    n_c2 = len(calls)
    assert 30 <= n_c2 <= 34  # 8 s la ~4 fps
    assert (job / "reframe" / "c1.json").read_text() == "{}"

    calls.clear()
    rf.run(job, Settings())
    assert calls == []

    rf.run(job, Settings(), force=True)
    assert len(calls) > n_c2


@needs_ffmpeg
def test_reframe_then_render_fake_job(tmp_path: Path, monkeypatch) -> None:
    """Pan-ul din reframe ajunge în render: pătratul rămâne în cadrul 9:16 tot clipul."""
    job = _synthetic_job(tmp_path)
    monkeypatch.setattr(rf, "make_detector", lambda w, h: BrightBoxDetector())
    monkeypatch.setattr(render, "ENCODERS", [("libx264", render.X264_ARGS)])
    rf.run(job, Settings())
    render.run(job, Settings())

    for t in (1.0, 7.0, 13.0):  # fără reframe, la 13 s pătratul ar fi ieșit din crop-ul pe centru
        frame = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                str(t),
                "-i",
                str(job / "out" / "c1.mp4"),
                "-frames:v",
                "1",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-",
            ],
            check=True,
            capture_output=True,
        ).stdout
        img = np.frombuffer(frame, np.uint8).reshape(1920, 1080)
        assert (img > 200).sum() > 100_000, f"pătratul lipsește din cadru la t={t}"


def test_yunet_loads_and_finds_nothing_on_black() -> None:
    if not rf.MODEL_PATH.exists():
        pytest.skip("modelul YuNet nu e descărcat")
    det = rf.YuNetDetector(rf.MODEL_PATH, 1920, 1080)
    assert det.detect(np.zeros((1080, 1920, 3), np.uint8)) == []


def test_missing_model_raises(tmp_path: Path) -> None:
    with pytest.raises(rf.ReframeError, match="YuNet"):
        rf.YuNetDetector(tmp_path / "nope.onnx", 1920, 1080)


def test_small_camera_cut_still_jumps() -> None:
    # ep1, c1 la ~13 s: invitatul cu cagulă (cx≈930) → prezentatorul (cx≈825), ambii pe lângă centru.
    times = [i / 4 for i in range(12)]
    centers = [930.0] * 6 + [825.0] * 6
    kfs = rf.keyframes_from_track(times, centers, crop_w=606, src_w=1920)
    after = [k for k in kfs if k.t >= 1.5]
    assert after[0].x == pytest.approx(825 - 303)


def test_slow_head_motion_is_not_a_cut() -> None:
    times = [i / 4 for i in range(12)]
    centers = [900.0 - 30 * i for i in range(12)]  # se apleacă: 30 px / eșantion
    kfs = rf.keyframes_from_track(times, centers, crop_w=606, src_w=1920)
    assert not any(b.t - a.t < 0.1 for a, b in pairwise(kfs))  # fără perechi de tăietură


# ---------------------------------------------------------------- sursă ne-H.264, citită cu ffmpeg


def _has_encoder(name: str) -> bool:
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"], check=False, capture_output=True, text=True
    )
    return any(line.split()[1:2] == [name] for line in out.stdout.splitlines() if line.strip())


def test_frames_cmd_seeks_before_input_and_scales() -> None:
    cmd = rf.frames_cmd(Path("src.mp4"), 751.2, 38.4, 640, 360)
    assert cmd.index("-ss") < cmd.index("-i")
    assert cmd[cmd.index("-ss") + 1] == "751.200"
    assert cmd[cmd.index("-t") + 1] == "38.400"
    assert cmd[cmd.index("-vf") + 1] == "fps=4,scale=640:360"
    assert cmd[-3:] == ["-pix_fmt", "bgr24", "pipe:1"]


def test_analysis_size_keeps_aspect_and_even() -> None:
    assert rf.analysis_size(3840, 2160) == (640, 360)
    assert rf.analysis_size(1920, 1080) == (640, 360)
    assert rf.analysis_size(1002, 1350) == (640, 862)
    assert rf.analysis_size(320, 240) == (320, 240)  # nu mărim


@needs_ffmpeg
def test_iter_frames_bad_source_is_clear(tmp_path: Path) -> None:
    bad = tmp_path / "x.mp4"
    bad.write_bytes(b"nu e video")
    with pytest.raises(rf.ReframeError, match="x.mp4"):
        list(rf.iter_frames(bad, 0.0, 1.0, 64, 36))


@needs_ffmpeg
@pytest.mark.skipif(not _has_encoder("libsvtav1"), reason="ffmpeg fără libsvtav1")
def test_reframe_reads_av1_source_and_scales_back(tmp_path: Path, monkeypatch) -> None:
    """Sursă AV1 1920x1080 ca original.mp4 (cum o lasă ingest): pătratul e la x=1500..1660."""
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
            "color=c=black:size=1920x1080:rate=25:duration=24",
            "-f",
            "lavfi",
            "-i",
            "color=c=white:size=160x160:rate=25:duration=24",
            "-filter_complex",
            "[0:v][1:v]overlay=x=1500:y=300[v]",
            "-map",
            "[v]",
            "-c:v",
            "libsvtav1",
            "-preset",
            "12",
            "-pix_fmt",
            "yuv420p",
            str(job / "original.mp4"),
        ],
        check=True,
        capture_output=True,
    )
    write_json(
        job / "meta.json",
        Meta(
            duration=24.0,
            width=1920,
            height=1080,
            fps=25.0,
            has_audio=False,
            codec="av1",
            source_path="original.mp4",
        ),
    )
    monkeypatch.setattr(rf, "make_detector", lambda w, h: BrightBoxDetector())

    rf.run(job, Settings())

    c1 = read_json(job / "reframe" / "c1.json", Reframe)
    assert (c1.mode, c1.src_w, c1.src_h, c1.crop_w) == ("face", 1920, 1080, 606)
    # centrul pătratului în sursă = 1580 → x = 1580 − 303; detectat la 640 px, scalat ×3.
    assert {round(k.x) for k in c1.keyframes} <= set(range(1272, 1283))


# ---------------------------------------------------------------- track_stable (REFRAME_STABLE)


CROP_W = 1214.0  # ca la jobul de diagnostic (sursă 4K): dead_zone ~36px, cut_jump ~182px


def test_track_stable_jittery_face_produces_no_moves() -> None:
    # Fața tremură ±20px în jurul lui 1000 -- sub zona moartă (~36px la acest crop_w).
    jitter = [1000.0, 1015.0, 985.0, 1020.0, 990.0, 1010.0, 980.0, 1005.0, 995.0, 1000.0]
    samples = [[F(x)] for x in jitter]
    centers = rf.track_stable(samples, src_h=1080, crop_w=CROP_W)
    assert len(set(centers)) == 1  # nicio mutare acceptată


def test_track_stable_clear_sustained_move_produces_single_move() -> None:
    # 1000 stabil, apoi o mutare clară la 1100 (peste zona moartă, sub pragul de tăietură)
    # care persistă -- trebuie confirmată o singură dată, nu de mai multe ori.
    before = [1000.0] * 6
    after = [1100.0] * 10
    samples = [[F(x)] for x in before + after]
    centers = rf.track_stable(samples, src_h=1080, crop_w=CROP_W)
    assert set(centers) == {1000.0, 1100.0}
    # o singură tranziție 1000 -> 1100 în tot semnalul
    transitions = [b for a, b in pairwise(centers) if a != b]
    assert transitions == [1100.0]


def test_track_stable_brief_wrong_face_blip_does_not_stick() -> None:
    # Diagnosticul din PR: fața corectă lipsește 1-2 cadre, se vede doar fața greșită
    # (deplasare sub pragul de tăietură, dar peste zona moartă) -- apoi fața corectă
    # revine. Nu trebuie să rămână blocat pe fața greșită mai mult de o clipă.
    correct = 1000.0
    wrong = 1120.0  # 120px -- peste zona moartă (~36px), sub pragul de tăietură (~182px)
    samples = (
        [[F(correct)]] * 6
        + [[F(wrong)]] * 2  # blip scurt, sub durata minimă de confirmare (0,9s ~= 4 cadre)
        + [[F(correct)]] * 10
    )
    centers = rf.track_stable(samples, src_h=1080, crop_w=CROP_W)
    # fața corectă rămâne ținta pe tot parcursul -- blip-ul nu a fost confirmat
    assert centers[-1] == correct
    assert centers.count(wrong) == 0


def test_track_stable_camera_cut_jumps_immediately() -> None:
    before = [1000.0] * 6
    after = [1600.0] * 6  # 600px -- clar peste pragul de tăietură (~182px la acest crop_w)
    samples = [[F(x)] for x in before + after]
    centers = rf.track_stable(samples, src_h=1080, crop_w=CROP_W)
    assert centers[5] == 1000.0
    assert centers[6] == 1600.0  # sare imediat, fără să aștepte confirmarea


def test_track_stable_holds_after_confirmed_move_before_accepting_next() -> None:
    # După o mutare confirmată, o a doua mutare (tot sub pragul de tăietură) nu se
    # acceptă decât după STABLE_MIN_HOLD_S -- altfel am înlocui o blocare cu alta.
    first = [1000.0] * 6
    second = [1100.0] * 10  # confirmată (persistă destul)
    third = [1200.0] * 2  # prea devreme după a doua mutare -- nu trebuie confirmată încă
    samples = [[F(x)] for x in first + second + third]
    centers = rf.track_stable(samples, src_h=1080, crop_w=CROP_W)
    assert centers[-1] == 1100.0  # a treia mutare n-a apucat să fie confirmată


def test_track_stable_no_faces_holds_current_position() -> None:
    samples = [[F(1000.0)], [F(1000.0)], [], [], [F(1000.0)]]
    centers = rf.track_stable(samples, src_h=1080, crop_w=CROP_W)
    assert centers == [1000.0, 1000.0, 1000.0, 1000.0, 1000.0]


def test_reframe_clip_stable_flag_selects_tracking_function(monkeypatch, tmp_path: Path) -> None:
    from app.schemas import Clip

    calls = []
    monkeypatch.setattr(
        rf, "sample_frames", lambda *a, **k: ([0.0, 0.25], [[F(1000.0)], [F(1000.0)]])
    )
    monkeypatch.setattr(rf, "track", lambda *a, **k: calls.append("track") or [1000.0, 1000.0])
    monkeypatch.setattr(
        rf, "track_stable", lambda *a, **k: calls.append("track_stable") or [1000.0, 1000.0]
    )

    clip = Clip(
        id="c1", start=0.0, end=0.5, segments=["S1"], hook="h", caption="c",
        hashtags=[], reason="r", score=0.8,
    )

    rf.reframe_clip(tmp_path / "src.mp4", clip, detector=None, src_w=1920, src_h=1080, stable=True)
    rf.reframe_clip(tmp_path / "src.mp4", clip, detector=None, src_w=1920, src_h=1080, stable=False)

    assert calls == ["track_stable", "track"]
