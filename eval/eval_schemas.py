"""
Contractul pentru ground_truth.json — ieșirea lui align_shorts.py, folosită
ca intrare de score.py.

Separat de backend/app/schemas.py (care e contractul pipeline-ului
principal): ground_truth.json nu e un fișier produs de pipeline, ci doar
un artefact intern al evaluării.
"""

from __future__ import annotations

from pydantic import BaseModel


class GroundTruthClip(BaseModel):
    start: float
    end: float
    match_score: float  # scorul de potrivire text (rapidfuzz), 0-100


class GroundTruth(BaseModel):
    clips: list[GroundTruthClip]
