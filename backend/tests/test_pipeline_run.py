from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import run as run_module


class FakeStep:
    def __init__(self, name: str, raise_not_implemented: bool = False) -> None:
        self.name = name
        self.calls: list[tuple[Path, bool]] = []
        self.raise_not_implemented = raise_not_implemented

    def run(self, job_dir: Path, settings: Settings, force: bool = False) -> None:
        self.calls.append((job_dir, force))
        if self.raise_not_implemented:
            raise NotImplementedError


def _fake_modules(flags: dict[str, bool] | None = None) -> dict[str, FakeStep]:
    flags = flags or {}
    return {
        name: FakeStep(name, raise_not_implemented=flags.get(name, False))
        for name in run_module.STEPS
    }


def test_run_pipeline_runs_all_steps_in_order(monkeypatch, tmp_path) -> None:
    modules = _fake_modules()
    monkeypatch.setattr(run_module, "_STEP_MODULES", modules)

    order = []
    run_module.run_pipeline(tmp_path, Settings(), on_step=lambda step, i, t: order.append(step))

    assert order == run_module.STEPS
    assert all(len(m.calls) == 1 for m in modules.values())


def test_run_pipeline_on_step_receives_index_and_total(monkeypatch, tmp_path) -> None:
    modules = _fake_modules()
    monkeypatch.setattr(run_module, "_STEP_MODULES", modules)

    seen = []
    run_module.run_pipeline(
        tmp_path,
        Settings(),
        from_step="segment",
        to_step="refine",
        on_step=lambda s, i, t: seen.append((s, i, t)),
    )

    assert seen == [("segment", 0, 3), ("select", 1, 3), ("refine", 2, 3)]


def test_run_pipeline_respects_from_and_to_step(monkeypatch, tmp_path) -> None:
    modules = _fake_modules()
    monkeypatch.setattr(run_module, "_STEP_MODULES", modules)

    run_module.run_pipeline(tmp_path, Settings(), from_step="segment", to_step="refine")

    assert modules["ingest"].calls == []
    assert modules["transcribe"].calls == []
    assert len(modules["segment"].calls) == 1
    assert len(modules["select"].calls) == 1
    assert len(modules["refine"].calls) == 1
    assert modules["reframe"].calls == []


def test_run_pipeline_passes_force_flag(monkeypatch, tmp_path) -> None:
    modules = _fake_modules()
    monkeypatch.setattr(run_module, "_STEP_MODULES", modules)

    run_module.run_pipeline(tmp_path, Settings(), from_step="ingest", to_step="ingest", force=True)

    assert modules["ingest"].calls == [(tmp_path, True)]


def test_run_pipeline_raises_clear_error_for_not_implemented_step(monkeypatch, tmp_path) -> None:
    modules = _fake_modules(flags={"segment": True})
    monkeypatch.setattr(run_module, "_STEP_MODULES", modules)

    with pytest.raises(RuntimeError, match="segment.*nu e implementat"):
        run_module.run_pipeline(tmp_path, Settings(), from_step="segment", to_step="segment")


def test_run_pipeline_invalid_step_range_raises() -> None:
    with pytest.raises(ValueError):
        run_module.run_pipeline(Path("."), Settings(), from_step="refine", to_step="segment")


def test_resolve_job_dir_copies_transcript(tmp_path) -> None:
    settings = Settings(data_dir=str(tmp_path))
    transcript_src = tmp_path / "source_transcript.json"
    transcript_src.write_text("{}", encoding="utf-8")

    args = run_module._parse_args(["--transcript", str(transcript_src), "--job-id", "jobA"])
    job_dir = run_module._resolve_job_dir(args, settings)

    assert job_dir == tmp_path / "jobs" / "jobA"
    assert (job_dir / "transcript.json").read_text(encoding="utf-8") == "{}"


def test_resolve_job_dir_copies_video(tmp_path) -> None:
    settings = Settings(data_dir=str(tmp_path))
    video_src = tmp_path / "source.mp4"
    video_src.write_bytes(b"fake video bytes")

    args = run_module._parse_args(["--video", str(video_src), "--job-id", "jobB"])
    job_dir = run_module._resolve_job_dir(args, settings)

    assert (job_dir / "input.mp4").read_bytes() == b"fake video bytes"


def test_resolve_job_dir_generates_job_id_when_missing(tmp_path) -> None:
    settings = Settings(data_dir=str(tmp_path))
    video_src = tmp_path / "source.mp4"
    video_src.write_bytes(b"x")

    args = run_module._parse_args(["--video", str(video_src)])
    job_dir = run_module._resolve_job_dir(args, settings)

    assert job_dir.parent == tmp_path / "jobs"
    assert job_dir.exists()


def test_main_requires_at_least_one_source() -> None:
    with pytest.raises(SystemExit) as exc_info:
        run_module.main([])
    assert exc_info.value.code == 2


def test_main_transcript_defaults_from_step_to_segment(monkeypatch, tmp_path) -> None:
    settings = Settings(data_dir=str(tmp_path))
    monkeypatch.setattr(run_module, "get_settings", lambda: settings)

    transcript_src = tmp_path / "t.json"
    transcript_src.write_text("{}", encoding="utf-8")

    captured = {}

    def fake_run_pipeline(
        job_dir, settings, from_step=None, to_step=None, force=False, on_step=None
    ):
        captured["from_step"] = from_step

    monkeypatch.setattr(run_module, "run_pipeline", fake_run_pipeline)

    run_module.main(["--transcript", str(transcript_src), "--job-id", "jobC"])

    assert captured["from_step"] == "segment"


