import json
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.pipeline import select
from app.schemas import Segment, Segments, SelectedClip, Selection, read_json, write_json


def _text_response(
    clips: list,
    model: str = "claude-haiku-5-5",
    input_tokens: int = 100,
    output_tokens: int = 50,
    stop_reason: str = "end_turn",
) -> SimpleNamespace:
    block = SimpleNamespace(type="text", text=json.dumps({"clips": clips}))
    return SimpleNamespace(
        content=[block],
        model=model,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
        stop_reason=stop_reason,
        stop_details=None,
    )


# Alias scurt, folosit în tot fișierul — răspunsul "normal" (fără retry/refuz).
_fake_response = _text_response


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
    return Settings(claude_model="claude-haiku-5-5", max_clips=8)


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


# ---------------------------------------------------------------- format API (punctul 1)


def test_call_claude_uses_output_config_not_tool_choice() -> None:
    client = FakeClient([_fake_response([_valid_clip(["S1"])])])

    select._call_claude(client, "claude-haiku-5-5", [{"role": "user", "content": "x"}], [])

    kwargs = client.messages.calls[0]
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
    assert kwargs["output_config"]["format"]["schema"] == select.CLIPS_SCHEMA
    assert kwargs["max_tokens"] == select.SELECT_MAX_TOKENS
    assert "tools" not in kwargs
    assert "tool_choice" not in kwargs


def test_clips_schema_has_no_numeric_or_size_limits() -> None:
    # output_config.format respinge minimum/maximum/maxItems (verificat empiric) —
    # schema trimisă serverului nu trebuie să le mai conțină.
    dumped = json.dumps(select.CLIPS_SCHEMA)
    assert "maxItems" not in dumped
    assert "minimum" not in dumped
    assert "maximum" not in dumped
    assert select.CLIPS_SCHEMA["additionalProperties"] is False
    assert select.CLIPS_SCHEMA["properties"]["clips"]["items"]["additionalProperties"] is False


def test_parse_clips_response_raises_on_refusal() -> None:
    response = SimpleNamespace(
        stop_reason="refusal", stop_details=SimpleNamespace(category="x"), content=[]
    )
    with pytest.raises(select.SelectError, match="refusal"):
        select._parse_clips_response(response)


def test_parse_clips_response_raises_on_max_tokens() -> None:
    response = SimpleNamespace(stop_reason="max_tokens", content=[], stop_details=None)
    with pytest.raises(select.SelectError, match="max_tokens"):
        select._parse_clips_response(response)


def test_parse_clips_response_raises_without_text_block() -> None:
    response = SimpleNamespace(stop_reason="end_turn", content=[], stop_details=None)
    with pytest.raises(select.SelectError, match="nu conține text"):
        select._parse_clips_response(response)


def test_parse_clips_response_raises_on_invalid_json() -> None:
    block = SimpleNamespace(type="text", text="nu e json{")
    response = SimpleNamespace(stop_reason="end_turn", content=[block], stop_details=None)
    with pytest.raises(select.SelectError, match="JSON invalid"):
        select._parse_clips_response(response)


def test_parse_clips_response_filters_non_dict_entries(caplog) -> None:
    block = SimpleNamespace(
        type="text", text=json.dumps({"clips": ["nu sunt un obiect", {"segments": ["S1"]}]})
    )
    response = SimpleNamespace(stop_reason="end_turn", content=[block], stop_details=None)

    with caplog.at_level("WARNING"):
        result = select._parse_clips_response(response)

    assert result == [{"segments": ["S1"]}]
    assert any("clips" in r.message for r in caplog.records)


# ---------------------------------------------------------------- selecție de bază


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


# ---------------------------------------------------------------- reîncercare (punctul 3)


def test_retry_succeeds_after_invalid_response() -> None:
    segs = _segments()
    bad_response = _fake_response([_valid_clip(["S99"])])
    good_response = _fake_response([_valid_clip(["S1", "S2"])])
    client = FakeClient([bad_response, good_response])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(client.messages.calls) == 2
    assert len(result) == 1
    assert result[0].segments == ["S1", "S2"]


def test_retry_message_is_plain_user_text_not_tool_result() -> None:
    segs = _segments()
    bad_response = _fake_response([_valid_clip(["S99"])])
    good_response = _fake_response([_valid_clip(["S1", "S2"])])
    client = FakeClient([bad_response, good_response])

    select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    retry_call = client.messages.calls[1]
    retry_user_message = retry_call["messages"][-1]
    assert retry_user_message["role"] == "user"
    assert isinstance(retry_user_message["content"], str)
    assert "CORECTEAZĂ" in retry_user_message["content"]
    assert "tool_result" not in json.dumps(retry_call, default=str)


def test_retry_fails_clip_is_dropped() -> None:
    segs = _segments()
    bad_response = _fake_response([_valid_clip(["S99"])])
    still_bad_response = _fake_response([_valid_clip(["S98"])])
    client = FakeClient([bad_response, still_bad_response])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(client.messages.calls) == 2
    assert result == []


