"""
Calculează metrici de calitate pentru selecția automată, comparând clipurile
alese de pipeline cu ground_truth.json (produs de align_shorts.py).

Responsabil: Persoana 2 (selecție).

Citește: --pred (clips.json al jobului, app.schemas.Clips)
         --gt (ground_truth.json, eval.eval_schemas.GroundTruth)
Scrie: raport de metrici afișat la stdout (IoU mediu, precision@k, recall).

CLI:
    python eval/score.py --pred data/jobs/ep1/clips.json \\
        --gt data/jobs/ep1/ground_truth.json [--iou 0.3] [--k 8]
"""

from __future__ import annotations

import argparse
from pathlib import Path


def score_job(pred_path: Path, gt_path: Path, iou_threshold: float = 0.3, k: int = 8) -> dict:
    # TODO: citește clips.json din `pred_path` (app.schemas.read_json cu Clips)
    # TODO: citește ground_truth.json din `gt_path` (eval.eval_schemas.GroundTruth)
    # TODO: pentru fiecare clip prezis, calculează IoU cu fiecare clip din ground truth
    # TODO: calculează precision@k (primele `k` clipuri), recall și IoU mediu
    raise NotImplementedError


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluează clipurile alese față de un ground truth")
    parser.add_argument("--pred", required=True, type=Path)
    parser.add_argument("--gt", required=True, type=Path)
    parser.add_argument("--iou", type=float, default=0.3)
    parser.add_argument("--k", type=int, default=8)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    report = score_job(args.pred, args.gt, args.iou, args.k)
    # TODO: afișează raportul (`report`) la stdout, într-un format clar
    raise NotImplementedError


if __name__ == "__main__":
    main()
