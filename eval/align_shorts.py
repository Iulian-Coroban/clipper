"""
Aliniază shorts-urile reale (postate deja) cu transcriptul episodului lung,
pentru a construi un ground truth folosit la evaluare (vezi score.py).

Responsabil: Persoana 2 (selecție).

Citește: --source (transcript.json al episodului, app.schemas.Transcript)
         --shorts (director cu shorts-urile reale, deja transcrise)
Scrie: --out (ground_truth.json, eval.eval_schemas.GroundTruth)

CLI:
    python eval/align_shorts.py --source data/jobs/ep1/transcript.json \\
        --shorts data/shorts/ep1/ --out data/jobs/ep1/ground_truth.json [--threshold 70]

Pentru fiecare short, caută în transcriptul episodului fereastra de cuvinte
cu textul cel mai asemănător (rapidfuzz). Dacă scorul de potrivire e sub
--threshold, short-ul e ignorat (probabil editat, reordonat sau din alt episod).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from eval_schemas import GroundTruth


def align(source: Path, shorts_dir: Path, threshold: float = 70.0) -> GroundTruth:
    # TODO: citește transcript.json din `source` (app.schemas.read_json cu Transcript)
    # TODO: pentru fiecare short din `shorts_dir`, transcrie-l (sau citește transcrierea lui)
    # TODO: caută fereastra de cuvinte cu cea mai mare asemănare (rapidfuzz.fuzz.partial_ratio)
    # TODO: ignoră short-urile sub `threshold`; construiește GroundTruth cu restul
    raise NotImplementedError


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Aliniază shorts-uri reale cu un transcript")
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--shorts", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--threshold", type=float, default=70.0)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    ground_truth = align(args.source, args.shorts, args.threshold)
    # TODO: scrie `ground_truth` la args.out (ex. cu app.schemas.write_json)
    raise NotImplementedError


if __name__ == "__main__":
    main()
