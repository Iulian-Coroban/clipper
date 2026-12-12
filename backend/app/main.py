"""
Punctul de intrare al API-ului FastAPI.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.api import clips, jobs

app = FastAPI(title="Clipper API")

app.include_router(jobs.router)
app.include_router(clips.router)


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok"}
