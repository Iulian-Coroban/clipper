"""
Endpoint-uri pentru editarea unui clip generat (hook/caption/hashtags).

Responsabil: Persoana 3 (produs).

Citește/scrie: tabela `Clip` din baza de date (app.models) și
data/jobs/{job_id}/clips.json (app.schemas.Clips) pentru consistență.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/clips", tags=["clips"])


@router.patch("/{clip_id}")
async def update_clip(clip_id: str) -> dict:
    # TODO: primește câmpuri editabile (hook, caption, hashtags) din body
    # TODO: actualizează rândul Clip din baza de date
    # TODO: sincronizează modificarea și în clips.json al jobului corespunzător
    raise NotImplementedError
