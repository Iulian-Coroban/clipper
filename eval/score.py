"""
Calculează metrici de calitate pentru selecția automată, comparând clipurile
alese de pipeline cu ground_truth.json (produs de align_shorts.py).

Responsabil: Persoana 2 (selecție).

Citește: --pred (clips.json al jobului, app.schemas.Clips)
         --gt (ground_truth.json, eval.eval_schemas.GroundTruth)
Scrie: raport de metrici — tabel la stdout, sau JSON cu --json (pentru pitch/scripting)

Potrivire: pentru fiecare clip prezis, în ordinea din clips.json, se caută
intervalul real (neutilizat încă) cu cel mai mare IoU. Dacă IoU >= --iou,
clipul „nimerește" și intervalul real respectiv nu mai poate fi folosit de
alt clip prezis. Metrici:
- precision@k: din primele --k clipuri prezise, câte au nimerit (dacă sunt
  mai puține de k clipuri, se împarte la numărul efectiv)
- recall: din toate intervalele reale, câte au fost nimerite (de orice clip
  prezis, nu doar din primele k)
- IoU mediu: media IoU-urilor doar pentru clipurile care au nimerit

CLI:
    python eval/score.py --pred data/jobs/ep1/clips.json \\
        --gt data/jobs/ep1/ground_truth.json [--iou 0.3] [--k 8] [--json]
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from eval_schemas import GroundTruth, GroundTruthClip

from app.schemas import Clip, Clips, read_json


@dataclass
class ClipMatch:
    clip_id: str
    best_iou: float
    hit: bool


def _iou(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    inter = max(0.0, min(a_end, b_end) - max(a_start, b_start))
    union = (a_end - a_start) + (b_end - b_start) - inter
    return inter / union if union > 0 else 0.0


def match_clips(
    clips: list[Clip], gt_clips: list[GroundTruthClip], iou_threshold: float
) -> list[ClipMatch]:
    used_gt: set[int] = set()
    matches: list[ClipMatch] = []

    for clip in clips:
        best_iou = 0.0
        best_gt_idx: int | None = None
        for idx, gt in enumerate(gt_clips):
            if idx in used_gt:
                continue
            candidate_iou = _iou(clip.start, clip.end, gt.start, gt.end)
            if candidate_iou > best_iou:
                best_iou = candidate_iou
                best_gt_idx = idx

        hit = best_gt_idx is not None and best_iou >= iou_threshold
        if hit:
            used_gt.add(best_gt_idx)
        matches.append(ClipMatch(clip_id=clip.id, best_iou=round(best_iou, 4), hit=hit))

    return matches


def score_job(pred_path: Path, gt_path: Path, iou_threshold: float = 0.3, k: int = 8) -> dict:
    clips = read_json(pred_path, Clips).clips
    gt = read_json(gt_path, GroundTruth)
    return score_clips(clips, gt.clips, iou_threshold, k)


def score_clips(
    clips: list[Clip], gt_clips: list[GroundTruthClip], iou_threshold: float = 0.3, k: int = 8
) -> dict:
    matches = match_clips(clips, gt_clips, iou_threshold)

    top_k = matches[:k]
    precision_at_k = sum(1 for m in top_k if m.hit) / len(top_k) if top_k else 0.0

    hit_count = sum(1 for m in matches if m.hit)
    recall = hit_count / len(gt_clips) if gt_clips else 0.0

    hit_ious = [m.best_iou for m in matches if m.hit]
    avg_iou = sum(hit_ious) / len(hit_ious) if hit_ious else 0.0

    return {
        "pred_count": len(clips),
        "gt_count": len(gt_clips),
        "k": k,
        "iou_threshold": iou_threshold,
        "hits": hit_count,
        "precision_at_k": round(precision_at_k, 4),
        "recall": round(recall, 4),
        "avg_iou": round(avg_iou, 4),
        "clips": [{"id": m.clip_id, "best_iou": m.best_iou, "hit": m.hit} for m in matches],
    }


def _print_report(report: dict) -> None:
    print(f"{'clip':<10} {'IoU':>6}  hit?")
    for c in report["clips"]:
        print(f"{c['id']:<10} {c['best_iou']:>6.3f}  {'da' if c['hit'] else 'nu'}")
    print()
    print(f"predicții: {report['pred_count']}   ground truth: {report['gt_count']}")
    print(f"precision@{report['k']}: {report['precision_at_k']:.2%}")
    print(f"recall: {report['recall']:.2%}")
    print(f"IoU mediu (potriviri): {report['avg_iou']:.3f}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluează clipurile alese față de un ground truth"
    )
    parser.add_argument("--pred", required=True, type=Path)
    parser.add_argument("--gt", required=True, type=Path)
    parser.add_argument("--iou", type=float, default=0.3)
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--json", action="store_true", help="afișează raportul ca JSON")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    report = score_job(args.pred, args.gt, args.iou, args.k)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report)


if __name__ == "__main__":
    main()
