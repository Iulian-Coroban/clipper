"""
Punctul de intrare al API-ului FastAPI.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import clips, jobs
from app.config import get_settings
from app.db import init_db

settings = get_settings()
init_db()

app = FastAPI(title="Clipper API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# check_dir=False: nu creăm proactiv data_dir doar pentru montare (ar crea un
# folder "data" gol oriunde pornește procesul, inclusiv sub backend/ la teste
# -- și setuptools vede atunci "două pachete" la editable install). Cererile
# către /media pentru fișiere care nu există încă primesc, corect, 404.
app.mount("/media", StaticFiles(directory=settings.data_dir, check_dir=False), name="media")

app.include_router(jobs.router)
app.include_router(clips.router)


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok"}
