from pathlib import Path

from app.config import Settings
from app.pipeline import refine
from app.schemas import (
    Clip,
    Clips,
    Segment,
    Segments,
    SelectedClip,
    Selection,
    read_json,
    write_json,
)


def _settings(min_clip_s: int, max_clip_s: int) -> Settings:
    return Settings(min_clip_s=min_clip_s, max_clip_s=max_clip_s)


def test_padding_is_clamped_to_neighbor_segments() -> None:
    segs = [
        Segment(id="S1", start=0.0, end=2.0, speaker="SPK_0", text="a"),
        Segment(id="S2", start=2.1, end=4.0, speaker="SPK_0", text="b"),
        Segment(id="S3", start=4.1, end=6.0, speaker="SPK_0", text="c"),
    ]
    index_of = {s.id: i for i, s in enumerate(segs)}
    selected = SelectedClip(
        segments=["S2"], hook="h", caption="c", hashtags=[], reason="r", score=0.5
    )

    clip = refine._refine_clip(selected, index_of, segs, _settings(min_clip_s=1, max_clip_s=60))

    assert clip is not None
    assert clip.start == 2.0  # clamped to S1.end, nu la 2.1 - 0.25 = 1.85
    assert clip.end == 4.1  # clamped to S3.start, nu la 4.0 + 0.4 = 4.4
    assert clip.segments == ["S2"]


def test_short_clip_is_extended_with_following_segments() -> None:
    segs = [
        Segment(id="S1", start=0.0, end=1.0, speaker="SPK_0", text="a"),
        Segment(id="S2", start=1.1, end=2.0, speaker="SPK_0", text="b"),
        Segment(id="S3", start=2.1, end=3.0, speaker="SPK_0", text="c"),
        Segment(id="S4", start=3.1, end=4.0, speaker="SPK_0", text="d"),
        Segment(id="S5", start=4.1, end=5.0, speaker="SPK_0", text="e"),
    ]
    index_of = {s.id: i for i, s in enumerate(segs)}
    selected = SelectedClip(
        segments=["S3"], hook="h", caption="c", hashtags=[], reason="r", score=0.5
    )

    clip = refine._refine_clip(selected, index_of, segs, _settings(min_clip_s=2, max_clip_s=60))

    assert clip is not None
    assert clip.segments == ["S3", "S4", "S5"]
    assert clip.end == 5.4  # S5.end + padding, fără vecin după


def test_long_clip_is_shrunk_at_segment_boundary() -> None:
    segs = [
        Segment(id="S1", start=0.0, end=2.0, speaker="SPK_0", text="a"),
        Segment(id="S2", start=2.1, end=4.0, speaker="SPK_0", text="b"),
        Segment(id="S3", start=4.1, end=10.0, speaker="SPK_0", text="c"),
    ]
    index_of = {s.id: i for i, s in enumerate(segs)}
    selected = SelectedClip(
        segments=["S1", "S2", "S3"], hook="h", caption="c", hashtags=[], reason="r", score=0.5
    )

    clip = refine._refine_clip(selected, index_of, segs, _settings(min_clip_s=0, max_clip_s=3))

    assert clip is not None
    assert clip.segments == ["S1"]
    assert clip.end - clip.start <= 3.0


def test_unknown_segment_id_returns_none() -> None:
    segs = [Segment(id="S1", start=0.0, end=2.0, speaker="SPK_0", text="a")]
    index_of = {s.id: i for i, s in enumerate(segs)}
    selected = SelectedClip(
        segments=["S99"], hook="h", caption="c", hashtags=[], reason="r", score=0.5
    )

    clip = refine._refine_clip(selected, index_of, segs, _settings(min_clip_s=1, max_clip_s=60))

    assert clip is None


def test_drop_overlaps_keeps_higher_score() -> None:
    low = Clip(
        id="tmp",
        start=0.0,
        end=10.0,
        segments=["S1"],
        hook="h",
        caption="c",
        hashtags=[],
        reason="r",
        score=0.4,
    )
    high = Clip(
        id="tmp",
        start=5.0,
        end=15.0,
        segments=["S2"],
        hook="h",
        caption="c",
        hashtags=[],
        reason="r",
        score=0.9,
    )
    disjoint = Clip(
        id="tmp",
        start=20.0,
        end=25.0,
        segments=["S3"],
        hook="h",
        caption="c",
        hashtags=[],
        reason="r",
        score=0.1,
    )

    kept = refine._drop_overlaps([low, high, disjoint])

    assert kept == [high, disjoint]


def test_run_end_to_end_assigns_ids_by_score(tmp_path: Path) -> None:
    segs = Segments(
        segments=[
            Segment(id="S1", start=0.0, end=2.0, speaker="SPK_0", text="a"),
            Segment(id="S2", start=2.1, end=4.0, speaker="SPK_0", text="b"),
            Segment(id="S3", start=20.0, end=22.0, speaker="SPK_1", text="c"),
            Segment(id="S4", start=22.1, end=24.0, speaker="SPK_1", text="d"),
        ]
    )
    selection = Selection(
        clips=[
            SelectedClip(
                segments=["S1"], hook="h1", caption="c1", hashtags=[], reason="r1", score=0.3
            ),
            SelectedClip(
                segments=["S3", "S4"], hook="h2", caption="c2", hashtags=[], reason="r2", score=0.9
            ),
        ]
    )
    write_json(tmp_path / "segments.json", segs)
    write_json(tmp_path / "selection.json", selection)

    refine.run(tmp_path, _settings(min_clip_s=0, max_clip_s=60))

    result = read_json(tmp_path / "clips.json", Clips)
    assert [c.id for c in result.clips] == ["c1", "c2"]
    assert result.clips[0].hook == "h2"  # scor mai mare -> c1
    assert result.clips[1].hook == "h1"


def test_run_is_cached_unless_forced(tmp_path: Path) -> None:
    segs = Segments(segments=[Segment(id="S1", start=0.0, end=2.0, speaker="SPK_0", text="a")])
    selection = Selection(
        clips=[
            SelectedClip(segments=["S1"], hook="h", caption="c", hashtags=[], reason="r", score=0.5)
        ]
    )
    write_json(tmp_path / "segments.json", segs)
    write_json(tmp_path / "selection.json", selection)
    settings = _settings(min_clip_s=0, max_clip_s=60)

    refine.run(tmp_path, settings)
    out_path = tmp_path / "clips.json"

    out_path.write_text('{"clips": []}', encoding="utf-8")
    refine.run(tmp_path, settings)
    assert out_path.read_text(encoding="utf-8") == '{"clips": []}'

    refine.run(tmp_path, settings, force=True)
    assert out_path.read_text(encoding="utf-8") != '{"clips": []}'
