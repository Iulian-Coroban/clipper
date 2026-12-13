import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import create_engine

from app import db as db_module
from app.config import Settings
from app.models import Clip as ClipModel
from app.models import Job


class FakeQueue:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []

    def enqueue(self, func_path: str, *args, **kwargs) -> None:
        self.calls.append((func_path, args, kwargs))


@pytest.fixture
def api(tmp_path: Path, monkeypatch):
    settings = Settings(data_dir=str(tmp_path))

    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "engine", engine)
    db_module.init_db()

    from app import main
    from app.api import clips as clips_module
    from app.api import jobs as jobs_module

    monkeypatch.setattr(jobs_module, "get_settings", lambda: settings)
    monkeypatch.setattr(clips_module, "get_settings", lambda: settings)

    fake_queue = FakeQueue()
    monkeypatch.setattr(jobs_module, "get_queue", lambda: fake_queue)
    monkeypatch.setattr(clips_module, "get_queue", lambda: fake_queue)

    client = TestClient(main.app)
    return client, settings, fake_queue


def _add_job(settings: Settings, job_id: str, **fields) -> None:
    with db_module.get_session() as session:
        session.add(Job(id=job_id, **fields))
        session.commit()


def _add_clip(job_id: str, clip_id: str, **overrides) -> None:
    defaults = {
        "id": f"{job_id}_{clip_id}",
        "job_id": job_id,
        "start": 10.0,
        "end": 30.0,
        "segments": json.dumps(["S1", "S2"]),
        "hook": "h",
        "caption": "c",
        "hashtags": json.dumps(["#a"]),
        "reason": "r",
        "score": 0.8,
        "version": 1,
    }
    defaults.update(overrides)
    with db_module.get_session() as session:
        session.add(ClipModel(**defaults))
        session.commit()


def test_health(api) -> None:
    client, _, _ = api
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_create_job_streams_upload_and_enqueues(api) -> None:
    client, settings, fake_queue = api

    resp = client.post("/api/jobs", files={"file": ("ep1.mp4", b"video-bytes", "video/mp4")})

    assert resp.status_code == 200
    job_id = resp.json()["id"]

    saved = Path(settings.data_dir) / "jobs" / job_id / "input.mp4"
    assert saved.read_bytes() == b"video-bytes"

    with db_module.get_session() as session:
        job = session.get(Job, job_id)
        assert job.status == "queued"
        assert job.mode == "full"
        assert job.filename == "ep1.mp4"

    assert fake_queue.calls == [("app.worker.process_job", (job_id,), {"job_timeout": 3 * 3600})]


def test_create_job_from_transcript(api) -> None:
    client, settings, fake_queue = api

    transcript_bytes = json.dumps({"language": "ro", "duration": 10.0, "words": []}).encode()
    resp = client.post(
        "/api/jobs/from-transcript",
        files={"transcript": ("t.json", transcript_bytes, "application/json")},
    )

    assert resp.status_code == 200
    job_id = resp.json()["id"]

    saved = Path(settings.data_dir) / "jobs" / job_id / "transcript.json"
    assert json.loads(saved.read_text())["duration"] == 10.0

    with db_module.get_session() as session:
        job = session.get(Job, job_id)
        assert job.mode == "transcript"
        assert job.filename is None

    assert fake_queue.calls[0][0] == "app.worker.process_job"


def test_get_job_not_found(api) -> None:
    client, _, _ = api
    resp = client.get("/api/jobs/nu-exista")
    assert resp.status_code == 404


def test_get_job_status(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1", status="running", step="transcribe", progress=45.0)

    resp = client.get("/api/jobs/job1")
    assert resp.status_code == 200
    assert resp.json() == {
        "id": "job1",
        "status": "running",
        "step": "transcribe",
        "progress": 45.0,
        "eta_seconds": None,  # implicit: nu se știe încă
        "error": None,
    }


def test_get_job_eta_is_rounded_seconds(api) -> None:
    client, settings, _ = api
    _add_job(
        settings, "job1", status="running", step="transcribe", progress=30.0, eta_seconds=412.7
    )
    assert client.get("/api/jobs/job1").json()["eta_seconds"] == 413


def test_init_db_migrates_old_database_without_eta_column(tmp_path: Path, monkeypatch) -> None:
    """O bază creată înainte de eta_seconds: init_db adaugă coloana, rândurile vechi rămân."""
    from sqlalchemy import inspect, text

    db_path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:  # schema tabelei job dinainte de eta_seconds
        conn.execute(
            text(
                "CREATE TABLE job (id VARCHAR PRIMARY KEY, filename VARCHAR, status VARCHAR NOT NULL,"
                " step VARCHAR, progress FLOAT NOT NULL, error VARCHAR, created_at DATETIME NOT NULL,"
                " mode VARCHAR NOT NULL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO job VALUES ('vechi', 'ep.mp4', 'done', NULL, 100.0, NULL,"
                " '2026-12-01 10:00:00', 'full')"
            )
        )
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "engine", engine)

    db_module.init_db()
    db_module.init_db()  # a doua oară nu încearcă să adauge coloana din nou

    assert "eta_seconds" in {c["name"] for c in inspect(engine).get_columns("job")}
    with db_module.get_session() as session:
        job = session.get(Job, "vechi")
        assert (job.status, job.eta_seconds) == ("done", None)
        job.eta_seconds = 12.0
        session.add(job)
        session.commit()


