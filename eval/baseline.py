"""
Compară selecția modelului cu un baseline aleatoriu, pe episoadele cu
ground_truth.json (produs de align_shorts.py / build_ground_truth.py).

Responsabil: Persoana 2 (selecție).

Citește, per episod din --episodes-dir/{episod}/:
    transcript.json    (app.schemas.Transcript, doar pentru durata episodului)
    clips.json         (app.schemas.Clips, ieșirea curentă a pipeline-ului)
    ground_truth.json  (eval.eval_schemas.GroundTruth)

Model: scor_clips (eval/score.py) o singură dată pe episod, pe clips.json deja
produs (nu rulează pipeline-ul — asta se face separat, cu app.pipeline.run).

Baseline aleatoriu: pentru fiecare episod, --n-random clipuri (implicit 8)
plasate aleatoriu, nesuprapuse, în [0, durata episodului]; durata fiecărui
clip e trasă (cu revenire) dintr-un pool comun — duratele tuturor clipurilor
alese de model pe toate episoadele din --episodes-dir (nu doar ale acelui
episod, ca pool-ul să nu fie limitat de câte clipuri a ales modelul pentru
un anumit episod). Repetat --trials ori (implicit 200); pentru fiecare
repetiție se calculează media pe episoade a precision@k și recall, plus câte
episoade au avut >=1 hit; raportate ca medie + interval 5-95% pe cele
--trials repetiții.

CLI:
    python eval/baseline.py --episodes-dir ../data/research/episodes \\
        --slugs-file /tmp/slugs.txt [--iou 0.3] [--k 8] [--trials 200] [--seed 42]
"""

from __future__ import annotations

import argparse
import random
import statistics
from pathlib import Path

from score import score_clips

from app.schemas import Clip, Clips, Transcript, read_json
from eval_schemas import GroundTruth


