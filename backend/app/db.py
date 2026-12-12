"""
Conexiunea la baza de date (SQLite, via SQLModel).

Calea e absolută (rezolvată din settings.data_dir), ca api-ul și worker-ul
să vadă același fișier indiferent din ce director sunt lansate.
"""

from __future__ import annotations

from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings

settings = get_settings()
DB_PATH = Path(settings.data_dir).resolve() / "clipper.db"
engine = create_engine(f"sqlite:///{DB_PATH}")


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    SQLModel.metadata.create_all(engine)


def get_session() -> Session:
    return Session(engine)
