from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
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
    assert worker_module.PROGRESS_START + sum(worker_module.STEP_WEIGHTS.values()) == 100


def test_progress_before_is_cumulative_and_monotonic() -> None:
    values = [worker_module._PROGRESS_BEFORE[s] for s in worker_module.STEPS]
    assert values == sorted(values)
    # jobul preluat = 5%; ingest ocupă 5–7%
    assert values[0] == 5.0
    assert worker_module._PROGRESS_BEFORE["transcribe"] == 7.0
    # render e ultimul -> progresul înainte de el e 100 - 8 (ponderea lui)
    assert worker_module._PROGRESS_BEFORE["render"] == 92.0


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
        lambda job_dir, settings, from_step=None, to_step=None, force=False, on_step=None, on_progress=None: (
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
        job_dir, settings, from_step=None, to_step=None, force=False, on_step=None, on_progress=None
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


def test_rerender_clip_redoes_only_the_edited_clip(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    with db_module.get_session() as session:
        session.add(Job(id="job1", status="done", error="eroare veche"))
        session.commit()

    job_dir = tmp_path / "jobs" / "job1"
    for cid in ("c1", "c2"):
        for path in worker_module._clip_outputs(job_dir, cid):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"vechi-{cid}")

    captured = {}

    def _fake_run_pipeline(
        job_dir, settings, from_step=None, to_step=None, force=False, on_step=None
    ):
        captured["from_step"] = from_step
        captured["to_step"] = to_step
        captured["force"] = force
        with db_module.get_session() as session:
            captured["error_during_run"] = session.get(Job, "job1").error

    monkeypatch.setattr(worker_module, "run_pipeline", _fake_run_pipeline)

    worker_module.rerender_clip("job1", "c1")

    # fără force: cache-ul per clip sare peste c2
    assert captured == {
        "from_step": "reframe",
        "to_step": "render",
        "force": False,
        "error_during_run": None,
    }
    assert not any(p.exists() for p in worker_module._clip_outputs(job_dir, "c1"))
    assert all(p.read_text() == "vechi-c2" for p in worker_module._clip_outputs(job_dir, "c2"))


def test_rerender_clip_failure_sets_error(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    with db_module.get_session() as session:
        session.add(Job(id="job1", status="done"))
        session.commit()

    def _boom(*args, **kwargs):
        raise RuntimeError("render a picat")

    monkeypatch.setattr(worker_module, "run_pipeline", _boom)

    with pytest.raises(RuntimeError):
        worker_module.rerender_clip("job1", "c1")

    with db_module.get_session() as session:
        assert session.get(Job, "job1").error == "render a picat"


# --- progres în interiorul pașilor ---------------------------------------------


def test_step_progress_maps_ingest_to_its_range() -> None:
    assert worker_module.step_progress("ingest", 0.0) == 5.0
    assert worker_module.step_progress("ingest", 0.5) == 6.0
    assert worker_module.step_progress("ingest", 1.0) == 7.0
    assert worker_module.step_progress("ingest", 1.7) == 7.0  # limitat la intervalul pasului


def test_on_progress_writes_at_most_once_per_second(monkeypatch) -> None:
    writes: list[float] = []
    monkeypatch.setattr(
        worker_module, "_update_job", lambda job_id, **fields: writes.append(fields["progress"])
    )
    now = [100.0]
    cb = worker_module._on_progress("jobX", clock=lambda: now[0])

    cb("ingest", 0.1)  # prima scriere trece mereu
    for i in range(2, 10):  # 0.2 … 0.9 în aceeași secundă
        now[0] += 0.1
        cb("ingest", i / 10)
    now[0] += 0.25  # a trecut 1,05 s de la prima scriere
    cb("ingest", 0.95)
    now[0] += 5
    cb("ingest", 0.95)  # aceeași valoare: nu mai scriem

    assert writes == [5.2, 6.9]


def test_process_job_reports_ingest_progress_to_db(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)
    with db_module.get_session() as session:
        session.add(Job(id="job4", filename="ep.mp4", mode="full"))
        session.commit()

    seen: list[float] = []

    def _fake_run_pipeline(job_dir, settings, from_step=None, on_step=None, on_progress=None):
        on_step("ingest", 0, 8)
        on_progress("ingest", 0.5)
        with db_module.get_session() as session:
            seen.append(session.get(Job, "job4").progress)
        raise RuntimeError("oprit după ingest")

    monkeypatch.setattr(worker_module, "run_pipeline", _fake_run_pipeline)
    worker_module.process_job("job4")

    assert seen == [6.0]  # mijlocul lui ingest = mijlocul intervalului 5–7%


# --- proxy pentru editor ------------------------------------------------------


def test_proxy_enqueued_once_after_transcribe(monkeypatch) -> None:
    monkeypatch.setattr(worker_module, "_update_job", lambda job_id, **f: None)
    queued: list[str] = []
    cb = worker_module._on_step("jobP", with_proxy=True, enqueue_proxy=queued.append)

    cb("ingest", 0, 8)
    cb("transcribe", 1, 8)
    assert queued == []  # transcribe încă rulează
    cb("segment", 2, 8)
    cb("select", 3, 8)
    assert queued == ["jobP"]


def test_proxy_not_enqueued_for_transcript_jobs(monkeypatch) -> None:
    monkeypatch.setattr(worker_module, "_update_job", lambda job_id, **f: None)
    queued: list[str] = []
    cb = worker_module._on_step("jobT", with_proxy=False, enqueue_proxy=queued.append)
    for i, step in enumerate(["segment", "select", "refine"]):
        cb(step, i, 3)
    assert queued == []


def test_generate_proxy_failure_does_not_raise(tmp_path, monkeypatch) -> None:
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)

    def boom(job_dir, settings, force=False):
        raise RuntimeError("ffmpeg a murit")

    monkeypatch.setattr(worker_module.proxy, "run", boom)
    worker_module.generate_proxy("jobX")  # doar loghează


# --- ETA (eta_seconds) ------------------------------------------------------------


def test_on_step_writes_eta_with_progress(monkeypatch) -> None:
    writes: list[dict] = []
    monkeypatch.setattr(worker_module, "_update_job", lambda job_id, **f: writes.append(f))
    seen: list[tuple] = []

    def fake_remaining(job_dir, settings, step, fraction=0.0):
        seen.append((job_dir.name, step, fraction))
        return 321.0

    monkeypatch.setattr(worker_module.eta, "remaining_s", fake_remaining)
    worker_module._on_step("jobE")("transcribe", 1, 8)

    assert writes == [{"step": "transcribe", "progress": 7.0, "eta_seconds": 321.0}]
    assert seen == [("jobE", "transcribe", 0.0)]


def test_on_progress_writes_eta_in_same_update(monkeypatch) -> None:
    writes: list[dict] = []
    monkeypatch.setattr(worker_module, "_update_job", lambda job_id, **f: writes.append(f))
    monkeypatch.setattr(
        worker_module.eta, "remaining_s", lambda d, s, step, fraction=0.0: 1000 * (1 - fraction)
    )
    now = [0.0]
    cb = worker_module._on_progress("jobE", clock=lambda: now[0])

    cb("transcribe", 0.5)
    now[0] += 0.5
    cb("transcribe", 0.6)  # sub o secundă: nicio scriere, nici pentru ETA
    now[0] += 1.0
    cb("transcribe", 0.7)

    assert writes == [
        {"progress": worker_module.step_progress("transcribe", 0.5), "eta_seconds": 500.0},
        {
            "progress": worker_module.step_progress("transcribe", 0.7),
            "eta_seconds": pytest.approx(300.0),
        },
    ]


def test_eta_none_when_estimate_impossible(monkeypatch) -> None:
    writes: list[dict] = []
    monkeypatch.setattr(worker_module, "_update_job", lambda job_id, **f: writes.append(f))
    monkeypatch.setattr(worker_module.eta, "remaining_s", lambda *a, **k: None)
    worker_module._on_step("jobE")("ingest", 0, 8)
    assert writes[0]["eta_seconds"] is None


def _job_with_pipeline(tmp_path, monkeypatch, job_id, fake_run_pipeline):
    _use_tmp_db(tmp_path, monkeypatch)
    settings = worker_module.get_settings()
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(worker_module, "get_settings", lambda: settings)
    with db_module.get_session() as session:
        session.add(Job(id=job_id, filename="ep.mp4", mode="full", eta_seconds=120.0))
        session.commit()
    monkeypatch.setattr(worker_module, "run_pipeline", fake_run_pipeline)
    worker_module.process_job(job_id)
    with db_module.get_session() as session:
        return session.get(Job, job_id)


def test_done_sets_eta_zero(tmp_path, monkeypatch) -> None:
    job = _job_with_pipeline(tmp_path, monkeypatch, "jobD", lambda *a, **k: None)
    assert (job.status, job.eta_seconds) == ("done", 0.0)


def test_failed_sets_eta_none(tmp_path, monkeypatch) -> None:
    def boom(*a, **k):
        raise RuntimeError("select a picat")

    job = _job_with_pipeline(tmp_path, monkeypatch, "jobF", boom)
    assert (job.status, job.eta_seconds) == ("failed", None)


# --- mark_stale_jobs_failed ---------------------------------------------------


def test_mark_stale_jobs_failed_marks_old_running_job(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    old = datetime.now(UTC) - timedelta(hours=2)
    with db_module.get_session() as session:
        session.add(Job(id="stale", status="running", updated_at=old))
        session.commit()

    marked = worker_module.mark_stale_jobs_failed()

    assert marked == 1
    with db_module.get_session() as session:
        job = session.get(Job, "stale")
        assert job.status == "failed"
        assert job.error == worker_module.STALE_RUNNING_ERROR


def test_mark_stale_jobs_failed_marks_old_queued_job(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    old = datetime.now(UTC) - timedelta(hours=2)
    with db_module.get_session() as session:
        session.add(Job(id="stale", status="queued", updated_at=old))
        session.commit()

    worker_module.mark_stale_jobs_failed()

    with db_module.get_session() as session:
        assert session.get(Job, "stale").status == "failed"


def test_mark_stale_jobs_failed_leaves_recent_running_job_alone(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    recent = datetime.now(UTC) - timedelta(minutes=5)
    with db_module.get_session() as session:
        session.add(Job(id="fresh", status="running", updated_at=recent))
        session.commit()

    marked = worker_module.mark_stale_jobs_failed()

    assert marked == 0
    with db_module.get_session() as session:
        assert session.get(Job, "fresh").status == "running"


def test_mark_stale_jobs_failed_leaves_done_job_alone(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    old = datetime.now(UTC) - timedelta(hours=5)
    with db_module.get_session() as session:
        session.add(Job(id="done1", status="done", updated_at=old))
        session.commit()

    worker_module.mark_stale_jobs_failed()

    with db_module.get_session() as session:
        assert session.get(Job, "done1").status == "done"


def test_mark_stale_jobs_failed_respects_custom_threshold(tmp_path, monkeypatch) -> None:
    _use_tmp_db(tmp_path, monkeypatch)
    ten_minutes_ago = datetime.now(UTC) - timedelta(minutes=10)
    with db_module.get_session() as session:
        session.add(Job(id="j", status="running", updated_at=ten_minutes_ago))
        session.commit()

    marked = worker_module.mark_stale_jobs_failed(threshold_s=300)  # 5 minute

    assert marked == 1
