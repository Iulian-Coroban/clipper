"""
Conversia subtitrărilor automate YouTube (format json3, produs de
`yt-dlp --write-auto-subs --sub-format json3`) în contractul Transcript din
backend/app/schemas.py.

Responsabil: Persoana 2 (selecție) — unealtă de research, nu face parte din
pipeline-ul principal (de aceea stă în eval/tools/, nu în backend/app/pipeline/).

Aproximări asumate (json3 nu dă timp per cuvânt, doar per „bucată" de text):
- O bucată (`seg`) poate conține mai multe cuvinte lipite, cu un singur
  timestamp. Împărțim timpul bucății liniar pe cuvintele ei, până la
  timestamp-ul bucății următoare.
- YouTube nu identifică vorbitorii — doar marchează „schimbare de vorbitor"
  (prefixul ">>" / flag-ul isSpeakerChange). Alternăm eticheta SPK_0/SPK_1 la
  fiecare schimbare; nu știm care etichetă corespunde cui.
- Textele care sunt doar adnotări între paranteze drepte (ex. „[muzică]")
  sunt eliminate — nu sunt cuvinte vorbite.

CLI:
    python eval/tools/yt_subs_to_transcript.py --json3 input.ro.json3 \\
        --out transcript.json [--language ro]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from app.schemas import Transcript, Word, write_json

_BRACKET_RE = re.compile(r"^\[.*\]$")


def _flatten_chunks(data: dict) -> list[tuple[float, str, bool]]:
    chunks: list[tuple[float, str, bool]] = []
    for event in data.get("events", []):
        event_start = event.get("tStartMs", 0)
        for seg in event.get("segs", []):
            text = seg.get("utf8", "")
            start_ms = event_start + seg.get("tOffsetMs", 0)
            chunks.append((start_ms, text, bool(seg.get("isSpeakerChange"))))
    chunks.sort(key=lambda c: c[0])
    return chunks


def _words_from_chunks(chunks: list[tuple[float, str, bool]]) -> list[tuple[str, float, bool]]:
    words: list[tuple[str, float, bool]] = []
    for i, (start_ms, text, is_speaker_change) in enumerate(chunks):
        clean = text.strip()
        if clean.startswith(">>"):
            is_speaker_change = True
            clean = clean[2:].strip()

        tokens = [t for t in clean.split() if not _BRACKET_RE.fullmatch(t)]
        if not tokens:
            continue

        next_start_ms = chunks[i + 1][0] if i + 1 < len(chunks) else start_ms + len(tokens) * 300
        span_ms = max(next_start_ms - start_ms, 1)
        step_ms = span_ms / len(tokens)

        for j, token in enumerate(tokens):
            word_start_s = (start_ms + j * step_ms) / 1000.0
            words.append((token, word_start_s, is_speaker_change and j == 0))
    return words


def json3_to_transcript(data: dict, language: str = "ro") -> Transcript:
    raw_words = _words_from_chunks(_flatten_chunks(data))

    result: list[Word] = []
    speaker_idx = 0
    for i, (text, start, is_new_speaker) in enumerate(raw_words):
        if is_new_speaker and i > 0:
            speaker_idx = 1 - speaker_idx
        end = raw_words[i + 1][1] if i + 1 < len(raw_words) else start + 0.3
        end = max(end, start + 0.01)
        result.append(
            Word(
                w=text,
                start=round(start, 3),
                end=round(end, 3),
                speaker=f"SPK_{speaker_idx}",
                score=None,
            )
        )

    duration = result[-1].end if result else 0.0
    return Transcript(language=language, duration=duration, words=result)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convertește subtitrări json3 YouTube în Transcript"
    )
    parser.add_argument("--json3", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--language", default="ro")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    data = json.loads(args.json3.read_text(encoding="utf-8"))
    transcript = json3_to_transcript(data, language=args.language)
    write_json(args.out, transcript)


if __name__ == "__main__":
    main()
