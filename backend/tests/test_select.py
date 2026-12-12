from types import SimpleNamespace

import pytest

from app.config import Settings
from app.pipeline import select
from app.schemas import Segment


def _tool_use_block(clips: list[dict], block_id: str = "tool_1") -> SimpleNamespace:
    return SimpleNamespace(
        type="tool_use", name="submit_clips", input={"clips": clips}, id=block_id
    )


def _fake_response(
    clips: list[dict],
    model: str = "claude-haiku-4-5",
    input_tokens: int = 100,
    output_tokens: int = 50,
    block_id: str = "tool_1",
) -> SimpleNamespace:
    return SimpleNamespace(
        content=[_tool_use_block(clips, block_id)],
        model=model,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class FakeMessages:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


class FakeClient:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.messages = FakeMessages(responses)


def _settings() -> Settings:
    return Settings(claude_model="claude-haiku-4-5", max_clips=8)


def _segments() -> list[Segment]:
    return [
        Segment(id="S1", start=0.0, end=2.0, speaker="SPK_0", text="a"),
        Segment(id="S2", start=2.1, end=4.0, speaker="SPK_0", text="b"),
        Segment(id="S3", start=4.1, end=6.0, speaker="SPK_1", text="c"),
    ]


def _valid_clip(segments: list[str]) -> dict:
    return {
        "segments": segments,
        "hook": "Un hook scurt",
        "caption": "O descriere.",
        "hashtags": ["#podcast", "#romania"],
        "reason": "E un moment bun.",
        "score": 0.8,
        "estimated_duration_s": 10,
    }


def _segment_by_id(segs: list[Segment]) -> dict[str, Segment]:
    return {s.id: s for s in segs}


def test_valid_response_no_retry() -> None:
    segs = _segments()
    client = FakeClient([_fake_response([_valid_clip(["S1", "S2"])])])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(result) == 1
    assert result[0].segments == ["S1", "S2"]
    assert len(client.messages.calls) == 1


def test_validate_clip_unknown_id() -> None:
    error, duration_issue = select._validate_clip(_valid_clip(["S99"]), _segment_by_id(_segments()))
    assert error is not None
    assert "necunoscute" in error
    assert duration_issue is False


def test_validate_clip_non_consecutive_ids() -> None:
    error, duration_issue = select._validate_clip(
        _valid_clip(["S1", "S3"]), _segment_by_id(_segments())
    )
    assert error is not None
    assert "neconsecutive" in error
    assert duration_issue is False


def test_retry_succeeds_after_invalid_response() -> None:
    segs = _segments()
    bad_response = _fake_response([_valid_clip(["S99"])])
    good_response = _fake_response([_valid_clip(["S1", "S2"])], block_id="tool_2")
    client = FakeClient([bad_response, good_response])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(client.messages.calls) == 2
    assert len(result) == 1
    assert result[0].segments == ["S1", "S2"]


def test_retry_fails_clip_is_dropped() -> None:
    segs = _segments()
    bad_response = _fake_response([_valid_clip(["S99"])])
    still_bad_response = _fake_response([_valid_clip(["S98"])], block_id="tool_2")
    client = FakeClient([bad_response, still_bad_response])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(client.messages.calls) == 2
    assert result == []


def test_chunking_produces_overlapping_windows() -> None:
    segments = [
        Segment(
            id=f"S{i}", start=float(i * 60), end=float(i * 60 + 30), speaker="SPK_0", text=str(i)
        )
        for i in range(1, 41)  # 40 segmente, un minut distanță -> ~40 min episod
    ]

    chunks = select._make_chunks(segments)

    assert len(chunks) > 1
    for chunk in chunks:
        duration = chunk[-1].end - chunk[0].start
        assert duration <= select.CHUNK_LEN_S + 30

    first_ids = {s.id for s in chunks[0]}
    second_ids = {s.id for s in chunks[1]}
    overlap = first_ids & second_ids
    assert overlap, "ferestrele consecutive ar trebui să se suprapună"


def test_short_episode_is_a_single_chunk() -> None:
    segments = _segments()
    chunks = select._make_chunks(segments)
    assert chunks == [segments]


def test_estimate_cost_matches_dated_snapshot_model_ids() -> None:
    calls = [
        select.CallStat(
            model="claude-haiku-4-5-20251001",
            input_tokens=1_000_000,
            output_tokens=1_000_000,
            duration_s=1.0,
        )
    ]
    assert select._estimate_cost(calls) == 6.0


def test_normalize_clip_dedupes_hashtags_case_insensitive() -> None:
    clip = _valid_clip(["S1"])
    clip["hashtags"] = ["#Poligraf", "#selly", "#poligraf", "#Selly", "#Nou"]

    normalized = select._normalize_clip(clip)

    assert normalized["hashtags"] == ["#Poligraf", "#selly", "#Nou"]


def test_normalize_clip_rescales_score_above_one() -> None:
    clip = _valid_clip(["S1"])
    clip["score"] = 9.2

    normalized = select._normalize_clip(clip)

    assert normalized["score"] == pytest.approx(0.92)


def test_normalize_clip_leaves_valid_score_unchanged() -> None:
    clip = _valid_clip(["S1"])
    clip["score"] = 0.75

    normalized = select._normalize_clip(clip)

    assert normalized["score"] == 0.75


def test_normalize_clip_does_not_truncate_long_hook(caplog) -> None:
    clip = _valid_clip(["S1"])
    clip["hook"] = "Acesta este un hook mult prea lung cu multe cuvinte in el"

    with caplog.at_level("WARNING"):
        normalized = select._normalize_clip(clip)

    assert normalized["hook"] == clip["hook"]
    assert any("hook" in record.message for record in caplog.records)


def test_normalize_clip_short_hook_logs_no_warning(caplog) -> None:
    clip = _valid_clip(["S1"])
    clip["hook"] = "Un hook scurt"

    with caplog.at_level("WARNING"):
        select._normalize_clip(clip)

    assert caplog.records == []


def test_raw_clips_from_filters_non_dict_entries(caplog) -> None:
    tool_block = _tool_use_block(["nu sunt un obiect", {"segments": ["S1"]}])

    with caplog.at_level("WARNING"):
        result = select._raw_clips_from(tool_block)

    assert result == [{"segments": ["S1"]}]
    assert any("clips" in record.message for record in caplog.records)


def test_select_from_chunk_skips_malformed_clip_entries() -> None:
    segs = _segments()
    malformed_response = _fake_response(["un string in loc de obiect", _valid_clip(["S1", "S2"])])
    client = FakeClient([malformed_response])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(result) == 1
    assert result[0].segments == ["S1", "S2"]


def _long_segments() -> list[Segment]:
    return [
        Segment(
            id=f"S{i}",
            start=float((i - 1) * 10),
            end=float((i - 1) * 10 + 9),
            speaker="SPK_0",
            text=str(i),
        )
        for i in range(1, 6)
    ]


def test_format_segments_includes_duration() -> None:
    text = select._format_segments(_segments())
    assert "[S1] (00:00–00:02, 2s)" in text


def test_validate_clip_too_long_is_duration_issue() -> None:
    segs = _long_segments()
    error, duration_issue = select._validate_clip(
        _valid_clip(["S1", "S2", "S3", "S4"]), _segment_by_id(segs)
    )
    assert error is not None
    assert duration_issue is True
    assert "35" in error


def test_too_long_clip_triggers_retry_and_shrinks() -> None:
    segs = _long_segments()
    too_long_response = _fake_response([_valid_clip(["S1", "S2", "S3", "S4"])])  # 39s > 35s
    fixed_response = _fake_response([_valid_clip(["S1", "S2", "S3"])], block_id="tool_2")  # 29s
    client = FakeClient([too_long_response, fixed_response])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(client.messages.calls) == 2
    assert len(result) == 1
    assert result[0].segments == ["S1", "S2", "S3"]


def test_still_too_long_after_retry_is_kept_with_warning(caplog) -> None:
    segs = _long_segments()
    too_long_response = _fake_response([_valid_clip(["S1", "S2", "S3", "S4"])])
    still_too_long_response = _fake_response(
        [_valid_clip(["S1", "S2", "S3", "S4"])], block_id="tool_2"
    )
    client = FakeClient([too_long_response, still_too_long_response])

    with caplog.at_level("WARNING"):
        result = select._select_from_chunk(
            client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
        )

    assert len(client.messages.calls) == 2
    assert len(result) == 1
    assert result[0].segments == ["S1", "S2", "S3", "S4"]
    assert any("SELECT_MAX_S" in r.message for r in caplog.records)


def test_estimate_cost_is_none_for_unknown_model() -> None:
    calls = [
        select.CallStat(
            model="some-unknown-model", input_tokens=100, output_tokens=100, duration_s=1.0
        )
    ]
    assert select._estimate_cost(calls) is None
