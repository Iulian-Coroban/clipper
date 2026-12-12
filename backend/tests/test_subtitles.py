from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import subtitles as subs
from app.schemas import Clips, Transcript, Word, read_json

FIXTURE = Path(__file__).resolve().parents[2] / "eval" / "fixtures" / "fake_job"

DIALOGUE_RE = re.compile(
    r"^Dialogue: 0,(\d+:\d\d:\d\d\.\d\d),(\d+:\d\d:\d\d\.\d\d),Default,,0,0,0,,(.*)$"
)


def W(w: str, start: float, end: float, speaker: str = "SPK_0") -> Word:
    return Word(w=w, start=start, end=end, speaker=speaker)


def seq(text: str, start: float = 0.0, step: float = 0.3, speaker: str = "SPK_0") -> list[Word]:
    """Cuvinte consecutive, fără pauze între ele."""
    return [
        W(t, start + i * step, start + (i + 1) * step, speaker) for i, t in enumerate(text.split())
    ]


def texts(lines: list[list[Word]]) -> list[str]:
    return [" ".join(w.w for w in line) for line in lines]


def parse_time(s: str) -> float:
    h, m, rest = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def dialogues(ass: str) -> list[tuple[float, float, str]]:
    out = []
    for line in ass.splitlines():
        if line.startswith("Dialogue:"):
            m = DIALOGUE_RE.match(line)
            assert m, line
            out.append((parse_time(m[1]), parse_time(m[2]), m[3]))
    return out


# ---------------------------------------------------------------- culori / timp


def test_colors_are_bgr() -> None:
    assert subs.ass_color("FFFF00") == "&H00FFFF&"  # galben
    assert subs.ass_color("FF0000") == "&H0000FF&"  # roșu
    assert subs.ass_color("#123456") == "&H563412&"
    assert subs.ass_style_color("000000", alpha=0x80) == "&H80000000"
    with pytest.raises(ValueError):
        subs.ass_color("FFF")


@pytest.mark.parametrize(
    ("t", "expected"),
    [
        (0, "0:00:00.00"),
        (1.2, "0:00:01.20"),
        (61.555, "0:01:01.56"),
        (3725.5, "1:02:05.50"),
        (-0.1, "0:00:00.00"),
    ],
)
def test_format_time(t: float, expected: str) -> None:
    assert subs.format_time(t) == expected


def test_escape_text() -> None:
    assert subs.escape_text(r"a{b}c\d") == "a(b)c/d"


# ---------------------------------------------------------------- grupare


def test_group_max_four_words() -> None:
    lines = subs.group_lines(seq("unu doi trei patru cinci șase șapte opt"))
    assert texts(lines) == ["unu doi trei patru", "cinci șase șapte opt"]


def test_group_rebalances_single_leftover() -> None:
    lines = subs.group_lines(seq("unu doi trei patru cinci"))
    assert texts(lines) == ["unu doi trei", "patru cinci"]


def test_group_breaks_on_pause() -> None:
    words = seq("unu doi") + seq("trei patru", start=0.6 + 0.41)
    assert texts(subs.group_lines(words)) == ["unu doi", "trei patru"]


def test_group_small_gap_does_not_break() -> None:
    words = seq("unu doi") + seq("trei patru", start=0.6 + 0.39)
    assert texts(subs.group_lines(words)) == ["unu doi trei patru"]


def test_group_breaks_on_speaker_change() -> None:
    words = seq("unu doi", speaker="SPK_0") + seq("trei patru", start=0.6, speaker="SPK_1")
    assert texts(subs.group_lines(words)) == ["unu doi", "trei patru"]


def test_group_breaks_on_sentence_end() -> None:
    words = seq("Niciodată. Pe bune îți jur.")
    assert texts(subs.group_lines(words)) == ["Niciodată.", "Pe bune îți jur."]


def test_group_breaks_on_comma_only_after_min_words() -> None:
    assert texts(subs.group_lines(seq("Da, sigur că da"))) == ["Da, sigur că da"]
    assert texts(subs.group_lines(seq("Hai să mergem, că plecăm"))) == [
        "Hai să mergem,",
        "că plecăm",
    ]


# ---------------------------------------------------------------- decupare pe clip


