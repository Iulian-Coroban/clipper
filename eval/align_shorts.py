"""
Aliniază shorts-urile reale (postate deja) cu transcriptul episodului lung,
pentru a construi un ground truth folosit la evaluare (vezi score.py).

Responsabil: Persoana 2 (selecție).

Citește: --source (transcript.json al episodului, app.schemas.Transcript)
         --shorts (director cu un transcript.json pentru fiecare short, în
         același format Transcript — produs de transcribe.py al lui Mădălin)
Scrie: --out (ground_truth.json, eval.eval_schemas.GroundTruth) — doar
       shorts-urile acceptate (scor >= --threshold și >= --min-words cuvinte
       în subtitrare)

Algoritm, pentru fiecare short:
1. Normalizează textul (lowercase, fără diacritice, fără punctuație), atât
   pentru short cât și pentru transcriptul sursă, cuvânt cu cuvânt.
2. Caută în transcriptul sursă, cu ferestre glisante de aceeași lungime (în
   cuvinte) ca short-ul, pasul fiind de un cuvânt, fereastra cu cel mai mare
   scor `rapidfuzz.fuzz.ratio` față de textul normalizat al short-ului.
3. Dacă subtitrarea short-ului are sub --min-words cuvinte, e respins direct
   (fără căutare), cu motivul „prea scurt" — un text prea scurt dă scoruri
   de potrivire nesigure (ratio-ul e lenient pe stringuri scurte).
4. Dacă scorul cel mai bun e sub --threshold, short-ul e marcat respins —
   rămâne în raportul afișat la stdout (cu scorul lui), dar nu intră în
   ground_truth.json. E semn că short-ul a fost editat, reordonat sau vine
   din alt episod.
5. Pentru short-urile acceptate, intervalul [start, end] se citește din
   timpii cuvintelor sursă (start al primului cuvânt din fereastră, end al
   ultimului), nu din timpii proprii ai short-ului.

Notă de performanță: căutarea e O(N_sursă * lungime_short); pentru episoade
foarte lungi (ore) ar merita un pas mai mare sau o pre-filtrare, dar pentru
dimensiunile unui hackathon merge direct.

CLI:
    python eval/align_shorts.py --source data/jobs/ep1/transcript.json \\
        --shorts data/shorts/ep1/ --out data/jobs/ep1/ground_truth.json \\
        [--threshold 70] [--min-words 15]
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

from eval_schemas import GroundTruth, GroundTruthClip
from rapidfuzz import fuzz

from app.schemas import Transcript, read_json, write_json

_DIACRITICS = str.maketrans({"ă": "a", "â": "a", "î": "i", "ș": "s", "ş": "s", "ț": "t", "ţ": "t"})
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


@dataclass
class AlignResult:
    short: str
    score: float
    start: float | None
    end: float | None
    accepted: bool
    reason: str = ""


def _normalize_word(word: str) -> str:
    word = word.lower().translate(_DIACRITICS)
    return _NON_ALNUM_RE.sub("", word)


def _best_window(
    short_words_norm: list[str], source_words_norm: list[str]
) -> tuple[float, int | None]:
    window_len = len(short_words_norm)
    if window_len == 0 or window_len > len(source_words_norm):
        return 0.0, None

    short_text = " ".join(short_words_norm)
    best_score = -1.0
    best_start_idx: int | None = None
    for i in range(len(source_words_norm) - window_len + 1):
        window_text = " ".join(source_words_norm[i : i + window_len])
        score = fuzz.ratio(short_text, window_text)
        if score > best_score:
            best_score = score
            best_start_idx = i
    return best_score, best_start_idx


def align(
    source: Path, shorts_dir: Path, threshold: float = 70.0, min_words: int = 15
) -> list[AlignResult]:
    source_transcript = read_json(source, Transcript)
    source_words_norm = [_normalize_word(w.w) for w in source_transcript.words]

    results: list[AlignResult] = []
    for short_path in sorted(shorts_dir.glob("*.json")):
        short_transcript = read_json(short_path, Transcript)
        short_words_norm = [_normalize_word(w.w) for w in short_transcript.words]

        if len(short_words_norm) < min_words:
            results.append(
                AlignResult(
                    short=short_path.stem,
                    score=0.0,
                    start=None,
                    end=None,
                    accepted=False,
                    reason="prea scurt",
                )
            )
            continue

        score, start_idx = _best_window(short_words_norm, source_words_norm)

        if start_idx is None:
            results.append(
                AlignResult(
                    short=short_path.stem,
                    score=round(score, 2),
                    start=None,
                    end=None,
                    accepted=False,
                    reason="fereastra nu încape în sursă",
                )
            )
            continue

        window_len = len(short_words_norm)
        start = source_transcript.words[start_idx].start
        end = source_transcript.words[start_idx + window_len - 1].end
        accepted = score >= threshold
        results.append(
            AlignResult(
                short=short_path.stem,
                score=round(score, 2),
                start=start,
                end=end,
                accepted=accepted,
                reason="" if accepted else "scor sub prag",
            )
        )
    return results


def to_ground_truth(results: list[AlignResult]) -> GroundTruth:
    clips = [
        GroundTruthClip(start=r.start, end=r.end, match_score=r.score)
        for r in results
        if r.accepted
    ]
    return GroundTruth(clips=clips)


def _print_report(results: list[AlignResult]) -> None:
    print(f"{'short':<30} {'scor':>6}  {'interval':<20} status")
    for r in results:
        interval = f"{r.start:.1f}-{r.end:.1f}" if r.start is not None else "-"
        status = "acceptat" if r.accepted else f"respins ({r.reason})" if r.reason else "respins"
        print(f"{r.short:<30} {r.score:>6.1f}  {interval:<20} {status}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Aliniază shorts-uri reale cu un transcript")
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--shorts", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--threshold", type=float, default=70.0)
    parser.add_argument("--min-words", type=int, default=15)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    results = align(args.source, args.shorts, args.threshold, args.min_words)
    _print_report(results)
    write_json(args.out, to_ground_truth(results))


if __name__ == "__main__":
    main()
