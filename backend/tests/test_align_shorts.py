from pathlib import Path

from align_shorts import AlignResult, _best_window, _normalize_word, align, to_ground_truth

from app.schemas import Transcript, Word, write_json

SOURCE_WORDS = ["Deci", "tu", "zici", "ca", "nu", "ai", "mintit", "niciodata", "in", "viata", "ta"]


def _make_transcript(words: list[str], step: float = 1.0, dur: float = 0.8) -> Transcript:
    return Transcript(
        language="ro",
        duration=len(words) * step,
        words=[
            Word(w=w, start=i * step, end=i * step + dur, speaker="SPK_0")
            for i, w in enumerate(words)
        ],
    )


def test_normalize_word_strips_diacritics_and_punctuation() -> None:
    assert _normalize_word("Țânțarul,") == "tantarul"
    assert _normalize_word("ȚÂNȚARUL") == "tantarul"
    assert _normalize_word("...") == ""


def test_best_window_finds_exact_match() -> None:
    source_norm = [_normalize_word(w) for w in SOURCE_WORDS]
    short_norm = [_normalize_word(w) for w in ["zici", "ca", "nu", "ai"]]

    score, start_idx = _best_window(short_norm, source_norm)

    assert start_idx == 2
    assert score == 100.0


def test_best_window_returns_none_when_short_longer_than_source() -> None:
    source_norm = [_normalize_word(w) for w in ["unu", "doi"]]
    short_norm = [_normalize_word(w) for w in ["unu", "doi", "trei", "patru"]]

    score, start_idx = _best_window(short_norm, source_norm)

    assert start_idx is None
    assert score == 0.0


def test_align_accepts_exact_and_near_matches_rejects_unrelated(tmp_path: Path) -> None:
    source_path = tmp_path / "transcript.json"
    write_json(source_path, _make_transcript(SOURCE_WORDS))

    shorts_dir = tmp_path / "shorts"
    shorts_dir.mkdir()
    write_json(shorts_dir / "short_exact.json", _make_transcript(["zici", "ca", "nu", "ai"]))
    write_json(shorts_dir / "short_near.json", _make_transcript(["zice", "ca", "nu", "ai"]))
    write_json(
        shorts_dir / "short_unrelated.json",
        _make_transcript(["xylofon", "zebra", "quasar", "vortex"]),
    )

    results = {r.short: r for r in align(source_path, shorts_dir, threshold=70.0, min_words=0)}

    assert results["short_exact"].accepted is True
    assert results["short_exact"].score == 100.0
    assert results["short_exact"].start == 2.0
    assert results["short_exact"].end == 5.8

    assert results["short_near"].accepted is True
    assert results["short_near"].start == 2.0
    assert results["short_near"].end == 5.8

    assert results["short_unrelated"].accepted is False
    assert results["short_unrelated"].score < 70.0


def test_align_rejects_short_subtitles_without_searching(tmp_path: Path) -> None:
    source_path = tmp_path / "transcript.json"
    write_json(source_path, _make_transcript(SOURCE_WORDS))

    shorts_dir = tmp_path / "shorts"
    shorts_dir.mkdir()
    # exact match perfect, dar cu doar 4 cuvinte -- sub min_words implicit (15)
    write_json(shorts_dir / "short_too_short.json", _make_transcript(["zici", "ca", "nu", "ai"]))

    results = align(source_path, shorts_dir, threshold=70.0)

    assert len(results) == 1
    result = results[0]
    assert result.accepted is False
    assert result.reason == "prea scurt"
    assert result.score == 0.0
    assert result.start is None


def test_align_min_words_is_configurable(tmp_path: Path) -> None:
    source_path = tmp_path / "transcript.json"
    write_json(source_path, _make_transcript(SOURCE_WORDS))

    shorts_dir = tmp_path / "shorts"
    shorts_dir.mkdir()
    write_json(shorts_dir / "short_exact.json", _make_transcript(["zici", "ca", "nu", "ai"]))

    results = align(source_path, shorts_dir, threshold=70.0, min_words=4)

    assert results[0].reason != "prea scurt"
    assert results[0].accepted is True


def test_to_ground_truth_excludes_rejected_results() -> None:
    results = [
        AlignResult(short="a", score=95.0, start=0.0, end=2.0, accepted=True),
        AlignResult(short="b", score=40.0, start=1.0, end=3.0, accepted=False),
        AlignResult(short="c", score=0.0, start=None, end=None, accepted=False),
    ]

    gt = to_ground_truth(results)

    assert len(gt.clips) == 1
    assert gt.clips[0].start == 0.0
    assert gt.clips[0].match_score == 95.0
