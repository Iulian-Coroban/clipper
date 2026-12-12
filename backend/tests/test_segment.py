from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import segment
from app.schemas import Segments, Transcript, Word, read_json, write_json

FIXTURE_PATH = Path(__file__).resolve().parents[2] / "eval" / "fixtures" / "transcript_fixture.json"


@pytest.fixture
def settings() -> Settings:
    return Settings()


def test_run_on_fixture_produces_expected_segments(tmp_path: Path, settings: Settings) -> None:
    transcript = read_json(FIXTURE_PATH, Transcript)
    write_json(tmp_path / "transcript.json", transcript)

    segment.run(tmp_path, settings)

    result = read_json(tmp_path / "segments.json", Segments)
    texts = [s.text for s in result.segments]

    assert texts[0] == "Deci tu zici că n-ai mințit niciodată?"
    assert texts[1] == "Niciodată."
    assert texts[2].startswith("Pe bune.") and texts[2].endswith("fața tuturor.")
    assert texts[3] == "Poligraful zice altceva."

    assert [s.speaker for s in result.segments] == ["SPK_1", "SPK_0", "SPK_0", "SPK_1"]

    seg3 = result.segments[2]
    assert seg3.end - seg3.start > segment.MAX_SEGMENT_S
    assert seg3.end - seg3.start <= segment.HARD_MAX_SEGMENT_S


def test_run_is_cached_unless_forced(tmp_path: Path, settings: Settings) -> None:
    transcript = Transcript(
        language="ro",
        duration=1.0,
        words=[Word(w="Salut", start=0.0, end=0.4, speaker="SPK_0")],
    )
    write_json(tmp_path / "transcript.json", transcript)

    segment.run(tmp_path, settings)
    out_path = tmp_path / "segments.json"
    first_write = out_path.read_text(encoding="utf-8")

    out_path.write_text('{"segments": []}', encoding="utf-8")
    segment.run(tmp_path, settings)
    assert out_path.read_text(encoding="utf-8") == '{"segments": []}'

    segment.run(tmp_path, settings, force=True)
    assert out_path.read_text(encoding="utf-8") != '{"segments": []}'
    assert first_write != '{"segments": []}'


def test_speaker_change_splits_even_without_pause() -> None:
    words = [
        Word(w="Salut", start=0.0, end=0.3, speaker="SPK_0"),
        Word(w="tu", start=0.35, end=0.5, speaker="SPK_1"),
    ]
    segments = segment._segment_words(words)
    assert len(segments) == 2
    assert segments[0].speaker == "SPK_0"
    assert segments[1].speaker == "SPK_1"


def test_long_pause_splits_same_speaker() -> None:
    words = [
        Word(w="Salut", start=0.0, end=0.3, speaker="SPK_0"),
        Word(w="tu", start=1.5, end=1.8, speaker="SPK_0"),
    ]
    segments = segment._segment_words(words)
    assert len(segments) == 2


def test_hard_cap_splits_even_without_punctuation() -> None:
    words = []
    t = 0.0
    for i in range(40):
        words.append(Word(w=f"cuvant{i}", start=t, end=t + 0.5, speaker="SPK_0"))
        t += 0.6

    segments = segment._segment_words(words)

    assert len(segments) > 1
    for seg in segments[:-1]:
        assert seg.end - seg.start <= segment.HARD_MAX_SEGMENT_S
