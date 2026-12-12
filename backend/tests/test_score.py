from pathlib import Path

import pytest
from eval_schemas import GroundTruth, GroundTruthClip
from score import _iou, match_clips, score_clips, score_job

from app.schemas import Clip, Clips, write_json


def _clip(clip_id: str, start: float, end: float) -> Clip:
    return Clip(
        id=clip_id,
        start=start,
        end=end,
        segments=[],
        hook="h",
        caption="c",
        hashtags=[],
        reason="r",
        score=0.5,
    )


def _gt(start: float, end: float, match_score: float = 90.0) -> GroundTruthClip:
    return GroundTruthClip(start=start, end=end, match_score=match_score)


def test_iou_exact_overlap_is_one() -> None:
    assert _iou(0.0, 10.0, 0.0, 10.0) == 1.0


def test_iou_partial_overlap() -> None:
    # inter=5, union=(5)+(10)-5=10 -> 0.5
    assert _iou(20.0, 25.0, 20.0, 30.0) == pytest.approx(0.5)


def test_iou_no_overlap_is_zero() -> None:
    assert _iou(0.0, 10.0, 100.0, 110.0) == 0.0


def test_match_clips_hand_calculated_scenario() -> None:
    # Scenariu calculat de mână (vezi docstring-ul PR-ului):
    # c1 nimerește GT1 (IoU=1.0), c2 nimerește GT2 (IoU=0.5),
    # c3 nu nimerește GT3 (IoU=0.1 < 0.3), c4 nu nimerește nimic (IoU=0).
    clips = [
        _clip("c1", 0.0, 10.0),
        _clip("c2", 20.0, 25.0),
        _clip("c3", 41.0, 42.0),
        _clip("c4", 100.0, 110.0),
    ]
    gt_clips = [_gt(0.0, 10.0), _gt(20.0, 30.0), _gt(40.0, 50.0)]

    matches = match_clips(clips, gt_clips, iou_threshold=0.3)

    by_id = {m.clip_id: m for m in matches}
    assert by_id["c1"].hit is True
    assert by_id["c1"].best_iou == 1.0
    assert by_id["c2"].hit is True
    assert by_id["c2"].best_iou == pytest.approx(0.5)
    assert by_id["c3"].hit is False
    assert by_id["c3"].best_iou == pytest.approx(0.1)
    assert by_id["c4"].hit is False
    assert by_id["c4"].best_iou == 0.0


def test_score_clips_precision_recall_avg_iou_hand_calculated() -> None:
    clips = [
        _clip("c1", 0.0, 10.0),
        _clip("c2", 20.0, 25.0),
        _clip("c3", 41.0, 42.0),
        _clip("c4", 100.0, 110.0),
    ]
    gt_clips = [_gt(0.0, 10.0), _gt(20.0, 30.0), _gt(40.0, 50.0)]

    report = score_clips(clips, gt_clips, iou_threshold=0.3, k=4)

    assert report["hits"] == 2
    assert report["precision_at_k"] == pytest.approx(2 / 4)
    assert report["recall"] == pytest.approx(2 / 3, abs=1e-4)
    assert report["avg_iou"] == pytest.approx((1.0 + 0.5) / 2)


def test_score_clips_precision_at_k_uses_only_first_k() -> None:
    clips = [
        _clip("c1", 0.0, 10.0),  # hit
        _clip("c2", 20.0, 25.0),  # hit
        _clip("c3", 41.0, 42.0),  # miss
        _clip("c4", 100.0, 110.0),  # miss
    ]
    gt_clips = [_gt(0.0, 10.0), _gt(20.0, 30.0), _gt(40.0, 50.0)]

    assert score_clips(clips, gt_clips, iou_threshold=0.3, k=2)["precision_at_k"] == pytest.approx(
        1.0
    )
    assert score_clips(clips, gt_clips, iou_threshold=0.3, k=4)["precision_at_k"] == pytest.approx(
        0.5
    )


def test_each_ground_truth_interval_is_matched_at_most_once() -> None:
    clips = [_clip("c1", 0.0, 10.0), _clip("c2", 1.0, 9.0)]
    gt_clips = [_gt(0.0, 10.0)]

    matches = match_clips(clips, gt_clips, iou_threshold=0.3)

    assert matches[0].hit is True
    assert matches[1].hit is False  # singurul GT a fost deja folosit de c1


def test_score_clips_handles_empty_ground_truth() -> None:
    clips = [_clip("c1", 0.0, 10.0)]
    report = score_clips(clips, [], iou_threshold=0.3, k=8)
    assert report["recall"] == 0.0
    assert report["hits"] == 0


def test_score_job_end_to_end(tmp_path: Path) -> None:
    pred_path = tmp_path / "clips.json"
    gt_path = tmp_path / "ground_truth.json"
    write_json(pred_path, Clips(clips=[_clip("c1", 0.0, 10.0), _clip("c2", 100.0, 110.0)]))
    write_json(gt_path, GroundTruth(clips=[_gt(0.0, 10.0)]))

    report = score_job(pred_path, gt_path, iou_threshold=0.3, k=8)

    assert report["hits"] == 1
    assert report["recall"] == 1.0
    assert report["precision_at_k"] == pytest.approx(0.5)
