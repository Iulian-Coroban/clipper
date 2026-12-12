"""
Conexiunea la baza de date (SQLite, via SQLModel).
"""

from __future__ import annotations

from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings

settings = get_settings()
engine = create_engine(f"sqlite:///{settings.data_dir}/clipper.db")


def init_db() -> None:
    SQLModel.metadata.create_all(engine)


def get_session() -> Session:
    return Session(engine)
