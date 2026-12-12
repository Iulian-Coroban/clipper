from pathlib import Path

import pytest
from run_eval import run_eval

from app.schemas import Clip, Clips, Transcript, Word, write_json

SOURCE_WORDS = [
    "Deci",
    "tu",
    "zici",
    "ca",
    "nu",
    "ai",
    "mintit",
    "niciodata",
    "in",
    "viata",
    "ta",
    "si",
    "poligraful",
    "a",
    "confirmat",
    "exact",
    "asta",
    "acum",
    "la",
    "final",
]
# 15 cuvinte consecutive din SOURCE_WORDS (indicii 2-16) -- peste min_words implicit (15)
ACCEPTED_SHORT_WORDS = SOURCE_WORDS[2:17]


def _make_transcript(words: list[str], step: float = 1.0, dur: float = 0.8) -> Transcript:
    return Transcript(
        language="ro",
        duration=len(words) * step,
        words=[
            Word(w=w, start=i * step, end=i * step + dur, speaker="SPK_0")
            for i, w in enumerate(words)
        ],
    )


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


def _make_episode(
    episode_dir: Path, *, with_accepted_short: bool, clip_start: float, clip_end: float
) -> None:
    episode_dir.mkdir(parents=True)
    write_json(episode_dir / "transcript.json", _make_transcript(SOURCE_WORDS))

    shorts_dir = episode_dir / "shorts"
    shorts_dir.mkdir()
    if with_accepted_short:
        write_json(shorts_dir / "short1.json", _make_transcript(ACCEPTED_SHORT_WORDS))
    else:
        write_json(
            shorts_dir / "short1.json", _make_transcript(["xylofon", "zebra", "quasar", "vortex"])
        )

    write_json(episode_dir / "clips.json", Clips(clips=[_clip("c1", clip_start, clip_end)]))


def test_run_eval_averages_across_episodes(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()

    # ep1: short-ul se acceptă (ground truth = [2.0, 16.8]) și clipul prezis se suprapune exact -> hit
    _make_episode(episodes_dir / "ep1", with_accepted_short=True, clip_start=2.0, clip_end=16.8)
    # ep2: short-ul e respins -> ground truth e vid -> recall 0, precision 0 (nimic de nimerit)
    _make_episode(episodes_dir / "ep2", with_accepted_short=False, clip_start=0.0, clip_end=1.0)

    result = run_eval(episodes_dir, threshold=70.0, iou_threshold=0.3, k=8)

    assert set(result["episodes"]) == {"ep1", "ep2"}
    assert result["episodes"]["ep1"]["recall"] == 1.0
    assert result["episodes"]["ep2"]["gt_count"] == 0
    assert result["episodes"]["ep2"]["recall"] == 0.0

    avg = result["average"]
    assert avg["episodes"] == 2
    assert avg["recall"] == pytest.approx((1.0 + 0.0) / 2)

    assert (episodes_dir / "ep1" / "ground_truth.json").exists()
    assert (episodes_dir / "ep2" / "ground_truth.json").exists()


def test_run_eval_skips_incomplete_episode_folders(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _make_episode(episodes_dir / "ep1", with_accepted_short=True, clip_start=2.0, clip_end=16.8)

    incomplete = episodes_dir / "ep_incomplet"
    incomplete.mkdir()
    write_json(incomplete / "transcript.json", _make_transcript(SOURCE_WORDS))
    # fără shorts/ și fără clips.json -> episodul trebuie sărit

    result = run_eval(episodes_dir, threshold=70.0, iou_threshold=0.3, k=8)

    assert set(result["episodes"]) == {"ep1"}
    assert result["average"]["episodes"] == 1
