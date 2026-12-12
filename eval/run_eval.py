"""
Rulează align_shorts.py + score.py pe mai multe episoade și face media
metricilor — cifra finală pentru pitch.

Responsabil: Persoana 2 (selecție).

Citește, per episod din --episodes-dir/{episod}/:
    transcript.json   (app.schemas.Transcript, al episodului)
    shorts/*.json      (un Transcript per short real, pentru align_shorts)
    clips.json         (app.schemas.Clips, ieșirea pipeline-ului pentru acel episod)
Scrie, per episod: ground_truth.json (eval.eval_schemas.GroundTruth)

Episoadele fără toate cele trei intrări sunt sărite (nu intră în medie).

CLI:
    python eval/run_eval.py --episodes-dir data/eval_episodes \\
        [--threshold 70] [--iou 0.3] [--k 8] [--json]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from align_shorts import align, to_ground_truth
from score import score_job

from app.schemas import write_json


def run_eval(episodes_dir: Path, threshold: float, iou_threshold: float, k: int) -> dict:
    episode_reports: dict[str, dict] = {}

    for episode_dir in sorted(p for p in episodes_dir.iterdir() if p.is_dir()):
        transcript_path = episode_dir / "transcript.json"
        shorts_dir = episode_dir / "shorts"
        clips_path = episode_dir / "clips.json"
        if not (transcript_path.exists() and shorts_dir.is_dir() and clips_path.exists()):
            continue

        results = align(transcript_path, shorts_dir, threshold)
        gt_path = episode_dir / "ground_truth.json"
        write_json(gt_path, to_ground_truth(results))

        episode_reports[episode_dir.name] = score_job(clips_path, gt_path, iou_threshold, k)

    return {"episodes": episode_reports, "average": _average_reports(episode_reports)}


def _average_reports(reports: dict[str, dict]) -> dict:
    if not reports:
        return {"precision_at_k": 0.0, "recall": 0.0, "avg_iou": 0.0, "episodes": 0}

    n = len(reports)
    return {
        "precision_at_k": round(sum(r["precision_at_k"] for r in reports.values()) / n, 4),
        "recall": round(sum(r["recall"] for r in reports.values()) / n, 4),
        "avg_iou": round(sum(r["avg_iou"] for r in reports.values()) / n, 4),
        "episodes": n,
    }


def _print_report(result: dict) -> None:
    print(f"{'episod':<20} {'precision@k':>12} {'recall':>8} {'IoU mediu':>10}")
    for name, report in result["episodes"].items():
        print(
            f"{name:<20} {report['precision_at_k']:>12.2%} {report['recall']:>8.2%} "
            f"{report['avg_iou']:>10.3f}"
        )
    avg = result["average"]
    print()
    print(
        f"MEDIE ({avg['episodes']} episoade): precision@k={avg['precision_at_k']:.2%}  "
        f"recall={avg['recall']:.2%}  IoU mediu={avg['avg_iou']:.3f}"
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Rulează align_shorts + score pe mai multe episoade și face media"
    )
    parser.add_argument("--episodes-dir", required=True, type=Path)
    parser.add_argument("--threshold", type=float, default=70.0)
    parser.add_argument("--iou", type=float, default=0.3)
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    result = run_eval(args.episodes_dir, args.threshold, args.iou, args.k)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_report(result)


if __name__ == "__main__":
    main()
