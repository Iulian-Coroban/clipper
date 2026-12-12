from pathlib import Path

from sqlmodel import create_engine

from app import db as db_module
from app import worker as worker_module
from app.models import Job
from app.schemas import Clip as ClipSchema
from app.schemas import Clips, write_json


def _use_tmp_db(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "engine", engine)
    db_module.init_db()


def test_step_weights_sum_to_100() -> None:
    assert sum(worker_module.STEP_WEIGHTS.values()) == 100


def test_progress_before_is_cumulative_and_monotonic() -> None:
    values = [worker_module._PROGRESS_BEFORE[s] for s in worker_module.STEPS]
    assert values == sorted(values)
    assert values[0] == 0.0
    # transcribe e pasul 2 -> progresul "înainte" de el include doar ingest (5%)
    assert worker_module._PROGRESS_BEFORE["transcribe"] == 5.0
    # render e ultimul -> progresul înainte de el e 100 - 30 (ponderea lui)
    assert worker_module._PROGRESS_BEFORE["render"] == 70.0


def test_process_job_success_marks_done_and_loads_clips(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    job_dir = tmp_path / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    write_json(
        job_dir / "clips.json",
        Clips(
            clips=[
                ClipSchema(
                    id="c1",
                    start=0.0,
                    end=10.0,
                    segments=["S1", "S2"],
                    hook="h",
                    caption="c",
                    hashtags=["#a"],
                    reason="r",
                    score=0.8,
                )
            ]
        ),
    )

    with db_module.get_session() as session:
        session.add(Job(id="job1", filename="ep.mp4", mode="full"))
        session.commit()

    monkeypatch.setattr(
        worker_module,
        "run_pipeline",
        lambda job_dir, settings, from_step=None, to_step=None, force=False, on_step=None: (
            on_step("render", 7, 8) if on_step else None
        ),
    )

    worker_module.process_job("job1")

    with db_module.get_session() as session:
        job = session.get(Job, "job1")
        assert job.status == "done"
        assert job.progress == 100.0
        assert job.error is None

        from app.models import Clip

        clip = session.get(Clip, "job1_c1")
        assert clip is not None
        assert clip.hook == "h"
        assert clip.segments == '["S1", "S2"]'
        assert clip.hashtags == '["#a"]'


def test_process_job_failure_marks_failed_with_error(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    with db_module.get_session() as session:
        session.add(Job(id="job2", filename="ep.mp4", mode="full"))
        session.commit()

    def _boom(*args, **kwargs):
        raise RuntimeError("pasul 'ingest' nu e implementat încă")

    monkeypatch.setattr(worker_module, "run_pipeline", _boom)

    worker_module.process_job("job2")

    with db_module.get_session() as session:
        job = session.get(Job, "job2")
        assert job.status == "failed"
        assert "nu e implementat" in job.error


def test_process_job_failure_still_loads_partial_clips(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    job_dir = tmp_path / "jobs" / "job2b"
    job_dir.mkdir(parents=True)
    write_json(
        job_dir / "clips.json",
        Clips(
            clips=[
                ClipSchema(
                    id="c1",
                    start=0.0,
                    end=10.0,
                    segments=["S1"],
                    hook="h",
                    caption="c",
                    hashtags=[],
                    reason="r",
                    score=0.5,
                )
            ]
        ),
    )

    with db_module.get_session() as session:
        session.add(Job(id="job2b", filename=None, mode="full"))
        session.commit()

    def _boom(*args, **kwargs):
        raise RuntimeError("pasul 'reframe' nu e implementat încă")

    monkeypatch.setattr(worker_module, "run_pipeline", _boom)

    worker_module.process_job("job2b")

    with db_module.get_session() as session:
        job = session.get(Job, "job2b")
        assert job.status == "failed"

        from app.models import Clip

        clip = session.get(Clip, "job2b_c1")
        assert clip is not None
        assert clip.hook == "h"


def test_process_job_transcript_mode_starts_from_segment(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    with db_module.get_session() as session:
        session.add(Job(id="job3", filename=None, mode="transcript"))
        session.commit()

    captured = {}

    def _fake_run_pipeline(
        job_dir, settings, from_step=None, to_step=None, force=False, on_step=None
    ):
        captured["from_step"] = from_step

    monkeypatch.setattr(worker_module, "run_pipeline", _fake_run_pipeline)

    worker_module.process_job("job3")

    assert captured["from_step"] == "segment"


def test_process_job_missing_job_does_nothing(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    # nu trebuie să arunce, doar să nu facă nimic
    worker_module.process_job("nu-exista")


def test_rerender_clip_calls_pipeline_with_reframe_to_render(tmp_path, monkeypatch) -> None:
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    captured = {}

    def _fake_run_pipeline(
        job_dir, settings, from_step=None, to_step=None, force=False, on_step=None
    ):
        captured["from_step"] = from_step
        captured["to_step"] = to_step
        captured["force"] = force

    monkeypatch.setattr(worker_module, "run_pipeline", _fake_run_pipeline)

    worker_module.rerender_clip("job1", "c1")

    assert captured == {"from_step": "reframe", "to_step": "render", "force": True}
