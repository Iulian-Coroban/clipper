from pathlib import Path

from sqlmodel import SQLModel, create_engine

from app import db as db_module
from app.models import Clip, Job


def test_db_path_is_absolute() -> None:
    assert db_module.DB_PATH.is_absolute()


def test_init_db_and_roundtrip_job(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "engine", engine)

    db_module.init_db()
    assert db_path.exists()

    with db_module.get_session() as session:
        session.add(Job(id="job1", filename="ep1.mp4", status="queued", mode="full"))
        session.commit()

    with db_module.get_session() as session:
        job = session.get(Job, "job1")
        assert job is not None
        assert job.status == "queued"
        assert job.mode == "full"
        assert job.progress == 0.0


def test_clip_roundtrip_with_serialized_fields(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "engine", engine)
    SQLModel.metadata.create_all(engine)

    with db_module.get_session() as session:
        session.add(
            Clip(
                id="job1_c1",
                job_id="job1",
                start=0.0,
                end=10.0,
                segments='["S1", "S2"]',
                hook="h",
                caption="c",
                hashtags='["#a", "#b"]',
                reason="r",
                score=0.8,
                version=1,
            )
        )
        session.commit()

    with db_module.get_session() as session:
        clip = session.get(Clip, "job1_c1")
        assert clip is not None
        assert clip.segments == '["S1", "S2"]'
        assert clip.hashtags == '["#a", "#b"]'
        assert clip.version == 1