def test_get_job_clips_without_rendered_video(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1", status="done", mode="full")
    _add_clip("job1", "c1")

    resp = client.get("/api/jobs/job1/clips")
    assert resp.status_code == 200
    clip = resp.json()["clips"][0]
    assert clip["id"] == "job1_c1"
    assert clip["segments"] == ["S1", "S2"]
    assert clip["hashtags"] == ["#a"]
    assert clip["video_url"] is None  # out/c1.mp4 nu există
    assert clip["source_url"] is None  # input.mp4 nu există


def test_get_job_clips_with_rendered_video_and_source(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1", status="done", mode="full")
    _add_clip("job1", "c1", version=3)

    job_dir = Path(settings.data_dir) / "jobs" / "job1"
    (job_dir / "out").mkdir(parents=True)
    (job_dir / "out" / "c1.mp4").write_bytes(b"x")
    (job_dir / "out" / "c1.jpg").write_bytes(b"x")
    (job_dir / "input.mp4").write_bytes(b"x")

    resp = client.get("/api/jobs/job1/clips")
    clip = resp.json()["clips"][0]
    assert clip["video_url"] == "/media/jobs/job1/out/c1.mp4?v=3"
    assert clip["thumb_url"] == "/media/jobs/job1/out/c1.jpg?v=3"
    assert clip["source_url"] == "/media/jobs/job1/input.mp4"


def test_source_url_prefers_proxy(api) -> None:
    # Sursă 4K/AV1: ingest o lasă ca original.mp4 (nu se servește), proxy.mp4 vine în fundal.
    client, settings, _ = api
    _add_job(settings, "job1", status="done", mode="full")
    _add_clip("job1", "c1")
    job_dir = Path(settings.data_dir) / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    (job_dir / "original.mp4").write_bytes(b"x")

    clip = client.get("/api/jobs/job1/clips").json()["clips"][0]
    assert clip["source_url"] is None  # proxy-ul încă nu e gata

    (job_dir / "proxy.mp4").write_bytes(b"x")
    clip = client.get("/api/jobs/job1/clips").json()["clips"][0]
    assert clip["source_url"] == "/media/jobs/job1/proxy.mp4"


def test_get_job_transcript_not_found(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")
    resp = client.get("/api/jobs/job1/transcript")
    assert resp.status_code == 404


def test_get_job_transcript_found(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")
    job_dir = Path(settings.data_dir) / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    (job_dir / "transcript.json").write_text(
        json.dumps({"language": "ro", "duration": 5.0, "words": []}), encoding="utf-8"
    )

    resp = client.get("/api/jobs/job1/transcript")
    assert resp.status_code == 200
    assert resp.json()["duration"] == 5.0


def test_patch_clip_hook_caption_does_not_trigger_rerender(api) -> None:
    client, settings, fake_queue = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1")

    resp = client.patch("/api/clips/job1_c1", json={"hook": "hook nou", "caption": "caption nou"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["hook"] == "hook nou"
    assert body["caption"] == "caption nou"
    assert body["version"] == 1  # neschimbat, doar text
    assert fake_queue.calls == []


def test_patch_clip_times_changed_bumps_version_and_enqueues_rerender(api) -> None:
    client, settings, fake_queue = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1", start=10.0, end=30.0, version=1)

    resp = client.patch("/api/clips/job1_c1", json={"start": 12.0, "end": 32.0})

    assert resp.status_code == 200
    body = resp.json()
    assert body["start"] == 12.0
    assert body["end"] == 32.0
    assert body["version"] == 2
    assert fake_queue.calls == [("app.worker.rerender_clip", ("job1", "c1"), {"job_timeout": 3600})]


def test_patch_clip_rejects_start_after_end(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1", start=10.0, end=30.0)

    resp = client.patch("/api/clips/job1_c1", json={"start": 40.0, "end": 30.0})
    assert resp.status_code == 400


def test_patch_clip_rejects_duration_out_of_bounds(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1", start=10.0, end=30.0)

    too_short = client.patch("/api/clips/job1_c1", json={"start": 10.0, "end": 12.0})
    assert too_short.status_code == 400

    too_long = client.patch("/api/clips/job1_c1", json={"start": 10.0, "end": 110.0})
    assert too_long.status_code == 400


def test_patch_clip_rejects_outside_episode_duration(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1", start=10.0, end=30.0)

    job_dir = Path(settings.data_dir) / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    (job_dir / "transcript.json").write_text(
        json.dumps({"language": "ro", "duration": 50.0, "words": []}), encoding="utf-8"
    )

    resp = client.patch("/api/clips/job1_c1", json={"start": 10.0, "end": 60.0})
    assert resp.status_code == 400


def test_patch_clip_not_found(api) -> None:
    client, _, _ = api
    resp = client.patch("/api/clips/nu-exista", json={"hook": "x"})
    assert resp.status_code == 404


def test_patch_clip_syncs_clips_json(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1", start=10.0, end=30.0)

    job_dir = Path(settings.data_dir) / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    clips_json = {
        "clips": [
            {
                "id": "c1",
                "start": 10.0,
                "end": 30.0,
                "segments": ["S1", "S2"],
                "hook": "h",
                "caption": "c",
                "hashtags": ["#a"],
                "reason": "r",
                "score": 0.8,
            }
        ]
    }
    (job_dir / "clips.json").write_text(json.dumps(clips_json), encoding="utf-8")

    client.patch("/api/clips/job1_c1", json={"hook": "hook nou"})

    updated = json.loads((job_dir / "clips.json").read_text(encoding="utf-8"))
    assert updated["clips"][0]["hook"] == "hook nou"


def test_list_jobs_empty(api) -> None:
    client, _, _ = api
    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    assert resp.json() == {"jobs": []}


def test_list_jobs_orders_by_created_at_descending(api) -> None:
    client, settings, _ = api
    _add_job(settings, "older", created_at=datetime(2026, 1, 1, tzinfo=UTC))
    _add_job(settings, "newer", created_at=datetime(2026, 6, 1, tzinfo=UTC))

    ids = [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert ids == ["newer", "older"]


def test_list_jobs_respects_limit_query_param(api) -> None:
    client, settings, _ = api
    for i in range(5):
        _add_job(settings, f"job{i}", created_at=datetime(2026, 1, i + 1, tzinfo=UTC))

    resp = client.get("/api/jobs?limit=2")
    assert len(resp.json()["jobs"]) == 2


def test_list_jobs_default_limit_is_ten(api) -> None:
    client, settings, _ = api
    for i in range(15):
        _add_job(settings, f"job{i}", created_at=datetime(2026, 1, i + 1, tzinfo=UTC))

    assert len(client.get("/api/jobs").json()["jobs"]) == 10


def test_list_jobs_clamps_limit_to_fifty(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")

    resp = client.get("/api/jobs?limit=1000")
    assert resp.status_code == 200
    assert len(resp.json()["jobs"]) == 1  # n-a crăpat, doar a plafonat intern la 50


def test_list_jobs_clamps_limit_to_at_least_one(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")

    resp = client.get("/api/jobs?limit=-5")
    assert resp.status_code == 200
    assert len(resp.json()["jobs"]) == 1


def test_list_jobs_includes_clip_count_and_first_clip_thumb(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1", status="done", mode="full")
    _add_clip("job1", "c1", version=2)
    _add_clip("job1", "c2")

    job_dir = Path(settings.data_dir) / "jobs" / "job1"
    (job_dir / "out").mkdir(parents=True)
    (job_dir / "out" / "c1.jpg").write_bytes(b"x")

    job = client.get("/api/jobs").json()["jobs"][0]
    assert job["clip_count"] == 2
    assert job["thumb_url"] == "/media/jobs/job1/out/c1.jpg?v=2"


def test_list_jobs_thumb_url_none_without_clips(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1", status="running")

    job = client.get("/api/jobs").json()["jobs"][0]
    assert job["clip_count"] == 0
    assert job["thumb_url"] is None


def test_list_jobs_fields(api) -> None:
    client, settings, _ = api
    _add_job(
        settings, "job1", filename="ep.mp4", status="running", step="transcribe", progress=40.0
    )

    job = client.get("/api/jobs").json()["jobs"][0]
    assert job["id"] == "job1"
    assert job["filename"] == "ep.mp4"
    assert job["status"] == "running"
    assert job["step"] == "transcribe"
    assert job["progress"] == 40.0
    assert "created_at" in job


def test_init_db_migrates_old_database_without_updated_at_column(
    tmp_path: Path, monkeypatch
) -> None:
    """O bază creată înainte de updated_at: migrarea adaugă coloana, backfill din created_at."""
    from sqlalchemy import inspect, text

    db_path = tmp_path / "old2.db"
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE job (id VARCHAR PRIMARY KEY, filename VARCHAR, status VARCHAR NOT NULL,"
                " step VARCHAR, progress FLOAT NOT NULL, eta_seconds REAL, error VARCHAR,"
                " created_at DATETIME NOT NULL, mode VARCHAR NOT NULL)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO job VALUES ('vechi', 'ep.mp4', 'running', NULL, 10.0, NULL, NULL,"
                " '2026-12-01 10:00:00', 'full')"
            )
        )
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "engine", engine)

    db_module.init_db()
    db_module.init_db()  # a doua oară nu încearcă să adauge coloana din nou

    assert "updated_at" in {c["name"] for c in inspect(engine).get_columns("job")}
    with db_module.get_session() as session:
        job = session.get(Job, "vechi")
        assert job.updated_at is not None
        assert (
            job.updated_at.year == 2026 and job.updated_at.month == 12 and job.updated_at.day == 1
        )


def test_list_jobs_excludes_failed_jobs(api) -> None:
    client, settings, _ = api
    _add_job(settings, "ok", status="done")
    _add_job(settings, "bad", status="failed", error="ceva a picat")

    ids = [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert ids == ["ok"]


def test_list_jobs_marks_and_excludes_stale_running_job(api) -> None:
    client, settings, _ = api
    stale_time = datetime.now(UTC) - timedelta(hours=2)
    _add_job(settings, "stuck", status="running", updated_at=stale_time)

    ids = [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert ids == []  # marcat failed chiar în timpul cererii -> exclus

    with db_module.get_session() as session:
        job = session.get(Job, "stuck")
        assert job.status == "failed"
        from app.worker import STALE_RUNNING_ERROR

        assert job.error == STALE_RUNNING_ERROR


def test_list_jobs_keeps_recently_updated_running_job(api) -> None:
    client, settings, _ = api
    recent = datetime.now(UTC) - timedelta(minutes=10)
    _add_job(settings, "active", status="running", updated_at=recent)

    ids = [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert ids == ["active"]


def test_list_jobs_keeps_stale_done_job(api) -> None:
    client, settings, _ = api
    old = datetime.now(UTC) - timedelta(hours=10)
    _add_job(settings, "finished", status="done", updated_at=old)

    ids = [j["id"] for j in client.get("/api/jobs").json()["jobs"]]
    assert ids == ["finished"]


def _write_segments(settings: Settings, job_id: str) -> None:
    # S1+S2 cu padding-ul din refine (0.25 s / 0.4 s) => interval original 10.0–30.0.
    job_dir = Path(settings.data_dir) / "jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    segments = {
        "segments": [
            {"id": "S1", "start": 10.25, "end": 20.0, "text": "a"},
            {"id": "S2", "start": 20.0, "end": 29.6, "text": "b"},
        ]
    }
    (job_dir / "segments.json").write_text(json.dumps(segments), encoding="utf-8")


def test_get_job_clips_exposes_original_bounds(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1", start=13.0, end=27.0)
    _write_segments(settings, "job1")

    clip = client.get("/api/jobs/job1/clips").json()["clips"][0]
    assert clip["original_start"] == pytest.approx(10.0)
    assert clip["original_end"] == pytest.approx(30.0)


def test_get_job_clips_original_bounds_none_without_segments(api) -> None:
    client, settings, _ = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1")

    clip = client.get("/api/jobs/job1/clips").json()["clips"][0]
    assert clip["original_start"] is None
    assert clip["original_end"] is None


def test_patch_clip_allows_trim_inside_original(api) -> None:
    client, settings, fake_queue = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1", start=10.0, end=30.0)
    _write_segments(settings, "job1")

    resp = client.patch("/api/clips/job1_c1", json={"start": 13.0, "end": 27.0})
    assert resp.status_code == 200
    assert len(fake_queue.calls) == 1

    # Și înapoi la capetele originale (Resetează), după o tăiere anterioară.
    resp = client.patch("/api/clips/job1_c1", json={"start": 10.0, "end": 30.0})
    assert resp.status_code == 200


@pytest.mark.parametrize("start,end", [(9.0, 25.0), (12.0, 31.0), (5.0, 35.0)])
def test_patch_clip_rejects_extension_outside_original(api, start, end) -> None:
    client, settings, fake_queue = api
    _add_job(settings, "job1")
    _add_clip("job1", "c1", start=10.0, end=30.0)
    _write_segments(settings, "job1")

    resp = client.patch("/api/clips/job1_c1", json={"start": start, "end": end})
    assert resp.status_code == 400
    assert "intervalul original" in resp.json()["detail"]
    assert fake_queue.calls == []
