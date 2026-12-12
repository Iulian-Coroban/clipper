"""
Pasul 3: segment.

Responsabil: Persoana 2 (selecție).

Citește: data/jobs/{job_id}/transcript.json (app.schemas.Transcript)
Scrie: data/jobs/{job_id}/segments.json (app.schemas.Segments)

Grupează cuvintele din transcript în segmente (propoziții/fraze), pe baza
pauzelor și a schimbării de vorbitor, pentru a fi oferite lui Claude la
pasul de selecție.

Dacă segments.json există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.schemas import Segment, Segments, Transcript, Word, read_json, write_json

PAUSE_S = 0.7
MAX_SEGMENT_S = 15.0
HARD_MAX_SEGMENT_S = 22.0
SENTENCE_END = (".", "!", "?", "...")


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    out_path = job_dir / "segments.json"
    if out_path.exists() and not force:
        return

    transcript = read_json(job_dir / "transcript.json", Transcript)
    segments = _segment_words(transcript.words)
    write_json(out_path, Segments(segments=segments))


def _segment_words(words: list[Word]) -> list[Segment]:
    segments: list[Segment] = []
    current: list[Word] = []

    for word in words:
        if current and _should_split(current, word):
            segments.append(_build_segment(current, len(segments) + 1))
            current = []
        current.append(word)

    if current:
        segments.append(_build_segment(current, len(segments) + 1))

    return segments


def _should_split(current: list[Word], word: Word) -> bool:
    last = current[-1]

    if word.speaker != last.speaker:
        return True

    if word.start - last.end > PAUSE_S:
        return True

    duration = word.end - current[0].start
    if duration > MAX_SEGMENT_S:
        if last.w.rstrip().endswith(SENTENCE_END):
            return True
        if duration > HARD_MAX_SEGMENT_S:
            return True

    return False


def _build_segment(words: list[Word], index: int) -> Segment:
    return Segment(
        id=f"S{index}",
        start=words[0].start,
        end=words[-1].end,
        speaker=words[0].speaker,
        text=" ".join(w.w for w in words),
    )