def test_main_transcript_explicit_from_step_overrides_default(monkeypatch, tmp_path) -> None:
    settings = Settings(data_dir=str(tmp_path))
    monkeypatch.setattr(run_module, "get_settings", lambda: settings)

    transcript_src = tmp_path / "t.json"
    transcript_src.write_text("{}", encoding="utf-8")

    captured = {}

    def fake_run_pipeline(
        job_dir, settings, from_step=None, to_step=None, force=False, on_step=None
    ):
        captured["from_step"] = from_step

    monkeypatch.setattr(run_module, "run_pipeline", fake_run_pipeline)

    run_module.main(
        ["--transcript", str(transcript_src), "--job-id", "jobD", "--from-step", "ingest"]
    )

    assert captured["from_step"] == "ingest"


def test_main_prints_clear_error_and_exits_1_on_not_implemented(
    monkeypatch, tmp_path, capsys
) -> None:
    settings = Settings(data_dir=str(tmp_path))
    monkeypatch.setattr(run_module, "get_settings", lambda: settings)

    def fake_run_pipeline(*args, **kwargs):
        raise RuntimeError("pasul 'ingest' nu e implementat încă")

    monkeypatch.setattr(run_module, "run_pipeline", fake_run_pipeline)

    video_src = tmp_path / "v.mp4"
    video_src.write_bytes(b"x")

    with pytest.raises(SystemExit) as exc_info:
        run_module.main(["--video", str(video_src)])

    assert exc_info.value.code == 1
    assert "nu e implementat" in capsys.readouterr().err


class ProgressStep(FakeStep):
    """Pas care raportează progres, ca ingest."""

    def run(self, job_dir, settings, force=False, on_progress=None) -> None:
        super().run(job_dir, settings, force)
        if on_progress is not None:
            on_progress(0.5)
            on_progress(1.0)


def test_run_pipeline_forwards_progress_only_to_steps_that_accept_it(monkeypatch, tmp_path) -> None:
    modules = _fake_modules()
    modules["ingest"] = ProgressStep("ingest")
    monkeypatch.setattr(run_module, "_STEP_MODULES", modules)
    seen: list[tuple[str, float]] = []

    run_module.run_pipeline(
        tmp_path, Settings(), to_step="segment", on_progress=lambda s, f: seen.append((s, f))
    )

    assert seen == [("ingest", 0.5), ("ingest", 1.0)]
    assert modules["transcribe"].calls == [
        (tmp_path, False)
    ]  # pașii fără on_progress merg ca înainte


def test_run_pipeline_without_on_progress_does_not_pass_it(monkeypatch, tmp_path) -> None:
    modules = _fake_modules()
    received: list[object] = []

    class Spy(FakeStep):
        def run(self, job_dir, settings, force=False, on_progress=None) -> None:
            received.append(on_progress)

    modules["ingest"] = Spy("ingest")
    monkeypatch.setattr(run_module, "_STEP_MODULES", modules)
    run_module.run_pipeline(tmp_path, Settings(), to_step="ingest")
    assert received == [None]


# --- sincronizare clips.json -> DB (pentru joburi urmărite în DB) -----------


def test_main_syncs_clips_to_db_when_job_is_tracked(monkeypatch, tmp_path) -> None:
    from sqlmodel import create_engine

    from app import db as db_module
    from app.models import Clip, Job
    from app.schemas import Clip as ClipSchema
    from app.schemas import Clips, write_json

    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "engine", engine)
    db_module.init_db()

    settings = Settings(data_dir=str(tmp_path))
    monkeypatch.setattr(run_module, "get_settings", lambda: settings)

    job_id = "tracked1"
    with db_module.get_session() as session:
        session.add(Job(id=job_id, filename="ep.mp4", mode="full"))
        session.commit()

    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    write_json(
        job_dir / "clips.json",
        Clips(
            clips=[
                ClipSchema(
                    id="c1",
                    start=0.0,
                    end=5.0,
                    segments=["S1"],
                    hook="h",
                    caption="c",
                    hashtags=[],
                    reason="r",
                    score=0.9,
                )
            ]
        ),
    )

    def fake_run_pipeline(
        job_dir, settings, from_step=None, to_step=None, force=False, on_step=None
    ):
        if on_step:
            on_step("reframe", 4, 8)  # refine tocmai s-a terminat

    monkeypatch.setattr(run_module, "run_pipeline", fake_run_pipeline)

    run_module.main(["--job-id", job_id, "--from-step", "select"])

    with db_module.get_session() as session:
        clip = session.get(Clip, f"{job_id}_c1")
        assert clip is not None
        assert clip.hook == "h"


def test_main_does_not_create_clip_rows_when_job_not_tracked(monkeypatch, tmp_path) -> None:
    from sqlmodel import create_engine

    from app import db as db_module
    from app.models import Clip
    from app.schemas import Clip as ClipSchema
    from app.schemas import Clips, write_json

    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "engine", engine)
    db_module.init_db()  # DB există, dar fără niciun rând Job

    settings = Settings(data_dir=str(tmp_path))
    monkeypatch.setattr(run_module, "get_settings", lambda: settings)

    job_id = "untracked1"
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    write_json(
        job_dir / "clips.json",
        Clips(
            clips=[
                ClipSchema(
                    id="c1",
                    start=0.0,
                    end=5.0,
                    segments=["S1"],
                    hook="h",
                    caption="c",
                    hashtags=[],
                    reason="r",
                    score=0.9,
                )
            ]
        ),
    )

    def fake_run_pipeline(
        job_dir, settings, from_step=None, to_step=None, force=False, on_step=None
    ):
        if on_step:
            on_step("reframe", 4, 8)

    monkeypatch.setattr(run_module, "run_pipeline", fake_run_pipeline)

    run_module.main(["--job-id", job_id, "--from-step", "select"])

    with db_module.get_session() as session:
        assert session.get(Clip, f"{job_id}_c1") is None
