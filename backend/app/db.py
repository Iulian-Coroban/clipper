"""
Conexiunea la baza de date (SQLite, via SQLModel).

Calea e absolută (rezolvată din settings.data_dir), ca api-ul și worker-ul
să vadă același fișier indiferent din ce director sunt lansate.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings

settings = get_settings()
DB_PATH = Path(settings.data_dir).resolve() / "clipper.db"
engine = create_engine(f"sqlite:///{DB_PATH}")


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    SQLModel.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """create_all nu modifică tabele existente: adaugă coloanele noi în bazele vechi."""
    columns = {c["name"] for c in inspect(engine).get_columns("job")}
    if "eta_seconds" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE job ADD COLUMN eta_seconds REAL"))
    if "updated_at" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE job ADD COLUMN updated_at DATETIME"))
            # Rândurile vechi n-au updated_at -- created_at e cea mai bună aproximare
            # (altfel ar părea toate "abandonate de la începutul timpului").
            conn.execute(text("UPDATE job SET updated_at = created_at WHERE updated_at IS NULL"))


def get_session() -> Session:
    return Session(engine)
