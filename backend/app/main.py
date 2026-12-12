"""
Punctul de intrare al API-ului FastAPI.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import clips, jobs
from app.config import get_settings
from app.db import init_db

settings = get_settings()
init_db()

Path(settings.data_dir).mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Clipper API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/media", StaticFiles(directory=settings.data_dir), name="media")

app.include_router(jobs.router)
app.include_router(clips.router)


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok"}
