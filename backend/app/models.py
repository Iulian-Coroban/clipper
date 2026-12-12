"""
Modelele SQLModel pentru persistența joburilor și a clipurilor generate.
"""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel


class Job(SQLModel, table=True):
    id: str = Field(primary_key=True)
    status: str = "pending"
    step: str | None = None
    progress: float = 0.0
    error: str | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Clip(SQLModel, table=True):
    id: str = Field(primary_key=True)
    job_id: str = Field(index=True)
    start: float
    end: float
    hook: str
    caption: str