def test_retry_dedupes_clip_resent_from_first_response() -> None:
    segs = _segments()
    first = _fake_response([_valid_clip(["S1", "S2"]), _valid_clip(["S99"])])
    retry = _fake_response([_valid_clip(["S1", "S2"]), _valid_clip(["S3"])])
    client = FakeClient([first, retry])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(client.messages.calls) == 2
    segments_seen = sorted(tuple(c.segments) for c in result)
    assert segments_seen == [("S1", "S2"), ("S3",)]


def test_select_from_chunk_skips_malformed_clip_entries() -> None:
    segs = _segments()
    malformed_response = _fake_response(["un string in loc de obiect", _valid_clip(["S1", "S2"])])
    client = FakeClient([malformed_response])

    result = select._select_from_chunk(
        client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
    )

    assert len(result) == 1
    assert result[0].segments == ["S1", "S2"]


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
    fixed_response = _fake_response([_valid_clip(["S1", "S2", "S3"])])  # 29s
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
    still_too_long_response = _fake_response([_valid_clip(["S1", "S2", "S3", "S4"])])
    client = FakeClient([too_long_response, still_too_long_response])

    with caplog.at_level("WARNING"):
        result = select._select_from_chunk(
            client, _settings(), segs, _segment_by_id(segs), [], candidate_hint=None
        )

    assert len(client.messages.calls) == 2
    assert len(result) == 1
    assert result[0].segments == ["S1", "S2", "S3", "S4"]
    assert any("SELECT_MAX_S" in r.message for r in caplog.records)


# ---------------------------------------------------------------- bucăți (punctele 2, 4)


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


def test_make_chunks_merges_short_last_chunk() -> None:
    # 251 segmente, la 10s distanță -> ~2509s. Fără fix, ultima fereastră (pornind
    # la 2280s) ar avea doar ~229s (sub LAST_CHUNK_MIN_S=300s) -> trebuie lipită.
    segments = [
        Segment(
            id=f"S{i + 1}", start=float(i * 10), end=float(i * 10 + 9), speaker="SPK_0", text=str(i)
        )
        for i in range(251)
    ]

    chunks = select._make_chunks(segments)

    assert len(chunks) == 2
    last_duration = chunks[-1][-1].end - chunks[-1][0].start
    assert last_duration > select.LAST_CHUNK_MIN_S
    assert chunks[-1][-1].id == "S251"


def test_candidate_hint_for_short_episode_is_2_to_4() -> None:
    hint = select._candidate_hint_for_duration(5 * 60)
    assert "2" in hint and "4" in hint


def test_candidate_hint_for_medium_episode_is_6_to_8() -> None:
    hint = select._candidate_hint_for_duration(20 * 60)
    assert "6" in hint and "8" in hint


def test_chunk_candidate_hint_is_4_to_6() -> None:
    hint = select._chunk_candidate_hint()
    assert "4" in hint and "6" in hint


# ---------------------------------------------------------------- ranking (punctele 5, 6)


def test_build_ranking_prompt_includes_duration_and_text() -> None:
    segs = _long_segments()
    seg_by_id = _segment_by_id(segs)
    candidate = SelectedClip(**_valid_clip(["S1", "S2"]))

    prompt = select._build_ranking_prompt([candidate], max_clips=8, segment_by_id=seg_by_id)

    assert "durata=" in prompt
    assert "text=" in prompt
    assert "0,8-1" in prompt or "0,8–1" in prompt  # scala scorului


def test_build_ranking_prompt_truncates_long_text() -> None:
    long_text = "a" * 400
    segs = [Segment(id="S1", start=0.0, end=10.0, speaker="SPK_0", text=long_text)]
    seg_by_id = _segment_by_id(segs)
    candidate = SelectedClip(**_valid_clip(["S1"]))

    prompt = select._build_ranking_prompt([candidate], max_clips=8, segment_by_id=seg_by_id)

    assert "a" * 301 not in prompt
    assert "a" * 300 in prompt


# ---------------------------------------------------------------- sortare finală (punctul 6)


def test_run_sorts_final_clips_by_score_descending(tmp_path, monkeypatch) -> None:
    job_dir = tmp_path
    segs = _segments()
    write_json(job_dir / "segments.json", Segments(segments=segs))

    clip_low = _valid_clip(["S1"])
    clip_low["score"] = 0.3
    clip_high = _valid_clip(["S2", "S3"])
    clip_high["score"] = 0.9
    response = _fake_response([clip_low, clip_high])

    client = FakeClient([response])
    monkeypatch.setattr(select.anthropic, "Anthropic", lambda api_key: client)

    select.run(job_dir, _settings())

    result = read_json(job_dir / "selection.json", Selection)
    assert [c.score for c in result.clips] == [0.9, 0.3]