def load_slugs(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def episode_duration(episode_dir: Path) -> float:
    return read_json(episode_dir / "transcript.json", Transcript).duration


def model_clips(episode_dir: Path) -> list[Clip]:
    return read_json(episode_dir / "clips.json", Clips).clips


def ground_truth(episode_dir: Path) -> list:
    return read_json(episode_dir / "ground_truth.json", GroundTruth).clips


def build_duration_pool(episodes_dir: Path, slugs: list[str]) -> list[float]:
    pool: list[float] = []
    for slug in slugs:
        for clip in model_clips(episodes_dir / slug):
            pool.append(clip.end - clip.start)
    return pool


def place_random_clips(
    duration: float, pool: list[float], n: int, rng: random.Random, max_attempts: int = 300
) -> list[Clip]:
    """n clipuri nesuprapuse, cu durate trase din pool, plasate aleatoriu în [0, duration].

    Dacă un clip nu-și găsește loc în max_attempts încercări, e omis (rar, doar
    pe episoade foarte scurte sau cu durate mari trase ghinionist din pool).
    """
    placed: list[tuple[float, float]] = []
    clips: list[Clip] = []
    for i in range(n):
        d = rng.choice(pool)
        if d >= duration:
            continue
        for _ in range(max_attempts):
            start = rng.uniform(0.0, duration - d)
            end = start + d
            if all(end <= lo or start >= hi for lo, hi in placed):
                placed.append((start, end))
                clips.append(
                    Clip(
                        id=f"r{i}",
                        start=start,
                        end=end,
                        segments=[],
                        hook="",
                        caption="",
                        hashtags=[],
                        reason="",
                        score=0.0,
                    )
                )
                break
    return clips


def score_model(episodes_dir: Path, slugs: list[str], iou: float, k: int) -> dict[str, dict]:
    return {
        slug: score_clips(model_clips(episodes_dir / slug), ground_truth(episodes_dir / slug), iou, k)
        for slug in slugs
    }


def run_random_trials(
    episodes_dir: Path,
    slugs: list[str],
    pool: list[float],
    iou: float,
    k: int,
    n_random: int,
    trials: int,
    seed: int,
) -> dict:
    rng = random.Random(seed)
    durations = {slug: episode_duration(episodes_dir / slug) for slug in slugs}
    gts = {slug: ground_truth(episodes_dir / slug) for slug in slugs}

    precisions: list[float] = []
    recalls: list[float] = []
    episodes_with_hit: list[int] = []
    avg_ious_on_hits: list[float] = []  # doar din repetițiile cu >=1 episod cu hit

    for _ in range(trials):
        trial_precisions = []
        trial_recalls = []
        trial_hit_ious = []
        hits_this_trial = 0
        for slug in slugs:
            clips = place_random_clips(durations[slug], pool, n_random, rng)
            report = score_clips(clips, gts[slug], iou, k)
            trial_precisions.append(report["precision_at_k"])
            trial_recalls.append(report["recall"])
            if report["hits"] >= 1:
                hits_this_trial += 1
                trial_hit_ious.append(report["avg_iou"])
        precisions.append(statistics.mean(trial_precisions))
        recalls.append(statistics.mean(trial_recalls))
        episodes_with_hit.append(hits_this_trial)
        if trial_hit_ious:
            avg_ious_on_hits.append(statistics.mean(trial_hit_ious))

    skipped = trials - len(avg_ious_on_hits)
    return {
        "precision_at_k": _summary(precisions),
        "recall": _summary(recalls),
        "episodes_with_hit": _summary(episodes_with_hit),
        "avg_iou_on_hits": _summary(avg_ious_on_hits) if avg_ious_on_hits else None,
        "avg_iou_on_hits_skipped_trials": skipped,
    }


def _percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    idx = (len(ordered) - 1) * p
    lo, hi = int(idx), min(int(idx) + 1, len(ordered) - 1)
    frac = idx - lo
    return ordered[lo] + (ordered[hi] - ordered[lo]) * frac


def _summary(values: list[float]) -> dict:
    return {
        "mean": round(statistics.mean(values), 4),
        "p5": round(_percentile(values, 0.05), 4),
        "p95": round(_percentile(values, 0.95), 4),
    }


def print_model_table(model_scores: dict[str, dict]) -> None:
    print(f"{'episod':<65} {'precision@k':>12} {'recall':>8} {'hits':>5} {'IoU (hit-uri)':>14}")
    for slug, r in model_scores.items():
        print(
            f"{slug:<65} {r['precision_at_k']:>12.2%} {r['recall']:>8.2%} "
            f"{r['hits']:>5} {r['avg_iou']:>14.3f}"
        )
    n = len(model_scores)
    total_hits = sum(r["hits"] for r in model_scores.values())
    hit_ious = [r["avg_iou"] for r in model_scores.values() if r["hits"] > 0]
    print()
    print(
        f"MEDIE ({n} episoade): precision@k={statistics.mean(r['precision_at_k'] for r in model_scores.values()):.2%}  "
        f"recall={statistics.mean(r['recall'] for r in model_scores.values()):.2%}  "
        f"total hit-uri={total_hits}  "
        f"IoU mediu (doar episoade cu hit)={statistics.mean(hit_ious):.3f}"
    )


def print_comparison(model_scores: dict[str, dict], random_summary: dict, n_episodes: int) -> None:
    model_precision = statistics.mean(r["precision_at_k"] for r in model_scores.values())
    model_recall = statistics.mean(r["recall"] for r in model_scores.values())
    model_hit_episodes = sum(1 for r in model_scores.values() if r["hits"] > 0)
    model_hit_ious = [r["avg_iou"] for r in model_scores.values() if r["hits"] > 0]
    model_avg_iou = statistics.mean(model_hit_ious) if model_hit_ious else None

    rp, rr, re = random_summary["precision_at_k"], random_summary["recall"], random_summary["episodes_with_hit"]
    riou = random_summary["avg_iou_on_hits"]

    print()
    print(f"{'metrică':<28} {'model':>14} {'aleatoriu (medie [5-95%])':>34}")
    print(
        f"{'precision@k':<28} {model_precision:>14.2%} "
        f"{rp['mean']:>10.2%} [{rp['p5']:.2%} - {rp['p95']:.2%}]"
    )
    print(
        f"{'recall':<28} {model_recall:>14.2%} "
        f"{rr['mean']:>10.2%} [{rr['p5']:.2%} - {rr['p95']:.2%}]"
    )
    print(
        f"{'episoade cu >=1 hit':<28} {f'{model_hit_episodes}/{n_episodes}':>14} "
        f"{re['mean']:>6.1f} [{re['p5']:.1f} - {re['p95']:.1f}] / {n_episodes}"
    )
    model_iou_str = f"{model_avg_iou:.3f}" if model_avg_iou is not None else "-"
    if riou is not None:
        riou_str = f"{riou['mean']:>10.3f} [{riou['p5']:.3f} - {riou['p95']:.3f}]"
        skipped = random_summary["avg_iou_on_hits_skipped_trials"]
        if skipped:
            riou_str += f"  ({skipped} repetiții fără niciun hit, excluse)"
    else:
        riou_str = "- (nicio repetiție cu hit)"
    print(f"{'IoU mediu (doar hit-uri)':<28} {model_iou_str:>14} {riou_str}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Model vs. baseline aleatoriu")
    parser.add_argument("--episodes-dir", required=True, type=Path)
    parser.add_argument("--slugs-file", required=True, type=Path)
    parser.add_argument("--iou", type=float, default=0.3)
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--n-random", type=int, default=8)
    parser.add_argument("--trials", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    slugs = load_slugs(args.slugs_file)

    model_scores = score_model(args.episodes_dir, slugs, args.iou, args.k)
    print_model_table(model_scores)

    pool = build_duration_pool(args.episodes_dir, slugs)
    print(f"\npool de durate (din clipurile modelului, {len(pool)} clipuri): "
          f"min={min(pool):.1f}s max={max(pool):.1f}s medie={statistics.mean(pool):.1f}s")

    random_summary = run_random_trials(
        args.episodes_dir, slugs, pool, args.iou, args.k, args.n_random, args.trials, args.seed
    )
    print_comparison(model_scores, random_summary, len(slugs))


if __name__ == "__main__":
    main()
