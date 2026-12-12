"""
Rulează align_shorts.py (eval/) pe fiecare episod din --episodes-root care
are transcript.json și un folder shorts/ cu cel puțin un Transcript, și
arată un tabel: episod, shorts atribuite, câte s-au aliniat (acceptate),
scorul median de potrivire (pe toate shorts-urile atribuite, nu doar cele
acceptate — ca să vedem și cât de slabe sunt respingerile).

Responsabil: Persoana 2 (selecție) — unealtă de research.

Scrie, per episod: shorts/ground_truth.json (eval.eval_schemas.GroundTruth)

CLI:
    python eval/tools/run_alignment_report.py --episodes-root data/research/episodes [--threshold 70]
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

# eval/ (părinte al eval/tools/) trebuie pe sys.path, ca să importăm
# direct align_shorts — avem nevoie de scorurile tuturor shorts-urilor
# atribuite, nu doar de ground_truth.json (care ține doar pe cele acceptate).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from align_shorts import align, to_ground_truth

from app.schemas import write_json


def run_report(episodes_root: Path, threshold: float) -> list[dict]:
    rows: list[dict] = []
    for episode_dir in sorted(p for p in episodes_root.iterdir() if p.is_dir()):
        transcript_path = episode_dir / "transcript.json"
        shorts_dir = episode_dir / "shorts"
        if not (transcript_path.exists() and shorts_dir.is_dir()):
            continue
        if not any(shorts_dir.glob("*.json")):
            continue

        results = align(transcript_path, shorts_dir, threshold)
        write_json(shorts_dir / "ground_truth.json", to_ground_truth(results))

        scores = [r.score for r in results]
        accepted = sum(1 for r in results if r.accepted)
        rows.append(
            {
                "episode": episode_dir.name,
                "assigned": len(results),
                "aligned": accepted,
                "median_score": round(statistics.median(scores), 1) if scores else None,
            }
        )
    return rows


def _print_table(rows: list[dict]) -> None:
    print(f"{'episod':<55} {'atribuite':>9} {'aliniate':>9} {'scor median':>12}")
    for r in rows:
        median = f"{r['median_score']:.1f}" if r["median_score"] is not None else "-"
        print(f"{r['episode']:<55} {r['assigned']:>9} {r['aligned']:>9} {median:>12}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Raport de aliniere shorts -> episod")
    parser.add_argument("--episodes-root", required=True, type=Path)
    parser.add_argument("--threshold", type=float, default=70.0)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    rows = run_report(args.episodes_root, args.threshold)
    _print_table(rows)


if __name__ == "__main__":
    main()