# ---------------------------------------------------------------- apel suplimentar (punctul 7)


def _medium_segments() -> list[Segment]:
    return [
        Segment(
            id=f"S{i}", start=float(i * 60), end=float(i * 60 + 30), speaker="SPK_0", text=f"t{i}"
        )
        for i in range(1, 15)  # ~14 minute
    ]


def test_top_up_triggers_extra_call_for_long_episode_with_few_clips() -> None:
    segments = _medium_segments()
    seg_by_id = _segment_by_id(segments)
    existing = [SelectedClip(**_valid_clip(["S1"])), SelectedClip(**_valid_clip(["S2"]))]
    extra_response = _fake_response([_valid_clip(["S5"]), _valid_clip(["S7"]), _valid_clip(["S9"])])
    client = FakeClient([extra_response])

    result = select._top_up_if_needed(client, _settings(), segments, seg_by_id, existing, [])

    assert len(client.messages.calls) == 1
    assert len(result) == 5
    sent_prompt = client.messages.calls[0]["messages"][0]["content"]
    assert "S1" in sent_prompt  # intervalul deja ales, de exclus


def test_top_up_not_triggered_for_short_episode() -> None:
    segments = _segments()
    seg_by_id = _segment_by_id(segments)
    existing = [SelectedClip(**_valid_clip(["S1"]))]
    client = FakeClient([])

    result = select._top_up_if_needed(client, _settings(), segments, seg_by_id, existing, [])

    assert result == existing
    assert client.messages.calls == []


def test_top_up_not_triggered_when_enough_clips() -> None:
    segments = _medium_segments()
    seg_by_id = _segment_by_id(segments)
    existing = [SelectedClip(**_valid_clip([f"S{i}"])) for i in range(1, 6)]
    client = FakeClient([])

    result = select._top_up_if_needed(client, _settings(), segments, seg_by_id, existing, [])

    assert result == existing
    assert client.messages.calls == []


def test_top_up_dedupes_new_clips_matching_existing_segments() -> None:
    segments = _medium_segments()
    seg_by_id = _segment_by_id(segments)
    existing = [SelectedClip(**_valid_clip(["S1"])), SelectedClip(**_valid_clip(["S2"]))]
    extra_response = _fake_response([_valid_clip(["S1"]), _valid_clip(["S5"])])
    client = FakeClient([extra_response])

    result = select._top_up_if_needed(client, _settings(), segments, seg_by_id, existing, [])

    segs_seen = [tuple(c.segments) for c in result]
    assert segs_seen.count(("S1",)) == 1
    assert ("S5",) in segs_seen
    assert len(result) == 3


# ---------------------------------------------------------------- restul (neschimbate)


def test_format_segments_includes_duration() -> None:
    text = select._format_segments(_segments())
    assert "[S1] (00:00–00:02, 2s)" in text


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


def test_estimate_cost_is_none_for_unknown_model() -> None:
    calls = [
        select.CallStat(
            model="some-unknown-model", input_tokens=100, output_tokens=100, duration_s=1.0
        )
    ]
    assert select._estimate_cost(calls) is None


def test_normalize_clip_dedupes_hashtags_case_insensitive() -> None:
    clip = _valid_clip(["S1"])
    clip["hashtags"] = ["#Poligraf", "#selly", "#poligraf", "#Selly", "#Nou"]

    normalized = select._normalize_clip(clip)

    assert normalized["hashtags"] == ["#poligraf", "#selly", "#nou"]


def test_normalize_hashtag_lowercases_strips_diacritics_and_spaces() -> None:
    assert select._normalize_hashtag("#Bunicuță") == "#bunicuta"
    assert select._normalize_hashtag("Țânțar Mare") == "#tantarmare"
    assert select._normalize_hashtag("  #Șef  ") == "#sef"


def test_normalize_hashtag_empty_after_normalization_becomes_empty_string() -> None:
    assert select._normalize_hashtag("   ") == ""
    assert select._normalize_hashtag("#") == ""


def test_normalize_clip_drops_hashtags_that_become_empty() -> None:
    clip = _valid_clip(["S1"])
    clip["hashtags"] = ["#poligraf", "   ", "#"]

    normalized = select._normalize_clip(clip)

    assert normalized["hashtags"] == ["#poligraf"]


def test_normalize_clip_dedupes_hashtags_that_differ_only_by_diacritics() -> None:
    clip = _valid_clip(["S1"])
    clip["hashtags"] = ["#Șef", "#sef", "#SEF"]

    normalized = select._normalize_clip(clip)

    assert normalized["hashtags"] == ["#sef"]


def test_normalize_clip_keeps_fewer_than_four_hashtags_without_inventing() -> None:
    clip = _valid_clip(["S1"])
    clip["hashtags"] = ["#poligraf", "#budinca"]

    normalized = select._normalize_clip(clip)

    assert normalized["hashtags"] == ["#poligraf", "#budinca"]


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
