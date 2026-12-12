"""Niciun ffmpeg din pipeline nu are voie să moștenească stdin-ul (terminalul).

Bug real (12 dec.): cu worker-ul pornit într-un terminal, RQ rulează jobul într-un
proces din fundal; ffmpeg citea stdin (așteaptă „q”), kernelul îl oprea cu SIGTTIN
(stare T) și jobul stătea la nesfârșit la „ingest 5%”.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import ingest, reframe, render

FIXTURE = Path(__file__).resolve().parents[2] / "eval" / "fixtures" / "fake_job"

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg lipsește")


@pytest.fixture
def popen_calls(monkeypatch) -> list[tuple[list[str], dict]]:
    calls: list[tuple[list[str], dict]] = []
    real = subprocess.Popen

    class Spy(real):  # type: ignore[misc,valid-type]
        def __init__(self, cmd, *a, **k):
            calls.append((list(cmd), dict(k)))
            super().__init__(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    return calls


def _assert_no_tty_stdin(calls: list[tuple[list[str], dict]]) -> None:
    ffmpeg = [(cmd, k) for cmd, k in calls if Path(cmd[0]).name == "ffmpeg"]
    assert ffmpeg, "testul nu a pornit niciun ffmpeg"
    for cmd, k in ffmpeg:
        assert k.get("stdin") == subprocess.DEVNULL, cmd
        assert "-nostdin" in cmd, cmd


def _job(tmp_path: Path) -> Path:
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
            "testsrc2=size=640x360:rate=25:duration=24",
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
            "200k",
            "-c:a",
            "libopus",
            "-shortest",
            str(job / "input.mp4"),
        ],
        check=True,
        capture_output=True,
    )
    return job


def test_ingest_reframe_render_never_give_ffmpeg_the_terminal(
    tmp_path: Path, monkeypatch, popen_calls
) -> None:
    job = _job(tmp_path)
    popen_calls.clear()  # doar comenzile pipeline-ului, nu cea care a generat video-ul de test
    monkeypatch.setattr(reframe, "make_detector", lambda w, h: _NoFaces())
    monkeypatch.setattr(render, "ENCODERS", [("libx264", render.X264_ARGS)])

    ingest.run(job, Settings())
    reframe.run(job, Settings())
    render.run(job, Settings())

    _assert_no_tty_stdin(popen_calls)


class _NoFaces:
    def detect(self, frame):
        return []