def test_clip_words_relative_and_clamped() -> None:
    words = [
        W("înainte", 0.0, 0.9),
        W("taiat", 0.9, 1.3),
        W("mijloc", 2.0, 2.5),
        W("după", 5.0, 5.5),
    ]
    got = subs.clip_words(words, start=1.0, end=3.0)
    assert [(w.w, w.start, w.end) for w in got] == [
        ("taiat", 0.0, pytest.approx(0.3)),
        ("mijloc", pytest.approx(1.0), pytest.approx(1.5)),
    ]


# ---------------------------------------------------------------- ASS


def test_line_dialogues_karaoke() -> None:
    line = [W("știți", 0.0, 0.4), W("că", 0.5, 0.6), W("țânțarul", 0.6, 1.2)]
    out = dialogues(subs.header() + "\n".join(subs.line_dialogues(line, "FFFFFF")))

    hl, base = "{\\c&H00FFFF&}", "{\\c&HFFFFFF&}"
    assert out == [
        (0.0, 0.5, f"{base}{hl}ȘTIȚI{base} CĂ ȚÂNȚARUL"),
        (0.5, 0.6, f"{base}ȘTIȚI {hl}CĂ{base} ȚÂNȚARUL"),
        (0.6, 1.2, f"{base}ȘTIȚI CĂ {hl}ȚÂNȚARUL{base}"),
    ]


def test_header() -> None:
    h = subs.header()
    assert "PlayResX: 1080" in h
    assert "PlayResY: 1920" in h
    assert "Style: Default,Montserrat,90," in h


def test_speaker_colors_by_first_appearance() -> None:
    words = [W("a", 0, 1, "SPK_1"), W("b", 1, 2, "SPK_0"), W("c", 2, 3, "SPK_1")]
    assert subs.speaker_colors(words) == {"SPK_1": "FFFFFF", "SPK_0": "7FDBFF"}


# ---------------------------------------------------------------- run() pe fixture


@pytest.fixture
def job_dir(tmp_path: Path) -> Path:
    d = tmp_path / "job"
    shutil.copytree(FIXTURE, d)
    return d


def test_run_on_fixture(job_dir: Path) -> None:
    subs.run(job_dir, Settings())

    transcript = read_json(job_dir / "transcript.json", Transcript)
    clips = read_json(job_dir / "clips.json", Clips)

    for clip in clips.clips:
        ass = (job_dir / "subs" / f"{clip.id}.ass").read_text(encoding="utf-8")
        events = dialogues(ass)
        expected_words = [w for w in transcript.words if w.end > clip.start and w.start < clip.end]

        # un Dialogue per cuvânt, timpi relativi în [0, durata clipului], crescători
        assert len(events) == len(expected_words)
        duration = clip.end - clip.start
        for start, end, _ in events:
            assert 0.0 <= start < end <= duration + 0.01
        assert [e[0] for e in events] == sorted(e[0] for e in events)

        # primul cuvânt apare la timpul lui relativ la începutul clipului
        assert events[0][0] == pytest.approx(expected_words[0].start - clip.start, abs=0.01)

        # 1–4 cuvinte pe ecran, fiecare Dialogue are exact un cuvânt evidențiat
        for _, _, text in events:
            plain = re.sub(r"\{[^}]*\}", "", text)
            assert 1 <= len(plain.split()) <= 4
            assert plain == plain.upper()
            assert text.count("\\c&H00FFFF&") == 1

    c1 = (job_dir / "subs" / "c1.ass").read_text(encoding="utf-8")
    for word in ["ȘTIȚI", "ȚÂNȚARUL", "ÎȘI", "MÂINILE?", "MINȚIT"]:
        assert word in c1


def test_run_cache_and_force(job_dir: Path) -> None:
    subs.run(job_dir, Settings())
    c1 = job_dir / "subs" / "c1.ass"
    c1.write_text("vechi", encoding="utf-8")

    subs.run(job_dir, Settings())
    assert c1.read_text(encoding="utf-8") == "vechi"

    subs.run(job_dir, Settings(), force=True)
    assert c1.read_text(encoding="utf-8").startswith("[Script Info]")


def test_run_only_missing_clips(job_dir: Path) -> None:
    subs.run(job_dir, Settings())
    (job_dir / "subs" / "c2.ass").unlink()
    (job_dir / "subs" / "c1.ass").write_text("vechi", encoding="utf-8")

    subs.run(job_dir, Settings())
    assert (job_dir / "subs" / "c1.ass").read_text(encoding="utf-8") == "vechi"
    assert (job_dir / "subs" / "c2.ass").exists()
