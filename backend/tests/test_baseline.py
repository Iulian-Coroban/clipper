import random
from pathlib import Path

from baseline import _percentile, _summary, build_duration_pool, place_random_clips

from app.schemas import Clip, Clips, write_json


def test_place_random_clips_respects_bounds_and_no_overlap() -> None:
    rng = random.Random(7)
    pool = [10.0, 20.0, 30.0]
    clips = place_random_clips(duration=300.0, pool=pool, n=8, rng=rng)

    assert len(clips) == 8
    intervals = sorted((c.start, c.end) for c in clips)
    for start, end in intervals:
        assert 0.0 <= start < end <= 300.0
    for (s1, e1), (s2, e2) in zip(intervals, intervals[1:]):
        assert e1 <= s2


def test_place_random_clips_skips_durations_longer_than_episode() -> None:
    rng = random.Random(1)
    clips = place_random_clips(duration=5.0, pool=[100.0], n=8, rng=rng)
    assert clips == []


def test_build_duration_pool_collects_all_clip_durations(tmp_path: Path) -> None:
    episodes_dir = tmp_path
    for slug, spans in [("ep_a", [(0.0, 10.0), (20.0, 35.0)]), ("ep_b", [(5.0, 25.0)])]:
        d = episodes_dir / slug
        d.mkdir()
        write_json(
            d / "clips.json",
            Clips(
                clips=[
                    Clip(
                        id=f"c{i}",
                        start=s,
                        end=e,
                        segments=[],
                        hook="",
                        caption="",
                        hashtags=[],
                        reason="",
                        score=0.0,
                    )
                    for i, (s, e) in enumerate(spans)
                ]
            ),
        )

    pool = build_duration_pool(episodes_dir, ["ep_a", "ep_b"])
    assert sorted(pool) == [10.0, 15.0, 20.0]


def test_percentile_and_summary_on_constant_list() -> None:
    values = [5.0] * 10
    assert _percentile(values, 0.05) == 5.0
    assert _percentile(values, 0.95) == 5.0
    summary = _summary(values)
    assert summary == {"mean": 5.0, "p5": 5.0, "p95": 5.0}


def test_percentile_monotonic() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert _percentile(values, 0.0) == 1.0
    assert _percentile(values, 1.0) == 5.0
    assert _percentile(values, 0.05) < _percentile(values, 0.95)
