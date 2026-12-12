"""
Contractele JSON ale pipeline-ului Clipper.

Acesta este fișierul sursă de adevăr pentru formatul fiecărui fișier scris
în `data/jobs/{job_id}/`. Orice pas din pipeline citește și scrie exclusiv
prin modelele de aici. Nu modifici acest fișier fără să anunți echipa —
toată lumea depinde de aceste contracte.

Fluxul de fișiere:
    input.mp4 (sau original.*) -> meta.json + audio.wav [+ proxy.mp4, în fundal]
    -> transcript.json -> segments.json
    -> selection.json -> clips.json -> reframe/{clip_id}.json
    -> subs/{clip_id}.ass -> out/{clip_id}.mp4 + out/{clip_id}.jpg
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import BaseModel

ModelT = TypeVar("ModelT", bound=BaseModel)


class Meta(BaseModel):
    """Descrie video-ul SURSĂ al jobului (nu o copie re-encodată).

    `source_path` e relativ la folderul jobului (ex. "original.mp4" sau "input.mp4");
    reframe și render citesc cadrele de acolo. Câmpurile noi sunt opționale ca
    meta.json-urile vechi (fără ele) să rămână valide.
    """

    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    codec: str | None = None
    source_path: str | None = None


class Word(BaseModel):
    w: str
    start: float
    end: float
    speaker: str | None = None
    score: float | None = None


class Transcript(BaseModel):
    language: str
    duration: float
    words: list[Word]


class Segment(BaseModel):
    id: str
    start: float
    end: float
    speaker: str | None = None
    text: str


class Segments(BaseModel):
    segments: list[Segment]


class SelectedClip(BaseModel):
    segments: list[str]
    hook: str
    caption: str
    hashtags: list[str]
    reason: str
    score: float


class Selection(BaseModel):
    clips: list[SelectedClip]


class Clip(BaseModel):
    id: str
    start: float
    end: float
    segments: list[str]
    hook: str
    caption: str
    hashtags: list[str]
    reason: str
    score: float


class Clips(BaseModel):
    clips: list[Clip]


class Keyframe(BaseModel):
    t: float
    x: float


class Reframe(BaseModel):
    mode: Literal["face", "blur_fallback"]
    src_w: int
    src_h: int
    crop_w: int
    crop_h: int
    keyframes: list[Keyframe]


def read_json(path: Path, model: type[ModelT]) -> ModelT:
    data = json.loads(path.read_text(encoding="utf-8"))
    return model.model_validate(data)


def write_json(path: Path, model: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(model.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
