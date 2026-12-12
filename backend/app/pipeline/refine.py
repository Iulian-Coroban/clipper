"""
Pasul 5: refine.

Responsabil: Persoana 2 (selecție).

Citește: data/jobs/{job_id}/selection.json (app.schemas.Selection)
         data/jobs/{job_id}/segments.json (app.schemas.Segments)
Scrie: data/jobs/{job_id}/clips.json (app.schemas.Clips)

Transformă fiecare SelectedClip (listă de id-uri de segmente) într-un Clip
final, cu id unic și start/end calculate din segmentele referite, respectând
limitele settings.min_clip_s / settings.max_clip_s.

Dacă clips.json există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.schemas import (
    Clip,
    Clips,
    Segment,
    Segments,
    SelectedClip,
    Selection,
    read_json,
    write_json,
)

PAD_START_S = 0.25
PAD_END_S = 0.4


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    out_path = job_dir / "clips.json"
    if out_path.exists() and not force:
        return

    selection = read_json(job_dir / "selection.json", Selection)
    segments = read_json(job_dir / "segments.json", Segments)
    ordered_segments = segments.segments
    index_of = {s.id: i for i, s in enumerate(ordered_segments)}

    candidates = [
        clip
        for clip in (
            _refine_clip(selected, index_of, ordered_segments, settings)
            for selected in selection.clips
        )
        if clip is not None
    ]

    kept = _drop_overlaps(candidates)
    clips = [c.model_copy(update={"id": f"c{i + 1}"}) for i, c in enumerate(kept)]
    write_json(out_path, Clips(clips=clips))


def _refine_clip(
    selected: SelectedClip,
    index_of: dict[str, int],
    ordered_segments: list[Segment],
    settings: Settings,
) -> Clip | None:
    try:
        first_idx = index_of[selected.segments[0]]
        last_idx = index_of[selected.segments[-1]]
    except KeyError:
        return None

    first_idx, last_idx = _extend_to_min_duration(
        first_idx, last_idx, ordered_segments, settings.min_clip_s
    )
    start, end = _padded_bounds(first_idx, last_idx, ordered_segments)
    first_idx, last_idx, start, end = _shrink_to_max_duration(
        first_idx, last_idx, start, end, ordered_segments, settings.max_clip_s
    )

    segment_ids = [s.id for s in ordered_segments[first_idx : last_idx + 1]]
    return Clip(
        id="tmp",
        start=start,
        end=end,
        segments=segment_ids,
        hook=selected.hook,
        caption=selected.caption,
        hashtags=selected.hashtags,
        reason=selected.reason,
        score=selected.score,
    )


def _extend_to_min_duration(
    first_idx: int, last_idx: int, segs: list[Segment], min_s: float
) -> tuple[int, int]:
    def duration() -> float:
        return segs[last_idx].end - segs[first_idx].start

    while duration() < min_s and last_idx < len(segs) - 1:
        last_idx += 1
    while duration() < min_s and first_idx > 0:
        first_idx -= 1
    return first_idx, last_idx


def _padded_bounds(first_idx: int, last_idx: int, segs: list[Segment]) -> tuple[float, float]:
    start = segs[first_idx].start - PAD_START_S
    end = segs[last_idx].end + PAD_END_S

    start = max(start, segs[first_idx - 1].end) if first_idx > 0 else max(start, 0.0)
    if last_idx < len(segs) - 1:
        end = min(end, segs[last_idx + 1].start)

    return start, end


def _shrink_to_max_duration(
    first_idx: int,
    last_idx: int,
    start: float,
    end: float,
    segs: list[Segment],
    max_s: float,
) -> tuple[int, int, float, float]:
    while end - start > max_s and last_idx > first_idx:
        last_idx -= 1
        end = segs[last_idx].end + PAD_END_S
        if last_idx < len(segs) - 1:
            end = min(end, segs[last_idx + 1].start)

    if end - start > max_s:
        end = start + max_s

    return first_idx, last_idx, start, end


def _drop_overlaps(candidates: list[Clip]) -> list[Clip]:
    ordered = sorted(candidates, key=lambda c: c.score, reverse=True)
    kept: list[Clip] = []
    for candidate in ordered:
        if any(_overlaps(candidate, kept_clip) for kept_clip in kept):
            continue
        kept.append(candidate)
    return kept


def _overlaps(a: Clip, b: Clip) -> bool:
    return a.start < b.end and b.start < a.end
